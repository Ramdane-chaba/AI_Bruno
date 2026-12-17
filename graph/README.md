# graph/ (lot B)

Graphe de connaissances des Ateliers Michel (Neo4j 5) : produits du catalogue, règles RGE et TVA, majorations,
accords fournisseurs. Le modèle est décrit dans [`ontology.md`](ontology.md).

## Lancer

```bash
docker compose up -d              # Neo4j sur bolt://localhost:7687 (variables NEO4J_* du .env)
python -m graph.load_graph        # charge le référentiel Excel et les alias, puis applique rules.cypher ; idempotent
python -m pytest tests/graph      # les tests d'intégration sont ignorés si Neo4j ne répond pas
```

## Fichiers

| Fichier | Rôle |
|---|---|
| `ontology.md` | concepts, relations, choix de modélisation, limites |
| `db.py` | connexion Neo4j, requêtes paramétrées |
| `load_graph.py` | lecture typée de `2-Referentiels-Ateliers-Michel.xlsx` et de `etl/produit_alias.csv`, écriture dans le graphe |
| `rules.cypher` | règles métier en Cypher : relations calculées (`ELIGIBLE_A`, `NON_ELIGIBLE_A`, `SOUMIS_A`) et requêtes paramétrées (TVA d'un produit, accord à une date, majorations) |
| `rules.py` | lit `rules.cypher`, applique les règles d'écriture, expose les requêtes de lecture par leur nom |
| `tools.py` | **contrat entre les lots** : `produit`, `eligibilite_tva`, `majorations`, `accord`, `ask` |

## Outils (`graph/tools.py`)

```python
from datetime import date
from graph import tools

tools.produit("KL-BAIE-ALU-02")            # fiche, avec source_catalogue ; None si la référence est inconnue
tools.eligibilite_tva("KL-FEN-ALU-01", True)
# {"taux": 0.055, "regle": "RGE-FEN-01", "mention": "...", "source": "CGI Art. 278-0 bis A / ...",
#  "raison": "Uw 1,30 ≤ 1,30 : vérifié", "eligible_reduit": True,
#  "limites": ["Sw >= 0,3 : aucune valeur Sw dans le catalogue, condition non vérifiée"], ...}
tools.majorations(depose_totale=True, etage=3, sans_ascenseur=True, hyper_centre=False)
# [{"code": "MAJ-CHNT-ACCES-08", "pct": 0.15, "type": "acces", ...}, {"code": "MAJ-CHNT-DEPOSE-07", "pct": 0.25, ...}]
tools.accord("K-Line", date(2026, 12, 16))
# {"actif": True, "remise_pct": 8.0, "date_fin": date(2026, 12, 31), "alerte": "K-Line : accord actif, expire dans 15 jour(s), ..."}
```

À savoir pour les lots qui consomment ces outils :

- les taux et pourcentages sont des `float` (`0.055`, `0.25`) ; `remise_pct` est en pourcentage (`8.0`) et vaut `0.0`
  quand l'accord n'est pas actif à la date demandée (la valeur du référentiel reste dans `remise_negociee_pct`) ;
- une référence absente du catalogue donne `taux = None` et une `raison` : on n'invente jamais un taux. Pour une
  désignation de Bruno (`FEN-ALU-1V`), `equivalent_propose` indique la référence du catalogue et la confiance ;
- `logement_plus_2_ans=None` suppose un logement de plus de 2 ans et l'écrit dans la `raison` ;
- si Neo4j ne répond pas, les outils lèvent `graph.db.GrapheIndisponible`.
