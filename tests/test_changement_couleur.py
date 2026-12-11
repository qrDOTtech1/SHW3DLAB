"""Tests du CHANGEMENT DE COULEUR selon la machine (atelier/impression/changement_couleur.py).

    python tests/test_changement_couleur.py

K2 SE (cycle manuel) : sequence dans le volume, dechargement + purge hors piece, retour exact, controle de securite.
A1 + AMS (cycle auto) : decoupe a la hauteur, 3MF a parties (un filament chacune), T<n> relus, ams_mapping construit
depuis la declaration, refus si une couleur n'est chargee nulle part. Simulateurs seulement : rien ne parle a une
imprimante.
"""
from __future__ import annotations

import re
import sys
import tempfile
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
RES = []


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond)))
    print(("OK     " if cond else "ECHEC  ") + nom + (f"  [{detail}]" if detail and not cond else ""))


NOIR = {"nom": "PLA noir", "couleur": "#151515"}
BLANC = {"nom": "PLA blanc", "couleur": "#F4F4F2"}


def test_cycle():
    from atelier.impression import changement_couleur as CC, imprimantes as reg
    a1, k2 = reg.MODELES["bambu_a1"], reg.MODELES["creality_k2se"]
    check("A1 + AMS declare -> cycle AUTO", CC.cycle({"ams": True}, a1)["mode"] == CC.AUTO)
    check("A1 sans AMS -> cycle MANUEL", CC.cycle({"ams": False}, a1)["mode"] == CC.MANUEL)
    check("K2 SE -> cycle MANUEL", CC.cycle({"ams": True}, k2)["mode"] == CC.MANUEL)
    check("purge : fonce -> clair 50 mm, clair -> fonce plus court (>= 30)",
          CC.purge_mm("#151515", "#F4F4F2") >= 49 and 30.0 <= CC.purge_mm("#F4F4F2", "#151515") < 45,
          (CC.purge_mm("#151515", "#F4F4F2"), CC.purge_mm("#F4F4F2", "#151515")))


def test_k2():
    from atelier.impression import pauses as PZ, changement_couleur as CC, controle
    from atelier.impression.simulateurs import fichiers as FX
    d = Path(tempfile.mkdtemp(prefix="shw_couleur_"))
    src = FX.gcode_k2(d / "k2_0.gcode", couches=8).read_text()
    pz = [{"z_mm": 1.0, "type": "couleur", "objet": "filament", "message": "Changement de couleur", "pieces": ["Jeton"],
           "de": NOIR, "vers": BLANC}]
    t, r = PZ.inserer(src, pz, "PAUSE")
    l = t.splitlines()
    ip = l.index("PAUSE")
    deb = next(k for k in range(ip) if l[k].startswith(CC.MARQUE + " couche"))
    fin = next(k for k in range(ip, len(l)) if l[k].startswith(";ATELIER-3D NETTOYAGE fin"))
    avant, apres = l[deb:ip], l[ip + 1:fin + 1]
    cc = r[0]["changement_couleur"]
    check("K2 : rapport de changement manuel (noir -> blanc, purge 50 mm)", cc and cc["fait"] and cc["de"] == "PLA noir"
          and cc["vers"] == "PLA blanc" and cc["purge_mm"] >= 49, cc)
    dech = sum(-float(m.group(1)) for x in avant for m in [re.search(r"^G1 E(-[0-9.]+) F1500", x)] if m)
    if CC.COUPE_K2:                                   # coupe automatique (macro Creality du bouton « Rétracter »)
        check("K2 : coupe automatique du fil (" + CC.COUPE_K2 + ") AVANT la PAUSE, une seule fois, buse levee avant",
              sum(1 for x in avant if x.split(" ;")[0].strip() == CC.COUPE_K2) == 1 and dech == 0
              and all(abs(float(m)) <= 50 for x in l for m in re.findall(r"^G1 E(-?[0-9.]+)", x)), avant)
    else:
        check("K2 : dechargement 75 mm par pas de 25 (Klipper : extrusion seule <= 50 mm) AVANT la PAUSE",
              abs(dech - 75) < 1e-6 and all(abs(float(m)) <= 50 for x in l for m in re.findall(r"^G1 E(-?[0-9.]+)", x)), dech)
    check("K2 : Z leve et buse garee avant le dechargement", any("Z au-dessus" in x for x in avant)
          and any("garee" in x for x in avant))
    check("K2 : apres la pause chauffe confirmee M109 S220 puis purge", any(x.startswith("M109 S220") for x in apres)
          and sum(1 for x in apres if "purge nouvelle couleur" in x) == 5, apres[:6])
    em = [100, 100, 150, 150]
    pts = [(float(a), float(b)) for x in apres for a, b in re.findall(r"X(-?[0-9.]+) Y(-?[0-9.]+)", x)][:-1]
    loin = all(x < em[0] - 10 or x > em[2] + 10 or y < em[1] - 10 or y > em[3] + 10 for x, y in pts)
    check("K2 : purge, amorce et essuyage a plus de 10 mm de la piece", loin and pts, pts)
    z_pause = next(z for li, z in PZ.couches(l) if li > ip)
    ret = [x for x in apres if x.startswith("G1 X") and "retour" in x]
    desc = [x for x in apres if "descente verticale" in x]
    check("K2 : retour EN HAUTEUR au point de pause (X100 Y100) puis descente a la Z exacte",
          ret and ret[-1].startswith("G1 X100 Y100") and desc and desc[-1].startswith("G1 Z1"), (ret, desc, z_pause))
    check("K2 : la pause est retrouvee (trouvees) et une seule PAUSE", PZ.trouvees(t) == [r[0]["couche"]]
          and t.count("\nPAUSE") == 1, PZ.trouvees(t))
    ch = CC.lire_changements(t)
    check("K2 : changement relu dans le fichier (pour le bandeau En cours)", ch and ch[0]["de"] == "PLA noir"
          and ch[0]["vers"] == "PLA blanc" and CC.actuel(ch, ch[0]["couche"]) == ch[0], ch)
    f = d / "k2.gcode"
    f.write_text(t, encoding="utf8")
    c = controle.controler(f, "creality_k2se")
    check("K2 : controle de securite OK (volume, pas de M600)", c["ok"] and not c["problemes"], c["problemes"])
    t2, _ = PZ.inserer(t, pz, "PAUSE")
    check("K2 : reinsertion idempotente", t2.count("\nPAUSE") == 1 and t2.count(CC.MARQUE + " couche") == 1)
    tn, rn = PZ.inserer(src, [{**pz[0], "type": "insertion", "message": "Pose la pastille NFC"}], "PAUSE")
    check("K2 : pause pastille NFC = pause + nettoyage, PAS de dechargement", rn[0]["changement_couleur"] is None
          and "dechargement" not in tn and rn[0]["nettoyage"]["fait"])
    gros = FX.gcode_k2(d / "k2g.gcode", couches=8, x_max=215).read_text().replace("G0 X100 Y100", "G0 X5 Y5") \
        .replace("G1 X100 Y150", "G1 X5 Y150").replace("G1 X100 Y100", "G1 X5 Y5")
    tg, rg = PZ.inserer(gros, pz, "PAUSE")
    check("K2 : piece qui couvre le bord de purge -> dechargement mais AUCUNE purge automatique",
          rg[0]["changement_couleur"]["fait"] and rg[0]["changement_couleur"].get("purge") is False
          and "purge nouvelle couleur" not in tg, rg[0]["changement_couleur"])


def test_a1():
    import trimesh
    from atelier.impression import changement_couleur as CC, trancheurs as T
    from atelier.impression.simulateurs import fichiers as FX
    box = trimesh.creation.box([20, 20, 4])
    box.apply_translation([100, 100, 2])
    parts = CC.decouper_hauteur(box, [3.0], [1, 2])
    check("A1 : piece coupee a z 3 en 2 parties fermees (filament 1 en bas, 2 en haut)",
          len(parts) == 2 and [p[1] for p in parts] == [1, 2] and abs(parts[0][0].bounds[1][2] - 3) < 1e-6
          and abs(parts[1][0].bounds[0][2] - 3) < 1e-6 and all(p[0].is_watertight for p in parts))
    d = Path(tempfile.mkdtemp(prefix="shw_couleur_a1_"))
    T.ecrire_3mf([(p, f, f"Jeton ({k})", "Jeton") for k, (p, f) in enumerate(parts)], d / "j.3mf")
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(d / "j.3mf") as z:
        mod, cfg = z.read("3D/3dmodel.model").decode(), z.read("Metadata/model_settings.config").decode()
    ET.fromstring(mod); ET.fromstring(cfg)
    check("A1 : 3MF = UN objet a 2 parties (composants), extrudeurs 1 et 2, une seule entree de build",
          mod.count("<component ") == 2 and mod.count("<item ") == 1 and cfg.count('<part id=') == 2
          and 'key="extruder" value="2"' in cfg, cfg)
    g = FX._gcode_a1(2, "Bambu Lab A1", 150, 220, True, 4)
    ts = CC.outils_gcode(g)
    check("A1 : T<n> relus dans le G-code (T1 a z 0,40)", [x["outil"] for x in ts] == [1] and abs(ts[0]["z"] - 0.4) < 1e-6, ts)
    r = CC.resume_fichier("T0\n; Z_HEIGHT: 0.4\nT1\n", {0: "#151515", 1: "#F4F4F2"})
    check("A1 : recap = 1 changement 1 -> 2 et purge estimee en grammes", r["outils"] == [{"z_mm": 0.4, "de": 1, "vers": 2}]
          and r["purge_g"] > 0.5, r)

    # tranchage simule : le trancheur rend un .gcode.3mf avec / sans le T1 attendu
    def faux(avec_t):
        def cli(exe, modele, r, mats, entree, dossier, timeout):
            return FX.gcode_3mf_a1(Path(dossier) / "piece.gcode.3mf", filaments=2 if avec_t else 1, couches=4)
        return cli
    vrai_cli, vrai_choisir = T._cli_orca, T.choisir
    T.choisir = lambda modele, det=None: {"nom": "orcaslicer", "chemin": "orca.exe", "note": ""}
    try:
        from atelier.impression import reglages as R
        rg = R.borner({**next(iter(R.QUALITES.values()))["reglages_base"]}) if "reglages_base" in next(iter(R.QUALITES.values())) else {"qualite": "standard"}
        rg["qualite"] = rg.get("qualite", "standard")
        T._cli_orca = faux(True)
        res = T.trancher("bambu_a1", rg, [(p, f, "x", "J") for p, f in parts], d / "ok", ["PLA", "PLA"], outils_attendus=[2])
        check("A1 : tranchage accepte, T<n> verifies", res["stats"].get("changements_outil") == 1, res)
        T._cli_orca = faux(False)
        try:
            T.trancher("bambu_a1", rg, [(p, f, "x", "J") for p, f in parts], d / "ko", ["PLA", "PLA"], outils_attendus=[2])
            check("A1 : T<n> manquant -> fichier refuse", False)
        except RuntimeError as e:
            check("A1 : T<n> manquant -> fichier refuse", "absent" in str(e), e)
    finally:
        T._cli_orca, T.choisir = vrai_cli, vrai_choisir

    etat = {"bobines": [{"id": "n", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "imprimante": "a1", "emplacement": "0"},
                        {"id": "b", "nom": "PLA blanc", "matiere": "PLA", "couleur": "#F4F4F2", "imprimante": "a1", "emplacement": "2"},
                        {"id": "r", "nom": "PLA rouge", "matiere": "PLA", "couleur": "#D6332A"}]}
    projet = [{"type": "PLA", "couleur": "#F4F4F2"}, {"type": "PLA", "couleur": "#161616"}]
    corr, pb, lignes = CC.correspondance_declaree(etat, "a1", projet, [0, 1])
    check("A1 : ams_mapping depuis la declaration (blanc -> AMS 3, noir -> AMS 1)", corr == [2, 0] and not pb
          and lignes[0]["texte"].endswith("AMS 3"), (corr, pb, lignes))
    corr, pb, _ = CC.correspondance_declaree(etat, "a1", [{"type": "PLA", "couleur": "#D6332A"}], [0])
    check("A1 : couleur chargee nulle part -> refus clair avec l'emplacement libre a remplir",
          corr == [None] and pb and "nulle part" in pb[0] and "emplacement 2 est libre" in pb[0], pb)


if __name__ == "__main__":
    test_cycle()
    test_k2()
    test_a1()
    ko = [n for n, ok in RES if not ok]
    print(f"\n{len(RES) - len(ko)} OK, {len(ko)} ECHEC")
    sys.exit(1 if ko else 0)
