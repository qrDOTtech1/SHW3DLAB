"""PRIX DES PIECES, BOBINES PAR LE POIDS, PHOTO DE FIN : routes du chantier « prix/boutique + bobines + photo ».

    POST /api/piece/chiffrage          {fichiers: [{job, fichier}]} -> cout reel, prix conseille, marge/h par carte
    GET  /api/piece/variantes          ?job&fichier -> couleurs proposables d'apres le stock (machine + emplacement AMS)
    POST /api/piece/boutique           {job, fichier, description?, prix?, variantes?: [ids de bobine]} -> fiche boutique
    GET  /api/bobines/suivi            bobines avec machine, emplacement, poids restant, alerte de rachat
    POST /api/bobines/affecter         {bobine, imprimante|null, emplacement} (une place = une bobine)
    POST /api/bobines/verifier         {imprimante, job, fichier} -> la piece tient-elle dans le reste ?
    GET  /api/impression/suivi         impressions suivies (en cours, finies, deduction, photo)
    GET  /api/impression/suivi/{id}/photo   photo de fin (JPEG)
    GET  /api/impression/photos        {"job/fichier": id} : vignettes de la galerie

Les calculs sont dans atelier/rentabilite/piece.py, atelier/impression/bobines.py et atelier/impression/suivi.py.
Aucune route d'ici n'envoie de commande a une imprimante : la photo est une LECTURE de la camera, faite une fois a la fin
constatee d'une impression lancee par le bouton de l'utilisateur."""
from __future__ import annotations

import json
import re
from datetime import datetime

from fastapi import Depends, HTTPException
from fastapi.responses import Response

from atelier.impression import bobines as B, galerie
from atelier.impression.suivi import Suivi
from atelier.rentabilite import mesures, modele as rmod, piece as P
from server.ext.impression import locale


def monter(app, ctx):
    svc = ctx.impression
    garde = [Depends(locale)]
    cache_f = ctx.DATA / "rentabilite_cache.json"

    def maintenant():
        return datetime.now()

    # ------------------------------------------------------------ rappels du suivi
    def deduire(fiche, facteur):
        with ctx.verrou:
            d = ctx.lire()
            faites = B.deduire(d, fiche.get("besoins") or [], f"{fiche.get('fichier')} ({fiche.get('statut')}, "
                               f"{round(100 * facteur)} %) sur {fiche.get('imprimante_nom')}", fiche["id"], maintenant(),
                               facteur)
            if faites:
                ctx.ecrire(d)
        return faites

    def attacher(fiche):
        col = getattr(ctx, "collecte", None)
        if col and fiche:
            col.attacher_photo(fiche.get("imprimante"), fiche.get("fichier"), fiche["id"], fiche.get("photo"),
                               fiche.get("statut"), fiche.get("debut") or 0)

    suivi = Suivi(ctx.DATA, deduire=deduire, attacher=attacher)
    ctx.suivi = suivi

    def grammes_fichier(job, fichier):
        try:
            f = svc.chemin_fichier(job, fichier)
            i = galerie.infos_fichier(f)
            return i.get("grammes") if i.get("grammes") is not None else galerie._grammes_ary(f), i.get("matiere")
        except Exception:
            return None, None

    def besoins_de(etat, iid, job, fichier, correspondance=None, resume=None):
        g, mat = grammes_fichier(job, fichier)
        if resume and resume.get("poids_g"):
            g = resume["poids_g"]
        return B.besoins(etat, iid, svc.jobs_dir, job, fichier, correspondance=correspondance, grammes_total=g,
                         matiere=mat)

    def controle_preparation(imp, job, fichier, detail, resume):
        d = ctx.lire()
        bes = besoins_de(d, imp["id"], job, fichier, detail, resume)
        suivi.prevoir(imp["id"], job, fichier, bes, (resume or {}).get("pauses"))
        from atelier.ateliers import modele as AT
        loc = AT.atelier_local(ctx.DATA)
        v = B.verifier(d, d.get("rentabilite"), bes, AT.atelier_imprimante(d, imp["id"], loc, ctx.DATA), loc)
        return [("Bobine : " if a["niveau"] != "info" else "Bobine (info) : ") + a["message"] for a in v["alertes"]]

    def apres_lancement(imp, job, fichier, reponse):
        bes = None
        if (imp.get("id"), job, fichier) not in suivi._prevus:
            bes = besoins_de(ctx.lire(), imp.get("id"), job, fichier)
        suivi.lancement(imp, job, fichier, bes)

    svc.controles_preparation.append(controle_preparation)
    svc.apres_lancement.append(apres_lancement)
    svc.apres_etat.append(lambda imp, e, pilote: suivi.observer(imp, e, pilote))

    def _refs(cartes):                          # reference + client + nom lisible (atelier/impression/references.py)
        try:
            from atelier.impression import references as REF
            return REF.completer_cartes(REF.registre(ctx.DATA), svc.jobs_dir, cartes)
        except Exception:
            return cartes

    # ------------------------------------------------------------ prix des pieces
    def cartes_de(cles):
        d = ctx.lire()
        tout = _refs(galerie.lister(svc.jobs_dir, svc.journal.lire(2000), d.get("bobines") or [], 500))
        index = {(c["job"], c["fichier"]): c for c in tout}
        return d, [(k, index.get(k)) for k in cles]

    def mesure_de(d, carte):
        """Travail de l'atelier dont tous les plateaux sont tranches dans la qualite du fichier : la mesure EXACTE du jeu
        complet (meme cache que l'onglet Rentabilite). Sinon : le fichier seul (temps et grammes de son en-tete)."""
        m = re.match(r"^.+_(?P<q>[a-z]+)\.gcode$", carte["fichier"])
        if m:
            desc = mesures.decrire_job(svc.jobs_dir / carte["job"])
            q = (desc or {}).get("qualites", {}).get(m["q"])
            if desc and q and q["complet"] and len(desc["plateaux"]) > 1:
                from server.ext.rentabilite import _CACHE_VERROU
                with _CACHE_VERROU:
                    try:
                        cache = json.loads(cache_f.read_text(encoding="utf8"))
                    except (OSError, ValueError):
                        cache = {}
                    n = len(cache)
                    me = mesures.mesurer_job(svc.jobs_dir, carte["job"], m["q"], d, cache,
                                             imprimante=P.imprimante_pour(d, carte.get("compatibles")))
                    if len(cache) != n:
                        tmp = cache_f.with_suffix(".tmp")
                        tmp.write_text(json.dumps(cache), encoding="utf8")
                        tmp.replace(cache_f)
                return me, f"tous_{m['q']}"
        return P.mesure_carte(carte, svc.jobs_dir, d), carte["fichier"]

    @app.post("/api/piece/chiffrage", dependencies=garde)
    def chiffrage(p: dict):
        fs = [f for f in (p.get("fichiers") or []) if isinstance(f, dict) and f.get("job") and f.get("fichier")][:300]
        d, cartes = cartes_de([(f["job"], f["fichier"]) for f in fs])
        out = {}
        t = maintenant()
        for (job, fichier), c in cartes:
            k = f"{job}/{fichier}"
            if c is None:
                out[k] = {"disponible": False, "message": "fichier introuvable"}
                continue
            try:
                me, cle = mesure_de(d, c)
                out[k] = P.chiffrer(d, d.get("rentabilite"), me, t, job, cle, c.get("nom") or fichier)
                out[k]["portee"] = "jeu complet" if cle != fichier else "fichier"
            except Exception as e:
                out[k] = {"disponible": False, "message": f"{type(e).__name__}: {e}"}
        return ctx.pur(out)

    def une_carte(job, fichier):
        d, [(_, c)] = cartes_de([(job, fichier)])
        if c is None:
            raise HTTPException(404, "fichier introuvable")
        return d, c

    @app.get("/api/piece/variantes", dependencies=garde)
    def variantes(job: str, fichier: str):
        d, c = une_carte(job, fichier)
        me, _ = mesure_de(d, c)
        return ctx.pur({"variantes": P.variantes_couleur(d, me, (me or {}).get("pieces") or 1),
                        "matiere": c.get("matiere"), "couleurs": c.get("couleurs")})

    @app.post("/api/piece/boutique", dependencies=garde)
    def vers_boutique(p: dict):
        job, fichier = str(p.get("job") or ""), str(p.get("fichier") or "")
        with ctx.verrou:
            d, c = une_carte(job, fichier)
            me, cle = mesure_de(d, c)
            rent = rmod.normaliser(d.get("rentabilite"))
            d["rentabilite"] = rent
            toutes = P.variantes_couleur(d, me, (me or {}).get("pieces") or 1)
            choix = p.get("variantes")
            vs = [v for v in toutes if v["disponible"] and (choix is None or v["bobine"] in choix)]
            rendus = [f"/api/impression/vignette/{job}/{fichier}"]
            pid = suivi.photos_par_fichier().get((job, fichier))
            if pid:
                rendus.append(f"/api/impression/suivi/{pid}/photo")
            try:
                r = P.preparer_boutique(rent, d, me, maintenant(), job, cle, c.get("nom") or fichier, rendus=rendus,
                                        variantes=vs, description=str(p.get("description") or ""), prix=p.get("prix"))
            except PermissionError as e:
                raise HTTPException(409, str(e))
            except (ValueError, KeyError) as e:
                raise HTTPException(400, str(e))
            if c.get("reference"):                     # la reference de la piece suit la fiche boutique et le candidat
                extra = {"reference": c["reference"], "client": c.get("client") or "", "entreprise": c.get("entreprise") or ""}
                for x in (r.get("fiche"), (rent.get("candidats") or {}).get(r.get("candidat"))):
                    if isinstance(x, dict):
                        x.update(extra)
                r.update(extra)
            ctx.ecrire(d)
        return ctx.pur(r)

    # ------------------------------------------------------------ bobines
    @app.get("/api/bobines/suivi", dependencies=garde)
    def bobines_suivi():
        d = ctx.lire()
        r = B.etat_bobines(d, d.get("rentabilite"))
        r["imprimantes"] = [{"id": i.get("id"), "nom": i.get("nom"), "modele": i.get("modele"), "ams": bool(i.get("ams"))}
                            for i in d.get("imprimantes") or [] if isinstance(i, dict)]
        return ctx.pur(r)

    @app.post("/api/bobines/affecter", dependencies=garde)
    def bobines_affecter(p: dict):
        with ctx.verrou:
            d = ctx.lire()
            try:
                from atelier.ateliers import modele as AT
                loc = AT.atelier_local(ctx.DATA)
                iid = p.get("imprimante") or None
                b = B.affecter(d, str(p.get("bobine") or ""), iid, p.get("emplacement"),
                               AT.atelier_imprimante(d, iid, loc, ctx.DATA) if iid else None, loc)
            except KeyError as e:
                raise HTTPException(404, str(e.args[0]))
            except ValueError as e:
                raise HTTPException(400, str(e))
            ctx.ecrire(d)
        return ctx.pur(b)

    @app.post("/api/bobines/verifier", dependencies=garde)
    def bobines_verifier(p: dict):
        d = ctx.lire()
        iid = str(p.get("imprimante") or "") or None
        bes = besoins_de(d, iid, str(p.get("job") or ""), str(p.get("fichier") or ""))
        from atelier.ateliers import modele as AT
        loc = AT.atelier_local(ctx.DATA)
        return ctx.pur(B.verifier(d, d.get("rentabilite"), bes, AT.atelier_imprimante(d, iid, loc, ctx.DATA), loc))

    # ------------------------------------------------------------ suivi et photo de fin
    @app.get("/api/impression/suivi", dependencies=garde)
    def suivi_liste(n: int = 50):
        return ctx.pur(suivi.liste(n))

    @app.get("/api/impression/suivi/{fid}/photo", dependencies=garde)
    def suivi_photo(fid: str):
        if not re.fullmatch(r"[0-9a-f]{12}", fid):
            raise HTTPException(400, "identifiant invalide")
        f = suivi.chemin_photo(fid)
        if not f:
            raise HTTPException(404, "pas de photo de fin")
        return Response(f.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})

    @app.get("/api/impression/photos", dependencies=garde)
    def photos():
        return {f"{j}/{f}": i for (j, f), i in suivi.photos_par_fichier().items()}

    # ------------------------------------------------------------ historique (panneau de suivi des impressions)
    def historique_lignes():
        from atelier.ateliers import modele as AT
        from atelier.impression import historique as H
        d = ctx.lire() or {}
        try:
            loc = AT.atelier_local(ctx.DATA)
            noms = {a.get("id"): a.get("nom") or a.get("id") for a in AT.fiches(ctx.DATA) if isinstance(a, dict)}
            ateliers = {}
            for i in d.get("imprimantes") or []:
                if isinstance(i, dict):
                    aid = AT.atelier_imprimante(d, i.get("id"), loc, ctx.DATA)
                    ateliers[i.get("id")] = noms.get(aid) or aid or ""
        except Exception:
            ateliers = {}
        col = getattr(ctx, "collecte", None)
        try:
            cartes = _refs(galerie.lister(svc.jobs_dir, svc.journal.lire(2000), d.get("bobines") or [], 500))
        except Exception:
            cartes = []
        for c in cartes:                          # pauses programmees du fichier (.meta.json) : attente a separer du temps
            try:
                c["pauses_prevues"] = _pauses_fichier(svc.jobs_dir / str(c.get("job")) / f"{c.get('fichier')}.meta.json")
            except Exception:
                pass
        return H, H.construire(svc.journal.lire(2000), suivi._lire(), col.tout() if col else [], cartes, d, ateliers)

    _cache_pauses: dict = {}

    def _pauses_fichier(f):
        try:
            mt = f.stat().st_mtime_ns
        except OSError:
            return None
        if _cache_pauses.get(f, (None,))[0] != mt:
            try:
                n = len([x for x in json.loads(f.read_text(encoding="utf8")).get("pauses") or [] if isinstance(x, dict)])
            except (OSError, ValueError, AttributeError):
                n = None
            _cache_pauses[f] = (mt, n)
        return _cache_pauses[f][1]

    @app.get("/api/impression/historique", dependencies=garde)
    def historique(n: int = 30, depuis: int = 0, machine: str | None = None, atelier: str | None = None,
                   produit: str | None = None, resultat: str | None = None, periode: str | None = None,
                   q: str | None = None, client: str | None = None):
        H, tout = historique_lignes()
        L = H.filtrer(tout, machine, atelier, produit, resultat, periode, q, client=client)
        n, depuis = max(1, min(int(n), 200)), max(0, int(depuis))
        return ctx.pur({"chiffres": H.chiffres(tout), "total": len(L), "depuis": depuis,
                        "lignes": [H.publique(x) for x in L[depuis:depuis + n]],
                        "choix": {"machines": sorted({(x["imprimante"], x["imprimante_nom"]) for x in tout if x["imprimante"]}),
                                  "ateliers": sorted({x["atelier"] for x in tout if x["atelier"]}),
                                  "produits": sorted({x["produit"] for x in tout if x["produit"]}),
                                  "clients": sorted({x.get("client") for x in tout if x.get("client")}),
                                  "resultats": H.RESULTATS}})

    @app.get("/api/impression/historique/{hid}", dependencies=garde)
    def historique_detail(hid: str):
        H, tout = historique_lignes()
        x = next((x for x in tout if x["id"] == hid), None)
        if x is None:
            raise HTTPException(404, "impression inconnue")
        return ctx.pur(H.detail(x))
