"""Extension FILE PARTAGEE + PLATEAU AUTOMATIQUE (onglet Impression).

    GET  /api/file/vue                         publie les machines du poste puis rend la file fusionnee des deux ateliers
    POST /api/file/ajouter                     {nom, objets, quantite, bobines} -> piece en attente (maillages partages)
    POST /api/file/{piece}/prendre             {machine} : verrou (machine de CE poste seulement)
    POST /api/file/{piece}/lancee | terminee | rendre
    POST /api/file/{piece}/annuler             (poste qui l'a mise en file)
    POST /api/plateau/calculer                 {objets[+quantite], imprimante | modele, espacement, bordure, rotation,
                                                qualite} -> plateaux (placements, apercu SVG, temps, cout, densite)
    POST /api/plateau/exporter                 idem -> plateau_N.3mf + plateau_N.stl dans sortie/plateaux/<id>/
    GET  /api/plateau/fichier/{id}/{nom}       telechargement

Logique : atelier/impression/file_partagee.py et atelier/impression/plateau.py. Aucune route ne parle a une imprimante,
sauf la lecture d'etat d'une imprimante dont l'utilisateur a active la connexion (meme regle que « Tester »). Le
lancement reste le parcours existant (fenetre Imprimer -> preparer -> jeton -> confirmation + plateau vide).
"""
from __future__ import annotations

import gzip
import os
import re
import uuid

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from server.ext.impression import locale


class Obj(BaseModel):
    fichier: str
    matrice: list[float] | None = None
    nom: str = ""
    bobine: str = ""
    trou: bool = False
    quantite: int = 1
    impression: dict | None = None          # indices du generateur (pauses programmees : pastille NFC...) : suivent la piece
    lot: str | None = None
    role: str | None = None


class Ajout(BaseModel):
    nom: str = ""
    objets: list[Obj] = []
    projet: str | None = None
    quantite: int = 1
    bobines: dict | None = None
    auteur: str = ""
    plateau: dict | None = None
    machine: str | None = None          # machine voulue, de n'importe quel atelier (ex : la K2 de Steven)
    qualite: str | None = None
    origine: dict | None = None         # {"boutique": id de commande, "numero": ...}


class Prise(BaseModel):
    machine: str


class Etat(BaseModel):
    job: str | None = None
    fichier: str | None = None


class Plateau(BaseModel):
    objets: list[Obj] = []
    projet: str | None = None
    quantite: int = 1                       # copies de chaque piece d'un projet
    imprimante: str | None = None
    modele: str | None = None
    espacement: float = 3.0
    bordure: float = 5.0
    rotation: bool = True
    qualite: str = "standard"
    bobines: dict | None = None


def monter(app, ctx):
    from atelier.impression import file_partagee as FP, imprimantes as reg, plateau as PL, reglages as R

    garde = [Depends(locale)]
    c3d_dir = ctx.ICI / "sortie" / "c3d"
    bases_c3d = ctx.DATA / "bases" / "c3d"
    sortie = ctx.ICI / "sortie" / "plateaux"

    def partager():
        if os.environ.get("SHW_SYNCHRO", "1") != "0":
            from atelier.noyau import synchro
            synchro.planifier(5.0)

    fp = FP.FilePartagee(ctx.DATA / "bases" / "file_impression", apres_ecriture=partager)
    ctx.file_partagee = fp

    # ------------------------------------------------------------ pieces
    def charger(o: Obj):
        import trimesh
        from atelier.noyau.c3d import transformer
        if not re.fullmatch(r"[0-9a-f]{12}", o.fichier or ""):
            raise HTTPException(400, "fichier invalide")
        f = next((c3d_dir / f"{o.fichier}{e}" for e in (".ply", ".stl") if (c3d_dir / f"{o.fichier}{e}").exists()), None)
        if f is None:
            gz = bases_c3d / f"{o.fichier}.stl.gz"             # recu d'un autre poste par la synchro
            if not gz.exists():
                raise HTTPException(404, f"pièce introuvable : {o.nom or o.fichier}")
            c3d_dir.mkdir(parents=True, exist_ok=True)
            f = c3d_dir / f"{o.fichier}.stl"
            f.write_bytes(gzip.decompress(gz.read_bytes()))
        return transformer(trimesh.load(f, force="mesh", process=False), o.matrice)

    def publier_maillage(fid: str):
        """La piece doit pouvoir etre tranchee sur l'autre poste : son maillage part dans data/bases/c3d."""
        gz = bases_c3d / f"{fid}.stl.gz"
        if gz.exists():
            return
        src = c3d_dir / f"{fid}.stl"
        if not src.exists():
            ply = c3d_dir / f"{fid}.ply"
            if not ply.exists():
                return
            import trimesh
            trimesh.load(ply, force="mesh").export(src)
        bases_c3d.mkdir(parents=True, exist_ok=True)
        gz.write_bytes(gzip.compress(src.read_bytes(), 6))

    def objets_de(d) -> list[Obj]:
        """Pieces envoyees, ou celles d'un projet enregistre (donnees.objets), comme la fenetre Imprimer."""
        if not d.projet:
            return list(d.objets)
        import json
        if not re.fullmatch(r"[0-9a-f]{12}", d.projet):
            raise ValueError("projet invalide")
        f = ctx.DATA / "projets" / f"{d.projet}.json"
        if not f.exists():
            raise LookupError("projet introuvable")
        p = json.loads(f.read_text(encoding="utf8"))
        objs = (p.get("donnees") or {}).get("objets") if isinstance(p.get("donnees"), dict) else None
        if not objs:
            raise ValueError(f"le projet « {p.get('nom')} » n'a pas de pièces 3D enregistrées")
        q = max(int(getattr(d, "quantite", 1) or 1), 1) if isinstance(d, Plateau) else 1
        gen = lambda x: {"impression": (x.get("params") or {}).get("_impression"), "lot": (x.get("params") or {}).get("_lot"),
                         "role": (x.get("params") or {}).get("_role")} if isinstance(x.get("params"), dict) else {}
        return [Obj(**{k: x.get(k) for k in ("fichier", "matrice", "trou", "bobine", "nom") if x.get(k) is not None}, quantite=q,
                    **gen(x))
                for x in objs if x.get("fichier")]

    def stock(iid=None):
        """Stock de l'atelier de la machine visee SEULEMENT (atelier/ateliers/modele.py)."""
        e = ctx.lire()
        from atelier.ateliers import modele as AT
        loc = AT.atelier_local(ctx.DATA)
        return {b["id"]: b for b in AT.stock_pour_machine(e, iid, loc, ctx.DATA)}, e.get("couts", {})

    def bobine_de(o: Obj, i: int, choix, bob):
        bid = (choix or {}).get(o.nom) or (choix or {}).get(str(i)) or o.bobine
        return bob.get(bid) or next(iter(bob.values()), {"id": "", "matiere": "PLA", "couleur": "#888", "prix_kg": 20.0})

    def estimation(m, qualite, matiere, prix_kg, couts, machine=None):
        tr = R.mesurer(m)
        r, _ = R.adapter(tr, qualite, None, "deco", matiere, {"id": machine} if machine else None)
        return tr, R.estimer(tr, r, matiere, prix_kg, couts)

    def appel(fn):
        try:
            return ctx.pur(fn())
        except FP.Refus as e:
            raise HTTPException(e.statut, e.message)
        except (ValueError, LookupError) as e:
            raise HTTPException(400, str(e))

    # ------------------------------------------------------------ file partagee
    def machines_du_poste():
        svc = getattr(ctx, "impression", None)
        if svc is None:
            return []
        out = []
        for imp in svc.liste():
            dispo, phrase = "connexion coupée", "connexion coupée sur son poste"
            if imp.get("connexion_active"):
                try:
                    e = svc.etat(imp["id"])
                    ok = (e.get("liaison") or {}).get("ok")
                    dispo = e.get("disponibilite") if ok else "injoignable"
                    phrase = e.get("phrase") or (e.get("liaison") or {}).get("message") or ""
                except Exception as e:
                    dispo, phrase = "injoignable", str(getattr(e, "message", e))
            out.append({"id": imp["id"], "nom": imp.get("nom"), "modele": imp.get("modele"), "ams": imp.get("ams"),
                        "emplacements": imp.get("emplacements"), "volume_mm": imp.get("volume_mm"),
                        "disponibilite": dispo, "phrase": phrase})
        return out

    @app.get("/api/file/vue", dependencies=garde)
    def vue():
        def go():
            fp.publier_machines(machines_du_poste())
            return fp.vue()
        return appel(go)

    @app.post("/api/file/ajouter", dependencies=garde)
    def ajouter(a: Ajout):
        def go():
            import trimesh
            objs = [o for o in objets_de(a) if not o.trou]
            if not objs:
                raise ValueError("aucune pièce à imprimer")
            with ctx.cao:
                ms = [charger(o) for o in objs]
                tout = trimesh.util.concatenate(ms)
                bob, couts = stock()
                bs = [bobine_de(o, i, a.bobines, bob) for i, o in enumerate(objs)]
                tr, est = estimation(tout, "standard", bs[0].get("matiere", "PLA"), float(bs[0].get("prix_kg", 20.0)), couts)
            for o in objs:
                publier_maillage(o.fichier)
            couleurs = len({b.get("id") for b in bs})
            n = max(int(a.quantite), 1)
            objets = [{"fichier": o.fichier, "matrice": o.matrice, "nom": o.nom, "bobine": b.get("id", ""),
                       "couleur": b.get("couleur"), "matiere": b.get("matiere"),
                       **{k: getattr(o, k) for k in ("impression", "lot", "role") if getattr(o, k)}} for o, b in zip(objs, bs)]
            return fp.ajouter(nom=a.nom or objs[0].nom or "pièce", objets=objets, couleurs=couleurs,
                              dims_mm=tr["dimensions_mm"], temps_s=int(est["temps_s"]) * n, quantite=n,
                              matieres=sorted({b.get("matiere", "PLA") for b in bs}), plateau=a.plateau, auteur=a.auteur,
                              machine=a.machine, qualite=a.qualite, origine=a.origine)
        return appel(go)

    @app.post("/api/file/{pid}/prendre", dependencies=garde)
    def prendre(pid: str, p: Prise):
        return appel(lambda: fp.prendre(pid, p.machine))

    @app.post("/api/file/{pid}/lancee", dependencies=garde)
    def lancee(pid: str, e: Etat | None = None):
        return appel(lambda: fp.changer_prise(pid, "lancee", (e.model_dump() if e else None)))

    @app.post("/api/file/{pid}/terminee", dependencies=garde)
    def terminee(pid: str):
        return appel(lambda: fp.changer_prise(pid, "terminee"))

    @app.post("/api/file/{pid}/rendre", dependencies=garde)
    def rendre(pid: str):
        return appel(lambda: fp.changer_prise(pid, "rendue"))

    @app.post("/api/file/{pid}/annuler", dependencies=garde)
    def annuler(pid: str):
        return appel(lambda: fp.annuler(pid))

    # ------------------------------------------------------------ plateau automatique
    def machine_de(d: Plateau):
        svc = getattr(ctx, "impression", None)
        if d.imprimante and svc is not None:
            imp = reg.trouver(svc._etat(), d.imprimante)
            return imp["modele"], imp.get("nom") or imp["modele"], imp
        if d.modele in reg.MODELES:
            return d.modele, reg.MODELES[d.modele]["nom"], None
        raise ValueError("choisis une imprimante ou un modèle de machine")

    def calculer(d: Plateau):
        import trimesh
        if d.qualite not in R.QUALITES:
            raise ValueError("qualité inconnue")
        if not (0 <= d.espacement <= 50 and 0 <= d.bordure <= 50):
            raise ValueError("espacement et bordure : 0 à 50 mm")
        modele, nom_machine, imp = machine_de(d)
        vol = reg.MODELES[modele]["volume_mm"]
        objs = [o for o in objets_de(d) if not o.trou]
        if not objs or sum(max(o.quantite, 0) for o in objs) < 1:
            raise ValueError("aucune pièce")
        if sum(o.quantite for o in objs) > 400:
            raise ValueError("400 pièces au plus par calcul")
        bob, couts = stock(d.imprimante)
        types, rects, aires = [], [], {}
        with ctx.cao:
            for i, o in enumerate(objs):
                m = charger(o)
                b = bobine_de(o, i, d.bobines, bob)
                e = PL.empreinte(m)
                if e["z"] > vol[2]:
                    raise ValueError(f"{o.nom or o.fichier} : {e['z']:.0f} mm de haut pour {vol[2]} mm")
                _, est = estimation(m, d.qualite, b.get("matiere", "PLA"), float(b.get("prix_kg", 20.0)), couts, modele)
                types.append({"objet": o, "maillage": m, "bobine": b, "empreinte": e, "estimation": est})
                for k in range(max(o.quantite, 0)):
                    pid = f"{i}:{k}"
                    rects.append({"id": pid, "w": e["w"], "h": e["h"]})
                    aires[pid] = e["aire"]
        res = PL.en_plateaux(rects, (vol[0], vol[1]), d.espacement, d.bordure, d.rotation)
        plateaux = []
        for n, r in enumerate(res, start=1):
            if r.get("trop_grand"):
                plateaux.append({"numero": n, "trop_grand": True, "non_places": r["non_places"],
                                 "message": "pièce(s) plus grande(s) que la zone utile du plateau"})
                continue
            objets_places, noms, couleurs, temps, grammes, cout = [], {}, {}, [], 0.0, 0.0
            filaments = set()
            for p in r["places"]:
                i = int(p["id"].split(":")[0])
                t = types[i]
                o = t["objet"]
                mat = PL.matrice_placement(t["maillage"], p, o.matrice)
                objets_places.append({"fichier": o.fichier, "matrice": mat, "nom": f"{o.nom or 'pièce'} #{int(p['id'].split(':')[1]) + 1}",
                                      "bobine": t["bobine"].get("id", ""),
                                      **{k: getattr(o, k) for k in ("impression", "lot", "role") if getattr(o, k)}})
                noms[p["id"]] = objets_places[-1]["nom"]
                couleurs[p["id"]] = t["bobine"].get("couleur") or "#4aa3ff"
                temps.append(t["estimation"]["temps_s"])
                grammes += t["estimation"]["grammes"]
                cout += t["estimation"]["cout_eur"]
                filaments.add(t["bobine"].get("id", ""))
            ts = PL.temps_lot(temps, len(temps))
            # le cout machine/electricite suit le temps du lot (chauffe payee une fois) : on corrige la somme unitaire
            h_gagne = (sum(temps) - ts) / 3600
            c = couts or {}
            cout -= h_gagne * (float(c.get("puissance_w", 120)) / 1000 * float(c.get("electricite_kwh", 0.25))
                               + float(c.get("machine_prix", 289)) / float(c.get("machine_vie_h", 3000)) + float(c.get("buse_eur_h", 0.02)))
            plateaux.append({"numero": n, "pieces": len(r["places"]), "places": r["places"], "objets": objets_places,
                             "densite_rect": r["densite_rect"], "densite": PL.densite_reelle(r["places"], aires, r["plateau"]),
                             "emprise_mm": r["emprise"], "essai": r["essai"], "problemes": PL.verifier(r),
                             "apercu_svg": PL.apercu_svg(r, noms, couleurs), "couleurs": len(filaments),
                             "temps_s": ts, "grammes": round(grammes, 1), "cout_eur": round(max(cout, 0), 2),
                             "cout_piece_eur": round(max(cout, 0) / max(len(r["places"]), 1), 3)})
        return {"machine": {"modele": modele, "nom": nom_machine, "id": imp["id"] if imp else None,
                            "plateau_mm": vol[:2], "ams": bool(imp and imp.get("ams"))},
                "qualite": d.qualite, "espacement": d.espacement, "bordure": d.bordure, "plateaux": plateaux,
                "total": {"pieces": sum(p.get("pieces", 0) for p in plateaux),
                          "temps_s": sum(p.get("temps_s", 0) for p in plateaux),
                          "cout_eur": round(sum(p.get("cout_eur", 0) for p in plateaux), 2)}}

    @app.post("/api/plateau/calculer", dependencies=garde)
    def plateau_calculer(d: Plateau):
        return appel(lambda: calculer(d))

    @app.post("/api/plateau/exporter", dependencies=garde)
    def plateau_exporter(d: Plateau):
        def go():
            import trimesh
            from atelier.impression import trancheurs as T
            from atelier.noyau.c3d import transformer
            r = calculer(d)
            lid = uuid.uuid4().hex[:12]
            dos = sortie / lid
            dos.mkdir(parents=True, exist_ok=True)
            fichiers = []
            for p in r["plateaux"]:
                if p.get("trop_grand"):
                    continue
                fil = {}
                places = []
                with ctx.cao:
                    for o in p["objets"]:
                        m = transformer(charger(Obj(fichier=o["fichier"])), o["matrice"])
                        fil.setdefault(o["bobine"], len(fil) + 1)
                        places.append((m, min(fil[o["bobine"]], 4), o["nom"].replace('"', "")))
                    T.ecrire_3mf(places, dos / f"plateau_{p['numero']}.3mf")
                    trimesh.util.concatenate([m for m, _, _ in places]).export(dos / f"plateau_{p['numero']}.stl")
                fichiers += [f"plateau_{p['numero']}.3mf", f"plateau_{p['numero']}.stl"]
            r["export"] = {"id": lid, "dossier": str(dos), "fichiers": fichiers}
            return r
        return appel(go)

    @app.get("/api/plateau/fichier/{lid}/{nom}", dependencies=garde)
    def plateau_fichier(lid: str, nom: str):
        if not re.fullmatch(r"[0-9a-f]{12}", lid) or not re.fullmatch(r"plateau_\d+\.(3mf|stl)", nom):
            raise HTTPException(400, "nom invalide")
        f = sortie / lid / nom
        if not f.exists():
            raise HTTPException(404, "introuvable")
        return FileResponse(f, filename=nom)
