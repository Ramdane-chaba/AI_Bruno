"""Route des alertes (lot A, module 4 / E4 et E11).

GET /alertes?gravite=critique&type=tva_reduite_sans_attestation&objet_type=devis
Les alertes sont calculées par `python -m etl.alertes` (règles sourcées) ; POST /alertes/recalculer les régénère.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, Query

from api.app.routers._sql_lot_a import get_conn, query

router = APIRouter(prefix="/alertes", tags=["alertes"])

Gravite = Literal["critique", "attention", "info"]


@router.get("")
def lister(
    gravite: Gravite | None = None,
    type: str | None = Query(None, description="ex. tva_reduite_sans_attestation, devis_sans_reponse"),
    objet_type: str | None = Query(None, description="devis | facture_fournisseur | fournisseur | pose | compta"),
    objet_id: str | None = None,
    conn: psycopg.Connection = Depends(get_conn),
) -> dict:
    filtres, params = [], []
    for col, val in (("gravite", gravite), ("type", type), ("objet_type", objet_type), ("objet_id", objet_id)):
        if val is not None:
            filtres.append(f"{col} = %s")
            params.append(val)
    where = " AND ".join(filtres) or "TRUE"
    alertes = query(conn, f"""
        SELECT id, type, gravite, objet_type, objet_id, message, source, created_at FROM alerte WHERE {where}
        ORDER BY array_position(ARRAY['critique','attention','info'], gravite), type, objet_id""", params)
    resume = query(conn, f"SELECT type, gravite, COUNT(*) AS nb FROM alerte WHERE {where} GROUP BY 1, 2 ORDER BY 3 DESC", params)
    return {"total": len(alertes), "resume": resume, "alertes": alertes}


@router.post("/recalculer")
def recalculer(date_ref: dt.date | None = None, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    from etl.alertes import generer
    with conn.cursor() as cur:
        alertes = generer(cur, date_ref or dt.date.today())
    conn.commit()
    return {"total": len(alertes)}
