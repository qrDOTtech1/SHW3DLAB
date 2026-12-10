"""SUIVI DES BOBINES PAR LE POIDS : quelle bobine est chargee ou (machine + emplacement AMS ou porte-bobine), combien de
grammes il lui reste, decompte a chaque impression terminee, alerte avant lancement, alerte de rachat.

Le stock reste celui de l'onglet Atelier (section Bobines) (cle "bobines" de l'etat : id, nom, matiere, couleur, restant_g, initial_g,
prix_kg) et l'historique celui de /api/consommer : la carte Consommables de Rentabilite (stock.py) voit donc les
memes grammes, le meme rythme et les memes courses. Ce module ajoute seulement deux champs a une bobine :
    imprimante   id de l'imprimante (onglet Impression) ou elle est chargee, ou None
    emplacement  "0".."15" (emplacement du changeur, compte a partir de 0 comme l'AMS) ou "externe"
Les seuils (reserve, fin de bobine) sont les reglages de Rentabilite (reserve_bobine_g, seuil_fin_bobine_g).
Python pur : aucun acces reseau, aucune imprimante contactee."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from atelier.rentabilite import modele as rmod

MARGE = 1.05                         # 5 % de marge sur l'estimation du trancheur avant de dire « ca tient »


def emplacement_txt(v) -> str | None:
    if v is None or v == "":
        return None
    s = str(v).strip().lower()
    if s in ("externe", "ext", "254"):
        return "externe"
    if re.fullmatch(r"\d{1,2}", s) and 0 <= int(s) < 16:
        return str(int(s))
    raise ValueError(f"emplacement invalide : {v!r} (numéro à partir de 0, ou « externe »)")


def libelle_emplacement(e: str | None) -> str:
    if e is None:
        return "non chargée"
    return "bobine externe" if e == "externe" else f"emplacement {int(e) + 1}"


def affecter(etat: dict, bid: str, imprimante: str | None, emplacement, atelier_machine: str | None = None,
             atelier_local: str | None = None) -> dict:
    """Charge la bobine `bid` sur (imprimante, emplacement). L'ancienne bobine de cet emplacement est dechargee
    (une place = une bobine). imprimante None = bobine rangee.
    atelier_machine : atelier de l'imprimante ; une bobine d'un autre atelier ne peut pas y etre chargee."""
    b = rmod.bobine(etat, bid)
    if not b:
        raise KeyError("bobine inconnue")
    if imprimante and atelier_machine and (b.get("atelier") or atelier_local or atelier_machine) != atelier_machine:
        raise ValueError(f"« {b.get('nom')} » appartient au stock d'un autre atelier : elle ne peut pas être chargée sur "
                         "cette machine")
    emp = emplacement_txt(emplacement) if imprimante else None
    if imprimante and emp is None:
        emp = "externe"
    if imprimante:
        connues = {i.get("id") for i in etat.get("imprimantes") or [] if isinstance(i, dict)}
        if connues and imprimante not in connues:
            raise KeyError("imprimante inconnue")
        for x in etat.get("bobines", []):
            if x is not b and x.get("imprimante") == imprimante and x.get("emplacement") == emp:
                x["imprimante"], x["emplacement"] = None, None
    b["imprimante"], b["emplacement"] = (imprimante or None), emp
    return b


def chargee(etat: dict, imprimante: str, emplacement) -> dict | None:
    try:
        emp = emplacement_txt(emplacement)
    except ValueError:
        return None
    return next((b for b in etat.get("bobines", []) if b.get("imprimante") == imprimante and b.get("emplacement") == emp),
                None)


def _json(f: Path, defaut):
    try:
        return json.loads(Path(f).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return defaut


def besoins(etat: dict, imprimante: str | None, jobs_dir: Path | None = None, job: str | None = None,
            fichier: str | None = None, correspondance: list | None = None, grammes_total: float | None = None,
            matiere: str | None = None) -> list:
    """Grammes que l'impression va prendre, bobine par bobine.
    1. correspondance du recapitulatif de lancement (filament du fichier -> emplacement) : la bobine chargee la ;
    2. plateau d'un travail de l'atelier (plateaux.json) : la bobine choisie au tranchage ;
    3. sinon la bobine chargee sur la machine (externe, ou la seule chargee)."""
    out = []
    for ligne in correspondance or []:
        if not isinstance(ligne, dict) or ligne.get("vers") is None:
            continue
        b = chargee(etat, imprimante, ligne["vers"]) if imprimante else None
        out.append({"bobine": (b or {}).get("id"), "nom": (b or {}).get("nom"), "grammes": rmod.num(ligne.get("grammes")),
                    "matiere": ligne.get("type"), "couleur": ligne.get("couleur"),
                    "emplacement": emplacement_txt(ligne["vers"]), "source": "correspondance"})
    if out:
        return out
    g = rmod.num(grammes_total)
    bid = None
    if jobs_dir and job and fichier:
        m = re.match(r"^(?P<plateau>.+)_[a-z]+\.gcode$", fichier)
        if m:
            for p in _json(Path(jobs_dir) / job / "plateaux.json", []) or []:
                if isinstance(p, dict) and str(p.get("id")) == m["plateau"]:
                    bid = p.get("bobine")
    source = "tranchage" if bid else None
    if not bid and imprimante:
        sur = [b for b in etat.get("bobines", []) if b.get("imprimante") == imprimante]
        ext = next((b for b in sur if b.get("emplacement") == "externe"), None)
        b = ext or (sur[0] if len(sur) == 1 else None)
        bid, source = (b or {}).get("id"), ("machine" if b else None)
    b = rmod.bobine(etat, bid) or {}
    return [{"bobine": b.get("id"), "nom": b.get("nom"), "grammes": g, "matiere": b.get("matiere") or matiere,
             "couleur": b.get("couleur"), "emplacement": b.get("emplacement"), "source": source or "inconnue"}]


def verifier(etat: dict, rent, liste: list, atelier: str | None = None, atelier_local: str | None = None) -> dict:
    """Avant lancement : la piece tient-elle dans le reste de chaque bobine ? Et que restera-t-il (alerte de rachat) ?
    Ne bloque rien : ce sont des avertissements pour l'utilisateur, qui decide.
    atelier : atelier de la machine visee ; seul SON stock compte (une bobine d'un autre atelier = « ne tient pas »).
    Atelier a stock illimite (partenaire Nico) : tout tient, jamais de refus faute de matiere."""
    rent = rmod.normaliser(rent)
    reserve = rmod.hyp(rent, "reserve_bobine_g", 0.0) or 0.0
    seuil = rmod.hyp(rent, "seuil_fin_bobine_g", 150.0) or 0.0
    alertes, lignes = [], []
    if atelier == "nico":
        return {"ok": True, "illimite": True, "lignes": [{**x, "restant_g": None, "apres_g": None, "tient": True}
                                                         for x in liste],
                "alertes": [], "reserve_g": reserve, "seuil_fin_g": seuil}
    for x in liste:
        b = rmod.bobine(etat, x.get("bobine"))
        g = rmod.num(x.get("grammes"))
        if b and atelier and (b.get("atelier") or atelier_local or atelier) != atelier:
            alertes.append({"niveau": "attention", "code": "ne_tient_pas", "bobine": b.get("id"),
                            "message": f"« {b.get('nom')} » est dans le stock d'un autre atelier : elle n'est pas "
                                       "disponible pour cette machine."})
            lignes.append({**x, "restant_g": None, "apres_g": None, "tient": False})
            continue
        if not b:
            alertes.append({"niveau": "info", "code": "bobine_inconnue",
                            "message": f"Bobine de {x.get('matiere') or 'filament'} "
                                       f"({libelle_emplacement(x.get('emplacement'))}) non déclarée dans le stock : "
                                       "son poids n'est pas suivi. Indique quelle bobine est chargée (onglet Impression)."})
            lignes.append({**x, "restant_g": None, "apres_g": None, "tient": None})
            continue
        restant = float(rmod.num(b.get("restant_g"), 0.0) or 0.0)
        if g is None:
            alertes.append({"niveau": "info", "code": "grammes_inconnus",
                            "message": f"Grammes de l'impression inconnus : impossible de vérifier « {b.get('nom')} »."})
            lignes.append({**x, "restant_g": restant, "apres_g": None, "tient": None})
            continue
        apres = restant - g
        tient = restant - reserve >= g * MARGE
        if not tient:
            alertes.append({"niveau": "attention", "code": "ne_tient_pas", "bobine": b.get("id"),
                            "message": f"La pièce demande {g:.0f} g (+5 %) mais « {b.get('nom')} » n'a plus que "
                                       f"{restant:.0f} g{f' (dont {reserve:.0f} g de réserve)' if reserve else ''} : "
                                       "risque de fin de bobine en cours d'impression. Change de bobine ou pèse-la."})
        elif apres <= seuil:
            alertes.append({"niveau": "info", "code": "rachat", "bobine": b.get("id"),
                            "message": f"Après cette impression, « {b.get('nom')} » descendra à {apres:.0f} g "
                                       f"(seuil de fin de bobine {seuil:.0f} g) : prévoir le rachat."})
        lignes.append({**x, "restant_g": restant, "apres_g": apres, "tient": tient})
    return {"ok": not any(a["code"] == "ne_tient_pas" for a in alertes), "lignes": lignes, "alertes": alertes,
            "reserve_g": reserve, "seuil_fin_g": seuil}


def deduire(etat: dict, liste: list, libelle: str, ref: str, t: datetime, facteur: float = 1.0) -> list:
    """Decompte les grammes (x facteur : 1 = impression terminee, progression atteinte si arretee) comme /api/consommer :
    restant borne a 0 et ligne d'historique avec l'id de bobine (lue par le rythme de Rentabilite)."""
    faites = []
    f = max(0.0, min(1.0, float(facteur)))
    for x in liste:
        b = rmod.bobine(etat, x.get("bobine"))
        g = rmod.num(x.get("grammes"))
        if not b or not g or f <= 0:
            continue
        g = round(g * f, 1)
        b["restant_g"] = round(max(0.0, float(b.get("restant_g", 0) or 0) - g), 1)
        etat.setdefault("historique", []).append({"t": rmod.maintenant_txt(t), "bobine": b.get("nom"), "g": g,
                                                  "libelle": f"Impression suivie : {libelle}"[:120],
                                                  "bobine_id": b.get("id"), "suivi": ref})
        faites.append({"bobine": b.get("id"), "nom": b.get("nom"), "g": g, "restant_g": b["restant_g"]})
    return faites


def etat_bobines(etat: dict, rent) -> dict:
    """Vue de l'onglet : chaque bobine avec sa machine, son emplacement, son poids et l'alerte de rachat."""
    rent = rmod.normaliser(rent)
    seuil = rmod.hyp(rent, "seuil_fin_bobine_g", 150.0) or 0.0
    noms = {i.get("id"): i.get("nom") for i in etat.get("imprimantes") or [] if isinstance(i, dict)}
    out, rachat = [], []
    for b in etat.get("bobines", []):
        r = float(rmod.num(b.get("restant_g"), 0.0) or 0.0)
        ini = float(rmod.num(b.get("initial_g"), 0.0) or 0.0) or 1000.0
        a_racheter = r <= seuil
        ligne = {"id": b.get("id"), "nom": b.get("nom"), "matiere": b.get("matiere"), "couleur": b.get("couleur"),
                 "restant_g": r, "initial_g": ini, "pct": round(100.0 * r / ini, 1), "imprimante": b.get("imprimante"),
                 "imprimante_nom": noms.get(b.get("imprimante")), "emplacement": b.get("emplacement"),
                 "emplacement_nom": libelle_emplacement(b.get("emplacement")), "a_racheter": a_racheter}
        out.append(ligne)
        if a_racheter:
            rachat.append({"bobine": b.get("id"), "message": f"« {b.get('nom')} » : {r:.0f} g restants "
                                                             f"(seuil {seuil:.0f} g) : à racheter."})
    return {"bobines": out, "rachat": rachat, "seuil_fin_g": seuil}
