"""Les données de Bruno dans le graphe : Client, Chantier, Devis, Facture (lot B, tâche B8).

    python -m graph.load_sql_graph

LIT la base PostgreSQL chargée par `python -m etl.run_all` (tables client, devis, devis_ligne, pose,
facture_fournisseur, facture_fournisseur_ligne, fournisseur, ecriture_compta) ; n'y écrit jamais.
Relie ces faits à la connaissance déjà chargée par `graph.load_graph` : un devis contient des ouvrages désignés
avec les mots de Bruno (`OuvrageReleve`), eux-mêmes rattachés (ou non) à un produit du catalogue et à sa règle de TVA.

Idempotent : MERGE sur les clés, relations recréées, et les nœuds qui ont disparu de la base sont retirés.
"""
from __future__ import annotations

import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from etl.common import norm
from graph import db, rules

COMMERCIAL = "Bruno Lemetayer"

SQL = {
    "clients": "SELECT id, nom_brut AS nom, nom_normalise, type_client FROM client ORDER BY id",
    "fournisseurs": """
        SELECT f.nom_normalise AS cle, f.nom, f.dans_referentiel,
               (SELECT count(*) FROM ecriture_compta e
                 WHERE e.fournisseur_id = f.id AND e.journal = 'AC' AND NOT e.est_avoir) AS nb_ecritures_achat
        FROM fournisseur f ORDER BY f.id""",
    "devis": """
        SELECT id, date_devis, client_id, ville, montant_ht::float AS montant_ht, taux_tva::float AS taux_tva,
               rge_declare, attestation_tva, statut, source, doublon_de
        FROM devis ORDER BY id""",
    "lignes_devis": """
        SELECT devis_id, alias, sum(quantite)::int AS quantite, max(prix_unitaire_ht)::float AS prix_unitaire_ht
        FROM devis_ligne WHERE alias IS NOT NULL GROUP BY devis_id, alias ORDER BY devis_id, alias""",
    "poses": "SELECT DISTINCT client_id, adresse FROM pose WHERE client_id IS NOT NULL AND adresse IS NOT NULL ORDER BY 1, 2",
    "factures": """
        SELECT ff.id, f.nom_normalise AS fournisseur_cle, ff.numero, ff.date_facture, ff.total_ht::float AS total_ht,
               ff.statut_extraction, ff.fichier_source
        FROM facture_fournisseur ff JOIN fournisseur f ON f.id = ff.fournisseur_id ORDER BY ff.id""",
    "lignes_factures": """
        SELECT facture_id, alias, sum(quantite)::float AS quantite, max(pu_ht)::float AS pu_ht
        FROM facture_fournisseur_ligne WHERE alias IS NOT NULL GROUP BY facture_id, alias ORDER BY facture_id, alias""",
}


def id_chantier(client_id: int, lieu: str) -> str:
    """Un chantier = un client à un endroit : '8:beaucouze'."""
    return f"{client_id}:{norm(lieu).replace(' ', '-')}"


def lire_sql(url: str | None = None) -> dict:
    """Lit les tables du lot A (lecture seule) et prépare les nœuds et les relations."""
    load_dotenv(db.ROOT / ".env")
    with psycopg.connect(url or os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        conn.read_only = True
        brut = {nom: conn.execute(sql).fetchall() for nom, sql in SQL.items()}

    chantiers: dict[str, dict] = {}
    for d in brut["devis"]:
        d["chantier_id"] = None
        if d["client_id"] is not None and d["ville"]:
            d["chantier_id"] = id_chantier(d["client_id"], d["ville"])
            chantiers[d["chantier_id"]] = {"id": d["chantier_id"], "client_id": d["client_id"], "lieu": d["ville"]}
    for p in brut["poses"]:
        cle = id_chantier(p["client_id"], p["adresse"])
        chantiers.setdefault(cle, {"id": cle, "client_id": p["client_id"], "lieu": p["adresse"]})

    par_facture = {f["id"]: f for f in brut["factures"]}
    for f in brut["factures"]:
        f["cle"] = f"{f['fournisseur_cle']}:{f['numero']}"
    lignes_factures = [{**l, "facture": par_facture[l["facture_id"]]["cle"]} for l in brut["lignes_factures"]]

    return {"clients": brut["clients"], "fournisseurs": brut["fournisseurs"], "devis": brut["devis"],
            "lignes_devis": brut["lignes_devis"], "chantiers": list(chantiers.values()),
            "factures": brut["factures"], "lignes_factures": lignes_factures}


CONTRAINTES = {"Client": "id", "Chantier": "id", "Devis": "id", "Facture": "id", "Commercial": "nom"}

ETAPES = [
    ("fournisseurs", """
        UNWIND $lignes AS f
        MERGE (n:Fournisseur {cle: f.cle})
        ON CREATE SET n.nom = f.nom, n.dans_referentiel = f.dans_referentiel
        SET n.nb_ecritures_achat = f.nb_ecritures_achat"""),
    ("clients", """
        UNWIND $lignes AS c
        MERGE (n:Client {id: c.id})
        SET n.nom = c.nom, n.nom_normalise = c.nom_normalise, n.type_client = c.type_client"""),
    ("chantiers", """
        UNWIND $lignes AS ch
        MERGE (n:Chantier {id: ch.id}) SET n.lieu = ch.lieu
        WITH n, ch MATCH (c:Client {id: ch.client_id})
        MERGE (c)-[:A_CHANTIER]->(n)"""),
    ("devis", """
        UNWIND $lignes AS d
        MERGE (n:Devis {id: d.id})
        SET n.date_devis = d.date_devis, n.montant_ht = d.montant_ht, n.taux_tva = d.taux_tva,
            n.rge_declare = d.rge_declare, n.attestation_tva = d.attestation_tva, n.statut = d.statut,
            n.source = d.source, n.doublon_de = d.doublon_de
        WITH n, d
        OPTIONAL MATCH (n)-[ancien:POUR_CLIENT|CONCERNE_CHANTIER|CONTIENT|SUIVI_PAR]->() DELETE ancien
        WITH DISTINCT n, d
        MERGE (b:Commercial {nom: $commercial}) MERGE (n)-[:SUIVI_PAR]->(b)
        WITH n, d
        OPTIONAL MATCH (c:Client {id: d.client_id})
        FOREACH (_ IN CASE WHEN c IS NULL THEN [] ELSE [1] END | MERGE (n)-[:POUR_CLIENT]->(c))
        WITH n, d
        OPTIONAL MATCH (ch:Chantier {id: d.chantier_id})
        FOREACH (_ IN CASE WHEN ch IS NULL THEN [] ELSE [1] END | MERGE (n)-[:CONCERNE_CHANTIER]->(ch))"""),
    ("lignes_devis", """
        UNWIND $lignes AS l
        MATCH (d:Devis {id: l.devis_id}) MATCH (o:OuvrageReleve {alias: l.alias})
        MERGE (d)-[r:CONTIENT]->(o) SET r.quantite = l.quantite, r.prix_unitaire_ht = l.prix_unitaire_ht"""),
    ("factures", """
        UNWIND $lignes AS f
        MERGE (n:Facture {id: f.cle})
        SET n.numero = f.numero, n.date_facture = f.date_facture, n.total_ht = f.total_ht,
            n.statut_extraction = f.statut_extraction, n.fichier_source = f.fichier_source
        WITH n, f
        OPTIONAL MATCH (n)-[ancien:EMISE_PAR|FACTURE]->() DELETE ancien
        WITH DISTINCT n, f
        MATCH (fo:Fournisseur {cle: f.fournisseur_cle})
        MERGE (n)-[:EMISE_PAR]->(fo)"""),
    ("lignes_factures", """
        UNWIND $lignes AS l
        MATCH (f:Facture {id: l.facture}) MATCH (o:OuvrageReleve {alias: l.alias})
        MERGE (f)-[r:FACTURE]->(o) SET r.quantite = l.quantite, r.pu_ht = l.pu_ht"""),
]

# ce qui n'existe plus dans la base est retiré du graphe (la base SQL fait foi pour les faits)
MENAGE = [
    ("Devis", "devis", "id"), ("Facture", "factures", "cle"), ("Chantier", "chantiers", "id"), ("Client", "clients", "id"),
]


def charger(donnees: dict | None = None) -> dict[str, int]:
    """Écrit les données de Bruno dans le graphe, puis rejoue les règles. Renvoie le nombre de nœuds par label."""
    donnees = donnees if donnees is not None else lire_sql()
    with db.driver().session() as session:
        for label, cle in CONTRAINTES.items():
            session.run(f"CREATE CONSTRAINT {label.lower()}_{cle} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{cle} IS UNIQUE").consume()
        with session.begin_transaction() as tx:
            for nom, cypher in ETAPES:
                tx.run(cypher, lignes=donnees[nom], commercial=COMMERCIAL).consume()
            for label, nom, cle in MENAGE:
                tx.run(f"MATCH (n:{label}) WHERE NOT n.id IN $ids DETACH DELETE n", ids=[x[cle] for x in donnees[nom]]).consume()
            tx.commit()
    rules.appliquer()
    return {l["label"]: l["nb"] for l in db.lire("MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS nb ORDER BY label")}


def main() -> None:
    for label, nb in charger().items():
        print(f"{label:22s} {nb}")


if __name__ == "__main__":
    main()
