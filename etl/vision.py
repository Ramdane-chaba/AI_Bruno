"""Appel minimal à un LLM multimodal pour lire une image (lot A).

Stub provisoire en attendant `api/app/services/llm.py` (lot C) :
même configuration (.env : LLM_PROVIDER, LLM_MODEL, LLM_API_KEY). À remplacer par
`llm.vision_json` dès qu'il existe.

Fournisseurs gérés :
- `groq`   : API compatible OpenAI (https://api.groq.com/openai/v1), modèle vision par défaut Qwen 3.8 27B ;
- `gemini` : Google AI Studio.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

from etl.common import ROOT


class LLMIndisponible(RuntimeError):
    pass


MESSAGES_HTTP = {
    400: "requête refusée par le fournisseur (modèle sans vision, image trop lourde ou paramètre invalide ?)",
    401: "clé API refusée",
    402: "crédits du projet épuisés : recharger le compte du fournisseur ou utiliser une clé gratuite",
    403: "clé API sans droit sur ce modèle",
    404: "modèle introuvable : vérifier LLM_MODEL",
    413: "image trop lourde pour le fournisseur",
    429: "quota ou limite de débit atteint : réessayer plus tard",
}

MODELES_PAR_DEFAUT = {
    "groq": "qwen/qwen3.8-27b",   # seul modèle vision du catalogue Groq au 16/12/2026
    "gemini": "gemini-flash-lite-latest",
}
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


def config() -> tuple[str, str, str]:
    """-> (fournisseur, modèle, clé) lus dans .env."""
    load_dotenv(ROOT / ".env", override=True)
    provider = os.environ.get("LLM_PROVIDER", "groq").strip().lower()
    if provider not in MODELES_PAR_DEFAUT:
        raise LLMIndisponible(f"fournisseur LLM non géré : {provider} (valeurs possibles : {', '.join(MODELES_PAR_DEFAUT)})")
    key = os.environ.get("LLM_API_KEY", "").strip()
    if not key:
        raise LLMIndisponible("LLM_API_KEY absent du .env")
    model = os.environ.get("LLM_MODEL", "").strip() or MODELES_PAR_DEFAUT[provider]
    return provider, model, key


TENTATIVES_429 = 5
ATTENTE_429_DEFAUT_S = 20.0


def attente_429(r: httpx.Response) -> float:
    """Délai demandé par le fournisseur : en-tête Retry-After, ou « try again in 12.3s » dans le message."""
    try:
        return float(r.headers["retry-after"])
    except (KeyError, ValueError):
        pass
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", r.text)
    if m:
        return int(m.group(1) or 0) * 60 + float(m.group(2))
    return ATTENTE_429_DEFAUT_S


def _verifier(r: httpx.Response) -> None:
    if r.status_code in MESSAGES_HTTP:
        detail = ""
        try:
            detail = r.json().get("error", {}).get("message", "")
            # on ne recopie jamais d'identifiant de compte ou d'organisation dans les rapports commités
            detail = re.sub(r"\s+in organization `[^`]*`", "", detail)
            detail = re.sub(r"\borg_[A-Za-z0-9]+", "org_…", detail)[:160]
        except Exception:
            pass
        raise LLMIndisponible(f"{MESSAGES_HTTP[r.status_code]} (HTTP {r.status_code}{' : ' + detail if detail else ''})")
    r.raise_for_status()


def _json_de(texte: str) -> dict:
    """Le JSON de la réponse, même entouré de ```json ... ``` ou de texte."""
    t = texte.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    debut, fin = t.find("{"), t.rfind("}")
    if debut < 0 or fin < 0:
        raise LLMIndisponible(f"réponse sans JSON : « {texte[:80]} »")
    return json.loads(t[debut:fin + 1])


def requete_groq(model: str, consigne: str, image_b64: str) -> dict:
    return {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": consigne},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        ]}],
    }


def requete_gemini(consigne: str, image_b64: str) -> dict:
    return {
        "contents": [{"parts": [
            {"text": consigne},
            {"inline_data": {"mime_type": "image/jpeg", "data": image_b64}},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }


def vision_json(image: Path, consigne: str, timeout: float = 60.0, client: httpx.Client | None = None,
                dormir=time.sleep) -> dict:
    """Envoie l'image et la consigne au LLM, renvoie le JSON produit (sans le valider).

    En cas de limite de débit (HTTP 429), attend le délai demandé puis réessaie (5 tentatives au plus).
    """
    provider, model, key = config()
    data = base64.b64encode(image.read_bytes()).decode()
    http = client or httpx.Client(timeout=timeout)

    def envoyer() -> httpx.Response:
        for tentative in range(TENTATIVES_429):
            if provider == "groq":
                r = http.post(GROQ_URL, headers={"Authorization": f"Bearer {key}"}, json=requete_groq(model, consigne, data))
            else:
                r = http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=requete_gemini(consigne, data))
            if r.status_code != 429 or tentative == TENTATIVES_429 - 1:
                return r
            dormir(min(attente_429(r) + 1, 90))
        return r

    try:
        r = envoyer()
        _verifier(r)
        if provider == "groq":
            return _json_de(r.json()["choices"][0]["message"]["content"])
        return _json_de(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    finally:
        if client is None:
            http.close()


def modele_utilise() -> str:
    """Pour tracer la méthode d'extraction (« llm:groq/… »)."""
    try:
        provider, model, _ = config()
        return f"{provider}/{model}"
    except LLMIndisponible:
        return "inconnu"
