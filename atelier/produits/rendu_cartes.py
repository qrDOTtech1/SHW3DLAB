"""RENDU PHOTO PRODUIT (SHW 3DLAB) : photos de vitrine et vignettes des pieces generees (cartes NFC, porte-cles,
supports...), calculees sans fenetre, sans serveur et sans carte graphique.

Contrat :
    photo(maillages, couleurs=("#1d1d1f", "#d4a017"), vue="trois_quarts", taille=(1200, 800), fond="#efece6",
          coupe_z=None, plaque=None) -> PIL.Image RGB
        maillages : trimesh (mm, Z vers le haut, pieces posees a plat) ; le 1er = corps en couleurs[0], les suivants =
                    decor en couleurs[1] (une 3e couleur eventuelle sert au 3e maillage) ;
        coupe_z   : changement de filament a la hauteur : ce qui depasse de z = coupe_z sur le CORPS sort en couleurs[1] ;
        vue       : "trois_quarts" (camera a 35 deg, legerement tournee, piece posee a plat), "dessus" (orthographique,
                    recto de face), "face" (piece redressee vers l'objectif comme tenue en main, legere inclinaison ;
                    une piece haute, comme le support, reste posee et se montre de face a hauteur d'oeil) ;
        plaque    : None ou {"centre": (x, y, z), "taille": mm, "forme": "rond" | "carre"} : antenne de la pastille NFC
                    suggeree en transparence sur le dessus (discret).
    planche(images, colonnes, legende=None) -> PIL.Image : vignettes en grille, legendes en police systeme.
    plaque_nfc(infos) -> dict pour `plaque`, tire du bilan d'un generateur (infos["nfc"]).

Moteur : lancer de rayons embree (embreex) + ombrage numpy en espace lineaire, par morceaux sur plusieurs fils
(embree et numpy rendent la main) :
  - PLA mat-satine : diffus lambertien + reflet GGX dielectrique (F0 = 0,04), jamais metallique ;
  - studio 3 points : principale = grande boite a lumiere en contre-plongee de cote (ombres douces echantillonnees,
    assez basse pour que relief et gravure de 0,2 a 0,6 mm portent ombre), appoint doux, contre-jour qui detache les
    aretes ; ciel d'ambiance et rebond du sol ;
  - occlusion ambiante par rayons courts (gravures, pieds de relief, contact au sol), ombre portee douce sur le fond ;
  - debruitage croise (meme surface seulement) ; anticrenelage adaptatif sur les aretes : 17 echantillons stratifies
    par pixel, chacun avec ses rayons d'ombre et d'occlusion ;
  - cadrage automatique (piece + ombre) centre avec marge ; loin de la piece le fond vaut exactement `fond`.
"""
from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

VUES = {"trois_quarts": "Trois quarts", "dessus": "Dessus", "face": "De face, en main"}
_CAMERAS = {  # elevation, azimut (0 = de face, cote -Y), champ vertical (0 = orthographique) ; degres
    "trois_quarts": (35.0, -24.0, 20.0),
    "dessus": (90.0, 0.0, 0.0),
    "face": (63.0, -10.0, 20.0),
    "face_haute": (17.0, -22.0, 20.0),         # piece haute (support) : posee, vue de face a hauteur d'oeil
}
_LUMIERES = (  # role, azimut relatif a la camera, elevation, diffus, reflet, demi-angle de la source (degres)
    ("principale", None, None, 1.00, 0.80, 9.0),        # azimut et elevation selon la vue et la piece (_principale)
    ("appoint", 70.0, 32.0, 0.30, 0.25, 0.0),           # devant a droite, sans ombre
    ("contre", 140.0, 35.0, 0.10, 0.55, 0.0),           # derriere a droite : liseré sur les aretes
)
AMBIANCE = 0.30          # ciel du studio (diffus, attenue par l'occlusion)
REBOND = 0.10            # lumiere renvoyee par le sol (teinte du fond) vers les faces tournees vers le bas
ENVIRONNEMENT = 0.20     # reflet satine du studio (dome clair au-dessus)
DEGRADE = 0.22           # la boite a lumiere eclaire un peu plus le cote de la piece qui lui fait face
F0 = 0.04                # plastique : 4 % de reflexion de face
RUGOSITE = 0.50          # PLA mat-satine
OMBRE_SOL = 0.42         # part de lumiere que l'ombre portee retire au fond
AO_SOL = 0.60            # force de l'occlusion de contact sur le fond
K_OMBRE = 8              # rayons d'ombre par pixel (principale)
K_AO = 8                 # rayons d'occlusion par pixel
MARGE = 0.08             # marge du cadrage (part de l'image, de chaque cote)
PLAT = 0.15              # hauteur / plus petit cote sous lequel la piece est « plate » (carte, porte-cle)
CUIVRE = "#c27a3a"       # antenne NFC suggeree en transparence
_FILS = max(1, min(8, os.cpu_count() or 1))
_MORCEAU = 32768         # echantillons par morceau de calcul
K_ARETE = 4             # anticrenelage : K_ARETE x K_ARETE echantillons stratifies (tremblés) par pixel d'arete
_F = np.float32


# ================================================================== outils
def _dot(a, b):
    return np.einsum("ij,ij->i", a, b)


def _unitaire(a):
    return a / np.maximum(np.sqrt(_dot(a, a)), 1e-12)[:, None]


def _par(f, n):
    """f(tranche) sur des morceaux de range(n), en parallele ; resultats recolles (tableau, tuple ou dict)."""
    tranches = [slice(i, min(i + _MORCEAU, n)) for i in range(0, n, _MORCEAU)]
    if len(tranches) <= 1:
        return _coller([f(t) for t in tranches]) if tranches else None
    with ThreadPoolExecutor(_FILS) as ex:
        return _coller(list(ex.map(f, tranches)))


def _coller(res):
    r0 = res[0]
    if isinstance(r0, dict):
        return {k: _coller([r[k] for r in res]) for k in r0}
    if isinstance(r0, tuple):
        return tuple(_coller([r[i] for r in res]) for i in range(len(r0)))
    return np.concatenate(res)


def _srgb_lin(hexa) -> np.ndarray:
    """'#rrggbb' -> RVB lineaire (0..1)."""
    h = str(hexa).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    c = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lin_srgb(x: np.ndarray) -> np.ndarray:
    """RVB lineaire -> sRGB (0..1), epaule douce au-dessus de 0,8 : les reflets ne brulent pas, les couleurs restent."""
    x = np.maximum(x, 0.0)
    x = np.where(x > 0.8, 0.8 + 0.2 * (1.0 - np.exp(-(x - 0.8) / 0.2)), x)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


# ================================================================== pose et camera
def _direction(az, el) -> np.ndarray:
    """Vecteur unitaire vers un point vu sous l'azimut az (0 = devant, cote -Y) et l'elevation el (degres)."""
    a, e = math.radians(az), math.radians(el)
    return np.array([math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)])


def _rot(axe, deg) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    if axe == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def _lisser(m):
    """Triangles, normales aux coins (aretes vives > 20 deg gardees, arrondis et lettres lisses), normales de face."""
    try:
        s = m.smooth_shaded
        tri, cn = s.triangles, s.vertex_normals[s.faces]
    except Exception:                                  # maillage sans adjacence exploitable : facettes plates
        tri = m.triangles
        cn = np.repeat(m.face_normals[:, None, :], 3, axis=1)
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    return tri, cn, fn


def _pose(sommets, vue):
    """Rotation R et translation T qui posent la piece pour la vue (sol : z = 0), cle de camera, piece plate ?"""
    lo, hi = sommets.min(0), sommets.max(0)
    d = hi - lo
    plate = d[2] < PLAT * max(1e-6, min(d[0], d[1]))
    cle = vue if vue != "face" else ("face" if plate else "face_haute")
    R = _rot("z", 6.0) @ _rot("x", 22.0) if cle == "face" else np.eye(3)   # levee vers l'objectif, un peu tournee
    c = (lo + hi) / 2
    v = (sommets - c) @ R.T
    flotte = 0.10 * max(d[0], d[1]) if cle == "face" else 0.0              # tenue en main : elle flotte
    T = np.array([0.0, 0.0, flotte - v[:, 2].min()]) - R @ c
    return R, T, cle, bool(plate)


def _camera(points, cle, taille):
    """Camera cadree sur `points` (piece + ombre) : base (droite, haut, avant), origine, echelle et centre optique."""
    W, H = taille
    el, az, fov = _CAMERAS[cle]
    lo, hi = points.min(0), points.max(0)
    centre, S = (lo + hi) / 2, float(np.linalg.norm(hi - lo))
    vers = _direction(az, el)
    avant = -vers
    if abs(avant[2]) > 0.999:
        droite = np.array([math.cos(math.radians(az)), math.sin(math.radians(az)), 0.0])
    else:
        droite = np.cross(avant, [0.0, 0.0, 1.0])
        droite /= np.linalg.norm(droite)
    haut = np.cross(droite, avant)
    ortho = fov <= 0
    D = 2.0 * S if ortho else 0.5 * S / math.tan(math.radians(fov / 2)) + 0.5 * S
    C = centre + vers * D
    r = points - C
    x, y, z = r @ droite, r @ haut, r @ avant
    u, v = (x, y) if ortho else (x / z, y / z)
    s = min(W * (1 - 2 * MARGE) / max(np.ptp(u), 1e-9), H * (1 - 2 * MARGE) / max(np.ptp(v), 1e-9))
    return {"C": C, "droite": droite, "haut": haut, "avant": avant, "ortho": ortho, "s": s,
            "cx": W / 2 - s * (u.min() + u.max()) / 2, "cy": H / 2 + s * (v.min() + v.max()) / 2}


def _rayons(cam, px, py):
    """Origines et directions des rayons primaires pour des positions de pixel (flottants, coin = 0)."""
    u = ((px - cam["cx"]) / cam["s"])[:, None]
    v = ((cam["cy"] - py) / cam["s"])[:, None]
    if cam["ortho"]:
        o = cam["C"] + u * cam["droite"] + v * cam["haut"]
        d = np.broadcast_to(cam["avant"], o.shape)
    else:
        d = _unitaire(cam["avant"] + u * cam["droite"] + v * cam["haut"])
        o = np.broadcast_to(cam["C"], d.shape)
    return np.ascontiguousarray(o, _F), np.ascontiguousarray(d, _F)


def _principale(cle, plate):
    """Azimut (relatif a la camera) et elevation de la boite a lumiere principale."""
    if not plate:
        return -55.0, 50.0      # piece haute : devant a gauche, assez haute pour que le dossier n'eteigne pas la tablette
    if cle == "face":
        return -60.0, 40.0      # carte tenue face a l'objectif : eclairee de face, ombre portee derriere elle
    return -125.0, 36.0         # piece a plat : derriere a gauche, rasante (ombres vers l'objectif, lumiere « du haut »)


def _lumieres(cle, plate):
    """Directions et intensites des 3 lumieres pour une vue : elles tournent avec la camera."""
    az = _CAMERAS[cle][1]
    out = []
    for r, daz, el, kd, ks, demi in _LUMIERES:
        if daz is None:
            daz, el = _principale(cle, plate)
        out.append({"role": r, "l": _direction(az + daz, el).astype(_F), "kd": kd, "ks": ks, "demi": demi})
    return out


# ================================================================== scene embree
class _Scene:
    """Pieces posees + sol (z = 0) dans une scene embree, avec normales aux coins et normales de face."""

    def __init__(self, geoms, S, centre):
        from embreex import rtcore_scene as rtcs
        from embreex.mesh_construction import TriangleMesh
        e, x, y = 40.0 * S, centre[0], centre[1]
        sol = np.array([[[x - e, y - e, 0], [x + e, y - e, 0], [x + e, y + e, 0]],
                        [[x - e, y - e, 0], [x + e, y + e, 0], [x - e, y + e, 0]]], float)
        up = np.tile([0.0, 0.0, 1.0], (2, 1))
        geoms = list(geoms) + [(sol, np.repeat(up[:, None, :], 3, axis=1), up)]
        self.scene = rtcs.EmbreeScene()
        for tri, _, _ in geoms:
            TriangleMesh(self.scene, np.ascontiguousarray(tri, _F))
        self.n_pieces = len(geoms) - 1
        self.decalage = np.cumsum([0] + [len(g[0]) for g in geoms])[:-1]
        self.cn = np.concatenate([g[1] for g in geoms]).astype(_F)
        self.fn = np.concatenate([g[2] for g in geoms]).astype(_F)

    def toucher(self, o, d):
        """Premier impact : maillage (-1 rien, n_pieces = sol), point, normale lissee, normale geometrique, vue."""
        r = self.scene.run(o, d, output=1)
        gid = np.asarray(r["geomID"]).astype(np.int64)
        gid[gid < 0] = -1
        ok = gid >= 0
        k = np.where(ok, self.decalage[np.maximum(gid, 0)] + np.asarray(r["primID"]), 0)
        t = np.where(ok, np.asarray(r["tfar"], _F), _F(0))
        u, v = np.asarray(r["u"], _F)[:, None], np.asarray(r["v"], _F)[:, None]
        cn = self.cn[k]
        n = (1 - u - v) * cn[:, 0] + u * cn[:, 1] + v * cn[:, 2]
        ng = self.fn[k]
        ng = ng * -np.sign(_dot(ng, d) + _F(1e-12))[:, None]                  # tournee vers la camera
        n = _unitaire(n * np.sign(_dot(n, ng) + _F(1e-12))[:, None])
        return {"id": gid, "p": o + t[:, None] * d, "n": n, "ng": ng, "v": -d}

    def occulte(self, o, d, dist=None):
        """Vrai si le rayon rencontre quelque chose (avant `dist`)."""
        o, d = np.ascontiguousarray(o, _F), np.ascontiguousarray(d, _F)
        if dist is None:
            r = self.scene.run(o, d, query="OCCLUDED")
        else:
            r = self.scene.run(o, d, dists=np.ascontiguousarray(dist, _F), query="OCCLUDED")
        return np.asarray(r) != -1


# ================================================================== studio (etat d'une photo)
class _Studio:
    """Tout ce qu'il faut pour calculer un echantillon : scene, camera, lumieres, materiaux, fond."""

    def __init__(self, maillages, couleurs, vue, taille, fond, coupe_z, plaque, finitions=None):
        brut = [_lisser(m) for m in maillages]
        self.R, self.T, self.cle, plate = _pose(np.concatenate([b[0].reshape(-1, 3) for b in brut]), vue)
        geoms = [(tri @ self.R.T + self.T, cn @ self.R.T, fn @ self.R.T) for tri, cn, fn in brut]
        tous = np.concatenate([g[0].reshape(-1, 3) for g in geoms])
        self.lo, self.hi = tous.min(0), tous.max(0)
        self.S = float(np.linalg.norm(self.hi - self.lo))
        self.centre = (self.lo + self.hi) / 2
        self.lum = _lumieres(self.cle, plate)
        self.l = self.lum[0]["l"]
        self.cam = _camera(_points_cadrage(tous, self.l), self.cle, taille)
        self.sc = _Scene(geoms, self.S, self.centre)
        self.n = self.sc.n_pieces
        self.cols = np.array([_srgb_lin(c) for c in (list(couleurs) or ["#808080"])], _F)
        self.mat = _materiaux(finitions, len(self.cols))   # None : PLA mat-satine partout (calcul historique inchange)
        self.fond = _srgb_lin(fond).astype(_F)
        self.coupe_z, self.plaque = coupe_z, plaque
        self.r_piece = float(np.clip(0.012 * self.S, 0.6, 3.0))
        self.r_sol = float(np.clip(0.06 * self.S, 2.0, 12.0))
        self.expo = _exposition(self.lum, self.R @ np.array([0.0, 0.0, 1.0]))
        lh = np.array([self.l[0], self.l[1], 0.0])
        self.l_h = (lh / max(np.linalg.norm(lh), 1e-9)).astype(_F)


def _points_cadrage(pts, l):
    """Sommets de la piece posee + leur ombre sur le sol le long de la lumiere principale (pour le cadrage)."""
    if len(pts) > 20000:
        pts = pts[:: len(pts) // 20000 + 1]
    ombre = pts - l[None, :] * (pts[:, 2:3] / max(float(l[2]), 0.2))
    return np.concatenate([pts, ombre])


def _exposition(lum, recto):
    """Normalisation : le recto (normale `recto`), degage, eclaire par le studio, rend exactement sa couleur."""
    return 1.0 / (AMBIANCE * (0.55 + 0.45 * recto[2]) + sum(L["kd"] * max(0.0, float(L["l"] @ recto)) for L in lum))


# ================================================================== echantillons
def _echantillons(st, px, py):
    """Rayon primaire + materiau pour des positions de pixel : dict (id, p, n, ng, v, alb, cle)."""
    o, d = _rayons(st.cam, px, py)
    g = st.sc.toucher(o, d)
    gid = g["id"]
    idx = np.clip(gid, 0, len(st.cols) - 1)
    loc = (g["p"] - st.T) @ st.R                      # repere de la piece (avant la pose de vue)
    if st.coupe_z is not None:                        # changement de filament : le dessus du corps sort en couleur 2
        idx = np.where((gid == 0) & (loc[:, 2] > float(st.coupe_z) + 1e-3), min(1, len(st.cols) - 1), idx)
    alb = st.cols[idx]
    if st.mat is not None:
        g["idx"] = idx
        for i, (stops, mode) in st.mat["degrade"].items():   # filament multicolore
            sel = (idx == i) & (gid >= 0) & (gid < st.n)
            if not sel.any():
                continue
            alb = alb.copy() if alb.base is not None else alb
            if mode == "coextrusion":                        # bi / tricolore : couleur du cote du fil vu
                alb[sel] = _coextrusion(stops, g["p"][sel], g["n"][sel], st.mat["axe"])
            else:                                            # degrade le long de la piece
                t = np.clip(((g["p"][sel] - st.lo) @ st.mat["axe"]) / max(float((st.hi - st.lo) @ st.mat["axe"]), 1e-6), 0, 1)
                alb[sel] = _degrade(stops, t)
    if st.plaque:
        alb = _plaque(alb, loc, g["n"] @ st.R, (gid >= 0) & (gid < st.n), st.plaque)
    g["alb"] = alb.astype(_F)
    g["cle"] = np.where(gid < 0, -1, gid * 8 + np.where(gid == st.n, 0, idx))      # une surface = maillage + couleur
    g["q"] = _dot(g["n"], g["p"])                                                    # plan tangent (debruitage)
    return g


def _primaires(st, px, py):
    """Echantillons d'un rayon par pixel, avec les rayons secondaires dont ils auront besoin."""
    g = _echantillons(st, px, py)
    g["besoin"] = _besoin(st, g)
    return g


def _plaque(alb, loc, nloc, piece, plaque):
    """Antenne (3 spires) et puce de la pastille, a peine visibles au travers du dessus."""
    cx, cy, cz = (list(plaque.get("centre", (0, 0, 0))) + [0, 0, 0])[:3]
    R = float(plaque.get("taille", 25.0)) / 2
    dx, dy = loc[:, 0] - cx, loc[:, 1] - cy
    r = np.maximum(np.abs(dx), np.abs(dy)) if plaque.get("forme", "rond") == "carre" else np.hypot(dx, dy)
    dessus = piece & (nloc[:, 2] > 0.5) & (loc[:, 2] >= cz)
    spires = np.zeros(len(r))
    for f in (0.78, 0.85, 0.92):
        spires = np.maximum(spires, np.clip(1.0 - np.abs(r - f * R) / 0.22, 0.0, 1.0))
    puce = (np.abs(dx - 0.55 * R) < 0.09 * R) & (np.abs(dy) < 0.06 * R)
    a = np.where(dessus, 0.07 * spires + 0.05 * puce + 0.01 * (r < 0.95 * R), 0.0)[:, None]
    return alb * (1 - a) + _srgb_lin(CUIVRE) * a


def _besoin(st, g):
    """Rayons secondaires utiles par echantillon : 2 = ombre + occlusion (la piece, le fond tout pres d'elle),
    1 = ombre seule (le fond que la piece peut ombrer), 0 = rien (fond degage, vide)."""
    piece = (g["id"] >= 0) & (g["id"] < st.n)
    sol = g["id"] == st.n
    lo, hi, p, l = (st.lo - st.r_sol).astype(_F), (st.hi + st.r_sol).astype(_F), g["p"], st.l
    pres = np.all((p[:, :2] >= lo[:2]) & (p[:, :2] <= hi[:2]), 1)
    inv = (1.0 / np.where(np.abs(l) < 1e-6, 1e-6, l)).astype(_F)   # rayon vers la lumiere a travers la boite (dalles)
    t0, t1 = (lo - p) * inv, (hi - p) * inv
    dans_ombre = np.maximum(t0, t1).min(1) >= np.maximum(np.minimum(t0, t1).max(1), 0)
    return np.where(piece | (sol & pres), 2, np.where(sol & dans_ombre, 1, 0)).astype(np.int8)


# ================================================================== ombres et occlusion
def _bruit(px, py, graine=0.0):
    """Bruit a gradient entrelace (bien reparti) : rotation des motifs d'echantillons par pixel, sans grain visible."""
    x, y = px + 5.588238 * graine, py + 5.588238 * graine
    return np.mod(52.9829189 * np.mod(0.06711056 * x + 0.00583715 * y, 1.0), 1.0)


def _base(n):
    """Deux tangentes orthonormees a n (Duff et al. 2017, sans branche)."""
    s = np.where(n[:, 2] >= 0, 1.0, -1.0).astype(_F)
    a = -1.0 / (s + n[:, 2])
    b = n[:, 0] * n[:, 1] * a
    t1 = np.stack([1 + s * n[:, 0] ** 2 * a, s * b, -s * n[:, 0]], 1)
    t2 = np.stack([b, s + n[:, 1] ** 2 * a, -n[:, 1]], 1)
    return t1, t2


def _spirale(k, rot):
    """k points d'une spirale de Vogel dans le disque unite, tournee de rot (tours) par pixel : (k, n, 2)."""
    i = np.arange(k, dtype=_F)[:, None]
    r = np.sqrt((i + 0.5) / k)
    a = i * _F(2.399963229728653) + _F(2 * math.pi) * rot[None, :].astype(_F)
    return np.stack([r * np.cos(a), r * np.sin(a)], -1)


def _depart(p, ng):
    """Point de depart des rayons secondaires : un rien au-dessus de la surface."""
    return p + ng * (_F(1e-3) + _F(2e-5) * np.abs(p).max(1, keepdims=True))


def _ombre(st, p, ng, rot, k=K_OMBRE):
    """Visibilite (0..1) de la boite a lumiere principale (source etendue echantillonnee en spirale, k rayons)."""
    L = st.lum[0]
    t1, t2 = _base(L["l"][None, :])
    disque = _spirale(k, rot) * _F(math.tan(math.radians(L["demi"])))
    d = L["l"] + disque[..., :1] * t1[0] + disque[..., 1:] * t2[0]
    d /= np.linalg.norm(d, axis=2, keepdims=True)
    # la part de la boite sous l'horizon de la face est deja comptee par le cosinus : on ne la tire pas (sinon les
    # faces rasantes, ou la boite passe a moitie derriere la face, sortent mouchetees)
    utile = np.einsum("knj,nj->kn", d, ng) > 0.01
    occ = np.zeros(utile.shape, bool)
    occ[utile] = st.sc.occulte(np.broadcast_to(_depart(p, ng), d.shape)[utile], d[utile])
    return 1.0 - occ.mean(0)


def _occlusion(st, p, n, ng, rayon, rot, k=K_AO):
    """Occlusion ambiante (1 = degage) : k rayons en cosinus dans l'hemisphere, limites a `rayon` mm."""
    t1, t2 = _base(n)
    q = _spirale(k, rot)
    z = np.sqrt(np.maximum(1.0 - (q ** 2).sum(-1), 0.0))[..., None]
    d = q[..., :1] * t1 + q[..., 1:] * t2 + z * n
    d = d - 2 * np.minimum(np.einsum("knj,nj->kn", d, ng), 0)[..., None] * ng    # jamais sous la facette
    d /= np.linalg.norm(d, axis=2, keepdims=True)
    dist = np.broadcast_to(rayon, (k, len(p))).reshape(-1)
    occ = st.sc.occulte(np.broadcast_to(_depart(p, ng), d.shape).reshape(-1, 3), d.reshape(-1, 3), dist)
    return 1.0 - occ.reshape(k, len(p)).mean(0)


def _secondaires(st, g, k, px, py):
    """Ombre de la principale et occlusion des echantillons k (en parallele) : tableau (len(k), 2)."""
    def f(t):
        i = k[t]
        p, n, ng = g["p"][i], g["n"][i], g["ng"][i]
        out = np.ones((len(i), 2), _F)
        out[:, 0] = _ombre(st, p, ng, _bruit(px[i], py[i]))
        a = g["besoin"][i] == 2
        if a.any():
            rayon = np.where(g["id"][i][a] == st.n, st.r_sol, st.r_piece).astype(_F)
            out[a, 1] = _occlusion(st, p[a], n[a], ng[a], rayon, _bruit(px[i][a], py[i][a], 1.0))
        return out
    return _par(f, len(k))


# ================================================================== ombrage
def _ggx(n, v, l, nv, rug=RUGOSITE):
    """Reflet speculaire GGX (Cook-Torrance, Smith-Schlick, Fresnel de Schlick) deja multiplie par n.l.
    rug : rugosite (scalaire, ou une par echantillon pour les finitions)."""
    h = _unitaire(v + l)
    nh = np.clip(_dot(n, h), 0, 1)
    nl = np.clip(n @ l, 0, 1)
    vh = np.clip(_dot(v, h), 0, 1)
    a2 = rug ** 4
    D = a2 / (math.pi * (nh * nh * (a2 - 1) + 1) ** 2)
    k = (rug + 1) ** 2 / 8
    G = nl / (nl * (1 - k) + k) * nv / (nv * (1 - k) + k)
    F = F0 + (1 - F0) * (1 - vh) ** 5
    return D * G * F / (4 * nv)


def _ombrer(st, g, vis, ao):
    """Couleur lineaire des echantillons : piece (PLA satine) ou fond (sol normalise, ombre et contact)."""
    gid = g["id"]
    sol = gid == st.n
    piece = (gid >= 0) & ~sol
    out = np.empty((len(gid), 3), _F)
    out[:] = st.fond
    out[sol] = st.fond * ((1 - OMBRE_SOL * (1 - vis[sol])) * (1 - AO_SOL * (1 - ao[sol])))[:, None]
    if not piece.any():
        return out
    n, v, p, a, A = g["n"][piece], g["v"][piece], g["p"][piece], ao[piece], g["alb"][piece]
    nv = np.clip(_dot(n, v), 1e-3, 1)
    if st.mat is not None:
        return _ombrer_finitions(st, g, vis, ao, out, piece, n, v, p, a, A, nv)
    Fe = F0 + (max(1 - RUGOSITE, F0) - F0) * (1 - nv) ** 5
    degrade = np.clip(1 + DEGRADE * ((p - st.centre) @ st.l_h) / (0.5 * st.S), 0.6, 1.4)
    diffus = (AMBIANCE * (0.55 + 0.45 * n[:, 2]) * a)[:, None] + (REBOND * np.clip(-n[:, 2], 0, 1) * a)[:, None] * st.fond
    reflet = np.zeros(len(n), _F)
    for L in st.lum:
        principale = L["role"] == "principale"
        ombre = vis[piece] * degrade if principale else np.sqrt(a)
        diffus = diffus + (L["kd"] * np.clip(n @ L["l"], 0, 1) * ombre)[:, None]
        reflet = reflet + L["ks"] * _ggx(n, v, L["l"], nv) * ombre
    r = 2 * nv[:, None] * n - v
    dome = 0.12 + 0.88 * np.clip(r[:, 2] + 0.1, 0, 1) ** 1.5
    face_boite = vis[piece] * np.clip(4 * (n @ st.l), 0, 1)                       # le dome, c'est surtout la boite
    reflet = reflet + ENVIRONNEMENT * Fe * dome * a * (0.35 + 0.65 * face_boite)
    out[piece] = st.expo * (A * (1 - Fe)[:, None] * diffus) + reflet[:, None]
    return out


# ================================================================== finitions de filament (soie, mat, paillete, multicolore)
FINITIONS = {          # rugosite, metal (reflet teinte par la couleur), force du reflet, paillettes
    "pla": (RUGOSITE, 0.0, 1.0, 0.0),
    "mat": (0.78, 0.0, 0.45, 0.0),
    "soie": (0.20, 0.75, 2.2, 0.0),           # PLA soie / metallise : reflet brillant et colore
    "paillete": (0.42, 0.10, 1.0, 1.0),
    "multicolore": (0.24, 0.6, 1.8, 0.0),     # les multicolores du marche sont des soies a degrade
}


def _materiaux(finitions, n):
    """finitions : une entree par couleur, "pla" | "mat" | "soie" | "paillete" | ("multicolore", [#hex...], mode) ; None = rien.
    mode du multicolore : "degrade" (la couleur change le long du fil : arc-en-ciel, degrades) ou "coextrusion"
    (bi / tricolore : chaque cote du fil a sa couleur ; une paroi montre la couleur de son cote, le dessus est strie)."""
    if not finitions:
        return None
    rug, metal, ks, pail, deg = [], [], [], [], {}
    for i in range(n):
        f = finitions[i] if i < len(finitions) else "pla"
        if isinstance(f, (list, tuple)) and f and f[0] == "multicolore":
            if len(f) > 1 and f[1]:
                deg[i] = (np.array([_srgb_lin(c) for c in f[1]], _F), f[2] if len(f) > 2 else "degrade")
            f = "multicolore"
        r, m, k, pl = FINITIONS.get(f if isinstance(f, str) else "pla", FINITIONS["pla"])
        rug.append(r); metal.append(m); ks.append(k); pail.append(pl)
    return {"rug": np.array(rug, _F), "metal": np.array(metal, _F), "ks": np.array(ks, _F), "pail": np.array(pail, _F),
            "degrade": deg, "axe": np.array([0.8, 0.6, 0.0], _F)}   # deja unitaire (0,8 ; 0,6)


def _degrade(stops, t):
    """Couleur lineaire le long d'un degrade de `stops` (k x 3) pour t dans [0, 1]."""
    k = len(stops)
    if k == 1:
        return np.repeat(stops[:1], len(t), 0)
    x = t * (k - 1)
    i = np.clip(np.floor(x).astype(int), 0, k - 2)
    f = (x - i)[:, None]
    return stops[i] * (1 - f) + stops[i + 1] * f


def _coextrusion(stops, p, n, axe, ligne=0.42):
    """Filament coextrude (2 ou 3 couleurs cote a cote) : une paroi montre la couleur du cote tourne vers elle ;
    le dessus montre les lignes d'impression alternees (largeur ~ une ligne de buse 0,4 mm)."""
    k = len(stops)
    dessus = np.abs(n[:, 2]) > 0.7
    ang = np.arctan2(n[:, 1], n[:, 0])                       # orientation horizontale de la paroi
    secteur = np.floor((ang + math.pi) / (2 * math.pi) * k).astype(int) % k
    perp = np.array([-axe[1], axe[0], 0.0], _F)
    # dessus : les lignes alternees se fondent a distance en bandes douces et chatoyantes (pas de moire)
    t = (p @ perp) / (14.0 * ligne / 0.42)
    poids = 1.0 + 0.45 * np.sin(2 * math.pi * t[:, None] - 2 * math.pi * np.arange(k)[None, :] / k)
    poids = poids / poids.sum(1, keepdims=True)
    return np.where(dessus[:, None], poids @ stops, stops[secteur])


def _paillettes(p, densite=1.0):
    """Scintillement : rares eclats fixes sur la piece (hachage de la position, ~0,25 mm), d'intensite variable
    (chaque paillette est orientee au hasard : seules certaines renvoient la lumiere vers l'objectif)."""
    q = np.floor(p / 0.25).astype(np.int64)
    h = ((q[:, 0] * 73856093) ^ (q[:, 1] * 19349663) ^ (q[:, 2] * 83492791)) & 0xFFFFFF
    present = (h & 1023) < int(1024 * 0.012 * densite)
    return present * (0.35 + 0.65 * ((h >> 10) & 255) / 255.0).astype(_F)


def _ombrer_finitions(st, g, vis, ao, out, piece, n, v, p, a, A, nv):
    """Meme studio que _ombrer, avec une matiere par couleur (rugosite, reflet metal teinte, paillettes)."""
    idx = np.clip(g["idx"][piece], 0, len(st.mat["rug"]) - 1)
    rug, metal, ks, pail = st.mat["rug"][idx], st.mat["metal"][idx], st.mat["ks"][idx], st.mat["pail"][idx]
    Fe = F0 + (np.maximum(1 - rug, F0) - F0) * (1 - nv) ** 5
    degrade = np.clip(1 + DEGRADE * ((p - st.centre) @ st.l_h) / (0.5 * st.S), 0.6, 1.4)
    diffus = (AMBIANCE * (0.55 + 0.45 * n[:, 2]) * a)[:, None] + (REBOND * np.clip(-n[:, 2], 0, 1) * a)[:, None] * st.fond
    reflet = np.zeros(len(n), _F)
    for L in st.lum:
        principale = L["role"] == "principale"
        ombre = vis[piece] * degrade if principale else np.sqrt(a)
        diffus = diffus + (L["kd"] * np.clip(n @ L["l"], 0, 1) * ombre)[:, None]
        reflet = reflet + L["ks"] * _ggx(n, v, L["l"], nv, rug) * ombre
    r = 2 * nv[:, None] * n - v
    dome = 0.12 + 0.88 * np.clip(r[:, 2] + 0.1, 0, 1) ** 1.5
    face_boite = vis[piece] * np.clip(4 * (n @ st.l), 0, 1)
    reflet = (reflet + ENVIRONNEMENT * Fe * dome * a * (0.35 + 0.65 * face_boite)) * ks
    if pail.any():                                   # paillettes : eclats fixes quand la lumiere principale les touche
        eclat = _paillettes(g["p"][piece]) * pail * vis[piece] * np.clip(n @ st.l, 0, 1)
        reflet = reflet + 1.6 * eclat
    teinte = A / np.maximum(A.max(1, keepdims=True), 1e-4)        # reflet metal : prend la couleur du filament
    spec = reflet[:, None] * ((1 - metal)[:, None] + metal[:, None] * teinte)
    base = A * (1 - Fe)[:, None] * (1 - 0.35 * metal)[:, None] * diffus
    out[piece] = st.expo * base + spec
    return out


# ================================================================== debruitage et aretes
def _passe(v, c, n, q, axe, rayon=2, sigma=1.3):
    """Une passe 1D du flou croise : meme surface, meme orientation, meme plan seulement."""
    acc = np.zeros_like(v)
    tot = np.zeros(c.shape, _F)
    for d in range(-rayon, rayon + 1):
        c2 = np.roll(c, d, axe)
        w = _F(math.exp(-d * d / (2 * sigma * sigma))) * (c2 == c)
        if d:
            dn = np.clip(np.einsum("...k,...k->...", n, np.roll(n, d, axe)), 0, 1)
            dn = dn * dn
            dn = dn * dn
            w = w * (dn * dn) * np.exp(-np.abs(np.roll(q, d, axe) - q) / _F(0.04))
        acc += w[..., None] * np.roll(v, d, axe)
        tot += w
    return acc / np.maximum(tot, _F(1e-9))[..., None]


def _debruiter(va, cle, n, q, bande=48):
    """Flou croise separable : lignes par bandes horizontales, puis colonnes par bandes verticales (en parallele)."""
    for axe in (1, 0):
        out = np.empty_like(va)
        nb = va.shape[1 - axe]

        def f(i):
            z = (slice(i, i + bande), slice(None)) if axe == 1 else (slice(None), slice(i, i + bande))
            out[z] = _passe(va[z], cle[z], n[z], q[z], axe)
        with ThreadPoolExecutor(_FILS) as ex:
            list(ex.map(f, range(0, nb, bande)))
        va = out
    return va


def _aretes(cle, n, q, tol=0.05):
    """Pixels a sur-echantillonner : changement de surface, de couleur, d'orientation ou marche de relief."""
    a = np.zeros(cle.shape, bool)
    for axe in (0, 1):
        sl = (slice(0, -1), slice(None)) if axe == 0 else (slice(None), slice(0, -1))
        s2 = (slice(1, None), slice(None)) if axe == 0 else (slice(None), slice(1, None))
        diff = (cle[sl] != cle[s2]) | (np.einsum("...k,...k->...", n[sl], n[s2]) < 0.97) \
            | (np.abs(q[sl] - q[s2]) > tol)
        a[sl] |= diff
        a[s2] |= diff
    return a


def _aretes_lissees(st, ar, px, py):
    """Somme des couleurs de K_ARETE^2 echantillons stratifies et trembles par pixel d'arete. Chaque echantillon tire
    ses propres rayons (2 d'ombre, 2 d'occlusion, motifs decales) : le pixel integre ombre et occlusion sur toute sa
    surface (32 rayons de chaque), sans moire sur les marches d'un chanfrein plus fines qu'un pixel."""
    n = K_ARETE
    k = n * n
    grille = (np.stack(np.meshgrid(np.arange(n), np.arange(n)), -1).reshape(-1, 2) + 0.5) / n - 0.5
    tremble = (np.random.default_rng(7).random((len(ar), k, 2)) - 0.5) / n          # reproductible
    o = (grille[None] + tremble).astype(_F)
    sx = (px[ar][:, None] + o[..., 0]).ravel()
    sy = (py[ar][:, None] + o[..., 1]).ravel()
    rot = (np.arange(k, dtype=_F)[None, :] * _F(0.618034) + _bruit(px[ar], py[ar])[:, None]).ravel() % 1

    def f(t):
        gs = _echantillons(st, sx[t], sy[t])
        va = np.ones((len(gs["id"]), 2), _F)
        i = np.nonzero(gs["id"] >= 0)[0]
        if len(i):
            p, nn, ng = gs["p"][i], gs["n"][i], gs["ng"][i]
            rayon = np.where(gs["id"][i] == st.n, st.r_sol, st.r_piece).astype(_F)
            va[i, 0] = _ombre(st, p, ng, rot[t][i], 2)
            va[i, 1] = _occlusion(st, p, nn, ng, rayon, (rot[t][i] + 0.5) % 1, 2)
        return _ombrer(st, gs, va[:, 0], va[:, 1])
    return _par(f, len(sx)).reshape(len(ar), k, 3).sum(1)


# ================================================================== photo
def plaque_nfc(infos) -> dict | None:
    """Pastille NFC du bilan d'un generateur (infos["nfc"]) au format attendu par photo(plaque=...)."""
    nfc = infos.get("nfc") if isinstance(infos, dict) else None
    if not nfc or "centre" not in nfc:
        return None
    return {"centre": tuple(nfc["centre"]), "taille": float(nfc.get("taille_mm", 25.0)),
            "forme": nfc.get("forme", "rond")}


def photo(maillages, couleurs=("#1d1d1f", "#d4a017"), vue="trois_quarts", taille=(1200, 800), fond="#efece6",
          coupe_z=None, plaque=None, finitions=None) -> Image.Image:
    """Photo produit d'une piece (corps + decor) : PIL.Image RGB de `taille` (largeur, hauteur).
    finitions : une par couleur ("pla", "mat", "soie", "paillete", ("multicolore", [#hex...])) ; None = PLA partout."""
    W, H = max(8, int(taille[0])), max(8, int(taille[1]))
    vue = vue if vue in VUES else "trois_quarts"
    maillages = [m for m in (maillages or []) if m is not None and len(getattr(m, "faces", [])) > 0]
    if not maillages:
        c = np.round(_lin_srgb(_srgb_lin(fond)) * 255).astype(int)
        return Image.new("RGB", (W, H), tuple(int(x) for x in c))
    st = _Studio(maillages, couleurs, vue, (W, H), fond, coupe_z, plaque, finitions)
    # 1) un rayon par pixel
    py, px = np.divmod(np.arange(W * H), W)
    px, py = px.astype(_F) + _F(0.5), py.astype(_F) + _F(0.5)
    g = _par(lambda t: _primaires(st, px[t], py[t]), W * H)
    # 2) ombre de la principale et occlusion, la ou elles comptent
    va = np.ones((W * H, 2), _F)
    besoin = g["besoin"] > 0
    k = np.nonzero(besoin)[0]
    if len(k):
        va[k] = _secondaires(st, g, k, px, py)
    # 3) debruitage croise, limite a la zone eclairee
    C2, N2, Q2 = g["cle"].reshape(H, W), g["n"].reshape(H, W, 3), g["q"].reshape(H, W)
    V2 = va.reshape(H, W, 2)
    ys, xs = np.nonzero(besoin.reshape(H, W))
    if len(ys):
        z = (slice(max(ys.min() - 3, 0), ys.max() + 4), slice(max(xs.min() - 3, 0), xs.max() + 4))
        V2[z] = _debruiter(V2[z], C2[z], N2[z], Q2[z])
    img = _par(lambda t: _ombrer(st, {c: g[c][t] for c in g}, va[t, 0], va[t, 1]), W * H)
    # 4) anticrenelage adaptatif : les aretes recoivent 16 echantillons de plus, chacun avec ses rayons
    ar = np.nonzero(_aretes(C2, N2, Q2).ravel())[0]
    if len(ar):
        img[ar] = (img[ar] + _aretes_lissees(st, ar, px, py)) / (K_ARETE * K_ARETE + 1)
    rgb = _par(lambda t: np.round(np.clip(_lin_srgb(img[t]), 0, 1) * 255).astype(np.uint8), W * H)
    return Image.fromarray(rgb.reshape(H, W, 3), "RGB")


# ================================================================== planche
@lru_cache(maxsize=16)
def _police(taille, gras=False):
    """Police systeme (Segoe UI sous Windows, DejaVu ailleurs), sinon celle de PIL."""
    noms = ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if gras else ["segoeui.ttf", "arial.ttf",
                                                                               "DejaVuSans.ttf"]
    dossiers = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"), "/usr/share/fonts/truetype/dejavu",
                "/Library/Fonts", ""]
    for nom in noms:
        for d in dossiers:
            try:
                return ImageFont.truetype(os.path.join(d, nom) if d else nom, taille)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=taille)
    except TypeError:
        return ImageFont.load_default()


def _couper(dr, texte, police, largeur):
    """Raccourcit une legende trop longue (points de suspension)."""
    if dr.textlength(texte, font=police) <= largeur:
        return texte
    while texte and dr.textlength(texte + "…", font=police) > largeur:
        texte = texte[:-1]
    return texte + "…"


def planche(images, colonnes, legende=None, fond="#efece6", encre="#2b2b2b", marge=None) -> Image.Image:
    """Vignettes (a la taille de la 1re) en grille de `colonnes`. `legende` : une legende par image (liste) ou un
    titre (texte) en tete de planche."""
    images = [im.convert("RGB") for im in (images or []) if im is not None]
    if not images:
        return Image.new("RGB", (64, 64), fond)
    w, h = images[0].size
    colonnes = max(1, min(int(colonnes), len(images)))
    lignes = math.ceil(len(images) / colonnes)
    m = int(marge if marge is not None else max(8, round(0.03 * w)))
    par_image = [str(x) if x else "" for x in legende] if isinstance(legende, (list, tuple)) else []
    titre = legende if isinstance(legende, str) and legende else None
    pl, pt = _police(max(12, round(0.045 * w))), _police(max(16, round(0.06 * w)), True)
    h_leg = round(pl.size * 1.7) if any(par_image) else 0
    h_titre = round(pt.size * 2.0) if titre else 0
    out = Image.new("RGB", (colonnes * w + (colonnes + 1) * m, h_titre + lignes * (h + h_leg) + (lignes + 1) * m), fond)
    dr = ImageDraw.Draw(out)
    if titre:
        dr.text((out.width / 2, m + h_titre / 2), _couper(dr, titre, pt, out.width - 2 * m), fill=encre, font=pt,
                anchor="mm")
    for i, im in enumerate(images):
        x, y = m + (i % colonnes) * (w + m), h_titre + m + (i // colonnes) * (h + h_leg + m)
        out.paste(im if im.size == (w, h) else im.resize((w, h), Image.LANCZOS), (x, y))
        if i < len(par_image) and par_image[i]:
            dr.text((x + w / 2, y + h + h_leg / 2), _couper(dr, par_image[i], pl, w), fill=encre, font=pl, anchor="mm")
    return out
