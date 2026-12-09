"""Extension IMPRESSION : les imprimantes du poste, leur etat, et le lancement en deux temps.

    GET    /api/impression/modeles                          modeles connus (capacites, aide de connexion, incertitudes)
    GET    /api/impression/imprimantes                      imprimantes du poste (code d'acces masque)
    POST   /api/impression/imprimantes                      ajouter   {modele, nom, adresse, numero_serie, code_acces, ams...}
    PUT    /api/impression/imprimantes/{id}                 modifier  {champs a changer}
    DELETE /api/impression/imprimantes/{id}                 supprimer
    POST   /api/impression/imprimantes/{id}/connexion       {active: true | false} : SEUL moyen d'autoriser le reseau
    GET    /api/impression/imprimantes/{id}/etat            etat (aucun socket si la connexion n'est pas activee)
    GET    /api/impression/imprimantes/{id}/bobines         emplacements du changeur, bobine externe
    POST   /api/impression/preparer                         {imprimante, job, fichier, options} -> recapitulatif + jeton
    POST   /api/impression/lancer                           {jeton, plateau_vide: true} -> {envoi}
    GET    /api/impression/envois/{id}                      suivi du televersement et du lancement
    POST   /api/impression/imprimantes/{id}/annuler | pause | reprendre     {confirme: true}
    GET    /api/impression/journal?n=100&imprimante=id      journal (ni code ni jeton)

Securite (regles de l'atelier, prouvees par tests/test_impression.py) : aucune route ne parle a une imprimante dont la
connexion n'est pas activee ; aucune route ne lance une impression en un seul appel (« lancer » exige le jeton a usage
unique rendu par « preparer ») ; le code d'acces ne sort jamais en clair. Toute la logique est dans
atelier/impression/service.py.
"""
from __future__ import annotations

import os

from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

HOTES_LOCAUX = ("127.0.0.1", "localhost", "::1", "testserver")      # testserver : le client d'essai de FastAPI


def _hote(valeur: str) -> str:
    h = (valeur or "").strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")]
    return h.rsplit(":", 1)[0] if ":" in h else h


def locale(request: Request):
    """Ces routes pilotent du materiel et n'ont pas de mot de passe : elles ne repondent qu'a l'application elle-meme.
    Une page web ouverte dans le navigateur ne doit pas pouvoir les appeler : on refuse tout en-tete Host qui n'est pas
    la boucle locale (attaque par changement de DNS) et tout en-tete Origin venu d'ailleurs."""
    if _hote(request.headers.get("host", "")) not in HOTES_LOCAUX:
        raise HTTPException(403, "route locale seulement")
    origine = request.headers.get("origin")
    if origine and origine != "null" and (urlsplit(origine).hostname or "") not in HOTES_LOCAUX:
        raise HTTPException(403, "route locale seulement")


SERVICE = None            # le service monte (atelier.impression.service.Service) : acces pour les tests et les autres extensions


class Connexion(BaseModel):
    active: bool


class Preparation(BaseModel):
    imprimante: str
    job: str
    fichier: str
    options: dict = {}


class Lancement(BaseModel):
    jeton: str
    plateau_vide: bool = False


class Confirmation(BaseModel):
    confirme: bool = False


def monter(app, ctx):
    from atelier.impression.service import Refuse, Service

    svc = Service(ctx.lire, ctx.ecrire, ctx.verrou, ctx.DATA, ctx.JOBS_DIR,
                  inactivite_s=float(os.environ.get("SHW_IMPRESSION_REPOS_S") or 120))
    global SERVICE
    SERVICE = ctx.impression = svc            # les autres extensions (et les tests) passent par le meme service

    garde = [Depends(locale)]

    def appel(fn, *a, **kw):
        try:
            return ctx.pur(fn(*a, **kw))
        except Refuse as e:
            raise HTTPException(e.statut, e.message)

    @app.get("/api/impression/modeles", dependencies=garde)
    def imp_modeles():
        return appel(svc.modeles)

    @app.get("/api/impression/imprimantes", dependencies=garde)
    def imp_liste():
        return appel(svc.liste)

    @app.post("/api/impression/imprimantes", dependencies=garde)
    def imp_ajouter(champs: dict):
        return appel(svc.ajouter, champs)

    @app.put("/api/impression/imprimantes/{iid}", dependencies=garde)
    def imp_modifier(iid: str, champs: dict):
        return appel(svc.modifier, iid, champs)

    @app.delete("/api/impression/imprimantes/{iid}", dependencies=garde)
    def imp_supprimer(iid: str):
        return appel(svc.supprimer, iid)

    @app.post("/api/impression/imprimantes/{iid}/connexion", dependencies=garde)
    def imp_connexion(iid: str, c: Connexion):
        return appel(svc.connexion, iid, c.active)

    @app.get("/api/impression/imprimantes/{iid}/etat", dependencies=garde)
    def imp_etat(iid: str):
        return appel(svc.etat, iid)

    @app.get("/api/impression/imprimantes/{iid}/bobines", dependencies=garde)
    def imp_bobines(iid: str):
        return appel(svc.bobines, iid)

    @app.post("/api/impression/preparer", dependencies=garde)
    def imp_preparer(p: Preparation):
        return appel(svc.preparer, p.imprimante, p.job, p.fichier, p.options)

    @app.post("/api/impression/lancer", dependencies=garde)
    def imp_lancer(l: Lancement):
        return appel(svc.lancer, l.jeton, l.plateau_vide)

    @app.get("/api/impression/envois/{eid}", dependencies=garde)
    def imp_envoi(eid: str):
        return appel(svc.envoi, eid)

    @app.post("/api/impression/imprimantes/{iid}/annuler", dependencies=garde)
    def imp_annuler(iid: str, c: Confirmation):
        return appel(svc.commande, iid, "annuler", c.confirme)

    @app.post("/api/impression/imprimantes/{iid}/pause", dependencies=garde)
    def imp_pause(iid: str, c: Confirmation):
        return appel(svc.commande, iid, "pause", c.confirme)

    @app.post("/api/impression/imprimantes/{iid}/reprendre", dependencies=garde)
    def imp_reprendre(iid: str, c: Confirmation):
        return appel(svc.commande, iid, "reprendre", c.confirme)

    @app.get("/api/impression/fichiers", dependencies=garde)
    def imp_fichiers(n: int = 40):
        """Fichiers deja tranches (G-code K2 SE, .gcode.3mf Bambu) dans sortie/jobs, du plus recent au plus ancien."""
        out = []
        for f in ctx.JOBS_DIR.glob("*/*"):
            if f.is_file() and (f.name.endswith(".gcode") or f.name.endswith(".gcode.3mf")):
                st = f.stat()
                out.append({"job": f.parent.name, "fichier": f.name, "taille": st.st_size, "date": st.st_mtime,
                            "type": "gcode_3mf" if f.name.endswith(".3mf") else "gcode"})
        out.sort(key=lambda x: -x["date"])
        return out[:max(1, min(n, 200))]

    @app.get("/api/impression/journal", dependencies=garde)
    def imp_journal(n: int = 100, imprimante: str | None = None):
        return svc.journal.lire(n, imprimante)
