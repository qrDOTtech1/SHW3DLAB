"""Marque-pages (atelier/noyau/marque_pages.py) : preuves sur la geometrie reelle, sur le calcul de la lame et par l'API.
Aucune imprimante, aucune donnee reelle touchee : l'API tourne sur une COPIE du dossier data.

    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_marque_pages.py             tout (~3 min)
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_marque_pages.py dessin      catalogue, reglages, plan 2D
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_marque_pages.py preuves     chaque modele : etanche, un seul tenant, plateau,
                                                                                  0.4 mm mini, aucun surplomb (preuves independantes)
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_marque_pages.py variantes   styles, pinces, texte, polices, bicolore, extremes
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_marque_pages.py flexion     contrainte de la lame et de la languette
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_marque_pages.py api         generation par l'API, objet utilisable par la scene
"""
import hashlib
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

import numpy as np  # noqa: E402

RES = []
PLATEAU = (220.0, 215.0)
ATTENDUS = ("loch", "lampe", "requin", "pieuvre", "chat", "escargot", "periscope", "main")


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond), detail))
    print(("OK   " if cond else "ECHEC") + f" {nom} {detail}", flush=True)


def _solide(ms):
    """Ce qui s'imprime : le corps, ou corps + details (poses au fond de leur logement, faces confondues)."""
    from atelier.noyau.c3d import vers_manifold
    sols = [vers_manifold(m) for m in ms]
    return sols[0] if len(sols) == 1 else sols[0] + sols[1] + sols[1].translate((0, 0, -0.02))


def preuves(nom, ms, q, inf, relief_plein=True):
    """Preuves INDEPENDANTES de mp.controles() : composantes connexes par trimesh, et tranches horizontalles comme un
    trancheur (toute couche doit etre contenue dans celle du dessous ; ce qui existe au plateau existe encore a 0.39 mm)."""
    import trimesh
    from atelier.noyau import marque_pages as mp
    corps = ms[0]
    e = q["epaisseur"]
    check(f"{nom} : maillage etanche", all(m.is_watertight and m.is_winding_consistent and m.volume > 0 for m in ms),
          f"{[len(m.faces) for m in ms]} triangles")
    sol = _solide(ms)
    tout = trimesh.Trimesh(*[np.asarray(a) for a in (sol.to_mesh().vert_properties[:, :3], sol.to_mesh().tri_verts)], process=True)
    gros = [c for c in tout.split(only_watertight=False) if abs(c.volume) > 0.02]
    check(f"{nom} : un seul tenant", len(gros) == 1, f"{len(gros)} morceau(x)")
    ext = tout.extents
    check(f"{nom} : tient sur le plateau 220 x 215", ext[0] <= PLATEAU[0] and ext[1] <= PLATEAU[1], f"{ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.2f} mm")
    check(f"{nom} : pose sur le plateau", abs(tout.bounds[0][2]) < 1e-6, f"z mini {tout.bounds[0][2]:.4f}")
    # --- aucune epaisseur sous 0.4 mm : la coupe a 0.39 mm couvre tout ce qui touche le plateau
    bas, a039 = mp._coupe(sol, 0.02), mp._coupe(sol, 0.39)
    manque = bas.difference(a039.buffer(0.02)).area
    check(f"{nom} : aucune epaisseur sous 0.4 mm", manque < 0.05 and a039.difference(bas.buffer(0.02)).area < 0.05,
          f"{manque:.4f} mm2 plus fins que 0.39 mm sur {bas.area:.0f} mm2")
    # --- aucun surplomb : chaque couche de 0.12 mm est portee par la couche du dessous
    zs = np.arange(0.06, ext[2] - 0.01, 0.12)
    coupes = [mp._coupe(sol, float(z)) for z in zs]
    pire = max((b.difference(a.buffer(0.03)).area for a, b in zip(coupes, coupes[1:])), default=0.0)
    check(f"{nom} : aucun surplomb (couche contenue dans la precedente)", pire < 0.05, f"pire debord {pire:.4f} mm2 sur {len(coupes)} couches")
    # --- la lame a bien l'epaisseur demandee et rien ne depasse d'elle dans le livre (hors texte en relief)
    y_livre = tout.bounds[0][1] + q["longueur"]                       # bord superieur des pages dans le repere du maillage
    dessous, dessus = mp._coupe(sol, e - 0.02), mp._coupe(sol, e + 0.02)
    from shapely.geometry import box
    dans_livre = box(-500, -500, 500, y_livre - 0.05)
    lame_mesuree = dessous.intersection(dans_livre).area
    lame_voulue = q["largeur"] * q["longueur"]
    check(f"{nom} : lame de {e} mm", lame_mesuree > 0.75 * lame_voulue, f"{lame_mesuree:.0f} mm2 a z = {e - 0.02:.2f} (rectangle {lame_voulue:.0f})")
    if not q["texte"] or q["texte_style"] == "grave":
        check(f"{nom} : rien de plus epais que la lame dans le livre", dessus.intersection(dans_livre).area < 0.05,
              f"{dessus.intersection(dans_livre).area:.3f} mm2 au-dessus de {e} mm")
    # --- ca depasse du livre de la hauteur annoncee, et c'est en relief (pas une silhouette plate)
    dep = tout.bounds[1][1] - y_livre
    check(f"{nom} : depasse du livre", abs(dep - inf["depasse_mm"]) < 0.4 and dep >= 15, f"{dep:.1f} mm mesures, {inf['depasse_mm']} annonces")
    if relief_plein:
        check(f"{nom} : relief de {q['relief']} mm", abs(ext[2] - q["relief"]) < 0.06, f"hauteur {ext[2]:.2f} mm")
    if q["style"] == "bombe" and relief_plein:
        a1, a2, a3 = (mp._coupe(sol, z).area for z in (e + 0.3, 0.55 * ext[2], 0.9 * ext[2]))
        check(f"{nom} : relief bombe (les couches retrecissent en montant)", a1 > 1.05 * a2 and a2 > 1.3 * a3 > 0,
              f"{a1:.0f} > {a2:.0f} > {a3:.0f} mm2")
    return tout


# ====================================================================== 1. catalogue, reglages, plan 2D
def test_dessin():
    from atelier.noyau import marque_pages as mp
    from atelier.impression.indices import VOCABULAIRE
    cat = mp.catalogue()
    check("catalogue : les 8 modeles", all(m in cat["modeles"] for m in ATTENDUS), ", ".join(cat["modeles"]))
    check("catalogue : monstre du loch et lampe + au moins 4 autres", len(cat["modeles"]) >= 6)
    check("catalogue : formats, styles, pinces, bicolore", all(cat[k] for k in ("formats", "styles", "pinces", "bicolore")))
    sans_remarque, dans_bornes = [], True
    for m in mp.MODELES:
        for f in mp.FORMATS:
            d = mp.defauts(m, f)
            pl = mp.plan(d)
            if pl["remarques"]:
                sans_remarque.append((m, f, pl["remarques"]))
            dans_bornes &= 0.5 <= d["epaisseur"] <= 0.8 and 20 <= d["largeur"] <= 200 and 50 <= d["longueur"] <= 180
            dans_bornes &= d["largeur"] <= mp.FORMATS[f][1] and d["longueur"] < mp.FORMATS[f][2]
    check("reglages par defaut : aucun avertissement, pour chaque modele et chaque livre", not sans_remarque, str(sans_remarque[:2]))
    check("reglages par defaut : lame plus petite que le livre", dans_bornes)
    # le monstre du loch : cou, bosse(s), queue ; l'ecart suit la largeur de la lame (donc du livre)
    for nb, n_el in ((1, 3), (2, 4)):
        els = mp.plan({"modele": "loch", "nombre": nb})["elements"]
        check(f"loch : {nb} bosse(s) = {n_el} elements", [e.nom for e in els] == ["cou"] + ["bosse"] * nb + ["queue"], str([e.nom for e in els]))
    ecarts = []
    for larg in (110, 150, 190):
        els = mp.plan({"modele": "loch", "largeur": larg, "depasse": 50})["elements"]
        haut = [e.poly.intersection(__import__("shapely").geometry.box(-500, 0.5, 500, 500)) for e in els]
        ecarts.append((haut[1].bounds[0] - haut[0].bounds[2], haut[2].bounds[0] - haut[1].bounds[2]))
    check("loch : les espaces entre cou, bosse et queue grandissent avec la largeur du livre",
          all(a[0] < b[0] and a[1] < b[1] for a, b in zip(ecarts, ecarts[1:])) and min(min(e) for e in ecarts) > 2.0,
          " / ".join(f"{a:.1f} et {b:.1f} mm" for a, b in ecarts))
    # reglages bornes, erreurs claires
    q = mp.reglages({"modele": "chat", "epaisseur": 5, "relief": 99, "depasse": 500, "longueur": 1})
    check("reglages : valeurs bornees", q["epaisseur"] == 1.0 and q["relief"] == 6.0 and q["depasse"] == 95 and q["longueur"] == 50, str(q))
    for mauvais, nom in (({"modele": "licorne"}, "modele inconnu"), ({"format": "A0"}, "format inconnu"), ({"style": "x"}, "style inconnu"),
                         ({"epaisseur": "abc"}, "nombre invalide"), ({"texte": "\u65e5\u672c"}, "caractere absent de la police")):
        try:
            mp.plan(mauvais)
            check(f"erreur claire : {nom}", False, "aucune erreur")
        except ValueError as e:
            check(f"erreur claire : {nom}", True, str(e)[:70])
    # les indices d'impression parlent le vocabulaire commun
    imp = mp.infos({"modele": "loch"})["impression"]
    check("indices d'impression : vocabulaire de atelier/impression/indices.py", all(k in VOCABULAIRE for k in imp), ", ".join(imp))
    check("indices : lame fine = 100 % de remplissage, premiere couche soignee, a plat, sans support",
          imp["remplissage_pct"] == 100 and imp["premiere_couche_soignee"] is True and imp["supports"] is False and imp["orientation"] == "a_plat")
    for e in (0.5, 0.6, 0.7, 0.8):
        i = mp.infos({"modele": "main", "epaisseur": e})["impression"]
        n = e / i["couche_mm"]
        check(f"indices : lame de {e} mm = nombre entier de couches", abs(n - round(n)) < 1e-6 and i["dessus_dessous"] == round(n),
              f"{i['dessus_dessous']} couches de {i['couche_mm']} mm")


# ====================================================================== 2. chaque modele : preuves d'imprimabilite
def test_preuves():
    from atelier.noyau import marque_pages as mp
    for m in mp.MODELES:
        t = time.time()
        ms = mp.marque_page({"modele": m})
        inf = ms[0].metadata["infos"]
        check(f"{m} : genere en une piece", len(ms) == 1 and inf["pieces"] == 1, f"{time.time() - t:.1f} s, {inf['dimensions_mm']} mm")
        check(f"{m} : maillage leger pour la scene et le trancheur", len(ms[0].faces) < 100000, f"{len(ms[0].faces)} triangles")
        preuves(m, ms, inf["reglages"], inf)
        c = mp.controles(ms)
        check(f"{m} : controles du module (cloisons >= 0.4 mm dans le plan, surplombs par les normales)", c["ok"],
              "" if c["ok"] else str({k: v for k, v in c.items() if k != "dimensions_mm"}))
        check(f"{m} : indices d'impression attaches au maillage", ms[0].metadata["impression"]["remplissage_pct"] == 100)
    for f in mp.FORMATS:                                   # tous les livres, modele le plus large
        ms = mp.marque_page({"modele": "loch", "format": f})
        preuves(f"loch / {f}", ms, ms[0].metadata["infos"]["reglages"], ms[0].metadata["infos"])


# ====================================================================== 3. variantes
def test_variantes():
    from atelier.noyau import marque_pages as mp
    from atelier.produits.porte_cles import POLICES

    def essai(nom, p, relief_plein=True):
        ms = mp.marque_page(p)
        inf = ms[0].metadata["infos"]
        preuves(nom, ms, inf["reglages"], inf, relief_plein)
        c = mp.controles(ms)
        check(f"{nom} : controles du module", c["ok"], "" if c["ok"] else str(c))
        return ms, inf

    for style in ("gradins", "plat"):
        for m in ("loch", "lampe", "chat"):
            essai(f"{m} {style}", {"modele": m, "style": style}, relief_plein=style != "plat")
    v0 = mp.marque_page({"modele": "requin"})[0].volume
    for pince in ("languette", "fente"):
        ms, inf = essai(f"requin {pince}", {"modele": "requin", "pince": pince})
        check(f"requin {pince} : la decoupe existe et la pince est calculee", ms[0].volume < v0 - 5 and inf["pince"]["securite"] > 2,
              f"-{v0 - ms[0].volume:.0f} mm3, {inf['pince']['contrainte_mpa']} MPa, marge x {inf['pince']['securite']}")
    # texte : grave = de la matiere en moins, relief = de la matiere en plus ; toutes les polices
    ms, inf = essai("chat texte grave", {"modele": "chat", "texte": "Steven"})
    vg = ms[0].volume
    v_sans = mp.marque_page({"modele": "chat"})[0].volume
    ms, inf_r = essai("chat texte relief", {"modele": "chat", "texte": "Steven", "texte_style": "relief"})
    check("texte grave puis en relief", vg < v_sans - 3 < v_sans + 3 < ms[0].volume, f"{vg:.0f} < {v_sans:.0f} < {ms[0].volume:.0f} mm3")
    check("texte : lettres lisibles", inf["texte"]["hauteur_lettres_mm"] >= 6 and inf["texte"]["profondeur_mm"] >= 0.15, str(inf["texte"]))
    ko = []
    for pol in POLICES:
        try:
            ms = mp.marque_page({"modele": "main", "texte": "L\u00e9a", "police": pol, "apercu": True})
            if not mp.controles(ms)["ok"]:
                ko.append(pol)
        except Exception as ex:                             # noqa: BLE001
            ko.append(f"{pol} : {ex}")
    check(f"texte : les {len(POLICES)} polices de l'atelier", not ko, str(ko))
    # bicolore
    for m in mp.MODELES:
        ms = mp.marque_page({"modele": m, "bicolore": "details", "texte": "Hugo"})
        inf = ms[0].metadata["infos"]
        c = mp.controles(ms)
        imp = inf["impression"]
        check(f"{m} bicolore details : 2 corps emboites sans chevauchement, ensemble imprimable",
              len(ms) == 2 and ms[1].volume > 1 and c["ok"] and c["chevauchement_mm3"] < 0.05 and len(imp.get("couleurs", [])) == 2,
              f"details {ms[1].volume:.0f} mm3, chevauchement {c['chevauchement_mm3']} mm3")
    ms, inf = essai("pieuvre bicolore hauteur", {"modele": "pieuvre", "bicolore": "hauteur", "epaisseur": 0.8})
    check("bicolore hauteur : changement de filament a l'epaisseur de la lame", inf["impression"]["changement_couleur_z"] == [0.8]
          and len(ms) == 1 and len(inf["impression"]["couleurs"]) == 2, str(inf["impression"].get("changement_couleur_z")))
    # nombre d'elements, extremes
    for n in (2, 3, 4, 5):
        essai(f"pieuvre {n} tentacules", {"modele": "pieuvre", "nombre": n})
    essai("loch 2 bosses", {"modele": "loch", "nombre": 2})
    for m in mp.MODELES:
        ms, inf = essai(f"{m} au plus grand", {"modele": m, "epaisseur": 0.8, "relief": 6, "depasse": 95, "largeur": 200, "longueur": 180},
                        relief_plein=False)
        ms, inf = essai(f"{m} au plus petit", {"modele": m, "depasse": 20, "largeur": 20, "longueur": 50, "relief": 1.2}, relief_plein=False)
        adapte = inf["reglages"]["largeur"] != 20 or inf["reglages"]["longueur"] != 50 or abs(inf["depasse_mm"] - 20) > 0.5
        check(f"{m} au plus petit : l'utilisateur est prevenu de ce qui a ete adapte", bool(inf["remarques"]) == adapte,
              " ".join(inf["remarques"])[:90] or "rien a adapter")


# ====================================================================== 4. la lame plie sans casser
def test_flexion():
    from atelier.noyau import marque_pages as mp
    # flexion cylindrique d'une plaque mince courbee au rayon R : sigma = E.t / (2.R.(1 - nu2))
    for mat, e in (("PLA", 0.5), ("PLA", 0.6), ("PLA", 0.8), ("PETG", 0.6), ("PETG", 0.8)):
        f = mp.contrainte_flexion(e, 40.0, mat)
        E, lim = mp.MECA[mat]["E"], mp.MECA[mat]["limite"]
        attendu = E * e / (2 * 40.0 * (1 - mp.POISSON ** 2))
        check(f"flexion {mat} {e} mm au rayon 40 mm", abs(f["contrainte_mpa"] - attendu) < 0.06 and abs(f["securite"] - lim / attendu) < 0.01,
              f"{f['contrainte_mpa']} MPa, limite {lim} MPa, marge x {f['securite']}")
        r = f["rayon_mini_mm"]                              # au rayon mini conseille, la contrainte vaut la moitie de la limite
        check(f"flexion {mat} {e} mm : rayon mini (securite 2)", abs(E * e / (2 * r * (1 - mp.POISSON ** 2)) - lim / 2) < 0.1, f"{r} mm")
    check("flexion : la lame par defaut (0.6 mm, PLA) reste sous la limite elastique quand elle suit la page",
          mp.contrainte_flexion(0.6, mp.RAYON_PAGE, "PLA")["securite"] >= 1.5, str(mp.contrainte_flexion(0.6, mp.RAYON_PAGE, "PLA")))
    check("flexion : plus fin = moins de contrainte", mp.contrainte_flexion(0.5)["contrainte_mpa"] < mp.contrainte_flexion(0.6)["contrainte_mpa"]
          < mp.contrainte_flexion(0.8)["contrainte_mpa"])
    for e in (0.5, 0.6, 0.7, 0.8):                          # la matiere conseillee tient la courbure avec une marge de 1.5
        i = mp.infos({"modele": "main", "epaisseur": e})
        mat = i["impression"]["matiere"]
        s = mp.contrainte_flexion(e, mp.RAYON_PAGE, mat)["securite"]
        check(f"flexion : lame de {e} mm, matiere conseillee {mat}", s >= 1.5, f"marge x {s}")
    # languette = poutre encastree : effort F en bout, fleche f = F.L3 / (3.E.I), sigma = M.(t/2) / I
    E, t, L, fl, b = mp.MECA["PLA"]["E"], 0.6, 40.0, 0.9, 20.0
    inertie = b * t ** 3 / 12
    F = 3 * E * inertie * fl / L ** 3
    sigma = F * L * (t / 2) / inertie
    lg = mp.contrainte_languette(t, L, fl, "PLA")
    check("languette : meme contrainte que la poutre encastree calculee a part", abs(lg["contrainte_mpa"] - sigma) < 0.01,
          f"{lg['contrainte_mpa']} MPa (calcul a part {sigma:.3f} MPa), effort en bout {F * 1000:.0f} mN")
    for m in ("loch", "main"):
        for pince in ("languette", "fente"):
            p = mp.infos({"modele": m, "pince": pince})["pince"]
            check(f"{m} {pince} : la pince s'ouvre sans dommage", p["securite"] >= 3, f"{p['longueur_mm']} mm, {p['contrainte_mpa']} MPa, marge x {p['securite']}")


# ====================================================================== 5. par l'API (copie des donnees)
def test_api():
    import trimesh
    reel = ICI / "data" / "atelier.json"
    sha = hashlib.sha256(reel.read_bytes()).hexdigest() if reel.exists() else None
    tmp = Path(tempfile.mkdtemp(prefix="shw_mp_"))
    if reel.exists():
        shutil.copy(reel, tmp / "atelier.json")
    os.environ["SHW_DATA"] = str(tmp)                      # jamais les vraies donnees
    os.environ["SHW_SYNCHRO"] = "0"
    crees = []
    try:
        from fastapi.testclient import TestClient
        import server.app as sa
        check("API : l'instance de test n'utilise pas data/", Path(sa.DATA).resolve() == tmp.resolve(), str(sa.DATA))
        c = TestClient(sa.app)
        ext = c.get("/api/extensions").json()
        check("API : extension marque_pages chargee", "marque_pages" in ext["chargees"] and "marque_pages" not in ext["erreurs"], str(ext["erreurs"])[:200])
        cat = c.get("/api/marque_pages/catalogue").json()
        check("API : catalogue (modeles + reglages par defaut par livre)", all(m in cat["modeles"] for m in ATTENDUS)
              and cat["defauts"]["loch"]["roman"]["largeur"] > 0)
        from atelier.noyau.c3d import GENERATEURS
        check("generateur enregistre dans GENERATEURS", GENERATEURS.get("marque_page") == "Marque-page")
        for m in cat["modeles"]:
            r = c.post("/api/c3d/generer", json={"nom": "marque_page", "params": {"modele": m}})
            ok = r.status_code == 200 and len(r.json()["objets"]) == 1
            o = r.json()["objets"][0] if ok else {}
            crees += [x["fichier"] for x in r.json().get("objets", [])] if r.status_code == 200 else []
            a = o.get("analyse", {})
            check(f"API : {m} genere", ok and a.get("etanche") and a.get("tient_plateau"), f"{a.get('dimensions_mm')} mm, {a.get('poids_g')} g")
            if not ok:
                continue
            # l'objet est celui que la scene charge (/c3d/<id>.stl) et que ses outils relisent (matrice de la scene)
            stl = c.get(f"/c3d/{o['fichier']}.stl")
            mesh = trimesh.load(sa.C3D_DIR / f"{o['fichier']}.ply", force="mesh", process=False)    # le fichier exact relu par les outils
            T = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 30, -10, 0, 1]             # deplace sur le plateau, comme dans la scene
            an = c.post("/api/c3d/outil", json={"outil": "analyser", "objets": [{"fichier": o["fichier"], "matrice": T}], "params": {}})
            check(f"API : {m} arrive comme objet de la scene", stl.status_code == 200 and len(stl.content) > 10000 and mesh.is_watertight
                  and an.status_code == 200 and an.json()["analyse"]["etanche"], f"STL {len(stl.content) // 1024} ko, {len(mesh.faces)} triangles")
        r = c.post("/api/c3d/generer", json={"nom": "marque_page", "params": {"modele": "chat", "bicolore": "details", "texte": "L\u00e9a", "pince": "languette"}})
        crees += [x["fichier"] for x in r.json().get("objets", [])] if r.status_code == 200 else []
        check("API : bicolore details = 2 objets (corps + details)", r.status_code == 200 and len(r.json()["objets"]) == 2)
        r = c.post("/api/c3d/generer", json={"nom": "marque_page", "params": {"modele": "loch", "apercu": True}})
        crees += [x["fichier"] for x in r.json().get("objets", [])] if r.status_code == 200 else []
        check("API : apercu (maillage leger pour la fenetre)", r.status_code == 200 and r.json()["objets"][0]["analyse"]["etanche"],
              f"{r.json()['objets'][0]['analyse']['triangles']} triangles")
        i = c.post("/api/marque_pages/infos", json={"params": {"modele": "loch", "texte": "Steven", "pince": "languette"}, "controles": True})
        j = i.json() if i.status_code == 200 else {}
        check("API : bilan (flexion, pince, texte, indices d'impression, controles)", i.status_code == 200 and j["controles"]["ok"]
              and j["flexion"]["PLA"]["securite"] > 1.5 and j["impression"]["remplissage_pct"] == 100 and j["pince"]["securite"] > 3,
              f"{j.get('dimensions_mm')} mm")
        for route, corps in (("/api/c3d/generer", {"nom": "marque_page", "params": {"modele": "licorne"}}),
                             ("/api/marque_pages/infos", {"params": {"modele": "licorne"}})):
            r = c.post(route, json=corps)
            check(f"API : modele inconnu refuse proprement ({route})", r.status_code == 400 and "inconnu" in r.json()["detail"], r.text[:80])
    finally:
        try:
            for fid in crees:                               # ne retire que les fichiers crees par ce test
                for suf in (".stl", ".ply"):
                    (sa.C3D_DIR / f"{fid}{suf}").unlink(missing_ok=True)
        except Exception:                                   # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    if sha:
        check("API : data/atelier.json reel intact", hashlib.sha256(reel.read_bytes()).hexdigest() == sha)


PARTIES = {"dessin": test_dessin, "preuves": test_preuves, "variantes": test_variantes, "flexion": test_flexion, "api": test_api}


def main(args):
    t = time.time()
    for nom in (args or list(PARTIES)):
        print(f"\n===== {nom} =====", flush=True)
        PARTIES[nom]()
    n_ok = sum(1 for _, o, _ in RES if o)
    print(f"\n{n_ok} / {len(RES)} verifications OK en {time.time() - t:.0f} s")
    for nom, o, d in RES:
        if not o:
            print("  ECHEC :", nom, d)
    return 0 if n_ok == len(RES) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
