"""Tests de la liaison SHW 3DLAB <-> SHW Agent Ary : installation / mise a jour des .exe (atelier/noyau/ary_maj.py) et
route de lecture des impressions (server/ext/ary.py). Rien ne touche a une imprimante ni au vrai dossier d'Ary : tout se
passe dans des dossiers temporaires.

    python tests/test_ary.py
"""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

from atelier.noyau import ary_maj  # noqa: E402

ok = 0


def verifie(cond, msg):
    global ok
    assert cond, msg
    ok += 1


def faux_depot(racine: Path, version: str, contenu: dict) -> None:
    """Ecrit ary/bin comme le fait ary/release.py."""
    b = racine / "bin"
    b.mkdir(parents=True, exist_ok=True)
    fich = {}
    for n, c in contenu.items():
        (b / n).write_bytes(c)
        fich[n] = {"sha256": hashlib.sha256(c).hexdigest(), "taille": len(c)}
    (b / "ary.json").write_text(json.dumps({"version": version, "fichiers": fich}), encoding="utf8")


def test_installation():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        os.environ["SHW_ARY_DEST"] = str(tmp / "installe")
        os.environ["SHW_ARY_DATA_DIR"] = str(tmp / "donnees")
        ary_maj.BIN = tmp / "depot" / "bin"
        ary_maj.en_cours = lambda: False
        ary_maj._raccourcis = lambda log: None
        # 1. rien de compile dans le depot : message clair, rien d'installe
        r = ary_maj.installer(lambda m: None)
        verifie(not r["ok"] and "ary.json" in r["message"], "depot sans version : refus explicite")
        # 2. premiere installation
        faux_depot(tmp / "depot", "2.0.0", {"shw-agent-ary.exe": b"MZ-app-v2.0.0", "ary-mcp.exe": b"MZ-mcp-v2.0.0"})
        verifie(ary_maj.mettre_a_jour_si_installe(lambda m: None) is None, "la mise a jour ne fait JAMAIS une premiere installation")
        r = ary_maj.installer(lambda m: None)
        verifie(r["ok"] and r["mis_a_jour"], r["message"])
        d = tmp / "installe"
        verifie((d / "shw-agent-ary.exe").read_bytes() == b"MZ-app-v2.0.0", "exe pose")
        verifie(json.loads((d / "ary.json").read_text())["version"] == "2.0.0", "marqueur de version ecrit")
        verifie((tmp / "donnees" / "3dlab.txt").read_text() == str(ary_maj.ICI), "Ary retrouve SHW 3DLAB")
        verifie(ary_maj.a_jour(), "a jour apres installation")
        # 3. deja a jour : rien ne bouge
        r = ary_maj.installer(lambda m: None)
        verifie(r["ok"] and not r["mis_a_jour"], "installer deux fois = rien de refait")
        # 4. nouvelle version dans le depot + Ary ouvert (le .exe est verrouille : on ne peut pas l'ecraser)
        faux_depot(tmp / "depot", "2.1.0", {"shw-agent-ary.exe": b"MZ-app-v2.1.0", "ary-mcp.exe": b"MZ-mcp-v2.1.0"})
        verifie(not ary_maj.a_jour(), "version plus recente detectee")
        vrai_replace = os.replace

        def replace_verrouille(src, dst):
            # Windows : on ne peut pas ECRASER un .exe qui tourne, mais on peut le RENOMMER puis poser le nouveau
            if str(dst).endswith(("shw-agent-ary.exe", "ary-mcp.exe")) and str(src).endswith(".new") and Path(dst).exists():
                raise PermissionError("fichier utilise par un autre processus")
            return vrai_replace(src, dst)
        os.replace = replace_verrouille
        try:
            r = ary_maj.mettre_a_jour_si_installe(lambda m: None)
        finally:
            os.replace = vrai_replace
        verifie(r and r["ok"] and r["mis_a_jour"], f"mise a jour pendant qu'Ary tourne : {r}")
        verifie((d / "shw-agent-ary.exe").read_bytes() == b"MZ-app-v2.1.0", "nouvel exe en place")
        verifie(ary_maj.a_jour(), "a jour apres mise a jour")
        verifie(not list(d.glob("*.new")), "aucun fichier temporaire oublie")
        # 5. fichier du depot altere : rien n'est installe
        (tmp / "depot" / "bin" / "ary-mcp.exe").write_bytes(b"MZ-pirate")
        faux_depot_sha = json.loads((tmp / "depot" / "bin" / "ary.json").read_text())
        faux_depot_sha["version"] = "2.2.0"
        (tmp / "depot" / "bin" / "ary.json").write_text(json.dumps(faux_depot_sha))
        r = ary_maj.installer(lambda m: None)
        verifie(not r["ok"] and "SHA-256" in r["message"], "somme incorrecte : refus")
        verifie((d / "ary-mcp.exe").read_bytes() == b"MZ-mcp-v2.1.0", "l'installation existante n'a pas bouge")


def test_route_impressions():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from server.ext import ary as ext

    with tempfile.TemporaryDirectory() as tmp:
        jobs = Path(tmp)
        j = jobs / "abc123"
        j.mkdir()
        (j / "plateaux.json").write_text(json.dumps([{"id": "b1_1", "types": ["prenom", "base"], "nb": 2}]), encoding="utf8")
        (j / "b1_1_normal.gcode").write_text(";FLAVOR:Marlin\n;TIME:6666\nG1 X10 Y10 E1\n", encoding="utf8")
        (j / "b1_1_normal.BLOQUE.gcode").write_text(";TIME:1\n", encoding="utf8")           # bloque par la securite : jamais liste
        (j / "b1_1_normal.centre.stl").write_text("x", encoding="utf8")
        app = FastAPI()
        ext.monter(app, SimpleNamespace(JOBS_DIR=jobs))
        c = TestClient(app, base_url="http://127.0.0.1:8890")
        r = c.get("/api/ary/lien")
        verifie(r.status_code == 200 and r.json()["ok"] is True, "lien repond")
        r = c.get("/api/ary/impressions")
        verifie(r.status_code == 200, r.text)
        liste = r.json()
        verifie(len(liste) == 1, f"un seul G-code liste (pas le BLOQUE) : {liste}")
        i = liste[0]
        verifie(i["job"] == "abc123" and i["plateau"] == "b1_1" and i["qualite"] == "normal", i)
        verifie(i["minutes"] == 111, f"6666 s = 111 min, obtenu {i['minutes']}")          # 6666 / 60 = 111.1
        verifie("base, prenom" in i["nom"] and "×2" in i["nom"], i["nom"])
        # les grammes sont calcules en arriere-plan, une fois : on attend le cache
        for _ in range(50):
            if (j / "b1_1_normal.gcode.ary.json").exists():
                break
            time.sleep(0.1)
        verifie((j / "b1_1_normal.gcode.ary.json").exists(), "cache des grammes ecrit a cote du G-code")
        # le serveur est local : un autre nom d'hote (attaque par changement de DNS) ou une autre origine sont refuses
        verifie(c.get("/api/ary/impressions", headers={"host": "evil.example.com"}).status_code == 403, "hote etranger refuse")
        verifie(c.get("/api/ary/impressions", headers={"origin": "https://evil.example.com"}).status_code == 403, "origine etrangere refusee")
        verifie(c.get("/api/ary/impressions?n=1").status_code == 200, "parametre n")


if __name__ == "__main__":
    test_installation()
    test_route_impressions()
    print(f"OK : {ok} verifications")
