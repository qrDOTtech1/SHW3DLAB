"""Carénage K2 SE v1.1 : v1.0 + REHAUSSE (top hat) pour la chaîne porte-câbles et le tube PTFE.

Rehausse = 4 bandeaux de plexi verticaux + un couvercle en plexi, tenus par :
- rehausse_coin (x4)  : colonne en L posée sur un coin du dessus du cadre ; 2 rainures verticales (bandeaux),
                        un rebord haut qui empêche le couvercle de glisser ; semelle percée M3 (trous d'usine du cadre)
                        ou collée au double-face. Imprimée debout, rainures ouvertes vers le haut : sans support.
- rehausse_eclisse    : pince en U qui tient le bas d'un bandeau sur le bord supérieur du cadre (milieu des grands côtés).
- passe_tube          : passe-cloison pour le tube PTFE à travers le couvercle (bords arrondis : pas de frottement).
"""
from __future__ import annotations

import math

import manifold3d as mf
from shapely.geometry import Polygon, Point, box as sbox

from atelier.projets.carenage_k2 import v1_0
from atelier.projets.carenage_k2.v1_0 import cube, ext_z, ext_y, goutte

DEFAUTS = dict(v1_0.DEFAUTS, rehausse_h=80.0, coin_bras=35.0, ptfe_d=4.0, pl_e_rehausse=1.0)


def coin(q):
    e = q["pl_e_rehausse"] + q["jeu_plexi"]
    el = q["pl_e"] + q["jeu_plexi"]                     # couvercle (plexi opaque ou transparent)
    A, H, ep = q["coin_bras"], q["rehausse_h"], 2.4
    t = ep + e + ep                                     # épaisseur d'un bras
    plan = sbox(0, 0, A, t).union(sbox(0, 0, t, A))     # L : coin extérieur en (0, 0)
    s = ext_z(plan, 0, H + el + 1.5)                    # le rebord dépasse du couvercle
    # rainures verticales des bandeaux (ouvertes en haut et sur le bout du bras, fond à 3 mm du bas)
    s = s - cube(ep + e, A + 1, ep, ep + e, 3.0, H + 10)
    s = s - cube(ep, ep + e, ep + e, A + 1, 3.0, H + 10)
    s = s - cube(ep, ep + e, ep, ep + e, 3.0, H + 10)  # angle commun
    # assise du couvercle : tout l'intérieur du L abaissé à H, rebord extérieur conservé (ep)
    s = s - ext_z(sbox(ep, ep, A + 1, A + 1), H, H + 20)
    # semelle intérieure (sous le couvercle de la rehausse, dans le coin du cadre) : trou M3 + logement d'écrou/insert
    sem = ext_z(sbox(t - 0.5, t - 0.5, t + 14, t + 14), 0, 4.0)
    sem = sem - mf.Manifold.cylinder(10, 1.7, 1.7, 32).translate((t + 7, t + 7, -1))
    sem = sem - mf.Manifold.cylinder(2.6, 3.2, 3.2, 6).translate((t + 7, t + 7, 4.0 - 2.5))   # écrou M3 / insert
    return s + sem


def eclisse(q):
    """U inversé : rainure du bandeau (haut) + rainure du bord du cadre (bas), profil XZ extrudé sur Y."""
    e = q["pl_e_rehausse"] + q["jeu_plexi"]
    c = q["cadre_e"] + q["jeu_cadre"]
    W, ep, pr, prc = q["largeur_patte"], 2.4, q["prof_plexi"], q["prof_cadre"]
    larg = max(e, c) + 2 * ep
    corps = sbox(0, 0, larg, prc + pr + ep)
    prof = corps.difference(sbox((larg - c) / 2, -1, (larg + c) / 2, prc))           # bord du cadre (par dessous)
    prof = prof.difference(sbox((larg - e) / 2, prc + ep, (larg + e) / 2, prc + pr + ep + 1))   # bandeau (par dessus)
    # imprimée couchée : profil dans XY extrudé sur Z (rainures verticales, ouvertes sur le côté)
    return ext_z(prof, 0, W)


def passe_tube(q):
    d = q["ptfe_d"] + 0.5
    el = q["pl_e"] + q["jeu_plexi"]
    R = 9.0
    prof = Polygon([(d / 2, 0), (R + 3, 0), (R + 3, 1.6), (R, 2.4), (R, 2.4)]).union(sbox(d / 2, 0, R - 0.25, 2.4 + el + 2.0))
    prof = prof.union(Polygon([(R - 0.25, 2.4 + el), (R + 0.4, 2.4 + el + 0.4), (R - 0.25, 2.4 + el + 2.0)]))   # cran clipsé
    prof = prof.difference(Point(d / 2, 0).buffer(1.0)).difference(Point(d / 2, 2.4 + el + 2.0).buffer(1.0))     # entrées arrondies
    s = mf.Manifold.revolve(v1_0.section(prof), 96)
    s = s - cube(-0.6, 0.6, -R - 5, 0, 2.4, 10)        # fente : le cran se resserre pour passer le trou
    return s


def carenage_k2(p: dict):
    q = dict(DEFAUTS)
    for k, v in (p or {}).items():
        if v not in (None, ""):
            q[k] = v if k in ("fixation", "disposition") else float(v)
    out, info = v1_0.carenage_k2(q)
    out["rehausse_coin"] = coin(q)
    out["rehausse_eclisse"] = eclisse(q)
    out["passe_tube"] = passe_tube(q)
    L, P, H = q["cadre_l"], q["cadre_p"], q["rehausse_h"]
    ep, e = 2.4, q["pl_e_rehausse"] + q["jeu_plexi"]
    jeu_bout = 0.5
    info["version"] = "1.1"
    info["plaques_mm"].update({
        "rehausse : bandeaux avant + arrière (x2)": [round(L - 2 * ep - 2 * jeu_bout, 1), round(H - 3.0, 1)],
        "rehausse : bandeaux gauche + droite (x2)": [round(P - 2 * ep - 2 * (ep + e) - 2 * jeu_bout, 1), round(H - 3.0, 1)],
        "rehausse : couvercle (x1)": [round(L - 2 * ep - 1.0, 1), round(P - 2 * ep - 1.0, 1)],
        "couvercle : trou du passe-tube": [round(2 * 9.0 + 0.3, 1), "diamètre"]})
    info["quantites"].update({"rehausse_coin": 4, "rehausse_eclisse": "2 à 4 (milieu des grands côtés)", "passe_tube": 1})
    info["quincaillerie"].append("Rehausse : 4 vis M3 x 10 + écrous (trous d'usine du dessus du cadre) ou double-face 3M")
    info["a_mesurer"] += ["dépassement de la chaîne porte-câbles et du tube au-dessus du cadre, plateau en haut (rehausse_h = ce dépassement + 15)",
                          "dimensions extérieures du DESSUS du cadre (cadre_l x cadre_p) et position des trous d'usine"]
    return out, info
