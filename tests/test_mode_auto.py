"""MODE AUTO : regles de securite (pures) + parcours complet sur un VRAI serveur de test (port 8899, donnees
temporaires, synchro coupee, fil de fond coupe) et une K2 SE SIMULEE : piece mise en file -> tour du mode auto ->
tranchee, preparee, LANCEE sur le simulateur ; bloquee tant que le plateau n'est pas confirme.
Aucune vraie imprimante n'est contactee.   python tests/test_mode_auto.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ICI))

from atelier.impression import auto as A  # noqa: E402

RES = []


def check(nom, ok, det=""):
    RES.append(bool(ok))
    print(("OK    " if ok else "ECHEC ") + nom, det)


# ====================================================================== 1. regles (pures)
T = 1_000_000.0
R = {**A.DEFAUTS, "actif": True, "camera_obligatoire": True}
libre = {"connexion_active": True, "liaison": {"ok": True}, "disponibilite": "libre", "phrase": "Prête"}
h = lambda res, fin, ej=False: {"imprimante": "k2", "resultat": res, "resultat_txt": res, "fin": fin, "ejection": ej}
pv = lambda ts: {"genre": "plateau_vide", "imprimante": "k2", "ts": ts}

check("sans historique : controle manuel", not A.plateau([], [], "k2", T, 12)["ok"])
check("sans historique mais plateau confirme recemment : ok", A.plateau([], [pv(T - 60)], "k2", T, 12)["ok"])
check("terminee + ejectee : ok", A.plateau([h("reussie", T - 600, True)], [], "k2", T, 12)["ok"])
check("terminee sans ejection ni confirmation : bloque", not A.plateau([h("a_noter", T - 600)], [], "k2", T, 12)["ok"])
check("terminee puis plateau confirme : ok", A.plateau([h("a_noter", T - 600)], [pv(T - 300)], "k2", T, 12)["ok"])
check("confirmation AVANT la fin de la derniere : ne compte pas",
      not A.plateau([h("a_noter", T - 300)], [pv(T - 600)], "k2", T, 12)["ok"])
check("annulee : controle manuel", not A.plateau([h("annulee", T - 600, True)], [], "k2", T, 12)["ok"])
check("ratee : controle manuel", not A.plateau([h("ratee", T - 600, True)], [], "k2", T, 12)["ok"])
check("en cours : bloque", not A.plateau([h("en_cours", None)], [], "k2", T, 12)["ok"])
check("inactivite > 12 h (meme ejectee) : controle manuel", not A.plateau([h("reussie", T - 13 * 3600, True)], [], "k2", T, 12)["ok"])
check("inactivite > 12 h mais plateau confirme il y a 1 h : ok",
      A.plateau([h("reussie", T - 13 * 3600, True)], [pv(T - 3600)], "k2", T, 12)["ok"])
check("autre machine ignoree", not A.plateau([{**h("reussie", T - 60, True), "imprimante": "a1"}], [], "k2", T, 12)["ok"])
ok_plat = {"ok": True, "raison": "plateau ok"}
check("toutes conditions : lancer", A.decider(R, libre, True, ok_plat)["lancer"])
check("mode auto coupe : jamais", not A.decider({**R, "actif": False}, libre, True, ok_plat)["lancer"])
check("camera eteinte : bloque", not A.decider(R, libre, False, ok_plat)["lancer"])
check("camera non obligatoire : passe", A.decider({**R, "camera_obligatoire": False}, libre, None, ok_plat)["lancer"])
check("imprimante occupee : bloque", not A.decider(R, {**libre, "disponibilite": "occupee", "phrase": "Impression"}, True, ok_plat)["lancer"])
check("imprimante deconnectee : bloque", not A.decider(R, {**libre, "connexion_active": False}, True, ok_plat)["lancer"])

# ====================================================================== 2. parcours reel (serveur de test + K2 simulee)
from atelier.impression.simulateurs.creality_k2 import SimulateurK2  # noqa: E402
import trimesh  # noqa: E402

PORT = 8899
tmp = Path(tempfile.mkdtemp(prefix="shw_auto_"))
data = tmp / "data"
data.mkdir()
(data / "atelier.json").write_text(json.dumps({
    "bobines": [{"id": "b1", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "restant_g": 700, "prix_kg": 20.0,
                 "temp": [220, 60]}],
    "couts": {"electricite_kwh": 0.25, "puissance_w": 120, "machine_prix": 289, "machine_vie_h": 3000, "buse_eur_h": 0.02},
    "historique": []}), encoding="utf8")
env = {**os.environ, "SHW_PORT": str(PORT), "SHW_DATA": str(data), "SHW_SYNCHRO": "0", "SHW_AUTO_FOND": "0",
       "SHW_IMPRESSION_LOCAL_SEUL": "1"}
srv = subprocess.Popen([sys.executable, "-m", "server.run_server"], cwd=str(ICI), env=env,
                       stdout=open(tmp / "srv.log", "w"), stderr=subprocess.STDOUT)
sim = SimulateurK2(vitesse=50.0).demarrer()


def api(meth, chemin, corps=None, timeout=600):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{chemin}", method=meth,
                                 data=json.dumps(corps).encode() if corps is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


try:
    for _ in range(120):
        try:
            api("GET", "/api/extensions", timeout=2)
            break
        except Exception:
            time.sleep(0.5)
    check("serveur de test demarre, extension auto chargee", "auto_atelier" in api("GET", "/api/extensions")["chargees"])
    k = api("POST", "/api/impression/imprimantes", {"modele": "creality_k2se", "nom": "K2 simulée", "adresse": "127.0.0.1",
                                                     "ports": {"http": sim.port_http, "ws": sim.port_ws}})
    api("POST", f"/api/impression/imprimantes/{k['id']}/connexion", {"active": True})
    api("GET", "/api/file/vue")                               # publie les machines du poste
    c3d = ICI / "sortie" / "c3d"
    c3d.mkdir(parents=True, exist_ok=True)
    fid = os.urandom(6).hex()
    trimesh.creation.box([30, 20, 2]).export(c3d / f"{fid}.stl")
    piece = api("POST", "/api/file/ajouter", {"nom": "Test auto", "objets": [{"fichier": fid, "nom": "plaque", "bobine": "b1"}],
                                              "machine": k["id"], "qualite": "brouillon", "auteur": "test"})
    check("piece mise en file sur la machine voulue", piece.get("machine") == k["id"], piece.get("id"))

    # mode auto COUPE : rien ne part
    api("POST", "/api/auto/cycle", {})
    check("mode auto coupe : rien n'est lance", sim.lancements == [], sim.lancements)

    api("POST", "/api/auto/reglages", {"actif": True, "camera_obligatoire": False, "inactivite_max_h": 12})
    d = api("POST", "/api/auto/cycle", {})
    dec = (d.get("decisions") or {}).get(k["id"]) or {}
    check("mode auto actif, machine neuve sans plateau confirme : BLOQUE (controle manuel)",
          not dec.get("lancer") and sim.lancements == [], dec.get("raisons"))

    api("POST", "/api/auto/plateau_vide", {"imprimante": k["id"]})
    d = api("POST", "/api/auto/cycle", {})
    dec = (d.get("decisions") or {}).get(k["id"]) or {}
    check("plateau confirme : decision LANCER", dec.get("lancer"), dec)
    check("piece tranchee, preparee et LANCEE sur la K2 simulee, sans clic", len(sim.lancements) == 1, sim.lancements)
    v = api("GET", "/api/file/vue")
    check("piece passee « lancee » dans la file", any(p.get("prise", {}).get("etat") == "lancee" for p in v.get("en_cours") or []))
    jr = api("GET", "/api/impression/journal?n=50")
    check("decision journalisee (genre auto)", any(e.get("genre") == "auto" and "AUTOMATIQUEMENT" in str(e.get("message")) for e in jr))

    # 2e piece : la machine vient d'imprimer, plateau pas encore confirme ni ejecte -> bloque
    piece2 = api("POST", "/api/file/ajouter", {"nom": "Test auto 2", "objets": [{"fichier": fid, "nom": "plaque", "bobine": "b1"}],
                                               "machine": k["id"], "qualite": "brouillon"})
    time.sleep(1)
    api("POST", "/api/auto/cycle", {})
    check("2e piece pendant / apres la 1re, sans plateau confirme : pas de 2e lancement", len(sim.lancements) == 1, len(sim.lancements))
    api("POST", "/api/auto/reglages", {"actif": False})
finally:
    sim.arreter() if hasattr(sim, "arreter") else None
    srv.terminate()
    try:
        srv.wait(10)
    except Exception:
        srv.kill()

n = sum(RES)
print(f"\n{n}/{len(RES)} OK")
if n != len(RES):
    print("journal du serveur :", tmp / "srv.log")
sys.exit(0 if n == len(RES) else 1)
