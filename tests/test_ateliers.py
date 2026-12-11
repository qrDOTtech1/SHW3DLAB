"""Tests du chantier ATELIERS : migration du stock sans perte, stock par atelier respecte, Nico illimite, dossier d'envoi
complet (README + etiquette + zip), repartition coherente, routes /api/ateliers (donnees temporaires, synchro coupee,
aucune imprimante contactee).

    python tests/test_ateliers.py
"""
from __future__ import annotations

import copy
import gzip
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ICI))
os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"

from atelier.ateliers import envoi as E, modele as M, repartition as RP  # noqa: E402
from atelier.impression import bobines as B  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="shw_ateliers_"))
N = 0


def ok(c, msg=""):
    global N
    if not c:
        raise AssertionError(msg)
    N += 1


def etat():
    return {"bobines": [{"id": "b1", "nom": "PLA noir", "matiere": "PLA", "couleur": "#111111", "restant_g": 700, "initial_g": 1000, "prix_kg": 20},
                        {"id": "b2", "nom": "PLA blanc", "matiere": "PLA", "couleur": "#ffffff", "restant_g": 250, "initial_g": 1000, "prix_kg": 22,
                         "imprimante": "k2se", "emplacement": "externe"}],
            "imprimantes": [{"id": "k2se", "nom": "K2 SE", "modele": "creality_k2se"}], "historique": [], "couts": {}}


def cube(f: Path, t=20.0):
    import trimesh
    trimesh.creation.box((t, t * 0.5, 3)).export(f)


def unites():
    data = TMP / "u"
    (data).mkdir()
    # atelier du poste
    ok(M.atelier_local(data) == M.STEVEN, "sans equipe -> Steven")
    (data / "equipe.json").write_text(json.dumps({"nom": "Hugo"}), encoding="utf8")
    ok(M.atelier_local(data) == M.HUGO)
    (data / "equipe.json").write_text(json.dumps({"nom": "Steven"}), encoding="utf8")
    ok(M.atelier_local(data) == M.STEVEN)

    # migration sans perte
    e = etat()
    avant = copy.deepcopy(e)
    ok(M.migrer_bobines(e, M.HUGO) == 2)
    ok(all(b["atelier"] == M.HUGO for b in e["bobines"]))
    for a, b in zip(avant["bobines"], e["bobines"]):
        ok({k: v for k, v in b.items() if k != "atelier"} == a, "migration : aucun autre champ touche")
    ok(M.migrer_bobines(e, M.HUGO) == 0, "idempotent")
    e2 = etat()
    M.migrer_bobines(e2, "inconnu")
    ok(all(b["atelier"] == M.STEVEN for b in e2["bobines"]), "atelier inconnu -> Steven")

    # stock par atelier
    e = etat()
    M.migrer_bobines(e, M.STEVEN)
    e["bobines"].append({"id": "b3", "nom": "PLA rouge Hugo", "matiere": "PLA", "couleur": "#ff0000", "restant_g": 900, "atelier": M.HUGO})
    ok([b["id"] for b in M.stock_pour_machine(e, "k2se", M.STEVEN)] == ["b1", "b2"], "K2 SE : stock Steven seulement")
    ok([b["id"] for b in M.bobines_de(e, M.HUGO, M.STEVEN)] == ["b3"])
    ok(M.atelier_imprimante(e, "nico_uv", M.STEVEN) == M.NICO)
    v = B.verifier(e, {}, [{"bobine": "b3", "grammes": 10}], M.STEVEN, M.STEVEN)
    ok(not v["ok"] and v["alertes"][0]["code"] == "ne_tient_pas", "bobine d'un autre atelier refusee sur la K2 SE")
    v = B.verifier(e, {}, [{"bobine": "b1", "grammes": 10}], M.STEVEN, M.STEVEN)
    ok(v["ok"], v)
    try:
        B.affecter(e, "b3", "k2se", "externe", M.STEVEN, M.STEVEN)
        ok(False, "chargement d'une bobine Hugo sur la K2 SE accepte")
    except ValueError:
        ok(True)
    B.affecter(e, "b1", "k2se", "externe", M.STEVEN, M.STEVEN)
    ok(e["bobines"][0]["imprimante"] == "k2se")

    # Nico illimite : jamais de refus faute de matiere
    v = B.verifier(e, {}, [{"bobine": None, "grammes": 99999}], M.NICO, M.STEVEN)
    ok(v["ok"] and v.get("illimite") and not v["alertes"], v)
    st = M.stock_atelier(data, M.NICO)
    ok(st["illimite"] and st["texte"] == "stock illimité")

    # publication / lecture du stock de l'autre poste
    ok(M.publier_stock(data, e, M.STEVEN, "POSTE_S"))
    ok(not M.publier_stock(data, e, M.STEVEN, "POSTE_S"), "rien de change -> pas d'ecriture")
    ok([b["id"] for b in M.stock_atelier(data, M.STEVEN)["bobines"]] == ["b1", "b2"], "stock Steven lisible depuis Hugo")
    ok(M.stock_atelier(data, M.STEVEN)["editable"] is False)
    ok(M.atelier_imprimante({"imprimantes": []}, "k2se", M.HUGO, data) == M.STEVEN, "machine publiee -> atelier de son poste")

    # fiches
    f = M.modifier_fiche(data, M.NICO, {"adresse_expedition": "Nico\n1 rue X\n06000 Nice", "id": "pirate"})
    ok(f["adresse_expedition"].startswith("Nico") and f["id"] == M.NICO)
    try:
        M.modifier_fiche(data, M.STEVEN, {"machines_manuelles": [{"nom": "x"}]})
        ok(False)
    except ValueError:
        ok(True)

    # repartition
    fiches = M.fiches(data)
    stocks = {M.STEVEN: M.stock_atelier(data, M.STEVEN),
              M.HUGO: {"atelier": M.HUGO, "bobines": [{"matiere": "PLA", "couleur": "#ff0000", "restant_g": 900}]},
              M.NICO: M.stock_atelier(data, M.NICO)}
    cmd = {"id": "C1", "client": {"region": "Bretagne"}, "lignes": [
        {"ref": "a", "procede": "fdm_mono", "quantite": 2, "matiere": "PLA", "couleur": "#ff0000", "grammes": 20},
        {"ref": "b", "procede": "fdm_multi", "quantite": 1, "matiere": "PLA", "grammes": 15},
        {"ref": "c", "procede": "uv", "quantite": 5},
        {"ref": "d", "procede": "fdm_mono", "quantite": 1, "matiere": "PLA", "couleur": "#111111", "grammes": 10},
        {"ref": "e", "procede": "soudure", "quantite": 1}]}
    r = RP.proposer(cmd, fiches, stocks)
    par = {l["ref"]: t["atelier"] for t in r["taches"] for l in t["lignes"]}
    ok(par["a"] == M.HUGO, ("rouge en stock chez Hugo + client breton", par))
    ok(par["b"] == M.HUGO, "multicolore : seul atelier interne avec AMS")
    ok(par["c"] == M.NICO, "UV : Nico")
    ok(par["d"] == M.STEVEN, ("noir en stock chez Steven seulement", r))
    ok([x["ref"] for x in r["non_attribuees"]] == ["e"])
    ok(next(t for t in r["taches"] if t["atelier"] == M.NICO)["envoi"] == "dossier d'envoi")
    ok(sum(t["quantite"] for t in r["taches"]) == 9)
    ok(RP.distance_km("Bretagne", "Île-de-France") < RP.distance_km("Bretagne", "PACA"))

    # dossier d'envoi
    src = TMP / "piece.stl"
    cube(src)
    exp, dst = M.fiche(data, M.STEVEN), M.fiche(data, M.NICO)
    res = E.generer(TMP / "envoi", [
        {"chemin": src, "nom": "Plaque", "machine": "laser", "quantite": 3, "matiere": "Bois 3 mm", "finitions": "bords poncés"},
        {"chemin": src, "nom": "Badge", "machine": "uv", "quantite": 2, "couleurs": "logo couleur"},
        {"chemin": src, "nom": "Boîtier", "machine": "impression_3d_pro", "quantite": 1, "matiere": "PETG"}],
        exp, dst, "REF test", delai="10 jours", contact="06 00 00 00 00")
    racine = Path(res["dossier"])
    noms = {f.name for f in (racine / "fichiers").iterdir()}
    ok({"Plaque.svg", "Plaque.dxf", "Plaque.stl", "Badge.png", "Badge.stl", "Boitier.stl"} <= noms or
       {"Plaque.svg", "Plaque.dxf", "Badge.png"} <= noms, noms)
    ok("<path" in (racine / "fichiers" / "Plaque.svg").read_text(encoding="utf8"))
    ok("LWPOLYLINE" in (racine / "fichiers" / "Plaque.dxf").read_text(encoding="ascii"))
    readme = (racine / "README.md").read_text(encoding="utf8")
    for mot in ("REF_test", "Plaque", "Bois 3 mm", "bords poncés", "10 jours", "06 00 00 00 00", "20,0 × 10,0 × 3,0", "Total : 6"):
        ok(mot in readme, f"README sans « {mot} »")
    eti = (racine / "etiquette.html").read_text(encoding="utf8")
    ok("size: A6" in eti and "Atelier partenaire Nico" in eti and "Atelier Steven" in eti and "REF_test" in eti and "06000 Nice" in eti)
    with zipfile.ZipFile(res["zip"]) as z:
        ok({"REF_test/README.md", "REF_test/etiquette.html", "REF_test/fichiers/Plaque.svg"} <= set(z.namelist()), z.namelist())
    ok(res["quantite"] == 6)
    j = E.Journal(data / "bases" / "ateliers", "POSTE_S")
    j.ajouter(res, "Steven")
    for et in ("envoye", "recu", "fait"):
        j.changer(res["reference"], et, "Steven")
    t = j.tous()[0]
    ok(t["etat"] == "fait" and [h["etat"] for h in t["historique"]] == ["prepare", "envoye", "recu", "fait"])
    try:
        j.changer(res["reference"], "perdu")
        ok(False)
    except ValueError:
        ok(True)
    print(f"unites OK ({N} verifications)")


def routes():
    if "server.app" in sys.modules:
        print("SAUTE routes")
        return
    data = TMP / "data"
    (data / "bases" / "c3d").mkdir(parents=True)
    e = etat()
    (data / "atelier.json").write_text(json.dumps(e), encoding="utf8")
    (data / "equipe.json").write_text(json.dumps({"nom": "Steven"}), encoding="utf8")
    fid = "a1b2c3d4e5f6"
    cube(TMP / "c.stl", 30)
    (data / "bases" / "c3d" / f"{fid}.stl.gz").write_bytes(gzip.compress((TMP / "c.stl").read_bytes()))
    (data / "projets").mkdir()
    (data / "projets" / "0123456789ab.json").write_text(json.dumps({"id": "0123456789ab", "nom": "Test",
                                                                   "donnees": {"objets": [{"fichier": fid, "nom": "Cube"}]}}), encoding="utf8")
    os.environ.update(SHW_DATA=str(data), SHW_SYNCHRO="0", SHW_SORTIE_NICO=str(TMP / "sortie_nico"), SHW_PAS_OUVRIR="1")
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    cache_c3d = ICI / "sortie" / "c3d" / f"{fid}.stl"
    from fastapi.testclient import TestClient
    import server.app as appli
    c = TestClient(appli.app)
    try:
        ext = c.get("/api/extensions").json()
        ok("ateliers" in ext["chargees"], ext["erreurs"].get("ateliers"))
        d = json.loads((data / "atelier.json").read_text(encoding="utf8"))
        ok([b.get("atelier") for b in d["bobines"]] == ["steven", "steven"], "migration au demarrage")
        ok(len(d["bobines"]) == 2 and d["bobines"][1]["imprimante"] == "k2se", "rien perdu")
        ok((data / "bases" / "ateliers" / "stock_steven.json").exists(), "stock publie")
        v = c.get("/api/ateliers").json()
        ok([a["id"] for a in v["ateliers"]] == ["steven", "hugo", "nico"] and v["local"] == "steven")
        ok(v["ateliers"][2]["stock"]["illimite"] and v["ateliers"][0]["local"])
        ok(c.post("/api/ateliers/nico", json={"adresse_expedition": "Nico, Nice"}).json()["adresse_expedition"] == "Nico, Nice")
        r = c.post("/api/bobines", json={"nom": "PETG", "restant_g": 500, "matiere": "PETG"}).json()
        ok(next(b for b in r if b["nom"] == "PETG")["atelier"] == "steven", "nouvelle bobine -> atelier du poste")
        r = c.post("/api/bobines", json={"id": "b2", "nom": "PLA blanc", "restant_g": 240}).json()
        b2 = next(b for b in r if b["id"] == "b2")
        ok(b2["atelier"] == "steven" and b2["imprimante"] == "k2se", ("edition : atelier et chargement gardes", b2))
        ok(c.get("/api/ateliers/nico/stock").json()["illimite"])
        rp = c.post("/api/ateliers/repartition", json={"commande": {"client": {"region": "PACA"}, "lignes": [{"procede": "gravure"}]}}).json()
        ok(rp["taches"][0]["atelier"] == "nico")
        s = c.get("/api/ateliers/nico/sources").json()
        ok(any(x["id"] == f"c3d:{fid}" for x in s["sources"]))
        res = c.post("/api/ateliers/nico/dossier", json={"lignes": [{"source": f"c3d:{fid}", "nom": "Cube", "quantite": 4, "machine": "laser"}],
                                                       "reference": "T1", "delai": "1 semaine"}).json()
        ok(res["reference"] == "T1" and Path(res["zip"]).exists() and res["quantite"] == 4, res)
        ok(c.post("/api/ateliers/nico/envois/T1/etat", json={"etat": "envoye"}).json()["etat"] == "envoye")
        ok(c.post("/api/ateliers/nico/envois/T1/ouvrir", json={}).json()["ok"])
        ok("A6" in c.get("/api/ateliers/nico/envois/T1/etiquette").text)
        ok(c.get("/api/ateliers/nico/envois").json()["envois"][0]["etat"] == "envoye")
        ok(c.post("/api/ateliers/nico/dossier", json={"lignes": [{"source": "job:../x/y.stl"}]}).status_code == 400)
        h = (ICI / "web" / "index.html").read_text(encoding="utf8")
        ok('data-tab="imprimer"' not in h and 'id="tab-imprimer"' not in h and 'data-tab="atelier"' in h and 'id="plateaux-imp"' not in h)   # ancien bloc « Plateaux préparés » supprimé : une seule fenêtre Imprimer
    finally:
        if avant is not None:
            ok(vrai.read_bytes() == avant, "le vrai data/atelier.json n'a pas bouge")
        if cache_c3d.exists():
            cache_c3d.unlink()
    print(f"routes OK ({N} verifications)")


if __name__ == "__main__":
    try:
        unites()
        routes()
        print(f"OK test_ateliers ({N} verifications)")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
