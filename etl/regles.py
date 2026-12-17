"""Éligibilité TVA d'un produit : STUB du lot A en attendant `graph/tools.py` (lot B).

Même signature que `graph.tools.eligibilite_tva(ref, logement_plus_2_ans)`, calculée ici à partir des tables
SQL `produit` et `regle` (copie du référentiel). Reprend la logique du nœud n8n « Calculer la fiche »,
avec la correction du défaut n°3 : pour les volets, on compare le ΔR (colonne `delta_r`), strictement > 0,22.

Dès que le lot B livre `graph.tools`, `charger_contexte` et `eligibilite_tva` doivent déléguer au graphe.
"""
from __future__ import annotations

from decimal import Decimal


def charger_contexte(cur) -> tuple[dict, dict]:
    cur.execute("SELECT ref, categorie, uw, delta_r FROM produit")
    produits = {r[0]: {"categorie": r[1], "uw": r[2], "delta_r": r[3]} for r in cur.fetchall()}
    cur.execute("SELECT code, taux_tva, mention, source FROM regle WHERE type_regle = 'tva'")
    regles = {r[0]: {"taux": r[1], "mention": r[2], "source": r[3]} for r in cur.fetchall()}
    return produits, regles


def eligibilite_tva(ref: str | None, logement_plus_2_ans: bool | None, produits: dict, regles: dict) -> dict:
    """-> {"taux", "regle", "mention", "source", "raison", "eligible_reduit"}.

    logement_plus_2_ans=None : on suppose oui (cas général de Bruno) et on le dit dans la raison.
    ref=None (produit hors référentiel) : taux réduit non justifiable.
    """
    if ref is None or ref not in produits:
        return {"taux": None, "regle": None, "mention": None, "source": None, "eligible_reduit": False,
                "raison": "produit hors référentiel : éligibilité non justifiable"}
    p = produits[ref]
    cat = (p["categorie"] or "").lower()
    hyp = " (âge du logement supposé > 2 ans)" if logement_plus_2_ans is None else ""

    def res(code: str, raison: str) -> dict:
        r = regles[code]
        return {"taux": r["taux"], "regle": code, "mention": r["mention"], "source": r["source"],
                "eligible_reduit": r["taux"] == Decimal("0.055"), "raison": raison + hyp}

    if "agencement" in cat:
        return res("TVA-NEUF-AGENC-06", "agencement mobilier : taux normal")
    if logement_plus_2_ans is False:
        return res("TVA-NEUF-AGENC-06", "logement de moins de 2 ans : taux normal")
    uw, dr = p["uw"], p["delta_r"]
    if "baie" in cat:
        ok, code, seuil = uw is not None and uw <= Decimal("1.40"), "RGE-BAIE-02", f"Uw {uw} ≤ 1,40"
    elif "porte" in cat and "entr" in cat:
        ok, code, seuil = uw is not None and uw <= Decimal("1.40"), "RGE-PORTE-03", f"Ud {uw} ≤ 1,40"
    elif "volet" in cat:
        ok, code, seuil = dr is not None and dr > Decimal("0.22"), "RGE-VOLET-04", f"ΔR {dr} > 0,22"
    else:
        ok, code, seuil = uw is not None and uw <= Decimal("1.30"), "RGE-FEN-01", f"Uw {uw} ≤ 1,30"
    if ok:
        return res(code, f"{seuil} : vérifié")
    return res("TVA-RENO-STD-05", f"{seuil} : non vérifié, taux rénovation")
