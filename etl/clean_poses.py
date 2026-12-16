"""Nettoyage du planning des poses (lot A).

Entrée  : 01-Tableurs-de-Bruno/planning poses 2026.xlsx
Sortie  : etl/out/poses.csv

Usage : python -m etl.clean_poses
"""
from __future__ import annotations

import csv
import re

import openpyxl

from etl.common import OUT, PLANNING_XLSX, norm, norm_client, parse_decimal

JOURS = {"lun": "lundi", "lundi": "lundi", "mar": "mardi", "mardi": "mardi", "mer": "mercredi",
         "mercredi": "mercredi", "jeu": "jeudi", "jeudi": "jeudi", "ven": "vendredi", "vendredi": "vendredi"}


def parse_semaine(v) -> int | None:
    m = re.fullmatch(r"[sS]?\s*(\d{1,2})", str(v or "").strip())
    return int(m.group(1)) if m else None


def nettoyer() -> list[dict]:
    ws = openpyxl.load_workbook(PLANNING_XLSX, data_only=True).worksheets[0]
    entete = [c.value for c in ws[2]]
    assert entete[:8] == ["semaine", "jour", "équipe", "client", "adresse", "ouvrage", "heures prévues", "heures réelles"], entete
    poses = []
    for r in ws.iter_rows(min_row=3, values_only=True):
        if all(v is None for v in r):
            continue
        semaine, jour, equipe, client, adresse, ouvrage, h_prev, h_reel, note = r[:9]
        poses.append({
            "semaine": parse_semaine(semaine),
            "jour": JOURS.get(norm(jour), norm(jour) or None),
            "equipe": (equipe or "").strip() or None,
            "client_nom_brut": (client or "").strip(),
            "client_norm": norm_client(client),
            "adresse": (adresse or "").strip() or None,
            "ouvrage": (ouvrage or "").strip() or None,
            "heures_prevues": parse_decimal(h_prev),
            "heures_reelles": parse_decimal(h_reel),   # vide = pose pas encore faite ou heures non saisies
            "note": (note or "").strip() or None,
        })
    return poses


def main() -> None:
    poses = nettoyer()
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "poses.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(poses[0]))
        w.writeheader()
        w.writerows(poses)
    print(f"{len(poses)} poses -> {OUT / 'poses.csv'}")


if __name__ == "__main__":
    main()
