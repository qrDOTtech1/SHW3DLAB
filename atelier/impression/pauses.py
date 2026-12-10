"""PAUSES PROGRAMMEES : poser un objet pendant l'impression (pastille NFC, aimant, ecrou) ou changer de filament.

Une piece generee porte ses pauses dans ses indices d'impression (cle "pauses" de indices.VOCABULAIRE), dans le repere
de la piece POSEE A PLAT sur z = 0 :
    {"z_mm": 1.2, "type": "insertion" | "couleur", "objet": "pastille NFC Ø25 × 0,35 mm",
     "message": "Pose la pastille ...", "logement": {"z_bas": 0.8, "z_haut": 1.2, "epaisseur": 0.35}}
Convention (celle des trancheurs, qui coupent la piece au MILIEU de chaque couche) : la pause a lieu AVANT la 1re couche
dont le milieu depasse z_mm, c'est-a-dire juste apres la derniere couche du logement.

Ce module :
  * ramene les pauses d'un objet sur le plateau (refuse un objet bascule, retourne ou redimensionne) et les regroupe
    (une seule pause par couche, les pieces concernees sont listees) ;
  * verifie, pour une grille de couches (1re couche h0 puis h), que le logement VRAIMENT imprime est plus profond que
    l'objet a poser (sinon la buse l'accroche a la couche suivante) ;
  * insere les pauses dans le G-code de CuraEngine (;LAYER:n), d'OrcaSlicer (;LAYER_CHANGE / ;Z:) ou de Bambu Studio
    (; CHANGE_LAYER / ; Z_HEIGHT:), en lisant la VRAIE hauteur de chaque couche : celle du 1er depot de matiere, jamais
    celle du saut de buse (z-hop) qui suit le changement de couche ;
  * reecrit le G-code d'un .gcode.3mf (Bambu A1) avec son empreinte md5.
Rien ici ne parle a une imprimante.
"""
from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path

MARGE_LOGEMENT = 0.03          # le logement imprime doit depasser l'objet a poser d'au moins 3 centiemes
_MARQUE = re.compile(r"^;(?:LAYER:-?\d+|LAYER_CHANGE\b| CHANGE_LAYER\b)")
_Z_COMMENTE = re.compile(r"^;\s*(?:Z|Z_HEIGHT)\s*:\s*(-?[0-9.]+)")
_MESSAGE_DEFAUT = {"insertion": "Pose l'objet au fond de son logement, puis Reprendre.",
                   "couleur": "Change de filament (couleur 2), puis Reprendre."}


# ------------------------------------------------------------------ pauses d'un objet
def de_l_objet(impression: dict | None) -> list[dict]:
    """Pauses d'un objet (repere objet pose a plat) d'apres ses indices d'impression."""
    imp = impression if isinstance(impression, dict) else {}
    out = []
    for p in imp.get("pauses") or []:
        try:
            z = float(p["z_mm"])
        except (KeyError, TypeError, ValueError):
            continue
        t = p.get("type") if p.get("type") in _MESSAGE_DEFAUT else "insertion"
        log = p.get("logement") if isinstance(p.get("logement"), dict) else None
        out.append({"z_mm": z, "type": t, "objet": str(p.get("objet") or ""),
                    "message": str(p.get("message") or _MESSAGE_DEFAUT[t]), "logement": log})
    for z in imp.get("changement_couleur_z") or []:
        try:
            out.append({"z_mm": float(z), "type": "couleur", "objet": "filament de la couleur 2",
                        "message": _MESSAGE_DEFAUT["couleur"], "logement": None})
        except (TypeError, ValueError):
            continue
    if not imp.get("pauses"):              # objets crees avant la cle "pauses" : remarque du generateur cartes NFC
        m = re.search(r"PAUSE à z = (\d+[.,]\d+) mm", str(imp.get("remarques") or ""))
        if m:
            out.append({"z_mm": float(m.group(1).replace(",", ".")), "type": "insertion", "objet": "pastille NFC",
                        "message": "Pose la pastille NFC à plat au fond du logement, puis Reprendre.", "logement": None})
    return out


def axe_z_conserve(matrice) -> bool:
    """Matrice three.js (16 nombres, colonne-majeure) ou None : la piece n'est ni basculee, ni retournee, ni etiree, et
    son plan XY garde sa taille (une rotation autour de Z et un deplacement sont permis)."""
    if not matrice:
        return True
    import numpy as np
    A = np.asarray(matrice, float).reshape(4, 4).T
    if max(abs(A[2, 0]), abs(A[2, 1]), abs(A[0, 2]), abs(A[1, 2])) > 1e-4 or abs(A[2, 2] - 1) > 1e-4:
        return False
    cols = A[:2, :2]
    return bool(abs(np.linalg.det(cols) - 1) < 1e-3 and np.allclose(np.linalg.norm(cols, axis=0), 1, atol=1e-3))


def placer(pauses: list, nom: str, matrice, base_z: float) -> list[dict]:
    """Pauses d'un objet sur le plateau ; base_z = bas de SA piece une fois placee. ValueError si c'est impossible."""
    if not pauses:
        return []
    if not axe_z_conserve(matrice):
        raise ValueError(f"« {nom} » a une pause programmée ({pauses[0]['objet'] or pauses[0]['type']}) mais il est "
                         "basculé, retourné ou redimensionné : remets-le tel qu'il a été généré (à plat, échelle 1) "
                         "ou régénère-le.")
    out = []
    for p in pauses:
        log = p.get("logement")
        if log:
            log = {**log, "z_bas": float(log["z_bas"]) + base_z, "z_haut": float(log["z_haut"]) + base_z}
        out.append({**p, "z_mm": round(p["z_mm"] + base_z, 4), "logement": log, "pieces": [nom]})
    return out


def regrouper(pauses: list, tol: float = 1e-3) -> list[dict]:
    """Une entree par hauteur et par type ; les pieces concernees et leurs logements sont gardes."""
    out = []
    for p in sorted(pauses, key=lambda x: x["z_mm"]):
        q = next((x for x in out if abs(x["z_mm"] - p["z_mm"]) < tol and x["type"] == p["type"]), None)
        if q is None:
            q = {"z_mm": p["z_mm"], "type": p["type"], "objet": p["objet"], "message": p["message"], "pieces": [],
                 "logements": []}
            out.append(q)
        q["pieces"] += [n for n in p.get("pieces", []) if n not in q["pieces"]]
        if p.get("logement"):
            q["logements"].append(p["logement"])
    return out


# ------------------------------------------------------------------ grille des couches
def couche_de(z: float, h0: float, h: float) -> tuple[int, float, float]:
    """(numero a partir de 1, bas, haut) de la 1re couche dont le milieu depasse z (celle AVANT laquelle on s'arrete)."""
    k, bas = 1, 0.0
    while True:
        haut = h0 if k == 1 else bas + h
        if (bas + haut) / 2 > z + 1e-6:
            return k, round(bas, 4), round(haut, 4)
        bas, k = haut, k + 1


def logement_imprime(logement: dict, h0: float, h: float):
    """Couches laissees creuses (milieu entre z_bas et z_haut) -> (bas, haut, profondeur) du logement imprime, ou None."""
    z_b, z_h = float(logement["z_bas"]), float(logement["z_haut"])
    k, bas, creux = 1, 0.0, []
    while bas < z_h - 1e-9:
        haut = h0 if k == 1 else bas + h
        if z_b + 1e-6 < (bas + haut) / 2 < z_h - 1e-6:
            creux.append((bas, haut))
        bas, k = haut, k + 1
    if not creux:
        return None
    return round(creux[0][0], 4), round(creux[-1][1], 4), round(creux[-1][1] - creux[0][0], 4)


def planifier(pauses: list, h0: float, h: float) -> tuple[list, list]:
    """Pour une grille (h0, h) : chaque pause avec sa couche, et les problemes (logement trop peu profond...)."""
    plan, pbs = [], []
    for p in pauses:
        k, bas, haut = couche_de(p["z_mm"], h0, h)
        e = {**p, "couche": k, "z_couche": haut}
        plan.append(e)
        if p["z_mm"] < h0 - 1e-6:
            pbs.append(f"pause à z = {p['z_mm']:.2f} mm, sous la première couche : impossible")
        for log in p.get("logements") or []:
            r = logement_imprime(log, h0, h)
            ep = float(log.get("epaisseur") or 0)
            if r is None or r[2] < ep + MARGE_LOGEMENT:
                pr = 0.0 if r is None else r[2]
                fr = lambda v, n=2: (f"{v:.{n}f}" if n else f"{v:g}").replace(".", ",")
                pbs.append(f"en couches de {fr(h, 0)} mm, le logement de {', '.join(p['pieces']) or 'la pièce'} ne "
                           f"ferait que {fr(pr)} mm pour {p['objet'] or 'l’objet'} ({fr(ep, 0)} mm) : la buse "
                           f"l'accrocherait. Prends la qualité Standard (0,20 mm), ou régénère la pièce en couches "
                           f"de {fr(h, 0)} mm (réglage « Hauteur de couche » de sa fenêtre).")
    return plan, pbs


# ------------------------------------------------------------------ G-code
def _nombre(t, defaut=None):
    try:
        return float(t)
    except ValueError:
        return defaut


def couches(lignes: list[str]) -> list[tuple[int, float]]:
    """[(ligne du marqueur, hauteur de la couche)] dans l'ordre. Hauteur = commentaire ;Z: / ; Z_HEIGHT: s'il suit le
    marqueur, sinon la Z en vigueur au 1er mouvement qui DEPOSE de la matiere dans la couche."""
    out = []
    cour = None                                    # [ligne, z commente, z du 1er depot]
    z, absolu, e_rel, e_der = 0.0, True, False, 0.0
    for i, l in enumerate(lignes):
        if _MARQUE.match(l):
            cour = [i, None, None]
            out.append(cour)
            continue
        s = l.strip()
        if not s:
            continue
        if s[0] == ";":
            if cour is not None and cour[1] is None and i - cour[0] <= 8:
                m = _Z_COMMENTE.match(s)
                if m:
                    cour[1] = _nombre(m.group(1))
            continue
        mots = s.split(";", 1)[0].split()
        if not mots:
            continue
        op = mots[0].upper()
        if op == "G90":
            absolu = True
        elif op == "G91":
            absolu = False
        elif op == "M82":
            e_rel = False
        elif op == "M83":
            e_rel = True
        elif op == "G92":
            for w in mots[1:]:
                if w[:1].upper() == "E":
                    e_der = _nombre(w[1:], e_der)
        elif op in ("G0", "G1", "G2", "G3"):
            e, xy = None, False
            for w in mots[1:]:
                k, v = w[:1].upper(), _nombre(w[1:])
                if v is None:
                    continue
                if k == "Z":
                    z = v if absolu else z + v
                elif k == "E":
                    e = v
                elif k in "XYIJ":
                    xy = True
            if e is not None:
                de = e if e_rel else e - e_der
                if not e_rel:
                    e_der = e
                if de > 1e-5 and xy and cour is not None and cour[2] is None:
                    cour[2] = z
    return [(c[0], c[1] if c[1] is not None else c[2]) for c in out if (c[1] if c[1] is not None else c[2]) is not None]


def _sans_variables(t: str) -> str:
    return re.sub(r"[{}\[\]\r\n]", " ", t)        # aucun « { » ni « [ » : le controle G-code les prend pour des variables


def _bloc_present(lignes, i: int, commande: str) -> bool:
    """Une pause juste avant ce changement de couche ? On remonte jusqu'au dernier depot de matiere (ou au marqueur
    de la couche precedente) : une pause d'une autre couche n'est jamais comptee."""
    dans_nettoyage = False
    for l in reversed(lignes[max(0, i - 120):i]):
        s = l.strip()
        if s.startswith(";ATELIER-3D NETTOYAGE fin"):       # le nettoyage insere apres la pause est saute en entier
            dans_nettoyage = True
            continue
        if dans_nettoyage:
            dans_nettoyage = not s.startswith(";ATELIER-3D NETTOYAGE debut")
            continue
        if s.startswith(";ATELIER-3D NETTOYAGE"):
            continue
        if s == commande or s.startswith(commande + " ") or s.startswith("; PAUSE_PRINT"):
            return True
        if _MARQUE.match(s) or (re.match(r"^G[0-3]\b", s) and re.search(r"\bE[0-9.]", s.split(";", 1)[0])):
            return False
    return False


def inserer(texte: str, pauses: list, commande: str = "PAUSE", nettoyer: bool = True) -> tuple[str, list]:
    """Insere les pauses (z dans le repere du plateau) -> (nouveau texte, rapport). Une pause par couche ; ValueError
    si une pause n'a aucune couche au-dessus ou si le G-code n'a pas de marqueurs de couches.
    nettoyer : apres chaque pause, purge courte + essuyage de la buse adaptes a la machine (nettoyage.py), avant la
    reprise ; le compte rendu est dans rapport[n]["nettoyage"]."""
    if not pauses:
        return texte, []
    lignes = texte.splitlines()
    cs = couches(lignes)
    if not cs:
        raise ValueError("G-code sans marqueur de couche reconnu (;LAYER:, ;LAYER_CHANGE, ; CHANGE_LAYER) : "
                         "pause impossible à placer")
    infos, z_prec = [], 0.0
    for k, (i, z) in enumerate(cs):
        infos.append((k + 1, i, z, z - z_prec if z > z_prec else z))
        z_prec = max(z_prec, z)
    cibles = {}
    for p in sorted(pauses, key=lambda x: x["z_mm"]):
        j = next((n for n, (_, _, z, ep) in enumerate(infos) if z - ep / 2 > p["z_mm"] + 1e-6), None)
        if j is None:
            raise ValueError(f"pause à z = {p['z_mm']:.2f} mm : aucune couche au-dessus (pièce trop basse ?)")
        cibles.setdefault(j, []).append(p)
    from atelier.impression import nettoyage as NT
    machine = NT.MACHINES.get(commande) if nettoyer else None
    etats, emprise = NT.etats(lignes, [infos[j][1] for j in cibles]) if machine else ({}, None)
    rapport = []
    for j in sorted(cibles, reverse=True):          # du haut vers le bas : les numeros de ligne restent justes
        num, i, z, ep = infos[j]
        ps = cibles[j]
        deja = _bloc_present(lignes, i, commande)
        bloc = [f";ATELIER-3D PAUSE avant la couche {num} (z {z:.2f} mm) : "
                + _sans_variables(" / ".join(dict.fromkeys(p["message"] for p in ps)))]
        bloc += [";ATELIER-3D PAUSE pièces : " + _sans_variables(", ".join(n for p in ps for n in p.get("pieces", [])))] \
            if any(p.get("pieces") for p in ps) else []
        net, chg = None, None
        if machine == "creality_k2_se" and not deja and any(p["type"] == "couleur" for p in ps) \
                and not NT.present(lignes, i):
            # K2 SE sans changeur : cycle MANUEL guide (changement_couleur.py) a la place de pause + nettoyage
            from atelier.impression import changement_couleur as CC
            pc = next(p for p in ps if p["type"] == "couleur")
            avant, apres, chg = CC.sequence_k2(etats[i], emprise, pc.get("de"), pc.get("vers"),
                                               CC.temperature(lignes, i), num, z, " / ".join(p["message"] for p in ps))
            bloc += avant + ["M400", commande] + apres
            net = {"fait": chg["fait"], "purge": chg.get("purge", False), "essuyage": chg.get("purge", False),
                   "zone": chg["zone"], "raison": chg["raison"]}
        elif not deja:
            bloc += [commande] if commande.startswith("M400") else ["M400", commande]
        if chg is None and machine and not NT.present(lignes, i):
            seq, net = NT.sequence(machine, etats[i], emprise)
            bloc += seq
        lignes[i:i] = bloc
        rapport.append({"nettoyage": net, "changement_couleur": chg, "couche": num, "z_couche_mm": round(z, 3), "z_mm": ps[0]["z_mm"], "commande": commande,
                        "deja_mise_par_le_trancheur": deja, "types": sorted({p["type"] for p in ps}),
                        "message": " / ".join(dict.fromkeys(p["message"] for p in ps)),
                        "pieces": [n for p in ps for n in p.get("pieces", [])]})
    rapport.sort(key=lambda r: r["couche"])
    return "\n".join(lignes) + "\n", rapport


def trouvees(texte: str, commande: str = "PAUSE") -> list[int]:
    """Numeros (a partir de 1) des couches precedees d'une pause : pour verifier un fichier avant de l'envoyer."""
    lignes = texte.splitlines()
    cs = couches(lignes)
    return [k + 1 for k, (i, _) in enumerate(cs) if _bloc_present(lignes, i, commande)]


def inserer_fichier(chemin: Path, pauses: list, commande: str = "PAUSE") -> list:
    """G-code brut (.gcode) ou archive Bambu (.gcode.3mf : Metadata/plate_N.gcode + son .md5) : pauses inserees en place."""
    chemin = Path(chemin)
    if not pauses:
        return []
    if chemin.name.endswith(".3mf"):
        with zipfile.ZipFile(chemin) as z:
            entrees = {n: z.read(n) for n in z.namelist()}
        noms = sorted(n for n in entrees if re.fullmatch(r"Metadata/plate_\d+\.gcode", n))
        if len(noms) != 1:
            raise ValueError(f"archive {chemin.name} : {len(noms)} plateau(x) tranché(s), 1 attendu pour placer la pause")
        texte, rapport = inserer(entrees[noms[0]].decode("utf8", "replace"), pauses, commande)
        brut = texte.encode("utf8")
        entrees[noms[0]] = brut
        if noms[0] + ".md5" in entrees:
            entrees[noms[0] + ".md5"] = hashlib.md5(brut).hexdigest().upper().encode("ascii")
        tmp = chemin.with_name(chemin.name + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for n, d in entrees.items():
                z.writestr(n, d)
        tmp.replace(chemin)
        return rapport
    texte, rapport = inserer(chemin.read_text(encoding="utf8", errors="replace"), pauses, commande)
    chemin.write_text(texte, encoding="utf8")
    return rapport


def normaliser(pause_z) -> list[dict]:
    """float | [float | dict] | None -> liste de pauses (les floats sont des changements de filament, comme les jetons)."""
    if pause_z is None or pause_z == []:
        return []
    if isinstance(pause_z, (int, float)):
        pause_z = [pause_z]
    out = []
    for p in pause_z:
        if isinstance(p, dict):
            out.append({"type": "insertion", "objet": "", "message": _MESSAGE_DEFAUT["insertion"], "pieces": [], **p})
        else:
            out.append({"z_mm": float(p), "type": "couleur", "objet": "filament", "pieces": [],
                        "message": "Changement de filament, puis Reprendre."})
    return out
