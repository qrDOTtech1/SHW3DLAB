"""Extension CARTES NFC : ce que la fenetre du generateur (onglet Creation 3D) a besoin de savoir.

Le maillage passe par la route commune /api/c3d/generer (nom = "carte_nfc", params.objet = carte | porte_cle | support).
Ici :
    GET  /api/cartes_nfc/catalogue   objets, formats, formes, pastilles du commerce, polices permises, motifs, valeurs
                                     par defaut de chaque objet
    POST /api/cartes_nfc/infos       {params} -> dimensions, pastille (logement, hauteur de PAUSE, couche), etapes,
                                     remarques, quincaillerie, indices d'impression
    POST /api/cartes_nfc/photos      {params, couleurs?} -> 3 photos produit (JPEG en data URL) dignes de la boutique :
                                     trois-quarts, en main, de dessus ; couleurs = celles du modele (ou noir / orange)
Aucune de ces routes ne parle a une imprimante.
"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel


class CarteNfc(BaseModel):
    params: dict = {}


class PhotosNfc(BaseModel):
    params: dict = {}
    couleurs: list = []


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


    @app.post("/api/cartes_nfc/photos")
    def nfc_photos(d: PhotosNfc):
        import base64
        import io
        from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo, rendu_cartes as rc
        try:
            p = {**d.params, "apercu": False}
            ms = cn.generer(p)
            inf = ms[0].metadata["infos"]
        except ValueError as e:
            raise HTTPException(400, str(e))
        m = mo.tous().get(d.params.get("modele") or "")
        cols = list(d.couleurs[:2]) if len(d.couleurs) >= 2 else ([c[1] for c in m["couleurs"]] if m else ["#1d1d1f", "#ff6410"])
        coupe = inf["reglages"]["epaisseur"] if inf["reglages"].get("couleurs") == "hauteur" else None
        out = []
        for vue in ("trois_quarts", "face", "dessus"):
            im = rc.photo(ms, couleurs=tuple(cols), vue=vue, taille=(1600, 1200), coupe_z=coupe)
            b = io.BytesIO()
            im.save(b, "JPEG", quality=90)
            out.append({"vue": vue, "image": "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()})
        return {"photos": out, "couleurs": cols}
