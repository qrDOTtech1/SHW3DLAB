"""Extension CARTES NFC : ce que la fenetre du generateur (onglet Creation 3D) a besoin de savoir.

Le maillage passe par la route commune /api/c3d/generer (nom = "carte_nfc", params.objet = carte | porte_cle | support).
Ici :
    GET  /api/cartes_nfc/catalogue   objets, formats, formes, pastilles du commerce, polices permises, motifs, valeurs
                                     par defaut de chaque objet
    POST /api/cartes_nfc/infos       {params} -> dimensions, pastille (logement, hauteur de PAUSE, couche), etapes,
                                     remarques, quincaillerie, indices d'impression
Aucune de ces routes ne parle a une imprimante.
"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel


class CarteNfc(BaseModel):
    params: dict = {}


def monter(app, ctx):
    @app.get("/api/cartes_nfc/catalogue")
    def nfc_catalogue():
        from atelier.produits import cartes_nfc as cn
        return ctx.pur(cn.catalogue())

    @app.post("/api/cartes_nfc/infos")
    def nfc_infos(d: CarteNfc):
        from atelier.produits import cartes_nfc as cn
        try:
            out = cn.infos(d.params)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return ctx.pur(out)
