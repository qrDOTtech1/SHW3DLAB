"""GALERIE de l'onglet Impression : les fichiers deja tranches de sortie/jobs presentes en cartes.

Pour chaque fichier (.gcode K2 SE, .gcode.3mf Bambu) : nom lisible, taille, date, matiere, temps et grammes estimes,
projet (type de creation qui l'a produit), imprimantes compatibles, deja imprime ou non (journal des envois), et une
miniature.

Tout est LU : aucune ligne ici ne parle a une imprimante. Les lectures couteuses sont mises en cache a cote du fichier :
  <fichier>.galerie.json   entetes lus (taille + mtime pour invalider)
  <fichier>.ary.json       grammes calcules sur tout le G-code (cache PARTAGE avec server/ext/ary.py, meme format)
  <fichier>.vignette.png   miniature (regeneree si le fichier est plus recent)

Sources de la miniature, dans l'ordre : vignette embarquee du 3MF (Metadata/plate_N.png), vignette embarquee du G-code
(« ; thumbnail begin » PrusaSlicer / Orca / Bambu), rendu du STL du plateau (plateau_<id>.stl a cote), sinon trace du
G-code vu de dessus, dessine ici.

Sources de la matiere, de la plus sure a la moins sure : fiche ecrite au tranchage (<fichier>.meta.json, ecrite par
server/app.py), entetes du fichier (3MF : filament_type ; G-code : ; filament_type =), bobine du plateau (plateaux.json
-> bobine actuelle de l'atelier, marquee « bobine actuelle »), temperature de buse (marquee « estimee »).
"""
from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from pathlib import Path

from atelier.impression import controle
from atelier.impression.imprimantes import MODELES

# produit -> libelle ; types d'elements qui le signent (pour les travaux d'avant la fiche meta.json)
PROJETS = {"porte_cle": "Porte-clés prénom", "porte_jeton": "Porte-jeton", "porte_cle_jeton": "Porte-clés jeton",
           "porte_serviette": "Porte-serviette", "creation": "Création 3D", "keycaps": "Keycaps", "test": "Essai"}
SIGNATURES = [("keycaps", {"keycap", "touche"}), ("porte_serviette", {"plaque", "crochets"}),
              ("porte_cle_jeton", {"corps", "coulisseau", "jeton"}), ("porte_cle", {"base", "prenom"})]
_GCODE_NOM = re.compile(r"^(?P<plateau>.+)_(?P<qualite>rapide|normal|fin|art|[a-z]+)\.gcode$")
VERSION_CACHE = 2


def _sans_ref(nom: str) -> str:
    """Nom d'origine d'un fichier etiquete « <nom court>_<reference>_b1_1_normal.gcode » (references.py)."""
    m = re.match(r"^[A-Za-z0-9-]*_SHW-[A-Z]-\d{4,}_(.+)$", nom)
    return m.group(1) if m else nom


def est_tranche(nom: str) -> bool:
    n = nom.lower()
    return (n.endswith(".gcode") or n.endswith(".gcode.3mf")) and not n.endswith(".bloque.gcode")


# ------------------------------------------------------------------ lecture des entetes
def _hms(texte: str) -> float | None:
    """« 1d 2h 3m 4s » -> secondes."""
    t, ok = 0.0, False
    for v, u in re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", texte):
        t += float(v) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u]
        ok = True
    return t if ok else None


def entetes_gcode(texte_debut: str, texte_fin: str = "") -> dict:
    """Ce que disent les commentaires du G-code (Cura, PrusaSlicer, OrcaSlicer, Bambu Studio)."""
    tout = texte_debut + "\n" + texte_fin
    out = {"temps_s": None, "grammes": None, "matiere": None, "machine": None, "temp_buse": None, "couleur": None}
    m = re.search(r"^;TIME:(\d+(?:\.\d+)?)", tout, re.M)
    if m:
        out["temps_s"] = float(m.group(1))
    else:
        m = re.search(r"^;\s*(?:estimated printing time(?: \(normal mode\))?|model printing time|total estimated time)\s*[=:]\s*([^;\n]+)",
                      tout, re.M | re.I)
        if m:
            out["temps_s"] = _hms(m.group(1))
    m = re.search(r"^;\s*(?:total )?filament used \[g\]\s*=\s*([\d.,\s]+)", tout, re.M | re.I)
    if m:
        try:
            out["grammes"] = round(sum(float(x) for x in re.split(r"[,\s]+", m.group(1).strip()) if x), 2) or None
        except ValueError:
            pass
    m = re.search(r"^;\s*filament_type\s*=\s*([^\n]+)", tout, re.M) or re.search(r"^;\s*MATERIAL(?:_TYPE)?\s*[:=]\s*([^\n]+)", tout, re.M)
    if m:
        out["matiere"] = ", ".join(dict.fromkeys(x.strip() for x in m.group(1).split(";") if x.strip())) or None
    m = re.search(r"^;\s*filament_colou?r\s*=\s*(#[0-9A-Fa-f]{6})", tout, re.M)
    if m:
        out["couleur"] = m.group(1).lower()
    m = (re.search(r"^;TARGET_MACHINE\.NAME:([^\n]+)", tout, re.M) or re.search(r"^;\s*printer_model\s*=\s*([^\n]+)", tout, re.M)
         or re.search(r"^;\s*printer_settings_id\s*=\s*([^\n]+)", tout, re.M))
    if m:
        out["machine"] = m.group(1).strip()
    m = re.search(r"^M10[49]\s+S(\d+)", tout, re.M)
    if m and int(m.group(1)) > 150:
        out["temp_buse"] = int(m.group(1))
    return out


def _lire_bornes(f: Path, debut: int = 65536, fin: int = 65536) -> tuple[str, str]:
    with open(f, "rb") as fh:
        a = fh.read(debut)
        fh.seek(0, 2)
        n = fh.tell()
        fh.seek(max(len(a), n - fin))
        b = fh.read()
    return a.decode("utf8", "ignore"), b.decode("utf8", "ignore")


def _matiere_temp(t: int | None) -> str | None:
    if not t:
        return None
    return "PLA" if t < 232 else "PETG" if t < 248 else "ABS / ASA"


def _bobine_plateau(dossier: Path, plateau: str | None) -> str | None:
    try:
        for p in json.loads((dossier / "plateaux.json").read_text(encoding="utf8")):
            if p.get("id") == plateau:
                return p.get("bobine")
    except (OSError, ValueError):
        pass
    return None


def projet_de(dossier: Path) -> str | None:
    try:
        meta = json.loads((dossier / "meta.json").read_text(encoding="utf8"))
        if meta.get("produit"):
            return str(meta["produit"])
    except (OSError, ValueError):
        pass
    if any(dossier.glob("keycaps*.zip")):
        return "keycaps"
    try:
        types = {str(e.get("type")) for e in json.loads((dossier / "elements.json").read_text(encoding="utf8"))}
    except (OSError, ValueError):
        types = set()
    for prod, sig in SIGNATURES:
        if types and sig & types == sig or (prod == "keycaps" and sig & types):
            return prod
    if types:
        return "creation"
    return None


def nom_lisible(dossier: Path, fichier: str) -> str:
    m = _GCODE_NOM.match(_sans_ref(fichier))
    if not m:
        return re.sub(r"\.gcode(\.3mf)?$", "", fichier)
    plateau, qualite = m["plateau"], m["qualite"]
    try:
        for p in json.loads((dossier / "plateaux.json").read_text(encoding="utf8")):
            if p.get("id") == plateau:
                types = ", ".join(sorted(set(str(t) for t in p.get("types", []))))
                return f"{types} ×{p.get('nb', 1)} · {qualite}" if types else f"plateau {plateau} · {qualite}"
    except (OSError, ValueError):
        pass
    return f"{plateau} · {qualite}"


def compatibles(type_f: str, machine: str | None) -> list[str]:
    """Modeles du catalogue qui acceptent ce fichier : extension d'abord, puis machine visee si le fichier la nomme."""
    out = []
    for mid, m in MODELES.items():
        fmt = (m.get("fichier") or {}).get("format")
        if (type_f == "gcode_3mf") != (fmt == "gcode_3mf"):
            continue
        if machine:
            mm = machine.lower()
            mots = [w for w in re.split(r"[\s_-]+", m["nom"].lower()) if w and w not in ("lab", "creality", "bambu")]
            if not all(w in mm for w in mots):
                continue
        out.append(mid)
    return out


def _cache_meta(f: Path) -> Path:
    return f.with_name(f.name + ".galerie.json")


def infos_fichier(f: Path, bobines: list | None = None) -> dict:
    """Entetes d'un fichier tranche (cache a cote). Rapide : on ne lit que le debut et la fin du G-code."""
    st = f.stat()
    try:
        c = json.loads(_cache_meta(f).read_text(encoding="utf8"))
        if c.get("v") == VERSION_CACHE and c.get("taille") == st.st_size and c.get("mtime") == st.st_mtime_ns:
            return c["infos"]
    except (OSError, ValueError, KeyError):
        pass
    type_f = controle.type_fichier(f.name)
    infos = {"temps_s": None, "grammes": None, "matiere": None, "matiere_source": None, "machine": None,
             "couleurs": [], "plateau_3mf": None}
    if type_f == "gcode_3mf":
        try:
            i3 = controle.inspecter_3mf(f)
            pl = i3["plateaux"][0] if i3["plateaux"] else {}
            infos["plateau_3mf"] = pl.get("index")
            infos["temps_s"] = pl.get("temps_s")
            infos["grammes"] = pl.get("poids_g")
            fils = pl.get("filaments") or []
            types = [x.get("type") for x in fils if x.get("type")] or [x.get("type") for x in i3["filaments_projet"] if x.get("type")]
            if types:
                infos["matiere"], infos["matiere_source"] = ", ".join(dict.fromkeys(types)), "fichier"
            infos["couleurs"] = [x["couleur"] for x in fils if x.get("couleur")] or \
                                [x["couleur"] for x in i3["filaments_projet"] if x.get("couleur")]
            infos["machine"] = i3.get("modele_imprimante") or (
                next((v["nom"] for v in controle.MODELES_3MF.values() if v["id"] == i3.get("modele_id")), None))
        except ValueError:
            pass
    else:
        debut, fin = _lire_bornes(f)
        e = entetes_gcode(debut, fin)
        infos.update({k: e[k] for k in ("temps_s", "grammes", "machine")})
        if e["matiere"]:
            infos["matiere"], infos["matiere_source"] = e["matiere"], "fichier"
        if e["couleur"]:
            infos["couleurs"] = [e["couleur"]]
        infos["temp_buse"] = e["temp_buse"]
    try:                                                    # fiche ecrite au tranchage : la plus sure
        meta = json.loads(f.with_name(f.name + ".meta.json").read_text(encoding="utf8"))
        if meta.get("matiere"):
            infos["matiere"], infos["matiere_source"] = meta["matiere"], "tranchage"
        if meta.get("couleur") and not infos["couleurs"]:
            infos["couleurs"] = [meta["couleur"]]
    except (OSError, ValueError):
        pass
    infos["type"] = type_f
    try:
        _cache_meta(f).write_text(json.dumps({"v": VERSION_CACHE, "taille": st.st_size, "mtime": st.st_mtime_ns,
                                              "infos": infos}), encoding="utf8")
    except OSError:
        pass
    return infos


# ------------------------------------------------------------------ journal : deja imprime ?
def imprimes(entrees: list) -> dict:
    """(job, fichier) et fichier seul -> derniere date de lancement reussi. Les vieilles entrees n'ont pas le job :
    elles comptent par nom de fichier."""
    out = {}
    for e in entrees:
        if e.get("genre") != "lancement" or e.get("accepte") is False:
            continue
        cle = (e.get("job"), e.get("fichier")) if e.get("job") else (None, e.get("fichier"))
        t = e.get("ts") or 0
        if t > out.get(cle, {}).get("ts", 0):
            out[cle] = {"ts": t, "t": e.get("t"), "imprimante": e.get("nom") or e.get("imprimante")}
    return out


def lister(jobs_dir: Path, journal: list, bobines: list | None = None, n: int = 200) -> list[dict]:
    """Cartes de la galerie, du plus recent au plus ancien. `grammes` peut manquer au premier passage pour un G-code
    Cura (son entete ne les donne pas) : voir `grammes_a_calculer`."""
    trouves = []
    for f in jobs_dir.glob("*/*"):
        if f.is_file() and est_tranche(f.name):
            try:
                trouves.append((f.stat(), f))
            except OSError:
                pass
    trouves.sort(key=lambda x: -x[0].st_mtime)
    deja = imprimes(journal)
    bob = {b.get("id"): b for b in (bobines or [])}
    out = []
    for st, f in trouves[:max(1, min(int(n), 500))]:
        try:
            infos = infos_fichier(f, bobines)
        except OSError:
            continue
        m = _GCODE_NOM.match(_sans_ref(f.name))
        plateau = m["plateau"] if m else None
        matiere, source, couleurs = infos.get("matiere"), infos.get("matiere_source"), list(infos.get("couleurs") or [])
        b = bob.get(_bobine_plateau(f.parent, plateau))
        if not matiere and b:
            matiere, source = b.get("matiere"), "bobine actuelle"
        if not couleurs and b and b.get("couleur"):
            couleurs = [b["couleur"]]
        if not matiere and infos.get("temp_buse"):
            matiere, source = _matiere_temp(infos["temp_buse"]), "estimée (température)"
        grammes = infos.get("grammes")
        if grammes is None and infos.get("type") == "gcode":
            grammes = _grammes_ary(f)
        imp = deja.get((f.parent.name, f.name)) or deja.get((None, f.name))
        projet = projet_de(f.parent)
        out.append({"job": f.parent.name, "fichier": f.name, "nom": nom_lisible(f.parent, f.name), "taille": st.st_size,
                    "date": st.st_mtime, "type": infos.get("type"), "matiere": matiere, "matiere_source": source,
                    "couleurs": couleurs[:4], "temps_s": infos.get("temps_s"), "grammes": grammes,
                    "machine": infos.get("machine"), "compatibles": compatibles(infos.get("type"), infos.get("machine")),
                    "projet": projet, "projet_nom": PROJETS.get(projet, projet) if projet else None,
                    "imprime": bool(imp), "imprime_le": imp["t"] if imp else None,
                    "imprime_sur": imp["imprimante"] if imp else None})
    return out


def _grammes_ary(f: Path) -> float | None:
    try:
        d = json.loads(f.with_name(f.name + ".ary.json").read_text(encoding="utf8"))
        st = f.stat()
        if d.get("taille") == st.st_size and d.get("mtime") == st.st_mtime_ns:
            return d.get("grammes")
    except (OSError, ValueError):
        pass
    return None


def grammes_a_calculer(jobs_dir: Path, cartes: list) -> list[Path]:
    return [jobs_dir / c["job"] / c["fichier"] for c in cartes if c["grammes"] is None and c["type"] == "gcode"]


# ------------------------------------------------------------------ miniatures
TAILLE = 256


def _vignette_3mf(f: Path, plateau: int | None) -> bytes | None:
    try:
        with zipfile.ZipFile(f) as z:
            noms = z.namelist()
            for n in (f"Metadata/plate_{plateau or 1}.png", "Metadata/plate_1.png", "Metadata/thumbnail.png",
                      "Auxiliaries/.thumbnails/thumbnail_middle.png", "Auxiliaries/.thumbnails/thumbnail_3mf.png"):
                if n in noms:
                    return z.read(n)
    except (zipfile.BadZipFile, OSError):
        pass
    return None


def vignette_gcode(texte: str) -> bytes | None:
    """La plus grande vignette PNG embarquee (« ; thumbnail begin LxH taille » ... « ; thumbnail end »)."""
    meilleure, aire = None, 0
    for m in re.finditer(r"^;\s*thumbnail(?:_PNG)? begin (\d+)x(\d+)[^\n]*\n(.*?)^;\s*thumbnail(?:_PNG)? end", texte, re.M | re.S):
        a = int(m.group(1)) * int(m.group(2))
        if a > aire:
            try:
                data = base64.b64decode("".join(l.lstrip("; ").strip() for l in m.group(3).splitlines()))
            except ValueError:
                continue
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                meilleure, aire = data, a
    return meilleure


def _png(img) -> bytes:
    b = io.BytesIO()
    img.save(b, "PNG", optimize=True)
    return b.getvalue()


def _hex(c: str | None, defaut=(255, 120, 40)):
    try:
        c = (c or "").lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return defaut


def rendu_stl(stl: Path, couleur: str | None = None, taille: int = TAILLE) -> bytes:
    """Vue 3/4 ombree d'un STL (algorithme du peintre, numpy + Pillow)."""
    import numpy as np
    import trimesh
    from PIL import Image, ImageDraw

    m = trimesh.load_mesh(stl, force="mesh")
    v = np.asarray(m.vertices, float)
    fa = np.asarray(m.faces)
    if len(fa) > 120000:
        fa = fa[np.random.default_rng(0).choice(len(fa), 120000, replace=False)]
    v = v - (v.min(0) + v.max(0)) / 2
    az, el = np.radians(-35), np.radians(35)
    rz = np.array([[np.cos(az), -np.sin(az), 0], [np.sin(az), np.cos(az), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, np.cos(el), -np.sin(el)], [0, np.sin(el), np.cos(el)]])
    p = v @ rz.T @ rx.T                                     # x droite, y profondeur, z haut
    tri = p[fa]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    lum = np.clip(0.35 + 0.65 * np.abs(n @ np.array([-0.35, -0.6, 0.72])), 0, 1)
    xy = p[:, [0, 2]]
    ech = (taille * 0.86) / max(np.ptp(xy[:, 0]), np.ptp(xy[:, 1]), 1e-6)
    xy = (xy - (xy.min(0) + xy.max(0)) / 2) * ech
    pts = np.stack([taille / 2 + xy[:, 0], taille / 2 - xy[:, 1]], 1)
    ordre = np.argsort(-tri[:, :, 1].mean(1))              # du plus loin au plus proche
    base = np.array(_hex(couleur), float)
    base = np.maximum(base, 45)                            # un filament noir reste lisible
    img = Image.new("RGBA", (taille, taille), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for k in ordre:
        c = tuple(int(x) for x in base * lum[k]) + (255,)
        d.polygon([tuple(pts[i]) for i in fa[k]], fill=c)
    return _png(img)


def rendu_trace(texte: str, couleur: str | None = None, taille: int = TAILLE) -> bytes | None:
    """Trace du G-code vu de dessus (segments extrudes seulement), teinte selon la hauteur."""
    from PIL import Image, ImageDraw

    x = y = z = e = 0.0
    rel_e = False
    segs = []
    for ligne in texte.splitlines():
        if not ligne or ligne[0] == ";":
            continue
        mots = ligne.split(";")[0].split()
        if not mots:
            continue
        op = mots[0]
        if op == "M83":
            rel_e = True
        elif op == "M82":
            rel_e = False
        elif op == "G92":
            for w in mots[1:]:
                if w[:1] == "E":
                    try:
                        e = float(w[1:])
                    except ValueError:
                        pass
        elif op in ("G0", "G1"):
            nx, ny, nz, de = x, y, z, 0.0
            for w in mots[1:]:
                try:
                    if w[0] == "X":
                        nx = float(w[1:])
                    elif w[0] == "Y":
                        ny = float(w[1:])
                    elif w[0] == "Z":
                        nz = float(w[1:])
                    elif w[0] == "E":
                        v = float(w[1:])
                        de = v if rel_e else v - e
                        e = e + v if rel_e else v
                except (ValueError, IndexError):
                    pass
            if de > 0 and (nx != x or ny != y):
                segs.append((x, y, nx, ny, nz))
            x, y, z = nx, ny, nz
    if not segs:
        return None
    xs = [s[0] for s in segs] + [s[2] for s in segs]
    ys = [s[1] for s in segs] + [s[3] for s in segs]
    zmax = max(s[4] for s in segs) or 1
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    ech = taille * 0.88 / max(x1 - x0, y1 - y0, 1e-6)
    ox, oy = taille / 2 - (x0 + x1) / 2 * ech, taille / 2 + (y0 + y1) / 2 * ech
    base = _hex(couleur)
    base = tuple(max(c, 60) for c in base)
    img = Image.new("RGBA", (taille, taille), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pas = max(1, len(segs) // 60000)
    for s in segs[::pas]:
        k = 0.45 + 0.55 * s[4] / zmax
        d.line([(ox + s[0] * ech, oy - s[1] * ech), (ox + s[2] * ech, oy - s[3] * ech)],
               fill=tuple(int(c * k) for c in base) + (255,), width=1)
    return _png(img)


def vignette(f: Path, couleur: str | None = None) -> tuple[bytes, str]:
    """PNG de la miniature et sa source. Cache <fichier>.vignette.png (refait si le fichier est plus recent)."""
    cache = f.with_name(f.name + ".vignette.png")
    src_cache = f.with_name(f.name + ".vignette.json")
    try:
        if cache.stat().st_mtime_ns >= f.stat().st_mtime_ns:
            src = json.loads(src_cache.read_text(encoding="utf8")).get("source", "cache")
            return cache.read_bytes(), src
    except (OSError, ValueError):
        pass
    data, source = None, None
    type_f = controle.type_fichier(f.name)
    if type_f == "gcode_3mf":
        data, source = _vignette_3mf(f, None), "3mf"
        if data is None:
            try:
                with zipfile.ZipFile(f) as z:
                    nom = next((n for n in z.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", n)), None)
                    texte = z.read(nom).decode("utf8", "ignore") if nom else ""
            except (zipfile.BadZipFile, OSError):
                texte = ""
            data, source = vignette_gcode(texte), "gcode"
            if data is None and texte:
                data, source = rendu_trace(texte, couleur), "trace"
    else:
        debut, _ = _lire_bornes(f, 1 << 20, 0)
        data, source = vignette_gcode(debut), "gcode"
        if data is None:
            m = _GCODE_NOM.match(_sans_ref(f.name))
            stl = f.parent / f"plateau_{m['plateau']}.stl" if m else None
            if stl is not None and stl.is_file():
                try:
                    data, source = rendu_stl(stl, couleur), "stl"
                except Exception:
                    data = None
        if data is None:
            data, source = rendu_trace(f.read_text(encoding="utf8", errors="ignore"), couleur), "trace"
    if data is None:
        return b"", "aucune"
    try:
        cache.write_bytes(data)
        src_cache.write_text(json.dumps({"source": source}), encoding="utf8")
    except OSError:
        pass
    return data, source
