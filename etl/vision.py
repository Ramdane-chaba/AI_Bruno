"""Appel minimal à un LLM multimodal pour lire une image (lot A).

Stub provisoire en attendant `api/app/services/llm.py` (lot C) :
même configuration (.env : LLM_PROVIDER, LLM_MODEL, LLM_API_KEY). À remplacer par
`llm.vision_json` dès qu'il existe.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

from etl.common import ROOT


class LLMIndisponible(RuntimeError):
    pass


MESSAGES_HTTP = {
    400: "requête refusée par le fournisseur (clé ou modèle invalide ?)",
    401: "clé API refusée",
    402: "crédits du projet épuisés : recharger le projet dans AI Studio (Billing) ou utiliser une clé gratuite",
    403: "clé API sans droit sur ce modèle",
    404: "modèle introuvable : vérifier LLM_MODEL",
    429: "quota ou limite de débit atteint : réessayer plus tard",
}


def vision_json(image: Path, consigne: str, timeout: float = 60.0) -> dict:
    """Envoie l'image et la consigne au LLM, renvoie le JSON produit (sans le valider)."""
    load_dotenv(ROOT / ".env")
    provider = os.environ.get("LLM_PROVIDER", "gemini")
    key = os.environ.get("LLM_API_KEY")
    model = os.environ.get("LLM_MODEL", "gemini-flash-lite-latest")
    if not key:
        raise LLMIndisponible("LLM_API_KEY absent du .env")
    if provider != "gemini":
        raise LLMIndisponible(f"fournisseur LLM non géré par ce stub : {provider}")
    data = base64.b64encode(image.read_bytes()).decode()
    r = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={
            "contents": [{"parts": [
                {"text": consigne},
                {"inline_data": {"mime_type": "image/jpeg", "data": data}},
            ]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
        },
        timeout=timeout,
    )
    if r.status_code in MESSAGES_HTTP:
        raise LLMIndisponible(f"{MESSAGES_HTTP[r.status_code]} (HTTP {r.status_code})")
    r.raise_for_status()
    texte = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(texte)
