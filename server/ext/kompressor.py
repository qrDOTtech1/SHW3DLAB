"""Extension D-KOMPRESSOR : import d'archives + gestion native du stockage de sortie/.

    POST /api/kompressor/choisir          ouvre le selecteur de fichiers Windows (poste local uniquement) -> {chemins}
    POST /api/kompressor/importer         {chemins} -> {id} : extraction + import des STL/3MF/OBJ en tache de fond
    GET  /api/kompressor/import/{id}      progression ("Kompressor en cours · fichier · n/N") puis objets importes
    GET  /api/kompressor/stockage         bilan (archives, cumul economise, dernier passage) : sert au toast discret
    POST /api/kompressor/passe            lance une passe tout de suite (refusee si l'atelier travaille)

Le passage automatique tourne au repos seulement (aucun job, tranchage, generation IA, impression ni import en cours),
toutes les PERIODE_S. SHW_KOMPRESSOR_AUTO=0 le coupe (instances de test). SHW_SORTIE : dossier sortie/ d'une instance
de test. Aucune de ces routes ne parle a une imprimante.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

from fastapi import HTTPException, Request
from pydantic import BaseModel

PERIODE_S = 30 * 60          # une passe toutes les 30 min au plus
REPOS_S = 5 * 60             # ... et seulement si rien n'a tourne depuis 5 min
IMPORTS: dict = {}


class Chemins(BaseModel):
    chemins: list[str] = []


def _local(req: Request):
    h = (req.client.host if req.client else "") or ""
    if h not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "reserve au poste local")


def monter(app, ctx):
    from atelier.noyau.stockage import Stockage
    from atelier.noyau import kompressor as K

    sortie = Path(os.environ.get("SHW_SORTIE") or Path(ctx.JOBS_DIR).parent)
    sto = Stockage(sortie)
    app.state.kompressor = sto                 # server/app.py : restauration a la volee d'un job archive
    ctx.kompressor = sto
    if getattr(ctx, "impression", None) is not None:
        ctx.impression.restaurer_job = sto.restaurer_job
    imports_dir = sto.rep / "imports"
    vu = {"t": time.time()}

    def occupe() -> bool:
        if any(j.get("etat") in ("en cours", "en attente") for j in list(ctx.JOBS.values())):
            vu["t"] = time.time()
            return True
        if ctx.cao.locked() or any(i["etat"] == "en cours" for i in list(IMPORTS.values())):
            vu["t"] = time.time()
            return True
        a = sys.modules.get("server.app")
        if a is not None and getattr(a, "_IA_VERROU", None) is not None and a._IA_VERROU.locked():
            vu["t"] = time.time()
            return True
        svc = getattr(ctx, "impression", None)
        if svc is not None and getattr(svc, "_en_cours", None):
            vu["t"] = time.time()
            return True
        return False

    # ------------------------------------------------------------ import d'archives
    @app.post("/api/kompressor/choisir")
    def kp_choisir(req: Request):
        _local(req)
        return {"chemins": K.choisir_fichiers(), "moteur": "D-Kompresor" if K.exe_dk() else "zipfile (Python)"}

    def _travail(iid, chemins):
        st = IMPORTS[iid]
        a = sys.modules.get("server.app")
        from atelier.noyau.c3d import charger, reparer
        N = len(chemins)
        for k, ch in enumerate(chemins, 1):
            nom = Path(ch).name
            st["texte"] = f"Kompressor en cours · {nom} · {k}/{N}"
            try:
                r = K.extraire(Path(ch), imports_dir)
                st["moteur"] = r["moteur"]
                st["ignores"] += [{**x, "archive": nom} for x in r["ignores"]]
                if not r["maillages"]:
                    st["erreurs"].append({"archive": nom, "erreur": "aucun STL / 3MF / OBJ dans l'archive"})
                for m_, f in enumerate(r["maillages"], 1):
                    st["texte"] = f"Kompressor en cours · {nom} · {k}/{N} · {f.name} ({m_}/{len(r['maillages'])})"
                    try:
                        with ctx.cao:
                            m = charger(f.read_bytes(), f.name)
                            if not m.is_watertight:
                                m = reparer(m)
                            m.apply_translation([-m.bounds.mean(axis=0)[0], -m.bounds.mean(axis=0)[1], -m.bounds[0][2]])
                            o = a._c3d_sauver(m, f.name)
                        st["objets"].append({**ctx.pur(o), "archive": nom})
                    except Exception as e:
                        st["ignores"].append({"archive": nom, "fichier": f.name, "raison": f"maillage illisible : {e}"})
            except K.ErreurArchive as e:
                st["erreurs"].append({"archive": nom, "erreur": str(e)})
            except Exception as e:
                st["erreurs"].append({"archive": nom, "erreur": f"{e}", "trace": traceback.format_exc()[-800:]})
            st["fait"] = k
        st["etat"] = "termine"
        st["texte"] = f"Kompressor : {len(st['objets'])} objet(s) importé(s)"
        vu["t"] = time.time()

    @app.post("/api/kompressor/importer")
    def kp_importer(c: Chemins, req: Request):
        _local(req)
        ch = [p for p in c.chemins if p]
        if not ch:
            raise HTTPException(400, "aucune archive")
        for p in ch:
            if Path(p).suffix.lower() not in K.FORMATS:
                raise HTTPException(400, f"format non pris en charge : {Path(p).name} (zip, rar, 7z)")
            if not Path(p).is_file():
                raise HTTPException(404, f"archive introuvable : {p}")
        iid = uuid.uuid4().hex[:10]
        IMPORTS[iid] = {"id": iid, "etat": "en cours", "texte": "Kompressor en cours", "fait": 0, "total": len(ch),
                        "objets": [], "ignores": [], "erreurs": [], "moteur": None}
        threading.Thread(target=_travail, args=(iid, ch), daemon=True).start()
        return {"id": iid}

    @app.get("/api/kompressor/import/{iid}")
    def kp_import(iid: str):
        if iid not in IMPORTS:
            raise HTTPException(404, "import inconnu")
        return IMPORTS[iid]

    # ------------------------------------------------------------ stockage natif
    @app.get("/api/kompressor/stockage")
    def kp_stockage():
        return sto.resume()

    @app.post("/api/kompressor/passe")
    def kp_passe():
        if occupe():
            raise HTTPException(409, "l'atelier travaille : passe reportee")
        res = sto.passe(occupe)
        return {"bilan": res["bilan"], "erreurs": res["erreurs"], "ignores": len(res["ignores"])}

    def boucle():
        derniere = 0.0
        while True:
            time.sleep(60)
            try:
                if occupe() or time.time() - vu["t"] < REPOS_S or time.time() - derniere < PERIODE_S:
                    continue
                derniere = time.time()
                sto.passe(occupe)
            except Exception:
                try:
                    sto.journal("ERREUR passe automatique : " + traceback.format_exc()[-600:].replace("\n", " | "))
                except Exception:
                    pass

    if os.environ.get("SHW_KOMPRESSOR_AUTO", "1") != "0":
        threading.Thread(target=boucle, daemon=True, name="d-kompressor").start()
