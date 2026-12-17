"""B6 : jeu de questions et notation de l'évaluation. Aucun appel au LLM dans ces tests."""
import re

import pytest

from graph.eval import run_eval
from graph.llm import LLMIndisponible

QUESTIONS = run_eval.charger_questions()
CONTROLE = run_eval.charger_questions(run_eval.QUESTIONS_CONTROLE)


def test_dix_questions_et_cinq_de_controle():
    assert len(QUESTIONS) == 10 and len(CONTROLE) == 5
    assert len({q["id"] for q in QUESTIONS + CONTROLE}) == 15


@pytest.mark.parametrize("q", QUESTIONS + CONTROLE, ids=lambda q: q["id"])
def test_question_bien_formee(q):
    assert {"id", "question", "reponse_attendue", "attendu", "interdit", "sources", "piege"} <= set(q)
    assert q["attendu"], "chaque question a au moins une expression attendue"
    for motif in q["attendu"] + q["interdit"] + q["sources"]:
        re.compile(motif)


def test_cas_exiges_presents():
    textes = " ".join(q["question"] for q in QUESTIONS)
    for cas in ("Gaudin", "volet solaire", "volet battant bois", "Ud <= 1,7", "accord actif", "dressing"):
        assert cas in textes, cas
    gaudin = QUESTIONS[0]
    assert "RGE-BAIE-02" in gaudin["attendu"] and gaudin["interdit"] == ["RGE-FEN-01"]


Q_VOLET = next(q for q in QUESTIONS if q["id"] == "Q02")


@pytest.mark.parametrize("reponse,juste", [
    ("Non : ΔR 0,22 n'est pas > 0,22, TVA 10 % (TVA-RENO-STD-05).", True),
    ("Oui, il est éligible à 5,5 % car son ΔR est de 0,22 ; sinon 10 %.", False),   # commence par oui
    ("Non, la TVA est de 10 %.", False),                                              # ne donne pas le 0,22
    ("", False),
])
def test_notation(reponse, juste):
    assert run_eval.noter(Q_VOLET, reponse, [])["juste"] is juste


def test_notation_des_sources():
    reponse = "Non : ΔR 0,22 n'est pas > 0,22, TVA 10 %."
    assert run_eval.noter(Q_VOLET, reponse, [])["sourcee"] is False
    assert run_eval.noter(Q_VOLET, reponse, ["VR-SOLAIRE-BUB-08 : Tarif Bubendorff", "TVA-RENO-STD-05 : CGI"])["sourcee"] is True
    sans_source = next(q for q in QUESTIONS if q["id"] == "Q04")
    assert run_eval.noter(sans_source, "Taux non justifiable depuis le référentiel.", [])["sourcee"] is None


def test_citer_les_taux_possibles_sans_trancher_reste_juste():
    q = next(q for q in QUESTIONS if q["id"] == "Q04")
    prudente = "Impossible de déterminer le taux : aucun volet battant au catalogue (RGE-VOLET-04 donnerait une TVA 5,5 % si ΔR > 0,22)."
    assert run_eval.noter(q, prudente, [])["juste"]
    assert not run_eval.noter(q, "La TVA est de 5,5 % pour un volet battant bois.", [])["juste"]


def test_tableur_colle_dans_le_prompt():
    texte = run_eval.tableur_en_texte()
    for onglet in ("Grille_Tarifs_Fournisseurs", "Regles_RGE_2026", "Accords_Fournisseurs"):
        assert f"### Onglet {onglet}" in texte
    assert "VR-SOLAIRE-BUB-08" in texte and "Coef_Uw_Thermique" in texte   # tel que Bruno l'a, colonne ambiguë comprise


def test_graphe_seul_sur_les_dix_questions(graphe):
    resultats = run_eval.evaluer(QUESTIONS, ["graphe_seul"])
    fausses = [r["id"] for r in resultats if not r["modes"]["graphe_seul"]["juste"]]
    non_sourcees = [r["id"] for r in resultats if r["modes"]["graphe_seul"]["sourcee"] is False]
    assert fausses == [] and non_sourcees == []


def test_graphe_seul_sur_les_questions_de_controle(graphe):
    """Limite connue du planificateur par mots-clés : « livrée il y a 6 mois » n'est pas compris comme un logement récent."""
    resultats = run_eval.evaluer(CONTROLE, ["graphe_seul"])
    assert [r["id"] for r in resultats if not r["modes"]["graphe_seul"]["juste"]] == ["C05"]
    assert "supposé" in resultats[-1]["modes"]["graphe_seul"]["reponse"]   # l'hypothèse sur l'âge du logement est dite


def test_llm_en_panne_note_faux_sans_arreter(graphe):
    def en_panne(systeme, utilisateur):
        raise LLMIndisponible("quota atteint")
    resultats = run_eval.evaluer(QUESTIONS[:2], ["graphe_llm", "sans_graphe"], llm=en_panne)
    assert resultats[0]["modes"]["sans_graphe"]["erreur"] and not resultats[0]["modes"]["sans_graphe"]["juste"]
    assert resultats[0]["modes"]["graphe_llm"]["juste"]   # le graphe répond quand même, par mots-clés
    assert "erreur LLM" in run_eval.tableau(resultats, ["graphe_llm", "sans_graphe"], "test")


def test_typographie_des_modeles_normalisee():
    """Vu pendant l'évaluation : un modèle écrit « RGE‑BAIE‑02 » avec des tirets insécables et « 5,5 % » avec une espace fine."""
    q = QUESTIONS[0]
    reponse = "TVA 5,5" + chr(0x202F) + "% selon RGE" + chr(0x2011) + "BAIE" + chr(0x2011) + "02 (KL" + chr(0x2011) + "BAIE" + chr(0x2011) + "ALU" + chr(0x2011) + "02)."
    note = run_eval.noter(q, reponse, [])
    assert note["juste"] and note["sourcee"]


def test_renoter_sans_rappeler_le_llm():
    q = QUESTIONS[0]
    enregistre = [{"id": q["id"], "modes": {"sans_graphe": {"reponse": "5,5 % selon RGE-BAIE-02, KL-BAIE-ALU-02.", "sources": [],
                                                           "juste": False, "sourcee": False}}}]
    note = run_eval.renoter(enregistre, QUESTIONS)[0]["modes"]["sans_graphe"]
    assert note["juste"] and note["sourcee"]
