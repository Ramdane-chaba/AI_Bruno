"""Outils communs de nettoyage (lot A).

Toutes les fonctions sont pures et testées dans tests/etl/.
Chaque fonction de parsing renvoie None quand la valeur est illisible :
on ne devine jamais une valeur, on la signale.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "Pack-Marine-Michel-MD5"
DONNEES = PACK / "3-Donnees-Ateliers-Michel-FICTIF"
REFERENTIEL_XLSX = PACK / "2-Referentiels-Ateliers-Michel.xlsx"
SUIVI_DEVIS_XLSX = DONNEES / "01-Tableurs-de-Bruno" / "SUIVI DEVIS 2026 v3 FINAL (2).xlsx"
PLANNING_XLSX = DONNEES / "01-Tableurs-de-Bruno" / "planning poses 2026.xlsx"
COMPTA_CSV = DONNEES / "02-Comptabilite" / "export_compta_2026_cabinet.csv"
FACTURES_DIR = DONNEES / "03-Factures-fournisseurs-scannees"
DEVIS_PDF_DIR = DONNEES / "04-Devis-anciens"
OUT = ROOT / "etl" / "out"
ALIAS_CSV = ROOT / "etl" / "produit_alias.csv"

ANNEE_PAR_DEFAUT = 2026


# ---------------------------------------------------------------- texte

def sans_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def norm(s: object) -> str:
    """Minuscules, sans accents, espaces et ponctuation simplifiés."""
    if s is None:
        return ""
    s = sans_accents(str(s)).lower().replace("’", "'")
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_cle(s: object) -> str:
    """Clé de rapprochement : norm() sans espaces, tirets ni apostrophes ('FEN BOIS 2V' == 'FEN-BOIS-2V')."""
    return re.sub(r"[^a-z0-9]", "", norm(s))


# ---------------------------------------------------------------- clients et fournisseurs

_CIVILITES = re.compile(r"^(m\.? et mme|mme|mlle|m\.?|mr|monsieur|madame)\s+", re.I)


def norm_client(nom: object) -> str:
    """'MME PASQUIER' / 'Mme Pasquier' -> 'pasquier' ; 'Copro. Résidence du Lac' -> 'copro residence du lac'."""
    s = sans_accents(str(nom or "")).strip()
    s = _CIVILITES.sub("", s)
    return norm(s)


def type_client(nom: object) -> str:
    n = norm(nom)
    if n.startswith("sci "):
        return "sci"
    if n.startswith("copro"):
        return "copropriete"
    if n.startswith("mairie") or n.startswith("commune"):
        return "collectivite"
    return "particulier"


_FOURNISSEURS = {
    # forme normalisée -> (clé, nom affiché)
    "kline": ("k-line", "K-Line"),
    "deceuninck": ("deceuninck", "Deceuninck"),
    "bubendorff": ("bubendorff", "Bubendorff"),
    "somfybubendorff": ("somfy-bubendorff", "Somfy / Bubendorff"),
    "milletportesfenetres": ("millet", "Millet Portes & Fenêtres"),
    "ateliermichelfabrication": ("atelier-michel", "Atelier Michel (Fabrication)"),
    "fenetralu": ("fenetralu", "FenêtrAlu"),
    "fenetralusas": ("fenetralu", "FenêtrAlu"),
    "kpro": ("kpro", "KPRO Menuiseries"),
    "kpromenuiseries": ("kpro", "KPRO Menuiseries"),
    "kpronouveautarif": ("kpro", "KPRO Menuiseries"),
    "menuizouest": ("menuiz-ouest", "Menuiz'Ouest"),
    "pointp": ("point-p", "Point P"),
    "leroy": ("leroy", "Leroy"),
}


def fournisseur_proche(nom: object, seuil: float = 0.85) -> tuple[str, str] | None:
    """Fournisseur connu le plus proche d'un nom mal lu (OCR : « MENUIS'OUEST » -> Menuiz'Ouest). None si rien d'assez proche.

    À n'utiliser que pour PROPOSER une correction, jamais pour l'appliquer en silence.
    """
    import difflib
    k = norm_cle(nom)
    proche = difflib.get_close_matches(k, list(_FOURNISSEURS), n=1, cutoff=seuil)
    return _FOURNISSEURS[proche[0]] if proche else None


def norm_fournisseur(nom: object) -> tuple[str, str] | None:
    """Renvoie (clé, nom affiché) ; None si le fournisseur est inconnu."""
    k = norm_cle(nom)
    for suffixe in ("avoir", "fact", "facture"):
        if k.endswith(suffixe) and k != suffixe:
            k = k[: -len(suffixe)]
    return _FOURNISSEURS.get(k)


# ---------------------------------------------------------------- nombres

def parse_montant(v: object) -> Decimal | None:
    """'2 920€', '~2150', '8600 €', 1780, '7525,08', '1 470,00 €' -> Decimal. None si illisible."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    s = str(v).replace(" ", "").replace("\xa0", "").replace(" ", "")
    s = s.replace("€", "").replace("~", "").strip()
    if not s:
        return None
    if "," in s and "." in s:  # 1.470,00
        s = s.replace(".", "")
    s = s.replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s):
        return None
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def parse_decimal(v: object) -> Decimal | None:
    """'1,45' -> 1.45 ; '2,5 h' -> 2.5 ; '1,30' -> 1.30 ; None si vide."""
    if v is None or str(v).strip() == "":
        return None
    s = re.sub(r"[^\d,.\-]", "", str(v)).replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def parse_pct(v: object) -> Decimal | None:
    """'5,5%' -> 0.055 ; '25,0%' -> 0.25 ; '8' -> 0.08."""
    d = parse_decimal(v)
    return None if d is None else (d / 100).quantize(Decimal("0.0001"))


# ---------------------------------------------------------------- TVA

def parse_tva(v: object) -> tuple[Decimal | None, bool]:
    """Colonne 'TVA?' du suivi -> (taux, rge_declare).

    '5,5 RGE' -> (0.055, True) ; '5,5' / '5.5%' -> (0.055, False) ; '10%' -> (0.10, False) ;
    '?' ou vide -> (None, False).
    """
    if v is None:
        return None, False
    s = str(v).strip().lower()
    rge = "rge" in s
    m = re.search(r"\d+(?:[.,]\d+)?", s)
    if not m:
        return None, rge
    taux = Decimal(m.group().replace(",", "."))
    if taux not in (Decimal("5.5"), Decimal("10"), Decimal("20")):
        return None, rge
    return (taux / 100).quantize(Decimal("0.0001")), rge


# ---------------------------------------------------------------- dates

def parse_date(v: object, annee_defaut: int = ANNEE_PAR_DEFAUT) -> dt.date | None:
    """datetime Excel, '15/07', '02/09/2026', '17-05-26', '20261022' -> date. None si illisible.

    Convention : jour/mois (format français). Année absente -> 2026. Année sur 2 chiffres -> 20xx.
    """
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    if re.fullmatch(r"\d{8}", s):  # AAAAMMJJ (export compta)
        try:
            return dt.date(int(s[:4]), int(s[4:6]), int(s[6:]))
        except ValueError:
            return None
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T].*)?", s)  # 2026-12-31
    if iso:
        try:
            return dt.date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2}|\d{4}))?", s)
    if not m:
        return None
    j, mo, a = int(m.group(1)), int(m.group(2)), m.group(3)
    annee = annee_defaut if a is None else (2000 + int(a) if len(a) == 2 else int(a))
    try:
        return dt.date(annee, mo, j)
    except ValueError:
        return None


# ---------------------------------------------------------------- numéros de devis

def norm_numero_devis(v: object, annee: int = ANNEE_PAR_DEFAUT) -> str | None:
    """'D2026-001' / 'D2' / '2026/7' / 'D11' / 'DV90' -> 'D2026-001' / 'D2026-002' / 'D2026-007' / 'D2026-011' / 'D2026-090'."""
    if v is None:
        return None
    s = str(v).strip().upper()
    for pat in (r"D?(\d{4})[-/](\d{1,4})", r"DV?(\d{1,4})"):
        m = re.fullmatch(pat, s)
        if m:
            if len(m.groups()) == 2:
                return f"D{m.group(1)}-{int(m.group(2)):03d}"
            return f"D{annee}-{int(m.group(1)):03d}"
    return None
