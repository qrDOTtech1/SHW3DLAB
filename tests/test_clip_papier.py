"""Clip a papier des porte-jetons : preuves par le calcul et sur la geometrie reelle (aucune imprimante, aucune
donnee reelle touchee : l'API tourne sur une COPIE du dossier data).

    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_clip_papier.py            tout (~6 min)
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_clip_papier.py calcul     mecanique + elements finis
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_clip_papier.py pieces     geometrie 3D des produits
    ..\\DAVINBOT-V2\\.venv\\Scripts\\python.exe tests/test_clip_papier.py api        generation complete par l'API
"""
import os
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

import numpy as np  # noqa: E402

RES = []
TAILLES = (23.25, 24.25, 25.75)
LIASSES = (0.5, 0.9, 1.3)
PLATEAU = 195.0
# volumes des corps SANS clip, releves avant l'ajout de l'option (mm3) : la generation sans clip ne doit pas bouger
VOLUMES_SANS_CLIP = {("pj", 23.25): 4036.3316, ("pj", 24.25): 4253.1706, ("pj", 25.75): 4584.9897,
                     ("pj_nom", 23.25): 9565.2062, ("pj_nom", 24.25): 9983.3753, ("pj_nom", 25.75): 10617.1895,
                     ("pcj", 23.25): 5942.5304, ("pcj", 24.25): 6045.5308, ("pcj", 25.75): 6206.4474}


def check(nom, cond, detail=""):
    RES.append((nom, bool(cond), detail))
    print(("OK   " if cond else "ECHEC") + f" {nom} {detail}", flush=True)


# ====================================================================== 1. calcul : mecanique + elements finis
def test_calcul():
    from atelier.produits import clip_papier as cp
    E = 5.25
    # --- choix du principe
    etude = cp.etude_principes(0.9, E)
    check("etude : 3 principes chiffres, 1 retenu", len(etude) == 3 and sum(e["retenu"] for e in etude) == 1,
          " | ".join(f"{e['principe'][:28]}: {e['deformation_max_pct']} %" for e in etude))
    check("etude : la fente en biais depasse la limite", etude[1]["deformation_max_pct"] > cp.EPS_ADM,
          f"{etude[1]['deformation_max_pct']} % sur {etude[1]['longueur_utile_mm']} mm")
    for liasse in LIASSES:
        for h_pied in (0.0, 5.6, 6.85):
            pc = cp.concevoir(liasse, E, h_pied)
            pr = cp.profil(pc, h_pied)
            m = cp.mecanique(pc, E, h_pied)
            tag = f"liasse {liasse} pied {h_pied} (t={pc.t})"
            check(f"{tag} : profil valide d'un seul tenant", pr["languette"].is_valid and pr["languette"].geom_type == "Polygon")
            j = cp.jeu_mini(pr, pc)
            check(f"{tag} : jeu mini imprimable", j >= cp.JEU_IMPRIMABLE + 0.05, f"{j:.3f} mm >= {cp.JEU_IMPRIMABLE + 0.05}")
            check(f"{tag} : recouvrement reel (chicane)", pc.rec_a > 0.2 and pc.rec_b >= pc.rec_a and pr["h_bosse_corps"] - pc.rec_b >= pc.jeu - 1e-9)
            check(f"{tag} : fente assez large pour la liasse", pc.fond >= liasse + 0.15, f"{pc.fond} mm")
            # toute la plage de papier, feuille par feuille
            n_max = max(1, int(liasse / cp.FEUILLE + 1e-6))
            defs, efforts = [], []
            for n in range(1, n_max + 1):
                r = cp.pincement(pc, E, n * cp.FEUILLE, n, h_pied)
                defs.append(r["deformation_pct"]); efforts.append(r["effort_N"])
            rig = cp.pincement(pc, E, liasse, None, h_pied)
            check(f"{tag} : deformation sous la limite sur 1..{n_max} feuilles", max(defs + [rig["deformation_pct"]]) <= cp.EPS_ADM,
                  f"max {max(defs):.2f} % ; liasse rigide {rig['deformation_pct']:.2f} % ; limite {cp.EPS_ADM} %")
            check(f"{tag} : deformation sous l'objectif d'usage repete", rig["deformation_pct"] <= cp.EPS_CIBLE, f"{rig['deformation_pct']:.2f} %")
            check(f"{tag} : liasse double sans casse", m["deformation_liasse_double_pct"] <= 2.0, f"{m['deformation_liasse_double_pct']} %")
            fa = m["fatigue"]
            check(f"{tag} : fatigue, sous 60 % de la limite a chaque manoeuvre", rig["deformation_pct"] <= cp.EPS_REPETE and fa["marge"] >= 1.2
                  and abs(cp.EPS_REPETE - 0.6 * cp.EPS_ADM) < 1e-9, f"{rig['deformation_pct']:.2f} % <= {cp.EPS_REPETE:.2f} %, marge x{fa['marge']}, {fa['cycles_vises']} manoeuvres visees")
            check(f"{tag} : l'effort croit avec l'epaisseur", all(b > a for a, b in zip(efforts, efforts[1:])),
                  f"{efforts[0]:.2f} -> {efforts[-1]:.2f} N")
            check(f"{tag} : pince des 1 feuille", efforts[0] > 0.1 and m["tenue_1_feuille_x_poids_A5"] >= 5,
                  f"{efforts[0]:.2f} N, tenue {m['tenue_1_feuille_N']} N = {m['tenue_1_feuille_x_poids_A5']} x une feuille A5")
            check(f"{tag} : effort maxi raisonnable", rig["effort_N"] <= cp.F_MAX + 0.4, f"{rig['effort_N']:.2f} N")
            mou, raide = (cp.pincement(pc, E, cp.FEUILLE, 1, h_pied, E_papier=e)["tenue_N"] for e in cp.PAPIER_E_PLAGE)
            check(f"{tag} : tient 1 feuille meme avec un papier mou", mou / cp.POIDS_A5_N >= 5, f"{mou:.2f} a {raide:.2f} N")
    # --- le modele de poutre contre les elements finis du profil reel
    for liasse in LIASSES:
        for h_pied in (0.0, 5.6):
            pc = cp.concevoir(liasse, E, h_pied)
            rig = cp.pincement(pc, E, liasse, None, h_pied)
            ef = cp.calcul_ef(pc, E, rig["FA"], rig["FB"], h_pied, h=0.08)
            tag = f"EF liasse {liasse} pied {h_pied} (t={pc.t}, {ef['noeuds']} noeuds)"
            check(f"{tag} : maillage fidele", abs(ef["aire_maillage_mm2"] / ef["aire_profil_mm2"] - 1) < 2e-3)
            ro = ef["ouverture_A_mm"] / rig["ouverture_A_mm"] if rig["FA"] > 0 else ef["ouverture_B_mm"] / rig["ouverture_B_mm"]
            check(f"{tag} : ouverture poutre = EF a 7 % pres", abs(ro - 1) < 0.07, f"EF / poutre = {ro:.3f}")
            check(f"{tag} : la deformation annoncee majore l'EF", ef["deformation_max_pct"] <= rig["deformation_pct"] * 1.02,
                  f"EF {ef['deformation_max_pct']:.3f} % <= modele {rig['deformation_pct']:.3f} % (Kt EF {ef['kt']:.3f}, modele {cp.kt_racine(pc, h_pied):.3f})")
            check(f"{tag} : EF sous la limite", ef["deformation_max_pct"] <= cp.EPS_ADM, f"{ef['deformation_max_pct']:.3f} %")
            check(f"{tag} : maxi au conge de racine (pas d'angle vif ailleurs)", ef["lieu_max"][0] < -pc.L + 2.5 and ef["lieu_max"][1] > pc.fond - cp.conge_racine(pc, h_pied) - 0.2,
                  str([round(v, 2) for v in ef["lieu_max"]]))
    # --- un clip trop court doit etre refuse par les controles (le garde-fou marche)
    court = cp.Clip(replace(cp.ParamsClip(), L=9.0, t=2.0), E, -14.1)
    check("controle : une languette de 9 mm est refusee", not court.rapport()["ok"], f"{court.meca['deformation_max_pct']} %")
    limite = cp.Clip(replace(cp.ParamsClip(), L=16.0), E, -14.1)       # sous la limite unique, au-dessus de la limite repetee
    rl = limite.rapport()
    check("controle : une languette de 16 mm passe en manoeuvre unique mais est refusee en fatigue",
          rl["controles"]["deformation_sous_limite"] and not rl["controles"]["fatigue_usage_repete"] and not rl["ok"],
          f"{limite.meca['deformation_max_pct']} % (limite {cp.EPS_ADM} %, usage repete {cp.EPS_REPETE:.2f} %)")
    serre = cp.Clip(replace(cp.ParamsClip(), jeu=0.2, fond=0.85), E, -14.1)
    check("controle : un jeu de 0.2 mm est refuse", not serre.rapport()["ok"], f"jeu {serre.jeu_mini}")


# ====================================================================== 2. geometrie 3D des produits
def _maillage(solide):
    from atelier.noyau.objets import _mesh
    m = _mesh(solide)
    m.merge_vertices()
    return m


def _coupe(m, z):
    """Polygones shapely de la coupe du maillage a la hauteur z, dans le repere du produit."""
    from shapely import affinity
    sec = m.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    p2, T = sec.to_2D()
    return [affinity.affine_transform(p, [T[0, 0], T[0, 1], T[1, 0], T[1, 1], T[0, 3], T[1, 3]]) for p in p2.polygons_full]


def _produit(nom, d, clip, liasse=0.9, texte="Steven"):
    from atelier.produits.porte_jeton import porte_jeton, Jeton, Params
    from atelier.produits.porte_cle_jeton import porte_cle_jeton
    p = Params(clip=clip, clip_liasse=liasse)
    if nom == "pj":
        return porte_jeton(Jeton(d=d), p)
    if nom == "pj_nom":
        return porte_jeton(Jeton(d=d), replace(p, texte=texte, police="pacifico"))
    return porte_cle_jeton(texte, "pacifico", Jeton(d=d), p)


def test_pieces(rapide=False):
    from shapely.geometry import box as sbox
    from shapely.ops import unary_union
    from atelier.produits import clip_papier as cp
    from atelier.produits.sim_jeton import simuler, simuler_clip
    from atelier.impression.indices import VOCABULAIRE
    cas = [(n, d, 0.9) for d in TAILLES for n in ("pj", "pj_nom", "pcj")]
    cas += [("pj", 23.25, 0.5), ("pj", 23.25, 1.3), ("pcj", 23.25, 0.5), ("pcj", 23.25, 1.3)]
    if rapide:
        cas = [("pj", 23.25, 0.9), ("pcj", 25.75, 0.9)]
    for nom, d, liasse in cas:
        tag = f"{nom} d{d} liasse {liasse}"
        pcs0, g0, rep0 = _produit(nom, d, False)
        v0 = pcs0["corps"].val().Volume()
        check(f"{tag} : SANS clip inchange (volume du corps)", abs(v0 - VOLUMES_SANS_CLIP[(nom, d)]) < 0.01,
              f"{v0:.4f} mm3, reference {VOLUMES_SANS_CLIP[(nom, d)]}")
        check(f"{tag} : SANS clip, aucun clip dans le rapport", "clip" not in rep0 and g0["clip"] is None and rep0["ok"])
        pcs, g, rep = _produit(nom, d, True, liasse)
        cl, c = g["clip"], pcs["corps"]
        E = g["E"]
        check(f"{tag} : rapport conforme", rep["ok"] and rep["clip"]["ok"], str({k: v for k, v in rep["clip"]["controles"].items() if not v}))
        inf = rep["clip"]["clipsage_jeton"]
        check(f"{tag} : le clip supporte le passage du jeton et ne change pas son clipsage",
              inf["deformation_jeton_qui_passe_pct"] <= cp.EPS_ADM and inf["part_de_l_interference_pct"] <= 10 and rep["clip"]["controles"]["pince_sur_paroi_pleine"],
              f"liasse pleine + paroi ecartee de {inf['interference_clipsage_mm']} mm : {inf['deformation_jeton_qui_passe_pct']} % ; "
              f"fleche de la paroi sous le clip {inf['fleche_paroi_mm']} mm = {inf['part_de_l_interference_pct']} % de l'interference")
        sols = [s for s in c.val().Solids() if s.Volume() > 1]
        check(f"{tag} : corps d'un seul tenant (solide valide)", len(sols) == 1 and c.val().isValid() and rep["corps_monobloc"])
        m = _maillage(c)
        check(f"{tag} : maillage etanche, 1 morceau", m.is_watertight and m.is_winding_consistent and len(m.split(only_watertight=False)) == 1,
              f"{len(m.faces)} faces, volume {m.volume:.1f} mm3")
        ext = m.extents
        check(f"{tag} : tient sur le plateau, pose a plat", ext[0] < PLATEAU and ext[1] < PLATEAU and abs(m.bounds[0][2]) < 0.02 and abs(m.bounds[1][2] - E) < 0.02,
              f"{ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.2f} mm")
        check(f"{tag} : autres pieces inchangees", all(abs(pcs[k].val().Volume() - pcs0[k].val().Volume()) < 1e-6 for k in pcs0 if k != "corps"))
        dv = c.val().Volume() - v0
        check(f"{tag} : le clip ajoute moins de 0.8 g de PLA", 100 < dv < 0.8 * 1000 / 1.24, f"+{dv:.0f} mm3 = +{dv * 1.24 / 1000:.2f} g de PLA")
        # --- coupes de la piece reelle : la fente est ouverte, le jeu mesure est imprimable
        x_coupe = cl.pc.x_a - cl.pc.L + cp.conge_racine(cl.pc, cl.h_pied) + 0.8
        jeux = {}
        for z in (0.15, E / 2, E - 0.12):
            polys = _coupe(m, z)
            if abs(z - E / 2) < 1e-6:
                check(f"{tag} : coupe a mi-hauteur = 1 contour", len(polys) == 1)
            tout = unary_union(polys)
            droite = tout.intersection(sbox(x_coupe, -200, 200, cl.y_flanc + 3))
            parts = sorted(getattr(droite, "geoms", [droite]), key=lambda q: q.centroid.y)
            parts = [q for q in parts if q.area > 0.05]
            lang = parts[0]
            reste = unary_union(parts[1:])
            jeux[round(z, 2)] = round(lang.distance(reste), 3)
            if abs(z - E / 2) < 1e-6:
                check(f"{tag} : languette libre sur toute sa longueur", len(parts) >= 2 and lang.bounds[0] <= x_coupe + 0.01 and lang.bounds[2] > cl.pc.x_a + 7,
                      f"x {lang.bounds[0]:.1f} -> {lang.bounds[2]:.1f} mm")
                check(f"{tag} : la languette ne depasse pas l'embouchure", lang.bounds[2] <= g["R"] + 1.3, f"bec a x = {lang.bounds[2]:.2f}, corps jusqu'a {tout.bounds[2]:.2f}")
                trous = [h for p in polys for h in p.interiors]
                anneau = min(trous, key=lambda h: abs(h.length - np.pi * g["params"].anneau_d))
                from shapely.geometry import Polygon
                da = Polygon(anneau).centroid.distance(cl.plein)
                check(f"{tag} : loin de l'anneau", da > 10, f"{da:.1f} mm entre le trou de l'anneau et le clip")
        m0 = _maillage(pcs0["corps"])
        ilots = {z: (len(_coupe(m0, z)), len(_coupe(m, z))) for z in (0.15, E - 0.4, E - 0.12)}
        check(f"{tag} : aucun ilot ni rainure ajoute par le clip (1re couche, marches du haut)", all(a_ == b_ for a_, b_ in ilots.values()),
              "contours sans / avec clip : " + str({round(z, 2): v for z, v in ilots.items()}))
        check(f"{tag} : jeu mini mesure sur la piece (1re couche / mi-hauteur / sommet)",
              min(jeux.values()) >= cp.JEU_IMPRIMABLE + 0.05 and abs(jeux[round(E / 2, 2)] - cl.jeu_mini) < 0.02, str(jeux))
        # --- aucun surplomb sans appui, mesure sur le CORPS FINI autour du clip : hors plateau, la seule face qui regarde
        #     vers le bas est la marche de la 1re couche, et elle ne deborde de son appui que du retrait de cette couche
        import shapely
        from shapely.geometry import Point
        zone = cl.plein.buffer(0.35).difference(cl.contour.buffer(-0.7))
        ctr = m.triangles_center
        bas = (m.face_normals[:, 2] < -0.5) & (ctr[:, 2] > 0.02) & shapely.contains_xy(zone, ctr[:, 0], ctr[:, 1])
        # faces vers le bas qui existent DEJA sur le corps sans clip (marches du porte-jeton d'origine) : pas causees par le clip
        c0 = m0.triangles_center
        b0 = (m0.face_normals[:, 2] < -0.5) & (c0[:, 2] > 0.02) & shapely.contains_xy(zone, c0[:, 0], c0[:, 1])
        z_origine = set(np.round(c0[b0][:, 2], 4).tolist())
        bas &= ~np.isin(np.round(ctr[:, 2], 4), list(z_origine - {round(float(z1c_), 4) for z1c_ in [cl.couches()[0][1]]}))
        zs = ctr[bas][:, 2]
        if os.environ.get("SHW_DIAG"): print("   diag z des faces vers le bas :", sorted(set(np.round(zs, 4).tolist())))
        z0c, z1c, rc0, rb0 = cl.couches()[0]
        appui = unary_union([cl.profil_couche(rc0, rb0), cl.contour.buffer(-rb0, join_style=1) if rb0 else cl.contour])
        dmax = max((appui.distance(Point(x, y)) for x, y, _ in m.triangles[bas].reshape(-1, 3)), default=0.0)
        lim = max(rc0, rb0) * 2 ** 0.5 + 0.01
        check(f"{tag} : aucun surplomb sans appui", bas.sum() > 0 and np.allclose(zs, z1c, atol=1e-6) and dmax <= lim,
              f"seul porte-a-faux : marche de 1re couche a z = {z1c}, {dmax:.2f} mm au plus hors de son appui (limite {lim:.2f}), {int(bas.sum())} faces")
        hautes = [(a, b) for (a0, b0, r0, q0), (a, b, r1, q1) in zip(cl.couches(), cl.couches()[1:])
                  if a > z1c and unary_union([cl.profil_couche(r1, q1)]).difference(unary_union([cl.profil_couche(r0, q0), cl.contour.buffer(-q0, join_style=1) if q0 else cl.contour]).buffer(1e-6)).area > 1e-4]
        check(f"{tag} : au-dessus, chaque couche du clip repose sur celle du dessous", not hautes, str(hautes))
        ms = _maillage(cl.solide())
        check(f"{tag} : parois du clip verticales (extrusion pure)", float(np.abs(ms.face_normals[np.abs(ms.face_normals[:, 2]) < 0.99][:, 2]).max()) < 1e-6)
        # --- le jeton, le coulisseau et le bouton passent
        if liasse == 0.9:
            s0, s1 = simuler(pcs0, g0), simuler(pcs, g)
            ecart = max(abs(a[1] - b[1]) for a, b in zip(s0, s1))
            check(f"{tag} : course et clipsage du jeton identiques avec / sans clip", len(s0) == len(s1) and ecart < 1e-3,
                  f"ecart maxi {ecart:.5f} mm3 sur {len(s0)} positions")
        sc = simuler_clip(pcs, g)
        check(f"{tag} : aucune collision clip / liasse avec jeton, coulisseau, bouton", sc["libre"],
              f"garde {sc['garde_mini_mm']} mm sur {sc['course_simulee_mm']} mm de course")
        # --- indices d'impression
        imp = rep["impression"]
        check(f"{tag} : indices d'impression au vocabulaire commun", set(imp) <= set(VOCABULAIRE) and imp["bordure_mm"] == 0 and imp["supports"] is False
              and imp["orientation"] == "a_plat" and "Clip" in imp["remarques"] and "Clip" not in rep0["impression"]["remarques"])
    # --- robustesse : prenoms courts / a jambage, repetabilite
    if not rapide:
        for texte in ("Al", "Guy", "Jean-Baptiste"):
            pcs, g, rep = _produit("pcj", 23.25, True, 0.9, texte)
            m = _maillage(pcs["corps"])
            check(f"pcj '{texte}' : conforme, etanche, 1 morceau", rep["ok"] and m.is_watertight and len(m.split(only_watertight=False)) == 1,
                  f"{rep['dimensions_mm']}")
        a = _produit("pj", 23.25, True)[0]["corps"].val().Volume()
        b = _produit("pj", 23.25, True)[0]["corps"].val().Volume()
        check("generation repetable", abs(a - b) < 1e-9)


# ====================================================================== 3. generation complete par l'API (copie des donnees)
def test_api():
    import trimesh
    tmp = Path(tempfile.mkdtemp(prefix="shw_clip_"))
    if (ICI / "data" / "atelier.json").exists():
        shutil.copy(ICI / "data" / "atelier.json", tmp / "atelier.json")
    reel = (ICI / "data" / "atelier.json").read_bytes() if (ICI / "data" / "atelier.json").exists() else None
    os.environ["SHW_DATA"] = str(tmp)                  # jamais les vraies donnees
    os.environ["SHW_SYNCHRO"] = "0"
    jobs = []
    try:
        from fastapi.testclient import TestClient
        import server.app as sa
        check("API : l'instance de test n'utilise pas data/", Path(sa.DATA).resolve() == tmp.resolve(), str(sa.DATA))
        c = TestClient(sa.app)

        def generer(cmd, t_max=900):
            jid = c.post("/api/generer", json=cmd).json()["job"]
            jobs.append(jid)
            t0 = time.time()
            while time.time() - t0 < t_max:
                j = c.get(f"/api/job/{jid}").json()
                if j["etat"] in ("termine", "erreur"):
                    return j
                time.sleep(0.5)
            return {"etat": "timeout", "log": []}

        def corps_ok(j, k=0):
            f = sa.JOBS_DIR / j["resultat"]["job"] / j["resultat"]["pieces"][k]["base"]
            m = trimesh.load(f, force="mesh")
            m.merge_vertices()
            return m.is_watertight and len(m.split(only_watertight=False)) == 1, m

        base = {"produit": "porte_jeton", "quantite": 1, "noms": ["x"]}
        # --- sans clip : la commande d'avant marche comme avant
        j0 = generer(base)
        r0 = j0.get("resultat", {})
        check("API porte-jeton sans clip", j0["etat"] == "termine" and r0["tous_ok"] and "clip" not in r0["rapport"], j0["etat"])
        ok0, m0 = corps_ok(j0)
        check("API sans clip : volume du corps inchange", ok0 and abs(m0.volume - VOLUMES_SANS_CLIP[("pj", 23.25)]) < 2.0,
              f"{m0.volume:.1f} mm3 (maillage) pour {VOLUMES_SANS_CLIP[('pj', 23.25)]} (solide)")
        stable = [x for x, v in r0["simulation"] if v == 0 and x > 1]
        check("API sans clip : position sortie stable", any(5 <= x <= 6.5 for x in stable), str(stable))
        # --- avec clip, jeton non personnalise
        j1 = generer({**base, "clip_papier": True})
        r1 = j1.get("resultat", {})
        ok = j1["etat"] == "termine" and r1["tous_ok"]
        check("API porte-jeton avec clip", ok, j1["etat"] + " " + str(j1["log"][-1:] if not ok else ""))
        if ok:
            cl = r1["rapport"]["clip"]
            ok1, m1 = corps_ok(j1)
            check("API clip : corps etanche d'un seul tenant, plus gros que sans clip", ok1 and m1.volume > m0.volume + 100, f"+{m1.volume - m0.volume:.0f} mm3")
            check("API clip : controles tous verts, collisions comprises", cl["ok"] and cl["collisions"]["libre"] and cl["controles"]["jeton_libre"],
                  str(cl["controles"]))
            check("API clip : simulation du jeton identique", r1["simulation"] == r0["simulation"])
            check("API clip : indices d'impression dans le resultat", r1["impression"]["bordure_mm"] == 0 and "Clip" in r1["impression"]["remarques"]
                  and r1["pieces"][0]["controles"]["impression"] == r1["impression"])
            check("API clip : tient sur un plateau", r1["tient"] and len(r1["plateaux"]) >= 1, str([(p["id"], p["emprise"]) for p in r1["plateaux"]]))
            check("API clip : le plateau du corps contient le clip", any(abs(e["ext"][1] - (28.2 + cl["depassement_flanc_mm"])) < 0.3 or abs(e["ext"][0] - (28.2 + cl["depassement_flanc_mm"])) < 0.3
                                                                       for e in __import__("json").loads((sa.JOBS_DIR / r1["job"] / "elements.json").read_text()) if e["type"] == "corps"))
        # --- avec clip + personnalisation (prenom + jeton imprime a l'initiale), les 2 autres tailles
        j2 = generer({"produit": "porte_jeton", "noms": ["Steven", "Léa"], "polices": ["pacifico", "bungee"], "police": "arial_black",
                      "jeton_d": 24.25, "jeton_motif": "initiale", "clip_papier": True, "clip_liasse": 0.5})
        r2 = j2.get("resultat", {})
        ok = j2["etat"] == "termine" and r2["tous_ok"]
        check("API porte-jeton prenom + jeton a l'initiale + clip (d 24.25, liasse 0.5)", ok, j2["etat"] + " " + str(j2["log"][-1:] if not ok else ""))
        if ok:
            check("API perso : un clip par piece, jeton imprime present", all(p["controles"]["clip"]["ok"] and p["jeton"] and p["prenom"] for p in r2["pieces"])
                  and r2["rapport"]["clip"]["liasse_visee_mm"] == 0.5 and all(corps_ok(j2, k)[0] for k in range(2)))
        j3 = generer({"produit": "porte_cle_jeton", "noms": ["Steven"], "polices": ["pacifico"], "jeton_d": 25.75,
                      "jeton_motif": "qr", "jeton_texte": "https://shw.fr", "clip_papier": True, "clip_liasse": 1.3})
        r3 = j3.get("resultat", {})
        ok = j3["etat"] == "termine" and r3["tous_ok"]
        check("API porte-cle prenom + jeton QR + clip (d 25.75, liasse 1.3)", ok, j3["etat"] + " " + str(j3["log"][-1:] if not ok else ""))
        if ok:
            check("API porte-cle clip : etanche, collisions libres, QR en pause", corps_ok(j3)[0] and r3["rapport"]["clip"]["collisions"]["libre"]
                  and r3["pieces"][0]["jeton_rep"]["mode"] == "pause" and r3["pieces"][0]["jeton_rep"]["impression"]["changement_couleur_z"] == [r3["pieces"][0]["jeton_rep"]["pause_z"]])
        # --- porte-cle sans clip, valeur de liasse absurde bornee
        j4 = generer({"produit": "porte_cle_jeton", "noms": ["Steven"], "polices": ["pacifico"]})
        check("API porte-cle sans clip", j4["etat"] == "termine" and j4["resultat"]["tous_ok"] and "clip" not in j4["resultat"]["rapport"], j4["etat"])
        if j4["etat"] == "termine":
            check("API porte-cle sans clip : volume du corps inchange", abs(corps_ok(j4)[1].volume - VOLUMES_SANS_CLIP[("pcj", 23.25)]) < 3.0)
        j5 = generer({**base, "clip_papier": True, "clip_liasse": 9})
        check("API liasse absurde bornee a 1.5 mm", j5["etat"] == "termine" and j5["resultat"]["rapport"]["clip"]["liasse_visee_mm"] == 1.5
              and j5["resultat"]["tous_ok"], j5["etat"])
        check("API porte-cle + clip sans prenom -> 400", c.post("/api/generer", json={"produit": "porte_cle_jeton", "noms": ["x"], "clip_papier": True}).status_code == 400)
        check("API imprimante : connexion desactivee", c.get("/api/imprimante").json()["connexion_active"] is False)
    finally:
        for jid in jobs:                                # menage : uniquement les jobs de ce test
            shutil.rmtree(ICI / "sortie" / "jobs" / jid, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
        if reel is not None:
            check("API : data/atelier.json reel intact", (ICI / "data" / "atelier.json").read_bytes() == reel)


def main(argv):
    quoi = set(argv) or {"calcul", "pieces", "api"}
    t0 = time.time()
    if "calcul" in quoi:
        test_calcul()
    if "pieces" in quoi or "pieces_rapide" in quoi:
        test_pieces(rapide="pieces_rapide" in quoi)
    if "api" in quoi:
        test_api()
    n_ok = sum(1 for _, o, _ in RES if o)
    print(f"\n{n_ok}/{len(RES)} tests OK en {time.time() - t0:.0f} s")
    for nom, o, d in RES:
        if not o:
            print("  ECHEC :", nom, d)
    return 0 if n_ok == len(RES) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
