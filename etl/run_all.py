"""Rejoue tout le nettoyage puis le chargement SQL (lot A).

Usage : python -m etl.run_all
"""
from etl import clean_devis, clean_poses, load_sql, ocr_factures

ETAPES = [clean_devis.main, clean_poses.main, ocr_factures.main]  # ocr : cache ou transcription, sans appel LLM


def main() -> None:
    for etape in ETAPES:
        etape()
    load_sql.main()


if __name__ == "__main__":
    main()
