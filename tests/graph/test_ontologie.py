"""B1 : l'ontologie documentée contient les concepts et les choix exigés."""
from pathlib import Path

ONTOLOGIE = (Path(__file__).resolve().parents[2] / "graph" / "ontology.md").read_text(encoding="utf-8")

CONCEPTS_DU_KIT = ["Chantier", "OuvrageReleve", "Produit", "Categorie", "Fournisseur", "AccordCadre", "RegleTVA",
                   "Devis", "Commercial"]
AJOUTS = ["Client", "Facture", "Majoration", "SeuilThermique", "Logement", "MentionObligatoire", "SourceReglementaire",
          "TauxTVA"]


def test_tous_les_concepts_sont_documentes():
    for concept in CONCEPTS_DU_KIT + AJOUTS:
        assert f"`{concept}`" in ONTOLOGIE, concept


def test_grandeurs_thermiques_distinctes():
    for prop in ("`uw`", "`ud`", "`delta_r`"):
        assert prop in ONTOLOGIE


def test_relations_calculees_et_limites_documentees():
    for relation in ("ELIGIBLE_A", "NON_ELIGIBLE_A", "SOUMIS_A", "IMPOSE_TAUX", "EXIGE_SEUIL", "A_ACCORD"):
        assert relation in ONTOLOGIE
    assert "Sw >= 0,3" in ONTOLOGIE and "non justifiable" in ONTOLOGIE
