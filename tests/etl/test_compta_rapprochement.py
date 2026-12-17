"""Tests de la lecture de la compta et des rapprochements (E3)."""
from decimal import Decimal

from etl.load_compta import anomalies, parser
from etl.rapprochement import (
    _attribuer, agreger, devis_vers_ventes, encaissements_vers_ventes, factures_vers_achats,
)

D0 = Decimal(0)


def test_parser_lit_tout_l_export():
    ecritures = parser()
    assert len(ecritures) == 219
    assert {e["journal"] for e in ecritures} == {"VE", "AC", "BQ"}
    assert all(e["date_ecriture"] is not None for e in ecritures)
    ve = [e for e in ecritures if e["journal"] == "VE"]
    assert len(ve) == 85 and all(e["client_nom_brut"] for e in ve)
    assert all(e["fournisseur_brut"] for e in ecritures if e["journal"] == "AC")
    # latin-1 bien décodé
    assert any("Résidence" in (e["client_nom_brut"] or "") for e in ve)


def test_anomalies():
    assert anomalies("BQ", "VIR CLIENT", Decimal(10), Decimal(10)) == ["debit_et_credit"]
    assert anomalies("BQ", "VIR CLIENT", D0, D0) == ["montant_vide"]
    assert anomalies("BQ", "VIR CLIENT ?", D0, Decimal(5)) == ["encaissement_au_credit", "libelle_incertain"]
    assert anomalies("AC", "KPRO avoir", Decimal(5), D0) == ["avoir_au_debit"]
    assert anomalies("VE", "Fact M. Hamon", D0, Decimal(5)) == []


def _devis(id_, client, montant, tva, date, statut="signe"):
    return {"id": id_, "client_norm": client, "montant_ht": str(montant), "taux_tva": tva, "date_devis": date, "statut": statut}


def _ve(piece, client, montant, date):
    return {"journal": "VE", "piece_ref": piece, "client_nom_brut": client, "credit": str(montant), "debit": "",
            "date_ecriture": date, "libelle": f"Fact {client}"}


def test_devis_vers_ventes_exact_approche_et_refus():
    devis = [_devis("D1", "hamon", 1000, "0.1000", "2026-03-01"),
             _devis("D2", "hamon", 2000, "0.0550", "2026-03-01"),
             _devis("D3", "hamon", 500, "0.2000", "2026-05-01"),
             _devis("D4", "hamon", 999, "0.2000", "2026-01-01", statut="envoye")]
    ventes = [_ve("F1", "M. Hamon", "1100.00", "2026-03-10"),     # D1 exact TTC 10 %
              _ve("F2", "M. Hamon", "2130.00", "2026-04-01"),     # D2 approché (2110 attendu, +0,9 %)
              _ve("F3", "M. Hamon", "600.00", "2026-04-01"),      # D3 : facture antérieure au devis -> refus
              _ve("F4", "Mme Nguyen", "1100.00", "2026-03-10")]   # autre client -> refus
    r = {x["devis_id"]: x for x in devis_vers_ventes(devis, ventes)}
    assert r["D1"]["piece_ref"] == "F1" and r["D1"]["score"] == 1.0
    assert r["D2"]["piece_ref"] == "F2" and r["D2"]["score"] < 0.5
    assert "D3" not in r and "D4" not in r


def test_encaissement_exact_dans_le_delai():
    compta = [_ve("F1", "M. Hamon", "1100.00", "2026-03-10"),
              {"journal": "BQ", "libelle": "VIR CLIENT", "debit": "1100.00", "credit": "", "date_ecriture": "2026-04-01"},
              {"journal": "BQ", "libelle": "VIR CLIENT", "debit": "1100.00", "credit": "", "date_ecriture": "2026-01-01"}]
    r = encaissements_vers_ventes(compta)
    assert r == [{"piece_ref_facture": "F1", "ligne_compta": 1, "score": 0.978, "methode": "montant_exact+delai_120j"}]


def test_facture_fournisseur_vers_achat():
    factures = [{"fichier_source": "a.jpg", "fournisseur": "kpro", "date": "2026-01-27", "total_ht": 9371.72, "ttc": 11246.06}]
    compta = [{"journal": "AC", "libelle": "KPRO fact", "debit": "11246.06", "credit": "", "date_ecriture": "2026-02-10"},
              {"journal": "AC", "libelle": "Leroy", "debit": "11246.06", "credit": "", "date_ecriture": "2026-02-10"}]
    assert factures_vers_achats(factures, compta) == [
        {"fichier_source": "a.jpg", "ligne_compta": 0, "score": 1.0, "methode": "fournisseur+ttc_exact+60j"}]


def test_attribution_un_pour_un():
    r = _attribuer([(0.4, "D1", "F1", "m"), (1.0, "D2", "F1", "m"), (0.9, "D1", "F2", "m")])
    assert sorted((a, b) for _, a, b, _ in r) == [("D1", "F2"), ("D2", "F1")]


def test_agregats_mensuels():
    devis = [_devis("D1", "hamon", 1000, "0.1000", "2026-03-01")]
    compta = [_ve("F1", "M. Hamon", "1100.00", "2026-03-10"),
              {"journal": "BQ", "libelle": "VIR CLIENT ?", "debit": "", "credit": "500.00", "date_ecriture": "2026-04-01"},
              {"journal": "BQ", "libelle": "LOYER ATELIER", "debit": "900.00", "credit": "", "date_ecriture": "2026-04-01"}]
    agg = agreger(devis, compta)
    assert agg["mois"]["2026-03"]["signe_ht"] == Decimal(1000)
    assert agg["mois"]["2026-03"]["facture"] == Decimal("1100.00")
    assert agg["mois"]["2026-04"]["encaisse"] == Decimal("500.00")   # le loyer n'est pas un encaissement
    assert agg["clients"]["hamon"]["nb_factures"] == 1
