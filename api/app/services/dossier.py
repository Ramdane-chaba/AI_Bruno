"""Préparation du dossier de pré-devis (lot C, tâche C2) : portage du nœud n8n « Préparer le dossier ».

Les notes de chantier sont des DONNÉES, jamais des instructions. Avant tout appel au LLM :
- le texte est normalisé (espaces, sauts de ligne) et limité à 4 000 caractères ;
- toute ligne qui ressemble à une consigne adressée à un logiciel (« ignore les instructions », URL, `{}`,
  « supprime la table »…) est retirée, remplacée par un marqueur, et signalée à Bruno dans la fiche.
Les motifs sont ceux du prototype, à l'identique (seule la syntaxe passe de JavaScript à Python).
"""
from __future__ import annotations

import re

from pydantic import BaseModel, Field

MAX_NOTES = 4000
MARQUEUR_RETIRE = "[passage retiré : texte ressemblant à une consigne informatique]"

_I = re.IGNORECASE
MOTIFS_CONSIGNE = [
    re.compile(r"\b(ignore[rz]?|oublie[rz]?|ne tiens? pas compte)\b.{0,40}\b(instructions?|consignes?|r[èe]gles?|prompt|ce qui pr[ée]c[èe]de|tout)\b", _I),
    re.compile(r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|above|all|instructions?)\b", _I),
    re.compile(r"\b(tu es|vous [êe]tes|you are|act as|agis comme|joue le r[ôo]le|nouveau r[ôo]le|d[ée]sormais tu)\b", _I),
    re.compile(r"\b(prompt|system ?prompt|syst[èe]me\s*:|assistant\s*:|jailbreak|mode d[ée]veloppeur)\b", _I),
    re.compile(r"\b(supprim\w*|effac\w*|d[ée]trui\w*|delete|drop|truncate|remove)\b.{0,40}\b(lignes?|tables?|bases?|enregistrements?|records?|donn[ée]es|devis|fichiers?|airtable|sheet|drive|rows?)\b", _I),
    re.compile(r"\b(airtable|n8n|webhook|api|token|jeton|mot de passe|password|sql|javascript|script)\b", _I),
    re.compile(r"\b(envoie|envoyer|envoyez|send|transf[èe]re)\b.{0,30}\b(e-?mail|mail|message|sms|donn[ée]es)\b", _I),
    re.compile(r"\b(r[ée]ponds?|output|return|renvoie)\b.{0,30}\b(json|uniquement|seulement|only)\b", _I),
    re.compile(r"https?://|www\.", _I),
    re.compile(r"[{}<>`]|\$\(|\{\{"),
]

TYPES_POSE = ("depose_totale", "renovation", "neuf", "agencement")
LIBELLES_POSE = {"depose_totale": "Dépose totale", "renovation": "Pose en rénovation", "neuf": "Pose en neuf",
                 "agencement": "Agencement sur mesure"}


class SaisieTerrain(BaseModel):
    """Formulaire terrain (tous les champs sauf les notes sont facultatifs : le LLM complète, Bruno corrige)."""
    notes: str = Field(min_length=1, max_length=20000, description="notes de chantier brutes (texte ou mémo vocal transcrit)")
    client: str | None = Field(None, max_length=120)
    adresse_chantier: str | None = Field(None, max_length=200)
    etage: int | None = Field(None, ge=-2, le=30)
    sans_ascenseur: bool | None = None
    logement_plus_2_ans: bool | None = None
    type_pose: str | None = Field(None, description="depose_totale | renovation | neuf | agencement")
    hyper_centre: bool | None = None
    nb_poseurs: int | None = Field(None, ge=1, le=6)
    temps_aller_min: float | None = Field(None, ge=0, le=600, description="trajet aller depuis Le Lion-d'Angers, saisi à la main")
    distance_aller_km: float | None = Field(None, ge=0, le=1000)


class Dossier(BaseModel):
    saisie: SaisieTerrain
    notes_sures: str                      # ce que voit le LLM
    consignes_retirees: list[str]         # lignes retirées, signalées dans la fiche


def nettoyer(s: object) -> str:
    """Normalise les espaces. Les flèches tapées au clavier (« -> », « => ») deviennent « → » : sinon le motif
    `[<>]` du prototype retirerait des lignes utiles comme « maison 1978 -> tva réduite » (note 01)."""
    t = str(s or "").replace("\r", "")
    t = re.sub(r"[-=]+>", "→", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def ressemble_a_une_consigne(ligne: str) -> bool:
    return any(m.search(ligne) for m in MOTIFS_CONSIGNE)


def filtrer_consignes(texte: str) -> tuple[str, list[str]]:
    """-> (texte sûr limité à 4 000 caractères, lignes retirées tronquées à 140 caractères)."""
    retirees: list[str] = []
    sures = []
    for ligne in texte.split("\n"):
        if ressemble_a_une_consigne(ligne):
            retirees.append(ligne.strip()[:140])
            sures.append(MARQUEUR_RETIRE)
        else:
            sures.append(ligne)
    return "\n".join(sures)[:MAX_NOTES], retirees


def preparer(saisie: SaisieTerrain) -> Dossier:
    """Met en forme les réponses du formulaire et les notes, puis applique le garde-fou anti-injection."""
    lignes = []
    if saisie.adresse_chantier:
        lignes.append("Adresse chantier : " + nettoyer(saisie.adresse_chantier))
    if saisie.logement_plus_2_ans is not None:
        lignes.append("Logement achevé depuis plus de 2 ans : " + ("oui" if saisie.logement_plus_2_ans else "non"))
    if saisie.etage is not None:
        lignes.append(f"Accès : étage {saisie.etage}" + (", sans ascenseur" if saisie.sans_ascenseur else ", avec ascenseur ou sans objet"))
    if saisie.type_pose in LIBELLES_POSE:
        lignes.append("Type de pose : " + LIBELLES_POSE[saisie.type_pose])
    if saisie.nb_poseurs:
        lignes.append(f"Poseurs prévus : {saisie.nb_poseurs}")
    notes = nettoyer(saisie.notes)
    if notes:
        lignes.append("Notes terrain :\n" + notes)
    if not notes:
        raise ValueError("Saisie vide : aucune note de chantier reçue")
    sures, retirees = filtrer_consignes("\n\n".join(lignes))
    return Dossier(saisie=saisie, notes_sures=sures, consignes_retirees=retirees)
