"""Tests du RENDU BOUTIQUE (atelier/rendu_boutique, server/ext/rendu_boutique.py) : cache par empreinte, dimensions,
fond transparent, cadrage dans l'image, couleurs, repli sans Blender, routes (vignette en tache de fond, rendu a la
demande, vue 3D). Tout tourne dans sortie/_chantier_rendu_boutique (aucune donnee reelle, aucune imprimante).

    python tests/test_rendu_boutique.py
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
os.environ["SHW_SANS_BLENDER"] = "1"                 # repli : rendu interne, meme si Blender est installe
ESSAIS = ICI / "sortie" / "_chantier_rendu_boutique"
if ESSAIS.exists():
    shutil.rmtree(ESSAIS)                           # dossier d'essai de CE test uniquement
ESSAIS.mkdir(parents=True)

import numpy as np  # noqa: E402
import trimesh  # noqa: E402
from PIL import Image  # noqa: E402

from atelier import rendu_boutique as RB  # noqa: E402

CACHE = ESSAIS / "cache"
T = (320, 240)
OK = []


def ok(nom):
    OK.append(nom)
    print("  ok", nom)


def piece():
    corps = trimesh.creation.box((50, 18, 3))
    corps.apply_translation([0, 0, 1.5])
    deco = trimesh.creation.box((30, 8, 1))
    deco.apply_translation([0, 0, 3.5])
    return [corps, deco]


def boite_non_fond(img, fond=(255, 255, 255), seuil=40):
    a = np.asarray(img.convert("RGB"), np.int16)
    m = np.abs(a - np.array(fond)).sum(2) > seuil
    ys, xs = np.nonzero(m)
    return (xs.min(), ys.min(), xs.max(), ys.max()), m


def test_repli_sans_blender():
    assert RB.trouver_blender() is None and RB.moteur() == "interne"
    ok("repli sans Blender : moteur interne")


def test_dimensions_et_cache():
    f = RB.rendre(piece(), ["#e8e3d8", "#d23a2a"], "trois_quarts", "blanc", T, dossier=CACHE)
    im = Image.open(f)
    assert im.size == T and im.format == "PNG", im.size
    m0 = f.stat().st_mtime_ns
    t = time.time()
    f2 = RB.rendre(piece(), ["#e8e3d8", "#d23a2a"], "trois_quarts", "blanc", T, dossier=CACHE)
    assert f2 == f and f2.stat().st_mtime_ns == m0 and time.time() - t < 1.0, "le cache n'a pas servi"
    f3 = RB.rendre(piece(), ["#e8e3d8", "#2a5ad2"], "trois_quarts", "blanc", T, dossier=CACHE)
    f4 = RB.rendre(piece(), ["#e8e3d8", "#d23a2a"], "face", "blanc", T, dossier=CACHE)
    assert len({f, f3, f4}) == 3, "empreinte : couleur et vue doivent compter"
    ok("dimensions exactes, cache par empreinte (geometrie + couleurs + vue)")


def test_cadrage_toutes_vues():
    for v in ("trois_quarts", "face", "dessus", "detail", "situation"):
        im = Image.open(RB.rendre(piece(), ["#e8e3d8", "#d23a2a"], v, "blanc", T, dossier=CACHE))
        assert im.size == T
        if v in ("detail", "situation"):
            continue                                  # detail = gros plan ; situation = fond bois
        (x0, y0, x1, y1), m = boite_non_fond(im)
        assert x0 > 2 and y0 > 2 and x1 < T[0] - 3 and y1 < T[1] - 3, f"{v} : piece coupee ({x0},{y0},{x1},{y1})"
        assert (x1 - x0) > T[0] * 0.35, f"{v} : piece trop petite"
        a = np.asarray(im.convert("RGB"), float)[m]
        assert a.mean() > 90, f"{v} : image trop sombre ({a.mean():.0f})"
    ok("cadrage : piece entiere, assez grande, pas noire (3/4, face, dessus) ; detail et situation produits")


def test_couleurs_reelles():
    rouge = trimesh.creation.box((40, 40, 4))
    im = Image.open(RB.rendre([rouge], ["#d23a2a"], "dessus", "blanc", T, dossier=CACHE)).convert("RGB")
    c = np.asarray(im, float)[T[1] // 2, T[0] // 2]
    assert c[0] > c[1] + 60 and c[0] > c[2] + 60, c
    ok(f"couleur reelle : centre {c.astype(int).tolist()} (rouge)")


def test_fond_transparent():
    im = Image.open(RB.rendre(piece(), ["#e8e3d8", "#d23a2a"], "trois_quarts", "transparent", T, dossier=CACHE))
    assert im.mode == "RGBA" and im.size == T
    a = np.asarray(im)[..., 3]
    assert a[0, 0] == 0 and a[-1, -1] == 0 and a[0, -1] == 0, "coins non transparents"
    assert a[T[1] // 2, T[0] // 2] == 255, "piece non opaque"
    assert ((a > 0) & (a < 255)).sum() > 50, "pas d'ombre douce semi-transparente"
    ok("fond transparent : coins alpha 0, piece opaque, ombre douce en semi-transparence")


def test_groupes_couleurs():
    ms = piece() + [trimesh.creation.box((5, 5, 5))]
    g, c = RB.grouper(ms, ["#111111", "#ff0000", "#111111"])
    assert len(g) == 2 and c == ["#111111", "#ff0000"], c
    ok("une couleur par maillage regroupee pour le moteur")


def test_routes():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from server.ext import rendu_boutique as ext

    racine = ESSAIS / "app"
    jobs = racine / "sortie" / "jobs"
    j = jobs / "abc123"
    j.mkdir(parents=True)
    corps, deco = piece()
    corps.export(j / "00_base.stl")
    deco.export(j / "00_prenom.stl")
    (j / "couleurs.json").write_text(json.dumps({"base": "b1", "prenom": "b2"}), encoding="utf8")
    (j / "essai.gcode").write_text("; essai\n", encoding="utf8")
    c3d = racine / "sortie" / "c3d"
    c3d.mkdir(parents=True)
    corps.export(c3d / "0123456789ab.stl")
    data = racine / "data"
    (data / "projets").mkdir(parents=True)
    (data / "projets" / "p1.json").write_text(json.dumps({"type": "creation3d", "donnees": {"objets": [
        {"fichier": "0123456789ab", "matrice": None, "bobine": "b2"}]}}), encoding="utf8")
    etat = {"bobines": [{"id": "b1", "couleur": "#f4f4f2"}, {"id": "b2", "couleur": "#d23a2a"}]}
    app = FastAPI()
    ctx = SimpleNamespace(lire=lambda: etat, ICI=racine, JOBS_DIR=jobs, DATA=data, RENDUS_BOUTIQUE=ESSAIS / "cache_app")
    ext.monter(app, ctx)
    cl = TestClient(app)
    ext.TAILLE_VIGNETTE = (320, 240)
    r = cl.get("/api/rendu/boutique/vignette/abc123/essai.gcode")
    assert r.status_code == 404, r.status_code                  # mise en file, pas bloquant
    for _ in range(120):
        r = cl.get("/api/rendu/boutique/vignette/abc123/essai.gcode")
        if r.status_code == 200:
            break
        time.sleep(0.5)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png", r.status_code
    ok("vignette : 404 puis image boutique prete apres le rendu en tache de fond")
    assert cl.get("/api/rendu/boutique/vignette/..%2F/x").status_code in (400, 404)
    m = cl.get("/api/rendu/boutique/modele", params={"job": "abc123", "fichier": "essai.gcode"}).json()
    assert len(m["pieces"]) == 2 and {p["couleur"] for p in m["pieces"]} == {"#f4f4f2", "#d23a2a"}, m
    r = cl.post("/api/rendu/boutique", json={"job": "abc123", "fichier": "essai.gcode", "vues": ["trois_quarts", "dessus"],
                                              "taille": [320, 240], "nom": "porte cle"}).json()
    assert [i["vue"] for i in r["images"]] == ["trois_quarts", "dessus"] and r["moteur"] == "interne"
    img = cl.get(r["images"][0]["url"])
    assert img.status_code == 200 and Image.open(__import__("io").BytesIO(img.content)).size == (320, 240)
    assert (Path(r["rangees"]) / "dessus_blanc.png").exists()
    r = cl.post("/api/rendu/boutique", json={"objets": [{"fichier": "0123456789ab", "couleur": "#2a5ad2"}],
                                              "vues": ["face"], "fond": "transparent", "taille": [320, 240]}).json()
    assert r["fond"] == "transparent" and r["images"][0]["url"].endswith("_transparent.png")
    assert cl.post("/api/rendu/boutique", json={"objets": [{"fichier": "../../x"}]}).status_code == 400
    assert cl.get("/api/rendu/boutique/image/..%2Fx.png").status_code in (400, 404)
    for _ in range(120):
        r = cl.get("/api/rendu/boutique/projet/p1")
        if r.status_code == 200:
            break
        time.sleep(0.5)
    assert r.status_code == 200
    assert cl.get("/api/rendu/boutique/modele", params={"projet_id": "p1"}).json()["pieces"][0]["url"] == "/c3d/0123456789ab.stl"
    ok("routes : rendu a la demande (job, objets, transparent), rangement avec la piece, projet, garde-fous de chemin")


if __name__ == "__main__":
    t0 = time.time()
    for nom, f in list(globals().items()):
        if nom.startswith("test_") and callable(f):
            f()
    print(f"{len(OK)} tests OK en {time.time() - t0:.1f} s")
