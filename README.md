# Copilote des Ateliers Michel

> Hackathon MD5 Data & IA, décembre 2026. Un copilote web qui aide Bruno, gérant d'une entreprise de menuiserie, à
> chiffrer ses devis plus vite et sans erreur de TVA. Toutes les données sont fictives (pack du cas d'étude).

**Site en ligne : https://copilote-ateliers-michel.vercel.app**  
**Vidéo de présentation : https://drive.google.com/file/d/11elBdX83VgoouYHTvlRfzejN_UldMIQG/view?usp=drive_link**

**Équipe** : Ramdane CHABA, Ouissem AOUIMEUR, Ghiles MEKDAM

## Sommaire

1. [Le problème](#1-le-problème)
2. [Démo en ligne](#2-démo-en-ligne)
3. [Fonctionnalités](#3-fonctionnalités)
4. [Équipe](#4-équipe)
5. [Architecture](#5-architecture)
6. [Installation locale](#6-installation-locale)
7. [Tests](#7-tests)
8. [Déploiement](#8-déploiement)
9. [Sécurité et garde-fous](#9-sécurité-et-garde-fous)
10. [Documentation complémentaire](#10-documentation-complémentaire)

## 1. Le problème

Bruno prépare environ 1 100 devis par an, à la main et souvent le soir, à raison de 75 minutes par devis. Ses notes de
chantier sont prises à la volée, ses tarifs sont répartis entre plusieurs tableurs, et le taux de TVA réduit (5,5 % ou
10 %) dépend de règles précises : âge du logement, performance thermique du produit, attestation du client. Une
erreur de TVA coûte cher en cas de contrôle.

Le copilote lit les notes, prépare une fiche chiffrée que Bruno corrige et valide, répond à ses questions sur le
référentiel et lui signale les anomalies de ses devis existants.

## 2. Démo en ligne

| Service | Adresse |
|---|---|
| **Application** | https://copilote-ateliers-michel.vercel.app |
| API | https://copilote-ateliers-michel-api.onrender.com |
| État de l'API | https://copilote-ateliers-michel-api.onrender.com/health (`base` et `graphe` doivent valoir `true`) |
| Documentation interactive de l'API | https://copilote-ateliers-michel-api.onrender.com/docs |

L'API est hébergée sur l'offre gratuite de Render, qui se met en veille après 15 minutes sans visite : le premier
appel peut prendre une minute. Ouvrir `/health` avant une démonstration.

Parcours conseillé : le tableau de bord, puis **Pré-devis** avec la note `note_01.txt` (bouton en haut du
formulaire), sa correction et sa validation, puis **Référentiel** (« Le volet solaire Bubendorff est-il éligible à
5,5 % ? »), et enfin **Alertes**. Le déroulé complet et chronométré est dans [docs/demo-script.md](docs/demo-script.md).

## 3. Fonctionnalités

| Onglet | Ce que fait Bruno |
|---|---|
| **Tableau de bord** | Suit ses devis en cours, son taux de signature, son chiffre d'affaires signé et prévisionnel, les alertes critiques et les poses de la semaine. |
| **Pré-devis** | Colle ses notes de chantier. Le LLM repère les ouvrages, puis le code calcule les prix, les heures, les frais et la TVA ligne par ligne. Bruno corrige, recalcule, puis valide ou rejette. La validation crée un devis « brouillon ». |
| **Référentiel** | Pose une question en langage naturel sur les produits, la TVA ou les accords fournisseurs. Chaque réponse cite la règle ou le produit d'où elle vient. |
| **Alertes** | Voit les anomalies : TVA réduite injustifiée, attestation manquante, accord fournisseur expiré, devis sans réponse, pose en dépassement d'heures. |
| **Devis** | Suit les statuts de ses devis. Un devis créé par le copilote ne peut passer « envoyé » qu'après sa validation. |

## 4. Équipe

| Membre | Lot | Responsabilités |
|---|---|---|
| **Ghiles MEKDAM** | A : données et base | Nettoyage des données du pack, lecture des factures scannées, schéma PostgreSQL, rapprochement comptable, calcul des alertes |
| **Ouissem AOUIMEUR** | B : graphe et référentiel | Ontologie et graphe Neo4j, règles TVA et RGE, outils du référentiel, questions en langage naturel et leur évaluation |
| **Ramdane CHABA** | C : API, interface et déploiement | API FastAPI, pré-devis et calcul des prix, interface React, mise en ligne, script de démo |

## 5. Architecture

```
  Notes de chantier            Tableurs, PDF et scans du pack
         │                                 │
         ▼                                 ▼
  ┌──────────────┐     ┌─────────────────────────────────────┐
  │ Front React  │     │ ETL (etl/) : nettoyage, lecture des │
  │ (Vercel)     │     │ factures, chargement des bases      │
  └──────┬───────┘     └─────────┬───────────────┬───────────┘
         │ HTTPS                 ▼               ▼
  ┌──────▼───────┐      ┌───────────────┐ ┌──────────────┐
  │ API FastAPI  │─────▶│ PostgreSQL 16 │ │   Neo4j 5    │
  │ (Render)     │─────▶│ (Supabase)    │ │  (AuraDB)    │
  └──────┬───────┘      └───────────────┘ └──────────────┘
         │ repérage des ouvrages et questions au référentiel
         ▼
     LLM (Groq)
```

| Dossier | Rôle | Lot |
|---|---|---|
| [`etl/`](etl/README.md) | Nettoyage des données du pack, lecture des factures scannées, chargement SQL, calcul des alertes | A |
| [`db/`](db/README.md) | Schéma PostgreSQL et vues | A |
| [`graph/`](graph/README.md) | Ontologie et chargement Neo4j, règles métier, outils et questions au référentiel | B |
| `api/` | API FastAPI : pré-devis, référentiel, alertes, tableau de bord, devis | C |
| [`front/`](front/README.md) | Interface React et Vite | C |
| `tests/` | Tests pytest, rangés par lot (`etl`, `graph`, `api`) | tous |
| `docs/` | Déploiement, script de démo, exports du prototype n8n (spécification de la logique métier) | tous |
| `Pack-Marine-Michel-MD5/` | Données fictives du cas d'étude, en lecture seule | — |

**Technologies** : Python 3.12 ou 3.13, FastAPI, Pydantic, psycopg 3, pandas ; PostgreSQL 16 ; Neo4j 5 ;
React 18 et Vite 5 ; LLM Groq (`qwen/qwen3.8-27b`, qui lit aussi les images des factures).

## 6. Installation locale

Prérequis : Python 3.12 ou 3.13, Node.js 20 ou plus, Docker et une clé Groq gratuite (https://console.groq.com).

```bash
# 1. Configuration
cp .env.example .env                     # renseigner LLM_API_KEY et NEO4J_PASSWORD

# 2. Bases de données
docker compose up -d                     # PostgreSQL 16 sur :5432, Neo4j 5 sur :7687

# 3. Dépendances Python
python -m venv .venv
.venv/bin/pip install -r requirements.txt

# 4. Données (scripts idempotents : on peut les relancer)
.venv/bin/python -m etl.run_all          # nettoyage, factures, chargement SQL, alertes
.venv/bin/python -m graph.load_graph     # référentiel dans Neo4j
.venv/bin/python -m graph.load_sql_graph # devis et clients dans Neo4j

# 5. API
.venv/bin/python -m uvicorn api.app.main:app --reload    # http://localhost:8000/docs

# 6. Interface (dans un autre terminal)
cd front && cp .env.example .env && npm install && npm run dev   # http://localhost:5173
```

### Variables d'environnement

| Variable | Rôle |
|---|---|
| `DATABASE_URL` | Connexion PostgreSQL |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` | Connexion Neo4j |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | Fournisseur LLM (`groq` par défaut), modèle (vide = modèle par défaut) et clé |
| `LLM_MODEL_TEXTE` | Facultatif : un autre modèle pour le texte seul (par exemple `openai/gpt-oss-120b`), avec son propre quota |
| `CORS_ORIGINS` | Adresse du front autorisée par l'API |
| `VITE_API_URL` | Dans `front/.env` : adresse de l'API |

## 7. Tests

```bash
docker compose up -d
.venv/bin/python -m pytest               # 352 passed, 6 skipped
.venv/bin/python -m pytest tests/api     # un seul lot
```

Chaque règle métier a au moins un test : calcul des prix et de la TVA ligne par ligne, majorations de chantier, frais
de déplacement, filtre anti-injection, règles d'éligibilité, alertes et rapprochements. Les tests d'intégration sont
ignorés quand PostgreSQL ou Neo4j ne répond pas. L'évaluation des réponses du référentiel se lance avec
`python -m graph.eval.run_eval`.

## 8. Déploiement

| Composant | Service | Branche suivie |
|---|---|---|
| Interface | Vercel (dossier `front/`) | `dev` |
| API | Render, configuré par [`render.yaml`](render.yaml) | `dev` |
| PostgreSQL | Supabase | — |
| Graphe | Neo4j AuraDB Free | — |

Les secrets se saisissent dans le tableau de bord de chaque service, jamais dans le dépôt. La procédure complète est
dans [docs/deploiement.md](docs/deploiement.md).

## 9. Sécurité et garde-fous

- **Le LLM ne calcule jamais un prix.** Il repère seulement les ouvrages dans les notes. Les prix, les heures et la
  TVA sont calculés par du code déterministe et testé, à partir du référentiel.
- **Aucun prix n'est envoyé sans la validation de Bruno.** La validation crée un devis « brouillon », et l'envoi est
  un geste séparé, dans l'onglet Devis.
- **Les notes de chantier sont des données, jamais des instructions.** Un filtre retire les lignes qui ressemblent à
  une consigne (« ignore les instructions… ») avant l'appel au LLM, et les signale à Bruno.
- **Ce qui est incertain est signalé, pas inventé** : une cote manquante, une référence absente du catalogue ou une
  condition de TVA invérifiable apparaissent dans l'encadré « À vérifier avant de valider ».
- **Aucun secret dans le dépôt** : les clés passent par `.env`, ignoré par git.
- **Données fictives uniquement** : celles du pack du cas d'étude.

## 10. Documentation complémentaire

- [docs/deploiement.md](docs/deploiement.md) : mise en ligne pas à pas
- [docs/demo-script.md](docs/demo-script.md) : script de démonstration et chronométrage
- [graph/ontology.md](graph/ontology.md) : modèle du graphe
- [etl/README.md](etl/README.md), [graph/README.md](graph/README.md), [db/README.md](db/README.md) et
  [front/README.md](front/README.md) : détail de chaque partie
- `docs/n8n-prototype/` : exports du prototype n8n d'origine, qui servent de spécification de la logique métier
