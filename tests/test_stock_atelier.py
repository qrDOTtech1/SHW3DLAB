"""Tests du chantier STOCK UNIQUE DANS L'ATELIER : section Bobines (vue, ajout, dupliquer, vide, alertes, matieres),
stock d'un autre atelier en lecture seule, routes /api/ateliers/stock*, onglets Filaments et Coûts & prix retires sans
lien mort, paramètres de coût edites UNE seule fois (fenetre « Coûts de l'atelier » de Rentabilite, /api/couts), plus de
panneau scinde ni de calculateur « Calcul du prix », page Rentabilite en une colonne, memes prix.
Donnees temporaires, synchro coupee, aucune imprimante contactee.

    python tests/test_stock_atelier.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ICI))
os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"

from atelier.ateliers import stock as ST  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="shw_stock_atelier_"))
N = 0


def ok(c, msg=""):
    global N
    N += 1
    if not c:
        raise AssertionError(msg)


def etat():
    return {"bobines": [
        {"id": "b1", "nom": "PLA noir", "marque": "?", "matiere": "PLA", "couleur": "#151515", "restant_g": 700, "initial_g": 1000,
         "prix_kg": 20.0, "temp": [215, 60], "atelier": "steven", "imprimante": "a1", "emplacement": "2"},
        {"id": "b2", "nom": "PETG bleu", "marque": "Creality", "matiere": "PETG", "couleur": "#2050f0", "restant_g": 90,
         "initial_g": 1000, "prix_kg": 24.0, "temp": [240, 80], "atelier": "steven"},
        {"id": "h1", "nom": "PLA Hugo", "matiere": "PLA", "couleur": "#ff0000", "restant_g": 800, "initial_g": 1000, "prix_kg": 19,
         "atelier": "hugo"}],
        "imprimantes": [{"id": "a1", "nom": "A1", "modele": "bambu_a1", "ams": True}],
        "historique": [{"t": "x", "bobine": "PETG bleu", "g": 30, "libelle": "p"}] * 4, "couts": {}}


def unites():
    e = etat()
    v = ST.vue(e, "steven", 150)
    ok([b["id"] for b in v["bobines"]] == ["b2", "b1"] or {b["id"] for b in v["bobines"]} == {"b1", "b2"}, "seulement l'atelier du poste")
    b1 = next(b for b in v["bobines"] if b["id"] == "b1")
    ok(b1["emplacement_nom"] == "AMS 3 · A1", b1)
    ok(next(b for b in v["bobines"] if b["id"] == "b2")["presque_vide"])
    ok(any(a.get("matiere") == "PETG" for a in v["alertes"]), ("matiere souvent utilisee manquante", v["alertes"]))
    ok(any(a.get("bobine") == "b2" for a in v["alertes"]))
    ok(v["machines"] == [{"id": "a1", "nom": "A1", "ams": True}])
    n = ST.nouvelle(e, {"matiere": "PLA", "couleur": "#ffffff", "couleur_nom": "blanc", "prix_kg": 18}, "steven")
    ok(n["restant_g"] == 1000 and n["initial_g"] == 1000 and n["atelier"] == "steven" and n["nom"] == "PLA blanc", n)
    ok(n["temp"] == [215, 60], "temperature reprise des bobines de la matiere")
    d = ST.dupliquer(e, "b2", "steven")
    ok(d["restant_g"] == 1000 and d["matiere"] == "PETG" and d["prix_kg"] == 24.0 and d["copie_de"] == "b2" and not d.get("imprimante"))
    ok(len(e["bobines"]) == 5)
    x = ST.marquer_vide(e, "b1", "steven")
    ok(x["restant_g"] == 0 and x["imprimante"] is None and x["emplacement"] is None and x["vide_le"])
    ok(len(e["bobines"]) == 5 and len(e["historique"]) == 4, "rien supprime, historique intact")
    for f in (lambda: ST.marquer_vide(e, "h1", "steven"), lambda: ST.dupliquer(e, "h1", "steven")):
        try:
            f()
            ok(False, "stock d'un autre atelier modifiable")
        except PermissionError:
            ok(True)
    try:
        ST.marquer_vide(e, "zz", "steven")
        ok(False)
    except KeyError:
        ok(True)
    m = ST.regler_matiere(e, {"matiere": "petg", "buse": 245, "plateau": 85, "note": "colle"}, "steven")
    ok(m["matiere"] == "PETG" and e["bobines"][1]["temp"] == [245, 85])
    ok(next(x for x in ST.matieres(e) if x["matiere"] == "PETG")["buse"] == 245)
    try:
        ST.regler_matiere(e, {"matiere": "PLA", "buse": 900, "plateau": 60}, "steven")
        ok(False)
    except ValueError:
        ok(True)
    t = ST.temperatures({"bobines": []}, "ABS")
    ok(t["buse"] == 260 and t["plateau"] == 100 and t["source"] == "trancheur", t)
    t = ST.temperatures({"bobines": [{"matiere": "PLA", "temp": [215, 55]}]}, "PLA")
    ok((t["buse"], t["plateau"], t["source"]) == (215, 55, "bobines"), t)
    ok(all(isinstance(m["buse"], int) and isinstance(m["plateau"], int) for m in ST.matieres({"matieres": {"PLA": {"buse": None}}})), "jamais vide")
    x = ST.corriger_bobine(e, "b2", {"marque": "Elegoo"}, "steven")
    ok(x["marque"] == "Elegoo" and x["restant_g"] == 0 or x["marque"] == "Elegoo")
    try:
        ST.corriger_bobine(e, "h1", {"marque": "X"}, "steven")
        ok(False)
    except PermissionError:
        ok(True)
    print(f"unites OK ({N} verifications)")


def interface():
    html = (ICI / "web" / "index.html").read_text(encoding="utf8")
    ok('data-tab="filaments"' not in html and 'data-tab="couts"' not in html, "onglets retires")
    ok('id="tab-filaments"' not in html and 'id="tab-couts"' not in html)
    ok(all(x not in html for x in ('id="reglages-couts"', 'id="couts-form"', 'id="btn-couts"', 'id="btn-prix"', 'Calcul du prix', 'Paramètres de coût')), "plus de panneau scinde")
    css = (ICI / "web" / "rentabilite.css").read_text(encoding="utf8")
    ok(".rt-grille { display: grid; grid-template-columns: minmax(0, 1fr);" in css, "Rentabilite en une colonne")
    onglets = set(re.findall(r'data-tab="([a-z0-9_]+)"', html))
    js = {f.name: f.read_text(encoding="utf8") for f in (ICI / "web").glob("*.js")}
    tout = "\n".join(js.values())
    for f, s in js.items():
        ok("#btn-add-bob" not in s and "'#bobines'" not in s and "'#histo'" not in s and "#stock-autres" not in s, f)
        for t in re.findall(r'data-tab="([a-z0-9_]+)"', s):
            ok(t in onglets, f"lien mort data-tab={t} dans {f}")
    for t in re.findall(r"data-onglet=\"([a-z0-9_]+)\"", js["rentabilite.js"]):
        ok(t in onglets or t in ("couts", "filaments", "imprimer"), f"data-onglet={t}")
    ok("ONGLET_NOUVEAU = { filaments: 'atelier', couts: 'rentabilite'" in js["app.js"], "redirection des anciens noms")
    ok("allerOnglet" in js["equipe.js"] and "filaments: 'atelier'" in js["equipe.js"])
    ok("/api/bobines/affecter" not in js["impression.js"] and "/api/bobines/affecter" not in js["pieces_prix.js"], "plus d'edition dans Impression")
    ok("Gérer dans Atelier" in js["impression.js"] and "Gérer dans Atelier" in js["pieces_prix.js"] and "Gérer dans Atelier" in js["rentabilite.js"])
    ok("'dlg-pesee', 'Peser'" not in js["rentabilite.js"])
    ok("/api/ateliers/stock/ajouter" in js["ateliers.js"] and "/api/ateliers/matieres" in js["ateliers.js"] and "/api/rentabilite/pesee" in js["ateliers.js"])
    ok(not [l for l in tout.splitlines() if "Filaments" in l and "//" not in l], "plus de mention de l'onglet Filaments")
    rj = js["rentabilite.js"]
    lab = rj[rj.index("const COUTS_LAB"):rj.index("function dlgConfirmer")]
    for k in ("electricite_kwh", "puissance_w", "machine_prix", "machine_vie_h", "buse_eur_h", "emballage", "anneau", "colle",
              "etsy_annonce", "etsy_transaction_pct", "etsy_paiement_pct", "etsy_paiement_fixe", "main_oeuvre_h",
              "temps_assemblage_min", "marge_cible_pct"):
        ok(k + ":" in lab, "parametre de cout editable : " + k)
    ok("appel('/api/couts'" in rj and "/api/couts" not in js["app.js"], "un seul endroit d'edition des couts")
    ok("Réglages de coûts" not in tout, "plus de Réglages de coûts")
    ok("couts: async () =>" in rj and "window.RENTABILITE?.couts?.()" in js["app.js"], "ancien onglet couts -> fenetre Coûts")
    aj = js["ateliers.js"]
    ok("grid-column:1/-1" in aj and "marque inconnue" in aj and "/corriger" in aj and "const empl" in aj, "Atelier : pleine largeur, marque, emplacement")
    print(f"interface OK ({N} verifications)")


def routes():
    if "server.app" in sys.modules:
        print("SAUTE routes")
        return
    data = TMP / "data"
    data.mkdir()
    e = etat()
    e["couts"] = {"electricite_kwh": 0.2516, "puissance_w": 120, "machine_prix": 289.0, "machine_vie_h": 3000, "buse_eur_h": 0.02}
    (data / "atelier.json").write_text(json.dumps(e), encoding="utf8")
    (data / "equipe.json").write_text(json.dumps({"nom": "Steven"}), encoding="utf8")
    (data / "bases" / "ateliers").mkdir(parents=True)
    (data / "bases" / "ateliers" / "stock_hugo.json").write_text(json.dumps({"atelier": "hugo", "poste": "PC-HUGO", "bobines": [
        {"id": "x", "nom": "PLA vert", "matiere": "PLA", "couleur": "#0f0", "restant_g": 500, "initial_g": 1000, "prix_kg": 20}]}), encoding="utf8")
    os.environ.update(SHW_DATA=str(data), SHW_SYNCHRO="0", SHW_PAS_OUVRIR="1")
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    from fastapi.testclient import TestClient
    import server.app as appli
    c = TestClient(appli.app)
    try:
        prix_avant = c.post("/api/prix", json={"cout_impression_piece": 0.31, "quantite": 10}).json()
        s = c.get("/api/ateliers/stock").json()
        ok({b["id"] for b in s["bobines"]} == {"b1", "b2"} and s["machines"][0]["id"] == "a1", s)
        ok(any(m["matiere"] == "PETG" for m in s["matieres"]))
        r = c.post("/api/ateliers/stock/ajouter", json={"matiere": "TPU", "couleur": "#000000", "marque": "Sunlu", "prix_kg": 30})
        ok(r.status_code == 200 and r.json()["initial_g"] == 1000, r.text)
        nid = r.json()["id"]
        ok(c.post(f"/api/ateliers/stock/{nid}/dupliquer").status_code == 200)
        ok(c.post("/api/ateliers/stock/b2/vide").json()["restant_g"] == 0)
        ok(c.post("/api/ateliers/stock/h1/vide").status_code == 403, "stock de Hugo en lecture seule")
        ok(c.post("/api/ateliers/stock/zz/vide").status_code == 404)
        ok(c.post("/api/ateliers/matieres", json={"matiere": "PLA", "buse": 210, "plateau": 55}).json()["buse"] == 210)
        ok(c.post("/api/bobines/affecter", json={"bobine": nid, "imprimante": "a1", "emplacement": "0"}).status_code == 200)
        ok(c.post("/api/rentabilite/pesee", json={"bobine": nid, "grammes": 640}).status_code == 200)
        d = json.loads((data / "atelier.json").read_text(encoding="utf8"))
        ok(len(d["bobines"]) == 5 and next(b for b in d["bobines"] if b["id"] == nid)["restant_g"] == 640, "aucune perte")
        pub = json.loads((data / "bases" / "ateliers" / "stock_steven.json").read_text(encoding="utf8"))
        ok(len(pub["bobines"]) == 4, "stock publie a jour")
        v = c.get("/api/ateliers").json()
        hugo = next(a for a in v["ateliers"] if a["id"] == "hugo")
        ok(not hugo["stock"]["editable"] and hugo["stock"]["bobines"][0]["nom"] == "PLA vert", "autre atelier visible en lecture")
        ok(next(a for a in v["ateliers"] if a["id"] == "nico")["stock"]["illimite"])
        ok(c.post("/api/ateliers/steven", json={"ville": "Paris"}).status_code == 200, "route {aid} intacte")
        ok(c.post("/api/prix", json={"cout_impression_piece": 0.31, "quantite": 10}).json() == prix_avant, "prix inchanges")
        r = c.post(f"/api/ateliers/stock/{nid}/corriger", json={"marque": "Sunlu Pro"})
        ok(r.status_code == 200 and r.json()["marque"] == "Sunlu Pro" and r.json()["restant_g"] == 640, r.text)
        ok(c.post("/api/ateliers/stock/h1/corriger", json={"marque": "X"}).status_code == 403)
        cc = c.post("/api/couts", json={"couts": {"electricite_kwh": 0.2516}}).json()
        ok(cc["machine_prix"] == 289.0 and cc["electricite_kwh"] == 0.2516, "meme stockage, valeurs conservees")
        ok(c.post("/api/prix", json={"cout_impression_piece": 0.31, "quantite": 10}).json() == prix_avant, "prix inchanges apres enregistrement")
    finally:
        apres = vrai.read_bytes() if vrai.exists() else None
        ok(avant == apres, "data/ reel intouche")
    print(f"routes OK ({N} verifications)")


if __name__ == "__main__":
    unites()
    interface()
    routes()
    print(f"TOUT OK : {N} verifications")
