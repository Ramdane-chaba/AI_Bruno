"""Accès SQL des routes du lot A (dashboard, alertes, devis).

STUB en attendant `api/app/db.py` (lot C) : dès qu'il existe, remplacer `get_conn`
par sa dépendance de connexion. Signature conservée : une dépendance FastAPI qui fournit une connexion psycopg.
"""
from __future__ import annotations

import datetime as dt
import os
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv(Path(__file__).resolve().parents[3] / ".env")


def get_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        yield conn


def jsonable(v):
    """Decimal -> float, date -> ISO ; récursif sur listes et dicts."""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [jsonable(x) for x in v]
    return v


def query(conn: psycopg.Connection, sql: str, params=()) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return jsonable(cur.fetchall())
