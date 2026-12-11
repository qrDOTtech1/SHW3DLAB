"""Extension ATELIERS (onglet « Atelier ») : trois ateliers, stock par atelier, repartition, dossier d'envoi pour Nico.

    GET  /api/ateliers                              cartes : fiche, machines + etat (lecture), stock resume, travaux
    POST /api/ateliers/{id}                         champs editables d'une fiche (adresse d'expedition...)
    GET  /api/ateliers/{id}/stock                   stock de l'atelier (lecture ; Nico : illimite)
    POST /api/ateliers/repartition                  {commande} -> taches par atelier (prevu pour la boutique)
    GET  /api/ateliers/nico/sources                 pieces / fichiers generes dans 3DLAB qu'on peut envoyer
    POST /api/ateliers/nico/dossier                 {lignes, reference, delai, contact, notes} -> dossier + zip
    GET  /api/ateliers/nico/envois                  suivi manuel (tous les postes)
    POST /api/ateliers/nico/envois/{ref}/etat       {etat: prepare|envoye|recu|fait, note}
    POST /api/ateliers/nico/envois/{ref}/ouvrir     ouvre le dossier dans l'explorateur (poste local)
    GET  /api/ateliers/nico/envois/{ref}/etiquette  etiquette A6 imprimable

Logique : atelier/ateliers/. Aucune route ne contacte une imprimante ni Nico.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse

from server.ext.impression import locale


def monter(app, ctx):
    from atelier.ateliers import envoi as E, modele as M, repartition as RP
    from atelier.impression.collecte import poste_local

    garde = [Depends(locale)]
    DATA = ctx.DATA
    poste = poste_local()
    sortie_nico = Path(os.environ.get("SHW_SORTIE_NICO") or ctx.ICI / "sortie" / "envoi_nico")   # variable : tests
    journal = E.Journal(M.dossier(DATA), poste)
    ctx.ateliers = M

    def local():
        return M.atelier_local(DATA)

    def partager():
        if os.environ.get("SHW_SYNCHRO", "1") != "0":
            from atelier.noyau import synchro
            synchro.planifier(5.0)

    def migrer_publier():
        """Migration des bobines (sans perte) puis publication du stock de l'atelier du poste."""
        with ctx.verrou:
            d = ctx.lire()
            chg = M.migrer_bobines(d, local())
            chg = M.importer_depot(DATA, d, local()) or chg   # bobines deposees pour cet atelier par l'autre poste
            if chg:
                ctx.ecrire(d)
        if M.publier_stock(DATA, d, local(), poste):
            partager()
        return d

    try:
        migrer_publier()
    except Exception:
        pass

    def appel(fn):
        try:
            return ctx.pur(fn())
        except KeyError as e:
            raise HTTPException(404, str(e.args[0]) if e.args else "introuvable")
        except (ValueError, LookupError) as e:
            raise HTTPException(400, str(e))

    # ------------------------------------------------------------ cartes
    def vue_file():
        fp = getattr(ctx, "file_partagee", None)
        try:
            return fp.vue() if fp else {"machines": [], "attente": [], "en_cours": []}
        except Exception:
            return {"machines": [], "attente": [], "en_cours": []}

    @app.get("/api/ateliers", dependencies=garde)
    def ateliers():
        def go():
            d = migrer_publier()
            loc = local()
            v = vue_file()
            postes = {s.get("poste"): a for a, s in M.stocks(DATA).items() if s.get("poste")}
            postes[poste] = loc
            envois = journal.tous()
            out = []
            for f in M.fiches(DATA):
                a = f["id"]
                if a == M.NICO:
                    machines = [{"id": m["id"], "nom": m["nom"], "capacite": M.CAPACITES.get(m["capacite"], m["capacite"]),
                                 "formats": m.get("formats") or [], "etat": "déclarée à la main (aucune connexion)"}
                                for m in f.get("machines_manuelles") or []]
                    travaux = {"attente": [e for e in envois if e.get("etat") in ("prepare", "envoye")],
                               "en_cours": [e for e in envois if e.get("etat") == "recu"]}
                else:
                    pub = [m for m in v.get("machines") or [] if postes.get(m.get("poste")) == a]
                    if a == loc:
                        connues = {m["id"]: m for m in pub if m.get("poste") == poste}
                        machines = [{"id": i.get("id"), "nom": i.get("nom"), "modele": i.get("modele"), "ams": bool(i.get("ams")),
                                     "etat": (connues.get(i.get("id")) or {}).get("phrase") or
                                             (connues.get(i.get("id")) or {}).get("disponibilite") or "état non publié"}
                                    for i in d.get("imprimantes") or [] if isinstance(i, dict) and (i.get("atelier") or loc) == loc]
                    else:
                        machines = [{"id": m.get("id"), "nom": m.get("nom"), "modele": m.get("modele"), "ams": bool(m.get("ams")),
                                     "etat": (m.get("phrase") or m.get("disponibilite") or "?") + (" (ancien)" if m.get("perimee") else "")}
                                    for m in pub]
                        if not machines:
                            machines = [{"id": m.get("id"), "nom": m.get("nom"), "modele": m.get("modele"),
                                         "etat": "état non publié"} for m in (M.stocks(DATA).get(a) or {}).get("machines") or []]
                    ids = {m["id"] for m in machines}
                    travaux = {"attente": [p for p in v.get("attente") or [] if (p.get("proposition") or {}).get("machine") in ids],
                               "en_cours": [p for p in v.get("en_cours") or [] if (p.get("prise") or {}).get("machine") in ids]}
                st = M.stock_atelier(DATA, a, d, loc)
                out.append({**f, "capacites_noms": [M.CAPACITES.get(c, c) for c in f.get("capacites") or []],
                            "machines": machines, "stock": st, "local": a == loc,
                            "travaux": {k: [{"nom": x.get("nom") or x.get("reference"), "quantite": x.get("quantite"),
                                             "etat": x.get("etat") or (x.get("prise") or {}).get("etat") or "attente"}
                                            for x in l][:20] for k, l in travaux.items()}})
            return {"local": loc, "poste": poste, "ateliers": out, "capacites": M.CAPACITES,
                    "attente_sans_machine": len([p for p in v.get("attente") or [] if not p.get("proposition")])}
        return appel(go)

    @app.post("/api/ateliers/repartition", dependencies=garde)
    def repartition(p: dict):
        def go():
            d = ctx.lire()
            loc = local()
            st = {a: M.stock_atelier(DATA, a, d, loc) for a in M.ORDRE}
            return RP.proposer(p.get("commande") or p, M.fiches(DATA), st)
        return appel(go)

    # ------------------------------------------------------------ Nico : dossier d'envoi
    c3d_dir = ctx.ICI / "sortie" / "c3d"
    bases_c3d = DATA / "bases" / "c3d"

    @app.get("/api/ateliers/nico/sources", dependencies=garde)
    def sources():
        def go():
            out, vus = [], set()
            pj = DATA / "projets"
            fs = sorted(pj.glob("*.json"), key=lambda f: -f.stat().st_mtime) if pj.exists() else []
            for f in fs[:200]:
                try:
                    p = json.loads(f.read_text(encoding="utf8"))
                except (OSError, ValueError):
                    continue
                objs = (p.get("donnees") or {}).get("objets") if isinstance(p.get("donnees"), dict) else None
                for o in objs or []:
                    fid = o.get("fichier") if isinstance(o, dict) else None
                    if not fid or o.get("trou") or not re.fullmatch(r"[0-9a-f]{12}", str(fid)) or fid in vus:
                        continue
                    vus.add(fid)
                    out.append({"id": f"c3d:{fid}", "nom": o.get("nom") or o.get("type") or fid, "projet": p.get("nom"),
                                "type": "Création 3D"})
            jd = ctx.JOBS_DIR
            if jd.exists():
                fichiers = [f for f in jd.glob("*/*") if f.suffix.lower() in (".stl", ".3mf")]
                from atelier.impression import references as REF
                for f in sorted(fichiers, key=lambda f: -f.stat().st_mtime)[:200]:
                    mj = REF.lire_job(f.parent)              # reference + client de la piece (deja attribues)
                    ref = mj.get("reference") or ""
                    out.append({"id": f"job:{f.parent.name}/{f.name}", "nom": f"{ref} {f.stem}".strip(),
                                "projet": REF.nom_lisible(mj) if ref else f.parent.name, "reference": ref,
                                "client": " · ".join(x for x in (mj.get("client"), mj.get("entreprise")) if x),
                                "type": "Plateau / fichier généré"})
            return {"sources": out, "machines": [m for m in M.fiche(DATA, M.NICO).get("machines_manuelles") or []],
                    "capacites": M.CAPACITES}
        return appel(go)

    def chemin_source(sid: str):
        if sid.startswith("c3d:"):
            fid = sid[4:]
            if not re.fullmatch(r"[0-9a-f]{12}", fid):
                raise ValueError("pièce invalide")
            for e in (".stl", ".ply"):
                if (c3d_dir / f"{fid}{e}").exists():
                    return c3d_dir / f"{fid}{e}"
            gz = bases_c3d / f"{fid}.stl.gz"
            if gz.exists():
                c3d_dir.mkdir(parents=True, exist_ok=True)
                f = c3d_dir / f"{fid}.stl"
                f.write_bytes(gzip.decompress(gz.read_bytes()))
                return f
            raise LookupError(f"pièce introuvable : {fid}")
        if sid.startswith("job:"):
            m = re.fullmatch(r"job:([A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+)", sid)
            if not m or ".." in sid:
                raise ValueError("fichier invalide")
            f = ctx.JOBS_DIR / m[1] / m[2]
            if not f.exists() or f.suffix.lower() not in (".stl", ".3mf", ".ply"):
                raise LookupError("fichier introuvable")
            return f
        raise ValueError("source inconnue")

    @app.post("/api/ateliers/nico/dossier", dependencies=garde)
    def dossier(p: dict):
        def go():
            lignes = []
            for x in p.get("lignes") or []:
                if not isinstance(x, dict):
                    continue
                ch = chemin_source(str(x.get("source") or ""))
                plus = {}
                if str(x.get("source") or "").startswith("job:"):        # reference + client suivent la piece chez Nico
                    from atelier.impression import references as REF
                    mj = REF.lire_job(ch.parent)
                    plus = {"reference": mj.get("reference") or "",
                            "client": " · ".join(v for v in (mj.get("client"), mj.get("entreprise")) if v)}
                lignes.append({**plus, **x, "chemin": ch})
            loc = local()
            exp = M.fiche(DATA, loc)
            res = E.generer(sortie_nico, lignes, exp, M.fiche(DATA, M.NICO), p.get("reference"),
                            str(p.get("delai") or ""), str(p.get("contact") or ""), str(p.get("notes") or ""))
            res["envoi"] = journal.ajouter(res, exp.get("responsable") or "")
            partager()
            return res
        return appel(go)

    @app.get("/api/ateliers/nico/envois", dependencies=garde)
    def envois():
        return appel(lambda: {"envois": journal.tous(), "etats": E.LIBELLES})

    @app.post("/api/ateliers/nico/envois/{ref}/etat", dependencies=garde)
    def envoi_etat(ref: str, p: dict):
        def go():
            e = journal.changer(ref, str(p.get("etat") or ""), M.fiche(DATA, local()).get("responsable") or "",
                                str(p.get("note") or ""))
            partager()
            return e
        return appel(go)

    def mon_envoi(ref: str):
        e = next((x for x in journal.tous() if x.get("reference") == ref and x.get("a_moi")), None)
        if not e:
            raise HTTPException(404, "dossier préparé sur un autre poste (ou introuvable)")
        return e

    @app.post("/api/ateliers/nico/envois/{ref}/ouvrir", dependencies=garde)
    def envoi_ouvrir(ref: str):
        e = mon_envoi(ref)
        dos = sortie_nico / E.nom_sur(ref)
        if not dos.exists():
            raise HTTPException(404, "dossier absent")
        if os.name == "nt" and os.environ.get("SHW_PAS_OUVRIR") != "1":
            subprocess.Popen(["explorer", str(dos)])
        return {"ok": True, "dossier": str(dos), "reference": e["reference"]}

    @app.get("/api/ateliers/nico/envois/{ref}/etiquette", dependencies=garde)
    def envoi_etiquette(ref: str):
        mon_envoi(ref)
        f = sortie_nico / E.nom_sur(ref) / "etiquette.html"
        if not f.exists():
            raise HTTPException(404, "étiquette absente")
        return FileResponse(f, media_type="text/html")

    # ------------------------------------------------------------ stock de l'atelier (seul endroit de gestion)
    from atelier.ateliers import stock as ST

    def seuil_fin(d):
        try:
            from atelier.rentabilite import modele as rmod
            return rmod.hyp(rmod.normaliser(d.get("rentabilite")), "seuil_fin_bobine_g", ST.SEUIL_PRESQUE_VIDE) or ST.SEUIL_PRESQUE_VIDE
        except Exception:
            return ST.SEUIL_PRESQUE_VIDE

    def modif_stock(fn):
        def go():
            with ctx.verrou:
                d = ctx.lire()
                try:
                    r = fn(d)
                except PermissionError as e:
                    raise HTTPException(403, str(e))
                ctx.ecrire(d)
            if M.publier_stock(DATA, d, local(), poste):
                partager()
            return r
        return appel(go)

    @app.get("/api/ateliers/stock", dependencies=garde)
    def stock_local():
        def go():
            d = migrer_publier()
            return {**ST.vue(d, local(), seuil_fin(d)), "matieres": ST.matieres(d)}
        return appel(go)

    @app.post("/api/ateliers/stock/ajouter", dependencies=garde)
    def stock_ajouter(p: dict):
        return modif_stock(lambda d: ST.nouvelle(d, p, local()))

    @app.post("/api/ateliers/stock/{bid}/dupliquer", dependencies=garde)
    def stock_dupliquer(bid: str):
        return modif_stock(lambda d: ST.dupliquer(d, bid, local()))

    @app.post("/api/ateliers/stock/{bid}/vide", dependencies=garde)
    def stock_vide(bid: str):
        return modif_stock(lambda d: ST.marquer_vide(d, bid, local()))

    @app.post("/api/ateliers/stock/{bid}/corriger", dependencies=garde)
    def stock_corriger(bid: str, p: dict):
        return modif_stock(lambda d: ST.corriger_bobine(d, bid, p, local()))

    @app.post("/api/ateliers/matieres", dependencies=garde)
    def matiere_regler(p: dict):
        return modif_stock(lambda d: ST.regler_matiere(d, p, local()))

    @app.post("/api/ateliers/{aid}", dependencies=garde)
    def modifier(aid: str, p: dict):
        def go():
            f = M.modifier_fiche(DATA, aid, p)
            partager()
            return f
        return appel(go)

    @app.get("/api/ateliers/{aid}/stock", dependencies=garde)
    def stock(aid: str):
        def go():
            if aid not in M.DEFAUTS:
                raise KeyError("atelier inconnu")
            return M.stock_atelier(DATA, aid, ctx.lire(), local())
        return appel(go)
