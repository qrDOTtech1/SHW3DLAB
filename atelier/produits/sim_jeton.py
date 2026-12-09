"""Simulation de la course du jeton : interference jeton / corps tous les 0.25 mm."""
import numpy as np
import cadquery as cq
from atelier.produits.porte_jeton import porte_jeton


def simuler(pcs=None, g=None):
    if pcs is None:
        pcs, g, _ = porte_jeton()
    corps = pcs["corps"].val()
    Rt, z0, H = g["Rt"], g["z0"], g["H"]
    course = g["params"].course
    prof = []
    for c in np.arange(0.0, course + 6.0, 0.25):
        jet = cq.Workplane("XY").circle(Rt).extrude(H - 0.3).translate((c, 0, z0 + 0.15)).val()
        v = corps.intersect(jet).Volume()
        prof.append((round(float(c), 2), round(v, 3)))
    return prof



def _balayage(piece, course):
    """Boite englobante de la piece, etiree de `course` en +X : majorant du volume qu'elle balaie."""
    bb = piece.val().BoundingBox()
    return (cq.Workplane("XY").box(bb.xlen + course, bb.ylen, bb.zlen, centered=False)
            .translate((bb.xmin, bb.ymin, bb.zmin)).val())


def simuler_clip(pcs, g):
    """Le clip a papier ne doit gener ni le jeton (toute la course, puis sortie complete par l'embouchure), ni le
    coulisseau, ni le bouton - liasse rangee comprise. Calcul sur les VOLUMES BALAYES (toutes les positions d'un
    coup, pas un echantillonnage). -> volumes d'interference (mm3) et garde mini (mm)."""
    clip = g.get("clip")
    if clip is None:
        return None
    sol, liasse = clip.solide().val(), clip.liasse_solide().val()
    Rt, z0, H, p = g["Rt"], g["z0"], g["H"], g["params"]
    fin = p.course + 2 * Rt + 2.0                                  # le jeton sort entierement
    jeton = (cq.Workplane("XY").center(fin / 2, 0).slot2D(fin + 2 * Rt, 2 * Rt).extrude(H).translate((0, 0, z0)).val())
    meca = [_balayage(pcs[k], p.course) for k in ("coulisseau", "bouton")]
    v_jeton, v_liasse = sol.intersect(jeton).Volume(), liasse.intersect(jeton).Volume()
    v_meca = max(max(sol.intersect(m).Volume(), liasse.intersect(m).Volume()) for m in meca)
    garde = min([sol.distance(jeton), liasse.distance(jeton)] + [sol.distance(m) for m in meca])
    return {"interference_jeton_mm3": round(v_jeton, 4), "interference_liasse_jeton_mm3": round(v_liasse, 4),
            "interference_coulisseau_bouton_mm3": round(v_meca, 4), "garde_mini_mm": round(float(garde), 2),
            "course_simulee_mm": round(float(fin), 2),
            "libre": v_jeton < 1e-6 and v_liasse < 1e-6 and v_meca < 1e-6}
