"""E2 : extraction des factures fournisseurs scannées (lot A).

Pour chaque image de 03-Factures-fournisseurs-scannees/ :
1. extraction par LLM multimodal (etl/vision.py), mise en cache dans etl/out/factures_llm/<image>.json
   pour ne jamais rappeler le LLM au rechargement ;
   repli : la transcription manuelle (etl/factures_transcription_manuelle.json) si aucune extraction
   LLM n'est disponible (pas de clé) ; la méthode utilisée est tracée dans `methode_extraction` ;
2. validation stricte des champs, puis contrôle arithmétique (Σ lignes = HT, HT × taux = TVA, HT + TVA = TTC) ;
3. rapprochement de chaque ligne avec produit_alias, et comparaison au prix d'achat « tarifs perso » ;
4. si une extraction LLM existe : mesure de précision contre la transcription manuelle.

Sorties : etl/out/factures.json, etl/out/rapport_factures.md

Usage : python -m etl.ocr_factures            (utilise le cache)
        python -m etl.ocr_factures --llm      (appelle le LLM pour les images sans cache)
        python -m etl.ocr_factures --llm --force
"""
from __future__ import annotations

import argparse
import csv
import json
import unicodedata
from decimal import Decimal
from pathlib import Path

from etl.common import (
    ALIAS_CSV, FACTURES_DIR, OUT, ROOT, fournisseur_proche, norm_cle, norm_fournisseur, parse_date, parse_montant,
)

TRANSCRIPTION = ROOT / "etl" / "factures_transcription_manuelle.json"
CACHE_LLM = OUT / "factures_llm"
TOLERANCE = Decimal("0.02")

CONSIGNE = """Tu lis une facture fournisseur scannée (document fictif). Recopie fidèlement, sans rien inventer.
Réponds uniquement avec ce JSON :
{"fournisseur": "nom en en-tête", "numero": "n° de facture", "date": "jj/mm/aaaa",
 "lignes": [{"ref": "référence telle qu'écrite", "designation": "...", "quantite": 0, "pu_ht": 0.00}],
 "total_ht": 0.00, "taux_tva": 0.20, "tva": 0.00, "ttc": 0.00,
 "mention_manuscrite": "texte ajouté à la main ou tamponné, sinon null"}
Les nombres utilisent le point décimal. Si une valeur est illisible, mets null."""


def _nfc(s: str) -> str:
    """Noms de fichiers macOS en NFD (« Numérisation ») -> NFC pour comparer."""
    return unicodedata.normalize("NFC", s)


def _dec(v) -> Decimal | None:
    if v is None:
        return None
    return parse_montant(v) if isinstance(v, str) else Decimal(str(v)).quantize(Decimal("0.01"))


def valider(brut: dict) -> tuple[dict, list[str]]:
    """Normalise une extraction (LLM ou manuelle) et renvoie (facture, erreurs de format)."""
    erreurs: list[str] = []
    lignes = []
    for i, l in enumerate(brut.get("lignes") or []):
        q, pu = l.get("quantite"), _dec(l.get("pu_ht"))
        try:
            q = int(q)
        except (TypeError, ValueError):
            q = None
        if q is None or not 1 <= q <= 500:
            erreurs.append(f"ligne {i + 1} : quantité invalide « {l.get('quantite')} »")
        if pu is None or pu <= 0:
            erreurs.append(f"ligne {i + 1} : prix unitaire invalide « {l.get('pu_ht')} »")
        lignes.append({"ref": (l.get("ref") or "").strip(), "designation": (l.get("designation") or "").strip(),
                       "quantite": q, "pu_ht": pu})
    d = parse_date(brut.get("date"))
    if d is None:
        erreurs.append(f"date illisible « {brut.get('date')} »")
    facture = {
        "fournisseur_brut": (brut.get("fournisseur") or "").strip(),
        "fournisseur": (norm_fournisseur(brut.get("fournisseur")) or (None, None))[0],
        "fournisseur_nom": (norm_fournisseur(brut.get("fournisseur")) or (None, None))[1],
        "numero": (brut.get("numero") or "").strip(),
        "date": d,
        "lignes": lignes,
        "total_ht": _dec(brut.get("total_ht")), "taux_tva": _dec(brut.get("taux_tva")),
        "tva": _dec(brut.get("tva")), "ttc": _dec(brut.get("ttc")),
        "mention": brut.get("mention_manuscrite"),
    }
    if facture["fournisseur"] is None:
        proche = fournisseur_proche(facture["fournisseur_brut"])
        if proche:
            # correction PROPOSÉE : la facture reste « à vérifier » tant qu'un humain ne l'a pas confirmée
            facture["fournisseur"], facture["fournisseur_nom"] = proche
            erreurs.append(f"fournisseur lu « {facture['fournisseur_brut']} », rapproché de {proche[1]} : à confirmer")
        else:
            erreurs.append(f"fournisseur inconnu « {facture['fournisseur_brut']} »")
    if not facture["numero"]:
        erreurs.append("numéro absent")
    return facture, erreurs


def controle_arithmetique(f: dict) -> list[str]:
    """Écarts entre lignes et totaux ; liste vide = facture cohérente."""
    ecarts = []
    if any(l["quantite"] is None or l["pu_ht"] is None for l in f["lignes"]) or None in (f["total_ht"], f["tva"], f["ttc"]):
        return ["valeurs manquantes : contrôle impossible"]
    somme = sum(l["quantite"] * l["pu_ht"] for l in f["lignes"])
    if abs(somme - f["total_ht"]) > TOLERANCE:
        ecarts.append(f"Σ lignes {somme} ≠ total HT {f['total_ht']}")
    if f["taux_tva"] is not None and abs(f["total_ht"] * f["taux_tva"] - f["tva"]) > TOLERANCE:
        ecarts.append(f"HT × {f['taux_tva']} ≠ TVA {f['tva']}")
    if abs(f["total_ht"] + f["tva"] - f["ttc"]) > TOLERANCE:
        ecarts.append(f"HT + TVA ≠ TTC {f['ttc']}")
    return ecarts


def rapprocher_lignes(f: dict, alias: dict, tarifs: dict) -> None:
    """Ajoute à chaque ligne : alias, ref_produit (référentiel) et prix d'achat de référence (tarifs perso)."""
    for l in f["lignes"]:
        cle = next((c for c in (norm_cle(l["ref"]), norm_cle(l["designation"])) if c in alias), None)
        l["alias"] = cle
        l["ref_produit"] = alias[cle]["ref_produit"] or None if cle else None
        designation_cle = norm_cle(alias[cle]["alias_brut"]) if cle else None
        # la désignation longue porte le tarif perso (ex. 'fenpvc2v' -> 'fenetrepvc2vantaux')
        t = tarifs.get(designation_cle) or next((t for t in tarifs.values() if norm_cle(t["ref_bruno"]) == cle), None)
        l["prix_achat_ref"] = _dec(t["prix_achat_ht"]) if t else None


def comparer(llm: dict, verite: dict) -> dict:
    """Précision d'une extraction LLM contre la transcription manuelle (champs exacts)."""
    # lecture BRUTE du fournisseur (avant toute correction proposée), à la casse et à la ponctuation près
    ok_entete = int(norm_cle(llm["fournisseur_brut"]) == norm_cle(verite["fournisseur_brut"]))
    champs = ["numero", "date", "total_ht", "tva", "ttc"]
    ok_entete += sum(llm[c] == verite[c] for c in champs)
    v_lignes = {(norm_cle(l["ref"]), l["quantite"], l["pu_ht"]) for l in verite["lignes"]}
    l_lignes = {(norm_cle(l["ref"]), l["quantite"], l["pu_ht"]) for l in llm["lignes"]}
    return {"entete_ok": ok_entete, "entete_total": len(champs) + 1,
            "lignes_ok": len(v_lignes & l_lignes), "lignes_total": len(v_lignes), "lignes_en_trop": len(l_lignes - v_lignes)}


def charger_transcription() -> list[dict]:
    """Transcription manuelle des factures (vérité terrain), FACULTATIVE : fichier local, non versionné.

    Absente : pas de repli sans LLM et pas de mesure de précision ; l'extraction LLM reste contrôlée
    par la validation des champs et le contrôle arithmétique.
    """
    if not TRANSCRIPTION.exists():
        return []
    return json.loads(TRANSCRIPTION.read_text(encoding="utf-8"))["factures"]


def _charger_alias_tarifs() -> tuple[dict, dict]:
    with open(ALIAS_CSV, encoding="utf-8") as fh:
        alias = {r["alias"]: r for r in csv.DictReader(fh)}
    tarifs = {}
    chemin = OUT / "tarifs_perso.csv"
    if chemin.exists():
        with open(chemin, encoding="utf-8") as fh:
            tarifs = {r["alias"]: r for r in csv.DictReader(fh)}
    return alias, tarifs


def extraire_tout(appeler_llm: bool = False, force: bool = False) -> tuple[list[dict], list[str]]:
    from etl.vision import LLMIndisponible, modele_utilise, vision_json

    transcription = {_nfc(f["fichier"]): f for f in charger_transcription()}
    alias, tarifs = _charger_alias_tarifs()
    CACHE_LLM.mkdir(parents=True, exist_ok=True)
    resultats, journal = [], []
    for image in sorted(FACTURES_DIR.glob("*.jpg")):
        cache = CACHE_LLM / f"{image.stem}.json"
        if appeler_llm and (force or not cache.exists()):
            try:
                extraction = {"_modele": modele_utilise(), **vision_json(image, CONSIGNE)}
                cache.write_text(json.dumps(extraction, ensure_ascii=False, indent=2), encoding="utf-8")
                journal.append(f"{image.name} : extraction LLM mise en cache")
            except LLMIndisponible as e:
                journal.append(f"{image.name} : LLM indisponible ({e})")
            except Exception as e:  # réseau, quota, JSON invalide : on garde le repli
                journal.append(f"{image.name} : échec de l'appel LLM ({type(e).__name__}: {e})")
        verite_brute = transcription.get(_nfc(image.name))
        verite = valider(verite_brute)[0] if verite_brute else None
        if cache.exists():
            brut = json.loads(cache.read_text(encoding="utf-8"))
            facture, erreurs = valider(brut)
            facture["methode_extraction"] = f"llm:{brut.get('_modele', 'inconnu')}"
            if verite:
                facture["precision"] = comparer(facture, verite)
        elif verite_brute:
            facture, erreurs = valider(verite_brute)
            facture["methode_extraction"] = "transcription_manuelle"
        else:
            journal.append(f"{image.name} : aucune extraction LLM en cache (lancer avec --llm et une clé LLM_API_KEY) -> ignorée")
            continue
        facture["fichier_source"] = _nfc(image.name)
        facture["erreurs_format"] = erreurs
        facture["controle"] = controle_arithmetique(facture)
        facture["statut_extraction"] = "ok" if not erreurs and not facture["controle"] else "a_verifier"
        rapprocher_lignes(facture, alias, tarifs)
        resultats.append(facture)
    return resultats, journal


def _json_defaut(o):
    if isinstance(o, Decimal):
        return float(o)
    if hasattr(o, "isoformat"):
        return o.isoformat()
    raise TypeError(type(o))


def ecrire(factures: list[dict], journal: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "factures.json").write_text(json.dumps(factures, default=_json_defaut, ensure_ascii=False, indent=2), encoding="utf-8")
    lignes = [l for f in factures for l in f["lignes"]]
    prec = [f["precision"] for f in factures if "precision" in f]
    rapport = [
        "# Rapport : factures fournisseurs scannées",
        "",
        "Généré par `python -m etl.ocr_factures`. Ne pas modifier à la main.",
        "",
        f"- Factures : **{len(factures)}** ; statut ok : {sum(f['statut_extraction'] == 'ok' for f in factures)} ; à vérifier : {sum(f['statut_extraction'] != 'ok' for f in factures)}",
        f"- Méthode : {', '.join(sorted({f['methode_extraction'] for f in factures}))}",
        f"- Lignes : **{len(lignes)}** ; rattachées à un alias : {sum(l['alias'] is not None for l in lignes)} ; à un produit du référentiel : {sum(l['ref_produit'] is not None for l in lignes)}",
    ]
    if prec:
        rapport += [
            f"- **Précision LLM** (contre transcription manuelle) : en-têtes {sum(p['entete_ok'] for p in prec)}/{sum(p['entete_total'] for p in prec)} champs exacts ; "
            f"lignes {sum(p['lignes_ok'] for p in prec)}/{sum(p['lignes_total'] for p in prec)} exactes ; lignes inventées : {sum(p['lignes_en_trop'] for p in prec)}",
        ]
    else:
        rapport += ["- Précision LLM : non mesurée ("
                    + ("pas de transcription manuelle de référence : etl/factures_transcription_manuelle.json, fichier local facultatif"
                       if any(f["methode_extraction"].startswith("llm") for f in factures)
                       else "aucune extraction LLM : relancer avec `--llm` et une clé `LLM_API_KEY`") + ")."]
    rapport += ["", "## Factures", "", "| Fichier | Fournisseur | N° | Date | HT | TTC | Contrôle | Mention |", "|---|---|---|---|---|---|---|---|"]
    for f in factures:
        rapport.append(f"| {f['fichier_source']} | {f['fournisseur_brut']} | {f['numero']} | {f['date']} | {f['total_ht']} | {f['ttc']} | "
                       f"{'OK' if not f['controle'] else '; '.join(f['controle'])} | {f['mention'] or ''} |")
    rapport += ["", "## Prix d'achat facturés contre tarifs perso de Bruno", "", "| Facture | Réf. | PU facturé | PU tarif perso | Écart |", "|---|---|---|---|---|"]
    for f in factures:
        for l in f["lignes"]:
            if l["prix_achat_ref"]:
                ecart = (l["pu_ht"] - l["prix_achat_ref"]) / l["prix_achat_ref"] * 100
                rapport.append(f"| {f['numero']} | {l['ref']} | {l['pu_ht']} | {l['prix_achat_ref']} | {ecart:+.1f} % |")
    rapport += ["", "## Journal", "", *([f"- {j}" for j in journal] or ["- rien à signaler"])]
    (OUT / "rapport_factures.md").write_text("\n".join(rapport) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--llm", action="store_true", help="appeler le LLM pour les images sans cache")
    p.add_argument("--force", action="store_true", help="rappeler le LLM même si un cache existe")
    a = p.parse_args(argv or [])
    factures, journal = extraire_tout(a.llm, a.force)
    ecrire(factures, journal)
    print(f"{len(factures)} factures -> {OUT / 'factures.json'}")


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
