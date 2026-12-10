"""DOSSIER D'ENVOI POUR L'ATELIER PARTENAIRE NICO (aucune connexion : on prepare, Steven/Hugo envoient).

generer(...) cree sortie/envoi_nico/<reference>/ :
    fichiers/            les pieces au bon format selon la machine visee
                           impression 3D (impression_3d_pro, fdm_*) : STL (+ 3MF s'il existe deja)
                           laser / gravure : SVG + DXF du contour vu de dessus (sinon STL + note)
                           UV : PNG de la silhouette vue de dessus, 300 dpi (sinon STL + note)
    README.md            reference, quantites, matiere, couleurs, dimensions, finitions, delai, contact
    etiquette.html       etiquette d'envoi A6 imprimable (expediteur, destinataire Nico, reference, contenu)
    contenu.json         la meme chose pour une machine
et <reference>.zip a cote du dossier.

Suivi manuel : etats « prepare / envoye / recu / fait », journalises (data/bases/ateliers/envois_<poste>.json, un
fichier par poste comme la file partagee : aucun conflit de synchro).
"""
from __future__ import annotations

import html
import json
import re
import shutil
import time
import zipfile
from pathlib import Path

ETATS = ("prepare", "envoye", "recu", "fait")
LIBELLES = {"prepare": "préparé", "envoye": "envoyé", "recu": "reçu", "fait": "fait"}
MACHINES = {"impression_3d_pro": "Imprimante 3D pro", "fdm_mono": "Imprimante 3D", "fdm_multi": "Imprimante 3D",
            "uv": "Imprimante UV", "laser": "Laser", "gravure": "Graveuse"}


def nom_sur(s: str, defaut: str = "piece") -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(s or "").strip())[:60].strip("._")
    return s or defaut


def _maillage(chemin: Path):
    import trimesh
    return trimesh.load(str(chemin), force="mesh", process=False)


def _contour(m):
    """Polygone(s) shapely de la piece vue de dessus (mm), ou None."""
    try:      # union vectorisee des triangles projetes : ~17 s sur 200 000 faces (projected() : plus de 5 min)
        import numpy as np
        import shapely
        tri = m.triangles[:, :, :2]
        d1, d2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
        utiles = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) > 1e-6
        if utiles.any():
            p = shapely.union_all(shapely.polygons(tri[utiles]), grid_size=0.01)
            if p is not None and not p.is_empty and p.area > 0:
                return p
    except Exception:
        pass
    try:
        from trimesh.path.polygons import projected
        p = projected(m, normal=[0, 0, 1])
        return p if p is not None and not p.is_empty else None
    except Exception:
        return None


def _anneaux(poly):
    geoms = getattr(poly, "geoms", [poly])
    for g in geoms:
        yield list(g.exterior.coords)
        for i in g.interiors:
            yield list(i.coords)


def ecrire_svg(poly, f: Path) -> None:
    x0, y0, x1, y1 = poly.bounds
    w, h = x1 - x0, y1 - y0
    chemins = []
    for r in _anneaux(poly):
        pts = " L ".join(f"{x - x0:.3f},{y1 - y:.3f}" for x, y in r)
        chemins.append(f"M {pts} Z")
    f.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" '
                 f'height="{h:.3f}mm" viewBox="0 0 {w:.3f} {h:.3f}">\n<path d="{" ".join(chemins)}" fill="none" '
                 f'stroke="#000" stroke-width="0.1" fill-rule="evenodd"/>\n</svg>\n', encoding="utf8")


def ecrire_dxf(poly, f: Path) -> None:
    x0, y0 = poly.bounds[0], poly.bounds[1]
    lignes = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for r in _anneaux(poly):
        r = r[:-1] if len(r) > 1 and r[0] == r[-1] else r
        lignes += ["0", "LWPOLYLINE", "8", "0", "90", str(len(r)), "70", "1"]
        for x, y in r:
            lignes += ["10", f"{x - x0:.4f}", "20", f"{y - y0:.4f}"]
    lignes += ["0", "ENDSEC", "0", "EOF"]
    f.write_text("\n".join(lignes) + "\n", encoding="ascii")


def ecrire_png(poly, f: Path, dpi: int = 300) -> None:
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = poly.bounds
    k = dpi / 25.4
    w, h = max(1, int((x1 - x0) * k) + 1), max(1, int((y1 - y0) * k) + 1)
    im = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(im)
    for g in getattr(poly, "geoms", [poly]):
        d.polygon([((x - x0) * k, (y1 - y) * k) for x, y in g.exterior.coords], fill=0)
        for i in g.interiors:
            d.polygon([((x - x0) * k, (y1 - y) * k) for x, y in i.coords], fill=255)
    im.save(f, dpi=(dpi, dpi))


def preparer_piece(ligne: dict, dest: Path) -> dict:
    """Copie / convertit une piece. ligne : {nom, chemin, machine, quantite, matiere, couleurs, finitions}."""
    src = Path(ligne["chemin"])
    base = nom_sur(ligne.get("nom") or src.stem)
    machine = ligne.get("machine") or "impression_3d_pro"
    fichiers, notes, dims = [], [], None
    m = None
    try:
        m = _maillage(src)
        dims = [round(float(v), 1) for v in (m.bounds[1] - m.bounds[0])]
    except Exception as e:
        notes.append(f"maillage illisible ({e}) : fichier transmis tel quel")
    stl = dest / f"{base}.stl"
    if src.suffix.lower() == ".stl":
        shutil.copyfile(src, stl)
    elif m is not None:
        m.export(stl)
    else:
        stl = dest / f"{base}{src.suffix.lower()}"
        shutil.copyfile(src, stl)
    if machine in ("laser", "gravure", "uv"):
        poly = _contour(m) if m is not None else None
        if poly is None:
            notes.append("contour vu de dessus impossible à calculer : STL joint, à préparer chez Nico")
            fichiers.append(stl.name)
        elif machine == "uv":
            ecrire_png(poly, dest / f"{base}.png")
            fichiers += [f"{base}.png", stl.name]
            notes.append("PNG = silhouette vue de dessus à 300 dpi (gabarit de position) ; visuel couleur à fournir si besoin")
        else:
            ecrire_svg(poly, dest / f"{base}.svg")
            ecrire_dxf(poly, dest / f"{base}.dxf")
            fichiers += [f"{base}.svg", f"{base}.dxf", stl.name]
    else:
        fichiers.append(stl.name)
        mf = src.with_suffix(".3mf")
        if mf.exists() and mf != src:
            shutil.copyfile(mf, dest / f"{base}.3mf")
            fichiers.append(f"{base}.3mf")
        elif src.suffix.lower() == ".3mf":
            fichiers.append(stl.name if stl.suffix == ".3mf" else stl.name)
    return {"nom": ligne.get("nom") or src.stem, "machine": machine, "machine_nom": MACHINES.get(machine, machine),
            "quantite": max(int(ligne.get("quantite") or 1), 1), "matiere": ligne.get("matiere") or "",
            "couleurs": ligne.get("couleurs") or "", "finitions": ligne.get("finitions") or "",
            "dimensions_mm": dims, "fichiers": list(dict.fromkeys(fichiers)), "notes": notes,
            "reference": ligne.get("reference") or "", "client": ligne.get("client") or ""}


def _readme(meta: dict, pieces: list) -> str:
    l = [f"# Dossier d'envoi {meta['reference']}", "",
         f"Pour : **{meta['destinataire']['nom']}** ({meta['destinataire'].get('ville') or ''})",
         f"De : **{meta['expediteur']['nom']}** ({meta['expediteur'].get('responsable') or ''})",
         f"Préparé le : {time.strftime('%d/%m/%Y %H:%M', time.localtime(meta['cree']))}",
         f"Délai souhaité : {meta.get('delai') or 'à convenir'}",
         f"Contact : {meta.get('contact') or meta['expediteur'].get('responsable') or ''}", "",
         "## Pièces", "",
         "| Pièce | Machine | Quantité | Matière | Couleurs | Dimensions (mm) | Finitions | Fichiers |",
         "|---|---|---|---|---|---|---|---|"]
    for p in pieces:
        d = " × ".join(str(x).replace(".", ",") for x in p["dimensions_mm"]) if p["dimensions_mm"] else "?"
        l.append(f"| {p['nom']}{' (réf. ' + p['reference'] + ')' if p.get('reference') and p['reference'] not in p['nom'] else ''}"
                 f"{' · client ' + p['client'] if p.get('client') else ''} | {p['machine_nom']} | {p['quantite']} | {p['matiere'] or '-'} | {p['couleurs'] or '-'} "
                 f"| {d} | {p['finitions'] or '-'} | {', '.join('fichiers/' + f for f in p['fichiers'])} |")
    l += ["", f"Total : {sum(p['quantite'] for p in pieces)} pièce(s).", ""]
    notes = [(p["nom"], n) for p in pieces for n in p["notes"]]
    if notes:
        l += ["## Notes", ""] + [f"- {a} : {n}" for a, n in notes] + [""]
    if meta.get("notes"):
        l += ["## Remarques", "", str(meta["notes"]), ""]
    l += ["## Formats", "", "- STL / 3MF : impression 3D (unités : millimètres).",
          "- SVG / DXF : contour vu de dessus, échelle 1:1 en millimètres (laser, gravure).",
          "- PNG : silhouette vue de dessus à 300 dpi (UV).", "",
          "Merci de confirmer la réception et la fin du travail par message.", ""]
    return "\n".join(l)


def _etiquette(meta: dict, pieces: list) -> str:
    e = lambda s: html.escape(str(s or ""))
    exp, dst = meta["expediteur"], meta["destinataire"]
    adr = lambda a: e(a.get("adresse_expedition") or "(adresse à compléter dans l'onglet Atelier)").replace("\n", "<br>")
    contenu = "".join(f"<li>{p['quantite']} × {e(p['nom'])}</li>" for p in pieces)
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Étiquette {e(meta['reference'])}</title>
<style>@page {{ size: A6; margin: 6mm }} body {{ font-family: Arial, sans-serif; margin: 0; font-size: 11pt }}
.e {{ width: 93mm; min-height: 132mm; border: 1px solid #000; padding: 4mm; box-sizing: border-box }}
h1 {{ font-size: 14pt; margin: 0 0 2mm }} .b {{ border-top: 1px dashed #000; margin-top: 3mm; padding-top: 2mm }}
.dst {{ font-size: 13pt; font-weight: bold }} ul {{ margin: 1mm 0; padding-left: 5mm; font-size: 9pt }}
.p {{ font-size: 8pt; color: #555 }} @media print {{ .np {{ display: none }} }}</style></head><body>
<div class="e"><h1>Réf. {e(meta['reference'])}</h1>
<div><small>EXPÉDITEUR</small><br>{e(exp['nom'])} - {e(exp.get('responsable'))}<br>{adr(exp)}</div>
<div class="b"><small>DESTINATAIRE</small><div class="dst">{e(dst['nom'])}<br>{adr(dst)}</div>{e(dst.get('ville'))}</div>
<div class="b"><small>CONTENU ({sum(p['quantite'] for p in pieces)} pièce(s))</small><ul>{contenu}</ul></div>
<div class="b p">Délai : {e(meta.get('delai') or 'à convenir')} · préparé le {time.strftime('%d/%m/%Y', time.localtime(meta['cree']))}</div></div>
<p class="np"><button onclick="print()">Imprimer l'étiquette (A6)</button></p></body></html>"""


def generer(sortie: Path, lignes: list, expediteur: dict, destinataire: dict, reference: str | None = None,
            delai: str = "", contact: str = "", notes: str = "") -> dict:
    if not lignes:
        raise ValueError("aucune pièce choisie")
    ref = nom_sur(reference or time.strftime("NICO-%Y%m%d-%H%M%S"), "NICO")
    racine = Path(sortie) / ref
    if racine.exists():
        ref = f"{ref}-{int(time.time()) % 100000}"
        racine = Path(sortie) / ref
    fd = racine / "fichiers"
    fd.mkdir(parents=True)
    pieces = [preparer_piece(x, fd) for x in lignes]
    meta = {"reference": ref, "cree": time.time(), "delai": delai, "contact": contact, "notes": notes,
            "expediteur": expediteur, "destinataire": destinataire}
    (racine / "README.md").write_text(_readme(meta, pieces), encoding="utf8")
    (racine / "etiquette.html").write_text(_etiquette(meta, pieces), encoding="utf8")
    (racine / "contenu.json").write_text(json.dumps({**meta, "pieces": pieces}, ensure_ascii=False, indent=1), encoding="utf8")
    zf = Path(sortie) / f"{ref}.zip"
    with zipfile.ZipFile(zf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(racine.rglob("*")):
            if f.is_file():
                z.write(f, f"{ref}/{f.relative_to(racine).as_posix()}")
    return {"reference": ref, "dossier": str(racine), "zip": str(zf), "pieces": pieces,
            "quantite": sum(p["quantite"] for p in pieces)}


# ------------------------------------------------------------------ suivi manuel
class Journal:
    def __init__(self, dossier: Path, poste: str):
        self.f = Path(dossier) / f"envois_{nom_sur(poste, 'poste')}.json"
        self.dossier = Path(dossier)

    def _lire(self, f: Path) -> list:
        try:
            d = json.loads(f.read_text(encoding="utf8"))
            return d if isinstance(d, list) else []
        except (OSError, ValueError):
            return []

    def _ecrire(self, l: list) -> None:
        self.f.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.f.with_suffix(".tmp")
        tmp.write_text(json.dumps(l, ensure_ascii=False, indent=1), encoding="utf8")
        tmp.replace(self.f)

    def ajouter(self, res: dict, auteur: str = "") -> dict:
        l = self._lire(self.f)
        e = {"reference": res["reference"], "quantite": res["quantite"], "pieces": [p["nom"] for p in res["pieces"]],
             "dossier": res["dossier"], "zip": res["zip"], "etat": "prepare",
             "historique": [{"etat": "prepare", "t": time.time(), "par": auteur}]}
        l.append(e)
        self._ecrire(l)
        return e

    def changer(self, ref: str, etat: str, auteur: str = "", note: str = "") -> dict:
        if etat not in ETATS:
            raise ValueError(f"état inconnu : {etat} (préparé, envoyé, reçu, fait)")
        l = self._lire(self.f)
        e = next((x for x in l if x.get("reference") == ref), None)
        if not e:
            raise KeyError("envoi introuvable sur ce poste")
        e["etat"] = etat
        e.setdefault("historique", []).append({"etat": etat, "t": time.time(), "par": auteur, "note": note[:200]})
        self._ecrire(l)
        return e

    def tous(self) -> list:
        out = []
        for f in sorted(self.dossier.glob("envois_*.json")):
            for e in self._lire(f):
                out.append(dict(e, poste=f.stem[len("envois_"):], a_moi=f == self.f))
        return sorted(out, key=lambda e: -(e.get("historique") or [{"t": 0}])[0]["t"])
