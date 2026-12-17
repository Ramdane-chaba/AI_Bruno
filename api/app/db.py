"""Connexion PostgreSQL de l'API (lot C).

`get_conn` est une dépendance FastAPI : une connexion psycopg par requête, avec `row_factory=dict_row`
(même signature que le stub `api/app/routers/_sql_lot_a.py`, qu'elle remplace dans `main.py`).
La transaction est validée en fin de requête si tout s'est bien passé, annulée sinon.
"""
from __future__ import annotations

from collections.abc import Iterator

import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row

from api.app.config import get_settings


class BaseIndisponible(RuntimeError):
    """DATABASE_URL absent, ou PostgreSQL ne répond pas."""


def connecter() -> psycopg.Connection:
    url = get_settings().database_url
    if not url:
        raise BaseIndisponible("DATABASE_URL absent du .env")
    try:
        return psycopg.connect(url, row_factory=dict_row, connect_timeout=5)
    except psycopg.OperationalError as e:
        raise BaseIndisponible(f"la base PostgreSQL ne répond pas : {type(e).__name__}") from e


def get_conn() -> Iterator[psycopg.Connection]:
    try:
        conn = connecter()
    except BaseIndisponible as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    with conn:
        yield conn


def disponible() -> bool:
    try:
        with connecter() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False
