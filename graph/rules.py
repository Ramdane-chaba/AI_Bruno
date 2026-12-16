"""Lecture et application de `graph/rules.cypher` (lot B, tâche B3).

Le fichier Cypher est découpé en blocs nommés. Les blocs « ecriture » matérialisent les relations calculées
(`appliquer`) ; les blocs « lecture » sont les requêtes paramétrées que `graph/tools.py` exécute (`requete`).
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

from graph import db

FICHIER = Path(__file__).with_name("rules.cypher")
_journal: ContextVar[list | None] = ContextVar("journal_des_requetes", default=None)


@lru_cache(maxsize=1)
def blocs() -> dict[str, dict]:
    """-> {nom: {"type": "ecriture" | "lecture", "cypher": str}}, dans l'ordre du fichier."""
    resultat: dict[str, dict] = {}
    for morceau in re.split(r"^// @nom:", FICHIER.read_text(encoding="utf-8"), flags=re.M)[1:]:
        lignes = morceau.splitlines()
        nom = lignes[0].strip()
        type_bloc = next(l.split(":", 1)[1].strip() for l in lignes if l.startswith("// @type:"))
        cypher = "\n".join(l for l in lignes[1:] if not l.startswith("//")).strip().rstrip(";").strip()
        if type_bloc not in ("ecriture", "lecture") or not cypher or nom in resultat:
            raise ValueError(f"bloc de règle invalide : {nom}")
        resultat[nom] = {"type": type_bloc, "cypher": cypher}
    return resultat


def requete(nom: str) -> str:
    """Le Cypher d'une requête de lecture, par son nom."""
    bloc = blocs()[nom]
    if bloc["type"] != "lecture":
        raise ValueError(f"{nom} n'est pas une requête de lecture")
    return bloc["cypher"]


def lire(nom: str, **params) -> list[dict]:
    journal = _journal.get()
    if journal is not None:
        journal.append(f"{nom}({', '.join(f'{k}={v!r}' for k, v in params.items())})")
    return db.lire(requete(nom), **params)


@contextmanager
def journaliser():
    """Note les requêtes exécutées dans le bloc : `with journaliser() as requetes: ...` (preuve de ce qui a été lu)."""
    requetes: list[str] = []
    jeton = _journal.set(requetes)
    try:
        yield requetes
    finally:
        _journal.reset(jeton)


def appliquer() -> list[str]:
    """Rejoue toutes les règles d'écriture, dans l'ordre du fichier. Idempotent. Renvoie les noms appliqués."""
    noms = [n for n, b in blocs().items() if b["type"] == "ecriture"]
    with db.driver().session() as session:
        with session.begin_transaction() as tx:
            for nom in noms:
                tx.run(blocs()[nom]["cypher"]).consume()
            tx.commit()
    return noms
