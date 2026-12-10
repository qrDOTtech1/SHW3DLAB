"""Extension RENDU BOUTIQUE : images produit HD d'une piece (atelier/rendu_boutique), a la demande et en tache de fond.

    POST /api/rendu/boutique                      {objets?: [{fichier, matrice, bobine?, couleur?, trou?}] | job+fichier
                                                   | projet, vues?, fond? ("blanc"|"transparent"), taille?, nom?}
                                                   -> {moteur, images: [{vue, libelle, url}], rangees}
    GET  /api/rendu/boutique/image/{nom}          PNG du cache (sortie/rendus_boutique)
    GET  /api/rendu/boutique/vignette/{job}/{fichier}?couleur=   image boutique d'un fichier tranche : prete -> PNG ;
                                                   pas encore -> 404 et rendu mis en file (un seul fil, en fond)
    GET  /api/rendu/boutique/projet/{pid}         idem pour un projet Création 3D
    GET  /api/rendu/boutique/modele?job=&fichier= | ?projet=   maillages pour la vue 3D manipulable (url, couleur, matrice)

Lecture seule cote imprimantes : rien ici ne parle a une machine. Images dans sortie/ (jamais data/projets).
"""
from __future__ import annotations

import hashlib
import json
import queue
import re
import shutil
import threading
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response

from atelier import rendu_boutique as RB

TAILLE_VIGNETTE = (960, 720)
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_FID = re.compile(r"[0-9a-f]{12}")


def monter(app, ctx):
    cache = Path(getattr(ctx, "RENDUS_BOUTIQUE", None) or RB.CACHE)
    vign = cache / "vignettes"
    c3d_dir = Path(ctx.ICI) / "sortie" / "c3d"
    jobs_dir = Path(ctx.JOBS_DIR)
    file_attente: queue.Queue = queue.Queue()
    en_cours: set = set()
    verrou = threading.Lock()
    etat = {"fil": None, "erreurs": 0, "faits": 0}

    def bobines():
        try:
            return ctx.lire().get("bobines") or []
        except Exception:
            return []

    # ------------------------------------------------------------ sources
    def dossier_job(job):
        if not _ID.fullmatch(job or ""):
            raise HTTPException(400, "travail invalide")
        d = (jobs_dir / job).resolve()
        if jobs_dir.resolve() not in d.parents or not d.is_dir():
            raise HTTPException(404, "travail introuvable")
        return d

    def source_job(job, fichier, couleur=None):
        d = dossier_job(job)
        if fichier and (not re.fullmatch(r"[^/\\:*?\"<>|]{1,160}", fichier) or ".." in fichier):
            raise HTTPException(400, "nom de fichier invalide")
        stls = sorted(d.glob("00_*.stl")) or [f for f in (d / "piece.stl",) if f.exists()] or sorted(d.glob("*.centre.stl"))[:1]
        if not stls:
            raise HTTPException(404, "aucun maillage pour ce fichier")
        sig = [(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in stls]
        cj = d / "couleurs.json"
        extra = cj.read_text(encoding="utf8") if cj.exists() else ""
        cle = hashlib.sha1(json.dumps([job, sig, extra, couleur, [(b.get("id"), b.get("couleur")) for b in bobines()], RB.VERSION]).encode()).hexdigest()[:20]

        def charger():
            return RB.maillages_job(d, fichier, bobines(), couleur)
        return cle, charger

    def objets_c3d(objets):
        import trimesh
        from atelier.noyau.c3d import transformer
        ms, cols, objets_utiles = [], [], []
        for o in objets or []:
            if o.get("trou"):
                continue
            fid = str(o.get("fichier") or "")
            if not _FID.fullmatch(fid):
                raise HTTPException(400, "fichier invalide")
            f = c3d_dir / f"{fid}.ply"
            f = f if f.exists() else c3d_dir / f"{fid}.stl"
            if not f.exists():
                raise HTTPException(404, "objet introuvable")
            ms.append(transformer(trimesh.load(f, force="mesh", process=False), o.get("matrice")))
            objets_utiles.append(o)
            c = o.get("couleur")
            cols.append(c if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) else RB._couleur_bobine(bobines(), o.get("bobine")))
        if ms:                                       # posee sur z = 0
            zmin = min(float(m.bounds[0][2]) for m in ms)
            for m in ms:
                m.apply_translation([0, 0, -zmin])
        return couleurs_elements(objets_utiles, ms, cols)

    def couleurs_elements(objs, ms, cols):
        """Couleur de CHAQUE element : decor (role details) de la couleur du corps -> couleur 2 lisible ; objet a
        changement de filament a la hauteur (generateur, mode « hauteur ») -> coupe, dessus en couleur 2."""
        palette = [b.get("couleur") for b in bobines() if b.get("couleur")]
        info = []
        for o in objs:
            pr = o.get("params") if isinstance(o.get("params"), dict) else {}
            imp = pr.get("_impression") if isinstance(pr.get("_impression"), dict) else {}
            info.append({"lot": o.get("lot") or pr.get("_lot"), "role": o.get("role") or pr.get("_role"),
                         "z": o.get("changement_couleur_z") or imp.get("changement_couleur_z") or []})
        corps = {x["lot"]: c for x, c in zip(info, cols) if x["lot"] and x["role"] != "details"}
        deco = {x["lot"]: c for x, c in zip(info, cols) if x["lot"] and x["role"] == "details"}
        out_m, out_c = [], []
        for x, m, c in zip(info, ms, cols):
            if x["role"] == "details" and x["lot"] in corps and c == corps[x["lot"]]:
                c = RB.couleur_decor(corps[x["lot"]], palette)
            zs = [float(z) for z in (x["z"] if isinstance(x["z"], list) else [x["z"]]) if isinstance(z, (int, float))]
            if zs and x["role"] != "details":
                c2 = deco.get(x["lot"])
                c2 = c2 if c2 and c2 != c else RB.couleur_decor(c, palette)
                base = float(m.bounds[0][2])
                parts, pc = RB.decouper_couleurs(m, [(base + z, c2) for z in zs], c)
                out_m += parts
                out_c += pc
                continue
            out_m.append(m)
            out_c.append(c)
        return out_m, out_c

    def projet(pid):
        if not _ID.fullmatch(pid or ""):
            raise HTTPException(400, "projet invalide")
        f = Path(ctx.DATA) / "projets" / f"{pid}.json"
        if not f.exists():
            raise HTTPException(404, "projet introuvable")
        p = json.loads(f.read_text(encoding="utf8"))
        objs = [o for o in ((p.get("donnees") or {}).get("objets") or []) if isinstance(o, dict) and o.get("fichier") and not o.get("trou")]
        if p.get("type") != "creation3d" or not objs:
            raise HTTPException(404, "pas de maillage pour ce projet")
        return p, objs

    def source_projet(pid):
        p, objs = projet(pid)
        cle = hashlib.sha1(json.dumps([pid, [(o.get("fichier"), o.get("matrice"), o.get("bobine"),
                                              ((o.get("params") or {}) if isinstance(o.get("params"), dict) else {}).get("_role"),
                                              ((((o.get("params") or {}) if isinstance(o.get("params"), dict) else {})
                                                .get("_impression") or {}).get("changement_couleur_z"))) for o in objs],
                                       [(b.get("id"), b.get("couleur")) for b in bobines()], RB.VERSION]).encode()).hexdigest()[:20]
        return cle, (lambda: objets_c3d(objs))

    # ------------------------------------------------------------ tache de fond : un seul fil, une image a la fois
    def travailleur():
        while True:
            cle, charger = file_attente.get()
            try:
                ms, cols = charger()
                if ms:
                    f = RB.rendre(ms, cols, "trois_quarts", "blanc", TAILLE_VIGNETTE, dossier=cache)
                    vign.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, vign / f"{cle}.tmp")
                    (vign / f"{cle}.tmp").replace(vign / f"{cle}.png")
                    etat["faits"] += 1
            except Exception:
                etat["erreurs"] += 1
            finally:
                with verrou:
                    en_cours.discard(cle)

    def planifier(cle, charger):
        with verrou:
            if cle in en_cours:
                return
            en_cours.add(cle)
            if etat["fil"] is None or not etat["fil"].is_alive():
                etat["fil"] = threading.Thread(target=travailleur, daemon=True, name="rendu-boutique")
                etat["fil"].start()
        file_attente.put((cle, charger))

    def servir_ou_planifier(cle, charger):
        f = vign / f"{cle}.png"
        if f.exists():
            return FileResponse(f, media_type="image/png", headers={"Cache-Control": "max-age=300", "X-Source-Vignette": "boutique"})
        planifier(cle, charger)
        # 202 (et non 404) : rendu en file, le client reessaie sans erreur rouge dans la console
        return Response(status_code=202, headers={"X-Rendu": "attente", "Cache-Control": "no-store"})

    def sans_maillage(source):
        """Ancien fichier / projet sans maillage source : 204 propre (pas d'image boutique, la vignette d'origine reste)."""
        try:
            return servir_ou_planifier(*source())
        except HTTPException as e:
            if e.status_code == 404:
                return Response(status_code=204, headers={"X-Rendu": "aucun", "Cache-Control": "max-age=300"})
            raise

    ctx.rendu_boutique_planifier = lambda job, fichier="": planifier(*source_job(job, fichier))

    @app.get("/api/rendu/boutique/vignette/{job}/{fichier}")
    def rb_vignette(job: str, fichier: str, couleur: str | None = None):
        if couleur and not re.fullmatch(r"#?[0-9a-fA-F]{6}", couleur):
            couleur = None
        if couleur and not couleur.startswith("#"):
            couleur = "#" + couleur
        return sans_maillage(lambda: source_job(job, fichier, couleur))

    @app.get("/api/rendu/boutique/projet/{pid}")
    def rb_projet(pid: str):
        return sans_maillage(lambda: source_projet(pid))

    @app.get("/api/rendu/boutique/etat")
    def rb_etat():
        return {"moteur": RB.moteur(), "en_attente": len(en_cours), "faits": etat["faits"], "erreurs": etat["erreurs"]}

    @app.get("/api/rendu/boutique/modele")
    def rb_modele(job: str = "", fichier: str = "", projet_id: str = "", couleur: str | None = None):
        """Maillages pour la vue 3D manipulable (meme piece que l'image boutique)."""
        if projet_id:
            _, objs = projet(projet_id)
            return {"pieces": [{"url": f"/c3d/{o['fichier']}.stl", "matrice": o.get("matrice"),
                                "couleur": RB._couleur_bobine(bobines(), o.get("bobine"))} for o in objs]}
        d = dossier_job(job)
        els = sorted(d.glob("00_*.stl"))
        if els:
            try:
                types = json.loads((d / "couleurs.json").read_text(encoding="utf8"))
            except (OSError, ValueError):
                types = {}
            return {"pieces": [{"url": f"/fichier/{job}/{f.name}", "matrice": None,
                                "couleur": RB._couleur_bobine(bobines(), types.get(f.stem[3:]))} for f in els]}
        f = d / "piece.stl"
        if not f.exists():
            raise HTTPException(404, "aucun maillage")
        c = couleur if couleur and re.fullmatch(r"#[0-9a-fA-F]{6}", couleur) else "#e8e3d8"
        return {"pieces": [{"url": f"/fichier/{job}/piece.stl", "matrice": None, "couleur": c}]}

    @app.get("/api/rendu/boutique/image/{nom}")
    def rb_image(nom: str, telecharger: str = ""):
        if not re.fullmatch(r"[0-9a-f]{24}_[a-z_]+_(blanc|transparent)\.png", nom):
            raise HTTPException(400, "nom invalide")
        f = cache / nom
        if not f.exists():
            raise HTTPException(404, "image introuvable")
        return FileResponse(f, media_type="image/png", filename=telecharger or None)

    @app.post("/api/rendu/boutique")
    def rb_rendre(d: dict):
        vues = [v for v in (d.get("vues") or RB.VUES_DEFAUT) if v in RB.VUES][:6] or ["trois_quarts"]
        fond = d.get("fond") if d.get("fond") in RB.FONDS else "blanc"
        t = d.get("taille") or [1600, 1200]
        taille = (int(t[0]), int(t[1]))
        if d.get("objets"):
            ms, cols = objets_c3d(d["objets"])
        elif d.get("projet"):
            ms, cols = source_projet(str(d["projet"]))[1]()
        elif d.get("job"):
            ms, cols = source_job(str(d["job"]), str(d.get("fichier") or ""), d.get("couleur"))[1]()
        else:
            raise HTTPException(400, "rien à rendre : objets, job ou projet")
        if not ms:
            raise HTTPException(400, "aucun maillage à rendre")
        images = []
        for v in vues:
            f = RB.rendre(ms, cols, v, fond, taille, dossier=cache)
            images.append({"vue": v, "libelle": RB.VUES[v], "url": f"/api/rendu/boutique/image/{f.name}", "fichier": f.name})
        rangees = None
        nom = re.sub(r"[^\w-]+", "_", str(d.get("nom") or ""))[:60].strip("_")
        if nom:                                      # rangees avec la piece : sortie/rendus_boutique/pieces/<nom>/
            dp = cache / "pieces" / nom
            dp.mkdir(parents=True, exist_ok=True)
            for im in images:
                shutil.copyfile(cache / im["fichier"], dp / f"{im['vue']}_{fond}.png")
            rangees = str(dp)
        return {"moteur": RB.moteur(), "fond": fond, "images": images, "rangees": rangees}
