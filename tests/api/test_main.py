"""C0 : squelette de l'API (santé, CORS, routeurs montés, dépendance SQL substituée)."""
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from api.app import db
from api.app.main import app
from api.app.routers import _sql_lot_a
from api.app.services import llm

client = TestClient(app)


def test_health_repond_toujours():
    r = client.get("/health")
    assert r.status_code == 200
    corps = r.json()
    assert corps["statut"] == "ok"
    assert isinstance(corps["base"], bool) and isinstance(corps["graphe"], bool)


def test_routes_des_trois_lots_montees():
    chemins = set(app.openapi()["paths"])
    for chemin in ("/health", "/dashboard", "/alertes", "/devis", "/devis/{devis_id}", "/referentiel/ask"):
        assert chemin in chemins


def test_connexion_sql_du_lot_a_remplacee():
    assert app.dependency_overrides[_sql_lot_a.get_conn] is db.get_conn


def test_cors_autorise_le_front_local():
    r = client.options("/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_base_absente_donne_503(monkeypatch):
    def refuse():
        raise db.BaseIndisponible("DATABASE_URL absent du .env")
    monkeypatch.setattr(db, "connecter", refuse)
    r = client.get("/devis")
    assert r.status_code == 503 and "DATABASE_URL" in r.json()["detail"]


@pytest.mark.skipif(not db.disponible(), reason="PostgreSQL non lancé ou non chargé")
def test_devis_lus_par_la_connexion_du_lot_c():
    r = client.get("/devis", params={"statut": "signe"})
    assert r.status_code == 200 and len(r.json()) == 30


# ---------------------------------------------------------------- services/llm.py

class Exemple(BaseModel):
    reference: str
    quantite: int


def _faux_groq(contenu: str) -> httpx.Client:
    def repondre(requete: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": contenu}}]})
    return httpx.Client(transport=httpx.MockTransport(repondre))


@pytest.fixture
def cle_factice(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_API_KEY", "cle-de-test")
    monkeypatch.setattr("etl.vision.load_dotenv", lambda *a, **k: None)


def test_complete_json_valide_le_schema(cle_factice):
    r = llm.complete_json("système", "notes", Exemple, client=_faux_groq('```json\n{"reference": "FEN-PVC-2V", "quantite": 2}\n```'))
    assert r == {"reference": "FEN-PVC-2V", "quantite": 2}


def test_complete_json_hors_schema(cle_factice):
    with pytest.raises(llm.ReponseInvalide) as e:
        llm.complete_json("système", "notes", Exemple, client=_faux_groq('{"reference": "X", "quantite": "beaucoup"}'))
    assert "quantite" in str(e.value) and e.value.brut == {"reference": "X", "quantite": "beaucoup"}


def test_sans_cle_message_clair(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setattr("etl.vision.load_dotenv", lambda *a, **k: None)
    with pytest.raises(llm.LLMIndisponible, match="LLM_API_KEY"):
        llm.complete_json("s", "u")
    assert llm.modele().startswith("aucun")
