"""CHANGEMENT DE COULEUR SELON LA MACHINE : cycle AUTOMATIQUE (A1 + AMS lite) ou MANUEL GUIDE (K2 SE sans changeur).

Choix (cycle()) : la machine a un changeur declare (AMS lite de l'A1) -> AUTO ; sinon -> MANUEL.

AUTO (Bambu A1 + AMS lite, poste de Hugo)
  * Hugo declare dans l'onglet Impression quelle bobine du stock est dans quel emplacement AMS (1..4) : ce sont les
    champs imprimante / emplacement de bobines.py (route /api/bobines/affecter existante).
  * Un changement de couleur a une hauteur n'est PAS une pause : la piece est coupee a cette hauteur en deux parties
    d'un meme objet (decouper_hauteur), chacune avec son filament ; le trancheur (Bambu Studio / OrcaSlicer) ecrit
    alors un vrai changement d'outil T<n> avec la sequence officielle change_filament_gcode de l'A1 (coupe, purge
    dans la goulotte, raclette). outils_gcode() relit les T<n> du fichier tranche pour le verifier.
  * Au lancement, la correspondance (ams_mapping) est construite depuis la declaration : couleur demandee ->
    emplacement qui la contient ; une couleur chargee nulle part = refus clair avec l'emplacement a remplir.

MANUEL (Creality K2 SE, poste de Steven : pas de CFS)
  Verifie le 10/12/2026 : aucune doc Creality ne decrit un coupe-filament ni une macro M600 / CUT_FILAMENT /
  UNLOAD_FILAMENT sur la K2 SE (le coupe-filament et le M600 documentes concernent la K2 Plus avec CFS, et M600 via un
  script communautaire). Klipper refuse une commande inconnue et ARRETE l'impression : on n'emploie donc que des
  G-code standard + la macro PAUSE (verifiee par Steven sur sa K2). Sequence (sequence_k2) :
    avant la pause : retrait, Z leve au-dessus de tout ce qui est imprime, buse garee au-dessus du couloir de purge du
    bord avant-gauche (nettoyage.py, loin de la piece), DECHARGEMENT par retraction longue a chaud (3 x 25 mm : Klipper
    refuse une extrusion seule de plus de 50 mm), puis PAUSE ;
    pendant la pause : Steven retire le fil et insere la nouvelle couleur (bandeau de l'ecran « En cours ») ;
    a la reprise : chauffe confirmee (M109), purge de la nouvelle couleur en l'air au-dessus du couloir (30 a 50 mm
    selon clair / fonce, par pas de 10 mm), ligne d'amorce + essuyage sur le plateau, retour en hauteur au point de
    pause puis descente verticale a la Z exacte, modes E / position E / vitesse / ventilateur restaures.
  La partie apres la pause est encadree par les marqueurs de nettoyage.py : la detection des pauses (pauses.py) et
  l'emprise de la piece l'ignorent comme un nettoyage.
Rien ici ne parle a une imprimante.
"""
from __future__ import annotations

import re

from atelier.impression import multicolore as MC
from atelier.impression import nettoyage as NT

AUTO, MANUEL = "auto", "manuel"
MARQUE = ";ATELIER-3D COULEUR"          # ;ATELIER-3D COULEUR couche N z Z : DE -> VERS (une ligne par changement)
# Coupe AUTOMATIQUE du fil par la macro Creality du bouton « Rétracter » de l'ecran (firmware Klipper officiel serie K2 :
# QUIT_MATERIAL = position de coupe, coupe-fil, recul de 10 mm, tete a l'abri). Confirmee par Steven le 11/12/2026 pour
# sa K2 SE ; si la macro manquait, Klipper arreterait l'impression -> repasser COUPE_K2 a None (dechargement par retraits).
COUPE_K2 = "QUIT_MATERIAL"
DECHARGE_MM = 75.0                       # retraction totale pour sortir le fil des engrenages de l'extrudeur
PAS_DECHARGE = 25.0
PURGE_MIN_MM, PURGE_MAX_MM = 30.0, 50.0  # nouvelle couleur poussee a la reprise
PAS_PURGE = 10.0
Z_PURGE = 8.0                            # hauteur de la buse pendant la purge en l'air (au-dessus du couloir)
AMORCE_MM, AMORCE_E = 10.0, 1.6          # ligne d'amorce sur le plateau
ESSUIE_MM = 8.0
TOLERANCE_COULEUR = 60.0                 # distance RGB maxi (0..441) pour dire « c'est la meme couleur »


def _f(v: float) -> str:
    return NT._f(v)


# ------------------------------------------------------------------ choix du cycle
def cycle(imp: dict | None, modele: dict | None) -> dict:
    """{'mode': auto|manuel, 'machine': nom, 'raison'}."""
    imp, modele = imp or {}, modele or {}
    ch = modele.get("changeur")
    if ch and imp.get("ams"):
        return {"mode": AUTO, "machine": modele.get("nom"), "changeur": ch.get("nom"),
                "raison": f"{ch.get('nom', 'AMS')} déclaré : changement automatique (la machine coupe, purge et "
                          "recharge seule)"}
    return {"mode": MANUEL, "machine": modele.get("nom"), "changeur": None,
            "raison": "pas de changeur de filament : à chaque changement la machine s'arrête, décharge le fil et "
                      "attend que tu mettes la nouvelle couleur"}


# ------------------------------------------------------------------ couleurs
def distance(a: str | None, b: str | None) -> float:
    ra, rb = MC.rgb(a or "#888888"), MC.rgb(b or "#888888")
    return sum(((x - y) * 255) ** 2 for x, y in zip(ra, rb)) ** 0.5


def nom_couleur(c: dict | str | None) -> str:
    if isinstance(c, dict):
        return str(c.get("nom") or c.get("couleur") or "la couleur suivante")
    return str(c or "la couleur suivante")


def purge_mm(de: str | None, vers: str | None) -> float:
    """Filament (mm) a pousser pour chasser l'ancienne couleur : 30 mm (vers plus fonce) a 50 mm (fonce -> clair)."""
    if not de or not vers:
        return PURGE_MAX_MM
    v = MC.volume_purge(de, vers)                       # 0 .. ~790 mm3 (logique des matrices de purge Bambu)
    x = max(0.0, min(1.0, (v - MC.PURGE_MIN_MM3) / (MC.PURGE_CLAIR_MM3 + MC.PURGE_TEINTE_MM3 - MC.PURGE_MIN_MM3 + 1e-9)))
    return round(PURGE_MIN_MM + (PURGE_MAX_MM - PURGE_MIN_MM) * x, 1) if v > 0 else PURGE_MIN_MM


# ------------------------------------------------------------------ K2 SE : sequence manuelle guidee
def temperature(lignes: list[str], i: int) -> float | None:
    """Derniere consigne de buse avant la ligne i (M104 / M109 S..., ou START_PRINT EXTRUDER_TEMP=...)."""
    for l in reversed(lignes[:i]):
        s = l.split(";", 1)[0].strip().upper()
        m = re.match(r"^M10[49]\b.*\bS(\d+(?:\.\d+)?)", s) if s.startswith(("M104", "M109")) else None
        if m and not re.search(r"\bT[1-9]", s):
            return float(m.group(1))
        m = re.search(r"EXTRUDER_TEMP=(\d+(?:\.\d+)?)", s)
        if m:
            return float(m.group(1))
    return None


def _propre(t: str) -> str:
    return re.sub(r"[{}\[\]\r\n]", " ", str(t))


def _decharge() -> list[str]:
    """Sortir l'ancien fil avant la pause : coupe automatique (macro Creality) ou, a defaut, retraits longs a chaud."""
    if COUPE_K2:
        return ["M400", f"{COUPE_K2} ; coupe automatique du fil (bouton « Rétracter » de l'écran K2)", "M400"]
    return [f"G1 E-{_f(PAS_DECHARGE)} F1500 ; dechargement par retraction longue a chaud"] * int(DECHARGE_MM // PAS_DECHARGE)


def sequence_k2(et: dict, emprise, de: dict | None, vers: dict | None, temp: float | None, couche: int,
                z_couche: float, message: str = "") -> tuple[list[str], list[str], dict]:
    """-> (lignes AVANT la commande PAUSE, lignes APRES, compte rendu). Jamais de purge sur la piece : sans couloir
    libre, pas de purge automatique (Steven purge a la main pendant la pause, c'est ecrit dans le bandeau)."""
    vol = NT.VOLUME["creality_k2_se"]
    nde, nvers = nom_couleur(de), nom_couleur(vers)
    cde, cvers = (de or {}).get("couleur") if isinstance(de, dict) else None, \
        (vers or {}).get("couleur") if isinstance(vers, dict) else None
    z_trajet = round(max(et["z"], et["z_max"]) + NT.LEVEE_MM, 3)
    rapport = {"type": "couleur", "mode": MANUEL, "couche": couche, "z_mm": round(z_couche, 3), "de": nde, "vers": nvers,
               "de_hex": cde, "vers_hex": cvers, "purge_mm": purge_mm(cde, cvers), "decharge_mm": DECHARGE_MM,
               "temperature": temp, "fait": False, "zone": None, "raison": ""}
    entete = f"{MARQUE} couche {couche} z {z_couche:.2f} : {_propre(nde)} -> {_propre(nvers)}"
    if not et["absolu"]:
        rapport["raison"] = "G-code en coordonnées relatives à cet endroit : simple pause, change le fil à la main"
        return [entete], [], rapport
    if z_trajet > vol[2] - 0.5:
        rapport["raison"] = "pièce trop haute pour lever la buse : simple pause, change le fil à la main"
        return [entete], [], rapport
    libres = [c for c in NT.couloirs_k2() if NT._loin(NT._rect_couloir(c), emprise, NT.MARGE_MM)]
    if not libres:
        rapport["raison"] = (f"pièce à moins de {_f(NT.MARGE_MM)} mm de toute la zone de purge : buse garée sur place "
                             "en hauteur, aucune purge automatique (pousse le nouveau fil à la main jusqu'à la bonne "
                             "couleur)")
        avant = [entete, "G90", "M83", f"G1 E-{_f(NT.RETRAIT_MM)} F2100", f"G1 Z{_f(z_trajet)} F600"]
        avant += _decharge()
        apres = [f"{NT.DEBUT} (creality_k2_se) changement de couleur sans purge : {rapport['raison'][:60]}",
                 "G90", "M83"] + ([f"M109 S{_f(temp)} ; chauffe confirmee avant de repartir"] if temp else [])
        apres += NT._retour(et, z_trajet, 600) + [NT.FIN]
        rapport.update({"fait": True, "purge": False})
        return avant, apres, rapport
    c = min(libres, key=lambda c: (c["x0"] - et["x"]) ** 2 + (c["y0"] - et["y"]) ** 2)
    long = NT.PURGE_K2 + NT.ESSUIE_K2
    xe, ye = c["x0"] + c["dx"] * long, c["y0"] + c["dy"] * long                  # bout du couloir
    xa, ya = xe - c["dx"] * AMORCE_MM, ye - c["dy"] * AMORCE_MM                 # fin de la ligne d'amorce
    xs, ys = xa - c["dx"] * ESSUIE_MM, ya - c["dy"] * ESSUIE_MM                 # fin de l'essuyage (loin de la purge)
    zp = max(Z_PURGE, 0.0)
    avant = [entete, f";ATELIER-3D COULEUR etapes : 1 retire {_propre(nde)}, 2 insere {_propre(nvers)} jusqu'a la buse, "
                     "3 reprendre",
             "G90", "M83", f"G1 E-{_f(NT.RETRAIT_MM)} F2100",
             f"G1 Z{_f(z_trajet)} F600 ; Z au-dessus de tout ce qui est imprime",
             f"G1 X{_f(c['x0'])} Y{_f(c['y0'])} F12000 ; buse garee au-dessus du couloir de purge (bord {c['bord']})",
             "M400"]
    avant += _decharge()
    avant += ["M400"]
    n_pas = int(-(-rapport["purge_mm"] // PAS_PURGE))
    pas = round(rapport["purge_mm"] / n_pas, 2)
    apres = [f"{NT.DEBUT} (creality_k2_se) changement de couleur : purge {_f(rapport['purge_mm'])} mm au-dessus du bord "
             f"{c['bord']} ({_f(c['x0'])}, {_f(c['y0'])})", "G90", "M83"]
    if temp:
        apres.append(f"M109 S{_f(temp)} ; chauffe confirmee avant de pousser la nouvelle couleur")
    apres += [f"G1 X{_f(c['x0'])} Y{_f(c['y0'])} F12000", f"G1 Z{_f(max(zp, min(z_trajet, zp)))} F600 ; purge en l'air, hors piece"]
    apres += [f"G1 E{_f(pas)} F180 ; purge nouvelle couleur"] * n_pas
    apres += ["M400", "G4 P1500", f"G1 E-{_f(NT.RETRAIT_MM)} F2100",
              f"G1 X{_f(xe)} Y{_f(ye)} F6000 ; bout du couloir (la purge tombe au depart)",
              "G1 Z0.3 F600", f"G1 E{_f(NT.RETRAIT_MM)} F1800",
              f"G1 X{_f(xa)} Y{_f(ya)} E{_f(AMORCE_E)} F1200 ; ligne d'amorce",
              f"G1 E-{_f(NT.RETRAIT_MM)} F2100",
              f"G1 X{_f(xs)} Y{_f(ys)} F6000 ; essuyage a sec sur le plateau",
              f"G1 Z{_f(z_trajet)} F600"]
    apres += NT._retour(et, z_trajet, 600) + [NT.FIN]
    rapport.update({"fait": True, "purge": True, "zone": f"bord {c['bord']} du plateau ({_f(c['x0'])}, {_f(c['y0'])})",
                    "raison": (f"coupe automatique du fil ({COUPE_K2})" if COUPE_K2 else f"déchargement {_f(DECHARGE_MM)} mm") + f", purge {_f(rapport['purge_mm'])} mm + amorce et "
                              f"essuyage à plus de {_f(NT.MARGE_MM)} mm de la pièce"})
    return avant, apres, rapport


def lire_changements(texte: str) -> list[dict]:
    """Changements de couleur ecrits dans un G-code (marqueurs MARQUE) : [{couche, z_mm, de, vers}]."""
    out = []
    for m in re.finditer(r"^;ATELIER-3D COULEUR couche (\d+) z ([0-9.]+) : (.*?) -> (.*)$", texte, flags=re.M):
        out.append({"couche": int(m.group(1)), "z_mm": float(m.group(2)), "de": m.group(3).strip(),
                    "vers": m.group(4).strip()})
    return out


def actuel(changements: list[dict], couche: int | None) -> dict | None:
    """Le changement attendu quand l'imprimante est en pause a la couche `couche` (pause avant la couche N : la
    machine annonce N-1 ou N selon le firmware). Sans couche connue : le premier."""
    if not changements:
        return None
    if couche is None:
        return changements[0]
    return min(changements, key=lambda c: (abs(c["couche"] - couche) if c["couche"] >= couche else 1000 + couche - c["couche"]))


# ------------------------------------------------------------------ A1 + AMS : changement d'outil
def decouper_hauteur(mesh, zs: list[float], filaments: list[int]) -> list:
    """Coupe un maillage (repere plateau) aux hauteurs zs -> [(partie, filament)] du bas vers le haut. filaments a
    len(zs) + 1 elements. Parties vides ignorees. Chaque partie est fermee (cap) : le trancheur en fait un volume."""
    zs = sorted(float(z) for z in zs)
    if len(filaments) != len(zs) + 1:
        raise ValueError("un filament par tranche attendu")
    out, reste = [], mesh
    for z, fil in zip(zs, filaments):
        bas = reste.slice_plane([0, 0, z], [0, 0, -1], cap=True)
        haut = reste.slice_plane([0, 0, z], [0, 0, 1], cap=True)
        if bas is not None and len(bas.faces):
            out.append((bas, fil))
        if haut is None or not len(haut.faces):
            return out
        reste = haut
    out.append((reste, filaments[-1]))
    return out


def outils_gcode(texte: str) -> list[dict]:
    """Changements d'outil T<n> du corps du G-code (Bambu / Orca) : [{ligne, outil, z}] (T255 / T1000 ignores)."""
    out, z = [], 0.0
    for i, l in enumerate(texte.splitlines()):
        s = l.split(";", 1)[0].strip()
        if not s:
            m = re.match(r"^;\s*Z_HEIGHT\s*:\s*([0-9.]+)", l.strip())
            if m:
                z = float(m.group(1))
            continue
        m = re.fullmatch(r"T(\d{1,2})", s)
        if m:
            out.append({"ligne": i + 1, "outil": int(m.group(1)), "z": z})
    return out


def correspondance_declaree(etat: dict, iid: str, projet: list, utilises: list) -> tuple[list, list, list]:
    """ams_mapping depuis la DECLARATION de l'appli (bobines.py) : filament du fichier -> emplacement 0..3 qui contient
    sa couleur (et sa matiere). -> (corr, problemes, lignes du recapitulatif). Refus clair si une couleur n'est chargee
    nulle part, avec l'emplacement libre (ou le moins utile) a remplir."""
    decl = {}
    for b in etat.get("bobines", []) or []:
        if isinstance(b, dict) and b.get("imprimante") == iid and str(b.get("emplacement") or "").isdigit():
            k = int(b["emplacement"])
            if 0 <= k < MC.EMPLACEMENTS_AMS:
                decl[k] = b
    corr, pbs, lignes, pris = [None] * len(projet), [], [], set()
    for i in utilises:
        f = projet[i] if i < len(projet) else {}
        mat = str(f.get("type") or "").upper().replace("+", "").strip()
        cands = [(distance(b.get("couleur"), f.get("couleur")), k, b) for k, b in decl.items() if k not in pris
                 and (not mat or str(b.get("matiere") or "").upper().replace("+", "").strip() in (mat, ""))]
        cands = [x for x in cands if x[0] <= TOLERANCE_COULEUR]
        if not cands:
            libres = [k for k in range(MC.EMPLACEMENTS_AMS) if k not in decl]
            ou = (f"l'emplacement {libres[0] + 1} est libre" if libres else
                  "tous les emplacements sont pris : remplace une bobine qui ne sert pas à cette impression")
            pbs.append(f"couleur {f.get('couleur') or '?'} ({f.get('type') or 'matière ?'}, filament {i + 1}) chargée "
                       f"nulle part dans l'AMS : mets-la dans l'AMS ({ou}) et déclare-la dans « Bobines dans l'AMS »")
            continue
        d, k, b = min(cands, key=lambda x: x[0])
        pris.add(k)
        corr[i] = k
        lignes.append({"filament": i + 1, "couleur": f.get("couleur"), "vers": k, "ams": k + 1, "bobine": b.get("id"),
                       "nom": b.get("nom"), "texte": f"couleur {b.get('nom') or f.get('couleur')} → AMS {k + 1}"})
    return corr, pbs, lignes


def resume_fichier(texte: str, couleurs: dict[int, str] | None = None) -> dict:
    """Recapitulatif d'un G-code deja ecrit : changements manuels (K2) ou T<n> (A1) + purges estimees (grammes)."""
    man = lire_changements(texte)
    t = outils_gcode(texte)
    trans, g = [], 0.0
    for a, b in zip(t, t[1:]):
        if a["outil"] != b["outil"]:
            v = MC.volume_purge((couleurs or {}).get(a["outil"], "#888888"), (couleurs or {}).get(b["outil"], "#888888"))
            g += v * MC.DENSITE["PLA"] / 1000
            trans.append({"z_mm": b["z"], "de": a["outil"] + 1, "vers": b["outil"] + 1})
    return {"manuels": man, "outils": trans, "purge_g": round(g, 1)}
