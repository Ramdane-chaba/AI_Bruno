"""Routes du référentiel (lot B, module « question au référentiel »).

POST /referentiel/ask        question en langage naturel -> réponse sourcée (règle, produit, source catalogue)
GET  /referentiel/produits   catalogue, avec la règle de TVA de chaque produit (filtres : famille, fournisseur)
GET  /referentiel/regles     règles de TVA et majorations (filtre : type)
GET  /referentiel/accords    accords-cadres et leur état à une date

Tout est lu dans le graphe par des requêtes paramétrées (graph/rules.cypher). Aucune route n'écrit.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from graph import rules, tools
from graph.db import GrapheIndisponible

router = APIRouter(prefix="/referentiel", tags=["referentiel"])

Famille = Literal["fenetre", "baie", "porte_entree", "volet", "agencement"]


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500, examples=["Le volet solaire Bubendorff est-il éligible à 5,5 % ?"])


def _graphe(fonction, *args, **kwargs):
    try:
        return fonction(*args, **kwargs)
    except GrapheIndisponible as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.post("/ask")
def poser_une_question(corps: Question) -> dict:
    """Réponse sourcée : `reponse`, `sources` (règles et produits cités), `requetes` (ce qui a été lu dans le graphe)."""
    return _graphe(tools.ask, corps.question)


@router.get("/produits")
def lister_les_produits(
    famille: Famille | None = None,
    fournisseur: str | None = Query(None, description="ex. K-Line, Deceuninck"),
) -> dict:
    """`regle_tva` et `taux_tva` valent pour un logement de plus de 2 ans (cas général)."""
    produits = _graphe(rules.lire, "liste_produits", famille=famille,
                       fournisseur_cle=tools.cle_fournisseur(fournisseur) if fournisseur else None,
                       conditions=tools.CONDITIONS_ANCIEN)
    return {"total": len(produits), "produits": produits}


@router.get("/regles")
def lister_les_regles(type: Literal["tva", "majoration"] | None = None) -> dict:
    """Les majorations sont distinctes des règles de TVA : elles portent `majoration_pct`, jamais `taux_tva`."""
    regles = []
    if type in (None, "tva"):
        regles += _graphe(rules.lire, "liste_regles_tva", code=None)
    if type in (None, "majoration"):
        regles += _graphe(rules.lire, "liste_majorations", code=None)
    return {"total": len(regles), "regles": regles}


@router.get("/accords")
def lister_les_accords(date: dt.date | None = Query(None, description="AAAA-MM-JJ ; par défaut aujourd'hui")) -> dict:
    """Un accord est actif s'il est déclaré actif ET si sa date de fin n'est pas dépassée à la date demandée.

    `constat` croise les accords avec les achats réels de Bruno (factures scannées, journal d'achats) : il montre
    les accords actifs sans aucun achat et les fournisseurs réels sans accord.
    """
    jour = date or dt.date.today()
    accords = [{**a, "date_fin": a["date_fin"].to_native().isoformat() if a["date_fin"] is not None else None}
               for a in _graphe(rules.lire, "accords_a_la_date", date=jour)]
    constat = _graphe(tools.constat_accords, jour)
    return {"date": jour.isoformat(), "total": len(accords), "actifs": sum(a["actif"] for a in accords), "accords": accords,
            "constat": {**constat, "a_la_date": jour.isoformat()}}
