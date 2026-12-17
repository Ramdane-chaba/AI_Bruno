"""Faux référentiel pour tester le calcul sans Neo4j : valeurs recopiées du référentiel (2-Referentiels-Ateliers-Michel.xlsx)."""
import datetime as dt

import pytest

PRODUITS = {
    "KL-FEN-ALU-01": {"ref": "KL-FEN-ALU-01", "designation": "Fenêtre 2 vantaux ouvrant caché KL-AIR", "categorie": "Fenêtres Alu",
                      "famille": "fenetre", "fournisseur": "K-Line", "dimensions_std": "115 x 100 cm", "prix_achat_ht": 420.0,
                      "prix_vente_ht": 609.0, "temps_pose_h": 2.5, "taux_horaire_ht": 55.0, "source_catalogue": "Tarif K-Line 2025 p.42"},
    "AGENC-DRESSING-10": {"ref": "AGENC-DRESSING-10", "designation": "Dressing sur mesure", "categorie": "Agencement",
                          "famille": "agencement", "fournisseur": "Atelier Michel (Fabrication)", "dimensions_std": "250 x 200 cm",
                          "prix_achat_ht": None, "prix_vente_ht": 2062.5, "temps_pose_h": 7.0, "taux_horaire_ht": 55.0,
                          "source_catalogue": "Atelier interne"},
    "BOIS-FEN-MELEZE-13": {"ref": "BOIS-FEN-MELEZE-13", "designation": "Fenêtre bois Mélèze", "categorie": "Fenêtres Bois",
                           "famille": "fenetre", "fournisseur": "Millet Portes & Fenêtres", "dimensions_std": "145 x 110 cm",
                           "prix_achat_ht": 610.0, "prix_vente_ht": 902.8, "temps_pose_h": 3.0, "taux_horaire_ht": 55.0,
                           "source_catalogue": "Tarif Millet"},
}
TVA = {"KL-FEN-ALU-01": (0.055, "RGE-FEN-01", ["Sw >= 0,3 : condition non vérifiée"]),
       "BOIS-FEN-MELEZE-13": (0.055, "RGE-FEN-01", []),
       "AGENC-DRESSING-10": (0.20, "TVA-NEUF-AGENC-06", [])}
MAJ = {"acces": 0.15, "centre": 0.10, "depose": 0.25}


class FauxReferentiel:
    def produit(self, ref):
        return PRODUITS.get(ref)

    def eligibilite_tva(self, ref, logement_plus_2_ans):
        if ref not in TVA:
            return {"taux": None, "regle": None, "raison": "produit hors référentiel", "limites": []}
        taux, regle, limites = TVA[ref]
        if logement_plus_2_ans is False:
            taux, regle, limites = 0.20, "TVA-NEUF-AGENC-06", []
        return {"taux": taux, "regle": regle, "mention": "…", "source": "CGI", "raison": "test", "limites": limites}

    def majorations(self, depose_totale, etage, sans_ascenseur, hyper_centre):
        m = []
        if isinstance(etage, int) and etage >= 2 and sans_ascenseur:
            m.append({"code": "MAJ-CHNT-ACCES-08", "pct": MAJ["acces"], "type": "acces"})
        if hyper_centre:
            m.append({"code": "MAJ-CHNT-CENTRE-09", "pct": MAJ["centre"], "type": "centre"})
        if depose_totale:
            m.append({"code": "MAJ-CHNT-DEPOSE-07", "pct": MAJ["depose"], "type": "depose"})
        return m

    def accord(self, fournisseur, a_la_date):
        if fournisseur.startswith("Atelier Michel"):
            return {"actif": False, "remise_pct": 0.0, "alerte": None, "fabrication_interne": True}
        if fournisseur == "K-Line":
            return {"actif": True, "remise_pct": 8.0, "alerte": None}
        return {"actif": False, "remise_pct": 0.0, "alerte": f"{fournisseur} : accord expiré depuis le 30/06/2026"}


@pytest.fixture
def referentiel():
    return FauxReferentiel()


@pytest.fixture
def jour():
    return dt.date(2026, 12, 17)
