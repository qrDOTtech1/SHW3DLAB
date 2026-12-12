"""OrcaSlicer TOUJOURS present : si le poste ne l'a pas, 3DLAB installe lui-meme la version portable officielle
(GitHub OrcaSlicer, empreinte SHA-256 verifiee), sans installateur ni fenetre. Aucun autre trancheur ne le remplace."""
import hashlib
import os
import threading
import urllib.request
import zipfile
from pathlib import Path

VERSION = "2.5.3"
URL = ("https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v2.5.3/"
       "OrcaSlicer_Windows_V2.5.3_x64_portable.zip")
SHA256 = "b584b648c650e317fa506490317a57f38d1cf9b71d94656c717ce8ed395ea5e2"
TAILLE = 202093883
_verrou = threading.Lock()
etat = {"en_cours": False, "progression": 0.0, "erreur": ""}


def bases() -> list:
    """Dossiers ou chercher / ranger Orca : SHW_OUTILS, puis E:\\SHW-OUTILS, puis %LOCALAPPDATA%\\SHW-OUTILS."""
    b = []
    if os.environ.get("SHW_OUTILS"):
        b.append(Path(os.environ["SHW_OUTILS"]))
    b.append(Path("E:/SHW-OUTILS"))
    b.append(Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "SHW-OUTILS")
    return b


def trouver():
    for base in bases():
        try:
            exes = sorted(base.glob("orcaslicer-*/orca-slicer.exe"), key=lambda p: p.parent.name)
        except OSError:
            exes = []
        if exes:
            return exes[-1]
    return None


def _cible() -> Path:
    if os.environ.get("SHW_OUTILS"):
        return Path(os.environ["SHW_OUTILS"])
    return Path("E:/SHW-OUTILS") if Path("E:/").exists() else bases()[-1]


def assurer(timeout: float = 1800) -> Path:
    """Renvoie orca-slicer.exe ; l'installe d'abord s'il manque (bloquant, ~200 Mo). Leve une erreur claire sinon."""
    exe = trouver()
    if exe:
        return exe
    with _verrou:
        exe = trouver()
        if exe:
            return exe
        etat.update(en_cours=True, progression=0.0, erreur="")
        try:
            base = _cible()
            tel = base / "telechargements"
            tel.mkdir(parents=True, exist_ok=True)
            z = tel / URL.rsplit("/", 1)[1]
            if not (z.is_file() and z.stat().st_size == TAILLE and _sha(z) == SHA256):
                part = z.with_suffix(".part")
                h = hashlib.sha256()
                with urllib.request.urlopen(URL, timeout=60) as rep, open(part, "wb") as f:
                    lu = 0
                    while True:
                        bloc = rep.read(1 << 20)
                        if not bloc:
                            break
                        f.write(bloc); h.update(bloc); lu += len(bloc)
                        etat["progression"] = round(lu / TAILLE, 3)
                if h.hexdigest() != SHA256:
                    part.unlink(missing_ok=True)
                    raise RuntimeError("OrcaSlicer téléchargé corrompu (empreinte SHA-256 différente) : relance le tranchage")
                os.replace(part, z)
            dest = base / f"orcaslicer-{VERSION}"
            tmp = base / f"orcaslicer-{VERSION}.extraction"
            with zipfile.ZipFile(z) as zf:
                zf.extractall(tmp)
            racine = next((p.parent for p in tmp.rglob("orca-slicer.exe")), None)
            if not racine:
                raise RuntimeError("archive OrcaSlicer sans orca-slicer.exe")
            os.replace(racine, dest)
            exe = dest / "orca-slicer.exe"
            return exe
        except Exception as e:
            etat["erreur"] = str(e)
            raise RuntimeError(f"installation d'OrcaSlicer impossible : {e}") from e
        finally:
            etat["en_cours"] = False


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def en_fond():
    """Au demarrage de 3DLAB : prepare Orca en arriere-plan si le poste ne l'a pas."""
    if os.environ.get("SHW_ORCA_AUTO", "1") == "0" or trouver():
        return
    threading.Thread(target=lambda: _essai(), daemon=True, name="orca-installe").start()


def _essai():
    try:
        assurer()
    except Exception:
        pass
