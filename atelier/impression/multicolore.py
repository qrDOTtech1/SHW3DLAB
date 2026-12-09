"""MULTICOLORE (AMS) : palette des bobines chargees, peinture par faces, estimation des purges, export 3MF.

* palette(etat)  : les emplacements du changeur (AMS lite de l'A1 : 4 emplacements) avec les VRAIES bobines du stock
  qui y sont chargees (champs imprimante / emplacement de atelier/impression/bobines.py) ; s'il n'y en a aucune, les
  bobines du stock (les mieux fournies d'abord) ; sinon 4 couleurs par defaut.
* peinture       : une liste d'emplacements par triangle (0 = couleur de l'objet, 1..4 = emplacement AMS), transmise
  compactee en RLE [valeur, nombre, valeur, nombre...] ; exportee dans le 3MF avec l'attribut `paint_color` que
  Bambu Studio / OrcaSlicer relisent comme une peinture multi-materiaux (codage TriangleSelector : "4", "8", "0C",
  "1C"... pour l'extrudeur 1, 2, 3, 4...).
* purges(...)    : couche par couche, les couleurs presentes -> nombre de changements de filament (ordre clair ->
  fonce dans la couche, la couche suivante reprend la derniere couleur), volume purge par changement d'apres l'ecart
  de couleur (logique de la matrice de purge des trancheurs Bambu, valeurs ESTIMEES), grammes, temps et cout.
* exporter_3mf() : 3MF multi-objets / multi-couleurs (core 3MF : basematerials + objets ; Bambu : extrudeur par objet
  dans Metadata/model_settings.config ; peinture par triangle). A ouvrir dans Bambu Studio pour trancher : ce module
  ne tranche pas et ne contacte AUCUNE imprimante.
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np

EMPLACEMENTS_AMS = 4                         # AMS lite de l'A1
COULEURS_DEFAUT = ["#f4f4f2", "#151515", "#d6332a", "#2a6fd6"]
DENSITE = {"PLA": 1.24, "PLA+": 1.24, "PETG": 1.27, "ABS": 1.04, "ASA": 1.07, "TPU": 1.21}
PURGE_MIN_MM3 = 140.0                        # changement entre deux couleurs proches
PURGE_CLAIR_MM3 = 560.0                      # supplement maxi (du noir vers le blanc)
PURGE_TEINTE_MM3 = 90.0                      # supplement quand la teinte change franchement
TEMPS_CHANGEMENT_S = 75.0                    # A1 + AMS lite : coupe, retrait, chargement, purge (ordre de grandeur)
RESTANT_MINI_G = 15.0                        # une bobine plus legere n'est pas proposee


# ------------------------------------------------------------------ couleurs
def rgb(hexa: str) -> tuple[float, float, float]:
    h = (hexa or "#888888").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return (0.53, 0.53, 0.53)


def luminance(hexa: str) -> float:
    """Clarte percue 0..100 (L* CIE approchee)."""
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb(hexa))
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return 116 * (y ** (1 / 3) if y > 0.008856 else 7.787 * y + 16 / 116) - 16


def _teinte(hexa: str) -> tuple[float, float]:
    r, g, b = rgb(hexa)
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < 1e-6:
        return 0.0, 0.0
    d = mx - mn
    h = ((g - b) / d % 6) if mx == r else ((b - r) / d + 2) if mx == g else ((r - g) / d + 4)
    return h * 60.0, d


def volume_purge(de: str, vers: str) -> float:
    """mm3 de filament purges pour passer de la couleur `de` a la couleur `vers` (estimation)."""
    if (de or "").lower() == (vers or "").lower():
        return 0.0
    dl = max(0.0, luminance(vers) - luminance(de)) / 100.0       # eclaircir coute cher, foncer presque rien
    (h1, c1), (h2, c2) = _teinte(de), _teinte(vers)
    dh = min(abs(h1 - h2), 360 - abs(h1 - h2)) / 180.0 if c1 > 0.15 and c2 > 0.15 else (1.0 if max(c1, c2) > 0.15 else 0.0)
    return round(PURGE_MIN_MM3 + PURGE_CLAIR_MM3 * dl + PURGE_TEINTE_MM3 * dh, 1)


# ------------------------------------------------------------------ palette
def _bobine_pub(b: dict, slot: int | None = None) -> dict:
    return {"slot": slot, "bobine": b.get("id"), "nom": b.get("nom", "?"), "couleur": b.get("couleur", "#888888"),
            "matiere": b.get("matiere", "PLA"), "restant_g": round(float(b.get("restant_g", 0) or 0), 1),
            "prix_kg": float(b.get("prix_kg", 20.0) or 20.0), "imprimante": b.get("imprimante"),
            "emplacement": b.get("emplacement")}


def palette(etat: dict, imprimante: str | None = None) -> dict:
    """Emplacements AMS (1..4) avec leurs bobines + stock disponible. source = ams | stock | defaut."""
    bobs = [b for b in etat.get("bobines", []) if isinstance(b, dict)]
    imps = {i.get("id"): i for i in etat.get("imprimantes", []) if isinstance(i, dict)}
    ams_ids = [i for i, x in imps.items() if x.get("ams")] if imprimante is None else [imprimante]
    charges = {}
    for b in bobs:
        e = b.get("emplacement")
        if b.get("imprimante") in ams_ids and e not in (None, "", "externe"):
            try:
                k = int(e)
            except (TypeError, ValueError):
                continue
            if 0 <= k < EMPLACEMENTS_AMS and k not in charges:
                charges[k] = b
    stock = sorted((b for b in bobs if float(b.get("restant_g", 0) or 0) >= RESTANT_MINI_G),
                   key=lambda b: -float(b.get("restant_g", 0) or 0))
    if charges:
        source = "ams"
        empl = [_bobine_pub(charges[k], k + 1) if k in charges else
                {"slot": k + 1, "bobine": None, "nom": "vide", "couleur": "#5a5f66", "matiere": None, "restant_g": 0}
                for k in range(EMPLACEMENTS_AMS)]
    elif stock:
        source = "stock"
        empl = [_bobine_pub(b, k + 1) for k, b in enumerate(stock[:EMPLACEMENTS_AMS])]
    else:
        source = "defaut"
        empl = [{"slot": k + 1, "bobine": None, "nom": f"Couleur {k + 1}", "couleur": c, "matiere": "PLA", "restant_g": None}
                for k, c in enumerate(COULEURS_DEFAUT)]
    return {"source": source, "emplacements": empl, "stock": [_bobine_pub(b) for b in stock],
            "imprimantes_ams": [{"id": i, "nom": imps[i].get("nom") or imps[i].get("modele")} for i in ams_ids if i in imps]}


def slots_pour(bobines: list[str], pal: dict) -> dict[str, int]:
    """Bobine -> emplacement (1..4) : celui ou elle est chargee, sinon le premier emplacement libre / de repli."""
    out, pris = {}, set()
    for e in pal["emplacements"]:
        if e.get("bobine") in bobines and e["bobine"] not in out:
            out[e["bobine"]] = e["slot"]; pris.add(e["slot"])
    libres = [e["slot"] for e in pal["emplacements"] if e["slot"] not in pris]
    for b in bobines:
        if b not in out:
            out[b] = libres.pop(0) if libres else EMPLACEMENTS_AMS + len(out) + 1
    return out


# ------------------------------------------------------------------ peinture (par triangle)
def rle_decode(rle, n_faces: int) -> np.ndarray:
    """[v, n, v, n...] -> tableau d'emplacements par triangle (0 = couleur de l'objet). Longueur forcee a n_faces."""
    out = np.zeros(n_faces, dtype=np.int16)
    if not rle:
        return out
    a = np.asarray(rle, dtype=np.int64).reshape(-1, 2)
    vals = np.repeat(a[:, 0], np.maximum(a[:, 1], 0))[:n_faces]
    out[:len(vals)] = np.clip(vals, 0, 16)
    return out


def rle_encode(slots) -> list[int]:
    s = np.asarray(slots, dtype=np.int64)
    if not len(s):
        return []
    cut = np.flatnonzero(np.diff(s)) + 1
    starts = np.r_[0, cut]
    lens = np.diff(np.r_[starts, len(s)])
    return np.column_stack([s[starts], lens]).ravel().tolist()


def code_peinture(extrudeur: int) -> str:
    """Code `paint_color` d'un triangle entier peint avec l'extrudeur n (1..16), codage TriangleSelector : etat < 3 sur
    2 bits decales de 2 ; sinon marqueur 0b11 puis (etat - 3) sur un quartet, chiffres hexa ecrits a l'envers."""
    if extrudeur <= 0:
        return ""
    if extrudeur < 3:
        return format(extrudeur << 2, "X")
    return format(extrudeur - 3, "X") + "C"


# ------------------------------------------------------------------ purges
def purges(objets: list[dict], couleurs: dict[int, str], couche: float = 0.2, matiere: str = "PLA",
           prix_kg: float = 20.0) -> dict:
    """objets = [{"mesh": trimesh, "slot": emplacement de l'objet, "faces": tableau d'emplacements par triangle ou
    None}] ; couleurs = {emplacement: "#hex"}. -> changements, volume / grammes purges, temps, detail par transition."""
    zmax = max((float(o["mesh"].bounds[1][2]) for o in objets), default=0.0)
    nl = max(1, int(np.ceil(zmax / couche)))
    presents: dict[int, np.ndarray] = {}
    for o in objets:
        m = o["mesh"]
        if not len(m.faces):
            continue
        tz = m.triangles[:, :, 2]
        lo = np.clip(np.floor(tz.min(1) / couche).astype(int), 0, nl - 1)
        hi = np.clip(np.ceil(tz.max(1) / couche).astype(int) - 1, 0, nl - 1)
        f = o.get("faces")
        sl = np.where(f > 0, f, o["slot"]) if f is not None else np.full(len(m.faces), o["slot"])
        for s in np.unique(sl):
            k = sl == s
            d = np.zeros(nl + 1, dtype=np.int64)
            np.add.at(d, lo[k], 1)
            np.add.at(d, np.minimum(hi[k], nl - 1) + 1, -1)
            pres = np.cumsum(d)[:nl] > 0
            presents[int(s)] = presents.get(int(s), np.zeros(nl, bool)) | pres
    if not presents:
        return {"couleurs": 0, "changements": 0, "purge_mm3": 0.0, "purge_g": 0.0, "temps_s": 0, "couches": 0}
    lum = {s: luminance(couleurs.get(s, "#888888")) for s in presents}
    courant, n_chg, vol, trans, couches_mc = None, 0, 0.0, {}, 0
    for i in range(nl):
        ici = [s for s in presents if presents[s][i]]
        if not ici:
            continue
        couches_mc += len(ici) > 1
        ordre = sorted(ici, key=lambda s: -lum[s])               # clair -> fonce : les purges les moins cheres
        if courant in ordre:
            ordre.remove(courant); ordre.insert(0, courant)
        for s in ordre:
            if courant is not None and s != courant:
                v = volume_purge(couleurs.get(courant, "#888888"), couleurs.get(s, "#888888"))
                n_chg += 1; vol += v
                cle = f"{courant}->{s}"
                t = trans.setdefault(cle, {"de": courant, "vers": s, "nombre": 0, "mm3": v})
                t["nombre"] += 1
            courant = s
    dens = DENSITE.get(matiere, 1.24)
    g = vol * dens / 1000
    return {"couleurs": len(presents), "changements": n_chg, "couches": nl, "couches_multicolores": couches_mc,
            "purge_mm3": round(vol, 0), "purge_g": round(g, 1), "cout_eur": round(g / 1000 * prix_kg, 2),
            "temps_s": int(n_chg * TEMPS_CHANGEMENT_S),
            "transitions": sorted(trans.values(), key=lambda t: -t["nombre"] * t["mm3"]),
            "note": "Estimation : purge par changement d'apres l'ecart de couleur (clair apres fonce = cher), "
                    f"{int(TEMPS_CHANGEMENT_S)} s par changement ; la tour de purge du trancheur s'ajoute. "
                    "Le trancheur donne la valeur exacte."}


# ------------------------------------------------------------------ export 3MF
def _xml_mesh(m, faces_slots=None) -> str:
    v = np.asarray(m.vertices, dtype=float)
    f = np.asarray(m.faces, dtype=np.int64)
    out = ["<mesh><vertices>"]
    out += [f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in v]
    out.append("</vertices><triangles>")
    codes = {}
    for i, (a, b, c) in enumerate(f):
        s = int(faces_slots[i]) if faces_slots is not None else 0
        if s > 0:
            pc = codes.setdefault(s, code_peinture(s))
            out.append(f'<triangle v1="{a}" v2="{b}" v3="{c}" paint_color="{pc}"/>')
        else:
            out.append(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>')
    out.append("</triangles></mesh>")
    return "".join(out)


def exporter_3mf(chemin: Path, objets: list[dict], filaments: list[dict], titre: str = "SHW 3DLAB") -> dict:
    """objets = [{"mesh", "nom", "slot" (1..n), "faces" (emplacements par triangle ou None)}] dans le repere du
    plateau ; filaments = [{"slot", "couleur", "matiere", "nom"}]. Ecrit un 3MF ouvrable par Bambu Studio / Orca."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fil = sorted(filaments, key=lambda x: x["slot"])
    idx = {x["slot"]: k for k, x in enumerate(fil)}
    mats = "".join(f'<base name="{escape(str(x.get("nom") or x.get("matiere") or "PLA"))}" displaycolor="{x["couleur"].upper()}FF"/>'
                   for x in fil)
    res, build, cfg = [f'<basematerials id="1">{mats}</basematerials>'], [], []
    peints = 0
    for k, o in enumerate(objets):
        oid = k + 2
        fs = o.get("faces")
        peints += int(np.count_nonzero(fs)) if fs is not None else 0
        res.append(f'<object id="{oid}" name="{escape(o.get("nom") or f"objet {k + 1}")}" type="model" pid="1" '
                   f'pindex="{idx.get(o["slot"], 0)}">{_xml_mesh(o["mesh"], fs)}</object>')
        build.append(f'<item objectid="{oid}" printable="1"/>')
        cfg.append(f'<object id="{oid}"><metadata key="name" value="{escape(o.get("nom") or f"objet {k + 1}")}"/>'
                   f'<metadata key="extruder" value="{int(o["slot"])}"/>'
                   f'<part id="1" subtype="normal_part"><metadata key="name" value="{escape(o.get("nom") or "")}"/>'
                   f'<metadata key="extruder" value="{int(o["slot"])}"/></part></object>')
    modele = ('<?xml version="1.0" encoding="UTF-8"?>\n'
              '<model unit="millimeter" xml:lang="fr-FR" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
              f'<metadata name="Title">{escape(titre)}</metadata><metadata name="Application">SHW 3DLAB</metadata>'
              f'<resources>{"".join(res)}</resources><build>{"".join(build)}</build></model>')
    types = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
             '<Default Extension="config" ContentType="text/xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    reglages = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>' + "".join(cfg)
                + '<plate><metadata key="plater_id" value="1"/>' + "".join(
                    f'<model_instance><metadata key="object_id" value="{k + 2}"/><metadata key="instance_id" value="0"/></model_instance>'
                    for k in range(len(objets))) + '</plate></config>')
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", modele)
        z.writestr("Metadata/model_settings.config", reglages)
    return {"fichier": chemin.name, "objets": len(objets), "filaments": [x["slot"] for x in fil],
            "triangles_peints": peints, "octets": chemin.stat().st_size}


def scene_multicolore(objets: list[dict], pal: dict, bobines: dict[str, dict]) -> tuple[list[dict], list[dict], dict]:
    """objets = [{"mesh", "nom", "bobine", "faces" (emplacements peints ou None)}] -> (objets 3MF avec slot, filaments,
    couleurs par slot). Les emplacements peints (1..4) sont ceux de la palette ; la couleur de l'objet est celle de
    sa bobine, rangee sur son emplacement AMS (ou un emplacement libre)."""
    slot_bob = slots_pour(list(dict.fromkeys(o["bobine"] for o in objets if o.get("bobine"))), pal)
    couleurs = {e["slot"]: e["couleur"] for e in pal["emplacements"]}
    noms = {e["slot"]: e["nom"] for e in pal["emplacements"]}
    mats = {e["slot"]: e.get("matiere") or "PLA" for e in pal["emplacements"]}
    for b, s in slot_bob.items():
        if b in bobines:
            couleurs[s] = bobines[b].get("couleur", couleurs.get(s, "#888888"))
            noms[s] = bobines[b].get("nom", noms.get(s)); mats[s] = bobines[b].get("matiere", "PLA")
    out = []
    for o in objets:
        s = slot_bob.get(o.get("bobine"), 1)
        out.append({**o, "slot": s})
    utilises = sorted({o["slot"] for o in out} | {int(v) for o in out if o.get("faces") is not None for v in np.unique(o["faces"]) if v > 0})
    fil = [{"slot": s, "couleur": couleurs.get(s, "#888888"), "matiere": mats.get(s, "PLA"), "nom": noms.get(s)}
           for s in range(1, max(utilises + [1]) + 1)]
    return out, fil, couleurs
