"""Appel texte -> JSON au LLM pour la question au référentiel (lot B).

Réutilise le client du lot A (`etl/vision.py`) : même configuration (.env : LLM_PROVIDER, LLM_MODEL, LLM_API_KEY),
mêmes messages d'erreur, même gestion des limites de débit (HTTP 429), même extraction du JSON.
Seule la requête change : du texte au lieu d'une image. Le LLM ne reçoit jamais la consigne de calculer.
"""
from __future__ import annotations

import os
import time

import httpx

from etl.vision import GROQ_URL, LLMIndisponible, _json_de, _verifier, attente_429, config

TENTATIVES_429 = 3      # une question est interactive : on n'attend pas aussi longtemps qu'un traitement par lot
ATTENTE_MAX_S = 20.0

__all__ = ["LLMIndisponible", "complete_json", "modele_texte"]


def modele_texte() -> tuple[str, str, str]:
    """-> (fournisseur, modèle, clé) pour les appels texte.

    Par défaut, le même modèle que la lecture des factures (LLM_MODEL). La variable facultative LLM_MODEL_TEXTE permet
    d'en choisir un autre pour le texte seul (ex. openai/gpt-oss-120b chez Groq) : chaque modèle a son propre quota
    quotidien, et les questions au référentiel ne consomment alors plus celui de la lecture des images.
    """
    provider, model, key = config()
    return provider, os.environ.get("LLM_MODEL_TEXTE", "").strip() or model, key


def complete_json(systeme: str, utilisateur: str, timeout: float = 40.0, client: httpx.Client | None = None,
                  dormir=time.sleep, tentatives: int = TENTATIVES_429, attente_max: float = ATTENTE_MAX_S) -> dict:
    """Envoie une consigne système et un message utilisateur, renvoie le JSON produit (sans le valider).

    `tentatives` et `attente_max` règlent la patience face aux limites de débit (l'évaluation attend plus longtemps).
    """
    provider, model, key = modele_texte()
    http = client or httpx.Client(timeout=timeout)

    def envoyer() -> httpx.Response:
        for tentative in range(tentatives):
            if provider == "groq":
                r = http.post(GROQ_URL, headers={"Authorization": f"Bearer {key}"}, json={
                    "model": model, "temperature": 0, "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": utilisateur}]})
            else:
                r = http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json={
                                  "system_instruction": {"parts": [{"text": systeme}]},
                                  "contents": [{"parts": [{"text": utilisateur}]}],
                                  "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
            if r.status_code != 429 or tentative == tentatives - 1:
                return r
            dormir(min(attente_429(r) + 1, attente_max))
        return r

    try:
        try:
            r = envoyer()
        except httpx.HTTPError as e:
            raise LLMIndisponible(f"fournisseur LLM injoignable : {type(e).__name__}") from e
        _verifier(r)
        try:
            if provider == "groq":
                return _json_de(r.json()["choices"][0]["message"]["content"])
            return _json_de(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise LLMIndisponible(f"réponse du LLM illisible : {type(e).__name__}") from e
    finally:
        if client is None:
            http.close()
