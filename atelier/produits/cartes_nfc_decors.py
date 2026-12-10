"""EFFETS DE SURFACE des cartes NFC (en plus des motifs communs d'atelier/noyau/motifs.py).

Contrat (utilise par atelier/produits/cartes_nfc.py, _champ_motif) :
    MOTIFS_NFC : dict cle -> libelle francais
    TAILLES    : dict cle -> taille de cellule conseillee (mm)
    champ(nom, X, Y, taille, rotation, centre=(0, 0), boite=(x0, y0, x1, y1)) -> ndarray bool
        X, Y : grilles numpy en mm (repere de la face, recto vu de dessus) ;
        True = matiere HAUTE (en relief : ce qui depasse ; en grave : ce qui reste au niveau de la face) ;
        taille : taille de cellule en mm (2,5 a 30) ; rotation en degres ;
        centre : position de la pastille NFC (ondes, rosaces) ; boite : rectangle de la zone (degrades).
Le moteur nettoie ensuite le raster (ouverture / fermeture 0,4 mm) : un motif doit garder ses traits >= 0,5 mm.

Imprimabilite : traits ET creux sont dessines en mm (TRAIT, JOUR) et non en fraction de cellule ; le motif reste
imprimable en relief comme en grave quand on reduit la taille. Rapidite : les attributs aleatoires (graines, pistes,
eclats) se tirent une fois par noeud d'un petit treillis puis se lisent par pixel ; les bruits lisses se calculent sur
une grille lache puis s'interpolent. Deterministe : meme entree, meme sortie, sans tirage.
"""
from __future__ import annotations

import math

import numpy as np

from atelier.noyau.motifs import _hash2

TRAIT = 0.7          # trait le plus fin dessine (mm) : survit a l'ouverture de 0,4 mm du moteur
JOUR = 0.7           # creux le plus etroit dessine (mm) : survit a la fermeture (et a l'ouverture en grave)

MOTIFS_NFC: dict[str, str] = {
    "guilloche": "Guilloché (billet)",
    "topographie": "Lignes de niveau",
    "tole": "Tôle larmée",
    "trame": "Trame dégradée",
    "carbone": "Fibre de carbone",
    "rayures": "Rayures tennis",
    "art_deco": "Éventails Art déco",
    "toile": "Toile de lin",
    "circuit": "Circuit imprimé",
    "ondes": "Ondes NFC",
    "marbre": "Marbre veiné",
    "terrazzo": "Terrazzo",
}
TAILLES: dict[str, float] = {
    "guilloche": 3.0, "topographie": 3.5, "tole": 5.0, "trame": 3.0, "carbone": 3.0, "rayures": 3.0,
    "art_deco": 8.0, "toile": 2.5, "circuit": 3.0, "ondes": 3.0, "marbre": 4.0, "terrazzo": 6.0,
}


# ------------------------------------------------------------------ grille, traits, bruits
class _Grille:
    """Pas (mm) des deux axes de la grille de calcul ; None si les points ne forment pas une grille 2D reguliere."""

    def __init__(self, X, Y):
        self.pas = None
        if X.ndim == 2 and min(X.shape) >= 2:
            self.pas = (math.hypot(X[1, 0] - X[0, 0], Y[1, 0] - Y[0, 0]) or 1.0,
                        math.hypot(X[0, 1] - X[0, 0], Y[0, 1] - Y[0, 0]) or 1.0)

    def gradient(self, f):
        """Gradient de f par mm le long des deux axes de la grille (differences centrees)."""
        if self.pas is None:
            return np.zeros_like(f), np.zeros_like(f)
        gi, gj = np.gradient(f)
        return gi / self.pas[0], gj / self.pas[1]

    def pente(self, f):
        """Norme du gradient de f par mm."""
        if self.pas is None:
            return np.ones_like(f)
        return np.hypot(*self.gradient(f)) + 1e-9

    def au_trait(self, f, m):
        """Valeur du champ lisse m au MILIEU du trait de f (f = entier) le plus proche : constante sur l'epaisseur du
        trait, un masque lu ainsi coupe un trait en travers, jamais dans sa longueur (pas de lambeau trop fin)."""
        fi, fj = self.gradient(f)
        mi, mj = self.gradient(m)
        return m - (f - np.round(f)) / (fi * fi + fj * fj + 1e-12) * (fi * mi + fj * mj)

    def doux(self, fn, u, v, mm):
        """fn(u, v) d'un champ LISSE calcule tous les `mm` mm puis interpole (bilineaire) : exact aux noeuds, ecart
        invisible devant un trait, 10 a 50 fois plus rapide qu'un calcul par pixel."""
        if self.pas is None:
            return fn(u, v)
        ki, kj = max(1, int(mm / self.pas[0] + 1e-6)), max(1, int(mm / self.pas[1] + 1e-6))
        if ki == kj == 1:
            return fn(u, v)
        ni, nj = u.shape
        si, sj = np.unique(np.r_[0:ni:ki, ni - 1]), np.unique(np.r_[0:nj:kj, nj - 1])
        g = fn(u[np.ix_(si, sj)], v[np.ix_(si, sj)])       # fn peut rendre plusieurs champs empiles (axe 0)
        return _interp(_interp(g, si, ni, -2), sj, nj, -1)


def _interp(a, src, n, axe):
    """Interpolation lineaire le long de `axe` : valeurs connues aux indices `src` (croissants), rendues sur 0..n-1."""
    if len(src) < 2:
        return np.repeat(a, n, axis=axe)
    pos = np.arange(n)
    s = np.clip(np.searchsorted(src, pos, side="right") - 1, 0, len(src) - 2)
    w = ((pos - src[s]) / (src[s + 1] - src[s])).astype(np.float32)
    forme = [1] * a.ndim
    forme[axe] = n
    a0, a1 = np.take(a, s, axe), np.take(a, s + 1, axe)
    return a0 + (a1 - a0) * w.reshape(forme)


_TOURS = [(math.cos(a), math.sin(a)) for a in (0.0, 0.61, 1.27, 2.03, 2.71, 0.37)]


def _bruit(x, y):
    """Bruit de valeur lisse 0..1 (meme formule et memes valeurs aux noeuds entiers que motifs._bruit), en float32 et
    avec un seul tirage par noeud (treillis) : plusieurs fois plus rapide."""
    xi, yi = np.floor(x), np.floor(y)
    i0, j0, I, J = _treillis(xi, yi, 1)
    nj = I.shape[1]
    h = _hash2(I, J).astype(np.float32).ravel()
    k = _indice(xi, yi, i0, j0, nj)
    xf, yf = x - xi, y - yi
    a, b, c, d = h[k], h[k + nj], h[k + 1], h[k + nj + 1]
    u, v = xf * xf * (3 - 2 * xf), yf * yf * (3 - 2 * yf)
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v


def _fbm(x, y, o=4, graine=0.0):
    """Bruit fractal 0..1 (bruit de valeur), chaque octave tournee : aucun alignement sur les axes."""
    x, y = np.asarray(x, np.float32), np.asarray(y, np.float32)
    s, a, f, tot = 0.0, 0.5, 1.0, 0.0
    for k in range(o):
        c, sn = _TOURS[k % len(_TOURS)]
        s = s + a * _bruit((x * c - y * sn) * f + graine + 3.7 * k, (x * sn + y * c) * f - 0.7 * graine + 1.9 * k)
        tot += a
        f *= 2.03
        a *= 0.5
    return s / tot


def _treillis(i, j, marge=2):
    """Petit treillis entier couvrant les cellules (i, j) : (i0, j0, I, J). Un attribut se tire une fois par noeud puis
    se lit par pixel (np.take) ; il ne depend que du noeud, pas de l'etendue de la grille."""
    i0, j0 = int(np.floor(i.min())) - marge, int(np.floor(j.min())) - marge
    I, J = np.meshgrid(np.arange(i0, int(np.floor(i.max())) + marge + 1, dtype=float),
                       np.arange(j0, int(np.floor(j.max())) + marge + 1, dtype=float), indexing="ij")
    return i0, j0, I, J


def _indice(i, j, i0, j0, nj):
    """Indice plat dans un treillis (i0, j0, nj colonnes) des cellules (i, j)."""
    return (i - i0).astype(np.intp) * nj + (j - j0).astype(np.intp)


def _voronoi(x, y, graine=0.0):
    """Cellules de Voronoi, une graine par cellule unite : (f1, f2, k1, k2, gx, gy) ; f1 <= f2 distances a la 1re et a
    la 2e graine, k1, k2 leurs indices dans gx, gy. Une graine ne depend que de sa cellule : ses attributs se tirent
    sur (gx, gy) puis se lisent par k1, d'un appel a l'autre."""
    x, y = np.asarray(x, np.float32), np.asarray(y, np.float32)
    xi, yi = np.floor(x), np.floor(y)
    i0, j0, I, J = _treillis(xi, yi)
    nj = I.shape[1]
    gx = (I + 0.08 + 0.84 * _hash2(I * 1.13 + graine, J * 0.91 - 3.7)).ravel()
    gy = (J + 0.08 + 0.84 * _hash2(J * 1.07 + 17.3, I * 0.97 - 4.1 + graine)).ravel()
    gx32, gy32 = gx.astype(np.float32), gy.astype(np.float32)
    base = _indice(xi, yi, i0, j0, nj)
    f1, f2 = np.full(x.shape, 99.0, np.float32), np.full(x.shape, 99.0, np.float32)
    k1, k2 = base.copy(), base.copy()
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            k = base + (di * nj + dj)
            dx, dy = x - gx32[k], y - gy32[k]
            d = dx * dx
            d += dy * dy
            premier, second = d < f1, d < f2
            np.copyto(k2, k1, where=premier)                  # l'ancien 1er devient 2e
            np.copyto(k2, k, where=second & ~premier)
            np.copyto(k1, k, where=premier)
            np.minimum(f2, np.maximum(f1, d), out=f2)
            np.minimum(f1, d, out=f1)
    return np.sqrt(f1), np.sqrt(f2), k1, k2, gx, gy


def _traits(f, pente, largeur):
    """Lignes f = entier, de `largeur` mm (ecart a l'entier le plus proche / pente = distance estimee)."""
    return np.abs(f - np.round(f)) < 0.5 * largeur * pente


def _boite_ronde(lon, lar, demi_long, demi_larg, rayon):
    """Rectangle a coins arrondis centre (coordonnees en mm)."""
    rayon = np.minimum(rayon, demi_larg)
    dx, dy = np.abs(lon) - (demi_long - rayon), np.abs(lar) - (demi_larg - rayon)
    return np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0) < rayon


# ------------------------------------------------------------------ effets
def _guilloche(u, v, t, g):
    """Rosace de billet : deux familles de cercles ondules en opposition de phase (amplitude 0,75 pas) qui s'entrelacent
    en mailles autour de la pastille ; un trait tous les `t` mm le long d'un rayon, epaisseur constante. Pres du
    centre l'amplitude se reduit (pente bornee) : la rosace naît de cercles purs."""
    r = np.hypot(u, v)
    th = np.arctan2(v, u)
    n = 2 * max(3, int(round(2 * math.pi * 25.0 / (3.2 * t) / 2)))     # ondes par tour : ~3,2 pas a 25 mm
    a = np.minimum(0.75 * t, 1.45 * r / n)
    o = a * np.sin(n * th)
    f1, f2 = (r + o) / t, (r - o) / t
    return _traits(f1, g.pente(f1), TRAIT) | _traits(f2, g.pente(f2), TRAIT)


def _topographie(u, v, t, g):
    """Courbes de niveau d'un relief : une courbe tous les ~t mm, une maitresse plus grasse toutes les 5 ; les
    intermediaires s'effacent dans les pentes raides (comme sur une carte), la ou elles se toucheraient."""
    s = 10.0 * t
    K = s / (0.437 * t)                                   # pente mediane du relief : 0,437 / s -> une courbe tous les t

    def relief(a, b):
        a, b = a / s, b / s
        return _fbm(a + 0.4 * _fbm(a, b, 3, 5.2), b + 0.4 * _fbm(a, b, 3, 1.3), 3, 11.0)

    d = 0.05                                              # pente par differences finies du relief lisse : continue
    h = g.doux(relief, u, v, 0.4)
    p = K * np.hypot(g.doux(relief, u + d, v, 0.4) - h, g.doux(relief, u, v + d, 0.4) - h) / d + 1e-9
    f = K * h
    raide = g.au_trait(f, p) > 1.0 / (TRAIT + JOUR + 0.1)  # courbes trop serrees : lu au milieu du trait
    return (_traits(f, p, TRAIT) & ~raide) | _traits(f / 5, p / 5, 1.5 * TRAIT)


def _tole(u, v, t, g):
    """Tole larmee : grains en lentille sur une grille a 45 deg, alternes a 90 deg en damier (la pointe d'un grain vise
    le flanc de son voisin)."""
    c = 0.70710678
    a, b = (u + v) * c / t, (v - u) * c / t
    i, j = np.floor(a + 0.5), np.floor(b + 0.5)
    x, y = (a - i) * t, (b - j) * t
    croise = np.mod(i + j, 2) == 1
    lon, lar = np.where(croise, y, x), np.where(croise, x, y)
    demi_larg = max(0.5 * TRAIT + 0.2, 0.11 * t)
    return np.abs(lar) < demi_larg * np.clip(1 - (lon / (0.62 * t)) ** 2, 0, 1) ** 0.6


def _trame(u, v, t, etendue):
    """Trame de demi-teinte (grille a 45 deg) : points qui grossissent le long de u d'un bord de la zone a l'autre,
    jusqu'a devenir des trous (forme « euclidienne » : jamais de point ni de trou plus petit que l'imprimable)."""
    c = 0.70710678
    a, b = (u + v) * c / t, (v - u) * c / t
    fa, fb = a - np.floor(a) - 0.5, b - np.floor(b) - 0.5
    d1 = np.hypot(fa, fb)                                 # au point de trame
    d2 = np.hypot(0.5 - np.abs(fa), 0.5 - np.abs(fb))     # au coin de cellule (centre des trous)
    bas = min(0.45, 0.62 / t)                             # point de ~0,9 mm de diametre
    pos = np.clip((u - etendue[0]) / max(etendue[1] - etendue[0], 1e-9), 0, 1)
    return d1 / (d1 + d2 + 1e-12) < bas + (1 - 2 * bas) * pos


def _carbone(u, v, t, g):
    """Serge 2/2 tissee : chaque meche passe sur deux, sous deux ; meches visibles = barrettes de 1 x 2 cellules,
    rainurees dans le sens des fibres."""
    i, j = np.floor(u / t), np.floor(v / t)
    m = np.mod(i + j, 4)
    chaine = m < 2                                        # meche verticale dessus
    dec = np.where(chaine, m, m - 2)
    lon = np.where(chaine, v - (j - dec + 1) * t, u - (i - dec + 1) * t)
    lar = np.where(chaine, u - (i + 0.5) * t, v - (j + 0.5) * t)
    demi = 0.5 * (t - JOUR)
    meche = _boite_ronde(lon, lar, t - 0.5 * JOUR, demi, 0.45)
    k = max(1, int((2 * demi + JOUR) // (TRAIT + JOUR)))  # fibres par meche
    if k == 1:
        return meche
    pas = (2 * demi + JOUR) / k
    q = np.clip(np.round((lar + demi + 0.5 * JOUR) / pas), 1, k - 1)
    return meche & (np.abs(lar + demi + 0.5 * JOUR - q * pas) >= 0.5 * JOUR)


def _rayures(u, v, t, g):
    """Rayures tennis : fines rayures paralleles regulieres, une tous les t mm."""
    w = min(max(TRAIT, 0.12 * t), 1.4)
    return np.abs(u - t * np.round(u / t)) < 0.5 * w


def _art_deco(u, v, t, g):
    """Eventails Art deco en ecailles : demi-disques de rayon t en rangees decalees (le rang du bas passe devant) ;
    chacun a un double liseré, des rayons et un coeur plein (arcs concentriques seuls si l'eventail est petit)."""
    R, H = t, 0.6 * t
    rang = np.floor(v / H)
    dist, ang = np.full(u.shape, R), np.zeros(u.shape)
    fait = np.zeros(u.shape, bool)
    for dr in (-2, -1, 0):                               # du premier plan vers l'arriere
        rr = rang + dr
        cy = rr * H
        dec = np.mod(rr, 2) * R
        cx = np.floor((u - dec) / (2 * R) + 0.5) * 2 * R + dec
        d = np.hypot(u - cx, v - cy)
        ok = ~fait & (d < R) & (v >= cy)
        dist = np.where(ok, d, dist)
        ang = np.where(ok, np.arctan2(u - cx, v - cy), ang)
        fait |= ok
    e = TRAIT + JOUR
    liseres = (dist >= R - TRAIT) | ((dist >= R - e - TRAIT) & (dist < R - e))
    fin_rayons = R - 2 * e
    n = max(3, int(math.pi * 0.5 * fin_rayons / e))         # rayons : un jour plein a mi-longueur
    debut = e * n / math.pi                                   # ou deux rayons voisins sont a un pas d'imprimable
    if fin_rayons - debut < 1.2:                              # eventail trop petit : arcs concentriques
        k = (R - 0.5 * TRAIT - dist) / e
        return fait & ((np.abs(k - np.round(k)) * e < 0.5 * TRAIT) | (dist < 0.5 * e))
    pas = math.pi / n
    phi = ang + 0.5 * math.pi
    rayons = (np.abs(phi - pas * (np.floor(phi / pas) + 0.5)) * dist < 0.5 * TRAIT) & (dist >= debut) & \
             (dist < fin_rayons)
    return fait & (liseres | rayons | (dist < debut - JOUR))


def _fils(x, y, t, graine):
    """Fils de chaine (verticaux, un par colonne entiere i, coordonnees en pas) : fil decale, d'epaisseur propre, a
    flammes (renflements irreguliers du lin) ; en armure toile il gonfle ou il passe dessus (rangees j de meme parite
    que i) et s'amincit ou il passe dessous."""
    i = np.floor(x + 0.5)
    i0 = int(i.min()) - 1
    hk = _hash2(np.arange(i0, int(i.max()) + 2) * 1.7 + graine, 5.1 + graine)[(i - i0).astype(np.intp)]  # par fil
    flamme = 0.5 + 0.3 * np.sin(1.3 * y + 9.0 * hk) + 0.2 * np.sin(3.7 * y + 23.0 * hk)
    armure = np.cos(math.pi * (y - i))                    # +1 dessus, -1 dessous
    w = max(TRAIT + 0.1, 0.36 * t) * (0.85 + 0.3 * hk) * (0.88 + 0.24 * flamme) * (1 + 0.16 * armure)
    w = np.clip(w, TRAIT, 0.9 * t - JOUR)
    return np.abs(x - i - 0.1 * (hk - 0.5)) * t < 0.5 * w


def _toile(u, v, t, g):
    """Toile de lin : fils de chaine et de trame serres, irreguliers (ecart, epaisseur, flammes) dans un tissu qui
    ondule doucement ; l'armure toile se lit au rythme des fils qui gonflent dessus et s'amincissent dessous."""
    s = 8.0 * t
    du = g.doux(lambda a, b: _fbm(a / s, b / s, 3, 3.3) - 0.5, u, v, 0.5) * 0.6 * t
    dv = g.doux(lambda a, b: _fbm(a / s, b / s, 3, 8.9) - 0.5, u, v, 0.5) * 0.6 * t
    x, y = (u + du) / t, (v + dv) / t
    return _fils(x, y, t, 0.3) | _fils(y, x + 1, t, 2.9)  # trame = chaine tournee, decalee d'une rangee


def _circuit(u, v, t, g):
    """Circuit imprime : pistes a 0 / 45 / 90 deg sur une grille de pas t (une piste au plus part de chaque noeud vers
    l'est, le nord, le nord-est ou le nord-ouest ; une seule diagonale par cellule : jamais de croisement), coude
    arrondi a chaque noeud et pastille ronde au bout de chaque piste."""
    x, y = np.asarray(u / t, np.float32), np.asarray(v / t, np.float32)
    xf, yf, xr, yr = np.floor(x), np.floor(y), np.round(x), np.round(y)
    i0, j0, I, J = _treillis(xf, yf)
    nj = I.shape[1]
    typ = np.digitize(_hash2(I * 0.917 + 3.1, J * 1.37 - 7.9), [0.16, 0.56, 0.76, 0.88])  # 0 rien, 1 E, 2 N, 3 NE, 4 NO
    diag = _hash2(I * 2.3 + 11.0, J * 0.71 + 5.0) < 0.5                  # diagonale permise dans la cellule (i, j)
    typ = np.where((typ == 3) & ~diag, 1, typ)
    typ = np.where((typ == 4) & np.roll(diag, 1, axis=0), 2, typ).astype(np.int8).ravel()   # NO : cellule (i-1, j)

    def lit(i, j):
        return typ[_indice(i, j, i0, j0, nj)]

    demi = 0.5 * max(TRAIT + 0.05, 0.24 * t) / t
    ex, ey = x - xf, y - yf
    piste = (lit(xf, yr) == 1) & (np.abs(y - yr) < demi)
    piste |= (lit(xr, yf) == 2) & (np.abs(x - xr) < demi)
    piste |= (lit(xf, yf) == 3) & (np.abs(ex - ey) < demi * 1.4142)
    piste |= (lit(xf + 1, yf) == 4) & (np.abs(ex + ey - 1) < demi * 1.4142)
    deg = ((lit(xr, yr) > 0).astype(np.int8) + (lit(xr - 1, yr) == 1) + (lit(xr, yr - 1) == 2)
           + (lit(xr - 1, yr - 1) == 3) + (lit(xr + 1, yr - 1) == 4))
    r = np.hypot(x - xr, y - yr)
    rayon = min(0.42, max(0.5 * TRAIT + 0.35, 0.3 * t) / t)
    return piste | ((deg > 0) & (r < demi)) | ((deg == 1) & (r < rayon))


def _ondes(u, v, t, g):
    """Ondes NFC : cercles concentriques autour de la pastille, gras et serres pres d'elle, qui s'ecartent, s'affinent
    puis se brisent en pointilles de plus en plus courts en s'eloignant : l'onde part de la pastille (« approchez »)."""
    r = np.hypot(u, v)
    L = 14.0 * t
    k = np.round((L / t) * np.log1p(r / L))               # cercles : ecart t au centre, 2 t a r = L
    rk = L * np.expm1(k * t / L)                          # rayon du cercle le plus proche
    w = TRAIT + (max(TRAIT, min(0.55 * t, 1.6)) - TRAIT) * np.exp(-r / (5.0 * t))
    cercle = np.abs(r - rk) < 0.5 * w
    n = np.maximum(np.round(2 * math.pi * rk / max(2.4, t)), 1)    # pointilles par cercle (nombre entier : pas de raccord)
    plein = np.clip(1.25 - (rk - 4.5 * t) / (10.0 * t), 0, 1.0)   # part pleine d'une periode
    q = np.arctan2(v, u) * n / (2 * math.pi)
    arc = 2 * math.pi * rk / n                            # longueur d'une periode (mm)
    tiret = np.maximum(plein * arc, TRAIT + 0.1)
    garde = (plein >= 1.0) | (np.abs(q - np.round(q)) * arc < 0.5 * np.minimum(tiret, arc - JOUR))
    return cercle & garde


def _marbre(u, v, t, g):
    """Marbre veine : grandes veines sinueuses d'epaisseur changeante (sinus turbulent) et, par plages, des veinules
    fines et plus nerveuses qui partent en biais, croisent les grandes et s'eteignent."""
    s = 5.0 * t

    def champs(a, b):
        q1 = _fbm(a / s, b / s, 4, 2.3)
        q2 = _fbm(a / (0.6 * s), b / (0.6 * s), 4, 6.7)
        f1 = (0.8 * a + 0.6 * b) / (5.0 * t) + 2.4 * q1
        f2 = (0.34 * a + 0.94 * b) / (2.2 * t) + 2.0 * q1 + 1.6 * q2
        return np.stack([f1, f2, _fbm(a / (1.5 * s), b / (1.5 * s), 2, 4.4), _fbm(a / s, b / s, 2, 7.7)])

    f1, f2, epais, zone = g.doux(champs, u, v, 0.4)
    veines = _traits(f1, g.pente(f1), TRAIT + 1.1 * np.clip(epais * 2.5 - 1.1, 0, 1))
    return veines | (_traits(f2, g.pente(f2), TRAIT) & (g.au_trait(f2, zone) > 0.56))


def _bord(f1, f2, k1, k2, gx, gy):
    """Distance (en cellules) a la mediatrice des deux graines les plus proches : bord rectiligne de la cellule."""
    return (f2 * f2 - f1 * f1) / (2 * np.hypot(gx[k2] - gx[k1], gy[k2] - gy[k1]) + 1e-9)


def _eclats(gx, gy, graine, e, part, m0, dm):
    """Eclats d'un pavage de Voronoi (graines gx, gy de _voronoi(..., graine), cellules de `e` mm) : (garde, marge) par
    graine. `part` des cellules portent un eclat ; marge (en cellules) = retrait depuis le bord, tiree dans
    [m0, m0 + dm] : jamais moins d'un demi-jour (deux eclats voisins restent separes), ni au point de laisser a l'eclat
    moins de 0,5 mm de rayon (sinon pas d'eclat : jamais de miette)."""
    _, voisin, _, _, _, _ = _voronoi(gx, gy, graine)       # en sa propre graine : f2 = distance a la graine voisine
    mini = (0.5 * JOUR + 0.05) / e
    maxi = 0.5 * voisin - 0.5 / e
    marge = np.clip(m0 + dm * _hash2(gy * 2.9, gx * 0.7) + mini, mini, maxi)
    return (_hash2(gx * 3.1, gy * 1.7) < part) & (maxi > mini), marge


def _terrazzo(u, v, t, g):
    """Terrazzo : eclats anguleux (cellules de Voronoi retrecies d'une marge tiree : bords droits), gros eclats et
    gravillons ; un gravillon n'est pose que si sa place est libre (aucun eclat coupe, aucun colle a un autre)."""
    p = max(0.4 * t, 2.0)                                  # cellule des gravillons
    f1, f2, k1, k2, gx, gy = _voronoi(u / t + 0.31, v / t - 0.47, 3.0)
    garde, marge = _eclats(gx, gy, 3.0, t, 0.8, 0.05, 0.22)
    gros = garde[k1] & (_bord(f1, f2, k1, k2, gx, gy) > marge[k1])
    f1, f2, kp, kp2, px, py = _voronoi(u / p + 11.3, v / p - 5.1, 9.0)
    pose, marge_p = _eclats(px, py, 9.0, p, 0.7, 0.0, 0.1)
    # place libre : la graine du gravillon est loin des gros eclats de sa cellule et de la voisine (sa taille + un jour)
    b1, b2, ka, kb, bx, by = _voronoi((px - 11.3) * p / t + 0.31, (py + 5.1) * p / t - 0.47, 3.0)
    bord, besoin = _bord(b1, b2, ka, kb, bx, by), (0.8 * p + JOUR) / t
    garde_b, marge_b = _eclats(bx, by, 3.0, t, 0.8, 0.05, 0.22)
    pose &= (~garde_b[ka] | (marge_b[ka] - bord > besoin)) & (~garde_b[kb] | (bord + marge_b[kb] > besoin))
    return gros | (pose[kp] & (_bord(f1, f2, kp, kp2, px, py) > marge_p[kp]))


# ------------------------------------------------------------------ point d'entree
_EFFETS = {"guilloche": _guilloche, "topographie": _topographie, "tole": _tole, "carbone": _carbone,
           "rayures": _rayures, "art_deco": _art_deco, "toile": _toile, "circuit": _circuit, "ondes": _ondes,
           "marbre": _marbre, "terrazzo": _terrazzo}


def _repere(X, Y, rotation, origine):
    """(u, v) en mm relatifs a `origine`, tournes comme les motifs communs (motifs.champ)."""
    a = math.radians(rotation)
    ca, sa = math.cos(a), math.sin(a)
    x, y = X - origine[0], Y - origine[1]
    return x * ca - y * sa, x * sa + y * ca


def _etendue(boite, rotation, origine):
    """Etendue (u_min, u_max) du rectangle `boite` dans le repere tourne (sens du degrade)."""
    x0, y0, x1, y1 = boite
    u, _ = _repere(np.array([x0, x1, x1, x0], float), np.array([y0, y0, y1, y1], float), rotation, origine)
    return float(u.min()), float(u.max())


def champ(nom, X, Y, taille, rotation, centre=(0.0, 0.0), boite=None):
    """Matiere HAUTE (bool) de l'effet `nom` sur la grille X, Y (mm)."""
    if nom not in MOTIFS_NFC:
        raise ValueError(f"motif inconnu : {nom}")
    X, Y = np.asarray(X, float), np.asarray(Y, float)
    t = float(min(max(taille, 1.0), 60.0))
    if nom == "trame":
        if boite is None:
            boite = (float(X.min()), float(Y.min()), float(X.max()), float(Y.max()))
        origine = (0.5 * (boite[0] + boite[2]), 0.5 * (boite[1] + boite[3]))
        u, v = _repere(X, Y, rotation, origine)
        return np.asarray(_trame(u, v, t, _etendue(boite, rotation, origine)), bool)
    u, v = _repere(X, Y, rotation, centre)
    return np.asarray(_EFFETS[nom](u, v, t, _Grille(X, Y)), bool)
