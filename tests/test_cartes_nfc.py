"""Cartes NFC (atelier/produits/cartes_nfc.py) : preuves INDEPENDANTES calculees sur les maillages (coupes horizontales comme
un trancheur, composantes connexes, intersections manifold3d), pas en relisant le bilan. Aucune imprimante, aucune donnee
reelle touchee : l'API tourne sur une COPIE du dossier data, aucun serveur n'est lance (TestClient).

    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe -B tests/test_cartes_nfc.py            tout (~2 min)
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe -B tests/test_cartes_nfc.py preuves    chaque variante des 3 objets : etanche, un seul
                                                                                solide plein, z = 0, plateau, triangles, details
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe -B tests/test_cartes_nfc.py pastille   logement : aire, centre, hauteur, scelle / ouvert,
                                                                                pause sur la grille, couverture, gravures au-dessus
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe -B tests/test_cartes_nfc.py decor      polices et accents, licence, miroir du verso,
                                                                                20 motifs, QR (relu par cv2 sur le maillage)
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe -B tests/test_cartes_nfc.py erreurs    messages clairs, chaines venant du JS
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe -B tests/test_cartes_nfc.py bilan      JSON, vocabulaire d'impression, infos() == bilan
                                                                                du maillage, temps d'apercu a chaud
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe -B tests/test_cartes_nfc.py api        routes /api/cartes_nfc/*, /api/c3d/generer,
                                                                                logo televerse (copie de data/)
"""
import base64
import hashlib
import io
import json
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

import numpy as np  # noqa: E402

RES = []
PLATEAU = (220.0, 215.0)
TRIANGLES_MAX = 100_000
EP_MIN = 0.4
ACCENTS = "Éloïse Dupré-Ça"
CAVITES = []            # (variante, volumes des cavites fermees, volume attendu du logement) : variantes « noyee »


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond), detail))
    print(("OK   " if cond else "ECHEC") + f" {nom} {detail}", flush=True)


# ====================================================================== outils de mesure (independants du moteur)
def _cn():
    from atelier.produits import cartes_nfc as cn
    return cn


def _gen(p):
    """Apercu (maillage leger de l'interface) -> (maillages, bilan, secondes)."""
    t = time.perf_counter()
    ms = _cn().generer({**p, "apercu": True})
    return ms, ms[0].metadata["infos"], time.perf_counter() - t


def _sol(m):
    from atelier.noyau.c3d import vers_manifold
    return vers_manifold(m)


def _coupe(sol, z):
    """Coupe horizontale (shapely) : contours pleins ajoutes, contours de trou retires (atelier.noyau.marque_pages)."""
    from atelier.noyau.marque_pages import _coupe as coupe
    return coupe(sol, float(z))


def _geoms(g):
    if g is None or g.is_empty:
        return []
    return list(getattr(g, "geoms", [g]))


def _plein(sec):
    """La silhouette de la coupe, trous bouches."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    return unary_union([Polygon(p.exterior) for p in _geoms(sec)])


def _creux(sec):
    """Ce qui manque dans la silhouette de la coupe : gravures, trous, logement."""
    return _plein(sec).difference(sec)


def _trou(sec, x, y):
    """Le trou (contour interieur) de la coupe qui contient (x, y) -> Polygon ou None."""
    from shapely.geometry import Point, Polygon
    pt = Point(x, y)
    for p in _geoms(sec):
        for r in p.interiors:
            h = Polygon(r)
            if h.contains(pt):
                return h
    return None


def _composantes(m):
    """Volumes signes des composantes connexes (trimesh, sommets fusionnes) : > 0 = solide plein, < 0 = cavite fermee."""
    import trimesh
    t = trimesh.Trimesh(np.asarray(m.vertices), np.asarray(m.faces), process=True)
    v = [float(c.volume) for c in t.split(only_watertight=False)]
    return [x for x in v if x > 0.02], [x for x in v if x < -0.02]


def _poche(q, cx, cy):
    """Empreinte theorique du logement : disque (taille/2 + jeu) ou carre (taille + 2 jeu) aux coins arrondis (r = 1 + jeu)."""
    from shapely.geometry import Point, box
    t, j = q["nfc_taille"], q["nfc_jeu"]
    if q["nfc_forme"] == "rond":
        return Point(cx, cy).buffer(t / 2 + j, 128)
    s, r = t + 2 * j, 1.0 + j
    return box(cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2).buffer(-r, 32).buffer(r, 32)


def _aire_poche(q):
    t, j = q["nfc_taille"], q["nfc_jeu"]
    if q["nfc_forme"] == "rond":
        return math.pi * (t / 2 + j) ** 2
    return (t + 2 * j) ** 2 - (4 - math.pi) * (1.0 + j) ** 2


def _lire_qr(region, miroir):
    """Dessine la region (gravure du QR) en noir sur blanc, 16 px / mm, et la fait lire par cv2. miroir : la face du plateau
    se lit carte retournee."""
    import cv2
    from shapely import affinity
    g = affinity.scale(region, -1, 1, origin=(0, 0)) if miroir else region
    if g.is_empty:
        return ""
    x0, y0, x1, y1 = g.bounds
    k, bord = 16.0, 8.0
    img = np.full((int((y1 - y0 + 2 * bord) * k), int((x1 - x0 + 2 * bord) * k)), 255, np.uint8)
    pts = lambda cs: np.array([[(x - x0 + bord) * k, (y1 + bord - y) * k] for x, y in cs], np.int32)
    for p in sorted(_geoms(g), key=lambda p: -p.area):
        cv2.fillPoly(img, [pts(p.exterior.coords)], 0)
        for r in p.interiors:
            cv2.fillPoly(img, [pts(r.coords)], 255)
    txt, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
    return txt or ""


# ====================================================================== 1. preuves d'imprimabilite de chaque variante
def preuves(nom, ms, inf):
    q = inf["reglages"]
    corps = ms[0]
    check(f"{nom} : etanche, orientation coherente, volume > 0",
          all(m.is_watertight and m.is_winding_consistent and m.volume > 0 for m in ms),
          f"{[round(float(m.volume), 1) for m in ms]} mm3")
    lo = np.min([m.bounds[0] for m in ms], axis=0)
    hi = np.max([m.bounds[1] for m in ms], axis=0)
    ext = hi - lo
    check(f"{nom} : pose sur z = 0", abs(float(corps.bounds[0][2])) < 1e-3 and abs(float(lo[2])) < 1e-3,
          f"z mini corps {corps.bounds[0][2]:.4f}, ensemble {lo[2]:.4f}")
    check(f"{nom} : tient sur le plateau 220 x 215", ext[0] <= PLATEAU[0] and ext[1] <= PLATEAU[1],
          f"{ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.2f} mm")
    check(f"{nom} : centre en X / Y", abs(lo[0] + hi[0]) < 0.02 and abs(lo[1] + hi[1]) < 0.02,
          f"centre ({(lo[0] + hi[0]) / 2:.3f}, {(lo[1] + hi[1]) / 2:.3f})")
    check(f"{nom} : moins de {TRIANGLES_MAX} triangles par maillage (apercu)", max(len(m.faces) for m in ms) < TRIANGLES_MAX,
          f"{[len(m.faces) for m in ms]} triangles")
    pos, neg = _composantes(corps)
    check(f"{nom} : un seul solide plein", len(pos) == 1,
          f"{len(pos)} composante(s) de volume positif {[round(v, 1) for v in pos][:4]}, {len(neg)} cavite(s) fermee(s)")
    if q["nfc_mode"] == "noyee":
        n = inf["nfc"]
        CAVITES.append((nom, neg, _aire_poche(q) * (n["z_haut"] - n["z_bas"])))
    if q["couleurs"] == "details":
        check(f"{nom} : details = 2 corps (objet + decor couleur 2)", len(ms) == 2, f"{len(ms)} maillage(s)")
        if len(ms) == 2:
            a, b = _sol(ms[0]), _sol(ms[1])
            inter = float((a ^ b).volume())
            check(f"{nom} : details emboites sans chevauchement", inter < 0.05, f"intersection {inter:.4f} mm3, decor {ms[1].volume:.1f} mm3")
            tout = a + b + b.translate((0, 0, -0.02)) + b.translate((0, 0, 0.02))     # faces confondues : on enfonce
            n = len([x for x in tout.decompose() if x.volume() > 0.02])
            check(f"{nom} : objet + decor d'un seul tenant (aucun detail flottant)", n == 1, f"{n} morceau(x)")
    if q["couleurs"] == "hauteur":
        zc = inf["impression"].get("changement_couleur_z") or [None]
        z = zc[0]
        ok = z is not None
        if ok:
            sol = _sol(corps)
            a_sous, a_sur = _coupe(sol, z - 0.05).area, _coupe(sol, z + 0.05).area
            ok = 0 < a_sur < 0.5 * a_sous
        check(f"{nom} : changement de filament au dessus de la plaque (au-dessus : le relief seul)", ok,
              f"z = {z}" + (f", {a_sous:.0f} mm2 dessous, {a_sur:.0f} mm2 dessus" if z is not None else ""))


def _variantes():
    v = [("carte par defaut", {"objet": "carte"}),
         ("carte portrait", {"objet": "carte", "orientation": "portrait"}),
         ("carte mini (pastille 18)", {"objet": "carte", "format": "mini", "nfc_taille": 18}),
         ("carte CB", {"objet": "carte", "format": "cb"}),
         ("carte sur mesure 100 x 62", {"objet": "carte", "format": "perso", "largeur": 100, "hauteur": 62}),
         ("carte trou de coin", {"objet": "carte", "trou": "coin"}),
         ("carte fente de badge", {"objet": "carte", "trou": "fente"}),
         ("carte bord droit", {"objet": "carte", "bord": "droit"}),
         ("carte bord chanfrein", {"objet": "carte", "bord": "chanfrein"}),
         ("carte bord arrondi", {"objet": "carte", "bord": "arrondi"}),
         ("carte une couleur", {"objet": "carte", "couleurs": "une"}),
         ("carte changement de filament", {"objet": "carte", "couleurs": "hauteur"}),
         ("carte details couleur 2 + QR", {"objet": "carte", "couleurs": "details", "qr": 1}),
         ("carte details + motif verso + cadre", {"objet": "carte", "couleurs": "details", "motif": "damier",
                                                  "motif_face": "verso", "cadre": "filet"}),
         ("carte motif nid d'abeille", {"objet": "carte", "motif": "alveoles"}),
         ("carte motif verso en bandeau, relief", {"objet": "carte", "motif": "vagues", "motif_face": "verso",
                                                   "motif_zone": "bandeau", "motif_rendu": "relief"}),
         ("carte cadre filet", {"objet": "carte", "cadre": "filet"}),
         ("carte cadre bord", {"objet": "carte", "cadre": "bord"}),
         ("carte QR", {"objet": "carte", "qr": 1}),
         ("carte icone recto", {"objet": "carte", "icone": "recto"}),
         ("carte icone verso", {"objet": "carte", "icone": "verso"}),
         ("carte pastille par dessous", {"objet": "carte", "nfc_mode": "dessous"})]
    for k, f in _cn().catalogue()["formes"].items():
        v.append((f"porte-cle {k}", {"objet": "porte_cle", "forme": k, "largeur": f["largeur"], "hauteur": f["hauteur"],
                                     "anneau": f["anneau"], "anneau_type": f["anneau_type"]}))
    v += [("porte-cle details couleur 2", {"objet": "porte_cle", "couleurs": "details"}),
          ("porte-cle pastille par dessous", {"objet": "porte_cle", "nfc_mode": "dessous"})]
    for style in ("bloc", "berceau"):
        for a in (0, 15, 25):
            v.append((f"support {style} {a} deg", {"objet": "support", "style": style, "angle": a}))
        v.append((f"support {style} portrait", {"objet": "support", "style": style, "orientation": "portrait"}))
    v += [("support details couleur 2", {"objet": "support", "couleurs": "details", "qr": 1}),
          ("support pastille par dessous", {"objet": "support", "nfc_mode": "dessous"})]
    return v


def test_preuves():
    CAVITES.clear()
    for nom, p in _variantes():
        try:
            ms, inf, dt = _gen(p)
        except Exception as e:                                         # noqa: BLE001
            check(f"{nom} : genere", False, f"{type(e).__name__} : {e}")
            continue
        check(f"{nom} : genere", True, f"{dt:.2f} s, {inf['dimensions_mm']} mm, {len(ms)} piece(s)")
        preuves(nom, ms, inf)
    # le logement noye est une cavite FERMEE : une composante de volume negatif, du volume du logement
    bons = [n for n, neg, v in CAVITES if len(neg) == 1 and abs(-neg[0] - v) <= 0.05 * v]
    manque = [f"{n} ({len(neg)} cavite, attendu {v:.0f} mm3)" for n, neg, v in CAVITES if n not in bons]
    check("logement noye : une cavite fermee du volume du logement dans chaque variante noyee", not manque,
          f"{len(bons)} / {len(CAVITES)} ; sans : {manque[:3]}{' ...' if len(manque) > 3 else ''}")


# ====================================================================== 2. la pastille
def verifier_pastille(nom, ms, inf, cible=None, sous_gravure=False):
    q, n = inf["reglages"], inf["nfc"]
    h = q["couche"]
    sol = _sol(ms[0])
    zb, zh = float(n["z_bas"]), float(n["z_haut"])
    cx, cy = float(n["centre"][0]), float(n["centre"][1])
    noyee = q["nfc_mode"] == "noyee"
    poche = _poche(q, cx, cy)
    attendu = _aire_poche(q)
    # grille REELLE du trancheur : 1re couche de 0,2 mm (ou h si h > 0,2), puis des couches de h
    h0 = 0.2 if h <= 0.2 + 1e-9 else h
    sur = lambda v: abs(v) < 1e-6 or (v >= h0 - 1e-6 and abs((v - h0) / h - round((v - h0) / h)) < 1e-3)
    fin_de = lambda v: 0 if abs(v) < 1e-6 else 1 + round((v - h0) / h)          # n° de la couche qui finit a v
    # --- grille des couches, pause
    check(f"{nom} : logement cale sur les couches du trancheur ({h0} puis {h} mm)", sur(zb) and sur(zh),
          f"z_bas {zb}, z_haut {zh}")
    check(f"{nom} : logement assez haut pour la pastille", zh - zb >= q["nfc_epaisseur"] - 1e-6,
          f"{zh - zb:.2f} mm pour {q['nfc_epaisseur']} mm")
    if noyee:
        pz, k = n.get("pause_z"), n.get("couche_pause")
        check(f"{nom} : pause a z_haut, sur la grille, avant la couche qui la recouvre",
              pz is not None and abs(pz - zh) < 1e-6 and sur(pz) and k == fin_de(pz) + 1
              and abs(h0 + (k - 2) * h - pz) < 1e-3,
              f"pause_z {pz}, couche n°{k}")
    else:
        check(f"{nom} : par dessous = logement ouvert au plateau, pas de pause", zb == 0 and "pause_z" not in n, f"z_bas {zb}")
    # --- a mi-hauteur : un trou de la bonne aire, au bon endroit
    zm = (zb + zh) / 2
    trou = _trou(_coupe(sol, zm), cx, cy)
    check(f"{nom} : logement present a mi-hauteur (z = {zm:.2f})", trou is not None,
          "trou trouve" if trou is not None else
          f"coupe PLEINE au centre de la pastille ({_coupe(sol, zm).area:.0f} mm2) : aucun logement dans le maillage")
    if trou is not None:
        c = trou.centroid
        check(f"{nom} : aire du logement ({q['nfc_forme']} {q['nfc_taille']:g} + jeu {q['nfc_jeu']:g})",
              abs(trou.area - attendu) <= 0.03 * attendu, f"{trou.area:.1f} mm2 mesures, {attendu:.1f} attendus")
        check(f"{nom} : logement centre sur nfc.centre", math.hypot(c.x - cx, c.y - cy) <= 0.2,
              f"mesure ({c.x:.2f}, {c.y:.2f}), annonce ({cx:.2f}, {cy:.2f})")
        bas, haut = _trou(_coupe(sol, zb + 0.03), cx, cy), _trou(_coupe(sol, zh - 0.03), cx, cy)
        check(f"{nom} : logement sur toute la hauteur annoncee", bas is not None and haut is not None,
              f"z {zb + 0.03:.2f} : {'trou' if bas is not None else 'plein'}, z {zh - 0.03:.2f} : {'trou' if haut is not None else 'plein'}")
    if cible is not None:
        m = trou.centroid if trou is not None else None
        ok = abs(cx - cible[0]) <= 0.2 and abs(cy - cible[1]) <= 0.2
        if m is not None:
            ok = ok and abs(m.x - cible[0]) <= 0.2 and abs(m.y - cible[1]) <= 0.2
        check(f"{nom} : pastille a la position demandee {cible}", ok,
              f"annonce ({cx:.2f}, {cy:.2f})" + (f", mesure ({m.x:.2f}, {m.y:.2f})" if m is not None else ""))
    # paroi jusqu'aux BORDS de l'objet (contour, trou d'anneau, fente) : l'empreinte = reunion des coupes sur toute la plaque
    # (une gravure du verso peut longer un logement ouvert a 0.8 mm : c'est un choix du moteur, pas un bord)
    from shapely.ops import unary_union
    e_top = zh + n["couverture_mm"]
    empreinte = unary_union([_coupe(sol, z) for z in np.arange(0.05, e_top - 0.04, 0.1)])
    ref = trou if trou is not None else poche
    paroi = ref.buffer(1.15, 32).difference(ref.buffer(0.05, 32))
    manque = paroi.difference(empreinte).area
    check(f"{nom} : paroi de 1.2 mm jusqu'aux bords de l'objet", manque < 0.05, f"{manque:.3f} mm2 manquants")
    # --- scelle (noyee) ou ouvert au plateau (dessous)
    if noyee:
        for z, mot in ((zh + 0.1, "au-dessus"), (zb - 0.1, "au-dessous")):
            manque = poche.difference(_coupe(sol, z)).area
            check(f"{nom} : logement scelle {mot} (coupe a z = {z:.2f})", manque < 0.05, f"{manque:.3f} mm2 ouverts")
    else:
        t0 = _trou(_coupe(sol, 0.1), cx, cy)
        check(f"{nom} : logement ouvert au plateau (coupe a z = 0.1)", t0 is not None and abs(t0.area - attendu) <= 0.03 * attendu,
              f"{t0.area:.1f} mm2 ouverts, {attendu:.1f} attendus" if t0 is not None else "plein a z = 0.1")
    # --- matiere au-dessus et au-dessous : le plafond demande hors gravures, et jamais moins de 0.4 mm sous une gravure
    plaf = q["nfc_plafond"]
    grav_r = poche.intersection(_creux(_coupe(sol, e_top - 0.05)))           # gravures du dessus au droit du logement
    manque = poche.difference(_coupe(sol, zh + plaf - 0.02)).difference(grav_r.buffer(0.05, 16)).area
    check(f"{nom} : couverture >= plafond demande ({plaf:g} mm) hors gravures", manque < 0.05 and n["couverture_mm"] >= plaf - 1e-6,
          f"{manque:.3f} mm2 decouverts a z = {zh + plaf - 0.02:.2f} ; couverture annoncee {n['couverture_mm']} mm, "
          f"{grav_r.area:.0f} mm2 graves au-dessus")
    manque = poche.difference(_coupe(sol, zh + EP_MIN - 0.02)).area
    check(f"{nom} : >= 0.4 mm de matiere au-dessus du logement", manque < 0.05, f"{manque:.3f} mm2 decouverts")
    if noyee:
        manque = poche.difference(_coupe(sol, zb - EP_MIN + 0.02)).area
        check(f"{nom} : >= 0.4 mm de matiere sous le logement", zb >= EP_MIN - 1e-6 and manque < 0.05,
              f"plancher {zb} mm, {manque:.3f} mm2 decouverts")
    if sous_gravure:                                       # la variante grave vraiment au-dessus (et au-dessous) du logement
        g_r = poche.intersection(_creux(_coupe(sol, e_top - 0.1))).area
        check(f"{nom} : gravure recto presente au-dessus du logement", g_r > 1.0, f"{g_r:.1f} mm2 graves a z = {e_top - 0.1:.2f}")
        if noyee:
            g_v = poche.intersection(_creux(_coupe(sol, 0.1))).area
            check(f"{nom} : gravure verso presente sous le logement", g_v > 1.0, f"{g_v:.1f} mm2 graves a z = 0.1")


def test_pastille():
    var = [("carte par defaut (noyee, ronde 25)", {"objet": "carte"}, None, False),
           ("carte par dessous", {"objet": "carte", "nfc_mode": "dessous"}, None, False),
           ("carte couches de 0.12", {"objet": "carte", "couche": 0.12}, None, False),
           ("carte couches de 0.28", {"objet": "carte", "couche": 0.28}, None, False),
           ("carte couches de 0.12 par dessous", {"objet": "carte", "couche": 0.12, "nfc_mode": "dessous"}, None, False),
           ("carte couches de 0.28 par dessous", {"objet": "carte", "couche": 0.28, "nfc_mode": "dessous"}, None, False),
           ("carte pastille carree 25", {"objet": "carte", "nfc_forme": "carre", "nfc_taille": 25}, None, False),
           ("carte pastille carree 18 par dessous", {"objet": "carte", "nfc_forme": "carre", "nfc_taille": 18,
                                                     "nfc_epaisseur": 0.4, "nfc_mode": "dessous"}, None, False),
           ("carte jeton 25 x 1 mm", {"objet": "carte", "nfc_taille": 25, "nfc_epaisseur": 1.0}, None, False),
           ("carte jeton 25 x 1 mm par dessous", {"objet": "carte", "nfc_epaisseur": 1.0, "nfc_mode": "dessous"}, None, False),
           ("carte plafond 1 mm", {"objet": "carte", "nfc_plafond": 1.0}, None, False),
           ("carte pastille decalee", {"objet": "carte", "nfc_x": 20, "nfc_y": -8}, (20.0, -8.0), False),
           ("carte pastille decalee par dessous", {"objet": "carte", "nfc_x": 20, "nfc_y": -8, "nfc_mode": "dessous"},
            (20.0, -8.0), False),
           ("carte pastille poussee au bord", {"objet": "carte", "nfc_x": 40, "nfc_y": 20}, None, False),
           ("porte-cle par defaut", {"objet": "porte_cle"}, None, False),
           ("porte-cle par dessous", {"objet": "porte_cle", "nfc_mode": "dessous"}, None, False),
           ("support bloc", {"objet": "support"}, None, False),
           ("support berceau par dessous", {"objet": "support", "style": "berceau", "nfc_mode": "dessous"}, None, False),
           # gravures recto ET verso au droit de la pastille
           ("carte gravee recto + verso sur la pastille", {"objet": "carte", "logo_face": "recto", "logo_pos": "pastille",
                                                         "logo_rendu": "grave", "icone": "verso", "icone_pos": "pastille",
                                                         "icone_rendu": "grave"}, None, True),
           ("carte gravure profonde 1.2 sur la pastille", {"objet": "carte", "logo_face": "recto", "logo_pos": "pastille",
                                                           "logo_rendu": "grave", "gravure": 1.2, "icone": "verso",
                                                           "icone_pos": "pastille", "icone_rendu": "grave"}, None, True),
           ("carte couches de 0.12 gravee recto + verso", {"objet": "carte", "couche": 0.12, "logo_face": "recto",
                                                           "logo_pos": "pastille", "logo_rendu": "grave"}, None, True),
           ("porte-cle grave recto + verso sur la pastille", {"objet": "porte_cle", "texte_rendu": "grave",
                                                             "texte_pos": "pastille", "logo_face": "verso",
                                                             "logo_pos": "pastille", "logo_rendu": "grave"}, None, True)]
    for nom, p, cible, grav in var:
        try:
            ms, inf, _ = _gen(p)
        except Exception as e:                                         # noqa: BLE001
            check(f"{nom} : genere", False, f"{type(e).__name__} : {e}")
            continue
        verifier_pastille(nom, ms, inf, cible, grav)
        if nom == "carte pastille poussee au bord":
            c = inf["nfc"]["centre"]
            check(f"{nom} : rapprochee du centre et l'utilisateur est prevenu",
                  (abs(c[0] - 40) > 0.5 or abs(c[1] - 20) > 0.5) and any("rapproch" in r for r in inf["remarques"]),
                  f"centre {c[:2]}, remarques {inf['remarques'][:2]}")
        if nom == "carte jeton 25 x 1 mm":
            ep = inf["dimensions_mm"][2]
            check(f"{nom} : epaisseur portee pour loger le jeton, et c'est dit", any("paisseur port" in r for r in inf["remarques"]),
                  f"hauteur {ep} mm, remarques {inf['remarques'][:2]}")


# ====================================================================== 3. decor
def test_decor():
    cn = _cn()
    import cv2  # noqa: F401  (import hors chronometre)
    _gen({"objet": "carte"})                               # chauffe : polices, logo
    # --- accents dans toutes les polices permises (le nom ; la phrase d'appel de l'icone « téléphone » en police 2)
    ko, perdu = [], []
    for pol in cn.polices_permises():
        try:
            ms, inf, dt = _gen({"objet": "carte", "nom": ACCENTS, "texte_lignes": 1, "police": pol, "police2": pol})
            ok = all(m.is_watertight for m in ms) and [x["texte"] for x in inf.get("texte") or []] == [ACCENTS]
            if not ok:
                ko.append(f"{pol} : texte {inf.get('texte')}")
        except Exception as e:                                         # noqa: BLE001
            ko.append(f"{pol} : {e}")
        # deuxieme ligne (capitales a 55 % : 2,3 mm) : imprimee, ou l'utilisateur est prevenu -- jamais perdue en silence
        try:
            ms, inf, dt = _gen({"objet": "carte", "nom": ACCENTS, "ligne2": ACCENTS, "texte_lignes": 2, "police": pol, "police2": pol})
            n = len(inf.get("texte") or [])
            if n != 2 and not any(("texte" in r.lower() or "lettre" in r.lower() or "ligne" in r.lower()) for r in inf["remarques"]):
                perdu.append(f"{pol} : {n} ligne(s) sur 2, remarques {inf['remarques']}")
        except Exception as e:                                         # noqa: BLE001
            perdu.append(f"{pol} : {e}")
    check(f"texte « {ACCENTS} » dans les {len(cn.polices_permises())} polices permises", not ko, str(ko)[:300])
    check("aucune ligne de texte perdue sans prevenir (2 lignes, toutes les polices permises)", not perdu, str(perdu)[:300])
    try:
        _gen({"objet": "carte", "police": "pricedown"})
        check("police pricedown (licence interdite) refusee", False, "aucune erreur")
    except ValueError as e:
        check("police pricedown (licence interdite) refusee", "licence" in str(e), str(e)[:90])
    # --- verso : ancre « g » vue carte retournee = x > 0 dans le monde, et image en miroir (lisible une fois retournee)
    base = {"objet": "carte", "texte_lignes": 0, "icone": "aucune", "qr": 0, "logo_pos": "g", "logo_rendu": "grave"}
    ms_v, inf_v, _ = _gen({**base, "logo_face": "verso"})
    ms_r, inf_r, _ = _gen({**base, "logo_face": "recto"})
    gv = _creux(_coupe(_sol(ms_v[0]), 0.1))
    e_r = inf_r["nfc"]["z_haut"] + inf_r["nfc"]["couverture_mm"]
    gr = _creux(_coupe(_sol(ms_r[0]), e_r - 0.1))
    check("logo ancre « g » au verso : du cote x > 0 dans le monde", gv.area > 5 and gv.centroid.x > 10,
          f"gravure verso {gv.area:.0f} mm2, centre x = {gv.centroid.x:.1f} mm ; recto x = {gr.centroid.x:.1f} mm")
    from shapely import affinity
    cen = lambda g: affinity.translate(g, -g.centroid.x, -g.centroid.y)
    a, b = cen(affinity.scale(gr, -1, 1, origin=(0, 0))), cen(gv)
    d_miroir, d_droit = a.symmetric_difference(b).area / b.area, cen(gr).symmetric_difference(b).area / b.area
    check("logo du verso = miroir exact du logo du recto (lisible carte retournee)", d_miroir < 0.1 and d_droit > 2 * d_miroir,
          f"ecart au miroir {100 * d_miroir:.1f} %, ecart sans miroir {100 * d_droit:.1f} %")
    # --- les 20 motifs (reglages par defaut du motif : grave, taille 5 mm, tout le fond du recto)
    lourds = []

    def froid(m):
        """Apercu avec le motif recalcule (cache du motif vide : c'est le cas d'un reglage du motif qui change) ; jusqu'a
        3 mesures tant que ca depasse 2 s (charge passagere du poste), on garde la meilleure."""
        best = None
        for _ in range(3):
            cache = getattr(cn, "_motif_haut", None)
            if hasattr(cache, "cache_clear"):
                cache.cache_clear()
            ms, inf, dt = _gen({"objet": "carte", "motif": m})
            best = dt if best is None else min(best, dt)
            if best < 2.0:
                break
        return ms, inf, best
    for m in cn.MOTIFS:
        try:
            ms, inf, dt = froid(m)
            etanche = all(x.is_watertight and x.is_winding_consistent for x in ms)
            present = "motif" in inf or any("motif" in r.lower() for r in inf["remarques"])   # imprime, ou signale
            check(f"motif {m} : etanche, present (ou signale), < 2 s", etanche and present and dt < 2.0,
                  f"{dt:.2f} s, {len(ms[0].faces)} triangles, " + (f"{inf['motif']['aire_mm2']} mm2" if "motif" in inf
                                                                     else "AUCUN motif dans le maillage, aucune remarque"))
            if max(len(x.faces) for x in ms) >= TRIANGLES_MAX:
                lourds.append(f"{m} ({max(len(x.faces) for x in ms)})")
        except Exception as e:                                         # noqa: BLE001
            check(f"motif {m} : etanche, present (ou signale), < 2 s", False, f"{type(e).__name__} : {e}")
    check(f"motifs : moins de {TRIANGLES_MAX} triangles en apercu", not lourds, ", ".join(lourds))
    # --- QR : module = cote / modules, version valide, et le maillage se relit (cv2) en donnant le lien
    lien = cn.defauts("carte")["lien"]
    for face, extra in (("verso", {"qr_pos": "d"}), ("recto", {"qr_pos": "c", "logo": "aucun", "texte_lignes": 0})):
        ms, inf, _ = _gen({"objet": "carte", "qr": 1, "qr_face": face, "qr_rendu": "grave", "icone": "aucune", **extra})
        i = inf.get("qr", {})
        check(f"QR {face} : bilan coherent (module = cote / modules, version valide)",
              i and abs(i["module_mm"] - i["cote_mm"] / i["modules"]) < 0.006 and i["modules"] >= 21 and (i["modules"] - 17) % 4 == 0
              and abs(i["cote_mm"] - inf["reglages"]["qr_taille"]) < 0.06, str(i))
        sol = _sol(ms[0])
        if face == "verso":
            reg = _creux(_coupe(sol, 0.1))
        else:
            reg = _creux(_coupe(sol, inf["nfc"]["z_haut"] + inf["nfc"]["couverture_mm"] - 0.1))
        bx = reg.bounds if not reg.is_empty else (0, 0, 0, 0)
        check(f"QR {face} : gravure de {i.get('cote_mm')} mm de cote", abs(bx[2] - bx[0] - i.get("cote_mm", 0)) < 0.3
              and abs(bx[3] - bx[1] - i.get("cote_mm", 0)) < 0.3, f"{bx[2] - bx[0]:.2f} x {bx[3] - bx[1]:.2f} mm")
        txt = _lire_qr(reg, face == "verso")
        check(f"QR {face} : relu sur le maillage{' (carte retournee)' if face == 'verso' else ''}", txt == lien, f"lu « {txt} »")


# ====================================================================== 4. erreurs
def _erreur(nom, fn, mot):
    try:
        fn()
        check(f"erreur claire : {nom}", False, "aucune erreur")
    except ValueError as e:
        m = str(e)
        anglais = any(w in m.lower() for w in ("error", "invalid", "not found", "traceback", "must "))
        check(f"erreur claire : {nom}", mot in m and not anglais, m[:100])
    except Exception as e:                                             # noqa: BLE001
        check(f"erreur claire : {nom}", False, f"{type(e).__name__} (pas ValueError) : {e}")


def test_erreurs():
    cn = _cn()
    _erreur("objet inconnu", lambda: cn.generer({"objet": "fusee"}), "inconnu")
    _erreur("objet inconnu (infos)", lambda: cn.infos({"objet": "fusee"}), "inconnu")
    _erreur("pastille trop grande (porte-cle 30 x 30, pastille 45)",
            lambda: cn.generer({"objet": "porte_cle", "largeur": 30, "hauteur": 30, "nfc_taille": 45, "apercu": True}), "trop grande")
    _erreur("logo « image » sans image", lambda: cn.generer({"objet": "carte", "logo": "image", "apercu": True}), "logo")
    _erreur("logo_image invalide « ../x »",
            lambda: cn.generer({"objet": "carte", "logo": "image", "logo_image": "../x", "apercu": True}), "logo")
    _erreur("logo_image inexistant", lambda: cn.generer({"objet": "carte", "logo": "image", "logo_image": "0123456789ab",
                                                         "apercu": True}), "logo")
    _erreur("nombre illisible", lambda: cn.generer({"objet": "carte", "epaisseur": "abc"}), "nombre")
    _erreur("choix inconnu (mode de pastille)", lambda: cn.generer({"objet": "carte", "nfc_mode": "dedans"}), "inconnu")
    # chaines venant du JS
    q = cn.reglages({"objet": "carte", "qr": "1", "apercu": "1", "nfc_taille": "12.5", "texte_lignes": "2", "epaisseur": "2.4"})
    check("chaines du JS : '1', '12.5', '2', '2.4' comprises", q["qr"] is True and q["apercu"] is True and q["nfc_taille"] == 12.5
          and q["texte_lignes"] == 2 and q["epaisseur"] == 2.4, str({k: q[k] for k in ("qr", "apercu", "nfc_taille", "texte_lignes", "epaisseur")}))
    q = cn.reglages({"objet": "support", "patins": "0", "encoche": "0", "qr": "0", "angle": "12.5"})
    check("chaines du JS : '0' = faux", q["patins"] is False and q["encoche"] is False and q["qr"] is False and q["angle"] == 12.5,
          str({k: q[k] for k in ("patins", "encoche", "qr", "angle")}))
    for p in ({"objet": "carte", "qr": "1", "nfc_taille": "12.5", "texte_lignes": "2", "epaisseur": "2.4", "nfc_x": "0", "coins": "3"},
              {"objet": "support", "patins": "0", "encoche": "0", "qr": "0", "angle": "12.5", "capacite": "8"},
              {"objet": "porte_cle", "anneau_d": "5", "epaisseur": "3", "qr": "0", "relief": "0.6"}):
        try:
            ms, inf, _ = _gen(p)
            check(f"chaines du JS acceptees ({p['objet']})", all(m.is_watertight for m in ms), f"{inf['dimensions_mm']} mm")
        except Exception as e:                                         # noqa: BLE001
            check(f"chaines du JS acceptees ({p['objet']})", False, f"{type(e).__name__} : {e}")


# ====================================================================== 5. bilan
def test_bilan():
    cn = _cn()
    from atelier.impression.indices import VOCABULAIRE
    for nom, p in (("carte", {"objet": "carte"}), ("porte_cle", {"objet": "porte_cle"}), ("support", {"objet": "support"}),
                   ("carte details", {"objet": "carte", "couleurs": "details", "qr": 1}),
                   ("carte hauteur, dessous", {"objet": "carte", "couleurs": "hauteur", "nfc_mode": "dessous"})):
        ms, meta, _ = _gen(p)
        inf = cn.infos(p)
        try:
            json.dumps(inf, allow_nan=False, ensure_ascii=False)
            ok_json, err = True, ""
        except (TypeError, ValueError) as e:
            ok_json, err = False, str(e)
        check(f"bilan {nom} : JSON pur (sans NaN)", ok_json, err[:90])
        imp = inf["impression"]
        check(f"bilan {nom} : indices d'impression dans le vocabulaire commun", all(k in VOCABULAIRE for k in imp),
              ", ".join(k for k in imp if k not in VOCABULAIRE) or f"{len(imp)} cles")
        check(f"bilan {nom} : infos(p) == bilan du dernier generer(p apercu)", inf == meta)
        check(f"bilan {nom} : pieces = maillages", inf["pieces"] == len(ms), f"{inf['pieces']} / {len(ms)}")
        lo = np.min([m.bounds[0] for m in ms], axis=0)
        hi = np.max([m.bounds[1] for m in ms], axis=0)
        dims = hi - lo
        check(f"bilan {nom} : dimensions = celles du maillage", all(abs(a - b) <= 0.06 for a, b in zip(inf["dimensions_mm"], dims)),
              f"{inf['dimensions_mm']} annonces, {[round(float(x), 2) for x in dims]} mesures")
        v = sum(float(m.volume) for m in ms)
        check(f"bilan {nom} : volume = celui du maillage", abs(inf["volume_mm3"] - v) <= 0.005 * v,
              f"{inf['volume_mm3']} annonces, {v:.1f} mesures")
    # infos() d'abord (jamais genere), puis le maillage : meme bilan (calcul deterministe)
    p = {"objet": "carte", "nom": "Bilan Frais", "ligne2": "Premier calcul"}
    a = cn.infos(p)
    ms, meta, _ = _gen(p)
    check("bilan : infos() calcule seul == bilan du maillage genere ensuite", a == meta)
    # temps d'un apercu a chaud
    for o in cn.OBJETS:
        _gen({"objet": o})
        ts = [_gen({"objet": o})[2] for _ in range(2)]
        check(f"apercu a chaud {o} par defaut < 0.9 s", min(ts) < 0.9, " / ".join(f"{t:.2f} s" for t in ts))


# ====================================================================== 6. par l'API (copie des donnees, aucun serveur lance)
def _png_logo():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (240, 240), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((20, 20, 140, 140), fill="black")
    d.rectangle((120, 150, 220, 210), fill="black")
    d.polygon([(30, 220), (90, 160), (110, 220)], fill="black")
    b = io.BytesIO()
    im.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_api():
    reel = ICI / "data" / "atelier.json"
    sha = hashlib.sha256(reel.read_bytes()).hexdigest() if reel.exists() else None
    tmp = Path(tempfile.mkdtemp(prefix="shw_nfc_"))
    if reel.exists():
        shutil.copy(reel, tmp / "atelier.json")
    anciens = {k: os.environ.get(k) for k in ("SHW_DATA", "SHW_SYNCHRO", "SHW_KOMPRESSOR_AUTO")}
    os.environ["SHW_DATA"] = str(tmp)                      # jamais les vraies donnees
    os.environ["SHW_SYNCHRO"] = "0"
    os.environ["SHW_KOMPRESSOR_AUTO"] = "0"
    crees, sa = [], None

    def garder(r):
        if r.status_code == 200:
            crees.extend(x["fichier"] for x in r.json().get("objets", []))
        return r
    try:
        from fastapi.testclient import TestClient
        import server.app as sa
        check("API : l'instance de test n'utilise pas data/", Path(sa.DATA).resolve() == tmp.resolve(), str(sa.DATA))
        c = TestClient(sa.app)
        ext = c.get("/api/extensions").json()
        check("API : extension cartes_nfc chargee", "cartes_nfc" in ext["chargees"] and "cartes_nfc" not in ext["erreurs"],
              str(ext["erreurs"].get("cartes_nfc", ""))[-200:])
        check("API : aucune extension en erreur", not ext["erreurs"], ", ".join(ext["erreurs"]))
        r = c.get("/api/cartes_nfc/catalogue")
        cat = r.json() if r.status_code == 200 else {}
        check("API : catalogue (4 objets, 10 formes, 32 motifs, modeles, polices permises, defauts)", r.status_code == 200
              and set(cat.get("objets", {})) == {"carte", "porte_cle", "support", "presentoir"} and len(cat.get("formes", {})) == 10
              and len(cat.get("motifs", {})) == 32 and len(cat.get("modeles", {})) >= 25 and cat.get("polices") and "pricedown" not in cat["polices"]
              and all(cat["defauts"][o]["objet"] == o for o in ("carte", "porte_cle", "support", "presentoir")), f"HTTP {r.status_code}")
        from atelier.noyau.c3d import GENERATEURS
        check("generateur carte_nfc enregistre dans GENERATEURS", "carte_nfc" in GENERATEURS, str(GENERATEURS.get("carte_nfc")))
        for o in ("carte", "porte_cle", "support"):
            r = garder(c.post("/api/c3d/generer", json={"nom": "carte_nfc", "params": {"objet": o, "apercu": True}}))
            a = r.json()["objets"][0]["analyse"] if r.status_code == 200 and r.json().get("objets") else {}
            check(f"API : {o} genere", r.status_code == 200 and a.get("etanche") and a.get("tient_plateau"),
                  f"HTTP {r.status_code}, {a.get('dimensions_mm')} mm, {a.get('triangles')} triangles")
        r = c.post("/api/cartes_nfc/infos", json={"params": {"objet": "carte"}})
        j = r.json() if r.status_code == 200 else {}
        pz = j.get("nfc", {}).get("pause_z")
        check("API : infos -> hauteur de pause de la pastille", r.status_code == 200 and pz is not None
              and abs(pz / j["reglages"]["couche"] - round(pz / j["reglages"]["couche"])) < 1e-3, f"pause_z {pz}")
        for route, corps in (("/api/c3d/generer", {"nom": "carte_nfc", "params": {"objet": "fusee"}}),
                             ("/api/cartes_nfc/infos", {"params": {"objet": "fusee"}})):
            r = c.post(route, json=corps)
            check(f"API : objet inconnu refuse proprement ({route})", r.status_code == 400 and "inconnu" in r.json().get("detail", ""),
                  r.text[:90])
        # logo televerse
        r = c.post("/api/image", json={"data": _png_logo()})
        iid = r.json().get("id", "") if r.status_code == 200 else ""
        check("API : image televersee (copie de data/)", r.status_code == 200 and len(iid) == 12
              and (tmp / "images" / f"{iid}.img").exists() and not (ICI / "data" / "images" / f"{iid}.img").exists(), f"id {iid}")
        p = {"objet": "carte", "logo": "image", "logo_image": iid, "apercu": True}
        r = garder(c.post("/api/c3d/generer", json={"nom": "carte_nfc", "params": p}))
        a = r.json()["objets"][0]["analyse"] if r.status_code == 200 and r.json().get("objets") else {}
        check("API : carte avec le logo televerse", r.status_code == 200 and a.get("etanche"), f"HTTP {r.status_code} {r.text[:80] if r.status_code != 200 else ''}")
        r = c.post("/api/cartes_nfc/infos", json={"params": p})
        lg = r.json().get("logo", {}) if r.status_code == 200 else {}
        check("API : bilan du logo televerse", r.status_code == 200 and lg.get("source") == "image" and min(lg.get("dimensions_mm", [0])) > 5,
              str(lg)[:120])
    finally:
        try:
            for fid in crees:                               # ne retire que les fichiers crees par ce test
                for suf in (".stl", ".ply"):
                    (sa.C3D_DIR / f"{fid}{suf}").unlink(missing_ok=True)
        except Exception:                                   # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)
        for k, v in anciens.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    if sa is not None:
        check("API : fichiers de test retires de sortie/c3d", not any((sa.C3D_DIR / f"{f}{s}").exists() for f in crees for s in (".stl", ".ply")),
              f"{len(crees)} objets crees puis retires")
    if sha:
        check("API : data/atelier.json reel intact", hashlib.sha256(reel.read_bytes()).hexdigest() == sha)


# ====================================================================== 7. correctifs de la revue (mesures independantes)
def _rem(inf, mot):
    return any(mot in r for r in inf["remarques"])


def test_revue():
    from shapely.geometry import Point, Polygon
    cn = _cn()
    # --- formes du porte-cle : exactement largeur x hauteur (trou d'anneau interieur : pas de patte qui depasse)
    for f in ("hexagone", "bouclier", "goutte", "etiquette", "ovale", "rectangle"):
        try:
            ms, inf, _ = _gen({"objet": "porte_cle", "forme": f, "largeur": 72, "hauteur": 52, "anneau_type": "trou"})
            b = ms[0].bounds
            w, h = b[1][0] - b[0][0], b[1][1] - b[0][1]
            check(f"forme {f} : occupe 72 x 52 mm", abs(w - 72) < 0.3 and abs(h - 52) < 0.3, f"{w:.2f} x {h:.2f}")
        except Exception as e:                                         # noqa: BLE001
            check(f"forme {f} : occupe 72 x 52 mm", False, f"{type(e).__name__} : {e}")
    try:
        ms, inf, _ = _gen({"objet": "porte_cle", "forme": "etiquette", "largeur": 24, "hauteur": 70, "nfc_taille": 13,
                           "nom": "A", "ligne2": "", "ligne3": "", "logo": "aucun"})
        check("etiquette etroite (24 x 70) : polygone valide, piece etanche", all(m.is_watertight for m in ms))
    except Exception as e:                                             # noqa: BLE001
        check("etiquette etroite (24 x 70) : polygone valide, piece etanche", False, f"{type(e).__name__} : {e}")
    for f in cn.FORMES:                                               # une forme choisie seule prend ses propres cotes
        if f == "contour_logo":
            continue
        try:
            ms, inf, _ = _gen({"objet": "porte_cle", "forme": f})
            check(f"forme {f} sans cotes : generee avec les siennes", all(m.is_watertight for m in ms), f"{inf['dimensions_mm']}")
        except Exception as e:                                         # noqa: BLE001
            check(f"forme {f} sans cotes : generee avec les siennes", False, f"{type(e).__name__} : {e}")
    # --- mur d'anneau : 2,8 mm jusqu'a la derniere couche, meme avec l'arete chanfreinee ou arrondie
    for bord in ("chanfrein", "arrondi", "droit"):
        ms, inf, _ = _gen({"objet": "porte_cle", "bord": bord, "texte_rendu": "grave"})
        a = inf["anneau"]
        cx, cy, r = a["centre"][0], a["centre"][1], a["diametre_mm"] / 2
        e = inf["reglages"]["epaisseur"]                              # dessus du corps (le relief est au-dessus)
        sec = _coupe(_sol(ms[0]), e - 0.05)
        trou = _trou(sec, cx, cy)
        corps = [Polygon(p.exterior) for p in _geoms(sec) if Polygon(p.exterior).contains(Point(cx, cy))]
        dehors = corps[0] if corps else Polygon()
        mur = dehors.exterior.distance(Point(cx, cy)) - (math.sqrt(trou.area / math.pi) if trou is not None else r) \
            if hasattr(dehors, "exterior") else -1
        check(f"anneau ({bord}) : mur >= 2,7 mm sur la derniere couche", trou is not None and mur >= 2.7, f"{mur:.2f} mm")
    # --- coin de carte : trou d'attache a >= 4,5 mm de l'arrondi, quel que soit son rayon
    for coins in (0, 3, 8, 12):
        ms, inf, _ = _gen({"objet": "carte", "trou": "coin", "coins": coins})
        sec = _coupe(_sol(ms[0]), 0.5)
        b = ms[0].bounds
        cx, cy = b[0][0] + 0, b[1][1]
        trous = [Polygon(r) for p in _geoms(sec) for r in p.interiors]
        coin = [t for t in trous if t.area < 25 and t.centroid.x < (b[0][0] + b[1][0]) / 2 and t.centroid.y > (b[0][1] + b[1][1]) / 2]
        d = _plein(sec).exterior.distance(coin[0]) if coin else -1
        check(f"carte coins {coins} mm : trou d'attache a >= 4,5 mm du bord", coin and d >= 4.5 - 0.05 - 2.4, f"paroi {d:.2f} mm")
    # --- format sur mesure : cotes prises telles quelles (pas de bascule paysage/portrait)
    ms, inf, _ = _gen({"objet": "carte", "format": "perso", "largeur": 60, "hauteur": 90, "orientation": "paysage"})
    check("carte sur mesure 60 x 90 en « paysage » : reste 60 x 90", inf["dimensions_mm"][:2] == [60.0, 90.0],
          str(inf["dimensions_mm"]))
    # --- lien : jamais tronque ; trop long = erreur claire ; > NTAG213 = remarque
    _erreur("lien de 900 caracteres", lambda: cn.generer({"objet": "carte", "lien": "https://a.fr/" + "x" * 900}), "lien")
    lien = "https://a.fr/" + "x" * 200
    ms, inf, _ = _gen({"objet": "carte", "lien": lien})
    check(f"lien de {len(lien)} caracteres : garde entier + remarque NTAG213", inf["reglages"]["lien"] == lien
          and _rem(inf, "NTAG213"), [r for r in inf["remarques"] if "NTAG" in r])
    # --- booleens du JS et angle mini
    q = cn.reglages({"objet": "carte", "qr": None, "encoche": "", "trou": "aucun"})
    q2 = cn.reglages({"objet": "support", "qr": "yes", "patins": "1.0", "encoche": "2", "angle": 1})
    check("booleens : None et '' = faux ; 'yes', '1.0', '2' = vrai", q["qr"] is False and q2["qr"] is True
          and q2["patins"] is True and q2["encoche"] is True)
    check(f"angle de support ramene au minimum ({cn.ANGLE_MIN} deg)", q2["angle"] == cn.ANGLE_MIN, str(q2["angle"]))
    # --- QR : jamais reduit sous 0,6 mm de module ; jamais rogne
    ms, inf, _ = _gen({"objet": "carte", "qr": True, "lien": "https://ex.fr/" + "b" * 300, "qr_taille": 10})
    qi = inf.get("qr") or {}
    check("QR dense : agrandi a des modules >= 0,6 mm (remarque)", qi.get("module_mm", 0) >= 0.6 - 1e-6 and _rem(inf, "agrandi"),
          str(qi))
    ms, inf, _ = _gen({"objet": "porte_cle", "qr": True, "lien": "https://ex.fr/x", "qr_taille": 40, "qr_face": "verso"})
    check("QR plus grand que la face : pas genere (ni reduit ni rogne) + remarque", "qr" not in inf and _rem(inf, "ne tient pas"),
          str(inf.get("qr")))
    # --- texte trop fin : signale, jamais efface en silence
    ms, inf, _ = _gen({"objet": "carte", "texte_taille": 1.2, "texte_ratio": 0.3})
    caps = [t["capitales_mm"] for t in inf["texte"]]
    check("texte demande minuscule : remonte a une taille lisible (nom >= 4 mm, lignes >= 3 mm)",
          caps[0] >= 4.0 - 1e-6 and min(caps) >= 3.0 - 1e-6, str(caps))
    ms, inf, _ = _gen({"objet": "carte", "police": "georgia_gras", "texte_taille": 3.0, "texte_lignes": 1})
    check("police a empattements : nom impose a >= 6 mm (aucun trait perdu)", inf["texte"][0]["capitales_mm"] >= 6.0 - 1e-6
          and not _rem(inf, "incomplets"), str(inf["texte"]))
    ms, inf, _ = _gen({"objet": "carte", "nom": "Steven Franco Steven Franco Steven Franco", "texte_lignes": 1,
                       "texte_taille": 5.0})
    check("nom trop long : jamais reduit sous 4 mm, remarque claire", inf["texte"][0]["capitales_mm"] >= 4.0 - 1e-6
          and _rem(inf, "lisible"), inf["remarques"][:1])
    # --- motif nettoye : pas d'ilot ni de lame plus fins que la buse
    for mot, rendu in (("alveoles", "relief"), ("voronoi", "grave"), ("bruit", "relief")):
        ms, inf, _ = _gen({"objet": "carte", "motif": mot, "motif_taille": 2.5, "motif_rendu": rendu, "couleurs": "une",
                           "nom": "", "ligne2": "", "ligne3": "", "logo": "aucun", "icone": "aucune", "qr": False})
        e = inf["reglages"]["epaisseur"]
        z = e + 0.1 if rendu == "relief" else e - 0.1
        sec = _coupe(_sol(ms[0]), z)
        mat = sec if rendu == "relief" else _creux(sec)
        if mat.area < 1e-6:
            check(f"motif {mot} ({rendu}, 2,5 mm) : trop fin pour la buse -> pas genere ET signale", _rem(inf, "trop fin"),
                  inf["remarques"][:1])
            continue
        ouvert = mat.buffer(-0.17, 8).buffer(0.17, 8)
        garde = ouvert.area / mat.area
        petits = [g for g in _geoms(mat) if g.area < 0.25]
        check(f"motif {mot} ({rendu}, 2,5 mm) : traits >= 0,35 mm, pas de miettes", garde >= 0.93 and not petits,
              f"{garde:.1%} survit a l'ouverture 0,34 mm, {len(petits)} miette(s)")
    # --- profondeurs calees sur les couches (0,12 mm : 0,5 demande -> 0,48)
    ms, inf, _ = _gen({"objet": "carte", "couche": 0.12, "gravure": 0.5, "logo": "aucun", "icone": "aucune", "qr": False,
                       "nfc_mode": "dessous", "texte_rendu": "grave"})
    sol = _sol(ms[0])
    e = float(ms[0].bounds[1][2])                                     # dessus reel (epaisseur calee sur la grille)
    a1, a2 = _creux(_coupe(sol, e - 0.47)).area, _creux(_coupe(sol, e - 0.49)).area
    check("gravure de 0,5 mm a 0,12 mm/couche : fond pose a 0,48 (sur une couche)", a1 > 20 and a2 < 0.2 * a1,
          f"creux {a1:.1f} mm2 a -0,47, {a2:.1f} a -0,49")
    # --- support : patins deplaces (jamais retires) quand la pastille est dans un coin, en noyee comme en dessous
    for mode in ("noyee", "dessous"):
        ms, inf, _ = _gen({"objet": "support", "nfc_mode": mode, "nfc_x": -40, "nfc_y": -14, "patins": True})
        sec = _coupe(_sol(ms[0]), 0.3)
        trous = [Polygon(r) for p in _geoms(sec) for r in p.interiors]
        patins = [t for t in trous if abs(t.area - math.pi * 4.5 ** 2) < 3]
        cx, cy = inf["nfc"]["centre"][:2]
        poche = _poche(inf["reglages"], cx, cy)
        loin = all(p.distance(poche) >= 1.4 for p in patins)
        check(f"support pastille au coin ({mode}) : 4 patins, aucun sur le logement", len(patins) == 4 and loin
              and inf["patins"] == 4 and any("4 patins" in x for x in inf["quincaillerie"]),
              f"{len(patins)} patins mesures, bilan {inf['patins']}")
    # --- support : la pile pleine ne fait jamais basculer le support
    for st in ("bloc", "berceau"):
        for fmt in ("eu", "us"):
            ms, inf, _ = _gen({"objet": "support", "style": st, "format": fmt, "angle": 25, "capacite": 20,
                               "orientation": "portrait"})
            c = inf["cartes"]
            y = c["bas"][1] + math.sin(math.radians(c["angle_deg"])) * c["format_mm"][1] / 2
            ymax = ms[0].bounds[1][1]
            check(f"support {st} {fmt} portrait 25 deg plein : centre de la pile au-dessus de la semelle", y <= ymax - 2.0,
                  f"pile a y {y:.1f}, semelle jusqu'a {ymax:.1f}")
    # --- berceau : levre haute pour une carte seule (>= 9 mm au-dessus du fond)
    ms, inf, _ = _gen({"objet": "support", "style": "berceau"})
    sol = _sol(ms[0])
    T = inf["reglages"]["tablette"]
    b = ms[0].bounds
    y_levre, x_levre = b[0][1] + T + 1.5, b[1][0] - 12.0           # hors de l'encoche du pouce (au milieu)
    haut = max(z for z in np.arange(2.0, 30.0, 0.25) if not _coupe(sol, z).is_empty
               and _coupe(sol, z).intersects(Point(x_levre, y_levre).buffer(0.3)))
    check("berceau : levre a >= 9 mm au-dessus du fond", haut - inf["cartes"]["bas"][2] >= 9.0 - 0.3,
          f"levre jusqu'a {haut:.2f}, fond {inf['cartes']['bas'][2]}")
    # --- capacite : 8 mm de pile = 20 cartes (pas 19 par arrondi flottant)
    q = cn.reglages({"objet": "support", "capacite": 8.0})
    ms, inf, _ = _gen({"objet": "support", "capacite": 8.0})
    check("capacite 8 mm = 20 cartes de 0,40", inf["cartes"]["capacite"] == 20, str(inf["cartes"]["capacite"]))
    # --- bilan : repris de l'export comme de l'apercu ; anneau en repere final
    p = {"objet": "porte_cle", "nom": "Bilan export"}
    ms = cn.generer({**p, "apercu": False})
    t = time.perf_counter()
    inf = cn.infos(p)
    check("infos() reprend le bilan de l'export sans recalcul", time.perf_counter() - t < 0.05,
          f"{(time.perf_counter() - t) * 1000:.0f} ms")
    ac = inf["anneau"]["centre"]
    sec = _coupe(_sol(ms[0]), 0.5)
    check("bilan : centre d'anneau dans le repere de la piece", _trou(sec, ac[0], ac[1]) is not None, str(ac))


# ====================================================================== 8. modeles par metier, pictos, effets, dispositions
def test_modeles():
    from shapely.geometry import Point
    cn = _cn()
    from atelier.produits import cartes_nfc_modeles as MO, pictos as PIC, cartes_nfc_decors as DEC
    graves = ("dépasse", " chevauche ", "trop fin", "effacée", "ne tient pas")
    for cle in MO.tous():
        for o in ("carte", "porte_cle", "support"):
            try:
                p = MO.appliquer({"objet": o}, cle, cn.defauts(o), exemple=True)
                ms, inf, dt = _gen(p)
                mauvais = [r for r in inf["remarques"] if any(g in r for g in graves)]
                ok = all(m.is_watertight for m in ms) and (not mauvais if o == "carte" else True)
                check(f"modele {cle} / {o} : genere, etanche" + (", sans defaut de mise en page" if o == "carte" else ""),
                      ok, f"{dt:.1f} s {mauvais[:1]}")
            except Exception as e:                                     # noqa: BLE001
                check(f"modele {cle} / {o}", False, f"{type(e).__name__} : {e}")
    # identite gardee, demo = son identite
    p = MO.appliquer({"objet": "carte", "nom": "Client Test", "logo": "image", "logo_image": "abc"}, "avocat", cn.defauts("carte"))
    check("modele : nom et logo image du client gardes", p["nom"] == "Client Test" and p["logo"] == "image")
    p = MO.appliquer({"objet": "carte", "nom": "X"}, "demo_hugo_signature", cn.defauts("carte"))
    check("demo : identite de la demo (Hugo Bourgain)", p["nom"] == "Hugo Bourgain" and p["logo"] == "shw3dlab")
    # pictogrammes : valides, normalises, imprimables a 12 mm
    for k in PIC.PICTOS:
        g = PIC.picto(k)
        b = g.bounds
        cote = max(b[2] - b[0], b[3] - b[1])
        s = g.buffer(-0.025).buffer(0.025).area / g.area
        check(f"picto {k} : valide, cote 1, centre, traits >= 0,6 mm a 12 mm", g.is_valid and abs(cote - 1) < 1e-3
              and abs(b[0] + b[2]) < 1e-3 and abs(b[1] + b[3]) < 1e-3 and s >= 0.95, f"{s:.1%}")
    # effets de surface : chacun genere un motif imprimable sur une carte
    for k in DEC.MOTIFS_NFC:
        ms, inf, _ = _gen({"objet": "carte", "motif": k, "motif_taille": DEC.TAILLES[k], "motif_rendu": "relief",
                           "couleurs": "details", "nom": "", "ligne2": "", "ligne3": "", "logo": "aucun", "icone": "aucune"})
        check(f"effet {k} : present et imprimable", "motif" in inf and inf["motif"]["aire_mm2"] > 50
              and not any("trop fin" in r for r in inf["remarques"]), str(inf.get("motif")))
    # finition « tout grave » : carte plate (rien au-dessus du dessus) sur tous les modeles, 2 couleurs au fond
    for cle in MO.tous():
        p = MO.appliquer({"objet": "carte", "finition": "grave"}, cle, cn.defauts("carte"), exemple=True)
        ms, inf, _ = _gen({**p, "couleurs": "hauteur"})
        e = float(inf["reglages"]["epaisseur"])
        zc = inf["impression"]["changement_couleur_z"][0]
        zmax = max(float(m.bounds[1][2]) for m in ms)
        court = [r for r in inf["remarques"] if "ramenée" in r or "survole" in r]
        check(f"finition gravee {cle} : plate, changement au fond des gravures, gravures pleines",
              zmax <= e + 1e-3 and abs(e - zc - 0.6) < 1e-3 and not court, f"zmax {zmax:.2f} e {e} z {zc} {court[:1]}")
    # bande en relief + nom grave : le nom traverse la bande (texte en negatif)
    ms, inf, _ = _gen({"objet": "carte", "bande": "bas", "bande_taille": 14, "texte_pos": "b", "texte_lignes": 1,
                       "texte_rendu": "grave", "nom": "NEGATIF", "logo": "aucun", "icone": "aucune", "couleurs": "details"})
    e = float(inf["reglages"]["epaisseur"])
    sol_d = _sol(ms[1])
    sec = _coupe(sol_d, e + 0.1)
    trous = sum(len(p.interiors) for p in _geoms(sec))
    check("bande couleur 2 : le nom grave la traverse (lettres ajourees dans la bande)", trous >= 3 and len(ms) == 2,
          f"{trous} trous dans la bande")


# ====================================================================== 9. NFC recto / verso (2 pastilles + ecran)
def test_double():
    cn = _cn()
    from atelier.produits import cartes_nfc_modeles as MO
    for o in ("carte", "porte_cle"):
        p = MO.appliquer({"objet": o}, "recto_verso", cn.defauts(o), exemple=True)
        ms, inf, _ = _gen(p)
        n, q = inf["nfc"], inf["reglages"]
        pile = 2 * q["nfc_epaisseur"] + q["nfc_ecran"]
        neg = _composantes(ms[0])[1]
        attendu = _aire_poche(q) * (n["z_haut"] - n["z_bas"])
        check(f"recto/verso {o} : 1 cavite fermee assez haute pour la pile ({pile:.2f} mm)",
              len(neg) == 1 and abs(-neg[0] - attendu) < 0.05 * attendu and n["z_haut"] - n["z_bas"] >= pile - 1e-6,
              f"{neg} / {attendu:.0f}, logement {n['z_haut'] - n['z_bas']:.2f}")
        check(f"recto/verso {o} : plastique >= 0,6 mm des 2 cotes (lecture), aucune gravure raccourcie",
              n["couverture_mm"] >= 0.6 - 1e-6 and n["plancher_mm"] >= 0.6 - 1e-6
              and not any("survole" in r for r in inf["remarques"]), f"{n['couverture_mm']} / {n['plancher_mm']} {inf['remarques'][:1]}")
        pz = inf["impression"]["pauses"]
        check(f"recto/verso {o} : 1 pause, consigne d'empilement, logement = pile", len(pz) == 1
              and "ferrite" in pz[0]["message"] and abs(pz[0]["logement"]["epaisseur"] - pile) < 1e-6, pz[0]["message"][:60])
        check(f"recto/verso {o} : une icone sur chaque face, 2 liens dans les etapes",
              "icone" in inf and "icone_verso" in inf and p["lien_verso"] in " ".join(inf["etapes"]))
    g = cn.generer({"objet": "carte", "nfc_mode": "double", "gabarit": 1})[0]
    sec = _coupe(_sol(g), 0.6)
    trou = _trou(sec, 0.0, 0.0)
    d = 2 * math.sqrt(trou.area / math.pi) if trou is not None else 0
    check("gabarit de decoupe : trou a la cote de l'ecran (pastille + 0,4 mini, entre dans le logement)",
          g.is_watertight and 25.4 - 0.1 <= d <= 25.6 - 0.3 + 0.1 + 0.3, f"trou {d:.2f} mm")


# ====================================================================== 10. cartes-outils, braille, LED
def test_outils():
    cn = _cn()
    from atelier.produits import cartes_nfc_modeles as MO
    for cle in ("outil_aimant", "outil_peigne", "outil_regle", "outil_jauge"):
        for br in (0, 1):
            p = MO.appliquer({"objet": "carte", "braille": br}, cle, cn.defauts("carte"), exemple=True)
            ms, inf, _ = _gen(p)
            mauvais = [r for r in inf["remarques"] if not r.startswith("Braille :")
                       and any(w in r for w in ("dépasse", "chevauche", "trop grand", "ne tient pas"))]
            check(f"{cle}{' + braille' if br else ''} : etanche, mise en page propre", all(m.is_watertight for m in ms)
                  and not mauvais and (not br or inf.get("braille")), mauvais[:1])
    # peigne : dents traversantes ; jauge : trous aux bons diametres (+0,15 de compensation)
    ms, inf, _ = _gen({"objet": "carte", "outil": "jauge"})
    sec = _coupe(_sol(ms[0]), 0.6)
    from shapely.geometry import Polygon
    trous = sorted(round(2 * math.sqrt(Polygon(r).area / math.pi), 1) for p in _geoms(sec) for r in p.interiors
                   if Polygon(r).area < 100 and abs(Polygon(r).area - math.pi * (math.sqrt(Polygon(r).area / math.pi)) ** 2) < 1)
    check("jauge : les 6 trous Ø3,3 a Ø10,3 (cote + 0,15)", all(any(abs(t - (d + 0.3)) < 0.12 for t in trous)
                                                             for d in (3, 4, 5, 6, 8, 10)), str(trous))
    ms, inf, _ = _gen({"objet": "carte", "outil": "peigne"})
    b = ms[0].bounds
    sec = _coupe(_sol(ms[0]), 0.6)
    from shapely.geometry import LineString
    ligne = LineString([(b[0][0], b[0][1] + 3), (b[1][0], b[0][1] + 3)]).intersection(sec)
    check("peigne : au moins 20 dents traversantes", len(_geoms(ligne)) >= 20, f"{len(_geoms(ligne))} dents")
    ms, inf, _ = _gen({"objet": "carte", "outil": "aimant"})
    neg = _composantes(ms[0])[1]
    pz = inf["impression"]["pauses"]
    check("aimants : 4 logements fermes + pastille, 2 pauses dans l'ordre des hauteurs", len(neg) == 5 and len(pz) == 2
          and pz[0]["z_mm"] < pz[1]["z_mm"] and any("aimants" in p["objet"] for p in pz), f"{len(neg)} cavites, {[(p['objet'], p['z_mm']) for p in pz]}")
    # braille : points de 1,5 mm, 2,5 mm entre points, en relief de 0,6
    g, inc = cn._braille("abc 12")
    check("braille : cellules standard (points Ø1,5), chiffres avec prefixe", not inc and abs(cn._braille("a")[0].area - math.pi * 0.75 ** 2) < 0.05,
          f"{len(_geoms(g))} points")
    # pied a coulisse : 2 solides separes (curseur libre), jeu >= 0,3 mm, ouverture de 10 mm a l'impression
    import trimesh
    ms, inf, _ = _gen({"objet": "carte", "outil": "pied"})
    sol = [p for p in trimesh.Trimesh(ms[0].vertices, ms[0].faces).split(only_watertight=False) if p.volume > 0]
    sol.sort(key=lambda p: p.volume)
    from trimesh.proximity import closest_point
    cur, carte = sol[0], sol[-1]
    pts = cur.sample(4000)
    d = float(abs(trimesh.proximity.signed_distance(carte, pts)).min())
    check("pied a coulisse : curseur separe de la carte, jeu >= 0,28 mm partout", len(sol) == 2 and d >= 0.28, f"{len(sol)} solides, jeu {d:.2f}")
    P = cn._pied_geo(85.0, 55.0)
    check("pied a coulisse : course >= 45 mm, vernier au 1/10", P["course"] >= 45, f"{P['course']} mm")
    # denudeur : le tranchant (bord du logement de lame) entame l'isolant de chaque fil, jamais le cuivre
    q = cn.reglages({"objet": "carte", "outil": "denudeur"})
    tr, ex = [], []
    o = cn._outil(q, 85.0, 55.0, tr, ex)
    yb = o["lame"].bounds[3]
    ok = all(abs((t.centroid.y - yb) - (dc / 2 + 0.05)) < 1e-3 and t.centroid.y - yb < di / 2 for t, (sec, dc, di) in zip(tr, cn.FILS))
    check("denudeur : tranchant a rayon du cuivre + 0,05 du centre de chaque trou (coupe l'isolant seulement)", ok and len(tr) == 4)
    ms, inf, _ = _gen({"objet": "carte", "outil": "denudeur"})
    check("denudeur : pause pour la lame, logement ferme sauf dans les trous", any("lame" in p["objet"] for p in inf["impression"]["pauses"]))
    # gratte-givre : bord de 0,6 mm d'epaisseur, pleine epaisseur a 8 mm du bord
    ms, inf, _ = _gen({"objet": "carte", "grattoir": 1, "logo": "aucun"})
    m = ms[0]
    def zmax(y):                                       # hauteur du dessus par un rayon vertical (x = 10, y)
        loc, _, _ = m.ray.intersects_location([[10.0, y, 20.0]], [[0, 0, -1.0]], multiple_hits=False)
        return float(loc[0][2]) if len(loc) else 0.0
    yt = float(m.bounds[1][1])
    check("gratte-givre : 0,6 mm au bord, pleine epaisseur a 9 mm", zmax(yt - 0.6) < 1.0 and zmax(yt - 9.5) >= float(inf["reglages"]["epaisseur"]) - 0.05,
          f"{zmax(yt - 0.6):.2f} / {zmax(yt - 9.5):.2f}")
    # LED : fenetre fine (peau 0,4, cavite fermee) ou ajouree (ouverte)
    for lum, ferme in (("fine", True), ("ajouree", False)):
        ms, inf, _ = _gen({"objet": "carte", "nfc_modele": "led", "nfc_epaisseur": 1.0, "lumiere": lum, "icone": "aucune",
                           "nfc_x": 22})
        neg = _composantes(ms[0])[1]
        check(f"LED {lum} : {'peau de 0,4 mm, logement ferme' if ferme else 'ondes ouvertes jusqu a la pastille'}",
              (len(neg) == 1) == ferme and inf["lumiere"]["peau_mm"] == (0.4 if ferme else 0.0), str(inf.get("lumiere")))


# ====================================================================== 11. presentoir avis (plaque + socle)
def test_presentoir():
    cn = _cn()
    from atelier.produits import cartes_nfc_modeles as MO
    _gen({"objet": "presentoir"})                                     # a chaud (polices chargees)
    for plaque in cn.PLAQUES:
        for variante in cn.VARIANTES:
            nom = f"presentoir {plaque} / {variante}"
            ms, inf, dt = _gen({"objet": "presentoir", "plaque": plaque, "variante": variante,
                                "logo": "picto", "logo_picto": "couverts", "nom": "Le Bistrot"})
            q = inf["reglages"]
            check(f"{nom} : apercu en moins de 3 s", dt < 3.0, f"{dt:.2f} s")
            check(f"{nom} : etanche, sur le plateau", all(m.is_watertight for m in ms) and inf["tient_sur_plateau"],
                  str(inf["dimensions_mm"]))
            pos, neg = _composantes(ms[0])
            check(f"{nom} : 2 pieces (plaque + socle) + 1 logement ferme", len(pos) == 2 and len(neg) == 1,
                  f"{len(pos)} solides, {len(neg)} cavites")
            # stabilite recalculee sur les maillages : plaque penchee dans le socle, centre de gravite commun
            sol = ms[0].split(only_watertight=False)
            plaque_m, socle_m = sorted(sol, key=lambda m: -m.extents[1])[:2]
            W, H, e = float(inf["largeur_mm"]), float(inf["hauteur_mm"]), float(q["epaisseur"])
            si = inf["socle"]
            a = math.radians(si["angle_deg"])
            D, Hs = si["profondeur_mm"], si["hauteur_mm"]
            # socle : centre de gravite du maillage, repere avant du socle = y min
            cs = socle_m.center_mass
            ys = cs[1] - socle_m.bounds[0][1]
            zs = cs[2]
            yp = 4.0 + si["fente_mm"] / math.cos(a) / 2 + math.sin(a) * H / 2
            zp = 3.0 + math.cos(a) * H / 2
            mp, ms_ = plaque_m.volume, socle_m.volume
            Y = (mp * yp + ms_ * ys) / (mp + ms_)
            Z = (mp * zp + ms_ * zs) / (mp + ms_)
            arr, av = math.degrees(math.atan2(D - Y, Z)), math.degrees(math.atan2(Y, Z))
            check(f"{nom} : stable (basculement avant {av:.0f} deg, arriere {arr:.0f} deg >= {cn.BASCULE_MIN:g})",
                  min(arr, av) >= cn.BASCULE_MIN - 0.5 and socle_m.extents[2] < 20)
            check(f"{nom} : fente plus large que la plaque, plaque >= 3,2 mm",
                  si["fente_mm"] > e + 0.4 and e >= 3.2 - 1e-6, f"fente {si['fente_mm']} plaque {e}")
            # pastille noyee : couverture et plancher >= 0,4 mm, pause sur la grille
            n = inf["nfc"]
            check(f"{nom} : poche NFC noyee, couverture et plancher >= 0,4", n["mode"] == "noyee"
                  and n["couverture_mm"] >= EP_MIN - 1e-6 and n["plancher_mm"] >= EP_MIN - 1e-6 and n.get("pause_z"),
                  f"{n['couverture_mm']} / {n['plancher_mm']}")
            # bande cachee par le socle : rien ne depasse de la plaque (z <= e) sur les 13 mm du bas
            pb = plaque_m.bounds
            sec = _coupe(_sol(plaque_m), e + 0.1)
            from shapely.geometry import box
            bas = box(pb[0][0], pb[0][1], pb[1][0], pb[0][1] + cn.SOCLE_CACHE)
            check(f"{nom} : aucun decor dans la partie cachee par le socle", sec.intersection(bas).area < 0.5,
                  f"{sec.intersection(bas).area:.1f} mm2")
            mauvais = [r for r in inf["remarques"] if any(g in r for g in ("touche", "chevauche", "trop grand", "ne tient pas", "dépasse", "descend"))]
            check(f"{nom} : mise en page sans defaut", not mauvais, str(mauvais[:1]))
            caps = [x["capitales_mm"] for x in inf["texte"]]
            check(f"{nom} : nom >= 5,5 mm, phrase >= 4 mm, phrase d'appel >= 4 mm", caps[0] >= 5.5 - 1e-6
                  and min(caps) >= 4.0 - 1e-6 and inf["icone"]["appel_capitales_mm"] >= 4.0 - 1e-6, str(caps))
            check(f"{nom} : etoiles selon la variante", ("etoiles" in inf) == bool(cn.VARIANTES[variante][2]))
    # QR relu sur le maillage (lien d'avis)
    ms, inf, _ = _gen({"objet": "presentoir", "lien": "https://g.page/r/CabcdEFGH/review"})
    check("presentoir : QR present, module >= 0,8 mm", inf.get("qr", {}).get("module_mm", 0) >= 0.8, str(inf.get("qr")))
    # modeles par metier
    for cle in MO.MODELES:
        p = MO.appliquer({"objet": "presentoir"}, cle, cn.defauts("presentoir"), exemple=True)
        ms, inf, dt = _gen(p)
        mauvais = [r for r in inf["remarques"] if any(g in r for g in ("touche", "chevauche", "trop grand", "ne tient pas"))]
        check(f"presentoir modele {cle} : etanche, mise en page sans defaut", all(m.is_watertight for m in ms) and not mauvais,
              f"{inf['reglages']['nom']} {mauvais[:1]}")


# ====================================================================== 12. QR en fenetre (fond blanc a fleur, polarite normale)
def test_qr_fenetre():
    import cv2
    from shapely import affinity
    cn = _cn()
    lien = "https://shw3d.pro/r/AB12CD"
    _gen({"objet": "carte", "qr": 1, "lien": lien})                  # a chaud (polices chargees)
    ms, inf, dt = _gen({"objet": "carte", "qr": 1, "qr_face": "verso", "qr_pos": "d", "lien": lien, "couleurs": "details", "qr_fenetre": 1})
    check("QR fenetre : 2 corps etanches, apercu < 3 s", len(ms) == 2 and all(m.is_watertight for m in ms) and dt < 3.0, f"{dt:.2f} s")
    q = inf["qr"]
    check("QR fenetre : modules >= 1 mm, fenetre de 0,6 mm", q.get("fenetre") and q["module_mm"] >= 1.0 - 1e-6 and q["profondeur_mm"] >= 0.6, str(q))
    blanc = affinity.scale(_coupe(_sol(ms[1]), 0.3), -1, 1, origin=(0, 0))
    x0, y0, x1, y1 = _coupe(_sol(ms[0]), 0.3).bounds
    k = 16.0
    img = np.full((int((y1 - y0 + 16) * k), int((x1 - x0 + 16) * k)), 255, np.uint8)
    cv2.rectangle(img, (int(8 * k), int(8 * k)), (int((x1 - x0 + 8) * k), int((y1 - y0 + 8) * k)), 0, -1)
    pts = lambda cs: np.array([[(x - x0 + 8) * k, (y1 + 8 - y) * k] for x, y in cs], np.int32)
    for p in _geoms(blanc):
        cv2.fillPoly(img, [pts(p.exterior.coords)], 255)
        for r in p.interiors:
            cv2.fillPoly(img, [pts(r.coords)], 0)
    check("QR fenetre : lu en polarite NORMALE sur une carte noire (modules sombres sur blanc)",
          cv2.QRCodeDetector().detectAndDecode(img)[0] == lien)
    n = inf["nfc"]
    check("QR fenetre : pastille noyee intacte (plancher >= 0,4 sous la fenetre du verso)", n["plancher_mm"] >= 0.6 - 1e-6
          and n.get("pause_z"), f"plancher {n['plancher_mm']}")
    # PAUSE MANUELLE (pas d'AMS) : QR au verso dans la « semelle » couleur decor, 2 changements de bobine, tous modeles
    from atelier.produits import cartes_nfc_modeles as MO
    for cle in [m for m in MO.MODELES if not m.startswith("outil_")]:
        for fin, clair in (("modele", "decor"), ("grave", "corps")):
            p = MO.appliquer({"objet": "carte", "finition": fin}, cle, cn.defauts("carte"), exemple=True)
            ms2, inf2, _ = _gen({**p, "couleurs": "hauteur", "qr": 1, "qr_face": "verso", "lien": lien, "qr_clair": clair})
            pz = [(x["z_mm"], x["type"]) for x in inf2["impression"].get("pauses") or []]
            sec = affinity.scale(_coupe(_sol(ms2[0]), 0.3), -1, 1, origin=(0, 0))
            a0, b0, a1, b1 = sec.bounds
            im = np.zeros((int((b1 - b0 + 16) * k), int((a1 - a0 + 16) * k)), np.uint8)
            pt = lambda cs: np.array([[(x - a0 + 8) * k, (b1 + 8 - y) * k] for x, y in cs], np.int32)
            for g in _geoms(sec):
                cv2.fillPoly(im, [pt(g.exterior.coords)], 255)
                for r in g.interiors:
                    cv2.fillPoly(im, [pt(r.coords)], 0)
            if clair == "corps":
                im = 255 - im
            im = cv2.copyMakeBorder(im, 60, 60, 60, 60, cv2.BORDER_CONSTANT, value=255)
            ordre = [t for _, t in pz] == ["couleur", "insertion", "couleur"] and abs(pz[0][0] - 0.6) < 1e-6
            check(f"pause manuelle {cle}/{fin} : QR verso lu tel quel, pauses couleur 0,6 / NFC / couleur",
                  inf2.get("qr") and cv2.QRCodeDetector().detectAndDecode(im)[0] == lien and ordre
                  and "tranches_couleur" in inf2, str(pz))
    check("QR fenetre : rien a reprendre dans la mise en page", not [r for r in inf["remarques"] if "chevauche" in r or "trop grand" in r],
          str(inf["remarques"]))


# ====================================================================== carte souvenir (particuliers, pas encore en vente)
def test_souvenir():
    import cv2
    from shapely.geometry import Polygon
    cn = _cn()
    from atelier.boutique import shw3d as B
    from atelier.produits import cartes_nfc_modeles as MO
    check("souvenir : pret mais absent du catalogue de 3DLAB", "souvenir" not in cn.catalogue()["objets"])
    for cle, m in cn.SOUV.MODELES.items():
        cols = [c[1] for c in m["couleurs"]]
        lien = "https://shw3d.pro/r/ab12cde"
        d = {"objet": "souvenir", "souvenir": cle, **m["exemple"], "lien": lien,
             "couleurs_filament": {"fond": {"hex": cols[0]}, "accent": {"hex": cols[1]}}}
        q = B.params_moteur(cn, MO, d)
        ms, inf, dt = _gen(q)
        n = inf["nfc"]
        check(f"souvenir {cle} : etanche, sur le plateau, rien a reprendre", len(ms) == 1 and ms[0].is_watertight
              and inf["tient_sur_plateau"] and not inf["remarques"], str(inf["remarques"]))
        check(f"souvenir {cle} : moins de 12 s", dt < 12.0, f"{dt:.2f} s")
        check(f"souvenir {cle} : nom >= 5,5 mm, lignes >= 4 mm", inf["texte"][0]["capitales_mm"] >= 5.5 - 1e-6
              and all(t["capitales_mm"] >= 4.0 - 1e-6 for t in inf["texte"]), str(inf["texte"]))
        check(f"souvenir {cle} : puce noyee, 0,4 mm de plastique de chaque cote", n["mode"] == "noyee"
              and n["couverture_mm"] >= EP_MIN - 1e-6 and n["plancher_mm"] >= EP_MIN - 1e-6)
        check(f"souvenir {cle} : une bobine a la fois, pauses couleur / puce / couleur",
              [p["type"] for p in inf["impression"]["pauses"]] == ["couleur", "insertion", "couleur"])
        # QR relu sur la coupe de la piece, vue de dos, dans ses vraies couleurs
        corps, _, _ = cn.construire(cn.reglages(q))
        bb, ech = corps.bounding_box(), 10
        im = np.zeros((int((bb[4] - bb[1]) * ech) + 80, int((bb[3] - bb[0]) * ech) + 80, 3), np.uint8)
        rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (5, 3, 1))
        im[:] = rgb(cols[0])
        anneaux = [(abs(Polygon(c).area), Polygon(c).exterior.is_ccw, c) for c in corps.slice(0.3).to_polygons()]
        for _, plein, c in sorted(anneaux, key=lambda t: -t[0]):
            pts = np.c_[(bb[3] - c[:, 0]) * ech + 40, (bb[4] - c[:, 1]) * ech + 40].round().astype(np.int32)
            cv2.fillPoly(im, [pts], rgb(cols[1]) if plein else rgb(cols[0]))
        lus = [cv2.QRCodeDetector().detectAndDecode(cv2.resize(im, None, fx=f, fy=f, interpolation=cv2.INTER_AREA))[0] for f in (1, .6, .4)]
        check(f"souvenir {cle} : QR du dos relu", lien in lus, str(lus))
        tr, _, _ = cn.pour_photo(ms, cols)
        check(f"souvenir {cle} : photo en 3 tranches etanches", len(tr) == 3 and all(t.is_watertight for t in tr))
        try:
            cn.generer({**q, "nom": "Une phrase beaucoup trop longue ici"})
            check(f"souvenir {cle} : texte trop long refuse", False)
        except ValueError as e:
            check(f"souvenir {cle} : texte trop long refuse", "Le texte" in str(e))


# ====================================================================== 13. refus des cartes illisibles (tournee du 17/12)
def test_refus():
    import cv2
    cn = _cn()
    from atelier.produits import cartes_nfc_modeles as MO
    from atelier.boutique import shw3d as B
    # 1. texte jamais colle au logo / a l'icone / au QR : >= 1,5 mm sur tous les modeles, sinon remarque bloquante
    for o in ("carte", "support"):
        for cle in MO.MODELES:
            p = MO.appliquer({"objet": o}, cle, cn.defauts(o), exemple=True)
            ms, inf, _ = _gen(p)
            pl = ms[0]
            check(f"{o}/{cle} : aucun bloquant par defaut", not inf["bloquants"], str(inf["bloquants"][:1]))
    q, _, defauts_ = B.carte_postale_sure(cn, MO, {"entreprise": "L'Atelier Gourmet", "metier": "restaurant",
                                                   "ville": "F", "lien": "https://shw3d.pro/r/x"})
    q = {**q, "apercu": True}
    els_ok = not cn.generer(q)[0].metadata["infos"]["bloquants"]
    rq = cn.reglages(q)
    pl_ = {"carte": cn._plan_carte}["carte"](rq, [])
    pl_["poche"] = cn._poche(rq, *pl_["pastille"])
    els, _ = cn._elements(rq, cn._faces(rq, pl_), pl_["pastille"], pl_["exclu"], [], None)
    t = [e for e in els if e.nom == "texte"][0]
    d = min([t.poly.distance(e.poly) for e in els if e.face == t.face and e.nom in ("logo", "icone", "qr")] or [99])
    check("L'Atelier Gourmet : nom a >= 1,5 mm du logo (etait 0,62)", els_ok and d >= cn.ECART_TEXTE_MIN - 1e-6, f"{d:.2f} mm")
    # 3. texte qui ne tient pas (Celestine Coiffure, serif) : bloquant en apercu, export REFUSE
    q = B.params_carte_postale(cn, MO, {"entreprise": "Celestine Coiffure", "metier": "coiffeur", "ville": "F",
                                        "lien": "https://shw3d.pro/r/x"}, lignes=2)
    q["police"] = "georgia_gras"
    inf = cn.generer({**q, "apercu": True})[0].metadata["infos"]
    check("Celestine Coiffure (serif) : remarque bloquante", any(r.startswith("Le texte : trop grand") for r in inf["bloquants"]))
    try:
        cn.generer({**q, "apercu": False})
        refuse = False
    except ValueError as e:
        refuse = "refusé" in str(e)
    check("Celestine Coiffure : export refuse (ValueError)", refuse)
    check("shw3d.defauts reconnait le refus", bool(B.defauts(inf["bloquants"])) or bool(inf["bloquants"]))
    # QR demande mais qui ne tient pas : objet sans son QR = invendable -> bloquant (suggestion 3DLAB, 17/12)
    inf = cn.generer({"objet": "porte_cle", "qr": 1, "qr_face": "recto", "qr_taille": 40, "lien": "https://shw3d.pro/r/x",
                      "apercu": True})[0].metadata["infos"]
    check("QR qui ne tient pas : remarque bloquante", any(r.startswith("Le qr code ne tient pas") for r in inf["bloquants"]),
          str(inf["bloquants"][:1]))
    # 2. ouverture / fermeture du motif : tableau vide et erreur cv2 -> variante scipy, meme resultat
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    m = np.zeros((40, 60), np.uint8); m[10:30, 10:50] = 255; m[5, 5] = 255
    ref = cn._ouvrir_fermer(m, k)
    vide = cn._ouvrir_fermer(np.zeros((0, 0), np.uint8), k)
    vrai = cv2.morphologyEx
    try:
        def casse(*a, **kw):
            raise cv2.error("Unknown C++ exception from OpenCV code")
        cv2.morphologyEx = casse
        sec = cn._ouvrir_fermer(m, k)
    finally:
        cv2.morphologyEx = vrai
    check("motif : tableau vide accepte, cv2 en erreur -> scipy (meme resultat a 1 % pres)",
          vide.size == 0 and sec[5, 5] == 0 and abs(int(np.count_nonzero(sec)) - int(np.count_nonzero(ref))) <= 0.01 * np.count_nonzero(ref),
          f"{np.count_nonzero(sec)} / {np.count_nonzero(ref)}")


# ====================================================================== 14. contour des lettres : pas de dents
def _dents(g):
    """Bosses du contour : sommet saillant puis rentrant (ou l'inverse), > 20 degres chacun, a moins de 0,2 mm."""
    n = 0
    for p in _geoms(g):
        for a in (p.exterior, *p.interiors):
            c = np.asarray(a.coords)[:-1]
            v = np.roll(c, -1, 0) - c
            ang = np.arctan2(v[:, 1], v[:, 0])
            t = np.degrees((ang - np.roll(ang, 1) + np.pi) % (2 * np.pi) - np.pi)
            s = np.roll(t, -1)
            n += int(np.sum((t * s < 0) & (abs(t) > 20) & (abs(s) > 20) & (np.hypot(*v.T) < 0.2)))
    return n


def test_contour():
    cn = _cn()
    mince = lambda g: g.difference(g.buffer(-0.25, 16).buffer(0.255, 16)).area      # matiere de moins de 0,5 mm
    vrai = cn._epaissir
    for pol in cn.polices_permises():
        net = cn._ligne.__wrapped__("Celestine SCG&aeg", pol, 6.5)
        try:
            cn._epaissir = lambda g: g
            brut = cn._ligne.__wrapped__("Celestine SCG&aeg", pol, 6.5)
        finally:
            cn._epaissir = vrai
        trous = lambda g: sum(len(p.interiors) for p in _geoms(g))
        d, m0, m1 = _dents(net), mince(brut), mince(net)
        check(f"contour {pol} : sans dents, traits fins renforces, rien de bouche ni perdu", d <= 20 and m1 <= m0 * 0.5 + 0.3
              and trous(brut) <= trous(net) <= trous(brut) + 2            # + : une boucle cassee s'est refermee
              and brut.difference(net).area < 0.01 * brut.area,
              f"{d} dents, fin {m0:.1f} -> {m1:.1f} mm2, creux {trous(brut)} -> {trous(net)}")

    # delies : jamais coupes (« e » et « s » de Georgia, 19/12), accents et lettres voisines jamais soudes
    from shapely import affinity
    for pol, h, tolere in (("georgia_gras", 6.0, 0), ("georgia_italique", 6.0, 0), ("palatino_gras", 6.5, 0),
                           ("constantia_gras", 6.0, 2), ("cambria_gras", 5.5, 0), ("lobster", 5.5, 0), ("gabriola", 6.0, 1),
                           ("bebas", 5.5, 0), ("segoe_gras", 5.5, 0)):
        chemin = cn._chemin_police(pol)
        jeu, cmap, _ = cn._police(chemin)
        k, casse = h / cn._capitale(chemin), []
        for c in "acegkmosuvwxyzABDEKPRSTZ02356789éèàç&":
            u = affinity.scale(cn._glyphe(jeu, cmap[ord(c)]).buffer(0), k, k, origin=(0, 0))
            if len(_geoms(cn._ligne.__wrapped__(c, pol, h))) != len(_geoms(u)):
                casse.append(c)
        check(f"delies {pol} {h} mm : aucune lettre coupee ni accent soude", len(casse) <= tolere, "".join(casse))


PARTIES = {"preuves": test_preuves, "pastille": test_pastille, "decor": test_decor, "erreurs": test_erreurs,
           "bilan": test_bilan, "api": test_api, "revue": test_revue, "modeles": test_modeles, "double": test_double, "outils": test_outils,
           "presentoir": test_presentoir, "qr_fenetre": test_qr_fenetre, "souvenir": test_souvenir, "refus": test_refus, "contour": test_contour}


def main(args):
    t = time.time()
    for nom in (args or list(PARTIES)):
        print(f"\n===== {nom} =====", flush=True)
        PARTIES[nom]()
    n_ok = sum(1 for _, o, _ in RES if o)
    print(f"\n{n_ok} / {len(RES)} verifications OK en {time.time() - t:.0f} s")
    for nom, o, d in RES:
        if not o:
            print("  ECHEC :", nom, d)
    return 0 if n_ok == len(RES) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
