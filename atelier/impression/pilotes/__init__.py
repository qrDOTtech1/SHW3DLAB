"""Pilotes d'imprimante. `creer(imp, ...)` choisit le pilote du modele ; il refuse une imprimante dont la connexion
n'est pas activee (aucun objet pilote n'existe pour une imprimante inactive)."""
from __future__ import annotations

from atelier.impression import imprimantes as reg


def classe(nom: str):
    if nom == "bambu":
        from atelier.impression.pilotes.bambu import PiloteBambu
        return PiloteBambu
    if nom == "creality_k2":
        from atelier.impression.pilotes.creality_k2 import PiloteCrealityK2
        return PiloteCrealityK2
    raise KeyError(f"pilote inconnu : {nom}")


def creer(imp: dict, code: str = "", sur_empreinte=None, data=None, **kw):
    m = reg.modele(imp.get("modele"))
    return classe(m["pilote"])(imp, code=code, sur_empreinte=sur_empreinte, data=data, **kw)
