"""CALIBRATION DU PLATEAU « AU MIEUX » : decider, par machine, s'il faut lancer le nivellement / l'auto-test avant
l'impression (2 a 4 min), au lieu de le faire a chaque fois ou jamais.

On calibre si AU MOINS UNE de ces raisons tient (toutes sont ecrites dans le recapitulatif et le journal) :
  * premiere impression du jour sur cette machine ;
  * >= SEUIL_IMPRESSIONS impressions lancees depuis la derniere calibration ;
  * derniere impression ratee, annulee ou en erreur ;
  * fiche de l'imprimante modifiee (plateau change...) depuis la derniere calibration ;
  * piece qui couvre plus de SEUIL_SURFACE du plateau, ou longue (> SEUIL_DUREE_S) ;
  * plus de 24 h depuis la derniere calibration (ou aucune calibration connue).
Sinon : pas de calibration. L'utilisateur garde le dernier mot (case dans le recapitulatif : option auto_test pour la
K2 SE, nivellement pour l'A1).

Sources : le journal d'impression (entrees « lancement », qui portent l'option et la revision de la fiche) et le suivi
des impressions (<DATA>/impression_suivi.json, statut de la derniere impression). Lecture seule, rien sur le reseau.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

SEUIL_IMPRESSIONS = 3
SEUIL_SURFACE = 0.40
SEUIL_DUREE_S = 2 * 3600
SEUIL_AGE_S = 24 * 3600
OPTION = {"creality_k2": "auto_test", "bambu": "nivellement"}
_ECHECS = ("annulation", "lancement_echec")


def option_de(pilote: str) -> str | None:
    return OPTION.get(pilote)


def a_calibre(entree: dict) -> bool:
    """Une entree « lancement » du journal a-t-elle calibre ?"""
    if "calibration" in entree:
        return bool(entree["calibration"])
    o = entree.get("options") or {}
    return bool(o.get("auto_test") or o.get("nivellement"))


def mesures_fichier(chemin: Path, resume: dict, volume) -> dict:
    """Surface couverte (fraction du plateau) et duree estimee (s) du fichier, d'apres le resume du controle ou le
    G-code lui-meme (K2 SE : emprise apres la 1re couche, sans la ligne de purge du start G-code ; ;TIME: de Cura)."""
    surface, duree = None, resume.get("temps_s")
    zone = resume.get("zone_extrudee_mm")
    chemin = Path(chemin)
    if chemin.suffix.lower() == ".gcode" and chemin.is_file() and chemin.stat().st_size < 200 * 1024 * 1024:
        from atelier.impression import nettoyage as NT
        lignes = chemin.read_text(encoding="utf8", errors="ignore").splitlines()
        _, emp = NT.etats(lignes, [])
        if emp:
            zone = {"X": [emp[0], emp[2]], "Y": [emp[1], emp[3]]}
        if not duree:
            for l in lignes[:200]:
                m = re.match(r";TIME:(\d+)", l)
                if m:
                    duree = int(m.group(1))
                    break
    if zone and volume:
        try:
            surface = max(0.0, (zone["X"][1] - zone["X"][0]) * (zone["Y"][1] - zone["Y"][0])) / (volume[0] * volume[1])
        except (KeyError, TypeError, IndexError, ZeroDivisionError):
            surface = None
    return {"surface": None if surface is None else round(surface, 3), "duree_s": duree}


def _derniere_suivie(data: Path, iid: str) -> dict | None:
    try:
        d = json.loads((Path(data) / "impression_suivi.json").read_text(encoding="utf8"))
        fini = [f for f in d.get("fini", []) if f.get("imprimante") == iid or (f.get("imp") or {}).get("id") == iid]
        return max(fini, key=lambda f: f.get("fin") or 0) if fini else None
    except (OSError, ValueError, AttributeError):
        return None


def decider(journal, imp: dict, data: Path, mesures: dict, maintenant: float | None = None) -> dict:
    """-> {"calibrer", "raisons": [...], "raison": phrase, "compte": calibrations journalisees, "derniere": t|None,
    "depuis": impressions depuis la derniere calibration}."""
    t = time.time() if maintenant is None else maintenant
    iid = imp.get("id")
    entrees = journal.lire(10 ** 6, imprimante=iid)[::-1]           # plus anciennes d'abord
    lancements = [e for e in entrees if e.get("genre") == "lancement"]
    calibs = [e for e in lancements if a_calibre(e)]
    der = calibs[-1] if calibs else None
    depuis = len([e for e in lancements if der is None or e.get("ts", 0) > der.get("ts", 0)])
    raisons = []
    aujourd_hui = time.strftime("%Y-%m-%d", time.localtime(t))
    if not any(time.strftime("%Y-%m-%d", time.localtime(e.get("ts", 0))) == aujourd_hui for e in lancements):
        raisons.append("première impression du jour sur cette machine")
    if der is None:
        raisons.append("aucune calibration connue sur cette machine")
    else:
        if t - der.get("ts", 0) > SEUIL_AGE_S:
            raisons.append(f"dernière calibration il y a plus de 24 h ({der.get('t')})")
        if depuis >= SEUIL_IMPRESSIONS:
            raisons.append(f"{depuis} impressions depuis la dernière calibration (seuil {SEUIL_IMPRESSIONS})")
        modif = [e for e in entrees if e.get("genre") == "modification" and e.get("ts", 0) > der.get("ts", 0)]
        if modif or (der.get("revision") is not None and imp.get("revision") is not None
                     and der.get("revision") != imp.get("revision")):
            raisons.append("fiche de l'imprimante modifiée (plateau changé ?) depuis la dernière calibration")
    if lancements:
        dl = lancements[-1]
        apres = [e for e in entrees if e.get("ts", 0) > dl.get("ts", 0) and e.get("genre") in _ECHECS]
        suivie = _derniere_suivie(data, iid)
        if apres:
            raisons.append("dernière impression annulée ou en erreur")
        elif suivie and suivie.get("statut") == "arretee" and (suivie.get("fin") or 0) >= dl.get("ts", 0) - 5:
            raisons.append("dernière impression ratée ou arrêtée avant la fin")
    elif entrees and any(e.get("genre") in _ECHECS for e in entrees[-5:]):
        raisons.append("dernière tentative d'impression en erreur")
    s, d = mesures.get("surface"), mesures.get("duree_s")
    if s is not None and s > SEUIL_SURFACE:
        raisons.append(f"pièce large : {round(s * 100)} % de la surface du plateau (> {round(SEUIL_SURFACE * 100)} %)")
    if d and d > SEUIL_DUREE_S:
        raisons.append(f"impression longue : {d / 3600:.1f} h (> 2 h)".replace(".", ","))
    calibrer = bool(raisons)
    phrase = ("Calibration conseillée : " + " ; ".join(raisons)) if calibrer else (
        f"Pas de calibration (gain 2 à 4 min) : calibrée le {der.get('t') if der else '?'}, {depuis} impression(s) "
        "depuis, dernière impression réussie, pièce petite et courte")
    return {"calibrer": calibrer, "raisons": raisons, "raison": phrase, "compte": len(calibs),
            "derniere": der.get("t") if der else None, "depuis": depuis}
