"""Configuration de l'API (lot C) : tout vient des variables d'environnement (fichier `.env` en local).

Aucune valeur secrète n'a de valeur par défaut ici : sans `.env`, l'API démarre, mais les routes qui ont besoin
de la base, du graphe ou du LLM répondent 503 avec un message clair.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    database_url: str
    cors_origins: list[str]
    llm_provider: str
    llm_model: str

    @property
    def base_configuree(self) -> bool:
        return bool(self.database_url)


def _liste(valeur: str) -> list[str]:
    return [v.strip().rstrip("/") for v in valeur.split(",") if v.strip()]


@lru_cache
def get_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    return Settings(
        database_url=os.environ.get("DATABASE_URL", "").strip(),
        cors_origins=_liste(os.environ.get("CORS_ORIGINS", "http://localhost:5173")),
        llm_provider=os.environ.get("LLM_PROVIDER", "groq").strip().lower(),
        llm_model=os.environ.get("LLM_MODEL", "").strip(),
    )
