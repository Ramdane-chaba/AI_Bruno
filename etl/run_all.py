"""Rejoue tout le nettoyage puis le chargement SQL (lot A).

Usage : python -m etl.run_all
"""
from etl import clean_devis, clean_poses, load_sql

ETAPES = [clean_devis.main, clean_poses.main]


def main() -> None:
    for etape in ETAPES:
        etape()
    load_sql.main()


if __name__ == "__main__":
    main()
