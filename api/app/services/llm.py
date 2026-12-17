"""Point d'entrée unique vers le LLM (lot C).

    complete_json(systeme, utilisateur, schema)  texte -> JSON validé par un modèle Pydantic
    vision_json(image, consigne, schema)        image -> JSON validé

Le transport (Groq ou Gemini selon `.env`, réessais sur HTTP 429, messages d'erreur lisibles, extraction du JSON)
est celui déjà éprouvé par les lots A (`etl/vision.py`) et B (`graph/llm.py`) : on ne le réécrit pas.
Ce module ajoute la validation : une réponse qui ne respecte pas le schéma lève `ReponseInvalide`.

Le LLM ne calcule jamais un prix : les consignes envoyées ici lui demandent d'extraire, jamais de chiffrer.
"""
from __future__ import annotations

from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from etl import vision
from etl.vision import LLMIndisponible
from graph import llm as llm_texte

__all__ = ["LLMIndisponible", "ReponseInvalide", "complete_json", "vision_json", "modele"]

M = TypeVar("M", bound=BaseModel)


class ReponseInvalide(ValueError):
    """Le LLM a répondu, mais son JSON ne respecte pas le schéma attendu."""

    def __init__(self, message: str, brut: dict | None = None):
        super().__init__(message)
        self.brut = brut


def _valider(brut: dict, schema: type[M] | None) -> dict:
    if schema is None:
        return brut
    try:
        return schema.model_validate(brut).model_dump(mode="json")
    except ValidationError as e:
        erreurs = "; ".join(f"{'.'.join(map(str, x['loc']))} : {x['msg']}" for x in e.errors()[:5])
        raise ReponseInvalide(f"réponse du LLM hors schéma : {erreurs}", brut) from e


def complete_json(systeme: str, utilisateur: str, schema: type[M] | None = None, **options) -> dict:
    """Appel texte. `options` est transmis au client (timeout, client httpx de test, tentatives...)."""
    return _valider(llm_texte.complete_json(systeme, utilisateur, **options), schema)


def vision_json(image: Path, consigne: str, schema: type[M] | None = None, **options) -> dict:
    """Appel image + consigne (lecture de documents scannés)."""
    return _valider(vision.vision_json(Path(image), consigne, **options), schema)


def modele() -> str:
    """Fournisseur et modèle texte utilisés, pour tracer la méthode (« groq/openai/gpt-oss-120b »)."""
    try:
        provider, model, _ = llm_texte.modele_texte()
        return f"{provider}/{model}"
    except LLMIndisponible:
        return "aucun (LLM non configuré)"
