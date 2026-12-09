"""Extension ARY : ce que SHW 3DLAB laisse lire a SHW Agent Ary (l'agenda d'equipe), EN LECTURE SEULE.

    GET /api/ary/lien                         {"ok": true, "app": "SHW 3DLAB", "version": "v1.N (hash)"} : Ary sait que 3DLAB tourne
    GET /api/ary/impressions?n=40             impressions deja tranchees (plus recentes d'abord) :
                                              [{job, plateau, qualite, nom, minutes, grammes, date}]

Ary s'en sert pour prevoir le temps de MACHINE dans l'agenda (une impression qui tourne seule n'occupe personne). Rien
ici ne parle a une imprimante, ne lance un tranchage ni n'ecrit dans les projets : on lit des fichiers .gcode deja
produits dans sortie/jobs. Comme les routes d'impression, elles ne repondent qu'a la boucle locale.

Le temps vient de l'en-tete du G-code (;TIME:). Les grammes demandent de lire tout le fichier : ils sont calcules en
arriere-plan une seule fois par fichier (cache a cote : <fichier>.ary.json) et apparaissent a l'actualisation suivante.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

HOTES_LOCAUX = ("127.0.0.1", "localhost", "::1", "testserver")


def _hote(valeur: str) -> str:
    h = (valeur or "").strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")]
    return h.rsplit(":", 1)[0] if ":" in h else h


def locale(request: Request):
    """Boucle locale seulement : pas d'en-tete Host d'ailleurs (changement de DNS), pas d'Origin d'un autre site."""
    if _hote(request.headers.get("host", "")) not in HOTES_LOCAUX:
        raise HTTPException(403, "route locale seulement")
    origine = request.headers.get("origin")
    if origine and origine != "null" and (urlsplit(origine).hostname or "") not in HOTES_LOCAUX:
        raise HTTPException(403, "route locale seulement")


_GCODE = re.compile(r"^(?P<plateau>[A-Za-z0-9-]+_[0-9]+|[A-Za-z0-9-]+?)_(?P<qualite>[a-z]+)\.gcode$")
_chauffe = threading.Lock()
_en_attente: set[str] = set()


def _temps_entete(f: Path) -> int | None:
    try:
        with open(f, "rb") as fh:
            tete = fh.read(4096).decode("utf8", errors="ignore")
    except OSError:
        return None
    m = re.search(r";TIME:(\d+)", tete)
    return int(m.group(1)) if m else None


def _cache(f: Path) -> Path:
    return f.with_name(f.name + ".ary.json")


def _grammes_en_cache(f: Path) -> float | None:
    try:
        d = json.loads(_cache(f).read_text(encoding="utf8"))
        st = f.stat()
        if d.get("taille") == st.st_size and d.get("mtime") == st.st_mtime_ns:
            return d.get("grammes")
    except (OSError, ValueError):
        pass
    return None


def _calculer(fichiers: list[Path]):
    """Arriere-plan : lit chaque G-code une fois (atelier.noyau.slicer.stats_gcode) et garde le resultat a cote."""
    try:
        from atelier.noyau.slicer import stats_gcode
    except Exception:
        return
    for f in fichiers:
        try:
            st = f.stat()
            g = stats_gcode(f).get("filament_g")
            _cache(f).write_text(json.dumps({"taille": st.st_size, "mtime": st.st_mtime_ns, "grammes": g}), encoding="utf8")
        except Exception:
            pass
        finally:
            with _chauffe:
                _en_attente.discard(str(f))


def _nom(dossier: Path, plateau: str) -> str:
    """Nom lisible : ce que contient le plateau (plateaux.json), sinon l'identifiant du plateau."""
    try:
        for p in json.loads((dossier / "plateaux.json").read_text(encoding="utf8")):
            if p.get("id") == plateau:
                types = ", ".join(sorted(set(str(t) for t in p.get("types", []))))
                return f"{types} ×{p.get('nb', 1)}" if types else f"plateau {plateau}"
    except (OSError, ValueError):
        pass
    return f"plateau {plateau}"


def lister(jobs_dir: Path, n: int = 40) -> list[dict]:
    trouves = []
    for f in jobs_dir.glob("*/*.gcode"):
        m = _GCODE.match(f.name)
        if not m or f.name.endswith(".BLOQUE.gcode") or not f.is_file():
            continue
        trouves.append((f.stat().st_mtime, f, m))
    trouves.sort(key=lambda x: -x[0])
    out, a_calculer = [], []
    for date, f, m in trouves[:max(1, min(n, 200))]:
        g = _grammes_en_cache(f)
        if g is None:
            a_calculer.append(f)
        t = _temps_entete(f)
        out.append({"job": f.parent.name, "plateau": m["plateau"], "qualite": m["qualite"], "nom": _nom(f.parent, m["plateau"]),
                    "minutes": round(t / 60) if t else None, "grammes": g, "date": date})
    with _chauffe:
        neufs = [f for f in a_calculer if str(f) not in _en_attente]
        _en_attente.update(str(f) for f in neufs)
    if neufs:
        threading.Thread(target=_calculer, args=(neufs,), daemon=True, name="ary-grammes").start()
    return out


def monter(app, ctx):
    garde = [Depends(locale)]
    version = {"v": None}

    def _version() -> str:
        if version["v"] is None:
            try:
                from atelier.noyau import synchro
                _, n = synchro.git("rev-list", "--count", "HEAD")
                _, h = synchro.git("rev-parse", "--short", "HEAD")
                version["v"] = f"v1.{n.strip() or '0'} ({h.strip() or '?'})"
            except Exception:
                version["v"] = ""
        return version["v"]

    @app.get("/api/ary/lien", dependencies=garde)
    def ary_lien():
        return {"ok": True, "app": "SHW 3DLAB", "version": _version()}

    @app.get("/api/ary/impressions", dependencies=garde)
    def ary_impressions(n: int = 40):
        return lister(ctx.JOBS_DIR, n)
