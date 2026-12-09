"""D-Kompressor (atelier/noyau/kompressor.py, atelier/noyau/stockage.py, server/ext/kompressor.py).
Aucune imprimante, aucune donnee reelle : tout tourne dans un dossier temporaire (SHW_DATA / SHW_SORTIE).

    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_kompressor.py
"""
import io
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
TMP = Path(tempfile.mkdtemp(prefix="shw_kompressor_"))
os.environ.update(SHW_DATA=str(TMP / "data"), SHW_SORTIE=str(TMP / "sortie"), SHW_SYNCHRO="0", SHW_KOMPRESSOR_AUTO="0",
                  SHW_KOMPRESSOR_DEPOT=str(TMP / "E_depot"))
(TMP / "data").mkdir()
RES = []


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond)))
    print(("OK   " if cond else "ECHEC") + f" {nom} {detail}", flush=True)


def stl_ascii(n=200):
    import trimesh
    m = trimesh.creation.icosphere(subdivisions=2, radius=10)
    return m.export(file_type="stl_ascii").encode() * 1 if n else b""


def vieillir(p: Path, jours=30):
    t = time.time() - jours * 86400
    for f in [p, *p.rglob("*")] if p.is_dir() else [p]:
        os.utime(f, (t, t))


# ====================================================================== stockage natif
def test_stockage():
    from atelier.noyau import stockage as S
    sortie = TMP / "sortie_sto"
    jobs = sortie / "jobs"
    (jobs / "vieux1" / "sous").mkdir(parents=True)
    (jobs / "vieux1" / "plateau_b1_1.stl").write_bytes(stl_ascii())
    (jobs / "vieux1" / "sous" / "a.gcode").write_text("G1 X0 Y0\n" * 20000)
    (jobs / "vieux2").mkdir()
    (jobs / "vieux2" / "x.gcode").write_text("G1 X1\n" * 5000)
    (jobs / "recent").mkdir()
    (jobs / "recent" / "y.gcode").write_text("G1 X2\n" * 5000)
    (jobs / "aleatoire").mkdir()
    (jobs / "aleatoire" / "r.bin").write_bytes(os.urandom(50000))         # incompressible : laisse tel quel
    (sortie / "cache_projets").mkdir(parents=True)
    (sortie / "cache_projets" / "_proj_abc.pkl").write_bytes(b"\x80\x04" + b"donnees " * 5000)
    # garde-fous : un faux data/projets et .git-donnees a cote ne doivent jamais etre touches
    (sortie / "projets").mkdir()
    (sortie / "projets" / "p.json").write_text("{}")
    (sortie / ".git-donnees").mkdir()
    (sortie / ".git-donnees" / "HEAD").write_text("x")
    for p in (jobs / "vieux1", jobs / "vieux2", jobs / "aleatoire", sortie / "cache_projets" / "_proj_abc.pkl",
              sortie / "projets", sortie / ".git-donnees"):
        vieillir(p)
    sha_avant = {f.relative_to(jobs).as_posix(): S._sha(f) for f in jobs.rglob("*") if f.is_file()}
    taille_avant = sum(f.stat().st_size for f in jobs.rglob("*") if f.is_file())

    sto = S.Stockage(sortie, depot_secours=None)
    occupe = {"v": True}
    r0 = sto.passe(lambda: occupe["v"])
    check("stockage : rien quand l'atelier travaille", not r0["archives"] and (jobs / "vieux1").exists())
    occupe["v"] = False
    r = sto.passe(lambda: occupe["v"])
    cles = sorted(x["cle"] for x in r["archives"])
    check("stockage : vieux jobs + cache archives", cles == ["cache:_proj_abc.pkl", "job:vieux1", "job:vieux2"], str(cles))
    check("stockage : job recent intact", (jobs / "recent" / "y.gcode").exists())
    check("stockage : incompressible laisse en place", (jobs / "aleatoire" / "r.bin").exists()
          and any("compact" in x["raison"] for x in r["ignores"]))
    check("stockage : originaux liberes apres verification", not (jobs / "vieux1").exists() and not (jobs / "vieux2").exists())
    check("stockage : SHA OK dans le rapport", all(x["sha"] == "OK" for x in r["archives"]))
    check("stockage : projets/.git-donnees jamais touches", (sortie / "projets" / "p.json").exists()
          and (sortie / ".git-donnees" / "HEAD").exists())
    b = r["bilan"]
    check("stockage : bilan chiffre", b["jobs"] == 2 and b["caches"] == 1 and b["libere"] > 0 and b["seq"] == 1,
          b.get("message", ""))
    check("stockage : message du toast", b["message"].startswith("D-Kompressor : 2 jobs + 1 cache archivés,")
          and "libérés" in b["message"])
    j = sto.f_journal.read_text(encoding="utf8")
    check("stockage : journal (avant/apres, taux, emplacement, SHA, ignores, cumul)",
          all(k in j for k in ("avant", "apres", "taux", "SHA OK", "IGNORES", "cumul economise", ".zip")))
    taille_apres = sum(f.stat().st_size for f in jobs.rglob("*") if f.is_file())
    check("stockage : place reellement liberee", taille_apres < taille_avant, f"{taille_avant} -> {taille_apres}")

    # restauration a la volee, contenu identique au bit pres
    check("restauration : job", sto.restaurer_job("vieux1"))
    check("restauration : job inconnu refuse proprement", not sto.restaurer_job("../x") and not sto.restaurer_job("absent"))
    check("restauration : cache", sto.restaurer_cache(sortie / "cache_projets" / "_proj_abc.pkl")
          and (sortie / "cache_projets" / "_proj_abc.pkl").exists())
    ok = all(S._sha(jobs / rel) == h for rel, h in sha_avant.items() if rel.startswith("vieux1/"))
    check("restauration : SHA-256 identiques", ok)
    check("restauration : archive liberee, index a jour", "job:vieux1" not in sto.index()
          and len(list(sto.archives_locales.glob("job_vieux1_*.zip"))) == 0)
    r2 = sto.passe()
    check("restauration : le job rouvert redevient recent (pas re-archive)", (jobs / "vieux1").exists()
          and not any(x["cle"] == "job:vieux1" for x in r2["archives"]))

    # archive alteree : on refuse de restaurer et on garde tout
    e = sto.index()["job:vieux2"]
    with open(e["archive"], "ab") as fh:
        fh.write(b"corruption")
    check("restauration : archive alteree refusee (archive gardee)", not sto.restaurer_job("vieux2")
          and Path(e["archive"]).exists() and "SHA-256 de l'archive different" in sto.f_journal.read_text(encoding="utf8"))

    # modification pendant l'archivage : rien n'est supprime
    (jobs / "vieux3").mkdir()
    f3 = jobs / "vieux3" / "z.gcode"
    f3.write_text("G1\n" * 9000)
    vieillir(jobs / "vieux3")
    vrai = S.zipfile.ZipFile

    class Espion(vrai):
        def write(self, *a, **k):
            super().write(*a, **k)
            f3.write_text("G1 change\n" * 9000)
    S.zipfile.ZipFile = Espion
    try:
        rr = sto.archiver("job", jobs / "vieux3")
    finally:
        S.zipfile.ZipFile = vrai
    check("archivage : original modifie pendant l'archivage -> reporte, rien supprime",
          rr["statut"] == "ignore" and f3.exists() and "modifie" in rr["raison"], rr["raison"])

    # garde-fou : un dossier hors cibles
    check("garde-fou : hors dossiers autorises", sto.archiver("job", sortie / "projets")["statut"] == "ignore")

    # disque presque plein : depot sur le disque de secours (E: simule)
    S.LIBRE_MIN_C, ancien = 1 << 62, S.LIBRE_MIN_C
    vrai_du = S.shutil.disk_usage
    ancre_e = Path(TMP / "E_depot").anchor

    def du(chemin):               # E: simule : meme lecteur physique, mais annonce plus spacieux que le disque de sortie/
        u = vrai_du(chemin)
        return u._replace(free=u.free * 4) if str(chemin) == ancre_e else u
    S.shutil.disk_usage = du
    try:
        sto2 = S.Stockage(sortie, depot_secours=TMP / "E_depot")
        (jobs / "vieux4").mkdir()
        (jobs / "vieux4" / "g.gcode").write_text("G1 X9\n" * 9000)
        vieillir(jobs / "vieux4")
        ra = sto2.archiver("job", jobs / "vieux4")
        dans_e = ra["statut"] == "archive" and Path(ra["emplacement"]).parent == TMP / "E_depot"
        check("disque plein : archive deposee sur E: (simule)", dans_e, ra.get("emplacement", ra["raison"]))
        check("disque plein : restauration transparente depuis E:", sto2.restaurer_job("vieux4")
              and (jobs / "vieux4" / "g.gcode").read_text().startswith("G1 X9"))
    finally:
        S.LIBRE_MIN_C = ancien
        S.shutil.disk_usage = vrai_du

    # journal tournant
    S.JOURNAL_MAX, ancien = 2000, S.JOURNAL_MAX
    try:
        for i in range(100):
            sto.journal(f"ligne {i} " + "x" * 50)
        check("journal : rotation a taille limitee", (sto.rep / "journal.1.log").exists()
              and sto.f_journal.stat().st_size < 4000)
    finally:
        S.JOURNAL_MAX = ancien
    res = sto.resume()
    check("resume : cumul economise", res["cumul_libere"] > 0 and res["seq"] >= 1)


# ====================================================================== import d'archives
def zip_(chemin, entrees):
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entrees:
            if isinstance(n, zipfile.ZipInfo):
                z.writestr(n, d)
            else:
                z.writestr(n, d)
    return chemin


def test_extraction():
    from atelier.noyau import kompressor as K
    rep = TMP / "arch"
    rep.mkdir()
    imp = TMP / "imports"
    stl = stl_ascii()
    a = zip_(rep / "bon.zip", [("modeles/cube.stl", stl), ("lisez.txt", b"x"), ("dedans.zip", b"PK")])
    for moteur in ("python", "dk"):
        if moteur == "python":
            os.environ["SHW_DK_CLI"] = ""
        else:
            os.environ.pop("SHW_DK_CLI", None)
            if not K.exe_dk():
                check("extraction D-Kompresor : exe non installe sur ce poste (non verifie)", True)
                continue
        r = K.extraire(a, imp)
        check(f"extraction {moteur} : STL trouve", [f.name for f in r["maillages"]] == ["cube.stl"], r["moteur"])
        check(f"extraction {moteur} : archive imbriquee signalee, pas ouverte",
              any("imbriquee" in x["raison"] for x in r["ignores"]))
        check(f"extraction {moteur} : dossier neuf sous imports", r["dossier"].parent == imp)
        check(f"extraction {moteur} : archive de l'utilisateur intacte", a.exists() and zipfile.is_zipfile(a))
    os.environ["SHW_DK_CLI"] = ""
    # zip-slip
    for nom in ("../evade.stl", "/abs.stl", "C:/win.stl", "a/../../b.stl"):
        s = zip_(rep / "slip.zip", [(nom, stl)])
        try:
            K.extraire(s, imp)
            ok = False
        except K.ErreurArchive as e:
            ok = "zip-slip" in str(e) or "dangereux" in str(e)
        check(f"zip-slip refuse : {nom}", ok and not (TMP / "evade.stl").exists())
    # lien symbolique dans le zip
    zi = zipfile.ZipInfo("lien.stl")
    zi.external_attr = (0o120777 << 16)
    s = zip_(rep / "lien.zip", [(zi, "/etc/passwd")])
    try:
        K.extraire(s, imp)
        ok = False
    except K.ErreurArchive:
        ok = True
    check("lien symbolique refuse", ok)
    # bombe : 300 Mo de zeros
    bombe = rep / "bombe.zip"
    with zipfile.ZipFile(bombe, "w", zipfile.ZIP_DEFLATED) as z:
        with z.open("bombe.stl", "w", force_zip64=True) as fh:
            blk = b"\0" * (1 << 20)
            for _ in range(300):
                fh.write(blk)
    avant = len(list(imp.iterdir()))
    try:
        K.extraire(bombe, imp)
        ok = False
    except K.ErreurArchive as e:
        ok = "bombe" in str(e)
    check("bombe de decompression arretee", ok, f"({bombe.stat().st_size} o compresses)")
    check("bombe : dossier d'extraction retire", len(list(imp.iterdir())) == avant)
    # .rar sans moteur
    (rep / "x.rar").write_bytes(b"Rar!\x1a\x07\x01\x00")
    try:
        K.extraire(rep / "x.rar", imp)
        ok = False
    except K.ErreurArchive as e:
        ok = "D-Kompresor" in str(e) and "installe" in str(e)
    check("rar sans D-Kompresor : message clair", ok)
    try:
        K.extraire(rep / "lisez.doc", imp)
        ok = False
    except K.ErreurArchive:
        ok = True
    check("format inconnu refuse", ok)


def test_api():
    os.environ["SHW_DK_CLI"] = ""
    from fastapi.testclient import TestClient
    from server.app import app, JOBS_DIR
    c = TestClient(app)
    ext = c.get("/api/extensions").json()
    check("api : extension chargee", "kompressor" in ext["chargees"], str(ext["erreurs"].get("kompressor", ""))[-300:])
    a = zip_(TMP / "api.zip", [("pieces/sphere.stl", stl_ascii()), ("pieces/b/obj.txt", b"rien")])
    r = c.post("/api/kompressor/importer", json={"chemins": [str(a), str(a)]})
    check("api : import lance", r.status_code == 200, r.text[:200])
    iid = r.json()["id"]
    textes = set()
    for _ in range(300):
        st = c.get(f"/api/kompressor/import/{iid}").json()
        textes.add(st["texte"])
        if st["etat"] != "en cours":
            break
        time.sleep(0.1)
    check("api : objets importes dans la scene (2 archives)", len(st["objets"]) == 2 and all(
        len(o["fichier"]) == 12 for o in st["objets"]), str(st["erreurs"])[:300])
    check("api : texte de chargement", any("Kompressor en cours · api.zip · " in t for t in textes) or st["fait"] == 2,
          str(sorted(textes))[:200])
    check("api : maillage servi au navigateur", c.get(f"/c3d/{st['objets'][0]['fichier']}.stl").status_code == 200)
    check("api : refus format", c.post("/api/kompressor/importer", json={"chemins": [str(TMP / "a.exe")]}).status_code == 400)
    check("api : refus absent", c.post("/api/kompressor/importer", json={"chemins": [str(TMP / "rien.zip")]}).status_code == 404)
    s = c.get("/api/kompressor/stockage").json()
    check("api : bilan stockage", "cumul_libere" in s and "seq" in s)
    r = c.post("/api/kompressor/passe")
    check("api : passe a la demande", r.status_code == 200, r.text[:200])
    # restauration a la volee par la route /fichier d'un job archive (dans la sortie de test)
    sto = app.state.kompressor
    check("api : stockage sur la sortie de TEST", str(sto.sortie).startswith(str(TMP)))
    # route /fichier : job present dans la sortie de test seulement -> le hook ne touche pas aux vrais jobs
    check("api : job inconnu -> 404 sans effet", c.get("/fichier/inexistant_xyz/a.stl").status_code == 404)
    check("api : aucun vrai job touche", not (JOBS_DIR / "inexistant_xyz").exists())


if __name__ == "__main__":
    try:
        test_stockage()
        test_extraction()
        test_api()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    ko = [n for n, ok in RES if not ok]
    print(f"\n{len(RES) - len(ko)}/{len(RES)} OK" + (f" ; ECHECS : {ko}" if ko else ""))
    sys.exit(1 if ko else 0)
