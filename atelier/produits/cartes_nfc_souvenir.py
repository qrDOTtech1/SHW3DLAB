"""CARTE SOUVENIR (particuliers) : un objet a offrir, puce NFC noyee et QR au dos, qui ouvre un souvenir (musique, video,
album photo, message). Quatre modeles dessines par nous : notre chanson, mariage, naissance, voyage.

Le recto est entierement en relief dans la couleur 2 : UNE pause de couleur pour le dessin, une autre (3 premieres
couches) pour que le QR du dos se lise ; aucune machine multicolore. Aucun logo ni code de service de musique.
Tout est en millimetres, centre sur (0, 0). Utilise par cartes_nfc.py (objet « souvenir »).
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box as sbox
from shapely.ops import unary_union

ETROITE = "bebas"                   # police de repli d'une ligne trop longue (capitales condensees)
CAP_NOM, CAP_LIGNE = 5.5, 4.0       # capitales minimales (memes regles que les autres objets)

NOIR, BLANC = ["Noir", "#1d1d1f"], ["Blanc", "#f4f2ee"]
# couleurs conseillees : TOUJOURS dessin clair sur fond fonce. Le QR du dos est alors fait de modules sombres creuses, lus
# meme avec les ombres ; a l'inverse ce sont les cases claires qui sont creusees et les ombres les mangent (mesure 19/12).
MODELES = {
    "chanson": {
        "nom": "Notre chanson", "idee": "Un disque et une barre de lecture : le titre, les prénoms, une date.",
        "dims": (66.0, 110.0), "largeur_texte": 57.0, "couleurs": [NOIR, ["Rouge", "#d7263d"]],
        "champs": ("Le titre", "Les prénoms", "Une date ou un mot"),
        "exemple": {"nom": "Notre chanson", "ligne2": "Léa & Tom", "ligne3": "14 février 2021"},
        "police": "bebas", "police2": "candara_gras",
        "dos": {"nfc_x": 0.0, "nfc_y": 27.0, "qr_pos": "b", "qr_dy": 6.0, "qr_taille": 32.0}},
    "mariage": {
        "nom": "Mariage", "idee": "Une arche, deux alliances, les prénoms, la date et le lieu.",
        "dims": (72.0, 112.0), "largeur_texte": 56.0, "couleurs": [["Vert sapin", "#1f5f3f"], ["Crème", "#efe6d2"]],
        "champs": ("Les deux prénoms", "La date", "Le lieu"),
        "exemple": {"nom": "Camille & Louis", "ligne2": "12 juin 2027", "ligne3": "Vannes"},
        "police": "lobster", "police2": "candara_gras",
        "dos": {"nfc_x": 0.0, "nfc_y": 24.0, "qr_pos": "b", "qr_dy": 6.0, "qr_taille": 32.0}},
    "naissance": {
        "nom": "Naissance", "idee": "Un nuage à suspendre : lune, étoiles, prénom, date, poids et taille.",
        "dims": (106.0, 80.0), "largeur_texte": 60.0, "couleurs": [["Bleu", "#1f6feb"], BLANC],
        "champs": ("Le prénom", "La date", "Le poids et la taille"),
        "exemple": {"nom": "Jules", "ligne2": "14 mars 2027", "ligne3": "3,250 kg · 50 cm"},
        "police": "pacifico", "police2": "candara_gras",
        "dos": {"nfc_x": 26.0, "nfc_y": -9.0, "qr_pos": "c", "qr_dx": 14.0, "qr_dy": -9.0, "qr_taille": 26.0}},
    "voyage": {
        "nom": "Voyage", "idee": "Un grand timbre dentelé : montagnes, eau, le lieu et ses coordonnées.",
        "dims": (100.0, 76.0), "largeur_texte": 58.0, "couleurs": [["Bleu nuit", "#1f2a44"], BLANC],
        "champs": ("Le lieu", "Les coordonnées", "Une date ou un mot"),
        "exemple": {"nom": "LAC D'ANNECY", "ligne2": "45,86° N · 6,17° E", "ligne3": "Été 2026"},
        "police": "bebas", "police2": "segoe_gras",
        "dos": {"nfc_x": 24.0, "nfc_y": 0.0, "qr_pos": "c", "qr_dx": 20.0, "qr_dy": 0.0, "qr_taille": 32.0}},
}


# ------------------------------------------------------------------ outils de dessin
def _rond(x, y, r):
    return Point(x, y).buffer(r, 64)


def _anneau(x, y, r, t):
    return _rond(x, y, r + t / 2).difference(_rond(x, y, r - t / 2))


def _trait(pts, t):
    return LineString(pts).buffer(t / 2, 12)


def _barre(x0, x1, y, t):
    return _trait([(x0, y), (x1, y)], t)


def _rect(w, h, r):
    return sbox(-w / 2 + r, -h / 2 + r, w / 2 - r, h / 2 - r).buffer(r, 24)


def coeur(x, y, l):
    """Coeur de largeur l, centre en (x, y)."""
    t = np.linspace(0, 2 * math.pi, 160, endpoint=False)
    p = Polygon(np.c_[16 * np.sin(t) ** 3, 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)]).buffer(0)
    b = p.bounds
    p = affinity.translate(p, -(b[0] + b[2]) / 2, -(b[1] + b[3]) / 2)
    k = l / (b[2] - b[0])
    return affinity.translate(affinity.scale(p, k, k, origin=(0, 0)), x, y)


def _etoile(x, y, r, creux=0.45, n=5, arrondi=0.3):
    pts = [((r if i % 2 == 0 else r * creux) * math.sin(math.pi * i / n), (r if i % 2 == 0 else r * creux) * math.cos(math.pi * i / n))
           for i in range(2 * n)]
    return affinity.translate(Polygon(pts).buffer(-arrondi, 8).buffer(arrondi, 8), x, y)


def _feuille(x, y, angle, l, e):
    """Feuille en amande, base en (x, y), longueur l, largeur e."""
    R = (l * l / 4 + e * e / 4) / e                       # intersection de 2 disques
    g = Point(l / 2, R - e / 2).buffer(R, 96).intersection(Point(l / 2, e / 2 - R).buffer(R, 96))
    return affinity.translate(affinity.rotate(g, angle, origin=(0, 0)), x, y)


def _rameau(sens):
    """Rameau qui part du centre vers l'exterieur (sens = 1 a droite, -1 a gauche), tige et feuilles alternees."""
    t = np.linspace(0, 1, 30)
    x, y = 3.2 + 20.5 * t, 6.5 * t ** 2
    parts = [_trait(np.c_[x, y], 1.0)]
    for i, u in enumerate((0.16, 0.36, 0.56, 0.76)):
        px, py = 3.2 + 20.5 * u, 6.5 * u ** 2
        pente = math.degrees(math.atan2(13.0 * u, 20.5))
        parts += [_feuille(px, py, pente + 50, 6.2, 2.6), _feuille(px + 1.6, py, pente - 50, 5.4, 2.4)]
    parts.append(_feuille(x[-1], y[-1], 36, 6.0, 2.6))
    g = unary_union(parts)
    return g if sens > 0 else affinity.scale(g, -1, 1, origin=(0, 0))


# ------------------------------------------------------------------ formes
@lru_cache(maxsize=8)
def contour(cle):
    """Contour de la plaque, allege a 0,02 mm (invisible) : sans cela, les 70 demi-ronds du timbre coutent 40 s."""
    return _contour(cle).simplify(0.02)


def _contour(cle):
    W, H = MODELES[cle]["dims"]
    if cle == "chanson":
        return _rect(W, H, 8.0)
    if cle == "mariage":                                   # arche : plein cintre, pied aux coins doux
        g = _rond(0, H / 2 - W / 2, W / 2).union(sbox(-W / 2, -H / 2, W / 2, H / 2 - W / 2))
        return g.buffer(-4, 24).buffer(4, 24)
    if cle == "naissance":
        g = unary_union([_rond(-31, -8, 22), _rond(32, -9, 21), _rond(-9, 22, 28), _rond(18, 14, 23), sbox(-31, -30, 32, 4)])
        g = g.buffer(3, 24).buffer(-3, 24)                 # creux adoucis (solides, sans angle rentrant vif)
        b = g.bounds
        return affinity.translate(g, -(b[0] + b[2]) / 2, -(b[1] + b[3]) / 2)
    g = sbox(-W / 2, -H / 2, W / 2, H / 2)                 # timbre : demi-ronds reguliers, un a chaque coin
    trous = []
    for L, coord in ((W, lambda s, u: (u, s * H / 2)), (H, lambda s, u: (s * W / 2, u))):
        n = int(round(L / 5.4))
        for s in (-1, 1):
            trous += [_rond(*coord(s, -L / 2 + L * i / n), 1.65) for i in range(n + 1)]
    g = g.difference(unary_union(trous))
    return g.buffer(-0.35, 12).buffer(0.35, 12)            # pointes entre deux demi-ronds legerement arrondies


def trou(cle):
    """Trou du ruban (naissance) : (x, y, rayon), sinon None."""
    if cle != "naissance":
        return None
    b = contour(cle).bounds
    g = contour(cle)
    haut = max(g.exterior.coords, key=lambda c: c[1])
    return (haut[0], b[3] - 5.0, 2.2)


# ------------------------------------------------------------------ dessin du recto
class _Feuille:
    """Recto en cours : dessin (polygones), textes places, remarques bloquantes."""

    def __init__(self, ligne, polices, q):
        self._ligne, self.pol, self.q = ligne, polices, q
        self.dessin, self.textes, self.info, self.rem = [], [], [], []

    def ajoute(self, *g):
        self.dessin += g

    def texte(self, t, y, largeur, cap_max, cap_min, police, x=0.0, ancre="c"):
        """Une ligne centree sur la hauteur de capitale y (milieu), la plus grande possible ; jamais sous cap_min."""
        if not t:
            return None
        cap_base = cap_min
        cap_min = max(cap_min, self.pol.get(police, 0.0))
        cap = max(cap_max, cap_min)
        while True:
            g = self._ligne(t, police, round(cap, 2))
            if g.is_empty:
                self.rem.append(f"Le texte : trop grand pour tenir en restant lisible (« {t} » ne se dessine pas dans cette police).")
                return None
            b = g.bounds
            if b[2] - b[0] <= largeur or cap <= cap_min + 1e-6:
                break
            cap = max(cap_min, min(cap - 0.1, cap * largeur / (b[2] - b[0])))
        if b[2] - b[0] > largeur + 0.05 and police != ETROITE:     # trop long : police etroite plutot qu'un refus
            return self.texte(t, y, largeur, cap_max, cap_base, ETROITE, x, ancre)
        if b[2] - b[0] > largeur + 0.05:
            self.rem.append(f"Le texte : trop grand pour tenir en restant lisible (« {t} ») : raccourcis-le.")
        dx = x - (b[0] + b[2]) / 2 if ancre == "c" else x - b[0]
        g = affinity.translate(g, dx, y - cap / 2)
        self.textes.append((t, g))
        self.info.append({"texte": t, "police": police, "capitales_mm": round(cap, 2)})
        return g


def _chanson(f, q):
    y0 = 25.0
    disque = _rond(0, y0, 24.0)
    for r in (21.4, 18.8, 16.2, 13.6):                     # sillons interrompus : deux reflets de lumiere
        for a in (25, 205):
            t = np.radians(np.linspace(a, a + 130, 60))
            disque = disque.difference(_trait(np.c_[r * np.cos(t), y0 + r * np.sin(t)], 0.75))
    disque = disque.difference(_rond(0, y0, 10.2)).union(coeur(0, y0 - 0.2, 12.5))
    f.ajoute(disque)
    f.texte(q["nom"], -7.8, 57, 8.2, CAP_NOM, q["police"])
    f.texte(q["ligne2"], -17.6, 57, 4.8, CAP_LIGNE, q["police2"])
    f.ajoute(_barre(-26, 26, -25.0, 0.9), _barre(-26, -4, -25.0, 2.0), _rond(-4, -25.0, 2.5))
    y = -35.0                                              # precedent, lecture, suivant : dessins simples, a nous
    f.ajoute(_rond(0, y, 5.8).difference(Polygon([(-1.7, y - 2.9), (-1.7, y + 2.9), (3.2, y)])))
    for s in (-1, 1):
        f.ajoute(Polygon([(s * 13.0, y - 2.9), (s * 13.0, y + 2.9), (s * 17.6, y)]).buffer(0.2, 6),
                 sbox(min(s * 18.5, s * 19.7), y - 3.0, max(s * 18.5, s * 19.7), y + 3.0))
    f.texte(q["ligne3"], -47.0, 57, 4.4, CAP_LIGNE, q["police2"])


def _mariage(f, q):
    c = contour("mariage")
    f.ajoute(c.buffer(-2.6, 32).difference(c.buffer(-3.6, 32)))
    a, b = (-5.2, 39.0), (5.2, 39.0)                       # alliances entrelacees : chacune passe dessus puis dessous
    r, t, jour = 8.4, 2.0, 0.8
    A, B = _anneau(*a, r, t), _anneau(*b, r, t)
    haut, bas = sbox(-30, 39, 30, 60), sbox(-30, 10, 30, 39)
    A1 = A.difference(_anneau(*b, r, t + 2 * jour).intersection(haut).intersection(_rond(0, 45.6, 4)))
    B1 = B.difference(_anneau(*a, r, t + 2 * jour).intersection(bas).intersection(_rond(0, 32.4, 4)))
    f.ajoute(A1, B1)
    noms = [x.strip() for x in re.split(r"\s+(?:&|et|\+)\s+", q["nom"], maxsplit=1)]
    if len(noms) == 2 and all(noms):
        f.texte(noms[0], 17.0, 56, 8.6, CAP_NOM, q["police"])
        f.texte("&", 4.6, 20, 6.2, CAP_NOM, q["police"])
        f.texte(noms[1], -8.0, 56, 8.6, CAP_NOM, q["police"])
        f.ajoute(_barre(-20, -7, 4.6, 0.9), _barre(7, 20, 4.6, 0.9))
    else:
        f.texte(q["nom"], 6.0, 58, 9.0, CAP_NOM, q["police"])
    f.texte(q["ligne2"], -22.0, 56, 5.2, CAP_LIGNE, q["police2"])
    f.texte(q["ligne3"], -31.0, 56, 4.6, CAP_LIGNE, q["police2"])
    f.ajoute(*(affinity.translate(_rameau(s), 0, -46.5) for s in (-1, 1)), coeur(0, -45.8, 4.4))


def _naissance(f, q):
    c = contour("naissance")
    ligne = c.buffer(-2.9, 32).exterior                    # couture : tirets reguliers le long du nuage
    n = max(8, int(round(ligne.length / 5.6)))
    pas = ligne.length / n
    from shapely.ops import substring
    tirets = [substring(ligne, i * pas, i * pas + 3.3).buffer(0.5, 8) for i in range(n)]
    f.ajoute(*tirets)
    tx, ty, _ = trou("naissance")
    f.dessin = [g.difference(_rond(tx, ty, 5.2)) for g in f.dessin]      # la couture s'interrompt autour du trou
    lune = _rond(-15, 17.5, 8.2).difference(_rond(-11.2, 19.7, 6.9)).buffer(-0.35, 12).buffer(0.35, 12)
    f.ajoute(lune, _etoile(1.5, 20.5, 4.4), _etoile(13.5, 15.5, 3.2), _etoile(21.5, 19.5, 2.6))
    f.texte(q["nom"], -1.6, 60, 9.8, CAP_NOM, q["police"])
    f.texte(q["ligne2"], -17.0, 72, 5.2, CAP_LIGNE, q["police2"])
    f.texte(q["ligne3"], -26.4, 64, 4.8, CAP_LIGNE, q["police2"])


def _voyage(f, q):
    W, H = MODELES["voyage"]["dims"]
    cadre = _rect(W - 9, H - 9, 1.5)
    f.ajoute(cadre.difference(_rect(W - 11, H - 11, 0.9)))
    fen = sbox(-42.5, -4.0, 42.5, 30.5)                    # la vue : soleil, montagne enneigee, eau
    sol = _rond(20, 20.5, 6.2)
    rayons = [_trait([(20 + 8.2 * math.cos(a), 20.5 + 8.2 * math.sin(a)), (20 + 10.4 * math.cos(a), 20.5 + 10.4 * math.sin(a))], 1.0)
              for a in np.radians(np.arange(0, 360, 45))]
    m1 = Polygon([(-42, 6), (-19, 28), (6, 6)])
    m2 = Polygon([(-8, 6), (10, 18.5), (28, 6)])
    m1 = m1.difference(_trait([(-29, 17.0), (-24.2, 20.6), (-21.6, 18.4), (-18.6, 21.4), (-15.6, 18.4), (-13.0, 20.4), (-8.5, 16.6)], 1.0))
    m2 = m2.difference(m1.buffer(0.8, 4))
    soleil = sol.difference(m2.buffer(0.8, 4))
    f.ajoute(m1, m2, soleil, *(x for x in rayons if x.distance(m2) > 0.9))
    for k, (x0, x1) in enumerate(((-42, 42), (-36, 38), (-42, 30))):      # vagues
        x = np.linspace(x0, x1, 160)
        f.ajoute(_trait(np.c_[x, 3.0 - 3.1 * k + 0.6 * np.sin(x * 2 * math.pi / 10.5 + k * 1.7)], 1.2).intersection(fen))
    f.texte(q["nom"], -12.0, 58, 7.0, CAP_NOM, q["police"], x=-41.5, ancre="g")
    f.texte(q["ligne2"], -20.6, 58, 4.4, CAP_LIGNE, q["police2"], x=-41.5, ancre="g")
    f.texte(q["ligne3"], -27.9, 58, 4.2, CAP_LIGNE, q["police2"], x=-41.5, ancre="g")
    cx, cy = 30.5, -19.0                                   # rose des vents
    f.ajoute(_anneau(cx, cy, 9.6, 1.0), _etoile(cx, cy, 7.8, 0.28, 4, 0.2))


_DESSINS = {"chanson": _chanson, "mariage": _mariage, "naissance": _naissance, "voyage": _voyage}


def recto(cle, q, ligne, propre, police_min):
    """-> (dessin, texte, bilan des lignes, remarques). `ligne` et `propre` : outils de cartes_nfc (lettres imprimables)."""
    f = _Feuille(ligne, police_min, q)
    _DESSINS[cle](f, q)
    dessin = propre(unary_union(f.dessin), 0.2, 0.3)
    for i, (t, g) in enumerate(f.textes):                  # rien ne colle : ni au dessin, ni a une autre ligne
        if g.distance(dessin) < 0.8 or any(g.distance(h) < 0.5 for _, h in f.textes[i + 1:]):
            f.rem.append(f"Le texte touche un autre élément (« {t} ») : raccourcis-le ou change de police.")
    return dessin, propre(unary_union([g for _, g in f.textes]), 0.2, 0.05) if f.textes else Polygon(), f.info, f.rem
