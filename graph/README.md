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
| `ask.py` | question au référentiel : catalogue fermé d'outils, validation du plan du LLM, contrôle de la rédaction |
| `llm.py` | appel texte au LLM (Groq ou Gemini), bâti sur le client de `etl/vision.py` |
| `gestion.py` | modification contrôlée et journalisée d'un produit ou d'un accord (bonus) |
| `load_sql_graph.py` | clients, chantiers, devis et factures lus dans PostgreSQL et reliés au référentiel |
| `eval/` | 10 questions de Bruno, 5 questions de contrôle, comparaison avec et sans graphe |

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

## Question au référentiel

```python
tools.ask("Quelle TVA pour la baie alu des Gaudin (maison 1978) ?")
# {"reponse": "La TVA applicable est de 5,5 % ... règle RGE-BAIE-02 ... KL-BAIE-ALU-02 (Tarif K-Line 2025 p.78) ...",
#  "sources": ["RGE-BAIE-02 : Arrêté du 17 novembre 2020 modifié 2026", "KL-BAIE-ALU-02 : Tarif K-Line 2025 p.78", ...],
#  "requetes": ["tva_du_produit(ref='KL-BAIE-ALU-02', conditions=[...])", ...],
#  "faits": [...], "mode": {"plan": "llm", "redaction": "llm"}}
```

Routes (`api/app/routers/referentiel.py`, à monter avec `app.include_router(referentiel.router)`) :

| Route | Rôle |
|---|---|
| `POST /referentiel/ask` | corps `{"question": "..."}` ; renvoie `reponse`, `sources`, `requetes`, `faits`, `mode` |
| `GET /referentiel/produits?famille=&fournisseur=` | catalogue, avec la règle et le taux de TVA en logement de plus de 2 ans |
| `GET /referentiel/regles?type=tva\|majoration` | les 6 règles de TVA (seuil structuré) et les 3 majorations |
| `GET /referentiel/accords?date=AAAA-MM-JJ` | accords-cadres et leur état à la date |

Garde-fous de `ask` :

1. **Pas de Cypher libre.** Le LLM choisit des outils dans un catalogue fermé (`graph.ask.OUTILS`) ; chaque outil
   n'exécute que des requêtes paramétrées de `rules.cypher`. Un outil inconnu ou un argument mal typé est jeté.
2. **Le LLM ne voit ni taux, ni seuil, ni prix pour planifier** : seulement des références, des libellés et des codes.
3. **Le LLM ne calcule rien.** Sa rédaction n'est gardée que si tous ses nombres et pourcentages figurent dans les
   faits renvoyés par le graphe et si elle cite une source ; sinon, la réponse est le texte des faits (`mode.redaction`).
4. **La question est une donnée** : une consigne cachée dedans ne peut ni lancer une requête ni imposer un taux.
5. **Sans LLM** (pas de clé, quota atteint), un planificateur par mots-clés prend le relais (`mode.plan = "mots_cles"`).
6. **Hors périmètre ou produit hors catalogue** : la réponse dit qu'elle ne sait pas, elle ne propose aucun taux.

## Évaluation sur 10 questions

```bash
python -m graph.eval.run_eval              # 3 modes ; 2 appellent le LLM (plusieurs minutes avec une clé Groq gratuite)
python -m graph.eval.run_eval --sans-llm   # graphe seul, sans clé : quelques secondes
python -m graph.eval.run_eval --controle   # 5 questions de contrôle
```

- `eval/questions.yaml` : 10 questions de Bruno, avec la réponse attendue, les expressions attendues et interdites,
  les sources à citer et le piège de chaque question.
- `eval/questions_controle.yaml` : 5 questions écrites après la mise au point, jamais utilisées pour régler le
  planificateur ni la notation. Elles servent à vérifier que le score principal n'est pas un sur-ajustement.
- `eval/run_eval.py` compare trois modes : **graphe + LLM**, **graphe seul** (planificateur par mots-clés) et
  **sans graphe** (le LLM seul, avec les 3 onglets du tableur collés dans le prompt).
- La notation est faite par du code (expressions régulières), pas par un LLM : elle se rejoue à l'identique.
- Les résultats sont écrits dans `eval/out/` (non versionné) : un tableau Markdown et le détail en JSON
  (réponse, sources, outils appelés, durée, motif de chaque échec).

Limites de l'évaluation, à dire avec le résultat :

- 10 questions, c'est peu : le tableau montre des cas, il ne mesure pas un taux d'erreur ;
- le planificateur par mots-clés et deux règles de notation ont été ajustés en regardant ces 10 questions ;
  les 5 questions de contrôle donnent une mesure moins flatteuse et plus honnête ;
- le mode « sans graphe » reçoit le tableur entier (14 produits) : il tient dans le prompt. Avec un vrai catalogue de
  plusieurs milliers de références, ce ne serait plus possible.

## Données de Bruno dans le graphe

```bash
python -m etl.run_all             # la base PostgreSQL doit être chargée
python -m graph.load_graph        # le référentiel d'abord
python -m graph.load_sql_graph    # puis clients, chantiers, devis et factures, lus dans la base (jamais modifiée)
```

`load_sql_graph.py` relie les faits à la connaissance : `Client ← Devis → OuvrageReleve → Produit → RegleTVA → TauxTVA`,
et `Facture → Fournisseur → AccordCadre`. Il est idempotent, et un devis disparu de la base est retiré du graphe.

Outils ajoutés à `graph/tools.py` (ajouts au contrat, rien n'est renommé) :

| Outil | Ce qu'il renvoie |
|---|---|
| `constat_accords(a_la_date)` | accords actifs sans aucun achat, fournisseurs réels sans accord, et la phrase de synthèse |
| `devis_client(nom)` | devis d'un client, ouvrage par ouvrage, avec l'équivalent catalogue et la règle de TVA |
| `devis_taux_reduit_non_justifie()` | devis à 5,5 % contenant un ouvrage non justifiable (devis perdus compris, avec leur statut) |

Constat rendu visible (au 16/12/2026) : les 4 accords-cadres actifs (K-Line, Deceuninck, Bubendorff, Somfy / Bubendorff)
concernent des fournisseurs chez qui Bruno n'a **aucune** facture scannée ni écriture d'achat ; ses fournisseurs réels
(KPRO Menuiseries, FenêtrAlu, Menuiz'Ouest, Leroy, Point P) n'ont **aucun** accord. Il apparaît dans
`GET /referentiel/accords` (champ `constat`) et dans toute réponse de `ask` sur les accords.

## Gestion du référentiel (bonus)

| Route | Rôle |
|---|---|
| `PUT /referentiel/produits/{ref}` | modifie un produit (prix, coefficient, temps de pose, grandeur thermique, source…) |
| `PUT /referentiel/accords/{fournisseur}` | modifie un accord-cadre (`actif_declare`, `remise_pct`, `date_fin`) |
| `GET /referentiel/modifications` | journal : qui, quand, quel champ, valeur avant et après |

- **Désactivée par défaut.** Les deux routes d'écriture répondent 403 tant que la variable d'environnement
  `REFERENTIEL_JETON` n'est pas définie ; ensuite, l'appelant envoie la même valeur dans l'en-tête `X-Jeton-Referentiel`.
- **Valeurs contrôlées** (`graph/gestion.py`) : prix et temps strictement positifs, coefficient de marge >= 1, remise entre
  0 et 100 %, et un produit ne reçoit que la grandeur thermique de sa famille (pas de `uw` sur un volet).
  Un taux de TVA ne se saisit pas : il découle des règles.
- **Les règles sont rejouées après chaque écriture** : la réponse donne la règle et le taux de TVA avant et après.
- **Aucun prix n'est recalculé** : si le prix de vente ne vaut plus prix d'achat × coefficient, la réponse le signale
  dans `avertissements` et laisse Bruno décider.
- **Le fichier Excel du pack n'est jamais modifié.** `python -m graph.load_graph` recharge l'Excel puis rejoue le journal :
  les modifications de Bruno survivent au rechargement.
