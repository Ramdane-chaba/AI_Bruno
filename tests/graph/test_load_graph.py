"""B2 : lecture typée du référentiel et chargement idempotent dans Neo4j."""
import datetime as dt

import pytest

from graph import db, load_graph
from graph.load_graph import conditions_non_verifiables, etage_min, famille, lire_alias, lire_referentiel, parse_seuil

REF = lire_referentiel()
PRODUITS = {p["ref"]: p for p in REF["produits"]}
REGLES = {r["code"]: r for r in REF["regles_tva"]}
MAJORATIONS = {m["code"]: m for m in REF["majorations"]}
ACCORDS = {a["fournisseur_cle"]: a for a in REF["accords"]}


# ---------------------------------------------------------------- lecture (sans Neo4j)

def test_volumes_du_referentiel():
    assert (len(PRODUITS), len(REGLES), len(MAJORATIONS), len(ACCORDS)) == (14, 6, 3, 5)


@pytest.mark.parametrize("categorie,attendu", [
    ("Fenêtres Alu", "fenetre"), ("Fenêtres PVC", "fenetre"), ("Fenêtres Bois", "fenetre"),
    ("Baies Vitrées", "baie"), ("Portes d'entrée", "porte_entree"), ("Volets Roulants", "volet"),
    ("Agencement sur mesure", "agencement"), ("Eligibilité RGE Baies Coulissantes", "baie"),
    ("Véranda", "autre"),   # catégorie inconnue : on ne la traite pas comme une fenêtre
])
def test_famille(categorie, attendu):
    assert famille(categorie) == attendu


@pytest.mark.parametrize("texte,attendu", [
    ("<= 1.30 W/m²K", ("uw", "<=", 1.30)),
    ("Ud <= 1.40 W/m²K", ("ud", "<=", 1.40)),
    ("Delta R > 0.22 m²K/W", ("delta_r", ">", 0.22)),
])
def test_parse_seuil(texte, attendu):
    s = parse_seuil(texte)
    assert (s["grandeur"], s["operateur"], s["valeur"]) == attendu


@pytest.mark.parametrize("texte", ["Non requis", "Non applicable", "N/A", None])
def test_regle_sans_seuil(texte):
    assert parse_seuil(texte) is None


def test_uw_ud_et_delta_r_sont_distincts():
    fenetre, porte, volet = PRODUITS["KL-FEN-ALU-01"], PRODUITS["KL-PORTE-ALU-03"], PRODUITS["VR-SOLAIRE-BUB-08"]
    assert (fenetre["uw"], fenetre["ud"], fenetre["delta_r"]) == (1.30, None, None)
    assert (porte["uw"], porte["ud"], porte["delta_r"]) == (None, 1.10, None)
    assert (volet["uw"], volet["ud"], volet["delta_r"]) == (None, None, 0.22)   # 0,22 est un ΔR, pas un Uw
    dressing = PRODUITS["AGENC-DRESSING-10"]
    assert dressing["uw"] is None and dressing["ud"] is None and dressing["delta_r"] is None


def test_valeurs_typees():
    p = PRODUITS["KL-BAIE-ALU-02"]
    assert (p["prix_achat_ht"], p["coef_marge"], p["prix_vente_ht"], p["temps_pose_h"], p["uw"]) == (980.0, 1.5, 1470.0, 4.5, 1.40)
    assert p["fournisseur_cle"] == "k-line" and p["source_catalogue"] == "Tarif K-Line 2025 p.78"
    assert REGLES["RGE-FEN-01"]["taux_tva"] == 0.055
    assert REGLES["TVA-RENO-STD-05"]["taux_tva"] == 0.10 and REGLES["TVA-NEUF-AGENC-06"]["taux_tva"] == 0.20


def test_seuils_des_regles():
    assert REGLES["RGE-PORTE-03"]["seuil"] == {"grandeur": "ud", "operateur": "<=", "valeur": 1.40, "unite": "W/m²K"}
    assert REGLES["RGE-VOLET-04"]["seuil"]["operateur"] == ">"
    assert REGLES["TVA-RENO-STD-05"]["seuil"] is None
    assert REGLES["TVA-NEUF-AGENC-06"]["famille"] == "agencement"


def test_sw_non_verifiable_est_signale():
    assert conditions_non_verifiables("... avec Uw <= 1.30 W/m²K et Sw >= 0.3")[0].startswith("Sw >= 0,3")
    assert REGLES["RGE-FEN-01"]["conditions_non_verifiables"] and not REGLES["RGE-BAIE-02"]["conditions_non_verifiables"]


def test_majoration_distincte_de_regle_tva():
    assert set(MAJORATIONS) == {"MAJ-CHNT-DEPOSE-07", "MAJ-CHNT-ACCES-08", "MAJ-CHNT-CENTRE-09"}
    assert not set(MAJORATIONS) & set(REGLES)
    assert all("taux_tva" not in m for m in MAJORATIONS.values())   # le 5,5 % de l'Excel n'est pas chargé
    assert {m["type"]: m["pct"] for m in MAJORATIONS.values()} == {"depose": 0.25, "acces": 0.15, "centre": 0.10}
    assert MAJORATIONS["MAJ-CHNT-ACCES-08"]["etage_min"] == 2 and etage_min("Chantier en hyper-centre") is None


def test_accords_dates_typees():
    assert ACCORDS["millet"]["date_fin"] == dt.date(2026, 6, 30) and ACCORDS["millet"]["actif_declare"] is False
    autres = [a for cle, a in ACCORDS.items() if cle != "millet"]
    assert len(autres) == 4 and all(a["actif_declare"] and a["date_fin"] == dt.date(2026, 12, 31) for a in autres)
    assert ACCORDS["k-line"]["remise_pct"] == 8.0


def test_alias_volet_battant_sans_equivalent():
    alias = {a["alias"]: a for a in lire_alias()}
    assert len(alias) == 16
    assert alias["vbbois"]["ref_produit"] is None and alias["voletbattantbois"]["ref_produit"] is None
    assert alias["fenpvc2v"]["ref_produit"] == "PVC-FEN-CONF-04"


# ---------------------------------------------------------------- chargement (avec Neo4j)

ATTENDU = {"Produit": 14, "RegleTVA": 6, "Majoration": 3, "AccordCadre": 5, "TauxTVA": 3, "SeuilThermique": 4,
           "OuvrageReleve": 16}


def test_chargement(graphe):
    for label, nb in ATTENDU.items():
        assert graphe[label] == nb, label


def test_chargement_idempotent(graphe):
    relations = "MATCH ()-[r]->() RETURN count(r) AS nb"
    avant = (load_graph.compter(), db.lire(relations))
    load_graph.charger()
    assert (load_graph.compter(), db.lire(relations)) == avant


def test_proprietes_dans_le_graphe(graphe):
    l = db.lire("MATCH (p:Produit {ref: $ref})-[:FOURNI_PAR]->(f) RETURN p.uw AS uw, p.delta_r AS delta_r, f.nom AS f",
                ref="VR-SOLAIRE-BUB-08")[0]
    assert l == {"uw": None, "delta_r": 0.22, "f": "Bubendorff"}
    assert db.lire("MATCH (m:Majoration) WHERE m.taux_tva IS NOT NULL OR (m)-[:IMPOSE_TAUX]->() RETURN m") == []
    fin = db.lire("MATCH (:Fournisseur {cle: 'millet'})-[:A_ACCORD]->(a) RETURN a.date_fin AS d")[0]["d"]
    assert fin.to_native() == dt.date(2026, 6, 30)


def test_regles_reliees_a_leurs_categories(graphe):
    l = db.lire("""MATCH (r:RegleTVA)-[:CONCERNE]->(c:Categorie)
                   RETURN r.code AS code, collect(c.nom) AS categories ORDER BY code""")
    liens = {x["code"]: sorted(x["categories"]) for x in l}
    assert liens["RGE-FEN-01"] == ["Fenêtres Alu", "Fenêtres Bois", "Fenêtres PVC"]
    assert liens["RGE-BAIE-02"] == ["Baies Vitrées"] and liens["RGE-VOLET-04"] == ["Volets Roulants"]
    assert "TVA-RENO-STD-05" not in liens


def test_volet_battant_sans_correspondance(graphe):
    assert db.lire("MATCH (o:OuvrageReleve {alias: 'vbbois'}) RETURN exists((o)-[:CORRESPOND_A]->()) AS lie") == [{"lie": False}]
