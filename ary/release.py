"""Prepare une version d'Ary pour le depot : copie les .exe compiles dans ary/bin et ecrit ary/bin/ary.json.

    python ary/release.py <dossier contenant shw-agent-ary.exe et ary-mcp.exe>   (ex. target/release)

A lancer APRES `cargo build --release` (voir ary/README.md). La version est lue dans ary/src-tauri/Cargo.toml : la
monter a chaque version publiee, c'est elle qu'Ary compare pour proposer de se relancer. Ne committer les .exe que
pour une vraie version (chaque exe ajoute ~5 Mo a l'historique de tout le monde).
"""
import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
FICHIERS = ("shw-agent-ary.exe", "ary-mcp.exe")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    cargo = (ICI / "src-tauri" / "Cargo.toml").read_text(encoding="utf8")
    version = re.search(r'^version\s*=\s*"([^"]+)"', cargo, re.M).group(1)
    sortie = ICI / "bin"
    sortie.mkdir(exist_ok=True)
    fichiers = {}
    for n in FICHIERS:
        f = src / n
        if not f.is_file():
            sys.exit(f"{f} introuvable : compile d'abord (cargo build --release).")
        shutil.copyfile(f, sortie / n)
        fichiers[n] = {"sha256": hashlib.sha256((sortie / n).read_bytes()).hexdigest(), "taille": (sortie / n).stat().st_size}
    (sortie / "ary.json").write_text(json.dumps({"version": version, "compile_le": time.strftime("%Y-%m-%d %H:%M"), "fichiers": fichiers}, indent=1), encoding="utf8")
    print(f"ary/bin : version {version}, " + ", ".join(f"{n} {v['taille'] // 1024} Ko" for n, v in fichiers.items()))


main()
