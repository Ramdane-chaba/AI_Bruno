# Ontologie du graphe de connaissances (Ateliers Michel)

Le graphe (Neo4j 5) est **la référence de la connaissance** : produits du catalogue, règles RGE et TVA,
majorations de chantier, accords fournisseurs. Les **faits** (devis, factures, poses) restent dans PostgreSQL ;
le graphe n'en garde que ce qu'il faut pour les relier à la connaissance (identifiants et quelques attributs).

Sources chargées :

| Source | Contenu | Chargé par |
|---|---|---|
| `Pack-Marine-Michel-MD5/2-Referentiels-Ateliers-Michel.xlsx` | 14 produits, 9 règles, 5 accords | `graph/load_graph.py` |
| `etl/produit_alias.csv` | 16 désignations de Bruno → produit du référentiel (ou rien) | `graph/load_graph.py` |
| Tables SQL `client`, `devis`, `devis_ligne`, `pose`, `facture_fournisseur(_ligne)` | données de Bruno | `graph/load_sql_graph.py` (lecture seule) |

## 1. Concepts (nœuds)

Les 9 concepts du kit sont en gras ; les autres sont des ajouts justifiés plus bas.

| Label | Clé (unique) | Propriétés | Origine |
|---|---|---|---|
| **`Produit`** | `ref` | `designation`, `dimensions_std`, `prix_achat_ht`, `coef_marge`, `prix_vente_ht`, `temps_pose_h`, `taux_horaire_ht`, `uw`, `ud`, `delta_r`, `source_catalogue` | onglet `Grille_Tarifs_Fournisseurs` |
| **`Categorie`** | `nom` | `famille` : `fenetre`, `baie`, `porte_entree`, `volet`, `agencement` ou `autre` | colonne `Categorie` |
| **`Fournisseur`** | `cle` | `nom`, `dans_referentiel` | grille, accords, puis SQL |
| **`AccordCadre`** | `id` (`ACC-<clé fournisseur>`) | `actif_declare`, `remise_pct`, `date_fin` (date), `note` | onglet `Accords_Fournisseurs` |
| **`RegleTVA`** | `code` | `categorie_regle`, `condition`, `seuil_texte`, `conditions_non_verifiables` | onglet `Regles_RGE_2026`, codes `RGE-*` et `TVA-*` |
| `Majoration` | `code` | `type` (`depose`, `acces`, `centre`), `pct`, `etage_min`, `condition`, `mention` | même onglet, codes `MAJ-*` |
| `TauxTVA` | `valeur` | `libelle` | colonne `Taux_TVA_Applicable` |
| `SeuilThermique` | `id` (`<code règle>:<grandeur>`) | `grandeur` (`uw`, `ud`, `delta_r`), `operateur` (`<=` ou `>`), `valeur`, `unite` | colonne `Seuil_Technique_Uw` |
| `MentionObligatoire` | `texte` | | colonne `Mention_Obligatoire_Devis` |
| `SourceReglementaire` | `nom` | | colonne `Source_Reglementaire` |
| **`OuvrageReleve`** | `alias` | `libelle`, `categorie`, `confiance`, `justification` | `etl/produit_alias.csv` |
| `Client` | `id` (SQL) | `nom`, `nom_normalise`, `type_client` | table `client` |
| **`Chantier`** | `id` (`<client>:<lieu>`) | `lieu` | tables `devis` (ville) et `pose` (adresse) |
| `Logement` | — (propriété) | porté par la question : `logement_plus_2_ans` | voir §3.5 |
| **`Devis`** | `id` (`D2026-NNN`) | `date_devis`, `montant_ht`, `taux_tva`, `rge_declare`, `attestation_tva`, `statut`, `source` | table `devis` |
| `Facture` | `id` (`<clé fournisseur>:<numéro>`) | `numero`, `date_facture`, `total_ht`, `statut_extraction` | table `facture_fournisseur` |
| **`Commercial`** | `nom` | | un seul nœud : Bruno (voir §3.6) |

## 2. Relations

```
(:Produit)-[:DANS_CATEGORIE]->(:Categorie)
(:Produit)-[:FOURNI_PAR]->(:Fournisseur)
(:Fournisseur)-[:A_ACCORD]->(:AccordCadre)

(:RegleTVA)-[:IMPOSE_TAUX]->(:TauxTVA)
(:RegleTVA)-[:EXIGE_SEUIL]->(:SeuilThermique)
(:RegleTVA)-[:CONCERNE]->(:Categorie)
(:RegleTVA|Majoration)-[:EXIGE_MENTION]->(:MentionObligatoire)
(:RegleTVA|Majoration)-[:SOURCEE_PAR]->(:SourceReglementaire)

(:OuvrageReleve)-[:CORRESPOND_A {confiance, justification}]->(:Produit)

-- relations CALCULÉES par graph/rules.cypher (jamais saisies à la main)
(:Produit)-[:ELIGIBLE_A     {condition, grandeur, valeur, operateur, seuil}]->(:RegleTVA)
(:Produit)-[:NON_ELIGIBLE_A {motif,     grandeur, valeur, operateur, seuil}]->(:RegleTVA)
(:Produit)-[:SOUMIS_A       {condition, motif}]->(:RegleTVA)

-- données de Bruno (lues dans SQL)
(:Client)-[:A_CHANTIER]->(:Chantier)
(:Devis)-[:POUR_CLIENT]->(:Client)
(:Devis)-[:CONCERNE_CHANTIER]->(:Chantier)
(:Devis)-[:CONTIENT {quantite, prix_unitaire_ht}]->(:OuvrageReleve)
(:Devis)-[:SUIVI_PAR]->(:Commercial)
(:Facture)-[:EMISE_PAR]->(:Fournisseur)
(:Facture)-[:FACTURE {quantite, pu_ht}]->(:OuvrageReleve)
```

Exemple de chemin lisible, celui que suit une réponse du copilote :

```
(:Produit {ref:'KL-FEN-ALU-01', uw:1.30})
   -[:ELIGIBLE_A {condition:'logement de plus de 2 ans', grandeur:'uw', valeur:1.30, operateur:'<=', seuil:1.30}]->
(:RegleTVA {code:'RGE-FEN-01'})-[:IMPOSE_TAUX]->(:TauxTVA {valeur:0.055})
```

## 3. Choix de modélisation et justifications

### 3.1 `uw`, `ud` et `delta_r` sont trois propriétés distinctes

La colonne Excel `Coef_Uw_Thermique` mélange trois grandeurs physiques :

| Famille | Grandeur réelle | Unité | Sens du seuil |
|---|---|---|---|
| fenêtres, portes-fenêtres, baies | `uw` (déperdition de la fenêtre) | W/m²K | plus c'est **bas**, mieux c'est (`<=`) |
| portes d'entrée | `ud` (déperdition de la porte) | W/m²K | `<=` |
| volets | `delta_r` (résistance thermique additionnelle) | m²K/W | plus c'est **haut**, mieux c'est (`>`) |

Le prototype n8n lisait tout comme un « Uw ». Conséquence : pour un volet, 0,22 passait pour un excellent Uw.
Dans le graphe, chaque produit ne porte que la grandeur qui a un sens pour lui, et la règle compare la bonne
grandeur grâce à `SeuilThermique.grandeur`. Cas limite : `VR-SOLAIRE-BUB-08` a un ΔR de 0,22 ; le seuil est
**strictement** supérieur à 0,22, donc il **n'est pas éligible** à 5,5 %.

Les agencements n'ont aucune grandeur thermique (cellule vide dans l'Excel) : aucune propriété n'est créée.

### 3.2 `Majoration` est un concept distinct de `RegleTVA`

L'onglet des règles mélange deux choses : 6 règles de TVA et 3 majorations de temps de pose (`MAJ-CHNT-*`).
Les majorations y portent un « taux de TVA » de 5,5 % qui n'a aucun sens (c'est une valeur de remplissage).
Une `Majoration` n'a donc **pas** de relation `IMPOSE_TAUX` : elle porte un `pct` appliqué aux **heures**, et
un déclencheur structuré (`type`, `etage_min`). Le 5,5 % de l'Excel n'est pas chargé.

### 3.3 `SeuilThermique` : le seuil est une donnée, pas du code

Le seuil est lu dans la colonne `Seuil_Technique_Uw` (« `<= 1.30 W/m²K` », « `Ud <= 1.40 W/m²K` »,
« `Delta R > 0.22 m²K/W` ») et rangé dans un nœud `{grandeur, operateur, valeur}`. La règle d'éligibilité de
`graph/rules.cypher` compare `produit[grandeur]` au seuil : si Bruno change un seuil dans son référentiel, il
suffit de recharger, aucune ligne de code ne bouge.

### 3.4 Un accord est actif selon sa date, pas seulement selon son booléen

`AccordCadre` garde les deux informations : `actif_declare` (la colonne « Oui / Non ») et `date_fin`.
Un accord est **actif à une date D** si `actif_declare` est vrai **et** `date_fin >= D`. Le prototype ne lisait
que le booléen : au 1er janvier 2027, il continuerait d'annoncer 4 accords actifs alors qu'ils expirent tous le
31/12/2026. L'état n'est donc jamais stocké : il est calculé à la date demandée.

### 3.5 `Logement` : une condition portée par la question

L'âge du logement (plus ou moins de 2 ans) conditionne toutes les règles de TVA, mais il n'est connu que
chantier par chantier, et il n'existe dans aucune donnée chargée. Il est donc modélisé comme la **condition** des
relations calculées (`ELIGIBLE_A {condition:'logement de plus de 2 ans'}`) et fourni à l'interrogation
(`logement_plus_2_ans`). S'il est inconnu, la réponse le dit (« âge du logement supposé > 2 ans »).

### 3.6 `Commercial`

Les données ne nomment aucun commercial : Bruno fait tous les devis. Un seul nœud `Commercial {nom:'Bruno
Lemetayer'}` existe, pour que le concept du kit soit présent et que le modèle accepte un second commercial.

### 3.7 `OuvrageReleve` : le pivot entre les deux mondes de produits

Les devis, les factures et les notes de Bruno utilisent 8 désignations génériques (« Fenêtre PVC 2 vantaux »,
`VB-BOIS`…) qui ne sont pas des références du catalogue. Chaque désignation est un nœud `OuvrageReleve`, relié à
un `Produit` **quand un équivalent existe**, avec la `confiance` du rattachement. Le volet battant bois n'a
aucun équivalent : son nœud n'a pas de relation `CORRESPOND_A`, et toute question sur sa TVA répond
« non justifiable depuis le référentiel ».

### 3.8 `MentionObligatoire` et `SourceReglementaire`

Ce sont des nœuds, pas des propriétés : la mention doit être recopiée telle quelle sur le devis, et la source
est ce que cite chaque réponse du copilote. On peut ainsi demander « quelles règles reposent sur le CGI ? » ou
« quelle mention pour cette règle ? » sans relire un texte libre.

## 4. Rattachement des règles aux catégories

`RegleTVA -[:CONCERNE]-> Categorie` passe par la **famille** de la catégorie :

| Règle | Famille | Catégories du catalogue |
|---|---|---|
| `RGE-FEN-01` | `fenetre` | Fenêtres Alu, Fenêtres PVC (dont porte-fenêtre), Fenêtres Bois |
| `RGE-BAIE-02` | `baie` | Baies Vitrées |
| `RGE-PORTE-03` | `porte_entree` | Portes d'entrée |
| `RGE-VOLET-04` | `volet` | Volets Roulants |
| `TVA-NEUF-AGENC-06` | `agencement` | Agencement sur mesure |
| `TVA-RENO-STD-05` | — | repli : tout produit qui ne passe pas le seuil de sa famille |

Une catégorie inconnue reçoit la famille `autre` : aucune règle RGE ne s'y applique, et le taux réduit n'est pas
justifiable (le prototype, lui, la traitait comme une fenêtre).

## 5. Limites connues (à dire, pas à cacher)

1. **`Sw >= 0,3` (RGE-FEN-01) n'est pas vérifiable** : le catalogue ne contient aucune valeur Sw. La règle porte
   `conditions_non_verifiables`, et chaque réponse qui s'appuie sur RGE-FEN-01 rappelle cette limite.
2. **Volet battant bois** : RGE-VOLET-04 vise aussi les volets battants, mais le référentiel n'en contient aucun.
   Sans ΔR, le graphe ne peut ni accorder ni refuser le taux réduit.
3. **Rattachements à relire** (`etl/produit_alias.csv`) : fenêtre alu 1 vantail (le catalogue n'a que du
   2 vantaux), baie alu 240 (215 cm au catalogue), fenêtre bois 2 vantaux (deux candidats). La confiance est
   portée par `CORRESPOND_A` et répétée dans les réponses.
4. **Accords de démonstration** : l'onglet des accords est marqué « données de démo ». Les 4 accords actifs
   concernent des fournisseurs chez qui Bruno n'a aucune facture ; ses fournisseurs réels n'ont aucun accord.
5. **Portes d'entrée : Ud <= 1,40** dans le référentiel. Le devis PDF du prototype n8n cite « Ud <= 1,7 » :
   c'est le graphe qui fait foi.
6. **Attestation TVA et âge du logement** : ils ne sont pas dans le référentiel ; l'éligibilité calculée est
   celle du **produit**, sous réserve des conditions du chantier.
