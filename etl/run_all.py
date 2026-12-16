"""Rejoue tout le nettoyage puis le chargement SQL (lot A).

Usage : python -m etl.run_all
"""
from etl import alertes, clean_devis, clean_devis_pdf, clean_poses, load_compta, load_sql, ocr_factures, rapprochement

ETAPES = [clean_devis.main, clean_devis_pdf.main, clean_poses.main, ocr_factures.main, load_compta.main, rapprochement.main]


def main() -> None:
    for etape in ETAPES:
        etape()
    load_sql.main()
    alertes.main()


if __name__ == "__main__":
    main()
