"""Carénage K2 SE v1.2 : v1.1 + COTES RÉELLES du cadre (relevées sur les fichiers communautaires
« Creality K2SE Enclosure » thing:7302940, CC BY-SA, panneaux mesurés au millimètre) :
- panneau latéral 314 x 403.8, 22 trous Ø3.3 sur les trous M3 d'usine (à 5 mm des bords) : le plexi se visse
  directement avec la visserie d'origine, les pattes deviennent un complément (bords sans trou, porte) ;
- façade (porte) 315 x 374 ; dessus du cadre 310.5 x 310.5 (4 trous à 5.6 mm des coins).
Rehausse recalculée sur le dessus réel (310.5) ; hauteur 90 par défaut (le kit communautaire en fait 127).
"""
from __future__ import annotations

from atelier.projets.carenage_k2 import v1_1

COTE_L, COTE_H, DESSUS = 314.0, 403.81, 310.5
FACADE = (315.0, 374.0)
# trous d'usine du panneau latéral (origine : coin bas-gauche du panneau, X = largeur 314, Y = hauteur 403.8), Ø3.3
TROUS_COTE = [(5.0, y) for y in (20.2, 53.7, 139.1, 161.3, 224.9, 350.1, 383.6)] + \
             [(309.0, y) for y in (20.2, 53.7, 139.1, 161.3, 224.9, 350.1, 383.6)] + \
             [(x, 5.0) for x in (20.2, 53.7, 260.3, 293.8)] + [(x, 398.9) for x in (20.2, 53.7, 260.3, 293.8)]
TROUS_DESSUS = [(5.6, 5.6), (5.6, 304.9), (304.9, 5.6), (304.9, 304.9)]

DEFAUTS = dict(v1_1.DEFAUTS, cadre_l=DESSUS, cadre_p=DESSUS, cadre_h=COTE_H, recouvrement=0.0, rehausse_h=90.0)


def carenage_k2(p: dict):
    q = dict(DEFAUTS)
    q.update({k: v for k, v in (p or {}).items() if v not in (None, "")})
    out, info = v1_1.carenage_k2(q)
    pl = info["plaques_mm"]
    for k in [k for k in pl if not k.startswith("rehausse") and not k.startswith("couvercle")]:
        del pl[k]
    pl.update({"côtés gauche + droit (x2, opaque)": [COTE_L, COTE_H],
               "dos (x1, opaque) : même gabarit que les côtés, À VÉRIFIER sur la machine": [COTE_L, COTE_H],
               "porte avant (x1, transparente)": list(FACADE)})
    info["version"] = "1.2"
    info["percages"] = {"côtés : 22 trous Ø3.3 (vis M3 d'usine), origine coin bas-gauche": TROUS_COTE,
                        "dessus du cadre : 4 trous (fixation des coins de rehausse)": TROUS_DESSUS}
    info["source_cotes"] = "thing:7302940 « Creality K2SE Enclosure » (bmwbykrydr, CC BY-SA) : panneaux mesurés"
    info["a_mesurer"] = ["épaisseur réelle des plexis (opaque ~1, transparent 1.5-2)",
                         "vérifier 1 panneau : poser un gabarit papier 314 x 403.8 percé sur le côté, contrôler les 22 trous",
                         "dos : même gabarit que les côtés ? (non confirmé)",
                         "dépassement de la chaîne et du tube au-dessus du cadre, plateau en haut (rehausse_h >= dépassement + 15)"]
    return out, info
