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
    GET    /api/impression/fichiers?n=200                  galerie des fichiers tranches (atelier/impression/galerie.py)
    GET    /api/impression/vignette/{job}/{fichier}         miniature PNG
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
    try:   # OrcaSlicer pret sur ce poste (installe tout seul en fond s'il manque)
        from atelier.impression import orca_installe
        orca_installe.en_fond()
    except Exception:
        pass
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

    @app.get("/api/impression/imprimantes/{iid}/camera", dependencies=garde)
    def imp_camera(iid: str):
        """Image de la camera pour le panneau « En cours » : LECTURE seule, et seulement si la connexion est activee."""
        from fastapi.responses import Response
        from atelier.impression import imprimantes as reg

        def lire():
            try:
                imp = reg.trouver(svc._etat(), iid)
            except LookupError:
                raise Refuse(404, "imprimante inconnue")
            if not imp.get("connexion_active"):
                raise Refuse(409, "connexion non activée")
            try:
                return svc._pilote(imp).photo()
            except Exception as e:
                raise Refuse(404, str(e))
        try:
            img = lire()
        except Refuse as e:
            raise HTTPException(e.statut, e.message)
        return Response(img, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/api/impression/imprimantes/{iid}/bobines", dependencies=garde)
    def imp_bobines(iid: str):
        return appel(svc.bobines, iid)

    @app.get("/api/impression/imprimantes/{iid}/changement_couleur", dependencies=garde)
    def imp_changement_couleur(iid: str, couche: int | None = None):
        return appel(svc.changements_en_cours, iid, couche)      # lecture du fichier lance : rien n'est envoye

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
    def imp_fichiers(n: int = 200, q: str = "", client: str = ""):
        """Galerie : fichiers deja tranches (G-code K2 SE, .gcode.3mf Bambu) dans sortie/jobs, du plus recent au plus
        ancien, avec matiere, temps, grammes, projet, imprimantes compatibles et « deja imprime » (journal). Les grammes
        d'un G-code Cura sont calcules en arriere-plan (cache partage avec Ary) et arrivent au rechargement suivant."""
        from atelier.impression import galerie
        try:
            bobines = (ctx.lire() or {}).get("bobines") or []
        except Exception:
            bobines = []
        cartes = galerie.lister(ctx.JOBS_DIR, svc.journal.lire(2000), bobines, n)
        try:                                   # reference + client + nom lisible ; job sans reference : migration a la volee
            from atelier.impression import references as REF
            cartes = REF.filtrer_cartes(REF.completer_cartes(REF.registre(ctx.DATA), ctx.JOBS_DIR, cartes), q, client)
        except Exception:
            pass
        manquants = galerie.grammes_a_calculer(ctx.JOBS_DIR, cartes)
        if manquants:
            try:
                from server.ext import ary as _ary          # meme cache <fichier>.ary.json, meme fil d'arriere-plan
                with _ary._chauffe:
                    neufs = [f for f in manquants if str(f) not in _ary._en_attente]
                    _ary._en_attente.update(str(f) for f in neufs)
                if neufs:
                    import threading
                    threading.Thread(target=_ary._calculer, args=(neufs,), daemon=True, name="galerie-grammes").start()
            except Exception:
                pass
        return ctx.pur(cartes)

    @app.get("/api/impression/vignette/{job}/{fichier}", dependencies=garde)
    def imp_vignette(job: str, fichier: str, couleur: str | None = None):
        """Miniature PNG d'un fichier tranche (vignette embarquee, rendu du STL du plateau ou trace du G-code)."""
        from fastapi.responses import Response
        from atelier.impression import galerie
        try:
            f = svc.chemin_fichier(job, fichier)
        except Refuse as e:
            raise HTTPException(e.statut, e.message)
        if not galerie.est_tranche(f.name):
            raise HTTPException(400, "pas un fichier tranché")
        if couleur and not __import__("re").fullmatch(r"#?[0-9a-fA-F]{6}", couleur):
            couleur = None
        data, source = galerie.vignette(f, couleur)
        if not data:
            raise HTTPException(404, "aucune miniature")
        return Response(data, media_type="image/png", headers={"X-Source-Vignette": source, "Cache-Control": "max-age=60"})

    @app.get("/api/impression/journal", dependencies=garde)
    def imp_journal(n: int = 100, imprimante: str | None = None):
        return svc.journal.lire(n, imprimante)
