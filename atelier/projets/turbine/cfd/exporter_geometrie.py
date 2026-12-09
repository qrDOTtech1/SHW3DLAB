"""Exporte la geometrie AERODYNAMIQUE de la turbine pour OpenFOAM : surfaces en METRES, posees a leur place de montage.

Surfaces (une par patch) : carene (conduit + aubes + carter + cone + bossage), plaque_moteur (ferme le carter a l'arriere),
moteur (bloc NEMA 17 42.3 x 42.3 x 40 derriere la plaque), rotor (moyeu + pales, pose a sa place).
Ecrit aussi geometrie.json : axe, vitesse de rotation, rayon / bornes de la zone tournante, point dans l'air libre.

    python exporter_geometrie.py <dossier_sortie> [params_json]
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import trimesh

racine = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(racine))
from atelier.projets.turbine.turbine import turbine                      # noqa: E402


def exporter(dossier: Path, params: dict | None = None) -> dict:
    params = params or {}
    out, info = turbine(params)
    noms, poses = info["noms"], info["assemblage"]

    def posee(nom):
        m = out[noms.index(nom)].copy()
        m.apply_transform(np.array(poses[noms.index(nom)]))
        return m
    surfaces = {"carene": posee("carene"), "plaque_moteur": posee("plaque_moteur"), "rotor": posee("rotor")}
    moteur = trimesh.creation.box(extents=(42.3, 42.3, 40.0))
    moteur.apply_translation((0, 0, -20.0))
    surfaces["moteur"] = moteur
    dossier.mkdir(parents=True, exist_ok=True)
    for nom, m in surfaces.items():
        m = m.copy()
        m.apply_scale(0.001)
        m.export(dossier / f"{nom}.stl")
    b = {n: (m.bounds * 0.001).round(5).tolist() for n, m in surfaces.items()}
    rotor_b = surfaces["rotor"].bounds
    D = float(params.get("diametre", 108)) / 1000
    clr = float(params.get("jeu_bout", 1.0)) / 1000
    z0, z1 = rotor_b[0][2] / 1000 - 0.003, rotor_b[1][2] / 1000 + 0.003
    geo = {"omega_rad_s": 2 * math.pi * info["rpm_helice"] / 60, "rpm": info["rpm_helice"], "axe": [0, 0, 1],
           "rayon_helice_m": D / 2, "rayon_conduit_interieur_m": D / 2 + clr, "zone_tournante": {"rayon_m": D / 2 + clr - 0.0004, "z0": z0, "z1": z1},
           "bornes_m": b, "poussee_bem_g": info["poussee_g"], "debit_bem_m3h": info["debit_m3h"], "puissance_bem_W": info["puissance_absorbee_W"],
           "z_haut_conduit_m": surfaces["carene"].bounds[1][2] / 1000, "z_bas_m": -0.040}
    (dossier / "geometrie.json").write_text(json.dumps(geo, indent=1), encoding="utf8")
    return geo


if __name__ == "__main__":
    cible = Path(sys.argv[1])
    geo = exporter(cible, json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
    print("geometrie exportee dans", cible, "| rotation %.0f tr/min | BEM : %.0f g, %.0f m3/h" % (geo["rpm"], geo["poussee_bem_g"], geo["debit_bem_m3h"]))
