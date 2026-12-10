"""Consommables : valeur du stock, rythme de consommation, couverture, reapprovisionnement, fins de bobine, accessoires.

Le stock de filament (cle "bobines") et l'historique (cle "historique") sont ceux de l'onglet Atelier (section Bobines). L'historique note la
bobine par son NOM (et, pour les deductions faites depuis Rentabilite, aussi par son id) : un renommage casse l'ancien lien,
c'est pourquoi le rythme n'est affiche qu'avec assez de lignes, toujours avec la taille de l'echantillon."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from . import modele

RYTHME_MIN_LIGNES = 5
RYTHME_MIN_JOURS = 14


def rythme(etat: dict, rent: dict, t: datetime) -> dict:
    """Grammes par jour et par bobine sur la fenetre glissante. Affiche seulement avec au moins 5 deductions et un
    historique d'au moins 14 jours ; sinon disponible=False et la raison."""
    fen = int(modele.hyp(rent, "fenetre_rythme_j", 30))
    lignes = [(modele.lire_date(h.get("t")), h) for h in etat.get("historique", []) if modele.num(h.get("g"))]
    lignes = [(d, h) for d, h in lignes if d]
    if not lignes:
        return {"disponible": False, "n": 0, "jours": 0, "fenetre_j": fen, "par_bobine": {}, "total_g_j": None,
                "message": "Aucune consommation enregistrée : déclare tes impressions terminées (onglet Imprimer ou journal)."}
    debut = min(d for d, _ in lignes)
    anciennete = max(0.0, (t - debut).total_seconds() / 86400.0)
    dans = [(d, h) for d, h in lignes if t - d <= timedelta(days=fen)]
    jours = min(float(fen), anciennete)
    ok = len(dans) >= RYTHME_MIN_LIGNES and anciennete >= RYTHME_MIN_JOURS
    par: dict = {}
    noms = {b.get("nom"): b.get("id") for b in etat.get("bobines", [])}
    orphelines = 0
    for _, h in dans:
        bid = h.get("bobine_id") if modele.bobine(etat, h.get("bobine_id")) else noms.get(h.get("bobine"))
        if not bid:
            orphelines += 1
            continue
        par[bid] = par.get(bid, 0.0) + float(h["g"])
    if not ok:
        return {"disponible": False, "n": len(dans), "jours": round(anciennete, 1), "fenetre_j": fen, "par_bobine": {},
                "total_g_j": None, "orphelines": orphelines,
                "message": f"Historique insuffisant : {len(dans)} déduction(s) sur {anciennete:.0f} jour(s). "
                           f"Il en faut au moins {RYTHME_MIN_LIGNES} sur {RYTHME_MIN_JOURS} jours pour parler de rythme."}
    return {"disponible": True, "n": len(dans), "jours": round(jours, 1), "fenetre_j": fen, "orphelines": orphelines,
            "par_bobine": {k: v / jours for k, v in par.items()}, "total_g_j": sum(par.values()) / jours,
            "message": f"Rythme calculé sur {len(dans)} déduction(s) en {jours:.0f} jour(s)."
                       + (f" {orphelines} ligne(s) ignorée(s) : bobine renommée ou supprimée." if orphelines else ""),
            "formule": "grammes déduits dans la fenêtre / nombre de jours de la fenêtre"}


def besoins(analyses: list) -> dict:
    """Besoin de fabrication connu, par bobine : (stock cible - stock fini + commandes en attente) x grammes par unite.
    Uniquement a partir de ce que l'utilisateur a saisi (stock cible, commandes) : aucune demande n'est supposee."""
    par: dict = {}
    detail = []
    for a in analyses:
        if a["statut"] == "ecarte" or not a["cout"]["disponible"]:
            continue
        c = a.get("_candidat") or {}
        cible = modele.num(c.get("stock_cible"))
        attente = modele.num(c.get("commandes_en_attente"), 0.0)
        unites = max(0.0, (cible or 0.0) - a["stock"]["fini"]) + attente
        if unites <= 0:
            continue
        g = {}
        for bid, gu in a["cout"]["grammes_par_bobine"].items():
            g[bid] = gu * unites
            par[bid] = par.get(bid, 0.0) + gu * unites
        detail.append({"id": a["id"], "nom": a["nom"], "unites": unites, "grammes": g})
    return {"par_bobine": par, "detail": detail}


def etat_stock(etat: dict, rent: dict, analyses: list, t: datetime) -> dict:
    """La carte Consommables complete."""
    conf = (rent.get("confirmations") or {}).get("stock")
    nat = "saisie" if conf else "a_confirmer"
    ry = rythme(etat, rent, t)
    bes = besoins(analyses)
    reserve = modele.hyp(rent, "reserve_bobine_g", 0.0)
    seuil_fin = modele.hyp(rent, "seuil_fin_bobine_g", 150.0)
    delai = modele.hypotheses(rent)["delai_reappro_j"]
    horizon = modele.hyp(rent, "horizon_reappro_j", 30)
    bobines, courses, alertes = [], [], []
    valeur_fil = 0.0
    for b in etat.get("bobines", []):
        restant = float(modele.num(b.get("restant_g"), 0.0))
        prix_kg = float(modele.num(b.get("prix_kg"), 0.0))
        initial = float(modele.num(b.get("initial_g"), 0.0)) or 1000.0
        dispo = max(0.0, restant - reserve)
        valeur = restant / 1000.0 * prix_kg
        valeur_fil += valeur
        r = ry["par_bobine"].get(b.get("id")) if ry["disponible"] else None
        besoin = bes["par_bobine"].get(b.get("id"), 0.0)
        couverture = dispo / r if r else None
        point = (r * delai["valeur"] + reserve) if (r and delai["valeur"] is not None) else None
        raisons = []
        if besoin > dispo + 1e-9:
            raisons.append(f"besoin connu de {besoin:.0f} g pour {dispo:.0f} g disponibles")
        if point is not None and restant <= point:
            raisons.append(f"stock sous le point de commande ({point:.0f} g = rythme x délai + réserve)")
        if restant <= 0:
            raisons.append("bobine vide")
        manque = max(0.0, besoin + (r * horizon if r else 0.0) - dispo)      # besoin connu + rythme sur l'horizon - disponible
        nb = max(1, math.ceil(manque / initial - 1e-9)) if raisons else 0
        fin = 0 < restant <= seuil_fin
        finir = []
        if fin:
            for a in analyses:
                if a["statut"] == "ecarte" or not a["cout"]["disponible"]:
                    continue
                jeu = a["cout"]["grammes_jeu_par_bobine"]
                g = jeu.get(b.get("id"))
                if not g or any(k != b.get("id") and (modele.bobine(etat, k) or {}).get("restant_g", 0) - reserve < v * 1.05
                                for k, v in jeu.items()):
                    continue
                jeux = int(dispo // (g * 1.05))
                if jeux >= 1:
                    finir.append({"id": a["id"], "nom": a["nom"], "jeux": jeux, "unites": jeux * a["cout"]["pieces"],
                                  "grammes": jeux * g, "reste_apres_g": restant - jeux * g,
                                  "marge_h_machine": a["marge_h_machine"]})
            finir.sort(key=lambda x: (x["reste_apres_g"], -(x["marge_h_machine"] or 0)))
        usages = []
        for a in analyses:
            gu = a["cout"]["grammes_par_bobine"].get(b.get("id")) if a["cout"]["disponible"] else None
            if gu and a["statut"] != "ecarte":
                usages.append({"id": a["id"], "nom": a["nom"], "g_unite": gu, "unites_faisables": int(dispo // gu)})
        ligne = {"id": b.get("id"), "nom": b.get("nom"), "marque": b.get("marque"), "matiere": b.get("matiere"),
                 "couleur": b.get("couleur"), "restant_g": restant, "initial_g": initial,
                 "pct": 100.0 * restant / initial if initial else None, "prix_kg": prix_kg, "valeur": valeur,
                 "disponible_g": dispo, "nature": nat, "rythme_g_j": r, "couverture_j": couverture,
                 "rupture_le": (t + timedelta(days=couverture)).strftime("%Y-%m-%d") if couverture is not None else None,
                 "point_commande_g": point, "besoin_g": besoin, "a_commander": bool(raisons), "raisons": raisons,
                 "bobines_a_commander": nb, "fin_de_bobine": fin, "finir_avec": finir[:5], "usages": usages}
        bobines.append(ligne)
        if raisons:
            courses.append({"genre": "filament", "ref": b.get("id"), "quoi": f"{b.get('matiere', '')} {b.get('nom', '')}".strip(),
                            "combien": nb, "unite": f"bobine(s) de {initial:.0f} g", "pourquoi": " ; ".join(raisons),
                            "cout_estime": nb * initial / 1000.0 * prix_kg, "nature_cout": "calcul"})
    acc_out, valeur_acc = [], 0.0
    conso_unite: dict = {}
    for a in analyses:
        for x in (a.get("_candidat") or {}).get("consommables") or []:
            if x.get("accessoire"):
                conso_unite.setdefault(x["accessoire"], []).append({"id": a["id"], "nom": a["nom"], "qte": x.get("qte") or 0})
    for a in rent.get("accessoires", []):
        st, pu, seuil = modele.num(a.get("stock")), modele.num(a.get("prix_unitaire"), 0.0), modele.num(a.get("seuil"))
        val = (st or 0.0) * pu
        valeur_acc += val
        bas = st is not None and seuil is not None and st <= seuil
        acc_out.append({"id": a.get("id"), "nom": a.get("nom"), "stock": st, "prix_unitaire": pu, "seuil": seuil, "valeur": val,
                        "a_commander": bas, "compte_le": a.get("compte_le"), "utilise_par": conso_unite.get(a.get("id"), []),
                        "nature": "saisie" if st is not None else "manquant"})
        if bas:
            courses.append({"genre": "accessoire", "ref": a.get("id"), "quoi": a.get("nom"), "combien": None, "unite": "",
                            "pourquoi": f"stock de {st:g} sous le seuil de {seuil:g}", "cout_estime": None, "nature_cout": "manquant"})
    finis = sum(a["stock"]["fini"] * a["cout"]["unite"]["decaisse"] for a in analyses if a["cout"]["disponible"])
    if not conf:
        alertes.append({"niveau": "attention", "code": "stock_a_confirmer", "action": "confirmer_stock",
                        "message": "Stock de filament jamais confirmé : les grammes et les prix affichés sont peut-être encore "
                                   "ceux de l'installation. Pèse tes bobines, corrige-les dans l'onglet Atelier (section Bobines), puis confirme."})
    if not ry["disponible"]:
        alertes.append({"niveau": "info", "code": "rythme_indisponible", "action": "declarer_impression", "message": ry["message"]})
    if delai["valeur"] is None:
        alertes.append({"niveau": "info", "code": "delai_reappro_manquant", "action": "saisir_hypotheses",
                        "message": "Délai de livraison du filament non saisi : pas de point de commande calculable."})
    return {"confirme_le": conf, "nature": nat, "rythme": ry, "besoins": bes["detail"], "bobines": bobines,
            "accessoires": acc_out, "courses": courses,
            "valeur": {"filament": valeur_fil, "accessoires": valeur_acc, "produits_finis": finis,
                       "total": valeur_fil + valeur_acc + finis, "nature": nat,
                       "formule": "somme restant_g / 1000 x prix_kg + stock d'accessoires x prix + produits finis x coût décaissé"},
            "reserve_bobine_g": reserve, "delai_reappro_j": delai["valeur"], "alertes": alertes}


def texte_courses(courses: list) -> str:
    """Liste de courses a copier."""
    if not courses:
        return "Rien à commander d'après les données saisies."
    out = []
    for c in courses:
        q = f"{c['combien']} {c['unite']}".strip() if c.get("combien") else "quantité à décider"
        out.append(f"- {c['quoi']} : {q} ({c['pourquoi']})")
    return "\n".join(out)


def peser(etat: dict, rent: dict, bid: str, grammes_mesures: float, t: datetime) -> dict:
    """Inventaire pese : recale restant_g sur le poids mesure (filament seul, tare deduite par l'utilisateur) et garde
    l'ecart. Ce n'est PAS une consommation : rien n'est ajoute a l'historique des impressions."""
    b = modele.bobine(etat, bid)
    if not b:
        raise KeyError("bobine inconnue")
    g = modele.num(grammes_mesures)
    if g is None:
        raise ValueError("poids mesuré invalide")
    avant = float(b.get("restant_g", 0))
    b["restant_g"] = round(g, 1)
    ligne = {"t": modele.maintenant_txt(t), "bobine": bid, "nom": b.get("nom"), "avant_g": avant, "apres_g": b["restant_g"],
             "ecart_g": round(b["restant_g"] - avant, 1)}
    rent.setdefault("pesees", []).append(ligne)
    rent["pesees"] = rent["pesees"][-200:]
    return ligne
