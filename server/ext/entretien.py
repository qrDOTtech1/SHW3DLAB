"""ENTRETIEN DES MACHINES (onglet Impression) : compteurs, rappels « Fait / Plus tard », tutos facon presentateur auto.

    GET  /api/entretien/carnet                  le tableau d'entretien complet (tutos : etapes, materiel, sources)
    GET  /api/entretien/etat                    par imprimante : compteurs (h, impressions, metres) + taches et statut
    POST /api/entretien/{iid}/{tache}/fait      remet le compteur de la tache a zero (journalise)
    POST /api/entretien/{iid}/{tache}/plus_tard repousse le rappel de 3 jours (journalise)

Donnees et logique : atelier/impression/entretien.py. Aucune route d'ici ne contacte une imprimante : les compteurs sont
lus dans le journal d'impression et le suivi des impressions. Le service d'impression est monte APRES cette extension
(ordre alphabetique) : on le cherche donc a l'appel, dans ctx."""
from __future__ import annotations

from fastapi import Depends, HTTPException

from atelier.impression import entretien as E
from server.ext.impression import locale


def monter(app, ctx):
    garde = [Depends(locale)]
    cache = {}

    def carnet():
        svc = getattr(ctx, "impression", None)
        if svc is None:
            raise HTTPException(503, "service d'impression non chargé")
        if cache.get("svc") is not svc:
            cache.update(svc=svc, carnet=E.Carnet(ctx.DATA, svc.journal))
        return svc, cache["carnet"]

    def suivi_donnees():
        s = getattr(ctx, "suivi", None)
        try:
            return s._lire() if s is not None else {}
        except Exception:
            return {}

    def imprimante(svc, iid):
        imp = next((i for i in svc.liste() if i.get("id") == iid), None)
        if not imp:
            raise HTTPException(404, "imprimante inconnue")
        return imp

    @app.get("/api/entretien/carnet", dependencies=garde)
    def r_carnet():
        return {"taches": E.CARNET, "plus_tard_jours": E.PLUS_TARD_S // 86400,
                "avertissement": "Textes originaux « façon » présentateur auto britannique ; ce n’est pas lui. "
                                 "En cas de doute, la notice du fabricant a toujours raison."}

    @app.get("/api/entretien/etat", dependencies=garde)
    def r_etat():
        svc, c = carnet()
        d = suivi_donnees()
        return {"machines": [c.etat(i, d) for i in svc.liste()]}

    @app.post("/api/entretien/{iid}/{tache}/{action}", dependencies=garde)
    def r_action(iid: str, tache: str, action: str):
        svc, c = carnet()
        imp = imprimante(svc, iid)
        try:
            if action == "fait":
                c.fait(imp, tache)
            elif action == "plus_tard":
                c.plus_tard(imp, tache)
            else:
                raise HTTPException(400, "action inconnue (fait | plus_tard)")
        except ValueError as e:
            raise HTTPException(400, str(e))
        return c.etat(imp, suivi_donnees())
