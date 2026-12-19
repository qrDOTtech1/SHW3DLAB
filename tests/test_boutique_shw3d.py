"""Tests de la liaison BOUTIQUE SHW3D <-> 3DLAB (atelier/boutique/shw3d.py, server/ext/boutique_shw3d.py).

Une fausse boutique (serveur HTTP local) joue le site shw3d.pro : rien ne sort sur Internet, rien ne touche a une
imprimante ; l'etat de l'atelier est un dictionnaire en memoire.

    python tests/test_boutique_shw3d.py
"""
import base64
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

from atelier.boutique import shw3d as B  # noqa: E402

ok = 0
CLE = "cle-de-test-0123456789"


def verifie(cond, msg):
    global ok
    assert cond, msg
    ok += 1


REGLAGES = {"objet": "porte_cle", "modele": "coiffure", "nom": "Léa", "ligne2": "", "ligne3": "",
            "lien": "https://shw3d.pro", "police": "lobster", "police_style": "script", "police_defaut": "serif",
            "picto": "ciseaux", "picto_defaut": "ciseaux", "logo": "picto", "logo_picto": "ciseaux",
            "nfc_forme": "rond", "nfc_taille": 25, "nfc_epaisseur": 0.35, "nfc_mode": "noyee", "qr": 0,
            "couleurs_filament": {"fond": {"nom": "Or soie", "hex": "#c9a227"}, "accent": {"nom": "Noir", "hex": "#1d1d1f"}},
            "forme": "cercle", "largeur": 40, "hauteur": 40, "anneau": "haut", "anneau_type": "patte",
            "forme_defaut": "medaille"}
COMMANDE = {"id": "c-1", "numero": "AB12CD34", "statut": "recue", "cree": "2026-12-11T10:00:00Z",
            "client": {"nom": "Léa Martin"}, "livraison": {"mode": "ship", "adresse": "1 rue X 35000 Rennes", "code_postal": "35000"},
            "produit": {"nom": "Porte-clé NFC personnalisé", "categorie": "keychain", "quantite": 2,
                        "options": ["Finition 2 couleurs (AMS)"], "personnalisation": "Léa"},
            "nfc": {"reglages_3dlab": REGLAGES}, "total_cents": 4400, "paye": True, "atelier": None, "atelier_projet": None}


LOGO = b"\x89PNG\r\n\x1a\n faux logo"


class FausseBoutique(BaseHTTPRequestHandler):
    journal: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.headers.get("Authorization") != f"Bearer {CLE}" or not self.path.startswith("/api/atelier/fichiers/"):
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", "image/png"); self.end_headers(); self.wfile.write(LOGO)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        corps = json.loads(self.rfile.read(n) or b"{}")
        if self.headers.get("Authorization") != f"Bearer {CLE}":
            self.send_response(401); self.end_headers(); self.wfile.write(b'{"error":"unauthorized"}'); return
        FausseBoutique.journal.append((self.path, corps))
        if self.path == "/api/atelier/commandes":
            out = {"commandes": [COMMANDE]}
        elif self.path.startswith("/api/atelier/commandes/"):
            out = {"ok": True, "commande": COMMANDE}
        elif self.path == "/api/nfc/worker/next":
            out = {"job": None}
        else:
            out = {"ok": True}
        b = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)


def test_logique():
    verifie(B.region_du_cp("35000") == "bretagne", "35 -> Bretagne")
    verifie(B.region_du_cp("06000") == "provence-alpes-côte d'azur", "06 -> PACA")
    verifie(B.region_du_cp("75011") == "île-de-france", "75 -> IDF")
    verifie(B.region_du_cp("abc") is None and B.region_du_cp(None) is None, "code postal invalide")
    r = B.vers_repartition(COMMANDE)
    verifie(r["client"]["region"] == "bretagne", "region du client")
    verifie(r["lignes"][0]["procede"] == "fdm_multi", "option AMS -> multicolore")
    verifie(r["lignes"][0]["quantite"] == 2 and r["lignes"][0]["couleur"] == "#c9a227", "quantite + couleur du fond")
    # la repartition existante accepte ce format : le multicolore va a Hugo (A1 + AMS)
    from atelier.ateliers import modele as M, repartition as RP
    fiches = [{**M.DEFAUTS[a], "capacites": list(M.DEFAUTS[a]["capacites"])} for a in M.ORDRE]
    p = RP.proposer(r, fiches, {})
    verifie(p["taches"] and p["taches"][0]["atelier"] in M.ORDRE, "repartition : un atelier propose")
    bob = [{"id": "b1", "couleur": "#151515", "restant_g": 500, "atelier": "steven"},
           {"id": "b2", "couleur": "#d4a017", "restant_g": 300, "atelier": "steven"},
           {"id": "b3", "couleur": "#c9a227", "restant_g": 0, "atelier": "steven"}]
    verifie(B.bobine_proche(bob, "#c9a227", "steven") == "b2", "bobine la plus proche (restante)")
    verifie(B.bobine_proche(bob, "#000000", "hugo") == "", "aucune bobine de cet atelier")
    objs = B.objets_creation3d([{"fichier": "aaaaaaaaaaaa"}, {"fichier": "bbbbbbbbbbbb"}], {"objet": "porte_cle"}, {"couche_mm": 0.2},
                               3, 40, bob, ("#c9a227", "#151515"), "steven", "Porte-clé NFC - Léa")
    verifie(len(objs) == 6, "3 exemplaires x (corps + decor)")
    verifie(objs[0]["type"] == "gen_carte_nfc" and objs[0]["params"]["_role"] == "corps", "objet regenerable, corps")
    verifie(objs[1]["params"]["_role"] == "details" and objs[1]["bobine"] == "b1", "decor sur la bobine de l'accent")
    verifie(objs[0]["matrice"][12] == -46.0 and objs[4]["matrice"][12] == 46.0, "exemplaires alignes (pas = largeur + 6)")
    verifie(objs[0]["params"]["_lot"] == objs[1]["params"]["_lot"] != objs[2]["params"]["_lot"], "un lot par exemplaire")


def test_fabricable():
    """Une commande acceptee par la boutique doit se fabriquer, sans phrase coupee ni element pose sur un autre."""
    from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
    fil = {"fond": {"hex": "#3a3d42"}, "accent": {"hex": "#f26b1d"}}
    garage = {"objet": "carte", "modele": "mecanique", "nom": "Garage Lefèvre", "ligne2": "Mécanique auto", "ligne3": "05 00 00 00 00",
              "lien": "https://shw3d.pro/r/ab12cde", "qr": 1, "couleurs_filament": fil}
    immo = {**garage, "modele": "immobilier", "nom": "Julien Morel", "ligne2": "Conseiller immobilier"}
    cas = {"carte QR seule": {**garage, "sans_nfc": True, "finition": "grave"}, "Bi Tag": {**garage, "bi_tag": True, "lien_verso": "https://shw3d.pro/r/fg34hjk"},
           "Bi Tag, ligne longue": {**immo, "bi_tag": True, "lien_verso": "https://shw3d.pro/r/fg34hjk"},
           "porte-cle, nom long": {**immo, "objet": "porte_cle", "qr": 0}, "puce lumineuse": {**garage, "modele": "btp", "nom": "Durand Rénovation", "lumiere": "ajouree", "nfc_epaisseur": 1.0}}
    for nom, d in cas.items():
        q = B.params_moteur(cn, mo, d)
        inf = cn.infos(q)
        verifie(not B.a_reprendre(inf), f"{nom} : {B.a_reprendre(inf)}")
        verifie(all(q[k] == d[k] for k in ("nom", "ligne2", "ligne3", "lien")), f"{nom} : textes et lien intacts")
    # logo du client tres large : lisible sur tous les modeles (jamais la taille d'un pictogramme), textes intacts
    from PIL import Image, ImageDraw
    import io
    im = Image.new("RGBA", (1600, 320), (0, 0, 0, 0))
    for k in range(5):
        ImageDraw.Draw(im).rectangle((k * 320 + 20, 20, k * 320 + 240, 300), fill="#003366")
    b = io.BytesIO()
    im.save(b, "PNG")
    f = cn._dossier_images() / "0123456789ab.img"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b.getvalue())
    try:
        for m in ("mecanique", "immobilier", "btp", "coach", "photo", "restaurant"):
            d = {**garage, "modele": m, "logo": "image", "logo_image_local": "0123456789ab", "logo_methode": "auto"}
            inf = cn.infos(B.params_moteur(cn, mo, d))
            verifie(inf["logo"]["dimensions_mm"][0] >= 30 and not B.a_reprendre(inf), f"logo large, {m} : {inf['logo']['dimensions_mm']} {B.a_reprendre(inf)}")
    finally:
        f.unlink()
    q = B.params_moteur(cn, mo, cas["carte QR seule"])
    inf = cn.infos(q)
    verifie(inf.get("qr") and not inf["impression"].get("pauses") or all(p["type"] == "couleur" for p in inf["impression"].get("pauses") or []), "QR seul : aucune pause de puce")
    verifie(not any("astille" in x for x in inf["quincaillerie"] + inf["etapes"]), "QR seul : aucune puce demandee a l'atelier")
    m = cn.generer(q)[0]
    verifie(m.is_watertight, "QR seul : piece etanche")


def test_params_moteur():
    from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
    q = B.params_moteur(cn, mo, REGLAGES)
    verifie(q["objet"] == "porte_cle" and q["nom"] == "Léa", "identite du client gardee")
    verifie(q["police"] == "lobster", "police choisie par le client (differente du modele)")
    verifie(q["forme"] == "cercle" and q["largeur"] == 40, "forme choisie par le client")
    verifie(q["qr"] == 0 and q["apercu"] is False, "QR + modele complet")
    r = cn.reglages(q)                                  # le moteur accepte tout
    verifie(r["objet"] == "porte_cle", "reglages valides pour le moteur")
    qr = B.params_moteur(cn, mo, {**REGLAGES, "sans_nfc": True})
    verifie(qr["nfc_mode"] == "sans" and qr["icone"] == "aucune" and qr["qr"] == 1, "version QR seul : sans pause ni symbole")
    sup = B.params_moteur(cn, mo, {**REGLAGES, "objet": "support", "modele": "tech", "format": "cb"})
    r = cn.reglages(sup)
    verifie(r["objet"] == "support" and abs(r["largeur"] - 85.6) < 0.01, "porte-cartes au format carte bancaire")
    lisse = cn.reglages(B.params_moteur(cn, mo, {**REGLAGES, "objet": "carte", "modele": "avocat", "finition": "grave", "face_plateau": True}))
    verifie(lisse["finition"] == "grave" and lisse["face_plateau"] == 1, "carte lisse + face carbone")
    pack = [{"objet": "carte", "quantite": 1}, {"objet": "carte", "sansNfc": True, "quantite": 10, "surface": "lisse"},
            {"objet": "porte_cle", "quantite": 1}, {"objet": "support", "quantite": 1}]
    arts = B.articles({**REGLAGES, "objet": "carte", "modele": "avocat", "pack": pack}, 1)
    verifie([n for _, n, _ in arts] == [1, 10, 1, 1], "pack : un article par ligne, quantites")
    verifie(arts[1][0]["sans_nfc"] and arts[1][0]["finition"] == "grave", "pack : cartes QR assorties lisses")
    for d, _, _ in arts:                                  # tout le pack est accepte par le moteur
        verifie(cn.reglages(B.params_moteur(cn, mo, d))["objet"] == d["objet"], f"pack : {d['objet']} valide")
    eq = B.articles({**REGLAGES, "objet": "carte", "modele": "avocat", "noms": ["Léa", "Tom"]}, 4)
    verifie([(d["nom"], n) for d, n, _ in eq] == [("Léa", 1), ("Tom", 1), ("Léa", 2)], "equipe : un exemplaire par nom")
    une = B.params_moteur(cn, mo, {**REGLAGES, "objet": "carte", "modele": "avocat", "unicolore": True})
    verifie(une["couleurs"] == "une", "produit 1 couleur")
    pres = cn.reglages(B.params_moteur(cn, mo, {**{k: v for k, v in REGLAGES.items() if k != "ligne2"}, "objet": "presentoir", "modele": "restaurant",
                                                "variante": "wifi", "plaque": "carre", "nom": "Chez Léa"}))
    verifie(pres["objet"] == "presentoir" and pres["variante"] == "wifi" and pres["plaque"] == "carre"
            and pres["ligne2"] == "Wi-Fi gratuit" and pres["qr"] and not pres["etoiles"], "presentoir : variante, plaque, phrase, QR")


def test_rendu_deux_couleurs_a_la_hauteur():
    """Piece d'un seul maillage + changement de filament a la hauteur : le dessus doit sortir en 2e couleur
    (bug corrige dans rendu_boutique.rendre : grouper() ne gardait que la 1re couleur)."""
    import tempfile
    import trimesh
    from PIL import Image
    from atelier import rendu_boutique as RB
    socle = trimesh.creation.box((40, 30, 2)); socle.apply_translation((0, 0, 1))
    plot = trimesh.creation.box((14, 10, 2)); plot.apply_translation((0, 0, 3))
    piece = trimesh.util.concatenate([socle, plot])
    with tempfile.TemporaryDirectory() as d:
        im = Image.open(RB.rendre([piece], ["#f4f2ee", "#ff6410"], vue="dessus", taille=(160, 120), coupe_z=2.0, dossier=Path(d))).convert("RGB")
        import numpy as np
        a = np.asarray(im).reshape(-1, 3).astype(int)
        orange = int(((a[:, 0] > 180) & (a[:, 1] > 60) & (a[:, 1] < 150) & (a[:, 2] < 90)).sum())
    verifie(orange > 50, f"le dessus est orange ({orange} pixels)")


def test_client_et_routes():
    srv = HTTPServer(("127.0.0.1", 0), FausseBoutique)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        try:
            B.Client(url, "mauvaise-cle").commandes()
            verifie(False, "une mauvaise cle doit etre refusee")
        except B.ErreurBoutique as e:
            verifie("plus autorise" in str(e), "message clair sur poste refuse")
        cl = B.Client(url, CLE)
        verifie(cl.commandes()[0]["numero"] == "AB12CD34", "liste des commandes")
        verifie(cl.prochain_rendu() is None, "file de rendus vide")
        import tempfile
        with tempfile.TemporaryDirectory() as dimg:
            d2 = B.logo_local(cl, {"logo_upload": "11111111-2222-3333-4444-555555555555"}, dimg)
            verifie(len(d2["logo_image_local"]) == 12 and (Path(dimg) / f"{d2['logo_image_local']}.img").read_bytes() == LOGO,
                    "logo du client depose dans data/images (format du moteur)")
        cl.agir("c-1", action="statut", statut="prete", suivi="6A123")
        verifie(FausseBoutique.journal[-1] == ("/api/atelier/commandes/c-1", {"action": "statut", "statut": "prete", "suivi": "6A123"}),
                "action transmise telle quelle")

        # routes de l'extension, montees sur une appli FastAPI de test (etat en memoire)
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        import server.ext.boutique_shw3d as ext
        etat = {"bobines": []}
        ctx = SimpleNamespace(lire=lambda: json.loads(json.dumps(etat)), ecrire=lambda d: etat.update(d), DATA=ICI / "data",
                              verrou=threading.Lock(), cao=threading.Lock())
        ext._FIL["lance"] = True                        # pas de fil de rendu dans le test
        app = FastAPI()
        ext.monter(app, ctx)
        t = TestClient(app, base_url="http://127.0.0.1")
        r = t.post("/api/boutique_shw3d/config", json={"url": url, "cle": CLE, "rendu_auto": False}).json()
        verifie(r["cle_definie"] and r["url"] == url and not r["rendu_auto"], "configuration enregistree (etat local)")
        verifie("cle" not in json.dumps(r).replace("cle_definie", ""), "la cle n'est jamais renvoyee a l'interface")
        verifie(t.post("/api/boutique_shw3d/config", json={"url": "http://exemple.com"}).status_code == 400, "https impose")
        c = t.get("/api/boutique_shw3d/commandes").json()
        verifie(c["commandes"][0]["proposition"]["atelier"] in ("steven", "hugo", "nico"), "atelier propose par la repartition")
        verifie(t.post("/api/boutique_shw3d/commandes/c-1/statut", json={"statut": "nimporte"}).status_code == 400, "statut inconnu refuse")
        verifie(t.post("/api/boutique_shw3d/commandes/c-1/statut", json={"statut": "prete", "suivi": "6A99"}).status_code == 200, "statut")
        img = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0 test").decode()
        verifie(t.post("/api/boutique_shw3d/commandes/c-1/photo", json={"image": img}).status_code == 200, "photo de fin")
        verifie(FausseBoutique.journal[-1][1]["action"] == "photo" and not FausseBoutique.journal[-1][1]["image"].startswith("data:"),
                "photo envoyee en base64 brut")
        h = t.get("/api/boutique_shw3d/etat", headers={"host": "exemple.com"})
        verifie(h.status_code == 403, "routes locales seulement")
    finally:
        srv.shutdown()


if __name__ == "__main__":
    t0 = time.time()
    test_logique()
    test_params_moteur()
    test_fabricable()
    test_rendu_deux_couleurs_a_la_hauteur()
    test_client_et_routes()
    print(f"OK : {ok} verifications ({time.time() - t0:.1f} s)")


def test_tournee_postale():
    from atelier.boutique import shw3d as B
    from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
    g, rot, par = B.plateaux(10, 85, 55)                   # K2 SE 220 x 215 : 6 cartes par plateau
    assert par == 6 and [len(x) for x in g] == [6, 4] and not rot
    for pos in g:
        assert all(abs(x) + 42.5 <= 110 and abs(y) + 27.5 <= 107.5 for x, y in pos)
    assert B.modele_du_metier("coiffeur / barbier", mo.tous()) == "coiffure"
    assert B.modele_du_metier("garage automobile", mo.tous()) == "mecanique"
    assert B.modele_du_metier("Tabac presse", mo.tous()) == "commerce"
    q = B.params_carte_postale(cn, mo, {"entreprise": "Au Petit Duc", "metier": "boulangerie", "ville": "Fontenay",
                                        "lien": "https://shw3d.pro/r/cewcae9"})
    assert q["nom"] == "Au Petit Duc" and q["lien"].endswith("/r/cewcae9") and q["qr"] == 1 and q["modele"] == "restaurant"


if __name__ == "__main__":
    test_tournee_postale()
    print("ok")


def test_pack_sans_qr_infabricable():
    from atelier.boutique import shw3d as B
    from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
    pack = [{"objet": "carte", "quantite": 1}, {"objet": "porte_cle", "quantite": 1}, {"objet": "support", "quantite": 1}]
    for cle in mo.MODELES:                 # tout le Pack Artisan se fabrique, QR coche sur la carte
        for d, _, _ in B.articles({**REGLAGES, "objet": "carte", "modele": cle, "qr": 1, "lien": "https://shw3d.pro/r/x",
                                   "pack": pack}, 1):
            q = B.params_moteur(cn, mo, d)
            inf = cn.generer({**q, "apercu": True})[0].metadata["infos"]
            assert not inf["bloquants"], (cle, d["objet"], inf["bloquants"])
            assert bool(q["qr"]) == (d["objet"] == "carte"), (cle, d["objet"])


def test_reservee_ams():
    from atelier.boutique import shw3d as B
    c = {"ams_requis": True, "atelier_impose": "hugo"}
    assert "réservée à l'atelier de Hugo" in B.reservee_ailleurs(c, "steven")
    assert B.reservee_ailleurs(c, "hugo") is None
    assert B.reservee_ailleurs({"ams_requis": False, "atelier_impose": None}, "steven") is None
    # cartes de tournee : couleurs « a la hauteur », imprimables chez Steven
    from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
    q = B.params_carte_postale(cn, mo, {"entreprise": "A", "metier": "restaurant", "ville": "F", "lien": "https://shw3d.pro/r/x"})
    assert q["couleurs"] == "hauteur"


def test_pauses_manuelles():
    from atelier.boutique import shw3d as B
    from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
    q = B.params_carte_postale(cn, mo, {"entreprise": "A", "metier": "coiffeur", "ville": "F", "lien": "https://shw3d.pro/r/x"})
    assert q["couleurs"] == "hauteur"                      # jamais de changement automatique de couleur
    ps = B.pauses_plateau([cn.infos(q)["impression"]] * 2)
    # cartes de tournee : QR au recto (8f9c01e) -> puce NFC puis UN changement de couleur ; QR au verso -> semelle :
    # couleur a 0,6 mm, puce NFC, couleur du dessus. Dans les deux cas, pauses dans l'ordre des hauteurs.
    types = [p["type"] for p in ps]
    assert types in (["pose", "couleur"], ["couleur", "pose", "couleur"]), ps
    assert [p["z_mm"] for p in ps] == sorted(p["z_mm"] for p in ps) and [p["ordre"] for p in ps] == list(range(1, len(ps) + 1))
    assert q["qr_clair"] in ("corps", "decor") and cn.infos(q).get("qr")      # QR present et lisible tel quel


if __name__ == "__main__":
    test_pack_sans_qr_infabricable()
    print("ok packs")
    test_reservee_ams()
    print("ok ams")
    test_pauses_manuelles()
    print("ok pauses")


def test_cartes_sans_defaut():
    """Les noms de la tournee de Val de Fontenay qui sortaient ratees (nom hors de la carte, texte colle au logo,
    picto sur le metier) : chacune doit trouver une version sans defaut, jamais ratee sur un plateau."""
    from atelier.boutique import shw3d as B
    from atelier.produits import cartes_nfc as cn, cartes_nfc_modeles as mo
    for e, m in [("Celestine Coiffure", "coiffeur / barbier"), ("Car Clean Bio", "garage automobile"),
                 ("L'Atelier Gourmet", "restaurant"), ("Gt Val Fontenay", "restaurant")]:
        q, rem, df = B.carte_postale_sure(cn, mo, {"entreprise": e, "metier": m, "ville": "Fontenay-sous-Bois",
                                                   "lien": "https://shw3d.pro/r/abcdefg"})
        assert not df, (e, df)
        assert q["nom"] == e and float(q["texte_taille"]) >= B.TEXTE_MIN
    assert B.defauts(["Le logo a été réduit à 90 % pour laisser le texte lisible sans chevauchement."]) == []
    assert B.defauts(["Le logo chevauche le texte (recto) : déplace l'un des deux."])


if __name__ == "__main__":
    test_cartes_sans_defaut()
    print("ok cartes")
