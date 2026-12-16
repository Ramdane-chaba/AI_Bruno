"""Lecture des anciens devis PDF (lot A, complète E1 et alimente E4).

Les 5 PDF sont du texte (pas des scans) : extraction PyMuPDF, puis analyse par expressions régulières
tolérantes aux 4 mises en page rencontrées. Contrôle arithmétique (lignes + pose = HT, HT × taux = TVA).

Sortie : etl/out/devis_pdf.json
Usage  : python -m etl.clean_devis_pdf
"""
from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal

import pymupdf

from etl.common import DEVIS_PDF_DIR, OUT, norm_cle, norm_client, norm_numero_devis, parse_montant

TOL = Decimal("0.02")


def analyser(texte: str, fichier: str) -> dict:
    lignes = [l.strip() for l in texte.splitlines() if l.strip()]
    numero = re.search(r"DEVIS n°\s*(\S+)", texte).group(1)
    i_client = next(i for i, l in enumerate(lignes) if l.startswith("Client :"))
    client = lignes[i_client][len("Client :"):].strip()
    ville = lignes[i_client + 1]
    ouvrages, pose, pose_brut = [], None, None
    i = i_client + 2
    while i < len(lignes) and not lignes[i].startswith("Total HT"):
        m = re.fullmatch(r"(\d+)\s*x\s*(.+)", lignes[i])
        if m:
            montant = parse_montant(lignes[i + 1])
            ouvrages.append({"quantite": int(m.group(1)), "designation": m.group(2).strip(), "alias": norm_cle(m.group(2)),
                             "montant_ht": montant,
                             "prix_unitaire_ht": None if montant is None else (montant / int(m.group(1))).quantize(Decimal("0.01"))})
            i += 2
            continue
        if lignes[i].lower().startswith("pose"):
            pose_brut = f"{lignes[i]} {lignes[i + 1]}"
            pose = parse_montant(lignes[i + 1])        # « - » -> None
            i += 2
            continue
        i += 1
    total_ht = parse_montant(re.search(r"Total HT\s*([\d .,]+)", texte).group(1))
    m_tva = re.search(r"TVA\s*([\d.,]+)\s*%\s*([\d .,]+)", texte)
    taux = (Decimal(m_tva.group(1).replace(",", ".")) / 100).quantize(Decimal("0.0001"))
    tva = parse_montant(m_tva.group(2))
    ttc = parse_montant(re.search(r"TTC\s*([\d .,]+)", texte).group(1))
    m_att = re.search(r"Attestation TVA réduite\s*:\s*(.+)", texte)
    attestation = None if not m_att else not ("NON" in m_att.group(1).upper())

    controle = []
    somme = sum(o["montant_ht"] for o in ouvrages) + (pose or 0)
    if abs(somme - total_ht) > TOL:
        controle.append(f"lignes + pose {somme} ≠ total HT {total_ht}")
    if abs(total_ht * taux - tva) > TOL:
        controle.append(f"HT × {taux} = {total_ht * taux:.2f} ≠ TVA {tva}")
    if abs(total_ht + tva - ttc) > TOL:
        controle.append(f"HT + TVA ≠ TTC {ttc}")
    if pose is None:
        controle.append(f"pose non chiffrée (« {pose_brut} »)")

    return {
        "fichier_source": unicodedata.normalize("NFC", fichier), "numero_brut": numero,
        "numero_norm": norm_numero_devis(numero), "en_tete": lignes[0],
        "client_nom_brut": client, "client_norm": norm_client(client), "ville": ville,
        "ouvrages": ouvrages, "pose_ht": pose, "total_ht": total_ht, "taux_tva": taux, "tva": tva, "ttc": ttc,
        "attestation_tva": attestation, "controle": controle,
    }


def lire_tout() -> list[dict]:
    res = []
    for pdf in sorted(DEVIS_PDF_DIR.glob("*.pdf")):
        with pymupdf.open(pdf) as doc:
            texte = "".join(p.get_text() for p in doc)
        res.append(analyser(texte, pdf.name))
    return res


def _json_defaut(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(type(o))


def main() -> None:
    devis = lire_tout()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "devis_pdf.json").write_text(json.dumps(devis, default=_json_defaut, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(devis)} devis PDF -> {OUT / 'devis_pdf.json'}")


if __name__ == "__main__":
    main()
