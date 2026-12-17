"""Chargement du référentiel dans Neo4j (lot B, tâche B2).

    python -m graph.load_graph

Lit `2-Referentiels-Ateliers-Michel.xlsx` (14 produits, 9 règles, 5 accords) et `etl/produit_alias.csv`
(désignations de Bruno), puis les écrit dans le graphe décrit par `graph/ontology.md`.

Le script est idempotent : tout passe par MERGE sur une clé unique, on peut le relancer sans créer de doublon.
Les fonctions `lire_*` sont pures (aucun accès au graphe) et testées dans tests/graph/.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import openpyxl

from etl.common import ALIAS_CSV, REFERENTIEL_XLSX, norm, norm_fournisseur, parse_date, parse_decimal, parse_montant, parse_pct
from graph import db

CONDITION_LOGEMENT = "logement de plus de 2 ans"
UNITES = {"uw": "W/m²K", "ud": "W/m²K", "delta_r": "m²K/W"}
TYPES_MAJORATION = {"DEPOSE": "depose", "ACCES": "acces", "CENTRE": "centre"}


# ---------------------------------------------------------------- lecture (fonctions pures)

def famille(categorie: object) -> str:
    """Famille d'une catégorie du catalogue ou d'une règle : c'est elle qui relie une règle à ses produits.

    Une catégorie inconnue donne 'autre' : aucune règle RGE ne s'y applique (on ne la traite pas comme une fenêtre).
    """
    n = norm(categorie)
    if "agencement" in n:
        return "agencement"
    if "baie" in n:
        return "baie"
    if "porte" in n and "entr" in n:
        return "porte_entree"
    if "volet" in n:
        return "volet"
    if "fen" in n:
        return "fenetre"
    return "autre"


def grandeur_thermique(fam: str) -> str | None:
    """La colonne Excel « Coef_Uw_Thermique » contient un Uw, un Ud ou un ΔR selon la famille du produit."""
    return {"fenetre": "uw", "baie": "uw", "porte_entree": "ud", "volet": "delta_r"}.get(fam)


def parse_seuil(texte: object) -> dict | None:
    """'<= 1.30 W/m²K' -> uw <= 1.30 ; 'Ud <= 1.40 W/m²K' -> ud ; 'Delta R > 0.22 m²K/W' -> delta_r > 0.22.

    'Non requis', 'Non applicable', 'N/A' -> None (la règle n'a pas de seuil technique).
    """
    m = re.search(r"(ud|delta\s*r)?\s*(<=|>=|<|>)\s*(\d+(?:[.,]\d+)?)", str(texte or ""), re.I)
    if not m:
        return None
    prefixe = (m.group(1) or "").lower().replace(" ", "")
    grandeur = {"ud": "ud", "deltar": "delta_r"}.get(prefixe, "uw")
    return {"grandeur": grandeur, "operateur": m.group(2), "valeur": float(m.group(3).replace(",", ".")),
            "unite": UNITES[grandeur]}


def conditions_non_verifiables(condition: object) -> list[str]:
    """Conditions d'une règle qu'aucune donnée du catalogue ne permet de contrôler (aujourd'hui : le facteur solaire Sw)."""
    m = re.search(r"\bSw\s*(>=|<=|>|<)\s*(\d+(?:[.,]\d+)?)", str(condition or ""))
    if not m:
        return []
    return [f"Sw {m.group(1)} {m.group(2).replace('.', ',')} : aucune valeur Sw dans le catalogue, condition non vérifiée"]


def etage_min(condition: object) -> int | None:
    """« à partir du 2ème étage sans ascenseur » -> 2."""
    m = re.search(r"(\d+)\s*(?:e|eme|er)?\s+etage", norm(condition))
    return int(m.group(1)) if m else None


def _f(v) -> float | None:
    return None if v is None else float(v)


def lire_referentiel(chemin: Path = REFERENTIEL_XLSX) -> dict:
    """-> {"produits": [...], "regles_tva": [...], "majorations": [...], "accords": [...]} avec des valeurs typées."""
    wb = openpyxl.load_workbook(chemin, data_only=True)
    produits, regles_tva, majorations, accords = [], [], [], []

    for r in wb["Grille_Tarifs_Fournisseurs"].iter_rows(min_row=2, values_only=True):
        if not r[0]:
            continue
        ref, cat, fourn, desig, dims, achat, coef, vente, pose_h, taux_h, coef_th, source = r[:12]
        fam = famille(cat)
        cle, nom = norm_fournisseur(fourn) or (norm(fourn), str(fourn))
        p = {"ref": str(ref).strip(), "categorie": str(cat).strip(), "famille": fam,
             "fournisseur_cle": cle, "fournisseur": nom, "designation": desig, "dimensions_std": dims,
             "prix_achat_ht": _f(parse_montant(achat)), "coef_marge": _f(parse_decimal(coef)),
             "prix_vente_ht": _f(parse_montant(vente)), "temps_pose_h": _f(parse_decimal(pose_h)),
             "taux_horaire_ht": _f(parse_montant(taux_h)), "uw": None, "ud": None, "delta_r": None,
             "source_catalogue": source}
        grandeur = grandeur_thermique(fam)
        if grandeur:
            p[grandeur] = _f(parse_decimal(coef_th))
        produits.append(p)

    for r in wb["Regles_RGE_2026"].iter_rows(min_row=2, values_only=True):
        if not r[0]:
            continue
        code, cat, cond, seuil, tva, majo, mention, source = r[:8]
        code = str(code).strip()
        commun = {"code": code, "categorie_regle": cat, "condition": cond, "mention": mention, "source": source}
        if code.startswith("MAJ-"):
            # le « taux de TVA » de 5,5 % porté par ces lignes n'a pas de sens : il n'est pas chargé
            type_maj = next((t for cle, t in TYPES_MAJORATION.items() if cle in code), "autre")
            majorations.append({**commun, "type": type_maj, "pct": _f(parse_pct(majo)),
                                "etage_min": etage_min(cond) if type_maj == "acces" else None})
        else:
            fam = famille(cat)
            if fam == "autre" and "agencement" in norm(cond):
                fam = "agencement"
            regles_tva.append({**commun, "seuil_texte": seuil, "taux_tva": _f(parse_pct(tva)), "famille": fam,
                               "seuil": parse_seuil(seuil),
                               "conditions_non_verifiables": conditions_non_verifiables(cond)})

    for r in wb["Accords_Fournisseurs"].iter_rows(min_row=2, values_only=True):
        if not r[0]:
            continue
        fourn, actif, remise, fin, note = r[:5]
        cle, nom = norm_fournisseur(fourn) or (norm(fourn), str(fourn))
        accords.append({"id": f"ACC-{cle}", "fournisseur_cle": cle, "fournisseur": nom,
                        "actif_declare": str(actif).strip().lower() == "oui",
                        "remise_pct": _f(parse_decimal(remise)), "date_fin": parse_date(fin), "note": note})

    return {"produits": produits, "regles_tva": regles_tva, "majorations": majorations, "accords": accords}


def lire_alias(chemin: Path = ALIAS_CSV) -> list[dict]:
    """Désignations de Bruno -> référence du catalogue (ou None quand il n'y a aucun équivalent)."""
    with open(chemin, encoding="utf-8", newline="") as f:
        return [{"alias": l["alias"], "libelle": l["alias_brut"], "ref_produit": l["ref_produit"].strip() or None,
                 "categorie": l["categorie"], "confiance": l["confiance"], "justification": l["justification"]}
                for l in csv.DictReader(f)]


# ---------------------------------------------------------------- écriture dans le graphe

CONTRAINTES = {
    "Produit": "ref", "Categorie": "nom", "Fournisseur": "cle", "AccordCadre": "id", "RegleTVA": "code",
    "Majoration": "code", "TauxTVA": "valeur", "SeuilThermique": "id", "MentionObligatoire": "texte",
    "SourceReglementaire": "nom", "OuvrageReleve": "alias",
}

CHARGER_PRODUITS = """
UNWIND $produits AS p
MERGE (prod:Produit {ref: p.ref})
SET prod.designation = p.designation, prod.dimensions_std = p.dimensions_std, prod.prix_achat_ht = p.prix_achat_ht,
    prod.coef_marge = p.coef_marge, prod.prix_vente_ht = p.prix_vente_ht, prod.temps_pose_h = p.temps_pose_h,
    prod.taux_horaire_ht = p.taux_horaire_ht, prod.uw = p.uw, prod.ud = p.ud, prod.delta_r = p.delta_r,
    prod.source_catalogue = p.source_catalogue
MERGE (c:Categorie {nom: p.categorie}) SET c.famille = p.famille
MERGE (f:Fournisseur {cle: p.fournisseur_cle}) SET f.nom = p.fournisseur, f.dans_referentiel = true
WITH prod, c, f
OPTIONAL MATCH (prod)-[ancien:DANS_CATEGORIE|FOURNI_PAR]->() DELETE ancien
WITH DISTINCT prod, c, f
MERGE (prod)-[:DANS_CATEGORIE]->(c)
MERGE (prod)-[:FOURNI_PAR]->(f)
"""

CHARGER_REGLES_TVA = """
UNWIND $regles AS r
MERGE (regle:RegleTVA {code: r.code})
SET regle.categorie_regle = r.categorie_regle, regle.condition = r.condition, regle.seuil_texte = r.seuil_texte,
    regle.famille = r.famille, regle.conditions_non_verifiables = r.conditions_non_verifiables
WITH regle, r
OPTIONAL MATCH (regle)-[ancien:IMPOSE_TAUX|EXIGE_SEUIL|CONCERNE|EXIGE_MENTION|SOURCEE_PAR]->() DELETE ancien
WITH DISTINCT regle, r
MERGE (t:TauxTVA {valeur: r.taux_tva}) SET t.libelle = r.libelle_taux
MERGE (regle)-[:IMPOSE_TAUX]->(t)
MERGE (m:MentionObligatoire {texte: r.mention}) MERGE (regle)-[:EXIGE_MENTION]->(m)
MERGE (s:SourceReglementaire {nom: r.source}) MERGE (regle)-[:SOURCEE_PAR]->(s)
FOREACH (seuil IN CASE WHEN r.seuil IS NULL THEN [] ELSE [r.seuil] END |
    MERGE (st:SeuilThermique {id: r.code + ':' + seuil.grandeur})
    SET st.grandeur = seuil.grandeur, st.operateur = seuil.operateur, st.valeur = seuil.valeur, st.unite = seuil.unite
    MERGE (regle)-[:EXIGE_SEUIL]->(st))
WITH regle, r
MATCH (c:Categorie {famille: r.famille})
MERGE (regle)-[:CONCERNE]->(c)
"""

CHARGER_MAJORATIONS = """
UNWIND $majorations AS m
MERGE (maj:Majoration {code: m.code})
SET maj.categorie_regle = m.categorie_regle, maj.condition = m.condition, maj.type = m.type, maj.pct = m.pct,
    maj.etage_min = m.etage_min
REMOVE maj.taux_tva
WITH maj, m
OPTIONAL MATCH (maj)-[ancien:EXIGE_MENTION|SOURCEE_PAR]->() DELETE ancien
WITH DISTINCT maj, m
MERGE (me:MentionObligatoire {texte: m.mention}) MERGE (maj)-[:EXIGE_MENTION]->(me)
MERGE (s:SourceReglementaire {nom: m.source}) MERGE (maj)-[:SOURCEE_PAR]->(s)
"""

CHARGER_ACCORDS = """
UNWIND $accords AS a
MERGE (f:Fournisseur {cle: a.fournisseur_cle})
ON CREATE SET f.nom = a.fournisseur
SET f.dans_referentiel = true
MERGE (acc:AccordCadre {id: a.id})
SET acc.actif_declare = a.actif_declare, acc.remise_pct = a.remise_pct, acc.date_fin = a.date_fin, acc.note = a.note
MERGE (f)-[:A_ACCORD]->(acc)
"""

CHARGER_ALIAS = """
UNWIND $alias AS a
MERGE (o:OuvrageReleve {alias: a.alias})
SET o.libelle = a.libelle, o.categorie = a.categorie, o.confiance = a.confiance, o.justification = a.justification
WITH o, a
OPTIONAL MATCH (o)-[ancien:CORRESPOND_A]->() DELETE ancien
WITH DISTINCT o, a
MATCH (p:Produit {ref: a.ref_produit})
MERGE (o)-[c:CORRESPOND_A]->(p)
SET c.confiance = a.confiance, c.justification = a.justification
"""

COMPTER = """
MATCH (n) UNWIND labels(n) AS label
RETURN label, count(*) AS nb ORDER BY label
"""


def libelle_taux(taux: float) -> str:
    """0.055 -> '5,5 %' ; 0.1 -> '10 %'."""
    return f"{taux * 100:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " %"


def charger(referentiel: dict | None = None, alias: list[dict] | None = None) -> dict[str, int]:
    """Écrit le référentiel et les alias dans le graphe. Renvoie le nombre de nœuds par label."""
    ref = referentiel if referentiel is not None else lire_referentiel()
    alias = alias if alias is not None else lire_alias()
    regles = [{**r, "libelle_taux": libelle_taux(r["taux_tva"])} for r in ref["regles_tva"]]
    with db.driver().session() as session:
        for label, cle in CONTRAINTES.items():
            session.run(f"CREATE CONSTRAINT {label.lower()}_{cle} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{cle} IS UNIQUE").consume()
        with session.begin_transaction() as tx:
            tx.run(CHARGER_PRODUITS, produits=ref["produits"]).consume()
            tx.run(CHARGER_REGLES_TVA, regles=regles).consume()
            tx.run(CHARGER_MAJORATIONS, majorations=ref["majorations"]).consume()
            tx.run(CHARGER_ACCORDS, accords=ref["accords"]).consume()
            tx.run(CHARGER_ALIAS, alias=alias).consume()
            tx.commit()
    return compter()


def compter() -> dict[str, int]:
    return {l["label"]: l["nb"] for l in db.lire(COMPTER)}


def main() -> None:
    from graph import gestion, rules
    comptes = charger()
    rejouees = gestion.rejouer()   # les modifications de Bruno survivent au rechargement de l'Excel
    appliquees = rules.appliquer()
    for label, nb in comptes.items():
        print(f"{label:22s} {nb}")
    print(f"règles appliquées : {len(appliquees)} ({', '.join(appliquees)})")
    print(f"modifications du journal rejouées : {rejouees}")
    incoherences = rules.lire("controle_une_regle_par_cas")
    if incoherences:
        raise SystemExit(f"produits sans règle de TVA unique : {incoherences}")


if __name__ == "__main__":
    main()
