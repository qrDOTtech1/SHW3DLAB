"""CONTROLE d'un fichier avant envoi a une imprimante : type de fichier, modele vise, volume, temperatures.
Rien ici ne parle au reseau. Un fichier qui ne passe pas n'obtient jamais de jeton de lancement.

  * Creality K2 SE : fichier .gcode, soumis au controle de securite G-code existant (tests/verif_gcode.py : volume
    220 x 215 x 245, START_PRINT / END_PRINT, temperatures, variables non substituees).
  * Bambu Lab A1 : fichier .gcode.3mf (archive zip du trancheur Bambu / Orca). On y lit le modele d'imprimante
    (project_settings.config, slice_info.config) et on parcourt le G-code du plateau : les depots de matiere doivent
    rester dans 256 x 256 x 256. Le G-code de demarrage et de fin officiel de l'A1 sort expres du plateau (essuyage a
    X -48,2, purge a Y -0,5, X 267) : il est borne a part, par l'enveloppe lue dans le profil officiel.
    LIMITE : ecrit d'apres le format documente et le profil A1 lu sur ce poste ; aucun fichier sorti d'un vrai
    Bambu Studio n'etait disponible ici. Le controle refuse ce qu'il ne reconnait pas.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from atelier.impression import imprimantes as reg

RACINE = Path(__file__).resolve().parents[2]
TAILLE_MAX = 512 * 1024 * 1024
GCODE_MAX = 1024 * 1024 * 1024          # G-code decompresse d'un plateau : au-dela, on refuse de le parcourir
MODELES_3MF = {"bambu_a1": {"nom": "Bambu Lab A1", "id": "N2S"}}
# enveloppe des deplacements du G-code de demarrage / changement de filament / fin de l'A1 (profil officiel
# « Bambu Lab A1 0.4 nozzle », gabarits lus dans Creality Print 7.3) : X -48,2 a 267, Y -0,5 a 262,5
COURSE = {"bambu_a1": {"X": (-48.2, 267.0), "Y": (-0.5, 262.5)}}
TOL = 0.05


def empreinte_fichier(chemin) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def type_fichier(nom: str) -> str | None:
    n = nom.lower()
    if n.endswith(".gcode.3mf"):
        return "gcode_3mf"
    if n.endswith(".gcode"):
        return "gcode"
    if n.endswith(".3mf"):
        return "3mf"
    return None


# ------------------------------------------------------------------ Creality : G-code Klipper
def _consignes_pause(texte: str) -> list:
    """Consignes ecrites par atelier/impression/pauses.py juste avant chaque pause (« Pause avant la couche 7 : ... »)."""
    return list(dict.fromkeys(m.lstrip(";").replace("ATELIER-3D PAUSE ", "Pause ", 1)
                              for m in re.findall(r"^;ATELIER-3D PAUSE avant[^\n]*", texte, flags=re.M)))


def _nettoyage_lignes(lignes) -> list:
    """Compte rendu du nettoyage de buse insere apres les pauses (atelier/impression/nettoyage.py)."""
    faits = [l for l in lignes if l.startswith(";ATELIER-3D NETTOYAGE debut")]
    refus = [l for l in lignes if l.startswith(";ATELIER-3D NETTOYAGE IMPOSSIBLE")]
    out = []
    if faits:
        out.append(f"Après {len(faits)} pause(s) : purge courte + essuyage de la buse avant la reprise ("
                   + faits[0].split(":", 1)[-1].strip() + ")")
    out += [l.lstrip(";").replace("ATELIER-3D NETTOYAGE IMPOSSIBLE", "Nettoyage de buse impossible", 1)
            for l in dict.fromkeys(refus)]
    return out


def controler_gcode_k2(chemin: Path, modele: dict) -> dict:
    if str(RACINE) not in sys.path:
        sys.path.insert(0, str(RACINE))
    from tests import verif_gcode
    v = verif_gcode.verifier(chemin)
    problemes = list(v["problemes"])
    limites = tuple(verif_gcode.LIM[k][1] for k in "XYZ")
    if limites != tuple(float(x) for x in modele["volume_mm"]):
        problemes.append(f"le contrôle G-code vise un volume {limites}, pas celui de {modele['nom']} "
                         f"{tuple(modele['volume_mm'])} : fichier refusé")
    if not v["segments_extrudes"]:
        problemes.append("le fichier ne dépose aucune matière")
    avertissements = []
    texte = Path(chemin).read_text(encoding="utf8", errors="ignore")
    pauses = len(re.findall(r"^PAUSE\b", texte, flags=re.M))
    if pauses:
        avertissements.append(f"{pauses} pause(s) prévue(s) : à chaque arrêt, fais ce qui est indiqué (poser la pastille, "
                              "changer de filament...), puis « Reprendre » sur l'écran de l'imprimante")
        avertissements += _consignes_pause(texte)
        avertissements += _nettoyage_lignes(re.findall(r"^;ATELIER-3D NETTOYAGE.*$", texte, flags=re.M))
    if re.search(r"^M600\b", texte, flags=re.M):
        problemes.append("M600 dans le fichier : la K2 SE attend la macro PAUSE (M600 non confirmé sur ce modèle)")
    return {"problemes": problemes, "avertissements": avertissements,
            "resume": {"zone_extrudee_mm": v["zone_extrudee_mm"], "deplacements_mm": v["deplacements_mm"],
                       "temp_buse": v["temp_buse"], "temp_lit": v["temp_lit"], "pauses": pauses,
                       "filaments_projet": [{"index": 0, "type": None, "couleur": None}], "filaments_utilises": [0],
                       "controle": "tests/verif_gcode.py"}}


# ------------------------------------------------------------------ Bambu : .gcode.3mf
def _texte(z: zipfile.ZipFile, nom: str) -> str | None:
    try:
        return z.read(nom).decode("utf8", "replace")
    except KeyError:
        return None


def _nombre(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def inspecter_3mf(chemin: Path) -> dict:
    """Ce que l'archive dit d'elle-meme : plateaux tranches, modele d'imprimante, filaments. Leve ValueError si ce
    n'est pas une archive lisible."""
    try:
        z = zipfile.ZipFile(chemin)
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"archive 3MF illisible ({e})")
    with z:
        noms = z.namelist()
        plateaux = {}
        for n in noms:
            m = re.fullmatch(r"Metadata/plate_(\d+)\.gcode", n)
            if m:
                plateaux[int(m.group(1))] = {"index": int(m.group(1)), "gcode": n, "octets": z.getinfo(n).file_size,
                                             "temps_s": None, "poids_g": None, "filaments": []}
        out = {"plateaux": [], "modele_imprimante": None, "modele_id": None, "buse_mm": None, "plateau_type": None,
               "filaments_projet": [], "sources": []}
        reglages = _texte(z, "Metadata/project_settings.config")
        if reglages:
            try:
                d = json.loads(reglages)
            except ValueError:
                d = None
            if isinstance(d, dict):
                out["sources"].append("project_settings.config")
                out["modele_imprimante"] = str(d.get("printer_model") or "").strip() or None
                out["plateau_type"] = d.get("curr_bed_type")
                buse = d.get("nozzle_diameter")
                out["buse_mm"] = _nombre(buse[0] if isinstance(buse, list) and buse else buse)
                couleurs = d.get("filament_colour") if isinstance(d.get("filament_colour"), list) else []
                types = d.get("filament_type") if isinstance(d.get("filament_type"), list) else []
                noms_f = d.get("filament_settings_id") if isinstance(d.get("filament_settings_id"), list) else []
                for i in range(len(couleurs)):
                    out["filaments_projet"].append({
                        "index": i, "couleur": str(couleurs[i])[:7].lower() if couleurs[i] else None,
                        "type": str(types[i]) if i < len(types) else None,
                        "profil": str(noms_f[i]) if i < len(noms_f) else None})
        infos = _texte(z, "Metadata/slice_info.config")
        if infos:
            try:
                racine = ElementTree.fromstring(infos)
            except ElementTree.ParseError:
                racine = None
            if racine is not None:
                out["sources"].append("slice_info.config")
                for p in racine.iter("plate"):
                    meta = {m.get("key"): m.get("value") for m in p.iter("metadata")}
                    idx = int(_nombre(meta.get("index")) or 0)
                    if meta.get("printer_model_id"):
                        out["modele_id"] = meta["printer_model_id"].strip()
                    if idx in plateaux:
                        plateaux[idx]["temps_s"] = _nombre(meta.get("prediction"))
                        plateaux[idx]["poids_g"] = _nombre(meta.get("weight"))
                        for f in p.iter("filament"):
                            plateaux[idx]["filaments"].append({
                                "id": int(_nombre(f.get("id")) or 0), "type": f.get("type"),
                                "couleur": (f.get("color") or "")[:7].lower() or None,
                                "id_filament": f.get("tray_info_idx") or None,
                                "metres": _nombre(f.get("used_m")), "grammes": _nombre(f.get("used_g"))})
        out["plateaux"] = [plateaux[k] for k in sorted(plateaux)]
        return out


def _parcourir_gcode_bambu(flux, volume, course, limites) -> dict:
    """Lit le G-code d'un plateau, ligne a ligne. Trois zones : demarrage (jusqu'a MACHINE_START_GCODE_END), corps,
    fin (apres MACHINE_END_GCODE_START). Dans le corps, tout depot de matiere en deplacement doit rester dans le
    volume ; partout, les deplacements X / Y absolus restent dans l'enveloppe officielle de la machine."""
    pos = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    absolu, e_relatif, e_dernier = True, True, 0.0
    zone = "debut"
    marque_debut = marque_fin = False
    couches = changements = segments = pauses = 0
    consignes = []
    nettoyages = []
    ext_min = {k: 1e9 for k in pos}
    ext_max = {k: -1e9 for k in pos}
    tout_min = {"X": 1e9, "Y": 1e9}
    tout_max = {"X": -1e9, "Y": -1e9}
    buses, lits, problemes = [], [], []
    modele_gcode = None
    hors = 0
    premiere_couche_ligne = None
    for i, brut in enumerate(flux, 1):
        ligne = brut.decode("utf8", "ignore") if isinstance(brut, bytes) else brut
        s = ligne.strip()
        if not s:
            continue
        if s[0] == ";":
            if "MACHINE_START_GCODE_END" in s:
                zone, marque_debut = "corps", True
            elif "MACHINE_END_GCODE_START" in s:
                zone, marque_fin = "fin", True
            elif s.startswith("; CHANGE_LAYER"):
                couches += 1
                if premiere_couche_ligne is None:
                    premiere_couche_ligne = i
                    if not marque_debut:
                        zone = "corps"                         # repli : pas de marqueur, le corps debute a la 1re couche
            elif s.startswith(";ATELIER-3D PAUSE avant"):
                consignes.append(s.lstrip(";").replace("ATELIER-3D PAUSE ", "Pause ", 1))
            elif s.startswith(";ATELIER-3D NETTOYAGE") and len(nettoyages) < 200:
                nettoyages.append(s)
            elif s.startswith("; printer_model =") and modele_gcode is None:
                modele_gcode = s.split("=", 1)[1].strip()
            continue
        code = s.split(";", 1)[0].strip()
        if not code:
            continue
        if "{" in code or "}" in code:
            if len(problemes) < 5:
                problemes.append(f"ligne {i} : variable non substituée : {code[:70]}")
            continue
        mots = code.split()
        op = mots[0].upper()
        if op == "G90":
            absolu = True
        elif op == "G91":
            absolu = False
        elif op == "M82":
            e_relatif = False
        elif op == "M83":
            e_relatif = True
        elif op == "G92":
            for t in mots[1:]:
                if t[:1].upper() == "E":
                    e_dernier = _nombre(t[1:]) or 0.0
        elif op in ("M104", "M109"):
            for t in mots[1:]:
                if t[:1].upper() == "S" and _nombre(t[1:]) is not None:
                    buses.append(_nombre(t[1:]))
        elif op in ("M140", "M190"):
            for t in mots[1:]:
                if t[:1].upper() == "S" and _nombre(t[1:]) is not None:
                    lits.append(_nombre(t[1:]))
        elif op == "M620" and zone == "corps" and len(mots) > 1 and re.fullmatch(r"S\d+A", mots[1].upper()):
            changements += 1
        elif op == "M400" and zone == "corps" and any(t.upper() == "U1" for t in mots[1:]):
            pauses += 1                                       # pause Bambu (poser une pastille, changer de filament)
        elif op in ("G0", "G1", "G2", "G3"):
            e = None
            bouge = False
            for t in mots[1:]:
                k = t[:1].upper()
                v = _nombre(t[1:])
                if v is None:
                    continue
                if k in pos:
                    pos[k] = v if absolu else pos[k] + v
                    bouge = bouge or k in "XY"
                elif k == "E":
                    e = v
            if absolu and bouge:
                for k in "XY":
                    tout_min[k] = min(tout_min[k], pos[k])
                    tout_max[k] = max(tout_max[k], pos[k])
            if e is not None:
                de = e if e_relatif else e - e_dernier
                if not e_relatif:
                    e_dernier = e
                if de > 0 and bouge and zone == "corps":
                    segments += 1
                    for k in pos:
                        ext_min[k] = min(ext_min[k], pos[k])
                        ext_max[k] = max(ext_max[k], pos[k])
                    if not (-TOL <= pos["X"] <= volume[0] + TOL and -TOL <= pos["Y"] <= volume[1] + TOL
                            and -TOL <= pos["Z"] <= volume[2] + TOL):
                        hors += 1
                        if hors <= 3:
                            problemes.append(f"ligne {i} : dépôt de matière hors du volume "
                                             f"(X {pos['X']:.1f}, Y {pos['Y']:.1f}, Z {pos['Z']:.1f})")
    if hors > 3:
        problemes.append(f"{hors} dépôts de matière hors du volume au total")
    if not marque_debut and premiere_couche_ligne is None:
        problemes.append("structure du G-code non reconnue (ni MACHINE_START_GCODE_END ni CHANGE_LAYER) : "
                         "est-ce bien un fichier tranché par Bambu Studio ou OrcaSlicer ?")
    if not segments:
        problemes.append("le plateau ne dépose aucune matière")
    for k in "XY":
        a, b = course[k]
        if tout_min[k] < a - TOL or tout_max[k] > b + TOL:
            problemes.append(f"déplacement {k} hors de la course de la machine : [{tout_min[k]:.1f}, {tout_max[k]:.1f}] "
                             f"(course {a} à {b})")
    if buses and max(buses) > limites["buse_max_c"]:
        problemes.append(f"température de buse {max(buses):.0f} °C au-dessus de la limite ({limites['buse_max_c']} °C)")
    if lits and max(lits) > limites["plateau_max_c"]:
        problemes.append(f"température de plateau {max(lits):.0f} °C au-dessus de la limite ({limites['plateau_max_c']} °C)")
    return {"problemes": problemes, "modele_gcode": modele_gcode, "couches": couches, "segments_extrudes": segments,
            "changements_filament": changements, "marqueurs": {"debut": marque_debut, "fin": marque_fin},
            "pauses": pauses, "consignes_pause": consignes, "nettoyage": _nettoyage_lignes(nettoyages),
            "zone_extrudee_mm": {k: [round(ext_min[k], 1), round(ext_max[k], 1)] for k in pos} if segments else None,
            "temp_buse": sorted(set(buses)), "temp_lit": sorted(set(lits))}


def controler_3mf_bambu(chemin: Path, mid: str, modele: dict, plateau: int = 1) -> dict:
    problemes, avertissements = [], []
    attendu = MODELES_3MF[mid]
    try:
        info = inspecter_3mf(chemin)
    except ValueError as e:
        return {"problemes": [str(e)], "avertissements": [], "resume": {}}
    if not info["plateaux"]:
        return {"problemes": ["l'archive ne contient aucun plateau tranché (Metadata/plate_N.gcode) : exporte le "
                              "fichier tranché (.gcode.3mf), pas le projet"], "avertissements": [], "resume": info}
    pl = next((p for p in info["plateaux"] if p["index"] == plateau), None)
    if pl is None:
        return {"problemes": [f"plateau {plateau} absent de l'archive (présents : "
                              f"{[p['index'] for p in info['plateaux']]})"], "avertissements": [], "resume": info}
    if pl["octets"] > GCODE_MAX:
        return {"problemes": ["G-code du plateau trop volumineux pour être contrôlé"], "avertissements": [],
                "resume": info}
    with zipfile.ZipFile(chemin) as z, z.open(pl["gcode"]) as flux:
        g = _parcourir_gcode_bambu(flux, modele["volume_mm"], COURSE[mid], modele["limites"])
    problemes += g["problemes"]
    # --- le fichier est-il tranche POUR ce modele ? Il faut au moins une preuve positive, et aucune contradiction.
    preuves = []
    for source, valeur, bon in (("project_settings.config", info["modele_imprimante"], attendu["nom"]),
                                ("slice_info.config", info["modele_id"], attendu["id"]),
                                ("G-code", g["modele_gcode"], attendu["nom"])):
        if valeur:
            preuves.append((source, valeur, valeur.strip().lower() == bon.lower()))
    contraires = [f"{s} : « {v} »" for s, v, ok in preuves if not ok]
    if contraires:
        problemes.append(f"fichier tranché pour une autre imprimante que {attendu['nom']} ({' ; '.join(contraires)})")
    elif not preuves:
        problemes.append(f"modèle d'imprimante introuvable dans le fichier : impossible de vérifier qu'il est tranché "
                         f"pour {attendu['nom']}")
    # --- filaments : une entree par filament DU PROJET ; ceux du plateau sont a faire correspondre aux bobines
    projet = info["filaments_projet"]
    utilises = sorted({f["id"] - 1 for f in pl["filaments"] if f["id"] >= 1})
    if not projet:
        n = max(utilises) + 1 if utilises else 1
        projet = [{"index": i, "couleur": None, "type": None, "profil": None} for i in range(n)]
        avertissements.append("project_settings.config absent : nombre de filaments du projet déduit des filaments "
                              "utilisés (correspondance AMS à vérifier)")
    if not utilises:
        utilises = [0]
        avertissements.append("slice_info.config ne dit pas quels filaments sont utilisés : filament 1 supposé")
    for f in pl["filaments"]:
        i = f["id"] - 1
        if 0 <= i < len(projet):
            projet[i]["type"] = f["type"] or projet[i]["type"]
            projet[i]["couleur"] = f["couleur"] or projet[i]["couleur"]
            projet[i]["grammes"], projet[i]["metres"] = f["grammes"], f["metres"]
            projet[i]["id_filament"] = f["id_filament"]
    if utilises and max(utilises) >= len(projet):
        problemes.append("le plateau utilise un filament qui n'existe pas dans le projet (fichier incohérent)")
    if g["pauses"]:
        avertissements.append(f"{g['pauses']} pause(s) prévue(s) : à chaque arrêt, fais ce qui est indiqué (poser la "
                              "pastille, changer de filament...), puis reprends depuis l'écran de l'imprimante")
        avertissements += list(dict.fromkeys(g["consignes_pause"]))
        avertissements += g.get("nettoyage") or []
    if not g["marqueurs"]["debut"] and not g["problemes"]:
        avertissements.append("marqueur de fin du G-code de démarrage absent : corps délimité par la première couche")
    resume = {"plateau": plateau, "plateaux": [p["index"] for p in info["plateaux"]],
              "modele_imprimante": info["modele_imprimante"] or g["modele_gcode"], "modele_id": info["modele_id"],
              "buse_mm": info["buse_mm"], "plateau_type": info["plateau_type"], "temps_s": pl["temps_s"],
              "poids_g": pl["poids_g"], "filaments_projet": projet, "filaments_utilises": utilises,
              "couches": g["couches"], "changements_filament": g["changements_filament"], "pauses": g["pauses"],
              "zone_extrudee_mm": g["zone_extrudee_mm"], "temp_buse": g["temp_buse"], "temp_lit": g["temp_lit"],
              "controle": "atelier/impression/controle.py (format documenté, jamais confronté à un fichier Bambu réel)"}
    return {"problemes": problemes, "avertissements": avertissements, "resume": resume}


# ------------------------------------------------------------------ point d'entree
def controler(chemin, mid: str, plateau: int = 1) -> dict:
    """-> {"ok", "type", "nom", "taille", "sha256", "problemes": [...], "avertissements": [...], "resume": {...}}.
    `problemes` non vide = fichier refuse pour ce modele."""
    chemin = Path(chemin)
    modele = reg.modele(mid)
    out = {"ok": False, "nom": chemin.name, "type": type_fichier(chemin.name), "taille": None, "sha256": None,
           "problemes": [], "avertissements": [], "resume": {}}
    if not chemin.is_file():
        out["problemes"].append("fichier introuvable")
        return out
    out["taille"] = chemin.stat().st_size
    if out["taille"] == 0:
        out["problemes"].append("fichier vide")
        return out
    if out["taille"] > TAILLE_MAX:
        out["problemes"].append("fichier trop volumineux")
        return out
    out["sha256"] = empreinte_fichier(chemin)
    attendu = modele["fichier"]["format"]
    accepte = {"gcode": ("gcode",), "gcode_3mf": ("gcode_3mf", "3mf")}[attendu]
    if out["type"] not in accepte:
        voulu = " ou ".join(modele["fichier"]["extensions"])
        out["problemes"].append(f"{modele['nom']} attend un fichier {voulu} ; « {chemin.name} » n'en est pas un")
        return out
    r = controler_gcode_k2(chemin, modele) if attendu == "gcode" else controler_3mf_bambu(chemin, mid, modele, plateau)
    out["problemes"] += r["problemes"]
    out["avertissements"] += r["avertissements"]
    out["resume"] = r["resume"]
    out["ok"] = not out["problemes"]
    return out
