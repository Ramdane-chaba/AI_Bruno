"""Routes du pré-devis (lot C : C2, C3, C4) : notes de chantier -> fiche chiffrée -> validation par Bruno.

POST /predevis/extract           notes + formulaire -> extraction par le LLM (contrôlée) + fiche chiffrée, enregistrée « à valider »
POST /predevis/calcul            recalcul sans LLM ni base (formulaire + extraction + corrections) : simulation
POST /predevis/{id}/recalculer   corrections de Bruno (heures, poseurs, trajet, remise, lignes) -> nouvelle fiche enregistrée
POST /predevis/{id}/valider      Bruno valide : le pré-devis passe « valide » et un devis « brouillon » (source copilote) est créé
POST /predevis/{id}/rejeter      Bruno rejette, avec un motif
GET  /predevis, GET /predevis/{id}

Garde-fou « aucun prix sans Bruno » : aucune route n'envoie quoi que ce soit au client. Un devis n'existe en base
qu'après la validation explicite de Bruno, et seulement si chaque ligne chiffrée a un taux de TVA justifié.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from api.app.db import get_conn
from api.app.services import extraction as E
from api.app.services import llm
from api.app.services import pricing as P
from api.app.services.dossier import Dossier, SaisieTerrain, preparer
from etl.common import norm_client, type_client
from graph.db import GrapheIndisponible

router = APIRouter(prefix="/predevis", tags=["pré-devis"])


# ---------------------------------------------------------------- accès au référentiel (graphe)

def referentiel():
    """Le contrat 7.2 du lot B. Fonction à part pour que les tests puissent la remplacer."""
    from graph import tools
    return tools


def grille() -> list[dict]:
    """Catalogue envoyé au LLM pour l'association aux références."""
    from graph import rules, tools
    return rules.lire("liste_produits", famille=None, fournisseur_cle=None, conditions=tools.CONDITIONS_ANCIEN)


def _graphe(fonction, *args, **kwargs):
    try:
        return fonction(*args, **kwargs)
    except GrapheIndisponible as e:
        raise HTTPException(503, f"{e} : le référentiel est nécessaire pour chiffrer") from e


# ---------------------------------------------------------------- modèles

class Recalcul(BaseModel):
    """Simulation sans base : le front renvoie la saisie et l'extraction qu'il a reçues, plus les corrections."""
    saisie: SaisieTerrain
    extraction: E.Extraction
    corrections: P.Corrections = P.Corrections()


class Correction(BaseModel):
    corrections: P.Corrections = P.Corrections()
    lignes: list[E.LigneExtraite] | None = Field(None, description="lignes corrigées par Bruno (référence, quantité, cotes)")


class Validation(BaseModel):
    valide_par: str = Field("Bruno", min_length=1, max_length=80)


class Rejet(BaseModel):
    motif: str = Field(min_length=1, max_length=500)
    rejete_par: str = Field("Bruno", min_length=1, max_length=80)


# ---------------------------------------------------------------- calcul

def _dossier(saisie: SaisieTerrain) -> Dossier:
    try:
        return preparer(saisie)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def _fiche(dossier: Dossier, extraction: E.Extraction, corrections: P.Corrections | None = None,
           alertes_controle: list[str] | None = None) -> dict:
    return _graphe(P.calculer, dossier, extraction, referentiel(), corrections=corrections, alertes_controle=alertes_controle)


def _lire(conn: psycopg.Connection, predevis_id: int, verrou: bool = False) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM predevis WHERE id = %s" + (" FOR UPDATE" if verrou else ""), (predevis_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(404, f"pré-devis {predevis_id} introuvable")
    return row


def _a_valider(row: dict) -> None:
    if row["statut"] != "a_valider":
        raise HTTPException(409, f"pré-devis {row['id']} déjà {row['statut']} : il ne peut plus être modifié")


def _resume(row: dict) -> dict:
    calcul = row.get("calcul_json") or {}
    return {"id": row["id"], "created_at": row["created_at"], "statut": row["statut"], "client": calcul.get("client"),
            "total_ht": (calcul.get("totaux") or {}).get("total_ht"), "total_ttc": (calcul.get("totaux") or {}).get("total_ttc"),
            "nb_alertes": len(calcul.get("alertes") or []), "valide_par": row["valide_par"], "valide_le": row["valide_le"],
            "devis_id": row["devis_id"]}


def _complet(row: dict) -> dict:
    return {**_resume(row), "notes_brutes": row["notes_brutes"], "extraction": row["extraction_json"], "fiche": row["calcul_json"]}


@router.post("/extract")
def extraire(saisie: SaisieTerrain, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    """Un seul appel LLM (extraction), puis contrôle et chiffrage déterministes. Rien n'est envoyé au client."""
    dossier = _dossier(saisie)
    catalogue = _graphe(grille)
    try:
        resultat = E.extraire(dossier, catalogue)
    except llm.LLMIndisponible as e:
        raise HTTPException(503, f"LLM indisponible : {e}") from e
    except llm.ReponseInvalide as e:
        raise HTTPException(502, str(e)) from e
    extraction = E.Extraction.model_validate(resultat["extraction"])
    fiche = _fiche(dossier, extraction, alertes_controle=resultat["alertes_controle"])
    trace = {"saisie": saisie.model_dump(), "notes_sures": dossier.notes_sures, "consignes_retirees": dossier.consignes_retirees,
             "extraction": resultat["extraction"], "alertes_controle": resultat["alertes_controle"], "modele": resultat["modele"]}
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO predevis (notes_brutes, extraction_json, calcul_json, statut)
                       VALUES (%s, %s, %s, 'a_valider') RETURNING *""", (saisie.notes, Jsonb(trace), Jsonb(fiche)))
        row = cur.fetchone()
    return _complet(row)


@router.post("/calcul")
def calculer(corps: Recalcul) -> dict:
    """Recalcul pur (sans LLM ni base) : utile pour tester un chantier ou prévisualiser une correction."""
    return _fiche(_dossier(corps.saisie), corps.extraction, corps.corrections)


@router.post("/{predevis_id}/recalculer")
def recalculer(predevis_id: int, corps: Correction, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    row = _lire(conn, predevis_id, verrou=True)
    _a_valider(row)
    trace = row["extraction_json"]
    saisie = SaisieTerrain.model_validate(trace["saisie"])
    extraction = E.Extraction.model_validate(trace["extraction"])
    if corps.lignes is not None:
        extraction = extraction.model_copy(update={"lignes": corps.lignes})
        trace["extraction"] = extraction.model_dump()
        trace["lignes_corrigees_par_bruno"] = True
    fiche = _fiche(_dossier(saisie), extraction, corps.corrections, trace.get("alertes_controle"))
    trace["corrections"] = corps.corrections.model_dump()
    with conn.cursor() as cur:
        cur.execute("UPDATE predevis SET calcul_json = %s, extraction_json = %s WHERE id = %s RETURNING *",
                    (Jsonb(fiche), Jsonb(trace), predevis_id))
        return _complet(cur.fetchone())


# ---------------------------------------------------------------- validation humaine (C4)

def _prochain_numero(cur, annee: int) -> str:
    cur.execute(r"SELECT max(substring(id from %s)::int) AS n FROM devis WHERE id ~ %s",
                (rf"^D{annee}-(\d{{3,}})$", rf"^D{annee}-\d{{3,}}$"))
    n = (cur.fetchone()["n"] or 0) + 1
    return f"D{annee}-{n:03d}"


def _client(cur, nom: str | None) -> int | None:
    cle = norm_client(nom) if nom else ""
    if not cle:
        return None
    cur.execute("""INSERT INTO client (nom_normalise, nom_brut, type_client) VALUES (%s, %s, %s)
                   ON CONFLICT (nom_normalise) DO UPDATE SET nom_normalise = EXCLUDED.nom_normalise RETURNING id""",
                (cle, nom.strip(), type_client(nom)))
    return cur.fetchone()["id"]


def _ville(adresse: str | None) -> str | None:
    m = re.search(r"\b\d{5}\s+(.+)$", adresse or "")
    return m.group(1).strip() if m else None


@router.post("/{predevis_id}/valider")
def valider(predevis_id: int, corps: Validation, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    """Seule voie de création d'un devis par le copilote. Le devis reste « brouillon » : l'envoi est un autre geste."""
    row = _lire(conn, predevis_id, verrou=True)
    _a_valider(row)
    fiche = row["calcul_json"] or {}
    lignes = [l for l in fiche.get("lignes", []) if l.get("trouve")]
    if not lignes:
        raise HTTPException(409, "aucune ligne chiffrée : corriger les références avant de valider")
    sans_tva = [l["reference"] for l in lignes if (l.get("tva") or {}).get("taux") is None]
    if sans_tva:
        raise HTTPException(409, f"taux de TVA non justifié pour {', '.join(sans_tva)} : impossible de valider un prix")
    taux = {l["tva"]["taux"] for l in lignes}
    maintenant = dt.datetime.now(dt.timezone.utc)
    with conn.cursor() as cur:
        devis_id = _prochain_numero(cur, maintenant.year)
        cur.execute("""INSERT INTO devis (id, numero_brut, date_devis, client_id, ville, objet_brut, montant_ht, taux_tva,
                                          rge_declare, statut, remarque, source, date_validation)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'brouillon', %s, 'copilote', %s)""",
                    (devis_id, devis_id, maintenant.date(), _client(cur, fiche.get("client")), _ville(fiche.get("adresse_chantier")),
                     ", ".join(f"{l['quantite']} {l['designation']}" for l in lignes), fiche["totaux"]["total_ht"],
                     taux.pop() if len(taux) == 1 else None, any(str(l["tva"]["regle"]).startswith("RGE-") for l in lignes),
                     f"Pré-devis {predevis_id} validé par {corps.valide_par}. " + (fiche.get("commentaire") or ""), maintenant))
        for l in lignes:
            cur.execute("""INSERT INTO devis_ligne (devis_id, ref_produit, designation, quantite, quantite_connue,
                                                    prix_unitaire_ht, taux_tva, regle_tva)
                           VALUES (%s, %s, %s, %s, TRUE, %s, %s, %s)""",
                        (devis_id, l["reference"], l["designation"], l["quantite"], l["prix_unitaire_ht"],
                         l["tva"]["taux"], l["tva"]["regle"]))
        cur.execute("""UPDATE predevis SET statut = 'valide', valide_par = %s, valide_le = %s, devis_id = %s
                       WHERE id = %s RETURNING *""", (corps.valide_par, maintenant, devis_id, predevis_id))
        return _complet(cur.fetchone())


@router.post("/{predevis_id}/rejeter")
def rejeter(predevis_id: int, corps: Rejet, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    row = _lire(conn, predevis_id, verrou=True)
    _a_valider(row)
    trace = {**row["extraction_json"], "rejet": {"motif": corps.motif, "par": corps.rejete_par}}
    with conn.cursor() as cur:
        cur.execute("""UPDATE predevis SET statut = 'rejete', valide_par = %s, valide_le = now(), extraction_json = %s
                       WHERE id = %s RETURNING *""", (corps.rejete_par, Jsonb(trace), predevis_id))
        return _complet(cur.fetchone())


# ---------------------------------------------------------------- lecture

DOSSIER_NOTES = Path(__file__).resolve().parents[3] / "Pack-Marine-Michel-MD5/3-Donnees-Ateliers-Michel-FICTIF/05-Notes-de-chantier"


@router.get("/exemples")
def exemples() -> list[dict]:
    """Les notes de chantier du pack (lecture seule), pour la démonstration. Le bandeau « DONNÉES FICTIVES » est retiré."""
    notes = []
    for f in sorted(DOSSIER_NOTES.glob("*.txt")):
        texte = f.read_text(encoding="utf-8")
        lignes = [l for l in texte.splitlines() if not l.startswith("[DONNÉES FICTIVES")]
        notes.append({"fichier": f.name, "notes": "\n".join(lignes).strip()})
    return notes


@router.get("")
def lister(statut: str | None = Query(None, pattern="^(a_valider|valide|rejete)$"),
           conn: psycopg.Connection = Depends(get_conn)) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM predevis" + (" WHERE statut = %s" if statut else "") + " ORDER BY id DESC",
                    (statut,) if statut else ())
        return [_resume(r) for r in cur.fetchall()]


@router.get("/{predevis_id}")
def detail(predevis_id: int, conn: psycopg.Connection = Depends(get_conn)) -> dict:
    return _complet(_lire(conn, predevis_id))
