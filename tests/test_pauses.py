"""Tests des PAUSES PROGRAMMEES (atelier/impression/pauses.py) : pastille NFC noyee, changement de filament.

    python tests/test_pauses.py            tout
    python tests/test_pauses.py gcode      insertion dans les G-code Cura (saut de buse), Orca, Bambu ; archive .gcode.3mf
    python tests/test_pauses.py objets     pauses d'une piece, matrices, regroupement, grille des couches
    python tests/test_pauses.py cura       vrai CuraEngine (saute s'il est absent) : carte NFC, 3 qualites
    python tests/test_pauses.py api        routes Imprimer... et Envoyer en impression (K2 SIMULEE, jamais contactee)

Rien ne parle a une imprimante. Les definitions Cura vont dans un dossier temporaire (pas data/cura_defs) ; les donnees
de l'API dans SHW_DATA temporaire ; les fichiers crees dans sortie/ sont supprimes ; data/atelier.json est compare.
"""
from __future__ import annotations

import os as _os
_os.environ["SHW_OUTILS"] = "Z:/sans_orca"     # ce fichier verifie la grille de CuraEngine (Orca : test_orca_k2.py)
_os.environ.pop("SHW_ORCASLICER", None)
import hashlib
import json
import os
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


def _cura(n=10, hop=0.4, h=0.2):
    """G-code facon CuraEngine K2 SE : apres ;LAYER:n, la buse remonte de `hop` (saut de buse) avant de redescendre."""
    l = ["G90", "M83", "START_PRINT EXTRUDER_TEMP=220 BED_TEMP=60"]
    for k in range(n):
        z = h * (k + 1)
        l += [f";LAYER:{k}", f"G0 X10 Y10 Z{z + hop:.2f}", "G0 X20 Y20", f"G0 Z{z:.2f}", "G1 X30 Y20 E0.5",
              "G1 X30 Y30 E0.5", "G1 X20 Y30 E0.5"]
    return "\n".join(l + ["END_PRINT"])


def _orca(n=10):
    l = ["G90", "M83"]
    for k in range(n):
        z = 0.2 * (k + 1)
        l += [";LAYER_CHANGE", f";Z:{z:.1f}", ";HEIGHT:0.2", f"G1 Z{z + 0.4:.2f}", "G1 X5 Y5", f"G1 Z{z:.2f}",
              "G1 X9 Y9 E0.3", "G2 X12 Y9 I1.5 J0 E0.2"]
    return "\n".join(l)


def P(z, t="insertion", pieces=("Carte",), log=None):
    return {"z_mm": z, "type": t, "objet": "pastille", "message": "Pose la pastille {test} [x]", "pieces": list(pieces),
            "logement": log}


# ------------------------------------------------------------------ G-code
def test_gcode():
    from atelier.impression import pauses as PZ
    L = _cura().splitlines()
    zs = [round(z, 3) for _, z in PZ.couches(L)]
    check("Cura : hauteur des couches = 1er depot (le saut de buse +0,4 est ignore)", zs[:4] == [0.2, 0.4, 0.6, 0.8], zs[:4])
    t, r = PZ.inserer(_cura(), [P(1.2)])
    l = t.splitlines()
    i = l.index("PAUSE")
    cs = PZ.couches(l)
    avant, apres = [z for li, z in cs if li < i][-1], [z for li, z in cs if li > i][0]
    check("Cura : PAUSE apres la couche z 1,2 (haut du logement), avant z 1,4", (round(avant, 2), round(apres, 2)) == (1.2, 1.4),
          (avant, apres))
    fin = next(k for k in range(i, len(l)) if l[k].startswith(";ATELIER-3D NETTOYAGE fin"))
    check("Cura : rapport couche 7, M400 puis PAUSE, nettoyage de buse, puis ;LAYER:6", r[0]["couche"] == 7
          and l[i - 1] == "M400" and l[i + 1].startswith(";ATELIER-3D NETTOYAGE debut") and l[fin + 1] == ";LAYER:6"
          and r[0]["nettoyage"]["fait"], r)
    check("message sans { ni [ (le controle G-code les prendrait pour des variables)",
          all("{" not in x and "[" not in x for x in l if x.startswith(";ATELIER-3D")))
    t2, r2 = PZ.inserer(_cura(), [P(1.2), P(1.2, pieces=("Porte-clé",)), P(1.8, "couleur")])
    check("2 pieces a la meme hauteur : 1 seule pause, les 2 pieces nommees ; + 1 changement de filament",
          t2.count("\nPAUSE") == 2 and r2[0]["pieces"] == ["Carte", "Porte-clé"] and [x["couche"] for x in r2] == [7, 10], r2)
    check("trouvees() relit les 2 pauses, sans faux positif sur la couche suivante", PZ.trouvees(t2) == [7, 10], PZ.trouvees(t2))
    t3, r3 = PZ.inserer(t, [P(1.2)])
    check("reinsertion : la pause deja presente n'est pas doublee", t3.count("\nPAUSE") == 1 and r3[0]["deja_mise_par_le_trancheur"])
    try:
        PZ.inserer(_cura(), [P(5.0)])
        check("pause au-dessus de la piece : refusee", False)
    except ValueError as e:
        check("pause au-dessus de la piece : refusee", "aucune couche" in str(e))
    to, ro = PZ.inserer(_orca(), [P(1.2)], "PAUSE")
    check("Orca (;LAYER_CHANGE / ;Z:, arcs G2) : pause avant la couche 7", ro[0]["couche"] == 7 and PZ.trouvees(to) == [7], ro)
    from atelier.impression.simulateurs import fichiers as FX
    d = Path(tempfile.mkdtemp(prefix="shw_pauses_"))
    try:
        f = FX.gcode_3mf_a1(d / "piece.gcode.3mf", couches=8)
        with zipfile.ZipFile(f) as z:              # une vraie archive Bambu porte l'empreinte md5 du plateau
            ent = {n: z.read(n) for n in z.namelist()}
        ent["Metadata/plate_1.gcode.md5"] = hashlib.md5(ent["Metadata/plate_1.gcode"]).hexdigest().upper().encode()
        with zipfile.ZipFile(f, "w") as z:
            for n, x in ent.items():
                z.writestr(n, x)
        ra = PZ.inserer_fichier(f, [P(0.8)], "M400 U1")
        with zipfile.ZipFile(f) as z:
            g, md5 = z.read("Metadata/plate_1.gcode"), z.read("Metadata/plate_1.gcode.md5").decode()
        check("Bambu .gcode.3mf : M400 U1 avant la couche 5 (; Z_HEIGHT: 1.0), md5 recalcule",
              ra[0]["couche"] == 5 and g.decode().count("M400 U1") == 1 and md5 == hashlib.md5(g).hexdigest().upper(), ra)
        from atelier.impression import controle
        c = controle.controler(f, "bambu_a1")
        check("controle A1 : fichier accepte, pause comptee et consigne affichee",
              not c["problemes"] and c["resume"]["pauses"] == 1 and any("couche 5" in a for a in c["avertissements"]), c)
        k2 = d / "k2.gcode"
        k2.write_text(PZ.inserer(FX.gcode_k2(d / "k2_0.gcode", couches=6).read_text(), [P(0.4)])[0], encoding="utf8")
        c2 = controle.controler(k2, "creality_k2se")
        check("controle K2 : accepte, 1 pause, consigne « Pause avant la couche 3 »",
              c2["ok"] and c2["resume"]["pauses"] == 1 and any(a.startswith("Pause avant la couche 3") for a in c2["avertissements"]), c2)
        from atelier.impression import trancheurs as T
        import trimesh
        T.ecrire_3mf([(trimesh.creation.box([5, 5, 5]), 1, 'Tom & Jerry <pro> "x"')], d / "n.3mf")
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(d / "n.3mf") as z:
            ET.fromstring(z.read("3D/3dmodel.model"))
            ok = ET.fromstring(z.read("Metadata/model_settings.config")).find(".//metadata").get("value") == 'Tom & Jerry <pro> "x"'
        check("ecrire_3mf : un nom avec & < \" donne un XML valide", ok)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ pieces
def test_objets():
    import numpy as np
    from atelier.impression import pauses as PZ
    from atelier.produits import cartes_nfc as cn
    imp = cn.infos({"objet": "carte", "epaisseur": 1.8})["impression"]
    ps = PZ.de_l_objet(imp)
    check("carte NFC : 1 pause d'insertion a z 1,2 avec son logement", len(ps) == 1 and ps[0]["z_mm"] == 1.2
          and ps[0]["logement"]["epaisseur"] == 0.35, ps)
    h2 = cn.infos({"objet": "carte", "epaisseur": 1.8, "couleurs": "hauteur"})["impression"]
    check("carte bicolore « hauteur » : pastille + changement de filament", sorted(p["type"] for p in PZ.de_l_objet(h2))
          == ["couleur", "insertion"])
    vieux = {"remarques": "À plat. PAUSE à z = 1,20 mm pour poser la pastille NFC."}
    check("objet cree avant la cle « pauses » : pause retrouvee dans la remarque", [p["z_mm"] for p in PZ.de_l_objet(vieux)] == [1.2])
    check("aucune pause : liste vide", PZ.de_l_objet({"couche_mm": 0.2}) == [] and PZ.de_l_objet(None) == [])
    rz = lambda a: np.array([[np.cos(a), -np.sin(a), 0, 30], [np.sin(a), np.cos(a), 0, 40], [0, 0, 1, 0], [0, 0, 0, 1]])
    col = lambda M: list(np.asarray(M).T.ravel())                          # three.js : colonne-majeure
    retourne = np.diag([1.0, -1.0, -1.0, 1.0])
    check("matrice : deplacement + rotation Z permis", PZ.axe_z_conserve(col(rz(1.0))) and PZ.axe_z_conserve(None))
    check("matrice : piece retournee, basculee ou a l'echelle refusee", not PZ.axe_z_conserve(col(retourne))
          and not PZ.axe_z_conserve(col(np.diag([1.5, 1.5, 1.5, 1]))) and not PZ.axe_z_conserve(col(np.diag([1, 1, 2.0, 1]))))
    try:
        PZ.placer(ps, "Carte", col(retourne), 0.0)
        check("placer : piece retournee -> message clair", False)
    except ValueError as e:
        check("placer : piece retournee -> message clair", "retourné" in str(e))
    pl = PZ.placer(ps, "Carte", col(rz(0.5)), 0.0)
    g = PZ.regrouper(pl + PZ.placer(ps, "Carte 2", None, 0.0))
    check("2 cartes : 1 pause pour les 2, 2 logements a verifier", len(g) == 1 and g[0]["pieces"] == ["Carte", "Carte 2"]
          and len(g[0]["logements"]) == 2, g)
    attendu = {(0.2, 0.2): True, (0.28, 0.28): False, (0.2, 0.12): False, (0.24, 0.24): True}
    for (h0, h), ok in attendu.items():
        plan, pbs = PZ.planifier(g, h0, h)
        check(f"grille {h0}/{h} : logement {'assez' if ok else 'trop peu'} profond pour 0,35 mm", (not pbs) == ok, pbs)
    check("Standard : pause avant la couche 7", PZ.planifier(g, 0.2, 0.2)[0][0]["couche"] == 7)
    imp12 = cn.infos({"objet": "carte", "epaisseur": 1.8, "couche": 0.12})["impression"]
    p12 = PZ.regrouper(PZ.placer(PZ.de_l_objet(imp12), "Carte", None, 0.0))
    check("carte regeneree en couches de 0,12 : compatible avec la qualite Fine (1re couche 0,2)", not PZ.planifier(p12, 0.2, 0.12)[1])


def _logement_dans_gcode(lignes, nfc, logement):
    """Depots par couche dans le disque du logement (rayon - 1 mm) : aucun aux couches creuses, et au moins un juste
    au-dessus (le plafond). Le centre est rapporte au milieu de la 1re couche (la piece est centree par le trancheur)."""
    import math
    from atelier.impression import pauses as PZ
    cs = PZ.couches(lignes)
    depots = {}                                         # z de couche -> [segments deposes (x0, y0, x1, y1)]
    z_c, x, y = None, 0.0, 0.0
    marques = {i: z for i, z in cs}
    for i, s in enumerate(lignes):
        if i in marques:
            z_c = marques[i]
            continue
        if not s.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
            continue
        mots = {w[0]: w[1:] for w in s.split(";")[0].split()[1:] if w}
        x1, y1 = float(mots.get("X", x)), float(mots.get("Y", y))
        if z_c is not None and s.startswith("G1 ") and "E" in mots and float(mots["E"]) > 0 and (x1, y1) != (x, y):
            depots.setdefault(round(z_c, 3), []).append((x, y, x1, y1))
        x, y = x1, y1
    premiere = [p for sgm in depots[min(depots)] for p in (sgm[:2], sgm[2:])]
    cx0 = (min(p[0] for p in premiere) + max(p[0] for p in premiere)) / 2
    cy0 = (min(p[1] for p in premiere) + max(p[1] for p in premiere)) / 2
    cx, cy = cx0 + nfc["centre"][0], cy0 + nfc["centre"][1]
    rayon = nfc["logement_mm"][0] / 2 - 1.0

    def distance(sgm):                                  # du centre du logement au segment
        x0, y0, x1, y1 = sgm
        dx, dy = x1 - x0, y1 - y0
        t = max(0.0, min(1.0, ((cx - x0) * dx + (cy - y0) * dy) / (dx * dx + dy * dy)))
        return math.hypot(x0 + t * dx - cx, y0 + t * dy - cy)
    dedans = lambda z: sum(distance(sgm) < rayon for sgm in depots.get(round(z, 3), []))
    creuses = [z for z in depots if logement[0] < z <= logement[1] + 1e-6]
    dessus = [z for z in depots if z > logement[1] + 1e-6]
    return bool(creuses) and all(dedans(z) == 0 for z in creuses), bool(dessus) and dedans(min(dessus)) > 0


# ------------------------------------------------------------------ vrai CuraEngine
def test_cura():
    from atelier.noyau import slicer
    if not slicer.ENGINE.exists():
        print("SAUTE  CuraEngine absent de ce poste")
        return
    from atelier.impression import pauses as PZ
    from atelier.produits import cartes_nfc as cn
    tmp = Path(tempfile.mkdtemp(prefix="shw_pauses_cura_"))
    defs = slicer.DEFS
    try:
        (tmp / "defs").mkdir()
        slicer.DEFS = tmp / "defs"                                         # jamais data/cura_defs du depot
        m = cn.generer({"objet": "carte", "epaisseur": 1.8})[0]
        ps = PZ.regrouper(PZ.placer(PZ.de_l_objet(m.metadata["infos"]["impression"]), "Carte NFC", None, 0.0))
        stl = tmp / "carte.stl"
        m.export(stl)
        for q in ("rapide", "normal", "art"):
            s = slicer.QUALITES[q]["s"]
            plan, pbs = PZ.planifier(ps, s["layer_height_0"], s["layer_height"])
            if pbs:
                check(f"Cura {q} : grille refusee avant tranchage (logement trop peu profond)", "Standard" in pbs[0])
                continue
            st = slicer.trancher_plat(stl, tmp / f"{q}.gcode", q, pause_z=ps)
            l = (tmp / f"{q}.gcode").read_text(encoding="utf8").splitlines()
            i = l.index("PAUSE")
            cs = PZ.couches(l)
            avant = [z for li, z in cs if li < i][-1]
            apres = [z for li, z in cs if li > i]
            log = ps[0]["logements"][0]
            r = PZ.logement_imprime(log, s["layer_height_0"], s["layer_height"])
            check(f"Cura {q} : PAUSE juste apres le haut du logement imprime (z {avant:.2f}), la buse repart au-dessus de "
                  f"la pastille", abs(avant - r[1]) < 1e-3 and apres and apres[0] - s["layer_height"] >= r[0] + 0.35 - 1e-3
                  and st["securite"]["ok"] and st["pauses"][0]["couche"] == plan[0]["couche"], (avant, r, st.get("pauses")))
            vides, pleins = _logement_dans_gcode(l, m.metadata["infos"]["nfc"], r)
            check(f"Cura {q} : aucun depot de matiere DANS le logement aux couches de la pastille, mais bien au-dessus",
                  vides and pleins, (vides, pleins))
    finally:
        slicer.DEFS = defs
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ routes
def test_api():
    from atelier.noyau import slicer
    tmp = Path(tempfile.mkdtemp(prefix="shw_pauses_api_"))
    data = tmp / "data"
    data.mkdir()
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    (data / "atelier.json").write_text(json.dumps({
        "bobines": [{"id": "b1", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "restant_g": 700, "prix_kg": 20.0,
                     "temp": [220, 60]}],
        "couts": {"electricite_kwh": 0.25, "puissance_w": 120, "machine_prix": 289, "machine_vie_h": 3000, "buse_eur_h": 0.02},
        "historique": []}), encoding="utf8")
    os.environ.update({"SHW_DATA": str(data), "SHW_SYNCHRO": "0", "SHW_KOMPRESSOR_AUTO": "0"})
    defs = slicer.DEFS
    (tmp / "defs").mkdir()
    slicer.DEFS = tmp / "defs"
    from fastapi.testclient import TestClient
    import server.app as sa
    c = TestClient(sa.app)
    crees, jobs = [], []
    try:
        ext = c.get("/api/extensions").json()
        check("extensions imprimer_pieces + cartes_nfc chargees", {"imprimer_pieces", "cartes_nfc"} <= set(ext["chargees"]), ext)
        p = {"objet": "carte", "epaisseur": 1.8}
        g = c.post("/api/c3d/generer", json={"nom": "carte_nfc", "params": p}).json()
        crees += [o["fichier"] for o in g["objets"]]
        imp = c.post("/api/cartes_nfc/infos", json={"params": p}).json()["impression"]
        obj = {"fichier": g["objets"][0]["fichier"], "nom": "Carte NFC", "bobine": "b1", "impression": imp, "lot": "x", "role": "corps"}
        k = c.post("/api/impression/imprimantes", json={"modele": "creality_k2se", "nom": "K2 simulée", "adresse": "127.0.0.1",
                                                         "ports": {"http": 1, "ws": 2}}).json()     # connexion coupee : jamais contactee
        a = c.post("/api/imprimer/analyser", json={"objets": [obj], "imprimante": k["id"]}).json()
        q = a["qualites"]
        check("Imprimer... analyse : la pause de la carte est annoncee", len(a.get("pauses", [])) == 1 and a["pauses"][0]["z_mm"] == 1.2, a.get("pauses"))
        check("Imprimer... : Standard pause avant la couche 7 ; Brouillon refuse (logement 0,28 < 0,35)",
              q["standard"]["pauses"][0]["couche"] == 7 and not q["standard"]["pause_problemes"] and q["brouillon"]["pause_problemes"])
        check("Imprimer... : indices du generateur appliques (aucun support dans le logement)",
              all(x["reglages"]["supports"] == "aucun" for x in q.values()), [x["reglages"]["supports"] for x in q.values()])
        if not slicer.ENGINE.exists():
            print("SAUTE  tranchage : CuraEngine absent de ce poste")
            return

        def attendre(j):
            for _ in range(900):
                r = c.get(f"/api/job/{j}").json()
                if r["etat"] in ("termine", "erreur"):
                    return r
                time.sleep(0.3)
            return r
        r = attendre(c.post("/api/imprimer/trancher", json={"objets": [obj], "imprimante": k["id"], "qualite": "standard"}).json()["job"])
        res = r.get("resultat") or {}
        jobs.append(res.get("job"))
        check("Imprimer... tranche en Standard avec la pause avant la couche 7", r["etat"] == "termine"
              and [x["couche"] for x in res["stats"]["pauses"]] == [7], r.get("log"))
        meta = json.loads((sa.JOBS_DIR / res["job"] / (res["fichier"] + ".meta.json")).read_text(encoding="utf8"))
        check("meta.json garde la pause (consigne au lancement)", meta["pauses"][0]["couche"] == 7)
        rb = attendre(c.post("/api/imprimer/trancher", json={"objets": [obj], "imprimante": k["id"], "qualite": "brouillon"}).json()["job"])
        jobs.append(((rb.get("resultat") or {}).get("job")))
        check("Imprimer... en Brouillon : refuse avec l'explication", rb["etat"] == "erreur" and "Standard" in (rb.get("log") or [""])[-1],
              (rb.get("log") or [""])[-1])
        # carte NFC envoyee avec ses reglages (gen) : regeneree sur la grille de CHAQUE qualite -> Vitrine imprimable
        objg = {**obj, "gen": {"nom": "carte_nfc", "params": {**p, "couche": 0.2}}}
        ag = c.post("/api/imprimer/analyser", json={"objets": [objg], "imprimante": k["id"]}).json()["qualites"]
        check("carte NFC regenerable : les 4 qualites acceptees (Vitrine, Fine, Standard, Brouillon)",
              all(not x["pause_problemes"] for x in ag.values()) and ag["vitrine"].get("regeneree"),
              {kk: x["pause_problemes"] for kk, x in ag.items()})
        rv = attendre(c.post("/api/imprimer/trancher", json={"objets": [objg], "imprimante": k["id"], "qualite": "vitrine"}).json()["job"])
        resv = rv.get("resultat") or {}
        jobs.append(resv.get("job"))
        check("carte NFC tranchee en Vitrine (0,08) : regeneree, pause posee la ou prevue", rv["etat"] == "termine"
              and any("régénérée" in l for l in rv.get("log", [])) and len((resv.get("stats") or {}).get("pauses") or []) == 1
              and [x["couche"] for x in resv["stats"]["pauses"]] == [x["couche"] for x in ag["vitrine"]["pauses"]],
              (rv.get("log") or [""])[-2:])
        retourne = [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 0, 0, 0, 3, 1]
        rr = c.post("/api/imprimer/analyser", json={"objets": [{**obj, "matrice": retourne}], "imprimante": k["id"]})
        check("Imprimer... : carte retournee dans la scene -> refus clair", rr.status_code == 400 and "retourné" in rr.json()["detail"])
        # ancien chemin : bouton « Envoyer en impression » -> onglet Imprimer -> Trancher
        r2 = attendre(c.post("/api/c3d/imprimer", json={"outil": "imprimer", "objets": [obj, {**obj, "role": "details"}]}).json()["job"])
        jobs.append(r2["resultat"]["job"])
        pl = r2["resultat"]["plateaux"][0]
        check("Envoyer en impression : le plateau porte la pause (le decor du meme lot ne la double pas)",
              len(pl["pauses"]) == 1 and pl["pauses"][0]["z_mm"] == 1.2, pl.get("pauses"))
        r3 = attendre(c.post("/api/trancher", json={"job": r2["resultat"]["job"], "plateau": pl["id"], "qualite": "normal", "bobine": "b1"}).json()["job"])
        check("onglet Imprimer, Trancher (normal) : pause avant la couche 7, controle de securite OK",
              r3["etat"] == "termine" and [x["couche"] for x in r3["resultat"]["pauses"]] == [7] and r3["resultat"]["securite"]["ok"],
              r3.get("log"))
    finally:
        slicer.DEFS = defs
        for f in crees:
            for ext_ in (".stl", ".ply"):
                (ICI / "sortie" / "c3d" / f"{f}{ext_}").unlink(missing_ok=True)
        for j in jobs:
            if j:
                shutil.rmtree(sa.JOBS_DIR / j, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
        if avant is not None:
            check("data/atelier.json du depot inchange", vrai.read_bytes() == avant)


PARTIES = {"gcode": test_gcode, "objets": test_objets, "cura": test_cura, "api": test_api}


def main(args):
    for nom in (args or list(PARTIES)):
        print(f"--- {nom}")
        PARTIES[nom]()
    ko = [n for n, ok in RES if not ok]
    print(f"\n{len(RES) - len(ko)} OK, {len(ko)} ECHEC")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
