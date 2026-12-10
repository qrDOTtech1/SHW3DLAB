"""Structure de la cle "rentabilite" de l'etat local, hypotheses, canaux de vente et imprimantes."""
from __future__ import annotations

import copy
import uuid
from datetime import datetime

VERSION = 1

NATURES = {
    "tranchage": "estimation du trancheur (temps et grammes d'un G-code reel de l'atelier)",
    "mesure": "constate dans l'atelier (journal des impressions et des ventes, pesee, saisie d'une valeur reelle)",
    "saisie": "donnee de l'atelier saisie par l'utilisateur (onglet Atelier, Reglages de couts, fiche du candidat)",
    "calcul": "resultat d'une formule affichee",
    "hypothese": "supposition saisie par l'utilisateur, modifiable",
    "reglage": "choix de fonctionnement (seuil, limite), modifiable",
    "a_confirmer": "valeur par defaut de l'application, jamais validee par l'utilisateur",
    "manquant": "donnee absente : le calcul la compte pour zero et le signale",
}

# cle -> (defaut, genre, unite, libelle, aide). defaut None = inconnu tant que l'utilisateur n'a rien saisi.
HYPOTHESES = {
    "taux_echec_pct": (None, "hypothese", "%", "Taux d'échec supposé des impressions",
                       "Part des pièces jetées. Remplacé par le taux réel du journal dès qu'il y a assez de pièces déclarées."),
    "cotisations_pct": (None, "hypothese", "%", "Cotisations et impôts sur le chiffre d'affaires",
                        "Taux appliqué à tout ce qui est encaissé. Vide = non compté : les nets affichés sont avant charges."),
    "min_plateau": (None, "hypothese", "min", "Temps humain par plateau lancé",
                    "Lancement, décollage, nettoyage du plateau. À chronométrer."),
    "min_commande": (None, "hypothese", "min", "Temps humain par commande",
                     "Emballage, étiquette, message au client. À chronométrer."),
    "heures_dispo_jour": (None, "hypothese", "h", "Heures d'impression possibles par jour et par imprimante",
                          "Ce que tu peux réellement faire tourner, passages compris. Sert à la capacité et aux délais."),
    "delai_reappro_j": (None, "hypothese", "j", "Délai de livraison du filament",
                        "Jours entre la commande et la réception d'une bobine."),
    "delai_expedition_j": (None, "hypothese", "j", "Délai de livraison au client",
                           "Jours entre l'expédition et la réception par le client. Sert au calendrier des occasions."),
    "avance_mise_en_ligne_j": (None, "hypothese", "j", "Avance de mise en ligne avant une occasion",
                               "Combien de jours avant la date l'annonce doit être en ligne."),
    "purge_g_par_changement": (None, "hypothese", "g", "Filament purgé à chaque changement de couleur",
                               "Machine à plusieurs bobines : grammes perdus par changement, à relever dans le trancheur."),
    "reserve_bobine_g": (0.0, "reglage", "g", "Fond de bobine gardé en réserve",
                         "Grammes qu'on ne compte pas comme disponibles sur chaque bobine."),
    "seuil_fin_bobine_g": (150.0, "reglage", "g", "Seuil de fin de bobine",
                           "En dessous, la carte Consommables propose de finir la bobine sur un produit."),
    "fenetre_rythme_j": (30, "reglage", "j", "Fenêtre du rythme de consommation", "Nombre de jours d'historique pris en compte."),
    "horizon_reappro_j": (30, "reglage", "j", "Horizon de réapprovisionnement", "Nombre de jours de consommation à couvrir par une commande."),
    "limite_en_cours": (3, "reglage", "", "Candidats en cours en même temps",
                        "Au-delà, l'onglet rappelle de finir un candidat avant d'en ouvrir un nouveau."),
    "impressions_min_sas": (1, "reglage", "", "Impressions réussies exigées avant la boutique",
                            "Nombre d'impressions réelles déclarées réussies pour considérer le produit éprouvé."),
    "pieces_min_taux_reel": (10, "reglage", "", "Pièces déclarées avant d'utiliser le taux d'échec réel",
                             "En dessous, le taux réel est affiché en comptes bruts mais n'entre pas dans les coûts."),
    "impressions_min_taux_reel": (5, "reglage", "", "Impressions distinctes avant d'utiliser le taux d'échec réel",
                                  "Un seul plateau de 10 pièces ne dit rien du taux d'échec : il faut aussi assez d'impressions séparées."),
    "appliquer_calage": (1, "reglage", "", "Corriger les durées par le temps réel constaté (1 = oui, 0 = non)",
                         "Dès 3 impressions avec durée réelle sur une imprimante, les durées du trancheur sont multipliées par l'écart médian."),
    "jours_sommeil_alerte": (14, "reglage", "j", "Alerte de sommeil", "Jours sans avancée avant de signaler un candidat qui dort."),
}

STATUTS = ("actif", "pause", "boutique", "ecarte")
ETAPES = ("idee", "mesure", "prix", "eprouve", "pret", "boutique")
ETAPES_LABEL = {"idee": "Idée", "mesure": "Mesuré", "prix": "Prix fixé", "eprouve": "Éprouvé", "pret": "Prêt pour la boutique",
                "boutique": "En boutique"}
GENRES_SOURCE = ("creer", "c3d", "catalogue", "keycaps", "projet", "libre")
ORIGINES_MESURE = ("tranchage", "saisie", "reel")
CAUSES_ECHEC = ("decollement", "bouchage", "filament_fini", "defaut_visuel", "coupure", "autre")

CANAUX_DEFAUT = [
    {"id": "etsy", "nom": "Etsy", "source": "couts", "pct": None, "fixe_commande": None, "annonce": None, "verifie_le": None,
     "note": "Frais lus dans les Coûts de l'atelier (onglet Rentabilité) (valeurs à vérifier sur la grille officielle)."},
    {"id": "boutique", "nom": "Boutique SHWork", "source": "saisie", "pct": None, "fixe_commande": None, "annonce": 0.0,
     "verifie_le": None, "note": "Frais de paiement de la future boutique : à saisir."},
    {"id": "direct", "nom": "Vente directe", "source": "saisie", "pct": 0.0, "fixe_commande": 0.0, "annonce": 0.0,
     "verifie_le": None, "note": "Remise en main propre en espèces : aucun frais. À modifier si terminal de paiement."},
]


def maintenant_txt(t: datetime | None = None) -> str:
    return (t or datetime.now()).strftime("%Y-%m-%d %H:%M")


def lire_date(s) -> datetime | None:
    """Dates de l'application : 'AAAA-MM-JJ HH:MM', 'AAAA-MM-JJ' ou ISO. None si illisible."""
    if isinstance(s, datetime):
        return s
    if isinstance(s, (int, float)) and s > 0:
        try:
            return datetime.fromtimestamp(s)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(s, str) or not s.strip():
        return None
    s = s.strip()
    for f in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], f)
        except ValueError:
            pass
    return None


def nouvel_id(prefixe: str = "") -> str:
    return prefixe + uuid.uuid4().hex[:10]


def num(v, defaut=None):
    """Nombre fini >= 0 ou `defaut` (None, chaine vide, NaN, negatif -> defaut)."""
    if v is None or isinstance(v, bool):
        return defaut
    try:
        x = float(v)
    except (TypeError, ValueError):
        return defaut
    if x != x or x in (float("inf"), float("-inf")) or x < 0:
        return defaut
    return x


def vide() -> dict:
    return {"version": VERSION, "hypotheses": {}, "heures_dispo_par_imprimante": {}, "canaux": copy.deepcopy(CANAUX_DEFAUT),
            "accessoires": [], "candidats": {}, "idees": [], "impressions": [], "ventes": [], "achats": [],
            "boutique": [], "occasions_perso": [], "charges_fixes": [], "confirmations": {}}


def normaliser(rent) -> dict:
    """Complete la cle "rentabilite" (jamais de perte : les cles inconnues sont gardees)."""
    r = copy.deepcopy(rent) if isinstance(rent, dict) else {}
    for k, v in vide().items():
        if k not in r or type(r[k]) is not type(v):
            r[k] = v
    ids = {c.get("id") for c in r["canaux"] if isinstance(c, dict)}
    for c in CANAUX_DEFAUT:                      # un canal de base supprime par erreur revient
        if c["id"] not in ids:
            r["canaux"].append(copy.deepcopy(c))
    r["version"] = VERSION
    return r


# ---------------------------------------------------------------- hypotheses
def hypotheses(rent) -> dict:
    """cle -> {valeur, defaut, nature, unite, label, aide}. nature = manquant tant qu'une hypothese n'est pas saisie."""
    h = (rent or {}).get("hypotheses", {}) or {}
    out = {}
    for k, (defaut, genre, unite, label, aide) in HYPOTHESES.items():
        v = num(h.get(k))
        if v is None:
            out[k] = {"valeur": defaut, "defaut": defaut, "nature": "manquant" if defaut is None else "reglage",
                      "saisie": False, "unite": unite, "label": label, "aide": aide, "genre": genre}
        else:
            out[k] = {"valeur": v, "defaut": defaut, "nature": genre, "saisie": True, "unite": unite, "label": label,
                      "aide": aide, "genre": genre}
    return out


def hyp(rent, cle, zero=0.0):
    """Valeur numerique d'une hypothese (zero si inconnue)."""
    v = hypotheses(rent)[cle]["valeur"]
    return zero if v is None else v


def maj_hypotheses(rent, valeurs: dict) -> dict:
    """Applique des saisies ; None ou '' efface (retour a 'manquant' ou au reglage par defaut). Cles inconnues refusees."""
    inconnues = [k for k in valeurs if k not in HYPOTHESES]
    if inconnues:
        raise KeyError(f"hypothèse(s) inconnue(s) : {inconnues}")
    for k, v in valeurs.items():
        x = num(v)
        if x is None:
            rent["hypotheses"].pop(k, None)
        else:
            if HYPOTHESES[k][2] == "%" and x >= 100:
                raise ValueError(f"{HYPOTHESES[k][3]} : un pourcentage doit rester sous 100")
            rent["hypotheses"][k] = x
    return rent


# ---------------------------------------------------------------- canaux de vente
def canal(rent, couts: dict, cid: str | None) -> dict:
    """Canal de vente resolu : {id, nom, pct, fixe_commande, annonce, natures, alertes}.
    Etsy lit ses frais dans la cle "couts" de l'etat (une seule source de verite, pas de copie)."""
    liste = (rent or {}).get("canaux") or CANAUX_DEFAUT
    c = next((x for x in liste if x.get("id") == cid), None) or next((x for x in liste if x.get("id") == "etsy"), liste[0])
    alertes = []
    if c.get("source") == "couts":
        pct = num(couts.get("etsy_transaction_pct"), 0.0) + num(couts.get("etsy_paiement_pct"), 0.0)
        fixe = num(couts.get("etsy_paiement_fixe"), 0.0)
        annonce = num(couts.get("etsy_annonce"), 0.0)
        nat = "saisie" if c.get("verifie_le") else "a_confirmer"
        natures = {"pct": nat, "fixe_commande": nat, "annonce": nat}
        if nat == "a_confirmer":
            alertes.append({"niveau": "info", "code": "canal_a_verifier",
                            "message": f"Frais {c.get('nom')} : valeurs des Coûts de l'atelier, jamais vérifiées sur la grille officielle."})
    else:
        natures = {}
        vals = {}
        for k in ("pct", "fixe_commande", "annonce"):
            v = num(c.get(k))
            natures[k] = "manquant" if v is None else "hypothese"
            vals[k] = 0.0 if v is None else v
        pct, fixe, annonce = vals["pct"], vals["fixe_commande"], vals["annonce"]
        if "manquant" in natures.values():
            alertes.append({"niveau": "attention", "code": "canal_incomplet",
                            "message": f"Frais du canal « {c.get('nom')} » non renseignés : comptés pour zéro."})
    return {"id": c.get("id"), "nom": c.get("nom"), "pct": pct, "fixe_commande": fixe, "annonce": annonce,
            "source": c.get("source", "saisie"), "verifie_le": c.get("verifie_le"), "note": c.get("note", ""),
            "natures": natures, "alertes": alertes}


def canaux(rent, couts) -> list:
    return [canal(rent, couts, c.get("id")) for c in ((rent or {}).get("canaux") or CANAUX_DEFAUT)]


def maj_canal(rent, d: dict, t: datetime | None = None) -> dict:
    """Cree ou modifie un canal. Etsy (source couts) : seuls nom, note et la verification sont modifiables ici."""
    cid = str(d.get("id") or "").strip() or nouvel_id("c")
    c = next((x for x in rent["canaux"] if x.get("id") == cid), None)
    if c is None:
        c = {"id": cid, "nom": "Canal", "source": "saisie", "pct": None, "fixe_commande": None, "annonce": None,
             "verifie_le": None, "note": ""}
        rent["canaux"].append(c)
    if "nom" in d:
        c["nom"] = str(d["nom"])[:60] or c["nom"]
    if "note" in d:
        c["note"] = str(d["note"])[:300]
    if c.get("source") != "couts":
        for k in ("pct", "fixe_commande", "annonce"):
            if k in d:
                v = num(d[k])
                if k == "pct" and v is not None and v >= 100:
                    raise ValueError("commission : un pourcentage doit rester sous 100")
                c[k] = v
    if d.get("verifie"):
        c["verifie_le"] = maintenant_txt(t)
    return c


# ---------------------------------------------------------------- imprimantes
def _premier(d, cles, defaut=None):
    for k in cles:
        v = num(d.get(k))
        if v is not None:
            return v
    return defaut


def imprimantes(etat: dict) -> list:
    """Parc d'imprimantes normalise. Cle "imprimantes" de l'etat si elle existe (liste de {id, nom, modele, prix_achat,
    puissance_w, ...}) ; sinon UNE machine reconstituee depuis "couts". Tout champ absent retombe sur "couts"
    et sa nature le dit (les valeurs de "couts" restent a confirmer tant que l'utilisateur ne les a pas validees)."""
    c = etat.get("couts", {}) or {}
    conf = bool(((etat.get("rentabilite") or {}).get("confirmations") or {}).get("couts"))
    nat_c = "saisie" if conf else "a_confirmer"
    base = {"prix_achat": num(c.get("machine_prix"), 0.0), "vie_h": num(c.get("machine_vie_h"), 0.0) or 0.0,
            "usure_eur_h": num(c.get("buse_eur_h"), 0.0), "puissance_w": num(c.get("puissance_w"), 0.0)}
    brut = etat.get("imprimantes")
    out = []
    if isinstance(brut, dict):
        brut = [dict(v, id=v.get("id", k)) for k, v in brut.items() if isinstance(v, dict)]
    if isinstance(brut, list):
        for i, p in enumerate(x for x in brut if isinstance(x, dict)):
            nat = {}
            vals = {}
            for k, alias in (("prix_achat", ("prix_achat", "prix", "machine_prix")),
                             ("vie_h", ("vie_h", "duree_vie_h", "machine_vie_h")),
                             ("usure_eur_h", ("usure_eur_h", "buse_eur_h", "usure")),
                             ("puissance_w", ("puissance_w", "puissance", "watts"))):
                v = _premier(p, alias)
                if v is None or (k == "vie_h" and v <= 0):
                    vals[k], nat[k] = base[k], nat_c
                else:
                    vals[k], nat[k] = v, "saisie"
            plateau = p.get("plateau_mm") or p.get("plateau") or p.get("volume_mm")
            out.append({"id": str(p.get("id") or f"imp{i + 1}"), "nom": str(p.get("nom") or p.get("modele") or f"Imprimante {i + 1}"),
                        "modele": str(p.get("modele") or ""), **vals,
                        "couleurs": int(_premier(p, ("couleurs", "nb_couleurs", "emplacements", "bobines"), 1) or 1),
                        "plateau_mm": list(plateau)[:3] if isinstance(plateau, (list, tuple)) else None,
                        "origine": "imprimantes", "natures": nat})
    if not out:
        out = [{"id": "poste", "nom": "Imprimante de ce poste", "modele": "", **base, "couleurs": 1, "plateau_mm": None,
                "origine": "couts", "natures": {k: nat_c for k in base}}]
    return out


def imprimante(etat: dict, iid: str | None) -> dict:
    liste = imprimantes(etat)
    return next((p for p in liste if p["id"] == iid), liste[0])


def bobine(etat: dict, bid) -> dict | None:
    return next((b for b in etat.get("bobines", []) if b.get("id") == bid), None)
