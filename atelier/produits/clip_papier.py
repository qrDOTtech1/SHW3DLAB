"""CLIP A PAPIER des porte-jetons : une pince imprimee d'un seul tenant avec le corps, qui tient une liste de courses.

PRINCIPE RETENU (voir etude_principes() : les trois principes sont chiffres, celui-ci est choisi par le calcul)
    Une LANGUETTE RESSORT longe le flanc du corps (cote -Y), separee de lui par une fente debouchante en Z. Elle est
    encastree a l'arriere (zone rigide du corps, loin des parois de clipsage du jeton) et se termine par un BEC evase
    du cote de l'embouchure : le papier entre par le bec, sans avoir a ouvrir la pince de l'autre main.

    Une fente imprimee ne peut pas etre plus fine que ~0.3 mm (elle se soude), alors qu'une feuille fait 0.1 mm : une
    simple fente ne pincerait pas une feuille seule. La pince est donc une CHICANE : 3 bosses sur le flanc du corps,
    2 bosses sur la languette, decalees d'un demi-pas, qui se RECOUVRENT (la pointe des bosses de la languette depasse
    la ligne des pointes du corps) tout en gardant partout un vrai jeu >= 0.4 mm. Le papier doit onduler entre les
    bosses : meme une feuille seule ecarte la languette et se retrouve pincee.

SENS DES COUCHES
    Le profil est une simple extrusion en Z (piece a plat). La languette flechit DANS le plan des couches : la
    contrainte de flexion suit les filaments des perimetres, jamais l'interface entre deux couches. Aucun surplomb.

REPERES
    local  : u le long du flanc (vers le bec), v vers l'exterieur du corps ; u = 0 a la 1re bosse de la languette,
             v = 0 sur le flanc ; la racine de la languette est en u = -L.
    produit: celui du porte-jeton (origine = centre du jeton au repos, embouchure en +X) : x = x_a + u, y = y_flanc - v.

HYPOTHESES (aucune mesure faite sur une piece imprimee : ce sont des valeurs de calcul, a recaler apres un essai)
    PLA imprime, sollicite dans le plan des couches : module 3000 MPa (fourchette usuelle 2300 a 3500), deformation
    admissible 1.5 % (bas de la plage 1.5 a 2 %), objectif de dimensionnement 1.0 % pour l'usage repete.
    Papier 80 g/m2 : 0.11 mm, module 3500 MPa (fourchette 2000 a 6000), frottement papier / PLA 0.4.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box as sbox
from shapely.ops import unary_union

# ------------------------------------------------------------------ hypotheses de calcul
PLA_E = 3000.0              # MPa, dans le plan des couches
PLA_E_PLAGE = (2300.0, 3500.0)
PLA_NU = 0.35
EPS_ADM = 1.5               # % : limite a ne jamais depasser (bas de la plage 1.5 a 2 %)
EPS_CIBLE = 1.0             # % : objectif de dimensionnement (usage repete, fluage), concentration comprise
# Fatigue : regle des clipsages plastiques (guide Bayer "Snap-fit joints for plastics") : pour des manoeuvres
# frequentes, ne pas depasser environ 60 % de la deformation admise pour une manoeuvre unique.
RATIO_REPETE = 0.60
EPS_REPETE = RATIO_REPETE * EPS_ADM             # 0.9 % : la languette travaille en dessous a chaque liste glissee
CYCLES_VIE = 2 * 3 * 52 * 10                    # usage vise : 2 manoeuvres par courses, 3 courses / semaine, 10 ans
FEUILLE = 0.11              # mm : une feuille de 80 g/m2
PAPIER_E = 3500.0           # MPa
PAPIER_E_PLAGE = (2000.0, 6000.0)
MU = 0.4                    # frottement papier / PLA
JEU_IMPRIMABLE = 0.30       # mm : en dessous, une fente se soude
F_MAX = 2.6                 # N : au-dela, la liasse devient penible a glisser
# Recalage du modele de poutre sur le calcul par elements finis du profil reel (calcul_ef, verifie par les tests) :
#   concentration de deformation au conge de racine  Kt = 1 + KT_PENTE * t / conge
#   encastrement elastique : longueur equivalente    L + RACINE_T * t - (RACINE_0 + RACINE_C * conge)
KT_PENTE = 0.19
RACINE_T, RACINE_0, RACINE_C = 1.17, 0.45, 0.75
POIDS_A5_N = 0.0245         # poids d'une feuille A5 de 80 g/m2 (2.5 g) : reference pour la tenue d'une feuille
# marches de la languette en Z
PIED_ELEPHANT = (0.30, 0.20)                     # (hauteur, retrait) : 1re couche en retrait, la fente ne se soude pas
MARCHES_HAUT = ((0.50, 0.10), (0.25, 0.30))      # (distance au sommet, retrait) : bord superieur adouci
APPUI_RECALAGE = 0.02                             # bords de tranches plus proches que ca : recales l'un sur l'autre
APPUI_RETRAIT = 0.05                              # marge sur le bord du corps quand il sert d'appui a une tranche du clip


@dataclass
class ParamsClip:
    liasse: float = 0.9        # epaisseur de liasse visee (mm) : 8 epaisseurs de papier
    L: float = 22.0            # longueur utile : racine -> 1re bosse de la languette
    t: float = 1.6             # epaisseur de la languette (4 cordons de 0.4 mm : que des perimetres)
    fond: float = 1.25         # largeur de la fente hors bosses
    pas: float = 3.2           # pas de la chicane
    rec_a: float = 0.30        # recouvrement de la bosse A (cote racine)
    rec_b: float = 0.45        # recouvrement de la bosse B (cote bec) : compense la rotation de la languette
    jeu: float = 0.40          # jeu reel mini a vide, partout
    angle: float = 35.0        # pente des bosses (deg)
    angle_entree: float = 25.0 # pente d'entree de la derniere bosse du corps (cote bec)
    r_bosse: float = 0.35      # rayon des pointes
    conge: float = 1.0         # conge de racine (cote tendu), prolonge en trou de serrure dans le flanc
    conge_long: float = 1.8    # conge de racine quand le pied est long (medaillon : la place est libre)
    l_pied: float = 3.5        # largeur du pied d'ancrage
    ancrage: float = 1.5       # penetration du pied dans le corps
    r_epaule: float = 2.5      # arrondi exterieur du pied
    r_pied: float = 1.5        # conges du pied sur le corps (pied long seulement)
    l_bec: float = 3.0         # longueur du bec evase
    angle_bec: float = 20.0    # evasement du bec (deg)
    x_a: float = 2.0           # position de la bosse A dans le repere du produit (x)
    pied_elephant: tuple = PIED_ELEPHANT     # (hauteur, retrait) de la 1re couche
    marches_haut: tuple = MARCHES_HAUT       # ((distance au sommet, retrait), ...) : calees sur celles du corps s'il en a


# ====================================================================== geometrie 2D
def _bosse(u0, v_pointe, hauteur, r, ang_g, ang_d, sens, ancre=0.6):
    """Bosse a pointe arrondie. sens=+1 : pointe vers +v (bosse du corps) ; -1 : vers -v (bosse de la languette).
    ang_g / ang_d : pentes des flancs cote -u / +u. La base deborde de `ancre` dans la piece qui la porte."""
    def demi(a):
        a = math.radians(a)
        return r * math.sin(a) + (hauteur - r * (1 - math.cos(a))) / math.tan(a)
    wg, wd = demi(ang_g), demi(ang_d)
    forme = unary_union([Point(0, r).buffer(r, 24), Polygon([(-wg, hauteur), (wd, hauteur), (0, r)])]).convex_hull
    forme = unary_union([forme, sbox(-wg, hauteur - 1e-3, wd, hauteur + ancre)])
    # forme canonique : pointe en (0, 0), base en y = hauteur ; sens = -1 -> la pointe regarde vers -v
    return affinity.affine_transform(forme, [1, 0, 0, -sens, u0, v_pointe])


def _polygones(g, aire_min: float = 0.0) -> list:
    """Les polygones d'une geometrie quelconque (collections et multi-polygones mis a plat), plus grands que aire_min."""
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g] if g.area > aire_min else []
    return [p for q in getattr(g, "geoms", []) for p in _polygones(q, aire_min)]


def conge_racine(pc: ParamsClip, h_pied: float = 0.0) -> float:
    return pc.conge_long if h_pied > 0.5 else pc.conge


def kt_racine(pc: ParamsClip, h_pied: float = 0.0) -> float:
    return 1.0 + KT_PENTE * pc.t / conge_racine(pc, h_pied)


def profil(pc: ParamsClip, h_pied: float = 0.0, conges_pied: bool = True) -> dict:
    """Profil 2D du clip dans le repere local. h_pied = distance entre le flanc (v = 0) et la surface ou s'ancre le
    pied (0 : le flanc lui-meme ; > 0 : le pied descend chercher un corps en retrait, cas du medaillon).
    conges_pied : conges du pied long sur une surface d'ancrage supposee droite (inutile si le clip connait le
    contour reel du corps : il calcule alors lui-meme ses raccords, voir Clip)."""
    L, t, f, p = pc.L, pc.t, pc.fond, pc.pas
    hm = pc.jeu + pc.rec_b                            # hauteur des bosses du corps
    u_m = [-p / 2, p / 2, 3 * p / 2]                  # bosses du corps (machoire fixe)
    u_l = [(0.0, pc.rec_a), (p, pc.rec_b)]            # bosses de la languette (A cote racine, B cote bec)
    ue = u_m[-1]
    a = math.radians(pc.angle_bec)
    bout = (ue + pc.l_bec * math.cos(a), f + t / 2 + pc.l_bec * math.sin(a))
    axe = LineString([(-L - 0.5, f + t / 2), (ue, f + t / 2), bout])
    lame = axe.buffer(t / 2, cap_style="round", join_style="round", quad_segs=12)
    levre = Point(bout).buffer(0.62 * t, 24)          # bout epaissi : prise de l'ongle, entree douce
    # pied d'ancrage : epaule arrondie a l'arriere
    u0, vt, vb = -L - pc.l_pied, f + t, -h_pied - pc.ancrage
    R = max(0.3, min(pc.r_epaule, pc.l_pied - 0.3, vt + h_pied - 0.3))
    pied = unary_union([sbox(u0, vb, -L, vt - R), sbox(u0 + R, vb, -L, vt), Point(u0 + R, vt - R).buffer(R, 32)])
    pied = pied.intersection(sbox(u0, vb, -L, vt))
    lang = unary_union([lame, levre, pied])
    c = conge_racine(pc, h_pied)
    lang = lang.buffer(c, join_style=1, quad_segs=12).buffer(-c, join_style=1, quad_segs=12)                 # conge de racine
    for u, rec in u_l:
        lang = lang.union(_bosse(u, hm - rec, f - (hm - rec), pc.r_bosse, pc.angle, pc.angle, -1, ancre=0.5))
    lang = lang.buffer(0.25, join_style=1, quad_segs=8).buffer(-0.25, join_style=1, quad_segs=8)             # creux adoucis
    if h_pied > 0.5 and conges_pied:                  # pied long : conges sur le corps, des deux cotes
        r = pc.r_pied
        for uc, s in ((u0, -1), (-L, 1)):
            coin = sbox(min(uc, uc + s * r), -h_pied - 0.5, max(uc, uc + s * r), -h_pied + r)
            lang = lang.union(coin.difference(Point(uc + s * r, -h_pied + r).buffer(r, 32)))
    mach = unary_union([_bosse(u, hm, hm, pc.r_bosse, pc.angle, pc.angle_entree if k == 2 else pc.angle, +1, ancre=1.0)
                        for k, u in enumerate(u_m)])     # ancre 1 mm : reste soudee au corps meme la ou son bord est en retrait
    # degagement de racine : le conge se prolonge en trou de serrure dans le flanc (pas d'angle vif cote tendu)
    vide = Point(-L + c, f - c).buffer(c, 32) if f - 2 * c < -h_pied + 1e-6 else None
    u_fin = lang.bounds[2]
    libre = lang.intersection(sbox(-L + c + 0.8, -50, u_fin + 1, 50))     # partie mobile de la languette
    return {"languette": lang, "machoire": mach, "vide": vide, "libre": libre, "u_bosses_corps": u_m,
            "u_bosses_languette": [u for u, _ in u_l], "h_bosse_corps": hm, "u_fin": u_fin, "v_max": lang.bounds[3],
            "u_debut": lang.bounds[0]}


def jeu_mini(pr: dict, pc: ParamsClip) -> float:
    """Vrai jeu mini a vide entre la partie mobile de la languette et le corps (flanc + bosses), en mm."""
    flanc = sbox(pr["u_debut"] - 5, -8, pr["u_fin"] + 5, 0.0).union(pr["machoire"])
    if pr["vide"] is not None:
        flanc = flanc.difference(pr["vide"])
    return float(pr["libre"].distance(flanc))


# ====================================================================== mecanique (poutre + contact avec la liasse)
def _inertie(pc: ParamsClip, hauteur):
    """Inertie de flexion (mm4) de la languette, marches comprises + liste (hauteur, retrait) des couches."""
    pe, mh = pc.pied_elephant, pc.marches_haut
    couches = [tuple(pe)]
    for k, (h, r) in enumerate(mh):
        couches.append((h - (mh[k + 1][0] if k + 1 < len(mh) else 0.0), r))
    couches.append((hauteur - pe[0] - mh[0][0], 0.0))
    return sum(h * max(pc.t - 2 * r, 0.0) ** 3 / 12 for h, r in couches), couches


def _souplesses(pc: ParamsClip, hauteur, h_pied, E):
    """Matrice de souplesse (mm/N) de la languette aux bosses A et B + bras de levier (mm) depuis la racine."""
    I, _ = _inertie(pc, hauteur)
    EI = E * I
    aA = pc.L + RACINE_T * pc.t - (RACINE_0 + RACINE_C * conge_racine(pc, h_pied))
    aB = aA + pc.pas
    fAA, fBB = aA ** 3 / (3 * EI), aB ** 3 / (3 * EI)
    fAB = aA ** 2 * (3 * aB - aA) / (6 * EI)
    if h_pied > 0.5:                                  # pied long : il tourne sous le moment de racine
        hs = h_pied + pc.fond + pc.t / 2 - pc.r_pied          # les conges du pied le raccourcissent
        cs = hs / (E * hauteur * pc.l_pied ** 3 / 12)
        fAA, fBB, fAB = fAA + cs * pc.L ** 2, fBB + cs * (pc.L + pc.pas) ** 2, fAB + cs * pc.L * (pc.L + pc.pas)
    return (fAA, fAB, fBB), (pc.L, pc.L + pc.pas), I


def pincement(pc: ParamsClip, hauteur: float, epaisseur: float, n_feuilles: int | None, h_pied: float = 0.0,
              E: float = PLA_E, E_papier: float = PAPIER_E) -> dict:
    """Equilibre languette / liasse. n_feuilles = None : liasse RIGIDE (borne haute de l'ouverture, donc de la
    deformation). Sinon la liasse ondule entre les bosses (n feuilles non collees : raideur de flexion x n).
    Inconnues : efforts aux bosses A et B (>= 0, contact unilateral)."""
    (fAA, fAB, fBB), (aA, aB), I = _souplesses(pc, hauteur, h_pied, E)
    if n_feuilles is None:
        cp = 0.0
    else:
        e1 = epaisseur / n_feuilles
        kp = n_feuilles * 48 * E_papier * (hauteur * e1 ** 3 / 12) / pc.pas ** 3     # travee d'un pas, charge centree
        cp = 1 / kp
    dA, dB = pc.rec_a + epaisseur, pc.rec_b + epaisseur
    a11, a12, a22 = fAA + cp, fAB, fBB + cp
    det = a11 * a22 - a12 * a12
    FA, FB = (dA * a22 - a12 * dB) / det, (a11 * dB - a12 * dA) / det
    if FA < 0:
        FA, FB = 0.0, dB / a22
    elif FB < 0:
        FA, FB = dA / a11, 0.0
    M = FA * aA + FB * aB
    eps = 100 * M * (pc.t / 2) / (E * I)
    kt = kt_racine(pc, h_pied)
    return {"FA": FA, "FB": FB, "effort_N": FA + FB, "moment_Nmm": M, "ouverture_A_mm": fAA * FA + fAB * FB,
            "ouverture_B_mm": fAB * FA + fBB * FB, "deformation_nominale_pct": eps,
            "deformation_pct": eps * kt, "contrainte_MPa": eps / 100 * E * kt,
            "tenue_N": 2 * MU * (FA + FB)}


def mecanique(pc: ParamsClip, hauteur: float, h_pied: float = 0.0) -> dict:
    """Bilan mecanique du clip sur toute la plage de papier (1 feuille -> liasse visee) + abus (liasse double)."""
    n_max = max(1, int(pc.liasse / FEUILLE + 1e-6))
    plage = {}
    for n in sorted({1, 2, 4, n_max}):
        if n <= n_max:
            r = pincement(pc, hauteur, n * FEUILLE, n, h_pied)
            plage[str(n)] = {"epaisseur_mm": round(n * FEUILLE, 2), "effort_N": round(r["effort_N"], 2),
                             "tenue_N": round(r["tenue_N"], 2), "deformation_pct": round(r["deformation_pct"], 2)}
    rig = pincement(pc, hauteur, pc.liasse, None, h_pied)
    abus = pincement(pc, hauteur, 2 * pc.liasse, None, h_pied)
    une = pincement(pc, hauteur, FEUILLE, 1, h_pied)
    (fAA, _, _), _, I = _souplesses(pc, hauteur, h_pied, PLA_E)
    a_bec = pc.L + 1.5 * pc.pas + pc.l_bec
    phi = math.atan(MU)
    return {
        "raideur_N_mm": round(1 / fAA, 2),
        "inertie_mm4": round(I, 3),
        "plage": plage,
        "effort_1_feuille_N": round(une["effort_N"], 2),
        "tenue_1_feuille_N": round(une["tenue_N"], 2),
        "tenue_1_feuille_x_poids_A5": round(une["tenue_N"] / POIDS_A5_N, 1),
        "effort_max_N": round(rig["effort_N"], 2),
        "tenue_max_N": round(rig["tenue_N"], 2),
        "effort_insertion_N": round(rig["effort_N"] * math.tan(math.radians(pc.angle) + phi), 2),
        "ouverture_max_mm": round(rig["ouverture_A_mm"], 2),
        "deformation_max_pct": round(rig["deformation_pct"], 2),
        "contrainte_max_MPa": round(rig["contrainte_MPa"], 1),
        "deformation_liasse_double_pct": round(abus["deformation_pct"], 2),
        "ouverture_bec_admissible_mm": round(EPS_ADM / 100 * 2 * a_bec ** 2 / (3 * pc.t * kt_racine(pc, h_pied)), 1),
        "effort_max_plage_module_N": [round(pincement(pc, hauteur, pc.liasse, None, h_pied, E=e)["effort_N"], 2)
                                      for e in PLA_E_PLAGE],
        "tenue_1_feuille_plage_papier_N": [round(pincement(pc, hauteur, FEUILLE, 1, h_pied, E_papier=e)["tenue_N"], 2)
                                           for e in PAPIER_E_PLAGE],
        "limite_pct": EPS_ADM, "cible_pct": EPS_CIBLE, "kt_racine": round(kt_racine(pc, h_pied), 3),
        "securite": round(EPS_ADM / rig["deformation_pct"], 2),
        "fatigue": {"limite_usage_repete_pct": round(EPS_REPETE, 2), "deformation_par_cycle_pct": round(rig["deformation_pct"], 2),
                    "marge": round(EPS_REPETE / rig["deformation_pct"], 2), "cycles_vises": CYCLES_VIE,
                    "chargement": "de 0 au maxi a chaque manoeuvre (jamais alterne), languette au repos sans papier",
                    "regle": "60 % de la deformation admissible en manoeuvre unique (guide des clipsages plastiques)"},
    }


def concevoir(liasse: float = 0.9, hauteur: float = 5.25, h_pied: float = 0.0, base: ParamsClip | None = None) -> ParamsClip:
    """Dimensionne la languette pour l'epaisseur de liasse visee : la plus EPAISSE (meilleure tenue d'une feuille
    seule) parmi 5 / 4 / 3 cordons de 0.4 mm, dont la deformation reste sous l'objectif et l'effort sous F_MAX.
    Le choix se fait sur l'ancrage direct (h_pied = 0, le plus raide) : les deux produits ont la meme languette."""
    liasse = min(1.5, max(0.3, float(liasse)))
    b = replace(base or ParamsClip(), liasse=liasse)
    b.fond = round(max(liasse + 0.2, 2 * b.jeu + b.rec_b), 2)
    choix = None
    for t in (2.0, 1.6, 1.2):
        choix = replace(b, t=t)
        r = pincement(choix, hauteur, liasse, None, 0.0)
        if r["deformation_pct"] <= EPS_CIBLE * 0.85 and r["effort_N"] <= F_MAX:
            break
    return choix


# ====================================================================== l'objet clip, dans le repere du produit
class Clip:
    def __init__(self, pc: ParamsClip, hauteur: float, y_flanc: float, h_pied: float = 0.0, cote: int = -1,
                 contour=None, marches_corps=None):
        """contour : contour 2D du corps (repere produit). S'il est donne, le pied s'y raccorde par des conges
        calcules sur la forme reelle (pas d'angle rentrant entre le pied et le corps).
        marches_corps : [(z0, z1, retrait)] si le bord du corps est en marches (1re couche en retrait, bord superieur
        adouci) : les conges sont alors recalcules a chaque couche sur le bord reel du corps a cette hauteur."""
        self.pc, self.hauteur, self.y_flanc, self.h_pied, self.cote = pc, hauteur, y_flanc, h_pied, cote
        self.contour, self.marches_corps, self._solide, self._rac = contour, list(marches_corps or []), None, {}
        self.local = profil(pc, h_pied, conges_pied=contour is None)
        self.languette = self._vers_produit(self.local["languette"])
        self.machoire = self._vers_produit(self.local["machoire"])
        self.raccord = self._raccords(contour, self.languette) if contour is not None else None
        self.plein = unary_union([g for g in (self.languette, self.machoire, self.raccord) if g is not None])
        self.vide = self._vers_produit(self.local["vide"]) if self.local["vide"] is not None else None
        self.meca = mecanique(pc, hauteur, h_pied)
        self.jeu_mini = round(jeu_mini(self.local, pc), 3)

    def _vers_produit(self, g):
        return affinity.affine_transform(g, [1, 0, 0, self.cote, self.pc.x_a, self.y_flanc])

    def _raccords(self, contour, languette):
        """Conges entre le pied et le contour reel du corps : fermeture morphologique limitee aux abords du pied
        (jamais du cote de la fente)."""
        pc, r = self.pc, self.pc.r_pied
        u0, vt = -pc.L - pc.l_pied, pc.fond + pc.t
        fen = [sbox(u0 - 3 * r, -self.h_pied - 3 * r, u0 + 0.3, vt)]                       # arriere du pied
        if self.h_pied > 0.5:                                                              # avant du pied long
            fen.append(sbox(-pc.L - 0.3, -self.h_pied - 3 * r, -pc.L + 3 * r, -self.h_pied + r + 0.2))
        fen = self._vers_produit(unary_union(fen))
        u = unary_union([contour.intersection(fen.buffer(4 * r)), languette])       # le corps, autour du pied seulement
        f = u.buffer(r, join_style=1, quad_segs=12).buffer(-r, join_style=1, quad_segs=12).difference(u).intersection(fen)
        # les vrais conges, sans les eclats d'arrondi numerique (quelques microns) qui trainent le long des bords droits
        net = f.buffer(-0.02, join_style=1).buffer(0.02, join_style=1)
        morceaux = _polygones(net, 0.02)
        if not morceaux:
            return None
        net = unary_union(morceaux)
        return net.buffer(0.4, join_style=1).intersection(unary_union([f, u]))             # mord dans corps et pied

    def couches(self):
        """[(z0, z1, retrait du clip, retrait du corps)] : 1re couche en retrait, bord superieur en marches ; les
        tranches sont celles du clip et du corps reunies."""
        E, pe, mh = self.hauteur, self.pc.pied_elephant, self.pc.marches_haut
        clip = [(0.0, pe[0], pe[1]), (pe[0], E - mh[0][0], 0.0)]
        for k, (h, r) in enumerate(mh):
            clip.append((E - h, E - (mh[k + 1][0] if k + 1 < len(mh) else 0.0), r))
        corps = self.marches_corps or [(0.0, E, 0.0)]
        zs = sorted({round(min(max(z, 0.0), E), 6) for a, b, _ in clip + corps for z in (a, b)})

        def retrait(tab, z):
            return next((r for a, b, r in tab if a <= z < b), 0.0)
        out = []
        for a, b in zip(zs, zs[1:]):
            if b - a > 1e-6:
                rc, rb = retrait(clip, (a + b) / 2), retrait(corps, (a + b) / 2)
                if out and out[-1][2:] == (rc, rb):                 # meme profil que la tranche du dessous : on les reunit
                    out[-1] = (out[-1][0], b, rc, rb)
                else:
                    out.append((a, b, rc, rb))
        return out

    def profil_couche(self, r_clip: float = 0.0, r_corps: float = 0.0):
        """Profil 2D du clip pour une couche ou le clip est en retrait de r_clip et le bord du corps de r_corps :
        languette et bosses en retrait, conges du pied recalcules entre ces deux bords (jamais de rainure)."""
        if not r_clip and not r_corps:
            return self.plein
        lang = self.languette.buffer(-r_clip, join_style=1) if r_clip else self.languette
        r_m = max(r_clip, r_corps)                    # les bosses fixes suivent le bord du corps (meme marche que lui)
        mach = self.machoire.buffer(-r_m, join_style=1) if r_m else self.machoire
        morceaux = [lang, mach]
        if self.contour is not None:
            cle = (round(r_clip, 4), round(r_corps, 4))
            if cle not in self._rac:
                bord = self.contour.buffer(-r_corps, join_style=1) if r_corps else self.contour
                self._rac[cle] = self._raccords(bord, lang)
            if self._rac[cle] is not None:
                morceaux.append(self._rac[cle])
        return unary_union(morceaux)

    def tranches(self):
        """[(z0, z1, profil 2D)] du clip tel qu'il est extrude. Au-dessus de la marche de 1re couche, une tranche n'est
        jamais plus large que son appui (tranche du dessous + corps) : les arrondis numeriques des conges, de l'ordre
        du micron, ne creent aucun surplomb."""
        out, appui, prec = [], None, None
        local = None if self.contour is None else self.contour.intersection(self.plein.buffer(3.0).envelope)
        for z0, z1, rc, rb in self.couches():
            prof = self.profil_couche(rc, rb)
            if appui is not None and z0 > self.pc.pied_elephant[0] + 1e-9:
                prof = prof.intersection(appui)
                # un bord a moins de 0.02 mm de celui de la tranche du dessous est recale dessus : deux bords
                # quasi confondus laisseraient une marche de quelques microns (faces degenerees, mal orientees)
                prof = unary_union([prof, prec.intersection(prof.buffer(APPUI_RECALAGE, join_style=1))])
                prof = unary_union(_polygones(prof, 1e-6))
            out.append((z0, z1, prof))
            prec = prof
            # le corps ne sert d'appui qu'a 0.05 mm en retrait de son bord : le contour 2D (polygone) et le bord reel
            # du solide (arcs exacts) different de quelques microns, assez pour laisser une face vers le bas
            appui = prof if local is None else unary_union([prof, local.buffer(-rb - APPUI_RETRAIT, join_style=1)])
        return out

    def solide(self):
        """Solide cadquery du clip (languette + pied + bosses du corps), pose sur z = 0."""
        from atelier.produits.porte_cles import extrude
        if self._solide is None:
            s = None
            for z0, z1, prof in self.tranches():
                c = extrude(prof, z1 - z0, z0)
                s = c if s is None else s.union(c)
            self._solide = s
        return self._solide

    def appliquer(self, corps):
        """Corps cadquery -> corps avec le clip (degagement de racine creuse, puis clip soude)."""
        from atelier.produits.porte_cles import extrude
        if self.vide is not None:
            corps = corps.cut(extrude(self.vide, self.hauteur + 2, -1))
        return corps.union(self.solide())

    def liasse_solide(self, epaisseur=None, deborde=20.0):
        """Volume occupe par une liasse rangee dans la fente (pour les controles de collision)."""
        import cadquery as cq
        e = epaisseur or self.pc.liasse
        u0, u1 = -self.pc.L + conge_racine(self.pc, self.h_pied) + 1.0, self.local["u_fin"] + deborde
        g = self._vers_produit(sbox(u0, 0.0, u1, self.pc.fond + e))        # toute la zone que la liasse peut balayer
        x0, y0, x1, y1 = g.bounds
        return (cq.Workplane("XY").box(x1 - x0, y1 - y0, self.hauteur + 2 * deborde, centered=False)
                .translate((x0, y0, -deborde)))

    def rapport(self) -> dict:
        pc, m = self.pc, self.meca
        bx0, _, bx1, _ = self.plein.bounds
        r = {
            "principe": "languette ressort le long du flanc + chicane a recouvrement, bec d'entree evase",
            "liasse_visee_mm": pc.liasse, "feuilles_max": max(1, int(pc.liasse / FEUILLE + 1e-6)),
            "plage_papier_mm": [FEUILLE, pc.liasse],
            "languette_mm": {"longueur": pc.L, "epaisseur": pc.t, "hauteur": round(self.hauteur, 2), "fente": pc.fond,
                             "conge_racine": conge_racine(pc, self.h_pied)},
            "chicane_mm": {"pas": pc.pas, "recouvrement": [pc.rec_a, pc.rec_b], "bosses_corps": 3, "bosses_languette": 2},
            "jeu_mini_mm": self.jeu_mini, "jeu_imprimable_mm": JEU_IMPRIMABLE,
            "depassement_flanc_mm": round(self.local["v_max"], 2),
            "emprise_x_mm": [round(bx0, 2), round(bx1, 2)],
            **m,
            "hypotheses": {"pla_module_MPa": PLA_E, "pla_deformation_admissible_pct": EPS_ADM, "feuille_mm": FEUILLE,
                           "papier_module_MPa": PAPIER_E, "frottement": MU,
                           "nature": "valeurs de calcul, non mesurees sur une piece imprimee"},
        }
        r["controles"] = {
            "jeu_imprimable": self.jeu_mini >= JEU_IMPRIMABLE + 0.05,
            "deformation_sous_limite": m["deformation_max_pct"] <= EPS_ADM,
            "deformation_sous_objectif": m["deformation_max_pct"] <= EPS_CIBLE,
            "liasse_double_sans_casse": m["deformation_liasse_double_pct"] <= 2.0,
            "fatigue_usage_repete": m["deformation_max_pct"] <= EPS_REPETE,
            "tient_une_feuille": m["tenue_1_feuille_x_poids_A5"] >= 5.0,
            "effort_raisonnable": m["effort_max_N"] <= F_MAX + 0.4,
            "fente_assez_large": pc.fond >= pc.liasse + 0.15,
        }
        r["ok"] = all(r["controles"].values())
        r["conseil"] = ("Glisser le pli de la liste en premier, par le bec. Une feuille seule : soulever le bec de l'ongle. "
                        "PLA : ne pas laisser une liasse épaisse pincée dans une voiture au soleil (la languette prend du jeu).")
        return r


def influence_clipsage(clip: Clip, bosse: float, paroi: float, x_bosse: float) -> dict:
    """Le clip et le clipsage du jeton partagent la meme paroi (les bosses fixes de la pince sont au dos des bosses
    qui retiennent le jeton). Deux majorants, calcules sans compter le plancher ni le toit qui raidissent la paroi :
      * le jeton qui passe ecarte la paroi d'au plus `bosse` (son interference) : la liasse pincee est poussee d'autant
        -> deformation de la languette avec une liasse pleine + cet ecart ;
      * la languette appuie sur la paroi : fleche de la paroi au droit de la bosse du jeton, paroi prise comme une
        poutre encastree en x = 0 (ou elle s'epaissit), effort de la liasse pleine applique a la bosse fixe la plus
        eloignee -> a comparer a l'interference de clipsage qu'elle modifierait."""
    pc = clip.pc
    pousse = pincement(pc, clip.hauteur, pc.liasse + bosse, None, clip.h_pied)
    F = clip.meca["effort_max_N"]
    a = min(max(pc.x_a + 1.5 * pc.pas, 0.1), x_bosse)
    EI = PLA_E * clip.hauteur * paroi ** 3 / 12
    fleche = F * a ** 2 * (3 * x_bosse - a) / (6 * EI)
    return {"deformation_jeton_qui_passe_pct": round(pousse["deformation_pct"], 2),
            "fleche_paroi_mm": round(fleche, 4), "part_de_l_interference_pct": round(100 * fleche / bosse, 1),
            "interference_clipsage_mm": bosse, "effort_clip_N": F,
            "nature": "majorants : paroi seule, sans le plancher ni le toit"}


def clip_papier(liasse: float = 0.9, hauteur: float = 5.25, y_flanc: float = -14.1, h_pied: float = 0.0,
                cote: int = -1, base: ParamsClip | None = None, contour=None, marches_corps=None) -> Clip:
    """Le clip dimensionne pour `liasse` (mm), pret a souder sur un corps dont le flanc est la droite y = y_flanc.
    marches_corps = [(z0, z1, retrait)] du bord du corps : les marches du haut du clip se calent a la meme hauteur."""
    if marches_corps and base is None:
        hauts = sorted((round(hauteur - z0, 4) for z0, _, r in marches_corps if r > 0 and z0 > hauteur / 2), reverse=True)
        if len(hauts) == len(MARCHES_HAUT):
            base = ParamsClip(marches_haut=tuple((h, r) for h, (_, r) in zip(hauts, MARCHES_HAUT)))
    return Clip(concevoir(liasse, hauteur, h_pied, base), hauteur, y_flanc, h_pied, cote, contour, marches_corps)


# ====================================================================== choix du principe, par le calcul
def etude_principes(liasse: float = 0.9, hauteur: float = 5.25) -> list[dict]:
    """Les trois principes envisages, chiffres avec les memes hypotheses. Chaque ligne : ce qui est calcule + verdict."""
    n_max = max(1, int(liasse / FEUILLE + 1e-6))
    pc = concevoir(liasse, hauteur)
    m = mecanique(pc, hauteur)
    out = [{
        "principe": "languette ressort parallele au corps + chicane a recouvrement + bec evase",
        "feuilles_tenues": f"1 a {n_max}", "deformation_max_pct": m["deformation_max_pct"],
        "effort_N": [m["effort_1_feuille_N"], m["effort_max_N"]], "largeur_ajoutee_mm": round(pc.fond + pc.t, 2),
        "jeu_mini_mm": round(jeu_mini(profil(pc), pc), 2), "support": False, "retenu": True,
        "pourquoi": "tient des 1 feuille grace au recouvrement, deformation la plus basse a encombrement egal, "
                    "le corps sert de machoire fixe et protege la languette",
    }]
    # --- fente en biais taillee dans le massif du flanc (profondeur disponible : 7.8 mm entre flanc et canal)
    prof, ang, t_b = 7.8, 35.0, 1.2
    Lb = (prof - 1.5) / math.sin(math.radians(ang))                 # longueur de la languette que la fente decoupe
    eps_b = 100 * 3 * t_b * (pc.rec_a + liasse) / (2 * Lb ** 2) * (1 + KT_PENTE * t_b / 0.6)   # conge 0.6 au mieux
    n_rigide = sum(1 for n in range(1, n_max + 1) if n * FEUILLE < JEU_IMPRIMABLE)
    out.append({
        "principe": "fente en biais dans le flanc du corps",
        "feuilles_tenues": f"{n_rigide + 1} a {n_max} si la fente reste rigide (coincement), 1 a {n_max} avec chicane",
        "longueur_utile_mm": round(Lb, 1), "deformation_max_pct": round(eps_b, 2),
        "feuilles_non_tenues_fente_rigide": n_rigide, "largeur_ajoutee_mm": 0.0, "support": False, "retenu": False,
        "pourquoi": f"la languette decoupee ne fait que {Lb:.1f} mm : {eps_b:.2f} % de deformation pour {liasse} mm de "
                    f"liasse ({'au-dessus' if eps_b > EPS_ADM else 'trop pres'} de la limite de {EPS_ADM} %) ; "
                    "impossible sur le medaillon (paroi de 2.2 mm) ; la fente entame le massif qui guide le coulisseau",
    })
    # --- pince a deux machoires souples (chacune prend la moitie de l'ouverture), en saillie du corps
    r2 = pincement(pc, hauteur, liasse, None)
    out.append({
        "principe": "pince a deux machoires souples",
        "feuilles_tenues": f"1 a {n_max}", "deformation_max_pct": round(r2["deformation_pct"] / 2, 2),
        "effort_N": [round(m["effort_1_feuille_N"] / 2, 2), round(m["effort_max_N"] / 2, 2)],
        "largeur_ajoutee_mm": round(2 * pc.t + pc.fond + pc.jeu, 2), "support": False, "retenu": False,
        "pourquoi": "deux ressorts en serie : deformation divisee par 2 (inutile, on est deja sous l'objectif) mais effort "
                    f"de pincement divise par 2 aussi, et {round(pc.t + pc.jeu, 2)} mm de largeur en plus (2e machoire + "
                    "une 2e fente a garder ouverte contre le flanc) ; deux lames libres s'accrochent dans la poche",
    })
    return out


# ====================================================================== verification par elements finis (2D, contraintes planes)
def domaine_ef(pc: ParamsClip, h_pied: float = 0.0):
    """Languette + morceau du corps qui la porte, repere local. -> (polygone, fonction d'encastrement, profil)."""
    pr = profil(pc, h_pied)
    L = pc.L
    if h_pied > 0.5:                                  # paroi du col (2.2 mm), tenue par le plancher et le toit
        u0, u1, v0, v1 = -L - pc.l_pied - 8, -L + 8, -h_pied - 2.2, -h_pied
    else:                                             # massif du flanc
        u0, u1, v0, v1 = -L - pc.l_pied - 6, -L + 9, -6.0, 0.0
    dom = unary_union([pr["languette"], sbox(u0, v0, u1, v1)])
    if pr["vide"] is not None:
        dom = dom.difference(pr["vide"])

    def encastre(u, v):
        return (v <= v0 + 1e-6) | (u <= u0 + 1e-6) | ((u >= u1 - 1e-6) & (v <= v1 + 1e-6))
    return dom, encastre, pr


def calcul_ef(pc: ParamsClip, hauteur: float, FA: float, FB: float, h_pied: float = 0.0, h: float = 0.09,
              E: float = PLA_E, nu: float = PLA_NU) -> dict:
    """Elements finis triangulaires (contraintes planes) du profil REEL de la languette, efforts FA / FB appliques aux
    pointes des bosses. -> ouverture aux bosses, deformation principale maxi a la racine. Sert a verifier (et a
    recaler) le modele de poutre : KT_PENTE, RACINE_T, RACINE_0, RACINE_C."""
    import numpy as np
    import shapely
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve
    from scipy.spatial import Delaunay
    dom, encastre, pr = domaine_ef(pc, h_pied)
    I, _ = _inertie(pc, hauteur)
    b = 12 * I / pc.t ** 3                                         # hauteur equivalente (meme inertie que les marches)
    # --- maillage : bord echantillonne + grille hexagonale interieure, triangulation de Delaunay filtree
    bord = np.vstack([np.asarray(shapely.segmentize(ring, 0.8 * h).coords)[:-1] for ring in [dom.exterior, *dom.interiors]])
    x0, y0, x1, y1 = dom.bounds
    dy = h * math.sqrt(3) / 2
    pts = []
    for k, yk in enumerate(np.arange(y0, y1 + dy, dy)):
        xs = np.arange(x0 + (h / 2 if k % 2 else 0.0), x1 + h, h)
        pts.append(np.column_stack([xs, np.full_like(xs, yk)]))
    pts = np.vstack(pts)
    P = np.vstack([bord, pts[shapely.contains_xy(dom.buffer(-0.6 * h), pts[:, 0], pts[:, 1])]])
    tri = Delaunay(P).simplices
    G = P[tri].mean(axis=1)
    ok = shapely.contains_xy(dom, G[:, 0], G[:, 1])
    tol = dom.buffer(1e-6)
    for a_, b_ in ((0, 1), (1, 2), (2, 0)):
        Mi = (P[tri[:, a_]] + P[tri[:, b_]]) / 2
        ok &= shapely.contains_xy(tol, Mi[:, 0], Mi[:, 1])
    tri = tri[ok]
    x, y = P[:, 0], P[:, 1]

    def aire2(t_):
        return ((x[t_[:, 1]] - x[t_[:, 0]]) * (y[t_[:, 2]] - y[t_[:, 0]])
                - (x[t_[:, 2]] - x[t_[:, 0]]) * (y[t_[:, 1]] - y[t_[:, 0]]))
    inv = aire2(tri) < 0                                           # orientation directe partout
    tri[inv] = tri[inv][:, [0, 2, 1]]
    tri = tri[aire2(tri) > 1e-9]
    A2 = aire2(tri)
    aire = A2 / 2
    ne = len(tri)
    x1_, y1_, x2_, y2_, x3_, y3_ = (x[tri[:, 0]], y[tri[:, 0]], x[tri[:, 1]], y[tri[:, 1]], x[tri[:, 2]], y[tri[:, 2]])
    bb = np.column_stack([y2_ - y3_, y3_ - y1_, y1_ - y2_]) / A2[:, None]
    cc = np.column_stack([x3_ - x2_, x1_ - x3_, x2_ - x1_]) / A2[:, None]
    B = np.zeros((ne, 3, 6))
    B[:, 0, 0::2] = bb
    B[:, 1, 1::2] = cc
    B[:, 2, 0::2] = cc
    B[:, 2, 1::2] = bb
    D = E / (1 - nu ** 2) * np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]])
    Ke = np.einsum("eki,kl,elj->eij", B, D, B) * (aire * b)[:, None, None]
    ddl = np.column_stack([2 * tri[:, 0], 2 * tri[:, 0] + 1, 2 * tri[:, 1], 2 * tri[:, 1] + 1, 2 * tri[:, 2], 2 * tri[:, 2] + 1])
    n = 2 * len(P)
    K = coo_matrix((Ke.ravel(), (np.repeat(ddl, 6, axis=1).ravel(), np.tile(ddl, (1, 6)).ravel())), shape=(n, n)).tocsr()
    F = np.zeros(n)
    hm = pr["h_bosse_corps"]
    utilises = np.zeros(len(P), bool)
    utilises[tri.ravel()] = True
    for (u, rec), f in zip(((0.0, pc.rec_a), (pc.pas, pc.rec_b)), (FA, FB)):
        d2 = (x - u) ** 2 + (y - (hm - rec)) ** 2 + np.where(utilises, 0.0, 1e9)
        proches = np.argsort(d2)[:6]                               # effort reparti sur la pointe de la bosse
        F[2 * proches + 1] += f / len(proches)
    fixe = encastre(x, y) | ~utilises
    libres = np.repeat(~fixe, 2)
    U = np.zeros(n)
    U[libres] = spsolve(K[libres][:, libres].tocsc(), F[libres])
    eps = np.einsum("eij,ej->ei", B, U[ddl])
    em = (eps[:, 0] + eps[:, 1]) / 2
    rr = np.sqrt(((eps[:, 0] - eps[:, 1]) / 2) ** 2 + (eps[:, 2] / 2) ** 2)
    e1 = em + rr                                                   # deformation principale maxi (traction)
    num, den = np.zeros(len(P)), np.zeros(len(P))                  # lissage aux noeuds (moyenne ponderee par l'aire)
    for k in range(3):
        np.add.at(num, tri[:, k], e1 * aire)
        np.add.at(den, tri[:, k], aire)
    e1n = np.where(den > 0, num / np.maximum(den, 1e-12), 0.0)
    zone = (x < -pc.L + 6) & utilises                              # racine (hors points d'application des efforts)
    k_max = int(np.argmax(np.where(zone, e1n, -1)))

    def ouverture(u):
        k = int(np.argmin((x - u) ** 2 + (y - (pc.fond + pc.t / 2)) ** 2 + np.where(utilises, 0, 1e9)))
        return float(U[2 * k + 1])
    M = FA * pc.L + FB * (pc.L + pc.pas)
    eps_nom = 100 * M * (pc.t / 2) / (E * I)
    return {"noeuds": int(utilises.sum()), "elements": int(ne), "aire_maillage_mm2": float(aire.sum()),
            "aire_profil_mm2": float(dom.area), "ouverture_A_mm": ouverture(0.0), "ouverture_B_mm": ouverture(pc.pas),
            "deformation_max_pct": float(100 * e1n[k_max]), "lieu_max": [float(x[k_max]), float(y[k_max])],
            "deformation_nominale_pct": float(eps_nom), "kt": float(100 * e1n[k_max] / eps_nom),
            "_maillage": (P, tri, e1n, U)}


# ====================================================================== indices d'impression
def remarque_impression(clip: Clip) -> str:
    pc = clip.pc
    n = int(round(pc.t / 0.4))
    return (f"Clip à papier : languette de {pc.t} mm = {n} cordons de 0,4 mm, elle doit être faite de périmètres continus. "
            f"Fente de {clip.jeu_mini} mm au plus étroit : aucune bordure (elle la souderait), première couche soignée, "
            "pas de sur-extrusion.")
