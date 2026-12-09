"""Calendrier des occasions : dates CALCULEES par regle (aucune source externe, aucune date inventee) et retro-planning.

Regles :
    Paques               algorithme gregorien anonyme (Meeus / Jones / Butcher)
    Fete des grands-meres  premier dimanche de mars
    Fete des meres       dernier dimanche de mai, reporte au premier dimanche de juin s'il tombe le jour de la Pentecote
    Fete des peres       troisieme dimanche de juin
    Vendredi noir        lendemain du quatrieme jeudi de novembre
Les dates qui ne se calculent pas (rentree, soldes, marches locaux) sont saisies par l'utilisateur (occasions_perso)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import modele


def paques(annee: int) -> date:
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mois = (h + l - 7 * m + 114) // 31
    jour = (h + l - 7 * m + 114) % 31 + 1
    return date(annee, mois, jour)


def _nieme(annee, mois, jour_semaine, n) -> date:
    """n-ieme jour de semaine du mois (lundi = 0 ... dimanche = 6)."""
    d = date(annee, mois, 1)
    d += timedelta(days=(jour_semaine - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _dernier(annee, mois, jour_semaine) -> date:
    d = date(annee + (mois == 12), mois % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - jour_semaine) % 7)


def fete_des_meres(annee: int) -> date:
    d = _dernier(annee, 5, 6)
    if d == paques(annee) + timedelta(days=49):          # Pentecote
        d = _nieme(annee, 6, 6, 1)
    return d


def occasions(annee: int) -> list:
    """Les occasions calculables de l'annee, triees par date."""
    p = paques(annee)
    liste = [
        ("saint_valentin", "Saint-Valentin", date(annee, 2, 14), "date fixe : 14 février"),
        ("grands_meres", "Fête des grands-mères", _nieme(annee, 3, 6, 1), "premier dimanche de mars"),
        ("paques", "Pâques", p, "calcul grégorien (Meeus)"),
        ("fete_meres", "Fête des mères", fete_des_meres(annee), "dernier dimanche de mai (premier de juin si Pentecôte)"),
        ("fete_peres", "Fête des pères", _nieme(annee, 6, 6, 3), "troisième dimanche de juin"),
        ("halloween", "Halloween", date(annee, 10, 31), "date fixe : 31 octobre"),
        ("vendredi_noir", "Vendredi noir", _nieme(annee, 11, 3, 4) + timedelta(days=1), "lendemain du quatrième jeudi de novembre"),
        ("noel", "Noël", date(annee, 12, 25), "date fixe : 25 décembre"),
    ]
    return sorted(({"id": f"{k}_{annee}", "cle": k, "nom": n, "date": d.isoformat(), "regle": r, "nature": "calcul"}
                   for k, n, d, r in liste), key=lambda o: o["date"])


def prochaines(t: datetime, rent: dict | None = None, mois: int = 13) -> list:
    """Occasions a venir (calculees + saisies) sur `mois` mois, avec le nombre de jours restants."""
    auj = t.date()
    fin = auj + timedelta(days=int(mois * 30.5))
    out = [o for a in (auj.year, auj.year + 1, auj.year + 2) for o in occasions(a)]
    for o in (rent or {}).get("occasions_perso", []):
        d = modele.lire_date(o.get("date"))
        if d:
            out.append({"id": o.get("id"), "cle": "perso", "nom": o.get("nom") or "Date personnelle", "date": d.date().isoformat(),
                        "regle": "saisie par l'utilisateur", "nature": "saisie"})
    res = []
    for o in out:
        d = date.fromisoformat(o["date"])
        if auj <= d <= fin:
            res.append(dict(o, jours=(d - auj).days))
    return sorted(res, key=lambda o: o["date"])


def retro_planning(occasion: dict, t: datetime, rent: dict, analyse: dict | None = None) -> dict:
    """Jalons a rebours pour etre pret a une occasion. Sans les delais saisis (livraison au client, avance de mise en ligne),
    le jalon correspondant est « manquant » au lieu d'etre invente.

        derniere expedition  = date - delai de livraison au client
        fin de production    = derniere expedition - 1 jour
        mise en ligne        = date - avance de mise en ligne
        debut de production  = fin de production - jours pour fabriquer le stock vise (si la capacite est connue)"""
    auj = t.date()
    d = date.fromisoformat(occasion["date"])
    h = modele.hypotheses(rent)
    exp, avance = h["delai_expedition_j"]["valeur"], h["avance_mise_en_ligne_j"]["valeur"]
    jalons = []

    def jalon(cle, label, quand, formule, manque=None):
        if quand is None:
            jalons.append({"cle": cle, "label": label, "date": None, "jours": None, "etat": "manquant", "formule": formule,
                           "manque": manque})
        else:
            j = (quand - auj).days
            jalons.append({"cle": cle, "label": label, "date": quand.isoformat(), "jours": j,
                           "etat": "depasse" if j < 0 else ("a_risque" if j <= 7 else "ok"), "formule": formule, "manque": None})
    en_ligne = d - timedelta(days=int(avance)) if avance is not None else None
    expedition = d - timedelta(days=int(exp)) if exp is not None else None
    fin_prod = expedition - timedelta(days=1) if expedition else None
    jalon("mise_en_ligne", "Annonce en ligne au plus tard", en_ligne, "date - avance de mise en ligne", "avance_mise_en_ligne_j")
    jalon("fin_production", "Fin de production au plus tard", fin_prod, "dernière expédition - 1 jour", "delai_expedition_j")
    jalon("derniere_expedition", "Dernière expédition", expedition, "date - délai de livraison au client", "delai_expedition_j")
    faisable = None
    raisons = []
    if analyse:
        c = analyse.get("_candidat") or {}
        cible = modele.num(c.get("stock_cible"))
        cap = analyse.get("capacite")
        if fin_prod and cible and cap and cap.get("unites_jour"):
            a_faire = max(0.0, cible - analyse["stock"]["fini"])
            jours_prod = int(-(-a_faire // cap["unites_jour"])) if a_faire > 0 else 0
            jalon("debut_production", f"Début de production ({a_faire:.0f} unité(s) à fabriquer)",
                  fin_prod - timedelta(days=jours_prod), "fin de production - unités à fabriquer / unités par jour")
        if analyse["statut"] != "boutique":
            if en_ligne is not None and en_ligne < auj:
                raisons.append("la date de mise en ligne est déjà passée et le produit n'est pas en boutique")
            if analyse["controle"]["restantes"]:
                raisons.append(f"{analyse['controle']['restantes']} étape(s) restante(s) avant la boutique")
    depasses = [j for j in jalons if j["etat"] == "depasse"]
    if depasses:
        faisable = False
        raisons.insert(0, "jalon dépassé : " + ", ".join(j["label"].lower() for j in depasses))
    elif any(j["etat"] == "manquant" for j in jalons):
        faisable = None
        raisons.append("délais non saisis : faisabilité inconnue")
    else:
        faisable = not any("déjà passée" in r for r in raisons)
    return {"occasion": occasion, "jours": (d - auj).days, "jalons": sorted(jalons, key=lambda j: (j["date"] is None, j["date"] or "")),
            "faisable": faisable, "raisons": raisons}


def carte(t: datetime, rent: dict, analyses: list) -> dict:
    """Carte Calendrier : prochaines occasions, et pour chacune les candidats qui la visent avec leurs jalons."""
    par_id = {a["id"]: a for a in analyses}
    out = []
    for o in prochaines(t, rent):
        vises = []
        for a in analyses:
            c = a.get("_candidat") or {}
            if a["statut"] != "ecarte" and (o["id"] in (c.get("occasions") or []) or o["cle"] in (c.get("occasions") or [])):
                rp = retro_planning(o, t, rent, par_id[a["id"]])
                vises.append({"id": a["id"], "nom": a["nom"], "etape_label": a["etape_label"], "faisable": rp["faisable"],
                              "raisons": rp["raisons"], "jalons": rp["jalons"]})
        out.append(dict(o, planning=retro_planning(o, t, rent), candidats=vises))
    h = modele.hypotheses(rent)
    manque = [h[k]["label"] for k in ("delai_expedition_j", "avance_mise_en_ligne_j") if h[k]["valeur"] is None]
    cible = next((o for o in out if o["planning"]["faisable"] is True), None)       # jamais une cible sur des delais inconnus
    return {"occasions": out, "premiere_cible": cible["id"] if cible else None, "hypotheses_manquantes": manque,
            "message": ("Saisis le délai de livraison au client et l'avance de mise en ligne : sans eux, impossible de dire "
                        "quelle occasion est encore atteignable." if manque else
                        (f"Première occasion atteignable : {cible['nom']} ({cible['jours']} jours)." if cible else
                         "Aucune occasion atteignable sur la période avec les délais saisis.")),
            "note": "Dates calculées par règle. Rentrée, soldes et marchés locaux ne se calculent pas : ajoute-les à la main."}
