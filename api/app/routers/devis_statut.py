"""Changement de statut d'un devis (lot C) : PATCH /devis/{id}/statut.

Les routes de lecture /devis appartiennent au lot A (`devis.py`) ; celle-ci partage le préfixe.
Garde-fou : un devis créé par le copilote ne peut passer « envoyé » que s'il vient d'un pré-devis validé par Bruno.
« relance » incrémente le nombre de relances (chaîne C du prototype : boutons Signé, Refusé, Relancé).
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from api.app.db import get_conn
from api.app.routers._sql_lot_a import jsonable

router = APIRouter(prefix="/devis", tags=["devis"])

Statut = Literal["brouillon", "envoye", "relance", "signe", "perdu", "a_refaire"]


class ChangementStatut(BaseModel):
    statut: Statut


@router.patch("/{devis_id}/statut")
def changer_statut(devis_id: str, corps: ChangementStatut, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT id, statut, source, nb_relances FROM devis WHERE id = %s FOR UPDATE", (devis_id,))
        devis = cur.fetchone()
        if not devis:
            raise HTTPException(404, f"devis {devis_id} introuvable")
        if corps.statut == "envoye" and devis["source"] == "copilote":
            cur.execute("SELECT 1 FROM predevis WHERE devis_id = %s AND statut = 'valide'", (devis_id,))
            if not cur.fetchone():
                raise HTTPException(409, "aucun pré-devis validé par Bruno pour ce devis : envoi refusé")
        relance = corps.statut == "relance"
        cur.execute("""UPDATE devis SET statut = %s,
                              nb_relances = nb_relances + %s,
                              date_envoi = CASE WHEN %s = 'envoye' AND date_envoi IS NULL THEN %s ELSE date_envoi END
                       WHERE id = %s RETURNING id, statut, nb_relances, date_envoi, source""",
                    (corps.statut, 1 if relance else 0, corps.statut, dt.date.today(), devis_id))
        return jsonable(cur.fetchone())
