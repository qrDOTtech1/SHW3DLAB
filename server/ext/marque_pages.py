"""Extension MARQUE-PAGES : ce que la fenetre du generateur (onglet Creation 3D) et l'onglet Impression ont besoin de savoir.

Le maillage lui-meme passe par la route commune /api/c3d/generer (nom = "marque_page"). Ici :
    GET  /api/marque_pages/catalogue   modeles, formats de livre, styles, valeurs par defaut de chaque modele par format
    POST /api/marque_pages/infos       {params} -> dimensions, flexion de la lame, remarques, INDICES D'IMPRESSION
                                       {params, controles: true} -> en plus les preuves d'imprimabilite (maillage complet)
Aucune de ces routes ne parle a une imprimante.
"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel


class MarquePage(BaseModel):
    params: dict = {}
    controles: bool = False


def monter(app, ctx):
    @app.get("/api/marque_pages/catalogue")
    def mp_catalogue():
        from atelier.noyau import marque_pages as mp
        cat = mp.catalogue()
        cat["defauts"] = {m: {f: mp.defauts(m, f) for f in mp.FORMATS} for m in mp.MODELES}
        return cat

    @app.post("/api/marque_pages/infos")
    def mp_infos(d: MarquePage):
        from atelier.noyau import marque_pages as mp
        try:
            with ctx.cao:
                out = mp.infos(d.params)
                if d.controles:
                    out["controles"] = mp.controles(mp.marque_page({**d.params, "apercu": False}))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return ctx.pur(out)
