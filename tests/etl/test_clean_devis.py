"""Tests du nettoyage du suivi des devis (E1). Chaque format rencontré dans le tableur a son cas."""
import datetime as dt
from decimal import Decimal

import pytest

from etl.clean_devis import deduire_quantites, nettoyer, norm_statut, parse_relance
from etl.common import (
    norm_cle, norm_client, norm_fournisseur, norm_numero_devis, parse_date, parse_montant, parse_tva,
)


@pytest.mark.parametrize("brut,attendu", [
    (dt.datetime(2026, 11, 28), dt.date(2026, 11, 28)),
    ("11/10", dt.date(2026, 10, 11)),
    ("02/09/2026", dt.date(2026, 9, 2)),
    ("17-05-26", dt.date(2026, 5, 17)),
    ("20261022", dt.date(2026, 10, 22)),
    ("2026-12-31", dt.date(2026, 12, 31)),
    ("31/02", None),
    ("n'importe quoi", None),
    (None, None),
])
def test_parse_date(brut, attendu):
    assert parse_date(brut) == attendu


@pytest.mark.parametrize("brut,attendu", [
    (7920, Decimal("7920.00")),
    ("2910", Decimal("2910.00")),
    ("8 330€", Decimal("8330.00")),
    ("8600 €", Decimal("8600.00")),
    ("~2150", Decimal("2150.00")),
    ("7525,08", Decimal("7525.08")),
    ("1 470,00 €", Decimal("1470.00")),
    ("?", None),
    (None, None),
])
def test_parse_montant(brut, attendu):
    assert parse_montant(brut) == attendu


@pytest.mark.parametrize("brut,taux,rge", [
    ("5,5 RGE", Decimal("0.055"), True),
    ("5,5", Decimal("0.055"), False),
    ("5.5%", Decimal("0.055"), False),
    ("10", Decimal("0.10"), False),
    ("10%", Decimal("0.10"), False),
    ("20", Decimal("0.20"), False),
    ("?", None, False),
    (None, None, False),
    ("7", None, False),
])
def test_parse_tva(brut, taux, rge):
    assert parse_tva(brut) == (taux, rge)


@pytest.mark.parametrize("brut,attendu", [
    ("D2026-001", "D2026-001"), ("D2", "D2026-002"), ("2026/7", "D2026-007"), ("D11", "D2026-011"),
    ("XYZ", None),
])
def test_norm_numero_devis(brut, attendu):
    assert norm_numero_devis(brut) == attendu


@pytest.mark.parametrize("brut,attendu", [
    ("SIGNE", ("signe", 0)), ("signé", ("signe", 0)), ("ok", ("signe", 0)),
    ("envoyé", ("envoye", 0)), ("en attente", ("envoye", 0)), ("relancé 2x", ("relance", 2)),
    ("perdu", ("perdu", 0)), ("à refaire", ("a_refaire", 0)), (None, ("inconnu", 0)),
])
def test_norm_statut(brut, attendu):
    assert norm_statut(brut) == attendu


@pytest.mark.parametrize("brut,attendu", [("x", 1), ("oui", 1), ("2", 2), (None, 0), ("", 0)])
def test_parse_relance(brut, attendu):
    assert parse_relance(brut) == attendu


def test_norm_client():
    assert norm_client("MME PASQUIER") == norm_client("Mme Pasquier") == "pasquier"
    assert norm_client("M. et Mme Gaudin") == "gaudin"
    assert norm_client("M. DROUET") == "drouet"
    assert norm_client("Copro. Résidence du Lac") == "copro residence du lac"


def test_norm_cle_unifie_les_references():
    assert norm_cle("FEN BOIS 2V") == norm_cle("FEN-BOIS-2V") == "fenbois2v"
    assert norm_cle("Porte d'entrée alu") == "portedentreealu"


def test_norm_fournisseur():
    assert norm_fournisseur("kpro")[0] == norm_fournisseur("Kpro (nouveau tarif?)")[0] == norm_fournisseur("KPRO avoir")[0] == "kpro"
    assert norm_fournisseur("FENÊTRALU SAS")[0] == norm_fournisseur("FenêtrAlu")[0] == "fenetralu"
    assert norm_fournisseur("Inconnu SARL") is None


def test_deduire_quantites_unique():
    tarifs = {"pe": {"prix_vente_ht": Decimal(2150)}, "vb": {"prix_vente_ht": Decimal(380)}}
    # D2 : porte d'entrée alu + volet battant bois = 2910 -> 1 porte + 2 volets
    assert deduire_quantites(["pe", "vb"], Decimal(2910), tarifs) == [[1, 2]]


def test_deduire_quantites_impossible():
    tarifs = {"pe": {"prix_vente_ht": Decimal(2150)}}
    assert deduire_quantites(["pe"], Decimal(1000), tarifs) == []
    assert deduire_quantites(["inconnu"], Decimal(1000), tarifs) == []


def test_nettoyage_complet_du_tableur():
    devis, lignes, tarifs, journal = nettoyer()
    gardes = [d for d in devis if not d.doublon_de]
    assert len(gardes) == 95
    assert sum(1 for d in devis if d.doublon_de) == 3          # les 3 lignes « DOUBLON »
    assert len({d.id for d in devis}) == len(devis)            # identifiants uniques
    assert all(d.date_devis and d.montant_ht for d in gardes)  # aucune date ni montant perdu
    assert len(tarifs) == 8
    # chaque ligne d'ouvrage a un alias connu ; seul le volet battant bois n'a pas d'équivalent référentiel
    assert {l["alias"] for l in lignes if l["ref_produit"] is None} == {"voletbattantbois"}
    # quantités : la somme quantité x prix retombe sur le montant quand elles sont déduites
    par_devis = {}
    for l in lignes:
        if l["quantite_connue"]:
            par_devis[l["devis_id"]] = par_devis.get(l["devis_id"], 0) + l["quantite"] * l["prix_unitaire_ht"]
    for d in gardes:
        if d.quantites_deduites == "unique":
            assert par_devis[d.id] == Decimal(d.montant_ht)
