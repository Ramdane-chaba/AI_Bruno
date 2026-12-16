"""Routes du référentiel (lot B, module « question au référentiel »).

POST /referentiel/ask        question en langage naturel -> réponse sourcée (règle, produit, source catalogue)
GET  /referentiel/produits   catalogue, avec la règle de TVA de chaque produit (filtres : famille, fournisseur)
GET  /referentiel/regles     règles de TVA et majorations (filtre : type)
GET  /referentiel/accords    accords-cadres et leur état à une date

PUT  /referentiel/produits/{ref}          modifie un produit (gestion du référentiel, protégée par un jeton)
PUT  /referentiel/accords/{fournisseur}   modifie un accord-cadre (idem)
GET  /referentiel/modifications           journal des modifications

Tout est lu dans le graphe par des requêtes paramétrées (graph/rules.cypher). Les deux routes d'écriture sont
désactivées tant que la variable REFERENTIEL_JETON n'est pas définie.
"""
from __future__ import annotations

import datetime as dt
import hmac
import os
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from graph import gestion, rules, tools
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


# ---------------------------------------------------------------- gestion du référentiel (écriture)
#
# Désactivée par défaut : sans variable d'environnement REFERENTIEL_JETON, toute écriture est refusée (403).
# Quand elle est définie, l'appelant doit envoyer la même valeur dans l'en-tête X-Jeton-Referentiel.

class ModificationProduit(BaseModel):
    """Champs modifiables d'un produit. Un produit ne porte que la grandeur thermique de sa famille (uw, ud ou delta_r)."""
    model_config = {"extra": "forbid"}
    designation: str | None = None
    dimensions_std: str | None = None
    source_catalogue: str | None = None
    prix_achat_ht: float | None = Field(None, gt=0)
    coef_marge: float | None = Field(None, ge=1)
    prix_vente_ht: float | None = Field(None, gt=0)
    temps_pose_h: float | None = Field(None, gt=0)
    taux_horaire_ht: float | None = Field(None, gt=0)
    uw: float | None = Field(None, gt=0)
    ud: float | None = Field(None, gt=0)
    delta_r: float | None = Field(None, gt=0)
    auteur: str = Field("Bruno", min_length=1, max_length=60)


class ModificationAccord(BaseModel):
    model_config = {"extra": "forbid"}
    actif_declare: bool | None = None
    remise_pct: float | None = Field(None, ge=0, le=100)
    date_fin: dt.date | None = None
    auteur: str = Field("Bruno", min_length=1, max_length=60)


def autoriser_ecriture(x_jeton_referentiel: str | None = Header(None)) -> None:
    attendu = os.environ.get("REFERENTIEL_JETON", "").strip()
    if not attendu:
        raise HTTPException(status_code=403, detail="gestion du référentiel désactivée (REFERENTIEL_JETON non défini)")
    if not x_jeton_referentiel or not hmac.compare_digest(x_jeton_referentiel.encode(), attendu.encode()):
        raise HTTPException(status_code=403, detail="jeton de gestion du référentiel absent ou invalide")


def _ecrire(fonction, *args, **kwargs):
    try:
        return fonction(*args, **kwargs)
    except gestion.ObjetInconnu as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except gestion.ModificationRefusee as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except GrapheIndisponible as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.put("/produits/{ref}", dependencies=[Depends(autoriser_ecriture)])
def modifier_un_produit(ref: str, corps: ModificationProduit) -> dict:
    """Modifie un produit, journalise le changement et recalcule son éligibilité TVA. Renvoie l'avant et l'après."""
    changements = corps.model_dump(exclude_none=True, exclude={"auteur"})
    return jsonable_encoder(_ecrire(gestion.modifier_produit, ref, changements, corps.auteur))


@router.put("/accords/{fournisseur}", dependencies=[Depends(autoriser_ecriture)])
def modifier_un_accord(fournisseur: str, corps: ModificationAccord) -> dict:
    """Modifie l'accord-cadre d'un fournisseur (actif, remise, date de fin) et journalise le changement."""
    changements = corps.model_dump(exclude_none=True, exclude={"auteur"})
    return jsonable_encoder(_ecrire(gestion.modifier_accord, fournisseur, changements, corps.auteur))


@router.get("/modifications")
def lister_les_modifications(limite: int = Query(50, ge=1, le=500)) -> dict:
    """Journal des modifications du référentiel : qui, quand, quel champ, valeur avant et après."""
    lignes = _graphe(gestion.modifications, limite)
    return {"total": len(lignes), "modifications": lignes}
