"""Tests de l'extraction des factures scannées (E2)."""
import copy
from decimal import Decimal

import pytest

from etl.ocr_factures import CACHE_LLM, charger_transcription, comparer, controle_arithmetique, extraire_tout, valider

FACTURES = charger_transcription()
transcription = pytest.mark.skipif(not FACTURES, reason="transcription manuelle absente (fichier local facultatif)")
extractions = pytest.mark.skipif(not FACTURES and not any(CACHE_LLM.glob("*.json")),
                                 reason="ni transcription ni extraction LLM en cache (python -m etl.run_all)")


@transcription
def test_transcription_couvre_les_6_scans_et_reste_coherente():
    assert len(FACTURES) == 6
    for brut in FACTURES:
        f, erreurs = valider(brut)
        assert erreurs == [], (brut["fichier"], erreurs)
        assert controle_arithmetique(f) == [], brut["fichier"]


@transcription
def test_controle_detecte_une_ligne_mal_lue():
    brut = copy.deepcopy(FACTURES[0])
    brut["lignes"][0]["pu_ht"] = 349.97          # 394,97 mal lu
    f, _ = valider(brut)
    assert any("Σ lignes" in e for e in controle_arithmetique(f))


@transcription
def test_controle_detecte_un_ttc_faux():
    brut = copy.deepcopy(FACTURES[0])
    brut["ttc"] = 11246.60
    f, _ = valider(brut)
    assert any("TTC" in e for e in controle_arithmetique(f))


@transcription
def test_validation_refuse_les_valeurs_invalides():
    brut = copy.deepcopy(FACTURES[0])
    brut["lignes"][0]["quantite"] = "six"
    brut["date"] = "hier"
    brut["fournisseur"] = "Inconnu SARL"
    _, erreurs = valider(brut)
    assert len(erreurs) == 3


@transcription
def test_comparer_mesure_la_precision():
    verite, _ = valider(FACTURES[1])
    llm_brut = copy.deepcopy(FACTURES[1])
    llm_brut["lignes"][1]["quantite"] = 3                       # une ligne fausse
    llm_brut["lignes"].append({"ref": "X", "designation": "inventée", "quantite": 1, "pu_ht": 10})
    llm, _ = valider(llm_brut)
    p = comparer(llm, verite)
    assert p == {"entete_ok": 6, "entete_total": 6, "lignes_ok": 2, "lignes_total": 3, "lignes_en_trop": 2}


@extractions
def test_extraction_complete_et_rapprochement():
    factures, _ = extraire_tout(appeler_llm=False)
    assert len(factures) == 6
    # avec la transcription : tout est ok ; avec le cache LLM : seule la correction proposée du fournisseur reste à confirmer
    assert all(f["statut_extraction"] == "ok" or all("à confirmer" in e for e in f["erreurs_format"]) for f in factures)
    assert all(f["fournisseur"] for f in factures)
    lignes = [l for f in factures for l in f["lignes"]]
    assert all(l["alias"] for l in lignes)                      # toutes les références sont reconnues
    # seuls les volets battants bois n'ont pas d'équivalent au référentiel
    assert {l["alias"] for l in lignes if l["ref_produit"] is None} == {"vbbois"}
    assert all(l["prix_achat_ref"] is not None for l in lignes)
    fpvc = next(l for f in factures if f["numero"] == "FA4288" for l in f["lignes"] if l["ref"] == "FENPVC2V")
    assert fpvc["ref_produit"] == "PVC-FEN-CONF-04" and fpvc["prix_achat_ref"] == Decimal("379.44")


@transcription
def test_fournisseur_mal_lu_est_rapproche_mais_reste_a_verifier():
    brut = copy.deepcopy(FACTURES[4])
    brut["fournisseur"] = "MENUIS'OUEST"          # erreur réelle du LLM sur scan_Numérisation_20260392
    f, erreurs = valider(brut)
    assert f["fournisseur"] == "menuiz-ouest" and f["fournisseur_nom"] == "Menuiz'Ouest"
    assert erreurs and "à confirmer" in erreurs[0]
    brut["fournisseur"] = "Scierie Dupont"
    f, erreurs = valider(brut)
    assert f["fournisseur"] is None and "inconnu" in erreurs[0]
