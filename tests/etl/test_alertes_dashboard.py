"""Tests E4, E10, E11 : éligibilité TVA, devis PDF, alertes et routes du lot A.

Les tests marqués `db` lisent la base chargée par `python -m etl.run_all` ; ils sont ignorés si Postgres ne répond pas.
"""
import datetime as dt
import os
from decimal import Decimal

import pytest

from etl.clean_devis_pdf import lire_tout
from etl.regles import eligibilite_tva

PRODUITS = {
    "FEN": {"categorie": "Fenêtres Alu", "uw": Decimal("1.30"), "delta_r": None},
    "FEN-MAUVAISE": {"categorie": "Fenêtres PVC", "uw": Decimal("1.50"), "delta_r": None},
    "BAIE": {"categorie": "Baies Vitrées", "uw": Decimal("1.40"), "delta_r": None},
    "VR-022": {"categorie": "Volets Roulants", "uw": None, "delta_r": Decimal("0.22")},
    "VR-025": {"categorie": "Volets Roulants", "uw": None, "delta_r": Decimal("0.25")},
    "DRESSING": {"categorie": "Agencement sur mesure", "uw": None, "delta_r": None},
}
REGLES = {c: {"taux": t, "mention": "m", "source": "s"} for c, t in {
    "RGE-FEN-01": Decimal("0.055"), "RGE-BAIE-02": Decimal("0.055"), "RGE-PORTE-03": Decimal("0.055"),
    "RGE-VOLET-04": Decimal("0.055"), "TVA-RENO-STD-05": Decimal("0.10"), "TVA-NEUF-AGENC-06": Decimal("0.20")}.items()}


@pytest.mark.parametrize("ref,logement,regle,taux", [
    ("FEN", True, "RGE-FEN-01", "0.055"),            # Uw 1,30 ≤ 1,30 : limite incluse
    ("FEN-MAUVAISE", True, "TVA-RENO-STD-05", "0.10"),
    ("BAIE", True, "RGE-BAIE-02", "0.055"),          # Uw 1,40 ≤ 1,40
    ("VR-022", True, "TVA-RENO-STD-05", "0.10"),     # ΔR 0,22 n'est PAS > 0,22 (défaut n°3 du prototype)
    ("VR-025", True, "RGE-VOLET-04", "0.055"),
    ("DRESSING", True, "TVA-NEUF-AGENC-06", "0.20"),
    ("FEN", False, "TVA-NEUF-AGENC-06", "0.20"),     # logement < 2 ans
])
def test_eligibilite_tva(ref, logement, regle, taux):
    e = eligibilite_tva(ref, logement, PRODUITS, REGLES)
    assert (e["regle"], e["taux"]) == (regle, Decimal(taux))


def test_eligibilite_produit_hors_referentiel():
    e = eligibilite_tva(None, True, PRODUITS, REGLES)
    assert e["taux"] is None and not e["eligible_reduit"]


def test_age_logement_inconnu_est_dit():
    assert "supposé" in eligibilite_tva("FEN", None, PRODUITS, REGLES)["raison"]


def test_devis_pdf():
    devis = {d["fichier_source"]: d for d in lire_tout()}
    assert len(devis) == 5
    p3 = devis["devis_Pasquier_3.pdf"]
    assert p3["numero_norm"] == "D2026-099" and p3["client_norm"] == "bertrand lemoine"   # nom de fichier trompeur
    assert p3["taux_tva"] == Decimal("0.0550") and p3["attestation_tva"] is False and p3["controle"] == []
    assert devis["devis_Tilleuls_1.pdf"]["numero_norm"] == "D2026-090"                      # « DV90 »
    assert any("pose non chiffrée" in c for c in devis["devis_Tilleuls_2.pdf"]["controle"])


# ---------------------------------------------------------------- base chargée

def _db_ok() -> bool:
    try:
        import psycopg
        from dotenv import load_dotenv
        load_dotenv()
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=2) as c:
            c.execute("SELECT 1 FROM alerte LIMIT 1")
        return True
    except Exception:
        return False


db = pytest.mark.skipif(not _db_ok(), reason="Postgres non chargé (python -m etl.run_all)")


@pytest.fixture(scope="module")
def client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.app.routers import alertes, dashboard, devis
    app = FastAPI()
    for r in (dashboard.router, alertes.router, devis.router):
        app.include_router(r)
    return TestClient(app)


@db
def test_alertes_attendues(client):
    from etl.alertes import generer
    from etl.load_sql import connexion
    with connexion() as conn, conn.cursor() as cur:
        types = {a["type"] for a in generer(cur, dt.date(2026, 12, 16))}
        conn.commit()
    # les 3 anomalies citées par la piste 4 du LISEZ-MOI
    assert {"tva_reduite_sans_attestation", "heures_pose_depassees", "achat_hors_accord"} <= types
    r = client.get("/alertes", params={"type": "facture_extraction_a_verifier"}).json()
    assert all("à confirmer" in a["message"] for a in r["alertes"])
    r = client.get("/alertes", params={"type": "tva_reduite_sans_attestation"}).json()
    assert {a["objet_id"] for a in r["alertes"]} == {"D2026-099-PDF", "D2026-098-PDF"}
    r = client.get("/alertes", params={"type": "accord_expire"}).json()
    assert [a["objet_id"] for a in r["alertes"]] == ["Millet Portes & Fenêtres"]
    assert all(a["source"] for a in client.get("/alertes").json()["alertes"])   # chaque alerte est sourcée


@db
def test_dashboard(client):
    r = client.get("/dashboard", params={"date_ref": "2026-12-16", "semaine": 2}).json()
    k = r["kpis"]
    assert k["devis_signes"] == 30 and k["devis_sans_statut"] == 22
    assert k["taux_signature"] == pytest.approx(30 / 73, abs=1e-3)
    assert k["devis_en_cours"] == 36
    assert len(r["ca_mensuel"]) == 12
    assert k["ca_signe_ht"] == 157238.0
    assert len(r["chantiers_semaine"]["poses"]) > 0


@db
def test_devis_detail(client):
    r = client.get("/devis/D2026-001").json()
    assert r["devis"]["client"] == "Mme Pasquier"
    assert {l["designation"] for l in r["lignes"]} == {"Porte d'entrée alu", "Fenêtre alu 1 vantail", "Volet battant bois"}
    assert any(a["type"] == "tva_reduite_produit_non_eligible" for a in r["alertes"])
    assert client.get("/devis/D9999-999").status_code == 404
    assert len(client.get("/devis", params={"statut": "signe"}).json()) == 30
