"""E3 (1/2) : lecture de l'export comptable du cabinet (lot A).

Format : latin-1, séparateur « ; », décimales à virgule, 1re ligne = bandeau « DONNÉES FICTIVES ».
Colonnes : JournalCode;EcritureDate;CompteNum;CompteLib;PieceRef;EcritureLib;Debit;Credit
Journaux : VE (ventes 706000), AC (achats 607000), BQ (banque 512000).

Chaque écriture garde ses montants bruts ; les incohérences sont signalées dans `anomalie`, jamais corrigées.

Sortie : etl/out/compta.csv
Usage  : python -m etl.load_compta
"""
from __future__ import annotations

import csv
from decimal import Decimal

from etl.common import COMPTA_CSV, OUT, norm, norm_client, norm_fournisseur, parse_date, parse_montant

COLONNES = ["JournalCode", "EcritureDate", "CompteNum", "CompteLib", "PieceRef", "EcritureLib", "Debit", "Credit"]


def lire_lignes() -> list[list[str]]:
    with open(COMPTA_CSV, encoding="latin-1", newline="") as f:
        lignes = list(csv.reader(f, delimiter=";"))
    debut = next(i for i, l in enumerate(lignes) if l[:1] == ["JournalCode"])
    assert lignes[debut] == COLONNES, lignes[debut]
    return [l for l in lignes[debut + 1:] if any(c.strip() for c in l)]


def anomalies(journal: str, libelle: str, debit: Decimal, credit: Decimal) -> list[str]:
    """Incohérences d'écriture (règles de sens du plan comptable, vues depuis le compte de l'écriture)."""
    a = []
    if debit and credit:
        a.append("debit_et_credit")
    if not debit and not credit:
        a.append("montant_vide")
    lib = norm(libelle)
    if journal == "VE" and debit and not credit:
        a.append("vente_au_debit")
    if journal == "AC" and "avoir" in lib and debit and not credit:
        a.append("avoir_au_debit")            # un avoir fournisseur diminue les achats : il devrait être au crédit
    if journal == "BQ" and "vir client" in lib and credit and not debit:
        a.append("encaissement_au_credit")    # un virement client reçu est un débit du compte 512
    if "?" in libelle:
        a.append("libelle_incertain")
    return a


def parser() -> list[dict]:
    ecritures = []
    for l in lire_lignes():
        journal, date_s, compte, compte_lib, piece, libelle, debit_s, credit_s = (c.strip() for c in l[:8])
        debit, credit = parse_montant(debit_s) or Decimal(0), parse_montant(credit_s) or Decimal(0)
        e = {
            "journal": journal, "date_ecriture": parse_date(date_s), "compte_num": compte, "compte_lib": compte_lib,
            "piece_ref": piece or None, "libelle": libelle, "debit": debit, "credit": credit,
            "client_nom_brut": None, "fournisseur_brut": None,
            "est_avoir": "avoir" in norm(libelle),
            "anomalie": "|".join(anomalies(journal, libelle, debit, credit)) or None,
        }
        if journal == "VE" and libelle.lower().startswith("fact "):
            e["client_nom_brut"] = libelle[5:].strip()
        if journal == "AC" and norm_fournisseur(libelle):
            e["fournisseur_brut"] = libelle
        ecritures.append(e)
    return ecritures


def montant_ecriture(e: dict) -> Decimal:
    """Montant utile d'une écriture : le côté renseigné (débit prioritaire s'il y a les deux, valeurs identiques)."""
    return e["debit"] or e["credit"]


def main() -> None:
    ecritures = parser()
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "compta.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(ecritures[0]))
        w.writeheader()
        w.writerows(ecritures)
    print(f"{len(ecritures)} écritures -> {OUT / 'compta.csv'} ; clients VE : {len({norm_client(e['client_nom_brut']) for e in ecritures if e['client_nom_brut']})}")


if __name__ == "__main__":
    main()
