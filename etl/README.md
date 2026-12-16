# etl/ (lot A) : ingestion, nettoyage et chargement SQL

## Lancer

```bash
docker compose up -d postgres
cp .env.example .env            # puis remplir si besoin
pip install -r requirements.txt
python -m etl.run_all           # nettoyage + chargement + alertes (idempotent)
pytest tests/etl
```

## Fichiers

| Fichier | Rôle |
|---|---|
| `common.py` | chemins et fonctions de parsing (dates, montants, TVA, clients, fournisseurs, numéros) |
| `produit_alias.csv` | **table pivot** : désignations et références de Bruno → produit du référentiel (édité à la main, avec confiance et justification) |
| `clean_devis.py` | E1 : suivi des devis → `out/devis.csv`, `out/devis_lignes.csv`, `out/tarifs_perso.csv`, `out/rapport_qualite_devis.md` |
| `clean_poses.py` | planning des poses → `out/poses.csv` |
| `vision.py` | stub d'appel LLM vision (Gemini via `.env`), à remplacer par `api/app/services/llm.py` |
| `ocr_factures.py` | E2 : factures scannées → `out/factures.json`, `out/rapport_factures.md` (`--llm` pour appeler le LLM) |
| `factures_transcription_manuelle.json` | *facultatif, non versionné* : vérité terrain des factures pour mesurer la précision du LLM |
| `load_compta.py` | E3 : export comptable (latin-1, `;`) → `out/compta.csv`, avec anomalies d'écriture |
| `rapprochement.py` | E3 : devis ↔ ventes, virements ↔ ventes, factures ↔ achats → `out/rapprochements.json`, `out/rapport_rapprochement.md` |
| `clean_devis_pdf.py` | anciens devis PDF → `out/devis_pdf.json` (chargés avec l'id `D2026-NNN-PDF`) |
| `regles.py` | éligibilité TVA d'un produit : **stub** de `graph.tools.eligibilite_tva` (lot B) |
| `alertes.py` | E4/E11 : règles d'anomalies → table `alerte` (`--date` pour fixer la date de référence) |
| `load_sql.py` | recrée `db/schema.sql`, charge tout dans Postgres, puis applique `db/views.sql` |
| `run_all.py` | enchaîne tout |

Les sorties de `out/` sont générées et ne sont pas versionnées : lancer `python -m etl.run_all`.
L'extraction des factures appelle le LLM configuré dans `.env` (`LLM_PROVIDER=groq` et une clé `gsk_…`) pour chaque
facture absente du cache `out/factures_llm/`. Sans clé, les factures ne sont pas chargées et le reste fonctionne.
