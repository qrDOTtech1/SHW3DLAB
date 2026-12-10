"""Cout de revient complet d'une unite vendable, a partir des tranchages reels et des couts de l'atelier.

Formule d'impression identique a cout_impression de server/app.py (matiere + electricite + machine), appliquee par
imprimante : tests/test_rentabilite.py prouve l'egalite sur les memes entrees."""
from __future__ import annotations

from . import modele


def cout_horaire(imp: dict, couts: dict) -> dict:
    """EUR par heure d'impression : amortissement (prix / duree de vie) + usure + energie (W / 1000 x EUR/kWh)."""
    vie = imp.get("vie_h") or 0.0
    amort = imp.get("prix_achat", 0.0) / vie if vie > 0 else 0.0
    usure = imp.get("usure_eur_h", 0.0) or 0.0
    energie = (imp.get("puissance_w", 0.0) or 0.0) / 1000.0 * (modele.num(couts.get("electricite_kwh"), 0.0))
    return {"amortissement": amort, "usure": usure, "energie": energie, "total": amort + usure + energie,
            "formule": "prix_achat / vie_h + usure_eur_h + puissance_w / 1000 x electricite_kwh"}


def cout_plateau(pl: dict, imp: dict, couts: dict, prix_kg: float, coef_temps: float = 1.0) -> dict:
    """Un plateau tranche : {temps_s, filament_g, purge_g?} -> matiere, energie, amortissement, usure (EUR) et heures."""
    h = (pl.get("temps_s") or 0) / 3600.0 * coef_temps
    g = (pl.get("filament_g") or 0.0) + (pl.get("purge_g") or 0.0)
    ch = cout_horaire(imp, couts)
    mat = g / 1000.0 * prix_kg
    return {"heures": h, "grammes": g, "matiere": mat, "energie": h * ch["energie"], "amortissement": h * ch["amortissement"],
            "usure": h * ch["usure"], "machine": h * (ch["amortissement"] + ch["usure"]),
            "total": mat + h * ch["total"]}


def mesure_active(candidat: dict) -> dict | None:
    ms = candidat.get("mesures") or []
    if not ms:
        return None
    return next((m for m in ms if m.get("id") == candidat.get("mesure_active")), ms[-1])


def taux_echec(candidat: dict, rent: dict, reel: dict | None = None) -> dict:
    """Taux d'echec retenu (0..1) et son origine. Priorite : saisie sur le candidat > taux reel du journal (si assez de
    pieces declarees) > hypothese generale > inconnu (compte pour 0 et signale)."""
    v = modele.num(candidat.get("taux_echec_pct"))
    if v is not None and v < 100:
        return {"taux": v / 100.0, "pct": v, "nature": "hypothese", "source": "saisi sur le candidat"}
    mini = modele.hyp(rent, "pieces_min_taux_reel", 10)
    mini_imp = modele.hyp(rent, "impressions_min_taux_reel", 5)
    if reel and reel.get("pieces", 0) >= mini and reel.get("pieces", 0) > 0 and reel.get("impressions", 0) >= mini_imp:
        t = reel["ratees"] / reel["pieces"]
        if t < 1:
            return {"taux": t, "pct": 100 * t, "nature": "mesure",
                    "source": f"journal : {reel['ratees']} pièce(s) jetée(s) sur {reel['pieces']}"}
    brut = ""
    if reel and reel.get("pieces", 0) > 0:
        brut = (f" (journal : {reel.get('ratees', 0)} jetée(s) sur {reel['pieces']} pièce(s), {reel.get('impressions', 0)} impression(s) ;"
                f" il en faut {int(mini_imp)} et {int(mini)} pièces avant d'en tenir compte)")
    g = modele.hypotheses(rent)["taux_echec_pct"]
    if g["valeur"] is not None and g["valeur"] < 100:
        return {"taux": g["valeur"] / 100.0, "pct": g["valeur"], "nature": "hypothese", "source": "hypothèse générale" + brut}
    return {"taux": 0.0, "pct": 0.0, "nature": "manquant", "source": "taux d'échec inconnu : compté pour 0" + brut}


def _ligne(cle, label, montant, portee, decaisse, nature, formule, poste):
    return {"cle": cle, "label": label, "montant": montant, "portee": portee, "decaisse": decaisse, "nature": nature,
            "formule": formule, "poste": poste}


def cout_revient(candidat: dict, etat: dict, rent: dict, reel: dict | None = None, coef_temps: float = 1.0) -> dict:
    """Cout de revient d'UNE unite bonne, et couts propres a une commande.

    Deux totaux : DECAISSE (ce qui sort du compte : matiere, electricite, accessoires, emballage) et COMPLET
    (+ amortissement et usure de la machine + temps humain valorise). Le taux d'echec majore l'impression et la
    manutention des plateaux (divisees par 1 - taux), jamais l'emballage ni les frais de vente.
    Renvoie disponible=False tant qu'aucune mesure COMPLETE (tous les plateaux tranches) n'est rattachee."""
    couts = etat.get("couts", {}) or {}
    conf_couts = bool((rent.get("confirmations") or {}).get("couts"))
    nat_c = "saisie" if conf_couts else "a_confirmer"
    alertes, lignes = [], []
    m = mesure_active(candidat)
    te = taux_echec(candidat, rent, reel)
    r = te["taux"]
    mo_h = modele.num(couts.get("main_oeuvre_h"), 0.0)
    hy = modele.hypotheses(rent)

    # ---- accessoires et temps humain (independants de la mesure)
    conso = 0.0
    for a in candidat.get("consommables") or []:
        conso += (modele.num(a.get("qte"), 0.0)) * (modele.num(a.get("prix_unitaire"), 0.0))
    min_unite = modele.num(candidat.get("min_unite"))
    min_plateau = hy["min_plateau"]["valeur"]
    min_commande = hy["min_commande"]["valeur"]
    emb = modele.num(candidat.get("emballage"))
    emb_nat = "saisie"
    if emb is None:
        emb, emb_nat = modele.num(couts.get("emballage"), 0.0), nat_c
    if min_unite is None:
        alertes.append({"niveau": "attention", "code": "temps_humain_manquant", "action": "saisir_temps",
                        "message": "Temps humain par pièce non renseigné : compté pour 0. Chronomètre la finition et l'assemblage."})
    if te["nature"] == "manquant":
        alertes.append({"niveau": "info", "code": "taux_echec_manquant", "action": "saisir_hypotheses",
                        "message": "Taux d'échec inconnu : compté pour 0. Saisis une hypothèse ou déclare tes impressions."})

    base = {"disponible": False, "complet": False, "taux_echec": te, "mesure": None, "lignes": lignes, "alertes": alertes,
            "imprimante": None, "pieces": 0, "plateaux": 0, "heures_machine_unite": None, "heures_machine_jeu": None,
            "grammes_unite": None, "grammes_par_bobine": {}, "grammes_jeu_par_bobine": {}, "minutes_humaines_unite": None,
            "unite": None, "commande": None, "coef_temps": coef_temps}
    if not m or not m.get("plateaux"):
        alertes.append({"niveau": "bloquant", "code": "mesure_manquante", "action": "mesurer",
                        "message": "Aucun tranchage rattaché : génère l'objet, tranche tous ses plateaux, puis rattache le tranchage."})
        return base
    pieces = int(modele.num(m.get("pieces"), 0) or 0)
    if pieces <= 0:
        alertes.append({"niveau": "bloquant", "code": "pieces_inconnues", "action": "mesurer",
                        "message": "Nombre de pièces vendables de la mesure inconnu."})
        return base
    imp = modele.imprimante(etat, m.get("imprimante") or candidat.get("imprimante"))
    ch = cout_horaire(imp, couts)
    mat = ene = amo = usu = heures = grammes = 0.0
    par_bobine: dict = {}
    nat_prix = "saisie" if (rent.get("confirmations") or {}).get("stock") else "a_confirmer"
    sans_prix = 0
    for pl in m["plateaux"]:
        b = modele.bobine(etat, pl.get("bobine"))
        prix_kg = modele.num((b or {}).get("prix_kg"))
        if prix_kg is None:                    # bobine supprimee depuis : prix releve au moment de la mesure
            prix_kg = modele.num(pl.get("prix_kg"))
        if prix_kg is None:                    # ni bobine en stock ni prix releve : la matiere compte pour zero, et on le dit
            sans_prix += 1
            prix_kg = 0.0
        c = cout_plateau(pl, imp, couts, prix_kg, coef_temps)
        mat += c["matiere"]; ene += c["energie"]; amo += c["amortissement"]; usu += c["usure"]
        heures += c["heures"]; grammes += c["grammes"]
        k = str(pl.get("bobine") or "?")
        par_bobine[k] = par_bobine.get(k, 0.0) + c["grammes"]
    bons = pieces * (1.0 - r)                              # pieces bonnes attendues par jeu de plateaux
    nb_pl = len(m["plateaux"])
    nat_t = {"tranchage": "tranchage", "reel": "mesure", "saisie": "saisie"}.get(m.get("origine"), "tranchage")
    div = f"/ ({pieces} pièce(s) x (1 - {te['pct']:.1f} % d'échec))"
    lignes += [
        _ligne("matiere", "Filament", mat / bons, "unite", True, "manquant" if sans_prix else nat_t,
               f"grammes / 1000 x prix au kg {div}", "impression"),
        _ligne("energie", "Électricité", ene / bons, "unite", True, nat_t if nat_c == "saisie" else nat_c,
               f"heures x puissance_w / 1000 x electricite_kwh {div}", "impression"),
        _ligne("amortissement", "Amortissement de l'imprimante", amo / bons, "unite", False,
               imp["natures"].get("prix_achat", nat_c), f"heures x prix_achat / vie_h {div}", "machine"),
        _ligne("usure", "Usure (buse, plateau)", usu / bons, "unite", False, imp["natures"].get("usure_eur_h", nat_c),
               f"heures x usure_eur_h {div}", "machine"),
        _ligne("consommables", "Accessoires de la pièce", conso, "unite", True, "saisie" if candidat.get("consommables") else "manquant",
               "somme quantité x prix unitaire", "consommables"),
        _ligne("humain_unite", "Temps humain par pièce", (min_unite or 0.0) * mo_h / 60.0, "unite", False,
               "hypothese" if min_unite is not None else "manquant", "minutes par pièce x main_oeuvre_h / 60", "humain"),
        _ligne("humain_plateau", "Manutention des plateaux", (min_plateau or 0.0) * nb_pl / bons * mo_h / 60.0, "unite", False,
               hy["min_plateau"]["nature"], f"minutes par plateau x {nb_pl} plateau(x) {div} x main_oeuvre_h / 60", "humain"),
        _ligne("emballage", "Emballage", emb, "commande", True, emb_nat, "par commande", "commande"),
        _ligne("humain_commande", "Temps humain par commande", (min_commande or 0.0) * mo_h / 60.0, "commande", False,
               hy["min_commande"]["nature"], "minutes par commande x main_oeuvre_h / 60", "commande"),
    ]
    s = lambda portee, dec=None: sum(l["montant"] for l in lignes if l["portee"] == portee and (dec is None or l["decaisse"] == dec))
    unite = {"matiere": mat / bons, "energie": ene / bons, "amortissement": amo / bons, "usure": usu / bons,
             "machine": (amo + usu) / bons, "impression": (mat + ene + amo + usu) / bons, "consommables": conso,
             "humain": ((min_unite or 0.0) + (min_plateau or 0.0) * nb_pl / bons) * mo_h / 60.0,
             "decaisse": s("unite", True), "complet": s("unite")}
    commande = {"emballage": emb, "humain": (min_commande or 0.0) * mo_h / 60.0, "decaisse": s("commande", True),
                "complet": s("commande")}
    if sans_prix:
        alertes.append({"niveau": "bloquant", "code": "prix_matiere_inconnu", "action": "confirmer_stock",
                        "message": f"Prix du filament inconnu pour {sans_prix} plateau(x) : la bobine n'est pas dans le stock. "
                                   "La matière est comptée pour zéro : enregistre la bobine dans l'onglet Atelier (section Bobines)."})
    if not m.get("complet", True):
        alertes.append({"niveau": "bloquant", "code": "mesure_incomplete", "action": "mesurer",
                        "message": "Mesure incomplète : il manque le tranchage de " + ", ".join(m.get("plateaux_manquants") or ["?"])
                                   + ". Le coût affiché est sous-estimé."})
    if any(pl.get("purge_g") is None for pl in m["plateaux"]) and m.get("multicolore"):
        alertes.append({"niveau": "attention", "code": "purge_non_comptee", "action": "saisir_purge",
                        "message": "Impression multicolore : le filament purgé aux changements de couleur n'est pas compté."})
    if nat_c == "a_confirmer":
        alertes.append({"niveau": "info", "code": "couts_a_confirmer", "action": "confirmer_couts",
                        "message": "Coûts de l'atelier (électricité, puissance, durée de vie, main d'œuvre) jamais confirmés."})
    base.update({
        "disponible": True, "complet": bool(m.get("complet", True)),
        "mesure": {"id": m.get("id"), "date": m.get("date"), "origine": m.get("origine"), "qualite": m.get("qualite"),
                   "job": m.get("job"), "nature": nat_t, "nature_prix_matiere": nat_prix},
        "imprimante": {"id": imp["id"], "nom": imp["nom"], "cout_horaire": ch["total"]},
        "pieces": pieces, "plateaux": nb_pl, "heures_machine_jeu": heures, "heures_machine_unite": heures / bons,
        "grammes_unite": grammes / bons, "grammes_jeu_par_bobine": par_bobine,
        "grammes_par_bobine": {k: v / bons for k, v in par_bobine.items()},
        "minutes_humaines_unite": (min_unite or 0.0) + (min_plateau or 0.0) * nb_pl / bons,
        "minutes_humaines_commande": (min_commande or 0.0),
        "unite": unite, "commande": commande,
        "repartition": _repartition(lignes),
    })
    return base


def _repartition(lignes) -> list:
    """« Ou part l'argent » pour une commande d'UNE unite : part de chaque poste dans le cout complet."""
    postes = {}
    for l in lignes:
        postes[l["poste"]] = postes.get(l["poste"], 0.0) + l["montant"]
    total = sum(postes.values())
    noms = {"impression": "Filament et électricité", "machine": "Machine (amortissement, usure)",
            "consommables": "Accessoires", "humain": "Temps humain (fabrication)", "commande": "Emballage et temps par commande"}
    return [{"poste": k, "label": noms.get(k, k), "montant": v, "part_pct": 100.0 * v / total if total > 0 else 0.0}
            for k, v in sorted(postes.items(), key=lambda kv: -kv[1])]
