"""EJECTION AUTOMATIQUE (optionnelle) pour enchainer les impressions en serie.

Option cochee au lancement, JAMAIS par defaut. A la fin du G-code (juste apres le dernier depot de matiere, avant le
G-code de fin du trancheur) on ajoute :
  1. chauffe coupee, ventilateur a fond, lever Z au-dessus de la piece ;
  2. attente du refroidissement du plateau (K2 SE / Klipper : TEMPERATURE_WAIT jusqu'a 30 degres ; A1 : temporisation
     fixe, l'attente « R » du firmware Bambu n'etant pas documentee) : une piece froide se decolle toute seule ;
  3. pour chaque piece, en passes : la buse passe AU-DESSUS de la piece, se place DERRIERE elle (jamais au-dessus de sa
     zone quand elle descend), descend a Z_POUSSEE (>= 0,4 mm au-dessus du plateau, jamais dessous) et pousse vers
     l'avant (Y = 0) jusqu'au bord du plateau ;
  4. remontee et position de repos.

ELIGIBILITE stricte, calculee depuis le G-code lui-meme (1re couche = empreinte, toutes couches = encombrement) :
hauteur <= 15 mm, rapport hauteur / plus petit cote <= 0,5, empreinte suffisante, place derriere la piece pour poser la
buse, pieces multiples cote a cote (jamais l'une derriere l'autre, ecart suffisant pour le bloc de chauffe).

Chaque impression suivante reste lancee par un clic. Rien ici ne parle a une imprimante.
INCERTITUDE : « avant = Y 0 » d'apres la convention des deux machines ; jamais verifie sur le materiel reel.
"""
from __future__ import annotations

import hashlib
import math
import re
import zipfile
from pathlib import Path

HAUTEUR_MAX = 15.0            # mm
RAPPORT_MAX = 0.5             # hauteur / plus petit cote de l'empreinte
COTE_MIN = 10.0               # mm
SURFACE_MIN = 150.0           # mm2 (empreinte englobante de la 1re couche)
ECART_MIN = 25.0              # mm entre deux pieces (en X) : le bloc de chauffe ne doit pas accrocher la voisine
RECUL = 8.0                   # mm derriere la piece pour poser la buse
Z_POUSSEE = 0.6               # mm au-dessus du plateau pendant la poussee (>= 0,4 exige)
Z_MIN_SUR = 0.4
PAS_PASSE = 15.0              # mm entre deux passes
CELLULE = 2.0                 # mm : grille de l'empreinte (pieces distinctes)
MARQUE = ";ATELIER-3D EJECTION"

MACHINES = {
    "creality_k2": {"attente": ["M106 S255", "TEMPERATURE_WAIT SENSOR=heater_bed MAXIMUM=30"], "fin_ventilo": "M107",
                    "consigne": "K2 SE : la PORTE AVANT doit être OUVERTE et un BAC posé devant la machine pour "
                                "recevoir la pièce. Porte fermée = la pièce reste coincée sur le plateau."},
    "bambu": {"attente": ["M106 P1 S255"] + ["G4 S60"] * 10, "fin_ventilo": "M106 P1 S0",
              "consigne": "A1 : dégage l’avant de la machine (le plateau avance) et pose un bac pour recevoir la pièce. "
                          "Attente fixe de 10 min pour le refroidissement du plateau."},
}
AVERTISSEMENT = ("Une pièce restée collée = la suivante s’imprime dessus. Teste d’abord l’éjection en regardant, "
                 "et ne lance la suivante qu’après avoir vu le plateau vide.")

_MARQUE_COUCHE = re.compile(r"^;(?:LAYER:-?\d+|LAYER_CHANGE\b| CHANGE_LAYER\b)")
_MOT = re.compile(r"([GXYZEF])(-?\d*\.?\d+)")


# ------------------------------------------------------------------ lecture du G-code
def _bloc_fin(lignes: list[str]) -> int:
    """Index de la 1re ligne apres le dernier depot de matiere (ou on insere l'ejection)."""
    return _parcourir(lignes)["fin"]


def _parcourir(lignes: list[str]) -> dict:
    x = y = z = 0.0
    e_rel, e_der, absolu = True, 0.0, True
    vu_couche = False
    pts, z_prem, z_max, fin = [], None, 0.0, 0
    for i, brut in enumerate(lignes):
        l = brut.split(";", 1)[0].strip().upper() if not brut.startswith(";") else ""
        if brut.startswith(";") and _MARQUE_COUCHE.match(brut):
            vu_couche = True
            continue
        if not l:
            continue
        cmd = l.split()[0]
        if cmd == "G90":
            absolu = True
        elif cmd == "G91":
            absolu = False
        elif cmd == "M82":
            e_rel = False
        elif cmd == "M83":
            e_rel = True
        elif cmd == "G92":
            m = dict(_MOT.findall(l))
            if "E" in m:
                e_der = float(m["E"])
        elif cmd in ("G0", "G1", "G2", "G3"):
            m = {k: float(v) for k, v in _MOT.findall(l)}
            nx, ny, nz = x, y, z
            if absolu:
                nx, ny, nz = m.get("X", x), m.get("Y", y), m.get("Z", z)
            else:
                nx, ny, nz = x + m.get("X", 0.0), y + m.get("Y", 0.0), z + m.get("Z", 0.0)
            depot = False
            if "E" in m:
                depot = m["E"] > 1e-6 if e_rel else m["E"] > e_der + 1e-6
                if not e_rel:
                    e_der = m["E"]
            if depot and cmd in ("G1", "G2", "G3") and ("X" in m or "Y" in m) and vu_couche:
                pts.append((x, y, nx, ny, nz))
                z_max = max(z_max, nz)
                z_prem = nz if z_prem is None else min(z_prem, nz)
                fin = i + 1
            x, y, z = nx, ny, nz
    return {"segments": pts, "z_premiere": z_prem, "z_max": z_max, "fin": fin}


def _cellules(segments, z_ref=None) -> set:
    cel = set()
    for x0, y0, x1, y1, z in segments:
        if z_ref is not None and abs(z - z_ref) > 0.05:
            continue
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / (CELLULE / 2)))
        for k in range(n + 1):
            t = k / n
            cel.add((int((x0 + (x1 - x0) * t) // CELLULE), int((y0 + (y1 - y0) * t) // CELLULE)))
    return cel


def _composantes(cel: set) -> list[list[float]]:
    """Pieces de la 1re couche : composantes connexes (8 voisins, dilatation d'une cellule) -> boites [x0,y0,x1,y1]."""
    reste, boites = set(cel), []
    while reste:
        pile = [reste.pop()]
        bx0 = by0 = 1e9
        bx1 = by1 = -1e9
        while pile:
            cx, cy = pile.pop()
            bx0, by0, bx1, by1 = min(bx0, cx), min(by0, cy), max(bx1, cx), max(by1, cy)
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    v = (cx + dx, cy + dy)
                    if v in reste:
                        reste.remove(v)
                        pile.append(v)
        boites.append([bx0 * CELLULE, by0 * CELLULE, (bx1 + 1) * CELLULE, (by1 + 1) * CELLULE])
    # jupe / bordure qui entoure une piece : une seule boite (la plus grande)
    boites.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    gardees = []
    for b in boites:
        if not any(g[0] <= b[0] and g[1] <= b[1] and g[2] >= b[2] and g[3] >= b[3] for g in gardees):
            gardees.append(b)
    return sorted(gardees)


# ------------------------------------------------------------------ eligibilite
def analyser(texte: str, volume_mm) -> dict:
    """-> {eligible, raison, pieces: [{boite, encombrement}], hauteur_mm}. Ne modifie rien."""
    lignes = texte.splitlines()
    p = _parcourir(lignes)
    if not p["segments"] or p["z_premiere"] is None:
        return {"eligible": False, "raison": "aucune couche reconnue dans le G-code (marqueurs de couche absents)",
                "pieces": [], "hauteur_mm": None}
    h = round(p["z_max"], 2)
    boites = _composantes(_cellules(p["segments"], p["z_premiere"]))
    # encombrement de chaque piece sur toute la hauteur (porte-a-faux compris)
    tout = _cellules(p["segments"])
    pieces = []
    for b in boites:
        enc = list(b)
        for cx, cy in tout:
            xm, ym = cx * CELLULE, cy * CELLULE
            if b[0] - 10 <= xm <= b[2] + 10:
                enc = [min(enc[0], xm), min(enc[1], ym), max(enc[2], xm + CELLULE), max(enc[3], ym + CELLULE)]
        pieces.append({"boite": [round(v, 1) for v in b], "encombrement": [round(v, 1) for v in enc]})
    out = {"eligible": False, "raison": "", "pieces": pieces, "hauteur_mm": h}
    vy = float(volume_mm[1])
    if h > HAUTEUR_MAX:
        out["raison"] = f"pièce trop haute : {h} mm (maximum {HAUTEUR_MAX:g} mm pour la pousser sans la basculer)"
        return out
    for n, pc in enumerate(pieces, 1):
        b = pc["boite"]
        l, pr = b[2] - b[0], b[3] - b[1]
        if min(l, pr) < COTE_MIN or l * pr < SURFACE_MIN:
            out["raison"] = (f"pièce {n} : empreinte trop petite ({l:.0f} × {pr:.0f} mm ; minimum {COTE_MIN:g} mm de "
                             f"côté et {SURFACE_MIN:g} mm²) : elle passerait sous la buse ou basculerait")
            return out
        if h / min(l, pr) > RAPPORT_MAX:
            out["raison"] = (f"pièce {n} : trop haute pour sa base ({h} mm pour {min(l, pr):.0f} mm, rapport "
                             f"{h / min(l, pr):.2f} > {RAPPORT_MAX}) : elle basculerait")
            return out
        if pc["encombrement"][3] + RECUL > vy - 1:
            out["raison"] = f"pièce {n} : pas de place derrière elle pour poser la buse (trop près du fond du plateau)"
            return out
    ordre = sorted(pieces, key=lambda pc: pc["encombrement"][0])
    for a, b in zip(ordre, ordre[1:]):
        if b["encombrement"][0] - a["encombrement"][2] < ECART_MIN:
            out["raison"] = (f"{len(pieces)} pièces trop proches ou l’une derrière l’autre (écart en X < {ECART_MIN:g} mm) : "
                             "elles se bloqueraient en étant poussées")
            return out
    out["eligible"] = True
    out["raison"] = f"{len(pieces)} pièce(s) basse(s) ({h} mm) : éjection possible"
    return out


# ------------------------------------------------------------------ G-code d'ejection
def generer(analyse: dict, volume_mm, pilote: str) -> list[str]:
    vx, vy, vz = (float(v) for v in volume_mm)
    m = MACHINES[pilote]
    h = float(analyse["hauteur_mm"])
    z_sur = round(min(h + 10.0, vz - 1.0), 2)
    l = [f"{MARQUE} DEBUT : {len(analyse['pieces'])} piece(s), hauteur {h} mm",
         "M104 S0", "M140 S0", "G90", f"G0 Z{z_sur} F600"] + m["attente"]
    for pc in analyse["pieces"]:
        e = pc["encombrement"]
        x0, x1 = e[0] + 2.0, e[2] - 2.0
        n = max(1, math.ceil((x1 - x0) / PAS_PASSE))
        xs = [round((x0 + x1) / 2, 2)] + [round(x0 + (x1 - x0) * k / n, 2) for k in range(n + 1)]
        y_app = round(e[3] + RECUL, 2)
        for x in xs:
            l += [f"G0 Z{z_sur} F1200", f"G0 X{x} Y{y_app} F6000", f"G0 Z{Z_POUSSEE} F600",
                  "G1 Y0 F1500", f"G0 Z{z_sur} F1200"]
    l += [m["fin_ventilo"], f"G0 Z{z_sur} F1200", f"G0 X{round(vx / 2, 1)} Y{round(vy - 5, 1)} F6000",
          f"{MARQUE} FIN"]
    return l


def ajouter(texte: str, volume_mm, pilote: str) -> tuple[str, dict]:
    a = analyser(texte, volume_mm)
    if not a["eligible"]:
        raise ValueError(a["raison"])
    lignes = texte.splitlines()
    i = _bloc_fin(lignes)
    lignes[i:i] = generer(a, volume_mm, pilote)
    return "\n".join(lignes) + "\n", a


# ------------------------------------------------------------------ fichiers (.gcode ou .gcode.3mf)
def _lire(chemin: Path, plateau: int) -> str:
    if chemin.name.lower().endswith(".3mf"):
        with zipfile.ZipFile(chemin) as z:
            return z.read(f"Metadata/plate_{plateau}.gcode").decode("utf8", errors="ignore")
    return chemin.read_text(encoding="utf8", errors="ignore")


def evaluer(chemin: Path, volume_mm, plateau: int = 1) -> dict:
    try:
        return analyser(_lire(Path(chemin), plateau), volume_mm)
    except Exception as ex:
        return {"eligible": False, "raison": f"G-code illisible ({type(ex).__name__})", "pieces": [], "hauteur_mm": None}


def nom_copie(chemin: Path) -> Path:
    n = chemin.name
    for suf in (".gcode.3mf", ".gcode", ".3mf"):
        if n.lower().endswith(suf):
            return chemin.with_name(n[: -len(suf)] + "_ejection" + n[-len(suf):])
    return chemin.with_name(n + "_ejection")


def ecrire_copie(chemin: Path, volume_mm, pilote: str, plateau: int = 1) -> tuple[Path, dict]:
    """Copie du fichier avec l'ejection ajoutee (l'original n'est jamais modifie). .gcode.3mf : md5 du plateau refait."""
    chemin = Path(chemin)
    dest = nom_copie(chemin)
    if chemin.name.lower().endswith(".3mf"):
        nom = f"Metadata/plate_{plateau}.gcode"
        with zipfile.ZipFile(chemin) as z:
            entrees = {i.filename: z.read(i.filename) for i in z.infolist()}
        neuf, a = ajouter(entrees[nom].decode("utf8", errors="ignore"), volume_mm, pilote)
        brut = neuf.encode("utf8")
        entrees[nom] = brut
        if nom + ".md5" in entrees:
            entrees[nom + ".md5"] = hashlib.md5(brut).hexdigest().upper().encode("ascii")
        tmp = dest.with_name(dest.name + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for k, v in entrees.items():
                z.writestr(k, v)
        tmp.replace(dest)
    else:
        neuf, a = ajouter(chemin.read_text(encoding="utf8", errors="ignore"), volume_mm, pilote)
        dest.write_text(neuf, encoding="utf8")
    return dest, a
