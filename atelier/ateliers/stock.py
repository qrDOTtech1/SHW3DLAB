"""STOCK DE L'ATELIER : la section « Bobines » de chaque carte de l'onglet Atelier est le SEUL endroit ou le stock se gere
(ajout, chargement sur une machine, pesee, bobine vide, « j'ai racheté la même »). Les onglets Impression et Rentabilite
le lisent. Ce module ne fait que des calculs sur l'etat (cle "bobines", "historique", "matieres") : aucune imprimante
contactee, aucun acces reseau.

Champs d'une bobine (inchanges) : id, nom, marque, matiere, couleur, restant_g, initial_g, prix_kg, temp, atelier,
imprimante, emplacement. Ajoutes ici : vide_le (date ou la bobine a ete marquee vide), copie_de (bobine dupliquee).
Matieres : etat["matieres"] = {matiere: {buse, plateau, note}} ; sans entree, la valeur vient des bobines puis des
valeurs connues ci-dessous."""
from __future__ import annotations

import time
import uuid

MATIERES_CONNUES = {
    "PLA": {"buse": 220, "plateau": 60, "note": "facile, rigide ; ventilation à fond"},
    "PLA+": {"buse": 220, "plateau": 60, "note": "un peu plus résistant que le PLA"},
    "PETG": {"buse": 240, "plateau": 80, "note": "ventilation réduite, colle ou PEI texturé"},
    "TPU": {"buse": 225, "plateau": 50, "note": "souple : vitesse lente, pas dans l'AMS lite"},
    "ABS": {"buse": 250, "plateau": 100, "note": "enceinte fermée, ventilation coupée"},
    "ASA": {"buse": 255, "plateau": 100, "note": "comme l'ABS, résiste aux UV"},
}
SEUIL_PRESQUE_VIDE = 150.0
FREQUENTE_MIN = 3            # matiere consommee au moins 3 fois dans l'historique recent = « souvent utilisee »
HISTO_RECENT = 60


def _num(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def libelle_emplacement(b: dict, noms: dict) -> str:
    imp, e = b.get("imprimante"), b.get("emplacement")
    if not imp:
        return "en réserve"
    nom = noms.get(imp) or imp
    if e is None or e == "" or e == "externe":
        return f"porte-bobine {nom}"
    try:
        return f"AMS {int(e) + 1} · {nom}"
    except (TypeError, ValueError):
        return f"{nom} · {e}"


def bobine(etat: dict, bid: str) -> dict:
    for b in etat.get("bobines") or []:
        if isinstance(b, dict) and b.get("id") == bid:
            return b
    raise KeyError("bobine inconnue")


def _controle_atelier(b: dict, local: str):
    if (b.get("atelier") or local) != local:
        raise PermissionError(f"« {b.get('nom')} » appartient au stock d'un autre atelier : lecture seule ici")


def vue(etat: dict, local: str, seuil: float | None = None) -> dict:
    """Bobines de l'atelier du poste, avec emplacement lisible et alertes."""
    seuil = SEUIL_PRESQUE_VIDE if seuil is None else float(seuil)
    noms = {i.get("id"): i.get("nom") for i in etat.get("imprimantes") or [] if isinstance(i, dict)}
    bobs = [b for b in etat.get("bobines") or [] if isinstance(b, dict) and (b.get("atelier") or local) == local]
    out, alertes = [], []
    for b in bobs:
        r, ini = _num(b.get("restant_g")), _num(b.get("initial_g"), 1000.0) or 1000.0
        vide = r <= 0
        presque = 0 < r <= seuil
        out.append({"id": b.get("id"), "nom": b.get("nom"), "marque": b.get("marque"), "matiere": b.get("matiere"),
                    "couleur": b.get("couleur"), "restant_g": r, "initial_g": ini,
                    "pct": round(max(0.0, min(100.0, 100.0 * r / ini)), 1), "prix_kg": _num(b.get("prix_kg")),
                    "imprimante": b.get("imprimante"), "emplacement": b.get("emplacement"),
                    "emplacement_nom": libelle_emplacement(b, noms), "vide": vide, "presque_vide": presque,
                    "vide_le": b.get("vide_le")})
        if presque:
            alertes.append({"niveau": "attention", "bobine": b.get("id"),
                            "message": f"« {b.get('nom')} » presque vide : {r:.0f} g (seuil {seuil:.0f} g)."})
    # matieres souvent utilisees sans bobine utilisable
    mat_de = {b.get("nom"): str(b.get("matiere") or "PLA").upper() for b in bobs}
    compte: dict = {}
    for h in (etat.get("historique") or [])[-HISTO_RECENT:]:
        m = mat_de.get((h or {}).get("bobine"))
        if m:
            compte[m] = compte.get(m, 0) + 1
    dispo = {str(b.get("matiere") or "PLA").upper() for b in bobs if _num(b.get("restant_g")) > seuil}
    for m, n in sorted(compte.items()):
        if n >= FREQUENTE_MIN and m not in dispo:
            alertes.append({"niveau": "manque", "matiere": m,
                            "message": f"{m} souvent utilisé ({n} impressions récentes) mais aucune bobine au-dessus de {seuil:.0f} g."})
    out.sort(key=lambda x: (x["vide"], str(x["matiere"] or ""), str(x["nom"] or "")))
    machines = [{"id": i.get("id"), "nom": i.get("nom"), "ams": bool(i.get("ams"))}
                for i in etat.get("imprimantes") or [] if isinstance(i, dict) and (i.get("atelier") or local) == local]
    return {"atelier": local, "bobines": out, "alertes": alertes, "seuil_g": seuil, "machines": machines,
            "total_g": round(sum(x["restant_g"] for x in out)),
            "valeur": round(sum(x["restant_g"] / 1000 * x["prix_kg"] for x in out), 2)}


def nouvelle(etat: dict, p: dict, local: str) -> dict:
    """Ajoute une bobine au stock de l'atelier du poste : matiere, couleur, marque, poids (1 kg par defaut), prix."""
    mat = str(p.get("matiere") or "PLA").strip()[:20] or "PLA"
    poids = _num(p.get("poids_g") or p.get("initial_g"), 1000.0) or 1000.0
    if poids <= 0:
        raise ValueError("poids invalide")
    prix = _num(p.get("prix_kg"), 20.0)
    if prix < 0:
        raise ValueError("prix invalide")
    t = temperatures(etat, mat)
    b = {"id": "b" + uuid.uuid4().hex[:6], "nom": str(p.get("nom") or "").strip()[:60] or f"{mat} {str(p.get('couleur_nom') or '').strip()}".strip(),
         "marque": str(p.get("marque") or "?").strip()[:40] or "?", "matiere": mat,
         "couleur": str(p.get("couleur") or "#888888")[:9], "restant_g": round(poids, 1), "initial_g": round(poids, 1),
         "prix_kg": prix, "temp": [t["buse"], t["plateau"]], "atelier": local}
    etat.setdefault("bobines", []).append(b)
    return b


def dupliquer(etat: dict, bid: str, local: str) -> dict:
    """« J'ai racheté la même » : nouvelle bobine pleine, memes matiere/couleur/marque/prix, rangee en reserve."""
    src = bobine(etat, bid)
    _controle_atelier(src, local)
    ini = _num(src.get("initial_g"), 1000.0) or 1000.0
    b = {k: v for k, v in src.items() if k not in ("id", "imprimante", "emplacement", "vide_le", "copie_de")}
    b.update({"id": "b" + uuid.uuid4().hex[:6], "restant_g": ini, "initial_g": ini, "atelier": local, "copie_de": src.get("id")})
    etat["bobines"].append(b)
    return b


def marquer_vide(etat: dict, bid: str, local: str) -> dict:
    """Bobine finie : 0 g, dechargee de sa machine. Rien n'est supprime ni ajoute a l'historique de consommation."""
    b = bobine(etat, bid)
    _controle_atelier(b, local)
    b["restant_g"] = 0.0
    b["imprimante"], b["emplacement"] = None, None
    b["vide_le"] = time.strftime("%Y-%m-%d %H:%M")
    return b


def _temp_trancheur(m: str):
    """Temperatures par defaut du trancheur (atelier/noyau/slicer.py TEMP), utilisees au tranchage."""
    try:
        from atelier.noyau.slicer import TEMP
        t = TEMP.get(m)
        return (int(t[0]), int(t[1])) if t else None
    except Exception:
        return None


def temperatures(etat: dict, matiere: str) -> dict:
    """Ordre : reglage enregistre > temp des bobines de cette matiere > defaut du trancheur > valeurs connues.
    Toujours des nombres (jamais vide) ; "source" dit d'ou vient la valeur."""
    m = str(matiere or "PLA").upper()
    base = MATIERES_CONNUES.get(m) or {"buse": 220, "plateau": 60, "note": ""}
    s = (etat.get("matieres") or {}).get(m)
    if isinstance(s, dict) and _num(s.get("buse"), 0) > 0:
        return {"buse": int(_num(s.get("buse"), base["buse"])), "plateau": int(_num(s.get("plateau"), base["plateau"])),
                "note": s.get("note") or base.get("note", ""), "source": "enregistré"}
    for b in etat.get("bobines") or []:
        t = b.get("temp") if isinstance(b, dict) else None
        if str((b or {}).get("matiere") or "").upper() == m and isinstance(t, (list, tuple)) and len(t) == 2 and _num(t[0], 0) > 0:
            return {"buse": int(_num(t[0], base["buse"])), "plateau": int(_num(t[1], base["plateau"])),
                    "note": base.get("note", ""), "source": "bobines"}
    tr = _temp_trancheur(m)
    if tr:
        return {"buse": tr[0], "plateau": tr[1], "note": base.get("note", ""), "source": "trancheur"}
    return {**base, "source": "défaut"}


def matieres(etat: dict) -> list:
    noms = set(MATIERES_CONNUES) | {str(b.get("matiere") or "PLA").upper() for b in etat.get("bobines") or [] if isinstance(b, dict)} \
        | set((etat.get("matieres") or {}).keys())
    utilise = {}
    for b in etat.get("bobines") or []:
        if isinstance(b, dict):
            k = str(b.get("matiere") or "PLA").upper()
            utilise[k] = utilise.get(k, 0) + 1
    return [{"matiere": m, **temperatures(etat, m), "bobines": utilise.get(m, 0)} for m in sorted(noms)]


def corriger_bobine(etat: dict, bid: str, p: dict, local: str) -> dict:
    """Corrige la marque (et le nom / prix si fournis) d'une bobine de l'atelier du poste. Poids et historique inchanges."""
    b = bobine(etat, bid)
    _controle_atelier(b, local)
    if "marque" in p:
        b["marque"] = str(p.get("marque") or "").strip()[:40] or "?"
    if p.get("nom"):
        b["nom"] = str(p["nom"]).strip()[:60]
    if p.get("prix_kg") is not None and p.get("prix_kg") != "":
        x = _num(p.get("prix_kg"), -1)
        if x < 0:
            raise ValueError("prix invalide")
        b["prix_kg"] = x
    return b


def regler_matiere(etat: dict, p: dict, local: str) -> dict:
    """Temperatures d'une matiere ; recopiees dans le champ temp des bobines de cette matiere de l'atelier du poste."""
    m = str(p.get("matiere") or "").strip().upper()[:20]
    if not m:
        raise ValueError("matière manquante")
    buse, plateau = int(_num(p.get("buse"), -1)), int(_num(p.get("plateau"), -1))
    if not (150 <= buse <= 320) or not (0 <= plateau <= 130):
        raise ValueError("températures hors plage (buse 150-320 °C, plateau 0-130 °C)")
    etat.setdefault("matieres", {})[m] = {"buse": buse, "plateau": plateau, "note": str(p.get("note") or "")[:200]}
    for b in etat.get("bobines") or []:
        if isinstance(b, dict) and str(b.get("matiere") or "").upper() == m and (b.get("atelier") or local) == local:
            b["temp"] = [buse, plateau]
    return {"matiere": m, **etat["matieres"][m]}
