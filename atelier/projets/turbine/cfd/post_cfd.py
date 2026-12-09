"""Post-traitement d'un cas OpenFOAM de la turbine (a lancer DANS WSL, avec pyvista) :
poussee, couple, puissance, debit d'air et lignes de courant -> resultat.json (lu par SHW SIM LAB).

    python3 post_cfd.py <dossier_cas_linux> <dossier_sortie> [titre]

Le cas doit etre reconstruit (reconstructPar -latestTime) et contenir geometrie.json + postProcessing/forces*.
"""
import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np
import pyvista as pv

cas = Path(sys.argv[1])
sortie = Path(sys.argv[2])
titre = sys.argv[3] if len(sys.argv) > 3 else cas.name
geo = json.loads((cas / "geometrie.json").read_text(encoding="utf8"))
om = geo["omega_rad_s"]
nombre = re.compile(r"[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?")


def derniere_ligne(f):
    lignes = [l for l in Path(f).read_text().splitlines() if l.strip() and not l.startswith("#")]
    return [float(x) for x in nombre.findall(lignes[-1])]


def moyenne_fin(f, col, n=40):
    """Moyenne sur les n dernieres iterations (la CFD stationnaire oscille un peu)."""
    lignes = [l for l in Path(f).read_text().splitlines() if l.strip() and not l.startswith("#")][-n:]
    return float(np.mean([[float(x) for x in nombre.findall(l)][col] for l in lignes]))


# ---------------------------------------------------------------- forces et couple (moyennes sur les 40 dernieres iterations)
F = {}
for p in ("forcesRotor", "forcesCarene", "forcesAutres"):
    d = cas / "postProcessing" / p / "0"
    F[p] = {"Fz": moyenne_fin(d / "force.dat", 3), "Fx": moyenne_fin(d / "force.dat", 1), "Fy": moyenne_fin(d / "force.dat", 2),
            "Mz": moyenne_fin(d / "moment.dat", 3)}
poussee_N = sum(v["Fz"] for v in F.values())
couple = abs(F["forcesRotor"]["Mz"])
puissance = couple * om

# ---------------------------------------------------------------- champ de vitesse
(cas / "cas.foam").touch()
lecteur = pv.OpenFOAMReader(str(cas / "cas.foam"))
lecteur.set_active_time_value(lecteur.time_values[-1])
maillage = lecteur.read()["internalMesh"]
if "U" not in maillage.point_data:
    maillage = maillage.cell_data_to_point_data()
zhaut = geo["z_haut_conduit_m"]
Rd = geo["rayon_conduit_interieur_m"]

# debit dans le conduit : somme de -Uz * aire sur une coupe horizontale juste sous l'entree
zp = zhaut - 0.020
coupe = maillage.slice(normal="z", origin=(0, 0, zp)).compute_cell_sizes(length=False, volume=False)
coupe = coupe.point_data_to_cell_data()
c = coupe.cell_centers().points
dedans = np.hypot(c[:, 0], c[:, 1]) < Rd - 0.0005
Uz = coupe.cell_data["U"][:, 2]
debit = float(np.sum(-Uz[dedans] * coupe.cell_data["Area"][dedans]))

# ---------------------------------------------------------------- lignes de courant PROPRES
# pas d'integration ABSOLUS et petits (0.5 mm) : un pas relatif a la taille des mailles saute les parois fines (1.2 mm) ;
# chaque ligne est ensuite verifiee segment par segment (aucune ne doit traverser le conduit).
graines = []
for r in np.linspace(0.031, 0.0535, 7):                                   # dans la veine du conduit, au-dessus du moyeu
    for a in np.linspace(0, 2 * math.pi, 14, endpoint=False):
        graines.append((r * math.cos(a), r * math.sin(a), zhaut + 0.025))
for zz in (zhaut + 0.02, zhaut - 0.012):                                   # air aspire autour de la bouche
    for r in (0.064, 0.078):
        for a in np.linspace(0, 2 * math.pi, 12, endpoint=False):
            graines.append((r * math.cos(a), r * math.sin(a), zz))
src = pv.PolyData(np.array(graines))
sl = maillage.streamlines_from_source(src, vectors="U", integration_direction="forward", initial_step_length=0.0004, step_unit="l",
                                      min_step_length=1e-5, max_step_length=0.0006, max_steps=14000, terminal_speed=1e-3, max_error=1e-6)
lignes, traversent = [], 0
t = sl.lines
i = 0
U = sl.point_data["U"]
while i < len(t):
    n = int(t[i]); ids = t[i + 1:i + 1 + n]; i += n + 1
    if n < 8:
        continue
    p = sl.points[ids]
    r = np.hypot(p[:, 0], p[:, 1]); z = p[:, 2]
    ok = (z[:-1] > 0.050) & (z[:-1] < zhaut - 0.012) & (z[1:] > 0.050) & (z[1:] < zhaut - 0.012)
    if np.any(ok & (((r[:-1] < Rd - 0.0001) & (r[1:] > Rd + 0.0013)) | ((r[:-1] > Rd + 0.0013) & (r[1:] < Rd - 0.0001)))):
        traversent += 1
        continue
    # on coupe la ligne des qu'elle sort de la zone utile (autour de la turbine) : plus de longues droites jusqu'aux bords du domaine
    dehors = np.where((r > 0.19) | (z < -0.12) | (z > zhaut + 0.20))[0]
    if len(dehors):
        n = int(dehors[0]); ids = ids[:n]; p = p[:n]
        if n < 25:
            continue
    v = np.linalg.norm(U[ids], axis=1)
    if float(v.max()) < 0.05:
        continue
    pas = max(1, n // 700)
    ids2 = ids[::pas]
    lignes.append({"p": np.round(sl.points[ids2], 4).ravel().tolist(), "v": np.round(v[::pas], 2).tolist()})
print(f"lignes de courant : {len(lignes)} gardees, {traversent} rejetees (traversee de paroi)")

# ---------------------------------------------------------------- surfaces colorees par la pression (rotor, carene, plaque) + plan de coupe de vitesse
import base64
def b64(a):
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode("ascii")
lecteur.enable_all_patch_arrays()
lecteur.set_active_time_value(lecteur.time_values[-1])
donnees = lecteur.read()
frontieres = donnees["boundary"]
surfaces = []
RHO = 1.2
for nom in ("rotor", "carene", "plaque_moteur", "moteur"):
    try:
        patch = frontieres[nom]
    except Exception:
        continue
    surf = patch.extract_surface().triangulate()
    if "p" not in surf.point_data:
        surf = surf.cell_data_to_point_data()
    nf = surf.n_cells
    cible = 45000
    if nf > cible:
        dec = surf.decimate(1.0 - cible / nf)
        try:
            from scipy.spatial import cKDTree
            idx = cKDTree(surf.points).query(dec.points)[1]
        except Exception:
            idx = np.array([surf.find_closest_point(pt) for pt in dec.points])
        pp = np.asarray(surf.point_data["p"])[idx]
        surf = dec
    else:
        pp = np.asarray(surf.point_data["p"])
    tri = surf.faces.reshape(-1, 4)[:, 1:]
    surfaces.append({"nom": nom, "v": b64(surf.points.astype(np.float32)), "f": b64(tri.astype(np.uint32)), "p": b64((pp * RHO).astype(np.float32)),
                     "nv": int(surf.n_points), "nf": int(len(tri))})
allp = np.concatenate([np.frombuffer(base64.b64decode(s_["p"]), np.float32) for s_ in surfaces if s_["nom"] in ("rotor", "carene")])
pmin, pmax = np.percentile(allp, [6, 94])
# plan x = 0 : vitesse, vorticite (echelle log) et pression sur une grille reguliere (2 mm)
ny, nz = 201, 231
ys = np.linspace(-0.20, 0.20, ny); zs = np.linspace(-0.10, 0.36, nz)
grille = pv.PolyData(np.array([(0.0, y, z) for z in zs for y in ys]))
deriv = maillage.compute_derivative(scalars="U", gradient=False, vorticity=True)
ech = grille.sample(deriv)
valide = np.asarray(ech.point_data["vtkValidPointMask"]).astype(bool)
vit = np.linalg.norm(np.asarray(ech.point_data["U"]), axis=1)
vort = np.linalg.norm(np.asarray(ech.point_data["vorticity"]), axis=1)
pres = np.asarray(ech.point_data["p"]) * RHO if "p" in ech.point_data else np.zeros(len(vit))
vmax = float(np.percentile(vit[valide], 99.5))
lw = np.log10(np.maximum(vort, 1.0)); w0, w1 = 0.5, float(np.percentile(lw[valide], 99.7))
p0, p1 = [float(x) for x in np.percentile(pres[valide], [1, 99])]
q = lambda a, lo, hi: np.where(valide, np.clip((a - lo) / (hi - lo) * 254, 0, 254), 255).astype(np.uint8)
coupe = {"ny": ny, "nz": nz, "y0": float(ys[0]), "y1": float(ys[-1]), "z0": float(zs[0]), "z1": float(zs[-1]),
         "vitesse": {"min": 0.0, "max": round(vmax, 2), "unite": "m/s", "v": base64.b64encode(q(vit, 0, vmax).tobytes()).decode("ascii")},
         "vorticite": {"min": w0, "max": round(w1, 2), "unite": "s-1 (log10)", "v": base64.b64encode(q(lw, w0, w1).tobytes()).decode("ascii")},
         "pression": {"min": round(p0, 2), "max": round(p1, 2), "unite": "Pa", "v": base64.b64encode(q(pres, p0, p1).tobytes()).decode("ascii")}}

res = {"titre": titre, "date": time.strftime("%Y-%m-%d %H:%M"), "rpm": geo["rpm"], "cellules": int(maillage.n_cells),
       "poussee_g": round(poussee_N / 9.81 * 1000, 1), "poussee_N": round(poussee_N, 4), "forces": F, "couple_mNm": round(couple * 1000, 3),
       "puissance_W": round(puissance, 2), "debit_m3h": round(debit * 3600, 1), "plan_debit_z": round(zp, 4),
       "bem": {"poussee_g": geo["poussee_bem_g"], "debit_m3h": geo["debit_bem_m3h"], "puissance_W": geo["puissance_bem_W"]},
       "lignes": lignes, "nb_lignes": len(lignes), "surfaces": surfaces, "pression_Pa": [round(float(pmin), 2), round(float(pmax), 2)], "coupe": coupe}
sortie.mkdir(parents=True, exist_ok=True)
(sortie / "resultat.json").write_text(json.dumps(res), encoding="utf8")
print(f"{titre}: poussee {res['poussee_g']} g (BEM {geo['poussee_bem_g']}), puissance {res['puissance_W']} W (BEM {geo['puissance_bem_W']}), "
      f"debit {res['debit_m3h']} m3/h (BEM {geo['debit_bem_m3h']}), {len(lignes)} lignes de courant, {res['cellules']} cellules")
