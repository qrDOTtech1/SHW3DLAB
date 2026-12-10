"""Tests des QUALITES D'IMPRESSION sur du VRAI G-code CuraEngine (K2 SE), apres le retour d'impression du 10/12 :
carte NFC imprimee en Fine « moche : creux sur la surface du dessus ».

On tranche une carte NFC type (85 x 55 x ~2,4 mm, remplissage 100 % lignes, decor en relief) dans chaque qualite et on
RELIT le G-code : epaisseur pleine du dessus en mm (>= 1 mm), peau du dessus monotone et lente, lissage (ironing)
present en Boutique / Vitrine, sur toutes les surfaces pleines en Vitrine, dessous soigne en Boutique / Vitrine.

    python tests/test_qualites.py

Rien n'est envoye a une imprimante : on produit des fichiers dans un dossier temporaire.
"""
import math
import re
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

import trimesh  # noqa: E402

from atelier.impression import reglages as R, trancheurs as T  # noqa: E402
from atelier.noyau import slicer  # noqa: E402


def analyser(chemin, hauteur: float | None = None) -> dict:
    """Relit un G-code Cura : par couche, types imprimes, vitesse max des extrusions de peau (SKIN), et passes de
    lissage (extrusions de peau a debit tres faible). E absolu (M82) ou relatif (M83) gere."""
    couches, cur = [], None
    x = y = 0.0
    e_abs, rel, f = 0.0, False, 0.0
    typ = None
    for ligne in open(chemin, encoding="utf8", errors="ignore"):
        ligne = ligne.strip()
        if ligne.startswith(";LAYER:"):
            cur = {"n": int(ligne[7:]), "types": set(), "skin_f": [], "skin": [], "z": None}
            couches.append(cur)
            continue
        if ligne.startswith(";TYPE:"):
            typ = ligne[6:]
            if cur is not None:
                cur["types"].add(typ)
            continue
        if ligne.startswith("M82"):
            rel = False
        elif ligne.startswith("M83"):
            rel = True
        elif ligne.startswith("G92"):
            m = re.search(r"E([-\d.]+)", ligne)
            if m:
                e_abs = float(m.group(1))
        if not (ligne.startswith("G1") or ligne.startswith("G0")):
            continue
        v = dict((k, float(n)) for k, n in re.findall(r"([XYZEF])([-\d.]+)", ligne.split(";")[0]))
        nx, ny = v.get("X", x), v.get("Y", y)
        if "F" in v:
            f = v["F"]
        if "Z" in v and cur is not None and cur["z"] is None:
            cur["z"] = v["Z"]
        de = 0.0
        if "E" in v:
            de = v["E"] if rel else v["E"] - e_abs
            e_abs = e_abs + v["E"] if rel else v["E"]
        long_ = math.hypot(nx - x, ny - y)
        if cur is not None and typ == "SKIN" and de > 0 and long_ > 0.3:
            cur["skin_f"].append(f / 60)
            cur["skin"].append(de / long_)
        x, y = nx, ny
    # lissage = peau a debit tres faible : < 30 % d'une ligne normale (0,4 mm x hauteur de couche, filament 1,75)
    h = hauteur or 0.12
    seuil = 0.3 * 0.4 * h / (math.pi * 0.875 ** 2)
    for c in couches:
        c["lissage"] = sum(1 for r in c["skin"] if r < seuil)
        c["peau_pleine"] = sum(1 for r in c["skin"] if r >= seuil)
    return {"couches": couches}


def carte(couche: float):
    from atelier.produits import cartes_nfc as cn
    ms = cn.generer({"couche": couche, "apercu": False})
    imp = ms[0].metadata["infos"]["impression"]
    ind = {k: v for k, v in imp.items() if k not in ("pauses", "remarques")}
    return trimesh.util.concatenate(ms), ind, imp


def trancher(qualite: str, dossier: Path):
    m, ind, imp = carte(R.QUALITES[qualite]["couche_mm"])
    tr = R.mesurer(m)
    r, _ = R.adapter(tr, qualite, indices=ind)
    stl = dossier / f"carte_{qualite}.stl"
    m.export(stl)
    sortie = dossier / f"carte_{qualite}.gcode"
    pz = [p["z_mm"] for p in imp.get("pauses", [])]
    st = slicer.trancher_plat(stl, sortie, T.QUALITE_CURA[qualite], "PLA", extra=R.vers_cura(r), pause_z=pz or None)
    return r, st, analyser(sortie, R.QUALITES[qualite]["couche_mm"])


def unites():
    assert R.ORDRE == ["brouillon", "standard", "fine", "boutique", "vitrine"], R.ORDRE
    assert R.QUALITES["boutique"]["nom"] == "Boutique"
    assert R.QUALITES["fine"]["couche_mm"] >= R.QUALITES["boutique"]["couche_mm"] >= R.QUALITES["vitrine"]["couche_mm"]
    tr = {"volume_cm3": 9, "surface_cm2": 110, "hauteur_mm": 2.4, "surface_plateau_cm2": 46, "contact_pct": 100}
    for q in ("standard", "fine", "boutique", "vitrine"):
        r, _ = R.adapter(tr, q)
        h = r["couche_mm"]
        assert r["dessus"] * h >= 0.999, (q, r["dessus"], h)
        assert r["dessous"] * h >= 0.6 - 1e-6, (q, r["dessous"], h)
        c = R.vers_cura(r)
        assert c["top_layers"] == r["dessus"] and abs(c["top_thickness"] - r["dessus"] * h) < 1e-6
        assert c["roofing_monotonic"] and c["skin_monotonic"] and c["skin_preshrink"] == 0
        assert c["speed_roofing"] <= 60 or q == "standard", (q, c["speed_roofing"])
        assert c["cool_fan_speed"] == 100
        o = R.vers_orca(r)
        assert o["top_surface_pattern"] == "monotonicline" and float(o["top_shell_thickness"]) >= 0.999
    rb, _ = R.adapter(tr, "boutique")
    rv, _ = R.adapter(tr, "vitrine")
    rf, _ = R.adapter(tr, "fine")
    assert rb["lissage"] and not rb["lissage_toutes"] and rb["premiere_couche_lente"]
    assert rv["lissage"] and rv["lissage_toutes"] and rv["parois"] >= 5
    assert not rf["lissage"]
    cb, cv = R.vers_cura(rb), R.vers_cura(rv)
    assert cb["ironing_enabled"] and cb["ironing_only_highest_layer"] is False and cb["flooring_monotonic"]
    assert cv["ironing_enabled"] and cv["ironing_only_highest_layer"] is False
    assert cv["ironing_line_spacing"] < cb["ironing_line_spacing"] and cv["speed_ironing"] < cb["speed_ironing"]
    assert cv["speed_wall_0"] <= 40 and cv["acceleration_wall_0"] <= 1500
    assert R.vers_orca(rb)["ironing_type"] == "top" and R.vers_orca(rv)["ironing_type"] == "top"
    assert R.vers_orca(rf)["ironing_type"] == "no ironing"
    q5 = R.quatre_qualites(tr)
    assert list(q5) == R.ORDRE
    t = [q5[k]["estimation"]["temps_s"] for k in R.ORDRE]
    assert t[0] < t[1] < t[2] < t[3] < t[4], t
    assert set(T.QUALITE_CURA) == set(R.QUALITES)
    from atelier.produits import cartes_nfc as cn
    assert all(R.QUALITES[q]["couche_mm"] in cn.COUCHES for q in R.ORDRE)    # cartes regenerables a chaque couche
    print("   unites : 5 qualites, peau en mm, monotone, lissage Boutique (dessus) / Vitrine (toutes)")


def gcode_reel():
    d = Path(tempfile.mkdtemp(prefix="qualites_"))
    res = {}
    for q in ("fine", "boutique", "vitrine"):
        r, st, a = trancher(q, d)
        cs = a["couches"]
        h = r["couche_mm"]
        # couches pleines du dessus du corps : derniere couche ou la peau couvre tout, et les precedentes
        avec_peau = [c for c in cs if c["peau_pleine"] > 20]
        haut = avec_peau[-1]["n"]
        pleines = 0
        for c in reversed([c for c in cs if c["n"] <= haut]):
            if "SKIN" in c["types"] and "FILL" not in c["types"]:
                pleines += 1
            else:
                break
        ep = pleines * h
        assert ep >= 0.99, (q, pleines, h)
        # peau du dessus visible : lente
        # peau du dessus visible (roofing) : la MAJORITE des lignes de peau de la derniere couche pleine est lente
        # (les lignes plus rapides restantes sont sous le decor en relief, invisibles)
        seuil = 0.3 * 0.4 * h / (math.pi * 0.875 ** 2)
        dern = sorted(f_ for f_, r_ in zip(avec_peau[-1]["skin_f"], avec_peau[-1]["skin"]) if r_ >= seuil)
        assert dern and dern[len(dern) // 2] <= R.QUALITES[q]["vitesse_peau_mm_s"] + 1, (q, dern[len(dern) // 2])
        liss = [c["n"] for c in cs if c["lissage"] > 3]
        if q == "fine":
            assert not liss, (q, liss)
        else:   # face de la carte ET dessus du decor lisses : au moins 2 niveaux, dont la face de la carte
            assert len(liss) >= 2 and haut in liss, (q, liss, haut)
        res[q] = (round(ep, 2), len(liss), round(st["temps_s"] / 60), st["filament_g"])
        txt = (d / f"carte_{q}.gcode").read_text(encoding="utf8", errors="ignore")
        assert txt.count("PAUSE") >= 1, q                 # la pause NFC est bien posee
    assert res["fine"][2] < res["boutique"][2] < res["vitrine"][2], res
    print("   G-code reel (dessus mm, couches lissees, min, g) :", res)


if __name__ == "__main__":
    unites()
    if "unites" not in sys.argv[1:]:
        gcode_reel()
    print("OK test_qualites")
