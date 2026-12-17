"""Routes du pré-devis (lot C) : notes de chantier -> fiche chiffrée -> validation par Bruno.

Les routes sont ajoutées tâche par tâche (extraction, calcul, validation).
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/predevis", tags=["pré-devis"])
