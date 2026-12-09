"""PLATEAU AUTOMATIQUE : N pieces (ex. 15 jetons) placees au mieux sur le plateau d'une machine.

Imbrication par rectangles englobants (MaxRects, rotations de 90 degres), espacement minimal entre pieces et bordure
au bord du plateau. Plusieurs heuristiques x plusieurs ordres de tri sont essayes, le meilleur gagne (le plus de pieces
placees, puis l'emprise la plus compacte). Ce qui ne tient pas part sur un plateau suivant : rien n'est jamais perdu.
Le groupe place est centre dans la zone utile (le centre du plateau est la ou le premier calibrage est le meilleur).

Garanties prouvees par tests/test_file_plateau.py : aucun chevauchement (espacement compris), tout dans la zone utile
(bordure comprise), densite calculee sur l'empreinte reelle (enveloppe convexe projetee) et sur les rectangles.
Pur calcul : ce module ne parle a aucune imprimante.
"""
from __future__ import annotations

import math

import numpy as np

EPS = 1e-6
HEURISTIQUES = ("cote_court", "surface", "bas_gauche")
TRIS = {
    "surface": lambda r: -(r["w"] * r["h"]),
    "grand_cote": lambda r: -max(r["w"], r["h"]),
    "hauteur": lambda r: -r["h"],
    "perimetre": lambda r: -(r["w"] + r["h"]),
}


# ------------------------------------------------------------------ MaxRects
class _MaxRects:
    def __init__(self, x0: float, y0: float, W: float, H: float):
        self.libres = [(x0, y0, W, H)]

    def _score(self, h, fx, fy, fw, fh, w, hh):
        if h == "cote_court":
            return (min(fw - w, fh - hh), max(fw - w, fh - hh))
        if h == "surface":
            return (fw * fh - w * hh, min(fw - w, fh - hh))
        return (fy + hh, fx)                                   # bas_gauche

    def trouver(self, w, h, rotation, heur):
        best = None
        for (fx, fy, fw, fh) in self.libres:
            for (ww, hh, rot) in ((w, h, False), (h, w, True)) if rotation and abs(w - h) > EPS else ((w, h, False),):
                if ww <= fw + EPS and hh <= fh + EPS:
                    s = self._score(heur, fx, fy, fw, fh, ww, hh)
                    if best is None or s < best[0]:
                        best = (s, fx, fy, ww, hh, rot)
        return best

    def placer(self, x, y, w, h):
        nouveaux = []
        for (fx, fy, fw, fh) in self.libres:
            if x >= fx + fw - EPS or x + w <= fx + EPS or y >= fy + fh - EPS or y + h <= fy + EPS:
                nouveaux.append((fx, fy, fw, fh))
                continue
            if x > fx + EPS:
                nouveaux.append((fx, fy, x - fx, fh))
            if x + w < fx + fw - EPS:
                nouveaux.append((x + w, fy, fx + fw - x - w, fh))
            if y > fy + EPS:
                nouveaux.append((fx, fy, fw, y - fy))
            if y + h < fy + fh - EPS:
                nouveaux.append((fx, y + h, fw, fy + fh - y - h))
        # retire les rectangles libres contenus dans un autre
        propres = []
        for i, a in enumerate(nouveaux):
            if a[2] <= EPS or a[3] <= EPS:
                continue
            contenu = False
            for j, b in enumerate(nouveaux):
                if i != j and a[0] >= b[0] - EPS and a[1] >= b[1] - EPS and a[0] + a[2] <= b[0] + b[2] + EPS \
                        and a[1] + a[3] <= b[1] + b[3] + EPS and (a != b or i > j):
                    contenu = True
                    break
            if not contenu:
                propres.append(a)
        self.libres = propres


def _essai(rects, W, H, esp, bord, rotation, heur, cle_tri):
    """Un essai : rectangles gonfles de l'espacement ; zone utile = plateau - bordures (+ esp : le dernier n'en a pas besoin)."""
    zone_w, zone_h = W - 2 * bord + esp, H - 2 * bord + esp
    if zone_w <= 0 or zone_h <= 0:
        return [], [r["id"] for r in rects]
    mr = _MaxRects(0.0, 0.0, zone_w, zone_h)
    places, refus = [], []
    for r in sorted(rects, key=TRIS[cle_tri]):
        b = mr.trouver(r["w"] + esp, r["h"] + esp, rotation, heur)
        if b is None:
            refus.append(r["id"])
            continue
        _, x, y, ww, hh, rot = b
        mr.placer(x, y, ww, hh)
        places.append({"id": r["id"], "x": x, "y": y, "w": ww - esp, "h": hh - esp, "rot": 90 if rot else 0})
    return places, refus


def imbriquer(pieces: list, plateau: tuple, espacement: float = 3.0, bordure: float = 5.0, rotation: bool = True) -> dict:
    """pieces : [{"id", "w", "h"}] (mm, empreinte XY). plateau : (W, H) mm.
    Rend {"places": [{id, x, y, w, h, rot}] (coin bas-gauche en coordonnees plateau), "non_places": [ids],
    "emprise": [w, h], "densite_rect": 0..1, "essai": nom}."""
    W, H = float(plateau[0]), float(plateau[1])
    esp, bord = max(float(espacement), 0.0), max(float(bordure), 0.0)
    rects = [{"id": p["id"], "w": float(p["w"]), "h": float(p["h"])} for p in pieces]
    for r in rects:
        if r["w"] <= 0 or r["h"] <= 0:
            raise ValueError(f"empreinte nulle : {r['id']}")
    meilleur = None
    for heur in HEURISTIQUES:
        for tri in TRIS:
            places, refus = _essai(rects, W, H, esp, bord, rotation, heur, tri)
            if places:
                ew = max(p["x"] + p["w"] for p in places) - min(p["x"] for p in places)
                eh = max(p["y"] + p["h"] for p in places) - min(p["y"] for p in places)
            else:
                ew = eh = 0.0
            cle = (-len(places), ew * eh, max(ew, eh))
            if meilleur is None or cle < meilleur[0]:
                meilleur = (cle, places, refus, ew, eh, f"{heur}/{tri}")
    _, places, refus, ew, eh, nom = meilleur
    # centre le groupe dans la zone utile
    if places:
        x0, y0 = min(p["x"] for p in places), min(p["y"] for p in places)
        dx = bord + (W - 2 * bord - ew) / 2 - x0
        dy = bord + (H - 2 * bord - eh) / 2 - y0
        for p in places:
            p["x"], p["y"] = round(p["x"] + dx, 4), round(p["y"] + dy, 4)
    surf = sum(p["w"] * p["h"] for p in places)
    return {"places": places, "non_places": refus, "emprise": [round(ew, 2), round(eh, 2)],
            "densite_rect": round(surf / (W * H), 4), "essai": nom, "plateau": [W, H],
            "espacement": esp, "bordure": bord}


def en_plateaux(pieces: list, plateau: tuple, espacement=3.0, bordure=5.0, rotation=True, max_plateaux=50) -> list:
    """Autant de plateaux qu'il faut. Une piece plus grande que la zone utile est signalee (jamais placee en silence)."""
    reste, out = list(pieces), []
    while reste and len(out) < max_plateaux:
        r = imbriquer(reste, plateau, espacement, bordure, rotation)
        if not r["places"]:
            break
        out.append(r)
        ids = set(r["non_places"])
        reste = [p for p in reste if p["id"] in ids]
    if reste:
        out.append({"places": [], "non_places": [p["id"] for p in reste], "trop_grand": True, "plateau": list(plateau),
                    "emprise": [0, 0], "densite_rect": 0.0, "essai": "", "espacement": espacement, "bordure": bordure})
    return out


def verifier(res: dict) -> list:
    """Problemes d'un placement (vide = sain) : chevauchement avec espacement, sortie de la zone utile."""
    W, H = res["plateau"]
    esp, bord = res.get("espacement", 0.0), res.get("bordure", 0.0)
    pb = []
    ps = res["places"]
    for p in ps:
        if p["x"] < bord - 1e-3 or p["y"] < bord - 1e-3 or p["x"] + p["w"] > W - bord + 1e-3 or p["y"] + p["h"] > H - bord + 1e-3:
            pb.append(f"{p['id']} hors de la zone utile")
    for i in range(len(ps)):
        a = ps[i]
        for b in ps[i + 1:]:
            ecart_x = max(b["x"] - (a["x"] + a["w"]), a["x"] - (b["x"] + b["w"]))
            ecart_y = max(b["y"] - (a["y"] + a["h"]), a["y"] - (b["y"] + b["h"]))
            if max(ecart_x, ecart_y) < esp - 1e-3:
                pb.append(f"{a['id']} et {b['id']} trop proches ({max(ecart_x, ecart_y):.2f} mm < {esp} mm)")
    return pb


# ------------------------------------------------------------------ maillages
def empreinte(m) -> dict:
    """Empreinte XY d'un maillage : rectangle englobant + surface reelle (enveloppe convexe projetee)."""
    lo, hi = m.bounds
    xy = np.asarray(m.vertices)[:, :2]
    aire = 0.0
    try:
        from scipy.spatial import ConvexHull
        aire = float(ConvexHull(xy).volume)                    # en 2D, volume = aire
    except Exception:
        aire = float((hi[0] - lo[0]) * (hi[1] - lo[1]))
    return {"w": float(hi[0] - lo[0]), "h": float(hi[1] - lo[1]), "z": float(hi[2] - lo[2]), "aire": aire}


def matrice_placement(m, place: dict, matrice=None) -> list:
    """Matrice 4x4 (colonne-majeur, convention three.js de c3d.transformer) qui pose la piece a sa place :
    matrice d'origine, coin bas-gauche a l'origine, rotation 90 degres autour de Z si besoin, translation (x, y), Z = 0."""
    M0 = np.eye(4) if matrice is None else np.asarray(matrice, float).reshape(4, 4).T
    lo, hi = m.bounds                                          # m : deja transforme par `matrice`
    T1 = np.eye(4)
    T1[:3, 3] = [-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]]
    R = np.eye(4)
    if place.get("rot"):
        R[:2, :2] = [[0, -1], [1, 0]]
    T2 = np.eye(4)
    T2[:3, 3] = [place["x"] + place["w"] / 2, place["y"] + place["h"] / 2, 0]
    M = T2 @ R @ T1 @ M0
    return [float(v) for v in M.T.flatten()]


def densite_reelle(places: list, aires: dict, plateau) -> float:
    return round(sum(aires.get(p["id"], p["w"] * p["h"]) for p in places) / (plateau[0] * plateau[1]), 4)


def apercu_svg(res: dict, noms: dict | None = None, couleurs: dict | None = None, largeur_px: int = 420) -> str:
    """Apercu vu de dessus (SVG), Y vers le haut comme sur la machine."""
    W, H = res["plateau"]
    k = largeur_px / W
    hp = H * k
    b = res.get("bordure", 0) * k
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {largeur_px:.0f} {hp:.0f}" width="{largeur_px:.0f}" '
         f'height="{hp:.0f}"><rect width="100%" height="100%" fill="#1d2126" rx="6"/>'
         f'<rect x="{b:.1f}" y="{b:.1f}" width="{largeur_px - 2 * b:.1f}" height="{hp - 2 * b:.1f}" fill="none" '
         f'stroke="#555" stroke-dasharray="4 3"/>']
    for p in res["places"]:
        x, y, w, h = p["x"] * k, hp - (p["y"] + p["h"]) * k, p["w"] * k, p["h"] * k
        c = (couleurs or {}).get(p["id"], "#4aa3ff")
        nom = (noms or {}).get(p["id"], p["id"])
        s.append(f'<g><title>{_xml(nom)}{" (90°)" if p.get("rot") else ""}</title><rect x="{x:.1f}" y="{y:.1f}" '
                 f'width="{w:.1f}" height="{h:.1f}" fill="{_xml(c)}" fill-opacity=".75" stroke="#fff" stroke-width=".6"/></g>')
    s.append("</svg>")
    return "".join(s)


def _xml(t) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def temps_lot(temps_unitaire_s: list, n_pieces: int) -> int:
    """Temps d'un lot quand on n'a que des estimations unitaires : la chauffe/calibrage (180 s) n'est payee qu'une fois,
    et chaque piece en plus ajoute des deplacements entre pieces (~4 s par couche partagee, borne prudente)."""
    if not temps_unitaire_s:
        return 0
    base = sum(max(t - 180, 0) for t in temps_unitaire_s) + 180
    return int(base + 4 * max(n_pieces - 1, 0) * math.sqrt(max(n_pieces, 1)))
