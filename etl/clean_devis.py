"""E1 : nettoyage du suivi des devis de Bruno (lot A).

Entrée  : 01-Tableurs-de-Bruno/SUIVI DEVIS 2026 v3 FINAL (2).xlsx (onglets « suivi devis 2026 (vrai) » et « tarifs perso »).
Sorties : etl/out/devis.csv, etl/out/devis_lignes.csv, etl/out/tarifs_perso.csv, etl/out/rapport_qualite_devis.md

L'onglet « Feuil3 » (pense-bête personnel) n'est jamais lu.

Usage : python -m etl.clean_devis
"""
from __future__ import annotations

import csv
from collections import Counter
from dataclasses import asdict, dataclass, field
from decimal import Decimal

import openpyxl

from etl.common import (
    ALIAS_CSV, OUT, SUIVI_DEVIS_XLSX, norm_cle, norm_client, norm_numero_devis,
    parse_date, parse_montant, parse_tva,
)

ONGLET_SUIVI = "suivi devis 2026 (vrai)"
ONGLET_TARIFS = "tarifs perso"
QUANTITE_MAX = 30

# statut brut (normalisé) -> statut du schéma. 'ok' = signé : HYPOTHÈSE à faire confirmer par Bruno.
STATUTS = {
    "signe": "signe", "ok": "signe",
    "envoye": "envoye", "en attente": "envoye",
    "relance 2x": "relance",
    "perdu": "perdu",
    "a refaire": "a_refaire",
}


@dataclass
class Devis:
    id: str
    numero_brut: str
    date_devis: str | None
    date_devis_brut: str | None
    client_nom_brut: str
    client_norm: str
    ville: str | None
    objet_brut: str
    montant_ht: str | None
    montant_brut: str | None
    taux_tva: str | None
    tva_brut: str | None
    rge_declare: bool
    statut: str
    statut_brut: str | None
    nb_relances: int
    remarque: str | None
    doublon_de: str | None = None
    quantites_deduites: str = "non"   # unique | ambigu | non
    problemes: list[str] = field(default_factory=list)


def _str(v) -> str | None:
    return None if v is None else str(v).strip() or None


def norm_statut(v) -> tuple[str, int]:
    """-> (statut, relances déduites du statut). Vide -> 'inconnu'."""
    from etl.common import norm
    s = norm(v)
    if not s:
        return "inconnu", 0
    statut = STATUTS.get(s)
    if statut is None:
        return "inconnu", 0
    return statut, (2 if s == "relance 2x" else 0)


def parse_relance(v) -> int:
    """'x' / 'oui' -> 1 ; '2' -> 2 ; vide -> 0."""
    s = str(v or "").strip().lower()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    return 1 if s in ("x", "oui") else 0


def lire_tarifs_perso(wb) -> dict[str, dict]:
    """Prix de vente de Bruno par désignation normalisée (onglet « tarifs perso »)."""
    ws = wb[ONGLET_TARIFS]
    tarifs = {}
    for ref, designation, achat, vente, fournisseur, maj in ws.iter_rows(min_row=3, values_only=True):
        if not designation:
            continue
        tarifs[norm_cle(designation)] = {
            "ref_bruno": ref, "designation": designation,
            "prix_achat_ht": parse_montant(achat), "prix_vente_ht": parse_montant(vente),
            "fournisseur_brut": fournisseur, "maj_brut": _str(maj),
        }
    return tarifs


def deduire_quantites(items: list[str], montant: Decimal | None, tarifs: dict) -> list[list[int]]:
    """Toutes les combinaisons de quantités entières (1..30) telles que Σ q_i × prix_i = montant.

    Le montant du suivi est la somme des prix de vente « tarifs perso » × quantités (vérifié sur 98 devis).
    """
    if montant is None or any(i not in tarifs or tarifs[i]["prix_vente_ht"] is None for i in items):
        return []
    prix = [int(tarifs[i]["prix_vente_ht"]) for i in items]
    cible = int(montant)
    if montant != cible:
        return []
    sols: list[list[int]] = []

    def rec(k: int, reste: int, acc: list[int]):
        if len(sols) > 10:
            return
        if k == len(prix):
            if reste == 0:
                sols.append(acc)
            return
        for q in range(1, QUANTITE_MAX + 1):
            if q * prix[k] > reste:
                break
            rec(k + 1, reste - q * prix[k], acc + [q])

    rec(0, cible, [])
    return sols


def lire_alias() -> dict[str, dict]:
    with open(ALIAS_CSV, encoding="utf-8") as f:
        return {r["alias"]: r for r in csv.DictReader(f)}


def nettoyer() -> tuple[list[Devis], list[dict], dict, list[str]]:
    wb = openpyxl.load_workbook(SUIVI_DEVIS_XLSX, data_only=True)
    tarifs = lire_tarifs_perso(wb)
    alias = lire_alias()
    ws = wb[ONGLET_SUIVI]
    entete = [c.value for c in ws[2]]
    assert entete[:8] == ["N°", "date", "client", "ville", "objet", "montant", "TVA?", "statut"], entete

    devis: list[Devis] = []
    lignes: list[dict] = []
    journal: list[str] = []
    vus: dict[str, Devis] = {}
    lignes_vides = 0

    for num_ligne, r in enumerate(ws.iter_rows(min_row=3, values_only=True), start=3):
        if all(v is None for v in r):
            lignes_vides += 1
            continue
        numero, date_brut, client, ville, objet, montant, tva, statut, relance, remarque = r[:10]
        id_ = norm_numero_devis(numero)
        if id_ is None:
            journal.append(f"Ligne {num_ligne} rejetée : numéro illisible « {numero} »")
            continue
        d_date = parse_date(date_brut)
        m = parse_montant(montant)
        taux, rge = parse_tva(tva)
        st, relances_statut = norm_statut(statut)
        d = Devis(
            id=id_, numero_brut=str(numero), date_devis=d_date.isoformat() if d_date else None,
            date_devis_brut=None if date_brut is None else str(date_brut),
            client_nom_brut=str(client).strip(), client_norm=norm_client(client), ville=_str(ville),
            objet_brut=str(objet or "").strip(), montant_ht=None if m is None else str(m),
            montant_brut=_str(montant), taux_tva=None if taux is None else str(taux), tva_brut=_str(tva),
            rge_declare=rge, statut=st, statut_brut=_str(statut),
            nb_relances=max(parse_relance(relance), relances_statut), remarque=_str(remarque),
        )
        if d_date is None:
            d.problemes.append("date illisible")
        if m is None:
            d.problemes.append("montant illisible")
        if taux is None:
            d.problemes.append("TVA non renseignée")
        if st == "inconnu":
            d.problemes.append("statut vide")

        # Doublons exacts : même numéro normalisé et même contenu -> on garde la 1re ligne.
        if id_ in vus:
            premier = vus[id_]
            if (premier.client_norm, premier.objet_brut, premier.montant_ht) == (d.client_norm, d.objet_brut, d.montant_ht):
                journal.append(f"Ligne {num_ligne} : doublon exact de {id_} (remarque « {d.remarque} ») -> écarté")
                d.doublon_de = id_
                d.id = f"{id_}-DOUBLON"
                devis.append(d)
                continue
            journal.append(f"Ligne {num_ligne} : numéro {id_} déjà utilisé avec un contenu différent -> rejetée")
            continue
        vus[id_] = d
        devis.append(d)

        # Lignes d'ouvrage, avec quantités déduites du montant
        items_bruts = [x.strip() for x in d.objet_brut.split(",") if x.strip()]
        items = [norm_cle(x) for x in items_bruts]
        sols = deduire_quantites(items, m, tarifs)
        d.quantites_deduites = "unique" if len(sols) == 1 else ("ambigu" if sols else "non")
        if len(sols) != 1:
            d.problemes.append("quantités non déductibles du montant" if not sols else f"{len(sols)} combinaisons de quantités possibles")
        for k, (brut, cle) in enumerate(zip(items_bruts, items)):
            a = alias.get(cle)
            if a is None:
                d.problemes.append(f"ouvrage sans alias « {brut} »")
            t = tarifs.get(cle, {})
            lignes.append({
                "devis_id": d.id, "alias": cle, "designation": brut,
                "ref_produit": (a or {}).get("ref_produit") or None,
                "quantite": sols[0][k] if len(sols) == 1 else 1,
                "quantite_connue": len(sols) == 1,
                "prix_unitaire_ht": t.get("prix_vente_ht"),
            })

    journal.insert(0, f"{lignes_vides} lignes entièrement vides ignorées")
    return devis, lignes, tarifs, journal


def doublons_suspects(devis: list[Devis]) -> list[tuple[str, str]]:
    """Paires de devis distincts au même client, même objet et même montant (remarques « doublon ? »)."""
    groupes: dict[tuple, list[str]] = {}
    for d in devis:
        if d.doublon_de:
            continue
        groupes.setdefault((d.client_norm, norm_cle(d.objet_brut), d.montant_ht), []).append(d.id)
    return [(ids[0], i) for ids in groupes.values() if len(ids) > 1 for i in ids[1:]]


def ecrire(devis, lignes, tarifs, journal) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    champs = [f for f in asdict(devis[0]) if f != "problemes"] + ["problemes"]
    with open(OUT / "devis.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=champs)
        w.writeheader()
        for d in devis:
            row = asdict(d)
            row["problemes"] = " | ".join(d.problemes)
            w.writerow(row)
    with open(OUT / "devis_lignes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)
    with open(OUT / "tarifs_perso.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["alias"] + list(next(iter(tarifs.values()))))
        w.writeheader()
        for k, v in tarifs.items():
            w.writerow({"alias": k, **v})

    gardes = [d for d in devis if not d.doublon_de]
    c_statut = Counter(d.statut for d in gardes)
    c_tva = Counter(d.taux_tva or "inconnu" for d in gardes)
    c_q = Counter(d.quantites_deduites for d in gardes)
    suspects = doublons_suspects(devis)
    rapport = [
        "# Rapport qualité : suivi des devis 2026",
        "",
        "Généré par `python -m etl.clean_devis`. Ne pas modifier à la main.",
        "",
        f"- Devis retenus : **{len(gardes)}** (doublons exacts écartés : {len(devis) - len(gardes)})",
        f"- Lignes d'ouvrage : **{len(lignes)}**",
        f"- Statuts : {dict(c_statut)}",
        f"- Taux de TVA : {dict(c_tva)}",
        f"- Quantités déduites du montant : {dict(c_q)}",
        f"- Dates illisibles : {sum('date illisible' in d.problemes for d in gardes)} ; montants illisibles : {sum('montant illisible' in d.problemes for d in gardes)}",
        "",
        "## Hypothèses appliquées",
        "",
        "- Montants en **HT** : chaque montant est exactement la somme des prix de vente de l'onglet « tarifs perso » × des quantités entières (pose non comprise).",
        "- Statut `ok` = **signé** ; `en attente` = envoyé ; statut vide = `inconnu` (exclu des taux de signature).",
        "- Dates `jj/mm` sans année : 2026. Format `jj-mm-aa` lu jour-mois-année.",
        "- Colonne relance : `x` ou `oui` = 1 relance, chiffre = nombre de relances ; `relancé 2x` = 2.",
        "- TVA `5,5 RGE` = taux réduit déclaré RGE ; `5,5` seul = taux réduit sans mention RGE (contrôlé en E4).",
        "",
        "## Journal",
        "",
        *[f"- {j}" for j in journal],
        "",
        "## Doublons suspects (même client, même objet, même montant, numéros différents)",
        "",
        *([f"- {a} / {b}" for a, b in suspects] or ["- aucun"]),
        "",
        "## Devis avec problèmes",
        "",
        "| Devis | Problèmes |",
        "|---|---|",
        *[f"| {d.id} | {'; '.join(d.problemes)} |" for d in gardes if d.problemes],
    ]
    (OUT / "rapport_qualite_devis.md").write_text("\n".join(rapport) + "\n", encoding="utf-8")


def main() -> None:
    devis, lignes, tarifs, journal = nettoyer()
    ecrire(devis, lignes, tarifs, journal)
    print(f"{sum(not d.doublon_de for d in devis)} devis, {len(lignes)} lignes -> {OUT}")


if __name__ == "__main__":
    main()
