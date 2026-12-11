"""RENDU « BOUTIQUE » (SHW 3DLAB) : images produit haute definition d'une piece, calculees automatiquement.

Contrat :
    rendre(maillages, couleurs, vue="trois_quarts", fond="blanc", taille=(1600, 1200), coupe_z=None,
           dossier=CACHE) -> Path du PNG (mis en cache par empreinte geometrie + couleurs + vue + fond + taille)
        maillages : trimesh en mm, Z vers le haut ; le 1er = corps (couleurs[0]), les suivants = decor (couleurs[1], [2]...)
        vue       : "trois_quarts" | "face" | "dessus" | "detail" (gros plan du 3/4) | "situation" (posee sur du bois)
                    | "dos" (piece retournee, vue de 3/4 : verso, QR code au dos)
        fond      : "blanc" (studio clair) | "transparent" (PNG RGBA, ombre douce conservee en transparence)
    moteur() -> "blender" | "interne" : Blender en ligne de commande s'il est installe (jamais installe par nous),
        sinon le rendu interne de atelier/produits/rendu_cartes.py (lancer de rayons embree, PLA mat-satine,
        studio 3 points, ombre douce). SHW_SANS_BLENDER=1 force le rendu interne ; SHW_BLENDER=<exe> impose un exe.
    maillages_job(dossier_job, fichier, bobines) -> (maillages, couleurs) : la 1re piece d'un travail tranche.
        Un fichier tranche a CHANGEMENT DE COULEUR A LA HAUTEUR (K2 SE, pause « couleur » du .meta.json) est coupe en
        tranches aux hauteurs du changement : corps en couleur de depart, dessus (relief, texte, logo) en couleur suivante.
    decouper_couleurs(maillage, [(z, couleur)], couleur_depart) -> (tranches, couleurs) : idem pour tout maillage.
    couleur_decor(c1, candidates) : couleur 2 lisible quand le decor a la meme couleur que le corps (meme regle que
        l'impression : la plus eloignee parmi les bobines, sinon blanc sur fonce / noir sur clair).

Fond transparent : deux rendus (fond blanc puis noir) ; alpha = 1 - (blanc - noir) : la piece est opaque, l'ombre
douce devient un noir semi-transparent, le fond lointain disparait exactement.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ICI = Path(__file__).resolve().parents[2]
CACHE = ICI / "sortie" / "rendus_boutique"
VUES = {"trois_quarts": "Trois quarts", "face": "Face", "dessus": "Dessus", "detail": "Détail",
        "situation": "En situation", "dos": "Dos"}
VUES_DEFAUT = ("trois_quarts", "face", "dessus", "detail")
FONDS = ("blanc", "transparent")
BLANC = "#ffffff"
VERSION = 3                       # a monter si le rendu change : invalide le cache


# ================================================================== moteur
def trouver_blender() -> str | None:
    if os.environ.get("SHW_SANS_BLENDER") == "1":
        return None
    imp = os.environ.get("SHW_BLENDER")
    if imp:
        return imp if Path(imp).is_file() else None
    w = shutil.which("blender")
    if w:
        return w
    racines = [Path(os.environ.get(v, "")) for v in ("ProgramFiles", "ProgramFiles(x86)")]
    cands = []
    for r in racines:
        if str(r) and r.is_dir():
            cands += sorted((r / "Blender Foundation").glob("*/blender.exe"), reverse=True)
            cands += [r / "Steam" / "steamapps" / "common" / "Blender" / "blender.exe"]
    for lettre in "CDE":
        cands += [Path(f"{lettre}:/SteamLibrary/steamapps/common/Blender/blender.exe")]
    for c in cands:
        if c.is_file():
            return str(c)
    return None


def moteur() -> str:
    return "blender" if trouver_blender() else "interne"


# ================================================================== empreinte
def empreinte(maillages, couleurs, vue, fond, taille, coupe_z=None, finitions=None) -> str:
    h = hashlib.sha256(f"v{VERSION}|{moteur()}|{vue}|{fond}|{tuple(taille)}|{coupe_z}|{list(couleurs)}"
                       f"{'|' + json.dumps(finitions) if finitions else ''}".encode())
    for m in maillages:
        h.update(np.ascontiguousarray(np.round(np.asarray(m.vertices, float), 4)).tobytes())
        h.update(np.ascontiguousarray(np.asarray(m.faces, np.int64)).tobytes())
    return h.hexdigest()[:24]


# ================================================================== rendu interne
def _interne(maillages, couleurs, vue, fond_hex, taille, coupe_z, finitions=None):
    from atelier.produits import rendu_cartes as rc
    return rc.photo(maillages, tuple(couleurs), vue, taille, fond_hex, coupe_z=coupe_z, finitions=finitions)


def _matte(blanc: Image.Image, noir: Image.Image) -> Image.Image:
    b = np.asarray(blanc.convert("RGB"), np.float32) / 255
    n = np.asarray(noir.convert("RGB"), np.float32) / 255
    # le moteur pose son fond un peu en dessous du blanc pur (studio) : on normalise par l'ecart des fonds lointains
    ecart = max(float((b[0, 0] - n[0, 0]).mean()), 0.2)
    a = np.clip(1 - (b - n).mean(2) / ecart, 0, 1)
    rgb = np.clip(n / np.maximum(a, 1e-4)[..., None], 0, 1)
    a[a < 0.004] = 0
    out = np.dstack([rgb * 255, a * 255]).round().astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def _bois(W, H) -> Image.Image:
    """Plateau de bois clair procedural (veines douces, sans fichier)."""
    rng = np.random.default_rng(7)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)

    def bruit(lignes, colonnes):                 # bruit etire le long des fibres (axe X)
        g = (rng.random((lignes, colonnes)) * 255).astype(np.uint8)
        return np.asarray(Image.fromarray(g).resize((W, H), Image.BICUBIC), np.float32) / 255
    b1, b2 = bruit(max(4, H // 40), 5), bruit(max(8, H // 3), 3)
    cernes = 0.5 + 0.5 * np.sin(y / H * 24 * math.pi + b1 * 7.0 + np.sin(x / W * 2.2 + 0.7) * 1.6)
    cernes = cernes ** 3                          # cernes fins et sombres, bois de printemps clair
    t = np.clip(0.75 * cernes + 0.35 * (b2 - 0.5), 0, 1)
    clair, fonce = np.array([222, 190, 148], np.float32), np.array([160, 112, 70], np.float32)
    rgb = clair * (1 - t[..., None] * 0.6) + fonce * (t[..., None] * 0.6)
    lum = 1.0 - 0.18 * ((x / W - 0.5) ** 2 + (y / H - 0.35) ** 2)       # leger vignettage de studio
    return Image.fromarray(np.clip(rgb * lum[..., None], 0, 255).astype(np.uint8), "RGB")


def _boite_detail(img: Image.Image, facteur=1.8):
    """Detail : cadre 1/facteur centre sur la piece (zone non-fond, mediane = la ou il y a le plus de matiere)."""
    W, H = img.size
    a = np.asarray(img.convert("RGB"), np.int16)
    fond = a[2, 2]
    masque = np.abs(a - fond).sum(2) > 30
    ys, xs = np.nonzero(masque)
    cx, cy = (float(np.median(xs)), float(np.median(ys))) if len(xs) else (W / 2, H / 2)
    w, h = W / facteur, H / facteur
    x0 = min(max(cx - w / 2, 0), W - w)
    y0 = min(max(cy - h / 2, 0), H - h)
    return (round(x0), round(y0), round(x0 + w), round(y0 + h))


def _rendu_interne(maillages, couleurs, vue, fond, taille, coupe_z, finitions=None) -> Image.Image:
    W, H = taille
    if vue == "detail":                       # rendu plus grand puis recadre : le detail reste net
        f = 1.6
        grand = (int(W * f), int(H * f))
        b = _interne(maillages, couleurs, "trois_quarts", BLANC, grand, coupe_z, finitions)
        boite = _boite_detail(b, f)
        if fond == "transparent":              # meme recadrage sur les deux rendus
            n = _interne(maillages, couleurs, "trois_quarts", "#000000", grand, coupe_z, finitions)
            return _matte(b.crop(boite), n.crop(boite)).resize((W, H), Image.LANCZOS)
        return b.crop(boite).resize((W, H), Image.LANCZOS)
    base_vue = "trois_quarts" if vue == "situation" else vue
    if fond == "transparent" or vue == "situation":
        b = _interne(maillages, couleurs, base_vue, BLANC, taille, coupe_z, finitions)
        n = _interne(maillages, couleurs, base_vue, "#000000", taille, coupe_z, finitions)
        rgba = _matte(b, n)
        if vue == "situation":
            bois = _bois(W, H).convert("RGBA")
            bois.alpha_composite(rgba)
            return bois.convert("RGB") if fond != "transparent" else bois
        return rgba
    return _interne(maillages, couleurs, base_vue, BLANC, taille, coupe_z, finitions)


# ================================================================== Blender (si installe)
_SCRIPT_BLENDER = r'''
import bpy, json, math, sys
from mathutils import Vector
a = json.loads(open(sys.argv[sys.argv.index("--") + 1], encoding="utf8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
try:
    sc.render.engine = "CYCLES"; sc.cycles.samples = 96; sc.cycles.use_denoising = True
except Exception:
    sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
sc.render.resolution_x, sc.render.resolution_y = a["taille"]
sc.render.film_transparent = a["transparent"]
sc.view_settings.view_transform = "Standard"
objs = []
for i, (f, c) in enumerate(zip(a["fichiers"], a["couleurs"])):
    try:
        bpy.ops.wm.stl_import(filepath=f)
    except Exception:
        bpy.ops.import_mesh.stl(filepath=f)
    o = bpy.context.selected_objects[0]
    o.scale = (0.001, 0.001, 0.001)
    m = bpy.data.materials.new("pla%d" % i); m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    h = c.lstrip("#"); rgb = [((int(h[k:k+2], 16) / 255) ** 2.2) for k in (0, 2, 4)]
    p.inputs["Base Color"].default_value = (*rgb, 1); p.inputs["Roughness"].default_value = 0.55
    o.data.materials.append(m); objs.append(o)
bpy.context.view_layer.update()
pts = [o.matrix_world @ Vector(v) for o in objs for v in o.bound_box]
mn = Vector([min(p[k] for p in pts) for k in range(3)]); mx = Vector([max(p[k] for p in pts) for k in range(3)])
c = (mn + mx) / 2; r = max((mx - mn).length / 2, 1e-3)
bpy.ops.mesh.primitive_plane_add(size=r * 60, location=(c.x, c.y, mn.z))
sol = bpy.context.object
if a["transparent"]:
    sol.is_shadow_catcher = True
else:
    ms = bpy.data.materials.new("sol"); ms.use_nodes = True
    ms.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (1, 1, 1, 1)
    sol.data.materials.append(ms)
el, az = {"trois_quarts": (35, -24), "face": (63, -10), "dessus": (89.9, 0), "detail": (35, -24)}[a["vue"]]
d = Vector((math.sin(math.radians(az)) * math.cos(math.radians(el)), -math.cos(math.radians(az)) * math.cos(math.radians(el)), math.sin(math.radians(el))))
cam = bpy.data.cameras.new("cam"); cam.lens = 85
co = bpy.data.objects.new("cam", cam); sc.collection.objects.link(co); sc.camera = co
dist = r / math.tan(math.atan(18 / 85)) * (1.25 if a["vue"] != "detail" else 0.6)
co.location = c + d * dist
co.rotation_euler = (c - co.location).to_track_quat("-Z", "Y").to_euler()
for nom, e, z, p, t in (("cle", 40, -125, 900, 4), ("appoint", 30, 70, 250, 8), ("contre", 35, 160, 400, 3)):
    L = bpy.data.lights.new(nom, "AREA"); L.energy = p * r * r * 40; L.size = r * t
    lo = bpy.data.objects.new(nom, L); sc.collection.objects.link(lo)
    v = Vector((math.sin(math.radians(az + z)) * math.cos(math.radians(e)), -math.cos(math.radians(az + z)) * math.cos(math.radians(e)), math.sin(math.radians(e))))
    lo.location = c + v * r * 6; lo.rotation_euler = (c - lo.location).to_track_quat("-Z", "Y").to_euler()
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (1, 1, 1, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.6
sc.render.filepath = a["sortie"]; sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGBA" if a["transparent"] else "RGB"
bpy.ops.render.render(write_still=True)
'''


def _rendu_blender(exe, maillages, couleurs, vue, fond, taille) -> Image.Image | None:
    if vue == "situation":
        return None
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        fichiers = []
        for i, m in enumerate(maillages):
            f = t / f"m{i}.stl"; m.export(f); fichiers.append(str(f))
        cols = [couleurs[min(i, len(couleurs) - 1)] for i in range(len(maillages))]
        args = {"fichiers": fichiers, "couleurs": cols, "vue": vue, "taille": list(taille),
                "transparent": fond == "transparent", "sortie": str(t / "r.png")}
        (t / "a.json").write_text(json.dumps(args), encoding="utf8")
        (t / "s.py").write_text(_SCRIPT_BLENDER, encoding="utf8")
        try:
            subprocess.run([exe, "-b", "--factory-startup", "-P", str(t / "s.py"), "--", str(t / "a.json")],
                           capture_output=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            return None
        r = t / "r.png"
        return Image.open(r).copy() if r.exists() else None


# ================================================================== point d'entree
def grouper(maillages, couleurs):
    """Une couleur par maillage -> au plus 3 groupes (le moteur interne : corps, decor, 3e couleur), dans l'ordre."""
    import trimesh
    cols = [couleurs[min(i, len(couleurs) - 1)] for i in range(len(maillages))]
    if len(maillages) <= 1 or (len(maillages) == len(couleurs) and len(set(cols)) == len(cols) and len(cols) <= 3):
        return list(maillages), cols[:max(1, len(maillages))]
    ordre, groupes = [], {}
    for m, c in zip(maillages, cols):
        if c not in groupes:
            ordre.append(c); groupes[c] = []
        groupes[c].append(m)
    if len(ordre) > 3:                       # au-dela : les groupes en trop rejoignent le decor
        for c in ordre[3:]:
            groupes[ordre[1]] += groupes.pop(c)
        ordre = ordre[:3]
    return [trimesh.util.concatenate(groupes[c]) for c in ordre], ordre


def rendre(maillages, couleurs=("#e8e3d8", "#d4a017"), vue="trois_quarts", fond="blanc", taille=(1600, 1200),
           coupe_z=None, dossier: Path | None = None, finitions=None) -> Path:
    """finitions (rendu interne) : une par couleur, "pla" | "mat" | "soie" | "paillete" | ["multicolore", [#hex...]]."""
    vue = vue if vue in VUES else "trois_quarts"
    rendu_vue = "trois_quarts" if vue == "dos" else vue
    fond = fond if fond in FONDS else "blanc"
    taille = (max(64, min(4096, int(taille[0]))), max(64, min(4096, int(taille[1]))))
    maillages = [m for m in (maillages or []) if m is not None and len(getattr(m, "faces", [])) > 0]
    if not maillages:
        raise ValueError("aucun maillage à rendre")
    couleurs = [c if isinstance(c, str) and c.startswith("#") and len(c) == 7 else "#e8e3d8" for c in (couleurs or [])] or ["#e8e3d8"]
    entree = list(couleurs)
    if vue == "dos":                                   # on retourne la piece (axe Y, sens de lecture du verso), posee a z = 0
        import numpy as _np
        zmax = max(float(m.bounds[1][2]) for m in maillages)
        R = _np.diag([-1.0, 1.0, -1.0, 1.0]); R[2, 3] = zmax
        retournes = []
        for m in maillages:
            m = m.copy(); m.apply_transform(R); retournes.append(m)
        maillages = retournes
        if coupe_z is not None:                        # changement de couleur a la hauteur : dessus et dessous s'inversent
            coupe_z = zmax - float(coupe_z)
            if len(couleurs) >= 2:
                couleurs = [couleurs[1], couleurs[0]] + list(couleurs[2:])
                if finitions and len(finitions) >= 2:
                    finitions = [finitions[1], finitions[0]] + list(finitions[2:])
    maillages, couleurs = grouper(maillages, couleurs)
    if coupe_z is not None and len(couleurs) == len(maillages) and len(entree) > len(couleurs):
        couleurs = couleurs + [entree[len(couleurs)]]   # changement a la hauteur : le dessus prend la couleur suivante
    if finitions:                                      # la finition suit sa couleur (grouper() peut reordonner)
        fmap = {c: f for c, f in zip(entree, finitions)}
        finitions = [fmap.get(c, "pla") for c in couleurs]
    dossier = Path(dossier or CACHE)
    dossier.mkdir(parents=True, exist_ok=True)
    cle = empreinte(maillages, couleurs, rendu_vue, fond, taille, coupe_z, finitions)
    f = dossier / f"{cle}_{vue}_{fond}.png"
    if f.exists():
        return f
    img = None
    exe = trouver_blender()
    if exe:
        img = _rendu_blender(exe, maillages, couleurs, rendu_vue, fond, taille)
    if img is None:
        img = _rendu_interne(maillages, couleurs, rendu_vue, fond, taille, coupe_z, finitions)
    tmp = f.with_suffix(".tmp.png")
    img.save(tmp, optimize=True)
    os.replace(tmp, f)
    return f


# ================================================================== couleurs par element
def _rgb(c):
    try:
        h = str(c).lstrip("#")
        return tuple(int(h[k:k + 2], 16) for k in (0, 2, 4))
    except (TypeError, ValueError):
        return (136, 136, 136)


def _ecart(a, b) -> float:
    return sum((x - y) ** 2 for x, y in zip(_rgb(a), _rgb(b))) ** 0.5


def couleur_decor(c1: str, candidates=()) -> str:
    """Couleur 2 d'un decor qui aurait la couleur du corps : la plus eloignee des candidates (bobines), sinon contraste."""
    pool = [c for c in candidates or [] if isinstance(c, str) and c.startswith("#") and _ecart(c, c1) > 60]
    if pool:
        return max(pool, key=lambda c: _ecart(c, c1))
    r, g, b = _rgb(c1)
    return "#f2f2ee" if 0.299 * r + 0.587 * g + 0.114 * b < 128 else "#1d1d1f"


def decouper_couleurs(mesh, changements, couleur_depart: str):
    """Maillage (pose sur z = 0) coupe aux hauteurs de changement de filament -> (tranches, couleurs), du bas au haut."""
    from atelier.impression.changement_couleur import decouper_hauteur
    ch = sorted((float(z), c) for z, c in changements if z is not None and c)
    zmin, zmax = float(mesh.bounds[0][2]), float(mesh.bounds[1][2])
    ch = [(z, c) for z, c in ch if zmin + 1e-3 < z < zmax - 1e-3]
    if not ch:
        return [mesh], [couleur_depart]
    parts = decouper_hauteur(mesh, [z for z, _ in ch], [couleur_depart] + [c for _, c in ch])
    return [m for m, _ in parts], [c for _, c in parts]


def changements_meta(meta: dict) -> list:
    """[(z_mm, couleur_vers)] des pauses de changement de couleur d'un .meta.json (K2 SE, cycle manuel)."""
    out = []
    for x in (meta or {}).get("pauses") or []:
        if not isinstance(x, dict):
            continue
        cc = x.get("changement_couleur") if isinstance(x.get("changement_couleur"), dict) else None
        if cc and cc.get("vers_hex"):
            out.append((x.get("z_mm", cc.get("z_mm")), cc["vers_hex"], cc.get("de_hex")))   # z de la pause (milieu de couche)
        elif x.get("type") == "couleur" and isinstance(x.get("vers"), dict) and x["vers"].get("couleur"):
            out.append((x.get("z_mm"), x["vers"]["couleur"], (x.get("de") or {}).get("couleur")))
    return [(float(z), v, d) for z, v, d in out if z is not None]


# ================================================================== sources
def _couleur_bobine(bobines, bid, defaut="#e8e3d8"):
    for b in bobines or []:
        if b.get("id") == bid and b.get("couleur"):
            return b["couleur"]
    return defaut


def maillages_job(dossier: Path, fichier: str = "", bobines=None, couleur: str | None = None):
    """La 1re piece d'un travail : elements 00_*.stl assembles (couleur par type via couleurs.json), sinon piece.stl."""
    import trimesh
    dossier = Path(dossier)
    els = sorted(dossier.glob("00_*.stl"))
    if els:
        try:
            types = json.loads((dossier / "couleurs.json").read_text(encoding="utf8"))
        except (OSError, ValueError):
            types = {}
        # le plus gros volume = corps (couleur 1), les autres ensuite
        ms = [(trimesh.load_mesh(f, force="mesh"), f.stem[3:]) for f in els]
        ms.sort(key=lambda x: -float(np.prod(x[0].extents)))
        cols = [_couleur_bobine(bobines, types.get(t), "#e8e3d8" if i == 0 else "#d23a2a") for i, (_, t) in enumerate(ms)]
        return [m for m, _ in ms], cols
    for nom in ("piece.stl",):
        if (dossier / nom).exists():
            c, meta = couleur, {}
            metas = [dossier / f"{fichier}.meta.json"] if fichier else []
            metas += sorted(dossier.glob("*.gcode.meta.json")) + sorted(dossier.glob("*.gcode.3mf.meta.json"))
            for mf in metas:
                try:
                    meta = json.loads(mf.read_text(encoding="utf8"))
                    break
                except (OSError, ValueError):
                    meta = {}
            m = trimesh.load_mesh(dossier / nom, force="mesh")
            ch = changements_meta(meta)
            depart = (ch[0][2] if ch and ch[0][2] else None) or c or meta.get("couleur") or "#e8e3d8"
            if not ch:
                return [m], [c or meta.get("couleur") or "#e8e3d8"]
            m = m.copy()
            m.apply_translation([0, 0, -float(m.bounds[0][2])])       # repere plateau : z du changement
            return decouper_couleurs(m, [(z, v) for z, v, _ in ch], depart)
    centres = sorted(dossier.glob("*.centre.stl"))
    if centres:
        return [trimesh.load_mesh(centres[0], force="mesh")], [couleur or "#e8e3d8"]
    return [], []
