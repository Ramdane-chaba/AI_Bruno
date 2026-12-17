"""Route du tableau de bord (lot A, module 3 / E10).

GET /dashboard?date_ref=AAAA-MM-JJ&semaine=NN
Toutes les définitions d'indicateurs sont renvoyées dans `definitions` : le front peut les afficher en info-bulle.
"""
from __future__ import annotations

import datetime as dt

import psycopg
from fastapi import APIRouter, Depends, Query

from api.app.routers._sql_lot_a import get_conn, query

router = APIRouter(prefix="/dashboard", tags=["tableau de bord"])

DEFINITIONS = {
    "devis_en_cours": "Devis envoyés, relancés ou à refaire (hors doublons et anciens devis PDF).",
    "taux_signature": "Devis signés ÷ devis au statut renseigné (les devis sans statut sont exclus).",
    "ca_signe_ht": "Somme HT des devis signés (fournitures au tarif perso de Bruno, pose non comprise).",
    "ca_facture_ht": "Factures de vente du journal VE (compte 706000, HT).",
    "ca_encaisse_ttc": "Virements « VIR CLIENT » du journal banque : borne basse (virements sans nom de client, certains sans montant).",
    "ca_previsionnel_ht": "Devis en cours × taux de signature : estimation du CA à venir.",
}


@router.get("")
def dashboard(
    date_ref: dt.date | None = Query(None, description="Date de référence (défaut : aujourd'hui)"),
    semaine: int | None = Query(None, ge=1, le=53, description="Semaine du planning (défaut : semaine ISO de date_ref)"),
    conn: psycopg.Connection = Depends(get_conn),
) -> dict:
    date_ref = date_ref or dt.date.today()
    semaine = semaine or date_ref.isocalendar().week

    statuts = {r["statut"]: r for r in query(conn, """
        SELECT statut, COUNT(*) AS nb, COALESCE(SUM(montant_ht), 0) AS montant
        FROM devis WHERE doublon_de IS NULL AND source = 'suivi_devis_xlsx' GROUP BY statut""")}
    nb = lambda s: statuts.get(s, {}).get("nb", 0)       # noqa: E731
    mt = lambda s: statuts.get(s, {}).get("montant", 0)  # noqa: E731
    connus = sum(r["nb"] for s, r in statuts.items() if s != "inconnu")
    taux = nb("signe") / connus if connus else None
    en_cours = [s for s in ("envoye", "relance", "a_refaire")]
    montant_en_cours = sum(mt(s) for s in en_cours)

    mensuel = query(conn, "SELECT * FROM v_ca_mensuel")
    totaux = {k: round(sum(m[k] for m in mensuel), 2) for k in ("ca_signe_ht", "ca_facture_ht", "ca_encaisse_ttc")}
    alertes = query(conn, "SELECT gravite, COUNT(*) AS nb FROM alerte GROUP BY gravite")

    return {
        "date_ref": date_ref.isoformat(),
        "kpis": {
            "devis_en_cours": sum(nb(s) for s in en_cours),
            "montant_en_cours_ht": round(montant_en_cours, 2),
            "taux_signature": None if taux is None else round(taux, 3),
            "devis_signes": nb("signe"),
            "devis_perdus": nb("perdu"),
            "devis_sans_statut": nb("inconnu"),
            **totaux,
            "ca_previsionnel_ht": None if taux is None else round(montant_en_cours * taux, 2),
            "alertes": {a["gravite"]: a["nb"] for a in alertes},
        },
        "repartition_statuts": [{"statut": s, "nb": r["nb"], "montant_ht": r["montant"]} for s, r in sorted(statuts.items())],
        "ca_mensuel": mensuel,
        "devis_en_cours": query(conn, """
            SELECT id, date_devis, client, ville, objet_brut AS objet, montant_ht, taux_tva, statut, nb_relances,
                   (%s::date - date_devis) AS jours_depuis_devis
            FROM v_devis_en_cours WHERE statut IN ('envoye', 'relance', 'a_refaire')
            ORDER BY date_devis""", (date_ref,)),
        "chantiers_semaine": {
            "semaine": semaine,
            "poses": query(conn, """
                SELECT p.id, p.jour, p.equipe, c.nom_brut AS client, p.adresse, p.ouvrage, p.heures_prevues, p.heures_reelles, p.note
                FROM pose p LEFT JOIN client c ON c.id = p.client_id WHERE p.semaine = %s
                ORDER BY array_position(ARRAY['lundi','mardi','mercredi','jeudi','vendredi'], p.jour)""", (semaine,)),
            "semaines_disponibles": [r["semaine"] for r in query(conn, "SELECT DISTINCT semaine FROM pose ORDER BY 1")],
        },
        "definitions": DEFINITIONS,
    }
