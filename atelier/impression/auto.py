"""MODE AUTO d'un atelier : une piece attribuee a une machine de CE poste (file partagee, commande boutique payee...)
est prise, tranchee et LANCEE sans personne, si et seulement si toutes les conditions de Steven sont reunies :

  1. mode auto active sur ce poste (interrupteur de l'onglet Atelier, coupe par defaut) ;
  2. imprimante connectee et LIBRE ;
  3. camera allumee : une image vient d'etre lue (K2 SE : camera ajoutee et declaree dans sa fiche) ;
  4. plateau presume propre : la DERNIERE impression de la machine s'est terminee normalement (pas annulee / ratee /
     inconnue) ET (elle a ete ejectee automatiquement OU quelqu'un a confirme « plateau vide » depuis) ;
  5. pas d'inactivite trop longue : si la machine n'a rien fait depuis plus de `inactivite_max_h` heures (12 h par
     defaut), le plateau doit etre controle et confirme a la main avant tout lancement automatique.

Sans historique (machine neuve dans l'app) : controle manuel. Toute decision est ecrite au journal avec ses raisons.
Ce module est PUR (pas de reseau) : il decide a partir de l'etat, de l'historique et du journal qu'on lui donne.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

DEFAUTS = {"actif": False, "inactivite_max_h": 12.0, "camera_obligatoire": True, "boutique": True}


def reglages(data: Path) -> dict:
    """Reglages du mode auto de CE poste (data/impression_auto.json, local, jamais versionne)."""
    try:
        d = json.loads((Path(data) / "impression_auto.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        d = {}
    out = dict(DEFAUTS)
    if isinstance(d, dict):
        out["actif"] = bool(d.get("actif", out["actif"]))
        out["camera_obligatoire"] = bool(d.get("camera_obligatoire", out["camera_obligatoire"]))
        out["boutique"] = bool(d.get("boutique", out["boutique"]))
        try:
            out["inactivite_max_h"] = min(max(float(d.get("inactivite_max_h", out["inactivite_max_h"])), 0.5), 168.0)
        except (TypeError, ValueError):
            pass
    return out


def enregistrer(data: Path, p: dict) -> dict:
    r = reglages(data)
    for k in DEFAUTS:
        if k in p and p[k] is not None:
            r[k] = p[k]
    f = Path(data) / "impression_auto.json"
    f.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf8")
    return reglages(data)


def plateau(historique: list, journal: list, iid: str, maintenant: float, inactivite_max_h: float) -> dict:
    """Le plateau peut-il etre presume propre ? historique : lignes de historique.lignes() (recentes d'abord) ;
    journal : entrees du journal d'impression (recentes d'abord). -> {ok, raison, derniere}."""
    des = [x for x in historique if x.get("imprimante") == iid]
    confirmations = [float(e.get("ts") or 0) for e in journal
                     if e.get("genre") == "plateau_vide" and e.get("imprimante") == iid]
    derniere_conf = max(confirmations) if confirmations else 0.0
    if not des:
        if derniere_conf and maintenant - derniere_conf <= inactivite_max_h * 3600:
            return {"ok": True, "raison": "plateau confirmé vide (aucune impression depuis)", "derniere": None}
        return {"ok": False, "raison": "aucun historique sur cette machine : contrôle manuel du plateau requis",
                "derniere": None}
    d = des[0]
    if d.get("resultat") == "en_cours":
        return {"ok": False, "raison": "une impression est en cours sur cette machine", "derniere": d}
    fin = float(d.get("fin") or d.get("debut") or 0)
    activite = max(fin, derniere_conf)
    if maintenant - activite > inactivite_max_h * 3600:
        return {"ok": False, "raison": f"aucune activité depuis plus de {inactivite_max_h:g} h : contrôle manuel du plateau "
                                       "requis (puis « Plateau vide »)", "derniere": d}
    if derniere_conf and derniere_conf >= fin:
        return {"ok": True, "raison": "plateau confirmé vide après la dernière impression", "derniere": d}
    if d.get("resultat") not in ("reussie", "a_noter"):
        return {"ok": False, "raison": f"dernière impression « {d.get('resultat_txt') or d.get('resultat')} » : plateau à "
                                       "vérifier et confirmer à la main", "derniere": d}
    if d.get("ejection"):
        return {"ok": True, "raison": "dernière impression terminée et éjectée automatiquement", "derniere": d}
    return {"ok": False, "raison": "dernière impression terminée mais pièce non éjectée : retire-la puis « Plateau vide »",
            "derniere": d}


def decider(r: dict, etat: dict | None, camera_ok: bool | None, plat: dict) -> dict:
    """Toutes les conditions -> {lancer: bool, raisons: [...] (ce qui bloque) , ok: [...] (ce qui est reuni)}."""
    bloque, ok = [], []
    (ok if r["actif"] else bloque).append("mode auto " + ("activé" if r["actif"] else "désactivé sur ce poste"))
    e = etat or {}
    if not e.get("connexion_active"):
        bloque.append("imprimante non connectée")
    elif (e.get("liaison") or {}).get("ok") is False:
        bloque.append("imprimante injoignable")
    elif e.get("disponibilite") != "libre":
        bloque.append(f"imprimante non libre ({e.get('phrase') or e.get('disponibilite')})")
    else:
        ok.append("imprimante libre")
    if r["camera_obligatoire"]:
        if camera_ok:
            ok.append("caméra allumée")
        else:
            bloque.append("caméra éteinte ou absente (obligatoire en mode auto)")
    (ok if plat.get("ok") else bloque).append(plat.get("raison") or "plateau")
    return {"lancer": not bloque, "raisons": bloque, "ok": ok, "t": time.time()}
