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

QUALITES = {
    "brouillon": {"nom": "Brouillon", "couche_mm": 0.28, "parois": 2, "dessus": 4, "dessous": 3, "remplissage_pct": 15,
                  "motif": "grille", "vitesse_mm_s": 350, "debit_mm3_s": 26.0, "acc": 12000,
                  "points_forts": ["Le plus rapide", "Prototype, essai d'emboitement", "Le moins cher"],
                  "limites": "couches visibles, petits details empâtés"},
    "standard": {"nom": "Standard", "couche_mm": 0.20, "parois": 2, "dessus": 5, "dessous": 3, "remplissage_pct": 15,
                 "motif": "grille", "vitesse_mm_s": 300, "debit_mm3_s": 20.0, "acc": 10000,
                 "points_forts": ["Bon compromis temps / rendu", "Pièces du quotidien", "Réglage officiel par défaut"],
                 "limites": "couches légèrement visibles de près"},
    "fine": {"nom": "Fine", "couche_mm": 0.12, "parois": 3, "dessus": 6, "dessous": 5, "remplissage_pct": 15,
             "motif": "gyroide", "vitesse_mm_s": 200, "debit_mm3_s": 12.0, "acc": 7000,
             "points_forts": ["Courbes et textes nets", "Petits détails lisibles", "Objets à offrir"],
             "limites": "environ 1,6 fois plus long que Standard"},
    "vitrine": {"nom": "Vitrine", "couche_mm": 0.08, "parois": 4, "dessus": 9, "dessous": 7, "remplissage_pct": 20,
                "motif": "gyroide", "vitesse_mm_s": 120, "debit_mm3_s": 6.5, "acc": 4000, "lissage": True,
                "points_forts": ["Rendu le plus lisse, couches quasi invisibles", "Dessus lissé (ironing)",
                                 "Pièce d'exposition, photo boutique"],
                 "limites": "le plus long ; inutile sur une pièce cachée"},
}
ORDRE = list(QUALITES)

# bornes SURES : rien ne sort d'ici, ni les regles ni le modele appris
BORNES = {"parois": (2, 6), "dessus": (3, 12), "dessous": (3, 10), "remplissage_pct": (5, 100),
          "vitesse_facteur": (0.4, 1.0), "bordure_mm": (0.0, 10.0), "supports": ("aucun", "arbre", "normal"),
          "motif": ("grille", "gyroide", "lignes", "nid_abeille", "concentrique")}


def borner(r: dict) -> dict:
    r = dict(r)
    for k, b in BORNES.items():
        if k not in r:
            continue
        if isinstance(b[0], str):
            if r[k] not in b:
                r[k] = b[0] if k == "supports" else "grille"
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
         "vitesse_facteur": 1.0, "premiere_couche_lente": False, "lissage": bool(q.get("lissage")),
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
        if "couche_mm" in ind and float(ind["couche_mm"]) < r["couche_mm"] and qualite != "brouillon":
            raisons.append(f"le générateur conseille {ind['couche_mm']} mm : couche gardée à {r['couche_mm']} pour "
                           "cette qualité (choisis Fine ou Vitrine pour la suivre)")
        raisons.append("indices du générateur appliqués" + (f" : {ind['remarques']}" if ind.get("remarques") else ""))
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
        t += traits.get("surface_cm2", 0) * 0.3 * 6
    c = couts or {}
    h = t / 3600
    cout = g / 1000 * prix_kg + h * float(c.get("puissance_w", 120)) / 1000 * float(c.get("electricite_kwh", 0.25)) \
        + h * (float(c.get("machine_prix", 289)) / float(c.get("machine_vie_h", 3000)) + float(c.get("buse_eur_h", 0.02)))
    return {"temps_s": int(t), "grammes": round(g, 1), "cout_eur": round(cout, 2), "couches": couches,
            "methode": "estimation"}


def quatre_qualites(traits, indices=None, fonction="deco", matiere="PLA", machine=None, prix_kg=20.0, couts=None,
                    modele=None) -> dict:
    """Les 4 qualites cote a cote. `modele` (modele_reglages.Modele actif) peut remplacer les regles."""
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
_MOTIF_CURA = {"grille": "grid", "gyroide": "gyroid", "lignes": "lines", "nid_abeille": "cubic", "concentrique": "concentric"}
_MOTIF_ORCA = {"grille": "grid", "gyroide": "gyroid", "lignes": "line", "nid_abeille": "honeycomb", "concentrique": "concentric"}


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
    return out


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
            "seam_position": {"aligne": "aligned", "cache": "back", "aleatoire": "random"}[r["joint"]]}
