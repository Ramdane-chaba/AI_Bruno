"""Tests de l'appel LLM vision (sans réseau : transport HTTP simulé)."""
import json

import httpx
import pytest

from etl import vision
from etl.common import FACTURES_DIR

IMAGE = sorted(FACTURES_DIR.glob("*.jpg"))[0]


@pytest.fixture
def groq_env(monkeypatch):
    monkeypatch.setattr(vision, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_MODEL", "")
    monkeypatch.setenv("LLM_API_KEY", "gsk_test")


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_groq_requete_et_reponse(groq_env):
    vu = {}

    def handler(req: httpx.Request):
        vu["url"], vu["auth"], vu["body"] = str(req.url), req.headers["Authorization"], json.loads(req.content)
        contenu = '```json\n{"numero": "FA4288", "lignes": []}\n```'
        return httpx.Response(200, json={"choices": [{"message": {"content": contenu}}]})

    r = vision.vision_json(IMAGE, "consigne", client=_client(handler))
    assert r == {"numero": "FA4288", "lignes": []}
    assert vu["url"] == vision.GROQ_URL and vu["auth"] == "Bearer gsk_test"
    assert vu["body"]["model"] == vision.MODELES_PAR_DEFAUT["groq"]
    image = vu["body"]["messages"][0]["content"][1]["image_url"]["url"]
    assert image.startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("code,motif", [(401, "clé API refusée"), (429, "quota"), (404, "modèle introuvable")])
def test_groq_erreurs_lisibles(groq_env, code, motif):
    client = _client(lambda req: httpx.Response(code, json={"error": {"message": "détail"}}))
    with pytest.raises(vision.LLMIndisponible, match=motif):
        vision.vision_json(IMAGE, "consigne", client=client, dormir=lambda s: None)


def test_fournisseur_inconnu(monkeypatch):
    monkeypatch.setattr(vision, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("LLM_PROVIDER", "autre")
    with pytest.raises(vision.LLMIndisponible, match="non géré"):
        vision.config()


def test_cle_absente(monkeypatch):
    monkeypatch.setattr(vision, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_API_KEY", "")
    with pytest.raises(vision.LLMIndisponible, match="absent"):
        vision.config()


def test_groq_reessaie_apres_429(groq_env):
    reponses = iter([
        httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"message": "Rate limit reached in organization `org_ABC123` x"}}),
        httpx.Response(200, json={"choices": [{"message": {"content": '{"numero": "F-1"}'}}]}),
    ])
    attentes = []
    r = vision.vision_json(IMAGE, "c", client=_client(lambda req: next(reponses)), dormir=attentes.append)
    assert r == {"numero": "F-1"} and attentes == [8.0]


def test_attente_lue_dans_le_message():
    r = httpx.Response(429, text='{"error":{"message":"Please try again in 1m2.5s."}}')
    assert vision.attente_429(r) == 62.5


def test_identifiant_organisation_masque(groq_env):
    client = _client(lambda req: httpx.Response(429, json={"error": {"message": "Limit in organization `org_ABC123` on tokens org_XYZ9"}}))
    with pytest.raises(vision.LLMIndisponible) as e:
        vision.vision_json(IMAGE, "c", client=client, dormir=lambda s: None)
    assert "org_ABC123" not in str(e.value) and "org_XYZ9" not in str(e.value)
