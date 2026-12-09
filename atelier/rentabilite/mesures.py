"""Lecture des tranchages reels de l'atelier (sortie/jobs/<id>/) pour en faire des MESURES de candidat.

Un dossier de job contient elements.json (pieces et dimensions), plateaux.json (plateaux par bobine) et, pour chaque
plateau tranche, <plateau>_<qualite>.gcode. Les statistiques ne sont ecrites nulle part : on les recalcule en relisant
le G-code (atelier.noyau.slicer.stats_gcode : E cumule pour les grammes, modele de vitesse pour le temps). L'en-tete du
G-code est un bouche-trou (";TIME:6666", "Filament used: 0m") : il n'est jamais lu.

ATTENTION : un G-code tranche n'est NI imprime NI vendu. Ce module ne sert qu'a chiffrer un objet, jamais a compter une
production. Le temps est une ESTIMATION du trancheur (nature "tranchage"), corrigee par le journal quand il existe."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

JOB_OK = re.compile(r"[0-9a-f]{6,32}")
MOT_OK = re.compile(r"[A-Za-z0-9]+")
PLATEAU_OK = re.compile(r"[A-Za-z0-9_-]+")


def _json(f: Path, defaut):
    try:
        return json.loads(f.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return defaut


def _stats_defaut(chemin, matiere):
    from atelier.noyau.slicer import stats_gcode          # import tardif : le moteur reste utilisable sans le trancheur
    return stats_gcode(chemin, matiere)


def decrire_job(dossier: Path) -> dict | None:
    """Ce qu'on sait d'un job SANS relire les G-code (rapide) : plateaux, pieces, qualites tranchees ou non."""
    pls = _json(dossier / "plateaux.json", None)
    if not isinstance(pls, list) or not pls:
        return None
    els = _json(dossier / "elements.json", [])
    pieces = len({e.get("piece") for e in els if isinstance(e, dict)}) if isinstance(els, list) else 0
    dims = [0.0, 0.0, 0.0]
    for e in els if isinstance(els, list) else []:
        for i, v in enumerate((e.get("ext") or [])[:3]):
            dims[i] = max(dims[i], float(v))
    ids = [str(p.get("id")) for p in pls]
    qualites: dict = {}
    taille = 0
    for g in dossier.glob("*.gcode"):
        pid, _, q = g.stem.rpartition("_")
        if pid in ids and MOT_OK.fullmatch(q or ""):
            qualites.setdefault(q, set()).add(pid)
            taille += g.stat().st_size
    try:
        date = datetime.fromtimestamp((dossier / "plateaux.json").stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        date = None
    types = sorted({t for p in pls for t in (p.get("types") or [])})
    return {"job": dossier.name, "date": date, "pieces": pieces, "dimensions_mm": [round(x, 2) for x in dims],
            "types": types, "multicolore": len({p.get("bobine") for p in pls}) > 1,
            "plateaux": [{"id": str(p.get("id")), "bobine": p.get("bobine"), "nb": p.get("nb"), "types": p.get("types") or [],
                          "tient": p.get("tient", True)} for p in pls],
            "qualites": {q: {"tranches": sorted(s), "manquants": [i for i in ids if i not in s], "complet": len(s) == len(ids)}
                         for q, s in sorted(qualites.items())},
            "gcode_octets": taille}


def lister_jobs(jobs_dir: Path, tranches_seulement: bool = True, limite: int = 200) -> list:
    """Jobs de l'atelier, les plus recents d'abord. tranches_seulement : au moins un plateau tranche."""
    out = []
    if not Path(jobs_dir).is_dir():
        return out
    for d in Path(jobs_dir).iterdir():
        if not d.is_dir() or not JOB_OK.fullmatch(d.name):
            continue
        j = decrire_job(d)
        if j and (j["qualites"] or not tranches_seulement):
            out.append(j)
    out.sort(key=lambda j: j["date"] or "", reverse=True)
    return out[:limite]


def mesurer_job(jobs_dir: Path, job: str, qualite: str, etat: dict, cache: dict | None = None, stats_fn=None,
                pieces: int | None = None, imprimante: str | None = None) -> dict:
    """Mesure d'un job pour une qualite : temps et grammes de CHAQUE plateau tranche, plateaux manquants, et les requetes
    /api/trancher a lancer pour completer. cache : dict {cle: stats} mis a jour sur place (cle = fichier, taille, date)."""
    if not JOB_OK.fullmatch(job or "") or not MOT_OK.fullmatch(qualite or ""):
        raise ValueError("job ou qualité invalide")
    dossier = Path(jobs_dir) / job
    desc = decrire_job(dossier)
    if not desc:
        raise FileNotFoundError("job introuvable ou sans plateaux")
    stats_fn = stats_fn or _stats_defaut
    cache = cache if cache is not None else {}
    bobines = {b.get("id"): b for b in etat.get("bobines", [])}
    plateaux, manquants, a_trancher = [], [], []
    for p in desc["plateaux"]:
        if not PLATEAU_OK.fullmatch(p["id"]):
            continue
        g = dossier / f"{p['id']}_{qualite}.gcode"
        b = bobines.get(p["bobine"]) or {}
        if not g.exists():
            manquants.append(p["id"])
            a_trancher.append({"job": job, "plateau": p["id"], "qualite": qualite, "bobine": p["bobine"]})
            continue
        st_f = g.stat()
        matiere = b.get("matiere") or "PLA"
        cle = f"{job}/{g.name}|{st_f.st_size}|{st_f.st_mtime_ns}|{matiere}"
        st = cache.get(cle)
        if not st:
            brut = stats_fn(g, matiere)
            st = {"temps_s": int(brut["temps_s"]), "filament_g": float(brut["filament_g"]), "couches": brut.get("couches")}
            cache[cle] = st
        plateaux.append({"id": p["id"], "temps_s": st["temps_s"], "filament_g": st["filament_g"], "purge_g": None,
                         "bobine": p["bobine"], "bobine_nom": b.get("nom", ""), "matiere": matiere,
                         "prix_kg": b.get("prix_kg"), "nb": p.get("nb") or 0, "types": p.get("types") or [], "gcode": g.name})
    return {"origine": "tranchage", "job": job, "qualite": qualite, "imprimante": imprimante,
            "pieces": int(pieces) if pieces else desc["pieces"], "pieces_detectees": desc["pieces"],
            "complet": not manquants and bool(plateaux), "plateaux_manquants": manquants, "plateaux": plateaux,
            "a_trancher": a_trancher, "multicolore": desc["multicolore"], "dimensions_mm": desc["dimensions_mm"],
            "types": desc["types"],
            "note": "Temps estimé par le trancheur (modèle de vitesse), grammes calculés sur l'extrusion du G-code."}
