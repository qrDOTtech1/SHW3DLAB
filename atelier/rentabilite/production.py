"""Produire au mieux : parc d'imprimantes (cout horaire, occupation, remboursement) et lot a lancer.

Aucune fonction d'ici ne parle a une imprimante : le lot propose est une liste, le lancement reste un bouton de
l'utilisateur dans l'onglet Impression, suivi de sa confirmation."""
from __future__ import annotations

import math
from datetime import datetime

from . import candidats as mcand
from . import couts as mcouts
from . import modele


def parc(etat: dict, rent: dict, agg: dict, analyses: list, t: datetime) -> dict:
    """Carte Parc et capacite : une ligne par imprimante."""
    couts = etat.get("couts", {}) or {}
    out, alertes = [], []
    liste = modele.imprimantes(etat)
    for imp in liste:
        ch = mcouts.cout_horaire(imp, couts)
        j = (agg.get("par_imprimante") or {}).get(imp["id"], {})
        hd = mcand.heures_dispo(rent, imp["id"])
        occ = None
        if hd["valeur"]:
            occ = {"sur_7j_pct": 100.0 * j.get("heures_7j", 0.0) / (hd["valeur"] * 7),
                   "sur_30j_pct": 100.0 * j.get("heures_30j", 0.0) / (hd["valeur"] * 30),
                   "formule": "heures d'impression déclarées / (heures disponibles par jour x jours)"}
        affectes = [a for a in analyses if a["imprimante"]["id"] == imp["id"] and a["statut"] != "ecarte"]
        avec = [a for a in affectes if a["marge_h_machine"] is not None]
        meilleur = max(avec, key=lambda a: a["marge_h_machine"]) if avec else None
        rembourse = j.get("net_avant_amortissement", 0.0)
        reste = max(0.0, imp["prix_achat"] - rembourse)
        unites = None
        if meilleur:
            r = meilleur["resultat"] or meilleur["resultat_conseille"]
            par_unite = r["net_avant_amortissement"] / r["lot"]
            if par_unite > 0:
                unites = {"id": meilleur["id"], "nom": meilleur["nom"], "base": meilleur["base_resultat"],
                          "net_avant_amortissement_unite": par_unite, "unites": math.ceil(reste / par_unite - 1e-9),
                          "heures": math.ceil(reste / par_unite - 1e-9) * meilleur["cout"]["heures_machine_unite"],
                          "formule": "reste à rembourser / (net par unité + part d'amortissement déjà comptée dans le coût)"}
        potentiel = None
        if hd["valeur"] and meilleur and meilleur["marge_h_machine"] > 0:
            libres = max(0.0, hd["valeur"] * 30 - j.get("heures_30j", 0.0))
            potentiel = {"heures_libres_30j": libres, "eur": libres * meilleur["marge_h_machine"], "produit": meilleur["nom"],
                         "note": "Potentiel de production si tout se vendait, pas une prévision de ventes."}
        out.append({"id": imp["id"], "nom": imp["nom"], "modele": imp["modele"], "origine": imp["origine"],
                    "prix_achat": imp["prix_achat"], "vie_h": imp["vie_h"], "usure_eur_h": imp["usure_eur_h"],
                    "puissance_w": imp["puissance_w"], "couleurs": imp["couleurs"], "plateau_mm": imp["plateau_mm"],
                    "natures": imp["natures"], "cout_horaire": ch, "heures_dispo_jour": hd,
                    "journal": {"impressions": j.get("impressions", 0), "heures": j.get("heures", 0.0),
                                "heures_7j": j.get("heures_7j", 0.0), "heures_30j": j.get("heures_30j", 0.0),
                                "pieces": j.get("pieces", 0), "ratees": j.get("ratees", 0)},
                    "coef_temps": {"valeur": j.get("coef_temps"), "n": j.get("coef_n", 0),
                                   "message": ("durée réelle / durée tranchée, médiane" if j.get("coef_temps") else
                                               "il faut 3 impressions avec durée réelle pour caler les temps")},
                    "occupation": occ,
                    "usure_vie_pct": 100.0 * j.get("heures", 0.0) / imp["vie_h"] if imp["vie_h"] else None,
                    "remboursement": {"prix_achat": imp["prix_achat"], "rembourse": rembourse, "reste": reste,
                                      "pct": 100.0 * min(1.0, rembourse / imp["prix_achat"]) if imp["prix_achat"] else None,
                                      "pour_finir": unites, "nature": "mesure" if rembourse else "manquant",
                                      "note": "Somme, sur les ventes déclarées des produits affectés à cette machine, du net "
                                              "avant amortissement (sinon la machine serait payée deux fois)."},
                    "candidats": [{"id": a["id"], "nom": a["nom"], "marge_h_machine": a["marge_h_machine"]} for a in affectes],
                    "potentiel": potentiel})
        if hd["valeur"] is None:
            alertes.append({"niveau": "info", "code": "heures_dispo_manquantes", "action": "saisir_hypotheses",
                            "message": f"{imp['nom']} : heures d'impression possibles par jour non saisies (capacité et délais indisponibles)."})
    if liste and liste[0]["origine"] == "couts":
        alertes.append({"niveau": "info", "code": "parc_depuis_couts", "action": "ouvrir_impression",
                        "message": "Aucune imprimante déclarée : une machine unique est reconstituée depuis les Coûts de l'atelier (onglet Rentabilité)."})
    return {"imprimantes": out, "alertes": alertes}


def lot_a_lancer(etat: dict, rent: dict, analyses: list, fenetres: dict | None = None, t: datetime | None = None,
                 nuit: bool = False) -> dict:
    """Avec les heures donnees par imprimante et le filament en stock, quels jeux de plateaux rapportent le plus ?

    Remplissage glouton par marge nette par heure de machine decroissante, sous contraintes : duree du jeu de plateaux
    dans la fenetre restante, grammes disponibles par bobine (reserve deduite), besoin connu du candidat. SANS besoin
    saisi (stock cible, commandes en attente), un candidat est plafonne a UN jeu de plateaux et la ligne le dit :
    on ne fabrique pas un stock que personne n'a demande. nuit=True ecarte les candidats non autorises la nuit."""
    fenetres = {str(k): modele.num(v) for k, v in (fenetres or {}).items()}
    reserve = modele.hyp(rent, "reserve_bobine_g", 0.0)
    dispo = {b.get("id"): max(0.0, float(modele.num(b.get("restant_g"), 0.0)) - reserve) for b in etat.get("bobines", [])}
    parc_ = modele.imprimantes(etat)
    reste = {}
    manque_fenetre = []
    for imp in parc_:
        h = fenetres.get(imp["id"])
        if h is None:
            hd = mcand.heures_dispo(rent, imp["id"])["valeur"]
            if hd is None:
                manque_fenetre.append(imp["nom"])
                continue
            h = hd
        reste[imp["id"]] = h
    eligibles, ecartes = [], []
    for a in analyses:
        if a["statut"] in ("ecarte", "pause"):
            continue
        cout = a["cout"]
        if not (cout["disponible"] and cout["complet"]):
            ecartes.append({"id": a["id"], "nom": a["nom"], "raison": "mesure absente ou incomplète"})
            continue
        if a["marge_h_machine"] is None or a["marge_h_machine"] <= 0:
            ecartes.append({"id": a["id"], "nom": a["nom"], "raison": "marge nulle ou négative au prix actuel"})
            continue
        c = a.get("_candidat") or {}
        if nuit and c.get("nuit_autorisee") is not True:
            ecartes.append({"id": a["id"], "nom": a["nom"], "raison": "non autorisé la nuit (à cocher après une impression réussie de jour)"})
            continue
        cible, attente = modele.num(c.get("stock_cible")), modele.num(c.get("commandes_en_attente"), 0.0)
        besoin = max(0.0, (cible or 0.0) - a["stock"]["fini"]) + attente
        connu = cible is not None or attente > 0
        if connu and besoin <= 0:
            ecartes.append({"id": a["id"], "nom": a["nom"], "raison": "stock cible déjà atteint"})
            continue
        jeux_max = math.ceil(besoin / (cout["pieces"] * (1 - cout["taux_echec"]["taux"])) - 1e-9) if connu else 1
        eligibles.append((a, jeux_max, connu, besoin))
    eligibles.sort(key=lambda x: -x[0]["marge_h_machine"])
    lots = []
    for a, jeux_max, connu, besoin in eligibles:
        cout = a["cout"]
        iid = a["imprimante"]["id"]
        if iid not in reste:
            ecartes.append({"id": a["id"], "nom": a["nom"], "raison": "aucune fenêtre d'heures pour son imprimante"})
            continue
        h_jeu = cout["heures_machine_jeu"]
        par_temps = int(reste[iid] // h_jeu) if h_jeu > 0 else jeux_max
        par_matiere = min((int(dispo.get(b, 0.0) // g) if g > 0 else jeux_max) for b, g in cout["grammes_jeu_par_bobine"].items())
        jeux = max(0, min(jeux_max, par_temps, par_matiere))
        if jeux <= 0:
            limite = "le filament en stock" if par_matiere <= 0 else "la fenêtre d'heures (un jeu de plateaux dure %.1f h)" % h_jeu
            ecartes.append({"id": a["id"], "nom": a["nom"], "raison": f"ne tient pas dans {limite}"})
            continue
        r = a["resultat"] or a["resultat_conseille"]
        bonnes = jeux * cout["pieces"] * (1 - cout["taux_echec"]["taux"])
        grammes = {b: g * jeux for b, g in cout["grammes_jeu_par_bobine"].items()}
        for b, g in grammes.items():
            dispo[b] = dispo.get(b, 0.0) - g
        reste[iid] -= jeux * h_jeu
        lots.append({"id": a["id"], "nom": a["nom"], "imprimante": a["imprimante"], "jeux": jeux,
                     "plateaux": jeux * cout["plateaux"], "pieces_lancees": jeux * cout["pieces"], "pieces_bonnes_attendues": bonnes,
                     "heures": jeux * h_jeu, "grammes": grammes, "besoin_connu": connu, "besoin_unites": besoin if connu else None,
                     "plafonne": not connu, "limite": "besoin" if jeux == jeux_max else ("heures" if par_temps <= par_matiere else "filament"),
                     "cout_decaisse": bonnes * cout["unite"]["decaisse"],
                     "valeur_si_vendu": bonnes / r["lot"] * r["prix"], "net_si_vendu": bonnes / r["lot"] * r["net"],
                     "base_prix": a["base_resultat"], "marge_h_machine": a["marge_h_machine"],
                     "source": a["source"], "qualite": (cout.get("mesure") or {}).get("qualite"),
                     "note": ("" if connu else "Aucun besoin saisi (stock cible, commandes en attente) : plafonné à un jeu de plateaux.")})
    return {"lots": lots, "ecartes": ecartes,
            "heures_restantes": reste, "stock_apres": {b: round(g + reserve, 1) for b, g in dispo.items()},
            "total": {"heures": sum(l["heures"] for l in lots), "grammes": sum(sum(l["grammes"].values()) for l in lots),
                      "cout_decaisse": sum(l["cout_decaisse"] for l in lots),
                      "valeur_si_vendu": sum(l["valeur_si_vendu"] for l in lots),
                      "net_si_vendu": sum(l["net_si_vendu"] for l in lots)},
            "fenetres_manquantes": manque_fenetre, "nuit": nuit,
            "note": "« Si vendu » est un potentiel au prix fixé (ou conseillé), jamais une prévision. Lancer une impression "
                    "reste un bouton de l'onglet Impression, suivi d'une confirmation.",
            "message": ("Saisis les heures disponibles (par imprimante ou dans les hypothèses) pour : " + ", ".join(manque_fenetre)
                        if manque_fenetre else ("" if lots else "Aucun lot possible : il faut au moins un candidat mesuré, avec une marge positive."))}
