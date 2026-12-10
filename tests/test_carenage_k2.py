"""Carénage K2 SE (atelier/projets/carenage_k2) : solides valides, volume K2 SE, jeux de la charnière imprimée en place.
Aucune imprimante.

    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_carenage_k2.py
"""
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
import numpy as np
import trimesh

from atelier.noyau.c3d import vers_trimesh
from atelier.projets.carenage_k2.v1_3 import carenage_k2, GOPROS
from atelier.projets.carenage_k2.v1_2 import TROUS_COTE, COTE_L, COTE_H
from atelier.projets.carenage_k2.v1_0 import charniere, filtre, DEFAUTS, GP_T, GP_GAP

RES = []
VOLUME_K2 = (220, 215, 245)


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond)))
    print(("OK   " if cond else "ECHEC") + f" {nom} {detail}", flush=True)


for F in (40, 60, 80):
    for fx in ("pince", "vis_m3"):
        for dsp in ("equerre", "aligne"):
            out, info = carenage_k2({"ventilateur": F, "fixation": fx, "disposition": dsp, "pl_e": 1.0, "pl_e_porte": 2.0})
            for n, m in out.items():
                t = vers_trimesh(m)
                ext = t.bounds[1] - t.bounds[0]
                comp = len(m.decompose())
                ok = t.is_watertight and t.is_volume and t.volume > 100 and all(e <= v for e, v in zip(ext, VOLUME_K2))
                ok = ok and comp == (2 if n == "charniere" else 1) and abs(t.bounds[0][2]) < 1e-6
                check(f"{F}/{fx}/{dsp}/{n}", ok, f"{ext.round(1)} corps={comp}")

# charnière : les deux ailes séparées d'au moins le jeu (0.3 axial, 0.4 radial -> 0.3 mini partout)
q = dict(DEFAUTS)
a, b = charniere(q)
check("charniere : aucun recouvrement", (a ^ b).volume() < 1e-6)
ta, tb = vers_trimesh(a), vers_trimesh(b)
pts = tb.sample(4000, seed=1) if "seed" in tb.sample.__code__.co_varnames else tb.sample(4000)
d = np.abs(trimesh.proximity.signed_distance(ta, pts))
check("charniere : jeu mini >= 0.28 mm", d.min() >= 0.28, f"{d.min():.3f}")

# filtre : la cassette entre dans son logement, la découpe est donnée
for F in (40, 60, 80):
    box, bac, couv, fi = filtre(dict(DEFAUTS, ventilateur=F))
    tb_, tc = vers_trimesh(box), vers_trimesh(bac)
    check(f"filtre {F} : cassette < boitier", (tc.bounds[1][0] - tc.bounds[0][0]) + 0.5 < tb_.bounds[1][0] - tb_.bounds[0][0])
    check(f"filtre {F} : decoupe filtre", fi["decoupe_filtre_mm"][0] >= F, str(fi["decoupe_filtre_mm"]))

# rehausse : bandeaux et couvercle tiennent dans les coins, tout passe dans le volume K2
from atelier.meca import CATALOGUE
_, inf = carenage_k2({})
for k in ("rehausse : bandeaux avant + arrière (x2)", "rehausse : couvercle (x1)"):
    check(f"rehausse : {k}", k in inf["plaques_mm"], str(inf["plaques_mm"].get(k)))
check("catalogue : v1.2 + archives", CATALOGUE["carenage_k2"]["version"] == "1.3" and CATALOGUE["carenage_k2_v12"]["archive"] and CATALOGUE["carenage_k2_v11"]["archive"] and CATALOGUE["carenage_k2_v10"]["archive"])
ms, i10 = CATALOGUE["carenage_k2_v10"]["fn"]({})
check("archive v1.0 : sans rehausse", "rehausse_coin" not in i10["noms"] and len(ms) == 9)

check("v1.2 : 22 trous dans le panneau", len(TROUS_COTE) == 22 and all(3 <= x <= COTE_L - 3 and 3 <= y <= COTE_H - 3 for x, y in TROUS_COTE))
check("v1.2 : couvercle rehausse < dessus 310.5", inf["plaques_mm"]["rehausse : couvercle (x1)"][0] < 310.5, str(inf["plaques_mm"]["rehausse : couvercle (x1)"]))

for g, (L, H, E) in GOPROS.items():
    o, _ = carenage_k2({"gopro": g})
    t = vers_trimesh(o["gopro_cadre"])
    check(f"cadre gopro {g} : valide, 1 corps, englobe la caméra", t.is_watertight and len(o["gopro_cadre"].decompose()) == 1
          and t.extents[0] > L + 0.8 and t.extents[2] > E + 0.8, str(t.extents.round(1)))

# GoPro : 3 doigts + 2 intervalles = standard (~15.3 mm), 2 doigts passent entre les doigts extérieurs
check("gopro : largeur 3 doigts", abs(3 * GP_T + 2 * GP_GAP - 15.3) < 0.2)
check("gopro : 2 doigts entrent", 2 * GP_T + GP_GAP < 3 * GP_T + 2 * GP_GAP - 2 * GP_T)

ko = [n for n, ok in RES if not ok]
print(f"\n{len(RES) - len(ko)}/{len(RES)} OK")
sys.exit(1 if ko else 0)
