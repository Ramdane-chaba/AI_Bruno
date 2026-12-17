"""B7 (bonus) : gestion du référentiel. Chaque test remet le graphe dans son état d'origine."""
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.app.routers import referentiel
from graph import db, gestion, load_graph, rules, tools

JETON = {"X-Jeton-Referentiel": "jeton-de-test"}


@pytest.fixture
def graphe_propre(graphe):
    """Donne le graphe, puis efface le journal et recharge le référentiel d'origine après le test."""
    yield graphe
    db.ecrire("MATCH (m:Modification) DETACH DELETE m")
    load_graph.charger()
    rules.appliquer()


@pytest.fixture
def client(graphe_propre, monkeypatch):
    monkeypatch.setenv("REFERENTIEL_JETON", "jeton-de-test")
    app = FastAPI()
    app.include_router(referentiel.router)
    return TestClient(app)


# ---------------------------------------------------------------- contrôles (sans Neo4j)

@pytest.mark.parametrize("changements,famille", [
    ({}, "fenetre"),
    ({"ref": "AUTRE"}, "fenetre"),                 # la référence n'est pas modifiable
    ({"prix_achat_ht": -5}, "fenetre"),
    ({"prix_achat_ht": "420"}, "fenetre"),
    ({"coef_marge": 0.8}, "fenetre"),               # vente à perte
    ({"uw": 0.9}, "volet"),                         # un volet se caractérise par delta_r
    ({"delta_r": 0.3}, "fenetre"),
    ({"uw": 1.2}, "agencement"),                    # pas de grandeur thermique pour un dressing
    ({"uw": 130}, "fenetre"),                       # 1,30 saisi sans virgule
    ({"designation": "  "}, "fenetre"),
])
def test_modification_de_produit_refusee(changements, famille):
    with pytest.raises(gestion.ModificationRefusee):
        gestion.controler_produit(changements, famille)


def test_modification_de_produit_acceptee():
    assert gestion.controler_produit({"delta_r": 0.23, "prix_achat_ht": 365}, "volet") == {"delta_r": 0.23, "prix_achat_ht": 365.0}
    assert gestion.controler_produit({"ud": 1.2}, "porte_entree") == {"ud": 1.2}


@pytest.mark.parametrize("changements", [{}, {"remise_pct": 120}, {"remise_pct": -1}, {"actif_declare": "oui"},
                                         {"date_fin": "31/12/2027"}, {"fournisseur": "Autre"}])
def test_modification_d_accord_refusee(changements):
    with pytest.raises(gestion.ModificationRefusee):
        gestion.controler_accord(changements)


def test_date_d_accord_acceptee_en_iso():
    assert gestion.controler_accord({"date_fin": "2027-06-30", "remise_pct": 7}) == {"date_fin": date(2027, 6, 30), "remise_pct": 7.0}


def test_prix_incoherent_signale_sans_etre_corrige():
    coherent = {"prix_achat_ht": 420.0, "coef_marge": 1.45, "prix_vente_ht": 609.0}
    assert gestion.avertissements_prix(coherent) == []
    assert "609.00" in gestion.avertissements_prix({**coherent, "prix_achat_ht": 450.0})[0]


# ---------------------------------------------------------------- écriture (avec Neo4j)

def test_ecriture_desactivee_par_defaut(graphe_propre, monkeypatch):
    monkeypatch.delenv("REFERENTIEL_JETON", raising=False)
    app = FastAPI()
    app.include_router(referentiel.router)
    r = TestClient(app).put("/referentiel/produits/VR-SOLAIRE-BUB-08", json={"delta_r": 0.23}, headers=JETON)
    assert r.status_code == 403 and tools.produit("VR-SOLAIRE-BUB-08")["delta_r"] == 0.22


def test_jeton_absent_ou_faux(client):
    assert client.put("/referentiel/produits/VR-SOLAIRE-BUB-08", json={"delta_r": 0.23}).status_code == 403
    faux = {"X-Jeton-Referentiel": "autre"}
    assert client.put("/referentiel/accords/millet", json={"actif_declare": True}, headers=faux).status_code == 403
    assert tools.produit("VR-SOLAIRE-BUB-08")["delta_r"] == 0.22


def test_modifier_le_delta_r_change_l_eligibilite(client):
    """Bruno corrige le ΔR du volet solaire : il devient éligible, sans toucher au code, et c'est tracé."""
    r = client.put("/referentiel/produits/VR-SOLAIRE-BUB-08", json={"delta_r": 0.23, "auteur": "Bruno"}, headers=JETON)
    assert r.status_code == 200
    corps = r.json()
    assert corps["tva_logement_plus_2_ans"] == {
        "avant": {"regle": "TVA-RENO-STD-05", "taux": 0.10},
        "apres": {"regle": "RGE-VOLET-04", "taux": 0.055, "raison": "ΔR 0,23 > 0,22 : vérifié"}, "change": True}
    assert corps["modifications"] == [{"champ": "delta_r", "avant": "0.22", "apres": "0.23"}]
    journal = client.get("/referentiel/modifications").json()
    assert journal["total"] == 1 and journal["modifications"][0]["objet_id"] == "VR-SOLAIRE-BUB-08"
    assert journal["modifications"][0]["auteur"] == "Bruno"


def test_la_modification_survit_au_rechargement_de_l_excel(client):
    client.put("/referentiel/produits/VR-SOLAIRE-BUB-08", json={"delta_r": 0.23}, headers=JETON)
    load_graph.charger()                      # l'Excel remet 0,22
    assert tools.produit("VR-SOLAIRE-BUB-08")["delta_r"] == 0.22
    assert gestion.rejouer() == 1             # le journal remet 0,23
    assert tools.eligibilite_tva("VR-SOLAIRE-BUB-08", True)["regle"] == "RGE-VOLET-04"


@pytest.mark.parametrize("ref,corps,statut", [
    ("INCONNU-99", {"prix_achat_ht": 100}, 404),
    ("VR-SOLAIRE-BUB-08", {"uw": 1.1}, 422),             # mauvaise grandeur pour un volet
    ("VR-SOLAIRE-BUB-08", {"prix_achat_ht": -1}, 422),
    ("VR-SOLAIRE-BUB-08", {"taux_tva": 0.055}, 422),     # on ne fixe pas un taux à la main : il découle des règles
    ("VR-SOLAIRE-BUB-08", {}, 422),
])
def test_modification_invalide_sans_effet(client, ref, corps, statut):
    assert client.put(f"/referentiel/produits/{ref}", json=corps, headers=JETON).status_code == statut
    assert client.get("/referentiel/modifications").json()["total"] == 0


def test_prix_modifie_avec_avertissement(client):
    corps = client.put("/referentiel/produits/KL-FEN-ALU-01", json={"prix_achat_ht": 450}, headers=JETON).json()
    assert corps["produit"]["prix_achat_ht"] == 450.0 and corps["produit"]["prix_vente_ht"] == 609.0   # rien n'est recalculé
    assert len(corps["avertissements"]) == 1 and not corps["tva_logement_plus_2_ans"]["change"]


def test_modifier_un_accord(client):
    r = client.put("/referentiel/accords/Millet Portes & Fenêtres",
                   json={"actif_declare": True, "remise_pct": 4, "date_fin": "2027-06-30"}, headers=JETON)
    assert r.status_code == 200 and len(r.json()["modifications"]) == 3
    a = tools.accord("Millet Portes & Fenêtres", date(2026, 12, 16))
    assert (a["actif"], a["remise_pct"], a["date_fin"]) == (True, 4.0, date(2027, 6, 30))
    assert client.put("/referentiel/accords/KPRO Menuiseries", json={"remise_pct": 5}, headers=JETON).status_code == 404
