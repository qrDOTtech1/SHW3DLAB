"""LEVEES DE BUSE : combien de pieces separees sur le plateau, et relecture des trajets a vide d'un G-code tranche.

Rate du 18/12 (K2 SE) : les sauts en Z etaient coupes partout, reglage fait pour UNE carte NFC. Sur un plateau de
plusieurs pieces, la buse passait au ras du plateau a 500 mm/s et arrachait ce qu'elle venait de poser.
Les pieces d'une seule matiere sont fusionnees en un seul objet avant le trancheur : on compte donc les corps du
maillage, pas les objets. Rien ici ne parle a une imprimante.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

JEU = 0.05                                 # mm : contact (au plateau, ou entre deux corps poses cote a cote)
_MOT = re.compile(r"([XYZEF])(-?\d*\.?\d+)")


def corps_separes(objets: list) -> int:
    """Nombre de pieces independantes posees sur le plateau. objets : [(trimesh, filament, nom[, groupe])].
    Un corps qui ne touche pas le plateau (decor pose sur une carte) appartient a la piece qui le porte ; deux corps
    qui se touchent a la 1re couche (lettre incrustee dans une carte) sont une seule piece."""
    import numpy as np
    import trimesh
    from shapely.geometry import box
    from shapely.ops import unary_union
    bas = min(float(o[0].bounds[0][2]) for o in objets)
    empreintes = []
    for o in objets:
        m = trimesh.Trimesh(o[0].vertices, o[0].faces, process=False)
        m.merge_vertices()                                # un STL relu a 3 sommets par face : a ressouder d'abord
        etiq = trimesh.graph.connected_component_labels(m.face_adjacency, node_count=len(m.faces))
        z = m.vertices[m.faces][:, :, 2].min(axis=1)
        for e in np.unique(etiq[z <= bas + JEU]):
            c = m.submesh([np.flatnonzero(etiq == e)], append=True, repair=False)
            try:
                f = unary_union(c.section_multiplane([0, 0, bas], [0, 0, 1], [0.1])[0].polygons_full)
            except Exception:
                f = None                                  # maillage ouvert ou plus fin que la coupe : son rectangle
            if f is None or f.is_empty:
                (x0, y0, _), (x1, y1, _) = c.bounds
                f = box(x0, y0, x1, y1)
            empreintes.append(f.buffer(JEU))
    u = unary_union(empreintes)
    return len(u.geoms) if hasattr(u, "geoms") else 1


def mesurer(chemin, long_mm: float = 4.0, haut_mm: float = 0.15) -> dict:
    """Relit un .gcode ou un .gcode.3mf : trajets a vide (entre deux depots) leves ou au ras, 1re couche a part.
    « au ras » = plus de `long_mm` parcourus a moins de `haut_mm` au-dessus de la couche. L'essuyage (E negatif, sur la
    matiere deja posee) n'est pas un trajet a vide, ni les petits allers-retours sur la tour de purge (A1 + AMS).
    Vitesse de 1re couche : trajets entre deux depots de pieces (avant le 1er depot, rien a arracher)."""
    if str(chemin).endswith(".3mf"):
        with zipfile.ZipFile(chemin) as z:
            n = next(x for x in z.namelist() if x.startswith("Metadata/plate_") and x.endswith(".gcode"))
            texte = z.read(n).decode("utf8", "replace")
    else:
        texte = Path(chemin).read_text(encoding="utf8", errors="replace")
    r = {"couches": 0, "c1_leves": 0, "c1_ras": 0, "suite_leves": 0, "suite_ras": 0, "ras_max_mm": 0.0,
         "c1_vitesse_max_mm_s": 0.0}
    x = y = z = zc = f = ras = leve = vite = 0.0
    tour, depose = False, False
    for l in texte.splitlines():
        if l.startswith((";LAYER_CHANGE", "; CHANGE_LAYER")):
            r["couches"] += 1
        elif l.startswith((";Z:", "; Z_HEIGHT:")):
            zc = float(l.split(":")[1])
        elif "TOOLCHANGE START" in l or "WIPE_TOWER_START" in l:
            tour = True
        elif "TOOLCHANGE END" in l or "WIPE_TOWER_END" in l:
            tour = False
        if l[:3] not in ("G0 ", "G1 ", "G2 ", "G3 "):
            continue
        a = {k: float(v) for k, v in _MOT.findall(l.split(";")[0])}
        nx, ny, nz, e, f = a.get("X", x), a.get("Y", y), a.get("Z", z), a.get("E", 0.0), a.get("F", f)
        d = ((nx - x) ** 2 + (ny - y) ** 2) ** 0.5
        if r["couches"] and d > 0:
            if e == 0:
                if min(z, nz) > zc + haut_mm:
                    leve += d
                else:
                    ras += d
                vite = max(vite, f / 60)
            else:
                c = "c1" if r["couches"] == 1 else "suite"
                if c == "c1" and depose and not tour:
                    r["c1_vitesse_max_mm_s"] = max(r["c1_vitesse_max_mm_s"], round(vite, 1))
                depose = True
                if tour:
                    pass
                elif ras > long_mm:
                    r[c + "_ras"] += 1
                    r["ras_max_mm"] = max(r["ras_max_mm"], round(ras, 1))
                elif leve > 0:
                    r[c + "_leves"] += 1
                ras = leve = vite = 0.0
        x, y, z = nx, ny, nz
    return r
