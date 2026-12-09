"""Prix de vente : frais du canal, net, prix plancher, prix conseille, lots de vente, seuil de rentabilite.

Vocabulaire (tout en EUR, pour UNE commande d'un lot de n unites vendu au prix p) :
    base          = p + port facture au client (les commissions et les cotisations s'appliquent a tout l'encaisse)
    frais         = annonce + fixe par commande + base x commission %
    charges       = base x cotisations %
    contribution  = base - port paye - frais - charges - cout DECAISSE      (avant amortissement et avant ma paie)
    net           = base - port paye - frais - charges - cout COMPLET       (apres amortissement et apres m'etre paye)
Meme formule que /api/prix de server/app.py (prix tel que net = marge cible x prix), etendue au canal, aux lots,
au port et aux cotisations. tests/test_rentabilite.py prouve l'egalite avec la route sur le cas simple."""
from __future__ import annotations

import math


def _couts_lot(cout: dict, n: int) -> dict:
    u, c = cout["unite"], cout["commande"]
    return {"decaisse": n * u["decaisse"] + c["decaisse"], "complet": n * u["complet"] + c["complet"],
            "amortissement": n * u["amortissement"], "humain": n * u["humain"] + c["humain"]}


def frais_vente(p: float, canal: dict, port_facture: float = 0.0, cotis_pct: float = 0.0) -> dict:
    base = p + port_facture
    plateforme = canal["annonce"] + canal["fixe_commande"] + base * canal["pct"] / 100.0
    charges = base * cotis_pct / 100.0
    return {"plateforme": plateforme, "charges": charges, "total": plateforme + charges}


def resultat(p: float, n: int, cout: dict, canal: dict, cotis_pct: float = 0.0, port_facture: float = 0.0,
             port_paye: float = 0.0) -> dict:
    """Ce que rapporte UNE commande d'un lot de n unites vendu p EUR sur ce canal."""
    n = max(1, int(n))
    cl = _couts_lot(cout, n)
    f = frais_vente(p, canal, port_facture, cotis_pct)
    recette = p + port_facture - port_paye - f["total"]
    net = recette - cl["complet"]
    contribution = recette - cl["decaisse"]
    hm = n * (cout.get("heures_machine_unite") or 0.0)
    hh = (n * (cout.get("minutes_humaines_unite") or 0.0) + (cout.get("minutes_humaines_commande") or 0.0)) / 60.0
    net_avant_paie = net + cl["humain"]
    return {"prix": p, "lot": n, "canal": canal["id"], "frais_plateforme": f["plateforme"], "charges": f["charges"],
            "port_facture": port_facture, "port_paye": port_paye,
            "cout_decaisse": cl["decaisse"], "cout_complet": cl["complet"],
            "contribution": contribution, "net": net, "net_unite": net / n,
            "net_avant_amortissement": net + cl["amortissement"], "net_avant_paie": net_avant_paie,
            "marge_pct": 100.0 * net / p if p > 0 else None,
            "heures_machine": hm, "heures_humaines": hh,
            "marge_h_machine": net / hm if hm > 0 else None,
            "contribution_h_machine": contribution / hm if hm > 0 else None,
            "gain_h_humaine": net_avant_paie / hh if hh > 0 else None}


def _numerateur(n, cout, canal, cotis_pct, port_facture, port_paye, complet=True):
    cl = _couts_lot(cout, n)
    t = (canal["pct"] + cotis_pct) / 100.0
    return (cl["complet"] if complet else cl["decaisse"]) + canal["annonce"] + canal["fixe_commande"] + port_paye \
        - port_facture * (1.0 - t), t


def prix_plancher(n: int, cout: dict, canal: dict, cotis_pct: float = 0.0, port_facture: float = 0.0,
                  port_paye: float = 0.0, complet: bool = True) -> float | None:
    """Prix du lot en dessous duquel on perd de l'argent (net = 0). complet=False : plancher de tresorerie
    (contribution = 0 : on recupere juste ce qui est sorti du compte). None si les pourcentages atteignent 100 %."""
    num, t = _numerateur(max(1, int(n)), cout, canal, cotis_pct, port_facture, port_paye, complet)
    if 1.0 - t <= 0:
        return None
    return max(0.0, num / (1.0 - t))


def prix_conseille(n: int, cout: dict, canal: dict, marge_cible_pct: float, cotis_pct: float = 0.0,
                   port_facture: float = 0.0, port_paye: float = 0.0) -> float | None:
    """Prix du lot tel que net = marge cible x prix. None si inatteignable (commission + cotisations + marge >= 100 %) :
    contrairement a /api/prix, on ne borne pas le denominateur en silence."""
    num, t = _numerateur(max(1, int(n)), cout, canal, cotis_pct, port_facture, port_paye, True)
    d = 1.0 - t - marge_cible_pct / 100.0
    if d <= 1e-9:
        return None
    return max(0.0, num / d)


def arrondis(p: float | None) -> list:
    """Prix « ronds » juste au-dessus de p : terminaisons ,00 / ,50 / ,90 (les trois plus proches, croissants)."""
    if p is None or p <= 0:
        return []
    c = round(p * 100)
    if c < p * 100 - 1e-6:
        c += 1                                           # jamais sous p
    out = set()
    e = (c // 100) * 100
    for base in (e, e + 100):
        for fin in (0, 50, 90):
            if base + fin >= c:
                out.add(base + fin)
    return [x / 100.0 for x in sorted(out)[:3]]


def table_lots(cout: dict, canal: dict, marge_cible_pct: float, cotis_pct: float = 0.0, port_facture: float = 0.0,
               port_paye: float = 0.0, tailles=(1, 2, 4)) -> list:
    """Pour chaque taille de lot : plancher, prix conseille, resultat au prix conseille, et la remise maximale
    supportable par rapport a n ventes a l'unite (les frais par commande ne sont payes qu'une fois)."""
    p1 = prix_conseille(1, cout, canal, marge_cible_pct, cotis_pct, port_facture, port_paye)
    out = []
    for n in sorted({max(1, int(x)) for x in tailles}):
        pc = prix_conseille(n, cout, canal, marge_cible_pct, cotis_pct, port_facture, port_paye)
        ligne = {"lot": n, "plancher": prix_plancher(n, cout, canal, cotis_pct, port_facture, port_paye),
                 "plancher_tresorerie": prix_plancher(n, cout, canal, cotis_pct, port_facture, port_paye, complet=False),
                 "conseille": pc, "resultat": resultat(pc, n, cout, canal, cotis_pct, port_facture, port_paye) if pc else None,
                 "prix_unite": pc / n if pc else None,
                 "remise_max_pct": 100.0 * (1.0 - pc / (n * p1)) if pc and p1 and n > 1 else (0.0 if pc and p1 else None)}
        out.append(ligne)
    return out


def seuil_rentabilite(charges_fixes_mois: float, contribution_par_commande: float | None) -> dict:
    """Nombre de commandes par mois pour couvrir les charges fixes saisies."""
    if not charges_fixes_mois or charges_fixes_mois <= 0:
        return {"disponible": False, "commandes_mois": None,
                "message": "Aucune charge fixe mensuelle saisie (abonnement, assurance, loyer d'atelier…)."}
    if contribution_par_commande is None or contribution_par_commande <= 0:
        return {"disponible": False, "commandes_mois": None,
                "message": "La contribution par commande est nulle ou négative : aucun volume ne couvre les charges fixes."}
    n = charges_fixes_mois / contribution_par_commande
    return {"disponible": True, "commandes_mois": math.ceil(n - 1e-9), "exact": n, "charges_fixes_mois": charges_fixes_mois,
            "contribution_par_commande": contribution_par_commande,
            "formule": "charges fixes du mois / contribution par commande, arrondi au-dessus"}
