"""Extension IMPRIMER CES PIECES : clic droit "Imprimer..." (Creation 3D, Projets, galerie Impression).

    GET  /api/imprimer/infos                  trancheurs detectes, profils officiels, raisons d'echec, fonctions
    POST /api/imprimer/analyser               {objets | projet, fonction, indices} -> machines compatibles + 4 qualites
    POST /api/imprimer/trancher               {objets | projet, imprimante, qualite, fonction, reglages, bobines} -> job
    POST /api/imprimer/compatibles            {fichiers: [{job, fichier}]} -> machines compatibles (galerie, deja tranches)
    POST /api/imprimer/retour                 {id, reussie, raison, note, temps_reel_min} : retour en un clic
    GET  /api/imprimer/retours                impressions a noter (ce poste) + compteurs par machine (tous postes)
    POST /api/imprimer/profils/telecharger    profils officiels Bambu Studio / OrcaSlicer (GitHub, a la demande)

Le lancement reste le parcours existant (/api/impression/preparer -> jeton -> /api/impression/lancer + plateau_vide) :
cette extension ne parle JAMAIS a une imprimante, sauf la lecture d'etat d'une imprimante dont l'utilisateur a active la
connexion (meme regle que le bouton « Tester »). Chaque lancement reussi est enregistre dans la collecte (via
Service.apres_lancement), partagee entre postes par la synchro (data/bases/reglages_impression/<poste>.json).
"""
from __future__ import annotations

import gzip
import json
import os
import re
import threading
import time

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from server.ext.impression import locale


class Objet(BaseModel):
    fichier: str
    matrice: list[float] | None = None
    trou: bool = False
    bobine: str = ""
    nom: str = ""


class Demande(BaseModel):
    objets: list[Objet] = []
    projet: str | None = None
    fonction: str = "deco"
    indices: dict | None = None
    imprimante: str | None = None
    qualite: str = "standard"
    reglages: dict | None = None            # surcharges de l'utilisateur (bornees)
    bobines: dict | None = None             # nom d'objet ou index -> id de bobine (couleur choisie dans le stock)


class Retour(BaseModel):
    id: str
    reussie: bool
    raison: str | None = None
    note: int | None = None
    temps_reel_min: float | None = None


def monter(app, ctx):
    from atelier.impression import collecte as C, imprimantes as reg, modele_reglages as MR, profils_officiels as PO
    from atelier.impression import reglages as R, trancheurs as T
    from atelier.impression.service import Refuse

    svc = ctx.impression
    garde = [Depends(locale)]
    c3d_dir = ctx.ICI / "sortie" / "c3d"
    bases_c3d = ctx.DATA / "bases" / "c3d"

    def partager():
        if os.environ.get("SHW_SYNCHRO", "1") != "0":
            from atelier.noyau import synchro
            synchro.planifier(5.0)

    col = C.Collecte(ctx.DATA / "bases" / "reglages_impression", apres_ecriture=partager)
    ctx.collecte = col
    attente: dict = {}                      # (job, fichier) -> dossier de reglages a enregistrer au lancement
    verrou = threading.Lock()

    # ------------------------------------------------------------ pieces
    def charger(o: Objet):
        import trimesh
        from atelier.noyau.c3d import transformer
        if not re.fullmatch(r"[0-9a-f]{12}", o.fichier or ""):
            raise HTTPException(400, "fichier invalide")
        f = c3d_dir / f"{o.fichier}.ply"
        if not f.exists():
            f = c3d_dir / f"{o.fichier}.stl"
        if not f.exists():
            gz = bases_c3d / f"{o.fichier}.stl.gz"          # maillage recu d'un autre poste par la synchro
            if not gz.exists():
                raise HTTPException(404, f"pièce introuvable : {o.nom or o.fichier}")
            c3d_dir.mkdir(parents=True, exist_ok=True)
            f = c3d_dir / f"{o.fichier}.stl"
            f.write_bytes(gzip.decompress(gz.read_bytes()))
        return transformer(trimesh.load(f, force="mesh", process=False), o.matrice)

    def objets_de(d: Demande) -> list[Objet]:
        if d.projet:
            if not re.fullmatch(r"[0-9a-f]{12}", d.projet):
                raise HTTPException(400, "projet invalide")
            f = ctx.DATA / "projets" / f"{d.projet}.json"
            if not f.exists():
                raise HTTPException(404, "projet introuvable")
            p = json.loads(f.read_text(encoding="utf8"))
            objs = (p.get("donnees") or {}).get("objets") if isinstance(p.get("donnees"), dict) else None
            if not objs:
                raise HTTPException(409, f"le projet « {p.get('nom')} » ({p.get('type')}) n'a pas de pièces 3D "
                                         "enregistrées : ouvre-le et imprime depuis son onglet")
            return [Objet(**{k: x.get(k) for k in ("fichier", "matrice", "trou", "bobine", "nom") if x.get(k) is not None})
                    for x in objs if x.get("fichier")]
        return list(d.objets)

    def pieces(d: Demande):
        import trimesh
        objs = [o for o in objets_de(d) if not o.trou]
        if not objs:
            raise HTTPException(400, "aucune pièce à imprimer (les perçages ne s'impriment pas)")
        ms = [charger(o) for o in objs]
        tout = trimesh.util.concatenate(ms)
        return objs, ms, tout

    def stock():
        e = ctx.lire()
        return {b["id"]: b for b in e.get("bobines", [])}, e.get("couts", {})

    # ------------------------------------------------------------ compatibilite
    def machines(dims, matieres: list, nb_couleurs: int, fichiers=None):
        det = T.detecter()
        out = []
        for imp in svc.liste():
            m = reg.MODELES.get(imp.get("modele"), {})
            raisons, avert = [], []
            vol = m.get("volume_mm", [0, 0, 0])
            if dims:
                xy, vxy = sorted(dims[:2]), sorted(vol[:2])
                if xy[0] > vxy[0] - 6 or xy[1] > vxy[1] - 6 or dims[2] > vol[2]:
                    raisons.append(f"trop grand : {dims[0]:.0f}×{dims[1]:.0f}×{dims[2]:.0f} mm pour un volume de "
                                   f"{vol[0]}×{vol[1]}×{vol[2]} mm")
            ch = m.get("changeur")
            if nb_couleurs > 1:
                if not ch or not imp.get("ams"):
                    raisons.append(f"{nb_couleurs} couleurs : changeur de filament (AMS) requis")
                elif nb_couleurs > ch["emplacements"]:
                    raisons.append(f"{nb_couleurs} couleurs pour {ch['emplacements']} emplacements AMS")
            for mat in set(matieres):
                if mat in (m.get("matieres_deconseillees") or {}):
                    avert.append(f"{mat} déconseillé : {m['matieres_deconseillees'][mat]}")
                if nb_couleurs > 1 and ch and mat in ch.get("matieres_exclues", {}):
                    raisons.append(f"{mat} dans l'AMS : {ch['matieres_exclues'][mat]}")
            if fichiers is None:
                t = T.choisir(imp["modele"], det)
                if not t["nom"]:
                    raisons.append(t["note"])
                elif t["note"]:
                    avert.append(t["note"])
            else:
                from atelier.impression import controle
                for f in fichiers:
                    try:
                        c = controle.controler(svc.chemin_fichier(f["job"], f["fichier"]), imp["modele"], 1)
                        raisons += [f"{f['fichier']} : {p}" for p in c["problemes"] if "imprimante" not in p]
                    except Exception as e:
                        raisons.append(f"{f.get('fichier')} : {getattr(e, 'message', e)}")
            etat = {"disponibilite": "connexion coupée", "phrase": "connexion coupée (active-la dans sa fiche)"}
            if imp.get("connexion_active"):
                try:
                    e = svc.etat(imp["id"])
                    etat = {"disponibilite": e.get("disponibilite") if (e.get("liaison") or {}).get("ok") else "injoignable",
                            "phrase": e.get("phrase") or (e.get("liaison") or {}).get("message"),
                            "progression": e.get("progression")}
                except Exception as e:
                    etat = {"disponibilite": "injoignable", "phrase": str(getattr(e, "message", e))}
            out.append({"imprimante": imp, "modele": m.get("nom", imp.get("modele")), "compatible": not raisons,
                        "raisons": raisons, "avertissements": avert, "etat": etat,
                        "disponible": etat["disponibilite"] == "libre", "ams": bool(ch and imp.get("ams"))})
        out.sort(key=lambda x: (not x["compatible"], not x["disponible"]))
        return out

    def matieres_de(objs, bob, choix=None):
        mats, couleurs = [], []
        for i, o in enumerate(objs):
            bid = (choix or {}).get(o.nom) or (choix or {}).get(str(i)) or o.bobine
            b = bob.get(bid) or next(iter(bob.values()), {"id": "", "matiere": "PLA", "couleur": "#888"})
            mats.append(b.get("matiere", "PLA"))
            couleurs.append(b.get("id"))
        return mats, couleurs

    def qualites(traits, d: Demande, modele_id: str | None, matiere: str, prix_kg: float, couts: dict):
        imps = col.tout()
        mdl = MR.pour_machine(modele_id, imps) if modele_id else None
        q = R.quatre_qualites(traits, d.indices, d.fonction, matiere, {"id": modele_id} if modele_id else None,
                              prix_kg, couts, mdl)
        return q, ({"actif": mdl.actif, "raison": mdl.raison, "n": mdl.n, "seuil": mdl.seuil, "moteur": MR.MOTEUR}
                   if mdl else None)

    def appel(fn):
        try:
            return ctx.pur(fn())
        except Refuse as e:
            raise HTTPException(e.statut, e.message)
        except (ValueError, LookupError, RuntimeError) as e:
            raise HTTPException(400, str(e))

    # ------------------------------------------------------------ routes
    @app.get("/api/imprimer/infos", dependencies=garde)
    def infos():
        return ctx.pur({"trancheurs": T.detecter(), "profils": PO.etat(), "raisons": C.RAISONS,
                        "fonctions": R.FONCTIONS, "qualites": {k: {"nom": v["nom"], "couche_mm": v["couche_mm"],
                                                                     "points_forts": v["points_forts"]}
                                                                 for k, v in R.QUALITES.items()},
                        "bornes": R.BORNES, "seuil_modele": MR.SEUIL, "moteur": MR.MOTEUR})

    @app.post("/api/imprimer/analyser", dependencies=garde)
    def analyser(d: Demande):
        def go():
            if d.fonction not in R.FONCTIONS:
                raise ValueError(f"fonction inconnue : {d.fonction}")
            with ctx.cao:
                objs, ms, tout = pieces(d)
                traits = R.mesurer(tout)
            bob, couts = stock()
            mats, cols = matieres_de(objs, bob, d.bobines)
            n_coul = len(set(cols))
            mach = machines(traits["dimensions_mm"], mats, n_coul)
            choisie = next((x for x in mach if x["imprimante"]["id"] == d.imprimante), None) \
                or next((x for x in mach if x["compatible"]), None)
            mid = choisie["imprimante"]["modele"] if choisie else None
            b0 = bob.get(cols[0], {}) if cols else {}
            q, mdl = qualites(traits, d, mid, mats[0], float(b0.get("prix_kg", 20.0)), couts)
            stock_l = [{"id": b["id"], "nom": b.get("nom"), "matiere": b.get("matiere"), "couleur": b.get("couleur"),
                        "restant_g": b.get("restant_g")} for b in bob.values()]
            return {"pieces": [{"index": i, "nom": o.nom or f"pièce {i + 1}", "bobine": cols[i]} for i, o in enumerate(objs)],
                    "traits": traits, "machines": mach, "imprimante": choisie["imprimante"]["id"] if choisie else None,
                    "qualites": q, "modele": mdl, "stock": stock_l, "couleurs": n_coul}
        return appel(go)

    def _trancher(j, d: Demande):
        imp = reg.trouver(svc._etat(), d.imprimante)
        objs, ms, tout = pieces(d)
        traits = R.mesurer(tout)
        bob, couts = stock()
        mats, cols = matieres_de(objs, bob, d.bobines)
        q, _ = qualites(traits, d, imp["modele"], mats[0], float(bob.get(cols[0], {}).get("prix_kg", 20.0)), couts)
        if d.qualite not in q:
            raise ValueError("qualité inconnue")
        choix = q[d.qualite]
        r = dict(choix["reglages"])
        if d.reglages:                                       # surcharges de l'utilisateur, toujours bornees
            r.update({k: v for k, v in d.reglages.items() if k in R.BORNES or k in ("lissage", "premiere_couche_lente")})
            r = R.borner(r)
        # placement : l'ensemble pose a Z = 0, centre sur le plateau de la machine
        vol = reg.MODELES[imp["modele"]]["volume_mm"]
        lo, hi = tout.bounds
        dx, dy = vol[0] / 2 - (lo[0] + hi[0]) / 2, vol[1] / 2 - (lo[1] + hi[1]) / 2
        filaments = {c: i + 1 for i, c in enumerate(dict.fromkeys(cols))}
        places = []
        for o, m, c in zip(objs, ms, cols):
            m = m.copy()
            m.apply_translation([dx, dy, -lo[2]])
            places.append((m, filaments[c], (o.nom or "piece").replace('"', "")))
        j["log"].append(f"{len(places)} pièce(s), qualité {choix['nom']}, {len(filaments)} filament(s)")
        dossier = ctx.JOBS_DIR / j["id"]
        b0 = bob.get(cols[0], {})
        res = T.trancher(imp["modele"], r, places, dossier, [bob.get(c, {}).get("matiere", "PLA") for c in filaments],
                         tuple(b0.get("temp", ())) or None)
        st = res.get("stats") or {}
        meta = {"matiere": mats[0], "couleur": b0.get("couleur"), "bobine": cols[0], "qualite": d.qualite,
                "reglages": r, "trancheur": res["trancheur"]}
        (dossier / (res["fichier"] + ".meta.json")).write_text(json.dumps(meta), encoding="utf8")
        with verrou:
            attente[(j["id"], res["fichier"])] = {"modele": imp["modele"], "qualite": d.qualite, "reglages": r,
                                                   "traits": traits, "estimation": choix["estimation"],
                                                   "fonction": d.fonction, "source": choix["source"],
                                                   "temps_tranche_s": st.get("temps_s"), "date": time.time()}
        return {"job": j["id"], "fichier": res["fichier"], "trancheur": res["trancheur"], "note": res.get("note"),
                "stats": st, "estimation": choix["estimation"], "reglages": r, "imprimante": imp["id"]}

    @app.post("/api/imprimer/trancher", dependencies=garde)
    def trancher(d: Demande):
        if not d.imprimante:
            raise HTTPException(400, "choisis une imprimante")
        if d.qualite not in R.QUALITES:
            raise HTTPException(400, "qualité inconnue")
        try:
            reg.trouver(svc._etat(), d.imprimante)
        except LookupError:
            raise HTTPException(404, "imprimante inconnue")
        return {"job": ctx.job(_trancher, d)}

    def apres_lancement(imp, job, fichier, reponse):
        with verrou:
            a = attente.pop((job, fichier), None)
        if a is None:                                        # fichier tranche ailleurs : on garde au moins la trace
            meta = {}
            try:
                meta = json.loads((ctx.JOBS_DIR / str(job) / (fichier + ".meta.json")).read_text(encoding="utf8"))
            except Exception:
                pass
            a = {"modele": imp.get("modele"), "qualite": meta.get("qualite", "?"), "reglages": meta.get("reglages") or {},
                 "traits": {}, "estimation": {}, "source": "fichier"}
        col.enregistrer(modele=a["modele"], imprimante=imp.get("id"), qualite=a["qualite"], reglages=a["reglages"],
                        traits=a["traits"], estimation=a["estimation"], fichier=fichier, fonction=a.get("fonction", "deco"),
                        source=a.get("source", "regles"), temps_tranche_s=a.get("temps_tranche_s"))

    svc.apres_lancement.append(apres_lancement)

    @app.post("/api/imprimer/compatibles", dependencies=garde)
    def compatibles(d: dict):
        fs = [f for f in (d.get("fichiers") or []) if isinstance(f, dict) and f.get("job") and f.get("fichier")]
        if not fs:
            raise HTTPException(400, "aucun fichier")
        return appel(lambda: {"machines": machines(None, [], 1, fichiers=fs)})

    @app.post("/api/imprimer/retour", dependencies=garde)
    def retour(r: Retour):
        return appel(lambda: col.retour(r.id, r.reussie, r.raison, r.note,
                                        int(r.temps_reel_min * 60) if r.temps_reel_min else None))

    @app.get("/api/imprimer/retours", dependencies=garde)
    def retours():
        tout = col.tout()
        par = {}
        for x in tout:
            p = par.setdefault(x.get("modele") or "?", {"lancees": 0, "notees": 0, "reussies": 0})
            p["lancees"] += 1
            if x.get("retour"):
                p["notees"] += 1
                p["reussies"] += 1 if x["retour"]["reussie"] else 0
        return ctx.pur({"a_noter": col.en_attente(), "par_machine": par, "seuil": MR.SEUIL, "raisons": C.RAISONS})

    @app.post("/api/imprimer/profils/telecharger", dependencies=garde)
    def profils_telecharger():
        def go():
            r = PO.telecharger()
            if not r["erreurs"]:
                PO.relever()
            return r
        return appel(go)
