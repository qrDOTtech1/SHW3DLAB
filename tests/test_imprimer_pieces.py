"""Tests du chantier « clic droit Imprimer... » : mesure de la piece, 4 qualites, reglages auto bornes, modele appris
(donnees synthetiques), collecte multi-postes, profils officiels, trancheurs, et routes /api/imprimer/* jusqu'au
lancement sur le SIMULATEUR K2 SE (jamais une vraie imprimante) puis retour en un clic.

    python tests/test_imprimer_pieces.py            # tout
    python tests/test_imprimer_pieces.py unites     # sans serveur

Garde-fous : SHW_IMPRESSION_LOCAL_SEUL=1 + socket.create_connection enveloppe (adresse non locale = echec du test) ;
donnees dans un dossier temporaire (SHW_DATA), synchro coupee (SHW_SYNCHRO=0) ; le vrai data/atelier.json est compare
octet par octet a la fin.
"""
import json
import os
import random
import socket
import sys
import tempfile
import time
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"
os.environ["SHW_SYNCHRO"] = "0"
_origine = socket.create_connection


def _gardee(adresse, *a, **kw):
    if adresse[0] not in ("127.0.0.1", "localhost", "::1"):
        raise AssertionError(f"un test a tente de joindre {adresse} : interdit")
    return _origine(adresse, *a, **kw)


socket.create_connection = _gardee

import numpy as np  # noqa: E402
import trimesh  # noqa: E402

from atelier.impression import collecte as C, modele_reglages as MR, profils_officiels as PO  # noqa: E402
from atelier.impression import reglages as R, trancheurs as T  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="shw_imprimer_"))


def piece_cube():
    return trimesh.creation.box([30, 30, 20])


def piece_champignon():          # tige fine + grand chapeau en surplomb
    t = trimesh.creation.cylinder(radius=3, height=30)
    t.apply_translation([0, 0, 15])
    c = trimesh.creation.cylinder(radius=20, height=4)
    c.apply_translation([0, 0, 32])
    return trimesh.util.concatenate([t, c])


def piece_lame():                # paroi de 0.6 mm
    return trimesh.creation.box([40, 0.6, 15])


def unites():
    # ---- mesure
    tc = R.mesurer(piece_cube())
    assert tc["dimensions_mm"] == [30, 30, 20] and abs(tc["volume_cm3"] - 18) < 0.1
    assert tc["surplombs_cm2"] == 0 and tc["surface_plateau_cm2"] == 9.0 and tc["contact_pct"] == 100
    assert 19.5 < tc["epaisseur_min_mm"] <= 20.01, tc
    tm = R.mesurer(piece_champignon())
    assert tm["surplombs_cm2"] > 5 and tm["contact_pct"] < 20, tm
    tl = R.mesurer(piece_lame())
    assert tl["epaisseur_min_mm"] < 0.7, tl
    print("   mesure : cube, champignon (surplombs %.1f cm², contact %.0f %%), lame %.2f mm"
          % (tm["surplombs_cm2"], tm["contact_pct"], tl["epaisseur_min_mm"]))

    # ---- 5 qualites, regles
    q = R.quatre_qualites(tc)
    assert list(q) == ["brouillon", "standard", "fine", "boutique", "vitrine"]
    assert [q[k]["reglages"]["couche_mm"] for k in q] == [0.28, 0.20, 0.12, 0.12, 0.08]
    t = [q[k]["estimation"]["temps_s"] for k in q]
    assert t == sorted(t) and t[0] < t[-1], f"temps croissants attendus : {t}"
    assert all(q[k]["estimation"]["grammes"] > 0 and q[k]["estimation"]["cout_eur"] > 0 and q[k]["points_forts"] for k in q)
    assert q["standard"]["reglages"]["supports"] == "aucun"
    rm, raisons = R.adapter(tm, "standard")
    assert rm["supports"] == "arbre" and rm["bordure_mm"] >= 5 and any("surplomb" in x for x in raisons)
    rl, _ = R.adapter(tl, "standard")
    assert rl["vitesse_facteur"] <= 0.7 and rl["premiere_couche_lente"]
    rmeca, _ = R.adapter(tc, "standard", fonction="mecanique")
    assert rmeca["parois"] >= 4 and rmeca["remplissage_pct"] >= 40
    ri, ri_r = R.adapter(tc, "fine", indices={"parois": 5, "lissage_dessus": True, "supports": False, "remarques": "jeton"})
    assert ri["parois"] == 5 and ri["lissage"] and ri["supports"] == "aucun" and any("jeton" in x for x in ri_r)
    # bornes : rien ne sort, meme avec des indices extremes
    rx, _ = R.adapter(tc, "brouillon", indices={"parois": 40, "remplissage_pct": 400, "bordure_mm": 99}, fonction="mecanique")
    assert rx["parois"] == 6 and rx["remplissage_pct"] == 100 and rx["bordure_mm"] == 10
    for f in (R.vers_cura(rm), R.vers_orca(rm)):
        assert f
    assert R.vers_cura(rm)["support_enable"] is True and R.vers_orca(rm)["enable_support"] == "1"
    print("   5 qualites 0.28/0.20/0.12/0.12/0.08, temps", [round(x / 60) for x in t], "min ; regles + bornes OK")

    # ---- modele appris (donnees synthetiques) : verite cachee = supports indispensables au-dela de 3 cm² de surplomb,
    # parois >= 3 donnent une meilleure note ; temps reel = 1.3 x estimation
    rnd = random.Random(4)
    imps = []
    for i in range(160):
        tr = dict(tc)
        tr["surplombs_cm2"] = rnd.uniform(0, 10)
        r = R.borner({**R.adapter(tr, "standard")[0], "supports": rnd.choice(["aucun", "arbre"]),
                      "parois": rnd.randint(2, 5)})
        ok = not (tr["surplombs_cm2"] > 3 and r["supports"] == "aucun")
        e = R.estimer(tr, r)
        imps.append({"modele": "creality_k2se", "traits": tr, "reglages": r, "estimation": e,
                     "retour": {"reussie": ok, "note": (4 + (r["parois"] >= 3)) if ok else 1,
                                "temps_reel_s": int(e["temps_s"] * 1.3)}})
    m0 = MR.Modele("creality_k2se").entrainer(imps[:MR.SEUIL - 1])
    assert not m0.actif and "règles seules" in m0.raison
    assert MR.Modele("bambu_a1").entrainer(imps).actif is False, "par machine : rien pour l'A1"
    m = MR.Modele("creality_k2se").entrainer(imps)
    assert m.actif and m.n == 160
    tr = dict(tc, surplombs_cm2=8.0)
    base = dict(R.adapter(tr, "standard")[0], supports="aucun", parois=2)
    assert m.predire(tr, base)["p_reussite"] < 0.3
    ch = m.choisir(tr, base)
    assert ch["explores"] == 400 and ch["reglages"]["supports"] != "aucun" and ch["p_reussite"] > 0.8, ch
    assert ch["reglages"]["parois"] >= 3, "la note apprise pousse vers 3 parois et plus"
    for c in m.candidats(base):
        assert c == R.borner(c) and c["couche_mm"] == base["couche_mm"], "candidat hors bornes"
    assert 1.15 < m.correction_temps(tr, ch["reglages"]) < 1.45
    q2 = R.quatre_qualites(tr, modele=m)
    assert all(v["source"] == "modele" for v in q2.values())
    print(f"   modele ({MR.MOTEUR}) : inactif sous {MR.SEUIL}, actif a 160, corrige supports "
          f"(p {m.predire(tr, base)['p_reussite']:.2f} -> {ch['p_reussite']:.2f}), temps x{m.correction_temps(tr, ch['reglages']):.2f}")

    # ---- collecte : un fichier par poste, fusion a la lecture, retour
    dos = TMP / "bases" / "reglages_impression"
    appels = []
    a = C.Collecte(dos, "posteA", apres_ecriture=lambda: appels.append(1))
    b = C.Collecte(dos, "posteB")
    e1 = a.enregistrer(modele="creality_k2se", imprimante="k2", qualite="fine", reglages=rm, traits=tm, estimation={})
    b.enregistrer(modele="bambu_a1", imprimante="a1", qualite="standard", reglages=rm, traits=tm, estimation={})
    assert sorted(p.name for p in dos.glob("*.json")) == ["posteA.json", "posteB.json"] and appels == [1]
    assert len(a.tout()) == 2 and len(a.en_attente()) == 1
    a.retour(e1["id"], False, "decollement", 2, 3600)
    assert a.avec_retour()[0]["retour"] == {**a.avec_retour()[0]["retour"], "reussie": False, "raison": "decollement",
                                            "note": 2, "temps_reel_s": 3600}
    for mauvais in (dict(raison="inconnue"), dict(note=9)):
        try:
            a.retour(e1["id"], False, **mauvais)
            raise AssertionError("retour invalide accepte")
        except ValueError:
            pass
    assert json.loads((dos / "posteA.json").read_text(encoding="utf8"))["date"] > 0, "cle date pour la synchro"
    print("   collecte : 1 fichier par poste, fusion, retour en un clic, validation")

    # ---- trancheurs, 3MF multi-objets, profils
    det = T.detecter()
    assert T.choisir("bambu_a1", {**det, "bambu_studio": {"utilisable": False}, "orcaslicer": {"utilisable": False}})["nom"] == "orcaslicer"   # absent -> 3DLAB installe Orca, jamais "impossible"
    k = T.choisir("creality_k2se", {**det, "orcaslicer": {"utilisable": False}, "creality_print": {"utilisable": False}})
    assert k["nom"] == "orcaslicer"   # K2 : toujours Orca, jamais CuraEngine
    f3 = T.ecrire_3mf([(piece_cube(), 1, "a"), (piece_lame(), 2, "b")], TMP / "x.3mf")
    import zipfile
    with zipfile.ZipFile(f3) as z:
        assert 'value="2"' in z.read("Metadata/model_settings.config").decode()
    assert len(trimesh.load(f3, force="scene").geometry) == 2
    off = PO.qualites_officielles()
    assert off["bambu_a1"]["vitrine"]["layer_height"] == 0.08 and off["bambu_a1"]["brouillon"]["layer_height"] == 0.28
    faux = {}

    def recuperer(url):
        faux[url] = 1
        assert url.startswith("https://raw.githubusercontent.com/")
        return json.dumps({"name": url.rsplit("/", 1)[-1], "layer_height": "0.2"}).encode()
    vieux = PO.CACHE
    PO.CACHE = TMP / "cache_profils"
    try:
        rap = PO.telecharger(recuperer=recuperer)
        assert not rap["erreurs"] and len(rap["fichiers"]) == len(faux) >= 12
        assert PO.profil("bambu_a1", "standard")["layer_height"] == "0.2"
    finally:
        PO.CACHE = vieux
    try:
        PO._http("https://exemple.invalid/x")
        raise AssertionError("hote non GitHub accepte")
    except ValueError:
        pass
    print(f"   trancheurs detectes : {', '.join(n for n, v in det.items() if v['utilisable']) or 'aucun'} ; 3MF 2 objets / 2 filaments ; "
          f"profils : {len(faux)} fichiers (telechargement simule), valeurs officielles versionnees")


def routes():
    from atelier.impression.simulateurs.creality_k2 import SimulateurK2
    data = TMP / "data"
    data.mkdir()
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    (data / "atelier.json").write_text(json.dumps({
        "bobines": [{"id": "b1", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "restant_g": 700, "prix_kg": 20.0,
                     "temp": [220, 60]},
                    {"id": "b2", "nom": "PLA blanc", "matiere": "PLA", "couleur": "#eeeeee", "restant_g": 300, "prix_kg": 22.0}],
        "couts": {"electricite_kwh": 0.25, "puissance_w": 120, "machine_prix": 289, "machine_vie_h": 3000, "buse_eur_h": 0.02},
        "historique": []}), encoding="utf8")
    os.environ["SHW_DATA"] = str(data)
    from fastapi.testclient import TestClient
    import server.app as appli
    c = TestClient(appli.app)
    ext = c.get("/api/extensions").json()
    assert "imprimer_pieces" in ext["chargees"], ext
    sim = SimulateurK2(vitesse=50.0).demarrer()
    try:
        info = c.get("/api/imprimer/infos").json()
        assert list(info["qualites"]) == ["brouillon", "standard", "fine", "boutique", "vitrine"]
        # pieces Creation 3D (fichiers c3d)
        c3d = ICI / "sortie" / "c3d"
        c3d.mkdir(parents=True, exist_ok=True)
        ids = []
        for m in (piece_cube(), piece_champignon()):
            fid = os.urandom(6).hex()
            m.export(c3d / f"{fid}.stl")
            ids.append(fid)
        objs = [{"fichier": ids[0], "nom": "cube", "bobine": "b1"}]
        # seule l'imprimante heritee (adresse de la K2 de Steven) : connexion coupee, jamais contactee
        a = c.post("/api/imprimer/analyser", json={"objets": objs}).json()
        assert [x["etat"]["disponibilite"] for x in a["machines"]] == ["connexion coupée"] and len(a["qualites"]) == 5
        mach = lambda a: next(x for x in a["machines"] if x["imprimante"]["id"] == k["id"])
        k = c.post("/api/impression/imprimantes", json={"modele": "creality_k2se", "nom": "K2 simulée", "adresse": "127.0.0.1",
                                                         "ports": {"http": sim.port_http, "ws": sim.port_ws}}).json()
        a = c.post("/api/imprimer/analyser", json={"objets": objs}).json()
        assert mach(a)["etat"]["disponibilite"] == "connexion coupée"
        assert sim.connexions_http == 0, "connexion coupee : le simulateur n'est jamais contacte"
        assert [x["nom"] for x in a["stock"]] == ["PLA noir", "PLA blanc"]
        # bicolore sur K2 (sans changeur) : incompatible
        a2 = c.post("/api/imprimer/analyser", json={"objets": objs + [{"fichier": ids[1], "nom": "champi", "bobine": "b2"}]}).json()
        assert a2["couleurs"] == 2 and not mach(a2)["compatible"] and "AMS" in mach(a2)["raisons"][0]
        # couleurs EMPILEES par hauteur (carte noire + decor blanc pose dessus) sur K2 : compatible, changement MANUEL
        base_id, deco_id = os.urandom(6).hex(), os.urandom(6).hex()
        b_ = trimesh.creation.box([40, 30, 2.0]); b_.apply_translation([0, 0, 1.0]); b_.export(c3d / f"{base_id}.stl")
        d_ = trimesh.creation.box([20, 10, 0.6]); d_.apply_translation([0, 0, 2.3]); d_.export(c3d / f"{deco_id}.stl")
        emp_objs = [{"fichier": base_id, "nom": "carte", "bobine": "b1"}, {"fichier": deco_id, "nom": "decor", "bobine": "b2"}]
        a4 = c.post("/api/imprimer/analyser", json={"objets": emp_objs}).json()
        assert a4["couleurs"] == 2 and mach(a4)["compatible"], mach(a4)
        assert any("MANUEL" in w for w in mach(a4)["avertissements"]), mach(a4)
        assert any(p_["type"] == "couleur" and abs(p_["z_mm"] - 2.0) < 0.05 for p_ in a4["pauses"]), a4["pauses"]
        EMPILE = emp_objs
        # decor avec une partie INCRUSTEE (gravure remplie) + une partie en RELIEF : version sans AMS automatique
        inc_id = os.urandom(6).hex()
        i1 = trimesh.creation.box([8, 8, 0.4]); i1.apply_translation([-12, 0, 1.8])      # incruste (1,6 -> 2,0)
        i2 = trimesh.creation.box([10, 6, 0.6]); i2.apply_translation([10, 0, 2.3])      # relief (2,0 -> 2,6)
        trimesh.util.concatenate([i1, i2]).export(c3d / f"{inc_id}.stl")
        inc_objs = [{"fichier": base_id, "nom": "carte", "bobine": "b1"}, {"fichier": inc_id, "nom": "decor", "bobine": "b2"}]
        a5 = c.post("/api/imprimer/analyser", json={"objets": inc_objs}).json()
        assert mach(a5)["compatible"], mach(a5)
        assert any("incrust" in w for w in mach(a5)["avertissements"]), mach(a5)
        INCRUSTE = inc_objs
        # pieces ETALEES dans la scene (plus larges que le plateau) : rangement automatique, assemblages gardes
        I_ = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]; T_ = I_[:12] + [250, 0, 0, 1]
        loin = [{"fichier": base_id, "nom": "carte A", "bobine": "b1", "matrice": I_}, {"fichier": deco_id, "nom": "decor A", "bobine": "b2", "matrice": I_},
                {"fichier": base_id, "nom": "carte B", "bobine": "b1", "matrice": T_}, {"fichier": deco_id, "nom": "decor B", "bobine": "b2", "matrice": T_}]
        a6 = c.post("/api/imprimer/analyser", json={"objets": loin}).json()
        assert a6.get("rangement") and "rangée" in a6["rangement"] and mach(a6)["compatible"], (a6.get("rangement"), mach(a6))
        assert max(a6["traits"]["dimensions_mm"][:2]) < 214, a6["traits"]
        # trop grand
        big = os.urandom(6).hex()
        trimesh.creation.box([300, 20, 20]).export(c3d / f"{big}.stl")
        a3 = c.post("/api/imprimer/analyser", json={"objets": [{"fichier": big}]}).json()
        assert not mach(a3)["compatible"] and "trop grand" in mach(a3)["raisons"][0]
        c.post(f"/api/impression/imprimantes/{k['id']}/connexion", json={"active": True})
        a = c.post("/api/imprimer/analyser", json={"objets": objs, "imprimante": k["id"]}).json()
        assert mach(a)["disponible"] and a["machines"][0]["imprimante"]["id"] == k["id"], "la disponible en tete"
        print("   analyse : 4 qualites, stock, compatibilite (bicolore sans AMS, volume), etat lu seulement si active")

        # tranchage (CuraEngine si present) -> preparer -> lancer sur le SIMULATEUR -> collecte -> retour
        from atelier.noyau import slicer
        if not slicer.ENGINE.exists():
            print("   SAUTE tranchage : CuraEngine absent de ce poste")
            return
        j = c.post("/api/imprimer/trancher", json={"objets": objs, "imprimante": k["id"], "qualite": "brouillon"}).json()["job"]
        for _ in range(600):
            r = c.get(f"/api/job/{j}").json()
            if r["etat"] in ("termine", "erreur"):
                break
            time.sleep(0.3)
        assert r["etat"] == "termine", r.get("log")
        res = r["resultat"]
        assert res["trancheur"] in ("curaengine", "orcaslicer") and res["stats"].get("temps_s"), res
        assert res["reglages"]["couche_mm"] == 0.28
        # onglet Impression : qualite + reglages du fichier et demande d'origine pour « Retrancher en <qualite> »
        so = c.get("/api/imprimer/source", params={"job": res["job"], "fichier": res["fichier"]}).json()
        assert so["qualite"] == "brouillon" and so["reglages"]["couche_mm"] == 0.28 and so["retranchable"], so
        assert len(so["demande"]["objets"]) == len(objs) and "qualite" not in so["demande"] and so["imprimante"] == k["id"], so
        assert c.get("/api/imprimer/source", params={"job": res["job"], "fichier": "absent.gcode"}).status_code == 404
        print("   OK source du fichier : qualite, reglages, demande d'origine (retrancher)")
        # tranchage des couleurs empilees : un seul filament + un changement de couleur manuel guide dans le G-code
        je = c.post("/api/imprimer/trancher", json={"objets": EMPILE, "imprimante": k["id"], "qualite": "standard"}).json()["job"]
        for _ in range(600):
            re_ = c.get(f"/api/job/{je}").json()
            if re_["etat"] in ("termine", "erreur"):
                break
            time.sleep(0.3)
        assert re_["etat"] == "termine", re_.get("log")
        assert any("MANUEL" in l_ for l_ in re_["log"]), re_["log"]
        g_ = (ICI / "sortie" / "jobs" / re_["resultat"]["job"] / re_["resultat"]["fichier"]).read_text(encoding="utf8", errors="ignore")
        assert sum(1 for l_ in g_.splitlines() if l_.strip() == "PAUSE") >= 1, "pause de changement de couleur absente"
        print("   couleurs empilees sur K2 : compatible, 1 filament, changement manuel guide dans le G-code")
        ji = c.post("/api/imprimer/trancher", json={"objets": INCRUSTE, "imprimante": k["id"], "qualite": "standard"}).json()["job"]
        for _ in range(600):
            ri_ = c.get(f"/api/job/{ji}").json()
            if ri_["etat"] in ("termine", "erreur"):
                break
            time.sleep(0.3)
        assert ri_["etat"] == "termine", ri_.get("log")
        assert any("Adaptation sans AMS" in l_ for l_ in ri_["log"]) and any("MANUEL" in l_ for l_ in ri_["log"]), ri_["log"]
        print("   decor incruste + relief sur K2 : incrustation en gravure creuse, relief en couleur 2 (changement manuel)")
        p = c.post("/api/impression/preparer", json={"imprimante": k["id"], "job": res["job"], "fichier": res["fichier"]}).json()
        assert p["ok"], p["problemes"]
        l = c.post("/api/impression/lancer", json={"jeton": p["jeton"], "plateau_vide": True}).json()
        for _ in range(100):
            if c.get(f"/api/impression/envois/{l['envoi']}").json()["etape"] in ("termine", "erreur"):
                break
            time.sleep(0.1)
        assert c.get(f"/api/impression/envois/{l['envoi']}").json()["etape"] == "termine"
        rt = c.get("/api/imprimer/retours").json()
        assert len(rt["a_noter"]) == 1 and rt["a_noter"][0]["qualite"] == "brouillon" and rt["a_noter"][0]["traits"]
        x = c.post("/api/imprimer/retour", json={"id": rt["a_noter"][0]["id"], "reussie": True, "note": 5, "temps_reel_min": 12}).json()
        assert x["retour"]["temps_reel_s"] == 720
        assert c.get("/api/imprimer/retours").json()["par_machine"]["creality_k2se"]["reussies"] == 1
        assert (data / "bases" / "reglages_impression").exists()
        # galerie : fichier deja tranche
        cp = c.post("/api/imprimer/compatibles", json={"fichiers": [{"job": res["job"], "fichier": res["fichier"]}]}).json()
        assert mach(cp)["compatible"], cp
        print(f"   tranche ({res['trancheur']}, {res['stats']['temps_s']} s), prepare, lance sur le simulateur, "
              "collecte + retour 5/5, galerie compatible")
    finally:
        sim.arreter()
        if avant is not None:
            assert vrai.read_bytes() == avant, "le vrai data/atelier.json a change !"


if __name__ == "__main__":
    quoi = sys.argv[1] if len(sys.argv) > 1 else "tout"
    unites()
    if quoi == "tout":
        routes()
    print("OK test_imprimer_pieces")
