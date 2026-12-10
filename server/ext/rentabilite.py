"""Onglet RENTABILITE : routes /api/rentabilite/*. Les calculs vivent dans atelier/rentabilite/ (Python pur, teste).

Stockage : cle "rentabilite" de l'etat local (data/atelier.json), lue et ecrite sous ctx.verrou avec un ctx.lire() frais ;
les autres cles de l'etat ne sont jamais touchees, sauf "bobines" et "historique" quand l'utilisateur declare une impression
terminee (meme effet que /api/consommer) ou saisit une pesee. Cache des tranchages relus : <DATA>/rentabilite_cache.json.
Aucune route d'ici ne parle a une imprimante ni au reseau."""
from __future__ import annotations

import json
import sys
import threading
from datetime import datetime

from fastapi import HTTPException
from fastapi.responses import Response

from atelier.rentabilite import (boutique, calendrier, candidats as mcand, journal, mesures, modele, production, stock,
                                 synthese)

_CACHE_VERROU = threading.Lock()
PRODUITS_CREER = {"porte_cle": "Porte-clé prénom", "porte_jeton": "Porte-jeton de caddie",
                  "porte_cle_jeton": "Porte-clé + jeton", "porte_serviette": "Porte-serviette mural"}


def monter(app, ctx):
    cache_f = ctx.DATA / "rentabilite_cache.json"

    # ------------------------------------------------------------ outils
    def maintenant():
        return datetime.now()

    def erreur(e):
        if isinstance(e, HTTPException):
            return e
        if isinstance(e, PermissionError):
            return HTTPException(409, str(e))
        if isinstance(e, (FileNotFoundError, LookupError)) and not isinstance(e, KeyError):
            return HTTPException(404, str(e))
        if isinstance(e, KeyError):
            return HTTPException(400, str(e.args[0]) if e.args else "clé inconnue")
        if isinstance(e, (ValueError, TypeError)):
            return HTTPException(400, str(e))
        return e

    def lecture():
        d = ctx.lire()
        rent = modele.normaliser(d.get("rentabilite"))
        d["rentabilite"] = rent
        return d, rent

    def transaction(fn):
        """Lit l'etat frais sous le verrou, applique fn(etat, rent), ecrit. Rien n'est ecrit si fn leve une erreur."""
        try:
            with ctx.verrou:
                d, rent = lecture()
                res = fn(d, rent)
                ctx.ecrire(d)
            return res
        except Exception as e:
            raise erreur(e)

    def candidat(rent, cid):
        c = rent["candidats"].get(cid)
        if not c:
            raise HTTPException(404, "candidat inconnu")
        return c

    def analyse(d, rent, c, detail=True):
        agg = journal.agreger(rent, d, maintenant())
        return mcand.analyser(c, d, rent, agg, maintenant(), detail)

    def vue(d, rent, c):
        return ctx.pur({"candidat": c, "analyse": synthese.propre(analyse(d, rent, c))})

    def cache_lire():
        try:
            return json.loads(cache_f.read_text(encoding="utf8"))
        except (OSError, ValueError):
            return {}

    def cache_ecrire(c):
        tmp = cache_f.with_suffix(".tmp")
        tmp.write_text(json.dumps(c), encoding="utf8")
        tmp.replace(cache_f)

    def mesurer(job, qualite, etat, pieces=None, imprimante=None):
        with _CACHE_VERROU:
            cache = cache_lire()
            n = len(cache)
            try:
                m = mesures.mesurer_job(ctx.JOBS_DIR, job, qualite, etat, cache, pieces=pieces, imprimante=imprimante)
            finally:
                if len(cache) != n:
                    cache_ecrire(cache)
        return m

    def sources():
        """Ce que l'application sait deja generer + les projets enregistres (lecture seule du code et de data/projets)."""
        gen, familles = generables()
        projets = []
        pdir = ctx.DATA / "projets"
        if pdir.is_dir():
            for f in pdir.glob("*.json"):
                try:
                    p = json.loads(f.read_text(encoding="utf8"))
                except (OSError, ValueError):
                    continue
                fam = familles.get(p.get("type"), {})

                def txt(v):
                    dt = modele.lire_date(v)
                    return dt.strftime("%Y-%m-%d %H:%M") if dt else None
                projets.append({"id": p.get("id") or f.stem, "nom": p.get("nom") or f.stem, "type": p.get("type"),
                                "description": (p.get("description") or "")[:200], "date": txt(p.get("date")),
                                "cree": txt(p.get("cree")), "famille": fam.get("famille") or p.get("type"),
                                "archive": bool(fam.get("archive"))})
        return [g for g in gen if not g.get("erreur")], projets, [g["nom"] for g in gen if g.get("erreur")]

    _gen = {}

    def generables():
        """Liste des objets generables (code de l'application : ne change pas tant que le serveur tourne). Le premier appel
        importe le catalogue (quelques secondes), les suivants sont immediats. Un echec d'import n'est pas garde en cache."""
        if "ok" in _gen:
            return _gen["ok"]
        gen = []
        appli = sys.modules.get("server.app")
        for k in (getattr(appli, "ELEMENTS", None) or PRODUITS_CREER):
            gen.append({"genre": "creer", "ref": k, "nom": PRODUITS_CREER.get(k, k.replace("_", " ").capitalize()),
                        "cat": "Créer", "onglet": "creer"})
        gen.append({"genre": "keycaps", "ref": "lot", "nom": "Lot de touches de clavier", "cat": "Keycaps", "onglet": "kc"})
        familles = {}
        try:
            from atelier.noyau.c3d import GENERATEURS
            for k, nom in GENERATEURS.items():
                gen.append({"genre": "c3d", "ref": k, "nom": nom, "cat": "Création 3D", "onglet": "c3d"})
        except Exception as e:                                   # le catalogue reste utilisable sans ce generateur
            gen.append({"genre": "c3d", "ref": "", "nom": f"Création 3D indisponible ({type(e).__name__})", "cat": "Création 3D",
                        "onglet": "c3d", "erreur": True})
        try:
            from atelier.meca import CATALOGUE
            for k, c in CATALOGUE.items():
                familles[k] = {"famille": c.get("famille", c.get("nom")), "archive": bool(c.get("archive"))}
                if not c.get("archive"):
                    gen.append({"genre": "catalogue", "ref": k, "nom": c.get("nom", k), "cat": c.get("cat", ""),
                                "onglet": "pj" if c.get("cat") == "Projets" else "sw"})
        except Exception as e:
            gen.append({"genre": "catalogue", "ref": "", "nom": f"Catalogue indisponible ({type(e).__name__})", "cat": "",
                        "onglet": "sw", "erreur": True})
        if not any(g.get("erreur") for g in gen):
            _gen["ok"] = (gen, familles)
        return gen, familles

    # le catalogue met quelques secondes a s'importer la premiere fois : on le prepare en fond apres le demarrage, pour que
    # la premiere ouverture de l'onglet soit immediate (aucun calcul lourd, aucun acces reseau ni imprimante)
    _prechauffe = threading.Timer(3.0, lambda: generables())
    _prechauffe.daemon = True
    _prechauffe.start()

    # ------------------------------------------------------------ tableau de bord
    @app.get("/api/rentabilite/synthese")
    def rent_synthese():
        """Tout l'onglet en un appel (bandeau + 11 cartes + analyses des candidats). Lecture seule."""
        d, rent = lecture()
        gen, projets, indispo = sources()
        t = synthese.tableau(d, rent, maintenant(), gen, projets, **reel())
        t["sources_indisponibles"] = indispo
        t["avis_claude"] = avis_claude()
        return ctx.pur(t)

    # ------------------------------------------------------------ conseils automatiques (donnees reelles, lecture seule)
    def reel():
        """Suivi des impressions, entretien, atelier du poste et stocks publies : lus sur place, rien n'est ecrit,
        aucune imprimante contactee (le carnet d'entretien ne lit que le journal et la liste des machines)."""
        out = {"suivi": None, "entretien": None, "local": "steven", "stocks_ateliers": None}
        try:
            s = getattr(ctx, "suivi", None)
            out["suivi"] = s._lire() if s is not None else None
        except Exception:
            pass
        try:
            svc = getattr(ctx, "impression", None)
            if svc is not None:
                from atelier.impression import entretien as E
                c = E.Carnet(ctx.DATA, svc.journal)
                out["entretien"] = [c.etat(i, out["suivi"] or {}) for i in svc.liste()]
        except Exception:
            pass
        try:
            M = getattr(ctx, "ateliers", None)
            if M is not None:
                out["local"] = M.atelier_local(ctx.DATA)
                out["stocks_ateliers"] = M.stocks(ctx.DATA)
        except Exception:
            pass
        return out

    avis_f = ctx.DATA / "bases" / "rentabilite" / "avis_claude.md"

    def avis_claude():
        try:
            txt = avis_f.read_text(encoding="utf8")
            return {"present": True, "texte": txt, "date": datetime.fromtimestamp(avis_f.stat().st_mtime).strftime("%Y-%m-%d %H:%M")}
        except OSError:
            return {"present": False, "texte": "", "date": None, "chemin": "data/bases/rentabilite/avis_claude.md"}

    @app.get("/api/rentabilite/avis_claude")
    def rent_avis_claude():
        return avis_claude()

    @app.get("/api/rentabilite/rentabilite_export.json")
    def rent_export_analyse():
        """Ce que Claude lit pour rediger son avis : conseils, indicateurs, journal, couts. Lecture seule, aucun envoi."""
        d, rent = lecture()
        t = synthese.tableau(d, rent, maintenant(), None, None, **reel())
        return ctx.pur({"genere_le": t["genere_le"], "conseils": t["conseils"], "journal": t["journal"],
                        "marge": t["marge"], "consommables": {k: t["consommables"].get(k) for k in ("valeur", "rythme", "courses")},
                        "parc": t["parc"], "hypotheses": t["hypotheses"], "couts": t["couts"],
                        "candidats": [{k: a.get(k) for k in ("id", "nom", "statut", "etape_label", "prix", "resultat",
                                                             "resultat_conseille", "marge_h_machine", "cout", "journal")}
                                      for a in t["candidats"]]})

    @app.get("/api/rentabilite/sources")
    def rent_sources():
        gen, projets, indispo = sources()
        return {"generables": gen, "projets": projets, "indisponibles": indispo}

    # ------------------------------------------------------------ candidats
    @app.get("/api/rentabilite/candidats")
    def rent_candidats():
        d, rent = lecture()
        agg = journal.agreger(rent, d, maintenant())
        return ctx.pur(synthese.propre(synthese.analyses(d, rent, agg, maintenant(), detail=False)))

    @app.get("/api/rentabilite/candidats/{cid}")
    def rent_candidat(cid: str):
        d, rent = lecture()
        return vue(d, rent, candidat(rent, cid))

    @app.post("/api/rentabilite/candidats")
    def rent_candidat_creer(p: dict):
        def fn(d, rent):
            c = mcand.nouveau(p, maintenant())
            rent["candidats"][c["id"]] = c
            if c.get("idee"):
                for i in rent["idees"]:
                    if i.get("id") == c["idee"]:
                        i.update(statut="convertie", candidat=c["id"], date=modele.maintenant_txt(maintenant()))
            return vue(d, rent, c)
        return transaction(fn)

    @app.post("/api/rentabilite/candidats/{cid}")
    def rent_candidat_maj(cid: str, p: dict):
        def fn(d, rent):
            c = candidat(rent, cid)
            if p.get("statut") == "boutique" and c.get("statut") != "boutique":
                raise PermissionError("Le passage en boutique se fait par « Ajouter à la boutique » (liste de contrôle).")
            if "statut" in p and p["statut"] != "boutique" and c.get("statut") == "boutique":
                boutique.retirer(rent, c, cid, maintenant(), str(p.get("raison") or ""))
            mcand.maj(c, p, maintenant())
            return vue(d, rent, c)
        return transaction(fn)

    @app.delete("/api/rentabilite/candidats/{cid}")
    def rent_candidat_supprimer(cid: str):
        """Retire le candidat de la liste. Il est garde dans rentabilite.corbeille (50 derniers) : rien n'est perdu."""
        def fn(d, rent):
            c = candidat(rent, cid)
            boutique.retirer(rent, c, cid, maintenant(), "candidat supprimé")
            rent.setdefault("corbeille", []).append(dict(c, supprime_le=modele.maintenant_txt(maintenant())))
            rent["corbeille"] = rent["corbeille"][-50:]
            del rent["candidats"][cid]
            return {"ok": True, "corbeille": len(rent["corbeille"])}
        return transaction(fn)

    # ------------------------------------------------------------ mesures (tranchages reels)
    @app.get("/api/rentabilite/tranchages")
    def rent_tranchages(tous: bool = False):
        """Jobs de sortie/jobs qui ont des plateaux (tous=1) ou au moins un plateau tranche. Aucun G-code n'est relu ici."""
        return {"jobs": mesures.lister_jobs(ctx.JOBS_DIR, tranches_seulement=not tous),
                "note": "Un tranchage n'est ni une impression ni une vente : il sert seulement à chiffrer un objet."}

    @app.post("/api/rentabilite/mesurer")
    def rent_mesurer(p: dict):
        """Apercu d'une mesure (temps et grammes relus dans les G-code du job, plateaux manquants, requetes /api/trancher
        a lancer pour completer). N'ecrit rien dans l'etat."""
        try:
            return ctx.pur(mesurer(str(p.get("job") or ""), str(p.get("qualite") or "normal"), ctx.lire(),
                                   modele.num(p.get("pieces")), p.get("imprimante")))
        except Exception as e:
            raise erreur(e)

    @app.post("/api/rentabilite/candidats/{cid}/mesure")
    def rent_candidat_mesure(cid: str, p: dict):
        """Rattache une mesure au candidat : {job, qualite, pieces?, imprimante?} (tranchage reel relu) ou
        {plateaux: [{temps_s, filament_g, bobine, purge_g?}], pieces, origine: saisie | reel, imprimante?}."""
        m = None
        if p.get("job"):
            try:
                m = mesurer(str(p["job"]), str(p.get("qualite") or "normal"), ctx.lire(), modele.num(p.get("pieces")),
                            p.get("imprimante"))
            except Exception as e:
                raise erreur(e)
            if not m["plateaux"]:
                raise HTTPException(409, "Aucun plateau de ce job n'est tranché dans cette qualité : tranche-le d'abord.")

        def fn(d, rent):
            c = candidat(rent, cid)
            mes = m
            if mes is None:
                mes = dict(p)
                for pl in mes.get("plateaux") or []:
                    b = modele.bobine(d, pl.get("bobine")) or {}
                    pl.setdefault("bobine_nom", b.get("nom", ""))
                    pl.setdefault("matiere", b.get("matiere", ""))
                    pl.setdefault("prix_kg", b.get("prix_kg"))
                if mes.get("origine") not in ("saisie", "reel"):
                    mes["origine"] = "saisie"
            mcand.ajouter_mesure(c, mes, maintenant())
            if p.get("imprimante") and not c.get("imprimante"):
                c["imprimante"] = str(p["imprimante"])[:40]
            v = vue(d, rent, c)
            v["a_trancher"] = (m or {}).get("a_trancher", [])
            return v
        return transaction(fn)

    @app.delete("/api/rentabilite/candidats/{cid}/mesure/{mid}")
    def rent_candidat_mesure_retirer(cid: str, mid: str):
        def fn(d, rent):
            c = candidat(rent, cid)
            c["mesures"] = [x for x in c.get("mesures") or [] if x.get("id") != mid]
            if c.get("mesure_active") == mid:
                c["mesure_active"] = c["mesures"][-1]["id"] if c["mesures"] else None
            c["date"] = modele.maintenant_txt(maintenant())
            return vue(d, rent, c)
        return transaction(fn)

    # ------------------------------------------------------------ prix (simulation pure)
    @app.post("/api/rentabilite/prix")
    def rent_prix(p: dict):
        """Simulation SANS ecriture : {candidat, modifs: {prix, lot_vente, canal, min_unite, taux_echec_pct, ...}} ->
        l'analyse complete du candidat avec ces valeurs."""
        d, rent = lecture()
        c = json.loads(json.dumps(candidat(rent, str(p.get("candidat") or ""))))
        try:
            mcand.maj(c, {k: v for k, v in (p.get("modifs") or {}).items() if k != "statut"}, maintenant())
        except Exception as e:
            raise erreur(e)
        rent2 = dict(rent, candidats=dict(rent["candidats"], **{c["id"]: c}))
        return ctx.pur(synthese.propre(analyse(dict(d, rentabilite=rent2), rent2, c)))

    # ------------------------------------------------------------ boutique (liste prete a alimenter la future boutique)
    @app.post("/api/rentabilite/candidats/{cid}/boutique")
    def rent_boutique_ajouter(cid: str, p: dict | None = None):
        p = p or {}

        def fn(d, rent):
            c = candidat(rent, cid)
            f = boutique.ajouter(rent, c, analyse(d, rent, c), d, maintenant(), bool(p.get("forcer")), str(p.get("raison") or ""))
            return ctx.pur({"fiche": f, **vue(d, rent, c)})
        return transaction(fn)

    @app.delete("/api/rentabilite/candidats/{cid}/boutique")
    def rent_boutique_retirer(cid: str, raison: str = ""):
        def fn(d, rent):
            ok = boutique.retirer(rent, rent["candidats"].get(cid), cid, maintenant(), raison)
            if not ok:
                raise HTTPException(404, "ce produit n'est pas dans la liste boutique")
            return {"ok": True}
        return transaction(fn)

    @app.get("/api/rentabilite/boutique")
    def rent_boutique():
        _, rent = lecture()
        return ctx.pur(boutique.export_json(rent, maintenant()))

    @app.get("/api/rentabilite/boutique.csv")
    def rent_boutique_csv(sep: str = ";"):
        _, rent = lecture()
        texte = boutique.export_csv(rent, sep if sep in (";", ",", "\t") else ";")
        return Response("﻿" + texte, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="shw3dlab_boutique.csv"'})

    # ------------------------------------------------------------ hypotheses, canaux, confirmations
    @app.get("/api/rentabilite/hypotheses")
    def rent_hypotheses():
        d, rent = lecture()
        return ctx.pur({"hypotheses": modele.hypotheses(rent), "heures_dispo_par_imprimante": rent["heures_dispo_par_imprimante"],
                        "canaux": modele.canaux(rent, d.get("couts", {})), "confirmations": rent["confirmations"],
                        "charges_fixes": rent["charges_fixes"], "natures": modele.NATURES,
                        "imprimantes": [{"id": i["id"], "nom": i["nom"]} for i in modele.imprimantes(d)]})

    @app.post("/api/rentabilite/hypotheses")
    def rent_hypotheses_maj(p: dict):
        """{valeurs: {cle: nombre | null}, heures_dispo_par_imprimante: {id: h | null}, charges_fixes: [{nom, montant}]}."""
        def fn(d, rent):
            modele.maj_hypotheses(rent, p.get("valeurs") or {})
            for iid, h in (p.get("heures_dispo_par_imprimante") or {}).items():
                v = modele.num(h)
                if v is None:
                    rent["heures_dispo_par_imprimante"].pop(str(iid), None)
                elif v > 24:
                    raise ValueError("une journée n'a que 24 heures")
                else:
                    rent["heures_dispo_par_imprimante"][str(iid)] = v
            if isinstance(p.get("charges_fixes"), list):
                rent["charges_fixes"] = [{"nom": str(x.get("nom") or "charge")[:60], "montant": modele.num(x.get("montant"), 0.0)}
                                         for x in p["charges_fixes"] if isinstance(x, dict)]
            return {"hypotheses": modele.hypotheses(rent), "heures_dispo_par_imprimante": rent["heures_dispo_par_imprimante"],
                    "charges_fixes": rent["charges_fixes"]}
        return transaction(fn)

    @app.post("/api/rentabilite/canaux")
    def rent_canal_maj(p: dict):
        def fn(d, rent):
            modele.maj_canal(rent, p, maintenant())
            return ctx.pur(modele.canaux(rent, d.get("couts", {})))
        return transaction(fn)

    @app.delete("/api/rentabilite/canaux/{cid}")
    def rent_canal_supprimer(cid: str):
        def fn(d, rent):
            if cid in {c["id"] for c in modele.CANAUX_DEFAUT}:
                raise PermissionError("Ce canal de base ne se supprime pas (il peut être modifié).")
            rent["canaux"] = [c for c in rent["canaux"] if c.get("id") != cid]
            return ctx.pur(modele.canaux(rent, d.get("couts", {})))
        return transaction(fn)

    @app.post("/api/rentabilite/confirmer")
    def rent_confirmer(p: dict):
        """{quoi: stock | couts, annuler?: bool} : l'utilisateur atteste que ces donnees sont les siennes."""
        quoi = str(p.get("quoi") or "")
        if quoi not in ("stock", "couts"):
            raise HTTPException(400, "quoi : stock ou couts")

        def fn(d, rent):
            if p.get("annuler"):
                rent["confirmations"].pop(quoi, None)
            else:
                rent["confirmations"][quoi] = modele.maintenant_txt(maintenant())
            return rent["confirmations"]
        return transaction(fn)

    # ------------------------------------------------------------ idees
    @app.post("/api/rentabilite/idees")
    def rent_idee(p: dict):
        """Cree ({nom, ...}) ou modifie ({id, ...}) une idee. statut : ouverte | ecartee (raison gardee) | convertie."""
        def fn(d, rent):
            t = modele.maintenant_txt(maintenant())
            i = next((x for x in rent["idees"] if x.get("id") == p.get("id")), None) if p.get("id") else None
            if p.get("id") and i is None:
                raise HTTPException(404, "idée inconnue")
            if i is None:
                if not str(p.get("nom") or "").strip():
                    raise ValueError("une idée a besoin d'un nom")
                i = {"id": modele.nouvel_id("d"), "nom": "", "note": "", "lien": "", "prix_vise": None, "canal": "etsy",
                     "min_unite": None, "accessoires": None, "demandes": 0, "statut": "ouverte", "raison": "", "cree": t,
                     "candidat": None}
                rent["idees"].append(i)
            for k, n in (("nom", 80), ("note", 1000), ("lien", 300), ("raison", 300), ("canal", 40)):
                if k in p:
                    i[k] = str(p[k] or "").strip()[:n]
            for k in ("prix_vise", "min_unite", "accessoires"):
                if k in p:
                    i[k] = modele.num(p[k])
            if "demandes" in p:
                i["demandes"] = int(modele.num(p["demandes"], 0) or 0)
            if p.get("plus_une_demande"):
                i["demandes"] = int(i.get("demandes") or 0) + 1
            if "statut" in p:
                if p["statut"] not in ("ouverte", "ecartee", "convertie"):
                    raise ValueError("statut d'idée : ouverte, ecartee ou convertie")
                if p["statut"] == "ecartee" and not (p.get("raison") or i.get("raison")):
                    raise ValueError("écarter une idée demande une raison (pour ne pas la réétudier deux fois)")
                i["statut"] = p["statut"]
            i["date"] = t
            return i
        return transaction(fn)

    @app.delete("/api/rentabilite/idees/{iid}")
    def rent_idee_supprimer(iid: str):
        def fn(d, rent):
            n = len(rent["idees"])
            rent["idees"] = [x for x in rent["idees"] if x.get("id") != iid]
            if len(rent["idees"]) == n:
                raise HTTPException(404, "idée inconnue")
            return {"ok": True}
        return transaction(fn)

    # ------------------------------------------------------------ journal (impressions, ventes, achats)
    @app.post("/api/rentabilite/journal/impression")
    def rent_journal_impression(p: dict):
        """Impression TERMINEE declaree par l'utilisateur : {candidat, jeux, pieces_bonnes, pieces_ratees, cause?,
        duree_reelle_s?, imprimante?, pct_atteint?, grammes?: {bobine: g}, deduire: true}. deduire=false si le filament
        a deja ete deduit par le bouton « Imprimé : déduire » de l'onglet Imprimer (sinon il serait compte deux fois)."""
        def fn(d, rent):
            c = rent["candidats"].get(str(p.get("candidat") or ""))
            if p.get("candidat") and not c:
                raise HTTPException(404, "candidat inconnu")
            a = analyse(d, rent, c, detail=False) if c else None
            ligne = journal.nouvelle_impression(p, c, (a or {}).get("cout"), maintenant())
            faites = journal.deduire_stock(d, ligne, maintenant()) if p.get("deduire", True) else []
            rent["impressions"].append(ligne)
            if c:
                c["date"] = modele.maintenant_txt(maintenant())
            return ctx.pur({"ligne": ligne, "deductions": faites, "bobines": d["bobines"]})
        return transaction(fn)

    @app.post("/api/rentabilite/journal/vente")
    def rent_journal_vente(p: dict):
        """Vente declaree : {candidat, qte, encaisse (tout ce que le client a paye), canal?, frais_reels?, port_paye?, t?}."""
        def fn(d, rent):
            c = rent["candidats"].get(str(p.get("candidat") or ""))
            if p.get("candidat") and not c:
                raise HTTPException(404, "candidat inconnu")
            a = analyse(d, rent, c, detail=False) if c else None
            ligne = journal.nouvelle_vente(p, c, a, maintenant())
            rent["ventes"].append(ligne)
            if c:
                c["commandes_en_attente"] = max(0.0, (c.get("commandes_en_attente") or 0) - (ligne["qte"] if p.get("solde_attente") else 0))
                c["date"] = modele.maintenant_txt(maintenant())
            return ctx.pur({"ligne": ligne})
        return transaction(fn)

    @app.post("/api/rentabilite/journal/achat")
    def rent_journal_achat(p: dict):
        """Achat declare : {nature: bobine | accessoire | machine | autre, montant, libelle?, ref?, grammes?}."""
        def fn(d, rent):
            ligne = journal.nouvel_achat(p, maintenant())
            rent["achats"].append(ligne)
            return {"ligne": ligne}
        return transaction(fn)

    @app.delete("/api/rentabilite/journal/{genre}/{lid}")
    def rent_journal_annuler(genre: str, lid: str):
        """Annule une ligne saisie par erreur. Une impression dont le filament avait ete deduit le REND au stock et retire
        sa ligne de l'historique des consommations."""
        cle = {"impression": "impressions", "vente": "ventes", "achat": "achats"}.get(genre)
        if not cle:
            raise HTTPException(400, "genre : impression, vente ou achat")

        def fn(d, rent):
            ligne = next((x for x in rent[cle] if x.get("id") == lid), None)
            if not ligne:
                raise HTTPException(404, "ligne inconnue")
            rendus = []
            if genre == "impression" and ligne.get("deduit"):
                for bid, g in (ligne.get("grammes") or {}).items():
                    b = modele.bobine(d, bid)
                    if b:
                        b["restant_g"] = round(float(b.get("restant_g", 0)) + g, 1)
                        rendus.append({"bobine": bid, "g": g, "restant_g": b["restant_g"]})
                d["historique"] = [h for h in d.get("historique", []) if h.get("impression") != lid]
            rent[cle] = [x for x in rent[cle] if x.get("id") != lid]
            return {"ok": True, "rendus": rendus}
        return transaction(fn)

    @app.get("/api/rentabilite/journal")
    def rent_journal():
        d, rent = lecture()
        agg = journal.agreger(rent, d, maintenant())
        return ctx.pur(synthese.carte_journal(rent, agg))

    # ------------------------------------------------------------ consommables
    @app.get("/api/rentabilite/consommables")
    def rent_consommables():
        d, rent = lecture()
        agg = journal.agreger(rent, d, maintenant())
        ans = synthese.analyses(d, rent, agg, maintenant(), detail=False)
        st = stock.etat_stock(d, rent, ans, maintenant())
        return ctx.pur(synthese.propre(dict(st, courses_texte=stock.texte_courses(st["courses"]))))

    @app.post("/api/rentabilite/accessoires")
    def rent_accessoire(p: dict):
        """Consommable hors filament (anneau, sachet, colle...) : {id?, nom, prix_unitaire, stock, seuil}."""
        def fn(d, rent):
            a = next((x for x in rent["accessoires"] if x.get("id") == p.get("id")), None) if p.get("id") else None
            if p.get("id") and a is None:
                raise HTTPException(404, "accessoire inconnu")
            if a is None:
                if not str(p.get("nom") or "").strip():
                    raise ValueError("un accessoire a besoin d'un nom")
                a = {"id": modele.nouvel_id("x"), "nom": "", "prix_unitaire": None, "stock": None, "seuil": None, "compte_le": None}
                rent["accessoires"].append(a)
            if "nom" in p:
                a["nom"] = str(p["nom"] or "").strip()[:60] or a["nom"]
            for k in ("prix_unitaire", "seuil"):
                if k in p:
                    a[k] = modele.num(p[k])
            if "stock" in p:
                a["stock"] = modele.num(p["stock"])
                a["compte_le"] = modele.maintenant_txt(maintenant())
            return rent["accessoires"]
        return transaction(fn)

    @app.delete("/api/rentabilite/accessoires/{aid}")
    def rent_accessoire_supprimer(aid: str):
        def fn(d, rent):
            rent["accessoires"] = [x for x in rent["accessoires"] if x.get("id") != aid]
            return rent["accessoires"]
        return transaction(fn)

    @app.post("/api/rentabilite/pesee")
    def rent_pesee(p: dict):
        """Inventaire pese : {bobine, grammes} (filament seul, tare deduite). Recale restant_g et garde l'ecart."""
        def fn(d, rent):
            if not modele.bobine(d, p.get("bobine")):
                raise HTTPException(404, "bobine inconnue")
            return {"pesee": stock.peser(d, rent, p.get("bobine"), p.get("grammes"), maintenant()), "bobines": d["bobines"]}
        return transaction(fn)

    # ------------------------------------------------------------ production
    @app.get("/api/rentabilite/parc")
    def rent_parc():
        d, rent = lecture()
        agg = journal.agreger(rent, d, maintenant())
        ans = synthese.analyses(d, rent, agg, maintenant(), detail=False)
        return ctx.pur(synthese.propre(production.parc(d, rent, agg, ans, maintenant())))

    @app.post("/api/rentabilite/lot")
    def rent_lot(p: dict | None = None):
        """Proposition de lot (CALCUL seulement, rien n'est envoye a une imprimante) : {fenetres: {imprimante: heures},
        nuit: bool}. Sans fenetre, les heures disponibles par jour des hypotheses sont prises."""
        p = p or {}
        d, rent = lecture()
        agg = journal.agreger(rent, d, maintenant())
        ans = synthese.analyses(d, rent, agg, maintenant(), detail=False)
        return ctx.pur(synthese.propre(production.lot_a_lancer(d, rent, ans, p.get("fenetres"), maintenant(), bool(p.get("nuit")))))

    # ------------------------------------------------------------ calendrier
    @app.get("/api/rentabilite/calendrier")
    def rent_calendrier():
        d, rent = lecture()
        agg = journal.agreger(rent, d, maintenant())
        ans = synthese.analyses(d, rent, agg, maintenant(), detail=False)
        return ctx.pur(synthese.propre(calendrier.carte(maintenant(), rent, ans)))

    @app.post("/api/rentabilite/occasions")
    def rent_occasion(p: dict):
        """Date personnelle (rentree, marche local...) : {id?, nom, date: AAAA-MM-JJ}."""
        def fn(d, rent):
            dt = modele.lire_date(p.get("date"))
            if not dt or not str(p.get("nom") or "").strip():
                raise ValueError("une date personnelle demande un nom et une date AAAA-MM-JJ")
            o = next((x for x in rent["occasions_perso"] if x.get("id") == p.get("id")), None) if p.get("id") else None
            if o is None:
                o = {"id": modele.nouvel_id("o")}
                rent["occasions_perso"].append(o)
            o.update(nom=str(p["nom"]).strip()[:60], date=dt.strftime("%Y-%m-%d"))
            return rent["occasions_perso"]
        return transaction(fn)

    @app.delete("/api/rentabilite/occasions/{oid}")
    def rent_occasion_supprimer(oid: str):
        def fn(d, rent):
            rent["occasions_perso"] = [x for x in rent["occasions_perso"] if x.get("id") != oid]
            return rent["occasions_perso"]
        return transaction(fn)

    # ------------------------------------------------------------ sauvegarde
    @app.get("/api/rentabilite/export")
    def rent_export():
        """Toute la cle "rentabilite" (candidats, idees, journal, hypotheses) : sauvegarde lisible."""
        _, rent = lecture()
        return ctx.pur(rent)
