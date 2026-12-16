"""Chargement de toutes les données nettoyées dans PostgreSQL (lot A).

Idempotent : recrée le schéma (db/schema.sql), puis recharge tout.
Prérequis : `docker compose up -d postgres`, un fichier .env avec DATABASE_URL,
et les sorties de `python -m etl.run_all` (ou des scripts clean_* un par un).

Usage : python -m etl.load_sql
"""
from __future__ import annotations

import csv
import os
from pathlib import Path

import openpyxl
import psycopg
from dotenv import load_dotenv

from etl.common import (
    ALIAS_CSV, OUT, REFERENTIEL_XLSX, ROOT, norm_client, norm_fournisseur,
    parse_date, parse_decimal, parse_montant, parse_pct, type_client,
)

DB_DIR = ROOT / "db"


def connexion() -> psycopg.Connection:
    load_dotenv(ROOT / ".env")
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL absent : copier .env.example en .env")
    return psycopg.connect(url)


def lire_csv(nom: str) -> list[dict]:
    with open(OUT / nom, encoding="utf-8") as f:
        return [{k: (v if v != "" else None) for k, v in r.items()} for r in csv.DictReader(f)]


def bool_csv(v) -> bool:
    return str(v).lower() in ("true", "1", "oui")


# ---------------------------------------------------------------- référentiel

class Ids:
    """Caches clé normalisée -> id, créés à la volée."""

    def __init__(self, cur):
        self.cur = cur
        self.fournisseurs: dict[str, int] = {}
        self.clients: dict[str, int] = {}

    def fournisseur(self, nom: str, dans_referentiel: bool = False) -> int | None:
        f = norm_fournisseur(nom)
        if f is None:
            return None
        cle, affiche = f
        if cle not in self.fournisseurs:
            self.cur.execute(
                "INSERT INTO fournisseur (nom, nom_normalise, dans_referentiel) VALUES (%s,%s,%s) RETURNING id",
                (affiche, cle, dans_referentiel))
            self.fournisseurs[cle] = self.cur.fetchone()[0]
        elif dans_referentiel:
            self.cur.execute("UPDATE fournisseur SET dans_referentiel = TRUE WHERE id = %s", (self.fournisseurs[cle],))
        return self.fournisseurs[cle]

    def client(self, nom_brut: str) -> int | None:
        cle = norm_client(nom_brut)
        if not cle:
            return None
        if cle not in self.clients:
            self.cur.execute(
                "INSERT INTO client (nom_normalise, nom_brut, type_client) VALUES (%s,%s,%s) RETURNING id",
                (cle, nom_brut.strip(), type_client(nom_brut)))
            self.clients[cle] = self.cur.fetchone()[0]
        return self.clients[cle]


def charger_referentiel(cur, ids: Ids) -> None:
    wb = openpyxl.load_workbook(REFERENTIEL_XLSX, data_only=True)

    for r in wb["Grille_Tarifs_Fournisseurs"].iter_rows(min_row=2, values_only=True):
        if not r[0]:
            continue
        ref, cat, fourn, desig, dims, achat, coef, vente, pose_h, taux_h, coef_th, source = r[:12]
        thermique = parse_decimal(coef_th)
        est_volet = "volet" in str(cat).lower()   # la colonne « Uw » des volets contient un ΔR
        cur.execute(
            """INSERT INTO produit (ref, categorie, fournisseur_id, designation, dimensions_std, prix_achat_ht,
               coef_marge, prix_vente_ht, temps_pose_h, taux_horaire_ht, uw, delta_r, source_catalogue)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (ref, cat, ids.fournisseur(fourn, True), desig, dims, parse_montant(achat), parse_decimal(coef),
             parse_montant(vente), parse_decimal(pose_h), parse_montant(taux_h),
             None if est_volet else thermique, thermique if est_volet else None, source))

    for r in wb["Regles_RGE_2026"].iter_rows(min_row=2, values_only=True):
        if not r[0]:
            continue
        code, cat, cond, seuil, tva, majo, mention, source = r[:8]
        est_majo = str(code).startswith("MAJ-")
        cur.execute(
            """INSERT INTO regle (code, categorie_regle, type_regle, condition, seuil, taux_tva, majoration_pct, mention, source)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (code, cat, "majoration" if est_majo else "tva", cond, seuil,
             None if est_majo else parse_pct(tva), parse_pct(majo), mention, source))

    for r in wb["Accords_Fournisseurs"].iter_rows(min_row=2, values_only=True):
        if not r[0]:
            continue
        fourn, actif, remise, fin, note = r[:5]
        cur.execute(
            "INSERT INTO accord (fournisseur_id, actif, remise_pct, date_fin, note) VALUES (%s,%s,%s,%s,%s)",
            (ids.fournisseur(fourn, True), str(actif).strip().lower() == "oui", parse_decimal(remise),
             parse_date(fin), note))


def charger_alias(cur) -> None:
    with open(ALIAS_CSV, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            cur.execute(
                "INSERT INTO produit_alias (alias, alias_brut, ref_produit, categorie, confiance, justification) VALUES (%s,%s,%s,%s,%s,%s)",
                (r["alias"], r["alias_brut"], r["ref_produit"] or None, r["categorie"], r["confiance"], r["justification"]))


# ---------------------------------------------------------------- devis et poses

def charger_devis(cur, ids: Ids) -> None:
    for t in lire_csv("tarifs_perso.csv"):
        ids.fournisseur(t["fournisseur_brut"])
    devis = lire_csv("devis.csv")
    # les originaux d'abord (les doublons référencent leur original)
    for d in sorted(devis, key=lambda d: d["doublon_de"] is not None):
        cur.execute(
            """INSERT INTO devis (id, numero_brut, date_devis, date_devis_brut, client_id, ville, objet_brut, montant_ht,
               montant_brut, taux_tva, tva_brut, rge_declare, statut, statut_brut, nb_relances, remarque, source, doublon_de)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'suivi_devis_xlsx',%s)""",
            (d["id"], d["numero_brut"], d["date_devis"], d["date_devis_brut"], ids.client(d["client_nom_brut"]),
             d["ville"], d["objet_brut"], d["montant_ht"], d["montant_brut"], d["taux_tva"], d["tva_brut"],
             bool_csv(d["rge_declare"]), d["statut"], d["statut_brut"], int(d["nb_relances"]), d["remarque"], d["doublon_de"]))
    for l in lire_csv("devis_lignes.csv"):
        cur.execute(
            """INSERT INTO devis_ligne (devis_id, alias, ref_produit, designation, quantite, quantite_connue, prix_unitaire_ht)
               VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (l["devis_id"], l["alias"], l["ref_produit"], l["designation"], int(l["quantite"]),
             bool_csv(l["quantite_connue"]), l["prix_unitaire_ht"]))


def charger_devis_pdf(cur, ids: Ids) -> None:
    """Anciens devis PDF (etl/out/devis_pdf.json) : id = n° normalisé + '-PDF' (les numéros entrent en conflit avec le suivi)."""
    import json
    chemin = OUT / "devis_pdf.json"
    if not chemin.exists():
        return
    for d in json.loads(chemin.read_text(encoding="utf-8")):
        id_ = f"{d['numero_norm']}-PDF"
        cur.execute(
            """INSERT INTO devis (id, numero_brut, client_id, ville, objet_brut, montant_ht, montant_brut, taux_tva, tva_brut,
               rge_declare, attestation_tva, statut, remarque, source)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,FALSE,%s,'inconnu',%s,'devis_pdf')""",
            (id_, d["numero_brut"], ids.client(d["client_nom_brut"]), d["ville"],
             ", ".join(o["designation"] for o in d["ouvrages"]), d["total_ht"], f"{d['fichier_source']} : {d['en_tete']}",
             d["taux_tva"], f"{d['tva']} €", d["attestation_tva"],
             ("contrôle : " + "; ".join(d["controle"])) if d["controle"] else None))
        for o in d["ouvrages"]:
            cur.execute(
                """INSERT INTO devis_ligne (devis_id, alias, ref_produit, designation, quantite, quantite_connue, prix_unitaire_ht, taux_tva)
                   VALUES (%s,%s,(SELECT ref_produit FROM produit_alias WHERE alias = %s),%s,%s,TRUE,%s,%s)""",
                (id_, o["alias"], o["alias"], o["designation"], o["quantite"], o["prix_unitaire_ht"], d["taux_tva"]))
        if d["pose_ht"] is not None:
            cur.execute(
                """INSERT INTO devis_ligne (devis_id, designation, quantite, quantite_connue, prix_unitaire_ht, taux_tva)
                   VALUES (%s,'Pose et dépose',1,TRUE,%s,%s)""", (id_, d["pose_ht"], d["taux_tva"]))


def charger_poses(cur, ids: Ids) -> None:
    for p in lire_csv("poses.csv"):
        cur.execute(
            """INSERT INTO pose (semaine, jour, equipe, client_id, adresse, ouvrage, heures_prevues, heures_reelles, note)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (p["semaine"], p["jour"], p["equipe"], ids.client(p["client_nom_brut"]), p["adresse"], p["ouvrage"],
             p["heures_prevues"], p["heures_reelles"], p["note"]))


def charger_factures(cur, ids: Ids) -> None:
    """E2 : factures fournisseurs extraites (etl/out/factures.json)."""
    import json
    chemin = OUT / "factures.json"
    if not chemin.exists():
        return
    for f in json.loads(chemin.read_text(encoding="utf-8")):
        cur.execute(
            """INSERT INTO facture_fournisseur (fournisseur_id, numero, date_facture, total_ht, tva, ttc,
               statut_extraction, methode_extraction, mention, controle, fichier_source)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (ids.fournisseur(f.get("fournisseur_nom") or f["fournisseur_brut"]), f["numero"], f["date"], f["total_ht"], f["tva"], f["ttc"],
             f["statut_extraction"], f["methode_extraction"], f["mention"],
             "; ".join(f["erreurs_format"] + f["controle"]) or "OK", f["fichier_source"]))
        fid = cur.fetchone()[0]
        for l in f["lignes"]:
            cur.execute(
                """INSERT INTO facture_fournisseur_ligne (facture_id, ref_brute, designation, quantite, pu_ht, alias, ref_produit, prix_achat_ref)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (fid, l["ref"], l["designation"], l["quantite"], l["pu_ht"], l["alias"], l["ref_produit"], l["prix_achat_ref"]))


def charger_compta(cur, ids: Ids) -> None:
    """E3 : écritures comptables (etl/out/compta.csv). Mémorise l'id SQL de chaque ligne (ordre du CSV)."""
    chemin = OUT / "compta.csv"
    ids.compta = []
    if not chemin.exists():
        return
    for e in lire_csv("compta.csv"):
        cur.execute(
            """INSERT INTO ecriture_compta (journal, date_ecriture, compte_num, compte_lib, piece_ref, libelle, debit, credit,
               client_id, fournisseur_id, est_avoir, anomalie) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (e["journal"], e["date_ecriture"], e["compte_num"], e["compte_lib"], e["piece_ref"], e["libelle"],
             e["debit"], e["credit"], ids.client(e["client_nom_brut"]) if e["client_nom_brut"] else None,
             ids.fournisseur(e["fournisseur_brut"]) if e["fournisseur_brut"] else None,
             bool_csv(e["est_avoir"]), e["anomalie"]))
        ids.compta.append(cur.fetchone()[0])


def charger_rapprochements(cur, ids: Ids) -> None:
    """E3 : rapprochements calculés par etl/rapprochement.py."""
    import json
    chemin = OUT / "rapprochements.json"
    if not chemin.exists():
        return
    r = json.loads(chemin.read_text(encoding="utf-8"))
    for x in r["devis_ventes"]:
        cur.execute("INSERT INTO rapprochement_devis_facture VALUES (%s,%s,%s,%s)",
                    (x["devis_id"], x["piece_ref"], x["score"], x["methode"]))
    for x in r["encaissements_ventes"]:
        cur.execute("INSERT INTO rapprochement_encaissement VALUES (%s,%s,%s,%s)",
                    (x["piece_ref_facture"], ids.compta[x["ligne_compta"]], x["score"], x["methode"]))
    for x in r["factures_achats"]:
        cur.execute("UPDATE facture_fournisseur SET ecriture_compta_id = %s WHERE fichier_source = %s",
                    (ids.compta[x["ligne_compta"]], x["fichier_source"]))


# Étapes supplémentaires, exécutées dans l'ordre après devis et poses.
ETAPES_SUPPLEMENTAIRES: list = [charger_devis_pdf, charger_factures, charger_compta, charger_rapprochements]


def appliquer_sql(cur, fichier: Path) -> None:
    cur.execute(fichier.read_text(encoding="utf-8"))


def main() -> None:
    with connexion() as conn, conn.cursor() as cur:
        appliquer_sql(cur, DB_DIR / "schema.sql")
        ids = Ids(cur)
        charger_referentiel(cur, ids)
        charger_alias(cur)
        charger_devis(cur, ids)
        charger_poses(cur, ids)
        for etape in ETAPES_SUPPLEMENTAIRES:
            etape(cur, ids)
        if (DB_DIR / "views.sql").exists():
            appliquer_sql(cur, DB_DIR / "views.sql")
        conn.commit()
        for t in ("produit", "regle", "accord", "fournisseur", "client", "produit_alias", "devis", "devis_ligne", "pose",
                  "facture_fournisseur", "facture_fournisseur_ligne", "ecriture_compta"):
            cur.execute(f"SELECT count(*) FROM {t}")
            print(f"{t:>15} : {cur.fetchone()[0]}")


if __name__ == "__main__":
    main()
