"""B4 : outils du graphe (contrat entre les lots)."""
import inspect
from datetime import date, datetime
from decimal import Decimal

import pytest

from etl import regles as stub_lot_a
from graph import tools
from graph.load_graph import lire_referentiel

AUJOURDHUI = date(2026, 12, 16)


def test_signatures_du_contrat():
    attendu = {
        "produit": ["ref"],
        "eligibilite_tva": ["ref", "logement_plus_2_ans"],
        "majorations": ["depose_totale", "etage", "sans_ascenseur", "hyper_centre"],
        "accord": ["fournisseur", "a_la_date"],
        "ask": ["question"],
    }
    for nom, params in attendu.items():
        assert list(inspect.signature(getattr(tools, nom)).parameters) == params, nom


# ---------------------------------------------------------------- produit

def test_produit_avec_sa_source(graphe):
    p = tools.produit("KL-BAIE-ALU-02")
    assert p["source_catalogue"] == "Tarif K-Line 2025 p.78" and p["fournisseur"] == "K-Line"
    assert (p["uw"], p["ud"], p["delta_r"], p["prix_vente_ht"], p["temps_pose_h"]) == (1.40, None, None, 1470.0, 4.5)


def test_grandeurs_distinctes_dans_la_fiche(graphe):
    assert tools.produit("VR-SOLAIRE-BUB-08")["delta_r"] == 0.22 and tools.produit("VR-SOLAIRE-BUB-08")["uw"] is None
    assert tools.produit("KL-PORTE-ALU-03")["ud"] == 1.10 and tools.produit("KL-PORTE-ALU-03")["uw"] is None


@pytest.mark.parametrize("ref", ["INCONNU-99", "", None, "VB-BOIS"])
def test_produit_inconnu(graphe, ref):
    assert tools.produit(ref) is None


# ---------------------------------------------------------------- TVA

@pytest.mark.parametrize("ref,logement,taux,regle,raison", [
    ("KL-FEN-ALU-01", True, 0.055, "RGE-FEN-01", "Uw 1,30 ≤ 1,30 : vérifié"),
    ("KL-BAIE-ALU-02", True, 0.055, "RGE-BAIE-02", "Uw 1,40 ≤ 1,40 : vérifié"),
    ("KL-BAIE-GALAND-14", True, 0.055, "RGE-BAIE-02", "Uw 1,40 ≤ 1,40 : vérifié"),
    ("KL-PORTE-ALU-03", True, 0.055, "RGE-PORTE-03", "Ud 1,10 ≤ 1,40 : vérifié"),
    ("VR-ELEC-SOMFY-09", True, 0.055, "RGE-VOLET-04", "ΔR 0,25 > 0,22 : vérifié"),
    ("VR-SOLAIRE-BUB-08", True, 0.10, "TVA-RENO-STD-05", "ΔR 0,22 > 0,22 : non vérifié, RGE-VOLET-04 écartée, taux rénovation"),
    ("AGENC-DRESSING-10", True, 0.20, "TVA-NEUF-AGENC-06", "agencement mobilier : taux normal"),
    ("AGENC-BIBLIO-12", False, 0.20, "TVA-NEUF-AGENC-06", "agencement mobilier : taux normal"),
    ("KL-FEN-ALU-01", False, 0.20, "TVA-NEUF-AGENC-06", "logement de moins de 2 ans : taux normal"),
])
def test_eligibilite_tva(graphe, ref, logement, taux, regle, raison):
    e = tools.eligibilite_tva(ref, logement)
    assert (e["taux"], e["regle"], e["raison"]) == (taux, regle, raison)
    assert e["eligible_reduit"] == (taux == 0.055)
    assert e["mention"] and e["source"] and e["source_catalogue"]


def test_format_du_contrat(graphe):
    e = tools.eligibilite_tva("KL-FEN-ALU-01", True)
    assert {"taux", "regle", "mention", "source", "raison", "eligible_reduit"} <= set(e)
    assert e["source"].startswith("CGI Art. 278-0 bis A") and "278-0 bis A" in e["mention"]


def test_age_du_logement_inconnu_est_dit(graphe):
    e = tools.eligibilite_tva("KL-FEN-ALU-01", None)
    assert e["taux"] == 0.055 and "supposé" in e["raison"]


def test_limite_sw_rappelee_seulement_pour_les_fenetres(graphe):
    assert "Sw" in tools.eligibilite_tva("KL-FEN-ALU-01", True)["limites"][0]
    assert tools.eligibilite_tva("KL-BAIE-ALU-02", True)["limites"] == []
    assert tools.eligibilite_tva("KL-FEN-ALU-01", False)["limites"] == []   # la règle RGE n'est pas celle appliquée


@pytest.mark.parametrize("ref", ["VB-BOIS", "Volet battant bois"])
def test_volet_battant_bois_non_justifiable(graphe, ref):
    e = tools.eligibilite_tva(ref, True)
    assert e["taux"] is None and e["regle"] is None and not e["eligible_reduit"]
    assert "aucun équivalent" in e["raison"] and e["equivalent_propose"] is None


def test_designation_de_bruno_propose_un_equivalent_sans_trancher(graphe):
    e = tools.eligibilite_tva("FEN-ALU-1V", True)
    assert e["taux"] is None and e["equivalent_propose"]["ref"] == "KL-FEN-ALU-01"
    assert e["equivalent_propose"]["confiance"] == "moyenne"


@pytest.mark.parametrize("ref", ["INCONNU-99", "", None])
def test_reference_inconnue_sans_taux_invente(graphe, ref):
    e = tools.eligibilite_tva(ref, True)
    assert e["taux"] is None and "non justifiable" in e["raison"]


def test_meme_conclusion_que_le_stub_du_lot_a(graphe):
    """Le graphe doit donner la même règle et le même taux que etl/regles.py pour les 14 produits, dans les 3 cas."""
    ref = lire_referentiel()
    dec = lambda v: None if v is None else Decimal(str(v))
    produits = {p["ref"]: {"categorie": p["categorie"], "uw": dec(p["uw"] if p["uw"] is not None else p["ud"]),
                           "delta_r": dec(p["delta_r"])} for p in ref["produits"]}
    regles = {r["code"]: {"taux": dec(r["taux_tva"]), "mention": r["mention"], "source": r["source"]} for r in ref["regles_tva"]}
    for code_produit in produits:
        for logement in (True, False, None):
            attendu = stub_lot_a.eligibilite_tva(code_produit, logement, produits, regles)
            obtenu = tools.eligibilite_tva(code_produit, logement)
            assert (obtenu["regle"], obtenu["taux"], obtenu["eligible_reduit"]) == \
                   (attendu["regle"], float(attendu["taux"]), attendu["eligible_reduit"]), (code_produit, logement)


# ---------------------------------------------------------------- majorations

def test_majorations(graphe):
    m = tools.majorations(depose_totale=True, etage=3, sans_ascenseur=True, hyper_centre=False)
    assert [(x["code"], x["pct"], x["type"]) for x in m] == [("MAJ-CHNT-ACCES-08", 0.15, "acces"), ("MAJ-CHNT-DEPOSE-07", 0.25, "depose")]
    assert all(x["mention"] and x["source"] and "taux" not in x for x in m)


@pytest.mark.parametrize("args,codes", [
    ((False, None, False, False), []),
    ((False, 1, True, False), []),
    ((False, 2, True, False), ["MAJ-CHNT-ACCES-08"]),
    ((False, None, True, True), ["MAJ-CHNT-CENTRE-09"]),
    ((None, "3", "oui", None), []),   # valeurs non booléennes : rien n'est déclenché par erreur
])
def test_majorations_cas_limites(graphe, args, codes):
    assert [m["code"] for m in tools.majorations(*args)] == codes


# ---------------------------------------------------------------- accords

def test_accord_actif_qui_expire_bientot(graphe):
    a = tools.accord("K-Line", AUJOURDHUI)
    assert (a["actif"], a["remise_pct"], a["date_fin"]) == (True, 8.0, date(2026, 12, 31))
    assert "expire dans 15 jour" in a["alerte"]


def test_accord_actif_sans_alerte_loin_de_l_echeance(graphe):
    assert tools.accord("k line", date(2026, 6, 1))["alerte"] is None


def test_accord_expire_malgre_le_booleen(graphe):
    """Défaut n°2 du prototype : « Oui » dans l'Excel ne suffit pas, la date de fin compte."""
    a = tools.accord("Deceuninck", date(2027, 1, 1))
    assert (a["actif"], a["remise_pct"], a["remise_negociee_pct"]) == (False, 0.0, 5.0)
    assert "expiré depuis le 31/12/2026" in a["alerte"]


def test_millet_expire_au_30_juin(graphe):
    a = tools.accord("Millet Portes & Fenêtres", AUJOURDHUI)
    assert (a["actif"], a["remise_pct"], a["date_fin"]) == (False, 0.0, date(2026, 6, 30))
    assert "30/06/2026" in a["alerte"]


@pytest.mark.parametrize("nom", ["Bubendorff", "Somfy / Bubendorff", "Deceuninck", "K-Line"])
def test_les_quatre_autres_accords_expirent_le_31_decembre(graphe, nom):
    assert tools.accord(nom, AUJOURDHUI)["date_fin"] == date(2026, 12, 31)
    assert tools.accord(nom, date(2026, 12, 31))["actif"] and not tools.accord(nom, date(2027, 1, 1))["actif"]


@pytest.mark.parametrize("nom", ["KPRO Menuiseries", "FenêtrAlu", "Menuiz'Ouest", "Fournisseur Imaginaire", ""])
def test_fournisseurs_reels_de_bruno_sans_accord(graphe, nom):
    a = tools.accord(nom, AUJOURDHUI)
    assert (a["actif"], a["remise_pct"], a["date_fin"]) == (False, 0.0, None) and "aucun accord-cadre" in a["alerte"]


def test_fabrication_interne_sans_alerte(graphe):
    a = tools.accord("Atelier Michel (Fabrication)", AUJOURDHUI)
    assert a["actif"] is False and a["alerte"] is None and a["fabrication_interne"] is True


def test_accord_accepte_un_datetime(graphe):
    assert tools.accord("K-Line", datetime(2026, 12, 16, 9, 30))["jours_restants"] == 15


# ---------------------------------------------------------------- ask

def test_ask_respecte_le_format(graphe, monkeypatch):
    from graph import ask as moteur
    monkeypatch.setattr(moteur, "complete_json", None)   # pas d'appel réseau dans les tests
    monkeypatch.setattr(moteur.repondre, "__defaults__", (None, None))
    r = tools.ask("Quelle TVA pour KL-FEN-ALU-01 ?")
    assert set(r) >= {"reponse", "sources", "requetes"} and "RGE-FEN-01" in r["reponse"]
    assert all(isinstance(x, str) for x in r["sources"] + r["requetes"])
