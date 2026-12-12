"""K2 SE tranchee par OrcaSlicer PORTABLE (E:\\SHW-OUTILS\\orcaslicer-*) : sans aucune fenetre, motifs de surface
(Hilbert...), pas de sauts en Z sur une piece plate, decor pose sur la carte qui reste a sa hauteur, pause inseree,
temps et grammes lus, controle de securite OK. Saute proprement si OrcaSlicer n'est pas sur ce poste.
    python tests/test_orca_k2.py"""
import re
import sys
import tempfile
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ICI))

import trimesh  # noqa: E402

from atelier.impression import controle as C, reglages as R, trancheurs as T  # noqa: E402

RES = []


def check(nom, ok, det=""):
    RES.append(bool(ok))
    print(("OK    " if ok else "ECHEC ") + nom, det)


det = T.detecter()
if not det["orcaslicer"]["utilisable"]:
    print("SAUTE : OrcaSlicer portable absent de ce poste")
    sys.exit(0)
check("K2 SE : OrcaSlicer choisi (avant CuraEngine)", T.choisir("creality_k2se", det)["nom"] == "orcaslicer")

carte = trimesh.creation.box([85, 55, 2.0]); carte.apply_translation([110, 107, 1.0])
decor = trimesh.creation.box([40, 8, 0.6]); decor.apply_translation([110, 107, 2.3])        # pose SUR la carte
r, _ = R.adapter({"volume_cm3": 9.5, "surface_cm2": 100, "hauteur_mm": 2.6, "dimensions_mm": [85, 55, 2.6]}, "boutique")
r = R.borner({**r, "motif_dessus": "hilbert", "motif_dessous": "concentrique", "motif": "gyroide"})
pz = [{"z_mm": 1.4, "type": "insertion", "objet": "pastille", "message": "Pose la pastille", "pieces": ["carte"], "logements": []}]
with tempfile.TemporaryDirectory() as t:
    t0 = time.time()
    o = T.trancher("creality_k2se", r, [(carte, 1, "carte"), (decor, 1, "decor")], Path(t), ["PLA"], det=det, pauses=pz)
    duree = time.time() - t0
    g = (Path(t) / o["fichier"]).read_text(encoding="utf8", errors="ignore")
    check("tranche par OrcaSlicer, en quelques secondes (aucune interface)", o["trancheur"] == "orcaslicer" and duree < 60,
          f"{duree:.1f} s")
    regl = lambda k: (re.search(rf"^; {k} = (.*)$", g, re.M) or [None, None])[1]
    check("motif du dessus Hilbert", regl("top_surface_pattern") == "hilbertcurve", regl("top_surface_pattern"))
    check("motif du dessous concentrique", regl("bottom_surface_pattern") == "concentric", regl("bottom_surface_pattern"))
    check("remplissage gyroide", regl("sparse_infill_pattern") == "gyroid", regl("sparse_infill_pattern"))
    check("lissage du dessus", regl("ironing_type") == "top", regl("ironing_type"))
    check("piece plate : aucune levee de buse (z_hop 0)", regl("z_hop") == "0", regl("z_hop"))
    z, n = None, 0
    for l in g.splitlines():
        m = re.match(r"^G[01] .*\bZ([-\d.]+)", l.split(";")[0])
        if m:
            nz = float(m.group(1))
            n += z is not None and nz != z
            z = nz
    check("presque aucun changement de hauteur (une montee par couche)", n < 60, n)
    check("le decor reste SUR la carte (hauteur imprimee 2,6 mm)", z is not None and z >= 2.55, z)
    check("pause pastille inseree une fois", sum(1 for l in g.splitlines() if l.strip() == "PAUSE") == 1)
    check("temps et grammes lus dans le fichier", (o["stats"].get("temps_s") or 0) > 0 and (o["stats"].get("filament_g") or 0) > 0,
          o["stats"])
    v = C.controler(Path(t) / o["fichier"], "creality_k2se", 1)
    check("controle de securite du fichier OK", v["ok"], v.get("problemes"))

print(f"\n{sum(RES)}/{len(RES)} OK")
sys.exit(0 if all(RES) else 1)
