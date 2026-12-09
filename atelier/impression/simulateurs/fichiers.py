"""Fichiers d'ESSAI pour les simulateurs et les tests : un petit G-code Klipper facon K2 SE et une archive .gcode.3mf
facon Bambu Studio pour l'A1. Ils sont FABRIQUES A LA MAIN d'apres le format documente (noms de fichiers de l'archive,
slice_info.config, project_settings.config, marqueurs du G-code) et le G-code de demarrage officiel de l'A1 (qui sort
expres du plateau) : ce ne sont pas des sorties d'un vrai trancheur, et ils n'impriment rien d'utile.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path


def gcode_k2(chemin, x_max: float = 150.0, temp_buse: int = 220, temp_lit: int = 60, start_print: bool = True,
             pause: bool = False, couches: int = 3) -> Path:
    """Carre de 50 mm pose au milieu du plateau 220 x 215. `x_max` > 220 fabrique un fichier hors volume."""
    l = ["; SHW 3DLAB : fichier d'essai (simulateur), pas une vraie impression", "M140 S%d" % temp_lit, "M104 S%d" % temp_buse]
    if start_print:
        l.append(f"START_PRINT EXTRUDER_TEMP={temp_buse} BED_TEMP={temp_lit}")
    l += ["G90", "M83", "G92 E0"]
    for c in range(couches):
        z = 0.2 * (c + 1)
        l += [f";LAYER:{c}", f"G0 X100 Y100 Z{z:.2f} F6000", f"G1 X{x_max:.1f} Y100 E1.6 F1800",
              f"G1 X{x_max:.1f} Y150 E1.6", "G1 X100 Y150 E1.6", "G1 X100 Y100 E1.6"]
        if pause and c == 1:
            l += ["M400", "PAUSE"]
    l += ["END_PRINT", ""]
    chemin = Path(chemin)
    chemin.write_text("\n".join(l), encoding="utf8")
    return chemin


def _gcode_a1(filaments: int, modele: str, x_max: float, temp_buse: int, marqueurs: bool, couches: int) -> str:
    l = ["; HEADER_BLOCK_START", "; BambuStudio 02.02.00.85 (fichier d'essai SHW 3DLAB)", f"; total layer number: {couches}",
         "; HEADER_BLOCK_END", "", "; CONFIG_BLOCK_START", f"; printer_model = {modele}", "; CONFIG_BLOCK_END", "",
         "; EXECUTABLE_BLOCK_START", "M73 P0 R1",
         ";===== machine: A1 =========================", "M104 S140", "M140 S65", "G90", "M83",
         "G1 X-28.5 F30000", "G1 X-48.2 F3000",                    # essuyage : hors plateau, voulu par le profil officiel
         "G0 X108 Y-0.5 F30000", "G0 X128 E8 F1200",               # ligne de purge a Y -0,5 : depot hors plateau, voulu
         "G91", "G2 I-0.75 J0 X-1.5", "G90",                       # nettoyage en coordonnees relatives
         f"M109 S{temp_buse}"]
    if marqueurs:
        l.append("; MACHINE_START_GCODE_END")
    for c in range(couches):
        z = 0.2 * (c + 1)
        l += ["; CHANGE_LAYER", f"; Z_HEIGHT: {z:.2f}", "; LAYER_HEIGHT: 0.2", f"G1 Z{z:.2f} F1200",
              "; FEATURE: Outer wall", "G1 X100 Y100 F12000", f"G1 X{x_max:.1f} Y100 E1.6 F3000",
              f"G1 X{x_max:.1f} Y150 E1.6", "G1 X100 Y150 E1.6", "G1 X100 Y100 E1.6"]
        if filaments > 1 and c == 1:                              # un changement de filament : goulotte a X -48,2, X 267
            l += ["M620 S1A", "G1 X267 F18000", "G1 X-48.2 F3000", "; FLUSH_START", "G1 E12 F300", "; FLUSH_END",
                  "T1", "M621 S1A", "; FEATURE: Outer wall", "G1 X110 Y110 F12000", "G1 X140 Y110 E1.0 F3000"]
    if marqueurs:
        l.append("; MACHINE_END_GCODE_START")
    l += ["G1 X-13.0 F3000", "M104 S0", "M140 S0", "; EXECUTABLE_BLOCK_END", ""]
    return "\n".join(l)


COULEURS = ["#FF6410", "#151515", "#F4F4F2", "#2060C0"]


def gcode_3mf_a1(chemin, filaments: int = 1, modele: str = "Bambu Lab A1", modele_id: str = "N2S", x_max: float = 150.0,
                 temp_buse: int = 220, types: list | None = None, projet: int | None = None, utilises: list | None = None,
                 marqueurs: bool = True, reglages: bool = True, infos: bool = True, tranche: bool = True,
                 couches: int = 3) -> Path:
    """Archive .gcode.3mf d'essai. `projet` : nombre de filaments DU PROJET (>= ceux utilises) ; `utilises` : numeros
    (a partir de 1) des filaments du plateau. `tranche=False` : un projet sans G-code. `x_max` > 256 : hors volume."""
    types = types or ["PLA"] * max(filaments, projet or 0)
    projet = projet or filaments
    utilises = utilises or list(range(1, filaments + 1))
    chemin = Path(chemin)
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types '
                   'xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("3D/3dmodel.model", '<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter"/>')
        if tranche:
            z.writestr("Metadata/plate_1.gcode", _gcode_a1(len(utilises), modele, x_max, temp_buse, marqueurs, couches))
        if infos:
            fil = "".join(f'<filament id="{i}" tray_info_idx="GFA00" type="{types[i - 1]}" color="{COULEURS[(i - 1) % 4]}" '
                          f'used_m="{0.4 * i:.2f}" used_g="{1.2 * i:.2f}" />' for i in utilises)
            z.writestr("Metadata/slice_info.config", '<?xml version="1.0" encoding="UTF-8"?><config><header>'
                       '<header_item key="X-BBL-Client-Type" value="slicer"/></header><plate>'
                       '<metadata key="index" value="1"/>' f'<metadata key="printer_model_id" value="{modele_id}"/>'
                       '<metadata key="nozzle_diameters" value="0.4"/><metadata key="prediction" value="754"/>'
                       '<metadata key="weight" value="3.60"/>' f'{fil}</plate></config>')
        if reglages:
            z.writestr("Metadata/project_settings.config", json.dumps({
                "printer_model": modele, "printer_settings_id": f"{modele} 0.4 nozzle", "nozzle_diameter": ["0.4"],
                "curr_bed_type": "Textured PEI Plate", "printable_height": "256",
                "filament_colour": [COULEURS[i % 4] for i in range(projet)], "filament_type": types[:projet],
                "filament_settings_id": [f"Bambu {t} Basic @BBL A1" for t in types[:projet]]}))
    return chemin
