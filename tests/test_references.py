"""Tests des REFERENCES DE PIECE + CLIENT (atelier/impression/references.py) : compteur par poste sans collision,
fusion des deux postes, corrections, pre-remplissage, nom lisible, etiquetage G-code / 3MF, migration sans renommer,
galerie / suivi (recherche + filtre client), petite liste des clients, routes. Aucune imprimante.

    python tests/test_references.py
"""
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.impression import galerie, historique as H, references as REF  # noqa: E402

OK = 0


def ok(c, m):
    global OK
    assert c, m
    OK += 1


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    base = td / "bases" / "references"
    S, Hu = REF.Registre(base, "steven"), REF.Registre(base, "hugo")

    # compteur par poste, sans collision
    a, b, c = S.nouvelle("porte_cle"), S.nouvelle("porte_cle"), Hu.nouvelle("carte_nfc")
    ok(a["reference"] == "SHW-S-0001" and b["reference"] == "SHW-S-0002", f"compteur Steven {a} {b}")
    ok(c["reference"] == "SHW-H-0001", "compteur Hugo separe")
    ok(sorted(p.name for p in base.iterdir()) == ["refs_hugo.json", "refs_steven.json"], "un fichier par poste")
    ok(len(S.tout()) == 3 and len(Hu.tout()) == 3, "les deux postes voient tout")
    ok(REF.Registre(base, "inconnu").lettre == "S", "atelier inconnu -> Steven")
    f = json.loads((base / "refs_steven.json").read_text(encoding="utf8"))
    f["refs"].pop("SHW-S-0002")
    (base / "refs_steven.json").write_text(json.dumps(f), encoding="utf8")
    ok(S.nouvelle()["reference"] == "SHW-S-0003", "jamais un numero reutilise")

    # corrections croisees : la plus recente gagne, chaque poste n'ecrit que son fichier
    avant = (base / "refs_hugo.json").read_text(encoding="utf8")
    S.modifier("SHW-H-0001", client="Marie Curie", entreprise="Radium SA")
    ok((base / "refs_hugo.json").read_text(encoding="utf8") == avant, "fichier de Hugo intact")
    ok(Hu.info("SHW-H-0001")["client"] == "Marie Curie", "correction de Steven vue chez Hugo")
    Hu.modifier("SHW-H-0001", client="Marie C.")
    ok(S.info("SHW-H-0001")["client"] == "Marie C." and S.info("SHW-H-0001")["entreprise"] == "Radium SA",
       "correction plus recente de Hugo gagne")
    for mauvais in ("x", "SHW-S-9999"):
        try:
            S.modifier(mauvais, client="z")
            ok(False, "reference invalide acceptee")
        except (ValueError, KeyError):
            ok(True, "")

    # pre-remplissage evident
    p = REF.client_de_params("carte_nfc", {"nom": "Steven Franco", "ligne2": "Fondateur · SHW Studio"})
    ok(p["client"] == "Steven Franco" and p["entreprise"] == "SHW Studio", f"carte NFC {p}")
    p = REF.client_de_params("porte_cle", {"noms": ["Lina"]})
    ok(p["perso"] == "Lina" and p["client"] == "Lina", f"porte-cle {p}")
    ok(REF.client_de_params("porte_cle", {"noms": ["A", "B"]})["client"] == "", "plusieurs prenoms : pas de client devine")
    ok(REF.client_de_params("creation", None) == {"perso": "", "client": "", "entreprise": ""}, "rien d'evident")

    # nom lisible + nom court
    n = REF.nom_lisible({"produit": "carte_nfc", "client": "Steven Franco", "entreprise": "SHW Studio"}, "fin")
    ok(n == "Carte NFC · Steven Franco · SHW Studio · Fine", n)
    ok(REF.nom_court("Porte-clés", "Élodie_x") == "Porte-cles-Elodie-x", REF.nom_court("Porte-clés", "Élodie_x"))

    # job : attribution a la generation, lecture ensuite, source partagee (projet Creation 3D)
    jobs = td / "jobs"
    j1 = jobs / "j1"
    j1.mkdir(parents=True)
    (j1 / "meta.json").write_text(json.dumps({"produit": "porte_cle"}), encoding="utf8")
    i1 = REF.assurer_job(S, j1, "porte_cle", {"noms": ["Lina"]})
    ok(REF.FORMAT.match(i1["reference"]) and i1["client"] == "Lina", f"job {i1}")
    ok(REF.assurer_job(S, j1)["reference"] == i1["reference"], "meme reference au 2e appel")
    ok(json.loads((j1 / "meta.json").read_text(encoding="utf8"))["produit"] == "porte_cle", "produit garde")
    (jobs / "p1").mkdir()
    (jobs / "p2").mkdir()
    r1 = REF.assurer_job(S, jobs / "p1", "creation", source="projet:abc", perso="Vase")
    r2 = REF.assurer_job(S, jobs / "p2", "creation", source="projet:abc")
    ok(r1["reference"] == r2["reference"], "meme projet Creation 3D -> meme reference")
    ch = REF.changer_client_job(S, j1, "Lina Dupont", "Fleurs & Co")
    ok(ch["client"] == "Lina Dupont" and REF.lire_job(j1)["entreprise"] == "Fleurs & Co", "client modifie")
    ok(REF.assurer_job(Hu, j1)["client"] == "Lina Dupont", "vu de l'autre poste")

    # etiquetage G-code (en tete + nom), fiche qui suit, pas de double etiquette
    g = j1 / "b1_1_fin.gcode"
    g.write_bytes(b";FLAVOR:Marlin\r\n;TIME:100\r\nG1 X1\r\n")
    g.with_name(g.name + ".meta.json").write_text("{}", encoding="utf8")
    info = dict(REF.assurer_job(S, j1))
    info["nom"] = REF.nom_lisible(info, "fin")
    g2 = REF.etiqueter(g, info)
    ok(not g.exists() and g2.name.startswith("Porte-cles-Lina_" + info["reference"] + "_b1_1_fin"), g2.name)
    t = g2.read_bytes()
    ok(t.startswith(b"; SHW reference: " + info["reference"].encode()) and b"Lina Dupont / Fleurs & Co" in t[:300],
       "commentaire en tete")
    ok(t.endswith(b";FLAVOR:Marlin\r\n;TIME:100\r\nG1 X1\r\n"), "G-code d'origine intact, octet pour octet")
    ok(g2.with_name(g2.name + ".meta.json").exists(), "fiche meta renommee avec le fichier")
    ok(REF.etiqueter(g2, info) == g2 and g2.read_bytes() == t, "deja etiquete : rien ne bouge")
    ok(REF.ref_du_nom(g2.name) == info["reference"] and REF.sans_prefixe(g2.name) == "b1_1_fin.gcode", "relecture du nom")
    ok(galerie._sans_ref(g2.name) == "b1_1_fin.gcode", "galerie retrouve plateau + qualite")

    # etiquetage 3MF : fichier a part, plate_1.gcode intouche
    m3 = jobs / "p1" / "piece.gcode.3mf"
    with zipfile.ZipFile(m3, "w") as z:
        z.writestr("Metadata/plate_1.gcode", "G1 X1\n")
    m3b = REF.etiqueter(m3, dict(r1, nom="x"))
    with zipfile.ZipFile(m3b) as z:
        ok(z.read("Metadata/plate_1.gcode") == b"G1 X1\n" and r1["reference"] in z.read("Metadata/shw_reference.txt").decode(),
           "3MF : reference a part, G-code du plateau intact")
    ok(m3b.name.endswith("_piece.gcode.3mf") and r1["reference"] in m3b.name, m3b.name)

    # migration : job ancien sans reference -> reference a la volee, fichiers non renommes
    vieux = jobs / "vieux"
    vieux.mkdir()
    (vieux / "b1_1_normal.gcode").write_text(";TIME:60\nG1 X1\n", encoding="utf8")
    cartes = galerie.lister(jobs, [], [], 50)
    cartes = REF.completer_cartes(S, jobs, cartes)
    cv = next(c for c in cartes if c["job"] == "vieux")
    ok(REF.FORMAT.match(cv["reference"]) and (vieux / "b1_1_normal.gcode").exists(), "migration sans renommer")
    ok(REF.lire_job(vieux)["reference"] == cv["reference"], "reference ecrite dans meta.json du job")
    cl = next(c for c in cartes if c["job"] == "j1")
    ok(cl["nom"] == "Porte-clés · Lina · Lina Dupont · Fleurs & Co · Fine", cl["nom"])
    ok([c["job"] for c in REF.filtrer_cartes(cartes, client="fleurs")] == ["j1"], "filtre client galerie")
    ok([c["job"] for c in REF.filtrer_cartes(cartes, q=cv["reference"].lower())] == ["vieux"], "recherche par reference")

    # suivi : reference + client sur la ligne, recherche + filtre
    J = [{"ts": 1000, "genre": "lancement", "imprimante": "k2", "nom": "K2", "fichier": cl["fichier"], "job": "j1"}]
    L = H.construire(J, {}, [], cartes, None, None, 2000)
    ok(L[0]["reference"] == cl["reference"] and L[0]["client"] == "Lina Dupont", "ligne du suivi")
    ok(len(H.filtrer(L, client="lina")) == 1 and not H.filtrer(L, client="marie"), "filtre client du suivi")
    ok(len(H.filtrer(L, q=cl["reference"].lower())) == 1, "recherche reference du suivi")

    # petite liste des clients
    cs = S.clients()
    ok(any(x["client"] == "Lina Dupont" and x["entreprise"] == "Fleurs & Co" and x["pieces"] == 1 for x in cs), f"{cs}")
    ok(any(x["client"] == "Marie C." for x in cs), "client de l'autre poste dans la liste")

    # dossier d'envoi Nico : reference + client dans le README
    from atelier.ateliers import envoi as E
    ok("SHW-S-0001" in E._readme({"reference": "N1", "destinataire": {"nom": "Nico"}, "expediteur": {"nom": "S"},
                                    "cree": 0}, [{"nom": "x", "machine_nom": "UV", "quantite": 1, "matiere": "", "couleurs": "",
                                                  "dimensions_mm": [], "finitions": "", "fichiers": [], "notes": [],
                                                  "reference": "SHW-S-0001", "client": "Lina"}]), "README Nico")

# routes (instance de test, aucune imprimante)
try:
    import os
    with tempfile.TemporaryDirectory() as td2:
        os.environ["SHW_DATA"], os.environ["SHW_SYNCHRO"] = td2, "0"
        from fastapi.testclient import TestClient
        from server.app import app
        cli = TestClient(app)
        r = cli.get("/api/references/clients")
        ok(r.status_code == 200 and "clients" in r.json(), f"route clients {r.status_code}")
        ok(cli.post("/api/references/client", json={"reference": "nimporte"}).status_code == 400, "route : ref invalide")
        ok(cli.post("/api/references/client", json={"job": "../x"}).status_code == 404, "route : job invalide")
except ImportError as e:
    print("routes non testees :", e)

print(f"test_references : {OK} verifications OK")
