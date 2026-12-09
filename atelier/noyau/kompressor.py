"""D-KOMPRESSOR integre : import d'archives (.zip / .rar / .7z) dans Creation 3D et Projets.

Moteur : SHW D-Kompresor (l'exe installe de Steven, ligne de commande `shw-dk-cli`), appele en sous-processus.
unrar n'est PAS distribue avec 3DLAB (depot public) : on appelle seulement l'exe installe. Sans lui, les .zip passent
par zipfile (Python) et les .rar / .7z recoivent un message clair.

Archives = donnees NON FIABLES :
  - extraction dans un dossier NEUF et vide (sortie/_kompressor/imports/<id>/) ;
  - zip-slip : chemins absolus, lecteurs, « .. », liens refuses ; apres extraction, tout fichier hors du dossier = refus ;
  - bombes : plafond du volume decompresse, du nombre de fichiers et du taux de compression, compte en ECRIVANT
    (les tailles annoncees par l'archive ne sont jamais crues) ;
  - les archives imbriquees ne sont pas ouvertes (signalees).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path, PurePosixPath

FORMATS = (".zip", ".rar", ".7z")
MAILLAGES = (".stl", ".3mf", ".obj")
MAX_TOTAL = 2 * 1024 ** 3          # 2 Go decompresses au plus par archive
MAX_FICHIERS = 5000
MAX_TAUX = 200                     # decompresse / compresse au-dela = bombe presumee
MAX_MAILLAGE = 80_000_000          # meme plafond que l'import STL direct


class ErreurArchive(ValueError):
    pass


def exe_dk() -> Path | None:
    """Ligne de commande de D-Kompresor installee : SHW_DK_CLI, puis les emplacements d'installation, puis le PATH."""
    cands = []
    if os.environ.get("SHW_DK_CLI") is not None:            # SHW_DK_CLI="" : force le repli Python (tests)
        v = os.environ["SHW_DK_CLI"]
        return Path(v) if v and Path(v).is_file() else None
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            cands.append(Path(base) / "Programs" / "SHW D-Kompresor" / "shw-dk-cli.exe")
            cands.append(Path(base) / "SHW D-Kompresor" / "shw-dk-cli.exe")
    w = shutil.which("shw-dk-cli")
    if w:
        cands.append(Path(w))
    return next((c for c in cands if c.is_file()), None)


def _nom_sur(nom: str) -> PurePosixPath:
    n = nom.replace("\\", "/")
    p = PurePosixPath(n)
    if n.startswith("/") or (len(n) > 1 and n[1] == ":") or any(x in ("..",) for x in p.parts) or "\x00" in n:
        raise ErreurArchive(f"chemin dangereux dans l'archive : {nom!r} (zip-slip refuse)")
    return p


def _controle_dossier(dest: Path) -> tuple[int, int]:
    """Apres extraction : rien hors du dossier, aucun lien, volume et nombre sous les plafonds."""
    racine = dest.resolve()
    total = n = 0
    for f in dest.rglob("*"):
        if f.is_symlink() or (os.name == "nt" and f.exists() and os.stat(f, follow_symlinks=False).st_file_attributes & 0x400):
            raise ErreurArchive(f"lien ou point de jonction refuse : {f.name}")
        r = f.resolve()
        if r != racine and racine not in r.parents:
            raise ErreurArchive(f"fichier hors du dossier d'extraction : {f}")
        if f.is_file():
            n += 1
            total += f.stat().st_size
    if n > MAX_FICHIERS:
        raise ErreurArchive(f"trop de fichiers ({n} > {MAX_FICHIERS})")
    if total > MAX_TOTAL:
        raise ErreurArchive("archive trop volumineuse une fois decompressee (bombe presumee)")
    return total, n


def _zip_python(arch: Path, dest: Path, progres=None):
    taille_arch = max(1, arch.stat().st_size)
    with zipfile.ZipFile(arch) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_FICHIERS:
            raise ErreurArchive(f"trop de fichiers ({len(infos)} > {MAX_FICHIERS})")
        if any(i.flag_bits & 0x1 for i in infos):
            raise ErreurArchive("archive protegee par mot de passe : ouvre-la avec D-Kompresor")
        ecrit = 0
        for k, i in enumerate(infos):
            rel = _nom_sur(i.filename)
            if (i.external_attr >> 16) & 0o170000 == 0o120000:
                raise ErreurArchive(f"lien symbolique refuse : {i.filename}")
            cible = dest.joinpath(*rel.parts)
            if dest.resolve() not in cible.resolve().parents:
                raise ErreurArchive(f"chemin dangereux : {i.filename}")
            cible.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(cible, "wb") as out:
                while True:
                    b = src.read(1 << 20)
                    if not b:
                        break
                    ecrit += len(b)
                    if ecrit > MAX_TOTAL or ecrit > taille_arch * MAX_TAUX and ecrit > 50 * 1024 ** 2:
                        raise ErreurArchive("taux de decompression anormal (bombe presumee) : extraction arretee")
                    out.write(b)
            if progres:
                progres(k + 1, len(infos))


def _dk(exe: Path, arch: Path, dest: Path):
    fl = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run([str(exe), "analyze", str(arch), "-o", str(dest), "--json"], capture_output=True, timeout=120,
                       stdin=subprocess.DEVNULL, creationflags=fl)
    if r.returncode != 0:
        raise ErreurArchive("D-Kompresor ne sait pas lire cette archive : "
                            + r.stderr.decode("utf8", "replace").strip()[:300])
    a = json.loads(r.stdout.decode("utf8", "replace"))
    if a.get("needs_password") or a.get("encrypted"):
        raise ErreurArchive("archive protegee par mot de passe : ouvre-la directement avec D-Kompresor")
    if a.get("files", 0) > MAX_FICHIERS:
        raise ErreurArchive(f"trop de fichiers ({a['files']} > {MAX_FICHIERS})")
    tot = a.get("unpacked_total", 0)
    if tot > MAX_TOTAL or (tot > 50 * 1024 ** 2 and tot > max(1, arch.stat().st_size) * MAX_TAUX):
        raise ErreurArchive("archive trop volumineuse une fois decompressee (bombe presumee)")
    for nom, *_ in a.get("preview") or []:
        _nom_sur(nom)
    # --no-destroy : l'archive de l'utilisateur n'est JAMAIS consommee ; --rename : jamais d'ecrasement
    r = subprocess.run([str(exe), "extract", str(arch), "-o", str(dest), "--no-destroy", "--rename", "--json"],
                       capture_output=True, timeout=1800, stdin=subprocess.DEVNULL, creationflags=fl)
    if r.returncode != 0:
        raise ErreurArchive("echec de D-Kompresor : " + r.stderr.decode("utf8", "replace").strip()[:300])


def extraire(arch: Path, racine_imports: Path, progres=None) -> dict:
    """Extrait une archive dans un dossier neuf. Renvoie {dossier, moteur, maillages[], ignores[], volume}."""
    arch = Path(arch)
    ext = arch.suffix.lower()
    if ext not in FORMATS:
        raise ErreurArchive(f"format non pris en charge : {arch.name} (zip, rar, 7z)")
    if not arch.is_file():
        raise ErreurArchive(f"archive introuvable : {arch}")
    dest = Path(racine_imports) / uuid.uuid4().hex[:12]
    dest.mkdir(parents=True, exist_ok=False)            # dossier NEUF
    exe = exe_dk()
    try:
        if exe:
            moteur = "D-Kompresor"
            _dk(exe, arch, dest)
        elif ext == ".zip":
            moteur = "zipfile (Python)"
            _zip_python(arch, dest, progres)
        else:
            raise ErreurArchive(f"{arch.name} : les archives {ext} demandent SHW D-Kompresor, qui n'est pas installe "
                                f"sur ce poste. Installe-le (ou convertis l'archive en .zip) puis recommence.")
        volume, nb = _controle_dossier(dest)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)         # dossier cree par nous, contenu non fiable : on le retire
        raise
    maillages, ignores = [], []
    for f in sorted(dest.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(dest).as_posix()
        if f.suffix.lower() in MAILLAGES:
            if f.stat().st_size > MAX_MAILLAGE:
                ignores.append({"fichier": rel, "raison": "trop lourd (80 Mo max)"})
            else:
                maillages.append(f)
        elif f.suffix.lower() in FORMATS:
            ignores.append({"fichier": rel, "raison": "archive imbriquee : non ouverte"})
    return {"dossier": dest, "moteur": moteur, "maillages": maillages, "ignores": ignores, "volume": volume,
            "fichiers": nb}


def choisir_fichiers() -> list[str]:
    """Selecteur de fichiers NATIF de Windows (multi-selection), dans un processus a part (tkinter hors du serveur)."""
    import sys
    code = ("import tkinter as t, tkinter.filedialog as f, json;r=t.Tk();r.withdraw();r.attributes('-topmost',1);"
            "print(json.dumps(list(f.askopenfilenames(parent=r,title='SHW 3DLAB : ajouter une archive',"
            "filetypes=[('Archives','*.zip *.rar *.7z'),('Tous','*.*')]))))")
    r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=600,
                       stdin=subprocess.DEVNULL)
    try:
        return [p for p in json.loads(r.stdout.strip() or "[]") if Path(p).suffix.lower() in FORMATS]
    except json.JSONDecodeError:
        return []
