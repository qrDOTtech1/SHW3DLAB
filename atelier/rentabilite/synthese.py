"""Le tableau de bord de l'onglet Rentabilite en un appel : bandeau + 11 cartes groupees par intention.

    DECIDER QUOI VENDRE   idees · a_pousser · classement · sas (pret pour la boutique)
    PRODUIRE AU MIEUX     consommables · parc · lot · calendrier
    PROTEGER LA MARGE     cout · prix · journal
"""
from __future__ import annotations

from datetime import datetime

from . import boutique, calendrier, candidats as mcand, couts as mcouts, journal, modele, prix as mprix, production, stock, conseils

CARTES = [
    {"cle": "idees", "groupe": "decider", "titre": "Idées", "question": "Cette idée vaut-elle une soirée, et quel budget de temps et de matière doit-elle tenir ?"},
    {"cle": "a_pousser", "groupe": "decider", "titre": "À pousser avant les nouveaux", "question": "Qu'est-ce qui est presque vendable et dort ?"},
    {"cle": "classement", "groupe": "decider", "titre": "Classement par heure de machine", "question": "Quel produit mérite mon temps d'imprimante ?"},
    {"cle": "sas", "groupe": "decider", "titre": "Prêt pour la boutique", "question": "Qu'est-ce que je peux mettre en vente aujourd'hui, et que manque-t-il aux autres ?"},
    {"cle": "consommables", "groupe": "produire", "titre": "Consommables", "question": "Est-ce que je tiens mes prochains lots, quoi commander, que faire des fins de bobine ?"},
    {"cle": "parc", "groupe": "produire", "titre": "Parc et capacité", "question": "Combien coûte l'heure de chaque machine, est-elle occupée, se rembourse-t-elle ?"},
    {"cle": "lot", "groupe": "produire", "titre": "Lot à lancer", "question": "Avec les heures et le filament que j'ai, quel lot rapporte le plus ?"},
    {"cle": "calendrier", "groupe": "produire", "titre": "Calendrier des occasions", "question": "Pour quelle occasion puis-je encore être prêt ?"},
    {"cle": "cout", "groupe": "proteger", "titre": "Coût de revient", "question": "Combien me coûte vraiment une unité, et où part l'argent ?"},
    {"cle": "prix", "groupe": "proteger", "titre": "Prix, plancher et canaux", "question": "À quel prix vendre, et en dessous de quel prix je perds de l'argent ?"},
    {"cle": "journal", "groupe": "proteger", "titre": "Journal et vérité terrain", "question": "Mes chiffres sont-ils vrais, et est-ce que je gagne de l'argent ?"},
]
GROUPES = [{"cle": "decider", "titre": "Décider quoi vendre"}, {"cle": "produire", "titre": "Produire au mieux"},
           {"cle": "proteger", "titre": "Protéger la marge"}]


def propre(o):
    """Retire les cles internes (prefixe _) avant l'envoi a l'interface."""
    if isinstance(o, dict):
        return {k: propre(v) for k, v in o.items() if not (isinstance(k, str) and k.startswith("_"))}
    if isinstance(o, (list, tuple)):
        return [propre(v) for v in o]
    return o


def analyses(etat: dict, rent: dict, agg: dict, t: datetime, detail: bool = True) -> list:
    return [mcand.analyser(c, etat, rent, agg, t, detail) for c in (rent.get("candidats") or {}).values()]


def ratio_matiere(rent: dict) -> dict | None:
    """Debit moyen de matiere des tranchages rattaches aux candidats (grammes par heure) : donnee reelle de l'atelier,
    utilisee pour traduire un budget d'impression en minutes et en grammes."""
    g = s = 0.0
    n = 0
    for c in (rent.get("candidats") or {}).values():
        m = mcouts.mesure_active(c)
        for pl in (m or {}).get("plateaux") or []:
            g += pl.get("filament_g") or 0.0
            s += pl.get("temps_s") or 0
            n += 1
    if n == 0 or s <= 0:
        return None
    return {"g_h": g / (s / 3600.0), "plateaux": n}


def carte_idees(etat, rent, ans, t, catalogue=None, projets=None) -> dict:
    couts = etat.get("couts", {}) or {}
    cotis = modele.hyp(rent, "cotisations_pct", 0.0)
    cible = modele.num(couts.get("marge_cible_pct"), 0.0)
    imp = modele.imprimantes(etat)[0]
    ch = mcouts.cout_horaire(imp, couts)["total"]
    prix_kgs = sorted(float(b.get("prix_kg") or 0) for b in etat.get("bobines", []) if b.get("prix_kg"))
    prix_kg = prix_kgs[len(prix_kgs) // 2] if prix_kgs else 0.0
    ratio = ratio_matiere(rent)
    mo_h = modele.num(couts.get("main_oeuvre_h"), 0.0)
    saisies = []
    for i in rent.get("idees", []):
        d = dict(i)
        d["budget"] = None
        if modele.num(i.get("prix_vise")):
            canal = modele.canal(rent, couts, i.get("canal") or "etsy")
            hors = (modele.num(i.get("min_unite"), 0.0)) * mo_h / 60.0 + modele.num(i.get("accessoires"), 0.0)
            d["budget"] = mcand.cout_cible(float(i["prix_vise"]), canal, cible, cotis, modele.num(couts.get("emballage"), 0.0), ch,
                                           prix_kg, hors, ratio["g_h"] if ratio else None)
            d["budget"]["canal"] = canal["nom"]
            d["budget"]["references"] = {"cout_horaire_machine": ch, "imprimante": imp["nom"], "prix_kg": prix_kg,
                                         "ratio_g_h": ratio, "marge_cible_pct": cible}
        saisies.append(d)
    saisies.sort(key=lambda i: (i.get("statut") != "ouverte", -(i.get("demandes") or 0), i.get("cree") or ""))
    pris = {(a["source"] or {}).get("genre") + ":" + (a["source"] or {}).get("ref", "") for a in ans if a.get("source")}
    sources = []
    for s in catalogue or []:
        cle = f"{s.get('genre')}:{s.get('ref')}"
        sources.append(dict(s, candidat=cle in pris))
    fam: dict = {}
    for p in projets or []:
        k = p.get("famille") or p.get("type") or p.get("nom")
        f = fam.setdefault(k, {"famille": k, "versions": 0, "dernier": None})
        f["versions"] += 1
        if not p.get("archive") and (f["dernier"] is None or (p.get("date") or "") > (f["dernier"].get("date") or "")):
            f["dernier"] = p
    proj = []
    for f in fam.values():
        p = f["dernier"]
        if p:
            proj.append({"id": p.get("id"), "nom": p.get("nom"), "type": p.get("type"), "famille": f["famille"],
                         "versions": f["versions"], "date": p.get("date"), "candidat": f"projet:{p.get('id')}" in pris})
    proj.sort(key=lambda p: p.get("date") or "", reverse=True)
    pousser = mcand.a_pousser(ans, rent)
    return {"saisies": saisies, "ouvertes": sum(1 for i in saisies if i.get("statut") == "ouverte"),
            "deja_generables": [s for s in sources if not s["candidat"]], "generables_total": len(sources),
            "projets": [p for p in proj if not p["candidat"]],
            "rappel": (f"{pousser['proches']} candidat(s) sont à deux étapes ou moins de la boutique : pousse-les avant d'ouvrir une idée."
                       if pousser["proches"] else pousser["message"]),
            "note": "Aucune tendance ni volume de marché n'est affiché : l'application n'en a pas. La seule preuve de demande "
                    "est le compteur de demandes réellement reçues que tu tiens toi-même."}


def carte_sas(etat, rent, ans, t) -> dict:
    par_id = {a["id"]: a for a in ans}
    lignes = []
    for a in ans:
        if a["statut"] in ("ecarte", "boutique"):
            continue
        lignes.append({"id": a["id"], "nom": a["nom"], "statut": a["statut"], "etape": a["etape"], "etape_label": a["etape_label"],
                       "pret": a["controle"]["pret"], "pret_force": a["controle"]["pret_force"], "cases": a["controle"]["cases"],
                       "faites": a["controle"]["faites"], "total": a["controle"]["total"], "prochaine": a["controle"]["prochaine"],
                       "prix": a["prix"]["fixe"], "marge_pct": (a["resultat"] or {}).get("marge_pct"),
                       "marge_h_machine": a["marge_h_machine"] if a["base_resultat"] == "fixe" else None})
    lignes.sort(key=lambda x: (not x["pret"], x["total"] - x["faites"], -(x["marge_h_machine"] or 0)))
    en_boutique = [dict(e, derive=boutique.derive(e, par_id.get(e.get("ref")))) for e in rent.get("boutique", [])]
    return {"candidats": lignes, "prets": sum(1 for x in lignes if x["pret"]), "boutique": en_boutique,
            "exports": {"json": "/api/rentabilite/boutique", "csv": "/api/rentabilite/boutique.csv"},
            "note": "La boutique n'est pas encore construite : cette liste est ce qu'elle lira. « Ajouter à la boutique » fige "
                    "le prix, le coût et la marge du jour dans la fiche d'export."}


def carte_journal(rent, agg) -> dict:
    lignes = ([dict(i, genre="impression") for i in rent.get("impressions", [])]
              + [dict(v, genre="vente") for v in rent.get("ventes", [])]
              + [dict(a, genre="achat") for a in rent.get("achats", [])])
    lignes.sort(key=lambda l: l.get("t") or "", reverse=True)
    return {"vide": agg["vide"], "ventes": agg["ventes"], "achats": agg["achats"], "mois": agg["mois"],
            "tresorerie": agg["tresorerie"], "charges_fixes_mois": agg["charges_fixes_mois"],
            "charges_fixes": rent.get("charges_fixes", []), "par_candidat": agg["par_candidat"],
            "dernieres": lignes[:30], "nb_lignes": len(lignes), "causes": list(modele.CAUSES_ECHEC),
            "message": ("Rien n'est encore enregistré : déclare ta première impression terminée ou ta première vente. "
                        "Aucun chiffre d'affaires n'est affiché tant qu'aucune vente n'est saisie." if agg["vide"] else ""),
            "note": "Le journal est la seule source des chiffres « mesurés ». Les frais d'une vente sont ceux saisis ; sinon "
                    "ils sont calculés avec les frais du canal et comptés comme tels."}


def carte_marge(etat, rent, ans, agg) -> dict:
    """Cartes Cout de revient et Prix : vue d'ensemble (le detail par candidat est dans candidats[i])."""
    avec = [a for a in ans if a["cout"]["disponible"] and a["statut"] != "ecarte"]
    lignes = [{"id": a["id"], "nom": a["nom"], "complet": a["cout"]["complet"], "cout_complet_unite": a["cout"]["unite"]["complet"],
               "cout_decaisse_unite": a["cout"]["unite"]["decaisse"], "repartition": a["cout"]["repartition"],
               "plancher": a["prix"]["plancher"], "conseille": a["prix"]["conseille"], "prix": a["prix"]["fixe"],
               "sous_plancher": bool(a["prix"]["fixe"] and a["prix"]["plancher"] and a["prix"]["fixe"] < a["prix"]["plancher"] - 0.005),
               "marge_pct": (a["resultat"] or {}).get("marge_pct")} for a in avec]
    base = [a for a in avec if a["resultat"]]
    contrib = sum(a["resultat"]["contribution"] for a in base) / len(base) if base else None
    seuil = mprix.seuil_rentabilite(agg["charges_fixes_mois"], contrib)
    seuil["libelle"] = "seuil de trésorerie (hors temps humain et amortissement)"
    netm = sum(a["resultat"]["net"] for a in base) / len(base) if base else None
    complet = mprix.seuil_rentabilite(agg["charges_fixes_mois"], netm)
    complet["libelle"] = "seuil complet (temps humain payé et machine amortie)"
    seuil["complet"] = complet
    if seuil.get("disponible"):
        seuil["base"] = f"contribution moyenne par commande des {len(base)} candidat(s) à prix fixé (moyenne simple, sans pondération par les ventes)"
    return {"candidats": lignes, "seuil_rentabilite": seuil,
            "sous_plancher": [l["id"] for l in lignes if l["sous_plancher"]],
            "defaut": (max(avec, key=lambda a: a["date"] or "")["id"] if avec else None)}


def fiabilite(etat, rent, ans) -> dict:
    """Combien de chiffres sont reels, calcules, supposes ou manquants."""
    par: dict = {}
    for a in ans:
        if a["statut"] == "ecarte":
            continue
        for l in a["cout"]["lignes"]:
            par[l["nature"]] = par.get(l["nature"], 0) + 1
    h = modele.hypotheses(rent)
    manq = [v["label"] for v in h.values() if v["nature"] == "manquant"]
    conf = rent.get("confirmations") or {}
    a_conf = [n for k, n in (("stock", "Stock de filament"), ("couts", "Coûts de l'atelier")) if not conf.get(k)]
    return {"par_nature": par, "hypotheses_manquantes": manq, "a_confirmer": a_conf,
            "donnees_a_completer": len(manq) + len(a_conf) + par.get("manquant", 0),
            "legende": modele.NATURES}


def actions_du_jour(ans, st, pousser, rent) -> list:
    """Au plus 5 gestes, du plus urgent au moins urgent, tires des cartes."""
    out = []
    for a in ans:
        if any(x["code"] == "sous_plancher" for x in a["alertes"]):
            out.append({"priorite": 0, "action": "fixer_prix", "candidat": a["id"],
                        "texte": f"Revoir le prix de « {a['nom']} » : il est sous son prix plancher."})
    if not rent.get("candidats"):
        out.append({"priorite": 1, "action": "creer_candidat", "candidat": None,
                    "texte": "Crée ton premier candidat à partir d'un objet que l'application sait déjà générer."})
    for l in [x for x in pousser["lignes"] if x["statut"] == "actif" and x["prochaine"]][:2]:
        out.append({"priorite": 2, "action": l["prochaine"]["action"], "candidat": l["id"],
                    "texte": f"« {l['nom']} » ({l['faites']}/{l['total']}) : {l['prochaine']['label'].lower()}."})
    if st["courses"]:
        out.append({"priorite": 3, "action": "commander", "candidat": None,
                    "texte": f"{len(st['courses'])} article(s) à commander : voir la liste de courses."})
    conf = rent.get("confirmations") or {}
    if not conf.get("stock"):
        out.append({"priorite": 4, "action": "confirmer_stock", "candidat": None,
                    "texte": "Confirmer le stock de filament (peser les bobines, corriger, valider)."})
    if not conf.get("couts"):
        out.append({"priorite": 5, "action": "confirmer_couts", "candidat": None,
                    "texte": "Confirmer les coûts de l'atelier (électricité, puissance, main d'œuvre, frais)."})
    out.sort(key=lambda x: x["priorite"])
    return out[:5]


def tableau(etat: dict, rent_brut, t: datetime, catalogue=None, projets=None, fenetres=None, suivi=None, entretien=None,
            local: str = "steven", stocks_ateliers=None) -> dict:
    rent = modele.normaliser(rent_brut)
    etat = dict(etat, rentabilite=rent)
    agg = journal.agreger(rent, etat, t)
    ans = analyses(etat, rent, agg, t)
    st = stock.etat_stock(etat, rent, ans, t)
    pousser = mcand.a_pousser(ans, rent)
    cls = mcand.classement(ans)
    sas = carte_sas(etat, rent, ans, t)
    meilleur = cls["classes"][0] if cls["classes"] else None
    cons = conseils.generer(etat, rent, ans, agg, t, suivi, entretien, local, stocks_ateliers)
    out = {
        "genere_le": modele.maintenant_txt(t), "cartes": CARTES, "groupes": GROUPES,
        "bandeau": {
            "prets": sas["prets"], "en_boutique": len(rent.get("boutique", [])),
            "candidats": sum(1 for a in ans if a["statut"] in ("actif", "pause")),
            "meilleur": ({"id": meilleur["id"], "nom": meilleur["nom"], "marge_h_machine": meilleur["marge_h_machine"],
                          "base": meilleur["base"]} if meilleur else None),
            "argent_immobilise": st["valeur"], "fiabilite": fiabilite(etat, rent, ans),
            "actions": actions_du_jour(ans, st, pousser, rent),
        },
        "conseils": cons,
        "idees": carte_idees(etat, rent, ans, t, catalogue, projets),
        "a_pousser": pousser, "classement": cls, "sas": sas,
        "consommables": dict(st, courses_texte=stock.texte_courses(st["courses"])),
        "parc": production.parc(etat, rent, agg, ans, t),
        "lot": production.lot_a_lancer(etat, rent, ans, fenetres, t),
        "calendrier": calendrier.carte(t, rent, ans),
        "marge": carte_marge(etat, rent, ans, agg),
        "journal": carte_journal(rent, agg),
        "candidats": ans,
        "hypotheses": modele.hypotheses(rent), "canaux": modele.canaux(rent, etat.get("couts", {}) or {}),
        "confirmations": rent.get("confirmations") or {},
        "couts": {k: v for k, v in (etat.get("couts", {}) or {}).items() if k != "marche_etsy"},
    }
    return propre(out)
