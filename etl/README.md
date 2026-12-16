# etl/ (lot A) : ingestion, nettoyage et chargement SQL

## Lancer

```bash
docker compose up -d postgres
cp .env.example .env            # puis remplir si besoin
pip install -r requirements.txt
python -m etl.run_all           # nettoyage + chargement complet (idempotent)
pytest tests/etl
```

## Fichiers

| Fichier | Rôle |
|---|---|
| `common.py` | chemins et fonctions de parsing (dates, montants, TVA, clients, fournisseurs, numéros) |
| `produit_alias.csv` | **table pivot** : désignations et références de Bruno → produit du référentiel (édité à la main, avec confiance et justification) |
| `clean_devis.py` | E1 : suivi des devis → `out/devis.csv`, `out/devis_lignes.csv`, `out/tarifs_perso.csv`, `out/rapport_qualite_devis.md` |
| `clean_poses.py` | planning des poses → `out/poses.csv` |
| `load_sql.py` | recrée `db/schema.sql` et charge tout dans Postgres |
| `run_all.py` | enchaîne tout |

Les sorties de `out/` sont commitées pour que les autres lots puissent les lire sans relancer le nettoyage.
