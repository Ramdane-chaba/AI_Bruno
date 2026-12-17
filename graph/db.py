"""Connexion à Neo4j (lot B). Les paramètres viennent de `.env` : NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import Driver, GraphDatabase
from neo4j.exceptions import AuthError, ServiceUnavailable

ROOT = Path(__file__).resolve().parent.parent
_driver: Driver | None = None


class GrapheIndisponible(RuntimeError):
    """Neo4j ne répond pas ou refuse la connexion (docker compose up -d ? variables NEO4J_* du .env ?)."""


def driver() -> Driver:
    """Un seul pilote pour tout le processus (il gère son propre pool de connexions)."""
    global _driver
    if _driver is None:
        load_dotenv(ROOT / ".env")
        _driver = GraphDatabase.driver(
            os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
            auth=(os.environ.get("NEO4J_USER", "neo4j"), os.environ.get("NEO4J_PASSWORD", "")),
            connection_timeout=5,
        )
    return _driver


def lire(cypher: str, **params) -> list[dict]:
    """Exécute une requête PARAMÉTRÉE en lecture et renvoie les lignes sous forme de dictionnaires."""
    try:
        with driver().session() as session:
            return session.execute_read(lambda tx: [r.data() for r in tx.run(cypher, **params)])
    except (ServiceUnavailable, AuthError) as e:
        raise GrapheIndisponible(f"le graphe Neo4j ne répond pas : {type(e).__name__}") from e


def ecrire(cypher: str, **params) -> list[dict]:
    with driver().session() as session:
        return session.execute_write(lambda tx: [r.data() for r in tx.run(cypher, **params)])


def disponible() -> bool:
    """Vrai si Neo4j répond (sert à ignorer les tests d'intégration quand le graphe n'est pas lancé)."""
    try:
        driver().verify_connectivity()
        return True
    except Exception:
        return False
