"""Outils du graphe de connaissances : contrat entre les lots (lot B, tâche B4).

    from graph import tools
    tools.produit("KL-FEN-ALU-01")
    tools.eligibilite_tva("KL-FEN-ALU-01", logement_plus_2_ans=True)
    tools.majorations(depose_totale=True, etage=3, sans_ascenseur=True, hyper_centre=False)
    tools.accord("K-Line", date(2026, 12, 16))
    tools.ask("Le volet solaire Bubendorff est-il éligible à 5,5 % ?")

Les cinq signatures sont figées. Les dictionnaires renvoyés peuvent gagner des clés, jamais en perdre.
Aucun taux, seuil ou pourcentage n'est calculé ici : tout est lu dans le graphe (graph/rules.cypher) ;
ce module ne fait que choisir la requête et mettre le résultat en forme.

Prérequis : Neo4j lancé et chargé (`python -m graph.load_graph`). Sinon : `graph.db.GrapheIndisponible`.
"""
from __future__ import annotations

from datetime import date, datetime

from etl.common import norm, norm_cle, norm_fournisseur
from graph import rules

ALERTE_EXPIRATION_JOURS = 30   # même délai que l'alerte « accord qui expire » du tableau de bord
CONDITIONS_ANCIEN = ["logement de plus de 2 ans", "toujours"]
CONDITIONS_RECENT = ["logement de moins de 2 ans", "toujours"]
TAUX_REDUIT = "taux_reduit"
NOMS_GRANDEURS = {"uw": "Uw", "ud": "Ud", "delta_r": "ΔR"}
SYMBOLES = {"<=": "≤", ">=": "≥", "<": "<", ">": ">"}


def fr(valeur: float) -> str:
    """1.3 -> '1,30' (les seuils thermiques se lisent avec deux décimales)."""
    return f"{valeur:.2f}".replace(".", ",")


def _comparaison(grandeur: str, valeur: float | None, operateur: str, seuil: float) -> str:
    v = "non renseigné" if valeur is None else fr(valeur)
    return f"{NOMS_GRANDEURS[grandeur]} {v} {SYMBOLES[operateur]} {fr(seuil)}"


# ---------------------------------------------------------------- produit

def produit(ref: str) -> dict | None:
    """Fiche d'un produit du catalogue, avec sa source (`source_catalogue`). None si la référence est inconnue.

    `uw` (fenêtres, baies), `ud` (portes d'entrée) et `delta_r` (volets) sont trois grandeurs distinctes :
    un produit ne renseigne que celle de sa famille.
    """
    lignes = rules.lire("fiche_produit", ref=str(ref or "").strip())
    return lignes[0] if lignes else None


# ---------------------------------------------------------------- TVA

def _non_justifiable(ref: str | None) -> dict:
    """Référence absente du catalogue : on ne devine pas un taux. Si c'est une désignation de Bruno, on le dit."""
    resultat = {"taux": None, "regle": None, "mention": None, "source": None, "eligible_reduit": False,
                "raison": "produit hors référentiel : éligibilité non justifiable", "limites": [],
                "source_catalogue": None, "equivalent_propose": None}
    ouvrage = rules.lire("ouvrage_releve", alias=norm_cle(ref)) if ref else []
    if ouvrage and ouvrage[0]["ref_produit"]:
        o = ouvrage[0]
        resultat["equivalent_propose"] = {"ref": o["ref_produit"], "confiance": o["confiance"], "justification": o["justification"]}
        resultat["raison"] = (f"« {o['libelle']} » est une désignation de Bruno, pas une référence du catalogue ; "
                              f"équivalent proposé : {o['ref_produit']} (confiance {o['confiance']})")
    elif ouvrage:
        o = ouvrage[0]
        resultat["raison"] = (f"« {o['libelle']} » n'a aucun équivalent dans le référentiel : "
                              "taux réduit non justifiable depuis le catalogue")
    return resultat


def eligibilite_tva(ref: str, logement_plus_2_ans: bool | None) -> dict:
    """Taux de TVA d'un produit du catalogue et règle qui le justifie.

    -> {"taux": 0.055, "regle": "RGE-FEN-01", "mention": "...", "source": "CGI Art. 278-0 bis A ...",
        "raison": "Uw 1,30 ≤ 1,30 : vérifié", "eligible_reduit": True, "limites": [...], "source_catalogue": "..."}

    - `logement_plus_2_ans=None` : on suppose un logement de plus de 2 ans (cas général) et la raison le dit.
    - référence inconnue : `taux` vaut None et la raison explique pourquoi (on n'invente jamais un taux).
    - `limites` liste les conditions de la règle que le catalogue ne permet pas de vérifier (Sw de RGE-FEN-01).
    """
    ref = str(ref or "").strip()
    conditions = CONDITIONS_RECENT if logement_plus_2_ans is False else CONDITIONS_ANCIEN
    lignes = rules.lire("tva_du_produit", ref=ref, conditions=conditions) if ref else []
    if not lignes:
        return _non_justifiable(ref or None)
    l = lignes[0]
    hypothese = " (âge du logement supposé > 2 ans)" if logement_plus_2_ans is None else ""

    if l["relation"] == "ELIGIBLE_A":
        raison = _comparaison(l["grandeur"], l["valeur"], l["operateur"], l["seuil"]) + " : vérifié"
    elif l["regle_ecartee"]:
        raison = (_comparaison(l["grandeur_ecartee"], l["valeur_ecartee"], l["operateur_ecarte"], l["seuil_ecarte"])
                  + f" : non vérifié, {l['regle_ecartee']} écartée, taux rénovation")
    elif l["motif"] in ("agencement mobilier", "logement de moins de 2 ans"):
        raison = f"{l['motif']} : taux normal"
    else:
        raison = f"{l['motif']} : taux rénovation"

    eligible = l["role"] == TAUX_REDUIT
    return {"taux": l["taux"], "regle": l["regle"], "mention": l["mention"], "source": l["source"],
            "raison": raison + hypothese, "eligible_reduit": eligible,
            "limites": list(l["conditions_non_verifiables"] or []) if eligible else [],
            "source_catalogue": l["source_catalogue"], "equivalent_propose": None}


# ---------------------------------------------------------------- majorations

def majorations(depose_totale: bool, etage: int | None, sans_ascenseur: bool, hyper_centre: bool) -> list[dict]:
    """Majorations du temps de pose applicables au chantier.

    -> [{"code": "MAJ-CHNT-DEPOSE-07", "pct": 0.25, "type": "depose", "mention": "...", "source": "..."}, ...]

    Une majoration s'applique aux HEURES, jamais à la TVA. Étage inconnu (None) : pas de majoration d'accès.
    """
    return rules.lire("majorations_applicables", depose_totale=depose_totale is True,
                      etage=etage if isinstance(etage, int) and not isinstance(etage, bool) else None,
                      sans_ascenseur=sans_ascenseur is True, hyper_centre=hyper_centre is True)


# ---------------------------------------------------------------- accords

def cle_fournisseur(nom: str) -> str:
    """'K-Line', 'k line', 'KPRO Menuiseries' -> clé du graphe ('k-line', 'kpro')."""
    connu = norm_fournisseur(nom)
    return connu[0] if connu else norm(nom).replace(" ", "-")


def _fr_date(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def accord(fournisseur: str, a_la_date: date) -> dict:
    """État de l'accord-cadre d'un fournisseur à une date.

    -> {"actif": bool, "remise_pct": float, "date_fin": date | None, "alerte": str | None, ...}

    Un accord est actif s'il est déclaré actif ET si sa date de fin n'est pas dépassée à `a_la_date`.
    `remise_pct` est en pourcentage (8.0 = 8 %) : c'est la remise APPLICABLE à cette date (0.0 si l'accord n'est pas actif) ;
    `remise_negociee_pct` garde la valeur du référentiel.
    """
    if isinstance(a_la_date, datetime):
        a_la_date = a_la_date.date()
    if a_la_date is None:
        a_la_date = date.today()
    nom = str(fournisseur or "").strip()
    base = {"actif": False, "remise_pct": 0.0, "date_fin": None, "alerte": None, "fournisseur": nom,
            "accord": None, "remise_negociee_pct": None, "jours_restants": None, "a_la_date": a_la_date}
    lignes = rules.lire("accord_a_la_date", cle=cle_fournisseur(nom), date=a_la_date) if nom else []
    if not lignes:
        return {**base, "alerte": f"{nom or 'fournisseur non précisé'} : fournisseur absent du référentiel, aucun accord-cadre"}
    l = lignes[0]
    base["fournisseur"] = l["fournisseur"]
    if l["accord"] is None:
        if l["fabrication_interne"]:
            return {**base, "alerte": None, "fabrication_interne": True}
        return {**base, "alerte": f"{l['fournisseur']} : aucun accord-cadre"}

    fin = l["date_fin"].to_native() if l["date_fin"] is not None else None
    jours = l["jours_restants"]
    if l["actif"]:
        alerte = None
        if jours is not None and jours <= ALERTE_EXPIRATION_JOURS:
            alerte = f"{l['fournisseur']} : accord actif, expire dans {jours} jour(s), le {_fr_date(fin)}"
    elif l["actif_declare"]:
        alerte = (f"{l['fournisseur']} : accord expiré depuis le {_fr_date(fin)} "
                  "(encore marqué actif dans le référentiel), remise non applicable")
    else:
        alerte = f"{l['fournisseur']} : accord inactif" + (f", terminé le {_fr_date(fin)}" if fin else "")
    return {**base, "actif": l["actif"], "remise_pct": l["remise_pct"] if l["actif"] else 0.0, "date_fin": fin,
            "alerte": alerte, "accord": l["accord"], "remise_negociee_pct": l["remise_pct"], "jours_restants": jours}


# ---------------------------------------------------------------- données de Bruno (ajouts au contrat)

def _natif(ligne: dict) -> dict:
    """Dates Neo4j -> dates Python."""
    return {k: (v.to_native() if hasattr(v, "to_native") else v) for k, v in ligne.items()}


def constat_accords(a_la_date: date | None = None) -> dict:
    """Les accords-cadres couvrent-ils les fournisseurs chez qui Bruno achète vraiment ?

    Croise les accords du référentiel avec les factures scannées et le journal d'achats (chargés par
    `python -m graph.load_sql_graph`). `donnees_achats` vaut False tant que ces données ne sont pas dans le graphe :
    dans ce cas, aucun constat n'est tiré (`phrase` vaut None).
    """
    jour = a_la_date or date.today()
    lignes = [_natif(l) for l in rules.lire("accords_et_achats", date=jour)]
    actifs = [l for l in lignes if l["accord_actif"]]
    reels = [l for l in lignes if l["fournisseur_reel"]]
    sans_achat = [l["fournisseur"] for l in actifs if not l["fournisseur_reel"]]
    sans_accord = [{"fournisseur": l["fournisseur"], "nb_factures": l["nb_factures"], "nb_ecritures_achat": l["nb_ecritures_achat"]}
                   for l in reels if not l["accord_actif"]]
    phrase = None
    if reels:
        couverts = len(reels) - len(sans_accord)
        phrase = (f"Au {_fr_date(jour)}, {len(sans_achat)} des {len(actifs)} accords-cadres actifs concernent des fournisseurs "
                  f"chez qui Bruno n'a aucun achat ({', '.join(sans_achat) or 'aucun'}). "
                  f"Sur ses {len(reels)} fournisseurs réels, {couverts} ont un accord actif ; sans accord : "
                  + ", ".join(f"{s['fournisseur']} ({s['nb_factures']} facture(s) scannée(s), {s['nb_ecritures_achat']} écriture(s) d'achat)"
                              for s in sans_accord) + ".")
    return {"a_la_date": jour, "donnees_achats": bool(reels), "accords_actifs": [l["fournisseur"] for l in actifs],
            "accords_actifs_sans_achat": sans_achat, "fournisseurs_reels_sans_accord": sans_accord, "phrase": phrase}


def devis_client(nom: str) -> list[dict]:
    """Devis d'un client, ouvrage par ouvrage, avec l'équivalent catalogue et la règle de TVA (logement de plus de 2 ans).

    Une ligne par (devis, ouvrage). `ref_produit` et `regle_tva` valent None quand l'ouvrage n'a aucun équivalent.
    """
    from etl.common import norm_client
    cle = norm_client(nom)
    if not cle:
        return []
    return [_natif(l) for l in rules.lire("devis_du_client", client=cle, conditions=CONDITIONS_ANCIEN)]


def devis_taux_reduit_non_justifie() -> list[dict]:
    """Devis au taux réduit contenant un ouvrage que le référentiel ne permet pas de justifier (règle pour les anomalies)."""
    return rules.lire("devis_taux_reduit_non_justifie")


# ---------------------------------------------------------------- question au référentiel

def ask(question: str) -> dict:
    """Question en langage naturel -> {"reponse": str, "sources": [str], "requetes": [str], ...}.

    Le LLM choisit des outils dans un catalogue fermé (jamais de Cypher libre), le graphe renvoie les faits, et la
    réponse cite le code de la règle ou la référence produit avec sa source catalogue. Détail : graph/ask.py.
    Sans LLM (pas de clé, quota atteint), la réponse reste sourcée : un planificateur par mots-clés prend le relais.
    """
    from graph import ask as moteur   # import tardif : graph.ask utilise les outils de ce module
    return moteur.repondre(question)
