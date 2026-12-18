"""TRANCHEURS : detection des trancheurs en ligne de commande et tranchage avec les reglages auto (reglages.py).

Ordre de preference :
  * Bambu Lab A1 -> Bambu Studio CLI, sinon OrcaSlicer CLI (sortie .gcode.3mf, la seule que l'A1 accepte). Sans l'un des
    deux : refus clair (CuraEngine ne produit pas de .gcode.3mf). Voir POUR_HUGO_BAMBU_A1.md.
  * Creality K2 SE -> OrcaSlicer CLI s'il est installe, sinon CuraEngine (le trancheur deja utilise par 3DLAB, avec son
    controle de securite G-code). Creality Print n'est utilise que si SHW_CREALITY_CLI=1 : son mode ligne de commande
    (fork d'OrcaSlicer) n'a jamais ete verifie ici.
Rien n'est installe : detection seulement (Program Files, variables SHW_ORCASLICER / SHW_BAMBU_STUDIO / SHW_CREALITY_PRINT).
Rien ici ne parle a une imprimante.
"""
from __future__ import annotations

import json
import os
import subprocess
import zipfile
from pathlib import Path

from atelier.impression import profils_officiels as PO
from atelier.impression import reglages as R

PF = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")), Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))]
CANDIDATS = {
    "bambu_studio": ("SHW_BAMBU_STUDIO", ["Bambu Studio/bambu-studio.exe", "BambuStudio/bambu-studio.exe"]),
    "orcaslicer": ("SHW_ORCASLICER", ["OrcaSlicer/orca-slicer.exe", "OrcaSlicer/OrcaSlicer.exe"]),
    "creality_print": ("SHW_CREALITY_PRINT", ["Creality/Creality Print 7.3/CrealityPrint.exe",
                                              "Creality/Creality Print 7.2/CrealityPrint.exe",
                                              "Creality/Creality Print 6.1/CrealityPrint.exe"]),
}
QUALITE_CURA = {"brouillon": "rapide", "standard": "normal", "fine": "art", "boutique": "art", "vitrine": "art"}


def _orca_outils():
    """OrcaSlicer PORTABLE de l'atelier (SHW_OUTILS, E:\\SHW-OUTILS ou %LOCALAPPDATA%\\SHW-OUTILS) : sans fenetre."""
    from atelier.impression import orca_installe
    return orca_installe.trouver()


def detecter() -> dict:
    out = {}
    for nom, (var, rel) in CANDIDATS.items():
        chemin = None
        if os.environ.get(var) and Path(os.environ[var]).is_file():
            chemin = Path(os.environ[var])
        elif nom == "orcaslicer" and _orca_outils():         # version portable rangee par 3DLAB (sans installation)
            chemin = _orca_outils()
        else:
            for base in PF:
                for r in rel:
                    if (base / r).is_file():
                        chemin = base / r
                        break
                if chemin:
                    break
        out[nom] = {"chemin": str(chemin) if chemin else None,
                    "utilisable": bool(chemin) and (nom != "creality_print" or os.environ.get("SHW_CREALITY_CLI") == "1")}
    try:
        from atelier.noyau import slicer
        out["curaengine"] = {"chemin": str(slicer.ENGINE) if slicer.ENGINE.exists() else None,
                             "utilisable": slicer.ENGINE.exists()}
    except Exception:
        out["curaengine"] = {"chemin": None, "utilisable": False}
    return out


def choisir(modele: str, det: dict | None = None) -> dict:
    """Quel trancheur pour ce modele d'imprimante. {'nom', 'chemin', 'note'} ; nom None = impossible ici."""
    det = det or detecter()
    if modele == "bambu_a1":
        for n in ("bambu_studio", "orcaslicer"):
            if det[n]["utilisable"]:
                return {"nom": n, "chemin": det[n]["chemin"], "note": ""}
        from atelier.impression import orca_installe
        return {"nom": "orcaslicer", "chemin": str(orca_installe.assurer()), "note": ""}
        return {"nom": None, "chemin": None,
                "note": "Ni Bambu Studio ni OrcaSlicer sur ce poste : impossible de produire le .gcode.3mf de l'A1. "
                        "Tranche sur le poste de Hugo (voir POUR_HUGO_BAMBU_A1.md)."}
    # K2 SE : OrcaSlicer TOUJOURS (tous les reglages respectes). Absent -> 3DLAB l'installe lui-meme, jamais de remplacant.
    if os.environ.get("SHW_TRANCHEUR") == "curaengine" and det["curaengine"]["utilisable"]:     # tests uniquement
        return {"nom": "curaengine", "chemin": det["curaengine"]["chemin"], "note": "CuraEngine force (SHW_TRANCHEUR)"}
    if det["orcaslicer"]["utilisable"]:
        return {"nom": "orcaslicer", "chemin": det["orcaslicer"]["chemin"], "note": ""}
    from atelier.impression import orca_installe
    return {"nom": "orcaslicer", "chemin": str(orca_installe.assurer()), "note": ""}


# ------------------------------------------------------------------ 3MF multi-objets (une matiere par objet, AMS)
def ecrire_3mf(objets: list, sortie: Path) -> Path:
    """objets : [(trimesh, numero_filament 1..4, nom)] ou [(trimesh, filament, nom, groupe)]. 3MF lisible par Bambu
    Studio / OrcaSlicer : un objet par piece, filament attribue par Metadata/model_settings.config (cle "extruder").
    Les entrees d'un meme `groupe` (piece coupee a une hauteur, changement_couleur.decouper_hauteur) deviennent les
    PARTIES d'un seul objet (composants 3MF, une partie par filament) : le trancheur ecrit alors un vrai changement
    d'outil T<n> a la hauteur de coupe, sans « poser » la partie haute sur le plateau."""
    from xml.sax.saxutils import quoteattr
    modele, reglages, items = [], [], []
    groupes: dict = {}
    for i, o in enumerate(objets, start=1):
        m, fil, nom = o[0], o[1], o[2]
        g = o[3] if len(o) > 3 else None
        v = "".join(f'<vertex x="{a:.4f}" y="{b:.4f}" z="{c:.4f}"/>' for a, b, c in m.vertices)
        t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.faces)
        q = quoteattr(str(nom))                           # « & », « < » ou guillemets dans un nom : XML toujours valide
        modele.append(f'<object id="{i}" type="model" name={q}><mesh><vertices>{v}</vertices>'
                      f'<triangles>{t}</triangles></mesh></object>')
        if g is None:
            reglages.append(f'<object id="{i}"><metadata key="name" value={q}/>'
                            f'<metadata key="extruder" value="{int(fil)}"/></object>')
            items.append(i)
        else:
            groupes.setdefault(g, []).append((i, int(fil), q))
    n = len(objets)
    for g, parts in groupes.items():
        n += 1
        q = quoteattr(str(g))
        modele.append(f'<object id="{n}" type="model" name={q}><components>'
                      + "".join(f'<component objectid="{i}"/>' for i, _, _ in parts) + '</components></object>')
        reglages.append(f'<object id="{n}"><metadata key="name" value={q}/><metadata key="extruder" '
                        f'value="{parts[0][1]}"/>' + "".join(
                            f'<part id="{i}" subtype="normal_part"><metadata key="name" value={pq}/>'
                            f'<metadata key="extruder" value="{f}"/></part>' for i, f, pq in parts) + '</object>')
        items.append(n)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" '
           'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>' + "".join(modele)
           + '</resources><build>' + "".join(f'<item objectid="{i}"/>' for i in items)
           + '</build></model>')
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.'
                   'openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/'
                   'vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/'
                   'vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.'
                   'openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" '
                   'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", xml)
        z.writestr("Metadata/model_settings.config", '<?xml version="1.0" encoding="UTF-8"?><config>'
                   + "".join(reglages) + "</config>")
    return sortie


def surcharger(profil: dict, valeurs: dict) -> None:
    """Ecrit des reglages dans un profil aplati en gardant sa forme (liste par extrudeur, ou texte)."""
    for k, v in valeurs.items():
        profil[k] = [v] * max(1, len(profil[k])) if isinstance(profil.get(k), list) else v


def _cli_orca(exe: str, modele: str, r: dict, matieres: list, entree: Path, dossier: Path, timeout: int) -> Path:
    """Bambu Studio / OrcaSlicer CLI : profils officiels aplatis + surcharges des reglages auto."""
    spec = PO.FICHIERS[modele]
    if not (PO.CACHE / spec["source"]).exists():
        PO.telecharger()
    machine = PO.aplatir(spec["source"], spec["machine"])
    process = PO.aplatir(spec["source"], spec["process"][r["qualite"]])
    process.update(R.vers_orca(r))
    # SAUTS EN Z (profil Creality : levee de 0,4 mm a CHAQUE retraction, sur toutes les surfaces -> 5 022 changements de
    # hauteur sur une carte NFC, plateau de la K2 qui monte / descend, fil pas pose) : levee seulement au-dessus des
    # surfaces du dessus, en « Auto Lift » (seulement si un obstacle est sur le trajet), moins de retractions
    plate = (r.get("hauteur_piece_mm") or 99) <= 8 or r.get("plate")   # carte, jeton, marque-page : rien a eviter
    surcharger(machine, {"z_hop": "0" if plate else "0.2", "z_hop_types": "Auto Lift", "retract_lift_enforce": "Top Only",
                         "retraction_minimum_travel": "1.5"})
    process.update({"reduce_infill_retraction": "1", "reduce_crossing_wall": "1", "max_travel_detour_distance": "0"})
    if (r.get("corps_plateau") or 1) > 1:
        # PLUSIEURS PIECES SEPAREES : vraie levee a chaque trajet, sur toutes les couches (sinon la buse passe au ras du
        # plateau et arrache ce qui est pose, rate K2 du 18/12), montee verticale, 1re couche plus douce
        surcharger(machine, {"z_hop": "0.6", "z_hop_types": "Normal Lift", "retract_lift_enforce": "All Surfaces",
                             "retraction_minimum_travel": "1"})
        surcharger(process, {"reduce_infill_retraction": "0", "initial_layer_travel_speed": "150",
                             "initial_layer_travel_acceleration": "2500"})
    fichiers_fil = []
    for i, mat in enumerate(matieres or ["PLA"]):
        chemin = spec["filaments"].get(mat) or spec["filaments"]["PLA"]
        f = dossier / f"filament_{i + 1}.json"
        f.write_text(json.dumps(PO.aplatir(spec["source"], chemin)), encoding="utf8")
        fichiers_fil.append(str(f))
    fm, fp = dossier / "machine.json", dossier / "process.json"
    fm.write_text(json.dumps(machine), encoding="utf8")
    fp.write_text(json.dumps(process), encoding="utf8")
    # A1 : .gcode.3mf (seul format accepte) ; K2 SE : G-code brut (plate_1.gcode ecrit par --slice dans outputdir)
    gcode_3mf = modele == "bambu_a1"
    sortie = dossier / ("piece.gcode.3mf" if gcode_3mf else "plate_1.gcode")
    args = [exe, "--slice", "0", "--load-settings", f"{fm};{fp}", "--load-filaments", ";".join(fichiers_fil),
            "--outputdir", str(dossier)] + (["--export-3mf", sortie.name] if gcode_3mf else []) + [str(entree)]
    # le trancheur charge SES dll d'abord : dossier de travail = dossier de l'exe, et ce dossier EN TETE du PATH (sans
    # retirer le reste : Orca a besoin des dossiers systeme du PATH ; sinon « OrcaSlicer.dll was not loaded, error=127/1114 »)
    rep = str(Path(exe).parent)
    env = {**os.environ, "PATH": rep + os.pathsep + os.environ.get("PATH", "")}
    for k in ("PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.pop(k, None)
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, cwd=rep, env=env,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0 or not sortie.exists():
        raise RuntimeError(f"{Path(exe).name} a échoué ({p.returncode}) : {(p.stdout + p.stderr)[-1500:]}")
    return sortie


def _stats_orca(sortie: Path) -> dict:
    """Temps et grammes ecrits par OrcaSlicer / Bambu Studio dans le G-code (ou dans le .gcode.3mf)."""
    try:
        if str(sortie).endswith(".3mf"):
            with zipfile.ZipFile(sortie) as z:
                n = next((x for x in z.namelist() if x.startswith("Metadata/plate_") and x.endswith(".gcode")), None)
                txt = z.read(n).decode("utf8", "replace") if n else ""
        else:
            txt = Path(sortie).read_text(encoding="utf8", errors="ignore")
    except (OSError, zipfile.BadZipFile):
        return {}
    import re as _re
    out = {}
    m = _re.search(r"estimated printing time \(normal mode\) = ([^\n]+)", txt)
    if m:
        t = 0
        for v, u in _re.findall(r"(\d+)\s*([dhms])", m.group(1)):
            t += int(v) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u]
        out["temps_s"] = t
    m = _re.search(r"total filament used \[g\] = ([\d.]+)", txt) or _re.search(r"filament used \[g\] = ([\d.]+)", txt)
    if m:
        out["filament_g"] = round(float(m.group(1)), 1)
    return out


def premiere_couche(modele: str, couche: float, det: dict | None = None) -> float:
    """Hauteur de la 1re couche que produira le trancheur choisi (grille des couches, pour placer les pauses)."""
    return max(couche, 0.2) if choisir(modele, det)["nom"] == "curaengine" else 0.2


def trancher(modele: str, r: dict, objets: list, dossier: Path, matieres: list, temp=None, timeout: int = 900,
             det: dict | None = None, pauses: list | None = None, outils_attendus: list | None = None) -> dict:
    """objets : [(trimesh, numero_filament, nom)] deja places. Rend {'fichier', 'trancheur', 'stats'}.
    pauses : pauses deja ramenees au plateau (atelier/impression/pauses.py), inserees dans le G-code final avec la
    commande de la machine (K2 SE : PAUSE ; A1 : M400 U1) ; le fichier est relu et refuse si une pause manque."""
    import trimesh
    from atelier.impression import imprimantes as reg, levees as LV, pauses as PZ
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    t = choisir(modele, det)
    if not t["nom"]:
        raise RuntimeError(t["note"])
    cmd = reg.MODELES.get(modele, {}).get("pause_gcode", "PAUSE")
    if t["nom"] == "curaengine":
        if len({o[1] for o in objets}) > 1:
            raise RuntimeError("CuraEngine (K2 SE sans changeur) : une seule matière par impression")
        from atelier.noyau import slicer
        stl = dossier / "piece.stl"
        trimesh.util.concatenate([o[0] for o in objets]).export(stl)
        sortie = dossier / f"piece_{r['qualite']}.gcode"
        st = slicer.trancher_plat(stl, sortie, QUALITE_CURA[r["qualite"]], matieres[0] if matieres else "PLA", temp,
                                  extra=R.vers_cura(r), timeout=timeout, pause_z=pauses or None, pause_commande=cmd)
        return {"fichier": sortie.name, "trancheur": "curaengine", "note": t["note"], "stats": st}
    r = {**r, "hauteur_piece_mm": round(max(float(o[0].bounds[1][2]) for o in objets), 2)}   # pieces plates : pas de levee
    r["corps_plateau"] = LV.corps_separes(objets)          # plusieurs pieces : levees partout, meme si elles sont plates
    if len({o[1] for o in objets}) == 1 and len(objets) > 1 and not any(len(o) > 3 for o in objets):
        # une seule matiere (K2 SE, ou pieces d'une couleur) : UN objet, sinon Orca pose chaque piece sur le plateau
        # (le decor d'une carte, pose a 2 mm sur le corps, retomberait a z = 0)
        objets = [(trimesh.util.concatenate([o[0] for o in objets]), objets[0][1], objets[0][2])]
    elif any(len(o) <= 3 and float(o[0].bounds[0][2]) > 0.05 for o in objets):
        # plusieurs matieres (A1 + AMS) : une piece qui ne touche pas le plateau (decor couleur 2 pose sur une carte)
        # devient une PARTIE de l'objet qu'elle chevauche en XY (sinon Orca la pose sur le plateau)
        par = list(range(len(objets)))
        def chef(i):
            while par[i] != i:
                i = par[i]
            return i
        bb = [o[0].bounds for o in objets]
        for i in range(len(objets)):
            for k in range(i + 1, len(objets)):
                if bb[i][0][0] < bb[k][1][0] and bb[k][0][0] < bb[i][1][0] and bb[i][0][1] < bb[k][1][1] and bb[k][0][1] < bb[i][1][1]:
                    par[chef(i)] = chef(k)
        taille = {}
        for i in range(len(objets)):
            taille[chef(i)] = taille.get(chef(i), 0) + 1
        objets = [o if len(o) > 3 or taille[chef(i)] == 1 else (o[0], o[1], o[2], f"groupe_{chef(i)}")
                  for i, o in enumerate(objets)]
    entree = ecrire_3mf(objets, dossier / "pieces.3mf")
    # OrcaSlicer obligatoire (pas de repli CuraEngine) : un echec passager est retente une fois, sinon l'erreur reelle remonte
    try:
        sortie = _cli_orca(t["chemin"], modele, r, matieres, entree, dossier, timeout)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        sortie = _cli_orca(t["chemin"], modele, r, matieres, entree, dossier, timeout)
    st = _stats_orca(sortie)
    if pauses:
        try:
            st["pauses"] = PZ.inserer_fichier(sortie, pauses, cmd)
        except ValueError as e:
            raise RuntimeError(f"pause impossible à placer dans {sortie.name} : {e}")
    if outils_attendus:                                   # A1 + AMS : changements de couleur = vrais T<n>, relus
        from atelier.impression import changement_couleur as CC
        with zipfile.ZipFile(sortie) as z:
            noms = [n for n in z.namelist() if n.startswith("Metadata/plate_") and n.endswith(".gcode")]
            texte = z.read(noms[0]).decode("utf8", "replace") if noms else ""
        ts = CC.outils_gcode(texte)
        vus = {x["outil"] + 1 for x in ts}
        manquants = sorted(set(outils_attendus) - vus)
        if manquants:
            raise RuntimeError(f"{sortie.name} : changement d'outil vers le filament {manquants} absent du G-code "
                               "tranché (attendu : T<n> de l'AMS) : fichier refusé")
        prec = [{"outil": 0}] + ts                       # l'A1 demarre sur le filament 1 (T0)
        st["changements_outil"] = sum(1 for a, b in zip(prec, ts) if a["outil"] != b["outil"])
    return {"fichier": sortie.name, "trancheur": t["nom"], "note": t["note"], "stats": st}
