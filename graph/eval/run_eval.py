"""Évaluation de la question au référentiel sur 10 questions de Bruno (lot B, tâche B6).

    python -m graph.eval.run_eval              # les trois modes (2 appellent le LLM : compter 2 à 5 minutes)
    python -m graph.eval.run_eval --sans-llm   # seulement le graphe avec le planificateur par mots-clés
    python -m graph.eval.run_eval --controle   # 5 questions de contrôle, jamais utilisées pour la mise au point

Trois modes sont comparés sur les mêmes questions :

- « graphe + LLM »  : `graph.ask.repondre` (le LLM choisit les outils et rédige, le graphe fournit les faits) ;
- « graphe seul »   : la même chaîne sans LLM (planificateur par mots-clés, réponse = texte des faits) ;
- « sans graphe »   : le LLM seul, avec les 3 onglets du tableur de référence collés dans le prompt.

La notation est faite par du code, pas par un LLM : une réponse est JUSTE si elle contient toutes les expressions
attendues et aucune expression interdite ; elle est SOURCÉE si elle cite les codes ou références attendus.
Les résultats sont écrits dans graph/eval/out/ (non versionné).
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date
from functools import partial
from pathlib import Path

import openpyxl
import yaml

from etl.common import REFERENTIEL_XLSX
from graph import ask
from graph.llm import LLMIndisponible, complete_json, modele_texte

QUESTIONS = Path(__file__).with_name("questions.yaml")
QUESTIONS_CONTROLE = Path(__file__).with_name("questions_controle.yaml")
SORTIE = Path(__file__).with_name("out")
DATE_REFERENCE = date(2026, 12, 16)
MODES = {"graphe_llm": "Graphe + LLM", "graphe_seul": "Graphe seul (mots-clés)", "sans_graphe": "Sans graphe (tableur dans le prompt)"}

CONSIGNE_SANS_GRAPHE = """Tu aides Bruno, menuisier (Ateliers Michel), à interroger son référentiel. Nous sommes le {date}.
Voici son tableur de référence (3 onglets, séparateur « ; »). Réponds à sa question à partir de ce tableur uniquement.
Cite le code de la règle et la référence du produit quand c'est possible. Si le tableur ne permet pas de répondre, dis-le.
Réponds uniquement par un JSON : {{"reponse": "...", "sources": ["..."]}}

{tableur}"""


# ---------------------------------------------------------------- notation (code déterministe)

def charger_questions(chemin: Path = QUESTIONS) -> list[dict]:
    return yaml.safe_load(chemin.read_text(encoding="utf-8"))


def _trouve(motif: str, texte: str) -> bool:
    return re.search(motif, texte, re.I | re.M) is not None


ESPACES_INSECABLES = [chr(0x00A0), chr(0x202F), chr(0x2009)]
TIRETS_TYPOGRAPHIQUES = [chr(0x2010), chr(0x2011), chr(0x2012), chr(0x2013)]


def normaliser(texte: str) -> str:
    """Typographie : espaces insécables -> espace, tirets insécables ou demi-cadratins -> tiret simple.

    Certains modèles écrivent les codes avec des tirets insécables : sans cela, un code juste ne serait pas reconnu.
    """
    for c in ESPACES_INSECABLES:
        texte = texte.replace(c, " ")
    for c in TIRETS_TYPOGRAPHIQUES:
        texte = texte.replace(c, "-")
    return texte



def noter(question: dict, reponse: str, sources: list[str]) -> dict:
    """-> {"juste": bool, "sourcee": bool | None, "manquants": [...], "interdits": [...], "sources_manquantes": [...]}.

    `sourcee` vaut None quand la question n'attend aucune source (réponse du type « non justifiable »).
    """
    texte = normaliser(reponse or "")
    complet = "\n".join([texte] + [normaliser(s) for s in sources or []])
    manquants = [m for m in question["attendu"] if not _trouve(m, texte)]
    interdits = [m for m in question.get("interdit") or [] if _trouve(m, texte)]
    attendues = question.get("sources") or []
    sources_manquantes = [m for m in attendues if not _trouve(m, complet)]
    return {"juste": not manquants and not interdits, "sourcee": (not sources_manquantes) if attendues else None,
            "manquants": manquants, "interdits": interdits, "sources_manquantes": sources_manquantes}


# ---------------------------------------------------------------- les trois modes

def tableur_en_texte(chemin: Path = REFERENTIEL_XLSX) -> str:
    """Les 3 onglets du référentiel, tels que Bruno les a (y compris la colonne « Uw » qui mélange Uw, Ud et ΔR)."""
    wb = openpyxl.load_workbook(chemin, data_only=True)
    blocs = []
    for ws in wb:
        lignes = [";".join("" if v is None else str(v) for v in ligne) for ligne in ws.iter_rows(values_only=True) if any(ligne)]
        blocs.append(f"### Onglet {ws.title}\n" + "\n".join(lignes))
    return "\n\n".join(blocs)


def repondre_sans_graphe(question: str, llm) -> dict:
    brut = llm(CONSIGNE_SANS_GRAPHE.format(date=DATE_REFERENCE.strftime("%d/%m/%Y"), tableur=tableur_en_texte()),
               f"Question de Bruno : « {question} »")
    sources = brut.get("sources") if isinstance(brut.get("sources"), list) else []
    return {"reponse": str(brut.get("reponse") or ""), "sources": [str(s) for s in sources]}


def evaluer(questions: list[dict], modes: list[str], llm=None, pause: float = 0.0) -> list[dict]:
    """Pose chaque question dans chaque mode. Une erreur du LLM donne une réponse vide (notée fausse), jamais un arrêt."""
    resultats = []
    for q in questions:
        ligne = {"id": q["id"], "question": q["question"], "reponse_attendue": q["reponse_attendue"], "modes": {}}
        for mode in modes:
            debut = time.perf_counter()
            try:
                if mode == "graphe_llm":
                    r = ask.repondre(q["question"], llm=llm, aujourdhui=DATE_REFERENCE)
                elif mode == "graphe_seul":
                    r = ask.repondre(q["question"], llm=None, aujourdhui=DATE_REFERENCE)
                else:
                    r = repondre_sans_graphe(q["question"], llm)
                erreur = None
            except (LLMIndisponible, ValueError, AttributeError) as e:
                r, erreur = {"reponse": "", "sources": []}, f"{type(e).__name__} : {e}"
            plan = [{"outil": f["outil"], "arguments": f["arguments"]} for f in r.get("faits", [])]
            ligne["modes"][mode] = {"reponse": r["reponse"], "sources": r["sources"], "mode": r.get("mode"), "plan": plan,
                                    "erreur": erreur, "duree_s": round(time.perf_counter() - debut, 1),
                                    **noter(q, r["reponse"], r["sources"])}
            if mode != "graphe_seul" and pause:
                time.sleep(pause)
        resultats.append(ligne)
    return resultats


def renoter(resultats: list[dict], questions: list[dict]) -> list[dict]:
    """Applique la notation actuelle à des réponses déjà enregistrées (aucun appel au LLM)."""
    par_id = {q["id"]: q for q in questions}
    for r in resultats:
        for note in r["modes"].values():
            note.update(noter(par_id[r["id"]], note["reponse"], note["sources"]))
    return resultats


# ---------------------------------------------------------------- restitution

def _case(note: dict) -> str:
    if note.get("erreur"):
        return "erreur LLM"
    juste = "juste" if note["juste"] else "FAUX"
    if note["sourcee"] is None:
        return juste
    return f"{juste}, {'sourcée' if note['sourcee'] else 'non sourcée'}"


def tableau(resultats: list[dict], modes: list[str], modele: str) -> str:
    lignes = [f"# Évaluation de la question au référentiel ({len(resultats)} questions)", "",
              f"Date de référence : {DATE_REFERENCE.strftime('%d/%m/%Y')}. LLM : {modele}. Notation par du code "
              "(expressions attendues et interdites de `questions.yaml`), pas par un LLM.", "",
              "| # | Question | " + " | ".join(MODES[m] for m in modes) + " |", "|---|---|" + "---|" * len(modes)]
    for r in resultats:
        lignes.append(f"| {r['id']} | {r['question']} | " + " | ".join(_case(r["modes"][m]) for m in modes) + " |")
    total = len(resultats)
    justes = [sum(r["modes"][m]["juste"] for r in resultats) for m in modes]
    avec_source = [r for r in resultats if any(n["sourcee"] is not None for n in r["modes"].values())]
    sourcees = [sum(bool(r["modes"][m]["juste"] and r["modes"][m]["sourcee"]) for r in avec_source) for m in modes]
    lignes.append("| | **Réponses justes** | " + " | ".join(f"**{j} / {total}**" for j in justes) + " |")
    lignes.append("| | **Justes et sourcées** (questions qui attendent une source) | "
                  + " | ".join(f"**{s} / {len(avec_source)}**" for s in sourcees) + " |")
    lignes += ["", "## Détail des réponses fausses ou non sourcées", ""]
    for r in resultats:
        for m in modes:
            n = r["modes"][m]
            if n["juste"] and n["sourcee"] is not False:
                continue
            motifs = ([f"erreur : {n['erreur']}"] if n["erreur"] else []) \
                + ([f"manque {n['manquants']}"] if n["manquants"] else []) \
                + ([f"contient l'interdit {n['interdits']}"] if n["interdits"] else []) \
                + ([f"source absente {n['sources_manquantes']}"] if n["sources_manquantes"] else [])
            lignes += [f"- **{r['id']}, {MODES[m]}** : {' ; '.join(motifs)}", f"  - attendu : {r['reponse_attendue']}",
                       f"  - obtenu : {n['reponse'][:400] or '(rien)'}"]
    return "\n".join(lignes) + "\n"


def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--sans-llm", action="store_true", help="n'évalue que le graphe avec le planificateur par mots-clés")
    parseur.add_argument("--controle", action="store_true", help="pose les 5 questions de contrôle (jamais utilisées pour la mise au point)")
    parseur.add_argument("--renoter", action="store_true", help="re-note les réponses déjà enregistrées, sans rappeler le LLM")
    parseur.add_argument("--pause", type=float, default=2.0, help="secondes entre deux appels au LLM (limite de débit)")
    args = parseur.parse_args()
    modes = ["graphe_seul"] if args.sans_llm else list(MODES)
    llm = None if args.sans_llm else partial(complete_json, timeout=90.0, tentatives=6, attente_max=65.0)
    questions = charger_questions(QUESTIONS_CONTROLE if args.controle else QUESTIONS)
    SORTIE.mkdir(exist_ok=True)
    suffixe = ("_controle" if args.controle else "") + ("_sans_llm" if args.sans_llm else "")
    modele = "aucun" if args.sans_llm else "/".join(modele_texte()[:2])
    if args.renoter:
        enregistre = json.loads((SORTIE / f"resultats{suffixe}.json").read_text(encoding="utf-8"))
        resultats, modele = renoter(enregistre["resultats"], questions), enregistre["modele"]
    else:
        resultats = evaluer(questions, modes, llm=llm, pause=0.0 if args.sans_llm else args.pause)
    texte = tableau(resultats, modes, modele)
    (SORTIE / f"resultats{suffixe}.md").write_text(texte, encoding="utf-8")
    (SORTIE / f"resultats{suffixe}.json").write_text(
        json.dumps({"modele": modele, "resultats": resultats}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(texte)
    print(f"Résultats écrits dans {SORTIE}")


if __name__ == "__main__":
    main()
