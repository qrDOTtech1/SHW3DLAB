"""Tests du chantier PRIX/BOUTIQUE + BOBINES + PHOTO DE FIN.

    atelier/rentabilite/piece.py      prix d'une carte de galerie (moteur Rentabilite), fiche boutique
    atelier/impression/bobines.py     bobines par le poids (machine, emplacement AMS), verification, decompte, rachat
    atelier/impression/suivi.py       suivi d'une impression lancee, fin constatee, photo de fin
    pilotes bambu / creality_k2       photo() en lecture seule, contre les SIMULATEURS uniquement
    server/ext/suivi_atelier.py       routes, de bout en bout sur une copie des donnees (SHW_DATA)

Aucune imprimante reelle : SHW_IMPRESSION_LOCAL_SEUL=1 et toute connexion hors 127.0.0.1 fait echouer le test.

    python tests/test_suivi_atelier.py
"""
import copy
import json
import os
import shutil
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"
ESSAIS = ICI / "sortie" / "_chantier_suivi"
if ESSAIS.exists():
    shutil.rmtree(ESSAIS)                   # dossier d'essai de CE test uniquement
ESSAIS.mkdir(parents=True)
HORS_BOUCLE = []
_origine = socket.create_connection


def _gardee(adresse, *a, **kw):
    if adresse[0] not in ("127.0.0.1", "localhost", "::1"):
        HORS_BOUCLE.append(adresse)
        raise AssertionError(f"connexion hors boucle locale : {adresse}")
    return _origine(adresse, *a, **kw)


socket.create_connection = _gardee

from atelier.impression import bobines as B, pilotes  # noqa: E402
from atelier.impression.pilotes import reseau  # noqa: E402
from atelier.impression.pilotes.base import ErreurPilote  # noqa: E402
from atelier.impression.simulateurs import fichiers  # noqa: E402
from atelier.impression.simulateurs.bambu import SimulateurBambu  # noqa: E402
from atelier.impression.simulateurs.creality_k2 import SimulateurK2  # noqa: E402
from atelier.impression.suivi import Suivi  # noqa: E402
from atelier.rentabilite import boutique, candidats as mcand, journal, modele, piece  # noqa: E402

T = datetime(2026, 12, 9, 12, 0)
COUTS = {"electricite_kwh": 0.25, "puissance_w": 120, "machine_prix": 300.0, "machine_vie_h": 3000, "buse_eur_h": 0.02,
         "marge_cible_pct": 40, "main_oeuvre_h": 0, "emballage": 0.5, "etsy_annonce": 0.18, "etsy_transaction_pct": 6.5,
         "etsy_paiement_pct": 4, "etsy_paiement_fixe": 0.3}
CODE = "CODE-A1-SUIVI-7"
OK = 0


def ok(cond, msg):
    global OK
    assert cond, msg
    OK += 1


def attendre(cond, delai=10.0):
    fin = time.time() + delai
    while time.time() < fin:
        if cond():
            return True
        time.sleep(0.05)
    return bool(cond())


def etat_base():
    return {"couts": copy.deepcopy(COUTS), "historique": [],
            "bobines": [{"id": "b1", "nom": "PLA orange", "matiere": "PLA", "couleur": "#ff6410", "restant_g": 700,
                         "initial_g": 1000, "prix_kg": 20.0},
                        {"id": "b2", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "restant_g": 120,
                         "initial_g": 1000, "prix_kg": 22.0},
                        {"id": "b3", "nom": "PETG bleu", "matiere": "PETG", "couleur": "#2060c0", "restant_g": 900,
                         "initial_g": 1000, "prix_kg": 25.0}],
            "imprimantes": [{"id": "a1", "nom": "A1 de Hugo", "modele": "bambu_a1", "ams": True, "prix_achat": 400.0,
                             "puissance_w": 90.0},
                            {"id": "k2", "nom": "K2 SE", "modele": "creality_k2se", "prix_achat": 289.0, "puissance_w": 120.0}]}


MESURE = {"origine": "tranchage", "job": "abc123", "qualite": "normal", "imprimante": "a1", "pieces": 2, "complet": True,
          "plateaux": [{"id": "p1", "temps_s": 3600, "filament_g": 30.0, "bobine": "b1", "matiere": "PLA"}]}


# ================================================================== prix d'une piece
def test_u01_chiffrer_reprend_le_moteur_rentabilite():
    d = etat_base()
    r = piece.chiffrer(d, None, copy.deepcopy(MESURE), T, "abc123", "p1_normal.gcode", "Jeton")
    ok(r["disponible"] and r["pieces"] == 2 and r["imprimante"]["id"] == "a1", r)
    # meme candidat analyse directement par le moteur Rentabilite : memes chiffres (aucun calcul duplique)
    rent = modele.normaliser(None)
    c = mcand.nouveau({"nom": "Jeton"}, T)
    mcand.ajouter_mesure(c, copy.deepcopy(MESURE), T)
    rent["candidats"][c["id"]] = c
    a = mcand.analyser(c, d, rent, journal.agreger(rent, d, T), T, detail=False)
    ok(abs(r["cout"]["matiere"] - a["cout"]["unite"]["matiere"]) < 1e-9 and abs(r["cout"]["matiere"] - 0.30) < 1e-9,
       "15 g x 20 EUR/kg = 0,30 EUR")
    ok(abs(r["cout"]["electricite"] - 0.5 * 0.09 * 0.25) < 1e-9, "0,5 h x 90 W x 0,25 EUR/kWh")
    ok(abs(r["cout"]["usure"] - 0.5 * (400 / 3000 + 0.02)) < 1e-9, "amortissement + usure par heure")
    ok(abs(r["prix_conseille"] - a["prix"]["conseille"]) < 1e-9 and r["prix_conseille"] > r["cout"]["complet"], r)
    ok(abs(r["marge_h_machine"] - a["marge_h_machine"]) < 1e-9 and r["marge_h_machine"] > 0, "marge par heure machine")
    # taux d'echec moyen : hypothese de Rentabilite appliquee
    rent2 = modele.normaliser(None)
    modele.maj_hypotheses(rent2, {"taux_echec_pct": 20})
    r2 = piece.chiffrer(d, rent2, copy.deepcopy(MESURE), T, "abc123", "p1_normal.gcode")
    ok(abs(r2["cout"]["matiere"] - 0.30 / 0.8) < 1e-9 and r2["cout"]["taux_echec_pct"] == 20, "divise par 1 - taux")
    ok(piece.chiffrer(d, None, None, T, "x", "y")["disponible"] is False, "grammes inconnus : pas de prix invente")


def test_u02_mesure_carte_et_imprimante_compatible(tmp=ESSAIS / "u02"):
    j = tmp / "abc123"
    j.mkdir(parents=True)
    (j / "elements.json").write_text(json.dumps([{"piece": 0}, {"piece": 0}, {"piece": 1}, {"piece": 2}]), encoding="utf8")
    (j / "plateaux.json").write_text(json.dumps([{"id": "p1", "bobine": "b2"}]), encoding="utf8")
    d = etat_base()
    carte = {"job": "abc123", "fichier": "p1_normal.gcode", "temps_s": 1800, "grammes": 9.0, "compatibles": ["creality_k2se"],
             "matiere": "PLA", "couleurs": []}
    m = piece.mesure_carte(carte, tmp, d)
    ok(m["pieces"] == 3 and m["plateaux"][0]["bobine"] == "b2" and m["imprimante"] == "k2", m)
    carte2 = dict(carte, job="zzz999", fichier="jeton.gcode.3mf", compatibles=["bambu_a1"], couleurs=["#FF6000"])
    m2 = piece.mesure_carte(carte2, tmp, d)
    ok(m2["pieces"] == 1 and m2["plateaux"][0]["bobine"] == "b1" and m2["imprimante"] == "a1",
       "fichier venu d'ailleurs : bobine de meme matiere la plus proche en couleur")
    ok(piece.mesure_carte(dict(carte, grammes=None), tmp, d) is None, "grammes en calcul : rien d'invente")


def test_u03_fiche_boutique_rendus_et_variantes():
    d = etat_base()
    d["bobines"][1]["imprimante"], d["bobines"][1]["emplacement"] = "a1", "1"
    rent = modele.normaliser(None)
    vs = piece.variantes_couleur(d, MESURE, 2)
    ok([v["bobine"] for v in vs] == ["b2", "b1"] and all(v["matiere"] == "PLA" for v in vs),
       "variantes : meme matiere, bobines chargees d'abord")
    ok(vs[1]["pieces_faisables"] == 46 and vs[0]["chargee"], vs)
    r = piece.preparer_boutique(rent, d, copy.deepcopy(MESURE), T, "abc123", "p1_normal.gcode", "Jeton caddie",
                                rendus=["/api/impression/vignette/abc123/p1_normal.gcode"], variantes=vs,
                                description="Jeton de caddie imprimé")
    f = r["fiche"]
    ok(len(rent["boutique"]) == 1 and f["ref"] == r["candidat"] and f["titre"] == "Jeton caddie", f)
    ok(f["prix"] >= f["prix_conseille"] - 0.005 and f["cout_revient"]["mesure_complete"], "prix conseille arrondi au-dessus")
    ok(f["rendus"] and [v["bobine"] for v in f["variantes_couleur"]] == ["b2", "b1"], "rendus et variantes dans la fiche")
    ok(f["controles_forces"] and r["a_terminer"], "liste de controle incomplete : forcee AVEC sa raison")
    ok(f["controles_forces"][0]["raison"] == piece.RAISON_GALERIE, "raison inscrite")
    csv = boutique.export_csv(rent).splitlines()
    ok(csv[0].split(";")[-2:] == ["variantes_couleur", "rendus"] and "PLA noir, PLA orange" in csv[1], csv[1])
    # deuxieme passage : le meme candidat est repris (pas de doublon), le prix fixe est garde
    r2 = piece.preparer_boutique(rent, d, copy.deepcopy(MESURE), T, "abc123", "p1_normal.gcode", "Jeton caddie", prix=4.9)
    ok(r2["candidat"] == r["candidat"] and len(rent["candidats"]) == 1 and rent["boutique"][0]["prix"] == 4.9, "repris")
    ok(piece.chiffrer(d, rent, None, T, "abc123", "p1_normal.gcode")["suivi"]["statut"] == "boutique", "carte : en boutique")


# ================================================================== bobines par le poids
def test_u04_bobines_affectation_verification_decompte():
    d = etat_base()
    B.affecter(d, "b1", "a1", 0)
    B.affecter(d, "b2", "a1", "0")                       # meme place : b1 est dechargee
    ok(d["bobines"][0]["imprimante"] is None and d["bobines"][1]["emplacement"] == "0", "une place = une bobine")
    B.affecter(d, "b1", "k2", None)
    ok(d["bobines"][0]["emplacement"] == "externe", "K2 SE : porte-bobine")
    try:
        B.affecter(d, "b1", "a1", 16)
        ok(False, "emplacement 16 refuse")
    except ValueError:
        ok(True, "")
    corr = [{"filament": 1, "type": "PLA", "couleur": "#151515", "grammes": 115.0, "vers": 0}]
    bes = B.besoins(d, "a1", correspondance=corr)
    ok(bes[0]["bobine"] == "b2" and bes[0]["grammes"] == 115.0 and bes[0]["source"] == "correspondance", bes)
    v = B.verifier(d, None, bes)
    ok(not v["ok"] and v["alertes"][0]["code"] == "ne_tient_pas", "115 g x 1,05 > 120 g restants")
    v2 = B.verifier(d, None, [dict(bes[0], grammes=60.0)])
    ok(v2["ok"] and v2["alertes"][0]["code"] == "rachat", "60 g : tient, mais reste 60 g sous le seuil de 150 g")
    bes_k2 = B.besoins(d, "k2", grammes_total=40.0)
    ok(bes_k2[0]["bobine"] == "b1" and bes_k2[0]["source"] == "machine", "K2 : la bobine chargee sur la machine")
    v3 = B.verifier(d, None, [{"bobine": None, "grammes": 5, "matiere": "PLA", "emplacement": "2"}])
    ok(v3["alertes"][0]["code"] == "bobine_inconnue", "bobine non declaree : on le dit")
    faites = B.deduire(d, [dict(bes[0], grammes=60.0)], "jeton", "s1", T, facteur=0.5)
    ok(faites[0]["g"] == 30.0 and d["bobines"][1]["restant_g"] == 90.0, "arret a 50 % : moitie des grammes")
    ok(d["historique"][-1]["bobine_id"] == "b2" and d["historique"][-1]["suivi"] == "s1", "historique lu par Rentabilite")
    e = B.etat_bobines(d, None)
    ok([r["bobine"] for r in e["rachat"]] == ["b2"], e["rachat"])
    ok(e["bobines"][1]["emplacement_nom"] == "emplacement 1" and e["bobines"][1]["imprimante_nom"] == "A1 de Hugo", e)


# ================================================================== suivi d'une impression (sans reseau)
class FauxPilote:
    def __init__(self, img=b"\xff\xd8photo\xff\xd9", erreur=None):
        self.img, self.erreur, self.appels = img, erreur, 0

    def photo(self):
        self.appels += 1
        if self.erreur:
            raise ErreurPilote(self.erreur)
        return self.img


def test_u05_suivi_fin_constatee_a_la_lecture():
    dedu, att = [], []
    s = Suivi(ESSAIS / "u05", deduire=lambda f, k: dedu.append((f["id"], k)) or [{"g": 1}],
              attacher=lambda f: att.append(f))
    imp = {"id": "a1", "nom": "A1", "modele": "bambu_a1"}
    s.prevoir("a1", "j1", "jeton.gcode.3mf", [{"bobine": "b1", "grammes": 12.0}])
    f = s.lancement(imp, "j1", "jeton.gcode.3mf")
    ok(f["besoins"][0]["grammes"] == 12.0, "besoins de la preparation repris au lancement")
    p = FauxPilote()
    ok(s.observer(imp, {"disponibilite": "libre", "etat_brut": "IDLE", "phrase": "Prête"}, p) is None,
       "libre juste apres le lancement : pas une fin")
    s.observer(imp, {"disponibilite": "occupee", "progression_pct": 40}, p)
    fin = s.observer(imp, {"disponibilite": "libre", "etat_brut": "FINISH", "phrase": "Terminée"}, p)
    ok(fin and fin["statut"] == "terminee" and dedu == [(f["id"], 1.0)], "terminee : decompte complet")
    for t in s.fils:
        t.join(5)
    fic = s.fiche(f["id"])
    ok(fic["photo"] == f"{f['id']}.jpg" and s.chemin_photo(f["id"]).read_bytes() == p.img, "photo rangee avec le job")
    ok(att and att[-1]["photo"] and s.photos_par_fichier()[("j1", "jeton.gcode.3mf")] == f["id"], "vignette + retour")
    ok(s.observer(imp, {"disponibilite": "libre", "etat_brut": "FINISH"}, p) is None and p.appels == 1, "une seule photo")
    # arretee a 30 % sur une machine sans camera
    k2 = {"id": "k2", "nom": "K2", "modele": "creality_k2se"}
    g = s.lancement(k2, "j2", "plateau.gcode", [{"bobine": "b1", "grammes": 50}])
    s.observer(k2, {"disponibilite": "occupee", "progression_pct": 30}, None)
    s.observer(k2, {"disponibilite": "libre", "phrase": "Prête (dernière impression arrêtée)"}, FauxPilote(erreur="pas de caméra"))
    for t in s.fils:
        t.join(5)
    gg = s.fiche(g["id"])
    ok(gg["statut"] == "arretee" and dedu[-1] == (g["id"], 0.3) and "caméra" in gg["photo_erreur"] and not gg["photo"],
       "arretee : decompte a la progression, absence de camera dite telle quelle")


# ================================================================== photo des simulateurs (lecture seule)
def test_p01_photo_bambu_et_k2_simulateurs():
    sim = SimulateurBambu(code=CODE).demarrer()
    k2 = SimulateurK2().demarrer()
    try:
        imp = {"id": "a1", "nom": "A1", "modele": "bambu_a1", "adresse": "127.0.0.1", "numero_serie": sim.serie,
               "connexion_active": True, "ams": True, "empreintes_tls": {},
               "ports": {"mqtt": sim.port_mqtt, "ftps": sim.port_ftp, "camera": sim.port_camera}}
        epingles = {}
        p = pilotes.creer(imp, code=CODE, sur_empreinte=epingles.__setitem__)
        img = p.photo()
        ok(img[:2] == b"\xff\xd8" and sim.photos_servies == 1 and sim.auth_camera == [CODE], "A1 : protocole camera")
        ok("camera" in epingles and sim.commandes == [] and sim.lancements == [], "aucune commande envoyee")
        p.fermer()
        p2 = pilotes.creer(dict(imp, empreintes_tls=dict(epingles)), code="mauvais", sur_empreinte=lambda *a: None)
        try:
            p2.photo()
            ok(False, "mauvais code : pas d'image")
        except ErreurPilote:
            ok(True, "")
        p2.fermer()
        base = {"id": "k2", "nom": "K2", "modele": "creality_k2se", "adresse": "127.0.0.1", "connexion_active": True}
        pk = pilotes.creer(dict(base, ports={"http": k2.port_http, "ws": k2.port_ws}))
        try:
            pk.photo()
            ok(False, "K2 SE sans camera declaree")
        except ErreurPilote as e:
            ok("pas de caméra" in str(e) and k2.photos_servies == 0, "K2 SE : pas de camera d'origine, rien demande")
        pk.fermer()
        pk = pilotes.creer(dict(base, ports={"http": k2.port_http, "ws": k2.port_ws, "camera": k2.port_http}))
        ok(pk.photo()[:2] == b"\xff\xd8" and k2.photos_servies == 1 and k2.lancements == [], "K2 + webcam ajoutee")
        pk.fermer()
    finally:
        sim.arreter()
        k2.arreter()


# ================================================================== routes, de bout en bout (copie des donnees)
def routes():
    if "server.app" in sys.modules:
        print("SAUTE routes : server.app deja charge")
        return
    copie = ESSAIS / "data"
    copie.mkdir(parents=True)
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    d0 = etat_base()
    d0["imprimantes"] = []
    d0["bobines"][1]["restant_g"] = 3.0                  # PLA noir presque vide : alerte avant lancement
    (copie / "atelier.json").write_text(json.dumps(d0), encoding="utf8")
    os.environ["SHW_DATA"] = str(copie)
    os.environ["SHW_SYNCHRO"] = "0"
    from fastapi.testclient import TestClient
    import server.app as appli
    import server.ext.impression as ext
    c = TestClient(appli.app)
    ch = c.get("/api/extensions").json()
    ok("suivi_atelier" in ch["chargees"], ch["erreurs"].get("suivi_atelier"))
    svc = ext.SERVICE
    jobs = ESSAIS / "jobs"
    (jobs / "ab12cd").mkdir(parents=True)
    svc.jobs_dir = jobs
    fichiers.gcode_3mf_a1(jobs / "ab12cd" / "jeton.gcode.3mf")
    sim = SimulateurBambu(code=CODE, vitesse=40.0).demarrer()
    try:
        r = c.post("/api/impression/imprimantes", json={"modele": "bambu_a1", "nom": "A1 simulée", "adresse": "127.0.0.1",
                                                        "numero_serie": sim.serie, "code_acces": CODE, "ams": True,
                                                        "ports": {"mqtt": sim.port_mqtt, "ftps": sim.port_ftp,
                                                                  "camera": sim.port_camera}})
        ok(r.status_code == 200, r.text)
        aid = r.json()["id"]
        ok(c.post(f"/api/impression/imprimantes/{aid}/connexion", json={"active": True}).status_code == 200, "activee")
        # bobines : PLA noir declaree dans l'emplacement 1 de l'AMS (index 0, celui que la correspondance choisit)
        ok(c.post("/api/bobines/affecter", json={"bobine": "b2", "imprimante": aid, "emplacement": 0}).status_code == 200, "")
        s = c.get("/api/bobines/suivi").json()
        ok(s["bobines"][1]["emplacement_nom"] == "emplacement 1" and s["rachat"][0]["bobine"] == "b2", s)
        ok(c.post("/api/bobines/affecter", json={"bobine": "b2", "imprimante": aid, "emplacement": 99}).status_code == 400, "")
        v = c.post("/api/bobines/verifier", json={"imprimante": aid, "job": "ab12cd", "fichier": "jeton.gcode.3mf"}).json()
        ok(v["lignes"][0]["bobine"] == "b2" and v["lignes"][0]["grammes"] == 3.6 and not v["ok"], v)
        # avertissement dans le recapitulatif de lancement (n'empeche pas : l'utilisateur decide)
        rec = c.post("/api/impression/preparer", json={"imprimante": aid, "job": "ab12cd", "fichier": "jeton.gcode.3mf"}).json()
        ok(rec["ok"] and any(a.startswith("Bobine") and "PLA noir" in a for a in rec["avertissements"]), rec["avertissements"])
        # on recharge la bobine, nouvelle preparation, puis lancement (jeton + plateau vide) sur le SIMULATEUR
        ok(c.post("/api/rentabilite/pesee", json={"bobine": "b2", "grammes": 500}).status_code == 200, "pesee")
        rec = c.post("/api/impression/preparer", json={"imprimante": aid, "job": "ab12cd", "fichier": "jeton.gcode.3mf"}).json()
        ok(rec["ok"] and not any(a.startswith("Bobine") for a in rec["avertissements"]), rec["avertissements"])
        l = c.post("/api/impression/lancer", json={"jeton": rec["jeton"], "plateau_vide": True}).json()
        ok(attendre(lambda: c.get(f"/api/impression/envois/{l['envoi']}").json()["etape"] in ("termine", "erreur"), 20),
           "envoi fini")
        ok(sim.lancements, "lance sur le simulateur")
        su = c.get("/api/impression/suivi").json()
        ok(su["en_cours"] and su["en_cours"][0]["besoins"][0]["bobine"] == "b2", su)
        # la fin n'est constatee qu'a la lecture de l'etat (aucune minuterie)
        ok(attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json() and
                    not c.get("/api/impression/suivi").json()["en_cours"], 30), "fin constatee")
        fin = c.get("/api/impression/suivi").json()["fini"][0]
        ok(fin["statut"] == "terminee" and fin["deduction"][0]["g"] == 1.2, fin)   # grammes du filament (correspondance), pas le poids total
        ok(attendre(lambda: c.get("/api/impression/suivi").json()["fini"][0].get("photo"), 10), "photo de fin")
        fin = c.get("/api/impression/suivi").json()["fini"][0]
        ph = c.get(f"/api/impression/suivi/{fin['id']}/photo")
        ok(ph.status_code == 200 and ph.content[:2] == b"\xff\xd8", "photo servie")
        ok(c.get("/api/impression/photos").json() == {"ab12cd/jeton.gcode.3mf": fin["id"]}, "vignette de la galerie")
        etat = json.loads((copie / "atelier.json").read_text(encoding="utf8"))
        ok(abs(etat["bobines"][1]["restant_g"] - 498.8) < 1e-6, etat["bobines"][1])
        ok(etat["historique"][-1]["bobine_id"] == "b2", "historique")
        imps = json.loads(next((copie / "bases" / "reglages_impression").glob("*.json")).read_text(encoding="utf8"))
        ok(imps["impressions"][-1].get("fin", {}).get("photo") == fin["photo"], "photo rattachee au retour qualite")
        # prix des cartes + boutique
        z = c.post("/api/piece/chiffrage", json={"fichiers": [{"job": "ab12cd", "fichier": "jeton.gcode.3mf"},
                                                              {"job": "ab12cd", "fichier": "absent.gcode"}]}).json()
        k = z["ab12cd/jeton.gcode.3mf"]
        ok(k["disponible"] and k["prix_conseille"] > 0 and k["imprimante"]["id"] == aid and k["marge_h_machine"], k)
        ok(z["ab12cd/absent.gcode"]["disponible"] is False, "fichier absent")
        va = c.get("/api/piece/variantes", params={"job": "ab12cd", "fichier": "jeton.gcode.3mf"}).json()
        ok({v["bobine"] for v in va["variantes"]} == {"b1", "b2"}, va)
        b = c.post("/api/piece/boutique", json={"job": "ab12cd", "fichier": "jeton.gcode.3mf", "variantes": ["b1"],
                                                "description": "Jeton"}).json()
        ok(b["fiche"]["variantes_couleur"][0]["bobine"] == "b1" and len(b["fiche"]["rendus"]) == 2, b["fiche"])
        ok(c.get("/api/rentabilite/boutique").json()["produits"][0]["ref"] == b["candidat"], "liste boutique")
        ok(all(reseau.est_local(h) for _, h, _, _ in reseau.CONNEXIONS) and not HORS_BOUCLE, "tout en 127.0.0.1")
    finally:
        svc.fermer_tout()
        sim.arreter()
    ok((vrai.read_bytes() if vrai.exists() else None) == avant, "vrai data/atelier.json inchange")


def main():
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)] + [("routes", routes)]
    echecs = 0
    for nom, fn in tests:
        try:
            fn()
            print(f"OK    {nom}")
        except Exception as e:
            echecs += 1
            import traceback
            print(f"ECHEC {nom} : {type(e).__name__} : {e}")
            traceback.print_exc(limit=6)
    print(f"\n{len(tests) - echecs}/{len(tests)} tests reussis, {OK} verifications ; connexions toutes locales : "
          f"{all(reseau.est_local(h) for _, h, _, _ in reseau.CONNEXIONS)} ; hors boucle : {HORS_BOUCLE}")
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
