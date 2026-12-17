-- =====================================================================
-- Schéma SQL v1 : copilote des Ateliers Michel (contrat entre les lots)
-- PostgreSQL 16. Propriétaire : lot A.
-- Règle : on peut AJOUTER des colonnes ou des tables ; on ne renomme ni
-- ne supprime rien sans PR annoncée à l'équipe.
-- Le script est idempotent : il recrée tout (données rechargées par etl/load_sql.py).
-- =====================================================================

DROP VIEW IF EXISTS v_ecarts_compta, v_ca_mensuel, v_devis_en_cours, v_chantiers_semaine CASCADE;
DROP TABLE IF EXISTS alerte, predevis, rapprochement_devis_facture, rapprochement_encaissement,
    facture_fournisseur_ligne, facture_fournisseur, ecriture_compta, pose, devis_ligne, devis,
    accord, produit_alias, produit, regle, fournisseur, client CASCADE;

-- ---------- Référentiel (copie de lecture ; la référence est le graphe, lot B) ----------

CREATE TABLE client (
    id            SERIAL PRIMARY KEY,
    nom_normalise TEXT NOT NULL UNIQUE,      -- ex. 'gaudin', 'sci les tilleuls'
    nom_brut      TEXT NOT NULL,             -- première graphie rencontrée
    type_client   TEXT                       -- particulier | sci | copropriete | collectivite
);

CREATE TABLE fournisseur (
    id            SERIAL PRIMARY KEY,
    nom           TEXT NOT NULL,
    nom_normalise TEXT NOT NULL UNIQUE,      -- ex. 'k-line', 'kpro', 'fenetralu'
    dans_referentiel BOOLEAN NOT NULL DEFAULT FALSE  -- présent dans 2-Referentiels (catalogue officiel)
);

CREATE TABLE produit (
    ref              TEXT PRIMARY KEY,       -- ex. 'KL-FEN-ALU-01'
    categorie        TEXT NOT NULL,
    fournisseur_id   INTEGER REFERENCES fournisseur(id),
    designation      TEXT NOT NULL,
    dimensions_std   TEXT,
    prix_achat_ht    NUMERIC(10,2),
    coef_marge       NUMERIC(5,3),
    prix_vente_ht    NUMERIC(10,2),
    temps_pose_h     NUMERIC(5,2),
    taux_horaire_ht  NUMERIC(8,2),
    uw               NUMERIC(4,2),           -- Uw / Ud (W/m²K) : fenêtres, baies, portes
    delta_r          NUMERIC(4,2),           -- ΔR (m²K/W) : volets (la colonne Excel « Uw » contient en fait ΔR)
    source_catalogue TEXT
);

CREATE TABLE regle (
    code              TEXT PRIMARY KEY,      -- ex. 'RGE-FEN-01'
    categorie_regle   TEXT NOT NULL,
    type_regle        TEXT NOT NULL,         -- tva | majoration
    condition         TEXT,
    seuil             TEXT,
    taux_tva          NUMERIC(5,4),          -- NULL pour les majorations (le 5,5 % de l'Excel n'a pas de sens)
    majoration_pct    NUMERIC(5,4),
    mention           TEXT,
    source            TEXT
);

-- Pivot du projet : désignations/références libres de Bruno -> produit du référentiel (ou NULL)
CREATE TABLE produit_alias (
    alias          TEXT PRIMARY KEY,         -- forme normalisée (minuscules, sans accents)
    alias_brut     TEXT NOT NULL,
    ref_produit    TEXT REFERENCES produit(ref),  -- NULL = aucun équivalent dans le référentiel
    categorie      TEXT,                     -- catégorie déduite même sans équivalent exact
    confiance      TEXT NOT NULL,            -- haute | moyenne | faible | aucune
    justification  TEXT NOT NULL
);

CREATE TABLE accord (
    id              SERIAL PRIMARY KEY,
    fournisseur_id  INTEGER NOT NULL REFERENCES fournisseur(id),
    actif           BOOLEAN NOT NULL,
    remise_pct      NUMERIC(5,2) NOT NULL,
    date_fin        DATE,
    note            TEXT
);

-- ---------- Faits (données de Bruno) ----------

CREATE TABLE devis (
    id              TEXT PRIMARY KEY,        -- 'D2026-NNN'
    numero_brut     TEXT NOT NULL,
    date_devis      DATE,
    date_devis_brut TEXT,
    client_id       INTEGER REFERENCES client(id),
    ville           TEXT,
    objet_brut      TEXT,
    montant_ht      NUMERIC(10,2),
    montant_brut    TEXT,
    taux_tva        NUMERIC(5,4),            -- 0.055 | 0.10 | 0.20 | NULL (inconnu)
    tva_brut        TEXT,
    rge_declare     BOOLEAN NOT NULL DEFAULT FALSE,
    attestation_tva BOOLEAN,                 -- NULL = inconnu ; FALSE = « NON FOURNIE »
    statut          TEXT NOT NULL CHECK (statut IN ('brouillon','envoye','relance','signe','perdu','a_refaire','inconnu')),
    statut_brut     TEXT,
    nb_relances     INTEGER NOT NULL DEFAULT 0,
    remarque        TEXT,
    source          TEXT NOT NULL,           -- 'suivi_devis_xlsx' | 'devis_pdf' | 'copilote'
    doublon_de      TEXT REFERENCES devis(id),
    date_envoi      DATE,
    date_validation TIMESTAMPTZ
);

CREATE TABLE devis_ligne (
    id               SERIAL PRIMARY KEY,
    devis_id         TEXT NOT NULL REFERENCES devis(id) ON DELETE CASCADE,
    alias            TEXT,
    ref_produit      TEXT REFERENCES produit(ref),
    designation      TEXT NOT NULL,
    quantite         INTEGER NOT NULL DEFAULT 1,
    quantite_connue  BOOLEAN NOT NULL DEFAULT FALSE,
    prix_unitaire_ht NUMERIC(10,2),
    taux_tva         NUMERIC(5,4),
    regle_tva        TEXT
);

CREATE TABLE pose (
    id              SERIAL PRIMARY KEY,
    semaine         INTEGER,
    jour            TEXT,
    equipe          TEXT,
    client_id       INTEGER REFERENCES client(id),
    adresse         TEXT,
    ouvrage         TEXT,
    heures_prevues  NUMERIC(5,2),
    heures_reelles  NUMERIC(5,2),
    note            TEXT
);

CREATE TABLE ecriture_compta (
    id             SERIAL PRIMARY KEY,
    journal        TEXT NOT NULL,            -- VE | AC | BQ
    date_ecriture  DATE NOT NULL,
    compte_num     TEXT NOT NULL,
    compte_lib     TEXT,
    piece_ref      TEXT,
    libelle        TEXT,
    debit          NUMERIC(12,2) NOT NULL DEFAULT 0,
    credit         NUMERIC(12,2) NOT NULL DEFAULT 0,
    client_id      INTEGER REFERENCES client(id),        -- déduit du libellé (VE)
    fournisseur_id INTEGER REFERENCES fournisseur(id),   -- déduit du libellé (AC)
    est_avoir      BOOLEAN NOT NULL DEFAULT FALSE,
    anomalie       TEXT                                  -- ex. 'debit_et_credit'
);

CREATE TABLE facture_fournisseur (
    id                 SERIAL PRIMARY KEY,
    fournisseur_id     INTEGER REFERENCES fournisseur(id),
    numero             TEXT NOT NULL,
    date_facture       DATE,
    total_ht           NUMERIC(12,2),
    tva                NUMERIC(12,2),
    ttc                NUMERIC(12,2),
    statut_extraction  TEXT NOT NULL,       -- ok | a_verifier
    methode_extraction TEXT NOT NULL,       -- llm:<fournisseur>/<modèle> | transcription_manuelle
    mention            TEXT,                -- mention manuscrite ou tampon (« PAYÉ », « voir avoir »…)
    controle           TEXT,                -- détail du contrôle arithmétique
    fichier_source     TEXT NOT NULL,
    ecriture_compta_id INTEGER REFERENCES ecriture_compta(id)
);

CREATE TABLE facture_fournisseur_ligne (
    id          SERIAL PRIMARY KEY,
    facture_id  INTEGER NOT NULL REFERENCES facture_fournisseur(id) ON DELETE CASCADE,
    ref_brute   TEXT,
    designation TEXT,
    quantite    NUMERIC(8,2),
    pu_ht       NUMERIC(10,2),
    alias       TEXT,
    ref_produit TEXT REFERENCES produit(ref),
    prix_achat_ref NUMERIC(10,2)          -- prix d'achat « tarifs perso » de Bruno pour comparaison
);

CREATE TABLE rapprochement_devis_facture (
    devis_id  TEXT NOT NULL REFERENCES devis(id),
    piece_ref TEXT NOT NULL,                 -- facture de vente F2026-xxx (journal VE)
    score     NUMERIC(4,3) NOT NULL,
    methode   TEXT NOT NULL,
    PRIMARY KEY (devis_id, piece_ref)
);

CREATE TABLE rapprochement_encaissement (
    piece_ref_facture TEXT NOT NULL,         -- VE
    ecriture_bq_id    INTEGER NOT NULL REFERENCES ecriture_compta(id),
    score             NUMERIC(4,3) NOT NULL,
    methode           TEXT NOT NULL,
    PRIMARY KEY (piece_ref_facture, ecriture_bq_id)
);

-- ---------- Écrites par l'application ----------

CREATE TABLE predevis (                     -- lot C
    id              SERIAL PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes_brutes    TEXT NOT NULL,
    extraction_json JSONB,
    calcul_json     JSONB,
    statut          TEXT NOT NULL DEFAULT 'a_valider',  -- a_valider | valide | rejete
    valide_par      TEXT,
    valide_le       TIMESTAMPTZ,
    devis_id        TEXT REFERENCES devis(id)
);

CREATE TABLE alerte (                       -- lot A
    id          SERIAL PRIMARY KEY,
    type        TEXT NOT NULL,
    gravite     TEXT NOT NULL CHECK (gravite IN ('info','attention','critique')),
    objet_type  TEXT NOT NULL,
    objet_id    TEXT NOT NULL,
    message     TEXT NOT NULL,
    source      TEXT NOT NULL,              -- règle ou requête qui a produit l'alerte
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ON devis (statut);
CREATE INDEX ON devis (client_id);
CREATE INDEX ON ecriture_compta (journal, piece_ref);
CREATE INDEX ON alerte (type);
