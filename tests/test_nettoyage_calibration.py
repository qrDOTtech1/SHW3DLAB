"""Tests du NETTOYAGE DE BUSE apres pause (atelier/impression/nettoyage.py), de la CALIBRATION « au mieux »
(atelier/impression/calibration.py) et des rappels d'ENTRETIEN (atelier/impression/entretien.py).

    python tests/test_nettoyage_calibration.py

Rien ne parle a une imprimante : G-code fabriques en memoire ou par les simulateurs de fichiers, journal temporaire.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

RES = []


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond)))
    print(("OK     " if cond else "ECHEC  ") + nom + (f"  [{detail}]" if detail and not cond else ""))


def _cura(x0=80, y0=80, w=40, n=12, h=0.2):
    """G-code facon CuraEngine K2 SE : purge du start G-code au bord avant-gauche, puis une piece carree."""
    l = ["G90", "M82", "START_PRINT EXTRUDER_TEMP=220 BED_TEMP=60", "G1 Z3 F600", "M83", "G1 X0 Y150 F6000",
         "G1 Z0.2", "G1 X0 Y0 E15", "G1 X150 Y0 E15", "G92 E0", "M82", "G1 Z1"]
    e = 0.0
    for k in range(n):
        z = h * (k + 1)
        l += [f";LAYER:{k}", "M106 S255", f"G0 F9000 X{x0} Y{y0} Z{z + 0.4:.2f}", f"G0 Z{z:.2f}"]
        for (x, y) in ((x0 + w, y0), (x0 + w, y0 + w), (x0, y0 + w), (x0, y0)):
            e += 1.0
            l.append(f"G1 F1800 X{x} Y{y} E{e:.4f}")
    return "\n".join(l + ["END_PRINT"]) + "\n"


def P(z):
    return {"z_mm": z, "type": "insertion", "objet": "pastille", "message": "Pose la pastille", "pieces": ["Carte"],
            "logement": None}


def _bloc(lignes):
    d = next(i for i, l in enumerate(lignes) if l.startswith(";ATELIER-3D NETTOYAGE debut"))
    f = next(i for i, l in enumerate(lignes) if l.startswith(";ATELIER-3D NETTOYAGE fin"))
    return d, f


def _trajectoire(lignes, d, f, depart):
    """Positions (x, y, z) apres chaque mouvement du bloc."""
    x, y, z = depart
    out = []
    for l in lignes[d:f]:
        m = l.split(";", 1)[0].split()
        if not m or m[0] not in ("G0", "G1"):
            continue
        for w in m[1:]:
            if w[0] == "X":
                x = float(w[1:])
            elif w[0] == "Y":
                y = float(w[1:])
            elif w[0] == "Z":
                z = float(w[1:])
        out.append((x, y, z, l))
    return out


def test_k2():
    from atelier.impression import controle, nettoyage as NT, pauses as PZ
    t, r = PZ.inserer(_cura(), [P(1.2)])
    L = t.splitlines()
    d, f = _bloc(L)
    ip = L.index("PAUSE")
    et, emp = NT.etats(L, [ip])
    check("K2 : emprise lue apres la 1re couche (la purge du start G-code n'en fait pas partie)", emp == [80, 80, 120, 120], emp)
    check("K2 : PAUSE puis nettoyage puis la couche suivante", ip < d < f and L[f + 1].startswith(";LAYER:"), L[ip:f + 2])
    n = r[0]["nettoyage"]
    check("K2 : compte rendu « purge + essuyage » dans le rapport", n["fait"] and n["purge"] and n["essuyage"], n)
    e0 = et[ip]
    traj = _trajectoire(L, d, f, (e0["x"], e0["y"], e0["z"]))
    z_pause = e0["z"]
    bas = [(x, y, z) for x, y, z, _ in traj if z < max(e0["z_max"], z_pause) + 1]
    marge = NT.MARGE_MM
    loin = all(x < 80 - marge or x > 120 + marge or y < 80 - marge or y > 120 + marge for x, y, z in bas
               if (x, y) != (e0["x"], e0["y"]))
    check("K2 : sous la hauteur de securite, la buse reste a plus de 10 mm de la piece (sauf la descente finale)", loin, bas)
    dernier, avant = traj[-1], [t_ for t_ in traj if "G1 Z" not in t_[3] and "E" not in t_[3].split(";")[0]][-1]
    retour = [t_ for t_ in traj if "retour au-dessus" in t_[3]][0]
    descente = [t_ for t_ in traj if "descente verticale" in t_[3]][0]
    check("K2 : retour XY exact EN HAUTEUR, puis descente verticale a la Z exacte de la pause",
          (retour[0], retour[1]) == (e0["x"], e0["y"]) and retour[2] > z_pause + 2
          and (descente[0], descente[1], descente[2]) == (e0["x"], e0["y"], z_pause), (retour, descente, e0))
    check("K2 : position E absolue restauree (M82 + G92) et ventilateur remis",
          "M82" in L[d:f] and any(l.startswith("G92 E") for l in L[d:f]) and any(l.startswith("M106 S255") for l in L[d:f]))
    check("K2 : tout dans le volume 220 x 215 x 245", all(0 <= x <= 220 and 0 <= y <= 215 and 0 <= z <= 245
                                                         for x, y, z, _ in traj))
    t2, r2 = PZ.inserer(t, [P(1.2)])
    check("K2 : reinsertion idempotente (ni pause ni nettoyage doubles), trouvees() voit la pause",
          t2.count("NETTOYAGE debut") == 1 and t2.count("\nPAUSE\n") == 1 and PZ.trouvees(t2) == [r[0]["couche"]])
    tmp = Path(tempfile.mkdtemp(prefix="shw_net_"))
    try:
        g = tmp / "k2.gcode"
        g.write_text(t, encoding="utf8")
        c = controle.controler(g, "creality_k2se")
        check("K2 : controle de securite (verif_gcode) accepte, nettoyage annonce dans le recapitulatif",
              c["ok"] and any("purge courte + essuyage" in a for a in c["avertissements"]), c)
        # piece qui couvre tout le bord avant-gauche : aucune purge, et c'est dit
        t3, r3 = PZ.inserer(_cura(x0=5, y0=5, w=200), [P(1.2)])
        g3 = tmp / "k2_large.gcode"
        g3.write_text(t3, encoding="utf8")
        c3 = controle.controler(g3, "creality_k2se")
        check("K2 : piece contre la zone de purge -> AUCUNE purge, raison ecrite (G-code + recapitulatif)",
              not r3[0]["nettoyage"]["fait"] and "NETTOYAGE debut" not in t3 and "NETTOYAGE IMPOSSIBLE" in t3
              and c3["ok"] and any("Nettoyage de buse impossible" in a for a in c3["avertissements"]), (r3, c3))
        # piece contre le bord gauche seulement : un couloir du bord avant est choisi
        t4, r4 = PZ.inserer(_cura(x0=5, y0=30, w=150), [P(1.2)])
        check("K2 : piece contre le bord gauche -> couloir du bord avant", "bord avant" in (r4[0]["nettoyage"]["zone"] or ""),
              r4)
        # simulateur de fichiers K2 + pause
        from atelier.impression.simulateurs import fichiers as FX
        k2 = tmp / "k2s.gcode"
        k2.write_text(PZ.inserer(FX.gcode_k2(tmp / "k2_0.gcode", couches=6).read_text(), [P(0.4)])[0], encoding="utf8")
        c5 = controle.controler(k2, "creality_k2se")
        check("K2 (fichier du simulateur) : controle OK avec pause + nettoyage", c5["ok"], c5["problemes"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_a1():
    from atelier.impression import controle, pauses as PZ
    from atelier.impression.simulateurs import fichiers as FX
    tmp = Path(tempfile.mkdtemp(prefix="shw_net_a1_"))
    try:
        f = FX.gcode_3mf_a1(tmp / "piece.gcode.3mf", couches=8)
        r = PZ.inserer_fichier(f, [P(0.8)], "M400 U1")
        with zipfile.ZipFile(f) as z:
            g = z.read("Metadata/plate_1.gcode").decode()
        L = g.splitlines()
        d, fi = _bloc(L)
        iu = L.index("M400 U1")
        check("A1 : M400 U1 puis sequence raclette officielle (X -48,2 <-> -38,2, 3 passages)",
              iu < d and sum(1 for l in L[d:fi] if l.startswith("G1 X-38.2")) == 4 and r[0]["nettoyage"]["fait"], L[d:fi])
        c = controle.controler(f, "bambu_a1")
        check("A1 : controle accepte (raclette dans la course de la machine), nettoyage annonce",
              not c["problemes"] and any("purge courte + essuyage" in a for a in c["avertissements"]), c)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_calibration():
    from atelier.impression import calibration as CAL, entretien
    from atelier.impression.journal import Journal
    tmp = Path(tempfile.mkdtemp(prefix="shw_cal_"))
    try:
        j = Journal(tmp / "impression_journal.json")
        imp = {"id": "k2", "nom": "K2", "revision": 1}
        petit = {"surface": 0.05, "duree_s": 1800}
        d = CAL.decider(j, imp, tmp, petit)
        check("calibration : machine neuve -> calibrer (1re du jour, aucune calibration)", d["calibrer"]
              and any("première impression du jour" in r for r in d["raisons"]), d)
        now = time.time()

        def lancer(cal, ts, rev=1):
            e = j.ecrire("lancement", imp, options={"auto_test": cal}, calibration=cal, revision=rev)
            tout = json.loads(j.fichier.read_text(encoding="utf8"))
            tout[-1]["ts"] = ts
            j.fichier.write_text(json.dumps(tout), encoding="utf8")
            return e
        lancer(True, now - 600)
        d = CAL.decider(j, imp, tmp, petit, maintenant=now)
        check("calibration : calibree il y a 10 min, petite piece -> PAS de calibration", not d["calibrer"]
              and d["compte"] == 1, d)
        check("calibration : grande piece (> 40 %) -> calibrer", CAL.decider(j, imp, tmp, {"surface": 0.5},
                                                                             maintenant=now)["calibrer"])
        check("calibration : piece longue (> 2 h) -> calibrer", CAL.decider(j, imp, tmp, {"duree_s": 3 * 3600},
                                                                            maintenant=now)["calibrer"])
        lancer(False, now - 500)
        lancer(False, now - 400)
        check("calibration : 2 impressions depuis -> pas encore", not CAL.decider(j, imp, tmp, petit, maintenant=now)["calibrer"])
        lancer(False, now - 300)
        d = CAL.decider(j, imp, tmp, petit, maintenant=now)
        check("calibration : 3 impressions depuis la derniere -> calibrer", d["calibrer"]
              and any("3 impressions" in r for r in d["raisons"]), d)
        lancer(True, now - 200)
        j.ecrire("annulation", imp)
        d = CAL.decider(j, imp, tmp, petit, maintenant=now + 10)
        check("calibration : derniere impression annulee -> calibrer", d["calibrer"]
              and any("annulée" in r for r in d["raisons"]), d)
        lancer(True, now + 20)
        (tmp / "impression_suivi.json").write_text(json.dumps({"en_cours": {}, "fini": [
            {"imprimante": "k2", "statut": "arretee", "fin": now + 60}]}), encoding="utf8")
        d = CAL.decider(j, imp, tmp, petit, maintenant=now + 100)
        check("calibration : derniere impression arretee (suivi) -> calibrer", d["calibrer"]
              and any("ratée" in r for r in d["raisons"]), d)
        (tmp / "impression_suivi.json").unlink()
        d = CAL.decider(j, {**imp, "revision": 2}, tmp, petit, maintenant=now + 100)
        check("calibration : fiche modifiee (revision) -> calibrer", d["calibrer"]
              and any("fiche" in r for r in d["raisons"]), d)
        d = CAL.decider(j, imp, tmp, petit, maintenant=now + 25 * 3600)
        check("calibration : plus de 24 h -> calibrer", any("24 h" in r for r in d["raisons"]), d)
        d = CAL.decider(j, imp, tmp, petit, maintenant=now + 100)
        check("calibration : tout va bien -> pas de calibration, raison expliquee", not d["calibrer"]
              and "Pas de calibration" in d["raison"] and d["compte"] == 3, d)
        e6 = entretien.rappels(j, imp, "creality_k2")
        for k in range(4):
            lancer(False, now + 200 + k)
        e = entretien.rappels(j, imp, "creality_k2")
        check("entretien : 6 impressions -> aucun rappel ; 10 -> rappel plateau (tous les 5), tutos K2 presents",
              e6["impressions"] == 6 and not e6["a_faire"] and e["impressions"] == 10 and any("K2 SE" in t["titre"] for t in e["tutos"])
              and any("Plateau" in t["titre"] for t in e["a_faire"]), e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for fn in (test_k2, test_a1, test_calibration):
        print("---", fn.__name__)
        try:
            fn()
        except Exception as ex:
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} : exception {type(ex).__name__}: {ex}", False)
    ko = [n for n, ok in RES if not ok]
    print(f"\n{len(RES) - len(ko)} OK, {len(ko)} ECHEC")
    sys.exit(1 if ko else 0)
