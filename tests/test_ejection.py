"""Tests de l'EJECTION AUTOMATIQUE (atelier/impression/ejection.py) et de son option au lancement.

    python tests/test_ejection.py

Rien ne parle a une vraie imprimante : SHW_IMPRESSION_LOCAL_SEUL=1, K2 SE SIMULEE (127.0.0.1), fichiers dans un
dossier temporaire.
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"

from atelier.impression import ejection as EJ  # noqa: E402
from atelier.impression.simulateurs import fichiers  # noqa: E402

RES = []
K2 = [220, 215, 245]
A1 = [256, 256, 256]


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond)))
    print(("OK     " if cond else "ECHEC  ") + nom + (f"  [{detail}]" if detail and not cond else ""))


def gcode(pieces, h=3.0, pas=0.2, jupe=False):
    """Pieces = boites (x0, y0, x1, y1) pleines en 1re couche, perimetre ensuite."""
    l = ["G90", "M83", "START_PRINT", "G1 X5 Y5 Z0.2 F3000", "G1 X200 Y5 E10"]   # purge AVANT la 1re couche
    n = int(round(h / pas))
    for c in range(n):
        z = round(pas * (c + 1), 2)
        l.append(f";LAYER:{c}")
        if jupe and c == 0:
            x0 = min(p[0] for p in pieces) - 5; y0 = min(p[1] for p in pieces) - 5
            x1 = max(p[2] for p in pieces) + 5; y1 = max(p[3] for p in pieces) + 5
            l += [f"G0 X{x0} Y{y0} Z{z}", f"G1 X{x1} Y{y0} E1", f"G1 X{x1} Y{y1} E1", f"G1 X{x0} Y{y1} E1",
                  f"G1 X{x0} Y{y0} E1"]
        for x0, y0, x1, y1 in pieces:
            l.append(f"G0 X{x0} Y{y0} Z{z}")
            if c == 0:
                y = y0
                while y <= y1:
                    l += [f"G1 X{x1} Y{y:.1f} E0.5", f"G0 X{x0} Y{y + 1:.1f}"]
                    y += 1
            l += [f"G1 X{x1} Y{y0} E1", f"G1 X{x1} Y{y1} E1", f"G1 X{x0} Y{y1} E1", f"G1 X{x0} Y{y0} E1"]
    l += ["END_PRINT", ""]
    return "\n".join(l)


def mouvements(lignes):
    x = y = z = 0.0
    out = []
    for l in lignes:
        if l.split(" ")[0] in ("G0", "G1"):
            m = dict(re.findall(r"([XYZ])(-?\d*\.?\d+)", l))
            x, y, z = float(m.get("X", x)), float(m.get("Y", y)), float(m.get("Z", z))
            out.append((x, y, z, l))
    return out


def test_unites():
    a = EJ.analyser(gcode([(80, 80, 130, 120)]), K2)
    check("piece basse eligible", a["eligible"] and len(a["pieces"]) == 1, a["raison"])
    check("purge hors couche ignoree", a["pieces"] and a["pieces"][0]["boite"][1] >= 78, a["pieces"])
    a = EJ.analyser(gcode([(80, 80, 130, 120)], h=20), K2)
    check("refus piece haute (20 mm)", not a["eligible"] and "trop haute" in a["raison"], a["raison"])
    a = EJ.analyser(gcode([(100, 100, 112, 112)], h=8), K2)
    check("refus rapport hauteur/largeur", not a["eligible"] and "basculerait" in a["raison"], a["raison"])
    a = EJ.analyser(gcode([(100, 100, 106, 140)], h=1), K2)
    check("refus empreinte trop petite", not a["eligible"] and "empreinte" in a["raison"], a["raison"])
    a = EJ.analyser(gcode([(80, 40, 130, 80), (80, 110, 130, 150)]), K2)
    check("refus pieces l'une derriere l'autre", not a["eligible"] and "proches" in a["raison"], a["raison"])
    a = EJ.analyser(gcode([(20, 80, 70, 120), (120, 80, 170, 120)]), K2)
    check("2 pieces cote a cote eligibles", a["eligible"] and len(a["pieces"]) == 2, a)
    a = EJ.analyser(gcode([(80, 80, 130, 120)], jupe=True), K2)
    check("jupe fusionnee avec la piece", a["eligible"] and len(a["pieces"]) == 1, a["pieces"])
    a = EJ.analyser(gcode([(80, 170, 130, 210)]), K2)
    check("refus sans place derriere", not a["eligible"] and "derrière" in a["raison"], a["raison"])

    for pilote, vol in (("creality_k2", K2), ("bambu", A1)):
        src = gcode([(20, 80, 70, 120), (120, 60, 180, 110)], h=4)
        neuf, a = EJ.ajouter(src, vol, pilote)
        lignes = neuf.splitlines()
        i0 = next(i for i, l in enumerate(lignes) if l.startswith(EJ.MARQUE))
        check(f"{pilote} : insere avant END_PRINT", lignes.index("END_PRINT") > i0)
        bloc = lignes[i0:lignes.index("END_PRINT")]
        mv = mouvements(bloc)
        dans = all(0 <= x <= vol[0] and 0 <= y <= vol[1] and 0 <= z <= vol[2] for x, y, z, _ in mv)
        check(f"{pilote} : G-code d'ejection dans le volume", dans)
        check(f"{pilote} : jamais sous z 0,4 mm", min(z for _, _, z, _ in mv) >= EJ.Z_MIN_SUR)
        # approche : tout mouvement a basse hauteur (z < hauteur piece + 1) commence derriere la piece
        ok = True
        prec = None
        for x, y, z, l in mv:
            if prec and z < a["hauteur_mm"] + 1:
                if l.startswith("G0"):                     # descente : doit etre derriere toute piece a cet X
                    for pc in a["pieces"]:
                        e = pc["encombrement"]
                        if e[0] <= x <= e[2] and e[1] <= y <= e[3]:
                            ok = False
                if l.startswith("G1") and not (x == prec[0] and y <= prec[1]):
                    ok = False                             # poussee : uniquement vers l'avant, X fixe
            prec = (x, y, z)
        check(f"{pilote} : approche hors zone piece, poussee vers l'avant seulement", ok)
        check(f"{pilote} : attente refroidissement", any("TEMPERATURE_WAIT" in l or "G4" in l for l in bloc))
        check(f"{pilote} : finit en position de repos haute", mv[-1][2] > a["hauteur_mm"])
    try:
        EJ.ajouter(gcode([(80, 80, 130, 120)], h=20), K2, "creality_k2")
        check("ajouter refuse une piece haute", False)
    except ValueError:
        check("ajouter refuse une piece haute", True)


def test_fichiers():
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "a1.gcode.3mf"
        fichiers.gcode_3mf_a1(f)
        dest, a = EJ.ecrire_copie(f, A1, "bambu")
        with zipfile.ZipFile(dest) as z:
            t = z.read("Metadata/plate_1.gcode").decode()
        check("3mf A1 : copie avec ejection", dest.name == "a1_ejection.gcode.3mf" and EJ.MARQUE in t)
        check("3mf A1 : original intact", EJ.MARQUE not in zipfile.ZipFile(f).read("Metadata/plate_1.gcode").decode())
        from atelier.impression import controle
        c = controle.controler(dest, "bambu_a1", 1)
        check("3mf A1 : copie passe le controle", c["ok"], c["problemes"])
        g = fichiers.gcode_k2(Path(d) / "k2.gcode")
        dest, _ = EJ.ecrire_copie(g, K2, "creality_k2")
        c = controle.controler(dest, "creality_k2se", 1)
        check("G-code K2 : copie passe le controle", c["ok"], c["problemes"])


def test_service():
    from atelier.impression.service import Service
    from atelier.impression.simulateurs.creality_k2 import SimulateurK2
    sim = SimulateurK2().demarrer()
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "jobs" / "j1").mkdir(parents=True)
        fichiers.gcode_k2(d / "jobs" / "j1" / "bas.gcode")
        (d / "jobs" / "j1" / "haut.gcode").write_text(gcode([(80, 80, 130, 120)], h=20), encoding="utf8")
        etat = {"imprimantes": [{"id": "k2", "nom": "K2 de test", "modele": "creality_k2se", "adresse": "127.0.0.1",
                                 "connexion_active": True, "ports": {"http": sim.port_http, "ws": sim.port_ws}}]}
        svc = Service(lambda: etat, lambda x: None, threading.RLock(), d, d / "jobs")
        try:
            r = svc.preparer("k2", "j1", "bas.gcode", {})
            check("service : ejection jamais par defaut", r["ejection"]["active"] is False and r["options"]["ejection"] is False
                  and r["ejection"]["eligible"] is True, r.get("problemes"))
            r = svc.preparer("k2", "j1", "bas.gcode", {"ejection": True})
            check("service : ejection cochee -> copie controlee + consigne porte", r["ok"] and r["ejection"]["active"]
                  and r["fichier"]["nom"] == "bas_ejection.gcode"
                  and any("PORTE" in a for a in r["avertissements"]), r.get("problemes"))
            r = svc.preparer("k2", "j1", "haut.gcode", {"ejection": True})
            check("service : piece haute -> refus avec raison", not r["ok"] and any("trop haute" in p for p in r["problemes"]))
            r = svc.preparer("k2", "j1", "haut.gcode", {})
            check("service : piece haute non cochee -> option grisee", r["ejection"]["eligible"] is False)
            check("service : rien lance", sim.lancements == [])
        finally:
            svc.fermer_tout()
            sim.arreter()


if __name__ == "__main__":
    test_unites()
    test_fichiers()
    test_service()
    ko = [n for n, ok in RES if not ok]
    print(f"\n{len(RES) - len(ko)}/{len(RES)} OK")
    sys.exit(1 if ko else 0)
