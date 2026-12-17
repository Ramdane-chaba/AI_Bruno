"""Application FastAPI du copilote des Ateliers Michel (lot C : squelette, CORS, santé).

Lancer en local :  uvicorn api.app.main:app --reload   (documentation : http://localhost:8000/docs)

Les routeurs des lots A (tableau de bord, alertes, devis) et B (référentiel) sont montés tels quels.
Le stub de connexion du lot A (`_sql_lot_a.get_conn`) est remplacé par `api.app.db.get_conn`,
sans modifier ses fichiers : FastAPI substitue la dépendance.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.app import db
from api.app.config import get_settings
from api.app.routers import _sql_lot_a, alertes, dashboard, devis, devis_statut, predevis, referentiel

VERSION = "0.1.0"

app = FastAPI(
    title="Copilote des Ateliers Michel",
    version=VERSION,
    description="Pré-devis, question au référentiel, tableau de bord et alertes. "
                "Aucun prix n'est envoyé sans la validation de Bruno.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

for module in (dashboard, alertes, devis, devis_statut, referentiel, predevis):
    app.include_router(module.router)

app.dependency_overrides[_sql_lot_a.get_conn] = db.get_conn


def _graphe_disponible() -> bool:
    from graph import db as graphe
    return graphe.disponible()


@app.get("/health", tags=["santé"])
def sante() -> dict:
    """L'API répond toujours 200 ; `base` et `graphe` disent si les dépendances sont joignables."""
    return {"statut": "ok", "version": VERSION, "base": db.disponible(), "graphe": _graphe_disponible()}
