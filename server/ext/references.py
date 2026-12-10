"""REFERENCES DE PIECE + CLIENTS (atelier/impression/references.py). Aucune route ici ne parle a une imprimante.

    GET  /api/references/clients                 petite liste des clients : nom, entreprise, nombre de pieces
    GET  /api/references/{ref}                   fiche d'une reference (produit, personnalisation, client, entreprise)
    POST /api/references/client                  {job, client, entreprise} ou {reference, ...} : corrige le client
"""
from __future__ import annotations

import re

from fastapi import Depends, HTTPException

from server.ext.impression import locale


def monter(app, ctx):
    from atelier.impression import references as REF
    garde = [Depends(locale)]

    def reg():
        return REF.registre(ctx.DATA)

    @app.get("/api/references/clients", dependencies=garde)
    def clients():
        return {"clients": reg().clients()}

    @app.post("/api/references/client", dependencies=garde)
    def client(d: dict):
        cl, en = d.get("client"), d.get("entreprise")
        try:
            if d.get("job"):
                job = str(d["job"])
                if not re.fullmatch(r"[A-Za-z0-9_-]+", job) or not (ctx.JOBS_DIR / job).is_dir():
                    raise HTTPException(404, "travail introuvable")
                return REF.changer_client_job(reg(), ctx.JOBS_DIR / job, cl, en)
            return reg().modifier(str(d.get("reference") or ""), client=cl, entreprise=en)
        except KeyError as e:
            raise HTTPException(404, str(e).strip("'"))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/references/{ref}", dependencies=garde)
    def fiche(ref: str):
        i = reg().info(ref)
        if not i:
            raise HTTPException(404, "référence inconnue")
        return i
