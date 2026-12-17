"""Routes de lecture des devis (lot A). Le changement de statut (PATCH /devis/{id}/statut) appartient au lot C.

GET /devis?statut=signe&client=pasquier
GET /devis/{id}   -> devis, lignes (avec produit du référentiel), alertes liées
"""
from __future__ import annotations

from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException

from api.app.routers._sql_lot_a import get_conn, query

router = APIRouter(prefix="/devis", tags=["devis"])

Statut = Literal["brouillon", "envoye", "relance", "signe", "perdu", "a_refaire", "inconnu"]


@router.get("")
def lister(statut: Statut | None = None, client: str | None = None, source: str | None = None,
           conn: psycopg.Connection = Depends(get_conn)) -> list[dict]:
    filtres, params = ["d.doublon_de IS NULL"], []
    if statut:
        filtres.append("d.statut = %s")
        params.append(statut)
    if client:
        filtres.append("c.nom_normalise ILIKE %s")
        params.append(f"%{client.lower()}%")
    if source:
        filtres.append("d.source = %s")
        params.append(source)
    return query(conn, f"""
        SELECT d.id, d.date_devis, c.nom_brut AS client, d.ville, d.objet_brut AS objet, d.montant_ht, d.taux_tva,
               d.rge_declare, d.statut, d.nb_relances, d.source,
               (SELECT COUNT(*) FROM alerte a WHERE a.objet_type = 'devis' AND a.objet_id = d.id) AS nb_alertes
        FROM devis d LEFT JOIN client c ON c.id = d.client_id
        WHERE {' AND '.join(filtres)} ORDER BY d.date_devis DESC NULLS LAST, d.id""", params)


@router.get("/{devis_id}")
def detail(devis_id: str, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    rows = query(conn, """
        SELECT d.*, c.nom_brut AS client, c.type_client FROM devis d LEFT JOIN client c ON c.id = d.client_id
        WHERE d.id = %s""", (devis_id,))
    if not rows:
        raise HTTPException(404, f"devis {devis_id} introuvable")
    lignes = query(conn, """
        SELECT l.designation, l.quantite, l.quantite_connue, l.prix_unitaire_ht, l.ref_produit,
               p.designation AS produit_referentiel, p.source_catalogue, a.confiance AS confiance_alias
        FROM devis_ligne l LEFT JOIN produit p ON p.ref = l.ref_produit LEFT JOIN produit_alias a ON a.alias = l.alias
        WHERE l.devis_id = %s ORDER BY l.id""", (devis_id,))
    alertes = query(conn, "SELECT type, gravite, message, source FROM alerte WHERE objet_type = 'devis' AND objet_id = %s", (devis_id,))
    return {"devis": rows[0], "lignes": lignes, "alertes": alertes}
