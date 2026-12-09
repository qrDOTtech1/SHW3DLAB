"""Journal saisi par l'utilisateur : impressions terminees, ventes, achats. Seule source de verite commerciale :
rien n'est jamais deduit de sortie/jobs (un G-code tranche n'est ni imprime ni vendu)."""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from . import modele


def nouvelle_impression(d: dict, candidat: dict | None, cout: dict | None, t: datetime) -> dict:
    """Ligne d'impression terminee. `jeux` = nombre de jeux de plateaux (un jeu = tous les plateaux de la mesure).
    Les grammes et la duree prevus viennent de la mesure du candidat, les valeurs reelles de la saisie."""
    jeux = max(1, int(modele.num(d.get("jeux"), 1) or 1))
    bonnes = int(modele.num(d.get("pieces_bonnes"), 0) or 0)
    ratees = int(modele.num(d.get("pieces_ratees"), 0) or 0)
    if bonnes + ratees <= 0:
        raise ValueError("déclare au moins une pièce (bonne ou ratée)")
    cause = str(d.get("cause") or "")
    if cause and cause not in modele.CAUSES_ECHEC:
        raise ValueError(f"cause inconnue : {cause} ; connues : {list(modele.CAUSES_ECHEC)}")
    grammes = {}
    brut = d.get("grammes")
    if isinstance(brut, dict):
        grammes = {str(k): v for k, v in ((k, modele.num(v)) for k, v in brut.items()) if v}
    elif cout and cout.get("disponible"):
        pct = modele.num(d.get("pct_atteint"))
        f = min(1.0, pct / 100.0) if pct is not None else 1.0       # arret en cours de route : approximation lineaire
        grammes = {k: round(v * jeux * f, 2) for k, v in (cout.get("grammes_jeu_par_bobine") or {}).items()}
    prevue = None
    if cout and cout.get("disponible") and cout.get("heures_machine_jeu"):
        prevue = int(round(cout["heures_machine_jeu"] / (cout.get("coef_temps") or 1.0) * 3600 * jeux))
    reelle = modele.num(d.get("duree_reelle_s"))
    return {"id": modele.nouvel_id("i"), "t": str(d.get("t") or modele.maintenant_txt(t)),
            "candidat": (candidat or {}).get("id"), "nom": (candidat or {}).get("nom") or str(d.get("nom") or "")[:80],
            "imprimante": str(d.get("imprimante") or (candidat or {}).get("imprimante") or "") or None,
            "jeux": jeux, "pieces_bonnes": bonnes, "pieces_ratees": ratees, "cause": cause or None,
            "pct_atteint": modele.num(d.get("pct_atteint")), "duree_reelle_s": int(reelle) if reelle else None,
            "duree_prevue_s": prevue, "grammes": grammes, "deduit": False, "note": str(d.get("note") or "")[:300]}


def deduire_stock(etat: dict, ligne: dict, t: datetime) -> list:
    """Deduit le filament de l'impression declaree, comme /api/consommer (restant borne a 0, ligne d'historique), avec en
    plus l'identifiant de bobine et la reference de l'impression. Renvoie les deductions faites."""
    faites = []
    for bid, g in (ligne.get("grammes") or {}).items():
        b = modele.bobine(etat, bid)
        if not b or not g:
            continue
        b["restant_g"] = round(max(0.0, float(b.get("restant_g", 0)) - g), 1)
        etat.setdefault("historique", []).append({
            "t": modele.maintenant_txt(t), "bobine": b.get("nom"), "g": g,
            "libelle": f"Rentabilité : {ligne.get('nom') or 'impression'} x{ligne['pieces_bonnes'] + ligne['pieces_ratees']}",
            "bobine_id": bid, "impression": ligne["id"]})
        faites.append({"bobine": bid, "g": g, "restant_g": b["restant_g"]})
    ligne["deduit"] = bool(faites)
    return faites


def nouvelle_vente(d: dict, candidat: dict | None, analyse: dict | None, t: datetime) -> dict:
    """Ligne de vente. `encaisse` = tout ce que le client a paye (port compris). Le cout de revient du moment est
    recopie dans la ligne : une hausse de cout ulterieure ne reecrit pas le passe."""
    qte = int(modele.num(d.get("qte"), 0) or 0)
    encaisse = modele.num(d.get("encaisse"))
    if qte <= 0 or encaisse is None:
        raise ValueError("une vente demande une quantité (> 0) et un montant encaissé")
    cout = (analyse or {}).get("cout") or {}
    snap = None
    if cout.get("disponible"):
        u, c = cout["unite"], cout["commande"]
        snap = {"decaisse": qte * u["decaisse"] + c["decaisse"], "complet": qte * u["complet"] + c["complet"],
                "amortissement": qte * u["amortissement"], "humain": qte * u["humain"] + c["humain"],
                "complet_mesure": bool(cout.get("complet"))}
    return {"id": modele.nouvel_id("v"), "t": str(d.get("t") or modele.maintenant_txt(t)),
            "candidat": (candidat or {}).get("id"), "nom": (candidat or {}).get("nom") or str(d.get("nom") or "")[:80],
            "qte": qte, "canal": str(d.get("canal") or (candidat or {}).get("canal") or "etsy"), "encaisse": encaisse,
            "frais_reels": modele.num(d.get("frais_reels")), "port_paye": modele.num(d.get("port_paye"), 0.0),
            "couts": snap, "note": str(d.get("note") or "")[:300]}


def nouvel_achat(d: dict, t: datetime) -> dict:
    montant = modele.num(d.get("montant"))
    if montant is None:
        raise ValueError("un achat demande un montant")
    nature = str(d.get("nature") or "autre")
    if nature not in ("bobine", "accessoire", "machine", "autre"):
        raise ValueError("nature d'achat : bobine, accessoire, machine ou autre")
    return {"id": modele.nouvel_id("a"), "t": str(d.get("t") or modele.maintenant_txt(t)), "nature": nature,
            "montant": montant, "libelle": str(d.get("libelle") or "")[:120], "ref": str(d.get("ref") or "")[:60] or None,
            "grammes": modele.num(d.get("grammes"))}


def _frais_vente(v: dict, rent: dict, couts: dict) -> tuple:
    """Frais d'une vente : reels s'ils ont ete saisis, sinon calcules avec les frais du canal (et signales)."""
    if v.get("frais_reels") is not None:
        return v["frais_reels"], "mesure"
    c = modele.canal(rent, couts, v.get("canal"))
    return c["annonce"] + c["fixe_commande"] + v["encaisse"] * c["pct"] / 100.0, "calcul"


def agreger(rent: dict, etat: dict, t: datetime) -> dict:
    """Ce que dit le journal : par candidat, par imprimante, et globalement."""
    couts = etat.get("couts", {}) or {}
    cotis = modele.hyp(rent, "cotisations_pct", 0.0)
    par_c: dict = {}
    par_i: dict = {}

    def cand(cid):
        return par_c.setdefault(cid or "?", {"impressions": 0, "reussies": 0, "pieces": 0, "bonnes": 0, "ratees": 0, "causes": {},
                                             "vendues": 0, "commandes": 0, "encaisse": 0.0, "derniere_impression": None,
                                             "derniere_vente": None, "heures": 0.0})

    def impr(iid):                                   # une imprimante absente ou inconnue = la premiere du parc
        return par_i.setdefault(modele.imprimante(etat, iid)["id"], {"impressions": 0, "pieces": 0, "ratees": 0, "heures": 0.0, "heures_7j": 0.0,
                                             "heures_30j": 0.0, "heures_reelles": 0, "ratios": [], "net_avant_amortissement": 0.0})

    for i in rent.get("impressions", []):
        c, p = cand(i.get("candidat")), impr(i.get("imprimante"))
        n = (i.get("pieces_bonnes") or 0) + (i.get("pieces_ratees") or 0)
        c["impressions"] += 1; c["pieces"] += n; c["bonnes"] += i.get("pieces_bonnes") or 0; c["ratees"] += i.get("pieces_ratees") or 0
        if (i.get("pieces_bonnes") or 0) > 0 and not (i.get("pieces_ratees") or 0):
            c["reussies"] += 1
        if i.get("cause"):
            c["causes"][i["cause"]] = c["causes"].get(i["cause"], 0) + 1
        c["derniere_impression"] = max(c["derniere_impression"] or "", i.get("t") or "") or None
        s = i.get("duree_reelle_s") or i.get("duree_prevue_s") or 0
        h = s / 3600.0
        c["heures"] += h
        p["impressions"] += 1; p["pieces"] += n; p["ratees"] += i.get("pieces_ratees") or 0; p["heures"] += h
        if i.get("duree_reelle_s"):
            p["heures_reelles"] += 1
            if i.get("duree_prevue_s") and not i.get("pct_atteint"):
                p["ratios"].append(i["duree_reelle_s"] / i["duree_prevue_s"])
        d = modele.lire_date(i.get("t"))
        if d:
            if t - d <= timedelta(days=7):
                p["heures_7j"] += h
            if t - d <= timedelta(days=30):
                p["heures_30j"] += h
    ventes = {"n": 0, "unites": 0, "encaisse": 0.0, "frais": 0.0, "frais_calcules": 0, "port_paye": 0.0, "charges": 0.0,
              "cout_decaisse": 0.0, "cout_complet": 0.0, "sans_cout": 0, "marge_tresorerie": 0.0, "net": 0.0}
    mois: dict = {}
    cand_imp = {cid: c.get("imprimante") for cid, c in (rent.get("candidats") or {}).items()}
    for v in rent.get("ventes", []):
        c = cand(v.get("candidat"))
        frais, nat = _frais_vente(v, rent, couts)
        charges = v["encaisse"] * cotis / 100.0
        snap = v.get("couts")
        c["vendues"] += v["qte"]; c["commandes"] += 1; c["encaisse"] += v["encaisse"]
        c["derniere_vente"] = max(c["derniere_vente"] or "", v.get("t") or "") or None
        k = (v.get("t") or "")[:7] or "?"
        m = mois.setdefault(k, {"mois": k, "commandes": 0, "unites": 0, "encaisse": 0.0, "frais": 0.0, "port_paye": 0.0,
                                "charges": 0.0, "cout_decaisse": 0.0, "cout_complet": 0.0, "achats": 0.0, "sans_cout": 0})
        for cible in (ventes, m):
            cible["unites"] += v["qte"]; cible["encaisse"] += v["encaisse"]; cible["frais"] += frais
            cible["port_paye"] += v.get("port_paye") or 0.0; cible["charges"] += charges
            if snap:
                cible["cout_decaisse"] += snap["decaisse"]; cible["cout_complet"] += snap["complet"]
            else:
                cible["sans_cout"] += 1
        ventes["n"] += 1; m["commandes"] += 1
        if nat == "calcul":
            ventes["frais_calcules"] += 1
        if snap:
            impr(cand_imp.get(v.get("candidat")))["net_avant_amortissement"] += \
                v["encaisse"] - frais - charges - (v.get("port_paye") or 0.0) - snap["complet"] + snap["amortissement"]
    achats = {"n": 0, "total": 0.0, "par_nature": {}}
    for a in rent.get("achats", []):
        achats["n"] += 1; achats["total"] += a["montant"]
        achats["par_nature"][a["nature"]] = achats["par_nature"].get(a["nature"], 0.0) + a["montant"]
        k = (a.get("t") or "")[:7] or "?"
        mois.setdefault(k, {"mois": k, "commandes": 0, "unites": 0, "encaisse": 0.0, "frais": 0.0, "port_paye": 0.0, "charges": 0.0,
                            "cout_decaisse": 0.0, "cout_complet": 0.0, "achats": 0.0, "sans_cout": 0})["achats"] += a["montant"]
    fixes = sum(modele.num(x.get("montant"), 0.0) for x in rent.get("charges_fixes", []))
    for m in mois.values():
        recette = m["encaisse"] - m["frais"] - m["port_paye"] - m["charges"]
        m["marge_tresorerie"] = recette - m["cout_decaisse"]         # encaisse - frais - ce que les unites vendues ont coute a sortir
        m["net"] = recette - m["cout_complet"]
        m["charges_fixes"] = fixes
        m["resultat"] = m["marge_tresorerie"] - fixes
        m["tresorerie"] = recette - m["achats"]                      # argent reellement entre moins argent reellement sorti
    recette = ventes["encaisse"] - ventes["frais"] - ventes["port_paye"] - ventes["charges"]
    ventes["marge_tresorerie"] = recette - ventes["cout_decaisse"]
    ventes["net"] = recette - ventes["cout_complet"]
    for c in par_c.values():
        c["taux_echec"] = c["ratees"] / c["pieces"] if c["pieces"] else None
        c["taux_echec_texte"] = f"{c['ratees']} jetée(s) sur {c['pieces']}" if c["pieces"] else "aucune impression déclarée"
        c["intervalle"] = wilson(c["ratees"], c["pieces"]) if c["pieces"] >= 10 else None
    for p in par_i.values():
        p["coef_temps"] = statistics.median(p["ratios"]) if len(p["ratios"]) >= 3 else None
        p["coef_n"] = len(p["ratios"])
        del p["ratios"]
    return {"par_candidat": par_c, "par_imprimante": par_i, "ventes": ventes, "achats": achats,
            "mois": sorted(mois.values(), key=lambda m: m["mois"], reverse=True),
            "charges_fixes_mois": fixes, "cotisations_pct": cotis,
            "tresorerie": recette - achats["total"],
            "vide": not (rent.get("impressions") or rent.get("ventes") or rent.get("achats"))}


def wilson(echecs: int, n: int, z: float = 1.96) -> list | None:
    """Fourchette a 95 % d'un taux observe (intervalle de Wilson) : honnete avec les petits nombres."""
    if n <= 0:
        return None
    p = echecs / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [max(0.0, c - m), min(1.0, c + m)]


def reel_candidat(agg: dict, cid: str) -> dict | None:
    c = (agg.get("par_candidat") or {}).get(cid)
    return {"pieces": c["pieces"], "ratees": c["ratees"], "impressions": c.get("impressions", 0)} if c else None   # impressions : seuil du taux reel


def coef_temps(agg: dict, rent: dict, iid: str | None) -> float:
    """Ecart median duree reelle / duree tranchee de cette imprimante (1.0 tant qu'il n'y a pas 3 impressions chronometrees
    ou si le reglage appliquer_calage vaut 0)."""
    if not modele.hyp(rent, "appliquer_calage", 1):
        return 1.0
    p = (agg.get("par_imprimante") or {}).get(iid)
    return (p or {}).get("coef_temps") or 1.0
