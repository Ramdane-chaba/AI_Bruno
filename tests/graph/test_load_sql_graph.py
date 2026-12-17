"""B8 : Client, Chantier, Devis et Facture reliés à la connaissance, en lisant la base SQL du lot A."""
import os
from datetime import date

import psycopg
import pytest

from graph import ask, db, load_sql_graph, rules, tools

AUJOURDHUI = date(2026, 12, 16)


def test_identifiant_de_chantier():
    assert load_sql_graph.id_chantier(8, "Les Ponts-de-Cé") == "8:les-ponts-de-ce"


def test_aucune_ecriture_dans_la_base_sql():
    """Le lot B ne fait que lire la base : aucune requête de modification dans le chargeur."""
    for sql in load_sql_graph.SQL.values():
        assert sql.strip().upper().startswith("SELECT")
        assert not any(mot in sql.upper() for mot in ("INSERT", "UPDATE", "DELETE", "ALTER", "DROP", "CREATE"))


def test_volumes(graphe_bruno):
    assert (graphe_bruno["Client"], graphe_bruno["Devis"], graphe_bruno["Facture"], graphe_bruno["Commercial"]) == (12, 103, 6, 1)
    assert graphe_bruno["Chantier"] > 60 and graphe_bruno["Fournisseur"] == 11
    assert graphe_bruno["Produit"] == 14   # le référentiel n'est pas touché


def test_chargement_idempotent(graphe_bruno):
    compte = "MATCH ()-[r]->() RETURN count(r) AS nb"
    avant = db.lire(compte)
    assert load_sql_graph.charger() == graphe_bruno and db.lire(compte) == avant


def test_noeud_disparu_de_la_base_est_retire(graphe_bruno):
    db.ecrire("CREATE (:Devis {id: 'D2026-999-FANTOME'})")
    load_sql_graph.charger()
    assert db.lire("MATCH (d:Devis {id: 'D2026-999-FANTOME'}) RETURN d") == []


def test_chemin_du_client_a_la_regle(graphe_bruno):
    """Gaudin -> devis D2026-045 -> « Baie coulissante alu 240 » -> KL-BAIE-ALU-02 -> RGE-BAIE-02 -> 5,5 %."""
    l = db.lire("""MATCH (c:Client {nom_normalise: 'gaudin'})<-[:POUR_CLIENT]-(d:Devis {id: 'D2026-045'})-[l:CONTIENT]->(o:OuvrageReleve)
                   -[k:CORRESPOND_A]->(p:Produit)-[:ELIGIBLE_A]->(r:RegleTVA)-[:IMPOSE_TAUX]->(t:TauxTVA)
                   WHERE p.ref = 'KL-BAIE-ALU-02'
                   RETURN o.libelle AS ouvrage, l.quantite AS quantite, k.confiance AS confiance, r.code AS regle, t.valeur AS taux""")
    assert l == [{"ouvrage": "Baie coulissante alu 240", "quantite": 2, "confiance": "moyenne", "regle": "RGE-BAIE-02", "taux": 0.055}]


def test_devis_client(graphe_bruno):
    lignes = tools.devis_client("M. et Mme Gaudin")
    assert {l["devis"] for l in lignes} == {"D2026-012", "D2026-042", "D2026-045", "D2026-049", "D2026-057", "D2026-077"}
    volet = next(l for l in lignes if l["ouvrage"] == "Volet battant bois")
    assert volet["ref_produit"] is None and volet["regle_tva"] is None
    assert isinstance(lignes[0]["date_devis"], date)
    assert tools.devis_client("Client Inconnu") == [] and tools.devis_client("") == []


def test_constat_accords_actifs_sur_des_fournisseurs_sans_achat(graphe_bruno):
    """Les 4 accords actifs portent sur des fournisseurs chez qui Bruno n'achète rien ; ses vrais fournisseurs n'ont aucun accord."""
    c = tools.constat_accords(AUJOURDHUI)
    assert c["donnees_achats"] is True
    assert c["accords_actifs_sans_achat"] == c["accords_actifs"] == ["Bubendorff", "Deceuninck", "K-Line", "Somfy / Bubendorff"]
    sans_accord = {s["fournisseur"]: s["nb_factures"] for s in c["fournisseurs_reels_sans_accord"]}
    assert {"FenêtrAlu": 1, "KPRO Menuiseries": 2, "Menuiz'Ouest": 3}.items() <= sans_accord.items()
    assert "4 des 4 accords-cadres actifs" in c["phrase"] and "0 ont un accord actif" in c["phrase"]


def test_aucun_fournisseur_reel_n_a_d_accord(graphe_bruno):
    assert db.lire("""MATCH (f:Fournisseur {fournisseur_reel: true})-[:A_ACCORD]->(a:AccordCadre) RETURN f.nom AS nom""") == []
    for nom in ("KPRO Menuiseries", "FenêtrAlu", "Menuiz'Ouest"):
        a = tools.accord(nom, AUJOURDHUI)
        assert a["actif"] is False and a["alerte"] == f"{nom} : aucun accord-cadre"


def test_constat_visible_dans_la_reponse_et_la_route(graphe_bruno):
    r = ask.repondre("Quel fournisseur n'a plus d'accord actif ?", llm=None, aujourdhui=AUJOURDHUI)
    assert "Constat : Au 16/12/2026, 4 des 4 accords-cadres actifs" in r["reponse"] and "KPRO Menuiseries" in r["reponse"]
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.app.routers import referentiel
    app = FastAPI()
    app.include_router(referentiel.router)
    constat = TestClient(app).get("/referentiel/accords", params={"date": "2026-12-16"}).json()["constat"]
    assert len(constat["accords_actifs_sans_achat"]) == 4 and constat["donnees_achats"] is True


def test_question_sur_les_devis_d_un_client(graphe_bruno):
    r = ask.repondre("Quels sont les devis des Gaudin ?", llm=None, aujourdhui=AUJOURDHUI)
    assert r["faits"][0]["outil"] == "devis_du_client" and "M. et Mme Gaudin : 6 devis" in r["reponse"]
    assert "2 × Baie coulissante alu 240 (rattaché à KL-BAIE-ALU-02, confiance moyenne ; RGE-BAIE-02 : TVA 5,5 %" in r["reponse"]
    assert "Volet battant bois (aucun équivalent au catalogue : taux non justifiable)" in r["reponse"]
    assert "D2026-045 : suivi des devis (base SQL)" in r["sources"]


def test_devis_au_taux_reduit_non_justifie(graphe_bruno):
    """Règle pour les anomalies : mêmes devis que l'alerte du lot A, plus les devis perdus qu'il laisse de côté."""
    trouves = {d["devis"]: d for d in tools.devis_taux_reduit_non_justifie()}
    assert trouves and all(d["taux_tva"] == 0.055 and d["ouvrages_non_justifies"] for d in trouves.values())
    assert trouves["D2026-001"]["ouvrages_non_justifies"] == ["Volet battant bois"]
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        alertes = conn.execute("SELECT type, objet_id FROM alerte WHERE objet_type = 'devis'").fetchall()
    if not alertes:
        pytest.skip("alertes du lot A non calculées")
    lot_a = {objet for type_alerte, objet in alertes if type_alerte == "tva_reduite_produit_non_eligible"}
    assert lot_a <= set(trouves)
    # seule différence : le lot A ne lève pas d'alerte sur un devis perdu, le graphe le liste quand même (avec son statut)
    assert {trouves[d]["statut"] for d in set(trouves) - lot_a} <= {"perdu"}
