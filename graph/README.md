# graph/ (lot B)

Graphe de connaissances des Ateliers Michel (Neo4j 5) : produits du catalogue, règles RGE et TVA, majorations,
accords fournisseurs. Le modèle est décrit dans [`ontology.md`](ontology.md).

## Lancer

```bash
docker compose up -d              # Neo4j sur bolt://localhost:7687 (variables NEO4J_* du .env)
python -m graph.load_graph        # charge le référentiel Excel et les alias ; idempotent (MERGE)
python -m pytest tests/graph      # les tests d'intégration sont ignorés si Neo4j ne répond pas
```

## Fichiers

| Fichier | Rôle |
|---|---|
| `ontology.md` | concepts, relations, choix de modélisation, limites |
| `db.py` | connexion Neo4j, requêtes paramétrées |
| `load_graph.py` | lecture typée de `2-Referentiels-Ateliers-Michel.xlsx` et de `etl/produit_alias.csv`, écriture dans le graphe |
