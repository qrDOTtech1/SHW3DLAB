"""Carénage K2 SE v1.0 : fermer la Creality K2 SE (cadre ouvert) avec des plaques de plexi.

Pièces (toutes posées dans leur sens d'impression, sans support : trous horizontaux en goutte d'eau,
rainures = petits ponts de la largeur du plexi seulement) :
- patte_plexi        : pince en U qui tient un bord de plexi et se serre sur un bord du cadre (sans percer) ou se visse (M3).
- charniere          : charnière IMPRIMÉE EN PLACE (approche ServBuddy : axe imprimé solidaire d'une aile, jeu radial 0.4,
                       jeu entre nœuds 0.3, nœuds alternés), chaque aile pince un bord de plexi. Imprimée DEBOUT (axe vertical).
- loquet_aimant_*    : fermeture par aimants néodyme (paire porte / cadre).
- gopro_base / gopro_bras : attache GoPro standard (3 doigts / 2 doigts, vis M5), base pincée sur un bord de plexi, inclinable vers le plateau.
- filtre_boitier / filtre_cassette / filtre_grille : filtration (microfibre ou éponge) + ventilateur PC 40/60/80.
PETG conseillé (enceinte chaude).
"""
from __future__ import annotations

import math

import numpy as np
import manifold3d as mf
from shapely.geometry import Polygon, Point, box as sbox

from atelier.noyau.c3d import section

VENTILOS = {40: (32.0, 3.4), 60: (50.0, 3.4), 80: (71.5, 4.4)}    # entraxe des vis, perçage
GP_T, GP_GAP, GP_R, GP_TROU = 2.9, 3.3, 7.5, 5.3                    # GoPro : doigt, intervalle, rayon, trou M5


# ------------------------------------------------------------------ outils
def cube(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def ext_z(poly, z0, z1):
    return mf.Manifold.extrude(section(poly), z1 - z0).translate((0, 0, z0))


def ext_y(poly_xz, y0, y1):
    """Profil (u = X, v = Z) extrudé le long de Y (rotation directe : pas de miroir)."""
    s = mf.Manifold.extrude(section(poly_xz), y1 - y0)
    return s.transform(np.array([[1, 0, 0, 0], [0, 0, -1, y1], [0, 1, 0, 0]], float))


def ext_x(poly_yz, x0, x1):
    s = mf.Manifold.extrude(section(poly_yz), x1 - x0)
    return s.transform(np.array([[0, 0, 1, x0], [1, 0, 0, 0], [0, 1, 0, 0]], float))


def goutte(cu, cv, r):
    """Trou horizontal imprimable sans support : cercle + pointe à 45° vers le haut (v)."""
    c = Point(cu, cv).buffer(r, 48)
    k = r * math.cos(math.pi / 4)
    return c.union(Polygon([(cu - k, cv + k), (cu + k, cv + k), (cu, cv + r * math.sqrt(2))]))


def union(l):
    return mf.Manifold.batch_boolean([x for x in l if x is not None], mf.OpType.Add)


# ------------------------------------------------------------------ 1. patte de fixation
def patte(p):
    e = p["pl_e"] + p["jeu_plexi"]
    c = p["cadre_e"] + p["jeu_cadre"]
    W, pr, prc, ep = p["largeur_patte"], p["prof_plexi"], p["prof_cadre"], 2.4
    # profil dans XY, extrudé sur Z (largeur) : les deux rainures sont verticales à l'impression
    corps_y = e + 2 * ep
    if p["fixation"] == "vis_m3":                       # semelle plate vissée sur le cadre (trou M3 horizontal en goutte)
        prof = sbox(0, 0, pr + ep, corps_y).union(sbox(-14, 0, 0.01, 4.0))
        prof = prof.difference(sbox(ep, ep, pr + ep + 1, ep + e))
        s = ext_z(prof, 0, W)
        s = s - ext_y(goutte(-7, W / 2, 1.7), -1, 5)
        return s
    if p["disposition"] == "aligne":                   # plexi dans le prolongement du bord du cadre (H)
        corps = sbox(-prc - ep, 0, pr + ep, max(corps_y, c + 2 * ep))
        prof = corps.difference(sbox(ep, ep, pr + ep + 1, ep + e)).difference(sbox(-prc - ep - 1, ep, -ep, ep + c))
    else:                                              # équerre : plexi à 90° du bord du cadre
        corps = sbox(0, 0, pr + ep, corps_y).union(sbox(0, -prc - ep, c + 2 * ep, 0.01))
        prof = corps.difference(sbox(ep, ep, pr + ep + 1, ep + e)).difference(sbox(ep, -prc - ep - 1, ep + c, -ep))
    s = ext_z(prof, 0, W)
    return s


# ------------------------------------------------------------------ 2. charnière imprimée en place
def charniere(p):
    H, n = p["charniere_h"], int(p["noeuds"])
    jr, ja = p["jeu_axe"], p["jeu_noeuds"]
    e = p["pl_e_porte"] + p["jeu_plexi"]
    rh, rax, ep, pr = 5.0, 2.0, 2.0, p["prof_plexi"]
    lame = 2 * ep + e
    z = np.linspace(0, H, n + 1)
    A, B = [], []

    def aile(signe):                                   # aile + mâchoire à plexi, à distance de l'axe (dégagement 0.6)
        x0 = rh + 0.6
        corps = sbox(x0, -lame / 2, x0 + pr + ep + 4, lame / 2)
        corps = corps.difference(sbox(x0 + 4 + ep, -e / 2, x0 + pr + ep + 5, e / 2))
        if signe < 0:
            from shapely import affinity
            corps = affinity.scale(corps, -1, 1, origin=(0, 0))
        return corps

    A.append(ext_z(aile(-1), 0, H)); B.append(ext_z(aile(+1), 0, H))
    for i in range(n):
        z0 = z[i] + (ja / 2 if i > 0 else 0); z1 = z[i + 1] - (ja / 2 if i < n - 1 else 0)
        s = -1 if i % 2 == 0 else 1
        noeud = Point(0, 0).buffer(rh, 64).union(sbox(min(0, s * (rh + 0.7)), -lame / 2, max(0, s * (rh + 0.7)), lame / 2))
        (A if s < 0 else B).append(ext_z(noeud, z0, z1))
    a, b = union(A), union(B)
    b = b - mf.Manifold.cylinder(H + 2, rax + jr, rax + jr, 64).translate((0, 0, -1))
    a = a + mf.Manifold.cylinder(H, rax, rax, 64)
    return a, b


def loquet(p, porte):
    e = (p["pl_e_porte"] if porte else p["pl_e"]) + p["jeu_plexi"]
    d, h = p["aimant_d"] + 0.3, p["aimant_h"] + 0.2
    L, W, Hb = d + 10, d + 6, e + 2 * 2.0 + h + 1.2
    s = cube(0, L, 0, W, 0, Hb)
    s = s - cube(-1, p["prof_plexi"], -1, W + 1, 2.0, 2.0 + e)                 # rainure horizontale : pont de e seulement
    s = s - mf.Manifold.cylinder(h + 1, d / 2, d / 2, 64).translate((L - d / 2 - 3, W / 2, Hb - h))
    return s


# ------------------------------------------------------------------ 3. GoPro
def _doigts(n, xc, zc, y0, base_z, col=0.0):
    """n doigts GoPro (plaques XZ empilées le long de Y), axe le long de Y en (xc, zc)."""
    out, y = [], y0
    for i in range(n):
        prof = Point(xc, zc).buffer(GP_R, 64).union(sbox(xc - GP_R, base_z, xc + GP_R + col, zc))
        out.append(ext_y(prof.difference(goutte(xc, zc, GP_TROU / 2)), y, y + GP_T))
        y += GP_T + GP_GAP
    return union(out)


def gopro_base(p):
    e = p["pl_e"] + p["jeu_plexi"]
    L, W, hb, ep = 18.0, 30.0, p["prof_plexi"] + 3.0, 3.0
    xs = (L - e) / 2
    s = cube(0, L, 0, W, 0, hb) - cube(xs, xs + e, -1, W + 1, -1, p["prof_plexi"])     # rainure ouverte en dessous
    s = s - ext_x(goutte(W / 2, p["prof_plexi"] / 2, 1.7), -1, L + 1)                   # vis M3 de serrage (option)
    span = 3 * GP_T + 2 * GP_GAP
    s = s + _doigts(3, L / 2, hb + GP_R + 1.5, (W - span) / 2, hb - 0.5)
    return s


def gopro_bras(p):
    Lb = p["gopro_bras"]
    span3 = 3 * GP_T + 2 * GP_GAP
    s = _doigts(3, 0, GP_R, 0, 0, col=3.0)
    y2 = GP_T + GP_GAP                                  # 2 doigts : face aux intervalles de la base
    s2 = union([ext_y(Point(Lb, GP_R).buffer(GP_R, 64).union(sbox(Lb - GP_R - 3.0, 0, Lb, GP_R)).difference(goutte(Lb, GP_R, GP_TROU / 2)), yy, yy + GP_T)
                for yy in ((span3 - (2 * GP_T + GP_GAP)) / 2, (span3 - (2 * GP_T + GP_GAP)) / 2 + GP_T + GP_GAP)])
    del y2
    barre = cube(GP_R + 1.0, Lb - GP_R - 1.0, 0, span3, 0, 2 * GP_R - 2)
    return s + s2 + barre


# ------------------------------------------------------------------ 4. filtration
def filtre(p):
    F = int(p["ventilateur"])
    ent, dv = VENTILOS[F]
    fe = p["filtre_e"]
    w, g, led = 2.4, 1.6, 3.0
    C = F + 2 * led                                     # cassette (carrée)
    hc = fe + 2 * g                                     # grille + filtre + grille
    Ci = C + 0.6                                        # logement de la cassette
    O = Ci + 2 * w
    pl, z_led = 3.0, 3.0 + 6.0                          # plaque ventilo, plenum
    Hb = z_led + hc + 0.3
    o0 = -O / 2
    box = cube(o0, -o0, o0, -o0, 0, Hb)
    box = box - cube(-F / 2, F / 2, -F / 2, F / 2, pl, z_led + 0.01)              # plenum (sous l'épaulement)
    box = box - cube(-Ci / 2, Ci / 2, -Ci / 2, Ci / 2, z_led, Hb + 1)              # logement cassette
    box = box - cube(-Ci / 2, Ci / 2, o0 - 1, 0, z_led, Hb + 1)                    # fenêtre côté -Y (pas de pont)
    box = box - mf.Manifold.cylinder(pl + 2, F / 2 - 1, F / 2 - 1, 96).translate((0, 0, -1))
    for sx in (-1, 1):
        for sy in (-1, 1):
            box = box - mf.Manifold.cylinder(pl + 2, dv / 2, dv / 2, 32).translate((sx * ent / 2, sy * ent / 2, -1))
    # bride haute (côté carénage) sur ±X, chanfrein 45° dessous : sans support
    fl, fe_ = 9.0, 3.0
    for sx in (-1, 1):
        x_in, x_out = sx * (O / 2 - 0.5), sx * (O / 2 + fl)
        prof = Polygon([(x_in, Hb - fe_ - fl), (x_out, Hb - fe_), (x_out, Hb), (x_in, Hb)])
        br = ext_y(prof, o0, -o0)
        for yy in (-O / 4, O / 4):
            br = br - mf.Manifold.cylinder(Hb + 2, 1.7, 1.7, 32).translate((sx * (O / 2 + fl / 2), yy, -1))
        box = box + br
    # cassette : bac à grille + couvercle-grille emboîté
    def grille(cx, cy, t):
        pas, nerv = 8.0, 1.6
        g_ = cube(-cx / 2, cx / 2, -cy / 2, cy / 2, 0, t)
        k = int((min(cx, F) - 2) // pas)
        trous = []
        for i in range(k):
            for j in range(k):
                x = -k * pas / 2 + i * pas + nerv / 2; y = -k * pas / 2 + j * pas + nerv / 2
                trous.append(cube(x, x + pas - nerv, y, y + pas - nerv, -1, t + 1))
        return g_ - union(trous)
    bac = grille(C, C, g) + (cube(-C / 2, C / 2, -C / 2, C / 2, 0, hc) - cube(-C / 2 + g, C / 2 - g, -C / 2 + g, C / 2 - g, -1, hc + 1))
    bac = bac + cube(-12, 12, -C / 2 - 8, -C / 2 + 0.5, 0, g + 2)                     # tirette
    ci = C - 2 * g - 0.3
    couv = grille(ci, ci, g)
    info = {"ventilateur": F, "decoupe_filtre_mm": [round(C - 2 * g, 1), round(C - 2 * g, 1), fe],
            "decoupe_plexi_mm": [F, F], "boitier_mm": [round(O + 2 * fl, 1), round(O, 1), round(Hb, 1)],
            "entraxe_bride_mm": [round(O + fl, 1), round(O / 2, 1)]}
    return box, bac, couv, info


# ------------------------------------------------------------------ générateur
DEFAUTS = dict(pl_e=1.0, pl_e_porte=2.0, jeu_plexi=0.25, cadre_e=2.0, jeu_cadre=0.2, prof_plexi=10.0, prof_cadre=10.0,
               largeur_patte=20.0, fixation="pince", disposition="equerre", charniere_h=40.0, noeuds=5, jeu_axe=0.4,
               jeu_noeuds=0.3, aimant_d=10.0, aimant_h=3.0, gopro_bras=40.0, ventilateur=60, filtre_e=8.0,
               cadre_l=355.0, cadre_p=355.0, cadre_h=482.0, recouvrement=8.0)


def carenage_k2(p: dict):
    q = dict(DEFAUTS)
    for k, v in (p or {}).items():
        if v in (None, ""):
            continue
        q[k] = v if k in ("fixation", "disposition") else float(v)
    out = {}
    out["patte_plexi"] = patte(q)
    a, b = charniere(q)
    out["charniere"] = a + b                           # une seule impression, 2 corps libres
    out["loquet_aimant_porte"] = loquet(q, True)
    out["loquet_aimant_cadre"] = loquet(q, False)
    out["gopro_base"] = gopro_base(q)
    out["gopro_bras"] = gopro_bras(q)
    box, bac, couv, fi = filtre(q)
    out["filtre_boitier"], out["filtre_cassette"], out["filtre_grille"] = box, bac, couv
    L, P, H, r = q["cadre_l"], q["cadre_p"], q["cadre_h"], q["recouvrement"]
    plaques = {"cotes (x2, opaque 1 mm)": [P + 2 * r, H + 2 * r], "dos (opaque 1 mm)": [L + 2 * r, H + 2 * r],
               "porte avant (transparente)": [L + 2 * r, H + 2 * r]}
    info = {"version": "1.0", "filtre": fi, "plaques_mm": plaques,
            "quantites": {"patte_plexi": "12 à 16 (3 à 4 par bord)", "charniere": 2, "loquet_aimant_porte": 1, "loquet_aimant_cadre": 1},
            "quincaillerie": [f"2 aimants néodyme d{q['aimant_d']:g} x {q['aimant_h']:g} mm (+ goutte de colle)",
                              "1 vis M5 x 30 + écrou (GoPro, base-bras) ; la caméra garde sa vis",
                              f"Ventilateur PC {fi['ventilateur']} mm + 4 vis ; 4 vis M3 x 12 + écrous pour la bride du filtre",
                              f"Filtre : microfibre ou éponge découpée à {fi['decoupe_filtre_mm'][0]} x {fi['decoupe_filtre_mm'][1]} mm",
                              "PETG conseillé, 4 périmètres sur la charnière"],
            "a_mesurer": ["épaisseur réelle de chaque plexi (pied à coulisse)", "épaisseur du bord du cadre où pincer (cadre_e)",
                          "ouverture intérieure du cadre : largeur, profondeur, hauteur (cadre_l, cadre_p, cadre_h)"]}
    return out, info
