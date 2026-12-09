"""La liste « prete pour la boutique » : ce que la future boutique n'aura qu'a lire.

La boutique elle-meme n'existe pas encore. « Ajouter a la boutique » fige une fiche d'export (titre, prix, cout de revient
et marge du moment, delai, poids, generateur et reglages) dans rentabilite.boutique ; export JSON et CSV."""
from __future__ import annotations

import csv
import io
from datetime import datetime

from . import modele

FORMAT = "shw3dlab.boutique"
VERSION = 1

COLONNES = ["ref", "nom", "titre", "type_vente", "sur_commande", "lot_vente", "canal", "prix", "devise", "prix_plancher",
            "cout_decaisse_unite", "cout_complet_unite", "net_commande", "marge_pct", "marge_h_machine",
            "poids_piece_g", "dim_x_mm", "dim_y_mm", "dim_z_mm", "heures_machine_unite", "delai_fabrication_j",
            "matieres", "couleurs", "imprimante", "qualite", "stock_fini", "source_genre", "source_ref",
            "mesure_complete", "controles_forces", "ajoute_le", "mis_a_jour_le", "mots_cles", "description",
            "variantes_couleur", "rendus"]


def _r(x, n=2):
    return None if x is None else round(float(x), n)


def fiche(c: dict, a: dict, etat: dict, t: datetime, ajoute_le: str | None = None) -> dict:
    """Fiche d'export d'un candidat, figee a l'instant t a partir de son analyse."""
    cout, pr = a["cout"], a["prix"]
    res = a["resultat"] or a["resultat_conseille"]
    m = next((x for x in c.get("mesures") or [] if x.get("id") == (cout.get("mesure") or {}).get("id")), None) or {}
    matieres = []
    for pl in m.get("plateaux") or []:
        b = modele.bobine(etat, pl.get("bobine")) or {}
        g = (cout.get("grammes_jeu_par_bobine") or {}).get(str(pl.get("bobine") or "?"))
        if not any(x["bobine"] == pl.get("bobine") for x in matieres):
            matieres.append({"bobine": pl.get("bobine"), "nom": b.get("nom") or pl.get("bobine_nom"),
                             "matiere": b.get("matiere") or pl.get("matiere"), "couleur": b.get("couleur"),
                             "g_piece": _r(g / cout["pieces"], 2) if g and cout.get("pieces") else None})
    poids = sum(x["g_piece"] or 0 for x in matieres) or None
    cap = a.get("capacite")
    return {
        "ref": c["id"], "nom": c["nom"], "titre": c["fiche"].get("titre") or c["nom"],
        "description": c["fiche"].get("description", ""), "entretien": c["fiche"].get("entretien", ""),
        "mots_cles": [x.strip() for x in (c["fiche"].get("mots_cles") or "").replace(";", ",").split(",") if x.strip()],
        "type_vente": c.get("type_vente", "standard"), "sur_commande": c.get("type_vente") == "personnalise" or a["stock"]["fini"] <= 0,
        "lot_vente": a["lot_vente"], "canal": a["canal"]["id"], "devise": "EUR",
        "prix": pr["fixe"], "prix_par_canal": dict(c.get("prix") or {}), "prix_plancher": _r(pr["plancher"]),
        "prix_conseille": _r(pr["conseille"]),
        "cout_revient": ({"decaisse_unite": _r(cout["unite"]["decaisse"], 4), "complet_unite": _r(cout["unite"]["complet"], 4),
                          "decaisse_commande": _r(cout["commande"]["decaisse"], 4), "complet_commande": _r(cout["commande"]["complet"], 4),
                          "taux_echec_pct": _r(cout["taux_echec"]["pct"], 1), "taux_echec_nature": cout["taux_echec"]["nature"],
                          "mesure_complete": bool(cout["complet"]), "mesure_origine": (cout.get("mesure") or {}).get("origine"),
                          "mesure_date": (cout.get("mesure") or {}).get("date")} if cout["disponible"] else None),
        "net_commande": _r(res["net"]) if res and a["base_resultat"] == "fixe" else None,
        "marge_pct": _r(res["marge_pct"], 1) if res and a["base_resultat"] == "fixe" else None,
        "marge_h_machine": _r(res["marge_h_machine"]) if res and a["base_resultat"] == "fixe" else None,
        "fabrication": {"heures_machine_unite": _r(cout.get("heures_machine_unite"), 3), "poids_piece_g": _r(poids),
                        "dimensions_mm": m.get("dimensions_mm"), "qualite": m.get("qualite"),
                        "imprimante": a["imprimante"], "matieres": matieres,
                        "delai_fabrication_j": cap["jours_pour_un_lot"] if cap else None,
                        "delai_nature": "hypothese" if cap else "manquant", "impression": c.get("impression") or {}},
        "source": c.get("source"), "stock_fini": a["stock"]["fini"], "photo": bool(c.get("photo")),
        "droits_verifies": bool(c.get("droits_verifies")), "droits_note": c.get("droits_note", ""),
        "controles_forces": list(c.get("controles_forces") or []),
        "rendus": list(c.get("rendus") or []), "variantes_couleur": list(c.get("variantes_couleur") or []),
        "ajoute_le": ajoute_le or modele.maintenant_txt(t), "mis_a_jour_le": modele.maintenant_txt(t),
    }


def ajouter(rent: dict, c: dict, a: dict, etat: dict, t: datetime, forcer: bool = False, raison: str = "") -> dict:
    """Place le candidat dans la liste prete pour la boutique. Refuse si la liste de controle n'est pas complete, sauf
    forcer=True avec une raison : les cases forcees sont alors inscrites dans la fiche (on sait ce qu'on a assume)."""
    ctl = a["controle"]
    manquantes = [x for x in ctl["cases"] if not x["ok"]]
    if manquantes and not forcer:
        raise PermissionError("Pas encore prêt pour la boutique : " + " ; ".join(x["label"] for x in manquantes))
    if manquantes and not str(raison or "").strip():
        raise ValueError("pour forcer l'ajout, indique la raison (elle est gardée dans la fiche)")
    if not c.get("prix", {}).get(a["canal"]["id"]):
        raise PermissionError("Impossible d'ajouter à la boutique sans prix fixé.")
    if manquantes:
        deja = {f.get("cle") for f in c.get("controles_forces") or []}
        for x in manquantes:
            if x["cle"] not in deja:
                c.setdefault("controles_forces", []).append({"cle": x["cle"], "label": x["label"], "raison": str(raison).strip()[:300],
                                                             "le": modele.maintenant_txt(t)})
    c["statut"] = "boutique"
    c["date"] = modele.maintenant_txt(t)
    ancien = next((x for x in rent["boutique"] if x.get("ref") == c["id"]), None)
    f = fiche(c, a, etat, t, ajoute_le=(ancien or {}).get("ajoute_le"))
    rent["boutique"] = [x for x in rent["boutique"] if x.get("ref") != c["id"]] + [f]
    return f


def retirer(rent: dict, c: dict | None, ref: str, t: datetime, raison: str = "") -> bool:
    avant = len(rent["boutique"])
    rent["boutique"] = [x for x in rent["boutique"] if x.get("ref") != ref]
    if c and c.get("statut") == "boutique":
        c["statut"] = "actif"
        c["raison"] = str(raison or "")[:300]
        c["date"] = modele.maintenant_txt(t)
    return len(rent["boutique"]) < avant


def derive(entree: dict, a: dict | None) -> dict:
    """Ecart entre la fiche figee et la situation d'aujourd'hui (hausse de cout, prix passe sous le plancher)."""
    if not a or not a["cout"]["disponible"]:
        return {"connue": False, "alerte": None}
    avant = (entree.get("cout_revient") or {}).get("complet_unite")
    apres = a["cout"]["unite"]["complet"]
    p, plancher = entree.get("prix"), a["prix"]["plancher"]
    alerte = None
    if p and plancher and p < plancher - 0.005:
        alerte = f"Le prix en boutique ({p:.2f} EUR) est passé sous le prix plancher actuel ({plancher:.2f} EUR)."
    elif avant and apres > avant * 1.05:
        alerte = f"Le coût de revient a augmenté de {100 * (apres / avant - 1):.0f} % depuis l'ajout : mets la fiche à jour."
    return {"connue": True, "cout_complet_avant": avant, "cout_complet_maintenant": apres,
            "ecart_pct": 100.0 * (apres / avant - 1) if avant else None, "plancher_maintenant": plancher, "alerte": alerte}


def export_json(rent: dict, t: datetime) -> dict:
    return {"format": FORMAT, "version": VERSION, "genere_le": modele.maintenant_txt(t), "devise": "EUR",
            "note": "Coûts et marges calculés par SHW 3DLAB à la date de chaque fiche. Document interne : ne pas publier tel quel.",
            "produits": list(rent.get("boutique") or [])}


def export_csv(rent: dict, sep: str = ";") -> str:
    """CSV a plat (une ligne par produit). Separateur ';' par defaut (tableurs francais), decimales avec un point."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(COLONNES)
    for e in rent.get("boutique") or []:
        fab, cr = e.get("fabrication") or {}, e.get("cout_revient") or {}
        dims = (fab.get("dimensions_mm") or [None, None, None]) + [None, None, None]
        mats = fab.get("matieres") or []
        ligne = {
            "ref": e.get("ref"), "nom": e.get("nom"), "titre": e.get("titre"), "type_vente": e.get("type_vente"),
            "sur_commande": "oui" if e.get("sur_commande") else "non", "lot_vente": e.get("lot_vente"), "canal": e.get("canal"),
            "prix": e.get("prix"), "devise": e.get("devise", "EUR"), "prix_plancher": e.get("prix_plancher"),
            "cout_decaisse_unite": cr.get("decaisse_unite"), "cout_complet_unite": cr.get("complet_unite"),
            "net_commande": e.get("net_commande"), "marge_pct": e.get("marge_pct"), "marge_h_machine": e.get("marge_h_machine"),
            "poids_piece_g": fab.get("poids_piece_g"), "dim_x_mm": dims[0], "dim_y_mm": dims[1], "dim_z_mm": dims[2],
            "heures_machine_unite": fab.get("heures_machine_unite"), "delai_fabrication_j": fab.get("delai_fabrication_j"),
            "matieres": ", ".join(sorted({str(m.get("matiere")) for m in mats if m.get("matiere")})),
            "couleurs": ", ".join(str(m.get("nom")) for m in mats if m.get("nom")),
            "imprimante": (fab.get("imprimante") or {}).get("nom"), "qualite": fab.get("qualite"),
            "stock_fini": e.get("stock_fini"), "source_genre": (e.get("source") or {}).get("genre"),
            "source_ref": (e.get("source") or {}).get("ref"),
            "mesure_complete": "oui" if cr.get("mesure_complete") else "non",
            "controles_forces": ", ".join(str(f.get("cle")) for f in e.get("controles_forces") or []),
            "ajoute_le": e.get("ajoute_le"), "mis_a_jour_le": e.get("mis_a_jour_le"),
            "mots_cles": ", ".join(e.get("mots_cles") or []),
            "description": (e.get("description") or "").replace("\r", " ").replace("\n", " "),
            "variantes_couleur": ", ".join(str(v.get("nom") or v.get("couleur")) for v in e.get("variantes_couleur") or []),
            "rendus": " ".join(str(r) for r in e.get("rendus") or []),
        }
        w.writerow(["" if ligne[k] is None else ligne[k] for k in COLONNES])
    return buf.getvalue()
