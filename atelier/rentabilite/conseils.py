"""CONSEILS AUTOMATIQUES de l'onglet Rentabilite : l'application analyse elle-meme les donnees REELLES de l'atelier et dit
quoi faire cette semaine. Python pur, aucun acces reseau, aucune imprimante contactee.

Sources lues (rien d'autre) :
  - le journal Rentabilite (impressions declarees, ventes) via journal.agreger ;
  - le suivi des impressions (impression_suivi.json : debut, fin, issue terminee/arretee, grammes deduits) ;
  - le stock par atelier (cle "bobines" + "historique" des deductions) ;
  - les couts de l'atelier et les analyses des candidats (prix conseille, cout de revient, marge) ;
  - l'etat d'entretien des machines (taches dues).

Regle : jamais de chiffre invente. Chaque conseil porte sa SOURCE : « mesuré (n impressions) » quand il vient de ce qui
s'est reellement passe, « estimé » quand il vient d'un calcul (tranchage, hypotheses). Quand une donnee manque, aucun
conseil n'est donne sur ce point : la liste « a_mesurer » dit quoi mesurer pour l'obtenir."""
from __future__ import annotations

from datetime import datetime, timedelta

from . import couts as mcouts, modele

ECHEC_MIN_IMPRESSIONS = 3        # en dessous, un taux d'echec ne veut rien dire
ECHEC_SEUIL = 0.25               # 1 impression sur 4 ratee = conseil
BOBINE_MIN_DEDUCTIONS = 3        # consommation d'une bobine connue a partir de 3 deductions
BOBINE_JOURS_ALERTE = 10         # bobine vide dans moins de 10 jours au rythme mesure
FENETRE_J = 30
MAX_CONSEILS = 5

CAUSES = {"decollement": "décollement du plateau (nettoyer le plateau, première couche plus lente)",
          "bouchage": "buse bouchée (nettoyage ou remplacement de la buse)",
          "filament_fini": "fin de filament (vérifier le poids restant avant de lancer)",
          "defaut_visuel": "défaut visuel (température ou vitesse à revoir)",
          "coupure": "coupure ou arrêt (alimentation, réseau de la machine)", "autre": "cause non précisée"}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def source_mesuree(n: int, quoi: str = "impression") -> str:
    return f"mesuré ({n} {quoi}{'s' if n > 1 else ''})"


# ---------------------------------------------------------------- lectures des donnees reelles
def jobs_candidats(rent: dict) -> dict:
    """job de tranchage -> id du candidat (les mesures d'un candidat notent le job tranche)."""
    out = {}
    for cid, c in (rent.get("candidats") or {}).items():
        for m in c.get("mesures") or []:
            if m.get("job"):
                out[str(m["job"])] = cid
    return out


def impressions_suivies(suivi: dict | None, rent: dict, t: datetime) -> list:
    """Impressions finies du suivi, ramenees a des lignes simples : machine, produit, issue, duree, grammes."""
    jobs = jobs_candidats(rent)
    noms = {cid: c.get("nom") for cid, c in (rent.get("candidats") or {}).items()}
    out = []
    for f in (suivi or {}).get("fini") or []:
        if not isinstance(f, dict) or f.get("statut") not in ("terminee", "arretee"):
            continue
        debut, fin = _num(f.get("debut")), _num(f.get("fin"))
        murale = (fin - debut) if (debut and fin and fin > debut) else None
        # temps MACHINE : sans l'attente en pause (pastille, changement de fil) ni la calibration chronometrees par le
        # suivi ; une pause prevue mais non chronometree (ancienne fiche) rend la duree inconnue plutot que fausse
        duree = murale
        if murale and "pause_s" in f:
            duree = max(0.0, murale - (_num(f.get("pause_s")) or 0.0) - (_num(f.get("calib_s")) or 0.0))
        elif murale and _num(f.get("pauses_prevues")):
            duree = None
        g = sum(_num(x.get("g")) or 0.0 for x in f.get("deduction") or [] if isinstance(x, dict))
        cid = jobs.get(str(f.get("job") or ""))
        out.append({"imprimante": f.get("imprimante"), "imprimante_nom": f.get("imprimante_nom") or f.get("imprimante"),
                    "candidat": cid, "produit": noms.get(cid) or f.get("fichier") or "?", "fichier": f.get("fichier"),
                    "ok": f.get("statut") == "terminee", "duree_s": duree, "duree_murale_s": murale, "grammes": g or None,
                    "bobines": [x.get("bobine") for x in f.get("deduction") or [] if isinstance(x, dict)],
                    "date": datetime.fromtimestamp(fin) if fin else None})
    return out


def _taux(lignes: list) -> dict:
    n = len(lignes)
    rat = sum(1 for x in lignes if not x["ok"])
    return {"n": n, "ratees": rat, "taux": (rat / n) if n else None}


def par_machine(lignes: list, agg: dict, etat: dict) -> list:
    """Taux d'echec, heures et grammes reels par machine (suivi + impressions declarees au journal)."""
    groupes: dict = {}
    for x in lignes:
        groupes.setdefault(x["imprimante"], []).append(x)
    out = []
    ids = set(groupes) | set((agg.get("par_imprimante") or {}).keys())
    for iid in ids:
        if not iid:
            continue
        ls = groupes.get(iid, [])
        j = (agg.get("par_imprimante") or {}).get(iid) or {}
        n_suivi, rat_suivi = len(ls), sum(1 for x in ls if not x["ok"])
        n = n_suivi + int(j.get("impressions") or 0)
        rat = rat_suivi + sum(1 for i in etat.get("rentabilite", {}).get("impressions", [])
                              if (i.get("imprimante") == iid) and (i.get("pieces_ratees") or 0) > 0)
        heures = sum((x["duree_s"] or 0) for x in ls) / 3600.0 + float(j.get("heures") or 0)
        nom = next((x["imprimante_nom"] for x in ls if x.get("imprimante_nom")), None) or modele.imprimante(etat, iid).get("nom") or iid
        out.append({"id": iid, "nom": nom, "impressions": n, "ratees": rat, "taux_echec": (rat / n) if n else None,
                    "heures": round(heures, 2), "grammes": round(sum(x["grammes"] or 0 for x in ls)),
                    "source": source_mesuree(n) if n else "aucune impression suivie"})
    out.sort(key=lambda m: -m["impressions"])
    return out


def par_produit(lignes: list, ans: list, agg: dict, etat: dict) -> list:
    """Par produit : marge (estimee par le calcul) et ce qui a ete reellement mesure (temps, grammes, echecs, cout)."""
    couts = etat.get("couts", {}) or {}
    groupes: dict = {}
    for x in lignes:
        groupes.setdefault(x["candidat"] or ("fichier:" + str(x["fichier"])), []).append(x)
    vus, out = set(), []
    for a in ans:
        if a["statut"] == "ecarte":
            continue
        vus.add(a["id"])
        ls = groupes.get(a["id"], [])
        jc = (agg.get("par_candidat") or {}).get(a["id"]) or {}
        res = a.get("resultat") or a.get("resultat_conseille")
        n_j = int(jc.get("impressions") or 0)
        n = len(ls) + n_j
        rat = sum(1 for x in ls if not x["ok"]) + int(jc.get("ratees") or 0)
        ok = [x for x in ls if x["ok"] and x["duree_s"]]
        reel = None
        if ok:
            imp = modele.imprimante(etat, ok[0]["imprimante"])
            ch = mcouts.cout_horaire(imp, couts)["total"]
            h = sum(x["duree_s"] for x in ok) / len(ok) / 3600.0
            gs = [x["grammes"] for x in ok if x["grammes"]]
            g = sum(gs) / len(gs) if gs else None
            prix_kg = _prix_kg(etat, ok)
            reel = {"heures": round(h, 3), "grammes": round(g, 1) if g else None,
                    "cout": round(h * ch + (g * prix_kg / 1000.0 if g and prix_kg else 0.0), 3),
                    "complet": bool(g and prix_kg), "n": len(ok), "source": source_mesuree(len(ok)),
                    "formule": "durée réelle moyenne x coût horaire machine + grammes déduits x prix/kg de la bobine"}
        out.append({"id": a["id"], "nom": a["nom"], "marge_pct": (res or {}).get("marge_pct"),
                    "net": (res or {}).get("net"), "marge_h_machine": a.get("marge_h_machine"),
                    "base": a.get("base_resultat"), "cout_unite": (a["cout"]["unite"] or {}).get("complet") if a["cout"].get("disponible") else None,
                    "impressions": n, "ratees": rat, "taux_echec": (rat / n) if n else None,
                    "causes": dict(jc.get("causes") or {}), "reel": reel,
                    "matiere": str(((a.get("_candidat") or {}).get("impression") or {}).get("matiere") or "PLA").upper(),
                    "source_marge": "estimé (calcul du prix et du coût de revient)" if res else None})
    for k, ls in groupes.items():                         # impressions suivies non rattachees a un candidat
        if k in vus or (k and not str(k).startswith("fichier:")):
            continue
        t = _taux(ls)
        out.append({"id": None, "nom": ls[0]["produit"], "marge_pct": None, "net": None, "marge_h_machine": None, "base": None,
                    "cout_unite": None, "impressions": t["n"], "ratees": t["ratees"], "taux_echec": t["taux"], "causes": {},
                    "reel": None, "matiere": None, "source_marge": None, "hors_candidat": True})
    return out


def _prix_kg(etat: dict, ok: list):
    for x in ok:
        for bid in x["bobines"]:
            b = modele.bobine(etat, bid)
            if b and _num(b.get("prix_kg")):
                return _num(b.get("prix_kg"))
    return None


def matiere_par_atelier(etat: dict, local: str, stocks_ateliers: dict | None) -> dict:
    """atelier -> {matiere: grammes}. L'atelier du poste depuis l'etat (a jour), les autres depuis leur publication."""
    out: dict = {}
    for b in etat.get("bobines") or []:
        if isinstance(b, dict) and (b.get("atelier") or local) == local:
            m = str(b.get("matiere") or "PLA").upper()
            out.setdefault(local, {})[m] = out.setdefault(local, {}).get(m, 0.0) + (_num(b.get("restant_g")) or 0.0)
    for aid, s in (stocks_ateliers or {}).items():
        if aid == local or not isinstance(s, dict):
            continue
        for b in s.get("bobines") or []:
            m = str(b.get("matiere") or "PLA").upper()
            out.setdefault(aid, {})[m] = out.setdefault(aid, {}).get(m, 0.0) + (_num(b.get("restant_g")) or 0.0)
    return {a: {m: round(g) for m, g in d.items()} for a, d in out.items()}


def bobines_a_racheter(etat: dict, local: str, t: datetime) -> tuple:
    """Bobines de l'atelier du poste qui seront vides bientot au rythme MESURE (deductions des 30 derniers jours).
    Renvoie (alertes, bobines_sans_rythme)."""
    noms = {}
    for b in etat.get("bobines") or []:
        if isinstance(b, dict) and (b.get("atelier") or local) == local:
            noms[b.get("id")] = b
    par: dict = {}
    for h in etat.get("historique") or []:
        d, g = modele.lire_date(h.get("t")), _num(h.get("g"))
        if not d or not g or t - d > timedelta(days=FENETRE_J):
            continue
        bid = h.get("bobine_id") if h.get("bobine_id") in noms else next((k for k, b in noms.items() if b.get("nom") == h.get("bobine")), None)
        if bid:
            par.setdefault(bid, []).append((d, g))
    alertes, sans = [], 0
    for bid, b in noms.items():
        r = _num(b.get("restant_g")) or 0.0
        if r <= 0:
            continue
        ls = par.get(bid) or []
        if len(ls) < BOBINE_MIN_DEDUCTIONS:
            sans += 1
            continue
        jours = max(1.0, (t - min(d for d, _ in ls)).total_seconds() / 86400.0)
        g_j = sum(g for _, g in ls) / jours
        if g_j <= 0:
            continue
        reste_j = r / g_j
        if reste_j <= BOBINE_JOURS_ALERTE:
            alertes.append({"id": bid, "nom": b.get("nom"), "restant_g": round(r), "g_jour": round(g_j, 1),
                            "jours": round(reste_j, 1), "n": len(ls)})
    alertes.sort(key=lambda x: x["jours"])
    return alertes, sans


# ---------------------------------------------------------------- les conseils
def _c(code, impact, titre, chiffre, phrase, source, action, cible=None, libelle=None):
    return {"code": code, "impact": round(float(impact), 3), "titre": titre, "chiffre": chiffre, "phrase": phrase,
            "source": source, "action": action, "cible": cible, "bouton": libelle}


def eur(v) -> str:
    return f"{v:.2f} €".replace(".", ",")


def generer(etat: dict, rent: dict, ans: list, agg: dict, t: datetime, suivi: dict | None = None,
            entretien: list | None = None, local: str = "steven", stocks_ateliers: dict | None = None) -> dict:
    """Analyse complete : conseils classes par impact (3 a 5 quand les donnees le permettent), indicateurs, a mesurer."""
    lignes = impressions_suivies(suivi, rent, t)
    produits = par_produit(lignes, ans, agg, etat)
    machines = par_machine(lignes, agg, etat)
    matieres = matiere_par_atelier(etat, local, stocks_ateliers)
    conseils, a_mesurer = [], []
    nb_reel = len(lignes) + len(rent.get("impressions") or [])

    # 1) produit a marge negative : on perd de l'argent a chaque vente
    for p in produits:
        if p["net"] is not None and p["net"] < -0.005:
            conseils.append(_c("marge_negative", 100 + abs(p["net"]), f"« {p['nom']} » fait perdre de l'argent",
                               f"{eur(p['net'])} par vente",
                               "Le prix ne couvre pas le coût complet (matière, machine, temps, frais) : remonte le prix ou retire-le.",
                               "estimé (calcul du coût de revient)", "fixer_prix", p["id"], "Revoir le prix"))

    # 2) produit qui echoue souvent (mesure)
    for p in produits:
        if p["impressions"] >= ECHEC_MIN_IMPRESSIONS and p["taux_echec"] is not None and p["taux_echec"] >= ECHEC_SEUIL:
            cause = max(p["causes"].items(), key=lambda kv: kv[1])[0] if p["causes"] else None
            phr = (f"Cause la plus fréquente : {CAUSES.get(cause, cause)}." if cause
                   else "Aucune cause notée : déclare la cause à la prochaine impression ratée pour la trouver.")
            conseils.append(_c("echecs_produit", 60 + 100 * p["taux_echec"], f"« {p['nom']} » rate souvent",
                               f"{p['ratees']} ratée(s) sur {p['impressions']} ({round(100 * p['taux_echec'])} %)", phr,
                               source_mesuree(p["impressions"]), "ouvrir_impression", p["id"], "Ouvrir Impression"))

    # 3) entretien en retard
    for m in entretien or []:
        dues = [x for x in m.get("taches") or [] if x.get("a_signaler")]
        if not dues:
            continue
        mm = next((x for x in machines if x["id"] == m.get("imprimante")), None)
        rat = (mm or {}).get("ratees") or 0
        n = (mm or {}).get("impressions") or 0
        phr = (f"{rat} impression(s) ratée(s) sur {n} sur cette machine : un entretien en retard en cause souvent."
               if rat else "Aucun échec mesuré pour l'instant : le faire maintenant évite les premiers ratés.")
        conseils.append(_c("entretien", 40 + 20 * rat + 5 * len(dues), f"Entretien en retard sur {m.get('nom') or m.get('imprimante')}",
                           f"{len(dues)} tâche(s) : {', '.join(x.get('titre') for x in dues[:2])}", phr,
                           source_mesuree(n) if n else "mesuré (compteurs de la machine)", "ouvrir_entretien",
                           m.get("imprimante"), "Ouvrir l'entretien"))

    # 4) bobine bientot vide au rythme mesure
    alertes, sans = bobines_a_racheter(etat, local, t)
    for b in alertes[:2]:
        conseils.append(_c("bobine", 50 + (BOBINE_JOURS_ALERTE - b["jours"]) * 3, f"Racheter « {b['nom']} »",
                           f"vide dans {b['jours']:.0f} jour(s)".replace(".", ","),
                           f"{b['restant_g']} g restants, consommation {b['g_jour']} g/jour sur les {FENETRE_J} derniers jours.",
                           source_mesuree(b["n"], "déduction"), "ouvrir_atelier", b["id"], "Voir le stock"))
    if sans and not alertes:
        a_mesurer.append(f"Consommation des bobines : {sans} bobine(s) sans assez de déductions (il en faut "
                         f"{BOBINE_MIN_DEDUCTIONS}) pour prévoir leur fin. Lance les impressions depuis l'application pour qu'elles soient déduites.")

    # 5) meilleur produit en marge par heure machine
    classes = sorted([p for p in produits if p["marge_h_machine"] is not None and (p["net"] or 0) > 0],
                     key=lambda p: -p["marge_h_machine"])
    if classes:
        b = classes[0]
        reel = b.get("reel")
        phr = ("C'est ce qui rapporte le plus par heure de machine : à imprimer en priorité quand une machine est libre."
               + (f" Temps réel mesuré : {reel['heures'] * 60:.0f} min par impression." if reel else ""))
        conseils.append(_c("meilleur_produit", 30 + b["marge_h_machine"], f"Imprimer « {b['nom']} » en priorité",
                           f"{eur(b['marge_h_machine'])}/h de machine", phr,
                           source_mesuree(reel["n"]) if reel else "estimé (tranchage et prix " + ("fixé)" if b["base"] == "fixe" else "conseillé)"),
                           "fiche", b["id"], "Voir la fiche"))
    elif produits:
        a_mesurer.append("Gain par heure de machine : mesure au moins un produit (tranchage) et fixe son prix pour le classer.")
    else:
        a_mesurer.append("Aucun produit à analyser : crée un candidat à partir d'un objet que l'application sait générer.")

    # 6) atelier le mieux place pour le meilleur produit (matiere disponible)
    if classes and len(matieres) >= 2:
        mat = classes[0]["matiere"] or "PLA"
        dispo = sorted(((a, d.get(mat, 0)) for a, d in matieres.items()), key=lambda kv: -kv[1])
        if dispo[0][1] > 0 and dispo[0][1] > dispo[1][1]:
            conseils.append(_c("atelier", 25, f"L'atelier {dispo[0][0].capitalize()} est le mieux placé",
                               f"{dispo[0][1] / 1000:.2f} kg de {mat}".replace(".", ","),
                               f"Pour « {classes[0]['nom']} » : c'est l'atelier qui a le plus de {mat} en stock "
                               f"(l'autre : {dispo[1][1] / 1000:.2f} kg).".replace(".", ",", 1),
                               "mesuré (stock publié par chaque atelier)", "ouvrir_atelier", dispo[0][0], "Voir les ateliers"))

    if not nb_reel:
        a_mesurer.append("Taux d'échec et temps réels : aucune impression suivie. Lance les impressions depuis l'onglet "
                         "Impression (suivi automatique) ou déclare-les ici.")
    elif not any(p["reel"] for p in produits if p["id"]):
        a_mesurer.append("Coût réel par pièce : les impressions suivies ne sont rattachées à aucun candidat. Mesure le candidat "
                         "depuis son tranchage pour que ses impressions lui soient comptées.")

    conseils.sort(key=lambda c: -c["impact"])
    vus, garde = set(), []
    for c in conseils:                                   # un seul conseil par (regle, cible)
        k = (c["code"], c["cible"])
        if k not in vus:
            vus.add(k); garde.append(c)
    return {"genere_le": modele.maintenant_txt(t), "conseils": garde[:MAX_CONSEILS], "a_mesurer": a_mesurer,
            "indicateurs": {"produits": produits, "machines": machines, "matieres": matieres,
                            "impressions_suivies": len(lignes), "impressions_declarees": len(rent.get("impressions") or [])},
            "regle": "Chaque chiffre vient d'une mesure (impressions suivies, déductions, stock) ou d'un calcul expliqué ; "
                     "sans donnée, pas de conseil."}
