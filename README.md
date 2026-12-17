# Copilot Bruno : le copilote web des Ateliers Michel

Hackathon MD5 Data & IA. Copilot Bruno aide Bruno, gérant d'une entreprise de menuiserie (données fictives du pack),
à préparer ses devis : il lit les notes de chantier, prépare une fiche chiffrée que Bruno corrige et valide, répond
aux questions sur le référentiel (produits, TVA, accords fournisseurs) et signale les anomalies.

## En ligne

| | Adresse |
|---|---|
| **Site** | https://copilote-ateliers-michel.vercel.app |
| API | https://copilote-ateliers-michel-api.onrender.com |
| État de l'API | https://copilote-ateliers-michel-api.onrender.com/health (`base` et `graphe` doivent valoir `true`) |
| Documentation de l'API | https://copilote-ateliers-michel-api.onrender.com/docs |

L'API tourne sur l'offre gratuite de Render, qui s'endort après 15 minutes sans visite : le premier appel peut
prendre une minute. Ouvrir `/health` avant une démonstration.

## Ce que fait l'application

- **Tableau de bord** : devis en cours, taux de signature, chiffre d'affaires signé et prévisionnel, alertes, poses de la semaine.
- **Pré-devis** : les notes de chantier sont lues par le LLM, puis le prix, les heures et la TVA sont calculés par du
  code déterministe et testé (le LLM ne calcule jamais un prix). Bruno corrige, recalcule, puis valide ou rejette.
  Aucun prix n'est envoyé sans sa validation.
- **Référentiel** : questions en langage naturel sur le graphe Neo4j, chaque réponse cite sa source.
- **Alertes** : TVA réduite injustifiée, accords expirés, devis sans réponse, poses en dépassement d'heures…
- **Devis** : suivi des statuts ; un devis du copilote ne peut passer « envoyé » qu'après validation.

Les notes de chantier sont traitées comme des données : un filtre retire les lignes qui ressemblent à des consignes
avant l'appel au LLM, et les signale à Bruno.

## Architecture

| Dossier | Rôle |
|---|---|
| `etl/` | Nettoyage des données du pack, lecture des factures scannées, chargement SQL, calcul des alertes |
| `db/` | Schéma PostgreSQL et vues |
| `graph/` | Ontologie et chargement Neo4j, règles métier, outils et questions au référentiel |
| `api/` | API FastAPI (pré-devis, référentiel, alertes, tableau de bord, devis) |
| `front/` | Interface React + Vite |
| `tests/` | Tests pytest par lot (`etl`, `graph`, `api`) |
| `docs/` | Déploiement, script de démo, exports n8n du prototype (spécification) |

Hébergement : PostgreSQL sur Supabase, Neo4j sur AuraDB Free, API sur Render (`render.yaml`), front sur Vercel.
Voir [docs/deploiement.md](docs/deploiement.md).

## Lancer en local

```bash
cp .env.example .env                 # puis renseigner les valeurs (clé Groq, etc.)
docker compose up -d                 # PostgreSQL 16 et Neo4j 5
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m etl.run_all      # données et base
.venv/bin/python -m graph.load_graph && .venv/bin/python -m graph.load_sql_graph
.venv/bin/python -m uvicorn api.app.main:app --reload      # http://localhost:8000
cd front && cp .env.example .env && npm install && npm run dev   # http://localhost:5173
```

Tests : `.venv/bin/python -m pytest`.

## Équipe

Trois lots menés en parallèle : données et base (lot A), graphe et référentiel (lot B), API, interface et
déploiement (lot C). Les données sont entièrement fictives.
