"""Carénage K2 SE v1.3 : v1.2 + CADRE GoPro à clipser (la caméra entre dans un cadre ouvert, comme le « Frame » GoPro)
et une base vissée / collée pour la poser où l'on veut (coin de la rehausse : vue plongeante sur le plateau ;
montant du cadre à côté du plateau : vue de côté).

- gopro_cadre : ceinture autour du boîtier (jeu 0.4), 4 coins à lèvres qui retiennent la caméra (lèvre basse posée
  sur le plateau, lèvre haute en surplomb de 1.6 mm : sans support), grandes fenêtres sur 3 côtés (boutons, trappe
  batterie / USB-C, micros), 2 doigts GoPro sous le cadre (vis M5) : s'accroche au bras / aux bases existants.
- gopro_base_vis : semelle 3 doigts, 2 trous M3 fraisés (trous d'usine du dessus du cadre ou d'un montant) ou adhésif 3M.
"""
from __future__ import annotations

import manifold3d as mf
from shapely.geometry import Polygon, Point, box as sbox

from atelier.projets.carenage_k2 import v1_2
from atelier.projets.carenage_k2.v1_0 import cube, ext_x, goutte, union, _doigts, GP_T, GP_GAP, GP_R, GP_TROU

# boîtiers (L x H x épaisseur, mm) : largeur, hauteur, épaisseur
GOPROS = {"hero9-13": (71.8, 50.8, 33.6), "hero8": (66.3, 48.6, 28.4), "hero5-7": (62.3, 44.9, 33.0)}
DEFAUTS = dict(v1_2.DEFAUTS, gopro="hero9-13", jeu_gopro=0.4)


def cadre_gopro(q):
    L, H, E = GOPROS[q["gopro"]]
    j, w, lev = q["jeu_gopro"], 2.4, 1.6
    Li, Hi = L + 2 * j, H + 2 * j
    Lo, Ho = Li + 2 * w, Hi + 2 * w
    Z = E + 2 * j + 2 * 1.6                              # fond de lèvre 1.6 + caméra + lèvre 1.6
    s = cube(-Lo / 2, Lo / 2, 0, Ho, 0, Z) - cube(-Li / 2, Li / 2, w, w + Hi, -1, Z + 1)
    s = s + (cube(-Lo / 2, Lo / 2, 0, Ho, 0, 1.6) - cube(-Li / 2 + lev, Li / 2 - lev, w + lev, w + Hi - lev, -1, 3))   # lèvre basse
    # lèvre haute : surplomb de 1.6 mm seulement (imprimable sans support)
    zt = Z - 1.6
    haut = cube(-Lo / 2, Lo / 2, 0, Ho, zt, Z) - cube(-Li / 2 + lev, Li / 2 - lev, w + lev, w + Hi - lev, zt - 1, Z + 1)
    s = s + haut
    # fenêtres : milieu de chaque côté ouvert sur toute la hauteur de la caméra (coins de 9 mm conservés)
    c = 9.0
    s = s - cube(-Li / 2 + c, Li / 2 - c, w + Hi - 1, Ho + 1, 1.6 + 0.01, Z + 1)  # côté haut : bouton obturateur
    s = s - cube(-Lo / 2 - 1, -Li / 2 + 1, w + c, w + Hi - c, 1.6 + 0.01, Z + 1)  # côté gauche : trappe batterie / USB-C
    s = s - cube(Li / 2 - 1, Lo / 2 + 1, w + c, w + Hi - c, 1.6 + 0.01, Z + 1)    # côté droit : bouton mode
    # 2 doigts sous le cadre (côté Y = 0), axe le long de X, doigts = plaques YZ empilées en X
    span2 = 2 * GP_T + GP_GAP
    doigts = []
    for x0 in (-span2 / 2, -span2 / 2 + GP_T + GP_GAP):
        prof = Point(-GP_R - 1.0, GP_R).buffer(GP_R, 64).union(sbox(-GP_R - 1.0, 0, 0.5, 2 * GP_R))
        prof = prof.difference(goutte(-GP_R - 1.0, GP_R, GP_TROU / 2))
        doigts.append(ext_x(prof, x0, x0 + GP_T))
    return s + union(doigts)


def base_vis(q):
    span = 3 * GP_T + 2 * GP_GAP
    W, L, e = 30.0, 40.0, 4.0
    s = cube(0, L, 0, W, 0, e)
    for x in (5.5, L - 5.5):                              # trous M3 fraisés (tête 6 mm)
        s = s - mf.Manifold.cylinder(e + 2, 1.7, 1.7, 32).translate((x, W / 2, -1))
        s = s - mf.Manifold.cylinder(1.8, 1.7, 3.3, 32).translate((x, W / 2, e - 1.79))
    return s + _doigts(3, L / 2, e + GP_R + 1.0, (W - span) / 2, e - 0.5)


def carenage_k2(p: dict):
    q = dict(DEFAUTS)
    q.update({k: v for k, v in (p or {}).items() if v not in (None, "")})
    out, info = v1_2.carenage_k2({k: v for k, v in q.items() if k not in ("gopro", "jeu_gopro")})
    q["jeu_gopro"] = float(q["jeu_gopro"])
    out["gopro_cadre"] = cadre_gopro(q)
    out["gopro_base_vis"] = base_vis(q)
    info["version"] = "1.3"
    info["gopro"] = {"modele": q["gopro"], "boitier_mm": GOPROS[q["gopro"]],
                     "montage": "cadre (2 doigts) -> bras (3/2 doigts) -> base (3 doigts) : vis M5 x 20 à chaque articulation",
                     "emplacements": ["coin de la rehausse : base vissée sur un trou d'usine du dessus du cadre, vue plongeante en diagonale",
                                      "montant à côté du plateau : base collée 3M sur le montant, vue de côté (le plateau descend, la tête reste en haut)",
                                      "bord de plexi : base à pince (gopro_base)"]}
    info["quincaillerie"].append("GoPro : 2 vis M5 x 20 + écrous (cadre-bras, bras-base), 2 vis M3 tête fraisée pour la base vissée")
    return out, info
