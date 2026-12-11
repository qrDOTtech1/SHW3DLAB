"""Extension MODE AUTO (onglet Atelier) : le business tourne sans nous.

    GET  /api/auto/etat                 reglages du poste, derniere decision par machine, dernieres actions
    POST /api/auto/reglages             {actif?, inactivite_max_h?, camera_obligatoire?, boutique?}
    POST /api/auto/plateau_vide         {imprimante} : « j'ai controle, le plateau est vide et propre » (journalise)
    POST /api/auto/cycle                fait un tour tout de suite (sinon : toutes les 45 s en fond)

Un tour (seulement si le mode auto est ACTIVE sur ce poste) :
  1. commandes boutique payees (statut « recue ») -> projet Creation 3D (route boutique existante) -> file partagee,
     en indiquant la commande d'origine. Le poste de l'atelier propose s'en charge ; l'autre prend le relais au bout de
     10 min (poste eteint).
  2. pieces de la file partagee attribuees MAINTENANT a une machine de CE poste (la file met une piece sur la K2 de
     Steven si l'A1 de Hugo est occupee, et inversement ; une piece peut aussi viser une machine precise) : conditions
     de atelier/impression/auto.py -> prendre -> trancher -> preparer -> lancer (plateau atteste par les conditions).
  3. impressions automatiques terminees : piece marquee terminee dans la file, commande boutique « prete ».

Chaque poste n'agit QUE sur ses propres imprimantes : la piece voyage par la synchro (file partagee), jamais une commande
d'un poste vers l'imprimante de l'autre. Toutes les decisions sont journalisees (genre « auto »).
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
import urllib.error
import urllib.request

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from server.ext.impression import locale

PERIODE_S = 45.0
RELAIS_S = 600.0            # commande boutique non prise en charge par l'atelier propose : l'autre poste prend le relais
_FIL = {"lance": False}


class Reglages(BaseModel):
    actif: bool | None = None
    inactivite_max_h: float | None = None
    camera_obligatoire: bool | None = None
    boutique: bool | None = None


class Plateau(BaseModel):
    imprimante: str


def monter(app, ctx):
    from atelier.impression import auto as A

    garde = [Depends(locale)]
    DATA = ctx.DATA
    class _Svc:                                         # extension « impression » chargee APRES (ordre alphabetique)
        def __getattr__(self, k):
            return getattr(ctx.impression, k)
    svc = _Svc()
    etat_f = DATA / "impression_auto_etat.json"          # local : commandes vues / prises, dernieres decisions
    verrou = threading.Lock()
    port = int(os.environ.get("SHW_PORT", "8890"))

    def lire_etat() -> dict:
        try:
            d = json.loads(etat_f.read_text(encoding="utf8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def ecrire_etat(d: dict):
        etat_f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")

    def appel(methode: str, chemin: str, corps: dict | None = None, timeout: float = 600.0):
        """Route de CE serveur (memes chemins qu'un clic dans l'interface)."""
        req = urllib.request.Request(f"http://127.0.0.1:{port}{chemin}", method=methode,
                                     data=json.dumps(corps).encode() if corps is not None else None,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read()
            if r.headers.get("content-type", "").startswith("application/json"):
                return json.loads(b or b"{}")
            return {"_octets": len(b), "_statut": r.status}

    def noter(d: dict, texte: str, **extra):
        d.setdefault("actions", []).insert(0, {"t": time.time(), "texte": texte, **extra})
        d["actions"] = d["actions"][:60]
        try:
            svc.journal.ecrire("auto", None, message=texte, **{k: v for k, v in extra.items() if isinstance(v, (str, int, float, bool))})
        except Exception:
            pass

    def attendre_job(jid: str, max_s: float = 1800.0) -> dict:
        fin = time.time() + max_s
        while time.time() < fin:
            j = appel("GET", f"/api/job/{jid}")
            if j.get("etat") == "termine":
                return j.get("resultat") or {}
            if j.get("etat") == "erreur":
                raise RuntimeError((j.get("log") or ["erreur"])[-1])
            time.sleep(1.0)
        raise TimeoutError("tranchage trop long")

    # ------------------------------------------------------------ conditions d'une machine de ce poste
    def conditions(iid: str, r: dict) -> dict:
        try:
            e = appel("GET", f"/api/impression/imprimantes/{iid}/etat", timeout=30)
        except Exception as ex:
            e = {"connexion_active": False, "phrase": f"état illisible ({ex})"}
        cam = None
        if r["camera_obligatoire"]:
            try:
                cam = bool(appel("GET", f"/api/impression/imprimantes/{iid}/camera", timeout=20).get("_octets"))
            except Exception:
                cam = False
        try:
            hist = appel("GET", f"/api/impression/historique?n=20&machine={iid}", timeout=60).get("lignes") or []
        except Exception:
            hist = []
        try:
            jr = appel("GET", f"/api/impression/journal?n=300&imprimante={iid}", timeout=30)
        except Exception:
            jr = []
        plat = A.plateau(hist, jr if isinstance(jr, list) else [], iid, time.time(), r["inactivite_max_h"])
        return A.decider(r, e, cam, plat)

    # ------------------------------------------------------------ 1. commandes boutique payees -> file partagee
    def boutique(d: dict, r: dict):
        if not r.get("boutique"):
            return
        try:
            rep = appel("GET", "/api/boutique_shw3d/commandes?etats=recue", timeout=60)
            cmds, local = rep.get("commandes") or [], rep.get("atelier_local")
        except Exception:
            return                                            # boutique non configuree sur ce poste
        vues = d.setdefault("commandes_vues", {})
        prises = d.setdefault("commandes_prises", {})
        for c in cmds:
            cid = str(c.get("id") or "")
            if not cid or cid in prises:
                continue
            vues.setdefault(cid, time.time())
            propose = (c.get("proposition") or {}).get("atelier")
            if propose not in (None, local) and time.time() - vues[cid] < RELAIS_S:
                continue                                      # c'est a l'autre poste ; relais au bout de 10 min
            try:
                p = appel("POST", f"/api/boutique_shw3d/commandes/{cid}/preparer", {"atelier": propose or local})
                if not p.get("projet"):
                    prises[cid] = {"t": time.time(), "projet": None}
                    noter(d, f"Commande #{c.get('numero')} : rien à imprimer en 3D (projet absent)", commande=cid)
                    continue
                f = appel("POST", "/api/file/ajouter", {"projet": p["projet"], "nom": f"Boutique #{c.get('numero')}",
                                                        "auteur": "boutique", "origine": {"boutique": cid, "numero": c.get("numero")}})
                prises[cid] = {"t": time.time(), "projet": p["projet"], "piece": f.get("id")}
                noter(d, f"Commande #{c.get('numero')} payée : mise en file d'impression", commande=cid, piece=f.get("id") or "")
            except Exception as ex:
                noter(d, f"Commande #{c.get('numero')} : préparation impossible ({ex})", commande=cid)

    # ------------------------------------------------------------ 2. lancer ce qui est attribue a mes machines
    def lancer(d: dict, r: dict):
        v = appel("GET", "/api/file/vue", timeout=60)
        mes = {m["id"] for m in v.get("machines") or [] if m.get("poste") == v.get("poste")}
        decisions = d.setdefault("decisions", {})
        deja = set()
        for p in v.get("attente") or []:
            prop = p.get("proposition") or {}
            mid = prop.get("machine")
            if not p.get("prenable_ici") or mid not in mes or mid in deja:
                continue
            dec = conditions(mid, r)
            decisions[mid] = {**dec, "piece": p.get("nom")}
            if not dec["lancer"]:
                continue
            deja.add(mid)
            try:
                appel("POST", f"/api/file/{p['id']}/prendre", {"machine": mid})
                tr = appel("POST", "/api/imprimer/trancher", {"objets": p.get("objets") or [], "imprimante": mid,
                                                              "qualite": p.get("qualite") or "standard"})
                res = attendre_job(tr["job"])
                prep = appel("POST", "/api/impression/preparer", {"imprimante": mid, "job": res["job"],
                                                                  "fichier": res["fichier"], "options": {}})
                if not prep.get("ok") or not prep.get("jeton"):
                    raise RuntimeError("préparation refusée : " + " ; ".join(prep.get("problemes") or []))
                appel("POST", "/api/impression/lancer", {"jeton": prep["jeton"], "plateau_vide": True})
                appel("POST", f"/api/file/{p['id']}/lancee", {"job": res["job"], "fichier": res["fichier"]})
                d.setdefault("lancees", {})[p["id"]] = {"machine": mid, "t": time.time(), "fichier": res["fichier"],
                                                        "origine": p.get("origine")}
                noter(d, f"« {p.get('nom')} » lancée AUTOMATIQUEMENT sur {mid} ({' ; '.join(dec['ok'])})",
                      piece=p["id"], machine=mid)
            except Exception as ex:
                try:
                    appel("POST", f"/api/file/{p['id']}/rendre")
                except Exception:
                    pass
                noter(d, f"« {p.get('nom')} » : lancement automatique annulé ({ex})", piece=p["id"], machine=mid)

    # ------------------------------------------------------------ 3. fins d'impression automatiques
    def fins(d: dict):
        lancees = d.setdefault("lancees", {})
        for pid, x in list(lancees.items()):
            try:
                e = appel("GET", f"/api/impression/imprimantes/{x['machine']}/etat", timeout=30)
            except Exception:
                continue
            if e.get("disponibilite") != "libre" or time.time() - x["t"] < 120:
                continue
            try:
                appel("POST", f"/api/file/{pid}/terminee")
            except Exception:
                pass
            o = x.get("origine") or {}
            if o.get("boutique"):
                try:
                    appel("POST", f"/api/boutique_shw3d/commandes/{o['boutique']}/statut", {"statut": "prete"})
                except Exception:
                    pass
            lancees.pop(pid, None)
            noter(d, f"Impression automatique terminée sur {x['machine']}" + (f" (commande #{o.get('numero')} prête)"
                                                                              if o.get("boutique") else ""), piece=pid)

    def cycle() -> dict:
        with verrou:
            r = A.reglages(DATA)
            d = lire_etat()
            if r["actif"]:
                for etape in (lambda: boutique(d, r), lambda: lancer(d, r), lambda: fins(d)):
                    try:
                        etape()
                    except Exception:
                        noter(d, "erreur du mode auto : " + traceback.format_exc(limit=2).strip().splitlines()[-1])
            d["dernier_tour"] = time.time()
            ecrire_etat(d)
            return d

    def boucle():
        while True:
            time.sleep(PERIODE_S)
            try:
                cycle()
            except Exception:
                pass

    if os.environ.get("SHW_AUTO_FOND", "1") != "0" and not _FIL["lance"]:
        _FIL["lance"] = True
        threading.Thread(target=boucle, name="mode-auto", daemon=True).start()

    # ------------------------------------------------------------ routes
    @app.get("/api/auto/etat", dependencies=garde)
    def auto_etat():
        d = lire_etat()
        return {"reglages": A.reglages(DATA), "decisions": d.get("decisions") or {}, "actions": (d.get("actions") or [])[:30],
                "lancees": d.get("lancees") or {}, "dernier_tour": d.get("dernier_tour")}

    @app.post("/api/auto/reglages", dependencies=garde)
    def auto_reglages(p: Reglages):
        r = A.enregistrer(DATA, p.model_dump(exclude_none=True))
        try:
            svc.journal.ecrire("auto", None, message="mode auto " + ("ACTIVÉ" if r["actif"] else "désactivé"),
                               inactivite_max_h=r["inactivite_max_h"], camera_obligatoire=r["camera_obligatoire"])
        except Exception:
            pass
        return r

    @app.post("/api/auto/plateau_vide", dependencies=garde)
    def auto_plateau(p: Plateau):
        from atelier.impression import imprimantes as reg
        try:
            imp = reg.trouver(svc._etat(), p.imprimante)
        except LookupError:
            raise HTTPException(404, "imprimante inconnue")
        return svc.journal.ecrire("plateau_vide", imp, message="plateau contrôlé vide et propre")

    @app.post("/api/auto/cycle", dependencies=garde)
    def auto_cycle():
        d = cycle()
        return {"decisions": d.get("decisions") or {}, "actions": (d.get("actions") or [])[:10]}
