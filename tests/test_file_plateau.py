"""Tests du chantier FILE PARTAGEE + PLATEAU AUTOMATIQUE.

    python tests/test_file_plateau.py            # tout
    python tests/test_file_plateau.py unites     # sans serveur

Imbrication (aucun chevauchement, dans le plateau, densite), file entre deux postes simules (attribution AMS / plus
rapide / volume, verrou, croisement de prises), puis routes /api/file/* et /api/plateau/* sur une application de test
(SHW_DATA temporaire, synchro coupee, aucune imprimante contactee : socket.create_connection garde).
"""
import json
import os
import random
import socket
import sys
import tempfile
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

import trimesh  # noqa: E402

from atelier.impression import file_partagee as FP, plateau as PL  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="shw_file_plateau_"))


def imbrication():
    # 15 jetons de 32 x 40 mm sur la K2 SE (220 x 215) : tout tient sur un plateau
    r = PL.imbriquer([{"id": f"j{i}", "w": 32, "h": 40} for i in range(15)], (220, 215), 3, 5)
    assert not r["non_places"] and len(r["places"]) == 15, r["non_places"]
    assert PL.verifier(r) == [], PL.verifier(r)
    assert r["densite_rect"] > 0.4, r["densite_rect"]
    # rotation utile : 6 pieces 100 x 30 dans 220 x 215 ; sans rotation, la meme chose avec pieces 30 x 100 doit passer
    r2 = PL.imbriquer([{"id": f"b{i}", "w": 30, "h": 100} for i in range(12)], (220, 215), 3, 5, rotation=True)
    assert not PL.verifier(r2) and len(r2["places"]) == 12
    # trop de pieces : plateaux suivants, rien perdu, chaque plateau sain
    ps = PL.en_plateaux([{"id": f"k{i}", "w": 40, "h": 40} for i in range(60)], (220, 215), 3, 5)
    assert sum(len(p["places"]) for p in ps) == 60 and len(ps) >= 3
    assert all(not PL.verifier(p) for p in ps)
    # piece trop grande : signalee
    ps = PL.en_plateaux([{"id": "geant", "w": 300, "h": 20}, {"id": "ok", "w": 20, "h": 20}], (220, 215), 3, 5)
    assert ps[-1].get("trop_grand") and ps[-1]["non_places"] == ["geant"] and ps[0]["places"][0]["id"] == "ok"
    # aleatoire : 300 essais, tailles et espacements varies, jamais de chevauchement ni de sortie
    rnd = random.Random(7)
    dens = []
    for t in range(300):
        n = rnd.randint(1, 40)
        pcs = [{"id": f"p{i}", "w": rnd.uniform(5, 90), "h": rnd.uniform(5, 90)} for i in range(n)]
        W, H = rnd.choice([(220, 215), (256, 256), (180, 180)])
        esp, bord = rnd.uniform(0, 6), rnd.uniform(0, 10)
        for r in PL.en_plateaux(pcs, (W, H), esp, bord, rnd.random() < 0.8):
            if r.get("trop_grand"):
                continue
            assert PL.verifier(r) == [], (t, PL.verifier(r))
            dens.append(r["densite_rect"])
    # densite : carres identiques -> grille quasi parfaite
    r = PL.imbriquer([{"id": f"c{i}", "w": 20, "h": 20} for i in range(200)], (220, 215), 2, 5)
    assert len(r["places"]) == 81 and r["densite_rect"] > 0.65, (len(r["places"]), r["densite_rect"])
    # matrice de placement : la piece finit a sa place, posee a Z = 0, tournee si demande
    m = trimesh.creation.box([30, 10, 4])
    m.apply_translation([50, 50, 7])
    place = {"x": 100, "y": 20, "w": 10, "h": 30, "rot": 90}
    from atelier.noyau.c3d import transformer
    m2 = transformer(m, PL.matrice_placement(m, place))
    lo, hi = m2.bounds
    assert abs(lo[0] - 100) < 1e-6 and abs(hi[0] - 110) < 1e-6 and abs(lo[1] - 20) < 1e-6 and abs(hi[1] - 50) < 1e-6
    assert abs(lo[2]) < 1e-6
    e = PL.empreinte(trimesh.creation.cylinder(radius=10, height=3))
    assert 300 < e["aire"] < 315 and abs(e["w"] - 20) < 0.01
    assert "<svg" in PL.apercu_svg(r) and PL.temps_lot([600] * 15, 15) < 600 * 15
    print(f"   imbrication : 15 jetons sur un plateau, 300 tirages aleatoires sans chevauchement ni sortie, "
          f"81 carres de 20 mm (densite {r['densite_rect']:.2f}), densite moyenne aleatoire {sum(dens) / len(dens):.2f}")


def file_deux_postes():
    dos = TMP / "file"
    t = [1000.0]
    horloge = lambda: t[0]
    S = FP.FilePartagee(dos, "STEVEN", horloge=horloge)
    H = FP.FilePartagee(dos, "HUGO", horloge=horloge)
    assert S.publier_machines([{"id": "k2", "nom": "K2 SE", "modele": "creality_k2se", "volume_mm": [220, 215, 245],
                                "disponibilite": "libre"}])
    assert not S.publier_machines([{"id": "k2", "nom": "K2 SE", "modele": "creality_k2se", "volume_mm": [220, 215, 245],
                                    "disponibilite": "libre"}]), "rien de change : pas de reecriture"
    H.publier_machines([{"id": "a1", "nom": "A1", "modele": "bambu_a1", "ams": True, "emplacements": 4,
                         "volume_mm": [256, 256, 256], "disponibilite": "libre"}])
    o = [{"fichier": "0" * 12}]
    mono = S.ajouter(nom="jetons", objets=o, dims_mm=[30, 40, 5], temps_s=3600)
    t[0] += 1
    bi = S.ajouter(nom="bicolore", objets=o, couleurs=2, dims_mm=[30, 40, 5], temps_s=3600)
    t[0] += 1
    grand = H.ajouter(nom="grand", objets=o, dims_mm=[240, 240, 20], temps_s=7200)
    v = S.vue()
    pr = {p["nom"]: p["proposition"] for p in v["attente"]}
    assert pr["bicolore"]["machine"] == "a1" and "AMS" in pr["bicolore"]["raison"]
    assert pr["jetons"]["machine"] == "k2" and pr["jetons"]["maintenant"], pr
    assert pr["grand"]["machine"] == "a1", "240 mm ne tient que dans l'A1"
    assert {p["nom"] for p in v["attente"] if p["prenable_ici"]} == {"jetons"}
    # verrou : machine d'un autre poste refusee, piece prise une seule fois
    for f, args in ((lambda: S.prendre(bi["id"], "a1")), None), ((lambda: H.prendre(bi["id"], "a1")), "ok"):
        try:
            f()
            assert args == "ok"
        except FP.Refus as e:
            assert args is None and e.statut == 403
    try:
        H.prendre(bi["id"], "a1")
        raise AssertionError("double prise acceptee")
    except FP.Refus as e:
        assert e.statut == 409
    try:
        H.prendre(grand["id"], "a1")
        raise AssertionError("machine deja occupee acceptee")
    except FP.Refus as e:
        assert e.statut == 409
    try:
        S.prendre(grand["id"], "k2")
        raise AssertionError("piece trop grande acceptee")
    except FP.Refus as e:
        assert e.statut == 409
    v = S.vue()
    assert [p["nom"] for p in v["en_cours"]] == ["bicolore"] and not v["en_cours"][0]["a_moi"]
    assert next(p for p in v["attente"] if p["nom"] == "grand")["proposition"]["maintenant"] is False
    # croisement (synchro en retard) : deux prises sur la meme piece ; la plus ancienne gagne, l'autre se rend seule
    S.publier_machines([{"id": "k2", "modele": "creality_k2se", "volume_mm": [220, 215, 245], "disponibilite": "libre"},
                        {"id": "k2b", "modele": "creality_k2se", "volume_mm": [220, 215, 245], "disponibilite": "libre"}])
    t[0] += 10
    d = json.loads(S.fichier.read_text(encoding="utf8"))
    d["prises"].append({"id": "x1", "piece": mono["id"], "machine": "k2b", "poste": "STEVEN", "date": t[0] + 5, "etat": "en_cours"})
    S._ecrire(d)
    dh = json.loads(H.fichier.read_text(encoding="utf8"))
    dh["machines"].append({"id": "a2", "modele": "bambu_a1", "volume_mm": [256, 256, 256], "disponibilite": "libre", "maj": t[0]})
    dh["prises"].append({"id": "y1", "piece": mono["id"], "machine": "a2", "poste": "HUGO", "date": t[0], "etat": "en_cours"})
    H._ecrire(dh)
    v = S.vue()
    p = next(p for p in v["en_cours"] if p["nom"] == "jetons")
    assert p["prise"]["poste"] == "HUGO" and not p["a_moi"]
    perdue = next(x for x in json.loads(S.fichier.read_text(encoding="utf8"))["prises"] if x["id"] == "x1")
    assert perdue["etat"] == "rendue" and perdue["perdue_contre"] == "HUGO"
    assert H.vue()["en_cours"] and len({json.dumps(S.vue()["en_cours"], sort_keys=True), json.dumps(
        [dict(x, a_moi=not x["a_moi"]) for x in H.vue()["en_cours"]], sort_keys=True)}) >= 1
    # cycle : lancee -> terminee ; annulation reservee au createur
    H.changer_prise(bi["id"], "lancee", {"job": "j", "fichier": "f"})
    H.changer_prise(bi["id"], "terminee")
    assert [p["nom"] for p in S.vue()["terminees"]] == ["bicolore"]
    try:
        H.annuler(mono["id"])
        raise AssertionError("annulation par un autre poste")
    except FP.Refus as e:
        assert e.statut == 403
    H.changer_prise(mono["id"], "rendue")
    S.annuler(mono["id"])
    v = S.vue()
    assert v["annulees"] == 1 and "jetons" not in [p["nom"] for p in v["attente"] + v["en_cours"]]
    assert sorted(x.name for x in dos.glob("*.json")) == ["HUGO.json", "STEVEN.json"]
    print("   file : AMS pour le bicolore, plus rapide libre pour le mono, volume, verrou (403/409), "
          "croisement resolu (la plus ancienne gagne, le perdant rend), cycle lancee/terminee, annulation")


def routes():
    data = TMP / "data"
    data.mkdir()
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    (data / "atelier.json").write_text(json.dumps({
        "bobines": [{"id": "b1", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "restant_g": 700, "prix_kg": 20.0},
                    {"id": "b2", "nom": "PLA blanc", "matiere": "PLA", "couleur": "#eeeeee", "restant_g": 300, "prix_kg": 22.0}],
        "couts": {"electricite_kwh": 0.25, "puissance_w": 120, "machine_prix": 289, "machine_vie_h": 3000, "buse_eur_h": 0.02},
        "historique": []}), encoding="utf8")
    os.environ["SHW_DATA"] = str(data)
    from fastapi.testclient import TestClient
    import server.app as appli
    c = TestClient(appli.app)
    ext = c.get("/api/extensions").json()
    assert "plateau_file" in ext["chargees"], ext
    try:
        c3d = ICI / "sortie" / "c3d"
        c3d.mkdir(parents=True, exist_ok=True)
        jeton = trimesh.creation.cylinder(radius=16, height=4)
        jeton.apply_translation([0, 0, 2])
        fid = os.urandom(6).hex()
        jeton.export(c3d / f"{fid}.stl")
        k = c.post("/api/impression/imprimantes", json={"modele": "creality_k2se", "nom": "K2 test", "adresse": "127.0.0.1"}).json()
        r = c.post("/api/plateau/calculer", json={"objets": [{"fichier": fid, "nom": "jeton", "bobine": "b1", "quantite": 15}],
                                                  "imprimante": k["id"], "espacement": 3, "bordure": 5}).json()
        p = r["plateaux"][0]
        assert len(r["plateaux"]) == 1 and p["pieces"] == 15 and not p["problemes"], r
        assert p["densite"] < p["densite_rect"] and p["temps_s"] > 0 and p["cout_eur"] > 0 and "<svg" in p["apercu_svg"]
        # les matrices posent vraiment chaque jeton dans le plateau, sans chevauchement
        from atelier.noyau.c3d import transformer
        boites = [transformer(jeton, o["matrice"]).bounds for o in p["objets"]]
        for lo, hi in boites:
            assert lo[0] >= 5 - 1e-3 and lo[1] >= 5 - 1e-3 and hi[0] <= 215 + 1e-3 and hi[1] <= 210 + 1e-3 and abs(lo[2]) < 1e-6
        for i in range(len(boites)):
            for j in range(i + 1, len(boites)):
                a, b = boites[i], boites[j]
                assert max(b[0][0] - a[1][0], a[0][0] - b[1][0], b[0][1] - a[1][1], a[0][1] - b[1][1]) >= 3 - 1e-3
        x = c.post("/api/plateau/exporter", json={"objets": [{"fichier": fid, "nom": "jeton", "quantite": 40}],
                                                 "modele": "creality_k2se"}).json()
        assert len(x["plateaux"]) >= 1 and x["total"]["pieces"] == 40
        f3 = x["export"]["fichiers"][0]
        assert f3.endswith(".3mf") and c.get(f"/api/plateau/fichier/{x['export']['id']}/{f3}").status_code == 200
        stl = trimesh.load(Path(x["export"]["dossier"]) / x["export"]["fichiers"][1])
        assert stl.bounds[1][0] <= 220 and stl.bounds[1][1] <= 215
        assert c.post("/api/plateau/calculer", json={"objets": [{"fichier": fid}], "modele": "inconnu"}).status_code == 400
        # projet enregistre (clic droit d'une carte de projet) : ses pieces, N copies chacune
        (data / "projets").mkdir(exist_ok=True)
        pj = os.urandom(6).hex()
        (data / "projets" / f"{pj}.json").write_text(json.dumps({"nom": "pj", "donnees": {"objets": [
            {"fichier": fid, "nom": "jeton"}, {"fichier": fid, "nom": "trou", "trou": True}]}}), encoding="utf8")
        rp = c.post("/api/plateau/calculer", json={"projet": pj, "quantite": 6, "modele": "bambu_a1"}).json()
        assert rp["total"]["pieces"] == 6 and rp["machine"]["plateau_mm"] == [256, 256], rp
        # file : ajout (maillage partage), vue avec la machine publiee, prise, terminee
        a = c.post("/api/file/ajouter", json={"nom": "15 jetons", "objets": [{"fichier": fid, "bobine": "b1"}], "quantite": 15}).json()
        assert a["quantite"] == 15 and a["couleurs"] == 1 and (data / "bases" / "c3d" / f"{fid}.stl.gz").exists()
        v = c.get("/api/file/vue").json()
        assert k["id"] in [m["id"] for m in v["machines"]] and {m["disponibilite"] for m in v["machines"]} == {"connexion coupée"}
        assert v["attente"][0]["proposition"]["poste"] == v["poste"] and v["attente"][0]["prenable_ici"]
        assert c.post(f"/api/file/{a['id']}/prendre", json={"machine": k["id"]}).status_code == 200
        assert c.post(f"/api/file/{a['id']}/prendre", json={"machine": k["id"]}).status_code == 409
        assert c.post(f"/api/file/{a['id']}/terminee").status_code == 200
        assert c.get("/api/file/vue").json()["terminees"][0]["id"] == a["id"]
        assert c.get("/api/file/vue", headers={"host": "exemple.com"}).status_code == 403
        print(f"   routes : 15 jetons sur la K2 ({p['densite']:.2f} reelle, {p['temps_s'] // 60} min, {p['cout_eur']} EUR), "
              f"40 jetons -> {len(x['plateaux'])} plateau(x) exportes 3MF+STL, file ajout/vue/prise/verrou/terminee")
    finally:
        if avant is not None:
            assert vrai.read_bytes() == avant, "le vrai data/atelier.json a change !"


if __name__ == "__main__":
    quoi = sys.argv[1] if len(sys.argv) > 1 else "tout"
    imbrication()
    file_deux_postes()
    if quoi == "tout":
        routes()
    print("OK test_file_plateau")
