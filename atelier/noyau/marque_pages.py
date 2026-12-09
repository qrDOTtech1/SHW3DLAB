"""MARQUE-PAGES : une lame fine glissee entre les pages + un ou plusieurs elements EN RELIEF qui depassent du haut du livre.

Repere du dessin : X = le long du haut du livre, Y = vers le haut (y = 0 est le bord superieur des pages, y < 0 est dans le
livre), Z = l'epaisseur. Le marque-page s'imprime A PLAT, face decoree vers le haut, sans support et en une seule piece :
chaque element est un champ de hauteur (bombe, en gradins ou plat) pose sur sa silhouette, donc jamais de surplomb.

    lame      : 0.5 a 0.8 mm, coins arrondis, languette ou fente qui pince la page (option), texte grave / en relief
    elements  : silhouettes dessinees en splines (Catmull-Rom centripete) et en traits a largeur variable
    relief    : profil en quart d'ellipse (distance au bord), lignes de detail gravees, details (yeux...) en creux
                ou en 2e couleur ; l'epaulement des elements au ras de y = 0 pose le marque-page sur les pages
    bicolore  : "hauteur" (changement de filament a l'epaisseur de la lame) ou "details" (2e corps incruste, AMS / CFS)

    from atelier.noyau.marque_pages import marque_page, infos
    maillages = marque_page({"modele": "loch", "format": "roman", "texte": "Steven"})
    maillages[0].metadata["impression"]      # indices d'impression (atelier/impression/indices.py)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import shapely
import trimesh
import manifold3d as mf
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box as sbox
from shapely.ops import unary_union

from atelier.impression.indices import indices
from atelier.noyau.c3d import PLATEAU, section, vers_trimesh

BAS = -8.0            # les dessins se prolongent sous la ligne du livre (unites de dessin) : racine dans la lame
RETRAIT = 1.0         # mm : le haut de la lame est en retrait du bord des pages (elle disparait dans le livre)
BORD_MIN = 0.8        # mm : hauteur du flanc vertical au bord d'un element (jamais de bord tranchant ni fragile)
GRAVURE = 0.6         # mm : largeur d'une ligne gravee (une buse de 0.4 la laisse nette)
PROF_GRAVURE = 0.5    # mm : profondeur des lignes gravees
PROF_DETAIL = 0.6     # mm : profondeur des details (creux, ou incrustation 2e couleur)
FOND_MIN = 0.6        # mm : matiere gardee sous une gravure d'element
EP_MIN = 0.4          # mm : aucune epaisseur imprimee en dessous
FENTE = 1.0           # mm : largeur de la decoupe de la languette / de la fente
H_MINI = 16.0         # mm : hauteur minimale du plus grand element (la lame est elargie s'il le faut)
ECHELLE_GRAVURE = 0.4  # en dessous de cette echelle de dessin, les traits graves seraient plus gros que le dessin : retires

# format du livre -> (largeur, hauteur) en mm : regle la largeur de lame et l'ecartement des elements
FORMATS = {"poche": ("Poche (11 x 18 cm)", 110.0, 178.0), "roman": ("Roman (13,5 x 21 cm)", 135.0, 210.0),
           "grand": ("Grand format (15,5 x 24 cm)", 155.0, 240.0), "album": ("BD / album (22 x 29 cm)", 220.0, 290.0)}

# proprietes mecaniques TYPIQUES des fiches fabricants (piece imprimee a plat, effort dans le plan des couches).
# Ce ne sont pas des mesures faites sur nos bobines : ordre de grandeur pour dimensionner la lame.
MECA = {"PLA": {"E": 3500.0, "limite": 55.0}, "PLA+": {"E": 3000.0, "limite": 50.0},
        "PETG": {"E": 2100.0, "limite": 48.0}, "ABS": {"E": 2200.0, "limite": 40.0}, "TPU": {"E": 60.0, "limite": 30.0}}
POISSON = 0.35
RAYON_PAGE = 40.0     # mm : hypothese de courbure d'une page pres de la reliure, livre ouvert (non mesuree)


# ================================================================== outils de dessin
def _courbe(pts, ferme=False, pas=0.4):
    """Spline de Catmull-Rom CENTRIPETE passant par les points (pas de boucle ni de depassement parasite).
    Renvoie (polyligne dense Nx2, indices des points de controle dans la polyligne)."""
    P = np.asarray(pts, float)
    n = len(P)
    Q = np.vstack([P[-1], P, P[0], P[1]]) if ferme else np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]])
    out, idx = [], []
    for i in range(n if ferme else n - 1):
        p0, p1, p2, p3 = Q[i:i + 4]
        t0 = 0.0
        t1 = t0 + max(np.linalg.norm(p1 - p0), 1e-6) ** 0.5
        t2 = t1 + max(np.linalg.norm(p2 - p1), 1e-6) ** 0.5
        t3 = t2 + max(np.linalg.norm(p3 - p2), 1e-6) ** 0.5
        k = max(2, int(math.ceil(np.linalg.norm(p2 - p1) / pas)))
        t = np.linspace(t1, t2, k, endpoint=False)[:, None]
        a1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
        a2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
        a3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
        b1 = (t2 - t) / (t2 - t0) * a1 + (t - t0) / (t2 - t0) * a2
        b2 = (t3 - t) / (t3 - t1) * a2 + (t - t1) / (t3 - t1) * a3
        idx.append(sum(len(o) for o in out))
        out.append((t2 - t) / (t2 - t1) * b1 + (t - t1) / (t2 - t1) * b2)
    C = np.vstack(out)
    if not ferme:
        idx.append(len(C))
        C = np.vstack([C, P[-1]])
    return C, np.asarray(idx)


def _forme(pts, ferme=False):
    """Contour lisse -> polygone. ferme=False : la courbe va d'un bout a l'autre et se referme en ligne droite
    (les deux bouts sont sous la ligne du livre)."""
    return Polygon(_courbe(pts, ferme)[0]).buffer(0)


def _disque(x, y, r):
    return Point(x, y).buffer(r, 24)


def _ellipse(x, y, rx, ry, angle=0.0):
    return affinity.translate(affinity.rotate(affinity.scale(Point(0, 0).buffer(1.0, 24), rx, ry), angle), x, y)


def _capsule(a, b, r):
    return LineString([a, b]).buffer(r, 16)


class Trait:
    """Trait a largeur variable le long d'une spline (cou, queue, tentacule, bras...) : enveloppe de disques.
    `en(u)` donne le point, la tangente, la normale gauche et la largeur a la fraction u de la longueur."""

    def __init__(self, pts, largeurs, pas=0.5):
        from scipy.interpolate import PchipInterpolator
        self.C, idx = _courbe(pts, pas=pas)
        self.s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(self.C, axis=0), axis=1))]
        self.w = PchipInterpolator(self.s[idx], np.asarray(largeurs, float))(self.s)
        a = np.linspace(0, 2 * math.pi, 28, endpoint=False)
        cercles = self.C[:, None, :] + (self.w / 2)[:, None, None] * np.c_[np.cos(a), np.sin(a)][None]
        paires = np.concatenate([cercles[:-1], cercles[1:]], axis=1)
        self.poly = unary_union(shapely.convex_hull(shapely.multipoints(paires))).buffer(0)

    def en(self, u):
        s = float(np.clip(u, 0, 1)) * self.s[-1]
        i = int(np.clip(np.searchsorted(self.s, s), 1, len(self.s) - 1))
        f = (s - self.s[i - 1]) / max(self.s[i] - self.s[i - 1], 1e-9)
        c = self.C[i - 1] + f * (self.C[i] - self.C[i - 1])
        j0, j1 = max(i - 3, 0), min(i + 2, len(self.C) - 1)
        t = self.C[j1] - self.C[j0]
        t = t / max(np.linalg.norm(t), 1e-9)
        return c, t, np.array([-t[1], t[0]]), float(self.w[i - 1] + f * (self.w[i] - self.w[i - 1]))


@dataclass
class Element:
    """Un morceau qui depasse du livre : silhouette (prolongee sous y = 0), hauteur relative, gravures, details."""
    nom: str
    poly: object
    k: float = 1.0                                    # fraction du relief demande
    gravures: list = field(default_factory=list)      # [(polyligne Nx2, largeur en mm reels)]
    details: list = field(default_factory=list)       # polygones : creux, ou 2e couleur en bicolore "details"

    def place(self, dx=0.0, miroir=False, echelle=1.0):
        def T(g):
            g = affinity.scale(g, -echelle if miroir else echelle, echelle, origin=(0, 0))
            return affinity.translate(g, dx, 0)

        def L(c):
            c = np.asarray(c, float) * echelle
            if miroir:
                c = c * [-1, 1]
            return c + [dx, 0]
        return Element(self.nom, T(self.poly), self.k, [(L(c), w) for c, w in self.gravures], [T(d) for d in self.details])


def _ligne(pts, lisse=True):
    return _courbe(pts, pas=0.3)[0] if lisse and len(pts) > 2 else np.asarray(pts, float)


# ================================================================== les modeles (unites de dessin, y = 0 = haut du livre)
def _loch(Wr, nombre):
    """Monstre du loch : tete et long cou a gauche, une ou deux bosses, queue a droite. Il nage vers la gauche."""
    cou = Trait([(3.5, BAS), (2.6, 0), (1.2, 12), (2.4, 26), (3.4, 39), (0.5, 50), (-7.5, 56.6), (-16.5, 55.6), (-23.5, 51.6)],
                [16.0, 14.0, 10.6, 9.2, 8.8, 9.6, 11.2, 10.0, 6.4])
    g = []
    for u in np.linspace(0.13, 0.60, 8):                            # ventre annele : traits courts sur l'avant du cou
        c, t, n, w = cou.en(u)
        g.append((np.array([c + n * (w / 2 + 0.4) - t * 0.9, c + n * (0.20 * w), c + n * (0.02 * w) + t * 0.5]), GRAVURE))
    g.append((_ligne([(-26.4, 50.9), (-22.0, 50.6), (-18.3, 51.9), (-16.6, 53.3)]), GRAVURE))        # sourire
    tete = Element("cou", cou.poly, 1.0, g, [_disque(-11.6, 58.3, 1.45)])
    xg, xd = cou.poly.bounds[0], cou.poly.bounds[2]

    queue = Trait([(-4.5, BAS), (-3.4, 0), (-0.4, 8), (4.6, 16), (10.8, 22.2), (17.6, 25.6)], [13.5, 12.0, 8.8, 5.8, 3.8, 2.6])
    gq = []
    for u in (0.36, 0.50, 0.63, 0.75):                              # chevrons, comme des ecailles
        c, t, n, w = queue.en(u)
        gq.append((np.array([c + n * 0.33 * w - t * 0.24 * w, c + t * 0.30 * w, c - n * 0.33 * w - t * 0.24 * w]), GRAVURE))
    fin = Element("queue", queue.poly, 0.85, gq)
    qg, qd = queue.poly.bounds[0], queue.poly.bounds[2]

    bosse = _forme([(-21, BAS), (-20.6, 0), (-17, 5.0), (-9.5, 9.6), (0, 11.8), (9, 10.4), (16, 6.2), (20.4, 0.4), (21, BAS)])
    gb = [(_ligne([(-9.5, 4.6), (-3.5, 6.9), (3.5, 7.2), (9.5, 5.6)]), GRAVURE),
          (_ligne([(-5.0, 2.2), (0.0, 3.4), (5.5, 2.6)]), GRAVURE)]
    kb = [1.0] if nombre < 2 else [1.0, 0.72]
    larg = [42.0 * k for k in kb]
    jeu = 3.0
    wmin = 2 + (xd - xg) + (qd - qg) + sum(larg) + jeu * (len(kb) + 1)
    if Wr is None:
        return wmin
    x0 = -Wr / 2 + 1 - xg
    x1 = Wr / 2 - 1 - qd
    libre = (x1 + qg) - (x0 + xd) - sum(larg)
    e = libre / (len(kb) + 1)
    out, x = [tete.place(x0)], x0 + xd
    for k, l in zip(kb, larg):
        x += e + l / 2
        out.append(Element("bosse", bosse, 0.95 if k == 1.0 else 0.8, gb).place(x, echelle=k))
        x += l / 2
    return out + [fin.place(x1)]


def _lampe(Wr, nombre):
    """Lampe de bureau articulee (dessin original) : socle pose sur le livre, deux bras, abat-jour penche vers la page."""
    socle = Polygon([(-16, BAS), (16, BAS), (16, 1.6), (10.5, 6.2), (-10.5, 6.2), (-16, 1.6)]).buffer(-1.6, 16).buffer(1.6, 16)
    pied, coude, tete = (-3.5, 8.0), (11.5, 33.5), (-6.5, 55.0)
    ang = math.radians(-128.0)                                   # direction du faisceau : vers le bas, cote page
    d = np.array([math.cos(ang), math.sin(ang)])
    n = np.array([-d[1], d[0]])
    A = np.array(tete) + d * 2.0
    P = lambda a, b: tuple(A + d * a + n * b)
    cone = _forme([P(1, -4.6), P(6.5, -6.6), P(12.5, -10.4), P(18.5, -14.2), P(18.5, 14.2), P(12.5, 10.4), P(6.5, 6.6), P(1, 4.6)])
    calotte = _capsule(P(-3.6, 0), P(2.0, 0), 4.9)
    abat = unary_union([cone, calotte]).buffer(0.6, 12).buffer(-0.6, 12)
    amp = _disque(*P(16.6, 0), 7.0)
    bord = np.array([P(15.6, -11.9), P(15.6, 11.9)])
    bras1, bras2 = _capsule(pied, coude, 3.2), _capsule(coude, tete, 3.2)
    out = [Element("socle", socle, 0.8, [(np.array([(-12.2, 3.2), (12.2, 3.2)]), GRAVURE)]),
           Element("bras bas", bras1, 0.62, [(np.array([np.array(pied) + (np.array(coude) - pied) * 0.2, np.array(pied) + (np.array(coude) - pied) * 0.8]), GRAVURE)]),
           Element("bras haut", bras2, 0.62, [(np.array([np.array(coude) + (np.array(tete) - coude) * 0.2, np.array(coude) + (np.array(tete) - coude) * 0.8]), GRAVURE)]),
           Element("rotule pied", _disque(*pied, 4.4), 0.9, [], [_disque(*pied, 1.3)]),
           Element("rotule coude", _disque(*coude, 4.7), 0.95, [], [_disque(*coude, 1.4)]),
           Element("ampoule", amp, 0.72, [], [amp.difference(abat.buffer(0.5))]),
           Element("abat-jour", abat, 1.0, [(bord, GRAVURE), (np.array([P(1.6, -4.2), P(1.6, 4.2)]), GRAVURE)], [_disque(*tete, 1.3)])]
    tout = unary_union([e.poly for e in out])
    wmin = 34.0
    if Wr is None:
        return wmin
    dx = -(tout.bounds[0] + tout.bounds[2]) / 2                  # lampe centree sur la lame
    dx = float(np.clip(dx, -Wr / 2 + 17, Wr / 2 - 17)) if Wr >= 34 else 0.0
    return [e.place(dx) for e in out]


def _requin(Wr, nombre):
    """Aileron de requin qui fend le haut du livre, suivi de la pointe de la nageoire caudale."""
    ail = _forme([(-23, BAS), (-21.5, 0), (-14.5, 13), (-5.5, 27), (3.5, 38), (10.2, 44.6), (12.6, 45.3), (13.2, 42.5),
                  (11.4, 33), (10.6, 22), (12.4, 11.5), (16.2, 4), (19.2, 0), (20, BAS)])
    ga = [(_ligne([(9.2, 38.5), (7.6, 29), (7.2, 19), (9.4, 8.5), (12.6, 3.0)]), GRAVURE),
          (_ligne([(4.6, 30.5), (2.6, 21), (2.8, 11.5), (5.6, 3.6)]), GRAVURE),
          (_ligne([(-1.2, 22.5), (-2.4, 13.5), (-1.2, 5.0)]), GRAVURE)]
    cau = _forme([(-7.5, BAS), (-6.8, 0), (-2.4, 9), (3.8, 17.2), (9.6, 23.4), (11.4, 24.2), (11.6, 21.6), (8.8, 14),
                  (6.6, 6), (7.0, 0), (7.6, BAS)])
    gc = [(_ligne([(8.0, 19.5), (5.2, 12), (3.4, 4.5)]), GRAVURE)]
    a, c = Element("aileron", ail, 1.0, ga), Element("caudale", cau, 0.75, gc)
    wa, wc = ail.bounds, cau.bounds
    wmin = 2 + (wa[2] - wa[0]) + (wc[2] - wc[0]) + 6
    if Wr is None:
        return wmin
    libre = Wr - wmin
    return [a.place(-Wr / 2 + 1 - wa[0] + libre * 0.22), c.place(Wr / 2 - 1 - wc[2])]


def _tentacule(h, sens):
    """Un tentacule : tige en S puis crosse enroulee (0.85 tour), ventouses du cote interieur."""
    r0, r1 = 0.20 * h, 0.085 * h
    E = np.array([0.03 * h, 0.58 * h])
    pts = [(0, BAS), (0, 0), (-0.055 * h, 0.20 * h), (-0.015 * h, 0.40 * h), tuple(E)]
    cc = E + [r0, 0]
    tours = np.linspace(0, 1, 13)[1:]
    for u in tours:
        a = math.pi - u * 1.7 * math.pi
        r = r0 + (r1 - r0) * u
        pts.append(tuple(cc + r * np.array([math.cos(a), math.sin(a)])))
    wb = 6.0 + 0.11 * h
    larg = [wb * 1.12, wb, wb * 0.86, wb * 0.72, wb * 0.60] + list(np.linspace(wb * 0.56, 2.7, len(tours)))
    tr = Trait(pts, larg)
    det, u = [], 0.10
    while u < 0.97:                                               # ventouses : disques de plus en plus petits
        c, t, n, w = tr.en(u)
        r = 0.17 * w
        det.append(_disque(*(c - n * 0.20 * w), r))
        u += (2 * r + 0.9) / tr.s[-1]
    return Element("tentacule", tr.poly, 1.0, [], det).place(0, miroir=sens < 0)


def _pieuvre(Wr, nombre):
    """Tentacules de pieuvre qui sortent du livre en s'enroulant, de hauteurs et de sens varies."""
    n = int(np.clip(nombre, 2, 5))
    haut = {2: [50, 38], 3: [42, 50, 36], 4: [38, 50, 34, 44], 5: [36, 46, 50, 34, 42]}[n]
    sens = {2: [-1, 1], 3: [-1, 1, 1], 4: [-1, -1, 1, 1], 5: [-1, -1, 1, -1, 1]}[n]
    ts = [_tentacule(h, s) for h, s in zip(haut, sens)]
    larg = [t.poly.bounds[2] - t.poly.bounds[0] for t in ts]
    wmin = 2 + sum(larg) + 2.5 * (n - 1)
    if Wr is None:
        return wmin
    e = (Wr - 2 - sum(larg)) / (n - 1)
    out, x = [], -Wr / 2 + 1
    for t, l in zip(ts, larg):
        out.append(t.place(x - t.poly.bounds[0]))
        x += l + e
    return out


def _chat(Wr, nombre):
    """Chat curieux : la tete (oreilles, grands yeux) et les deux pattes passent par-dessus le bord du livre."""
    demi = [(21.0, BAS), (21.6, 0), (22.6, 8), (21.6, 16.5), (19.6, 24.5), (18.2, 32.5), (16.7, 38.8), (15.5, 40.0), (14.1, 39.2),
            (11.0, 33.6), (7.4, 28.9), (3.6, 26.9)]
    pts = demi + [(0, 26.5)] + [(-x, y) for x, y in demi[::-1]]
    tete = _forme(pts)
    yeux, g = [], []
    for sx in (-1, 1):
        oeil = _ellipse(sx * 9.8, 15.2, 5.0, 5.6)
        yeux.append(oeil.difference(_ellipse(sx * 9.8, 15.2, 1.7, 4.2)))
        yeux.append(Polygon([(sx * 15.4, 35.6), (sx * 17.2, 27.2), (sx * 11.6, 30.8)]).buffer(-0.5).buffer(0.5, 8))   # creux de l'oreille
        for k, dy in enumerate((2.6, 0.2, -2.2)):                                                  # moustaches
            g.append((np.array([(sx * 12.8, 6.4 + dy * 0.35), (sx * 20.8, 6.9 + dy * 1.3)]), GRAVURE))
        g.append((_ligne([(0, 6.1), (sx * 0.9, 3.6), (sx * 3.0, 2.5), (sx * 5.0, 3.5), (sx * 5.7, 5.0)]), GRAVURE))   # babines
    nez = Polygon([(-2.4, 9.6), (2.4, 9.6), (0, 6.9)]).buffer(0.7, 8)
    t = Element("tete", tete, 1.0, g, yeux + [nez])
    patte = _forme([(-6.6, BAS), (-6.9, 0), (-6.5, 5.2), (-3.7, 8.6), (0, 9.2), (3.7, 8.6), (6.5, 5.2), (6.9, 0), (6.6, BAS)])
    gp = [(np.array([(-2.3, 4.6), (-2.3, 8.4)]), GRAVURE), (np.array([(2.3, 4.6), (2.3, 8.4)]), GRAVURE)]
    p = Element("patte", patte, 0.7, gp)
    wmin = 2 + 45.2 + 2 * (13.8 + 2.5)
    if Wr is None:
        return wmin
    xp = min(22.6 + 2.5 + 6.9 + (Wr - wmin) * 0.25, Wr / 2 - 1 - 6.9)
    return [p.place(-xp), t, p.place(xp)]


def _escargot(Wr, nombre):
    """Escargot en promenade sur la tranche : corps, coquille en spirale, deux antennes avec leurs yeux."""
    corps = _forme([(-27, BAS), (-27.8, 0), (-27.6, 6), (-25.5, 11.5), (-21.5, 13.6), (-17.2, 11.4), (-13.5, 7.6), (-6, 6.2),
                    (8, 6.0), (20, 5.6), (27, 4.0), (32.5, 1.6), (35.5, 0), (36, BAS)])
    gc = [(_ligne([(-25.6, 5.6), (-23.2, 4.4), (-20.6, 5.2)]), GRAVURE)]                                   # sourire
    for x in (-10, -3, 4, 11, 18, 25):
        gc.append((np.array([(x, 0.8), (x + 1.6, 3.2)]), GRAVURE))                                        # plis du pied
    cx, cy, R = 6.5, 19.5, 16.0
    coq = _disque(cx, cy, R)
    a = np.linspace(0.0, 2.35 * 2 * math.pi, 260)
    r = 1.6 + (R - 3.2 - 1.6) * a / a[-1]
    a0 = math.radians(-100.0)                                      # la spirale finit vers l'ouverture, en bas
    spi = np.c_[cx + r * np.cos(a0 - a[-1] + a), cy + r * np.sin(a0 - a[-1] + a)]
    ant = []
    for (bx, by), (hx, hy), k in (((-24.6, 11.0), (-30.5, 29.5), 0.9), ((-20.4, 11.6), (-19.6, 31.5), 0.9)):
        tr = Trait([(bx, by - 3), (bx + (hx - bx) * 0.45, by + (hy - by) * 0.5 - 0.6), (hx, hy)], [3.8, 3.4, 3.4])
        ant.append(Element("antenne", unary_union([tr.poly, _disque(hx, hy, 3.7)]), k, [], [_disque(hx - 0.5, hy + 0.3, 1.5)]))
    out = [Element("corps", corps, 0.62, gc), Element("coquille", coq, 1.0, [(spi, GRAVURE)])] + ant
    tout = unary_union([e.poly for e in out])
    wmin = 2 + tout.bounds[2] - tout.bounds[0]
    if Wr is None:
        return wmin
    dx = -(tout.bounds[0] + tout.bounds[2]) / 2
    return [e.place(dx) for e in out]


def _periscope(Wr, nombre):
    """Periscope de sous-marin qui surveille la page, avec ses deux vaguelettes."""
    tube = Trait([(0, BAS), (0, 0), (0, 20), (0, 36), (-1.6, 42.5), (-6.2, 46.6), (-12.5, 48.0), (-17.5, 48.0)],
                 [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0])
    corps = tube.poly.intersection(sbox(-17.5, BAS - 1, 20, 60))
    bride = sbox(-21.2, 41.6, -16.6, 54.4).buffer(-1.0, 8).buffer(1.0, 8)
    bagues = [sbox(-6.3, y, 6.3, y + 3.4).buffer(-0.8, 8).buffer(0.8, 8) for y in (9.0, 27.0)]
    verre = sbox(-22.0, 43.6, -20.2, 52.4).buffer(-0.5, 8).buffer(0.5, 8)
    out = [Element("tube", corps, 0.85, [(np.array([(-2.6, 13.5), (-2.6, 26.0)]), GRAVURE), (np.array([(-2.6, 31.5), (-2.6, 37.5)]), GRAVURE)]),
           Element("bride", bride, 1.0, [], []),
           Element("verre", verre, 0.62, [], [verre.buffer(-0.01)])]
    out += [Element("bague", b, 1.0, [(np.array([(-4.4, b.centroid.y), (4.4, b.centroid.y)]), GRAVURE)]) for b in bagues]
    oculaire = _disque(-21.6, 48.0, 4.2)                              # lentille ronde bien visible au bout
    out.append(Element("oculaire", oculaire, 1.0, [(np.array([(-21.6 + 2.6 * math.cos(t), 48.0 + 2.6 * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 40)]), GRAVURE)], []))
    tout = unary_union([e.poly for e in out])
    if Wr is not None:                                                 # ligne d'eau continue sur toute la largeur de la lame
        L = Wr / 2 - 1.0
        xs = np.linspace(-L, L, 80)
        crete = [(float(x), 2.6 + 1.3 * math.sin(x / 3.2)) for x in xs]
        eau = _forme([(-L, BAS)] + [(-L, 0)] + crete + [(L, 0), (L, BAS)])
        gv = [(_ligne([(float(x), 1.2 + 0.8 * math.sin(x / 3.2 + 1.0)) for x in np.linspace(-L + 2, L - 2, 60)]), GRAVURE)]
        out.append(Element("eau", eau, 0.5, gv).place((tout.bounds[0] + tout.bounds[2]) / 2))
    wmin = 2 + tout.bounds[2] - tout.bounds[0]
    if Wr is None:
        return wmin
    dx = -(tout.bounds[0] + tout.bounds[2]) / 2
    return [e.place(dx) for e in out]


def _main(Wr, nombre):
    """Main qui sort du livre, doigts ecartes (version zombie gentille)."""
    paume = unary_union([Trait([(0.5, BAS), (0.3, 0), (0, 9)], [17.0, 16.4, 17.4]).poly,
                         _forme([(-11.2, 10), (-12.4, 18), (-11.6, 26), (-8.4, 31.6), (-2, 33.6), (5, 32.8), (9.8, 29.4), (11.8, 23.5),
                                 (11.6, 16), (9.4, 9)], ferme=True)]).buffer(1.5, 12).buffer(-1.5, 12)
    gp = [(_ligne([(-7.5, 24.5), (-2.5, 21.0), (4.5, 21.6), (8.6, 24.2)]), GRAVURE),
          (_ligne([(-5.5, 17.6), (0.5, 15.4), (6.4, 16.6)]), GRAVURE)]
    doigts = [("index", [(-7.6, 28), (-9.2, 40), (-10.6, 48), (-11.0, 53.5)], [5.8, 5.4, 5.0, 4.6]),
              ("majeur", [(-1.8, 30), (-2.2, 43), (-2.0, 52.5), (-1.2, 59.2)], [6.0, 5.6, 5.2, 4.8]),
              ("annulaire", [(4.2, 29.5), (5.6, 41), (7.2, 49.5), (8.6, 55.0)], [5.8, 5.4, 5.0, 4.6]),
              ("auriculaire", [(9.0, 25.5), (11.8, 34), (14.6, 40.5), (17.0, 45.0)], [5.0, 4.6, 4.3, 4.0]),
              ("pouce", [(-8.6, 15.5), (-14.6, 21.5), (-18.6, 28.5), (-20.4, 35.5)], [7.0, 6.4, 5.8, 5.2])]
    out = [Element("paume", paume, 1.0, gp)]
    for nom, pts, larg in doigts:
        tr = Trait(pts, larg)
        g = []
        for u in (0.40, 0.68):                                       # plis des phalanges
            c, t, n, w = tr.en(u)
            g.append((np.array([c - n * 0.30 * w, c + n * 0.30 * w]), GRAVURE))
        c, t, n, w = tr.en(0.93)
        ongle = _ellipse(c[0], c[1], 0.28 * w, 0.36 * w, math.degrees(math.atan2(t[1], t[0])) - 90)
        out.append(Element(nom, tr.poly, 0.74 if nom != "pouce" else 0.8, g, [ongle]))
    tout = unary_union([e.poly for e in out])
    wmin = 22.0
    if Wr is None:
        return wmin
    return out


MODELES = {
    # cle : nom, dessin, part de la largeur du livre prise par la lame, hauteur qui depasse par defaut (mm), reglage "nombre"
    "loch": {"nom": "Monstre du loch", "dessin": _loch, "part": 0.86, "depasse": 52.0, "nombre": ("Bosses", 1, 2, 1)},
    "lampe": {"nom": "Lampe de bureau articulée", "dessin": _lampe, "part": 0.46, "depasse": 58.0, "nombre": None},
    "requin": {"nom": "Aileron de requin", "dessin": _requin, "part": 0.72, "depasse": 42.0, "nombre": None},
    "pieuvre": {"nom": "Tentacules de pieuvre", "dessin": _pieuvre, "part": 0.80, "depasse": 40.0, "nombre": ("Tentacules", 2, 5, 3)},
    "chat": {"nom": "Chat curieux", "dessin": _chat, "part": 0.64, "depasse": 36.0, "nombre": None},
    "escargot": {"nom": "Escargot", "dessin": _escargot, "part": 0.52, "depasse": 34.0, "nombre": None},
    "periscope": {"nom": "Périscope", "dessin": _periscope, "part": 0.40, "depasse": 50.0, "nombre": None},
    "main": {"nom": "Main qui sort du livre", "dessin": _main, "part": 0.42, "depasse": 52.0, "nombre": None},
}
STYLES = {"bombe": "Bombé (arrondi doux)", "gradins": "En gradins (courbes de niveau)", "plat": "Plat (silhouette épaisse)"}
PINCES = {"aucune": "Lame simple", "languette": "Languette qui pince la page", "fente": "Fente (deux pattes à cheval sur la page)"}
BICOLORE = {"aucun": "Une seule couleur", "hauteur": "Changement de couleur à la hauteur de la lame",
            "details": "Détails séparés en couleur 2 (AMS / CFS)"}


# ================================================================== reglages
def _f(p, k, d, mini, maxi):
    try:
        v = float(p.get(k, d))
    except (TypeError, ValueError):
        raise ValueError(f"reglage « {k} » : nombre attendu")
    if not math.isfinite(v):
        raise ValueError(f"reglage « {k} » : nombre attendu")
    return float(np.clip(v, mini, maxi))


def reglages(p: dict) -> dict:
    """Complete et borne les reglages (valeurs par defaut selon le modele et le format du livre)."""
    p = dict(p or {})
    modele = str(p.get("modele", "loch"))
    if modele not in MODELES:
        raise ValueError(f"modele de marque-page inconnu : {modele} (connus : {', '.join(MODELES)})")
    M = MODELES[modele]
    fmt = str(p.get("format", "roman"))
    if fmt not in FORMATS:
        raise ValueError(f"format de livre inconnu : {fmt}")
    _, lw, lh = FORMATS[fmt]
    for k, dico, d in (("style", STYLES, "bombe"), ("pince", PINCES, "aucune"), ("bicolore", BICOLORE, "aucun")):
        if str(p.get(k, d)) not in dico:
            raise ValueError(f"reglage « {k} » inconnu : {p.get(k)} (connus : {', '.join(dico)})")
    if str(p.get("texte_style", "grave")) not in ("grave", "relief"):
        raise ValueError("texte_style : grave ou relief")
    matiere = str(p.get("matiere", "PLA"))
    if matiere not in MECA:
        raise ValueError(f"matiere inconnue : {matiere}")
    e = round(_f(p, "epaisseur", 0.6, 0.5, 1.0), 1)                # au dixieme : toujours un nombre entier de couches
    q = {"modele": modele, "format": fmt, "style": str(p.get("style", "bombe")), "pince": str(p.get("pince", "aucune")),
         "bicolore": str(p.get("bicolore", "aucun")), "matiere": matiere, "epaisseur": e,
         "largeur": _f(p, "largeur", round(M["part"] * lw), 20, 200),
         "longueur": _f(p, "longueur", round(float(np.clip(0.55 * lh, 80, 130))), 50, 180),
         "depasse": _f(p, "depasse", M["depasse"], 20, 95),
         "relief": _f(p, "relief", 3.0, 1.2, 6.0),
         "coins": _f(p, "coins", 8.0, 1.0, 60.0),
         "nombre": int(round(_f(p, "nombre", M["nombre"][3], M["nombre"][1], M["nombre"][2]))) if M["nombre"] else 0,
         "texte": str(p.get("texte", "") or "").strip()[:40], "police": str(p.get("police", "bebas")),
         "texte_style": str(p.get("texte_style", "grave")), "texte_taille": _f(p, "texte_taille", 9.0, 3.0, 20.0),
         "apercu": bool(p.get("apercu", False))}
    q["relief"] = max(q["relief"], e + 0.6)
    if p.get("depasse") in (None, ""):          # hauteur non demandee : la plus grande que la largeur de lame permet
        possible = q["largeur"] / M["dessin"](None, q["nombre"]) * _href(modele, q["nombre"])
        q["depasse"] = float(np.clip(math.floor(possible), 20, q["depasse"]))
    return q


def defauts(modele="loch", fmt="roman") -> dict:
    """Reglages par defaut d'un modele pour un format de livre (l'interface s'en sert pour regler ses curseurs)."""
    return {k: v for k, v in reglages({"modele": modele, "format": fmt}).items() if k != "apercu"}


# ================================================================== mecanique de la lame
def contrainte_flexion(epaisseur, rayon=RAYON_PAGE, matiere="PLA") -> dict:
    """Lame mince courbee au rayon `rayon` (elle suit la page quand on ouvre le livre) : flexion cylindrique d'une plaque,
    sigma = E.t / (2.rho.(1 - nu^2)). Renvoie la contrainte, la marge par rapport a la limite elastique typique et le rayon
    de courbure le plus serre conseille (coefficient de securite 2)."""
    m = MECA[matiere]
    sigma = m["E"] * epaisseur / (2.0 * rayon * (1 - POISSON ** 2))
    r_min = m["E"] * epaisseur / (2.0 * (m["limite"] / 2.0) * (1 - POISSON ** 2))
    return {"matiere": matiere, "epaisseur_mm": epaisseur, "rayon_mm": rayon, "contrainte_mpa": round(sigma, 1),
            "limite_mpa": m["limite"], "securite": round(m["limite"] / sigma, 2), "rayon_mini_mm": round(r_min, 1),
            "allongement_pct": round(100 * epaisseur / (2 * rayon), 2)}


def contrainte_languette(epaisseur, longueur, fleche, matiere="PLA") -> dict:
    """Languette = poutre encastree de longueur `longueur` dont le bout se souleve de `fleche` pour laisser passer la page :
    sigma = 3.E.t.f / (2.L^2) a l'encastrement."""
    m = MECA[matiere]
    sigma = 3.0 * m["E"] * epaisseur * fleche / (2.0 * longueur ** 2)
    return {"longueur_mm": round(longueur, 1), "fleche_mm": round(fleche, 2), "contrainte_mpa": round(sigma, 2),
            "securite": round(m["limite"] / max(sigma, 1e-9), 1)}


# ================================================================== plan 2D complet
def _geoms(g):
    if g is None or g.is_empty:
        return []
    return [x for x in getattr(g, "geoms", [g]) if isinstance(x, Polygon) and not x.is_empty]


def _propre(poly, r=0.45, aire_min=1.0):
    """Supprime ce qui est plus fin que 2r (pointes, ponts) puis bouche les fentes plus etroites que 2r : ce qui reste
    s'imprime vraiment (buse de 0.4)."""
    q = poly.buffer(-r, 8).buffer(r, 8)
    q = q.buffer(r, 8).buffer(-r, 8)
    gs = [g for g in _geoms(q) if g.area >= aire_min]
    return unary_union(gs).simplify(0.015) if gs else Polygon()


from functools import lru_cache


@lru_cache(maxsize=24)
def _police(chemin):
    from fontTools.ttLib import TTFont
    f = TTFont(chemin, fontNumber=0)
    return f.getGlyphSet(), f.getBestCmap(), float(f["head"].unitsPerEm)


def _glyphe(jeu, nom, pas=10):
    """Contours d'un glyphe (unites de la police) -> polygone. Les courbes de Bezier sont decoupees en `pas` segments.
    Regle de remplissage : du plus grand contour au plus petit, un contour oriente comme le plus grand ajoute de la
    matiere, un contour oriente a l'inverse en retire (trous des lettres, iles dans les trous, contours qui se croisent)."""
    from fontTools.pens.basePen import BasePen

    class Plume(BasePen):
        def __init__(self, glyphSet):
            super().__init__(glyphSet)
            self.contours, self.c = [], []

        def _moveTo(self, p):
            self._fin()
            self.c = [p]

        def _lineTo(self, p):
            self.c.append(p)

        def _curveToOne(self, p1, p2, p3):
            p0 = np.array(self._getCurrentPoint(), float)
            t = np.linspace(0, 1, pas + 1)[1:, None]
            self.c += [tuple(x) for x in (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * np.array(p1) + 3 * (1 - t) * t ** 2 * np.array(p2) + t ** 3 * np.array(p3)]

        def _qCurveToOne(self, p1, p2):
            p0 = np.array(self._getCurrentPoint(), float)
            t = np.linspace(0, 1, pas + 1)[1:, None]
            self.c += [tuple(x) for x in (1 - t) ** 2 * p0 + 2 * (1 - t) * t * np.array(p1) + t ** 2 * np.array(p2)]

        def _fin(self):
            if len(self.c) >= 3:
                self.contours.append(np.array(self.c, float))
            self.c = []

        _closePath = _endPath = _fin

    plume = Plume(jeu)
    jeu[nom].draw(plume)
    plume._fin()
    aire = lambda c: 0.5 * float(np.sum(c[:, 0] * np.roll(c[:, 1], -1) - np.roll(c[:, 0], -1) * c[:, 1]))
    cs = sorted(((aire(c), c) for c in plume.contours), key=lambda x: -abs(x[0]))
    cs = [(a, c) for a, c in cs if abs(a) > 1e-9]
    res = Polygon()
    for a, c in cs:
        p = Polygon(c).buffer(0)
        res = res.union(p) if a * cs[0][0] > 0 else res.difference(p)
    return res


@lru_cache(maxsize=64)
def _texte_unite(texte, police):
    """Texte -> polygone de hauteur 1 (boite englobante), coin bas gauche a l'origine. Contours lus directement dans la
    police (fontTools) avec ses chasses : rapide et sans OpenCascade (donc sans verrou, sur n'importe quel fil).
    Le crenage par paires n'est pas applique (sans effet visible sur un prenom grave de quelques millimetres)."""
    from atelier.produits.porte_cles import POLICES
    if police not in POLICES:
        police = "bebas" if "bebas" in POLICES else next(iter(POLICES))
    jeu, cmap, em = _police(POLICES[police])
    absents = sorted({c for c in texte if ord(c) not in cmap})
    if absents:
        raise ValueError(f"la police ne sait pas dessiner : {' '.join(absents)}")
    x, formes = 0.0, []
    for c in texte:
        nom = cmap[ord(c)]
        if not c.isspace():
            g = _glyphe(jeu, nom)
            if not g.is_empty:
                formes.append(affinity.translate(g, x, 0))
        x += jeu[nom].width
    u = unary_union(formes).buffer(0) if formes else Polygon()
    if u.is_empty:
        raise ValueError("texte vide")
    x0, y0, x1, y1 = u.bounds
    k = 1.0 / (y1 - y0)
    return affinity.scale(affinity.translate(u, -x0, -y0), k, k, origin=(0, 0)), police


def _poser_texte(texte, police, zones, taille):
    """Place le texte dans la meilleure zone libre (rectangles x0, y0, x1, y1), a l'horizontale ou le long de la lame :
    on garde la plus grande hauteur de lettre possible, plafonnee a `taille`."""
    u, police = _texte_unite(texte, police)
    ratio = u.bounds[2]                                           # largeur pour une hauteur de 1
    best = None
    for (x0, y0, x1, y1) in zones:
        w, h = x1 - x0, y1 - y0
        if w <= 2 or h <= 2:
            continue
        for vertical in (False, True):
            lw, lh = (h, w) if vertical else (w, h)
            ht = min(taille, lh, lw / ratio)
            if best is None or ht > best[0] + 1e-6:
                best = (ht, vertical, (x0 + x1) / 2, (y0 + y1) / 2)
    if best is None:
        raise ValueError("pas de place sur la lame pour le texte")
    ht, vertical, cx, cy = best
    t = affinity.scale(u, ht, ht, origin=(0, 0))
    b = t.bounds
    t = affinity.translate(t, -(b[0] + b[2]) / 2, -(b[1] + b[3]) / 2)
    if vertical:
        t = affinity.rotate(t, 90, origin=(0, 0))                 # se lit du bas vers le haut, comme un dos de livre
    t = affinity.translate(t, cx, cy)
    t = t.buffer(-0.2, 8).buffer(0.2, 8)                          # traits plus fins que 0.4 : non imprimables, retires
    t = t.buffer(0.21, 8).buffer(-0.21, 8)                        # cloisons plus fines que 0.4 entre deux traits : bouchees
    return t, ht, vertical, police


def plan(p: dict) -> dict:
    """Tout le dessin 2D en mm reels + les nombres utiles. Rapide (aucun maillage) : sert a l'interface et a marque_page()."""
    q = reglages(p)
    M = MODELES[q["modele"]]
    W, L, e = q["largeur"], q["longueur"], q["epaisseur"]
    remarques = []
    # --- echelle des elements : la hauteur demandee, reduite si la lame est trop etroite pour les ecarter
    href = _href(q["modele"], q["nombre"])
    wmin = M["dessin"](None, q["nombre"])
    w_mini = math.ceil(wmin * H_MINI / href)                       # en dessous, le dessin devient illisible et fragile
    if W < w_mini:
        remarques.append(f"Lame élargie à {w_mini} mm : c'est le minimum pour ce modèle.")
        W = float(w_mini)
    s = min(q["depasse"] / href, W / wmin)
    depasse = s * href
    if depasse < q["depasse"] - 0.5:
        remarques.append(f"Lame de {W:.0f} mm trop étroite pour ce modèle à {q['depasse']:.0f} mm : hauteur ramenée à {depasse:.0f} mm.")
    # --- tient sur le plateau (220 x 215) avec 5 mm de marge
    l_max = PLATEAU[1] - 10.0 - depasse - RETRAIT
    if L > l_max:
        remarques.append(f"Lame raccourcie à {l_max:.0f} mm pour tenir sur le plateau.")
        L = l_max
    els = [el.place(0, echelle=s) for el in M["dessin"](W / s, q["nombre"])]
    for el in els:
        el.poly = _propre(el.poly)
    els = [el for el in els if not el.poly.is_empty]
    # --- lame : rectangle a coins arrondis (gros rayon en bas, petit en haut) + racines des elements
    r = min(q["coins"], W / 2 - 0.05, L / 2)
    y_haut = -RETRAIT
    corps = sbox(-W / 2, -L, W / 2, y_haut)
    lame = unary_union([corps.buffer(-r, 24).buffer(r, 24), sbox(-W / 2, -L / 2, W / 2, y_haut).buffer(-1.5, 12).buffer(1.5, 12)])
    bande = sbox(-1e4, y_haut - 2.5, 1e4, 0.3)
    racines = unary_union([el.poly.intersection(bande) for el in els])
    lame = unary_union([lame, racines]).buffer(1.2, 12).buffer(-1.2, 12)       # conges aux racines : pas d'amorce de rupture
    # --- pince
    decoupe, languette, zones = Polygon(), None, []
    m = 3.0                                                                    # marge du texte
    if q["pince"] == "languette":
        wt = float(np.clip(0.42 * W, 12.0, 30.0))
        lt = float(np.clip(0.42 * L, 22.0, 55.0))
        yt = y_haut - 5.0
        rc = min(4.0, wt / 3)
        a = np.linspace(math.pi, 1.5 * math.pi, 12)
        gauche = [(-wt / 2, yt)] + [(-wt / 2 + rc + rc * math.cos(t), yt - lt + rc + rc * math.sin(t)) for t in a]
        chemin = gauche + [(-x, y) for x, y in gauche[::-1]]
        decoupe = unary_union([LineString(chemin).buffer(FENTE / 2, 12), _disque(-wt / 2, yt, 1.2), _disque(wt / 2, yt, 1.2)])
        languette = {"largeur_mm": round(wt, 1), "longueur_mm": round(lt, 1)}
        zones = [(-W / 2 + m, -L + m, W / 2 - m, yt - lt - FENTE - m), (-wt / 2 + FENTE + 1.5, yt - lt + FENTE + 2, wt / 2 - FENTE - 1.5, yt - 3)]
    elif q["pince"] == "fente":
        yf = -0.34 * L
        decoupe = unary_union([sbox(-FENTE * 0.6, -L - 1, FENTE * 0.6, yf), _disque(0, yf, 1.6),
                               Polygon([(-4.5, -L - 0.5), (4.5, -L - 0.5), (0, -L + 8)])])
        languette = {"largeur_mm": round(W / 2 - FENTE * 0.6, 1), "longueur_mm": round(L + yf, 1)}
        zones = [(-W / 2 + m, yf + 1.6 + m, W / 2 - m, y_haut - m - 2), (-W / 2 + m, -L + m + 2, -FENTE - m, yf), (FENTE + m, -L + m + 2, W / 2 - m, yf)]
    else:
        zones = [(-W / 2 + m, -L + m + min(r, 12) * 0.3, W / 2 - m, y_haut - m - 2)]
    lame = _propre(lame.difference(decoupe), 0.3)
    # --- texte
    texte = None
    if q["texte"]:
        tp, ht, vertical, police = _poser_texte(q["texte"], q["police"], zones, q["texte_taille"])
        prof = round(min(0.3, e - EP_MIN), 2)
        style = q["texte_style"]
        if style == "grave" and prof < 0.15:
            style = "relief"
            remarques.append(f"Lame de {e} mm : gravure trop peu profonde, texte passé en relief.")
        if ht < 4.0:
            remarques.append(f"Texte long : lettres de {ht:.1f} mm, peu lisibles. Raccourcis-le ou élargis la lame.")
        texte = {"poly": tp, "hauteur_lettres_mm": round(ht, 1), "vertical": vertical, "police": police, "style": style,
                 "profondeur_mm": prof if style == "grave" else 0.2}
    bord = max(BORD_MIN, e)
    tout = unary_union([lame] + [el.poly.intersection(sbox(-1e4, 0, 1e4, 1e4)) for el in els])
    return {"q": {**q, "longueur": L, "largeur": W}, "echelle": s, "depasse": depasse, "elements": els, "lame": lame, "decoupe": decoupe,
            "languette": languette, "texte": texte, "bord": bord, "silhouette": tout, "remarques": remarques}


@lru_cache(maxsize=32)
def _href(modele, nombre):
    """Hauteur du dessin de reference au-dessus de la ligne du livre (unites de dessin)."""
    M = MODELES[modele]
    return max(el.poly.bounds[3] for el in M["dessin"](M["dessin"](None, nombre) + 20, nombre))


# ================================================================== 3D
def _prisme(poly, z0, z1):
    if poly is None or poly.is_empty:
        return mf.Manifold()
    return mf.Manifold.extrude(section(poly), z1 - z0).translate((0, 0, z0))


def _profil(u):
    """Quart d'ellipse : 0 au bord (flanc vertical), 1 au coeur de l'element."""
    return np.sqrt(np.clip(1.0 - (1.0 - np.clip(u, 0, 1)) ** 2, 0, 1))


def _champ_distance(ref, haut, pas=0.1):
    """Distance au bord de la silhouette, LISSEE loin du bord : la distance exacte fait des aretes vives le long de l'axe
    median (un carre donnerait une pyramide) ; on la remplace a l'interieur par sa version floutee (flou gaussien sur une
    grille de 0.1 mm), en gardant la distance exacte pres du bord pour un flanc net. Renvoie (fonction(xy), rayon du coeur)."""
    import cv2
    from scipy.ndimage import map_coordinates
    front = ref.boundary
    x0, _, x1, y1 = haut.bounds
    marge = 3.0
    ox, oy = x0 - marge, -marge
    nx, ny = int(math.ceil((x1 - x0 + 2 * marge) / pas)) + 1, int(math.ceil((y1 + 2 * marge) / pas)) + 1
    masque = np.zeros((ny, nx), np.uint8)
    vers_px = lambda c: np.round((np.asarray(c)[:, :2] - [ox, oy]) / pas * 16).astype(np.int32)
    for g in _geoms(ref):
        cv2.fillPoly(masque, [vers_px(g.exterior.coords)], 1, shift=4)
        for t in g.interiors:
            cv2.fillPoly(masque, [vers_px(t.coords)], 0, shift=4)
    D = np.maximum(cv2.distanceTransform(masque, cv2.DIST_L2, cv2.DIST_MASK_PRECISE) * pas - 0.5 * pas, 0.0)
    r_brut = float(D[int(marge / pas):].max())
    sigma = float(np.clip(0.13 * r_brut, 0.15, 1.0))
    B = cv2.GaussianBlur(D, (0, 0), sigma / pas)
    R = max(float(B[int(marge / pas):].max()), 0.4)

    def dist(xy):
        xy = np.ascontiguousarray(xy, float)
        d = shapely.distance(shapely.points(xy), front)
        d[d < 1e-7] = 0.0
        b = map_coordinates(B, [(xy[:, 1] - oy) / pas - 0.5, (xy[:, 0] - ox) / pas - 0.5], order=1, mode="nearest")
        w = np.clip((d - 0.35) / (2.2 * sigma), 0, 1)
        w = w * w * (3 - 2 * w)
        return (1 - w) * d + w * np.maximum(b, 0.0)
    return dist, R


def _solide_element(el: Element, relief, bord, style, maille):
    """Element -> solide pose sur z = 0 au-dessus de la ligne du livre (y >= 0). La hauteur depend de la distance au bord
    de la silhouette ; sous la ligne, la silhouette est prolongee droit vers le bas : la coupe au ras du livre est franche
    (c'est l'epaulement qui pose le marque-page sur les pages)."""
    haut = unary_union([g for g in _geoms(el.poly.intersection(sbox(-1e4, 0, 1e4, 1e4))) if g.area > 0.3])
    if haut.is_empty:
        return None, haut
    pied = _geoms(el.poly.intersection(sbox(-1e4, -0.3, 1e4, -0.05)))
    ref = unary_union([haut] + [sbox(g.bounds[0], -500.0, g.bounds[2], 0.02) for g in pied if g.area > 1e-3])
    dist, R = _champ_distance(ref, haut)
    hel = min(bord + (relief - bord) * el.k, bord + 1.6 * R)
    if style == "plat":
        return _prisme(haut, 0.0, bord + (hel - bord) * 0.7), haut
    if style == "gradins":
        n = int(np.clip(round((hel - bord) / 0.55), 2, 7))
        sol = _prisme(haut, 0.0, bord)
        for k in range(1, n + 1):
            d = R * (1.0 - math.sqrt(max(1.0 - ((k - 0.5) / n) ** 2, 0.0))) + 0.35
            pk = ref.buffer(-d, 12).intersection(sbox(-1e4, 0, 1e4, 1e4))
            pk = unary_union([g for g in _geoms(pk.buffer(-0.4, 8).buffer(0.4, 8)) if g.area > 1.5])
            if pk.is_empty:
                break
            sol = sol + _prisme(pk, 0.0, bord + (hel - bord) * k / n)
        return sol, haut
    h0 = 0.25
    sol = mf.Manifold.extrude(section(haut.simplify(0.02)), h0).refine_to_length(maille)

    def bomber(V):
        V = np.array(V, float)
        d = dist(V[:, :2])
        V[:, 2] = V[:, 2] / h0 * (bord + (hel - bord) * _profil(d / R))
        return V
    return sol.warp_batch(bomber).simplify(0.004), haut


def construire(pl: dict):
    """Plan -> (corps, details) en solides manifold. `details` est vide hors bicolore « details »."""
    q, e, bord = pl["q"], pl["q"]["epaisseur"], pl["bord"]
    maille = 0.8 if q["apercu"] else 0.35
    bicolore = q["bicolore"] == "details"
    bruts = [(el,) + _solide_element(el, q["relief"], bord, q["style"], maille) for el in pl["elements"]]
    bruts = [b for b in bruts if b[1] is not None]
    domes, incrusts = [], []
    for el, sol, haut in bruts:
        dedans = haut.buffer(-0.5, 8)
        det = []
        for d in el.details:
            d = d.intersection(dedans)
            det += [x for x in _geoms(d.buffer(-0.28, 8).buffer(0.28, 8)) if x.area > 0.35]
        graves = []                                                # tout ce qui est grave a PROF_GRAVURE
        fin = pl["echelle"] >= ECHELLE_GRAVURE
        if el.gravures and fin and q["style"] != "gradins":       # (en gradins, les marches font deja le dessin)
            graves += [LineString(c).buffer(max(w, GRAVURE) / 2, 8) for c, w in el.gravures if len(c) >= 2]
        if det and bicolore:
            zone = unary_union(det).buffer(0.22, 8).buffer(-0.22, 8).intersection(dedans)
            outil = _prisme(zone, FOND_MIN, 60.0) - sol.translate((0, 0, -PROF_DETAIL))
            peau = sol ^ outil                                     # la peau enlevee = le detail en 2e couleur
            for el2, sol2, haut2 in bruts:                         # un element voisin qui passe par-dessus le recouvre
                if el2 is not el and haut2.intersects(zone):
                    peau = peau - sol2
            incrusts.append(peau)
            sol = sol - outil
            graves = [g.difference(zone.buffer(0.45, 8)) for g in graves]
        elif det:                                                  # une seule couleur : le detail est dessine par son contour
            for x in det:                                          # grave (un creux plein ne se voit presque pas) ; les petits
                coeur = x.buffer(-GRAVURE, 8)                      # details (oeil, vis) restent des creux pleins
                graves.append(x.difference(coeur) if coeur.area > 0.8 and fin else x)
        if graves:
            zone = unary_union(graves).buffer(0.22, 8).buffer(-0.22, 8).intersection(haut)
            # aucune cloison de moins de 0.4 mm ne doit rester entre deux traits ou entre un trait et le bord :
            # ce que l'ouverture de la matiere restante ferait disparaitre est grave aussi
            zone = haut.difference(haut.difference(zone).buffer(-0.2, 8).buffer(0.2, 8))
            if not zone.is_empty:
                sol = sol - (_prisme(zone, FOND_MIN, 60.0) - sol.translate((0, 0, -PROF_GRAVURE)))
        domes.append(sol)
    relief = mf.Manifold.batch_boolean(domes, mf.OpType.Add) if domes else mf.Manifold()
    lame = _prisme(pl["lame"], 0.0, e)
    t, t_inc = pl["texte"], mf.Manifold()
    if t:
        tp = t["poly"].intersection(pl["lame"].buffer(-0.8))
        if t["style"] == "grave":
            creux = _prisme(tp, e - t["profondeur_mm"], e + 1.0)
            lame = lame - creux
            if bicolore:
                t_inc = _prisme(tp, e - t["profondeur_mm"], e)
        else:
            rel = _prisme(tp, e - 0.05, e + t["profondeur_mm"])
            if bicolore:
                t_inc = _prisme(tp, e, e + t["profondeur_mm"])
            else:
                lame = lame + rel
    # les gravures decoupent la surface bombee en eclats : on allege a 2 microns pres (4 fois moins de triangles sur la
    # pieuvre, rien de visible ni de mesurable)
    # (as_original : sans lui, manifold garde la frontiere entre les solides d'origine et n'allege presque rien)
    corps = _sans_miettes(_a_plat((lame + relief).as_original().simplify(0.002)))
    details = mf.Manifold()
    if bicolore:
        details = _sans_miettes(mf.Manifold.batch_boolean(incrusts + [t_inc], mf.OpType.Add).as_original().simplify(0.002))
    return corps, details


def _a_plat(sol: mf.Manifold):
    """Remet exactement sur le plateau les sommets du dessous que l'allegement a pu soulever de quelques microns
    (rien d'autre n'existe sous 0.4 mm de haut)."""
    def poser(V):
        V = np.array(V, float)
        V[np.abs(V[:, 2]) < 0.004, 2] = 0.0
        return V
    return sol if sol.is_empty() else sol.warp_batch(poser)


def _sans_miettes(sol: mf.Manifold, v_min=0.02):
    """Retire les eclats de volume nul que les booleens peuvent laisser (faces confondues). Un vrai morceau detache
    (volume > v_min mm3) est garde : c'est marque_page() qui refuse alors la piece."""
    if sol.is_empty():
        return sol
    ps = sol.decompose()
    if len(ps) <= 1:
        return sol
    gros = [x for x in ps if abs(x.volume()) > v_min]
    return mf.Manifold.compose(gros) if gros else mf.Manifold()


def _indices(pl, dims, n_details):
    q, e = pl["q"], pl["q"]["epaisseur"]
    couche = next((c for c in (0.12, 0.16, 0.1, 0.14, 0.2, 0.08) if abs(e / c - round(e / c)) < 1e-6), 0.1)
    n_lame = int(round(e / couche))
    flex = contrainte_flexion(e, RAYON_PAGE, q["matiere"])
    matiere = q["matiere"] if flex["securite"] >= 1.5 else "PETG"
    rem = [f"Lame de {e} mm = {n_lame} couches pleines de {couche} mm, à plat, face décorée vers le haut, sans support."]
    k = {"couche_mm": couche, "parois": 3, "remplissage_pct": 100, "motif_remplissage": "lignes",
         "dessus_dessous": n_lame, "supports": False, "bordure_mm": 0, "orientation": "a_plat", "matiere": matiere,
         "premiere_couche_soignee": True, "lissage_dessus": q["style"] == "plat", "vitesse": "lente", "joint": "cache",
         "precision": "visuelle"}
    if q["bicolore"] == "hauteur":
        k["changement_couleur_z"] = [round(e, 2)]
        k["couleurs"] = [{"element": "lame", "role": "corps"}, {"element": "relief", "role": "detail"}]
        rem.append(f"Changement de filament à z = {e} mm : la lame dans une couleur, tout le relief dans l'autre.")
    elif q["bicolore"] == "details" and n_details:
        k["couleurs"] = [{"element": "marque-page", "role": "corps"},
                         {"element": "détails", "role": "detail"}]
        rem.append("Deux corps emboîtés : le marque-page et ses détails (yeux, ventouses, texte...) en couleur 2.")
    if matiere != q["matiere"]:
        rem.append(f"{q['matiere']} trop raide pour une lame de {e} mm courbée à {RAYON_PAGE:.0f} mm : PETG conseillé.")
    k["remarques"] = " ".join(rem)
    return indices(**k)


def _infos(pl, corps: mf.Manifold, details: mf.Manifold):
    q, e = pl["q"], pl["q"]["epaisseur"]
    bb = corps.bounding_box()
    dims = [round(bb[3] - bb[0], 1), round(bb[4] - bb[1], 1), round(bb[5] - bb[2], 2)]
    n_det = 0 if details.is_empty() else len(details.decompose())
    flex = {m: contrainte_flexion(e, RAYON_PAGE, m) for m in dict.fromkeys((q["matiere"], "PLA", "PETG"))}
    out = {"modele": q["modele"], "nom": MODELES[q["modele"]]["nom"], "reglages": {k: v for k, v in q.items() if k != "apercu"},
           "dimensions_mm": dims, "tient_sur_plateau": dims[0] <= PLATEAU[0] and dims[1] <= PLATEAU[1],
           "depasse_mm": round(pl["depasse"], 1), "echelle": round(pl["echelle"], 3),
           "volume_mm3": round(corps.volume() + (0 if details.is_empty() else details.volume()), 1),
           "pieces": 1 + (0 if details.is_empty() else 1), "details_separes": n_det,
           "flexion": {"hypothese": f"lame courbée au rayon de {RAYON_PAGE:.0f} mm (page près de la reliure, livre ouvert) ; "
                                    "modules et limites élastiques typiques des fiches fabricants, non mesurés sur nos bobines",
                       **flex},
           "remarques": list(pl["remarques"])}
    if pl["languette"]:
        lg = pl["languette"]
        out["pince"] = {**lg, "type": q["pince"], **contrainte_languette(e, lg["longueur_mm"], e + 0.3, q["matiere"])}
    if pl["texte"]:
        out["texte"] = {k: v for k, v in pl["texte"].items() if k != "poly"}
    out["impression"] = _indices(pl, dims, n_det)
    return out


def marque_page(p: dict) -> list:
    """Genere le marque-page : [corps] ou [corps, details couleur 2]. Chaque maillage est etanche, pose sur z = 0, centre
    en X / Y ; ses indices d'impression sont dans .metadata["impression"], le bilan dans .metadata["infos"]."""
    pl = plan(p)
    corps, details = construire(pl)
    if corps.status() != mf.Error.NoError or corps.is_empty():
        raise ValueError("marque-page : geometrie vide, verifie les reglages")
    if len(corps.decompose()) != 1:
        raise ValueError("marque-page : les elements ne tiennent pas d'un seul tenant, elargis la lame ou reduis la hauteur")
    inf = _infos(pl, corps, details)
    _memoriser(pl["q"], inf)
    bb = corps.bounding_box()
    d = (-(bb[0] + bb[3]) / 2, -(bb[1] + bb[4]) / 2, -bb[2])
    out = []
    for nom, s in (("marque-page", corps), ("détails (couleur 2)", details)):
        if s.is_empty():
            continue
        m = vers_trimesh(s.translate(d))
        m.metadata["nom"] = nom
        m.metadata["impression"] = inf["impression"]
        m.metadata["infos"] = inf
        out.append(m)
    return out


_BILANS: dict = {}       # derniers bilans calcules (cle = reglages) : la fenetre demande l'apercu puis le bilan du meme objet


def _cle(q: dict) -> str:
    import json
    return json.dumps(q, sort_keys=True, ensure_ascii=False)


def _memoriser(q: dict, inf: dict):
    import copy
    while len(_BILANS) >= 24:
        _BILANS.pop(next(iter(_BILANS)), None)
    _BILANS[_cle(q)] = copy.deepcopy(inf)


def infos(p: dict) -> dict:
    """Bilan complet (dimensions, flexion de la lame, indices d'impression) : construit en maillage d'apercu.
    Si l'apercu des memes reglages vient d'etre genere, son bilan est repris tel quel (pas de second calcul)."""
    import copy
    pl = plan({**(p or {}), "apercu": True})
    deja = _BILANS.get(_cle(pl["q"]))
    if deja is not None:
        return copy.deepcopy(deja)
    corps, details = construire(pl)
    inf = _infos(pl, corps, details)
    _memoriser(pl["q"], inf)
    return inf


def catalogue() -> dict:
    """Ce que l'interface doit savoir : modeles, formats, styles, valeurs par defaut."""
    return {"modeles": {k: {"nom": m["nom"], "depasse": m["depasse"], "part": m["part"],
                            "nombre": dict(zip(("label", "min", "max", "val"), m["nombre"])) if m["nombre"] else None}
                        for k, m in MODELES.items()},
            "formats": {k: {"nom": v[0], "largeur": v[1], "hauteur": v[2]} for k, v in FORMATS.items()},
            "styles": STYLES, "pinces": PINCES, "bicolore": BICOLORE}


# ================================================================== controles (preuves d'imprimabilite)
def controles(maillages: list) -> dict:
    """Verifie ce qu'on promet : etanche, d'un seul tenant, tient sur le plateau, aucune epaisseur sous 0.4 mm, aucun
    surplomb (toute face tournee vers le bas est posee sur le plateau). En bicolore « details », on controle l'ensemble
    corps + details (c'est lui qui s'imprime) et on verifie que les deux corps ne se chevauchent pas."""
    from atelier.noyau.c3d import vers_manifold
    etanche = all(bool(m.is_watertight and m.is_winding_consistent and m.volume > 0) for m in maillages)
    sols = [vers_manifold(m) for m in maillages]
    if len(sols) > 1:        # les details sont poses au fond de leur logement, faces confondues : on les enfonce de 0.02 mm
        tout = sols[0] + sols[1] + sols[1].translate((0, 0, -0.02))        # pour que l'union ne garde aucune fausse lame d'air
    else:
        tout = sols[0]
    morceaux = [x for x in tout.decompose() if abs(x.volume()) > 0.02]
    chevauchement = float((sols[0] ^ sols[1]).volume()) if len(sols) > 1 else 0.0
    m = vers_trimesh(tout)
    n, V, A = m.face_normals, m.vertices[m.faces], m.area_faces      # V : (faces, 3 sommets, xyz)
    # surplomb : aire, projetee sur le plateau, des faces tournees vers le bas ailleurs qu'a z = 0. Un flanc vertical decoupe
    # en longs triangles peut pencher d'une fraction de degre : sa projection est infime (centiemes de mm2) ; un vrai
    # debord de 0.4 x 0.4 mm ferait deja 0.16 mm2.
    en_l_air = (n[:, 2] < -0.02) & (V[:, :, 2].max(1) > 1e-3)
    proj = A * np.abs(n[:, 2])
    surplomb = float(proj[en_l_air].sum())
    pente = float(np.degrees(np.arcsin(np.clip(-n[en_l_air & (proj > 0.01), 2], 0, 1))).max()) if (en_l_air & (proj > 0.01)).any() else 0.0
    # epaisseur : la piece est un champ de hauteur pose sur le plateau ; elle fait au moins t partout si la coupe juste
    # sous t couvre encore tout ce qui touche le plateau (mesure par tranches, comme un trancheur : insensible aux
    # triangles en eclat de quelques microns). On monte par pas de 0.05 mm jusqu'a la premiere coupe qui ne couvre plus.
    bas, ep_min = _coupe(tout, 0.02), 0.0
    for t in np.arange(0.20, 1.001, 0.05):
        if bas.difference(_coupe(tout, float(t) - 0.01).buffer(0.02)).area >= 0.05:
            break
        ep_min = float(round(t, 2))
    ext = m.extents
    # largeur mini dans le plan : a z = 0.3 (toute la piece) et a z = 0.7 (au-dessus du fond des gravures), une ouverture
    # de rayon 0.2 ne doit faire disparaitre aucune cloison (un coin vif perd un eclat tres court : ignore)
    fins = []
    for z in (0.3, FOND_MIN + 0.1):
        sec = _coupe(tout, z)
        perdu = sec.difference(sec.buffer(-0.2, 8).buffer(0.205, 8))
        for g in _geoms(perdu):
            b = g.bounds
            if g.area > 0.05 and max(b[2] - b[0], b[3] - b[1]) > 1.0:
                fins.append({"z": z, "aire_mm2": round(g.area, 3), "x": round(g.centroid.x, 1), "y": round(g.centroid.y, 1)})
    out = {"etanche": etanche, "morceaux": len(morceaux), "un_seul_tenant": len(morceaux) == 1,
           "dimensions_mm": [round(float(v), 2) for v in ext],
           "tient_sur_plateau": bool(ext[0] <= PLATEAU[0] and ext[1] <= PLATEAU[1] and ext[2] <= PLATEAU[2]),
           "epaisseur_min_mm": round(ep_min, 3), "epaisseur_ok": ep_min >= EP_MIN - 1e-6,
           "surplomb_projete_mm2": round(surplomb, 4), "surplomb_pente_max_deg": round(pente, 1),
           "sans_surplomb": surplomb < 0.25 and pente < 30.0,
           "chevauchement_mm3": round(chevauchement, 4), "cloisons_fines": fins[:10], "largeur_ok": not fins}
    out["ok"] = bool(out["etanche"] and out["un_seul_tenant"] and out["tient_sur_plateau"] and out["epaisseur_ok"]
                     and out["sans_surplomb"] and out["largeur_ok"] and chevauchement < 0.05)
    return out


def _coupe(sol: mf.Manifold, z):
    """Section horizontale d'un solide -> (Multi)Polygon shapely. Les contours sont poses du plus grand au plus petit :
    un contour plein ajoute de la matiere, un contour de trou en retire ; une ile dans un trou (le coeur d'un oeil
    entoure de sa gravure) est donc bien gardee."""
    cs = []
    for c in sol.slice(z).to_polygons():
        c = np.asarray(c)
        if len(c) < 3:
            continue
        aire = 0.5 * float(np.sum(c[:, 0] * np.roll(c[:, 1], -1) - np.roll(c[:, 0], -1) * c[:, 1]))
        if abs(aire) > 1e-9:
            cs.append((aire, c))
    res = Polygon()
    for aire, c in sorted(cs, key=lambda x: -abs(x[0])):
        p = Polygon(c).buffer(0)
        res = res.union(p) if aire > 0 else res.difference(p)
    return res
