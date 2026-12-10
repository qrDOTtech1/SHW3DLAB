"""COMMANDE -> TACHES PAR ATELIER (prevu pour la future boutique ; aucune interface boutique ici).

Une commande :
    {"id": "C-0001", "client": {"region": "Bretagne", "ville": "Rennes"},
     "lignes": [{"ref": "pc-01", "nom": "Porte-clé Léa", "procede": "fdm_mono", "quantite": 2,
                 "matiere": "PLA", "couleur": "#ffffff", "grammes": 12}, ...]}
procede : une cle de modele.CAPACITES (fdm_mono, fdm_multi, impression_3d_pro, uv, laser, gravure).

Pour chaque ligne, chaque atelier capable recoit un score :
    capacite absente               -> exclu
    stock (matiere ; couleur)      -> +4 si la matiere ET la couleur couvrent la quantite, +1 matiere seule, 0 sinon ;
                                      Nico : stock illimite (+4) mais partenaire (-2 : on garde le travail en interne
                                      quand un atelier interne peut le faire)
    proximite du client            -> +1,5 meme region, sinon moins selon la distance entre regions (0 a -1,5 ; -1 pour 600 km)
Le meilleur score gagne (egalite : ordre Steven, Hugo, Nico). Les lignes sont regroupees par atelier = une tache.
"""
from __future__ import annotations

import math

from atelier.ateliers import modele as M

# centre approximatif des regions metropolitaines (lat, lon) : sert seulement a la proximite
REGIONS = {
    "île-de-france": (48.7, 2.5), "bretagne": (48.2, -2.9), "provence-alpes-côte d'azur": (43.9, 6.1),
    "normandie": (49.1, 0.1), "hauts-de-france": (50.0, 2.8), "grand est": (48.7, 5.6),
    "pays de la loire": (47.5, -0.8), "centre-val de loire": (47.5, 1.7), "bourgogne-franche-comté": (47.2, 4.8),
    "nouvelle-aquitaine": (45.2, 0.2), "occitanie": (43.7, 2.1), "auvergne-rhône-alpes": (45.5, 4.5),
    "corse": (42.1, 9.1),
}
ALIAS = {"idf": "île-de-france", "ile-de-france": "île-de-france", "paca": "provence-alpes-côte d'azur",
         "provence-alpes-cote d'azur": "provence-alpes-côte d'azur", "nice": "provence-alpes-côte d'azur",
         "paris": "île-de-france", "rennes": "bretagne", "brest": "bretagne", "marseille": "provence-alpes-côte d'azur"}


def _region(x: str | None) -> str | None:
    if not x:
        return None
    s = str(x).strip().lower()
    return ALIAS.get(s, s if s in REGIONS else None)


def distance_km(r1: str | None, r2: str | None) -> float | None:
    a, b = REGIONS.get(_region(r1) or ""), REGIONS.get(_region(r2) or "")
    if not a or not b:
        return None
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def _stock_ok(stock: dict, ligne: dict) -> tuple[int, str]:
    if stock.get("illimite"):
        return 4, "stock illimité"
    besoin = float(ligne.get("grammes") or 0) * max(int(ligne.get("quantite") or 1), 1)
    mat = str(ligne.get("matiere") or "PLA").upper()
    coul = str(ligne.get("couleur") or "").lower()
    res = M.resume_stock(stock)
    g_mat = sum(g for (m, _), g in res.items() if m == mat)
    g_coul = sum(g for (m, c), g in res.items() if m == mat and (not coul or c == coul))
    if g_coul >= besoin and (coul or g_mat >= besoin):
        return 4, f"stock {mat}{' ' + coul if coul else ''} suffisant ({g_coul:.0f} g pour {besoin:.0f} g)"
    if g_mat >= besoin:
        return 1, f"{mat} en stock ({g_mat:.0f} g) mais pas cette couleur"
    return 0, f"stock {mat} insuffisant ({g_mat:.0f} g pour {besoin:.0f} g)"


def _proximite(fiche: dict, client: dict) -> tuple[float, str]:
    rc = (client or {}).get("region") or (client or {}).get("ville")
    if not rc:
        return 0.0, "région du client inconnue"
    if _region(rc) and _region(rc) == _region(fiche.get("region")):
        return 1.5, f"même région que le client ({fiche.get('region')})"
    d = distance_km(rc, fiche.get("region"))
    if d is None:
        return 0.0, "distance inconnue"
    return round(-min(1.5, d / 600.0), 2), f"≈ {d:.0f} km du client"


def proposer(commande: dict, fiches: list, stocks: dict) -> dict:
    """fiches : modele.fiches(data) ; stocks : atelier -> modele.stock_atelier(...).
    Rend {"commande", "taches": [{atelier, nom, lignes, raisons}], "non_attribuees": [...]}."""
    client = commande.get("client") or {}
    par_atelier, non = {}, []
    for ligne in commande.get("lignes") or []:
        proc = ligne.get("procede") or "fdm_mono"
        candidats = []
        for i, f in enumerate(fiches):
            if proc not in (f.get("capacites") or []):
                continue
            s_stock, r_stock = _stock_ok(stocks.get(f["id"]) or {}, ligne)
            s_prox, r_prox = _proximite(f, client)
            s_part = -2.0 if f.get("type") == "partenaire" and proc in ("fdm_mono", "fdm_multi") else 0.0
            score = s_stock + s_prox + s_part
            candidats.append((score, -i, f, [r_stock, r_prox] + (["partenaire : interne préféré pour le FDM"] if s_part else [])))
        if not candidats:
            non.append({**ligne, "raison": f"aucun atelier ne sait faire « {M.CAPACITES.get(proc, proc)} »"})
            continue
        candidats.sort(key=lambda c: (c[0], c[1]), reverse=True)
        score, _, f, raisons = candidats[0]
        t = par_atelier.setdefault(f["id"], {"atelier": f["id"], "nom": f["nom"], "lignes": [], "raisons": []})
        t["lignes"].append({**ligne, "score": round(score, 2), "raisons": raisons,
                            "alternatives": [{"atelier": c[2]["id"], "score": round(c[0], 2)} for c in candidats[1:]]})
    taches = [par_atelier[a] for a in M.ORDRE if a in par_atelier]
    for t in taches:
        t["quantite"] = sum(max(int(x.get("quantite") or 1), 1) for x in t["lignes"])
        t["envoi"] = "dossier d'envoi" if t["atelier"] == M.NICO else "file de l'atelier"
    return {"commande": commande.get("id"), "client": client, "taches": taches, "non_attribuees": non}
