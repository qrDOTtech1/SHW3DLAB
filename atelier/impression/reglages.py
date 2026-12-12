"""REGLAGES AUTO : mesure la piece, part des 4 qualites officielles (Brouillon / Standard / Fine / Vitrine) et ajuste
supports, parois, remplissage, vitesse, bordure... a la piece, TOUJOURS dans des bornes sures (BORNES).

Entrees : la geometrie (trimesh), les indices d'impression du generateur (atelier/impression/indices.py) et la fonction
de la piece ('deco' | 'fonctionnelle' | 'mecanique' | 'flexible' | 'jouet'). Sorties : des reglages NEUTRES (vocabulaire
de ce fichier) + les raisons de chaque ajustement + une estimation temps / grammes / cout. `vers_cura` et `vers_orca`
les traduisent pour CuraEngine (K2 SE) et Bambu Studio / OrcaSlicer (A1).
Rien ici ne parle a une imprimante.
"""
from __future__ import annotations

import math

import numpy as np

from atelier.impression import profils_officiels

DENSITE = {"PLA": 1.24, "PLA+": 1.24, "PETG": 1.27, "TPU": 1.21, "ABS": 1.04, "ASA": 1.07}
FONCTIONS = ("deco", "fonctionnelle", "mecanique", "flexible", "jouet")

# Peau (dessus / dessous) exprimee en MM, pas en nombre de couches : a 0,12 mm, 6 couches = 0,72 mm seulement, et le
# remplissage transparait en creux sur le dessus (retour d'impression reelle du 10/12 : carte NFC en Fine « moche »).
# dessus_mm / dessous_mm = epaisseurs minimales ; vitesse_peau_mm_s = vitesse de la derniere peau visible (roofing) ;
# lissage : "non" | "dessus" (toutes les faces du dessus : sur une carte en relief, « le plus haut seulement » ne lisserait
# QUE le decor et laisserait la face de la carte brute, mesure sur G-code reel) | "toutes" (idem, passe plus serree et lente).
QUALITES = {
    "brouillon": {"nom": "Brouillon", "couche_mm": 0.28, "parois": 2, "dessus": 4, "dessous": 3, "remplissage_pct": 15,
                  "motif": "grille", "vitesse_mm_s": 350, "debit_mm3_s": 26.0, "acc": 12000,
                  "dessus_mm": 0.8, "dessous_mm": 0.6, "vitesse_peau_mm_s": 200, "peau_soignee": False, "lissage": "non",
                  "points_forts": ["Le plus rapide", "Prototype, essai d'emboitement", "Le moins cher"],
                  "limites": "couches visibles, petits details empâtés"},
    "standard": {"nom": "Standard", "couche_mm": 0.20, "parois": 2, "dessus": 5, "dessous": 3, "remplissage_pct": 15,
                 "motif": "grille", "vitesse_mm_s": 300, "debit_mm3_s": 20.0, "acc": 10000,
                 "dessus_mm": 1.0, "dessous_mm": 0.6, "vitesse_peau_mm_s": 120, "peau_soignee": True, "lissage": "non",
                 "points_forts": ["Bon compromis temps / rendu", "Pièces du quotidien", "Réglage officiel par défaut"],
                 "limites": "couches légèrement visibles de près"},
    "fine": {"nom": "Fine", "couche_mm": 0.12, "parois": 3, "dessus": 9, "dessous": 7, "remplissage_pct": 15,
             "motif": "gyroide", "vitesse_mm_s": 200, "debit_mm3_s": 12.0, "acc": 7000,
             "dessus_mm": 1.0, "dessous_mm": 0.8, "vitesse_peau_mm_s": 60, "peau_soignee": True, "lissage": "non",
             "points_forts": ["Courbes et textes nets", "Dessus plein ≥ 1 mm, peau monotone lente",
                              "Petits détails lisibles"],
             "limites": "environ 1,6 fois plus long que Standard ; dessus non lissé"},
    "boutique": {"nom": "Boutique", "couche_mm": 0.12, "parois": 3, "dessus": 10, "dessous": 7, "remplissage_pct": 15,
                 "motif": "gyroide", "vitesse_mm_s": 170, "debit_mm3_s": 10.0, "acc": 6000,
                 "dessus_mm": 1.2, "dessous_mm": 0.84, "vitesse_peau_mm_s": 45, "peau_soignee": True,
                 "lissage": "dessus", "dessous_soigne": True,
                 "points_forts": ["Dessus lissé (ironing), sans creux", "Dessous soigné : 1re couche lente, monotone",
                                  "Objets à vendre ou à offrir"],
                 "limites": "plus long que Fine (lissage) ; flancs pas lissés"},
    "vitrine": {"nom": "Vitrine", "couche_mm": 0.08, "parois": 5, "dessus": 13, "dessous": 10, "remplissage_pct": 20,
                "motif": "gyroide", "vitesse_mm_s": 120, "debit_mm3_s": 6.5, "acc": 4000,
                "dessus_mm": 1.0, "dessous_mm": 0.8, "vitesse_peau_mm_s": 35, "peau_soignee": True,
                "lissage": "toutes", "dessous_soigne": True,
                "points_forts": ["Rendu le plus lisse, couches quasi invisibles",
                                 "TOUTES les surfaces pleines lissées (ironing)",
                                 "Paroi extérieure lente, joint caché : pièce d'exposition"],
                "limites": "le plus long ; inutile sur une pièce cachée"},
}
ORDRE = list(QUALITES)

# bornes SURES : rien ne sort d'ici, ni les regles ni le modele appris
BORNES = {"parois": (2, 6), "dessus": (3, 16), "dessous": (3, 14), "remplissage_pct": (5, 100),
          "vitesse_facteur": (0.4, 1.0), "bordure_mm": (0.0, 10.0), "supports": ("aucun", "arbre", "normal"),
          "motif": ("grille", "gyroide", "lignes", "nid_abeille", "concentrique", "triangles", "trihexagone", "cubique",
                    "eclair", "zigzag"),
          # motifs des surfaces VISIBLES (dessus / dessous) : auto = choix de la qualite (lignes monotones)
          "motif_dessus": ("auto", "lignes", "concentrique", "zigzag", "hilbert", "archimede", "spirale"),
          "motif_dessous": ("auto", "lignes", "concentrique", "zigzag", "hilbert", "archimede", "spirale")}
MOTIFS_SURFACE = {"auto": "Auto (lignes monotones)", "lignes": "Lignes", "concentrique": "Concentrique", "zigzag": "Zigzag",
                  "hilbert": "Courbe de Hilbert", "archimede": "Cordes d'Archimède", "spirale": "Spirale octogramme"}
MOTIFS_REMPLISSAGE = {"grille": "Grille", "gyroide": "Gyroïde", "lignes": "Lignes", "nid_abeille": "Cubique (nid d'abeille)",
                      "concentrique": "Concentrique", "triangles": "Triangles", "trihexagone": "Tri-hexagone",
                      "cubique": "Cubique", "eclair": "Éclair (rapide, décor)", "zigzag": "Zigzag"}
SURFACE_CURA_SEUL = ("hilbert", "archimede", "spirale")    # CuraEngine (K2 SE) ne les a pas -> concentrique, et c'est dit


def borner(r: dict) -> dict:
    r = dict(r)
    for k, b in BORNES.items():
        if k not in r:
            continue
        if isinstance(b[0], str):
            if r[k] not in b:
                r[k] = b[0] if k in ("supports", "motif_dessus", "motif_dessous") else "grille"
        else:
            lo, hi = b
            v = float(r[k])
            v = min(max(v, lo), hi)
            r[k] = int(round(v)) if isinstance(lo, int) else round(v, 2)
    return r


# ------------------------------------------------------------------ mesure de la geometrie
def mesurer(m, echantillons: int = 600) -> dict:
    """Traits geometriques utiles a l'impression (mm, cm2, cm3). Piece supposee posee telle qu'elle sera imprimee."""
    import trimesh
    m = m.copy()
    m.apply_translation([0, 0, -m.bounds[0][2]])
    ext = [float(x) for x in m.extents]
    nz = m.face_normals[:, 2]
    zc = m.triangles_center[:, 2]
    aire = m.area_faces
    base = (nz < -0.98) & (zc < 0.15)
    surface_plateau = float(aire[base].sum())
    vers_bas = (nz < -math.cos(math.radians(45))) & (zc > 0.3)
    surplombs = float(aire[vers_bas].sum())
    ponts = float(aire[(nz < -0.98) & (zc > 0.3)].sum())          # faces horizontales en l'air : ponts ou plafonds
    # epaisseur : rayon lance vers l'interieur depuis des points de surface, distance au premier mur oppose
    epaisseurs = []
    try:
        pts, fi = trimesh.sample.sample_surface(m, min(echantillons, max(50, len(m.faces))), seed=1)
        dirs = -m.face_normals[fi]
        orig = pts + dirs * 0.01
        loc, idx_r, _ = m.ray.intersects_location(orig, dirs, multiple_hits=False)
        if len(loc):
            d = np.linalg.norm(loc - orig[idx_r], axis=1)
            epaisseurs = d[d > 0.02]
    except Exception:
        epaisseurs = []
    ep = np.asarray(epaisseurs, float)
    ep_min = float(np.percentile(ep, 3)) if len(ep) else None
    fines = float((ep < 1.2).mean()) if len(ep) else 0.0
    # petits details : aretes tres courtes par rapport a la piece (textes, gravures)
    longueurs = m.edges_unique_length if len(m.edges_unique) else np.array([1.0])
    details = float((longueurs < 0.6).mean())
    try:
        corps = len(m.split(only_watertight=False))
    except Exception:
        corps = 1
    vol = abs(float(m.volume)) / 1000 if m.is_volume else float(m.convex_hull.volume) / 1000 * 0.5
    empreinte = max(ext[0] * ext[1], 1e-6)
    return {"dimensions_mm": [round(x, 2) for x in ext], "hauteur_mm": round(ext[2], 2),
            "volume_cm3": round(vol, 3), "surface_cm2": round(float(m.area) / 100, 2),
            "surface_plateau_cm2": round(surface_plateau / 100, 2),
            "contact_pct": round(100 * surface_plateau / empreinte, 1),
            "elancement": round(ext[2] / max(math.sqrt(max(surface_plateau, 1.0)), 1.0), 2),
            "surplombs_cm2": round(surplombs / 100, 2), "surplombs_pct": round(float(100 * surplombs / max(m.area, 1e-6)), 1),
            "ponts_cm2": round(ponts / 100, 2), "epaisseur_min_mm": round(ep_min, 2) if ep_min is not None else None,
            "parois_fines_pct": round(100 * fines, 1), "petits_details_pct": round(100 * details, 1),
            "corps": int(corps), "etanche": bool(m.is_watertight), "triangles": int(len(m.faces))}


# ------------------------------------------------------------------ regles d'adaptation
def adapter(traits: dict, qualite: str, indices: dict | None = None, fonction: str = "deco",
            matiere: str = "PLA", machine: dict | None = None) -> tuple[dict, list]:
    """Reglages de la qualite officielle ajustes a la piece. Rend (reglages bornes, raisons lisibles)."""
    if qualite not in QUALITES:
        raise ValueError(f"qualite inconnue : {qualite!r} ; connues : {ORDRE}")
    q = QUALITES[qualite]
    off = (profils_officiels.qualites_officielles().get((machine or {}).get("id", ""), {}) or {}).get(qualite, {})
    r = {"qualite": qualite, "couche_mm": q["couche_mm"], "parois": max(q["parois"], int(off.get("wall_loops", 0))),
         "dessus": max(q["dessus"], int(off.get("top_shell_layers", 0))),
         "dessous": max(q["dessous"], int(off.get("bottom_shell_layers", 0))),
         "remplissage_pct": q["remplissage_pct"], "motif": q["motif"], "supports": "aucun", "bordure_mm": 0.0,
         "vitesse_facteur": 1.0, "premiere_couche_lente": bool(q.get("dessous_soigne")),
         "lissage": q.get("lissage", "non") != "non", "lissage_toutes": q.get("lissage") == "toutes",
         "joint": "aligne" if qualite in ("brouillon", "standard") else "cache", "matiere": matiere}
    raisons = []
    ind = dict(indices or {})
    t = traits

    # supports
    if t.get("surplombs_cm2", 0) > 0.5 or t.get("surplombs_pct", 0) > 3:
        r["supports"] = "arbre"
        raisons.append(f"{t['surplombs_cm2']} cm² en surplomb (> 45°) : supports arborescents")
    elif t.get("ponts_cm2", 0) > 2:
        r["supports"] = "arbre"
        raisons.append(f"{t['ponts_cm2']} cm² de plafonds en l'air : supports arborescents")
    elif t.get("ponts_cm2", 0) > 0.2:
        r["vitesse_facteur"] = min(r["vitesse_facteur"], 0.8)
        raisons.append("petits ponts : vitesse réduite pour qu'ils tiennent sans support")
    # adherence
    if t.get("contact_pct", 100) < 20 or t.get("elancement", 0) > 3:
        r["bordure_mm"] = 5.0
        raisons.append("peu de surface au plateau ou pièce élancée : bordure 5 mm contre le décollement")
    if t.get("surface_plateau_cm2", 0) > 60:
        r["premiere_couche_lente"] = True
        raisons.append("grande surface au plateau : première couche lente")
    # parois fines / petits details
    em = t.get("epaisseur_min_mm")
    if em is not None and em < 1.0:
        r["vitesse_facteur"] = min(r["vitesse_facteur"], 0.7)
        r["premiere_couche_lente"] = True
        raisons.append(f"paroi de {em} mm : vitesse réduite, première couche soignée")
    if t.get("petits_details_pct", 0) > 15 and qualite in ("brouillon", "standard"):
        r["vitesse_facteur"] = min(r["vitesse_facteur"], 0.8)
        raisons.append("beaucoup de petits détails : vitesse réduite pour les garder nets")
    if t.get("hauteur_mm", 0) > 150:
        r["vitesse_facteur"] = min(r["vitesse_facteur"], 0.85)
        raisons.append("pièce haute : vitesse réduite (moins d'oscillations en haut)")
    # fonction
    if fonction == "mecanique":
        r["parois"] += 2; r["remplissage_pct"] = max(r["remplissage_pct"], 40); r["motif"] = "gyroide"
        raisons.append("pièce mécanique : +2 parois, remplissage 40 % gyroïde")
    elif fonction == "fonctionnelle":
        r["parois"] += 1; r["remplissage_pct"] = max(r["remplissage_pct"], 25)
        raisons.append("pièce fonctionnelle : +1 paroi, remplissage 25 %")
    elif fonction == "flexible":
        r["vitesse_facteur"] = min(r["vitesse_facteur"], 0.5); r["remplissage_pct"] = min(r["remplissage_pct"], 15)
        raisons.append("pièce souple : vitesse 50 %, remplissage faible")
    elif fonction == "jouet":
        r["parois"] += 1; r["remplissage_pct"] = max(r["remplissage_pct"], 20)
        raisons.append("jouet : +1 paroi pour encaisser les chocs")
    if matiere == "TPU":
        r["vitesse_facteur"] = min(r["vitesse_facteur"], 0.5)
        raisons.append("TPU : vitesse 50 %")
    # petites pieces : remplissage plein quasi gratuit, et plus solide
    if t.get("volume_cm3", 99) < 1.0:
        r["remplissage_pct"] = max(r["remplissage_pct"], 100 if t.get("volume_cm3", 99) < 0.4 else 50)
        raisons.append("petite pièce : remplissage renforcé (coût négligeable)")
    # indices du generateur : priment sur les regles (ils connaissent la piece)
    if ind:
        if "parois" in ind: r["parois"] = max(r["parois"], int(ind["parois"]))
        if "remplissage_pct" in ind: r["remplissage_pct"] = max(r["remplissage_pct"], float(ind["remplissage_pct"]))
        if "dessus_dessous" in ind:
            r["dessus"] = max(r["dessus"], int(ind["dessus_dessous"])); r["dessous"] = max(r["dessous"], int(ind["dessus_dessous"]))
        if "motif_remplissage" in ind: r["motif"] = ind["motif_remplissage"]
        if "supports" in ind:
            s = ind["supports"]
            r["supports"] = "aucun" if s is False else ("arbre" if s in ("auto", "arbre") else "normal")
        if "bordure_mm" in ind: r["bordure_mm"] = max(r["bordure_mm"], float(ind["bordure_mm"]))
        if ind.get("premiere_couche_soignee"): r["premiere_couche_lente"] = True
        if ind.get("lissage_dessus"): r["lissage"] = True
        if ind.get("vitesse") == "lente":       # « lente » = soigne, pas escargot : la K2 / l'A1 restent rapides
            r["vitesse_facteur"] = min(r["vitesse_facteur"], 0.8)
        if ind.get("joint") in ("cache", "aligne", "aleatoire"): r["joint"] = ind["joint"]
        if qualite in ("fine", "boutique", "vitrine") and r["joint"] == "aligne":
            r["joint"] = "cache"
        if "couche_mm" in ind and float(ind["couche_mm"]) < r["couche_mm"] and qualite != "brouillon":
            raisons.append(f"le générateur conseille {ind['couche_mm']} mm : couche gardée à {r['couche_mm']} pour "
                           "cette qualité (choisis Fine, Boutique ou Vitrine pour la suivre)")
        raisons.append("indices du générateur appliqués" + (f" : {ind['remarques']}" if ind.get("remarques") else ""))
    # peau en MM (jamais moins, quelle que soit la source) : c'est elle qui empeche le remplissage de creuser le dessus
    h = float(r["couche_mm"])
    n_dessus = math.ceil(round(float(q.get("dessus_mm", 0)) / h, 3))
    n_dessous = math.ceil(round(float(q.get("dessous_mm", 0)) / h, 3))
    if n_dessus > r["dessus"] or n_dessous > r["dessous"]:
        r["dessus"], r["dessous"] = max(r["dessus"], n_dessus), max(r["dessous"], n_dessous)
    r["dessus_mm"] = round(r["dessus"] * h, 2)
    r["dessous_mm"] = round(r["dessous"] * h, 2)
    return borner(r), raisons


# ------------------------------------------------------------------ estimation temps / grammes / cout
def estimer(traits: dict, r: dict, matiere: str = "PLA", prix_kg: float = 20.0, couts: dict | None = None) -> dict:
    """Estimation sans trancher (le tranchage reel donne ensuite les vrais chiffres). Volume extrude = coque + remplissage
    + supports ; temps = volume / debit de la qualite + temps par couche."""
    q = QUALITES[r["qualite"]]
    v = max(float(traits.get("volume_cm3", 0)), 0.001)
    s = float(traits.get("surface_cm2", 0))
    ep_coque = r["parois"] * 0.42 / 10                              # cm
    v_coque = min(v, s * ep_coque * 0.5 + s * 0.5 * (r["dessus"] + r["dessous"]) / 2 * r["couche_mm"] / 10)
    v_imp = v_coque + max(v - v_coque, 0) * r["remplissage_pct"] / 100
    if r["supports"] != "aucun":
        v_imp += traits.get("surplombs_cm2", 0) * min(traits.get("hauteur_mm", 10), 60) / 10 * 0.08
    if r["bordure_mm"]:
        v_imp += r["bordure_mm"] / 10 * math.sqrt(max(traits.get("surface_plateau_cm2", 1), 1)) * 4 * r["couche_mm"] / 10
    g = v_imp * DENSITE.get(matiere, 1.24)
    debit = q["debit_mm3_s"] * r["vitesse_facteur"] * (0.6 if r["matiere"] == "TPU" else 1.0)
    couches = max(1, int(traits.get("hauteur_mm", 1) / r["couche_mm"]))
    t = v_imp * 1000 / max(debit, 0.5) + couches * 2.5 + 180          # + chauffe / calibrage
    if r["premiere_couche_lente"]:
        t += 60
    if r["lissage"]:
        t += traits.get("surface_cm2", 0) * (0.5 if r.get("lissage_toutes") else 0.3) * 6
    c = couts or {}
    h = t / 3600
    cout = g / 1000 * prix_kg + h * float(c.get("puissance_w", 120)) / 1000 * float(c.get("electricite_kwh", 0.25)) \
        + h * (float(c.get("machine_prix", 289)) / float(c.get("machine_vie_h", 3000)) + float(c.get("buse_eur_h", 0.02)))
    return {"temps_s": int(t), "grammes": round(g, 1), "cout_eur": round(cout, 2), "couches": couches,
            "methode": "estimation"}


def quatre_qualites(traits, indices=None, fonction="deco", matiere="PLA", machine=None, prix_kg=20.0, couts=None,
                    modele=None) -> dict:
    """Les qualites (5 : Brouillon, Standard, Fine, Boutique, Vitrine) cote a cote ; nom historique garde. `modele` (modele_reglages.Modele actif) peut remplacer les regles."""
    out = {}
    for q in ORDRE:
        r, raisons = adapter(traits, q, indices, fonction, matiere, machine)
        source = "regles"
        if modele is not None and modele.actif:
            choix = modele.choisir(traits, r)
            if choix:
                r, source = choix["reglages"], "modele"
                raisons = raisons + [f"modèle appris ({modele.n} impressions) : réussite prévue "
                                     f"{round(100 * choix['p_reussite'])} %, note prévue {choix['note']:.1f}/5"]
        e = estimer(traits, r, matiere, prix_kg, couts)
        if source == "modele" and modele is not None:
            e["temps_s"] = int(e["temps_s"] * modele.correction_temps(traits, r))
        out[q] = {"nom": QUALITES[q]["nom"], "reglages": r, "raisons": raisons, "estimation": e,
                  "points_forts": QUALITES[q]["points_forts"], "limites": QUALITES[q]["limites"], "source": source}
    return out


# ------------------------------------------------------------------ traductions vers les trancheurs
_MOTIF_CURA = {"grille": "grid", "gyroide": "gyroid", "lignes": "lines", "nid_abeille": "cubic", "concentrique": "concentric",
               "triangles": "triangles", "trihexagone": "trihexagon", "cubique": "cubic", "eclair": "lightning", "zigzag": "zigzag"}
_MOTIF_ORCA = {"grille": "grid", "gyroide": "gyroid", "lignes": "line", "nid_abeille": "honeycomb", "concentrique": "concentric",
               "triangles": "triangles", "trihexagone": "tri-hexagon", "cubique": "cubic", "eclair": "lightning", "zigzag": "zig-zag"}
_SURF_CURA = {"lignes": "lines", "concentrique": "concentric", "zigzag": "zigzag", "hilbert": "concentric",
              "archimede": "concentric", "spirale": "concentric"}
_SURF_ORCA = {"lignes": "monotonicline", "concentrique": "concentric", "zigzag": "rectilinear", "hilbert": "hilbertcurve",
              "archimede": "archimedeanchords", "spirale": "octagramspiral"}


def vers_cura(r: dict) -> dict:
    f = r["vitesse_facteur"]
    v = QUALITES[r["qualite"]]["vitesse_mm_s"] * f
    a = QUALITES[r["qualite"]].get("acc", 8000)
    out = {"layer_height": r["couche_mm"], "layer_height_0": max(r["couche_mm"], 0.2), "wall_line_count": r["parois"],
           "top_layers": r["dessus"], "bottom_layers": r["dessous"], "infill_sparse_density": r["remplissage_pct"],
           "infill_pattern": _MOTIF_CURA[r["motif"]], "speed_print": round(v), "speed_wall_0": round(v * 0.7),
           "speed_wall_x": round(v), "speed_infill": round(v * 1.2), "speed_topbottom": round(v * 0.8),
           "speed_layer_0": 35 if r["premiere_couche_lente"] else 60, "speed_travel": 500,
           # accelerations EXPLICITES (sinon Cura garde ses 500 mm/s2 par defaut sur une partie des mouvements :
           # carte NFC du 10/12 = 1 h 51 au lieu de ~40 min) ; K2 SE et A1 encaissent 10 000 a 20 000 mm/s2
           "acceleration_enabled": True, "acceleration_print": a, "acceleration_infill": a,
           "acceleration_wall": round(a * 0.7), "acceleration_wall_0": round(a * 0.5), "acceleration_wall_x": round(a * 0.7),
           "acceleration_topbottom": round(a * 0.7), "acceleration_travel": max(a, 10000),
           "acceleration_layer_0": 3000 if r["premiere_couche_lente"] else 5000, "acceleration_support": a,
           "jerk_enabled": False, "machine_acceleration": a,   # base de l'estimation ;TIME de Cura (lue par la K2)
           "support_enable": r["supports"] != "aucun", "support_structure": "tree" if r["supports"] == "arbre" else "normal",
           "support_type": "buildplate" if r.get("supports_plateau") else "everywhere",   # jamais dans un logement noye
           "adhesion_type": "brim" if r["bordure_mm"] > 0 else "skirt", "brim_width": r["bordure_mm"] or 0,
           "ironing_enabled": bool(r["lissage"]),
           "z_seam_type": {"aligne": "back", "cache": "sharpest_corner", "aleatoire": "random"}[r["joint"]]}
    out.update(_peau_cura(r, v, a))
    # ACCROCHE de la 1re couche (carte Boutique du 12/12 : filament pas ecrase sur le plateau, bord releve en dome) :
    # lignes plus larges et un peu plus de matiere a la 1re couche = ecrasement franc sur toute la surface
    # SAUTS EN Z (meme carte : 2 117 levees de 0,4 mm PAR COUCHE dans la peau du centre, couches 11 a 15 -> sur la K2 le
    # plateau descend / remonte sans arret, le fil ne se pose plus, dome) : levee seulement si la buse risque de toucher
    # une piece deja imprimee, deplacements gardes DANS la piece (sans retraction) sauf au-dessus de la peau visible
    out.update({"retraction_hop_only_when_collides": True, "retraction_combing": "noskin" if QUALITES[r["qualite"]].get("peau_soignee")
                else "all", "retraction_combing_max_distance": 0, "travel_avoid_other_parts": True,
                "retraction_min_travel": 1.5, "retraction_count_max": 30, "retraction_extrusion_window": 1.0})
    soigne = bool(QUALITES[r["qualite"]].get("dessous_soigne"))
    out.update({"initial_layer_line_width_factor": 120 if soigne else 110, "material_flow_layer_0": 106 if soigne else 103,
                "cool_fan_speed_0": 0, "cool_fan_full_layer": max(out.get("cool_fan_full_layer", 3), 4)})
    md, mb = r.get("motif_dessus", "auto"), r.get("motif_dessous", "auto")
    if md not in (None, "auto"):
        out.update({"roofing_pattern": _SURF_CURA[md], "top_bottom_pattern": _SURF_CURA[md],
                    "roofing_monotonic": md == "lignes", "skin_monotonic": md == "lignes"})
    if mb not in (None, "auto"):
        out.update({"top_bottom_pattern_0": _SURF_CURA[mb]})
    return out


def _peau_cura(r: dict, v: float, a: float) -> dict:
    """Dessus / dessous propres (CuraEngine) : epaisseurs en mm, peau monotone, dessus visible lent et ventile, aucune
    petite zone de peau supprimee (sinon trous autour des reliefs), recouvrement peau-paroi, lissage."""
    q = QUALITES[r["qualite"]]
    h = float(r["couche_mm"])
    vp = min(float(q.get("vitesse_peau_mm_s", v)), v * 0.8)
    o = {"top_thickness": round(r["dessus"] * h, 3), "bottom_thickness": round(r["dessous"] * h, 3),
         "cool_fan_enabled": True, "cool_fan_speed": 100, "cool_fan_speed_max": 100,
         "cool_fan_full_layer": 3}
    if r.get("matiere") in ("PETG", "ABS", "ASA"):
        o.update({"cool_fan_speed": 40, "cool_fan_speed_max": 60})
    if not q.get("peau_soignee"):
        return o
    o.update({"roofing_layer_count": 3 if h <= 0.12 else 2, "roofing_monotonic": True, "skin_monotonic": True,
              "roofing_pattern": "lines", "top_bottom_pattern": "lines",
              "speed_roofing": round(vp), "acceleration_roofing": round(min(a * 0.5, 3000)),
              "speed_wall_0_roofing": round(min(vp, v * 0.5)), "acceleration_wall_0_roofing": round(min(a * 0.4, 2500)),
              "skin_preshrink": 0, "top_skin_preshrink": 0, "bottom_skin_preshrink": 0,
              "min_skin_width_for_expansion": 0, "skin_overlap": 15, "skin_outline_count": 1,
              "small_skin_width": 0.4, "infill_overlap": 15, "connect_skin_polygons": False,   # True = virages en zigzag au bord
              "z_seam_corner": "z_seam_corner_inner", "cool_min_layer_time": 8})
    if q.get("dessous_soigne"):
        o.update({"flooring_layer_count": 1, "flooring_monotonic": True, "speed_layer_0": 30,
                  "acceleration_layer_0": 1500, "top_bottom_pattern_0": "lines", "skin_monotonic": True})
    if r["lissage"]:
        fin = bool(r.get("lissage_toutes"))
        o.update({"ironing_enabled": True, "ironing_only_highest_layer": False,
                  # zigzag MONOTONE : toutes les passes dans le meme sens (sinon motif en dents de scie visible)
                  "ironing_pattern": "zigzag", "ironing_monotonic": True, "ironing_line_spacing": 0.08 if fin else 0.1,
                  "ironing_flow": 12 if fin else 10, "ironing_inset": 0.3, "speed_ironing": 22 if fin else 30,
                  "acceleration_ironing": 1000 if fin else 1500})
    if r["qualite"] == "vitrine":
        o.update({"speed_wall_0": round(min(v * 0.5, 40)), "acceleration_wall_0": 1500, "outer_inset_first": True,
                  "wall_0_wipe_dist": 0.2, "z_seam_type": "sharpest_corner", "z_seam_corner": "z_seam_corner_inner",
                  "travel_avoid_other_parts": True, "retraction_combing": "noskin"})
    return o


def vers_orca(r: dict) -> dict:
    """Cles de process Bambu Studio / OrcaSlicer (valeurs en texte, comme dans leurs profils)."""
    f = r["vitesse_facteur"]
    v = QUALITES[r["qualite"]]["vitesse_mm_s"] * f
    return {"layer_height": str(r["couche_mm"]), "wall_loops": str(r["parois"]), "top_shell_layers": str(r["dessus"]),
            "bottom_shell_layers": str(r["dessous"]), "sparse_infill_density": f"{r['remplissage_pct']}%",
            "sparse_infill_pattern": _MOTIF_ORCA[r["motif"]], "outer_wall_speed": str(round(v * 0.75)),
            "inner_wall_speed": str(round(v)), "sparse_infill_speed": str(round(v * 1.3)),
            "initial_layer_speed": "35" if r["premiere_couche_lente"] else "60",
            "default_acceleration": str(QUALITES[r["qualite"]].get("acc", 8000)),
            "outer_wall_acceleration": str(round(QUALITES[r["qualite"]].get("acc", 8000) * 0.5)),
            "enable_support": "1" if r["supports"] != "aucun" else "0",
            "support_type": "tree(auto)" if r["supports"] == "arbre" else "normal(auto)",
            "support_on_build_plate_only": "1" if r.get("supports_plateau") else "0",
            "brim_type": "outer_only" if r["bordure_mm"] > 0 else "no_brim", "brim_width": str(r["bordure_mm"]),
            "ironing_type": "top" if r["lissage"] else "no ironing",
            "seam_position": {"aligne": "aligned", "cache": "back", "aleatoire": "random"}[r["joint"]],
            **_peau_orca(r, v)}


def _peau_orca(r: dict, v: float) -> dict:
    o = _peau_orca_base(r, v)
    md, mb = r.get("motif_dessus", "auto"), r.get("motif_dessous", "auto")
    if md not in (None, "auto"):
        o["top_surface_pattern"] = _SURF_ORCA[md]
    if mb not in (None, "auto"):
        o["bottom_surface_pattern"] = _SURF_ORCA[mb]
    return o


def _peau_orca_base(r: dict, v: float) -> dict:
    """Meme soin de peau pour Bambu Studio / OrcaSlicer (A1) : epaisseurs en mm, monotone, dessus lent, lissage."""
    q = QUALITES[r["qualite"]]
    h = float(r["couche_mm"])
    o = {"top_shell_thickness": str(round(r["dessus"] * h, 2)), "bottom_shell_thickness": str(round(r["dessous"] * h, 2))}
    if not q.get("peau_soignee"):
        return o
    vp = min(float(q.get("vitesse_peau_mm_s", v)), v * 0.8)
    o.update({"top_surface_pattern": "monotonicline", "bottom_surface_pattern": "monotonic",
              "internal_solid_infill_pattern": "monotonic", "top_surface_speed": str(round(vp)),
              "top_surface_acceleration": str(round(min(QUALITES[r["qualite"]].get("acc", 8000) * 0.5, 3000))),
              "infill_wall_overlap": "15%", "top_bottom_infill_wall_overlap": "25%"})
    if r["lissage"]:
        fin = bool(r.get("lissage_toutes"))
        o.update({"ironing_flow": "12%" if fin else "10%", "ironing_spacing": "0.08" if fin else "0.1",
                  "ironing_speed": "22" if fin else "30", "ironing_inset": "0.3"})
    if q.get("dessous_soigne"):
        o.update({"initial_layer_speed": "30", "initial_layer_infill_speed": "40", "initial_layer_line_width": "0.5"})
    if r["qualite"] == "vitrine":
        o.update({"outer_wall_speed": str(round(min(v * 0.5, 40))), "outer_wall_acceleration": "1500",
                  "wall_sequence": "outer wall/inner wall", "seam_gap": "10%", "wipe_on_loops": "1"})
    return o
