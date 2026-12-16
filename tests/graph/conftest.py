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
