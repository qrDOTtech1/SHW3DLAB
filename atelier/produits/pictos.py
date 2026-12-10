"""PICTOGRAMMES METIERS (dessins originaux, geometrie shapely) pour les cartes NFC et tout autre objet.

Contrat :
    PICTOS : dict cle -> libelle francais
    picto(nom) -> shapely Polygon / MultiPolygon valide, centre en (0, 0), plus grand cote = 1.0
        (le moteur le met a l'echelle : 1.0 -> la taille du logo en mm).
    TAILLE_MIN_MM : cote minimal conseille ; en dessous, le moteur doit afficher une remarque.
    ECHELLE_OPTIQUE : dict cle -> facteur <= 1, optionnel, que le moteur peut appliquer a la taille du logo pour que
        les dessins tres encres (sac, toque...) ne paraissent pas plus gros que les dessins legers. Absent = 1.0.
Traits et jours >= 0.05 hors pointes (soit 0,6 mm a 12 mm de cote) pour rester imprimables avec une buse de 0,4 ;
les pointes sont arrondies et peuvent perdre quelques dixiemes de mm2 a l'impression.

Dessin : chaque pictogramme est trace dans un carre d'environ 1 x 1 (y vers le haut), avec la meme graisse de trait T
et le meme jour minimal J entre deux parties, puis normalise (centre sur sa boite, plus grand cote = 1).
"""
from __future__ import annotations

import math
from functools import lru_cache

from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.validation import make_valid

PICTOS: dict[str, str] = {
    "balance": "Balance de la justice",
    "colonne": "Colonne (notaire)",
    "maison": "Maison",
    "cle": "Clé de maison",
    "cle_plate": "Clé plate",
    "engrenage": "Engrenage",
    "garage": "Clé et engrenage",
    "voiture": "Voiture",
    "ciseaux": "Ciseaux",
    "rasoir": "Rasoir de barbier",
    "toque": "Toque de chef",
    "couverts": "Couverts",
    "tasse": "Tasse de café",
    "casque": "Casque de chantier",
    "marteau": "Marteau",
    "eclair": "Éclair (électricien)",
    "goutte": "Goutte (plombier)",
    "coeur_pouls": "Cœur et pouls (santé)",
    "feuille": "Feuille",
    "fleur": "Fleur",
    "appareil_photo": "Appareil photo",
    "haltere": "Haltère",
    "puce": "Puce électronique",
    "equerre": "Équerre et compas",
    "pinceau": "Pinceau",
    "sac": "Sac boutique",
}

T = 0.09        # graisse du trait (unites du dessin, ~1/11 du cote)
J = 0.065       # jour minimal entre deux parties qui se croisent ou se touchent
Q = 12          # segments par quart de cercle
PIECE_MIN = 0.004   # un morceau plus petit que 0,4 % de l'aire totale est retire
TAILLE_MIN_MM = 12.0    # en dessous, traits et jours de 0.05 passent sous 0,6 mm (buse 0,4)

# Reduction optique des dessins tres encres (aire / carre unite > 0.45), ~ (0.42 / encre) ** 0.25 arrondi.
# Les dessins legers restent a 1.0 : les agrandir sortirait du contrat plus grand cote = 1.
ECHELLE_OPTIQUE: dict[str, float] = {
    "sac": 0.90, "toque": 0.92, "appareil_photo": 0.94, "engrenage": 0.95, "garage": 0.97, "puce": 0.97, "fleur": 0.98,
}


# ================================================================== briques de dessin
def _disque(x, y, r):
    return Point(x, y).buffer(r, quad_segs=Q)


def _anneau(x, y, r_ext, r_int):
    return _disque(x, y, r_ext).difference(_disque(x, y, r_int))


def _trait(pts, t=T, bout="round", jointure="round"):
    """Trait d'epaisseur t le long d'une polyligne."""
    return LineString(pts).buffer(t / 2, quad_segs=Q, cap_style=bout, join_style=jointure)


def _arc_pts(x, y, r, a0, a1, n=None):
    """Points d'un arc de cercle (angles en degres, sens trigonometrique si a1 > a0)."""
    n = n or max(6, int(abs(a1 - a0) / 6))
    return [(x + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             y + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def _rect(x0, y0, x1, y1, r=0.0):
    """Rectangle, coins arrondis de rayon r."""
    if r <= 0:
        return box(x0, y0, x1, y1)
    return box(x0 + r, y0 + r, x1 - r, y1 - r).buffer(r, quad_segs=Q)


def _adoucir(g, r=0.015):
    """Arrondit les angles saillants puis rentrants (rayon r), sans toucher aux traits >= 2 r."""
    return g.buffer(-r, quad_segs=Q).buffer(2 * r, quad_segs=Q).buffer(-r, quad_segs=Q)


def _bezier(p0, p1, p2, n=16):
    """Courbe de Bezier quadratique p0 -> p2, controle p1."""
    return [((1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u * u * p2[0],
             (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u * u * p2[1]) for u in (i / n for i in range(n + 1))]


def _dessus(fond, dessus, jour=J):
    """Pose `dessus` sur `fond` en degageant un liseré vide de largeur `jour` autour (lecture des superpositions)."""
    return fond.difference(dessus.buffer(jour, quad_segs=Q)).union(dessus)


def _roue_dentee(r_corps, r_tete, n, trou=0.0, x=0.0, y=0.0, pied=0.10, tete=0.07, phase=90.0):
    """Roue dentee : n dents trapezoidales (demi-largeurs pied / tete), alesage central de rayon `trou`."""
    dents = []
    for i in range(n):
        a = math.radians(phase + 360.0 * i / n)
        c, s = math.cos(a), math.sin(a)
        loc = [(r_corps - 0.03, -pied), (r_tete, -tete), (r_tete, tete), (r_corps - 0.03, pied)]
        dents.append(Polygon([(x + u * c - v * s, y + u * s + v * c) for u, v in loc]))
    roue = _adoucir(unary_union([_disque(x, y, r_corps)] + dents), 0.02)
    return roue.difference(_disque(x, y, trou)) if trou > 0 else roue


def _cle_plate_brute(longueur=1.1):
    """Cle plate double horizontale (fourche a droite, polygone a gauche), longueur totale ~ `longueur`."""
    k = longueur / 1.1
    manche = _rect(-0.36 * k, -0.065, 0.32 * k, 0.065)
    fourche = _disque(0.36 * k, 0, 0.19)
    machoire = affinity.rotate(_rect(0.31 * k, -0.07, 0.36 * k + 0.4, 0.07), 15, origin=(0.36 * k, 0))
    fourche = fourche.difference(machoire).difference(_disque(0.31 * k + 0.035, 0, 0.07))
    oeil = _disque(-0.37 * k, 0, 0.17)
    hexa = Polygon(_arc_pts(-0.37 * k, 0, 0.085, 0, 360, 6)[:-1])
    return _adoucir(unary_union([manche, fourche, oeil]), 0.012).difference(hexa)


# ================================================================== pictogrammes
def _balance():
    mat = _trait([(0, -0.42), (0, 0.38)])
    tete = _disque(0, 0.42, 0.075)
    fleau = _trait([(-0.33, 0.29), (0.33, 0.29)])
    pied = _adoucir(Polygon([(-0.26, -0.5), (0.26, -0.5), (0.14, -0.40), (-0.14, -0.40)]), 0.025)
    morceaux = [mat, tete, fleau, pied]
    for s in (-1, 1):
        cx = s * 0.33
        fils = _trait([(cx - 0.15, -0.04), (cx, 0.29), (cx + 0.15, -0.04)], 0.07)
        coupe = _disque(cx, -0.04, 0.18).intersection(box(cx - 0.2, -0.3, cx + 0.2, -0.04))
        plateau = fils.union(coupe).buffer(0.02, quad_segs=Q).buffer(-0.02, quad_segs=Q)   # angles du vide arrondis
        morceaux.append(plateau)
    return unary_union(morceaux)


def _colonne():
    abaque = _rect(-0.32, 0.41, 0.32, 0.5)
    echine = Polygon([(-0.27, 0.41), (0.27, 0.41), (0.22, 0.33), (-0.22, 0.33)])
    fut = _rect(-0.22, -0.33, 0.22, 0.33)
    base = _rect(-0.28, -0.42, 0.28, -0.33)
    socle = _rect(-0.34, -0.5, 0.34, -0.42)
    g = unary_union([abaque, echine, fut, base, socle])
    for x in (-0.085, 0.085):
        g = g.difference(_trait([(x, -0.22), (x, 0.22)], 0.07))
    return _adoucir(g, 0.012)


def _maison():
    toit = _trait([(-0.47, -0.03), (0, 0.42), (0.47, -0.03)])
    murs = _trait([(-0.33, 0.1), (-0.33, -0.455), (0.33, -0.455), (0.33, 0.1)])
    porte = _rect(-0.09, -0.46, 0.09, -0.12, 0.0).union(_disque(0, -0.12, 0.09))
    cheminee = _rect(0.19, 0.15, 0.29, 0.38)
    return _adoucir(unary_union([toit, murs, porte, cheminee]), 0.012)


def _cle():
    anneau = _anneau(-0.3, 0, 0.21, 0.095)
    tige = _rect(-0.12, -0.05, 0.52, 0.05)
    collet = _rect(-0.07, -0.085, -0.01, 0.085)
    panneton = _rect(0.27, -0.25, 0.52, 0.0).difference(_rect(0.355, -0.3, 0.425, -0.13))
    g = _adoucir(unary_union([anneau, tige, collet, panneton]), 0.012)
    return affinity.rotate(g, -45, origin=(0, 0))


def _cle_plate():
    return affinity.rotate(_cle_plate_brute(), 45, origin=(0, 0))


def _engrenage():
    return _roue_dentee(0.37, 0.5, 8, trou=0.16, pied=0.1, tete=0.07)


def _garage():
    roue = _roue_dentee(0.3, 0.41, 8, pied=0.085, tete=0.06, phase=90.0)
    cle = affinity.rotate(_cle_plate_brute(1.25), 45, origin=(0, 0))
    return _dessus(roue, cle)


def _voiture():
    bas = _rect(-0.5, -0.12, 0.5, 0.07, 0.07)
    cabine = _adoucir(Polygon([(-0.31, 0.05), (-0.17, 0.28), (0.13, 0.28), (0.31, 0.05)]), 0.04)
    caisse = bas.union(cabine)
    vitres = cabine.buffer(-0.07, quad_segs=Q).intersection(box(-1, 0.11, 1, 1))
    vitres = _adoucir(vitres.difference(box(-0.035, -1, 0.035, 1)), 0.03)
    roues = [_disque(x, -0.16, 0.12) for x in (-0.27, 0.27)]
    caisse = caisse.difference(vitres)
    for r in roues:
        caisse = caisse.difference(r.buffer(J, quad_segs=Q))
    return unary_union([_adoucir(caisse, 0.012)] + roues)


def _ciseaux():
    morceaux = []
    for s in (-1, 1):
        a = (s * 0.19, -0.3)                      # centre de l'anneau
        b = (-s * 0.23, 0.5)                      # pointe de la lame
        ux, uy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(ux, uy)
        ux, uy = ux / L, uy / L
        nx, ny = -uy, ux
        profil = [(0.12, 0.045), (0.36, 0.06), (0.52, 0.065), (L - 0.05, 0.03)]
        pts = [(a[0] + u * ux + v * nx, a[1] + u * uy + v * ny) for u, v in profil]
        pts += [(a[0] + u * ux - v * nx, a[1] + u * uy - v * ny) for u, v in reversed(profil)]
        morceaux.append(Polygon(pts).union(_disque(a[0] + (L - 0.05) * ux, a[1] + (L - 0.05) * uy, 0.03)))   # pointe ronde
        morceaux.append(_anneau(a[0], a[1], 0.165, 0.085))
    g = _adoucir(unary_union(morceaux), 0.012)
    return g.difference(_disque(0, 0.065, 0.03))


def _rasoir():
    """Rasoir droit ouvert : lame a dos et tranchant droits, bout arrondi cote tranchant, soie, pivot, manche plat."""
    dos, tranchant, bout, r = 0.14, -0.09, 0.6, 0.23
    lame = unary_union([box(0.0, tranchant, bout - r, dos),
                        box(bout - r, tranchant, bout, dos).intersection(_disque(bout - r, dos, r)),
                        _rect(-0.15, 0.02, 0.05, dos - 0.02, 0.04)])          # soie au talon
    px, py = 0.085, -0.005                                                  # pivot a l'angle bas du talon
    lame = _adoucir(lame, 0.015).difference(_disque(px, py, 0.03))         # parois du pivot >= 0.05
    manche = affinity.rotate(_rect(-0.065, -0.065, 0.62, 0.065, 0.065), -145, origin=(0, 0))
    manche = affinity.translate(manche, px, py)
    return affinity.rotate(_dessus(manche, lame), 20, origin=(0, 0))


def _toque():
    bonnet = unary_union([_disque(-0.25, 0.08, 0.23), _disque(0, 0.22, 0.28), _disque(0.25, 0.08, 0.23),
                          _rect(-0.3, -0.22, 0.3, 0.1)]).intersection(box(-1, -0.22, 1, 1))
    for x in (-0.13, 0.0, 0.13):        # fronces ouvertes sur le jour du bandeau
        bonnet = bonnet.difference(_trait([(x, -0.26), (x, 0.0)], 0.065))
    bandeau = _rect(-0.3, -0.5, 0.3, -0.29, 0.03)
    return unary_union([_adoucir(bonnet, 0.012), bandeau])


def _couverts():
    xf = -0.17
    dents = [_trait([(xf + dx, 0.5 - 0.035), (xf + dx, 0.2)], 0.065, bout="round") for dx in (-0.12, 0, 0.12)]
    tete = Polygon(_arc_pts(xf, 0.2, 0.1525, 180, 360)).union(_rect(xf - 0.1525, 0.2, xf + 0.1525, 0.24))
    col = Polygon([(xf - 0.06, 0.06), (xf + 0.06, 0.06), (xf + 0.045, -0.04), (xf - 0.045, -0.04)])
    manche_f = _trait([(xf, 0.1), (xf, -0.45)], 0.1)
    fourchette = _adoucir(unary_union(dents + [tete, col, manche_f]), 0.012)
    xc = 0.2
    lame = Polygon([(xc + 0.06, 0.5)] + _bezier((xc + 0.06, 0.5), (xc - 0.12, 0.44), (xc - 0.09, -0.02))
                   + [(xc + 0.06, -0.02)])
    couteau = unary_union([lame, _trait([(xc, 0.0), (xc, -0.45)], 0.1)])
    return unary_union([fourchette, _adoucir(couteau, 0.015)])


def _tasse():
    corps = _adoucir(Polygon([(-0.3, 0.12), (0.3, 0.12), (0.24, -0.29), (-0.24, -0.29)]), 0.06)
    anse = _anneau(0.31, -0.06, 0.14, 0.065)
    soucoupe = _rect(-0.42, -0.45, 0.42, -0.36, 0.045)
    vapeur = []
    for x in (-0.13, 0.03, 0.19):
        pts = [(x + 0.035 * math.sin(2 * math.pi * i / 16), 0.21 + 0.27 * i / 16) for i in range(17)]
        vapeur.append(_trait(pts, 0.07))
    return unary_union([corps, anse, soucoupe] + vapeur)


def _casque():
    dome = Polygon([(0.38 * math.cos(math.radians(a)), -0.12 + 0.46 * math.sin(math.radians(a)))
                    for a in range(0, 181, 4)])
    crete = _rect(-0.085, 0.0, 0.085, 0.42, 0.04)
    dome = _dessus(dome, crete)
    bord = _rect(-0.5, -0.32, 0.5, -0.19, 0.06)
    return unary_union([dome, bord])


def _marteau():
    face = _rect(-0.42, 0.26, -0.27, 0.54, 0.025)
    masse = _rect(-0.3, 0.3, 0.14, 0.5)
    haut = _bezier((0.12, 0.5), (0.32, 0.5), (0.39, 0.27))
    bas = _bezier((0.3, 0.27), (0.26, 0.32), (0.12, 0.3))
    panne = Polygon(haut + bas)
    tete = _adoucir(unary_union([face, masse, panne]), 0.015)
    manche = _adoucir(Polygon([(-0.07, 0.3), (0.07, 0.3), (0.085, -0.46), (-0.085, -0.46)]), 0.05)
    return affinity.rotate(_dessus(manche, tete), -40, origin=(0, 0))


def _eclair():
    pts = [(-0.04, 0.5), (0.24, 0.5), (0.07, 0.1), (0.28, 0.1), (-0.14, -0.5), (-0.02, -0.08), (-0.26, -0.08)]
    return _adoucir(Polygon(pts), 0.03)


def _goutte():
    corps = unary_union([_disque(0, -0.18, 0.32), Point(0, 0.5).buffer(0.01)]).convex_hull
    reflet = _trait(_arc_pts(0, -0.18, 0.2, 195, 250), 0.065)
    return _adoucir(corps, 0.02).difference(reflet)


def _coeur():
    gauche = unary_union([_disque(-0.2, 0.12, 0.27), Point(0, -0.46).buffer(0.01)]).convex_hull
    droite = unary_union([_disque(0.2, 0.12, 0.27), Point(0, -0.46).buffer(0.01)]).convex_hull
    return _adoucir(gauche.union(droite), 0.03)


def _coeur_pouls():
    coeur = _coeur()
    pouls = [(-0.66, 0.0), (-0.22, 0.0), (-0.14, 0.16), (-0.03, -0.2), (0.07, 0.07), (0.12, 0.0), (0.66, 0.0)]
    ligne = _trait(pouls, 0.12, jointure="round")       # 0.12 brut ~ 0.083 apres reduction a 1 de large
    dedans = _adoucir(coeur.difference(ligne), 0.02)            # coins du coeur entre les pics arrondis
    dehors = ligne.difference(coeur.buffer(J / 0.7, quad_segs=Q))   # jour J apres la reduction (~0.7)
    return unary_union([dedans, dehors])


def _feuille():
    R, d = 0.625, 0.375
    limbe = _disque(-d, 0, R).intersection(_disque(d, 0, R))
    nervures = [_trait([(0, -0.36), (0, 0.3)], 0.06)]
    for y0, dx, dy in ((-0.16, 0.13, 0.13), (0.06, 0.1, 0.11)):
        for s in (-1, 1):
            nervures.append(_trait([(0, y0), (s * dx, y0 + dy)], 0.055))
    limbe = limbe.difference(unary_union(nervures))
    tige = _trait(_bezier((0, -0.46), (0.0, -0.62), (0.08, -0.72)), T)
    return affinity.rotate(unary_union([_adoucir(limbe, 0.025), tige]), -40, origin=(0, 0))


def _fleur():
    """Corolle de cinq petales en goutte (pointe vers le centre), coeur pose dessus avec un liseré."""
    petales = []
    for i in range(5):
        a = math.radians(90 + 72 * i)
        c, s = math.cos(a), math.sin(a)
        petales.append(unary_union([_disque(0.32 * c, 0.32 * s, 0.135),
                                    _disque(0.05 * c, 0.05 * s, 0.02)]).convex_hull)
    return _dessus(unary_union(petales), _disque(0, 0, 0.11))


def _appareil_photo():
    boitier = _rect(-0.5, -0.38, 0.5, 0.22, 0.07)
    viseur = _adoucir(Polygon([(-0.2, 0.2), (0.2, 0.2), (0.15, 0.35), (-0.15, 0.35)]), 0.02)
    g = boitier.union(viseur).difference(_disque(0, -0.08, 0.21)).union(_disque(0, -0.08, 0.13))
    return g.difference(_rect(-0.42, 0.06, -0.29, 0.125, 0.03))


def _haltere():
    barre = _rect(-0.42, -0.045, 0.42, 0.045)
    disques = []
    for s in (-1, 1):
        disques.append(_rect(min(s * 0.17, s * 0.29), -0.3, max(s * 0.17, s * 0.29), 0.3, 0.04))
        disques.append(_rect(min(s * 0.355, s * 0.455), -0.2, max(s * 0.355, s * 0.455), 0.2, 0.04))
    g = unary_union([barre] + disques)
    return affinity.rotate(_adoucir(g, 0.012), 45, origin=(0, 0))


def _puce():
    corps = _rect(-0.31, -0.31, 0.31, 0.31, 0.04)
    corps = corps.difference(_rect(-0.2, -0.2, 0.2, 0.2).difference(_rect(-0.13, -0.13, 0.13, 0.13)))
    pattes = []
    for p in (-0.17, 0.0, 0.17):
        pattes += [_rect(p - 0.04, 0.3, p + 0.04, 0.5, 0.0), _rect(p - 0.04, -0.5, p + 0.04, -0.3),
                   _rect(0.3, p - 0.04, 0.5, p + 0.04), _rect(-0.5, p - 0.04, -0.3, p + 0.04)]
    return _adoucir(unary_union([corps] + pattes), 0.012)


def _equerre():
    """Equerre et compas cote a cote (jamais croises : ce serait l'embleme maconnique), masses equilibrees."""
    tri = Polygon([(-0.5, -0.5), (0.06, -0.5), (-0.5, 0.4)])
    tri = _adoucir(tri.difference(_adoucir(tri.buffer(-0.095, join_style="mitre"), 0.03)), 0.03)   # pointes rondes
    hx, hy = charniere = (0.32, 0.38)
    pieds = [(0.13, -0.48), (0.51, -0.48)]
    jambes = unary_union([_trait([charniere, p], 0.085) for p in pieds]
                         + [_rect(hx - 0.035, hy, hx + 0.035, 0.52), _disque(hx, hy, 0.085)])
    fond_v = jambes.buffer(0.04, quad_segs=Q).buffer(-0.04, quad_segs=Q)   # creux sous la charniere comble, fond rond
    jambes = _adoucir(fond_v, 0.012).difference(_disque(hx, hy, 0.03))
    return _dessus(tri, jambes)


def _pinceau():
    poils = Polygon(_bezier((-0.1, -0.15), (-0.12, -0.38), (0.0, -0.5)) + _bezier((0.0, -0.5), (0.13, -0.35), (0.1, -0.15)))
    virole = _rect(-0.1, -0.09, 0.1, 0.06, 0.015)
    manche = Polygon([(-0.065, 0.12), (0.065, 0.12), (0.045, 0.5), (-0.045, 0.5)])
    g = unary_union([_adoucir(poils, 0.02), virole, _adoucir(manche, 0.04)])
    return affinity.rotate(g, -45, origin=(0, 0))


def _sac():
    corps = _adoucir(Polygon([(-0.4, -0.5), (0.4, -0.5), (0.35, 0.16), (-0.35, 0.16)]), 0.04)
    anse = _trait(_arc_pts(0, 0.16, 0.19, 0, 180), T)
    trous = [_disque(x, 0.06, 0.035) for x in (-0.19, 0.19)]
    return unary_union([corps, anse]).difference(unary_union(trous))


_DESSINS = {
    "balance": _balance, "colonne": _colonne, "maison": _maison, "cle": _cle, "cle_plate": _cle_plate,
    "engrenage": _engrenage, "garage": _garage, "voiture": _voiture, "ciseaux": _ciseaux, "rasoir": _rasoir,
    "toque": _toque, "couverts": _couverts, "tasse": _tasse, "casque": _casque, "marteau": _marteau,
    "eclair": _eclair, "goutte": _goutte, "coeur_pouls": _coeur_pouls, "feuille": _feuille, "fleur": _fleur,
    "appareil_photo": _appareil_photo, "haltere": _haltere, "puce": _puce, "equerre": _equerre,
    "pinceau": _pinceau, "sac": _sac,
}


# ================================================================== normalisation
def _polys(g):
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    return [p for h in getattr(g, "geoms", []) for p in _polys(h)]


def _normaliser(g):
    """Valide, sans miettes, centre sur sa boite englobante, plus grand cote = 1, contours orientes."""
    ps = _polys(make_valid(g))
    total = sum(p.area for p in ps)
    ps = [p for p in ps if p.area >= PIECE_MIN * total]
    g = unary_union(ps)
    x0, y0, x1, y1 = g.bounds
    k = 1.0 / max(x1 - x0, y1 - y0)
    g = affinity.scale(affinity.translate(g, -(x0 + x1) / 2, -(y0 + y1) / 2), k, k, origin=(0, 0))
    ps = [orient(p, 1.0) for p in _polys(g)]
    return ps[0] if len(ps) == 1 else MultiPolygon(ps)


@lru_cache(maxsize=None)
def picto(nom):
    """Pictogramme `nom` (cle de PICTOS) : Polygon / MultiPolygon centre en (0, 0), plus grand cote = 1."""
    if nom not in _DESSINS:
        raise ValueError(f"pictogramme inconnu : {nom}")
    return _normaliser(_DESSINS[nom]())
