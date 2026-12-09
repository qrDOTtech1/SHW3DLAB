"""Porte-cle PRENOM avec distributeur de jeton integre (version "deco" du porte-jeton).

Silhouette organique d'un seul tenant : patte d'anneau -> prenom (incruste, couleur 2) -> col qui loge le
poussoir -> MEDAILLON rond qui contient le jeton. Le jeton sort par le bout du medaillon quand on pousse le
bouton du dessus ; meme mecanique validee que le porte-jeton classique (clipsage a 2 niveaux, cran de repos,
course bornee par la lumiere). Bord superieur adouci (arrondi en 3 marches de 0.3 mm), pas de ponçage.
Option CLIP A PAPIER (Params.clip) : la languette passe sous le medaillon, son pied descend du col.
DESIGN (atelier/produits/pcj_design.py) : forme globale (medaillon, goutte, plaque, ecusson, hexagone, coeur, etoile,
cle), bordure, motif, decor grave ou en relief (2e couleur), prenom incruste / en relief / grave. Design() par defaut =
la piece d'origine, au micron pres.
"""
from __future__ import annotations

import math

import cadquery as cq
from shapely import affinity
from shapely.geometry import MultiPolygon, Point, Polygon, box as sbox
from shapely.ops import unary_union

from atelier.produits.porte_cles import Style, prenom_polygone, extrude
from atelier.produits.porte_jeton import Jeton, Params, _box, _cyl, indices_impression, poser_clip
from atelier.produits.pcj_design import Design, GRAVURE, RELIEF, RELIEF_PRENOM, decor_poly, forme_globale


def _plein(p):
    return unary_union([Polygon(g.exterior) for g in (p.geoms if isinstance(p, MultiPolygon) else [p])])


def silhouette(texte="Steven", police="pacifico", jeton: Jeton | None = None, p: Params | None = None,
               h_txt: float = 13.0, contour: float = 3.0, design: Design | None = None) -> dict:
    """Geometrie 2D du porte-cle (contour de la forme, prenom, anneau) : sert au volume ET a l'apercu en direct."""
    j = jeton or Jeton()
    p = p or Params()
    d = (design or Design()).propre()
    D = j.d + p.jeu_d
    R = D / 2
    H = j.e + p.jeu_e
    z0, z1 = p.plancher, p.plancher + H
    E = z1 + p.toit
    Rm = R + p.paroi                                   # rayon du medaillon
    x_bec = R
    x_dos = -R - p.course - p.coul_l - 1.0             # fond du canal du poussoir
    W_col = p.coul_w + 2 * p.jeu_coul + 2 * p.paroi    # largeur du col
    # ------------------------------------------------------------------ prenom
    nom, n_gl = prenom_polygone(texte.strip(), Style(police=police, hauteur=h_txt))
    bx0, by0, bx1, by1 = nom.bounds
    # le prenom finit juste avant le col (marge = contour) ; centre vertical sur l'axe du jeton
    x_fin = x_dos - p.paroi - 1.0
    nom = affinity.translate(nom, x_fin - bx1, -(by0 + by1) / 2)
    bx0, by0, bx1, by1 = nom.bounds
    sil = _plein(nom.buffer(contour, join_style=1))
    # ------------------------------------------------------------------ silhouette d'un seul tenant
    medaillon = Point(0, 0).buffer(Rm, 128)
    # bec : les parois du medaillon se prolongent jusqu'a l'embouchure (elles portent les bosses de clipsage)
    bec = sbox(0, -Rm, x_bec + 1.2, Rm).buffer(-2.0, join_style=1).buffer(2.0, join_style=1)
    col = sbox(min(bx1 - 2, x_dos - p.paroi), -W_col / 2, 0, W_col / 2)
    # patte d'anneau a gauche du prenom
    first = min((g for g in (nom.geoms if isinstance(nom, MultiPolygon) else [nom])), key=lambda q: q.bounds[0])
    ya = (first.bounds[1] + first.bounds[3]) / 2
    xa = bx0 - contour - p.patte_d / 2 + 2.5
    patte = unary_union([Point(xa, ya).buffer(p.patte_d / 2, 64),
                         sbox(xa, ya - p.patte_d * 0.35, bx0 + 2, ya + p.patte_d * 0.35)])
    plan = unary_union([sil, col, medaillon, bec, patte])
    plan = plan.buffer(4.0, join_style=1).buffer(-4.0, join_style=1)       # raccords organiques (congés 4 mm)
    plan = _plein(plan)
    plan = forme_globale(d.forme, plan, Rm, R, x_bec, xa, ya, W_col, p.clip)
    return {k: v for k, v in locals().items() if k in ('j', 'p', 'd', 'D', 'R', 'H', 'z0', 'z1', 'E', 'Rm', 'x_bec',
            'x_dos', 'W_col', 'nom', 'n_gl', 'bx0', 'by0', 'bx1', 'by1', 'xa', 'ya', 'plan')}


def decor_2d(s: dict):
    """Decor (bordure + motif) en 2D sur le dessus, hors des ouvertures (fenetre, lumiere du bouton, anneau) et de la
    place du prenom. None si le design n'a pas de decor."""
    d, p, nom, D, R, xa, ya = s["d"], s["p"], s["nom"], s["D"], s["R"], s["xa"], s["ya"]
    if d.bordure == "aucune" and d.motif == "aucun":
        return None
    x_c0 = -R - p.coul_l / 2
    trous = unary_union([Point(0, 0).buffer((D - 6.0) / 2 + 0.8, 96), Point(xa, ya).buffer(p.anneau_d / 2 + 1.2, 48),
                         sbox(x_c0 - p.bouton_d / 2 - 0.3, -p.bouton_d / 2 - 0.3, x_c0 + p.course + p.bouton_d / 2 + 0.3,
                              p.bouton_d / 2 + 0.3).buffer(0.8, join_style=1)])
    nom_occ = nom.buffer((p.jeu_txt + 0.25 + 0.8) if d.prenom == "incruste" else 0.8, join_style=1)
    return decor_poly(d, s["plan"], trous, nom_occ)


def apercu_svg(texte="Steven", police="pacifico", jeton: Jeton | None = None, p: Params | None = None,
               design: Design | None = None, couleurs: dict | None = None) -> tuple[str, dict]:
    """Apercu 2D (vu de dessus) en SVG, en quelques dizaines de ms : forme, prenom, decor, jeton, anneau."""
    s = silhouette(texte, police, jeton, p, design=design)
    c = {"corps": "#f4f4f2", "prenom": "#151515", "decor": "#151515", **(couleurs or {})}
    dec = decor_2d(s)
    plan, nom, d = s["plan"], s["nom"], s["d"]
    x0, y0, x1, y1 = plan.bounds
    m = 3.0

    def chemin(g):
        out = []
        for q in (g.geoms if hasattr(g, "geoms") else [g]):
            if q.is_empty or not hasattr(q, "exterior"):
                continue
            for r in [q.exterior, *q.interiors]:
                out.append("M" + "L".join(f"{x:.2f},{-y:.2f}" for x, y in r.coords) + "Z")
        return "".join(out)
    grave = "fill-opacity='0.35'"
    pren = {"incruste": f"fill='{c['prenom']}'", "relief": f"fill='{c['prenom']}' stroke='#000' stroke-width='0.25'",
            "grave": f"fill='#000' {grave}"}[d.prenom]
    dec_s = "" if dec is None or dec.is_empty else (
        f"<path d='{chemin(dec)}' fill='{c['decor']}' fill-rule='evenodd'/>" if d.decor == "relief"
        else f"<path d='{chemin(dec)}' fill='#000' {grave} fill-rule='evenodd'/>")
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='{x0 - m:.1f} {-y1 - m:.1f} {x1 - x0 + 2 * m:.1f} {y1 - y0 + 2 * m:.1f}'>"
           f"<path d='{chemin(plan)}' fill='{c['corps']}' stroke='#555' stroke-width='0.3'/>"
           f"<circle cx='0' cy='0' r='{(s['D'] - 6) / 2:.2f}' fill='#c9a227'/>"
           f"<circle cx='{s['xa']:.2f}' cy='{-s['ya']:.2f}' r='{s['p'].anneau_d / 2:.2f}' fill='#2a2f36'/>"
           f"{dec_s}<path d='{chemin(nom)}' {pren} fill-rule='evenodd'/></svg>")
    return svg, {"dimensions_mm": [round(x1 - x0, 1), round(y1 - y0, 1)], "decor_mm2": round(dec.area, 1) if dec else 0.0}


def porte_cle_jeton(texte="Steven", police="pacifico", jeton: Jeton | None = None, p: Params | None = None,
                    h_txt: float = 13.0, contour: float = 3.0, design: Design | None = None):
    s = silhouette(texte, police, jeton, p, h_txt, contour, design)
    j, p, d, D, R, H, z0, z1, E, Rm, x_bec, x_dos, W_col, nom, n_gl, bx0, by0, bx1, by1, xa, ya, plan = (
        s[k] for k in ('j', 'p', 'd', 'D', 'R', 'H', 'z0', 'z1', 'E', 'Rm', 'x_bec', 'x_dos', 'W_col', 'nom', 'n_gl',
                       'bx0', 'by0', 'bx1', 'by1', 'xa', 'ya', 'plan'))
    # ------------------------------------------------------------------ volume : bord sup arrondi en marches
    marches = [(0.0, 0.0), (E - 0.9, 0.0), (E - 0.6, 0.15), (E - 0.3, 0.45)]
    corps = None
    for k, (za, retrait) in enumerate(marches):
        zb = marches[k + 1][0] if k + 1 < len(marches) else E
        if k == 0:
            couche = extrude(plan.buffer(-0.25, join_style=1), 0.3, 0.0).union(extrude(plan, zb - 0.3, 0.3))
        else:
            couche = extrude(plan.buffer(-retrait, join_style=1), zb - za, za)
        corps = couche if corps is None else corps.union(couche)
    corps = corps.cut(_cyl(p.anneau_d, E + 2, xa, ya, -1))
    # ------------------------------------------------------------------ mecanique (identique au porte-jeton)
    cav = _cyl(D, H, 0, 0, z0).union(_box(0, x_bec + p.paroi + 2, -R, R, z0, z1))
    canal = _box(x_dos, 0, -(p.coul_w / 2 + p.jeu_coul), p.coul_w / 2 + p.jeu_coul, z0, z1)
    corps = corps.cut(cav).cut(canal)
    Rt = j.d / 2

    def x_contact(i):
        return math.sqrt(max(Rt ** 2 - (Rt - i) ** 2, 0.0))
    crans = [(p.cran, x_contact(p.cran) + 0.2), (p.bosse, p.course - 0.3 + x_contact(p.bosse))]
    for inter, xb in crans:
        tip = Rt - inter
        for s_ in (-1, 1):
            b_ = _cyl(2.4, H, xb, s_ * (tip + 1.2), z0)
            corps = corps.union(b_.intersect(_box(xb - 2, xb + 2, -R - p.paroi, R + p.paroi, z0, z1)))
    corps = corps.cut(_cyl(D - 6.0, p.toit + 1, 0, 0, z1 - 0.5))           # fenetre : on voit le jeton
    x_c0 = -R - p.coul_l / 2
    lum = (cq.Workplane("XY").center(x_c0 + p.course / 2, 0).slot2D(p.course + p.bouton_d + 0.6, p.bouton_d + 0.6)
           .extrude(p.toit + 1).translate((0, 0, z1 - 0.5)))
    corps = corps.cut(lum)
    xc_av = -R
    coul = _box(xc_av - p.coul_l, xc_av, -p.coul_w / 2, p.coul_w / 2, 0, H - 2 * 0.15)
    coul = coul.cut(_cyl(D, H + 2, 0, 0, -1)).cut(_cyl(2.6, H + 1, x_c0, 0, -0.5)).translate((0, 0, z0 + 0.15))
    bouton = _cyl(2.5, H + p.toit - 0.3, 0, 0, 0).union(_cyl(p.bouton_d + 2.0, 1.6, 0, 0, H + p.toit - 0.3))
    bouton = bouton.edges(">Z").fillet(0.6).translate((x_c0, 0, z0 + 0.3))
    # ------------------------------------------------------------------ clip a papier (flanc -Y du medaillon)
    clip = rc = None
    if p.clip:
        bord = [(0.0, 0.3, 0.25)] + [(max(za, 0.3), marches[k + 1][0] if k + 1 < len(marches) else E, r)
                                     for k, (za, r) in enumerate(marches)]              # le bord du corps, couche par couche
        corps, clip, rc = poser_clip(corps, p, E, -Rm, Rm - W_col / 2, plan, x_bosse=crans[1][1], marches_corps=bord)
    # ------------------------------------------------------------------ prenom : incruste (d'origine), relief ou grave
    prenom = None
    if d.prenom == "incruste":
        corps = corps.cut(extrude(nom.buffer(p.jeu_txt, join_style=1), p.empreinte + 1, E - p.empreinte))
        corps = corps.cut(extrude(nom.buffer(p.jeu_txt + 0.25, join_style=1), 1.0, E - 0.3))
        h_n = p.empreinte + p.relief
        prenom = extrude(nom.buffer(-0.2, join_style=1), 0.3, 0.0).union(extrude(nom, h_n - 0.3, 0.3))
    elif d.prenom == "relief":                       # pose sur le dessus, deja en place (z = E)
        prenom = extrude(nom, RELIEF_PRENOM, E)
    else:
        corps = corps.cut(extrude(nom, GRAVURE + 1, E - GRAVURE))
    # ------------------------------------------------------------------ decor : bordure + motif (grave ou relief)
    decor = None
    dec2 = decor_2d(s)
    if dec2 is not None:
        if not dec2.is_empty:
            if d.decor == "grave":
                corps = corps.cut(extrude(dec2, GRAVURE + 1, E - GRAVURE))
            else:
                decor = extrude(dec2, RELIEF, E)
    # ------------------------------------------------------------------ controles
    bb = corps.val().BoundingBox()
    # le prenom ne doit pas mordre le canal (sinon toit trop fin)
    marge_canal = round(x_dos - bx1, 2)
    rep = {
        "texte": texte, "police": police, "jeton_mm": [j.d, j.e], "alesage_mm": round(D, 2),
        "cavite_h_mm": round(H, 2), "course_ejecteur_mm": p.course,
        "sortie_jeton_mm": round(p.course + Rt - x_bec, 1), "doigts_flexibles_mm": p.doigt,
        "dimensions_mm": [round(bb.xlen, 1), round(bb.ylen, 1), round(bb.zlen, 1)],
        "corps_monobloc": len([s_ for s_ in corps.val().Solids() if s_.Volume() > 1]) == 1,
        "prenom_hors_canal_mm": marge_canal, "glyphes": n_gl,
        "design": {"forme": d.forme, "bordure": d.bordure, "motif": d.motif, "decor": d.decor, "prenom": d.prenom,
                   "decor_mm2": round(dec2.area, 1) if dec2 is not None else 0.0,
                   "contour_mm": [round(plan.bounds[2] - plan.bounds[0], 1), round(plan.bounds[3] - plan.bounds[1], 1)]},
    }
    rep["ok"] = rep["corps_monobloc"] and bb.xlen < 200 and marge_canal > 0.5
    if rc is not None:
        rep["clip"] = rc
        rep["ok"] = rep["ok"] and rc["ok"]
    rep["impression"] = indices_impression(p, clip, prenom is not None, "porte-clé à jeton")
    hauts = [k for k, v in (("prenom", d.prenom == "relief"), ("decor", decor is not None)) if v]
    if hauts:                                       # relief sur le dessus : 2e couleur au-dessus de z = E
        rep["impression"]["changement_couleur_z"] = [round(E, 2)]
        rep["impression"]["remarques"] += (f" Relief ({', '.join(hauts)}) posé sur le dessus : AMS (une couleur par "
                                           f"objet) ou pause de changement de filament à z = {E:.2f} mm.")
    g = {"E": E, "empreinte": p.empreinte, "jeton": j, "params": p, "R": R, "z0": z0, "x_c0": x_c0, "Rt": Rt, "H": H,
         "clip": clip, "design": d, "prenom_pose": d.prenom, "plan": plan}
    pieces = {"corps": corps, "coulisseau": coul, "bouton": bouton}
    if prenom is not None:
        pieces["prenom"] = prenom
    if decor is not None:
        pieces["decor"] = decor
    return pieces, g, rep
