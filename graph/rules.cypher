// =====================================================================================
// Règles métier explicites du graphe (lot B, tâche B3).
//
// Chaque bloc commence par « // @nom: <identifiant> » et « // @type: ecriture | lecture ».
//   - ecriture : relation CALCULÉE à partir des données du référentiel (python -m graph.load_graph les rejoue) ;
//   - lecture  : requête PARAMÉTRÉE, appelée par graph/tools.py (jamais de Cypher construit à la main).
// Aucun seuil, aucun taux, aucun pourcentage n'est écrit ici : ils viennent tous des nœuds du graphe.
// =====================================================================================

// @nom: nettoyage_des_relations_calculees
// @type: ecriture
// On repart de zéro à chaque passage : une valeur corrigée dans le référentiel change bien la conclusion.
MATCH (:Produit)-[r:ELIGIBLE_A|NON_ELIGIBLE_A|SOUMIS_A|COUVERT_PAR]->()
DELETE r;

// @nom: role_des_regles_tva
// @type: ecriture
// Trois rôles : taux réduit (règle RGE avec seuil technique), taux normal (agencement, logement récent),
// taux intermédiaire (rénovation qui ne passe pas le seuil RGE).
MATCH (r:RegleTVA)
SET r.role = CASE
    WHEN exists((r)-[:EXIGE_SEUIL]->()) THEN 'taux_reduit'
    WHEN r.famille = 'agencement' THEN 'taux_normal'
    ELSE 'taux_intermediaire' END;

// @nom: fabrication_interne
// @type: ecriture
// L'atelier de Bruno n'est pas un fournisseur externe : pas d'accord-cadre attendu.
MATCH (f:Fournisseur)
SET f.fabrication_interne = f.nom CONTAINS 'Atelier Michel';

// @nom: produit_eligible_au_taux_reduit
// @type: ecriture
// Un produit est éligible à la règle RGE de sa famille si SA grandeur thermique (uw, ud ou delta_r, désignée par le
// seuil) respecte le seuil. Les bornes sont celles du référentiel : « <= 1.30 » inclut 1,30 ; « > 0.22 » exclut 0,22.
MATCH (p:Produit)-[:DANS_CATEGORIE]->(:Categorie)<-[:CONCERNE]-(r:RegleTVA {role: 'taux_reduit'})-[:EXIGE_SEUIL]->(s:SeuilThermique)
WITH p, r, s, p[s.grandeur] AS valeur
WHERE valeur IS NOT NULL AND CASE s.operateur
    WHEN '<=' THEN valeur <= s.valeur
    WHEN '<' THEN valeur < s.valeur
    WHEN '>=' THEN valeur >= s.valeur
    WHEN '>' THEN valeur > s.valeur
    ELSE false END
MERGE (p)-[e:ELIGIBLE_A]->(r)
SET e.condition = 'logement de plus de 2 ans', e.grandeur = s.grandeur, e.valeur = valeur,
    e.operateur = s.operateur, e.seuil = s.valeur;

// @nom: produit_non_eligible_au_taux_reduit
// @type: ecriture
// Seuil non respecté, ou grandeur absente du catalogue : la règle RGE est écartée (avec le motif),
// et le produit relève du taux intermédiaire de rénovation.
MATCH (p:Produit)-[:DANS_CATEGORIE]->(:Categorie)<-[:CONCERNE]-(r:RegleTVA {role: 'taux_reduit'})-[:EXIGE_SEUIL]->(s:SeuilThermique)
WHERE NOT (p)-[:ELIGIBLE_A]->(r)
WITH p, r, s, p[s.grandeur] AS valeur
MERGE (p)-[n:NON_ELIGIBLE_A]->(r)
SET n.motif = CASE WHEN valeur IS NULL THEN 'valeur thermique absente du catalogue' ELSE 'seuil thermique non respecté' END,
    n.grandeur = s.grandeur, n.valeur = valeur, n.operateur = s.operateur, n.seuil = s.valeur
WITH p, n
MATCH (repli:RegleTVA {role: 'taux_intermediaire'})
MERGE (p)-[s2:SOUMIS_A {condition: 'logement de plus de 2 ans'}]->(repli)
SET s2.motif = n.motif;

// @nom: produit_sans_regle_rge
// @type: ecriture
// Catégorie qu'aucune règle RGE ne vise (famille « autre ») : taux intermédiaire, et on dit pourquoi.
MATCH (p:Produit)-[:DANS_CATEGORIE]->(c:Categorie)
WHERE c.famille <> 'agencement' AND NOT (p)-[:ELIGIBLE_A|SOUMIS_A]->()
MATCH (repli:RegleTVA {role: 'taux_intermediaire'})
MERGE (p)-[s:SOUMIS_A {condition: 'logement de plus de 2 ans'}]->(repli)
SET s.motif = 'aucune règle RGE ne vise cette catégorie';

// @nom: agencement_au_taux_normal
// @type: ecriture
// L'agencement mobilier (dressing, bibliothèque) est toujours au taux normal, quel que soit l'âge du logement.
MATCH (p:Produit)-[:DANS_CATEGORIE]->(:Categorie {famille: 'agencement'})
MATCH (r:RegleTVA {role: 'taux_normal'})
MERGE (p)-[s:SOUMIS_A {condition: 'toujours'}]->(r)
SET s.motif = 'agencement mobilier';

// @nom: logement_recent_au_taux_normal
// @type: ecriture
// Dans un logement de moins de 2 ans, aucun taux réduit ni intermédiaire n'est possible.
MATCH (p:Produit)-[:DANS_CATEGORIE]->(c:Categorie)
WHERE c.famille <> 'agencement'
MATCH (r:RegleTVA {role: 'taux_normal'})
MERGE (p)-[s:SOUMIS_A {condition: 'logement de moins de 2 ans'}]->(r)
SET s.motif = 'logement de moins de 2 ans';

// @nom: produit_couvert_par_accord
// @type: ecriture
// Le lien dit seulement qu'un accord EXISTE pour le fournisseur du produit. Qu'il soit actif dépend de la date :
// voir la requête « accord_a_la_date ».
MATCH (p:Produit)-[:FOURNI_PAR]->(:Fournisseur)-[:A_ACCORD]->(a:AccordCadre)
MERGE (p)-[:COUVERT_PAR]->(a);

// @nom: controle_une_regle_par_cas
// @type: lecture
// Contrôle de cohérence : chaque produit doit avoir exactement une règle pour un logement ancien et une pour un
// logement récent. La requête ne doit rien renvoyer.
MATCH (p:Produit)
OPTIONAL MATCH (p)-[e:ELIGIBLE_A|SOUMIS_A]->(:RegleTVA)
WITH p, collect(e.condition) AS conditions
WITH p, size([c IN conditions WHERE c IN ['logement de plus de 2 ans', 'toujours']]) AS ancien,
        size([c IN conditions WHERE c IN ['logement de moins de 2 ans', 'toujours']]) AS recent
WHERE ancien <> 1 OR recent <> 1
RETURN p.ref AS ref, ancien, recent;

// @nom: fiche_produit
// @type: lecture
MATCH (p:Produit {ref: $ref})-[:DANS_CATEGORIE]->(c:Categorie)
MATCH (p)-[:FOURNI_PAR]->(f:Fournisseur)
RETURN p.ref AS ref, p.designation AS designation, c.nom AS categorie, c.famille AS famille, f.nom AS fournisseur,
       f.cle AS fournisseur_cle, p.dimensions_std AS dimensions_std, p.prix_achat_ht AS prix_achat_ht,
       p.coef_marge AS coef_marge, p.prix_vente_ht AS prix_vente_ht, p.temps_pose_h AS temps_pose_h,
       p.taux_horaire_ht AS taux_horaire_ht, p.uw AS uw, p.ud AS ud, p.delta_r AS delta_r,
       p.source_catalogue AS source_catalogue;

// @nom: tva_du_produit
// @type: lecture
// $conditions = ['logement de plus de 2 ans', 'toujours'] ou ['logement de moins de 2 ans', 'toujours'].
MATCH (p:Produit {ref: $ref})-[e:ELIGIBLE_A|SOUMIS_A]->(r:RegleTVA)-[:IMPOSE_TAUX]->(t:TauxTVA)
WHERE e.condition IN $conditions
OPTIONAL MATCH (r)-[:EXIGE_MENTION]->(m:MentionObligatoire)
OPTIONAL MATCH (r)-[:SOURCEE_PAR]->(s:SourceReglementaire)
OPTIONAL MATCH (p)-[n:NON_ELIGIBLE_A]->(ecartee:RegleTVA)
RETURN p.ref AS ref, p.source_catalogue AS source_catalogue, type(e) AS relation, e.condition AS condition,
       e.motif AS motif, e.grandeur AS grandeur, e.valeur AS valeur, e.operateur AS operateur, e.seuil AS seuil,
       r.code AS regle, r.role AS role, r.conditions_non_verifiables AS conditions_non_verifiables,
       t.valeur AS taux, m.texte AS mention, s.nom AS source,
       ecartee.code AS regle_ecartee, n.grandeur AS grandeur_ecartee, n.valeur AS valeur_ecartee,
       n.operateur AS operateur_ecarte, n.seuil AS seuil_ecarte;

// @nom: majorations_applicables
// @type: lecture
// Le seuil d'étage (2) est une donnée de la majoration, lue dans le référentiel.
MATCH (m:Majoration)
WHERE (m.type = 'depose' AND $depose_totale)
   OR (m.type = 'acces' AND $sans_ascenseur AND $etage >= m.etage_min)
   OR (m.type = 'centre' AND $hyper_centre)
OPTIONAL MATCH (m)-[:EXIGE_MENTION]->(me:MentionObligatoire)
OPTIONAL MATCH (m)-[:SOURCEE_PAR]->(s:SourceReglementaire)
RETURN m.code AS code, m.pct AS pct, m.type AS type, m.condition AS condition, me.texte AS mention, s.nom AS source
ORDER BY code;

// @nom: accord_a_la_date
// @type: lecture
// Un accord est actif à la date $date s'il est déclaré actif ET si sa date de fin n'est pas dépassée.
MATCH (f:Fournisseur {cle: $cle})
OPTIONAL MATCH (f)-[:A_ACCORD]->(a:AccordCadre)
RETURN f.nom AS fournisseur, f.cle AS cle, coalesce(f.fabrication_interne, false) AS fabrication_interne,
       a.id AS accord, a.actif_declare AS actif_declare, a.remise_pct AS remise_pct, a.date_fin AS date_fin, a.note AS note,
       a IS NOT NULL AND a.actif_declare AND (a.date_fin IS NULL OR a.date_fin >= $date) AS actif,
       CASE WHEN a.date_fin IS NULL THEN null ELSE duration.inDays($date, a.date_fin).days END AS jours_restants;

// @nom: accords_a_la_date
// @type: lecture
MATCH (f:Fournisseur)-[:A_ACCORD]->(a:AccordCadre)
OPTIONAL MATCH (p:Produit)-[:FOURNI_PAR]->(f)
WITH f, a, count(p) AS nb_produits_catalogue
RETURN f.nom AS fournisseur, f.cle AS cle, a.id AS accord, a.actif_declare AS actif_declare, a.remise_pct AS remise_pct,
       a.date_fin AS date_fin, nb_produits_catalogue,
       a.actif_declare AND (a.date_fin IS NULL OR a.date_fin >= $date) AS actif,
       CASE WHEN a.date_fin IS NULL THEN null ELSE duration.inDays($date, a.date_fin).days END AS jours_restants
ORDER BY fournisseur;

// @nom: ouvrage_releve
// @type: lecture
// Désignation de Bruno (« Volet battant bois », « FEN-PVC-2V ») et son équivalent au catalogue, s'il existe.
MATCH (o:OuvrageReleve {alias: $alias})
OPTIONAL MATCH (o)-[c:CORRESPOND_A]->(p:Produit)
RETURN o.alias AS alias, o.libelle AS libelle, o.categorie AS categorie, o.confiance AS confiance,
       o.justification AS justification, p.ref AS ref_produit;

// @nom: liste_ouvrages
// @type: lecture
MATCH (o:OuvrageReleve)
OPTIONAL MATCH (o)-[:CORRESPOND_A]->(p:Produit)
RETURN o.alias AS alias, o.libelle AS libelle, o.categorie AS categorie, o.confiance AS confiance,
       o.justification AS justification, p.ref AS ref_produit
ORDER BY libelle;

// @nom: liste_produits
// @type: lecture
// $famille et $fournisseur_cle sont facultatifs (null = pas de filtre). $conditions : voir « tva_du_produit ».
MATCH (p:Produit)-[:DANS_CATEGORIE]->(c:Categorie)
MATCH (p)-[:FOURNI_PAR]->(f:Fournisseur)
WHERE ($famille IS NULL OR c.famille = $famille) AND ($fournisseur_cle IS NULL OR f.cle = $fournisseur_cle)
OPTIONAL MATCH (p)-[e:ELIGIBLE_A|SOUMIS_A]->(r:RegleTVA)-[:IMPOSE_TAUX]->(t:TauxTVA)
WHERE e.condition IN $conditions
RETURN p.ref AS ref, p.designation AS designation, c.nom AS categorie, c.famille AS famille, f.nom AS fournisseur,
       f.cle AS fournisseur_cle, p.dimensions_std AS dimensions_std, p.prix_achat_ht AS prix_achat_ht,
       p.coef_marge AS coef_marge, p.prix_vente_ht AS prix_vente_ht, p.temps_pose_h AS temps_pose_h,
       p.taux_horaire_ht AS taux_horaire_ht, p.uw AS uw, p.ud AS ud, p.delta_r AS delta_r,
       p.source_catalogue AS source_catalogue, r.code AS regle_tva, t.valeur AS taux_tva
ORDER BY ref;

// @nom: liste_regles_tva
// @type: lecture
// $code est facultatif (null = toutes les règles).
MATCH (r:RegleTVA)-[:IMPOSE_TAUX]->(t:TauxTVA)
WHERE $code IS NULL OR r.code = $code
OPTIONAL MATCH (r)-[:EXIGE_SEUIL]->(s:SeuilThermique)
OPTIONAL MATCH (r)-[:EXIGE_MENTION]->(m:MentionObligatoire)
OPTIONAL MATCH (r)-[:SOURCEE_PAR]->(src:SourceReglementaire)
OPTIONAL MATCH (r)-[:CONCERNE]->(c:Categorie)
WITH r, t, s, m, src, c ORDER BY c.nom
WITH r, t, s, m, src, collect(c.nom) AS categories
RETURN r.code AS code, 'tva' AS type, r.role AS role, r.categorie_regle AS categorie_regle, r.condition AS condition,
       t.valeur AS taux_tva, s.grandeur AS grandeur, s.operateur AS operateur, s.valeur AS seuil, s.unite AS unite,
       r.seuil_texte AS seuil_texte, categories, m.texte AS mention, src.nom AS source,
       r.conditions_non_verifiables AS conditions_non_verifiables
ORDER BY code;

// @nom: liste_majorations
// @type: lecture
MATCH (m:Majoration)
WHERE $code IS NULL OR m.code = $code
OPTIONAL MATCH (m)-[:EXIGE_MENTION]->(me:MentionObligatoire)
OPTIONAL MATCH (m)-[:SOURCEE_PAR]->(src:SourceReglementaire)
RETURN m.code AS code, 'majoration' AS type, m.type AS declencheur, m.categorie_regle AS categorie_regle,
       m.condition AS condition, m.pct AS majoration_pct, m.etage_min AS etage_min, me.texte AS mention, src.nom AS source
ORDER BY code;

// =====================================================================================
// Données de Bruno (chargées par graph/load_sql_graph.py à partir de la base SQL)
// =====================================================================================

// @nom: fournisseur_reel_de_bruno
// @type: ecriture
// Un fournisseur est « réel » si Bruno a au moins une facture scannée ou une écriture d'achat chez lui.
MATCH (f:Fournisseur)
OPTIONAL MATCH (fa:Facture)-[:EMISE_PAR]->(f)
WITH f, count(fa) AS nb_factures
SET f.nb_factures = nb_factures,
    f.fournisseur_reel = nb_factures > 0 OR coalesce(f.nb_ecritures_achat, 0) > 0;

// @nom: accords_et_achats
// @type: lecture
// Pour chaque fournisseur : a-t-il un accord actif à la date $date, et Bruno achète-t-il chez lui ?
MATCH (f:Fournisseur)
OPTIONAL MATCH (f)-[:A_ACCORD]->(a:AccordCadre)
OPTIONAL MATCH (p:Produit)-[:FOURNI_PAR]->(f)
WITH f, a, count(p) AS nb_produits_catalogue
RETURN f.nom AS fournisseur, f.cle AS cle, coalesce(f.fabrication_interne, false) AS fabrication_interne,
       a.id AS accord, a.remise_pct AS remise_pct, a.date_fin AS date_fin,
       a IS NOT NULL AND a.actif_declare AND (a.date_fin IS NULL OR a.date_fin >= $date) AS accord_actif,
       coalesce(f.nb_factures, 0) AS nb_factures, coalesce(f.nb_ecritures_achat, 0) AS nb_ecritures_achat,
       coalesce(f.fournisseur_reel, false) AS fournisseur_reel, nb_produits_catalogue
ORDER BY fournisseur;

// @nom: devis_du_client
// @type: lecture
// Du client à la règle de TVA, en passant par le devis, l'ouvrage relevé et le produit du catalogue.
MATCH (c:Client) WHERE c.nom_normalise CONTAINS $client
MATCH (d:Devis)-[:POUR_CLIENT]->(c) WHERE d.doublon_de IS NULL
OPTIONAL MATCH (d)-[:CONCERNE_CHANTIER]->(ch:Chantier)
OPTIONAL MATCH (d)-[l:CONTIENT]->(o:OuvrageReleve)
OPTIONAL MATCH (o)-[k:CORRESPOND_A]->(p:Produit)
OPTIONAL MATCH (p)-[e:ELIGIBLE_A|SOUMIS_A]->(r:RegleTVA)-[:IMPOSE_TAUX]->(t:TauxTVA) WHERE e.condition IN $conditions
RETURN c.nom AS client, d.id AS devis, d.date_devis AS date_devis, d.statut AS statut, d.montant_ht AS montant_ht,
       d.taux_tva AS taux_tva_devis, ch.lieu AS lieu, o.libelle AS ouvrage, l.quantite AS quantite, p.ref AS ref_produit,
       k.confiance AS confiance, r.code AS regle_tva, t.valeur AS taux_tva_regle
ORDER BY devis, ouvrage;

// @nom: devis_taux_reduit_non_justifie
// @type: lecture
// Devis au taux réduit qui contiennent un ouvrage que le référentiel ne permet pas de justifier à ce taux :
// soit l'ouvrage n'a aucun équivalent au catalogue, soit son produit n'est éligible à aucune règle RGE.
MATCH (:RegleTVA {role: 'taux_reduit'})-[:IMPOSE_TAUX]->(t:TauxTVA)
WITH collect(DISTINCT t.valeur) AS taux_reduits
MATCH (d:Devis)-[:CONTIENT]->(o:OuvrageReleve)
WHERE d.taux_tva IN taux_reduits AND d.doublon_de IS NULL
  AND NOT (o)-[:CORRESPOND_A]->(:Produit)-[:ELIGIBLE_A]->(:RegleTVA)
OPTIONAL MATCH (d)-[:POUR_CLIENT]->(c:Client)
WITH d, c, o ORDER BY o.libelle
RETURN d.id AS devis, c.nom AS client, d.statut AS statut, d.taux_tva AS taux_tva, collect(DISTINCT o.libelle) AS ouvrages_non_justifies
ORDER BY devis;

// @nom: liste_clients
// @type: lecture
MATCH (c:Client)
RETURN c.id AS id, c.nom AS nom, c.nom_normalise AS nom_normalise, c.type_client AS type_client
ORDER BY nom;
