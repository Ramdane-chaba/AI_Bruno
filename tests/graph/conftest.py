"""Outils communs aux tests du graphe.

Les tests qui demandent la fixture `graphe` ont besoin de Neo4j (`docker compose up -d`) ; ils sont ignorés s'il ne
répond pas. La fixture charge le référentiel et applique les règles une fois par session : le chargement est idempotent, il ne casse
donc pas un graphe déjà chargé.
"""
import pytest

from graph import db


@pytest.fixture(scope="session")
def graphe():
    if not db.disponible():
        pytest.skip("Neo4j ne répond pas (docker compose up -d)")
    from graph import load_graph, rules
    comptes = load_graph.charger()
    rules.appliquer()
    return comptes


@pytest.fixture(scope="session")
def graphe_bruno(graphe):
    """Le graphe enrichi des données de Bruno, lues dans PostgreSQL (`python -m etl.run_all`). Ignoré sans base chargée."""
    from graph import load_sql_graph
    try:
        donnees = load_sql_graph.lire_sql()
    except Exception as e:   # base arrêtée, non chargée ou DATABASE_URL absent
        pytest.skip(f"PostgreSQL non chargé : {type(e).__name__}")
    if not donnees["devis"]:
        pytest.skip("PostgreSQL vide (python -m etl.run_all)")
    return load_sql_graph.charger(donnees)
