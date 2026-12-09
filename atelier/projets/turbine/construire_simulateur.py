"""Assemble le simulateur de turbine : gabarit HTML + polaires.json -> UNE page autonome (aucune dependance, hors ligne).
Sortie : web/simulateur_turbine.html (servi par l'appli : http://localhost:8890/simulateur_turbine.html) et sortie/turbine/SIMULATEUR_TURBINE.html.
    python atelier/projets/turbine/construire_simulateur.py
"""
import json
from pathlib import Path

ici = Path(__file__).resolve().parent
racine = ici.parents[2]
page = (ici / "simulateur.tmpl.html").read_text(encoding="utf8").replace("__POLAIRES__", (ici / "polaires.json").read_text(encoding="utf8"))
for sortie in (racine / "web" / "simulateur_turbine.html", racine / "sortie" / "turbine" / "SIMULATEUR_TURBINE.html"):
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(page, encoding="utf8")
    print("ecrit", sortie, len(page) // 1024, "Ko")
