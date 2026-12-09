"""Le CANDIDAT BOUTIQUE : un produit (type d'objet + reglages) suivi de l'idee a la boutique.

Stocke : ce que l'utilisateur a saisi et les mesures rattachees. Calcule a chaque appel (jamais stocke) : cout de revient,
prix, marges, liste de controle, etape. Un changement du prix du kWh ou d'une bobine se voit donc partout tout de suite."""
from __future__ import annotations

import copy
import math
from datetime import datetime

from . import couts as mcouts
from . import journal, modele, prix as mprix

# champs modifiables par l'interface : nom -> regle de controle
CHAMPS = {
    "nom": "texte80", "notes": "texte2000", "type_vente": ("standard", "personnalise"), "statut": modele.STATUTS,
    "raison": "texte300", "canal": "texte40", "imprimante": "texte40_ou_vide", "lot_vente": "entier1",
    "min_unite": "nombre", "emballage": "nombre", "taux_echec_pct": "pct", "port_facture": "nombre", "port_paye": "nombre",
    "stock_cible": "nombre", "stock_initial": "nombre", "commandes_en_attente": "nombre", "photo": "bool",
    "droits_verifies": "bool", "droits_note": "texte300", "nuit_autorisee": "bool_ou_vide", "mesure_active": "texte40",
}
FICHE = {"titre": 140, "description": 4000, "mots_cles": 300, "entretien": 600}


def nouveau(d: dict, t: datetime) -> dict:
    src = d.get("source") if isinstance(d.get("source"), dict) else {}
    genre = src.get("genre") if src.get("genre") in modele.GENRES_SOURCE else "libre"
    nom = str(d.get("nom") or "").strip()[:80]
    if not nom:
        raise ValueError("un candidat a besoin d'un nom")
    c = {"id": modele.nouvel_id("p"), "nom": nom, "cree": modele.maintenant_txt(t), "date": modele.maintenant_txt(t),
         "statut": "actif", "raison": "", "notes": "",
         "source": {"genre": genre, "ref": str(src.get("ref") or "")[:80],
                    "params": src.get("params") if isinstance(src.get("params"), dict) else {}},
         "type_vente": "standard", "mesures": [], "mesure_active": None,
         "consommables": [], "min_unite": None, "emballage": None, "taux_echec_pct": None,
         "lot_vente": 1, "canal": "etsy", "prix": {}, "port_facture": None, "port_paye": None,
         "imprimante": None, "stock_cible": None, "stock_initial": 0, "commandes_en_attente": 0,
         "fiche": {k: "" for k in FICHE}, "photo": False, "droits_verifies": False, "droits_note": "",
         "impression": {}, "occasions": [], "controles_forces": [], "nuit_autorisee": None,
         "idee": str(d.get("idee") or "") or None}
    maj(c, {k: v for k, v in d.items() if k not in ("nom", "source", "idee")}, t)
    return c


def maj(c: dict, patch: dict, t: datetime) -> dict:
    """Applique une modification de l'interface, champ par champ, avec controle. Champs inconnus refuses."""
    for k, v in patch.items():
        if k in CHAMPS:
            regle = CHAMPS[k]
            if isinstance(regle, tuple):
                if v not in regle:
                    raise ValueError(f"{k} : valeur {v!r} refusée ; attendu : {list(regle)}")
                c[k] = v
            elif regle.startswith("texte"):
                n = int("".join(ch for ch in regle if ch.isdigit()))
                s = str(v or "").strip()[:n]
                if k == "nom" and not s:
                    raise ValueError("le nom ne peut pas être vide")
                c[k] = (s or None) if regle.endswith("_ou_vide") else s
            elif regle == "entier1":
                c[k] = max(1, int(modele.num(v, 1) or 1))
            elif regle == "nombre":
                c[k] = modele.num(v)
            elif regle == "pct":
                x = modele.num(v)
                if x is not None and x >= 100:
                    raise ValueError(f"{k} : un pourcentage doit rester sous 100")
                c[k] = x
            elif regle == "bool":
                c[k] = bool(v)
            elif regle == "bool_ou_vide":
                c[k] = None if v is None else bool(v)
        elif k == "prix":
            if not isinstance(v, dict):
                raise ValueError("prix : attendu {canal: prix}")
            for canal, p in v.items():
                x = modele.num(p)
                if x is None or x == 0:
                    c["prix"].pop(str(canal), None)
                else:
                    c["prix"][str(canal)] = round(x, 2)
        elif k == "fiche":
            if not isinstance(v, dict):
                raise ValueError("fiche : attendu un objet")
            for f, n in FICHE.items():
                if f in v:
                    c["fiche"][f] = str(v[f] or "").strip()[:n]
        elif k == "consommables":
            if not isinstance(v, list):
                raise ValueError("consommables : attendu une liste")
            c["consommables"] = [{"nom": str(a.get("nom") or "accessoire")[:60], "qte": modele.num(a.get("qte"), 1.0),
                                  "prix_unitaire": modele.num(a.get("prix_unitaire"), 0.0),
                                  "accessoire": str(a.get("accessoire") or "") or None}
                                 for a in v if isinstance(a, dict)]
        elif k == "impression":
            if not isinstance(v, dict):
                raise ValueError("impression : attendu les indices d'impression (dict)")
            c["impression"] = verifier_indices(v)
        elif k == "occasions":
            c["occasions"] = [str(x)[:40] for x in v] if isinstance(v, list) else []
        elif k == "source":
            if isinstance(v, dict):
                c["source"] = {"genre": v.get("genre") if v.get("genre") in modele.GENRES_SOURCE else c["source"]["genre"],
                               "ref": str(v.get("ref") or "")[:80],
                               "params": v.get("params") if isinstance(v.get("params"), dict) else {}}
        elif k in ("id", "cree", "date", "mesures", "controles_forces", "idee"):
            continue                                    # geres par le moteur
        else:
            raise KeyError(f"champ de candidat inconnu : {k}")
    c["date"] = modele.maintenant_txt(t)
    return c


def verifier_indices(d: dict) -> dict:
    """Indices d'impression au vocabulaire de atelier/impression/indices.py (cle inconnue = refus, pas d'oubli silencieux).
    Si le module n'est pas disponible, les indices sont gardes tels quels."""
    try:
        from atelier.impression.indices import indices
    except ImportError:
        return dict(d)
    return indices(**d)


def ajouter_mesure(c: dict, mesure: dict, t: datetime) -> dict:
    """Rattache une mesure (tranchage, saisie ou duree reelle) et la rend active. Les 8 dernieres sont gardees."""
    pls = []
    for pl in mesure.get("plateaux") or []:
        ts, g = modele.num(pl.get("temps_s")), modele.num(pl.get("filament_g"))
        if ts is None or g is None:
            raise ValueError("chaque plateau d'une mesure demande temps_s et filament_g")
        pls.append({"id": str(pl.get("id") or f"plateau{len(pls) + 1}")[:40], "temps_s": int(ts), "filament_g": round(g, 2),
                    "purge_g": modele.num(pl.get("purge_g")), "bobine": str(pl.get("bobine") or "") or None,
                    "bobine_nom": str(pl.get("bobine_nom") or "")[:60], "matiere": str(pl.get("matiere") or "")[:20],
                    "prix_kg": modele.num(pl.get("prix_kg")), "nb": int(modele.num(pl.get("nb"), 0) or 0),
                    "types": [str(x) for x in pl.get("types") or []][:12], "gcode": str(pl.get("gcode") or "")[:120] or None})
    if not pls:
        raise ValueError("une mesure demande au moins un plateau")
    pieces = int(modele.num(mesure.get("pieces"), 0) or 0)
    if pieces <= 0:
        raise ValueError("une mesure demande le nombre de pièces vendables produites par ces plateaux")
    origine = mesure.get("origine") if mesure.get("origine") in modele.ORIGINES_MESURE else "saisie"
    manq = [str(x) for x in mesure.get("plateaux_manquants") or []]
    m = {"id": modele.nouvel_id("m"), "date": modele.maintenant_txt(t), "origine": origine,
         "job": str(mesure.get("job") or "")[:40] or None, "qualite": str(mesure.get("qualite") or "")[:20] or None,
         "imprimante": str(mesure.get("imprimante") or "")[:40] or None, "pieces": pieces,
         "complet": not manq and bool(mesure.get("complet", True)), "plateaux_manquants": manq, "plateaux": pls,
         "multicolore": bool(mesure.get("multicolore")), "dimensions_mm": mesure.get("dimensions_mm"),
         "note": str(mesure.get("note") or "")[:300]}
    c.setdefault("mesures", []).append(m)
    c["mesures"] = c["mesures"][-8:]
    c["mesure_active"] = m["id"]
    c["date"] = modele.maintenant_txt(t)
    return m


# ---------------------------------------------------------------- analyse d'un candidat
def _stock(c, cout, etat, rent, agg):
    """Unites faisables avec le filament et les accessoires en stock, et stock de produits finis."""
    j = (agg.get("par_candidat") or {}).get(c["id"], {})
    fini = max(0, int((c.get("stock_initial") or 0) + j.get("bonnes", 0) - j.get("vendues", 0)))
    out = {"fini": fini, "fini_formule": "stock initial compté + pièces bonnes déclarées - unités vendues",
           "unites_faisables": None, "limite_par": None, "detail": []}
    if not cout.get("disponible"):
        return out
    reserve = modele.hyp(rent, "reserve_bobine_g", 0.0)
    limites = []
    for bid, g in cout["grammes_par_bobine"].items():
        b = modele.bobine(etat, bid)
        if not b:
            limites.append((0, f"bobine {bid} absente du stock"))
            out["detail"].append({"bobine": bid, "nom": None, "g_unite": g, "unites": 0})
            continue
        n = int(max(0.0, float(b.get("restant_g", 0)) - reserve) // g) if g > 0 else None
        out["detail"].append({"bobine": bid, "nom": b.get("nom"), "g_unite": g, "unites": n})
        if n is not None:
            limites.append((n, b.get("nom")))
    acc = {a.get("id"): a for a in rent.get("accessoires", [])}
    for a in c.get("consommables") or []:
        s = acc.get(a.get("accessoire"))
        if s and modele.num(s.get("stock")) is not None and (a.get("qte") or 0) > 0:
            n = int(s["stock"] // a["qte"])
            limites.append((n, s.get("nom")))
            out["detail"].append({"accessoire": s.get("id"), "nom": s.get("nom"), "qte_unite": a["qte"], "unites": n})
    if limites:
        out["unites_faisables"], out["limite_par"] = min(limites, key=lambda x: x[0])
    return out


def _controle(c, cout, res, pr, stock, rent, agg):
    """Liste de controle du sas boutique : chaque case est verifiee par une donnee, jamais par une impression."""
    j = (agg.get("par_candidat") or {}).get(c["id"], {})
    mini = int(modele.hyp(rent, "impressions_min_sas", 1))
    p = c.get("prix", {}).get(c.get("canal") or "etsy")
    forces = {f.get("cle") for f in c.get("controles_forces") or []}
    lot = c.get("lot_vente") or 1
    mesure_ok = bool(cout.get("disponible") and cout.get("complet"))
    marge_connue = bool(res and p is not None and res.get("marge_pct") is not None)
    fiche_ok = bool(c.get("fiche", {}).get("titre") and c.get("fiche", {}).get("description"))
    cases = [
        ("mesure", "Tous les plateaux sont tranchés", mesure_ok,
         "mesure complète rattachée" if mesure_ok else ("mesure incomplète" if cout.get("disponible") else "aucun tranchage rattaché"),
         "mesurer", "Mesurer"),
        ("temps_humain", "Temps humain par pièce renseigné", c.get("min_unite") is not None,
         f"{c['min_unite']:g} min par pièce" if c.get("min_unite") is not None else "à chronométrer",
         "saisir_temps", "Saisir le temps"),
        ("prix", "Prix fixé sur le canal de vente", p is not None,
         f"{p:.2f} EUR" if p is not None else "aucun prix fixé", "fixer_prix", "Fixer le prix"),
        ("plancher", "Prix au-dessus du prix plancher",
         bool(p is not None and pr.get("plancher") is not None and p >= pr["plancher"] - 0.005),
         f"plancher {pr['plancher']:.2f} EUR" if pr.get("plancher") is not None else "plancher inconnu (coût non mesuré)",
         "fixer_prix", "Revoir le prix"),
        ("marge", "Marge cible atteinte", bool(marge_connue and res["marge_pct"] >= pr.get("marge_cible_pct", 0) - 0.05),
         f"marge {res['marge_pct']:.1f} % pour une cible de {pr.get('marge_cible_pct', 0):g} %" if marge_connue else "marge inconnue",
         "fixer_prix", "Revoir le prix"),
        ("eprouve", f"Imprimé pour de vrai ({mini} impression(s) réussie(s))", j.get("reussies", 0) >= mini,
         f"{j.get('reussies', 0)} impression(s) réussie(s) déclarée(s)", "declarer_impression", "Déclarer une impression"),
        ("matiere", "Filament et accessoires en stock pour un lot",
         bool(stock.get("unites_faisables") is not None and stock["unites_faisables"] >= lot),
         (f"de quoi faire {stock['unites_faisables']} unité(s)" + (f" (limite : {stock['limite_par']})" if stock.get("limite_par") else "")
          if stock.get("unites_faisables") is not None else "inconnu sans mesure"), "commander", "Voir les consommables"),
        ("fiche", "Titre et description rédigés", fiche_ok,
         "fiche rédigée" if fiche_ok else "titre ou description manquant", "completer_fiche", "Compléter la fiche"),
        ("photo", "Photos faites", bool(c.get("photo")),
         "photos déclarées faites" if c.get("photo") else "pas encore de photo", "ajouter_photo", "Déclarer les photos"),
        ("droits", "Droits vérifiés (police, modèle, image)", bool(c.get("droits_verifies")),
         c.get("droits_note") or ("vérifiés" if c.get("droits_verifies") else "à vérifier avant toute vente"),
         "verifier_droits", "Vérifier les droits"),
    ]
    out = [{"cle": k, "label": l, "ok": ok, "detail": d, "action": a, "action_label": al, "forcee": (k in forces and not ok)}
           for k, l, ok, d, a, al in cases]
    faites = sum(1 for x in out if x["ok"])
    ok = lambda *cles: all(x["ok"] for x in out if x["cle"] in cles)
    if c.get("statut") == "boutique":
        etape = "boutique"
    elif all(x["ok"] or x["forcee"] for x in out):
        etape = "pret"
    elif ok("mesure", "prix", "eprouve"):
        etape = "eprouve"
    elif ok("mesure", "prix"):
        etape = "prix"
    elif ok("mesure"):
        etape = "mesure"
    else:
        etape = "idee"
    suivante = next((x for x in out if not x["ok"] and not x["forcee"]), None)
    if suivante:
        prochaine = {"cle": suivante["cle"], "action": suivante["action"], "label": suivante["action_label"],
                     "detail": suivante["detail"]}
    elif c.get("statut") != "boutique":
        prochaine = {"cle": "boutique", "action": "ajouter_boutique", "label": "Ajouter à la boutique", "detail": ""}
    else:
        prochaine = None
    return {"cases": out, "faites": faites, "total": len(out), "restantes": len(out) - faites,
            "pret": all(x["ok"] for x in out), "pret_force": all(x["ok"] or x["forcee"] for x in out),
            "manquantes": [x["label"] for x in out if not x["ok"]], "prochaine": prochaine,
            "etape": etape, "etape_label": modele.ETAPES_LABEL[etape], "etape_rang": modele.ETAPES.index(etape)}


def _cout(c, etat, rent, agg):
    m = mcouts.mesure_active(c)
    iid = modele.imprimante(etat, (m or {}).get("imprimante") or c.get("imprimante"))["id"]
    coef = journal.coef_temps(agg, rent, iid) if (m or {}).get("origine") != "reel" else 1.0
    return mcouts.cout_revient(c, etat, rent, journal.reel_candidat(agg, c["id"]), coef)


def _sensibilite(c, etat, rent, agg, p, canal, cotis, pf, pp, ref):
    """Ce qui fait le plus bouger le net : chaque scenario recalcule TOUT avec une seule entree modifiee."""
    lot = c.get("lot_vente") or 1
    te = mcouts.taux_echec(c, rent, journal.reel_candidat(agg, c["id"]))["pct"]

    def rejouer(label, cle, modif_c=None, modif_e=None, prix=p):
        c2, e2 = copy.deepcopy(c), copy.deepcopy(etat)
        if modif_c:
            modif_c(c2)
        if modif_e:
            modif_e(e2)
        cout2 = _cout(c2, e2, rent, agg)
        if not cout2.get("disponible") or prix <= 0:
            return None
        r = mprix.resultat(prix, lot, cout2, canal, cotis, pf, pp)
        return {"cle": cle, "label": label, "prix": prix, "net": r["net"], "marge_pct": r["marge_pct"],
                "marge_h_machine": r["marge_h_machine"], "ecart_net": r["net"] - ref["net"]}

    def kwh(e):
        e["couts"]["electricite_kwh"] = e["couts"].get("electricite_kwh", 0) * 1.2

    def filament(e):
        for b in e.get("bobines", []):
            b["prix_kg"] = b.get("prix_kg", 0) * 1.2

    def echec(x):
        x["taux_echec_pct"] = min(95.0, te + 10.0)

    def humain(x):
        x["min_unite"] = (x.get("min_unite") or 0.0) + 1.0
    lignes = [rejouer("Prix - 1 EUR", "prix_moins_1", prix=p - 1.0),
              rejouer("Prix + 1 EUR", "prix_plus_1", prix=p + 1.0),
              rejouer("Taux d'échec + 10 points", "echec_plus_10", modif_c=echec),
              rejouer("Temps humain + 1 min par pièce", "humain_plus_1", modif_c=humain),
              rejouer("Filament + 20 %", "filament_plus_20", modif_e=filament),
              rejouer("Électricité + 20 %", "kwh_plus_20", modif_e=kwh)]
    lignes = [l for l in lignes if l]
    couts_seuls = [l for l in lignes if not l["cle"].startswith("prix_")]
    pire = min(couts_seuls, key=lambda l: l["ecart_net"])["cle"] if couts_seuls else None
    for l in lignes:
        l["principal"] = l["cle"] == pire
    return lignes


def heures_dispo(rent: dict, iid: str) -> dict:
    """Heures d'impression possibles par jour pour cette imprimante (saisie par imprimante, sinon hypothese generale)."""
    v = modele.num((rent.get("heures_dispo_par_imprimante") or {}).get(iid))
    if v is not None:
        return {"valeur": min(v, 24.0), "nature": "hypothese", "source": "saisie pour cette imprimante"}
    g = modele.hypotheses(rent)["heures_dispo_jour"]
    if g["valeur"] is not None:
        return {"valeur": min(g["valeur"], 24.0), "nature": "hypothese", "source": "hypothèse générale"}
    return {"valeur": None, "nature": "manquant", "source": "heures disponibles par jour non saisies"}


def analyser(c: dict, etat: dict, rent: dict, agg: dict, t: datetime, detail: bool = True) -> dict:
    """Tout ce qu'on sait d'un candidat a cet instant : cout, prix, marges, controle, stock, alertes."""
    couts = etat.get("couts", {}) or {}
    cout = _cout(c, etat, rent, agg)
    canal = modele.canal(rent, couts, c.get("canal"))
    cotis_h = modele.hypotheses(rent)["cotisations_pct"]
    cotis = cotis_h["valeur"] or 0.0
    cible = modele.num(couts.get("marge_cible_pct"), 0.0)
    pf, pp = c.get("port_facture") or 0.0, c.get("port_paye") or 0.0
    lot = c.get("lot_vente") or 1
    alertes = list(cout["alertes"]) + list(canal["alertes"])
    if cotis_h["valeur"] is None:
        alertes.append({"niveau": "info", "code": "cotisations_manquantes", "action": "saisir_hypotheses",
                        "message": "Cotisations et impôts non renseignés : tous les nets sont AVANT charges."})
    p_fixe = c.get("prix", {}).get(canal["id"])
    pr = {"marge_cible_pct": cible, "plancher": None, "plancher_tresorerie": None, "conseille": None, "arrondis": [],
          "fixe": p_fixe, "atteignable": None, "lot": lot}
    res = res_conseille = None
    par_canal, lots, sens = [], [], []
    if cout["disponible"]:
        pr["plancher"] = mprix.prix_plancher(lot, cout, canal, cotis, pf, pp)
        pr["plancher_tresorerie"] = mprix.prix_plancher(lot, cout, canal, cotis, pf, pp, complet=False)
        pr["conseille"] = mprix.prix_conseille(lot, cout, canal, cible, cotis, pf, pp)
        pr["atteignable"] = pr["conseille"] is not None
        pr["arrondis"] = [{"prix": a, "marge_pct": mprix.resultat(a, lot, cout, canal, cotis, pf, pp)["marge_pct"]}
                          for a in mprix.arrondis(pr["conseille"])]
        if pr["conseille"] is None:
            alertes.append({"niveau": "attention", "code": "marge_inatteignable", "action": "revoir_marge",
                            "message": f"Marge cible de {cible:g} % inatteignable sur {canal['nom']} : commission, "
                                       "cotisations et marge dépassent 100 % du prix."})
        else:
            res_conseille = mprix.resultat(pr["conseille"], lot, cout, canal, cotis, pf, pp)
        if p_fixe:
            res = mprix.resultat(p_fixe, lot, cout, canal, cotis, pf, pp)
            if pr["plancher"] is not None and p_fixe < pr["plancher"] - 0.005:
                alertes.append({"niveau": "bloquant", "code": "sous_plancher", "action": "fixer_prix",
                                "message": f"Prix fixé {p_fixe:.2f} EUR sous le prix plancher {pr['plancher']:.2f} EUR : "
                                           "chaque vente perd de l'argent."})
        if detail:
            for k in modele.canaux(rent, couts):
                pk = c.get("prix", {}).get(k["id"])
                pc = mprix.prix_conseille(lot, cout, k, cible, cotis, pf, pp)
                base = pk or pc
                par_canal.append({"canal": k["id"], "nom": k["nom"], "pct": k["pct"], "fixe_commande": k["fixe_commande"],
                                  "annonce": k["annonce"], "natures": k["natures"],
                                  "plancher": mprix.prix_plancher(lot, cout, k, cotis, pf, pp), "conseille": pc,
                                  "prix_fixe": pk, "base": "fixe" if pk else ("conseille" if pc else None),
                                  "resultat": mprix.resultat(base, lot, cout, k, cotis, pf, pp) if base else None})
            lots = mprix.table_lots(cout, canal, cible, cotis, pf, pp, tailles=(1, 2, 4, lot))
            base = res or res_conseille
            if base:
                sens = _sensibilite(c, etat, rent, agg, base["prix"], canal, cotis, pf, pp, base)
    stock = _stock(c, cout, etat, rent, agg)
    ctl = _controle(c, cout, res, pr, stock, rent, agg)
    ref = res or res_conseille                                 # sans prix fixe, on raisonne au prix conseille et on le dit
    mo_h = modele.num(couts.get("main_oeuvre_h"), 0.0)
    if ref and ref.get("gain_h_humaine") is not None and ref["gain_h_humaine"] < mo_h:
        alertes.append({"niveau": "attention", "code": "goulot_humain", "action": "saisir_temps",
                        "message": f"Ce produit paie ton heure {ref['gain_h_humaine']:.2f} EUR, sous ton taux de {mo_h:g} EUR/h : "
                                   "la limite est ton temps, pas la machine."})
    jc = (agg.get("par_candidat") or {}).get(c["id"], {})
    dates = [d for d in (modele.lire_date(c.get("date")), modele.lire_date(jc.get("derniere_impression")),
                         modele.lire_date(jc.get("derniere_vente"))) if d]
    sommeil = max(0, (t - max(dates)).days) if dates else None
    imp = modele.imprimante(etat, (mcouts.mesure_active(c) or {}).get("imprimante") or c.get("imprimante"))
    hd = heures_dispo(rent, imp["id"])
    capacite = None
    if cout["disponible"] and hd["valeur"] and cout["heures_machine_unite"]:
        par_jour = hd["valeur"] / cout["heures_machine_unite"]
        capacite = {"unites_jour": par_jour, "jours_pour_un_lot": math.ceil(lot / par_jour - 1e-9) if par_jour > 0 else None,
                    "formule": "heures disponibles par jour / heures machine par unité bonne", "nature": "hypothese"}
    return {"id": c["id"], "nom": c["nom"], "statut": c.get("statut", "actif"), "raison": c.get("raison", ""),
            "source": c.get("source"), "type_vente": c.get("type_vente"), "cree": c.get("cree"), "date": c.get("date"),
            "etape": ctl["etape"], "etape_label": ctl["etape_label"], "etape_rang": ctl["etape_rang"],
            "canal": canal, "lot_vente": lot, "imprimante": {"id": imp["id"], "nom": imp["nom"]},
            "cout": cout, "prix": pr, "resultat": res, "resultat_conseille": res_conseille,
            "base_resultat": "fixe" if res else ("conseille" if res_conseille else None),
            "marge_h_machine": ref["marge_h_machine"] if ref else None,
            "contribution_h_machine": ref["contribution_h_machine"] if ref else None,
            "gain_h_humaine": ref["gain_h_humaine"] if ref else None,
            "par_canal": par_canal, "lots": lots, "sensibilite": sens, "controle": ctl, "stock": stock,
            "capacite": capacite, "jours_sommeil": sommeil, "journal": jc or None,
            "nb_mesures": len(c.get("mesures") or []), "alertes": alertes, "_candidat": c}


# ---------------------------------------------------------------- vues de l'onglet
def classement(analyses: list) -> dict:
    """Carte Classement : candidats tries par marge nette par heure de machine (apres s'etre paye).
    Sans prix fixe, le calcul se fait au prix conseille et la ligne le dit (base = conseille)."""
    classes, incomplets = [], []
    for a in analyses:
        if a["statut"] == "ecarte":
            continue
        if a["marge_h_machine"] is None:
            incomplets.append({"id": a["id"], "nom": a["nom"], "etape_label": a["etape_label"],
                               "manque": a["controle"]["prochaine"]})
            continue
        r = a["resultat"] or a["resultat_conseille"]
        sous = a["prix"]["fixe"] and a["prix"]["plancher"] and a["prix"]["fixe"] < a["prix"]["plancher"] - 0.005
        if r["net"] <= 0 or sous:
            etiquette = "a_revoir"
        elif a["base_resultat"] == "conseille":
            etiquette = "prix_a_fixer"
        elif r["marge_pct"] is not None and r["marge_pct"] >= a["prix"]["marge_cible_pct"] - 0.05:
            etiquette = "a_pousser"
        else:
            etiquette = "sous_la_cible"
        classes.append({"id": a["id"], "nom": a["nom"], "statut": a["statut"], "etape": a["etape"],
                        "etape_label": a["etape_label"], "base": a["base_resultat"], "prix": r["prix"], "lot": r["lot"],
                        "net": r["net"], "marge_pct": r["marge_pct"], "marge_h_machine": r["marge_h_machine"],
                        "contribution_h_machine": r["contribution_h_machine"], "gain_h_humaine": r["gain_h_humaine"],
                        "heures_machine": r["heures_machine"], "cout_complet": r["cout_complet"],
                        "mesure_complete": a["cout"]["complet"], "etiquette": etiquette, "canal": a["canal"]["nom"]})
    classes.sort(key=lambda x: -x["marge_h_machine"])
    for i, x in enumerate(classes):
        x["rang"] = i + 1
    return {"classes": classes, "incomplets": incomplets,
            "note": "Marge nette par heure de machine, après main d'œuvre et amortissement. C'est un potentiel "
                    "« si tout se vend », pas une prévision de ventes."}


def a_pousser(analyses: list, rent: dict) -> dict:
    """Carte « A pousser avant les nouveaux » : ce qui est le plus pres de la boutique d'abord."""
    limite = int(modele.hyp(rent, "limite_en_cours", 3))
    alerte_j = modele.hyp(rent, "jours_sommeil_alerte", 14)
    lignes = []
    for a in analyses:
        if a["statut"] not in ("actif", "pause"):
            continue
        argent = (a["stock"]["fini"] * a["cout"]["unite"]["decaisse"]) if a["cout"]["disponible"] else None
        lignes.append({"id": a["id"], "nom": a["nom"], "statut": a["statut"], "etape": a["etape"],
                       "etape_label": a["etape_label"], "faites": a["controle"]["faites"], "total": a["controle"]["total"],
                       "restantes": a["controle"]["restantes"], "manquantes": a["controle"]["manquantes"],
                       "prochaine": a["controle"]["prochaine"], "jours_sommeil": a["jours_sommeil"],
                       "dort": a["jours_sommeil"] is not None and a["jours_sommeil"] >= alerte_j,
                       "marge_h_machine": a["marge_h_machine"], "base": a["base_resultat"],
                       "stock_fini": a["stock"]["fini"], "argent_qui_dort": argent})
    lignes.sort(key=lambda x: (x["statut"] != "actif", x["restantes"],
                               -(x["marge_h_machine"] if x["marge_h_machine"] is not None else -1e9),
                               -(x["jours_sommeil"] or 0)))
    en_cours = sum(1 for x in lignes if x["statut"] == "actif")
    return {"lignes": lignes, "en_cours": en_cours, "limite_en_cours": limite, "trop": en_cours > limite,
            "proches": sum(1 for x in lignes if x["statut"] == "actif" and x["restantes"] <= 2),
            "argent_qui_dort": sum(x["argent_qui_dort"] or 0.0 for x in lignes),
            "message": (f"{en_cours} candidats en cours pour une limite de {limite} : finis-en un avant d'en ouvrir un nouveau."
                        if en_cours > limite else "")}


def cout_cible(prix_vise: float, canal: dict, marge_cible_pct: float, cotis_pct: float, emballage: float, cout_h: float,
               prix_kg: float, hors_impression: float = 0.0, ratio_g_h: float | None = None) -> dict:
    """Idee -> budget a rebours : pour vendre prix_vise avec la marge cible, combien l'objet peut-il couter a imprimer ?
    cout complet maximal = prix x (1 - commission - cotisations - marge) - frais fixes de la commande - emballage."""
    t = (canal["pct"] + cotis_pct + marge_cible_pct) / 100.0
    maxi = prix_vise * (1.0 - t) - canal["annonce"] - canal["fixe_commande"] - emballage
    budget = maxi - hors_impression
    out = {"prix_vise": prix_vise, "cout_complet_max": maxi, "hors_impression": hors_impression,
           "budget_impression": budget, "passe": budget > 0,
           "h_max_sans_matiere": budget / cout_h if cout_h > 0 and budget > 0 else None,
           "g_max_sans_temps": budget / prix_kg * 1000.0 if prix_kg > 0 and budget > 0 else None,
           "h_max": None, "g_max": None, "ratio_g_h": ratio_g_h,
           "formule": "prix x (1 - commission % - cotisations % - marge cible %) - annonce - fixe de paiement - emballage "
                      "- accessoires et temps humain"}
    if ratio_g_h and budget > 0:
        par_h = ratio_g_h / 1000.0 * prix_kg + cout_h              # EUR depenses par heure d'impression a ce debit de matiere
        out["h_max"] = budget / par_h
        out["g_max"] = out["h_max"] * ratio_g_h
    return out
