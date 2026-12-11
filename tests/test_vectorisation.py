"""Tests des METHODES DE VECTORISATION des logos (atelier/noyau/image2d.py : masque_methode, methode_auto) et de leur
branchement dans les cartes NFC (reglage logo_methode). Images de synthese, rien d'exterieur.

    python tests/test_vectorisation.py
"""
import io
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

from atelier.noyau import image2d as I  # noqa: E402

ok = 0


def verifie(cond, msg):
    global ok
    assert cond, msg
    ok += 1


def png(im) -> bytes:
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


def disque(fond, couleur, mode="RGB", taille=300):
    im = Image.new(mode, (taille, taille), fond)
    ImageDraw.Draw(im).ellipse((60, 60, 240, 240), fill=couleur)
    return im


def test_auto():
    transp = disque((0, 0, 0, 0), (20, 20, 20, 255), "RGBA")
    verifie(I.methode_auto(png(transp)) == "transparence", "PNG detoure -> transparence")
    colore = disque((255, 255, 255), (255, 100, 16))
    verifie(I.methode_auto(png(colore)) == "couleurs", "logo orange sur blanc -> couleurs")
    noir = disque((255, 255, 255), (15, 15, 15))
    verifie(I.methode_auto(png(noir)) == "seuil", "logo noir sur blanc -> seuil (historique)")


def aire_relative(m):
    return float(m.mean())


def test_methodes():
    attendu = np.pi * 90 ** 2 / 300 ** 2                   # le disque occupe ~28 % de l'image
    cas = {
        "transparence": disque((0, 0, 0, 0), (20, 20, 20, 255), "RGBA"),
        "couleurs": disque((255, 255, 255), (255, 100, 16)),
        "silhouette": disque((235, 235, 235), (180, 180, 190)),  # gris sur gris clair : le seuil echouerait
        "seuil": disque((255, 255, 255), (15, 15, 15)),
    }
    for methode, im in cas.items():
        m, _, _, utilisee = I.masque_methode(png(im), methode)
        verifie(utilisee == methode, f"{methode} : methode appliquee")
        verifie(abs(aire_relative(m) - attendu) < 0.04, f"{methode} : le disque est retrouve ({aire_relative(m):.2f})")
    # traits fins sur fond a eclairage inegal : le seuil global perd une partie du dessin, le seuil adaptatif non
    im = Image.new("L", (400, 300))
    im.putdata([int(150 + 100 * x / 400) for _ in range(300) for x in range(400)])
    d = ImageDraw.Draw(im)
    for i in range(6):
        d.line((30 + 60 * i, 40, 60 + 60 * i, 260), fill=60 + 15 * i, width=4)
    m, _, _, _ = I.masque_methode(png(im.convert("RGB")), "traits")
    verifie(0.02 < aire_relative(m) < 0.15, f"traits : les 6 traits sont isoles du degrade ({aire_relative(m):.3f})")
    p, info = I.image_vers_polygone(png(cas["couleurs"]), 30.0, methode="auto")
    verifie(info["methode"] == "couleurs" and abs((p.bounds[2] - p.bounds[0]) - 30.0) < 0.5, "image_vers_polygone(auto)")
    p2, info2 = I.image_vers_polygone(png(cas["seuil"]), 30.0)
    verifie("methode" not in info2, "appel historique (seuil) inchange")


def test_cartes_nfc():
    import tempfile, os
    with tempfile.TemporaryDirectory() as d:
        os.environ["SHW_DATA"] = d
        (Path(d) / "images").mkdir()
        (Path(d) / "images" / "abcdef012345.img").write_bytes(png(disque((255, 255, 255), (255, 100, 16))))
        from atelier.produits import cartes_nfc as cn
        q = {"objet": "carte", "nom": "Test", "logo": "image", "logo_image": "abcdef012345", "logo_methode": "auto", "apercu": 1}
        r = cn.reglages(q)
        verifie(r["logo_methode"] == "auto", "cartes NFC : logo_methode accepte")
        verifie(cn.reglages({"objet": "carte"})["logo_methode"] == "seuil", "cartes NFC : defaut historique (seuil)")
        ms = cn.generer(q)
        verifie(len(ms) >= 1, "cartes NFC : carte generee avec un logo vectorise en auto")


if __name__ == "__main__":
    t0 = time.time()
    test_auto()
    test_methodes()
    test_cartes_nfc()
    print(f"OK : {ok} verifications ({time.time() - t0:.1f} s)")
