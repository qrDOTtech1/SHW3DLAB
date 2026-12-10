"""NETTOYAGE DE BUSE APRES UNE PAUSE : purge courte + essuyage, juste AVANT la reprise de l'impression.

Pendant une pause (pastille NFC, changement de filament...) la buse chaude bave et une goutte refroidie reste collee :
a la reprise elle s'ecrase sur la piece. Ce module ecrit, apres la commande de pause, une sequence propre a la machine :

  * Bambu Lab A1 : sequence de la raclette officielle (profil BambuStudio « Bambu Lab A1 0.4 nozzle template
    change_filament_gcode ») : Z leve a max_layer_z + 3, purge au-dessus de la goulotte en X -48,2 (hors plateau),
    ventilateur, puis 3 allers-retours X -38,2 <-> X -48,2 sur la raclette (« wipe and shake ») ;
  * Creality K2 SE : le profil officiel (OrcaSlicer / Creality Print, start_gcode) n'a pas de raclette : il purge sur
    le BORD AVANT-GAUCHE du plateau (G1 X0 Y0..150 / X0..150 Y0). On y trace une courte ligne de purge (15 mm), puis on
    continue a sec sur 10 mm (essuyage sur le plateau). Le couloir choisi doit rester a plus de MARGE_MM de l'emprise
    XY de la piece (lue dans le G-code : tout ce qui est depose apres la 1re couche) ; sinon un autre couloir du bord ;
    sinon AUCUNE purge (jamais de purge sur la piece), et c'est ecrit dans le G-code et le recapitulatif.

Toujours : retrait avant de bouger, Z leve au-dessus de tout ce qui est deja imprime pendant les trajets, retour a la
position XY exacte EN HAUTEUR puis descente verticale a la Z exacte de la pause, modes E (M82/M83), position E (G92),
vitesse (F) et ventilateur restaures. Rien ici ne parle a une imprimante.
"""
from __future__ import annotations

MARGE_MM = 10.0            # distance minimale entre la zone de purge/essuyage et l'emprise de la piece
LEVEE_MM = 3.0             # Z de trajet = plus haut point deja imprime + LEVEE_MM (comme max_layer_z + 3 de Bambu)
RETRAIT_MM = 0.8
DEBUT = ";ATELIER-3D NETTOYAGE debut"
FIN = ";ATELIER-3D NETTOYAGE fin"
MACHINES = {
    "PAUSE": "creality_k2_se",          # commande de pause -> machine (pauses.py ne connait que la commande)
    "M400 U1": "bambu_a1",
}
VOLUME = {"creality_k2_se": (220.0, 215.0, 245.0), "bambu_a1": (256.0, 256.0, 256.0)}
PURGE_K2 = 15.0                         # longueur de la ligne de purge (mm)
ESSUIE_K2 = 10.0                        # essuyage a sec dans le prolongement (mm)
E_PURGE_K2 = 2.5                        # mm de filament pour la ligne de purge
E_PURGE_A1 = 4.0                        # mm de filament purges au-dessus de la goulotte


def _f(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") if abs(v) >= 1e-9 else "0"


# ------------------------------------------------------------------ lecture du G-code
def etats(lignes: list[str], indices: list[int]) -> tuple[dict, dict | None]:
    """Etat de la machine juste AVANT chaque ligne d'indices -> ({indice: etat}, emprise).
    etat = x, y, z, z_max (plus haut point ou de la matiere a ete deposee), absolu, e_rel, e (position E), f,
    ventilateur (derniere commande M106/M107 du ventilateur de piece). emprise = [xmin, ymin, xmax, ymax] de la matiere
    deposee APRES le 1er marqueur de couche (la purge du start G-code n'en fait pas partie), ou None."""
    from atelier.impression.pauses import _MARQUE, _nombre
    voulus = sorted(set(indices))
    out, k = {}, 0
    x = y = z = 0.0
    z_max, absolu, e_rel, e, f, vent = 0.0, True, False, 0.0, None, None
    emp = [1e9, 1e9, -1e9, -1e9]
    corps, dans_bloc = False, False
    for i, l in enumerate(lignes):
        while k < len(voulus) and voulus[k] == i:
            out[i] = {"x": x, "y": y, "z": z, "z_max": z_max, "absolu": absolu, "e_rel": e_rel, "e": e, "f": f,
                      "ventilateur": vent}
            k += 1
        s = l.strip()
        if not s:
            continue
        if s[0] == ";":
            if not corps and _MARQUE.match(s):
                corps = True
            elif s.startswith(DEBUT):
                dans_bloc = True                        # nos purges ne comptent pas dans l'emprise de la piece
            elif s.startswith(FIN):
                dans_bloc = False
            continue
        mots = s.split(";", 1)[0].split()
        if not mots:
            continue
        op = mots[0].upper()
        if op == "G90":
            absolu = True
        elif op == "G91":
            absolu = False
        elif op == "M82":
            e_rel = False
        elif op == "M83":
            e_rel = True
        elif op in ("M106", "M107") and not any(w.upper().startswith("P") and w.upper() not in ("P0", "P1")
                                                for w in mots[1:]):
            vent = " ".join(mots)
        elif op == "G92":
            for w in mots[1:]:
                if w[:1].upper() == "E":
                    e = _nombre(w[1:], e)
        elif op in ("G0", "G1", "G2", "G3"):
            de, xy = None, False
            for w in mots[1:]:
                c, v = w[:1].upper(), _nombre(w[1:])
                if v is None:
                    continue
                if c == "X":
                    x, xy = (v if absolu else x + v), True
                elif c == "Y":
                    y, xy = (v if absolu else y + v), True
                elif c == "Z":
                    z = v if absolu else z + v
                elif c == "E":
                    de = v if e_rel else v - e
                    e = e + v if e_rel else v
                elif c == "F":
                    f = v
            if de is not None and de > 1e-5:
                z_max = max(z_max, z)
                if corps and xy and not dans_bloc:
                    emp = [min(emp[0], x), min(emp[1], y), max(emp[2], x), max(emp[3], y)]
    while k < len(voulus):
        i = voulus[k]
        out[i] = {"x": x, "y": y, "z": z, "z_max": z_max, "absolu": absolu, "e_rel": e_rel, "e": e, "f": f,
                  "ventilateur": vent}
        k += 1
    return out, (emp if emp[0] <= emp[2] else None)


def _loin(rect, emprise, marge: float) -> bool:
    """rect [x0, y0, x1, y1] a plus de `marge` de l'emprise (ou pas d'emprise)."""
    if not emprise:
        return True
    return (rect[2] < emprise[0] - marge or rect[0] > emprise[2] + marge
            or rect[3] < emprise[1] - marge or rect[1] > emprise[3] + marge)


def couloirs_k2() -> list[dict]:
    """Couloirs du bord avant-gauche (zone de purge du start G-code officiel) : (depart, sens) ; purge + essuyage."""
    long = PURGE_K2 + ESSUIE_K2
    out = []
    for y0 in range(10, 190 - int(long), 10):           # bord gauche, X = 2, de l'avant vers l'arriere
        out.append({"bord": "gauche", "x0": 2.0, "y0": float(y0), "dx": 0.0, "dy": 1.0})
    for x0 in range(10, 200 - int(long), 10):           # bord avant, Y = 2, de gauche a droite
        out.append({"bord": "avant", "x0": float(x0), "y0": 2.0, "dx": 1.0, "dy": 0.0})
    return out


def _rect_couloir(c: dict) -> list[float]:
    long = PURGE_K2 + ESSUIE_K2
    x1, y1 = c["x0"] + c["dx"] * long, c["y0"] + c["dy"] * long
    return [min(c["x0"], x1), min(c["y0"], y1), max(c["x0"], x1), max(c["y0"], y1)]


# ------------------------------------------------------------------ sequences
def _retour(et: dict, z_trajet: float, vitesse_z: int) -> list[str]:
    """Retour EN HAUTEUR au-dessus du point de pause, descente verticale, desretrait, modes restaures."""
    out = [f"G1 X{_f(et['x'])} Y{_f(et['y'])} F12000 ; retour au-dessus du point de pause (Z {_f(z_trajet)})",
           f"G1 Z{_f(et['z'])} F{vitesse_z} ; descente verticale a la hauteur exacte de la pause",
           f"G1 E{_f(RETRAIT_MM)} F1800"]
    if not et["e_rel"]:
        out += ["M82", f"G92 E{_f(et['e'])} ; position E du trancheur restauree"]
    if et.get("ventilateur"):
        out.append(et["ventilateur"] + " ; ventilateur de piece restaure")
    if et.get("f"):
        out.append(f"G1 F{_f(et['f'])}")
    return out


def sequence(machine: str, et: dict, emprise) -> tuple[list[str], dict]:
    """Lignes a inserer apres la pause (encadrees par DEBUT / FIN) et le compte rendu :
    {"fait": bool, "purge": bool, "essuyage": bool, "zone": str, "raison": str}."""
    vol = VOLUME[machine]
    z_trajet = round(max(et["z"], et["z_max"]) + LEVEE_MM, 3)
    if not et["absolu"]:
        return [], {"fait": False, "purge": False, "essuyage": False, "zone": None,
                    "raison": "G-code en coordonnées relatives à cet endroit : nettoyage non inséré"}
    if z_trajet > vol[2] - 0.5:
        return [], {"fait": False, "purge": False, "essuyage": False, "zone": None,
                    "raison": f"pièce trop haute ({_f(et['z_max'])} mm) pour lever la buse en sécurité : aucun nettoyage"}
    if machine == "bambu_a1":
        lignes = ["G90", "M83", f"G1 E-{_f(RETRAIT_MM)} F1800",
                  f"G1 Z{_f(z_trajet)} F1200 ; Z au-dessus de tout ce qui est imprimé (max_layer_z + 3)",
                  "G1 X-38.2 F18000 ; vers la raclette (hors plateau, profil officiel A1)",
                  "G1 X-48.2 F3000 ; au-dessus de la goulotte de purge",
                  f"G1 E{_f(RETRAIT_MM)} F300",
                  f"G1 E{_f(E_PURGE_A1)} F150 ; purge courte",
                  "M400", "M106 P1 S178 ; refroidir la purge (comme le profil officiel)", "M400 S3",
                  "G1 X-38.2 F18000 ; essuyage sur la raclette (wipe and shake)", "G1 X-48.2 F3000",
                  "G1 X-38.2 F18000", "G1 X-48.2 F3000", "G1 X-38.2 F12000", "G1 X-48.2 F3000",
                  "M400", "M106 P1 S0", f"G1 E-{_f(RETRAIT_MM)} F1800"]
        lignes += _retour(et, z_trajet, 1200)
        rapport = {"fait": True, "purge": True, "essuyage": True, "zone": "raclette A1 (X -48,2 → -38,2)",
                   "raison": "purge au-dessus de la goulotte puis 3 passages sur la raclette, hors plateau"}
    else:
        libres = [c for c in couloirs_k2() if _loin(_rect_couloir(c), emprise, MARGE_MM)]
        if not libres:
            return [f";ATELIER-3D NETTOYAGE IMPOSSIBLE : pièce à moins de {_f(MARGE_MM)} mm de toute la zone de purge "
                    "du bord avant-gauche, aucune purge (jamais sur la pièce)"], \
                {"fait": False, "purge": False, "essuyage": False, "zone": None,
                 "raison": f"pièce à moins de {_f(MARGE_MM)} mm de la zone de purge du bord avant-gauche : aucune "
                           "purge ni essuyage (jamais sur la pièce)"}
        c = min(libres, key=lambda c: (c["x0"] - et["x"]) ** 2 + (c["y0"] - et["y"]) ** 2)
        xp, yp = c["x0"] + c["dx"] * PURGE_K2, c["y0"] + c["dy"] * PURGE_K2
        xe, ye = xp + c["dx"] * ESSUIE_K2, yp + c["dy"] * ESSUIE_K2
        lignes = ["G90", "M83", f"G1 E-{_f(RETRAIT_MM)} F2100",
                  f"G1 Z{_f(z_trajet)} F600 ; Z au-dessus de tout ce qui est imprimé",
                  f"G1 X{_f(c['x0'])} Y{_f(c['y0'])} F12000 ; vers le bord {c['bord']} (zone de purge du start G-code)",
                  "G1 Z0.3 F600", f"G1 E{_f(RETRAIT_MM)} F1800",
                  f"G1 X{_f(xp)} Y{_f(yp)} E{_f(E_PURGE_K2)} F1200 ; purge courte",
                  f"G1 E-{_f(RETRAIT_MM)} F2100",
                  f"G1 X{_f(xe)} Y{_f(ye)} F6000 ; essuyage a sec sur le plateau",
                  f"G1 Z{_f(z_trajet)} F600"]
        lignes += _retour(et, z_trajet, 600)
        rapport = {"fait": True, "purge": True, "essuyage": True,
                   "zone": f"bord {c['bord']} du plateau ({_f(c['x0'])}, {_f(c['y0'])})",
                   "raison": f"ligne de purge {_f(PURGE_K2)} mm + essuyage {_f(ESSUIE_K2)} mm, à plus de "
                             f"{_f(MARGE_MM)} mm de la pièce"}
    entete = f"{DEBUT} ({machine}) : {rapport['zone']}"
    return [entete] + lignes + [FIN], rapport


def present(lignes: list[str], i: int) -> bool:
    """Un bloc de nettoyage juste avant la ligne i (idempotence)."""
    for l in reversed(lignes[max(0, i - 60):i]):
        s = l.strip()
        if s.startswith(FIN) or s.startswith(";ATELIER-3D NETTOYAGE IMPOSSIBLE"):
            return True
        if s and not s.startswith(";"):
            return False
    return False
