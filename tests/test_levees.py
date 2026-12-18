"""LEVEES DE BUSE : un plateau de plusieurs pieces separees a de vraies levees sur toutes les couches (K2 SE et A1),
des deplacements plus doux en 1re couche ; une carte seule garde son reglage (aucune levee).
Saute le tranchage si OrcaSlicer n'est pas sur ce poste. Rien n'est envoye a une imprimante.
    python tests/test_levees.py"""
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"
ICI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ICI))

import trimesh  # noqa: E402

from atelier.impression import controle as C, levees as L, reglages as R, trancheurs as T  # noqa: E402

RES = []


def check(nom, ok, det=""):
    RES.append(bool(ok))
    print(("OK    " if ok else "ECHEC ") + nom, det)


def bloc(dx, dy, dz, x, y, z=0.0):
    m = trimesh.creation.box([dx, dy, dz])
    m.apply_translation([x, y, z + dz / 2])
    return m


def grille(h, filaments=1):
    return [(bloc(20, 20, h, 60 + 35 * i, 60 + 35 * j), 1 + i % filaments, f"p{i}{j}") for i in range(3) for j in range(2)]


carte = [(bloc(85, 55, 2, 110, 107), 1, "carte"), (bloc(40, 8, 0.6, 110, 107, 2.0), 1, "decor")]

# ------------------------------------------------------------------ compter les pieces
check("carte + decor pose dessus = 1 piece", L.corps_separes(carte) == 1)
trou = trimesh.creation.annulus(r_min=10, r_max=20, height=3)
trou.apply_translation([110, 107, 1.5 - 1e-3])
pastille = trimesh.creation.cylinder(radius=10, height=3, sections=32)
pastille.apply_translation([110, 107, 1.5 - 1e-3])
check("pastille de couleur 2 incrustee au ras du plateau = 1 piece", L.corps_separes([(trou, 1, "c"), (pastille, 2, "i")]) == 1)
libre = trimesh.creation.cylinder(radius=8, height=3)
libre.apply_translation([110, 107, 1.5 - 1e-3])
check("disque libre dans un anneau (imprime en place) = 2 pieces", L.corps_separes([(trou, 1, "c"), (libre, 1, "d")]) == 2)
fusion = trimesh.util.concatenate([o[0] for o in grille(3)])
check("6 pieces fusionnees en un objet = 6", L.corps_separes([(fusion, 1, "tout")]) == 6)
soupe = trimesh.Trimesh(fusion.triangles.reshape(-1, 3), [[3 * i, 3 * i + 1, 3 * i + 2] for i in range(len(fusion.faces))],
                        process=False)
check("meme compte sur un STL aux sommets non soudes", L.corps_separes([(soupe, 1, "stl")]) == 6)

# ------------------------------------------------------------------ trancher et relire
det = T.detecter()
if not det["orcaslicer"]["utilisable"]:
    print("SAUTE (tranchage) : OrcaSlicer portable absent de ce poste")
    print(f"\n{sum(RES)}/{len(RES)} OK")
    sys.exit(0 if all(RES) else 1)


def tranche(cas):
    nom, modele, objets = cas
    h = max(float(o[0].bounds[1][2]) for o in objets)
    r, _ = R.adapter({"volume_cm3": 15, "surface_cm2": 120, "hauteur_mm": h, "dimensions_mm": [100, 60, h]}, "standard")
    with tempfile.TemporaryDirectory() as t:
        o = T.trancher(modele, r, objets, Path(t), ["PLA"] * max(x[1] for x in objets), det={**det, "bambu_studio": {
            "chemin": None, "utilisable": False}})
        f = Path(t) / o["fichier"]
        return nom, modele, L.mesurer(f), C.controler(f, modele, 1)


CAS = [("6 pieces plates", "creality_k2se", grille(3)), ("6 pieces hautes", "creality_k2se", grille(12)),
       ("6 pieces plates", "bambu_a1", grille(3)), ("6 pieces, 2 couleurs", "bambu_a1", grille(3, 2)),
       ("carte seule", "creality_k2se", carte), ("carte seule", "bambu_a1", carte)]
with ThreadPoolExecutor(2) as ex:
    for nom, modele, m, v in ex.map(tranche, CAS):
        q = f"{modele} {nom} : "
        if nom == "carte seule":
            check(q + "aucune levee en cours de piece", m["suite_leves"] == 0 and m["c1_leves"] <= 1, m)
            continue
        check(q + "aucun trajet long au ras", m["c1_ras"] == 0 and m["suite_ras"] == 0, m)
        check(q + "levees sur toutes les couches", m["c1_leves"] >= 5 and m["suite_leves"] >= 5 * (m["couches"] - 1))
        if modele == "creality_k2se":
            check(q + "1re couche a 150 mm/s au plus", m["c1_vitesse_max_mm_s"] <= 150, m["c1_vitesse_max_mm_s"])
            check(q + "controle de securite du fichier OK", v["ok"], v.get("problemes"))

print(f"\n{sum(RES)}/{len(RES)} OK")
sys.exit(0 if all(RES) else 1)
