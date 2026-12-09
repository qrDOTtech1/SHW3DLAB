"""TURBINE A HELICES : calculs (NEMA 17 -> multiplicateur -> helice carenee).

Modele volontairement simple et HONNETE sur ses incertitudes :
  * puissance absorbee par l'helice : P = Cp * rho * n^3 * D^5 * (1 - (d/D)^5)   (loi des ventilateurs ; Cp statique mesure
    sur petits ventilateurs carenes 5 pales : 0.04 a 0.10 -> defaut 0.06, a recaler sur un essai reel) ;
  * poussee statique par la theorie de la quantite de mouvement : T = (2 rho A P_utile^2)^(1/3), P_utile = FOM * P ;
  * contrainte centrifuge de pale : sigma = rho_PLA * w^2 * (R^2 - r_h^2) / 2.
"""
from __future__ import annotations

import math

RHO_AIR = 1.2
RHO_PLA = 1240.0


def chaine(p: dict) -> dict:
    """Multiplicateur a 3 etages identiques : roue(z_g) sur l'arbre lent -> pignon(z_p) sur l'arbre rapide, trois fois."""
    zg, zp = int(p.get("dents_grande", 38)), int(p.get("dents_petite", 17))
    m = float(p.get("module", 0.8))
    r1 = zg / zp
    rapport = r1 ** 3                                      # 3 etages identiques
    n_m = float(p.get("rpm_moteur", 1010))
    n_h = n_m * rapport
    ent = m * (zg + zp) / 2
    r_tete_g = m * (zg / 2 + 1)
    return {"rapport": rapport, "rpm_helice": n_h, "entraxe": ent, "r_tete_grande": r_tete_g,
            "vitesse_primitive_etage3": 2 * math.pi * (n_m * r1 ** 2 / 60) * (m * zg / 2) / 1000,
            "vitesse_primitive_etage1": 2 * math.pi * (n_m / 60) * (m * zg / 2) / 1000}


def helice(p: dict) -> dict:
    ch = chaine(p)
    D = float(p.get("diametre", 112)) / 1000
    d = float(p.get("moyeu", 56)) / 1000
    n = ch["rpm_helice"] / 60
    w = 2 * math.pi * n
    Cp = float(p.get("cp", 0.06))
    P = Cp * RHO_AIR * n ** 3 * D ** 5 * (1 - (d / D) ** 5)
    # puissance fournie : couple moteur a la vitesse choisie x rendement de 2 etages (engrenages imprimes + roulements)
    T_m = float(p.get("couple_moteur", 0.10))
    eta = float(p.get("rendement_etage", 0.93)) ** 3
    P_dispo = T_m * 2 * math.pi * float(p.get("rpm_moteur", 1010)) / 60 * eta
    # pertes des 2 paliers de l'arbre d'helice (roulements imprimes ~ frottement de palier lisse graisse)
    r_arbre = float(p.get("arbre_helice", 8)) / 2000
    P_paliers = 2 * float(p.get("mu_palier", 0.15)) * float(p.get("charge_palier", 1.5)) * r_arbre * w
    P_dispo -= P_paliers
    A = math.pi / 4 * (D ** 2 - d ** 2)
    fom = 0.55
    T = (2 * RHO_AIR * A * (fom * P) ** 2) ** (1 / 3)
    v_i = math.sqrt(T / (2 * RHO_AIR * A))
    Q = A * v_i
    R, rh = D / 2, d / 2
    sigma = RHO_PLA * w ** 2 * (R ** 2 - rh ** 2) / 2 / 1e6
    return {"D_mm": D * 1000, "n_rpm": ch["rpm_helice"], "v_bout_ms": w * R, "mach_bout": w * R / 343,
            "P_absorbee_W": P, "P_disponible_W": P_dispo, "marge_pct": 100 * (P_dispo - P) / P_dispo,
            "P_pertes_paliers_W": P_paliers, "couple_helice_mNm": 1000 * P / w, "poussee_N": T, "poussee_g": T / 9.81 * 1000,
            "vitesse_jet_ms": v_i * 2, "debit_m3h": Q * 3600, "debit_cfm": Q * 2118.9,
            "contrainte_pale_MPa": sigma, "balourd_admissible_gmm": None}


def diametre_pour_puissance(p: dict, P: float) -> float:
    ch = chaine(p)
    n = ch["rpm_helice"] / 60
    Cp = float(p.get("cp", 0.06))
    d = float(p.get("moyeu", 56)) / 1000
    D = (P / (Cp * RHO_AIR * n ** 3)) ** 0.2
    for _ in range(20):                                   # correction du terme de moyeu
        D = (P / (Cp * RHO_AIR * n ** 3 * (1 - (d / D) ** 5))) ** 0.2
    return D * 1000


if __name__ == "__main__":
    base = {}
    ch = chaine(base)
    print("CHAINE : rapport %.2f, helice %.0f tr/min, entraxe %.2f mm, v primitive etage1 %.1f m/s etage3 %.1f m/s" % (
        ch["rapport"], ch["rpm_helice"], ch["entraxe"], ch["vitesse_primitive_etage1"], ch["vitesse_primitive_etage3"]))
    for cp in (0.04, 0.06, 0.10):
        print(f"\nCp = {cp}  (couple moteur 0.15 N.m a 1000 tr/min, 2 etages 0.93)")
        print("  D(mm)  P_abs(W) marge(%)  poussee(g) debit(m3/h) bout(m/s) sigma(MPa)")
        for D in (96, 104, 112, 120, 128):
            r = helice({"cp": cp, "diametre": D})
            print(f"  {D:5d} {r['P_absorbee_W']:8.1f} {r['marge_pct']:8.0f} {r['poussee_g']:10.0f} {r['debit_m3h']:11.0f} {r['v_bout_ms']:9.0f} {r['contrainte_pale_MPa']:9.1f}")
    for T_m in (0.10, 0.15, 0.20):
        P = T_m * 2 * math.pi * 1000 / 60 * 0.93 ** 3
        print(f"\nCouple moteur {T_m} N.m -> P utile {P:.1f} W ; avec 40 % de marge ({0.6 * P:.1f} W) : "
              + ", ".join(f"Cp {cp}: D = {diametre_pour_puissance({'cp': cp}, 0.6 * P):.0f} mm" for cp in (0.04, 0.06, 0.10)))
    # compromis : meme puissance, helice plus lente et plus grande = beaucoup plus d'air
    P = 0.6 * 0.15 * 2 * math.pi * 1000 / 60 * 0.93 ** 3
    print("\nA puissance fixe (%.1f W) : plus l'helice est lente et grande, plus elle souffle (disque plus large)." % P)
    for rpm in (4000, 6000, 8000, 10000, 12000):
        n = rpm / 60
        D = (P / (0.06 * RHO_AIR * n ** 3)) ** 0.2
        A = math.pi / 4 * D ** 2
        T = (2 * RHO_AIR * A * (0.55 * P) ** 2) ** (1 / 3)
        Q = A * math.sqrt(T / (2 * RHO_AIR * A))
        print(f"  {rpm:6d} tr/min -> D = {D * 1000:5.0f} mm, poussee {T / 9.81 * 1000:4.0f} g, debit {Q * 3600:4.0f} m3/h, bout {math.pi * D * n:4.0f} m/s")


# ====================================================================== CALCUL PALE PAR PALE (BEM statique)
def beta_r(r_mm: float, n_rpm: float, v_ax: float, incid_deg: float) -> float:
    """Calage de la pale (rad, depuis le plan de rotation) au rayon r : angle d'ecoulement + incidence de conception."""
    return math.atan2(v_ax * 1000.0, 2 * math.pi * n_rpm / 60 * r_mm) + math.radians(incid_deg)


_POL = None
MU_AIR = 1.8e-5


def _charger_polaires():
    global _POL
    if _POL is None:
        import json
        from pathlib import Path
        f = Path(__file__).with_name("polaires.json")
        try:
            d = json.loads(f.read_text(encoding="utf8"))
            import numpy as np
            _POL = {"al": np.array(d["alphas"]), "t": np.array(d["epaisseurs"]), "lre": np.log(np.array(d["reynolds"])),
                    "cl": np.array(d["cl"]), "cd": np.array(d["cd"])}
        except Exception:
            _POL = False
    return _POL


def epaisseur_relative(c_mm: float, mini_mm: float = 1.6) -> float:
    """Epaisseur relative des sections de pale : 9 % ou, si la corde est courte, l'epaisseur minimale imprimable (1.6 mm)."""
    return max(0.09, mini_mm / c_mm)


def _cl_cd(alpha: float, re: float = 7e4, t: float = 0.10):
    """CL / CD du profil (NACA 5 % de cambrure, 40 %) : polaires NeuralFoil interpolees (incidence, Reynolds, epaisseur) ;
    au-dela de la table (|alpha| grand) : plaque plane. Repli sur un modele simple si polaires.json est absent."""
    pol = _charger_polaires()
    if not pol:
        a0 = math.radians(-4.5)
        cl = 1.25 * math.tanh(5.0 * (alpha - a0) / 1.25)
        cd = 0.020 + 0.020 * cl * cl + (1.1 * math.sin(alpha) ** 2 if abs(alpha) > math.radians(14) else 0.0)
        return cl, cd
    import numpy as np
    a = math.degrees(alpha)
    al = pol["al"]
    if a < al[0] or a > al[-1]:
        return math.sin(2 * alpha), 0.02 + 1.2 * math.sin(alpha) ** 2
    lre = math.log(min(max(re, 2e4), 2e5))
    tt = min(max(t, pol["t"][0]), pol["t"][-1])
    # interpolation bilineaire en (epaisseur, log Re), lineaire en incidence
    it = int(np.clip(np.searchsorted(pol["t"], tt) - 1, 0, len(pol["t"]) - 2))
    ir = int(np.clip(np.searchsorted(pol["lre"], lre) - 1, 0, len(pol["lre"]) - 2))
    ft = (tt - pol["t"][it]) / (pol["t"][it + 1] - pol["t"][it])
    fr = (lre - pol["lre"][ir]) / (pol["lre"][ir + 1] - pol["lre"][ir])
    out = []
    for tab in (pol["cl"], pol["cd"]):
        v = 0.0
        for di, wi in ((0, 1 - ft), (1, ft)):
            for dj, wj in ((0, 1 - fr), (1, fr)):
                v += wi * wj * float(np.interp(a, al, tab[it + di][ir + dj]))
        out.append(v)
    return out[0], out[1]


def bem(D_mm, r0_mm, N, c_racine_mm, c_bout_mm, incid_deg, n_rpm, v_ax, nst=36) -> dict:
    """Poussee, puissance et debit statiques d'une helice (theorie pale-element / quantite de mouvement, perte en bout de Prandtl),
    avec les polaires NeuralFoil du profil reel. Swirl et pertes de moyeu negliges ; precision attendue +-15 % (a recaler par un essai)."""
    rho = RHO_AIR
    w = 2 * math.pi * n_rpm / 60
    R = D_mm / 2000.0
    r0 = r0_mm / 1000.0
    T = P = Q = 0.0
    dr = (R - r0) / nst
    for i in range(nst):
        r = r0 + (i + 0.5) * dr
        k = (i + 0.5) / nst
        c = (c_racine_mm + (c_bout_mm - c_racine_mm) * k) / 1000.0
        beta = beta_r(r * 1000, n_rpm, v_ax, incid_deg)

        t_loc = epaisseur_relative(c * 1000)

        def blade(Va):
            phi = math.atan2(Va, w * r)
            W2 = Va * Va + (w * r) ** 2
            cl, cd = _cl_cd(beta - phi, RHO_AIR * math.sqrt(W2) * c / MU_AIR, t_loc)
            return phi, W2, cl, cd

        def residu(Va):
            phi, W2, cl, cd = blade(Va)
            sp = max(math.sin(phi), 1e-3)
            F = max(0.05, 2 / math.pi * math.acos(min(1.0, math.exp(-N / 2 * (R - r) / (r * sp)))))
            return 0.5 * rho * W2 * c * N * (cl * math.cos(phi) - cd * math.sin(phi)) - 4 * math.pi * rho * r * Va * Va * F
        lo, hi = 0.0, 40.0
        for _ in range(40):
            mid = (lo + hi) / 2
            if residu(mid) > 0:
                lo = mid
            else:
                hi = mid
        Va = (lo + hi) / 2
        phi, W2, cl, cd = blade(Va)
        T += 0.5 * rho * W2 * c * N * (cl * math.cos(phi) - cd * math.sin(phi)) * dr
        P += w * r * 0.5 * rho * W2 * c * N * (cl * math.sin(phi) + cd * math.cos(phi)) * dr
        Q += Va * 2 * math.pi * r * dr
    A = math.pi * (R * R - r0 * r0)
    fom = (T ** 1.5 / math.sqrt(2 * rho * A)) / P if P > 0 else 0.0
    n = n_rpm / 60
    return {"poussee_N": T, "poussee_g": T / 9.81 * 1000, "puissance_W": P, "debit_m3h": Q * 3600, "fom": fom,
            "cp": P / (rho * n ** 3 * (2 * R) ** 5), "couple_mNm": 1000 * P / w}


def bem_optimal(D_mm, r0_mm, N, c_racine_mm, c_bout_mm, alpha_deg, n_rpm, nst=36) -> dict:
    """Comme bem(), mais le CALAGE de chaque section est calcule pour qu'elle travaille a l'incidence alpha_deg
    (vrillage optimal : toutes les sections au meilleur de leur finesse). Renvoie aussi les stations (r_mm, calage_rad)."""
    rho = RHO_AIR
    w = 2 * math.pi * n_rpm / 60
    R = D_mm / 2000.0
    r0 = r0_mm / 1000.0
    al = math.radians(alpha_deg)
    T = P = Q = 0.0
    dr = (R - r0) / nst
    stations = []
    for i in range(nst):
        r = r0 + (i + 0.5) * dr
        k = (i + 0.5) / nst
        c = (c_racine_mm + (c_bout_mm - c_racine_mm) * k) / 1000.0
        t_loc = epaisseur_relative(c * 1000)

        def etat(Va):
            phi = math.atan2(Va, w * r)
            W2 = Va * Va + (w * r) ** 2
            cl, cd = _cl_cd(al, RHO_AIR * math.sqrt(W2) * c / MU_AIR, t_loc)
            return phi, W2, cl, cd

        def residu(Va):
            phi, W2, cl, cd = etat(Va)
            sp = max(math.sin(phi), 1e-3)
            F = max(0.05, 2 / math.pi * math.acos(min(1.0, math.exp(-N / 2 * (R - r) / (r * sp)))))
            return 0.5 * rho * W2 * c * N * (cl * math.cos(phi) - cd * math.sin(phi)) - 4 * math.pi * rho * r * Va * Va * F
        lo, hi = 0.0, 40.0
        for _ in range(40):
            mid = (lo + hi) / 2
            if residu(mid) > 0:
                lo = mid
            else:
                hi = mid
        Va = (lo + hi) / 2
        phi, W2, cl, cd = etat(Va)
        T += 0.5 * rho * W2 * c * N * (cl * math.cos(phi) - cd * math.sin(phi)) * dr
        P += w * r * 0.5 * rho * W2 * c * N * (cl * math.sin(phi) + cd * math.cos(phi)) * dr
        Q += Va * 2 * math.pi * r * dr
        stations.append((r * 1000, phi + al))
    A = math.pi * (R * R - r0 * r0)
    fom = (T ** 1.5 / math.sqrt(2 * rho * A)) / P if P > 0 else 0.0
    n = n_rpm / 60
    return {"poussee_N": T, "poussee_g": T / 9.81 * 1000, "puissance_W": P, "debit_m3h": Q * 3600, "fom": fom,
            "cp": P / (rho * n ** 3 * (2 * R) ** 5), "couple_mNm": 1000 * P / w, "stations": stations}
