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
    impression: dict | None = None          # indices d'impression du generateur (params._impression), pauses comprises
    lot: str | None = None                  # corps + decor couleur 2 d'un meme objet genere
    role: str | None = None                 # "corps" | "details"
    gen: dict | None = None                 # {"nom": "carte_nfc", "params": {...}} : piece regenerable a une autre couche


class Demande(BaseModel):
    objets: list[Objet] = []
    projet: str | None = None
    fonction: str = "deco"
    indices: dict | None = None
    imprimante: str | None = None
    qualite: str = "standard"
    reglages: dict | None = None            # surcharges de l'utilisateur (bornees)
    bobines: dict | None = None             # nom d'objet ou index -> id de bobine (couleur choisie dans le stock)
    couleurs_hauteur: dict | None = None    # nom d'objet ou index -> id de bobine de la couleur 2 (changement a une hauteur)
    rapide: bool = False                    # fenetre Imprimer : s'ouvrir tout de suite (estimations), vrais chiffres ensuite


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
            return [Objet(**{k: x.get(k) for k in ("fichier", "matrice", "trou", "bobine", "nom") if x.get(k) is not None},
                          **_genere(x.get("params"), x.get("type")))
                    for x in objs if x.get("fichier")]
        return list(d.objets)

    def _genere(params, type_=None) -> dict:
        p = params if isinstance(params, dict) else {}
        gen = {"nom": "carte_nfc", "params": {k: v for k, v in p.items() if not k.startswith("_")}}             if type_ == "gen_carte_nfc" and p else None
        return {"impression": p.get("_impression") if isinstance(p.get("_impression"), dict) else None,
                "lot": p.get("_lot"), "role": p.get("_role"), "gen": gen}

    def regenerer(objs, ms, couche: float):
        """Cartes NFC generees a une autre hauteur de couche que la qualite choisie : on les REGENERE sur la grille de
        cette qualite (logement et pause calés dessus), meme place, meme orientation. -> (objs, ms, nb regenerees)."""
        from atelier.noyau.c3d import transformer
        from atelier.produits import cartes_nfc as cn
        cache, objs2, ms2, n = {}, [], [], 0
        for o, m in zip(objs, ms):
            g = o.gen or {}
            p = g.get("params") if g.get("nom") == "carte_nfc" else None
            if not isinstance(p, dict) or abs(float(p.get("couche", 0.2)) - couche) < 1e-6:
                objs2.append(o); ms2.append(m)
                continue
            cle = json.dumps(p, sort_keys=True, default=str)
            if cle not in cache:
                cache[cle] = cn.generer({**p, "couche": couche, "apercu": False})
            nouv = cache[cle]
            k = 1 if (o.role == "details" and len(nouv) > 1) else 0
            imp = nouv[0].metadata["infos"]["impression"]
            objs2.append(o.model_copy(update={"impression": imp, "gen": {"nom": "carte_nfc",
                                                                         "params": {**p, "couche": couche}}}))
            ms2.append(transformer(nouv[k].copy(), o.matrice))
            n += 1
        return objs2, ms2, n

    def apercu_lancement(choisie, traits, q, qualite):
        """Options de lancement visibles AVANT de trancher (comme le recapitulatif de l'onglet Impression) :
        calibration (decision + raison), ejection (eligibilite d'apres la geometrie), rappels d'entretien."""
        if not choisie:
            return None
        from atelier.impression import calibration as CAL, ejection as EJ
        imp = choisie["imprimante"]
        try:
            imp_full = reg.trouver(svc._etat(), imp["id"])
        except LookupError:
            return None
        m = reg.MODELES.get(imp_full.get("modele"), {})
        vol = m.get("volume_mm") or [220, 220, 250]
        dx, dy, dz = (traits.get("dimensions_mm") or [0, 0, 0])[:3]
        out = {"imprimante": imp["id"], "option": CAL.option_de(m.get("pilote", ""))}
        try:
            est = (q.get(qualite) or {}).get("estimation") or {}
            cal = CAL.decider(svc.journal, imp_full, ctx.DATA, {"surface": round(dx * dy / (vol[0] * vol[1]), 3),
                                                                "duree_s": est.get("temps_s")})
        except Exception as ex:
            cal = {"calibrer": True, "raison": f"Calibration par prudence (décision impossible : {type(ex).__name__})"}
        out["calibration"] = {"calibrer": bool(cal.get("calibrer")), "raison": cal.get("raison"),
                              "compte": cal.get("compte"), "derniere": cal.get("derniere"), "option": out["option"]}
        cote = min(dx, dy) if dx and dy else 0
        raisons = []
        if dz > EJ.HAUTEUR_MAX:
            raisons.append(f"trop haute ({dz:.0f} mm > {EJ.HAUTEUR_MAX:.0f})")
        if cote and dz / cote > EJ.RAPPORT_MAX:
            raisons.append("trop élancée")
        if cote < EJ.COTE_MIN or dx * dy < EJ.SURFACE_MIN:
            raisons.append("trop petite")
        out["ejection"] = {"eligible": not raisons, "raison": " ; ".join(raisons) or "pièce basse et large : éjectable",
                           "consigne": "porte avant ouverte et bac devant" if m.get("pilote") == "creality_k2"
                           else "avant de la machine dégagé et bac",
                           "avertissement": "une pièce restée collée = la suivante s’imprime dessus : teste d’abord en regardant",
                           "note": "confirmé sur le fichier tranché au moment de lancer"}
        try:
            out["entretien"] = svc._entretien(imp_full, m)
        except Exception:
            out["entretien"] = None
        return out

    def arranger(ms):
        """Pieces etalees dans la scene (plus larges que le plateau) : rangement AUTOMATIQUE sur le plateau. Les pieces
        qui se chevauchent en XY (carte + son decor, corps + details) restent un seul bloc, a la meme hauteur relative.
        Si la disposition de la scene tient deja, rien ne bouge. -> (ms, tout, note)."""
        import numpy as np
        import trimesh
        from atelier.noyau.emballage import ranger
        tout = trimesh.util.concatenate(ms)
        vols = [reg.MODELES.get(i.get("modele"), {}).get("volume_mm") for i in svc.liste()]
        vols = [v for v in vols if v] or [[220, 215, 245]]
        W, H = min(v[0] for v in vols) - 6, min(v[1] for v in vols) - 6
        ext = tout.extents
        if sorted(ext[:2]) <= sorted([W, H]) and ext[0] <= max(W, H) and ext[1] <= max(W, H):
            return ms, tout, None
        # groupes : chevauchement des emprises XY (union-find)
        n, par = len(ms), list(range(len(ms)))
        def chef(i):
            while par[i] != i:
                par[i] = par[par[i]]
                i = par[i]
            return i
        bb = [m.bounds for m in ms]
        for i in range(n):
            for k in range(i + 1, n):
                if bb[i][0][0] < bb[k][1][0] and bb[k][0][0] < bb[i][1][0] and bb[i][0][1] < bb[k][1][1] and bb[k][0][1] < bb[i][1][1]:
                    par[chef(i)] = chef(k)
        groupes = {}
        for i in range(n):
            groupes.setdefault(chef(i), []).append(i)
        gl = list(groupes.values())
        gm = [trimesh.util.concatenate([ms[i] for i in g]) for g in gl]
        try:
            poses, _nb = ranger(gm, W, H, 4.0)
        except ValueError as e:
            return ms, tout, f"rangement automatique impossible : {e}"
        if any(p is None or p[0] != 0 for p in poses):
            return ms, tout, f"les pièces ne tiennent pas sur un seul plateau ({len(gl)} bloc(s)) : imprime-les en plusieurs fois"
        out = list(ms)
        for g, gmesh, (_, rot, dx, dy) in zip(gl, gm, poses):
            T = trimesh.transformations.rotation_matrix(np.radians(rot), [0, 0, 1])
            zmin = float(gmesh.bounds[0][2])
            for i in g:
                m = ms[i].copy()
                m.apply_transform(T)
                m.apply_translation([dx, dy, -zmin])
                out[i] = m
        tout = trimesh.util.concatenate(out)
        return out, tout, f"{n} pièce(s) rangée(s) automatiquement sur le plateau ({len(gl)} bloc(s), assemblages gardés)"

    def empilement(objs, ms, cols, z0: float):
        """Couleurs empilees par HAUTEUR (ex : carte noire 0-2,2 mm, decor blanc pose dessus 2,2-2,6 mm) : une machine
        sans changeur les fait par changement MANUEL a chaque hauteur. Rend la liste des changements (z au plateau, de,
        vers, pieces) ou None si deux couleurs partagent une meme couche (impossible sans AMS)."""
        if len(set(cols)) < 2:
            return []
        zones = {}
        if len({c for m, c in zip(ms, cols) if m is not None}) < 2:
            return []
        for o, m, c in zip(objs, ms, cols):
            if m is None:
                continue
            lo, hi = float(m.bounds[0][2]) - z0, float(m.bounds[1][2]) - z0
            z = zones.setdefault(c, [lo, hi, [], []])
            z[0], z[1] = min(z[0], lo), max(z[1], hi)
            z[2].append(o.nom or "pièce")
            z[3] += [float(k.bounds[1][2]) - z0 for k in (m.split(only_watertight=False) or [m])]   # sommet de chaque element
        ordre = sorted(zones.items(), key=lambda kv: kv[1][0])
        if ordre[0][1][0] > 0.05:
            return None
        out = []
        for (ca, za), (cb, zb) in zip(ordre, ordre[1:]):
            if za[1] > zb[0] + 0.05:                         # chevauchement en hauteur
                # decor ENFONCE de quelques dixiemes pour l'accroche (carte NFC : decor 2,0-2,4 sur corps 0-2,2) : on change
                # de couleur au SOMMET du corps, la partie enfoncee sort dans la couleur du corps (invisible, dans la masse)
                ancre = all(h > za[1] + 0.1 for h in zb[3])  # chaque element depasse le corps : aucun n'est noye
                if za[1] - zb[0] <= 0.45 and ancre:
                    out.append({"z_mm": round(za[1], 4), "de_id": ca, "vers_id": cb, "pieces": zb[2]})
                    continue
                return None                                  # deux couleurs sur une meme couche
            out.append({"z_mm": round(zb[0], 4), "de_id": ca, "vers_id": cb, "pieces": zb[2]})
        return out

    def adapter_sans_ams(objs, ms, cols, z0: float):
        """Version SANS AMS d'une piece dont la couleur 2 est en partie INCRUSTEE (gravure remplie, verso) : seuls les
        elements de couleur 2 poses AU-DESSUS du corps (relief) restent en couleur 2 (changement manuel) ; les elements
        incrustes sont retires, la gravure reste en creux dans la couleur du corps. Rend (ms2, notes) ; ms2[i] = None si
        l'objet entier disparait."""
        import trimesh
        if len(set(cols)) < 2:
            return list(ms), []
        bas = {}
        for m, c in zip(ms, cols):
            bas[c] = min(bas.get(c, 9e9), float(m.bounds[0][2]) - z0)
        corps = min(bas, key=bas.get)
        top = max(float(m.bounds[1][2]) - z0 for m, c in zip(ms, cols) if c == corps)
        bx = [m.bounds for m, c in zip(ms, cols) if c == corps]
        bxy = (min(b[0][0] for b in bx), min(b[0][1] for b in bx), max(b[1][0] for b in bx), max(b[1][1] for b in bx))

        def noye(k):                                      # dans l'emprise du corps, sans toucher le plateau, sous son dessus
            (x0, y0, zb), (x1, y1, zh) = k.bounds
            return (float(zb) - z0 > 0.05 and float(zh) - z0 <= top + 0.05 and x0 >= bxy[0] - 0.05
                    and y0 >= bxy[1] - 0.05 and x1 <= bxy[2] + 0.05 and y1 <= bxy[3] + 0.05)
        ms2, notes = [], []
        for o, m, c in zip(objs, ms, cols):
            if c == corps:
                ms2.append(m)
                continue
            comps = m.split(only_watertight=False) or [m]
            relief = [k for k in comps if not noye(k)]      # reliefs ET pieces separees restent (sinon refus)
            n_inc = len(comps) - len(relief)
            if n_inc:
                notes.append(f"« {o.nom or 'pièce'} » : {n_inc} élément(s) incrusté(s) (gravure remplie, verso) imprimé(s) "
                             "en simple gravure creuse, couleur de la carte (une incrustation exige un AMS)")
            ms2.append(trimesh.util.concatenate(relief) if relief else None)
        return ms2, notes

    def pauses_de(objs, ms, z0: float):
        """Pauses des pieces generees, ramenees au plateau (z0 = bas de l'ensemble) et regroupees par couche."""
        from atelier.impression import pauses as PZ
        out = []
        for o, m in zip(objs, ms):
            ps = PZ.de_l_objet(o.impression)
            if not ps or (o.lot and o.role == "details"):    # le decor couleur 2 partage la pause de son corps
                continue
            nom = o.nom or "pièce"
            base = float(m.bounds[0][2]) - z0
            if base > 0.05:
                raise ValueError(f"« {nom} » a une pause programmée mais ne repose pas sur le plateau (elle commence à "
                                 f"z = {base:.2f} mm) : pose-la à plat avant d'imprimer")
            out += PZ.placer(ps, nom, o.matrice, base)
        return PZ.regrouper(out)

    def indices_de(d: Demande, objs) -> dict | None:
        """Indices des generateurs : appliques seulement si TOUTES les pieces en ont (valeurs communes)."""
        if d.indices:
            return d.indices
        imps = [o.impression for o in objs if isinstance(o.impression, dict)]
        if not imps or len(imps) < len(objs):
            return None
        ignore = {"pauses", "changement_couleur_z", "couleurs", "remarques"}
        commun = {k: v for k, v in imps[0].items() if k not in ignore and all(i.get(k) == v for i in imps[1:])}
        rem = " ".join(dict.fromkeys(str(i.get("remarques")) for i in imps if i.get("remarques")))
        return {**commun, **({"remarques": rem} if rem else {})}

    def plan_pauses(pauses, r: dict, modele_id: str | None) -> dict:
        """Couche de chaque pause pour CETTE qualite, et refus si le logement imprime serait trop peu profond."""
        from atelier.impression import pauses as PZ
        h = float(r["couche_mm"])
        h0 = T.premiere_couche(modele_id, h) if modele_id else max(h, 0.2)
        plan, pbs = PZ.planifier(pauses, h0, h)
        return {"pauses": [{"z_mm": p["z_mm"], "couche": p["couche"], "z_couche_mm": p["z_couche"], "type": p["type"],
                            "objet": p["objet"], "message": p["message"], "pieces": p["pieces"]} for p in plan],
                "problemes": pbs, "premiere_couche_mm": h0}

    def proteger_logements(pauses, r: dict) -> dict:
        """Une piece a pastille noyee : jamais de support DANS le logement (seulement ceux qui partent du plateau)."""
        if any(p["type"] == "insertion" for p in pauses) and r.get("supports", "aucun") != "aucun":
            return {**r, "supports_plateau": True}
        return r

    def pieces(d: Demande):
        import trimesh
        objs = [o for o in objets_de(d) if not o.trou]
        if not objs:
            raise HTTPException(400, "aucune pièce à imprimer (les perçages ne s'impriment pas)")
        ms = [charger(o) for o in objs]
        tout = trimesh.util.concatenate(ms)
        return objs, ms, tout

    def stock(iid=None):
        """Stock de l'atelier de la machine visee SEULEMENT (atelier/ateliers/modele.py)."""
        e = ctx.lire()
        from atelier.ateliers import modele as AT
        loc = AT.atelier_local(ctx.DATA)
        return {b["id"]: b for b in AT.stock_pour_machine(e, iid, loc, ctx.DATA)}, e.get("couts", {})

    # ------------------------------------------------------------ compatibilite
    def machines(dims, matieres: list, nb_couleurs: int, fichiers=None, empile=None):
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
                    if empile:                               # couleurs empilees par hauteur : changement manuel guide
                        avert.append(f"{nb_couleurs} couleurs sans AMS : changement de couleur MANUEL guidé à "
                                     + ", ".join(f"z {x['z_mm']:.2f} mm" for x in empile)
                                     + " (la machine s'arrête, tu changes le fil, elle purge et reprend)")
                    else:
                        raisons.append(f"{nb_couleurs} couleurs sur une même couche : changeur de filament (AMS) "
                                       "requis (sans AMS, seules des couleurs empilées par hauteur sont possibles)")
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

    def reel_qualites(q, modele_id, tout, matiere, prix_kg=20.0, couts=None):
        """Remplace l'estimation a priori par le temps et les grammes du VRAI tranchage de chaque qualite (l'estimation
        par debit sous-estimait d'un facteur 3 a 5 les pieces plates : 20 min annoncees, 1 h 50 reelles le 10/12).
        En cas d'echec (pas de trancheur, piece multi-couleur hors Orca...), l'estimation reste, marquee comme telle."""
        import tempfile
        from pathlib import Path
        m = tout.copy()
        lo, hi = m.bounds
        vol = reg.MODELES[modele_id]["volume_mm"]
        m.apply_translation([vol[0] / 2 - (lo[0] + hi[0]) / 2, vol[1] / 2 - (lo[1] + hi[1]) / 2, -lo[2]])
        from concurrent.futures import ThreadPoolExecutor

        def une(k, x, tmp):
                try:
                    res = T.trancher(modele_id, x["reglages"], [(m, 1, "piece")], Path(tmp) / k, [matiere], timeout=120)
                    st = res.get("stats") or {}
                    t = st.get("temps_s")
                    if t:
                        e = x["estimation"]
                        e["temps_s"] = int(t)
                        if st.get("filament_g"):
                            e["grammes"] = round(float(st["filament_g"]), 1)
                        c, h = couts or {}, int(t) / 3600              # meme formule que reglages.estimer, vrais chiffres
                        e["cout_eur"] = round(e["grammes"] / 1000 * prix_kg
                                              + h * float(c.get("puissance_w", 120)) / 1000 * float(c.get("electricite_kwh", 0.25))
                                              + h * (float(c.get("machine_prix", 289)) / float(c.get("machine_vie_h", 3000))
                                                     + float(c.get("buse_eur_h", 0.02))), 2)
                        e["methode"] = "tranchage"
                except Exception as err:
                    x["estimation"]["methode_note"] = f"estimation a priori (tranchage d'essai impossible : {err})"

        # toutes les qualites tranchees EN MEME TEMPS (un processus Orca chacune) : la fenetre s'ouvre en ~1 tranchage
        with tempfile.TemporaryDirectory(prefix="shw_est_") as tmp, ThreadPoolExecutor(max(1, len(q))) as ex:
            for f in [ex.submit(une, k, x, tmp) for k, x in q.items()]:
                f.result()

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
                ms, tout, note_rang = arranger(ms)
                traits = R.mesurer(tout)
                pauses = pauses_de(objs, ms, float(tout.bounds[0][2]))
            d.indices = indices_de(d, objs)
            bob, couts = stock(d.imprimante)
            mats, cols = matieres_de(objs, bob, d.bobines)
            n_coul = len(set(cols))
            emp = empilement(objs, ms, cols, float(tout.bounds[0][2]))
            notes_k2 = []
            if emp is None:                                  # incrustations : version sans AMS (reliefs seulement)
                ms_k2, notes_k2 = adapter_sans_ams(objs, ms, cols, float(tout.bounds[0][2]))
                emp = empilement(objs, ms_k2, cols, float(tout.bounds[0][2]))
            mach = machines(traits["dimensions_mm"], mats, n_coul, empile=emp)
            if emp is not None and notes_k2:
                for x in mach:
                    if not x.get("ams") and x["compatible"]:
                        x["avertissements"] += notes_k2
            choisie = next((x for x in mach if x["imprimante"]["id"] == d.imprimante), None) \
                or next((x for x in mach if x["compatible"]), None)
            mid = choisie["imprimante"]["modele"] if choisie else None
            b0 = bob.get(cols[0], {}) if cols else {}
            pz_coul = []                                     # sans AMS : changements MANUELS aux hauteurs des couleurs
            if emp and choisie and not choisie.get("ams"):
                for x in emp:
                    b1, b2 = bob.get(x["de_id"], {}), bob.get(x["vers_id"], {})
                    pz_coul.append({"z_mm": x["z_mm"], "type": "couleur", "objet": "filament de la couleur suivante",
                                    "message": f"Changement de couleur MANUEL : retire {b1.get('nom', '?')}, insère "
                                               f"{b2.get('nom', '?')}, puis Reprendre (purge et nettoyage automatiques).",
                                    "pieces": list(x["pieces"]), "logements": []})
                pauses = sorted(pauses + pz_coul, key=lambda p: p["z_mm"])
            q, mdl = qualites(traits, d, mid, mats[0], float(b0.get("prix_kg", 20.0)), couts)
            if pauses:                                       # couche de chaque pause et logement assez profond, par qualite
                for k, x in q.items():
                    x["reglages"] = proteger_logements(pauses, x["reglages"])
                    pz = pauses
                    if any(o.gen for o in objs):             # cartes NFC : regenerees sur la grille de CETTE qualite
                        with ctx.cao:
                            o2, m2, n = regenerer(objs, ms, float(x["reglages"]["couche_mm"]))
                        if n:
                            pz = sorted(pauses_de(o2, m2, float(tout.bounds[0][2])) + pz_coul, key=lambda p: p["z_mm"])
                            x["regeneree"] = True
                    pl = plan_pauses(pz, x["reglages"], mid)
                    x["pauses"], x["pause_problemes"] = pl["pauses"], pl["problemes"]
            if mid and not d.rapide:                         # vrais chiffres : un tranchage par qualite (< 1 s pour une
                reel_qualites(q, mid, tout, mats[0], float(b0.get("prix_kg", 20.0)), couts)   # petite piece), pas a priori
            stock_l = [{"id": b["id"], "nom": b.get("nom"), "matiere": b.get("matiere"), "couleur": b.get("couleur"),
                        "restant_g": b.get("restant_g")} for b in bob.values()]
            try:
                lancement = apercu_lancement(choisie, traits, q, d.qualite)
            except Exception:
                lancement = None
            return {"lancement": lancement, "rangement": note_rang,
                    "pieces": [{"index": i, "nom": o.nom or f"pièce {i + 1}", "bobine": cols[i]} for i, o in enumerate(objs)],
                    "traits": traits, "machines": mach, "imprimante": choisie["imprimante"]["id"] if choisie else None,
                    "qualites": q, "modele": mdl, "stock": stock_l, "couleurs": n_coul,
                    "pauses": [{"z_mm": p["z_mm"], "type": p["type"], "objet": p["objet"], "message": p["message"],
                                "pieces": p["pieces"]} for p in pauses]}
        return appel(go)

    def _trancher(j, d: Demande):
        imp = reg.trouver(svc._etat(), d.imprimante)
        objs, ms, tout = pieces(d)
        if d.qualite in R.QUALITES and any(o.gen for o in objs):    # cartes NFC : regenerees a la couche de la qualite
            import trimesh
            couche = float(R.QUALITES[d.qualite]["couche_mm"])
            objs, ms, n = regenerer(objs, ms, couche)
            if n:
                tout = trimesh.util.concatenate(ms)
                j["log"].append(f"{n} pièce(s) NFC régénérée(s) en couches de {couche:.2f} mm (logement et pause calés)")
        ms, tout, note_rang = arranger(ms)
        if note_rang:
            j["log"].append(note_rang)
        traits = R.mesurer(tout)
        pauses = pauses_de(objs, ms, float(tout.bounds[0][2]))
        d.indices = indices_de(d, objs)
        bob, couts = stock(imp["id"])
        mats, cols = matieres_de(objs, bob, d.bobines)
        q, _ = qualites(traits, d, imp["modele"], mats[0], float(bob.get(cols[0], {}).get("prix_kg", 20.0)), couts)
        if d.qualite not in q:
            raise ValueError("qualité inconnue")
        choix = q[d.qualite]
        r = dict(choix["reglages"])
        if d.reglages:                                       # surcharges de l'utilisateur, toujours bornees
            r.update({k: v for k, v in d.reglages.items() if k in R.BORNES or k in ("lissage", "premiere_couche_lente")})
            r = R.borner(r)
        if pauses:
            r = proteger_logements(pauses, r)
            pl = plan_pauses(pauses, r, imp["modele"])
            if pl["problemes"]:
                raise ValueError(f"{choix['nom']} : " + " ; ".join(pl["problemes"]))
            for p in pl["pauses"]:
                j["log"].append(f"Pause avant la couche {p['couche']} (z {p['z_mm']:.2f} mm) : {p['message']}")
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
        # changement de couleur a une hauteur : cycle selon la machine (changement_couleur.py)
        from atelier.impression import changement_couleur as CC, pauses as PZ
        cyc = CC.cycle(imp, reg.MODELES.get(imp["modele"]))
        etat_app = svc._etat()
        decl = [b for b in etat_app.get("bobines", []) if b.get("imprimante") == imp["id"]
                and str(b.get("emplacement") or "").isdigit()]

        def couleur2(i, o, c1):
            ch = d.couleurs_hauteur or {}
            bid = ch.get(o.nom) or ch.get(str(i))
            if not bid and o.lot:                            # decor du meme lot (corps + details)
                bid = next((cols[k] for k, x in enumerate(objs) if x.lot == o.lot and x.role == "details"), None)
            if not bid or bid == c1:
                pool = [b for b in (decl if cyc["mode"] == CC.AUTO else bob.values()) if b.get("id") != c1]
                c1h = bob.get(c1, {}).get("couleur")
                bid = max(pool, key=lambda b: CC.distance(b.get("couleur"), c1h)).get("id") if pool else None
            return bid
        chg_couleur, outils = [], []
        if cyc["mode"] != CC.AUTO and len(filaments) > 1:     # K2 SE : couleurs empilees -> 1 filament + pauses guidees
            emp = empilement(objs, ms, cols, float(tout.bounds[0][2]))
            if emp is None:                                  # incrustations retirees, reliefs gardes en couleur 2
                ms_k2, notes_k2 = adapter_sans_ams(objs, ms, cols, float(tout.bounds[0][2]))
                emp = empilement(objs, ms_k2, cols, float(tout.bounds[0][2]))
                if emp is not None:
                    nouv = []
                    for (_m, f, n), mk in zip(places, ms_k2):
                        if mk is None:
                            continue
                        mk = mk.copy()
                        mk.apply_translation([dx, dy, -lo[2]])
                        nouv.append((mk, f, n))
                    places = nouv
                    keep = [i for i, mk in enumerate(ms_k2) if mk is not None]
                    objs, ms, cols = [objs[i] for i in keep], [ms_k2[i] for i in keep], [cols[i] for i in keep]
                    for n_ in notes_k2:
                        j["log"].append("Adaptation sans AMS : " + n_)
            if emp is None:
                raise ValueError("deux couleurs sur une même couche : impossible sans changeur de filament (AMS). "
                                 "Choisis une seule couleur ou une machine avec AMS.")
            places = [(m, 1, nom) for (m, _f, nom) in places]
            for x in emp:
                b1, b2 = bob.get(x["de_id"], {}), bob.get(x["vers_id"], {})
                pauses.append({"z_mm": x["z_mm"], "type": "couleur", "objet": "filament de la couleur suivante",
                               "message": f"Changement de couleur : retire {b1.get('nom', '?')}, insère "
                                          f"{b2.get('nom', '?')}, puis Reprendre.",
                               "pieces": list(x["pieces"]), "logements": [],
                               "de": {"nom": b1.get("nom"), "couleur": b1.get("couleur")},
                               "vers": {"nom": b2.get("nom"), "couleur": b2.get("couleur")}})
                j["log"].append(f"Changement de couleur MANUEL guidé à z {x['z_mm']:.2f} mm : "
                                f"{b1.get('nom', '?')} → {b2.get('nom', '?')}")
            pauses.sort(key=lambda p: p["z_mm"])
            pl = plan_pauses(pauses, r, imp["modele"])
            if pl["problemes"]:
                raise ValueError(f"{choix['nom']} : " + " ; ".join(pl["problemes"]))
            filaments = {(emp[0]["de_id"] if emp else cols[0]): 1}   # filament de depart = couleur du corps
        if any(p["type"] == "couleur" and not p.get("vers") for p in pauses):
            nouv = []
            for i, (o, c) in enumerate(zip(objs, cols)):
                zc = [p["z_mm"] for p in PZ.de_l_objet(o.impression) if p["type"] == "couleur"]
                if not zc or (o.lot and o.role == "details"):
                    continue
                c2 = couleur2(i, o, c)
                b1, b2 = bob.get(c, {}), bob.get(c2, {})
                for z in zc:
                    chg_couleur.append({"piece": o.nom or f"pièce {i + 1}", "z_objet": z, "de": b1, "vers": b2,
                                        "de_id": c, "vers_id": c2, "index": i})
            if cyc["mode"] == CC.AUTO and chg_couleur:
                for x in chg_couleur:                       # la couleur 2 devient un filament du 3MF
                    if x["vers_id"] and x["vers_id"] not in filaments:
                        filaments[x["vers_id"]] = len(filaments) + 1
                for k in sorted({x["index"] for x in chg_couleur}, reverse=True):
                    m, f1, nom = places[k]
                    xs = [x for x in chg_couleur if x["index"] == k]
                    zs = [x["z_objet"] + float(m.bounds[0][2]) for x in xs]
                    fils = [f1] + [filaments.get(x["vers_id"], f1) for x in xs]
                    parts = CC.decouper_hauteur(m, zs, fils)
                    places[k:k + 1] = [(pm, pf, f"{nom} ({n + 1})", nom) for n, (pm, pf) in enumerate(parts)]
                    outils += fils[1:]                      # filaments VERS lesquels on change : T<n> obligatoires
                    for x, z in zip(xs, zs):
                        j["log"].append(f"Changement de couleur AUTOMATIQUE (AMS) à z {z:.2f} mm sur « {x['piece']} » : "
                                        f"{x['de'].get('nom', '?')} → {x['vers'].get('nom', '?')} (vrai T<n>, pas une pause)")
                pauses = [p for p in pauses if p["type"] != "couleur"]
                pl = plan_pauses(pauses, r, imp["modele"]) if pauses else {"pauses": []}
            else:
                for p in pauses:
                    if p["type"] == "couleur":
                        x = next((x for x in chg_couleur if x["piece"] in p.get("pieces", [])), chg_couleur[0] if chg_couleur else None)
                        if x:
                            p["de"] = {"nom": x["de"].get("nom"), "couleur": x["de"].get("couleur")}
                            p["vers"] = {"nom": x["vers"].get("nom"), "couleur": x["vers"].get("couleur")}
                            p["message"] = f"Changement de couleur : retire {p['de']['nom']}, insère {p['vers']['nom']}, puis Reprendre."
                            j["log"].append(f"Changement de couleur MANUEL guidé : {p['de']['nom']} → {p['vers']['nom']}")
        j["log"].append(f"{len(places)} pièce(s), qualité {choix['nom']}, {len(filaments)} filament(s)")
        dossier = ctx.JOBS_DIR / j["id"]
        b0 = bob.get(next(iter(filaments), cols[0]), {})          # bobine du 1er filament (corps)
        res = T.trancher(imp["modele"], r, places, dossier, [bob.get(c, {}).get("matiere", "PLA") for c in filaments],
                         tuple(b0.get("temp", ())) or None, pauses=pauses or None,
                         outils_attendus=sorted(set(outils)) or None)
        st = res.get("stats") or {}
        if pauses:                                           # relu dans le fichier : les pauses sont la ou on les attend
            prevues = sorted({p["couche"] for p in pl["pauses"]})
            posees = sorted({p["couche"] for p in st.get("pauses") or []})
            if prevues != posees:
                raise RuntimeError(f"pauses attendues avant les couches {prevues}, trouvées avant {posees} dans le "
                                   "fichier tranché : fichier refusé (grille des couches inattendue)")
        meta = {"matiere": mats[0], "couleur": b0.get("couleur"), "bobine": cols[0], "qualite": d.qualite,
                "reglages": r, "trancheur": res["trancheur"], "pauses": st.get("pauses") or [],
                "changement_couleur": {"mode": cyc["mode"], "raison": cyc["raison"],
                                       "filaments": [{"filament": n, "bobine": bid, "nom": bob.get(bid, {}).get("nom"),
                                                      "couleur": bob.get(bid, {}).get("couleur")}
                                                     for bid, n in filaments.items()],
                                       "changements": [{"piece": x["piece"], "z_objet_mm": x["z_objet"],
                                                        "de": x["de"].get("nom"), "vers": x["vers"].get("nom")}
                                                       for x in chg_couleur]},
                # demande d'origine (pieces source) : l'onglet Impression peut proposer « Retrancher en <qualite> »
                "demande": d.model_dump(exclude={"reglages"})}
        try:                       # reference de piece + client (atelier/impression/references.py) : meta, en-tete, nom
            from atelier.impression import references as REF
            g = next((o.gen for o in objs if o.gen), None)
            nom_p = None
            if d.projet:
                try:
                    nom_p = json.loads((ctx.DATA / "projets" / f"{d.projet}.json").read_text(encoding="utf8")).get("nom")
                except (OSError, ValueError):
                    pass
            info = REF.assurer_job(REF.registre(ctx.DATA), dossier, "carte_nfc" if g else "creation",
                                   (g or {}).get("params"), source=f"projet:{d.projet}" if d.projet else "",
                                   perso=None if g else nom_p)
            info["nom"] = REF.nom_lisible(info, d.qualite)
            meta.update(info)
            res["fichier"] = REF.etiqueter(dossier / res["fichier"], info).name
            j["log"].append(f"Référence {info['reference']} : {info['nom']}")
        except Exception as e:
            j["log"].append(f"référence non écrite : {e}")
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

    def _fid_stable(f):
        """Identifiant de piece stable pour un fichier source (meme chemin + meme contenu = meme piece, pas de doublon)."""
        import hashlib
        st = f.stat()
        return hashlib.sha1(f"{f.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:12]

    def plateau_en_objet(dj, p):
        """Plateau assemble d'un ancien travail -> piece de la fenetre Imprimer (bobine, pauses, couleur a la hauteur)."""
        import os as _os
        import trimesh
        f = dj / str(p.get("fichier") or "")
        if not f.is_file():
            return None
        c3d_dir.mkdir(parents=True, exist_ok=True)
        fid = _fid_stable(f)
        if not (c3d_dir / f"{fid}.ply").exists():
            m = trimesh.load(f, force="mesh")
            m.export(c3d_dir / f"{fid}.stl")
            m.export(c3d_dir / f"{fid}.ply")
        nom = f"Plateau {p['id']} · " + " + ".join(p.get("types") or [])
        pz = [{"z_mm": float(x["z_mm"]), "type": x.get("type") or "insertion", "objet": x.get("objet") or "",
               "message": x.get("message") or ""} for x in (p.get("pauses") or []) if x.get("z_mm") is not None]
        imp = {"pauses": pz}
        ch2 = None
        if (p.get("pause") or {}).get("z"):                    # changement de couleur a une hauteur (jeton motif...)
            imp["changement_couleur_z"] = [float(p["pause"]["z"])]
            ch2 = p["pause"].get("bobine")
        return {"objet": {"fichier": fid, "nom": nom, "bobine": p.get("bobine") or "", "impression": imp},
                "couleur2": ch2, "id": p["id"], "nb": p.get("nb"), "tient": p.get("tient", True)}

    @app.post("/api/imprimer/depuis_job", dependencies=garde)
    def depuis_job(d: dict):
        """Plateaux d'un generateur (porte-cles prenom, jetons, keycaps, SHWork, projets) -> pieces pour LA fenetre
        « Imprimer… » (qualites, couleurs, options). Chaque plateau assemble devient une piece, avec sa bobine, ses pauses
        programmees et son changement de couleur a une hauteur. Remplace l'ancien bloc « Plateaux préparés »."""
        import os as _os
        import trimesh
        job = str(d.get("job") or "")
        if not re.fullmatch(r"[0-9a-f]{6,32}", job):
            raise HTTPException(400, "travail invalide")
        dj = ctx.JOBS_DIR / job
        try:
            plats = json.loads((dj / "plateaux.json").read_text(encoding="utf8"))
        except (OSError, ValueError):
            raise HTTPException(404, "aucun plateau pour ce travail : régénère la pièce")
        out = [x for x in (plateau_en_objet(dj, p) for p in plats) if x]
        if not out:
            raise HTTPException(404, "aucun plateau imprimable dans ce travail")
        return {"job": job, "plateaux": out}

    def repli_source(dj, fichier, meta):
        """Fichier tranche sans demande d'origine : plateau d'un ancien generateur (« <plateau>_<qualite>.gcode ») ou
        piece.stl du dossier -> demande retranchable dans la fenetre Imprimer."""
        import os as _os
        import trimesh
        try:
            plats = json.loads((dj / "plateaux.json").read_text(encoding="utf8"))
        except (OSError, ValueError):
            plats = []
        if plats:
            base = re.sub(r"\.gcode(\.3mf)?$", "", fichier)
            # « b1_1_rapide » ou, renomme avec la reference, « Porte-cles-…_SHW-S-0001_b1_1_rapide »
            p = next((x for x in plats if re.search(r"(?:^|_)" + re.escape(str(x.get("id"))) + r"(?:_[a-z]+)?$", base)), None)
            if p is None and len(plats) == 1:
                p = plats[0]
            if p:
                o = plateau_en_objet(dj, p)
                if o:
                    return {"objets": [o["objet"]], **({"couleurs_hauteur": {o["objet"]["nom"]: o["couleur2"]}} if o["couleur2"] else {})}
        st = dj / "piece.stl"
        if st.is_file():
            c3d_dir.mkdir(parents=True, exist_ok=True)
            fid = _fid_stable(st)
            if not (c3d_dir / f"{fid}.ply").exists():
                m = trimesh.load(st, force="mesh")
                m.export(c3d_dir / f"{fid}.stl")
                m.export(c3d_dir / f"{fid}.ply")
            pz = [{"z_mm": float(x.get("z_mm") or x.get("z_couche_mm") or 0), "type": x.get("type") or "insertion",
                   "objet": x.get("objet") or "", "message": x.get("message") or ""}
                  for x in (meta.get("pauses") or []) if (x.get("z_mm") or x.get("z_couche_mm"))]
            return {"objets": [{"fichier": fid, "nom": meta.get("nom") or "pièce", "bobine": meta.get("bobine") or "",
                                "impression": {"pauses": pz}}]}
        return None

    @app.get("/api/imprimer/source", dependencies=garde)
    def source(job: str, fichier: str):
        """Qualite + reglages d'un fichier deja tranche (lecture) et, s'il vient de pieces connues (demande d'origine
        gardee au tranchage), la demande pour le retrancher dans une autre qualite."""
        try:
            f = svc.chemin_fichier(job, fichier)
        except Refuse as e:
            raise HTTPException(e.statut, e.message)
        try:
            meta = json.loads(f.with_name(f.name + ".meta.json").read_text(encoding="utf8"))
        except (OSError, ValueError):
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        q = meta.get("qualite")
        if not q:
            m = re.search(r"_([a-z]+)\.gcode(?:\.3mf)?$", fichier)
            q = m.group(1) if m else None
        dem = meta.get("demande") if isinstance(meta.get("demande"), dict) else None
        if dem:                                           # les pieces source existent-elles encore ?
            fids = [str((o or {}).get("fichier") or "") for o in dem.get("objets") or []]
            if fids and not all((c3d_dir / f"{x}.ply").exists() or (c3d_dir / f"{x}.stl").exists() for x in fids):
                dem = None
            elif not fids and not (dem.get("projet") and (ctx.DATA / "projets" / f"{dem['projet']}.json").exists()):
                dem = None
        if not dem:                                       # ancien fichier : retrouver la piece dans son dossier
            dem = repli_source(f.parent, fichier, meta)
        if dem:
            dem = {k: v for k, v in dem.items() if k not in ("qualite", "imprimante")}
        return {"job": job, "fichier": fichier, "qualite": q, "qualite_nom": (R.QUALITES.get(q) or {}).get("nom") if q else None,
                "reglages": meta.get("reglages") or {}, "trancheur": meta.get("trancheur"), "nom": meta.get("nom"),
                "reference": meta.get("reference"), "pauses": len(meta.get("pauses") or []),
                "imprimante": (meta.get("demande") or {}).get("imprimante"), "demande": dem,
                "retranchable": bool(dem)}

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
