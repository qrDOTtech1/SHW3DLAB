"""Tests du carnet d'entretien (atelier/impression/entretien.py + server/ext/entretien.py).
Aucune imprimante n'est contactee : journal et suivi sont fabriques dans un dossier d'essai.

    python tests/test_entretien.py
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"
ESSAIS = ICI / "sortie" / "_chantier_entretien"
if ESSAIS.exists():
    shutil.rmtree(ESSAIS)
ESSAIS.mkdir(parents=True)

from atelier.impression import entretien as E
from atelier.impression.journal import Journal

OK = 0


def ok(c, m):
    global OK
    assert c, m
    OK += 1
    print("ok  ", m)


K2 = {"id": "k2", "nom": "K2 SE", "modele": "creality_k2se"}
A1 = {"id": "a1", "nom": "A1 de Hugo", "modele": "bambu_a1"}


def test_carnet():
    ids = [t["id"] for t in E.CARNET]
    ok(len(ids) == len(set(ids)), "identifiants de taches uniques")
    for t in E.CARNET:
        ok(t["intervalle"] and all(k in ("heures", "impressions", "jours") and v > 0 for k, v in t["intervalle"].items()),
           f"{t['id']} : intervalle valide")
        ok(t["materiel"] and len(t["etapes"]) >= 3 and t["sources"] and t["intro"] and t["conclusion"], f"{t['id']} : fiche complete")
        ok(all(s["url"].startswith("https://") for s in t["sources"]), f"{t['id']} : sources citees")
    meca = [t for t in E.CARNET if t["id"] in ("graissage_k2", "graissage_a1", "courroies", "serrages", "ventilateurs", "ptfe")]
    ok(all(any("débranche" in e or "Éteins" in e for e in t["etapes"]) for t in meca), "mecanique : couper l'alimentation")
    ok({t["id"] for t in E.taches("k2")} >= {"graissage_k2", "plateau"} and "graissage_a1" not in {t["id"] for t in E.taches("k2")}, "taches K2")
    ok("graissage_a1" in {t["id"] for t in E.taches("a1")}, "taches A1")
    ok(E.famille(A1) == "a1" and E.famille(K2) == "k2", "famille par modele")
    # le rappel historique du recapitulatif reste intact
    ok(callable(E.rappels) and E.TACHES["commun"], "rappels() historique conserve")


def test_compteurs_et_statut():
    j = Journal(ESSAIS / "impression_journal.json")
    for _ in range(12):
        j.ecrire("lancement", K2, fichier="x.gcode")
    j.ecrire("lancement", A1, fichier="y.gcode")
    now = time.time()
    suivi = {"en_cours": {"e": {"id": "e", "imprimante": "k2", "statut": "en_cours", "debut": now - 1800, "progression": 50,
                                "besoins": [{"grammes": 100}]}},
             "fini": [{"id": "f", "imprimante": "k2", "statut": "terminee", "debut": now - 7200, "fin": now - 3600,
                       "besoins": [{"grammes": 298}], "facteur": 1.0}]}
    c = E.compteurs(j, suivi, "k2", 0, now)
    ok(c["impressions"] == 12, f"12 impressions K2 ({c['impressions']})")
    ok(abs(c["heures"] - 1.5) < 0.01, f"1,5 h ({c['heures']})")
    ok(abs(c["grammes"] - 348) < 0.5 and 115 < c["metres"] < 118, f"grammes/metres ({c})")
    car = E.Carnet(ESSAIS, j)
    st = car.etat(K2, suivi, now)
    pl = next(t for t in st["taches"] if t["id"] == "plateau")
    ok(pl["statut"] == "du" and pl["a_signaler"] and st["dues"] >= 1, "plateau du apres 12 impressions")
    car.plus_tard(K2, "plateau", now)
    pl = next(t for t in car.etat(K2, suivi, now)["taches"] if t["id"] == "plateau")
    ok(pl["statut"] == "du" and not pl["a_signaler"] and pl["reporte_jusqu"], "plus tard : rappel masque")
    pl = next(t for t in car.etat(K2, suivi, now + 4 * 86400)["taches"] if t["id"] == "plateau")
    ok(pl["a_signaler"], "plus tard : le rappel revient apres 3 jours")
    car.fait(K2, "plateau", now + 1)
    pl = next(t for t in car.etat(K2, suivi, now + 2)["taches"] if t["id"] == "plateau")
    ok(pl["statut"] == "ok" and pl["depuis"]["impressions"] == 0, "fait : compteur remis a zero")
    ok(any(e.get("genre") == "entretien" and e.get("action") == "fait" for e in j.lire(50)), "fait : journalise")
    try:
        car.fait(K2, "graissage_a1")
        ok(False, "tache A1 refusee sur K2")
    except ValueError:
        ok(True, "tache A1 refusee sur K2")
    sa = car.etat(A1, {}, now)
    ok(sa["compteurs"]["impressions"] == 1 and sa["dues"] == 0, "A1 : 1 impression, rien de du")
    ok(json.loads((ESSAIS / "entretien_machines.json").read_text(encoding="utf8"))["k2"]["plateau"]["fait"], "carnet persiste")


def test_routes():
    data = ESSAIS / "data"
    data.mkdir()
    os.environ["SHW_DATA"] = str(data)
    os.environ["SHW_SYNCHRO"] = "0"
    from fastapi.testclient import TestClient
    from server import app as A
    cl = TestClient(A.app)
    ok("entretien" in cl.get("/api/extensions").json()["chargees"], "extension chargee")
    r = cl.get("/api/entretien/carnet")
    ok(r.status_code == 200 and len(r.json()["taches"]) == len(E.CARNET), "GET carnet")
    imp = cl.post("/api/impression/imprimantes", json={"modele": "bambu_a1", "nom": "A1 test", "adresse": "127.0.0.1"})
    ok(imp.status_code == 200, f"imprimante de test ajoutee ({imp.status_code})")
    iid = imp.json()["id"]
    m = cl.get("/api/entretien/etat").json()["machines"]
    ok(any(x["imprimante"] == iid and x["famille"] == "a1" for x in m), "GET etat")
    r = cl.post(f"/api/entretien/{iid}/plateau/fait")
    ok(r.status_code == 200 and r.json()["imprimante"] == iid, "POST fait")
    ok(cl.post(f"/api/entretien/{iid}/plateau/oups").status_code == 400, "action inconnue refusee")
    ok(cl.post(f"/api/entretien/{iid}/graissage_k2/fait").status_code == 400, "tache d'un autre modele refusee")
    ok(cl.post("/api/entretien/inconnue/plateau/fait").status_code == 404, "imprimante inconnue")
    ok(cl.get("/api/entretien/etat", headers={"host": "evil.example"}).status_code == 403, "route locale seulement")


if __name__ == "__main__":
    test_carnet()
    test_compteurs_et_statut()
    test_routes()
    print(f"\n{OK} verifications OK")
