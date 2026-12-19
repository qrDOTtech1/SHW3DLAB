"""Extension BOUTIQUE SHW3D (shw3d.pro) : commandes et rendus photo de la boutique en ligne, dans 3DLAB.

    GET  /api/boutique_shw3d/etat                       connexion (url, cle definie ?), file de rendus, atelier du poste
    POST /api/boutique_shw3d/config                     {url?, cle?, rendu_auto?} (etat local du poste, jamais versionne)
    POST /api/boutique_shw3d/connecter                  demande de liaison : {code, url} a autoriser dans l'admin de la boutique
    POST /api/boutique_shw3d/deconnecter                oublie l'acces de ce poste
    GET  /api/boutique_shw3d/commandes?etats=           commandes de la boutique + atelier propose (repartition)
    POST /api/boutique_shw3d/commandes/{id}/preparer    {atelier?} : carte / porte-cle NFC -> projet Creation 3D pret a
                                                        imprimer (pause NFC), commande attribuee et passee en fabrication
    POST /api/boutique_shw3d/commandes/{id}/attribuer   {atelier}
    POST /api/boutique_shw3d/commandes/{id}/statut      {statut: en_fabrication|prete|annulee|retournee, suivi?}
    POST /api/boutique_shw3d/commandes/{id}/photo       {image: data URL ou base64} : photo de fin envoyee au client
    GET  /api/boutique_shw3d/postal                     tournees postales + leurs cartes offertes (+ plateaux prepares ici)
    POST /api/boutique_shw3d/postal/{lot}/plateau       toutes les cartes du lot -> projets Creation 3D, un par plateau K2 SE
    POST /api/boutique_shw3d/postal/{lot}/imprime       lot marque « imprime » sur le site

Fil de fond : les rendus photo demandes par le configurateur du site (et pour chaque commande) sont calcules ici avec
le moteur atelier/rendu_boutique (Blender s'il est installe, sinon lancer de rayons interne) puis renvoyes au site.
Les postes de Steven et de Hugo peuvent tourner ensemble : la boutique attribue chaque rendu a un seul poste.

Connexions SORTANTES vers la boutique seulement (Bearer ATELIER_API_KEY). Aucune route ne contacte une imprimante :
l'impression reste le bouton de l'utilisateur (le projet Creation 3D cree ici s'imprime comme les autres).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import traceback
import urllib.request

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

from server.ext.impression import locale

CLE_ETAT = "boutique_shw3d"
VUES = ("trois_quarts", "face", "dessus", "detail", "situation", "dos")   # toutes les vues de rendu_boutique
TAILLE = (1000, 750)
_FIL = {"lance": False}


class Config(BaseModel):
    url: str | None = None
    cle: str | None = None
    rendu_auto: bool | None = None


class Preparer(BaseModel):
    atelier: str | None = None


class Attribuer(BaseModel):
    atelier: str


class Statut(BaseModel):
    statut: str
    suivi: str | None = None


class Photo(BaseModel):
    image: str


def monter(app, ctx):
    from atelier.ateliers import modele as M, repartition as RP
    from atelier.boutique import shw3d as B

    garde = [Depends(locale)]
    liaison = {"jeton": "", "code": "", "url": "", "fin": 0.0, "erreur": None}   # en memoire : enregistre seulement une fois autorise
    etat = {"actif": False, "rendus": 0, "echecs": 0, "dernier": None, "erreur": None, "depuis": None}

    def conf() -> dict:
        import os
        c = dict((ctx.lire() or {}).get(CLE_ETAT) or {})
        c.setdefault("url", os.environ.get("SHW3D_URL") or B.URL_DEFAUT)
        c.setdefault("cle", os.environ.get("ATELIER_API_KEY") or "")
        c.setdefault("rendu_auto", True)
        return c

    def client() -> B.Client:
        c = conf()
        return B.Client(c["url"], c["cle"])

    # ------------------------------------------------------------ liaison du poste (sans cle a copier)
    def enregistrer_cle(valeur: str):
        with ctx.verrou:
            d = ctx.lire()
            c = dict(d.get(CLE_ETAT) or {})
            c["cle"] = valeur
            d[CLE_ETAT] = c
            ctx.ecrire(d)

    def attendre_accord(jeton: str, url: str):
        """Toutes les 3 s, demande a la boutique si ce poste a ete autorise ; une nouvelle demande remplace l'ancienne."""
        while liaison["jeton"] == jeton and time.time() < liaison["fin"]:
            time.sleep(3)
            try:
                req = urllib.request.Request(url + "/api/atelier/appairage", headers={"Authorization": f"Bearer {jeton}", "User-Agent": "SHW3DLAB-boutique"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    if json.loads(r.read() or b"{}").get("autorise") and liaison["jeton"] == jeton:
                        enregistrer_cle(jeton)
                        liaison.update(jeton="", code="", url="", erreur=None)
                        return
            except Exception:
                pass                                      # 401 = pas encore autorise ; coupure reseau = on reessaie
        if liaison["jeton"] == jeton:
            liaison.update(jeton="", code="", url="", erreur="demande expiree, recommencez")

    # ------------------------------------------------------------ rendus photo (fil de fond)
    def rendre(job: dict) -> dict[str, bytes]:
        from atelier import rendu_boutique as RB
        from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
        d = B.logo_local(client(), job["params"], ctx.DATA / "images")
        q = B.params_moteur(cn, mo, d)
        if q.get("objet") == "presentoir":              # photo : le presentoir monte, debout dans son socle
            q = {**q, "monte": 1}
        with ctx.cao:                                   # un calcul lourd a la fois sur le poste
            ms = cn.generer(q)
            ms, cols, coupe = cn.pour_photo(ms, list(B.couleurs_de(d)))   # tranches de couleur (pauses manuelles)
            fin = B.finitions_de(d)
            return {v: B.png_vers_jpeg(RB.rendre(ms, cols, vue=v, fond="blanc", taille=TAILLE, coupe_z=coupe, finitions=fin))
                    for v in VUES}

    def boucle():
        while True:
            c = conf()
            if not c.get("cle") or not c.get("rendu_auto"):
                etat["actif"] = False
                time.sleep(10)
                continue
            etat["actif"] = True
            cl = B.Client(c["url"], c["cle"])
            try:
                job = cl.prochain_rendu()
                etat["erreur"] = None
            except B.ErreurBoutique as e:
                etat["erreur"] = str(e)
                time.sleep(30)
                continue
            if not job:
                time.sleep(4)
                continue
            t0 = time.time()
            try:
                cl.rendu_fait(job["hash"], rendre(job))
                etat["rendus"] += 1
                d = job["params"]
                etat["dernier"] = {"objet": d.get("objet"), "modele": d.get("modele"), "secondes": round(time.time() - t0, 1),
                                   "quand": time.strftime("%H:%M:%S")}
            except Exception as e:                       # un rendu rate ne doit jamais arreter le fil
                etat["echecs"] += 1
                etat["erreur"] = f"rendu : {e}"
                traceback.print_exc()
                try:
                    cl.rendu_rate(job["hash"], str(e))
                except Exception:
                    pass

    if not _FIL["lance"]:
        _FIL["lance"] = True
        etat["depuis"] = time.strftime("%d/%m %H:%M")
        threading.Thread(target=boucle, name="boutique-shw3d-rendus", daemon=True).start()

    # ------------------------------------------------------------ routes
    def local_post(request: Request, chemin: str, corps: dict | None, methode: str = "POST") -> dict:
        """Appel a une route de CE serveur (generation + projet : memes chemins que la fenetre Creation 3D)."""
        base = str(request.base_url).rstrip("/")
        req = urllib.request.Request(base + chemin, data=None if corps is None else json.dumps(corps).encode(),
                                     method=methode, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read() or b"{}")

    def erreur(e: Exception):
        raise HTTPException(502 if isinstance(e, B.ErreurBoutique) else 500, str(e))

    @app.get("/api/boutique_shw3d/etat", dependencies=garde)
    def bq_etat():
        c = conf()
        return {"url": c["url"], "cle_definie": bool(c.get("cle")), "rendu_auto": bool(c.get("rendu_auto")),
                "atelier_local": M.atelier_local(ctx.DATA), "rendus": etat,
                "liaison": {"code": liaison["code"], "url": liaison["url"], "erreur": liaison["erreur"]}}

    @app.post("/api/boutique_shw3d/connecter", dependencies=garde)
    def bq_connecter():
        url = conf()["url"].rstrip("/")
        jeton = "poste_" + secrets.token_urlsafe(32)
        corps = {"nom": f"Atelier {str(M.atelier_local(ctx.DATA)).capitalize()}", "empreinte": hashlib.sha256(jeton.encode()).hexdigest()}
        req = urllib.request.Request(url + "/api/atelier/appairage", data=json.dumps(corps).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "SHW3DLAB-boutique"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                rep = json.loads(r.read() or b"{}")
        except Exception as e:
            raise HTTPException(502, f"boutique injoignable ({e})")
        page = str(rep.get("url") or "")
        if not page.startswith(url + "/"):
            raise HTTPException(502, "reponse inattendue de la boutique")
        liaison.update(jeton=jeton, code=str(rep["code"]), url=page, fin=time.time() + float(rep.get("expire") or 900), erreur=None)
        threading.Thread(target=attendre_accord, args=(jeton, url), name="boutique-shw3d-liaison", daemon=True).start()
        return {"code": liaison["code"], "url": page}

    @app.post("/api/boutique_shw3d/deconnecter", dependencies=garde)
    def bq_deconnecter():
        enregistrer_cle("")
        liaison.update(jeton="", code="", url="", erreur=None)
        return bq_etat()

    @app.post("/api/boutique_shw3d/config", dependencies=garde)
    def bq_config(cfg: Config):
        with ctx.verrou:
            d = ctx.lire()
            c = dict(d.get(CLE_ETAT) or {})
            if cfg.url is not None:
                u = cfg.url.strip().rstrip("/")
                if u and not u.startswith("https://") and not u.startswith("http://127.0.0.1"):
                    raise HTTPException(400, "adresse https:// attendue")
                c["url"] = u or B.URL_DEFAUT
            if cfg.cle is not None:
                c["cle"] = cfg.cle.strip()
            if cfg.rendu_auto is not None:
                c["rendu_auto"] = bool(cfg.rendu_auto)
            d[CLE_ETAT] = c
            ctx.ecrire(d)
        return bq_etat()

    @app.get("/api/boutique_shw3d/commandes", dependencies=garde)
    def bq_commandes(etats: str = "recue,en_fabrication"):
        try:
            cmds = client().commandes([e for e in etats.split(",") if e])
        except Exception as e:
            erreur(e)
        local = M.atelier_local(ctx.DATA)
        try:
            fiches = M.fiches(ctx.DATA)
            et = ctx.lire()
            stocks = {f["id"]: M.stock_atelier(ctx.DATA, f["id"], et, local) for f in fiches}
        except Exception:
            fiches, stocks = [], {}
        for c in cmds:
            try:
                p = RP.proposer(B.vers_repartition(c), fiches, stocks)
                t = (p.get("taches") or [{}])[0]
                c["proposition"] = {"atelier": t.get("atelier"), "nom": t.get("nom"),
                                    "raisons": ((t.get("lignes") or [{}])[0]).get("raisons", [])}
                if c.get("atelier_impose"):                # AMS obligatoire : atelier impose par la boutique
                    c["proposition"] = {**c["proposition"], "atelier": c["atelier_impose"],
                                        "raisons": ["couleurs « détails séparés » : AMS obligatoire (atelier de Hugo)"]}
            except Exception:
                c["proposition"] = None
        return {"commandes": cmds, "atelier_local": local}

    def trouver(cid: str) -> dict:
        for c in client().commandes(["recue", "en_fabrication", "prete"]):
            if c.get("id") == cid:
                return c
        raise HTTPException(404, "commande introuvable (ou deja terminee)")

    @app.post("/api/boutique_shw3d/commandes/{cid}/preparer", dependencies=garde)
    def bq_preparer(cid: str, p: Preparer, request: Request):
        try:
            from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
            c = trouver(cid)
            refus = B.reservee_ailleurs(c, M.atelier_local(ctx.DATA))
            if refus:
                raise HTTPException(409, refus)
            atelier = c.get("atelier_impose") or p.atelier or (c.get("proposition") or {}).get("atelier") or M.atelier_local(ctx.DATA)
            pid = None
            nfc = (c.get("nfc") or {}).get("reglages_3dlab")
            if nfc:
                nfc = B.logo_local(client(), nfc, ctx.DATA / "images")
                produit = c.get("produit") or {}
                bobines = (ctx.lire() or {}).get("bobines") or []
                genre = {"carte": "Carte", "porte_cle": "Porte-clé", "support": "Support de cartes", "presentoir": "Présentoir avis", "souvenir": "Carte souvenir"}
                objets, y = [], 0.0
                for d, nombre, libelle in B.articles(nfc, int(produit.get("quantite") or 1)):
                    q = B.params_moteur(cn, mo, d)
                    gen = local_post(request, "/api/c3d/generer", {"nom": "carte_nfc", "params": q})
                    try:
                        imp = local_post(request, "/api/cartes_nfc/infos", {"params": q}).get("impression")
                    except Exception:
                        imp = None
                    nom_objet = f"{genre.get(d.get('objet'), 'Objet')} {'QR' if d.get('sans_nfc') else 'NFC'} - {libelle}".strip(" -")
                    objets += B.objets_creation3d(gen["objets"], q, imp, nombre, q.get("largeur") or 60, bobines,
                                                  B.couleurs_de(d), atelier, nom_objet, y=y)
                    y += float(q.get("hauteur") or 50) + 8.0                  # une rangee par article
                client_nom = (c.get("client") or {}).get("nom") or ""
                desc = f"Commande boutique SHW3D #{c.get('numero')} — {client_nom} — {produit.get('nom')} × {produit.get('quantite')}"
                if produit.get("options"):
                    desc += " — options : " + ", ".join(produit["options"])
                pid = local_post(request, "/api/projets", {
                    "nom": f"Boutique #{c.get('numero')} {client_nom}"[:80], "type": "creation3d",
                    "donnees": {"objets": objets}, "description": desc[:500]}).get("id")
            cl = client()
            cl.agir(cid, action="attribuer", atelier=atelier)
            if pid:
                cl.agir(cid, action="projet", projet=pid)
            if c.get("statut") == "recue":
                cl.agir(cid, action="statut", statut="en_fabrication")
            return {"ok": True, "projet": pid, "atelier": atelier}
        except HTTPException:
            raise
        except Exception as e:
            erreur(e)

    @app.post("/api/boutique_shw3d/commandes/{cid}/attribuer", dependencies=garde)
    def bq_attribuer(cid: str, a: Attribuer):
        if a.atelier not in M.ORDRE:
            raise HTTPException(400, "atelier inconnu")
        try:
            return {"ok": True, "commande": client().agir(cid, action="attribuer", atelier=a.atelier)}
        except Exception as e:
            erreur(e)

    @app.post("/api/boutique_shw3d/commandes/{cid}/statut", dependencies=garde)
    def bq_statut(cid: str, s: Statut):
        if s.statut not in ("en_fabrication", "prete", "annulee", "retournee"):
            raise HTTPException(400, "statut inconnu")
        corps = {"action": "statut", "statut": s.statut}
        if s.suivi:
            corps["suivi"] = s.suivi.strip()[:120]
        try:
            return {"ok": True, "commande": client().agir(cid, **corps)}
        except Exception as e:
            erreur(e)

    @app.post("/api/boutique_shw3d/commandes/{cid}/photo", dependencies=garde)
    def bq_photo(cid: str, ph: Photo):
        brut = ph.image.split(",", 1)[1] if ph.image.startswith("data:") else ph.image
        try:
            base64.b64decode(brut, validate=True)
        except Exception:
            raise HTTPException(400, "image invalide")
        try:
            return {"ok": True, "commande": client().agir(cid, action="photo", image=brut)}
        except Exception as e:
            erreur(e)

    # ------------------------------------------------------------ tournees postales (cartes offertes)
    CLE_PLATEAUX = "boutique_shw3d_plateaux"           # {lot: [{projet, cartes}]} projets Creation 3D prepares ici

    def plateaux_prepares() -> dict:
        return dict((ctx.lire() or {}).get(CLE_PLATEAUX) or {})

    @app.get("/api/boutique_shw3d/postal", dependencies=garde)
    def bq_postal(statuts: str = "preparation,imprime"):
        from atelier.produits import cartes_nfc_modeles as mo
        try:
            lots = client().postal([s for s in statuts.split(",") if s])
        except Exception as e:
            erreur(e)
        faits = plateaux_prepares()
        connus = mo.tous()
        for l in lots:
            for c in l.get("cartes") or []:
                cle = B.modele_du_metier(c.get("metier"), connus)
                c["modele"], c["modele_nom"] = cle, (connus.get(cle) or {}).get("nom", cle)
            l["par_plateau"] = B.plateaux(1, 85.0, 55.0)[2]
            l["plateaux"] = faits.get(l["id"]) or []
            l["a_corriger"] = ((ctx.lire() or {}).get(CLE_PLATEAUX + "_defauts") or {}).get(l["id"]) or []
        return {"lots": lots}

    @app.post("/api/boutique_shw3d/postal/{lot_id}/plateau", dependencies=garde)
    def bq_postal_plateau(lot_id: str, request: Request):
        """Genere toutes les cartes du lot et les range en plateaux K2 SE (un projet Creation 3D par plateau).
        Aucune impression : Steven ouvre chaque plateau, le verifie a l'ecran, puis imprime avec son bouton."""
        from atelier.ateliers import modele as M
        from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
        try:
            lot = next((l for l in client().postal(["preparation", "imprime", "distribue", "relance"]) if l.get("id") == lot_id), None)
            if not lot:
                raise HTTPException(404, "tournée introuvable")
            cartes = lot.get("cartes") or []
            if not cartes:
                raise HTTPException(400, "aucune carte dans cette tournée")
            with ctx.cao:                               # controle de CHAQUE carte avant tout plateau
                sures = [(c, *B.carte_postale_sure(cn, mo, c)) for c in cartes]
            a_corriger = [{"code": c.get("code"), "entreprise": c.get("entreprise"), "defauts": df} for c, _, _, df in sures if df]
            sures = [(c, q) for c, q, _, df in sures if not df]       # une carte avec un defaut ne va JAMAIS au plateau
            if not sures:
                return {"ok": False, "plateaux": [], "a_corriger": a_corriger}
            q0 = sures[0][1]
            grilles, rot, _ = B.plateaux(len(sures), float(q0.get("largeur") or 85), float(q0.get("hauteur") or 55))
            bobines = (ctx.lire() or {}).get("bobines") or []
            atelier = M.atelier_local(ctx.DATA)
            date = (lot.get("cree") or "")[:10].split("-")
            date = "/".join(reversed(date)) if len(date) == 3 else ""
            projets, k = [], 0
            for n, pos in enumerate(grilles, 1):
                objets, noms, imps = [], [], []
                for (x, y) in pos:
                    c, q = sures[k]
                    k += 1
                    gen = local_post(request, "/api/c3d/generer", {"nom": "carte_nfc", "params": q})
                    try:
                        imp = local_post(request, "/api/cartes_nfc/infos", {"params": q}).get("impression")
                    except Exception:
                        imp = None
                    imps.append(imp)
                    col = (B.NOIR_SHW, B.ORANGE_SHW)          # tout le plateau : corps NOIR, relief ORANGE
                    objets += B.objets_plateau(gen["objets"], q, imp, x, y, rot, bobines, col, atelier,
                                               f"Carte offerte {c.get('ordre') or k} - {c.get('entreprise')}")
                    noms.append(c.get("entreprise") or c.get("code"))
                pauses = B.pauses_plateau(imps, ("NOIRE", "ORANGE SHW3D"))
                desc = (f"Tournée postale « {lot.get('nom')} » du {date} — plateau {n}/{len(grilles)} — "
                        + "PAUSES MANUELLES (pas de CFS / AMS) : "
                        + " ; ".join(f"{p['ordre']}) z = {p['z_mm']:.2f} mm : {p['quoi']}" for p in pauses)
                        + " — " + ", ".join(noms))
                pid = local_post(request, "/api/projets", {
                    "nom": f"Tournée {date} plateau {n}/{len(grilles)}"[:80], "type": "creation3d",
                    "donnees": {"objets": objets}, "description": desc[:500]}).get("id")
                projets.append({"projet": pid, "cartes": noms, "numero": n, "pauses": pauses})
            with ctx.verrou:
                d = ctx.lire()
                tout = dict(d.get(CLE_PLATEAUX) or {})
                anciens = [x.get("projet") for x in tout.get(lot_id) or [] if x.get("projet")]
                tout[lot_id] = projets
                d[CLE_PLATEAUX] = tout
                d.setdefault(CLE_PLATEAUX + "_defauts", {})[lot_id] = a_corriger
                ctx.ecrire(d)
            # un seul jeu de plateaux par tournee : meme nom, risque d'imprimer l'ancien -> corbeille (recuperable)
            for pid in set(anciens) - {x["projet"] for x in projets}:
                try:
                    local_post(request, f"/api/projets/{pid}", None, "DELETE")
                except Exception:                       # deja supprime a la main : rien a ranger
                    pass
            return {"ok": True, "plateaux": projets, "a_corriger": a_corriger}
        except HTTPException:
            raise
        except Exception as e:
            erreur(e)

    @app.post("/api/boutique_shw3d/postal/{lot_id}/imprime", dependencies=garde)
    def bq_postal_imprime(lot_id: str):
        try:
            return {"ok": True, "lot": client().lot_imprime(lot_id)}
        except Exception as e:
            erreur(e)
