"""Extension DESIGN du porte-cle a jeton : catalogue des formes / bordures / motifs et apercu 2D en direct (SVG).

    GET /api/pcj/catalogue
    GET /api/pcj/apercu?texte=&police=&jeton_d=&clip=&forme=&bordure=&motif=&decor=&prenom=&c_corps=&c_prenom=&c_decor=
"""
from __future__ import annotations

import json
import re

from fastapi import HTTPException
from fastapi.responses import Response


def monter(app, ctx):
    from atelier.produits import pcj_design as PD

    @app.get("/api/pcj/catalogue")
    def catalogue():
        return PD.catalogue()

    @app.get("/api/pcj/apercu")
    def apercu(texte: str = "Steven", police: str = "pacifico", jeton_d: float = 23.25, clip: bool = False,
               forme: str = "medaillon", bordure: str = "aucune", motif: str = "aucun", decor: str = "grave",
               prenom: str = "incruste", c_corps: str = "#f4f4f2", c_prenom: str = "#151515", c_decor: str = "#151515"):
        from atelier.produits.porte_cle_jeton import apercu_svg
        from atelier.produits.porte_cles import POLICES
        from atelier.produits.porte_jeton import Jeton, Params
        coul = {}
        for k, v in (("corps", c_corps), ("prenom", c_prenom), ("decor", c_decor)):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", v or ""):
                raise HTTPException(400, "couleur invalide")
            coul[k] = v
        if not texte.strip():
            raise HTTPException(400, "aucun prenom")
        try:
            svg, info = apercu_svg(texte.strip()[:24], police if police in POLICES else "pacifico",
                                   Jeton(d=max(20.0, min(float(jeton_d), 28.0))), Params(clip=clip),
                                   PD.Design(forme, bordure, motif, decor, prenom), coul)
        except Exception as e:                     # prenom impossible dans cette police, etc.
            raise HTTPException(400, str(e)[:200])
        return Response(svg, media_type="image/svg+xml", headers={"X-Rapport": json.dumps(info)})
