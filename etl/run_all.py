"""Rejoue tout le nettoyage, l'extraction des factures, le chargement SQL et les alertes (lot A).

Usage : python -m etl.run_all
"""
import functools

from etl import alertes, clean_devis, clean_devis_pdf, clean_poses, load_compta, load_sql, ocr_factures, rapprochement

# ocr_factures --llm : n'appelle le LLM que pour les factures sans extraction en cache (etl/out/factures_llm/).
ETAPES = [clean_devis.main, clean_devis_pdf.main, clean_poses.main, functools.partial(ocr_factures.main, ["--llm"]),
          load_compta.main, rapprochement.main]


def main() -> None:
    for etape in ETAPES:
        etape()
    load_sql.main()
    alertes.main()


if __name__ == "__main__":
    main()
