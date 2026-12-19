"""IMAGE -> 3D, etape 1 : vectorisation d'un logo / dessin en polygones 2D imprimables.

image (PNG/JPG, transparence geree) -> niveaux de gris -> seuil (Otsu auto ou manuel) -> contours avec
TROUS (hierarchie OpenCV) -> polygones shapely lisses, mis a l'echelle en mm. Les details plus fins que la
buse sont elimines (ouverture morphologique a l'echelle d'impression) : ce qui reste s'imprime vraiment.
Le resultat est un polygone comme celui d'un prenom : il passe dans tous les produits (incrustation,
relief, changement de filament).
"""
from __future__ import annotations

import io

import cv2
import numpy as np
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union


def _charger(data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        a = np.array(im)[:, :, 3].astype(np.float32) / 255.0
        g = np.array(im.convert("L")).astype(np.float32)
        g = g * a + 255.0 * (1 - a)                 # transparent = fond blanc
        return g.astype(np.uint8), True
    return np.array(im.convert("L")), False


def masque(data: bytes, seuil: int | None = None, inverser: bool | None = None, px_max: int = 900):
    """Masque binaire (True = matiere du motif). Inversion auto : le fond est la couleur majoritaire du bord."""
    g, _ = _charger(data)
    h, w = g.shape
    k = px_max / max(h, w)
    if k < 1:
        g = cv2.resize(g, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    if seuil is None:
        seuil, _ = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    m = g < seuil                                   # sombre = motif
    if inverser is None:
        bord = np.concatenate([m[0], m[-1], m[:, 0], m[:, -1]])
        inverser = bord.mean() > 0.5                # bord majoritairement "motif" -> c'est le fond
    if inverser:
        m = ~m
    return m, int(seuil), bool(inverser)


def polygones(m: np.ndarray, taille_mm: float, detail_min_mm: float = 0.5, lissage_mm: float = 0.12):
    """Masque -> MultiPolygon en mm (plus grande dimension = taille_mm), centre sur (0, 0)."""
    ys, xs = np.nonzero(m)
    if not len(xs):
        raise ValueError("image vide : aucun motif detecte (essaie d'inverser ou de changer le seuil)")
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    m = m[y0:y1, x0:x1]
    mm_px = taille_mm / max(m.shape)
    # ouverture morphologique : supprime ce qui est plus fin que detail_min_mm (non imprimable)
    r = max(1, int(round(detail_min_mm / mm_px / 2)))
    u8 = (m * 255).astype(np.uint8)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    u8 = cv2.morphologyEx(u8, cv2.MORPH_OPEN, ker)
    u8 = cv2.copyMakeBorder(u8, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    cs, hier = cv2.findContours(u8, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        raise ValueError("aucun contour exploitable apres nettoyage (motif trop fin pour cette taille)")
    hier = hier[0]
    polys = []
    for i, c in enumerate(cs):
        if hier[i][3] != -1 or len(c) < 3:          # on part des contours exterieurs
            continue
        ext = c[:, 0, :].astype(float)
        trous = []
        k = hier[i][2]
        while k != -1:
            if len(cs[k]) >= 3:
                trous.append(cs[k][:, 0, :].astype(float))
            k = hier[k][0]
        p = Polygon(ext, trous).buffer(0)
        if p.area > 4:
            polys.append(p)
    u = unary_union(polys)
    # pixels -> mm (Y vers le haut), centre
    u = affinity.scale(u, mm_px, -mm_px, origin=(0, 0))
    b = u.bounds
    u = affinity.translate(u, -(b[0] + b[2]) / 2, -(b[1] + b[3]) / 2)
    u = u.simplify(lissage_mm / 2).buffer(lissage_mm, join_style=1).buffer(-lissage_mm, join_style=1)
    u = u.buffer(0)
    parts = [g for g in (u.geoms if isinstance(u, MultiPolygon) else [u]) if g.area > (detail_min_mm ** 2)]
    return MultiPolygon(parts) if len(parts) > 1 else parts[0]


# ================================================================== methodes de vectorisation
METHODES = {
    "auto": "Automatique (choisit la meilleure)",
    "seuil": "Noir et blanc (seuil de luminosité)",
    "transparence": "Détourage (PNG transparent)",
    "couleurs": "Couleurs (sépare le logo du fond)",
    "silhouette": "Silhouette (tout ce qui n'est pas le fond)",
    "traits": "Traits fins (dessin, signature)",
}


def _charger_rgba(data: bytes, px_max: int):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    a = None
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        a = np.array(im)[:, :, 3]
    rgb = np.array(im.convert("RGB"))
    h, w = rgb.shape[:2]
    k = px_max / max(h, w)
    if k < 1:
        taille = (int(w * k), int(h * k))
        rgb = cv2.resize(rgb, taille, interpolation=cv2.INTER_AREA)
        a = cv2.resize(a, taille, interpolation=cv2.INTER_AREA) if a is not None else None
    return rgb, a


def _bord(x):
    return np.concatenate([x[0], x[-1], x[:, 0], x[:, -1]])


def methode_auto(data: bytes, px_max: int = 900) -> str:
    """Choix automatique : detourage si l'image a une vraie transparence, couleurs si le logo est colore, sinon seuil."""
    rgb, a = _charger_rgba(data, px_max)
    if a is not None and (a < 64).mean() > 0.05 and (a > 192).mean() > 0.02:
        return "transparence"
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    fond = np.median(_bord(rgb).reshape(-1, 3), 0)
    loin = np.linalg.norm(rgb.astype(np.float32) - fond, axis=2) > 40
    if loin.any() and np.median(hsv[..., 1][loin]) > 70:
        return "couleurs"
    return "seuil"


def teinte_interieure(rgb, a):
    """Logo detoure a DEUX teintes (dessin blanc dans un macaron noir, lettres noires dans un rond clair) : masque de la
    teinte interieure, a laisser en creux ; None si le logo est d'un seul tenant (logo tout blanc, plusieurs couleurs cote
    a cote, lettres claires a lisere fin). Regle recopiee dans la page du configurateur (vitrine/sources/creer/logo.js) :
    - plein : alpha > 192 ; vide : alpha < 64 ; L = 0,299 R + 0,587 G + 0,114 B ;
    - bord : pixel plein qui a un pixel vide a 3 px en haut, en bas, a gauche ou a droite ; E = mediane de L sur le bord ;
    - teinte interieure : |L - E| > 90 ; retenue si elle couvre 3 a 65 % des pleins et moins de 12 % du bord."""
    plein, vide = a > 192, a < 64
    if min(a.shape) < 8 or not plein.any():
        return None
    pres = np.zeros_like(vide)
    pres[3:] |= vide[:-3]
    pres[:-3] |= vide[3:]
    pres[:, 3:] |= vide[:, :-3]
    pres[:, :-3] |= vide[:, 3:]
    bord = plein & pres
    if not bord.any():
        return None
    L = rgb.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    autre = np.abs(L - float(np.median(L[bord]))) > 90
    part = (autre & plein).sum() / plein.sum()
    return autre if 0.03 <= part <= 0.65 and (autre & bord).sum() < 0.12 * bord.sum() else None


def masque_methode(data: bytes, methode: str = "auto", seuil=None, inverser=None, px_max: int = 900):
    """Masque binaire selon la methode -> (masque, seuil, inverse, methode utilisee)."""
    methode = methode if methode in METHODES else "auto"
    auto = methode == "auto"
    if auto:
        methode = methode_auto(data, px_max)
    if methode == "seuil":
        m, s, inv = masque(data, seuil, inverser, px_max)
        return m, s, inv, methode
    rgb, a = _charger_rgba(data, px_max)
    if methode == "transparence" and a is not None:
        m = a > 128
        creux = teinte_interieure(rgb, a) if auto else None      # « Detourage » choisi a la main : la silhouette pleine
        if creux is not None:
            m = m & ~creux
    elif methode in ("couleurs", "silhouette", "transparence"):
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        if a is not None:                                    # transparent = fond blanc
            blanc = cv2.cvtColor(np.full((1, 1, 3), 255, np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)[0, 0]
            lab[a < 128] = blanc
        if methode == "couleurs":                            # k-moyennes : les groupes du bord = le fond
            z = lab.reshape(-1, 3)
            crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
            _, etiq, centres = cv2.kmeans(z, 4, None, crit, 3, cv2.KMEANS_PP_CENTERS)
            et = etiq.reshape(lab.shape[:2])
            fond = np.median(_bord(lab).reshape(-1, 3), 0)
            # un groupe est du fond s'il ressemble a la couleur du bord (un meme fond peut etre coupe en 2 groupes)
            motif_k = [k for k in range(len(centres)) if np.linalg.norm(centres[k] - fond) > 15]
            m = np.isin(et, motif_k)
        else:                                                # silhouette : tout ce qui s'ecarte de la couleur du bord
            fond = np.median(_bord(lab).reshape(-1, 3), 0)
            m = np.linalg.norm(lab - fond, axis=2) > (seuil or 18)
    else:                                                    # traits : seuil adaptatif (lignes fines, eclairage inegal)
        g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        if a is not None:
            g = np.where(a < 128, 255, g).astype(np.uint8)
        bloc = max(15, (min(g.shape) // 25) | 1)
        m = cv2.adaptiveThreshold(cv2.GaussianBlur(g, (3, 3), 0), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                  cv2.THRESH_BINARY_INV, bloc, 9) > 0
        if _bord(m).mean() > 0.5:
            m = ~m
    if inverser:
        m = ~m
    return m, int(seuil or 0), bool(inverser), methode


def image_vers_polygone(data: bytes, taille_mm: float, seuil=None, inverser=None, detail_min_mm=0.5, methode="seuil"):
    """methode : "seuil" (historique, par defaut) | "auto" | "transparence" | "couleurs" | "silhouette" | "traits"."""
    if methode and methode != "seuil":
        m, s, inv, methode = masque_methode(data, methode, seuil, inverser)
        p = polygones(m, taille_mm, detail_min_mm)
        n = len(p.geoms) if isinstance(p, MultiPolygon) else 1
        return p, {"seuil": s, "inverse": inv, "methode": methode, "morceaux": n,
                   "dimensions_mm": [round(p.bounds[2] - p.bounds[0], 1), round(p.bounds[3] - p.bounds[1], 1)]}
    m, s, inv = masque(data, seuil, inverser)
    p = polygones(m, taille_mm, detail_min_mm)
    n = len(p.geoms) if isinstance(p, MultiPolygon) else 1
    return p, {"seuil": s, "inverse": inv, "morceaux": n, "dimensions_mm": [round(p.bounds[2] - p.bounds[0], 1),
                                                                            round(p.bounds[3] - p.bounds[1], 1)]}


def apercu_png(poly, px=360, fond=(30, 33, 40), coul=(240, 240, 244), cercle_mm: float | None = None):
    """Image PNG du polygone (pour l'apercu dans l'interface)."""
    b = poly.bounds
    ext = max(b[2] - b[0], b[3] - b[1], cercle_mm or 0) * 1.1
    k = px / ext
    img = np.zeros((px, px, 3), np.uint8)
    img[:] = fond

    def pts(coords):
        return np.array([[(x * k + px / 2), (px / 2 - y * k)] for x, y in coords], np.int32)
    if cercle_mm:
        cv2.circle(img, (px // 2, px // 2), int(cercle_mm / 2 * k), (90, 96, 110), 2, cv2.LINE_AA)
    for g in (poly.geoms if isinstance(poly, MultiPolygon) else [poly]):
        cv2.fillPoly(img, [pts(g.exterior.coords)], coul, cv2.LINE_AA)
        for h in g.interiors:
            cv2.fillPoly(img, [pts(h.coords)], fond, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", img[:, :, ::-1])
    return buf.tobytes()
