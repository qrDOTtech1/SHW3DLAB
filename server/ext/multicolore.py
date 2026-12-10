"""Extension MULTICOLORE (A1 + AMS lite) : palette des bobines chargees, peinture par faces de Creation 3D, estimation
des purges, export 3MF multi-objets / multi-couleurs (atelier/impression/multicolore.py).

    GET  /api/multicolore/palette            emplacements AMS + bobines du stock disponibles
    POST /api/c3d/multicolore                {objets: [{fichier, matrice, trou, bobine, nom, peinture}], exporter}
                                             -> purges estimees (+ url du 3MF si exporter)
Aucune imprimante n'est contactee : le 3MF s'ouvre dans Bambu Studio, l'impression reste le bouton de l'utilisateur.
"""
from __future__ import annotations

import gzip
import re
import uuid

from fastapi import HTTPException
from pydantic import BaseModel


class ObjetPeint(BaseModel):
    fichier: str
    matrice: list[float] | None = None
    trou: bool = False
    bobine: str = ""
    nom: str = ""
    peinture: list[int] | None = None        # RLE [emplacement, nombre, ...] par triangle (0 = couleur de l'objet)


class DemandeMC(BaseModel):
    objets: list[ObjetPeint]
    exporter: bool = False
    couche: float = 0.2


def monter(app, ctx):
    from atelier.impression import multicolore as mc

    c3d_dir = ctx.ICI / "sortie" / "c3d"
    bases_c3d = ctx.DATA / "bases" / "c3d"

    def charger(o: ObjetPeint):
        import trimesh
        from atelier.noyau.c3d import transformer
        if not re.fullmatch(r"[0-9a-f]{12}", o.fichier or ""):
            raise HTTPException(400, "fichier invalide")
        f = c3d_dir / f"{o.fichier}.ply"
        if not f.exists():
            f = c3d_dir / f"{o.fichier}.stl"
        if not f.exists():
            gz = bases_c3d / f"{o.fichier}.stl.gz"
            if not gz.exists():
                raise HTTPException(404, f"pièce introuvable : {o.nom or o.fichier}")
            c3d_dir.mkdir(parents=True, exist_ok=True)
            f = c3d_dir / f"{o.fichier}.stl"
            f.write_bytes(gzip.decompress(gz.read_bytes()))
        return transformer(trimesh.load(f, force="mesh", process=False), o.matrice)

    @app.get("/api/multicolore/palette")
    def palette():
        from atelier.ateliers import modele as AT              # editeur AMS : stock de l'atelier du poste seulement
        e, loc = ctx.lire(), AT.atelier_local(ctx.DATA)
        return mc.palette({**e, "bobines": AT.bobines_de(e, loc, loc)})

    @app.post("/api/c3d/multicolore")
    def c3d_multicolore(dm: DemandeMC):
        sol = [o for o in dm.objets if not o.trou]
        if not sol:
            raise HTTPException(400, "aucun solide")
        etat = ctx.lire()
        bobs = {b["id"]: b for b in etat.get("bobines", [])}
        pal = mc.palette(etat)
        objets = []
        for o in sol:
            m = charger(o)
            faces = mc.rle_decode(o.peinture, len(m.faces)) if o.peinture else None
            objets.append({"mesh": m, "nom": o.nom or "objet", "bobine": o.bobine, "faces": faces})
        objs, fil, coul = mc.scene_multicolore(objets, pal, bobs)
        b0 = bobs.get(sol[0].bobine, {})
        pu = mc.purges(objs, coul, max(0.05, min(dm.couche, 0.4)), b0.get("matiere", "PLA"), float(b0.get("prix_kg", 20.0) or 20.0))
        res = {"palette": pal, "filaments": fil, "purges": pu, "emplacements_requis": len(fil),
               "tient_ams": len(fil) <= mc.EMPLACEMENTS_AMS,
               "objets": [{"nom": o["nom"], "slot": o["slot"],
                           "faces_peintes": int((o["faces"] > 0).sum()) if o["faces"] is not None else 0} for o in objs]}
        if dm.exporter:
            jid = "mc_" + uuid.uuid4().hex[:10]
            out = ctx.JOBS_DIR / jid
            out.mkdir(parents=True, exist_ok=True)
            res["export"] = {**mc.exporter_3mf(out / "multicolore.3mf", objs, fil, "Creation 3D multicolore"),
                             "url": f"/fichier/{jid}/multicolore.3mf"}
        return ctx.pur(res)
