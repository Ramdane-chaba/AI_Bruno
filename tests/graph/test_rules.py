"""B3 : règles explicites de graph/rules.cypher (éligibilité TVA, accords par date, majorations)."""
import datetime as dt
import re

import pytest

from graph import db, rules

RELATIONS = """MATCH (p:Produit {ref: $ref})-[e:ELIGIBLE_A|SOUMIS_A]->(r:RegleTVA)-[:IMPOSE_TAUX]->(t)
               WHERE e.condition IN $conditions RETURN type(e) AS relation, r.code AS regle, t.valeur AS taux"""
ANCIEN = ["logement de plus de 2 ans", "toujours"]
RECENT = ["logement de moins de 2 ans", "toujours"]


def test_blocs_nommes_et_types():
    blocs = rules.blocs()
    assert {"produit_eligible_au_taux_reduit", "tva_du_produit", "accord_a_la_date", "majorations_applicables"} <= set(blocs)
    assert rules.requete("tva_du_produit").startswith("MATCH")
    with pytest.raises(ValueError):
        rules.requete("produit_eligible_au_taux_reduit")   # une règle d'écriture ne s'appelle pas comme une lecture


def test_aucun_seuil_ni_taux_en_dur_dans_les_regles():
    cypher = "\n".join(b["cypher"] for b in rules.blocs().values())
    assert not re.search(r"\d+\.\d+", cypher), "les seuils, taux et pourcentages viennent du graphe, pas du Cypher"
    for code in ("RGE-", "TVA-", "MAJ-"):
        assert code not in cypher


@pytest.mark.parametrize("ref,regle,taux,relation", [
    ("KL-FEN-ALU-01", "RGE-FEN-01", 0.055, "ELIGIBLE_A"),        # Uw 1,30 <= 1,30 : la borne est incluse
    ("KL-BAIE-ALU-02", "RGE-BAIE-02", 0.055, "ELIGIBLE_A"),      # Uw 1,40 <= 1,40
    ("KL-BAIE-GALAND-14", "RGE-BAIE-02", 0.055, "ELIGIBLE_A"),   # Uw 1,40 <= 1,40
    ("KL-PORTE-ALU-03", "RGE-PORTE-03", 0.055, "ELIGIBLE_A"),    # Ud 1,10 <= 1,40
    ("PVC-PORTE-FEN-05", "RGE-FEN-01", 0.055, "ELIGIBLE_A"),     # une porte-fenêtre est une fenêtre, pas une porte d'entrée
    ("VR-ELEC-SOMFY-09", "RGE-VOLET-04", 0.055, "ELIGIBLE_A"),   # ΔR 0,25 > 0,22
    ("VR-SOLAIRE-BUB-08", "TVA-RENO-STD-05", 0.10, "SOUMIS_A"),  # ΔR 0,22 n'est PAS > 0,22
    ("AGENC-DRESSING-10", "TVA-NEUF-AGENC-06", 0.20, "SOUMIS_A"),
    ("AGENC-BIBLIO-12", "TVA-NEUF-AGENC-06", 0.20, "SOUMIS_A"),
])
def test_regle_pour_un_logement_ancien(graphe, ref, regle, taux, relation):
    assert db.lire(RELATIONS, ref=ref, conditions=ANCIEN) == [{"relation": relation, "regle": regle, "taux": taux}]


@pytest.mark.parametrize("ref", ["KL-FEN-ALU-01", "VR-ELEC-SOMFY-09", "AGENC-DRESSING-10"])
def test_logement_recent_au_taux_normal(graphe, ref):
    assert db.lire(RELATIONS, ref=ref, conditions=RECENT) == [{"relation": "SOUMIS_A", "regle": "TVA-NEUF-AGENC-06", "taux": 0.20}]


def test_volet_solaire_ecarte_avec_son_motif(graphe):
    l = db.lire("""MATCH (:Produit {ref: 'VR-SOLAIRE-BUB-08'})-[n:NON_ELIGIBLE_A]->(r)
                   RETURN r.code AS regle, n.grandeur AS g, n.valeur AS v, n.operateur AS op, n.seuil AS seuil, n.motif AS motif""")
    assert l == [{"regle": "RGE-VOLET-04", "g": "delta_r", "v": 0.22, "op": ">", "seuil": 0.22, "motif": "seuil thermique non respecté"}]


def test_chaque_produit_a_une_seule_regle_par_cas(graphe):
    assert rules.lire("controle_une_regle_par_cas") == []


def test_regles_idempotentes(graphe):
    compte = "MATCH ()-[r:ELIGIBLE_A|NON_ELIGIBLE_A|SOUMIS_A|COUVERT_PAR]->() RETURN type(r) AS t, count(*) AS nb ORDER BY t"
    avant = db.lire(compte)
    rules.appliquer()
    assert db.lire(compte) == avant
    assert {l["t"]: l["nb"] for l in avant} == {"ELIGIBLE_A": 11, "NON_ELIGIBLE_A": 1, "SOUMIS_A": 15, "COUVERT_PAR": 10}


def test_la_conclusion_suit_la_donnee(graphe):
    """Si le ΔR du volet solaire passait à 0,23 dans le référentiel, il deviendrait éligible sans toucher au code."""
    modifier = "MATCH (p:Produit {ref: 'VR-SOLAIRE-BUB-08'}) SET p.delta_r = $v"
    try:
        db.ecrire(modifier, v=0.23)
        rules.appliquer()
        assert db.lire(RELATIONS, ref="VR-SOLAIRE-BUB-08", conditions=ANCIEN)[0]["regle"] == "RGE-VOLET-04"
    finally:
        db.ecrire(modifier, v=0.22)
        rules.appliquer()
    assert db.lire(RELATIONS, ref="VR-SOLAIRE-BUB-08", conditions=ANCIEN)[0]["regle"] == "TVA-RENO-STD-05"


# ---------------------------------------------------------------- accords : actifs selon la date

@pytest.mark.parametrize("cle,date,actif,jours", [
    ("k-line", dt.date(2026, 12, 16), True, 15),
    ("k-line", dt.date(2026, 12, 31), True, 0),       # le dernier jour compte
    ("k-line", dt.date(2027, 1, 1), False, -1),       # encore « Oui » dans l'Excel, mais expiré
    ("millet", dt.date(2026, 6, 30), False, 0),       # date encore valable, mais accord déclaré inactif
    ("millet", dt.date(2026, 12, 16), False, -169),
])
def test_accord_actif_selon_la_date(graphe, cle, date, actif, jours):
    l = rules.lire("accord_a_la_date", cle=cle, date=date)[0]
    assert (l["actif"], l["jours_restants"]) == (actif, jours)


def test_quatre_accords_actifs_puis_aucun(graphe):
    actifs = lambda d: sorted(a["cle"] for a in rules.lire("accords_a_la_date", date=d) if a["actif"])
    assert actifs(dt.date(2026, 12, 16)) == ["bubendorff", "deceuninck", "k-line", "somfy-bubendorff"]
    assert actifs(dt.date(2027, 1, 1)) == []


def test_fournisseur_sans_accord(graphe):
    l = rules.lire("accord_a_la_date", cle="atelier-michel", date=dt.date(2026, 12, 16))[0]
    assert l["accord"] is None and l["actif"] is False and l["fabrication_interne"] is True


# ---------------------------------------------------------------- majorations

@pytest.mark.parametrize("params,attendu", [
    (dict(depose_totale=False, etage=0, sans_ascenseur=False, hyper_centre=False), {}),
    (dict(depose_totale=True, etage=0, sans_ascenseur=False, hyper_centre=False), {"MAJ-CHNT-DEPOSE-07": 0.25}),
    (dict(depose_totale=False, etage=2, sans_ascenseur=True, hyper_centre=False), {"MAJ-CHNT-ACCES-08": 0.15}),
    (dict(depose_totale=False, etage=1, sans_ascenseur=True, hyper_centre=False), {}),    # 1er étage : pas de majoration
    (dict(depose_totale=False, etage=3, sans_ascenseur=False, hyper_centre=False), {}),   # il y a un ascenseur
    (dict(depose_totale=False, etage=None, sans_ascenseur=True, hyper_centre=False), {}),  # étage inconnu : on n'invente pas
    (dict(depose_totale=True, etage=4, sans_ascenseur=True, hyper_centre=True),
     {"MAJ-CHNT-DEPOSE-07": 0.25, "MAJ-CHNT-ACCES-08": 0.15, "MAJ-CHNT-CENTRE-09": 0.10}),
])
def test_majorations_applicables(graphe, params, attendu):
    assert {m["code"]: m["pct"] for m in rules.lire("majorations_applicables", **params)} == attendu
