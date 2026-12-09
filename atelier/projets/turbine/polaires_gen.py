"""Genere atelier/projets/turbine/polaires.json : polaires CL/CD du profil des pales (NACA 4 chiffres cambre 5 % a 40 %)
calculees avec NeuralFoil (reseau entraine sur XFOIL) pour plusieurs epaisseurs et nombres de Reynolds.

A lancer UNE fois (pas necessaire a l'execution de l'appli : turbine.py lit le JSON) avec un interpreteur ou `aerosandbox` est installe :
    python atelier/projets/turbine/polaires_gen.py
"""
import json
from pathlib import Path

import numpy as np
import aerosandbox as asb

EPAISSEURS = [0.08, 0.10, 0.12, 0.14, 0.16]          # epaisseur relative
REYNOLDS = [2e4, 4e4, 7e4, 1.2e5, 2e5]
ALPHAS = np.arange(-12, 24.01, 0.5)
CAMBRE, POS = 5, 4                                    # meme profil que turbine._naca (m = 0.05, p = 0.4)

sortie = {"alphas": ALPHAS.tolist(), "epaisseurs": EPAISSEURS, "reynolds": REYNOLDS, "cl": [], "cd": [], "confiance": []}
for t in EPAISSEURS:
    af = asb.Airfoil(f"naca{CAMBRE}{POS}{int(round(t * 100)):02d}")
    cl_t, cd_t, cf_t = [], [], []
    for re in REYNOLDS:
        r = af.get_aero_from_neuralfoil(alpha=ALPHAS, Re=re, mach=0.1, model_size="large")
        cl_t.append(np.asarray(r["CL"]).round(4).tolist())
        cd_t.append(np.asarray(r["CD"]).round(5).tolist())
        cf_t.append(float(np.mean(r["analysis_confidence"])))
    sortie["cl"].append(cl_t)
    sortie["cd"].append(cd_t)
    sortie["confiance"].append(cf_t)
chemin = Path(__file__).with_name("polaires.json")
chemin.write_text(json.dumps(sortie), encoding="utf8")
print("ecrit", chemin, "-", chemin.stat().st_size // 1024, "Ko ; confiance moyenne du modele :", np.round(np.mean(sortie["confiance"]), 2))
