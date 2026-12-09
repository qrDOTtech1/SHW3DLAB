"""SHW Agent Ary (l'agenda d'equipe) : installation et mise a jour depuis CE depot. Bibliotheque standard seulement.

Ary est un autre executable que SHW 3DLAB (Rust + Tauri, dossier ary/), mais il voyage avec lui : les .exe compiles
sont dans ary/bin (avec ary.json : version + somme SHA-256 de chaque fichier). Un `git pull` les apporte, et ce module
les pose dans %LOCALAPPDATA%\\Programs\\SHW Agent Ary :

  - au lancement de SHW 3DLAB et a chaque mise a jour du code : si Ary est DEJA installe et qu'une version plus
    recente est dans le depot, elle est installee (jamais une premiere installation en douce) ;
  - a la demande : `python ary/installer_ary.py` (premiere installation : fichiers, icone, raccourcis) ;
    `--mcp` enregistre en plus le serveur MCP dans Claude (configuration persistante : seulement sur demande).

Un Ary ouvert n'est pas interrompu : Windows autorise a renommer un .exe qui tourne, l'ancien est mis de cote, le
nouveau prend sa place et Ary propose de se relancer. Rien n'est jamais pose sans que la somme SHA-256 corresponde.
Les donnees d'Ary (%USERPROFILE%\\.shw-ary) ne sont jamais touchees.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ICI = Path(__file__).resolve().parents[2]
BIN = ICI / "ary" / "bin"
FICHIERS = ("shw-agent-ary.exe", "ary-mcp.exe")
NOWIN = 0x08000000 if os.name == "nt" else 0


def dest() -> Path:
    """Dossier d'installation (SHW_ARY_DEST pour les essais)."""
    d = os.environ.get("SHW_ARY_DEST", "").strip()
    return Path(d) if d else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Programs" / "SHW Agent Ary"


def donnees() -> Path:
    d = os.environ.get("SHW_ARY_DATA_DIR", "").strip()
    return Path(d) if d else Path.home() / ".shw-ary"


def sha256(f: Path) -> str:
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for bloc in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def _lire(f: Path) -> dict | None:
    try:
        d = json.loads(f.read_text(encoding="utf8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def manifeste() -> dict | None:
    """ary/bin/ary.json : {version, fichiers: {nom: {sha256, taille}}}. None s'il manque ou s'il est incomplet."""
    m = _lire(BIN / "ary.json")
    if not m or not isinstance(m.get("fichiers"), dict) or not isinstance(m.get("version"), str):
        return None
    if not all(isinstance(m["fichiers"].get(n, {}).get("sha256"), str) for n in FICHIERS):
        return None
    return m


def installee() -> dict | None:
    return _lire(dest() / "ary.json")


def est_installe() -> bool:
    return all((dest() / n).is_file() for n in FICHIERS)


def a_jour() -> bool:
    m, i = manifeste(), installee()
    if not m or not i or not est_installe():
        return False
    return all(i.get("fichiers", {}).get(n, {}).get("sha256") == m["fichiers"][n]["sha256"] for n in FICHIERS)


def en_cours() -> bool:
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq shw-agent-ary.exe", "/NH"], capture_output=True, text=True,
                             creationflags=NOWIN, timeout=15).stdout
        return "shw-agent-ary.exe" in out.lower()
    except Exception:
        return False


def etat() -> dict:
    m, i = manifeste(), installee()
    return {"depot": m["version"] if m else None, "installee": i.get("version") if i else None,
            "installe": est_installe(), "a_jour": a_jour(), "dossier": str(dest()), "en_cours": en_cours()}


def _poser(src: Path, dst: Path, attendu: str):
    """Copie src sur dst en verifiant la somme ; un .exe qui tourne est renomme (Windows l'autorise), pas ecrase."""
    tmp = dst.with_name(dst.name + ".new")
    shutil.copyfile(src, tmp)
    if sha256(tmp) != attendu:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"copie de {dst.name} corrompue")
    try:
        os.replace(tmp, dst)
    except OSError:
        vieux = dst.with_name(f"{dst.name}.old-{int(time.time())}")
        os.replace(dst, vieux)
        os.replace(tmp, dst)


def _menage(d: Path):
    for f in list(d.glob("*.old-*")) + list(d.glob("*.new")):
        try:
            f.unlink()
        except OSError:
            pass                                          # encore utilise : au prochain passage


def _bureau() -> Path:
    b = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)
        if buf.value:
            b = Path(buf.value)
    except Exception:
        pass
    return b


def _raccourcis(log):
    if os.name != "nt":
        return
    d = dest()
    cible, ico = d / "shw-agent-ary.exe", d / "icon.ico"
    menu = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for dossier in (_bureau(), menu):
        lnk = dossier / "SHW Agent Ary.lnk"
        if lnk.exists() or not dossier.is_dir():
            continue
        ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');$s.TargetPath='{cible}';"
              f"$s.WorkingDirectory='{d}';$s.IconLocation='{ico if ico.exists() else cible}';$s.Description='SHW Agent Ary';$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=NOWIN, capture_output=True)
        log(f"Raccourci : {lnk}")


def enregistrer_mcp(log) -> str:
    """Declare le serveur MCP shw-ary a Claude Code (portee utilisateur). Seulement sur demande (--mcp)."""
    claude = shutil.which("claude") or shutil.which("claude.cmd")
    cible = str(dest() / "ary-mcp.exe")
    if not claude:
        return f"Claude Code introuvable : lance à la main  claude mcp add --scope user shw-ary -- \"{cible}\""
    r = subprocess.run([claude, "mcp", "get", "shw-ary"], capture_output=True, text=True, creationflags=NOWIN, timeout=60)
    if r.returncode == 0:
        if cible.lower() in (r.stdout + r.stderr).lower():
            return "Serveur MCP shw-ary : déjà enregistré."
        subprocess.run([claude, "mcp", "remove", "shw-ary", "--scope", "user"], capture_output=True, creationflags=NOWIN, timeout=60)
    r = subprocess.run([claude, "mcp", "add", "--scope", "user", "shw-ary", "--", cible], capture_output=True, text=True, creationflags=NOWIN, timeout=60)
    if r.returncode:
        return "Enregistrement du serveur MCP impossible : " + (r.stdout + r.stderr).strip()[-200:]
    return "Serveur MCP shw-ary enregistré (rouvre les sessions Claude pour qu'elles le voient)."


def installer(log=print, raccourcis=True, mcp=False) -> dict:
    """Pose les .exe du depot. Rend {ok, message, version, mis_a_jour}."""
    m = manifeste()
    if not m:
        return {"ok": False, "message": "Pas encore de version compilée d'Ary dans ce dépôt (ary/bin/ary.json absent).", "version": None, "mis_a_jour": False}
    try:
        for n in FICHIERS:
            f = BIN / n
            if not f.is_file():
                return {"ok": False, "message": f"ary/bin/{n} manque.", "version": None, "mis_a_jour": False}
            if sha256(f) != m["fichiers"][n]["sha256"]:
                return {"ok": False, "message": f"ary/bin/{n} ne correspond pas à sa somme SHA-256 : fichier abîmé ou modifié, rien n'est installé.", "version": None, "mis_a_jour": False}
        deja = a_jour()
        d = dest()
        d.mkdir(parents=True, exist_ok=True)
        ouvert = en_cours()
        if not deja:
            for n in FICHIERS:
                _poser(BIN / n, d / n, m["fichiers"][n]["sha256"])
            ico = ICI / "ary" / "src-tauri" / "icons" / "icon.ico"
            if ico.is_file():
                shutil.copyfile(ico, d / "icon.ico")
            (d / "ary.json").write_text(json.dumps({**m, "installe_le": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=1), encoding="utf8")
            log(f"SHW Agent Ary {m['version']} installé dans {d}")
        _menage(d)
        try:                                              # Ary retrouve ainsi SHW 3DLAB (lancement, nom d'equipe deja choisi)
            donnees().mkdir(parents=True, exist_ok=True)
            note = donnees() / "3dlab.txt"
            if not note.exists() or note.read_text(encoding="utf8").strip() != str(ICI):
                note.write_text(str(ICI), encoding="utf8")
        except OSError:
            pass
        if raccourcis:
            _raccourcis(log)
        extra = enregistrer_mcp(log) if mcp else ""
        msg = (f"SHW Agent Ary {m['version']} " + ("est déjà à jour." if deja else "installé" + (" : Ary est ouvert, il proposera de se relancer." if ouvert else "."))) + (" " + extra if extra else "")
        return {"ok": True, "message": msg, "version": m["version"], "mis_a_jour": not deja}
    except Exception as e:
        return {"ok": False, "message": f"Installation d'Ary impossible : {e}", "version": None, "mis_a_jour": False}


def mettre_a_jour_si_installe(log=print) -> dict | None:
    """Appele par SHW 3DLAB : met Ary a jour s'il est deja la ; ne l'installe jamais de lui-meme."""
    if not est_installe() or a_jour() or not manifeste():
        return None
    return installer(log, raccourcis=False, mcp=False)


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if "--etat" in a:
        print(json.dumps(etat(), ensure_ascii=False, indent=1))
        return 0
    r = installer(print, raccourcis="--sans-raccourcis" not in a, mcp="--mcp" in a)
    print(r["message"])
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
