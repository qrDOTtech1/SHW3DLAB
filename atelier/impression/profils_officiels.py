"""PROFILS OFFICIELS des trancheurs : Bambu Studio (Bambu Lab A1 + AMS lite) et OrcaSlicer (Creality K2 SE).

Licence : ces fichiers sont sous GNU AGPL-3.0 (depots bambulab/BambuStudio et SoftFever/OrcaSlicer). Le depot SHW 3DLAB
n'a pas de licence AGPL : on NE les committe PAS. Ils sont telecharges A LA DEMANDE depuis GitHub dans
atelier/impression/profils/cache/ (ignore par git), avec leurs parents (« inherits ») pour pouvoir les aplatir.
Seules des VALEURS numeriques (hauteur de couche, nombre de parois, vitesses...) relevees dans ces profils sont
versionnees, dans profils/qualites_officielles.json, avec la source de chaque valeur : ce sont des faits, pas le texte
des fichiers. Voir profils/SOURCES.md.

Rien ici ne parle a une imprimante : seulement raw.githubusercontent.com, et seulement sur demande de l'utilisateur
(route /api/imprimer/profils/telecharger) ou d'un test explicite.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent / "profils"
CACHE = ICI / "cache"
QUALITES_JSON = ICI / "qualites_officielles.json"

DEPOTS = {
    "bambu_studio": {"depot": "bambulab/BambuStudio", "branche": "master", "racine": "resources/profiles/BBL",
                     "licence": "AGPL-3.0", "url_licence": "https://github.com/bambulab/BambuStudio/blob/master/LICENSE"},
    "orcaslicer": {"depot": "SoftFever/OrcaSlicer", "branche": "main", "racine": "resources/profiles/Creality",
                   "licence": "AGPL-3.0", "url_licence": "https://github.com/SoftFever/OrcaSlicer/blob/main/LICENSE"},
}

# fichiers UTILES seulement (machine, qualites, filaments courants) ; les parents sont suivis automatiquement
FICHIERS = {
    "bambu_a1": {"source": "bambu_studio", "machine": "machine/Bambu Lab A1 0.4 nozzle.json",
                 "process": {"brouillon": "process/0.28mm Extra Draft @BBL A1.json",
                             "standard": "process/0.20mm Standard @BBL A1.json",
                             "fine": "process/0.12mm Fine @BBL A1.json",
                             "boutique": "process/0.12mm Fine @BBL A1.json",
                             "vitrine": "process/0.08mm Extra Fine @BBL A1.json"},
                 "filaments": {"PLA": "filament/Bambu PLA Basic @BBL A1.json",
                               "PETG": "filament/Bambu PETG HF @BBL A1.json",
                               "TPU": "filament/Bambu TPU 95A @BBL A1.json"}},
    "creality_k2se": {"source": "orcaslicer", "machine": "machine/Creality K2 SE 0.4 nozzle.json",
                      # OrcaSlicer ne publie que 0.16 / 0.20 / 0.24 pour la K2 SE : brouillon et vitrine partent du plus
                      # proche, la hauteur de couche est ensuite fixee par reglages.QUALITES (0.28 / 0.08)
                      "process": {"brouillon": "process/0.24mm Standard @Creality K2 SE 0.4 nozzle.json",
                                  "standard": "process/0.20mm Standard @Creality K2 SE 0.4 nozzle.json",
                                  "fine": "process/0.16mm Standard @Creality K2 SE 0.4 nozzle.json",
                                  "boutique": "process/0.16mm Standard @Creality K2 SE 0.4 nozzle.json",
                                  "vitrine": "process/0.16mm Standard @Creality K2 SE 0.4 nozzle.json"},
                      "filaments": {"PLA": "filament/Generic PLA @K2 SE-all.json",
                                    "PLA+": "filament/Hyper PLA @K2 SE-all.json",
                                    "PETG": "filament/Generic PETG @K2 SE-all.json",
                                    "TPU": "filament/Generic TPU @K2 SE-all.json",
                                    "ABS": "filament/Generic ABS @K2 SE-all.json"}},
}


def url_brute(source: str, chemin: str) -> str:
    d = DEPOTS[source]
    return (f"https://raw.githubusercontent.com/{d['depot']}/{d['branche']}/"
            + urllib.parse.quote(f"{d['racine']}/{chemin}"))


def _local(source: str, chemin: str) -> Path:
    return CACHE / source / chemin


def _http(url: str, timeout: float = 20.0) -> bytes:
    hote = urllib.parse.urlparse(url).hostname
    if hote != "raw.githubusercontent.com":                    # jamais rien d'autre que GitHub
        raise ValueError(f"hote refuse : {hote}")
    req = urllib.request.Request(url, headers={"User-Agent": "SHW-3DLAB-profils"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _parent(source: str, chemin: str, nom: str) -> str:
    """Les parents vivent dans le meme dossier (process/, machine/, filament/), parfois dans un sous-dossier base/."""
    return str(Path(chemin).parent.as_posix()) + "/" + nom + ".json"


def telecharger(recuperer=_http, forcer: bool = False) -> dict:
    """Telecharge les fichiers utiles + leurs parents dans le cache. Rend un rapport (fichiers, erreurs)."""
    faits, erreurs, vus = [], [], set()

    def un(source, chemin, profondeur=0):
        if (source, chemin) in vus or profondeur > 12:
            return
        vus.add((source, chemin))
        f = _local(source, chemin)
        try:
            if forcer or not f.exists():
                brut = recuperer(url_brute(source, chemin))
                json.loads(brut.decode("utf8"))                  # refuse un fichier qui n'est pas du JSON
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(brut)
            faits.append(f"{source}/{chemin}")
            d = json.loads(f.read_text(encoding="utf8"))
        except Exception as e:
            erreurs.append(f"{source}/{chemin} : {e}")
            return
        if d.get("inherits"):
            essais = [_parent(source, chemin, d["inherits"])]
            essais.append(str(Path(chemin).parent.as_posix()) + "/base/" + d["inherits"] + ".json")
            for p in essais:
                avant = len(erreurs)
                un(source, p, profondeur + 1)
                if len(erreurs) == avant:
                    break
                erreurs.pop()                                     # le 1er chemin n'existait pas : on essaie l'autre

    for mid, spec in FICHIERS.items():
        s = spec["source"]
        for chemin in [spec["machine"], *spec["process"].values(), *spec["filaments"].values()]:
            un(s, chemin)
    CACHE.mkdir(parents=True, exist_ok=True)
    rapport = {"date": time.time(), "fichiers": sorted(set(faits)), "erreurs": erreurs,
               "licences": {k: v["licence"] for k, v in DEPOTS.items()}}
    (CACHE / "rapport.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf8")
    return rapport


def aplatir(source: str, chemin: str) -> dict:
    """Profil avec tous ses parents fusionnes (l'enfant gagne). KeyError si absent du cache."""
    chaine, c, garde = [], chemin, 0
    while c and garde < 12:
        f = _local(source, c)
        if not f.exists():
            alt = _local(source, str(Path(c).parent.parent.as_posix()) + "/" + Path(c).name) if "/base/" in c else None
            if alt is None or not alt.exists():
                raise KeyError(f"profil absent du cache : {source}/{c}")
            f = alt
        d = json.loads(f.read_text(encoding="utf8"))
        chaine.append(d)
        if not d.get("inherits"):
            break
        p = _parent(source, c, d["inherits"])
        c = p if _local(source, p).exists() else str(Path(c).parent.as_posix()) + "/base/" + d["inherits"] + ".json"
        garde += 1
    out = {}
    for d in reversed(chaine):
        out.update(d)
    out.pop("inherits", None)
    return out


def profil(modele: str, qualite: str) -> dict | None:
    """Profil de qualite aplati pour un modele, ou None si non telecharge."""
    spec = FICHIERS.get(modele)
    if not spec:
        return None
    try:
        return aplatir(spec["source"], spec["process"][qualite])
    except KeyError:
        return None


def etat() -> dict:
    r = {}
    try:
        r = json.loads((CACHE / "rapport.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        pass
    return {"telecharges": bool(r.get("fichiers")), "rapport": r, "depots": DEPOTS,
            "valeurs_versionnees": QUALITES_JSON.exists()}


def qualites_officielles() -> dict:
    """Valeurs relevees dans les profils officiels (versionnees, sans le texte AGPL)."""
    try:
        return json.loads(QUALITES_JSON.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


CLES_RELEVEES = {"layer_height": float, "wall_loops": int, "top_shell_layers": int, "bottom_shell_layers": int,
                 "sparse_infill_density": str, "sparse_infill_pattern": str, "outer_wall_speed": float,
                 "inner_wall_speed": float, "sparse_infill_speed": float, "initial_layer_speed": float,
                 "support_type": str, "brim_type": str, "ironing_type": str, "seam_position": str}


def relever() -> dict:
    """Construit qualites_officielles.json a partir du cache (a relancer apres un nouveau telechargement)."""
    out = {"_source": "valeurs relevees dans les profils systeme officiels (AGPL-3.0, non redistribues) : "
                      + ", ".join(f"{k} = github.com/{v['depot']}" for k, v in DEPOTS.items()),
           "_date": time.strftime("%Y-%m-%d")}
    for mid, spec in FICHIERS.items():
        out[mid] = {}
        for q, chemin in spec["process"].items():
            p = aplatir(spec["source"], chemin)
            v = {}
            for k, t in CLES_RELEVEES.items():
                if k in p:
                    x = p[k][0] if isinstance(p[k], list) else p[k]
                    try:
                        v[k] = t(x)
                    except (TypeError, ValueError):
                        v[k] = x
            v["_fichier"] = f"{DEPOTS[spec['source']]['depot']}/{DEPOTS[spec['source']]['racine']}/{chemin}"
            out[mid][q] = v
    QUALITES_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf8")
    return out


if __name__ == "__main__":                                   # python -m atelier.impression.profils_officiels
    r = telecharger()
    print(len(r["fichiers"]), "fichier(s),", len(r["erreurs"]), "erreur(s)")
    for e in r["erreurs"]:
        print("  ", e)
    print(json.dumps(relever(), ensure_ascii=False, indent=1)[:3000])
