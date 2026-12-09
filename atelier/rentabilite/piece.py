"""PRIX D'UNE PIECE de la galerie (onglet Impression) ou d'un plateau prepare (Creation 3D -> onglet Imprimer).

Aucun calcul n'est refait ici : une carte de la galerie devient une MESURE (temps et grammes lus dans le fichier
tranche), rattachee a un candidat (celui deja suivi dans Rentabilite pour ce fichier, sinon un candidat ephemere qui
n'est enregistre nulle part), et c'est candidats.analyser (couts.cout_revient + prix.prix_conseille + prix.resultat)
qui donne le cout reel, le prix conseille et la marge par heure machine. Le module garde donc les memes natures, les
memes alertes et le meme taux d'echec moyen que l'onglet Rentabilite.

« Ajouter a la boutique » prepare une fiche au format de boutique.py (la boutique elle-meme n'existe pas encore) :
le candidat est cree ou complete (mesure, prix conseille arrondi si aucun prix n'est fixe, rendus, variantes de
couleur selon le stock de bobines) puis boutique.ajouter le fige dans rentabilite.boutique."""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from pathlib import Path

from . import boutique, candidats as mcand, journal, modele, prix as mprix

_NOM_GCODE = re.compile(r"^(?P<plateau>.+)_(?P<qualite>[a-z]+)\.gcode$")
RAISON_GALERIE = ("Préparée depuis la galerie : liste de contrôle à terminer dans l'onglet Rentabilité "
                  "(fiche, photo, droits, impression éprouvée).")


def _json(f: Path, defaut):
    try:
        return json.loads(Path(f).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return defaut


def pieces_du_job(dossier: Path) -> int:
    """Nombre de pieces vendables d'un travail de l'atelier (elements.json), 1 si inconnu (fichier venu d'ailleurs)."""
    els = _json(Path(dossier) / "elements.json", [])
    if isinstance(els, list):
        n = len({e.get("piece") for e in els if isinstance(e, dict) and e.get("piece") is not None})
        if n:
            return n
    return 1


def imprimante_pour(etat: dict, compatibles: list | None, machine: str | None = None) -> str | None:
    """Imprimante du parc qui imprimera ce fichier : la premiere enregistree dont le modele est compatible."""
    for p in modele.imprimantes(etat):
        if p.get("modele") and p["modele"] in (compatibles or []):
            return p["id"]
    return None


def mesure_carte(carte: dict, jobs_dir: Path, etat: dict) -> dict | None:
    """Carte de la galerie (galerie.lister) -> mesure de candidat. None si le fichier ne dit ni son temps ni ses grammes
    (G-code Cura dont les grammes sont encore en calcul : la carte se rechiffre au rechargement)."""
    if not carte.get("temps_s") or carte.get("grammes") is None:
        return None
    dossier = Path(jobs_dir) / str(carte.get("job") or "")
    m = _NOM_GCODE.match(str(carte.get("fichier") or ""))
    plateau = m["plateau"] if m else Path(str(carte.get("fichier") or "plateau")).stem.split(".")[0]
    bobine = None
    for p in _json(dossier / "plateaux.json", []) or []:
        if isinstance(p, dict) and str(p.get("id")) == plateau:
            bobine = p.get("bobine")
    if not bobine:                                        # fichier venu d'ailleurs : bobine du stock de meme matiere et couleur
        bobine = bobine_probable(etat, carte.get("matiere"), (carte.get("couleurs") or [None])[0])
    b = modele.bobine(etat, bobine) or {}
    return {"origine": "tranchage", "job": carte.get("job"), "qualite": m["qualite"] if m else None,
            "imprimante": imprimante_pour(etat, carte.get("compatibles"), carte.get("machine")),
            "pieces": pieces_du_job(dossier), "complet": True, "multicolore": len(carte.get("couleurs") or []) > 1,
            "plateaux": [{"id": re.sub(r"[^A-Za-z0-9_-]", "_", plateau)[:40] or "plateau", "temps_s": int(carte["temps_s"]),
                          "filament_g": float(carte["grammes"]), "bobine": bobine, "bobine_nom": b.get("nom", ""),
                          "matiere": b.get("matiere") or carte.get("matiere") or "", "prix_kg": b.get("prix_kg"),
                          "gcode": carte.get("fichier")}],
            "note": "Temps et grammes lus dans l'en-tête du fichier tranché (estimation du trancheur)."}


def _ecart(a: str | None, b: str | None) -> float:
    try:
        ra, rb = [int(a.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)], [int(b.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
        return float(sum((x - y) ** 2 for x, y in zip(ra, rb)))
    except (AttributeError, TypeError, ValueError, IndexError):
        return 1e9


def bobine_probable(etat: dict, matiere: str | None, couleur: str | None) -> str | None:
    mat = str(matiere or "").split(",")[0].strip().upper()
    cands = [b for b in etat.get("bobines", []) if not mat or str(b.get("matiere") or "").upper() == mat]
    if not cands:
        return None
    return min(cands, key=lambda b: _ecart(b.get("couleur"), couleur)).get("id")


def candidat_du_fichier(rent: dict, job: str, fichier: str) -> dict | None:
    """Le candidat Rentabilite deja rattache a ce fichier (cree par « Ajouter a la boutique » ou a la main)."""
    for c in (rent.get("candidats") or {}).values():
        p = (c.get("source") or {}).get("params") or {}
        if p.get("job") == job and p.get("fichier") == fichier:
            return c
    return None


def _ephemere(nom: str, job: str, fichier: str, mesure: dict, t: datetime) -> dict:
    c = mcand.nouveau({"nom": nom or fichier, "source": {"genre": "libre", "ref": job,
                                                          "params": {"job": job, "fichier": fichier}}}, t)
    mcand.ajouter_mesure(c, mesure, t)
    return c


def chiffrer(etat: dict, rent_brut, mesure: dict | None, t: datetime, job: str, fichier: str, nom: str = "",
             agg: dict | None = None) -> dict:
    """Cout reel d'une piece (matiere, electricite, usure, taux d'echec moyen), prix conseille et marge par heure machine.
    Si le fichier est deja suivi dans Rentabilite, c'est SON analyse (prix fixe, journal) qui est rendue."""
    rent = modele.normaliser(copy.deepcopy(rent_brut))
    suivi = candidat_du_fichier(rent, job, fichier)
    if suivi is None and mesure is None:
        return {"disponible": False, "suivi": None,
                "message": "Temps ou grammes du fichier encore inconnus (calcul en cours) : recharge dans un instant."}
    c = copy.deepcopy(suivi) if suivi else _ephemere(nom, job, fichier, mesure, t)
    rent["candidats"] = dict(rent["candidats"], **{c["id"]: c})
    agg = agg if agg is not None else journal.agreger(rent, etat, t)
    a = mcand.analyser(c, etat, rent, agg, t, detail=False)
    return resume(a, suivi)


def resume(a: dict, suivi: dict | None = None) -> dict:
    cout, pr = a["cout"], a["prix"]
    out = {"disponible": bool(cout["disponible"]), "suivi": ({"id": suivi["id"], "statut": suivi.get("statut"),
                                                               "etape": a["etape_label"]} if suivi else None),
           "alertes": [x for x in a["alertes"] if x.get("niveau") in ("bloquant", "attention")][:4]}
    if not cout["disponible"]:
        out["message"] = next((x["message"] for x in a["alertes"] if x.get("niveau") == "bloquant"), "coût indisponible")
        return out
    u = cout["unite"]
    ref = a["resultat"] or a["resultat_conseille"]
    out.update({
        "pieces": cout["pieces"], "imprimante": a["imprimante"], "canal": {"id": a["canal"]["id"], "nom": a["canal"]["nom"]},
        "cout": {"matiere": u["matiere"], "electricite": u["energie"], "usure": u["machine"],
                 "amortissement": u["amortissement"], "usure_seule": u["usure"], "impression": u["impression"],
                 "decaisse": u["decaisse"], "complet": u["complet"],
                 "taux_echec_pct": cout["taux_echec"]["pct"], "taux_echec_nature": cout["taux_echec"]["nature"],
                 "grammes": cout["grammes_unite"], "heures_machine": cout["heures_machine_unite"]},
        "prix_conseille": pr["conseille"], "prix_plancher": pr["plancher"], "prix_fixe": pr["fixe"],
        "marge_cible_pct": pr["marge_cible_pct"], "arrondis": pr["arrondis"],
        "base": a["base_resultat"], "marge_h_machine": a["marge_h_machine"],
        "marge_pct": ref["marge_pct"] if ref else None, "net": ref["net"] if ref else None,
        "formule": "coûts de Rentabilité (couts.cout_revient) ; prix tel que net = marge cible x prix (prix.prix_conseille) ; "
                   "marge par heure machine = net / heures machine (prix.resultat)",
    })
    return out


def variantes_couleur(etat: dict, mesure: dict | None, pieces: int = 1, couleurs: list | None = None) -> list:
    """Couleurs proposables d'apres le stock : chaque bobine de la meme matiere qui peut fabriquer au moins une piece
    (machine et emplacement AMS compris, pour que Hugo sache ce qui est charge). Les plus fournies d'abord."""
    pls = (mesure or {}).get("plateaux") or []
    matiere = next((str(p.get("matiere") or "").upper() for p in pls if p.get("matiere")), "")
    g = sum(float(p.get("filament_g") or 0) for p in pls) / max(1, int(pieces or 1))
    reserve = 0.0
    out = []
    for b in etat.get("bobines", []):
        if matiere and str(b.get("matiere") or "").upper() != matiere:
            continue
        restant = float(modele.num(b.get("restant_g"), 0.0) or 0.0)
        faisables = int((restant - reserve) // g) if g > 0 else None
        out.append({"bobine": b.get("id"), "nom": b.get("nom"), "matiere": b.get("matiere"), "couleur": b.get("couleur"),
                    "restant_g": restant, "pieces_faisables": faisables, "disponible": faisables is None or faisables >= 1,
                    "imprimante": b.get("imprimante"), "emplacement": b.get("emplacement"),
                    "chargee": bool(b.get("imprimante") and b.get("emplacement"))})
    out.sort(key=lambda x: (not x["disponible"], not x["chargee"], -(x["restant_g"] or 0)))
    return out


def preparer_boutique(rent: dict, etat: dict, mesure: dict | None, t: datetime, job: str, fichier: str, nom: str,
                      rendus: list | None = None, variantes: list | None = None, description: str = "",
                      prix: float | None = None) -> dict:
    """Cree ou complete le candidat du fichier puis le place dans la liste boutique (format boutique.py). Ecrit dans
    `rent` (cle rentabilite, a enregistrer par l'appelant). La liste de controle incomplete est FORCEE avec une raison
    explicite, inscrite dans la fiche : on sait ce qui reste a faire."""
    c = candidat_du_fichier(rent, job, fichier)
    if c is None:
        if mesure is None:
            raise ValueError("temps ou grammes du fichier inconnus : impossible de chiffrer la pièce pour la boutique")
        c = _ephemere(nom, job, fichier, mesure, t)
        rent["candidats"][c["id"]] = c
    elif mesure is not None and not c.get("mesures"):
        mcand.ajouter_mesure(c, mesure, t)
    if description:
        c["fiche"]["description"] = str(description).strip()[:mcand.FICHE.get("description", 2000)]
    if not c["fiche"].get("titre"):
        c["fiche"]["titre"] = c["nom"][:mcand.FICHE.get("titre", 140)]
    c["rendus"] = [str(r)[:300] for r in (rendus or c.get("rendus") or [])][:12]
    if variantes is not None:
        c["variantes_couleur"] = [{k: v.get(k) for k in ("bobine", "nom", "matiere", "couleur", "restant_g",
                                                          "pieces_faisables", "imprimante", "emplacement")}
                                  for v in variantes if isinstance(v, dict)][:16]
    agg = journal.agreger(rent, etat, t)
    a = mcand.analyser(c, etat, rent, agg, t, detail=False)
    canal = a["canal"]["id"]
    p = modele.num(prix)
    if p and p > 0:
        c["prix"][canal] = round(p, 2)
    elif not c["prix"].get(canal):
        if a["prix"]["conseille"] is None:
            raise PermissionError("Prix conseillé incalculable (coût indisponible ou marge inatteignable) : "
                                  "fixe un prix dans l'onglet Rentabilité.")
        arr = [x["prix"] for x in a["prix"]["arrondis"] if x.get("prix") and x["prix"] >= a["prix"]["conseille"] - 0.005]
        c["prix"][canal] = round(min(arr) if arr else a["prix"]["conseille"], 2)
    a = mcand.analyser(c, etat, rent, agg, t, detail=False)
    manque = [x for x in a["controle"]["cases"] if not x["ok"]]
    f = boutique.ajouter(rent, c, a, etat, t, forcer=bool(manque), raison=RAISON_GALERIE if manque else "")
    return {"fiche": f, "candidat": c["id"], "a_terminer": [x["label"] for x in manque], "resume": resume(a, c)}


__all__ = ["chiffrer", "mesure_carte", "preparer_boutique", "variantes_couleur", "candidat_du_fichier", "resume",
           "pieces_du_job", "imprimante_pour", "bobine_probable", "mprix"]
