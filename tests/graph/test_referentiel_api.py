"""B5 : routes /referentiel (lecture). L'application de test ne monte que ce routeur."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.app.routers import referentiel
from graph import ask, tools


@pytest.fixture(scope="module")
def client(graphe):
    app = FastAPI()
    app.include_router(referentiel.router)
    return TestClient(app)


def test_produits(client):
    r = client.get("/referentiel/produits").json()
    assert r["total"] == 14
    volet = next(p for p in r["produits"] if p["ref"] == "VR-SOLAIRE-BUB-08")
    assert (volet["uw"], volet["delta_r"], volet["regle_tva"], volet["taux_tva"]) == (None, 0.22, "TVA-RENO-STD-05", 0.10)
    assert all(p["source_catalogue"] for p in r["produits"])


def test_produits_filtres(client):
    assert client.get("/referentiel/produits", params={"famille": "baie"}).json()["total"] == 2
    assert client.get("/referentiel/produits", params={"fournisseur": "k-line"}).json()["total"] == 4
    assert client.get("/referentiel/produits", params={"famille": "veranda"}).status_code == 422


def test_regles_tva_et_majorations_distinctes(client):
    r = client.get("/referentiel/regles").json()
    assert r["total"] == 9
    tva = [x for x in r["regles"] if x["type"] == "tva"]
    maj = [x for x in r["regles"] if x["type"] == "majoration"]
    assert (len(tva), len(maj)) == (6, 3)
    assert all("taux_tva" not in m and m["majoration_pct"] for m in maj)
    porte = next(x for x in tva if x["code"] == "RGE-PORTE-03")
    assert (porte["grandeur"], porte["operateur"], porte["seuil"], porte["taux_tva"]) == ("ud", "<=", 1.40, 0.055)
    assert client.get("/referentiel/regles", params={"type": "majoration"}).json()["total"] == 3


def test_accords_selon_la_date(client):
    avant = client.get("/referentiel/accords", params={"date": "2026-12-16"}).json()
    apres = client.get("/referentiel/accords", params={"date": "2027-01-01"}).json()
    assert (avant["total"], avant["actifs"], apres["actifs"]) == (5, 4, 0)
    assert {a["fournisseur"]: a["date_fin"] for a in avant["accords"]}["Millet Portes & Fenêtres"] == "2026-06-30"


def test_ask(client, monkeypatch):
    monkeypatch.setattr(tools, "ask", lambda question: ask.repondre(question, llm=None))
    r = client.post("/referentiel/ask", json={"question": "Le volet solaire Bubendorff est-il éligible à 5,5 % ?"})
    assert r.status_code == 200
    corps = r.json()
    assert {"reponse", "sources", "requetes"} <= set(corps)
    assert "TVA-RENO-STD-05" in corps["reponse"] and "VR-SOLAIRE-BUB-08 : Tarif Bubendorff Solaire 2025" in corps["sources"]


@pytest.mark.parametrize("corps", [{}, {"question": ""}, {"question": "x" * 501}])
def test_ask_question_invalide(client, corps):
    assert client.post("/referentiel/ask", json=corps).status_code == 422


def test_graphe_indisponible_donne_503(client, monkeypatch):
    from graph.db import GrapheIndisponible

    def en_panne(*a, **k):
        raise GrapheIndisponible("le graphe Neo4j ne répond pas")
    monkeypatch.setattr(referentiel.rules, "lire", en_panne)
    assert client.get("/referentiel/produits").status_code == 503
