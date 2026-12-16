-- =====================================================================
-- Vues SQL du lot A : réconciliation et tableau de bord (E3, E10).
-- Appliquées par etl/load_sql.py après le chargement des données.
-- =====================================================================

-- Montant utile d'une écriture : le côté renseigné.
CREATE OR REPLACE VIEW v_ecriture AS
SELECT e.*, COALESCE(NULLIF(e.debit, 0), e.credit) AS montant,
       (e.journal = 'BQ' AND e.libelle ILIKE 'VIR CLIENT%') AS est_encaissement_client
FROM ecriture_compta e;

-- CA signé (devis), facturé HT (VE) et encaissé identifiable TTC (BQ « VIR CLIENT ») par mois.
CREATE OR REPLACE VIEW v_ca_mensuel AS
WITH mois AS (
    SELECT date_trunc('month', d)::date AS mois
    FROM generate_series(DATE '2026-01-01', DATE '2026-12-01', INTERVAL '1 month') d
),
signe AS (
    SELECT date_trunc('month', date_devis)::date AS mois, SUM(montant_ht) AS ca_signe_ht, COUNT(*) AS nb_signes
    FROM devis WHERE statut = 'signe' AND doublon_de IS NULL GROUP BY 1
),
facture AS (
    SELECT date_trunc('month', date_ecriture)::date AS mois, SUM(montant) AS ca_facture_ht, COUNT(*) AS nb_factures
    FROM v_ecriture WHERE journal = 'VE' GROUP BY 1
),
encaisse AS (
    SELECT date_trunc('month', date_ecriture)::date AS mois, SUM(montant) AS ca_encaisse_ttc, COUNT(*) AS nb_encaissements
    FROM v_ecriture WHERE est_encaissement_client GROUP BY 1
)
SELECT m.mois,
       COALESCE(s.ca_signe_ht, 0) AS ca_signe_ht, COALESCE(s.nb_signes, 0) AS nb_signes,
       COALESCE(f.ca_facture_ht, 0) AS ca_facture_ht, COALESCE(f.nb_factures, 0) AS nb_factures,
       COALESCE(e.ca_encaisse_ttc, 0) AS ca_encaisse_ttc, COALESCE(e.nb_encaissements, 0) AS nb_encaissements
FROM mois m
LEFT JOIN signe s USING (mois) LEFT JOIN facture f USING (mois) LEFT JOIN encaisse e USING (mois)
ORDER BY m.mois;

-- Signé et facturé par client.
CREATE OR REPLACE VIEW v_ca_client AS
SELECT c.id AS client_id, c.nom_brut AS client, c.type_client,
       (SELECT COUNT(*) FROM devis d WHERE d.client_id = c.id AND d.statut = 'signe' AND d.doublon_de IS NULL) AS nb_devis_signes,
       (SELECT COALESCE(SUM(d.montant_ht), 0) FROM devis d WHERE d.client_id = c.id AND d.statut = 'signe' AND d.doublon_de IS NULL) AS ca_signe_ht,
       (SELECT COUNT(*) FROM v_ecriture e WHERE e.journal = 'VE' AND e.client_id = c.id) AS nb_factures,
       (SELECT COALESCE(SUM(e.montant), 0) FROM v_ecriture e WHERE e.journal = 'VE' AND e.client_id = c.id) AS ca_facture_ht
FROM client c;

-- Devis en cours (ni signés, ni perdus, ni doublons), avec ancienneté.
CREATE OR REPLACE VIEW v_devis_en_cours AS
SELECT d.id, d.date_devis, c.nom_brut AS client, d.ville, d.objet_brut, d.montant_ht, d.taux_tva, d.statut,
       d.nb_relances, (CURRENT_DATE - d.date_devis) AS jours_depuis_devis
FROM devis d LEFT JOIN client c ON c.id = d.client_id
WHERE d.doublon_de IS NULL AND d.source <> 'devis_pdf'
  AND d.statut IN ('envoye', 'relance', 'a_refaire', 'brouillon', 'inconnu');

-- Écarts de réconciliation : tout ce qui ne se rapproche pas.
CREATE OR REPLACE VIEW v_ecarts_compta AS
SELECT 'devis_signe_non_facture' AS type_ecart, d.id AS objet_id, d.montant_ht AS montant, d.date_devis AS date_ref,
       'aucune facture VE rapprochée' AS detail
FROM devis d
WHERE d.statut = 'signe' AND d.doublon_de IS NULL
  AND NOT EXISTS (SELECT 1 FROM rapprochement_devis_facture r WHERE r.devis_id = d.id)
UNION ALL
SELECT 'facture_vente_non_encaissee', e.piece_ref, e.montant, e.date_ecriture, e.libelle
FROM v_ecriture e
WHERE e.journal = 'VE'
  AND NOT EXISTS (SELECT 1 FROM rapprochement_encaissement r WHERE r.piece_ref_facture = e.piece_ref)
UNION ALL
SELECT 'facture_fournisseur_non_comptabilisee', f.numero, f.total_ht, f.date_facture, f.fichier_source
FROM facture_fournisseur f WHERE f.ecriture_compta_id IS NULL
UNION ALL
SELECT 'ecriture_anomalie', COALESCE(e.piece_ref, e.id::text), e.montant, e.date_ecriture, e.journal || ' ' || e.libelle || ' : ' || e.anomalie
FROM v_ecriture e WHERE e.anomalie IS NOT NULL;
