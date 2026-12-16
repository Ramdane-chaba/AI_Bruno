"""Gestion du référentiel : modifier un produit ou un accord dans le graphe (lot B, tâche B7, bonus).

Principes :
- seuls des champs connus sont modifiables, avec des valeurs contrôlées (un prix est positif, une remise est entre
  0 et 100 %, un volet se caractérise par `delta_r` et pas par `uw`) ;
- chaque modification est journalisée dans un nœud `Modification` (qui, quand, quoi, avant, après) ;
- après chaque écriture, les règles de `rules.cypher` sont rejouées : l'éligibilité TVA suit la nouvelle valeur ;
- le fichier Excel du pack n'est jamais modifié. `python -m graph.load_graph` recharge l'Excel puis REJOUE le journal :
  le graphe vaut donc « référentiel d'origine + modifications de Bruno », et rien n'est perdu au rechargement.

Aucun prix n'est calculé ici : si le prix de vente ne correspond plus au prix d'achat multiplié par le coefficient,
la réponse le signale (`avertissements`), elle ne le corrige pas à la place de Bruno.
"""
from __future__ import annotations

from datetime import date

from graph import db, rules, tools
from graph.load_graph import grandeur_thermique

TEXTES_PRODUIT = ("designation", "dimensions_std", "source_catalogue")
NOMBRES_PRODUIT = ("prix_achat_ht", "coef_marge", "prix_vente_ht", "temps_pose_h", "taux_horaire_ht")
GRANDEURS = ("uw", "ud", "delta_r")
CHAMPS_PRODUIT = TEXTES_PRODUIT + NOMBRES_PRODUIT + GRANDEURS
CHAMPS_ACCORD = ("actif_declare", "remise_pct", "date_fin")
TOLERANCE_PRIX = 0.01


class ModificationRefusee(ValueError):
    """La modification demandée n'est pas valide (champ inconnu, valeur hors bornes, grandeur qui n'a pas de sens)."""


class ObjetInconnu(LookupError):
    """Le produit ou le fournisseur n'existe pas dans le référentiel."""


# ---------------------------------------------------------------- contrôles (fonctions pures)

def controler_produit(changements: dict, famille: str) -> dict:
    """Vérifie les champs demandés pour un produit de la famille donnée. Renvoie les valeurs prêtes à écrire."""
    if not changements:
        raise ModificationRefusee("aucun champ à modifier")
    propres: dict = {}
    for champ, valeur in changements.items():
        if champ not in CHAMPS_PRODUIT:
            raise ModificationRefusee(f"champ non modifiable : {champ}")
        if champ in TEXTES_PRODUIT:
            if not isinstance(valeur, str) or not valeur.strip() or len(valeur) > 200:
                raise ModificationRefusee(f"{champ} : texte de 1 à 200 caractères attendu")
            propres[champ] = valeur.strip()
            continue
        if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or valeur <= 0:
            raise ModificationRefusee(f"{champ} : nombre strictement positif attendu")
        if champ in GRANDEURS:
            attendue = grandeur_thermique(famille)
            if attendue is None:
                raise ModificationRefusee(f"un produit de la famille « {famille} » n'a pas de grandeur thermique")
            if champ != attendue:
                raise ModificationRefusee(f"un produit de la famille « {famille} » se caractérise par {attendue}, pas par {champ}")
            if valeur > 10:
                raise ModificationRefusee(f"{champ} : valeur invraisemblable ({valeur})")
        if champ == "coef_marge" and valeur < 1:
            raise ModificationRefusee("coef_marge : un coefficient inférieur à 1 vendrait à perte")
        propres[champ] = float(valeur)
    return propres


def controler_accord(changements: dict) -> dict:
    if not changements:
        raise ModificationRefusee("aucun champ à modifier")
    propres: dict = {}
    for champ, valeur in changements.items():
        if champ not in CHAMPS_ACCORD:
            raise ModificationRefusee(f"champ non modifiable : {champ}")
        if champ == "actif_declare":
            if not isinstance(valeur, bool):
                raise ModificationRefusee("actif_declare : vrai ou faux attendu")
            propres[champ] = valeur
        elif champ == "remise_pct":
            if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not 0 <= valeur <= 100:
                raise ModificationRefusee("remise_pct : pourcentage entre 0 et 100 attendu")
            propres[champ] = float(valeur)
        else:
            if isinstance(valeur, str):
                try:
                    valeur = date.fromisoformat(valeur)
                except ValueError as e:
                    raise ModificationRefusee("date_fin : date au format AAAA-MM-JJ attendue") from e
            if not isinstance(valeur, date):
                raise ModificationRefusee("date_fin : date attendue")
            propres[champ] = valeur
    return propres


def avertissements_prix(fiche: dict) -> list[str]:
    """Signale un prix de vente qui ne correspond plus à prix d'achat × coefficient. Ne corrige rien."""
    achat, coef, vente = fiche.get("prix_achat_ht"), fiche.get("coef_marge"), fiche.get("prix_vente_ht")
    if None in (achat, coef, vente):
        return []
    attendu = round(achat * coef, 2)
    if abs(attendu - vente) > TOLERANCE_PRIX:
        return [f"prix de vente {vente:.2f} € HT différent de prix d'achat × coefficient ({attendu:.2f} € HT) : à vérifier par Bruno"]
    return []


# ---------------------------------------------------------------- écriture

def _journaliser(tx, objet_type: str, objet_id: str, avant: dict, apres: dict, auteur: str) -> list[dict]:
    lignes = [{"champ": c, "avant": _texte(avant.get(c)), "apres": _texte(v)} for c, v in apres.items() if avant.get(c) != v]
    if lignes:
        tx.run("""UNWIND $lignes AS l
                  CREATE (:Modification {id: randomUUID(), quand: datetime(), objet_type: $objet_type, objet_id: $objet_id,
                                         champ: l.champ, avant: l.avant, apres: l.apres, auteur: $auteur})""",
               lignes=lignes, objet_type=objet_type, objet_id=objet_id, auteur=auteur).consume()
    return lignes


def _texte(valeur) -> str | None:
    """Valeur écrite dans le journal : toujours du texte, pour relire et rejouer sans ambiguïté."""
    if valeur is None:
        return None
    if hasattr(valeur, "to_native"):
        valeur = valeur.to_native()
    return valeur.isoformat() if isinstance(valeur, date) else str(valeur)


def _relire(champ: str, texte: str):
    """Inverse de `_texte`, d'après le type du champ."""
    if champ in NOMBRES_PRODUIT + GRANDEURS + ("remise_pct",):
        return float(texte)
    if champ == "actif_declare":
        return texte == "True"
    if champ == "date_fin":
        return date.fromisoformat(texte)
    return texte


def modifier_produit(ref: str, changements: dict, auteur: str = "Bruno") -> dict:
    """Modifie un produit du catalogue, journalise, rejoue les règles. Renvoie la fiche, sa TVA et ce qui a changé."""
    fiche = tools.produit(ref)
    if fiche is None:
        raise ObjetInconnu(f"produit inconnu : {ref}")
    propres = controler_produit(changements, fiche["famille"])
    tva_avant = tools.eligibilite_tva(fiche["ref"], True)
    with db.driver().session() as session:
        with session.begin_transaction() as tx:
            modifications = _journaliser(tx, "produit", fiche["ref"], fiche, propres, auteur)
            tx.run("MATCH (p:Produit {ref: $ref}) SET p += $proprietes", ref=fiche["ref"], proprietes=propres).consume()
            tx.commit()
    rules.appliquer()
    nouvelle = tools.produit(fiche["ref"])
    tva_apres = tools.eligibilite_tva(fiche["ref"], True)
    return {"produit": nouvelle, "modifications": modifications,
            "tva_logement_plus_2_ans": {"avant": {"regle": tva_avant["regle"], "taux": tva_avant["taux"]},
                                        "apres": {"regle": tva_apres["regle"], "taux": tva_apres["taux"], "raison": tva_apres["raison"]},
                                        "change": tva_avant["regle"] != tva_apres["regle"]},
            "avertissements": avertissements_prix(nouvelle)}


def modifier_accord(fournisseur: str, changements: dict, auteur: str = "Bruno", a_la_date: date | None = None) -> dict:
    """Modifie l'accord-cadre d'un fournisseur (actif, remise, date de fin). Le fournisseur doit déjà avoir un accord."""
    cle = tools.cle_fournisseur(fournisseur)
    avant = db.lire("""MATCH (:Fournisseur {cle: $cle})-[:A_ACCORD]->(a:AccordCadre)
                       RETURN a.id AS id, a.actif_declare AS actif_declare, a.remise_pct AS remise_pct, a.date_fin AS date_fin""", cle=cle)
    if not avant:
        raise ObjetInconnu(f"aucun accord-cadre pour le fournisseur : {fournisseur}")
    propres = controler_accord(changements)
    actuel = {c: (v.to_native() if hasattr(v, "to_native") else v) for c, v in avant[0].items()}
    with db.driver().session() as session:
        with session.begin_transaction() as tx:
            modifications = _journaliser(tx, "accord", actuel["id"], actuel, propres, auteur)
            tx.run("MATCH (a:AccordCadre {id: $id}) SET a += $proprietes", id=actuel["id"], proprietes=propres).consume()
            tx.commit()
    rules.appliquer()
    return {"accord": tools.accord(fournisseur, a_la_date or date.today()), "modifications": modifications}


# ---------------------------------------------------------------- journal

def modifications(limite: int = 50) -> list[dict]:
    """Les dernières modifications, la plus récente d'abord."""
    lignes = db.lire("""MATCH (m:Modification)
                        RETURN m.id AS id, m.quand AS quand, m.objet_type AS objet_type, m.objet_id AS objet_id, m.champ AS champ,
                               m.avant AS avant, m.apres AS apres, m.auteur AS auteur
                        ORDER BY m.quand DESC LIMIT $limite""", limite=max(1, min(int(limite), 500)))
    return [{**l, "quand": l["quand"].to_native().isoformat()} for l in lignes]


def rejouer() -> int:
    """Réapplique le journal, dans l'ordre, sur un graphe fraîchement rechargé depuis l'Excel. Renvoie le nombre rejoué."""
    journal = db.lire("""MATCH (m:Modification)
                         RETURN m.objet_type AS objet_type, m.objet_id AS objet_id, m.champ AS champ, m.apres AS apres
                         ORDER BY m.quand""")
    cibles = {"produit": ("Produit", "ref", CHAMPS_PRODUIT), "accord": ("AccordCadre", "id", CHAMPS_ACCORD)}
    rejouees = 0
    with db.driver().session() as session:
        with session.begin_transaction() as tx:
            for m in journal:
                label, cle, champs = cibles.get(m["objet_type"], (None, None, ()))
                if label is None or m["champ"] not in champs or m["apres"] is None:
                    continue
                tx.run(f"MATCH (n:{label} {{{cle}: $id}}) SET n += $proprietes", id=m["objet_id"],
                       proprietes={m["champ"]: _relire(m["champ"], m["apres"])}).consume()
                rejouees += 1
            tx.commit()
    if rejouees:
        rules.appliquer()
    return rejouees
