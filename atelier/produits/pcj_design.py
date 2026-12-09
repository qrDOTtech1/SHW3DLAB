"""DESIGNS du porte-cle prenom + jeton : formes globales, bordures, motifs, style du prenom.

Toutes les formes CONTIENNENT la silhouette d'origine (prenom + col + medaillon + bec + patte d'anneau) : la mecanique
du jeton (fourreau, clipsage a 2 niveaux, canal du poussoir, lumiere, fenetre) et le trou d'anneau ne changent pas.
Regles communes, verifiees par tests/test_pcj_design.py sur chaque forme :
  * rien ne depasse l'embouchure (x > bec) pres de l'axe du jeton : il sort et se saisit comme avant ;
  * avec le clip a papier, la zone du clip (flanc -Y, sous le col) garde exactement le contour d'origine : le clip
    s'y ancre et y travaille comme sur le medaillon ;
  * la forme est un seul contour plein, sans trou ni morceau isole, arrondi (aucun angle vif sous 1.5 mm).
Decor (bordure + motif) : GRAVE dans le dessus (0.4 mm, meme couleur, toutes imprimantes) ou en RELIEF de 0.6 mm
pose sur le dessus (couleur 2 : AMS, ou pause de changement de filament a z = E sur une imprimante mono-buse).
Le relief evite toujours les ouvertures du dessus (fenetre, lumiere du bouton, anneau, empreinte du prenom) :
aucune partie ne flotte. Traits >= 0.8 mm (2 cordons de 0.4), morceaux < 0.6 mm2 retires.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely import affinity
from shapely.geometry import MultiPolygon, Point, Polygon, box as sbox
from shapely.ops import unary_union

FORMES = {
    "medaillon": "Médaillon (le prénom dessine le porte-clé)",
    "goutte": "Goutte",
    "plaque": "Plaque militaire",
    "ecusson": "Écusson",
    "hexagone": "Hexagone allongé",
    "coeur": "Cœur (le jeton sort entre les lobes)",
    "etoile": "Étoile autour du jeton",
    "cle": "Clé ancienne",
}
BORDURES = {"aucune": "Aucune", "filet": "Filet", "double": "Double filet", "pointilles": "Pointillés"}
MOTIFS = {"aucun": "Aucun", "points": "Points", "rayures": "Rayures", "etoiles": "Petites étoiles", "vagues": "Vagues",
          "damier": "Damier"}
DECORS = {"grave": "Gravé (même couleur)", "relief": "En relief (2e couleur)"}
STYLES_PRENOM = {"incruste": "Incrusté (pièce à part, 2e couleur)", "relief": "En relief sur le dessus (2e couleur)",
                 "grave": "Gravé (même couleur)"}
GRAVURE = 0.4
RELIEF = 0.6
RELIEF_PRENOM = 0.8
TRAIT_MIN = 0.8
AIRE_MIN = 0.6


@dataclass
class Design:
    forme: str = "medaillon"
    bordure: str = "aucune"
    motif: str = "aucun"
    decor: str = "grave"            # grave | relief
    prenom: str = "incruste"        # incruste | relief | grave

    def propre(self) -> "Design":
        return Design(self.forme if self.forme in FORMES else "medaillon",
                      self.bordure if self.bordure in BORDURES else "aucune",
                      self.motif if self.motif in MOTIFS else "aucun",
                      self.decor if self.decor in DECORS else "grave",
                      self.prenom if self.prenom in STYLES_PRENOM else "incruste")

    @property
    def defaut(self) -> bool:
        return self.propre() == Design()


def catalogue() -> dict:
    return {"formes": FORMES, "bordures": BORDURES, "motifs": MOTIFS, "decors": DECORS, "prenom": STYLES_PRENOM}


def _plein(p):
    gs = p.geoms if isinstance(p, MultiPolygon) else [p]
    return unary_union([Polygon(g.exterior) for g in gs if not g.is_empty])


def _plus_grand(p):
    gs = [g for g in (p.geoms if isinstance(p, MultiPolygon) else [p]) if not g.is_empty]
    return max(gs, key=lambda g: g.area) if gs else p


def _etoile(cx, cy, r1, r2, n=5, rot=0.0):
    pts = []
    for k in range(2 * n):
        r = r1 if k % 2 == 0 else r2
        a = rot + math.pi * k / n
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return Polygon(pts)


def forme_globale(forme: str, P0, Rm: float, R: float, x_bec: float, xa: float, ya: float, W_col: float,
                  clip: bool) -> object:
    """Contour 2D de la piece pour une forme. P0 = silhouette d'origine (toujours contenue)."""
    if forme == "medaillon":
        return P0
    x0, y0, x1, y1 = P0.bounds
    h = y1 - y0
    if forme == "goutte":
        F = unary_union([P0, Point(0, 0).buffer(Rm + 3.0, 96)]).convex_hull
    elif forme == "plaque":
        F = sbox(x0 - 2, y0 - 2, x1 + 2, y1 + 2).buffer(-6, join_style=1).buffer(6, join_style=1, quad_segs=24)
    elif forme == "ecusson":
        ym = y0 - 0.2 * h
        F = Polygon([(x0 - 2, y1 + 2), (x1 + 2, y1 + 2), (x1 + 2, ym), ((x0 + x1) / 2, y0 - 0.45 * h - 4),
                     (x0 - 2, ym)]).buffer(2.5, join_style=1).union(P0.buffer(2.0, join_style=1))
    elif forme == "hexagone":
        a = (h + 4) / 2
        yc = (y0 + y1) / 2
        F = Polygon([(x0 - 2 - a * 0.6, yc), (x0 - 2, y1 + 2), (x1 + 2, y1 + 2), (x1 + 2 + a * 0.6, yc),
                     (x1 + 2, y0 - 2), (x0 - 2, y0 - 2)])
    elif forme == "coeur":
        rl = Rm * 0.78
        lobes = [Point(R * 0.25, s * rl * 0.78).buffer(rl, 96) for s in (-1, 1)]
        pointe = Polygon([(-Rm - 14, 0), (R * 0.25 - rl * 0.3, rl * 1.55), (R * 0.25 - rl * 0.3, -rl * 1.55)])
        F = unary_union(lobes + [pointe, P0])
    elif forme == "etoile":
        F = unary_union([_etoile(0, 0, Rm + 9.0, Rm + 1.2, 5, math.pi / 2), P0])
    elif forme == "cle":
        r = 7.0
        bow = unary_union([Point(xa + dx, ya + dy).buffer(r, 64) for dx, dy in ((-4.5, 0), (2.0, 5.2), (2.0, -5.2))])
        tige = sbox(xa, -h / 2 - 1.5, 0, h / 2 + 1.5).intersection(sbox(x0, y0 - 2, x1, y1 + 2))
        dents = unary_union([sbox(-Rm + k * 3.6, Rm - 1.0, -Rm + k * 3.6 + 2.4, Rm + 3.0 + (k % 2) * 1.6)
                             for k in range(int((Rm + R) / 3.6))])
        F = unary_union([bow, tige, dents, P0])
    else:
        return P0
    F = _plein(F.buffer(0))
    # embouchure : rien au-dela du bec pres de l'axe (le jeton sort et se saisit)
    garde = unary_union([sbox(-1e3, -1e3, x_bec + 1.2, 1e3), sbox(x_bec + 1.2, R + 3.0, 1e3, 1e3),
                         sbox(x_bec + 1.2, -1e3, 1e3, -R - 3.0)])
    F = F.intersection(garde)
    if clip:                                   # zone du clip : le contour d'origine, rien d'autre
        zone = sbox(-36.0, -1e3, 1e3, -W_col / 2)
        F = unary_union([F.difference(zone), P0])
    F = F.buffer(-1.5, join_style=1).buffer(1.5, join_style=1, quad_segs=16)     # arrondis, ni eclat ni pointe fine
    F = unary_union([F, P0])
    return _plein(_plus_grand(F.buffer(0)))


def _anneaux(plan, d_ext, d_int):
    return plan.buffer(-d_ext, join_style=1).difference(plan.buffer(-d_int, join_style=1))


def _grille(zone, pas, fn, decal=True):
    x0, y0, x1, y1 = zone.bounds
    out = []
    j = 0
    y = y0
    while y <= y1 + pas:
        x = x0 + (pas / 2 if decal and j % 2 else 0)
        while x <= x1 + pas:
            out.append(fn(x, y))
            x += pas
        y += pas * (0.866 if decal else 1.0)
        j += 1
    return unary_union(out)


def motif_poly(nom: str, zone):
    if zone.is_empty or nom == "aucun":
        return Polygon()
    x0, y0, x1, y1 = zone.bounds
    if nom == "points":
        m = _grille(zone, 3.0, lambda x, y: Point(x, y).buffer(0.75, 16))
    elif nom == "etoiles":
        m = _grille(zone, 5.2, lambda x, y: _etoile(x, y, 1.9, 0.85, 5, math.pi / 2))
    elif nom == "damier":
        m = _grille(zone, 2.4, lambda x, y: sbox(x, y, x + 1.2, y + 1.2) if (round(x / 2.4) + round(y / 2.4)) % 2 else Polygon(), decal=False)
    elif nom == "rayures":
        L = (x1 - x0) + (y1 - y0) + 10
        bandes = [sbox(-L, k, L, k + 0.9) for k in [v * 2.4 for v in range(int(-L / 2.4), int(L / 2.4))]]
        m = affinity.rotate(affinity.translate(unary_union(bandes), (x0 + x1) / 2, (y0 + y1) / 2), 45,
                            origin=((x0 + x1) / 2, (y0 + y1) / 2))
    elif nom == "vagues":
        from shapely.geometry import LineString
        lignes = []
        y = y0
        while y <= y1:
            pts = [(x, y + 0.9 * math.sin((x - x0) / 1.6)) for x in [x0 + i * 0.4 for i in range(int((x1 - x0) / 0.4) + 2)]]
            lignes.append(LineString(pts).buffer(0.45, cap_style=1))
            y += 2.8
        m = unary_union(lignes)
    else:
        return Polygon()
    return m.intersection(zone)


def _nettoyer(p):
    """Traits >= TRAIT_MIN (ouverture morphologique), morceaux >= AIRE_MIN."""
    if p.is_empty:
        return Polygon()
    p = p.buffer(-TRAIT_MIN / 2 + 0.02, join_style=1).buffer(TRAIT_MIN / 2 - 0.02, join_style=1)
    gs = [g for g in (p.geoms if hasattr(p, "geoms") else [p]) if g.area >= AIRE_MIN]
    return unary_union(gs) if gs else Polygon()


def decor_poly(d: Design, plan, trous, nom_occ):
    """Polygone du decor (bordure + motif) sur le dessus. trous = ouvertures du dessus a eviter ; nom_occ = place
    prise par le prenom (avec sa marge)."""
    morceaux = []
    if d.bordure == "filet":
        morceaux.append(_anneaux(plan, 1.3, 2.1))
    elif d.bordure == "double":
        morceaux += [_anneaux(plan, 1.2, 2.0), _anneaux(plan, 2.9, 3.7)]
    elif d.bordure == "pointilles":
        ligne = plan.buffer(-1.75, join_style=1)
        ext = _plus_grand(ligne).exterior if not ligne.is_empty else None
        if ext is not None:
            n = int(ext.length / 2.6)
            morceaux.append(unary_union([Point(ext.interpolate(k * ext.length / max(n, 1)).coords[0]).buffer(0.7, 16)
                                         for k in range(n)]))
    marge_motif = {"aucune": 2.4, "filet": 3.2, "double": 4.6, "pointilles": 3.2}[d.bordure]
    zone = plan.buffer(-marge_motif, join_style=1).difference(nom_occ)
    morceaux.append(motif_poly(d.motif, zone))
    dec = unary_union([m for m in morceaux if not m.is_empty]) if morceaux else Polygon()
    dec = dec.intersection(plan.buffer(-0.9, join_style=1)).difference(trous).difference(nom_occ)
    return _nettoyer(dec)
