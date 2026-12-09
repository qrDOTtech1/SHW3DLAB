"""TURBINE A HELICES : NEMA 17 (1000 tr/min) -> multiplicateur 3 etages -> helice carenee a ~11 000 tr/min.

100 % imprime (video) : seuls le moteur NEMA 17 et ses 3 vis M3 ne le sont pas.
  * 3 etages de pignons CHEVRONS (z 17 / 38, module 0.8, rapport 2.235^3 = 11.17) sur 3 arbres imprimes (pignons venus
    d'impression avec leurs arbres) ; les axes forment un triangle equilateral (entraxe 22 mm) et l'arbre d'helice est
    COAXIAL au moteur : le carter reste compact (rayon 38 mm) ;
  * 6 roulements a billes IMPRIMES EN PLACE (atelier.meca.roulement_imprime) : 6x19.4x7 sur les arbres rapides
    intermediaires, 8x21.4x7 sur l'arbre d'helice (diametre 8 : vitesse critique > 30 000 tr/min) ;
  * helice 5 pales vrilles (profil cambre, incidence calculee au rayon), moyeu en coupelle, tenue sur l'arbre par un meplat ;
  * careene = conduit + 7 aubes de stator + carter + cloison + cone, d'une seule piece.
Repere : z = axe de la turbine, z = 0 face avant du moteur, l'air entre par l'avant (+z) et sort vers le moteur (-z).
"""
from __future__ import annotations

import math

import numpy as np
import manifold3d as mf
import trimesh
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box as sbox

from atelier.noyau.c3d import section, vers_trimesh, vers_manifold
from atelier.meca import engrenage, roulement_imprime
from atelier.projets.turbine.calcul import helice as calc_helice, chaine, bem_optimal

LARG = 8.0                 # largeur de denture
PAS_ENGR = 8.0 + 2.0       # pas en z entre deux plans d'engrenages


def _g(p, k, d):
    v = p.get(k)
    return float(v) if v not in (None, "") else float(d)


def _cyl(r, z0, z1, n=96):
    return mf.Manifold.cylinder(z1 - z0, r, r, n).translate((0, 0, z0))


def _profil_d(d, plat):
    """Section 'D' : cercle d avec un meplat de profondeur `plat`."""
    s = Point(0, 0).buffer(d / 2, 48)
    return s.difference(sbox(d / 2 - plat, -d, d, d)) if plat > 0 else s


def _revolve(pts):
    """Solide de revolution d'un polygone (r, z)."""
    return mf.Manifold.revolve(section(Polygon(pts)), 128)


# ------------------------------------------------------------------ ENGRENAGES
DEPORT = 0.3              # deport de denture : +0.3 sur le pignon (evite le detalonnage), -0.3 sur la roue (meme entraxe)


def _engr(z, signe, theta_deg, beta, module, alesage=0, meplat=0, deport=0.0):
    mesh, _ = engrenage({"module": module, "dents": z, "epaisseur": LARG, "helice": signe * beta, "chevrons": 1,
                         "alesage": alesage, "meplat": meplat, "jeu": 0.1, "jeu_alesage": 0.1, "deport": deport})
    return vers_manifold(mesh).rotate((0, 0, theta_deg))


def _phase_mate(theta_x, zx, phi, zy):
    """Angle de la roue Y (dents) pour engrener avec X (angle theta_x) ; phi = direction X -> Y (rad)."""
    pas = 2 * math.pi / zx
    delta = ((phi - theta_x + pas / 2) % pas) - pas / 2
    return phi + math.pi - math.pi / zy + delta * zx / zy


# ------------------------------------------------------------------ PALE
def _naca(n=15, m=0.05, p=0.4, t=0.09):
    b = np.linspace(0, math.pi, n)
    x = (1 - np.cos(b)) / 2
    yt = 5 * t * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)
    yc = np.where(x < p, m / p ** 2 * (2 * p * x - x ** 2), m / (1 - p) ** 2 * ((1 - 2 * p) + 2 * p * x - x ** 2))
    dy = np.where(x < p, 2 * m / p ** 2 * (p - x), 2 * m / (1 - p) ** 2 * (p - x))
    th = np.arctan(dy)
    up = np.c_[x - yt * np.sin(th), yc + yt * np.cos(th)]
    lo = np.c_[x + yt * np.sin(th), yc - yt * np.cos(th)]
    return np.vstack([up, lo[::-1][:-1]])                  # contour ferme, bord d'attaque partage


def pale(R, r0, c_racine, c_bout, n_rpm, v_ax, incid, epaisseur_mini=1.6, n_st=9, beta_fn=None):
    """Pale vrillee : sections planes enroulees sur le cylindre de leur rayon, maillage ferme (manifold)."""
    sec = _naca()
    w = 2 * math.pi * n_rpm / 60
    rs = np.linspace(r0, R, n_st)
    boucles = []
    for r in rs:
        k = (r - r0) / (R - r0)
        c = c_racine + (c_bout - c_racine) * k
        beta = beta_fn(r) if beta_fn else math.atan2(v_ax * 1000, w * r) + math.radians(incid)
        t_rel = max(0.09, epaisseur_mini / c)               # epaisseur relative (>= 1.6 mm absolus)
        pts = _naca(t=t_rel)
        s = (pts[:, 0] - 0.4) * c
        t = pts[:, 1] * c
        y = -s * math.cos(beta) - t * math.sin(beta)
        z = -s * math.sin(beta) + t * math.cos(beta)
        x = np.sqrt(np.maximum(r * r - y * y, 1.0))
        # le rotor est construit face avant en bas (repere d'impression) puis RETOURNE de 180 deg autour de x pour l'assemblage :
        # les pales, concues dans le repere de l'assemblage (air vers -z, rotation anti-horaire vue de l'avant), sont donc
        # envoyees dans le repere d'impression par (y, z) -> (-y, -z) (rotation propre, l'orientation des facettes est conservee)
        boucles.append(np.c_[x, -y, -z])
    P = len(boucles[0])
    V = np.vstack(boucles)
    F = []
    for i in range(n_st - 1):
        for j in range(P):
            a, b = i * P + j, i * P + (j + 1) % P
            c_, d = (i + 1) * P + (j + 1) % P, (i + 1) * P + j
            F += [[a, b, c_], [a, c_, d]]
    for i, sens in ((0, 1), (n_st - 1, -1)):                # bouchons en eventail depuis le centre
        cen = V[i * P:(i + 1) * P].mean(0)
        V = np.vstack([V, cen])
        ic = len(V) - 1
        for j in range(P):
            a, b = i * P + j, i * P + (j + 1) % P
            F.append([ic, b, a] if sens == 1 else [ic, a, b])
    m = trimesh.Trimesh(V, np.array(F), process=False)
    if m.volume < 0:
        m.invert()
    return m


# ------------------------------------------------------------------ CONSTRUCTION
def turbine(p: dict):
    # ---------------------------------------------------------------- reglages
    D = _g(p, "diametre", 108)
    R = D / 2
    clr = _g(p, "jeu_bout", 1.0)
    npales = int(_g(p, "pales", 3))
    naubes = int(_g(p, "aubes", 7))
    incid = _g(p, "incidence", 2.0)                         # angle d'attaque vise (deg) quand le calage automatique est coupe
    c_r, c_b = _g(p, "corde_racine", 20), _g(p, "corde_bout", 13)
    m = _g(p, "module", 0.8)
    zp, zg = int(_g(p, "dents_petite", 17)), int(_g(p, "dents_grande", 38))
    beta = _g(p, "angle_chevron", 20)
    j_b = _g(p, "jeu_billes", 0.30)
    ch = chaine({**p, "module": m, "dents_petite": zp, "dents_grande": zg})
    cal = calc_helice({**p, "module": m, "dents_petite": zp, "dents_grande": zg, "diametre": D})
    a = ch["entraxe"] + 0.1                                 # entraxe de montage
    th0 = 20.0                                              # orientation du triangle (evite les vis du moteur)
    A = np.array([0.0, 0.0])
    B = a * np.array([math.cos(math.radians(th0)), math.sin(math.radians(th0))])
    C = a * np.array([math.cos(math.radians(th0 + 60)), math.sin(math.radians(th0 + 60))])
    r_tete_g = m * (zg / 2 + 1)
    R_in = max(np.hypot(*B) + r_tete_g, np.hypot(*C) + r_tete_g) + 1.5      # rayon interieur du carter
    paroi = _g(p, "paroi_carter", 1.6)
    R_out = R_in + paroi

    # roulements (imprimes en place) : 6x19.4x7 (arbres B, C) et 8x21.4x7 (arbre d'helice)
    rb_bc, _ = roulement_imprime({"d_int": 6, "d_ext": 19.4, "largeur": 7, "jeu": j_b})
    rb_s, rb_info = roulement_imprime({"d_int": 8, "d_ext": 21.4, "largeur": 7, "jeu": j_b})
    OD_BC, OD_S, W_B = 19.4 + 0.25, 21.4 + 0.25, 7.0        # logements (jeu d'emmanchement)

    # cotes en z
    Z_PLAQUE = 8.0                                          # plaque moteur 0..8
    Z_P = [14.0, 24.0, 34.0]                                # plans d'engrenages 1, 2, 3 (hauteur LARG)
    Z_CL0, Z_CL1 = 44.0, 52.0                               # cloison
    Z_PAL_AV = Z_CL0                                        # roulements avant de B, C et roulement 1 de S : 44..51
    Z_S2 = 66.0                                             # roulement 2 de S : 66..73
    Z_BOSS = Z_S2 + W_B                                     # sommet du bossage : 73
    Z_CONE = 72.0                                           # sommet du cone
    Z_HUB = Z_BOSS + 1.5                                    # bord arriere du moyeu : 74.5
    R_h = 28.0                                              # rayon du moyeu
    L_h = 18.0                                              # longueur du moyeu
    BORE = 15.0                                             # profondeur de l'alesage a meplat sur l'arbre
    Z_BOUT0 = Z_HUB + 4                                     # debut de la zone des pales
    Z_FIN = Z_HUB + L_h + 14                                # fin de la zone des pales / debut de l'evasement d'entree
    Z_TOP = Z_FIN + 10                                      # sommet de la carene
    Rd = R + clr                                            # rayon interieur du conduit au rotor
    Rd_dif = Rd + 6.0                                       # rayon interieur en sortie (diffuseur)
    e_c = _g(p, "paroi_conduit", 1.2)                       # paroi du conduit

    # ---------------------------------------------------------------- angles de denture (engrenement exact)
    phi_ab = math.radians(th0)
    phi_bc = math.radians(th0 + 120)
    phi_cs = math.radians(th0 + 60 + 180)
    th_g1 = 0.0
    th_p1 = _phase_mate(th_g1, zg, phi_ab, zp)
    th_g2 = phi_bc                                          # libre : une dent de G2 pointe vers C
    th_p2 = _phase_mate(th_g2, zg, phi_bc, zp)
    th_g3 = phi_cs
    th_p3 = _phase_mate(th_g3, zg, phi_cs, zp)
    dg = math.degrees

    # ---------------------------------------------------------------- arbres (pignons venus d'impression)
    def arbre_inter(d, z_bas, z_haut, pignon, th_pig, z_pig, roue, th_roue, z_roue):
        s = _cyl(d / 2, 0, z_haut - z_bas)
        s = s + _engr(zp, +1, dg(th_pig), beta, m, deport=DEPORT).translate((0, 0, z_pig - z_bas))
        s = s + _engr(zg, -1, dg(th_roue), beta, m, deport=-DEPORT).translate((0, 0, z_roue - z_bas))
        ch_ = 0.5
        for zz, sg in ((0, 1), (z_haut - z_bas, -1)):       # chanfreins d'entree des tourillons
            cone = mf.Manifold.cylinder(ch_, d / 2 + 1, d / 2 - ch_, 48) if sg == 1 else \
                mf.Manifold.cylinder(ch_, d / 2 - ch_, d / 2 + 1, 48).translate((0, 0, -ch_))
            s = s - cone.translate((0, 0, zz - (0.001 if sg == 1 else -0.001)))
        return s

    zb0, zb1 = 1.3, Z_CL0 + 6.5                              # B / C : de 1.3 (fond du logement arriere) a 50.5
    arbre_B = arbre_inter(5.9, zb0, zb1, None, th_p1, Z_P[0], None, th_g2, Z_P[1])
    arbre_C = arbre_inter(5.9, zb0, zb1, None, th_p2, Z_P[1], None, th_g3, Z_P[2])
    # arbre d'helice S : pignon P3 au pied, tourillon d8 dans 2 roulements, bout a meplat pour le moyeu
    zs0 = Z_P[2] - 0.8
    z_bout = Z_HUB + BORE - 0.5
    L_s = z_bout - zs0
    S = _cyl(3.95, 0, L_s)
    S = S + _engr(zp, +1, dg(th_p3), beta, m, deport=DEPORT).translate((0, 0, Z_P[2] - zs0))
    plat = mf.Manifold.extrude(section(Point(0, 0).buffer(5, 32).difference(_profil_d(8, 0.8))), z_bout - Z_HUB + 2).translate((0, 0, Z_HUB - zs0 - 1))
    S = S - plat
    S = S - (mf.Manifold.cylinder(0.5, 5, 3.5, 48).translate((0, 0, L_s - 0.5 + 0.001)))   # chanfrein du bout
    # pignon sur l'arbre moteur (G1) : alesage 5 a meplat (arbre NEMA 17 type D)
    G1 = _engr(zg, -1, dg(th_g1), beta, m, alesage=5, meplat=0.5, deport=-DEPORT)

    # ---------------------------------------------------------------- plaque moteur (arriere)
    R_cap = R_in - 0.15
    cap = _cyl(R_cap, 0, Z_PLAQUE)
    cap = cap - _cyl(11.2, -1, 2.2, 64)                                # collerette de centrage NEMA (d22)
    cap = cap - _cyl(4.6, -1, Z_PLAQUE + 1, 48)                        # passage de l'arbre moteur
    for ang in (135, 225, 315):                                        # 3 vis M3 du moteur (celle a 45 deg gene le logement de B)
        x, y = 21.92 * math.cos(math.radians(ang)), 21.92 * math.sin(math.radians(ang))
        cap = cap - _cyl(1.7, -1, Z_PLAQUE + 1, 24).translate((x, y, 0)) - _cyl(2.9, Z_PLAQUE - 3.0, Z_PLAQUE + 1, 24).translate((x, y, 0))
    for (px, py) in (B, C):                                            # logements des roulements arriere de B et C
        cap = cap - _cyl(OD_BC / 2, 1.0, Z_PLAQUE + 1, 96).translate((px, py, 0))
    # 3 crochets a ressort (bras flexibles le long de la paroi) : ils s'accrochent dans 3 fenetres du carter
    larg_c, ep_c, haut_c, sail = 12.0, 1.6, 15.0, 1.2
    z_crochet = 23.0
    for ang in (150, 230, 310):
        anneau = _cyl(R_cap, Z_PLAQUE - 0.2, Z_PLAQUE - 0.2 + haut_c) - _cyl(R_cap - ep_c, Z_PLAQUE - 1, Z_PLAQUE + haut_c)
        bras = anneau ^ mf.Manifold.cube((R_cap + 2, larg_c, haut_c + 2)).translate((0, -larg_c / 2, Z_PLAQUE - 1))   # bras courbe, suit la paroi
        bec = mf.Manifold.extrude(section(Polygon([(0, 0), (sail, 0), (0, 3.0)])), larg_c).rotate((90, 0, 0)).translate((R_cap, larg_c / 2, z_crochet - 1.6))
        bras = (bras + bec).rotate((0, 0, ang))
        cap = cap + bras

    # ---------------------------------------------------------------- carene ALLEGEE : conduit mince sur pieds + carter fin +
    # cloison en squelette + bossage creux + cone mince + aubes courtes
    dr_ev = max(0.0, min(9.0, 97.0 - Rd - e_c))                 # evasement d'entree : la carene doit tenir sur le plateau de 195 mm
    Z_D0 = 46.0                                             # le conduit commence ici ; en dessous : 12 pieds (rien de flottant a l'impression)
    Z_V0, Z_V1 = 50.0, Z_CONE                               # aubes : de la cloison a la fin du cone

    def r_int(z):
        return Rd if z <= Z_FIN else Rd + dr_ev * (z - Z_FIN) / (Z_TOP - Z_FIN)     # evasement d'entree (~42 deg), limite par le plateau
    zs = [Z_D0, Z_FIN, Z_TOP]
    ext = [(r_int(z) + e_c, z) for z in zs]
    ins = [(r_int(z), z) for z in zs]
    conduit = _revolve(ins + ext[::-1])
    enveloppe = _revolve([(0, Z_D0)] + ext + [(0, Z_TOP)])
    pieds = None
    for k in range(12):
        pied = mf.Manifold.cube((e_c + 0.8, 4.0, Z_D0 + 0.5)).translate((Rd - 0.4, -2.0, 0)).rotate((0, 0, 30.0 * k))
        pieds = pied if pieds is None else pieds + pied
    carter = _revolve([(R_in, 0), (R_out, 0), (R_out, Z_CL1), (R_in, Z_CL1)])
    # cloison : 3 bossages fusionnes (S, B, C) + couronne + 3 voiles, hauteur 8 mm
    r_bs, r_bb = OD_S / 2 + 2.0, OD_BC / 2 + 2.0
    plan = Point(0, 0).buffer(r_bs, 64).union(Point(*B).buffer(r_bb, 64)).union(Point(*C).buffer(r_bb, 64))
    for q in (tuple(B), tuple(C)):
        u = np.array(q) / np.hypot(*q)
        plan = plan.union(LineString([q, tuple(u * R_in)]).buffer(1.5, cap_style=2))
    plan = plan.union(LineString([(0, 0), (R_in * math.cos(math.radians(200)), R_in * math.sin(math.radians(200)))]).buffer(1.5, cap_style=2))
    plan = plan.union(Point(0, 0).buffer(R_in + 0.5, 128).difference(Point(0, 0).buffer(R_in - 2.0, 128))).intersection(Point(0, 0).buffer(R_in + 0.5, 128))
    cloison = mf.Manifold.extrude(section(plan), Z_CL1 - Z_CL0).translate((0, 0, Z_CL0))
    wc = _g(p, "paroi_cone", 1.2)
    cone = _revolve([(R_out, Z_CL1), (R_out - wc, Z_CL1), (R_h - wc, Z_CONE), (R_h, Z_CONE)])
    noyau_int = _revolve([(0, Z_CL0), (R_in, Z_CL0), (R_in, Z_CL1), (R_out - wc, Z_CL1), (R_h - wc, Z_CONE), (0, Z_CONE)])
    # bossage du 2e roulement de l'arbre d'helice : tube creux + bague de fond + logement
    r_hs = OD_S / 2 + 2.0
    boss = (_cyl(r_hs, Z_CL1 - 0.01, Z_S2 - 1.5) - _cyl(r_hs - 2.0, Z_CL1 - 1, Z_S2 - 1.4)) + _cyl(r_hs, Z_S2 - 1.5, Z_BOSS)
    # aubes de stator : plaques profilees (lentille) legerement inclinees, du cone / carter au conduit
    t_a = 1.8
    lent = Polygon([(0, 0)] + [(t_a / 2 * math.sin(math.pi * u), Z_V0 + (Z_V1 - Z_V0) * u) for u in np.linspace(0.02, 0.98, 12)] +
                   [(0, Z_V1)] + [(-t_a / 2 * math.sin(math.pi * u), Z_V0 + (Z_V1 - Z_V0) * u) for u in np.linspace(0.98, 0.02, 12)])
    lent = affinity.rotate(lent, 8.0, origin=(0, (Z_V0 + Z_V1) / 2))
    r_a0, r_a1 = R_h - 4.0, Rd + e_c + 1
    aube = mf.Manifold.extrude(section(lent), r_a1 - r_a0).translate((0, 0, r_a0))
    aube = aube.transform(np.array([[0, 0, 1, 0], [1, 0, 0, 0], [0, 1, 0, 0]], float))   # (t, z, rayon) -> (x=rayon, y=t, z)
    aubes_s = None
    for k in range(naubes):
        v = aube.rotate((0, 0, 360.0 * k / naubes + 7))
        aubes_s = v if aubes_s is None else aubes_s + v
    aubes_s = (aubes_s ^ enveloppe) - noyau_int
    car = conduit + pieds + carter + cloison + cone + boss + aubes_s
    _vol = lambda x: round(vers_trimesh(x).volume / 1000, 1)
    vol_carene = {"conduit": _vol(conduit), "pieds": _vol(pieds), "carter": _vol(carter), "cloison": _vol(cloison), "cone": _vol(cone),
                  "bossage": _vol(boss), "aubes": _vol(aubes_s)}
    # logements des roulements
    for (px, py) in (B, C):
        car = car - _cyl(OD_BC / 2, Z_PAL_AV, Z_PAL_AV + W_B, 96).translate((px, py, 0))
    car = car - _cyl(OD_S / 2, Z_PAL_AV, Z_PAL_AV + W_B, 96) - _cyl(4.6, Z_PAL_AV, Z_S2 + 1, 48) \
        - _cyl(OD_S / 2, Z_S2, Z_BOSS + 1, 96)                                  # roulement 1 (cloison) + passage d9 + roulement 2 (bossage)
    # fenetres des crochets (3) : empreintes dans la paroi du carter
    for ang in (150, 230, 310):
        fen = mf.Manifold.cube((R_out - R_in + 0.3, larg_c + 0.6, 3.6)).translate((R_in - 0.2, -(larg_c + 0.6) / 2, z_crochet - 1.8 + 0.0)).rotate((0, 0, ang))
        car = car - fen

    # ---------------------------------------------------------------- rotor : moyeu en coupelle + 5 pales
    ep_mur = _g(p, "paroi_moyeu", 1.4)
    hub = _cyl(R_h, 0, L_h) - _cyl(R_h - ep_mur, ep_mur, L_h + 1)                  # coupelle (face avant plate au bas de l'impression)
    boss_r = _cyl(6.5, 0, L_h)
    for k in range(npales):
        nerv = mf.Manifold.cube((R_h - ep_mur - 5.5 + 0.4, 1.6, L_h - 6)).translate((5.5, -0.8, ep_mur - 0.1)).rotate((0, 0, 360.0 * (k + 0.5) / npales))
        boss_r = boss_r + nerv
    hub = hub + boss_r
    hub = hub - mf.Manifold.extrude(section(_profil_d(8.0 + 0.3, 0.8)), BORE + 1.5).translate((0, 0, L_h - BORE))   # alesage a meplat (jeu 0.15)
    hub = hub - (mf.Manifold.cylinder(1.0, R_h - 1.0, R_h + 0.5, 64).translate((0, 0, -0.001)))             # chanfrein de la face avant
    n_h = ch["rpm_helice"]
    v_ax = max(2.0, 0.5 * cal["vitesse_jet_ms"])
    # calage : AUTOMATIQUE par defaut = angle d'attaque qui absorbe (1 - marge) de la puissance disponible (poussee maximale pour cette geometrie)
    auto = int(_g(p, "auto_calage", 1))
    P_cible = cal["P_disponible_W"] * (1 - _g(p, "marge_moteur", 15) / 100)
    if auto:
        lo, hi = -2.0, 14.0
        for _ in range(12):
            mid = (lo + hi) / 2
            if bem_optimal(D, R_h, npales, c_r, c_b, mid, n_h, nst=14)["puissance_W"] > P_cible:
                hi = mid
            else:
                lo = mid
        incid = (lo + hi) / 2 if P_cible > 0 else -2.0
    bm = bem_optimal(D, R_h, npales, c_r, c_b, incid, n_h)                      # vrillage optimal + polaires NeuralFoil
    r_st = [x[0] for x in bm["stations"]]
    b_st = [x[1] for x in bm["stations"]]
    bl = vers_manifold(pale(R - 0.0, R_h - ep_mur / 2, c_r, c_b, n_h, v_ax, incid, beta_fn=lambda r_mm: float(np.interp(r_mm, r_st, b_st))))
    bl = bl.translate((0, 0, L_h / 2 + 0.5))
    cal.update({"P_absorbee_W": bm["puissance_W"], "poussee_g": bm["poussee_g"], "debit_m3h": bm["debit_m3h"]})
    cal["marge_pct"] = 100 * (cal["P_disponible_W"] - bm["puissance_W"]) / cal["P_disponible_W"]
    vol_rotor = {"moyeu_total": _vol(hub), "une_pale": _vol(bl)}
    rotor = hub
    for k in range(npales):
        rotor = rotor + bl.rotate((0, 0, 360.0 * k / npales))

    # ---------------------------------------------------------------- sorties
    meshes = {"carene": car, "plaque_moteur": cap, "pignon_moteur": G1, "arbre_B": arbre_B, "arbre_C": arbre_C,
              "arbre_helice": S, "rotor": rotor}
    noms = list(meshes)
    out = [vers_trimesh(meshes[n]) for n in noms]
    poses = []
    for n in noms:
        T = np.eye(4)
        if n == "pignon_moteur":
            T[2, 3] = Z_P[0]
        elif n == "arbre_B":
            T[0, 3], T[1, 3], T[2, 3] = B[0], B[1], zb0
        elif n == "arbre_C":
            T[0, 3], T[1, 3], T[2, 3] = C[0], C[1], zb0
        elif n == "arbre_helice":
            T[2, 3] = zs0
        elif n == "rotor":                                  # imprime face avant sur le plateau : retourne en place
            T = np.diag([1.0, -1, -1, 1])
            T[2, 3] = Z_HUB + L_h
        poses.append(T.tolist())
    # roulements (6 exemplaires de 2 modeles)
    ro = [("roulement_B_arriere", rb_bc, B, 1.0), ("roulement_B_avant", rb_bc, B, Z_PAL_AV),
          ("roulement_C_arriere", rb_bc, C, 1.0), ("roulement_C_avant", rb_bc, C, Z_PAL_AV),
          ("roulement_helice_1", rb_s, A, Z_PAL_AV), ("roulement_helice_2", rb_s, A, Z_S2)]
    for nom, mesh, xy, z0 in ro:
        noms.append(nom)
        out.append(mesh)
        T = np.eye(4)
        T[0, 3], T[1, 3], T[2, 3] = xy[0], xy[1], z0
        poses.append(T.tolist())

    # vitesse critique de l'arbre d'helice : masse en porte-a-faux sur un arbre d8 en PLA (E = 2.5 GPa, plus pessimiste que dans le plan des couches)
    m_rot = vers_trimesh(rotor).volume / 1000 * 1.24 * 1e-3                      # kg, pleine densite (majorant)
    a_pf = (Z_HUB + L_h / 2 + 1.0) - (Z_S2 + W_B / 2)                          # du centre du 2e roulement au centre de masse du rotor
    I_s = math.pi * (8e-3) ** 4 / 64
    w_crit = math.sqrt(3 * 2.5e9 * I_s / (a_pf * 1e-3) ** 3 / (m_rot + 0.003))
    n_crit = w_crit * 60 / (2 * math.pi)

    # ---------------------------------------------------------------- avertissements
    alertes = []
    if ch["rapport"] < 10:
        alertes.append(f"info : rapport {ch['rapport']:.1f}, l'helice tourne a {n_h:.0f} tr/min (< 10 000) = mode POUSSEE MAXIMALE : helice lente et grande, plus de poussee a puissance egale.")
    if cal["marge_pct"] < 6:
        alertes.append(f"l'helice absorbe {cal['P_absorbee_W']:.1f} W pour {cal['P_disponible_W']:.1f} W disponibles (marge {cal['marge_pct']:.0f} %) : le NEMA risque de decrocher ; "
                       "baisse l'incidence, le nombre de pales ou le diametre, ou monte la tension.")
    if cal["marge_pct"] > 60:
        alertes.append(f"helice sous-chargee (marge {cal['marge_pct']:.0f} %) : tu peux augmenter l'incidence pour souffler plus.")
    if a - (OD_S + OD_BC) / 2 < 1.1:
        alertes.append("logements de roulements trop proches (paroi < 1.1 mm) : augmente les dents.")
    if ch["vitesse_primitive_etage3"] > 9:
        alertes.append(f"vitesse de denture {ch['vitesse_primitive_etage3']:.1f} m/s au 3e etage : bruyant, PLA limite.")
    if 2 * (Rd + e_c) > 195:
        alertes.append(f"la carene fait {2 * (Rd + e_c):.0f} mm de large : elle ne rentre pas sur le plateau (195 mm) ; diametre maxi ~190 mm en une piece.")
    if n_crit < 1.6 * n_h:
        alertes.append(f"vitesse critique de l'arbre d'helice ~{n_crit:.0f} tr/min : trop proche des {n_h:.0f} tr/min de service (il faut > 1.6x) ; allege le rotor ou raccourcis le porte-a-faux.")
    if cal["P_pertes_paliers_W"] > 0.25 * cal["P_disponible_W"]:
        alertes.append("les paliers de l'helice consomment plus du quart de la puissance : prevoir graisse + PETG, ou baisser la vitesse.")

    # ---------------------------------------------------------------- notice
    infos = {"noms": noms, "assemblage": poses,
             "rapport": round(ch["rapport"], 2), "rpm_helice": round(ch["rpm_helice"]), "entraxe_mm": round(a, 2),
             "rayon_carter_mm": round(R_out, 1), "vitesse_bout_ms": round(cal["v_bout_ms"], 1),
             "puissance_absorbee_W": round(cal["P_absorbee_W"], 1), "puissance_disponible_W": round(cal["P_disponible_W"], 1),
             "marge_moteur_pct": round(cal["marge_pct"]), "poussee_g": round(cal["poussee_g"]), "debit_m3h": round(cal["debit_m3h"]),
             "contrainte_pale_MPa": round(cal["contrainte_pale_MPa"], 1), "pertes_paliers_W": round(cal["P_pertes_paliers_W"], 1),
             "billes_arbre_helice": rb_info.get("billes"), "vitesse_critique_rpm": round(n_crit, -2), "masse_rotor_g": round(m_rot * 1000, 1), "bem": {k: round(v, 3) for k, v in bm.items() if k != "stations"}, "angle_attaque_deg": round(incid, 2), "fom": round(bm["fom"], 2), "volumes_carene_cm3": vol_carene, "volumes_rotor_cm3": vol_rotor, "avertissements": alertes,
             "sens_moteur": "HORAIRE vu de l'avant (cote helice) : l'helice tourne alors en sens inverse (anti-horaire) et souffle vers le moteur. A l'envers, elle aspire mal.",
             "quincaillerie": ["Moteur NEMA 17 (5 mm, arbre a meplat de preference, 24 V + driver ; ne PAS depasser 1000 tr/min)",
                               "3 vis M3 x 8 pour fixer le moteur sur la plaque (celles du moteur)"],
             "a_imprimer_en_plus": "tout est imprime : arbres, pignons, roulements, helice, carene",
             "conseil": ("Roulements : imprimer a plat, couche 0.16-0.2, sans support, PETG/PA de preference pour les 2 roulements de l'arbre d'helice, "
                         "casser les billes a la main puis graisser (graisse silicone). Arbres/pignons : DEBOUT, 100 % de remplissage, 0.12 mm. "
                         "Rotor : face avant (plate) sur le plateau, supports sous les pales. Carene : arbre vertical, supports (arbres) sous la bague du conduit et la cloison ; parois fines : 3 perimetres, 0 remplissage. "
                         "Equilibrer le rotor (pointe sur une lame) avant le premier essai ; monter en vitesse par rampe. Le modele (pale-element + polaires NeuralFoil) est a +-15 % : imprimer 3 rotors (marge moteur 30 %, 15 %, 5 %), essayer du plus faible au plus fort en surveillant le courant et la chauffe du moteur, et mesurer la poussee sur une balance. "
                         f"LIMITES : roulements imprimes = jeu {j_b} mm (voile, bruit), echauffement : ~{cal['P_pertes_paliers_W']:.1f} W perdus dans les 2 paliers de l'helice a {n_h:.0f} tr/min ; "
                         "PLA ramollit a ~55 C : refroidir par le flux d'air, arreter si les paliers chauffent.")}
    return out, infos
