# Déploiement (lot C)

Quatre services gratuits : la base PostgreSQL sur **Supabase**, le graphe sur **Neo4j AuraDB Free**, l'API sur
**Render** et le front sur **Vercel**. Aucune valeur secrète n'entre dans le dépôt : elles se saisissent dans le
tableau de bord de chaque service.

## 1. Base PostgreSQL (Supabase)

1. Créer un projet sur https://supabase.com (région Europe).
2. *Connect* > *Session pooler* : copier la chaîne `postgresql://postgres.xxxx:MOT_DE_PASSE@aws-0-eu-….pooler.supabase.com:5432/postgres`
   (la connexion directe n'est joignable qu'en IPv6, d'où le pooler).
3. Remplacer `[YOUR-PASSWORD]` par le mot de passe (sans les crochets) et encoder ses caractères spéciaux
   (`#` → `%23`, `*` → `%2A`, `@` → `%40`), puis ajouter `?sslmode=require` à la fin.
4. Les données sont chargées par le premier build Render (étape 3, `CHARGER_DONNEES=oui`). On peut aussi les charger
   depuis sa machine (l'ETL recrée le schéma puis recharge tout) :

```bash
DATABASE_URL="postgresql://…pooler.supabase.com:5432/postgres?sslmode=require" python -m etl.run_all
```

> `db/schema.sql` commence par des `DROP TABLE` : relancer l'ETL sur la base de production efface les pré-devis et
> les devis créés par le copilote. Ne le relancer qu'avant la démo.

## 2. Graphe (Neo4j AuraDB Free)

1. Créer une instance *AuraDB Free* sur https://console.neo4j.io et garder le fichier d'identifiants
   (URI `neo4j+s://xxxx.databases.neo4j.io`, utilisateur, mot de passe).
2. Le premier build Render charge aussi le graphe. Depuis sa machine, l'équivalent est (la base doit être chargée) :

```bash
export NEO4J_URI="neo4j+s://xxxx.databases.neo4j.io" NEO4J_USER=neo4j NEO4J_PASSWORD="…"
export DATABASE_URL="postgresql://…pooler.supabase.com:5432/postgres?sslmode=require"
python -m graph.load_graph && python -m graph.load_sql_graph
```

## 3. API (Render)

1. Sur https://render.com : *New* > *Blueprint* > choisir ce dépôt et la branche à déployer. `render.yaml` décrit le service.
2. Saisir les variables demandées : `DATABASE_URL`, `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `LLM_API_KEY`
   (clé Groq), `CORS_ORIGINS` (l'URL Vercel, à compléter après l'étape 4).
3. Laisser `CHARGER_DONNEES=oui` pour le premier déploiement : le build lance l'ETL (avec la lecture des 6 factures
   par Groq, environ 2 minutes), puis charge le graphe. **Ensuite, passer `CHARGER_DONNEES` à `non`** dans Render :
   sinon chaque déploiement efface les pré-devis créés par le copilote.
4. Vérifier : `https://<service>.onrender.com/health` doit répondre `{"statut": "ok", "base": true, "graphe": true}`.

Le plan gratuit s'endort après 15 minutes sans requête : ouvrir `/health` une minute avant la démo.

## 4. Front (Vercel)

1. Sur https://vercel.com : *Add New* > *Project* > ce dépôt, **Root Directory = `front`** (Vite est détecté).
2. Variable d'environnement : `VITE_API_URL = https://<service>.onrender.com`.
3. Déployer, puis reporter l'URL Vercel dans `CORS_ORIGINS` sur Render (plusieurs URL possibles, séparées par des virgules).

## Vérification de bout en bout

- Tableau de bord : 36 devis en cours, taux de signature 41 %, 19 alertes critiques.
- Pré-devis : note 01 (Gaudin) > *Préparer la fiche chiffrée* > fiche avec TVA 5,5 % par ligne et points à vérifier.
- Référentiel : « Le volet solaire Bubendorff est-il éligible à 5,5 % ? » > non, ΔR 0,22 n'est pas > 0,22.
