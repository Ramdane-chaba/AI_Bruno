"""Moteur de calcul du pré-devis (lot C, tâche C3) : portage fidèle du nœud n8n « Calculer la fiche ».

Tout est déterministe et testé ; le LLM n'intervient pas ici. Les montants sont des `Decimal` arrondis au centime.
- Prix, temps de pose, taux horaire, TVA, majorations et accords viennent du référentiel (graphe, `graph.tools`).
- Les paramètres « À VALIDER PAR BRUNO » (trajet, repas, énergie…) viennent de `parametres_pricing.json`.
- Les réponses du formulaire terrain priment sur ce que le LLM a déduit ; les corrections de Bruno priment sur tout.

Corrections par rapport au prototype (défauts n° 1 et 2) :
- la TVA est calculée PAR LIGNE (le prototype prenait le taux le plus fréquent) ;
- l'accord-cadre est lu à la date du jour (date de fin comprise), pas seulement sur « Accord_Actif ».

Ajouts (le prototype s'arrêtait aux lignes à reporter dans Prodevis) : totaux HT, TVA par taux et TTC.
Hypothèses, renvoyées dans `hypotheses` : les frais annexes (déplacement, repas, équipement, énergie) suivent le
taux de TVA des ouvrages, au prorata de leur montant ; la remise commerciale s'applique au total HT avant TVA.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from api.app.services.dossier import Dossier
from api.app.services.extraction import Extraction

FICHIER_PARAMETRES = Path(__file__).with_name("parametres_pricing.json")
CENT = Decimal("0.01")

HYPOTHESES = [
    "Frais annexes (déplacement, repas, équipement, surcharge énergie) ventilés sur les ouvrages au prorata de leur "
    "montant HT : ils suivent le taux de TVA de l'ouvrage auquel ils se rattachent.",
    "Remise commerciale appliquée au total HT, avant TVA, sur toutes les lignes.",
    "Prix catalogue en taille standard : un écart de cotes est signalé, le prix n'est pas ajusté.",
    "Remise des accords-cadres appliquée au prix d'achat seulement (marge), jamais au prix client.",
]


def d(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x or 0))


def r2(x) -> Decimal:
    return d(x).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Parametres:
    depart: str
    seuil_trajet_gratuit_min: Decimal
    cout_km_vehicule: Decimal
    forfait_deplacement_poseur_jour: Decimal
    forfait_repas_heure_personne: Decimal
    coeff_energie: Decimal
    heures_par_jour_poseur: Decimal
    nb_poseurs_defaut: int
    taux_horaire_defaut: Decimal
    cout_equipement: dict[str, Decimal] = field(default_factory=dict)
    bloc_juridique: str = ""

    @classmethod
    def charger(cls, chemin: Path = FICHIER_PARAMETRES) -> "Parametres":
        p = json.loads(Path(chemin).read_text(encoding="utf-8"))
        return cls(
            depart=p["depart"],
            seuil_trajet_gratuit_min=d(p["seuil_trajet_gratuit_min"]),
            cout_km_vehicule=d(p["cout_km_vehicule"]),
            forfait_deplacement_poseur_jour=d(p["forfait_deplacement_poseur_jour"]),
            forfait_repas_heure_personne=d(p["forfait_repas_heure_personne"]),
            coeff_energie=d(p["coeff_energie"]),
            heures_par_jour_poseur=d(p["heures_par_jour_poseur"]),
            nb_poseurs_defaut=int(p["nb_poseurs_defaut"]),
            taux_horaire_defaut=d(p["taux_horaire_defaut"]),
            cout_equipement={k: d(v) for k, v in p["cout_equipement"].items()},
            bloc_juridique=p.get("bloc_juridique", ""),
        )


class Referentiel(Protocol):
    """Ce dont le calcul a besoin : le contrat 7.2 (`graph.tools`). Les tests fournissent un faux référentiel."""
    def produit(self, ref: str) -> dict | None: ...
    def eligibilite_tva(self, ref: str, logement_plus_2_ans: bool | None) -> dict: ...
    def majorations(self, depose_totale: bool, etage: int | None, sans_ascenseur: bool, hyper_centre: bool) -> list[dict]: ...
    def accord(self, fournisseur: str, a_la_date: dt.date) -> dict: ...


class Corrections(BaseModel):
    """Corrections de Bruno à l'écran de validation (vide = garder la valeur calculée). Elles déclenchent un recalcul."""
    heures_chantier: float | None = Field(None, gt=0, le=2000)
    nb_poseurs: int | None = Field(None, ge=1, le=6)
    temps_aller_min: float | None = Field(None, ge=0, le=600)
    distance_aller_km: float | None = Field(None, ge=0, le=1000)
    remise_pct: float | None = Field(None, ge=0, le=30)
    commentaire: str | None = Field(None, max_length=1000)


def _cotes(s: str | None) -> str:
    return re.sub(r"\s", "", str(s or "")).lower().replace(",", ".")


def _pct_txt(p: Decimal) -> str:
    return f"{(p * 100).normalize():f}".replace(".", ",") + " %"


def calculer(dossier: Dossier, extraction: Extraction, referentiel: Referentiel, parametres: Parametres | None = None,
             corrections: Corrections | None = None, alertes_controle: list[str] | None = None,
             a_la_date: dt.date | None = None) -> dict:
    """Fiche chiffrée du pré-devis. Aucune valeur n'est inventée : une donnée manquante devient une alerte."""
    P = parametres or Parametres.charger()
    corr = corrections or Corrections()
    saisie = dossier.saisie
    jour = a_la_date or dt.date.today()
    alertes: list[str] = []
    sources: list[str] = []

    # ---- 0. Les réponses du formulaire priment sur l'IA
    depose_totale = extraction.depose_totale
    if saisie.type_pose == "depose_totale":
        depose_totale = True
    elif saisie.type_pose in ("renovation", "neuf", "agencement"):
        depose_totale = False
    logement = saisie.logement_plus_2_ans if saisie.logement_plus_2_ans is not None else extraction.logement_plus_2_ans
    etage = saisie.etage if saisie.etage is not None else extraction.etage
    sans_ascenseur = saisie.sans_ascenseur is True or extraction.etage_sans_ascenseur is True
    hyper_centre = saisie.hyper_centre if saisie.hyper_centre is not None else extraction.hyper_centre is True

    # ---- 1. Lignes menuiseries : prix et temps lus dans le référentiel
    lignes = []
    for l in extraction.lignes:
        fiche = referentiel.produit(l.reference) if l.reference else None
        if not fiche:
            alertes.append(f"Référence absente de la grille : « {l.reference or l.designation} » : à choisir à la main")
            lignes.append({"reference": l.reference, "designation": l.designation, "quantite": l.quantite,
                           "dimensions_relevees": l.dimensions, "trouve": False})
            continue
        q = d(l.quantite)
        accord = referentiel.accord(fiche["fournisseur"], jour)
        if accord.get("fabrication_interne"):
            statut_accord = "Fabrication interne"
        elif accord.get("actif"):
            statut_accord = f"Accord actif (−{d(accord['remise_pct']).normalize():f} %)"
        else:
            statut_accord = "HORS ACCORD-CADRE"
        if accord.get("alerte"):
            alertes.append(accord["alerte"] + (" : vérifier la gamme avant de valider" if not accord.get("actif") else ""))
        if l.dimensions and fiche.get("dimensions_std") and _cotes(l.dimensions) != _cotes(fiche["dimensions_std"]):
            alertes.append(f"{fiche['ref']} : relevé {l.dimensions} ≠ standard catalogue {fiche['dimensions_std']} : prix catalogue indicatif")
        sources.append(f"{fiche['ref']} → {fiche['source_catalogue']}")
        remise_achat = d(accord.get("remise_pct") or 0) / 100 if accord.get("actif") else Decimal(0)
        lignes.append({
            "reference": fiche["ref"], "designation": fiche["designation"], "categorie": fiche.get("categorie"),
            "famille": fiche.get("famille"), "fournisseur": fiche["fournisseur"], "quantite": l.quantite,
            "designation_relevee": l.designation, "dimensions_relevees": l.dimensions,
            "dimensions_catalogue": fiche.get("dimensions_std"),
            "prix_unitaire_ht": r2(fiche["prix_vente_ht"]), "fournitures_ht": r2(d(fiche["prix_vente_ht"]) * q),
            "achat_ht": r2(d(fiche.get("prix_achat_ht")) * q * (1 - remise_achat)) if fiche.get("prix_achat_ht") is not None else None,
            "heures_pose_base": d(fiche["temps_pose_h"]) * q,
            "taux_horaire": d(fiche.get("taux_horaire_ht") or P.taux_horaire_defaut),
            "accord": statut_accord, "source": fiche["source_catalogue"], "trouve": True,
        })
    trouvees = [l for l in lignes if l["trouve"]]

    # ---- 2. Heures : pose + dépose + majorations du référentiel
    maj = {m["type"]: m for m in referentiel.majorations(depose_totale is True, etage, sans_ascenseur, hyper_centre is True)}
    pct = {t: d(maj[t]["pct"]) if t in maj else Decimal(0) for t in ("acces", "centre", "depose")}
    for t, m in maj.items():
        sources.append(f"{m['code']} : {'dépose = ' if t == 'depose' else '+'}{_pct_txt(d(m['pct']))} du temps de pose ({m.get('source', '')})")
    if depose_totale is None:
        alertes.append("Type de dépose non précisé (dépose totale ou pose en rénovation ?)")

    for l in trouvees:
        l["heures_pose"] = l["heures_pose_base"] * (1 + pct["acces"] + pct["centre"])
        l["heures_depose"] = l["heures_pose_base"] * pct["depose"]
        l["main_oeuvre_ht"] = (l["heures_pose"] + l["heures_depose"]) * l["taux_horaire"]
    heures_pose = sum((l["heures_pose"] for l in trouvees), Decimal(0))
    heures_depose = sum((l["heures_depose"] for l in trouvees), Decimal(0))
    heures_chantier = heures_pose + heures_depose
    if corr.heures_chantier is not None and heures_chantier > 0:
        ratio = d(corr.heures_chantier) / heures_chantier
        for l in trouvees:
            l["main_oeuvre_ht"] *= ratio
        heures_chantier = d(corr.heures_chantier)
        sources.append(f"Heures corrigées par Bruno : {corr.heures_chantier} h")
    for l in trouvees:
        l["main_oeuvre_ht"] = r2(l["main_oeuvre_ht"])

    nb_poseurs = corr.nb_poseurs or saisie.nb_poseurs or extraction.nb_poseurs or P.nb_poseurs_defaut
    if not (corr.nb_poseurs or saisie.nb_poseurs or extraction.nb_poseurs):
        alertes.append(f"Nombre de poseurs non précisé : {P.nb_poseurs_defaut} par défaut")
    nb_jours = max(1, math.ceil(heures_chantier / (P.heures_par_jour_poseur * nb_poseurs)))

    # ---- 3. Trajet depuis Le Lion-d'Angers (règle des 45 minutes), saisi à la main
    temps_aller = corr.temps_aller_min if corr.temps_aller_min is not None else saisie.temps_aller_min
    distance = corr.distance_aller_km if corr.distance_aller_km is not None else saisie.distance_aller_km
    frais_deplacement = Decimal(0)
    if temps_aller is None:
        regle_deplacement = "NON CALCULÉ : trajet à saisir à la validation"
        alertes.append("Trajet non renseigné : saisir le temps aller (et la distance) à la validation")
    elif d(temps_aller) > P.seuil_trajet_gratuit_min:
        if distance is None:
            alertes.append("Distance inconnue : frais kilométriques non comptés")
        km = d(distance) * 2 * nb_jours if distance is not None else Decimal(0)
        frais_deplacement = km * P.cout_km_vehicule + nb_poseurs * P.forfait_deplacement_poseur_jour * nb_jours
        regle_deplacement = f"Facturé ({round(temps_aller)} min > {P.seuil_trajet_gratuit_min} min depuis Le Lion-d'Angers)"
    else:
        regle_deplacement = f"Absorbé ({round(temps_aller)} min ≤ {P.seuil_trajet_gratuit_min} min depuis Le Lion-d'Angers)"

    # ---- 4. Repas, équipement, surcharge énergie
    heures_trajet_pp = d(temps_aller) * 2 / 60 * nb_jours if temps_aller is not None else Decimal(0)
    frais_repas = (heures_chantier + heures_trajet_pp * nb_poseurs) * P.forfait_repas_heure_personne
    equipement = extraction.equipement
    cout_equipement = P.cout_equipement.get(equipement, Decimal(0))
    fournitures = sum((l["fournitures_ht"] for l in trouvees), Decimal(0))
    surcharge_energie = (fournitures + frais_deplacement) * P.coeff_energie

    postes = {
        "fournitures_ht": r2(fournitures),
        "main_oeuvre_ht": r2(sum((l["main_oeuvre_ht"] for l in trouvees), Decimal(0))),
        "frais_deplacement_ht": r2(frais_deplacement),
        "frais_restauration_ht": r2(frais_repas),
        "equipement_logistique_ht": r2(cout_equipement),
        "surcharge_energetique_ht": r2(surcharge_energie),
    }

    # ---- 5. TVA PAR LIGNE, lue dans le graphe
    if logement is None:
        alertes.append("Âge du logement non précisé (> 2 ans ?) : TVA provisoire, calculée pour un logement de plus de 2 ans")
    for l in trouvees:
        t = referentiel.eligibilite_tva(l["reference"], logement)
        l["tva"] = {k: t.get(k) for k in ("taux", "regle", "mention", "source", "raison")}
        if t.get("taux") is None:
            alertes.append(f"{l['reference']} : taux de TVA non justifiable depuis le référentiel ({t.get('raison')}) : à choisir à la main")
        else:
            sources.append(f"{l['reference']} : {t['regle']} ({_pct_txt(d(t['taux']))}) : {t.get('raison')} · {t.get('source')}")
        for limite in t.get("limites") or []:
            alertes.append(f"{l['reference']} : {limite}")

    # ---- 6. Totaux : frais annexes ventilés au prorata, remise sur le HT, TVA par taux
    annexes = (postes["frais_deplacement_ht"] + postes["frais_restauration_ht"]
               + postes["equipement_logistique_ht"] + postes["surcharge_energetique_ht"])
    base = sum((l["fournitures_ht"] + l["main_oeuvre_ht"] for l in trouvees), Decimal(0))
    remise_pct = d(corr.remise_pct or 0)
    restant = annexes
    for i, l in enumerate(trouvees):
        part = (l["fournitures_ht"] + l["main_oeuvre_ht"])
        l["frais_annexes_ht"] = restant if i == len(trouvees) - 1 else (r2(annexes * part / base) if base else Decimal(0))
        restant -= l["frais_annexes_ht"]
        l["total_ht_avant_remise"] = part + l["frais_annexes_ht"]
        l["total_ht"] = r2(l["total_ht_avant_remise"] * (1 - remise_pct / 100))

    par_taux: dict[str, dict] = {}
    for l in trouvees:
        taux = l["tva"]["taux"]
        cle = "a_choisir" if taux is None else str(taux)
        g = par_taux.setdefault(cle, {"taux": taux, "base_ht": Decimal(0), "tva": Decimal(0), "regles": []})
        g["base_ht"] += l["total_ht"]
        if l["tva"]["regle"] and l["tva"]["regle"] not in g["regles"]:
            g["regles"].append(l["tva"]["regle"])
    for g in par_taux.values():
        g["tva"] = r2(g["base_ht"] * d(g["taux"])) if g["taux"] is not None else None
    total_avant_remise = base + annexes
    total_ht = sum((l["total_ht"] for l in trouvees), Decimal(0))
    tva_connue = all(g["taux"] is not None for g in par_taux.values())
    total_tva = sum((g["tva"] for g in par_taux.values() if g["tva"] is not None), Decimal(0))
    if corr.remise_pct:
        sources.append(f"Remise commerciale saisie par Bruno : {corr.remise_pct} %")

    # ---- 7. Alertes venant de l'IA et du garde-fou
    alertes += [f"IA : {t}" for t in extraction.incertitudes]
    alertes += list(alertes_controle or [])
    alertes += [f"⚠ Texte ressemblant à une consigne retiré des notes avant l'IA (non appliqué) : « {t} »"
                for t in dossier.consignes_retirees]

    for l in trouvees:
        for k in ("heures_pose_base", "heures_pose", "heures_depose"):
            l[k] = r2(l[k])
        l.pop("total_ht_avant_remise")
    return _jsonable({
        "client": saisie.client, "adresse_chantier": saisie.adresse_chantier, "date_calcul": jour,
        "depart_reference": P.depart, "nb_poseurs": nb_poseurs, "nb_jours": nb_jours, "equipement": equipement,
        "depose_totale": depose_totale, "logement_plus_2_ans": logement, "etage": etage,
        "sans_ascenseur": sans_ascenseur, "hyper_centre": hyper_centre,
        "temps_aller_min": temps_aller, "distance_aller_km": distance, "regle_deplacement": regle_deplacement,
        "lignes": lignes,
        "heures_pose": r2(heures_pose), "heures_depose": r2(heures_depose), "heures_chantier": r2(heures_chantier),
        "postes": postes,
        "totaux": {"total_ht_avant_remise": r2(total_avant_remise), "remise_pct": remise_pct,
                   "remise_ht": r2(total_avant_remise - total_ht), "total_ht": r2(total_ht),
                   "tva_par_taux": list(par_taux.values()), "total_tva": r2(total_tva) if tva_connue else None,
                   "total_ttc": r2(total_ht + total_tva) if tva_connue else None},
        "commentaire": corr.commentaire or "",
        "bloc_juridique": P.bloc_juridique,
        "hypotheses": HYPOTHESES,
        "sources": sources, "alertes": alertes,
    })


def _jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    return v
