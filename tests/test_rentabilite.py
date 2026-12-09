"""Tests du moteur Rentabilite (atelier/rentabilite/) et de ses routes (server/ext/rentabilite.py).

Chaque valeur attendue est CALCULEE A LA MAIN dans le test (le calcul est ecrit en commentaire), jamais recopiee de la
sortie du moteur. Aucune communication avec une imprimante, aucun acces reseau.

    python tests/test_rentabilite.py            # tout (moteur + routes sur une COPIE des donnees)
    python tests/test_rentabilite.py moteur     # moteur seul (hors ligne, < 2 s)

Les routes sont essayees avec SHW_DATA pointe sur une copie (sortie/_chantier_8894/data_tests) : le vrai
data/atelier.json n'est jamais ouvert en ecriture."""
import copy
import csv
import io
import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

from atelier.rentabilite import (boutique, calendrier, candidats as mcand, couts as mcouts, journal, mesures,  # noqa: E402
                                 modele, prix as mprix, production, stock, synthese)

T = datetime(2026, 12, 8, 20, 0)

COUTS = {"electricite_kwh": 0.2516, "puissance_w": 120, "machine_prix": 289.0, "machine_vie_h": 3000, "buse_eur_h": 0.02,
         "emballage": 0.35, "anneau": 0.12, "colle": 0.03, "etsy_annonce": 0.18, "etsy_transaction_pct": 6.5,
         "etsy_paiement_pct": 4.0, "etsy_paiement_fixe": 0.30, "main_oeuvre_h": 12.0, "temps_assemblage_min": 1.5,
         "marge_cible_pct": 55, "marche_etsy": [2.74, 9.90]}


def proche(a, b, tol=1e-5):
    assert a is not None and abs(a - b) <= tol, f"attendu {b}, obtenu {a}"


def etat_test():
    return {"bobines": [{"id": "b1", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "restant_g": 700,
                         "initial_g": 1000, "prix_kg": 20.0},
                        {"id": "b2", "nom": "PLA+ blanc", "matiere": "PLA+", "couleur": "#f4f4f2", "restant_g": 250,
                         "initial_g": 1000, "prix_kg": 22.0}],
            "couts": copy.deepcopy(COUTS), "historique": [], "imprimante": {"connexion_active": False}}


MESURE = {"origine": "tranchage", "job": "abcdef1234", "qualite": "normal", "pieces": 2,
          "plateaux": [{"id": "b1_1", "temps_s": 3600, "filament_g": 20.0, "bobine": "b1"},
                       {"id": "b2_1", "temps_s": 1800, "filament_g": 5.0, "bobine": "b2"}]}


def candidat_test(rent, **plus):
    """Porte-cle de reference : 2 plateaux (1 h + 20 g de PLA noir a 20 EUR/kg ; 0,5 h + 5 g de PLA+ blanc a 22 EUR/kg),
    2 pieces, anneau 0,12 + colle 0,03, 1,5 min de travail par piece."""
    c = mcand.nouveau({"nom": "Porte-clé test", "source": {"genre": "creer", "ref": "porte_cle"}, "min_unite": 1.5,
                       "consommables": [{"nom": "anneau", "qte": 1, "prix_unitaire": 0.12},
                                        {"nom": "colle", "qte": 1, "prix_unitaire": 0.03}], **plus}, T)
    mcand.ajouter_mesure(c, copy.deepcopy(MESURE), T)
    rent["candidats"][c["id"]] = c
    return c


def analyse(c, etat, rent, t=T):
    etat = dict(etat, rentabilite=rent)
    return mcand.analyser(c, etat, rent, journal.agreger(rent, etat, t), t)


# ------------------------------------------------------------------ modele
def test_normaliser_garde_les_cles_inconnues():
    r = modele.normaliser({"candidats": {"x": {"id": "x"}}, "cle_future": 42, "canaux": []})
    assert r["cle_future"] == 42 and r["candidats"] == {"x": {"id": "x"}}
    assert {c["id"] for c in r["canaux"]} == {"etsy", "boutique", "direct"}      # les canaux de base reviennent
    assert modele.normaliser(None)["ventes"] == [] and modele.normaliser("n'importe quoi")["idees"] == []


def test_hypotheses_manquantes_par_defaut():
    r = modele.vide()
    h = modele.hypotheses(r)
    assert h["taux_echec_pct"]["valeur"] is None and h["taux_echec_pct"]["nature"] == "manquant"
    assert h["cotisations_pct"]["nature"] == "manquant"                           # jamais de taux invente
    assert h["limite_en_cours"]["valeur"] == 3 and h["limite_en_cours"]["nature"] == "reglage"
    modele.maj_hypotheses(r, {"taux_echec_pct": 8, "cotisations_pct": "12.3"})
    h = modele.hypotheses(r)
    assert h["taux_echec_pct"]["valeur"] == 8 and h["taux_echec_pct"]["nature"] == "hypothese"
    modele.maj_hypotheses(r, {"taux_echec_pct": None})                            # effacer = retour a manquant
    assert modele.hypotheses(r)["taux_echec_pct"]["nature"] == "manquant"
    for mauvais in ({"inconnue": 1}, {"cotisations_pct": 100}):
        try:
            modele.maj_hypotheses(r, mauvais)
            assert False, "aurait du refuser"
        except (KeyError, ValueError):
            pass


def test_canal_etsy_lit_les_couts():
    r = modele.vide()
    c = modele.canal(r, COUTS, "etsy")
    proche(c["pct"], 10.5)                 # 6,5 + 4,0
    proche(c["fixe_commande"], 0.30)
    proche(c["annonce"], 0.18)
    assert c["natures"]["pct"] == "a_confirmer"                                   # jamais verifie sur la grille officielle
    b = modele.canal(r, COUTS, "boutique")
    assert b["pct"] == 0.0 and b["natures"]["pct"] == "manquant" and b["alertes"]  # inconnu : compte 0 ET signale
    modele.maj_canal(r, {"id": "boutique", "pct": 1.5, "fixe_commande": 0.25, "verifie": True}, T)
    b = modele.canal(r, COUTS, "boutique")
    proche(b["pct"], 1.5)
    assert b["natures"]["pct"] == "hypothese" and not b["alertes"]


def test_imprimantes_repli_sur_couts_puis_cle_imprimantes():
    e = etat_test()
    p = modele.imprimantes(e)
    assert len(p) == 1 and p[0]["id"] == "poste" and p[0]["origine"] == "couts"
    proche(p[0]["prix_achat"], 289.0)
    assert p[0]["natures"]["prix_achat"] == "a_confirmer"
    e["imprimantes"] = [{"id": "k2", "nom": "K2 SE", "modele": "Creality K2 SE", "prix_achat": 289.0, "puissance_w": 120},
                        {"id": "a1", "nom": "A1 de Hugo", "modele": "Bambu A1", "prix_achat": 400.0, "puissance_w": 95,
                         "vie_h": 4000, "couleurs": 4}]
    p = modele.imprimantes(e)
    assert [x["id"] for x in p] == ["k2", "a1"] and p[1]["couleurs"] == 4
    proche(p[0]["vie_h"], 3000)                                                    # absent -> couts, et c'est dit
    assert p[0]["natures"]["vie_h"] == "a_confirmer" and p[0]["natures"]["prix_achat"] == "saisie"
    proche(p[1]["vie_h"], 4000)
    assert modele.imprimante(e, "inconnue")["id"] == "k2"


# ------------------------------------------------------------------ couts
def test_cout_horaire_machine():
    ch = mcouts.cout_horaire(modele.imprimantes(etat_test())[0], COUTS)
    proche(ch["amortissement"], 289.0 / 3000)          # 0,096333
    proche(ch["energie"], 0.120 * 0.2516)              # 0,030192
    proche(ch["total"], 0.1465253, 1e-6)               # 0,096333 + 0,02 + 0,030192


def test_cout_plateau_reel_egal_a_cout_impression():
    """Plateau reel sortie/jobs/e9a8354d12/b1_1_rapide.gcode : 1715 s, 8,2 g, PLA noir a 20 EUR/kg.
    matiere 0,0082 x 20 = 0,164 ; heures 1715 / 3600 = 0,476389 ; electricite 0,476389 x 0,030192 = 0,014383 ;
    machine 0,476389 x (0,096333 + 0,02) = 0,055420 ; total 0,233803 (l'onglet Imprimer affiche 0,234)."""
    c = mcouts.cout_plateau({"temps_s": 1715, "filament_g": 8.2}, modele.imprimantes(etat_test())[0], COUTS, 20.0)
    proche(c["matiere"], 0.164)
    proche(c["energie"], 0.014383, 1e-6)
    proche(c["machine"], 0.055420, 1e-6)
    proche(c["total"], 0.233803, 1e-6)


def test_cout_de_revient_complet():
    """Plateau 1 : 1 h, 20 g a 20 EUR/kg -> matiere 0,40 ; energie 0,030192 ; amortissement 0,096333 ; usure 0,02
    Plateau 2 : 0,5 h, 5 g a 22 EUR/kg -> matiere 0,11 ; energie 0,015096 ; amortissement 0,048167 ; usure 0,01
    Par piece (2 pieces, echec inconnu = 0) : matiere 0,255 ; energie 0,022644 ; amortissement 0,07225 ; usure 0,015
    accessoires 0,15 ; travail 1,5 min x 12 / 60 = 0,30
    DECAISSE = 0,255 + 0,022644 + 0,15 = 0,427644 ; COMPLET = 0,427644 + 0,07225 + 0,015 + 0,30 = 0,814894"""
    e, r = etat_test(), modele.vide()
    c = candidat_test(r)
    k = mcouts.cout_revient(c, e, r)
    assert k["disponible"] and k["complet"] and k["pieces"] == 2 and k["plateaux"] == 2
    u = k["unite"]
    proche(u["matiere"], 0.255)
    proche(u["energie"], 0.022644)
    proche(u["amortissement"], 0.07225)
    proche(u["usure"], 0.015)
    proche(u["consommables"], 0.15)
    proche(u["humain"], 0.30)
    proche(u["decaisse"], 0.427644)
    proche(u["complet"], 0.814894)
    proche(k["commande"]["decaisse"], 0.35)
    proche(k["commande"]["complet"], 0.35)             # temps par commande inconnu : 0, et signale
    proche(k["heures_machine_unite"], 0.75)            # 1,5 h / 2 pieces
    proche(k["grammes_par_bobine"]["b1"], 10.0)
    proche(k["grammes_par_bobine"]["b2"], 2.5)
    assert k["taux_echec"]["nature"] == "manquant"
    nat = {l["cle"]: l["nature"] for l in k["lignes"]}
    assert nat["matiere"] == "tranchage" and nat["humain_unite"] == "hypothese" and nat["humain_commande"] == "manquant"
    assert nat["amortissement"] == "a_confirmer"                                   # couts jamais confirmes
    proche(sum(l["montant"] for l in k["lignes"]), 0.814894 + 0.35)                # les lignes font bien le total
    proche(sum(x["part_pct"] for x in k["repartition"]), 100.0)


def test_taux_echec_majore_l_impression_seulement():
    """20 % d'echec : impression / 0,8 -> matiere 0,31875 ; energie 0,028305 ; amortissement 0,0903125 ; usure 0,01875
    decaisse = 0,31875 + 0,028305 + 0,15 = 0,497055 ; complet = 0,497055 + 0,0903125 + 0,01875 + 0,30 = 0,9061175
    heures machine par piece bonne = 1,5 / (2 x 0,8) = 0,9375. Emballage inchange."""
    e, r = etat_test(), modele.vide()
    c = candidat_test(r, taux_echec_pct=20)
    k = mcouts.cout_revient(c, e, r)
    proche(k["unite"]["decaisse"], 0.497055)
    proche(k["unite"]["complet"], 0.9061175)
    proche(k["heures_machine_unite"], 0.9375)
    proche(k["commande"]["decaisse"], 0.35)
    proche(k["unite"]["consommables"], 0.15)
    assert k["taux_echec"]["nature"] == "hypothese"


def test_manutention_plateau_et_temps_par_commande():
    """min_plateau = 3 min, min_commande = 4 min : manutention = 3 x 2 plateaux / 2 pieces x 12 / 60 = 0,60 par piece ;
    commande = 0,35 + 4 x 12 / 60 = 1,15."""
    e, r = etat_test(), modele.vide()
    modele.maj_hypotheses(r, {"min_plateau": 3, "min_commande": 4})
    k = mcouts.cout_revient(candidat_test(r), e, r)
    proche(k["unite"]["humain"], 0.30 + 0.60)
    proche(k["commande"]["complet"], 1.15)
    proche(k["commande"]["decaisse"], 0.35)


def test_mesure_absente_ou_incomplete():
    e, r = etat_test(), modele.vide()
    c = mcand.nouveau({"nom": "Sans mesure"}, T)
    k = mcouts.cout_revient(c, e, r)
    assert not k["disponible"] and k["unite"] is None
    assert any(a["code"] == "mesure_manquante" for a in k["alertes"])
    m = copy.deepcopy(MESURE)
    m["plateaux"] = m["plateaux"][:1]
    m["plateaux_manquants"] = ["b2_1"]
    mcand.ajouter_mesure(c, m, T)
    k = mcouts.cout_revient(c, e, r)
    assert k["disponible"] and not k["complet"]
    assert any(a["code"] == "mesure_incomplete" and "b2_1" in a["message"] for a in k["alertes"])


def test_bobine_absente_du_stock_matiere_marquee_manquante():
    # un plateau saisi a la main sur une bobine qui n'existe pas (aucun prix releve) : 1 h et 20 g, 1 piece.
    # matiere = 0 (prix inconnu) et la ligne le dit ; electricite = 1 h x 0,120 kW x 0,2516 = 0,030192
    e = etat_test()
    e["bobines"] = []
    rent = modele.normaliser(None)
    c = mcand.nouveau({"nom": "Sans bobine"}, T)
    mcand.ajouter_mesure(c, {"origine": "saisie", "pieces": 1, "plateaux": [{"temps_s": 3600, "filament_g": 20.0, "bobine": None}]}, T)
    cout = mcouts.cout_revient(c, e, rent, {})
    lig = {l["cle"]: l for l in cout["lignes"]}
    proche(lig["matiere"]["montant"], 0.0)
    assert lig["matiere"]["nature"] == "manquant"
    proche(lig["energie"]["montant"], 0.030192)
    assert any(a["code"] == "prix_matiere_inconnu" for a in cout["alertes"])
    # la meme mesure sur une bobine connue : 20 g x 20 EUR/kg = 0,40, plus d'alerte, nature = saisie
    e2 = etat_test()
    c2 = mcand.nouveau({"nom": "Avec bobine"}, T)
    mcand.ajouter_mesure(c2, {"origine": "saisie", "pieces": 1, "plateaux": [{"temps_s": 3600, "filament_g": 20.0, "bobine": "b1"}]}, T)
    cout2 = mcouts.cout_revient(c2, e2, rent, {})
    lig2 = {l["cle"]: l for l in cout2["lignes"]}
    proche(lig2["matiere"]["montant"], 0.40)
    assert lig2["matiere"]["nature"] == "saisie"
    assert not any(a["code"] == "prix_matiere_inconnu" for a in cout2["alertes"])


def test_prix_bobine_modifie_se_voit_tout_de_suite():
    e, r = etat_test(), modele.vide()
    c = candidat_test(r)
    e["bobines"][0]["prix_kg"] = 30.0            # matiere plateau 1 : 0,020 x 30 = 0,60 -> par piece (0,60 + 0,11) / 2 = 0,355
    proche(mcouts.cout_revient(c, e, r)["unite"]["matiere"], 0.355)


# ------------------------------------------------------------------ prix
def _cout_ref():
    e, r = etat_test(), modele.vide()
    return mcouts.cout_revient(candidat_test(r), e, r), modele.canal(r, COUTS, "etsy")


def test_prix_plancher_et_conseille():
    """Lot de 1 sur Etsy (10,5 %, annonce 0,18, fixe 0,30) :
    numerateur = 0,814894 + 0,35 + 0,18 + 0,30 = 1,644894
    plancher = 1,644894 / (1 - 0,105) = 1,837870 ; conseille = 1,644894 / (1 - 0,105 - 0,55) = 4,767809
    plancher de tresorerie = (0,427644 + 0,35 + 0,48) / 0,895 = 1,405189"""
    k, canal = _cout_ref()
    proche(mprix.prix_plancher(1, k, canal), 1.837870, 1e-5)
    proche(mprix.prix_conseille(1, k, canal, 55), 4.767809, 1e-5)
    proche(mprix.prix_plancher(1, k, canal, complet=False), 1.405189, 1e-5)
    proche(mprix.resultat(mprix.prix_plancher(1, k, canal), 1, k, canal)["net"], 0.0, 1e-9)       # net nul au plancher
    r = mprix.resultat(mprix.prix_conseille(1, k, canal, 55), 1, k, canal)
    proche(r["marge_pct"], 55.0, 1e-6)                                                            # marge cible au conseille


def test_resultat_a_5_euros():
    """p = 5,00 : frais = 0,18 + 0,30 + 5 x 0,105 = 1,005
    net = 5 - 1,005 - 0,814894 - 0,35 = 2,830106 (56,602 %) ; contribution = 5 - 1,005 - 0,427644 - 0,35 = 3,217356
    par heure machine (0,75 h) : net 3,773475 ; contribution 4,289808
    net avant ma paie = 2,830106 + 0,30 = 3,130106 ; par heure de travail (1,5 min) = 125,20424
    net avant amortissement = 2,830106 + 0,07225 = 2,902356"""
    k, canal = _cout_ref()
    r = mprix.resultat(5.0, 1, k, canal)
    proche(r["frais_plateforme"], 1.005)
    proche(r["net"], 2.830106)
    proche(r["marge_pct"], 56.60212, 1e-4)
    proche(r["contribution"], 3.217356)
    proche(r["marge_h_machine"], 3.773475, 1e-5)
    proche(r["contribution_h_machine"], 4.289808, 1e-5)
    proche(r["gain_h_humaine"], 125.20424, 1e-4)
    proche(r["net_avant_amortissement"], 2.902356)


def test_lot_de_vente_et_remise_maximale():
    """Lot de 2 : numerateur = 2 x 0,814894 + 0,35 + 0,48 = 2,459788 ; conseille = 2,459788 / 0,345 = 7,129820
    2 ventes a l'unite = 2 x 4,767809 = 9,535618 ; remise maximale = 1 - 7,129820 / 9,535618 = 25,2296 %"""
    k, canal = _cout_ref()
    t = {l["lot"]: l for l in mprix.table_lots(k, canal, 55)}
    proche(t[2]["conseille"], 7.129820, 1e-5)
    proche(t[2]["remise_max_pct"], 25.2296, 1e-3)
    proche(t[1]["remise_max_pct"], 0.0)
    proche(t[2]["resultat"]["marge_pct"], 55.0, 1e-6)


def test_cotisations_et_marge_inatteignable():
    """Cotisations 12,3 % : plancher = 1,644894 / (1 - 0,228) = 2,130692 ; conseille = 1,644894 / 0,222 = 7,409432.
    Marge cible 80 % : 1 - 0,105 - 0,123 - 0,80 < 0 -> inatteignable (None), pas un prix absurde."""
    k, canal = _cout_ref()
    proche(mprix.prix_plancher(1, k, canal, 12.3), 2.130692, 1e-5)
    proche(mprix.prix_conseille(1, k, canal, 55, 12.3), 7.409432, 1e-5)
    assert mprix.prix_conseille(1, k, canal, 80, 12.3) is None


def test_port_facture_et_paye():
    """Port facture 2,00, port paye 1,50 : plancher = (1,644894 + 1,50 - 2,00 x 0,895) / 0,895 = 1,513848
    verification : base 3,513848 ; frais 0,48 + 0,368954 ; net = 3,513848 - 1,5 - 0,848954 - 1,164894 = 0"""
    k, canal = _cout_ref()
    p = mprix.prix_plancher(1, k, canal, 0.0, 2.0, 1.5)
    proche(p, 1.513848, 1e-5)
    proche(mprix.resultat(p, 1, k, canal, 0.0, 2.0, 1.5)["net"], 0.0, 1e-9)


def test_arrondis():
    assert mprix.arrondis(4.767809) == [4.90, 5.00, 5.50]
    assert mprix.arrondis(4.05) == [4.50, 4.90, 5.00]
    assert mprix.arrondis(5.00) == [5.00, 5.50, 5.90]
    assert mprix.arrondis(None) == []


def test_seuil_de_rentabilite():
    """30 EUR de charges fixes par mois, contribution 3,217356 par commande : 30 / 3,217356 = 9,32 -> 10 commandes."""
    s = mprix.seuil_rentabilite(30.0, 3.217356)
    assert s["disponible"] and s["commandes_mois"] == 10
    assert not mprix.seuil_rentabilite(0, 3.2)["disponible"]
    assert not mprix.seuil_rentabilite(30, -1)["disponible"]


def test_meme_prix_que_api_prix_sur_le_cas_simple():
    """/api/prix avec cout_impression_piece = 0,117 : fixe = 0,117 + 0,35 + 0,12 + 0,03 + 12 x 1,5 / 60 = 0,917
    prix conseille = (0,917 + 0,18 + 0,30) / (1 - 0,105 - 0,55) = 1,397 / 0,345 = 4,049275
    Le moteur, avec les memes postes (impression 0,117, accessoires 0,15, travail 0,30, emballage 0,35), donne le meme."""
    cout = {"unite": {"decaisse": 0.117 + 0.15, "complet": 0.117 + 0.15 + 0.30, "amortissement": 0.0, "humain": 0.30},
            "commande": {"decaisse": 0.35, "complet": 0.35, "humain": 0.0}}
    canal = modele.canal(modele.vide(), COUTS, "etsy")
    proche(mprix.prix_conseille(1, cout, canal, 55), 4.049275, 1e-5)
    proche(mprix.prix_plancher(1, cout, canal), 1.397 / 0.895, 1e-6)


# ------------------------------------------------------------------ candidat : analyse, controle, classement
def test_analyse_candidat_et_liste_de_controle():
    e, r = etat_test(), modele.vide()
    c = candidat_test(r)
    a = analyse(c, e, r)
    assert a["etape"] == "mesure" and a["base_resultat"] == "conseille"
    proche(a["prix"]["conseille"], 4.767809, 1e-5)
    proche(a["marge_h_machine"], 0.55 * 4.767809 / 0.75, 1e-4)           # net = 55 % du prix conseille, sur 0,75 h
    assert a["controle"]["prochaine"]["action"] == "fixer_prix"
    proche(a["stock"]["unites_faisables"], 70)                            # 700 g / 10 g par piece (PLA noir limite)
    assert a["stock"]["limite_par"] == "PLA noir"
    mcand.maj(c, {"prix": {"etsy": 5.0}}, T)
    a = analyse(c, e, r)
    assert a["etape"] == "prix" and a["base_resultat"] == "fixe"
    proche(a["resultat"]["net"], 2.830106)
    cases = {x["cle"]: x["ok"] for x in a["controle"]["cases"]}
    assert cases == {"mesure": True, "temps_humain": True, "prix": True, "plancher": True, "marge": True, "eprouve": False,
                     "matiere": True, "fiche": False, "photo": False, "droits": False}
    assert a["controle"]["prochaine"]["action"] == "declarer_impression"
    mcand.maj(c, {"prix": {"etsy": 1.5}}, T)                              # sous le plancher 1,84
    a = analyse(c, e, r)
    assert any(x["code"] == "sous_plancher" for x in a["alertes"])
    assert not {x["cle"]: x["ok"] for x in a["controle"]["cases"]}["plancher"]
    assert mcand.classement([a])["classes"][0]["etiquette"] == "a_revoir"


def test_champs_refuses():
    c = mcand.nouveau({"nom": "X"}, T)
    for mauvais in ({"champ_inconnu": 1}, {"statut": "nimporte"}, {"taux_echec_pct": 100}, {"nom": ""},
                    {"impression": {"faute_de_frappe": 1}}):
        try:
            mcand.maj(c, mauvais, T)
            assert False, f"aurait du refuser {mauvais}"
        except (KeyError, ValueError):
            pass
    mcand.maj(c, {"impression": {"couche_mm": 0.2, "parois": 3, "matiere": "PLA"}}, T)      # vocabulaire de indices.py
    assert c["impression"]["parois"] == 3


def test_sensibilite():
    """Au prix de 5,00 : prix - 1 -> le net perd 1 - 0,105 = 0,895 ; + 1 min de travail -> le net perd 0,20 ;
    filament + 20 % -> le net perd 0,255 x 0,2 = 0,051 ; electricite + 20 % -> 0,022644 x 0,2 = 0,0045288."""
    e, r = etat_test(), modele.vide()
    c = candidat_test(r, prix={"etsy": 5.0})
    s = {l["cle"]: l for l in analyse(c, e, r)["sensibilite"]}
    proche(s["prix_moins_1"]["ecart_net"], -0.895)
    proche(s["prix_plus_1"]["ecart_net"], 0.895)
    proche(s["humain_plus_1"]["ecart_net"], -0.20)
    proche(s["filament_plus_20"]["ecart_net"], -0.051)
    proche(s["kwh_plus_20"]["ecart_net"], -0.0045288, 1e-6)
    # echec + 10 points : impression par piece 0,364894 / 0,9 - 0,364894 = 0,040544
    proche(s["echec_plus_10"]["ecart_net"], -0.040544, 1e-5)
    assert s["humain_plus_1"]["principal"] and not s["kwh_plus_20"]["principal"]


def test_classement_et_a_pousser():
    e, r = etat_test(), modele.vide()
    a1 = candidat_test(r, prix={"etsy": 5.0})                    # 3,773 EUR/h machine
    a2 = candidat_test(r, prix={"etsy": 9.0})                    # net = 9 - 1,425 - 1,164894 = 6,410106 -> 8,547 EUR/h
    a2["nom"] = "Cher"
    a3 = mcand.nouveau({"nom": "Pas mesuré"}, T)
    r["candidats"][a3["id"]] = a3
    ans = synthese.analyses(dict(e, rentabilite=r), r, journal.agreger(r, e, T), T)
    cl = mcand.classement(ans)
    assert [x["nom"] for x in cl["classes"]] == ["Cher", "Porte-clé test"]
    proche(cl["classes"][0]["marge_h_machine"], 6.410106 / 0.75, 1e-5)
    assert [x["nom"] for x in cl["incomplets"]] == ["Pas mesuré"]
    p = mcand.a_pousser(ans, r)
    assert p["en_cours"] == 3 and not p["trop"] and p["lignes"][-1]["nom"] == "Pas mesuré"
    modele.maj_hypotheses(r, {"limite_en_cours": 2})
    assert mcand.a_pousser(ans, r)["trop"]


def test_cout_cible_d_une_idee():
    """Prix vise 6,00 sur Etsy, marge 55 % : cout complet max = 6 x (1 - 0,105 - 0,55) - 0,18 - 0,30 - 0,35 = 1,24
    sans matiere : 1,24 / 0,1465253 = 8,4627 h ; sans temps : 1,24 / 20 x 1000 = 62 g
    a 16 g/h : 1,24 / (0,016 x 20 + 0,1465253) = 2,657948 h et 42,527 g."""
    canal = modele.canal(modele.vide(), COUTS, "etsy")
    b = mcand.cout_cible(6.0, canal, 55, 0.0, 0.35, 0.1465253, 20.0, 0.0, 16.0)
    proche(b["cout_complet_max"], 1.24)
    proche(b["h_max_sans_matiere"], 8.4627, 1e-3)
    proche(b["g_max_sans_temps"], 62.0)
    proche(b["h_max"], 2.657948, 1e-4)
    proche(b["g_max"], 42.527, 1e-2)
    assert not mcand.cout_cible(2.0, canal, 55, 0.0, 0.35, 0.1465253, 20.0)["passe"]      # 2 x 0,345 - 0,83 < 0


# ------------------------------------------------------------------ journal
def test_journal_impressions_stock_et_calage():
    """3 impressions d'un jeu (duree tranchee 5400 s) : 6000 s, 5400 s, 6480 s -> ecarts 1,1111 ; 1,0 ; 1,2 ; mediane 1,1111.
    Pieces : 2 + 2 + 2 = 6 dont 1 jetee. Stock : 3 jeux x 20 g = 60 g de PLA noir (700 -> 640), 3 x 5 g de blanc (250 -> 235)."""
    e, r = etat_test(), modele.vide()
    e["rentabilite"] = r
    c = candidat_test(r, prix={"etsy": 5.0})
    for bonnes, ratees, duree, cause in ((2, 0, 6000, ""), (1, 1, 5400, "decollement"), (2, 0, 6480, "")):
        a = mcand.analyser(c, e, r, journal.agreger(r, e, T), T)
        l = journal.nouvelle_impression({"jeux": 1, "pieces_bonnes": bonnes, "pieces_ratees": ratees, "duree_reelle_s": duree,
                                         "cause": cause}, c, a["cout"], T)
        assert l["duree_prevue_s"] == 5400 and l["grammes"] == {"b1": 20.0, "b2": 5.0}
        journal.deduire_stock(e, l, T)
        r["impressions"].append(l)
    assert e["bobines"][0]["restant_g"] == 640.0 and e["bobines"][1]["restant_g"] == 235.0
    assert len(e["historique"]) == 6 and e["historique"][0]["bobine"] == "PLA noir" and e["historique"][0]["bobine_id"] == "b1"
    agg = journal.agreger(r, e, T)
    jc = agg["par_candidat"][c["id"]]
    assert jc["pieces"] == 6 and jc["ratees"] == 1 and jc["reussies"] == 2 and jc["causes"] == {"decollement": 1}
    assert jc["taux_echec_texte"] == "1 jetée(s) sur 6" and jc["intervalle"] is None       # sous 10 pieces : pas de fourchette
    ji = agg["par_imprimante"]["poste"]
    proche(ji["coef_temps"], 6000 / 5400, 1e-9)
    proche(ji["heures"], (6000 + 5400 + 6480) / 3600)
    a = mcand.analyser(c, e, r, agg, T)
    proche(a["cout"]["heures_machine_unite"], 0.75 * 6000 / 5400, 1e-9)                      # durees corrigees par le reel
    assert a["cout"]["taux_echec"]["nature"] == "manquant"                                   # 6 pieces < 10 : pas utilise
    assert {x["cle"]: x["ok"] for x in a["controle"]["cases"]}["eprouve"]
    modele.maj_hypotheses(r, {"pieces_min_taux_reel": 5, "impressions_min_taux_reel": 3, "appliquer_calage": 0})
    a = mcand.analyser(c, e, r, agg, T)
    proche(a["cout"]["taux_echec"]["taux"], 1 / 6, 1e-9)
    assert a["cout"]["taux_echec"]["nature"] == "mesure"
    proche(a["cout"]["heures_machine_unite"], 1.5 / (2 * (1 - 1 / 6)), 1e-9)                 # calage coupe, echec reel 1/6
    proche(a["stock"]["fini"], 5)


def test_journal_ventes_et_resultat():
    """Vente de 2 unites, 10,00 encaisses sur Etsy, frais non saisis -> calcules : 0,18 + 0,30 + 10 x 0,105 = 1,53
    cout decaisse = 2 x 0,427644 + 0,35 = 1,205288 ; cout complet = 2 x 0,814894 + 0,35 = 1,979788
    marge de tresorerie = 10 - 1,53 - 1,205288 = 7,264712 ; net = 10 - 1,53 - 1,979788 = 6,490212
    achat d'une bobine 21,99 -> tresorerie = 10 - 1,53 - 21,99 = -13,52 ; charges fixes 5 -> resultat du mois 2,264712"""
    e, r = etat_test(), modele.vide()
    e["rentabilite"] = r
    c = candidat_test(r, prix={"etsy": 5.0}, stock_initial=3)
    a = mcand.analyser(c, e, r, journal.agreger(r, e, T), T)
    v = journal.nouvelle_vente({"qte": 2, "encaisse": 10.0, "t": "2026-12-08 10:00"}, c, a, T)
    proche(v["couts"]["decaisse"], 1.205288)
    proche(v["couts"]["complet"], 1.979788)
    r["ventes"].append(v)
    r["achats"].append(journal.nouvel_achat({"nature": "bobine", "montant": 21.99, "t": "2026-12-07 09:00"}, T))
    r["charges_fixes"] = [{"nom": "abonnement", "montant": 5.0}]
    agg = journal.agreger(r, e, T)
    proche(agg["ventes"]["frais"], 1.53)
    assert agg["ventes"]["frais_calcules"] == 1
    proche(agg["ventes"]["marge_tresorerie"], 7.264712)
    proche(agg["ventes"]["net"], 6.490212)
    proche(agg["tresorerie"], -13.52)
    m = agg["mois"][0]
    assert m["mois"] == "2026-12" and m["commandes"] == 1 and m["unites"] == 2
    proche(m["resultat"], 2.264712)
    proche(agg["par_imprimante"]["poste"]["net_avant_amortissement"], 6.490212 + 2 * 0.07225)
    assert mcand.analyser(c, e, r, agg, T)["stock"]["fini"] == 1                 # 3 comptes - 2 vendus
    for mauvais in ({"qte": 0, "encaisse": 5}, {"qte": 1}):
        try:
            journal.nouvelle_vente(mauvais, c, a, T)
            assert False
        except ValueError:
            pass
    # frais reels saisis : ils remplacent le calcul
    r["ventes"][0]["frais_reels"] = 1.70
    proche(journal.agreger(r, e, T)["ventes"]["net"], 10 - 1.70 - 1.979788)
    # une hausse de cout APRES la vente ne reecrit pas le passe
    e["bobines"][0]["prix_kg"] = 99.0
    proche(journal.agreger(r, e, T)["ventes"]["cout_complet"], 1.979788)


def test_journal_vide_ne_montre_aucun_chiffre_d_affaires():
    e, r = etat_test(), modele.vide()
    agg = journal.agreger(r, e, T)
    assert agg["vide"] and agg["ventes"]["encaisse"] == 0.0 and agg["mois"] == []
    assert "Aucun chiffre d'affaires" in synthese.carte_journal(r, agg)["message"]


def test_wilson():
    """1 echec sur 10, z = 1,96 : centre (0,1 + 0,19208) / 1,38416 = 0,211016 ; demi-largeur 0,193139 -> [0,0179 ; 0,4042]."""
    lo, hi = journal.wilson(1, 10)
    proche(lo, 0.017877, 1e-4)
    proche(hi, 0.404155, 1e-4)
    assert journal.wilson(0, 0) is None


# ------------------------------------------------------------------ stock
def test_valeur_du_stock_et_confirmation():
    """0,700 kg x 20 + 0,250 kg x 22 = 14 + 5,5 = 19,50 EUR ; « a confirmer » tant que l'utilisateur n'a pas valide."""
    e, r = etat_test(), modele.vide()
    s = stock.etat_stock(e, r, [], T)
    proche(s["valeur"]["filament"], 19.5)
    assert s["nature"] == "a_confirmer" and any(a["code"] == "stock_a_confirmer" for a in s["alertes"])
    assert not s["rythme"]["disponible"] and s["courses"] == []
    r["confirmations"]["stock"] = "2026-12-08 20:00"
    assert stock.etat_stock(e, r, [], T)["nature"] == "saisie"


def test_rythme_couverture_et_point_de_commande():
    """6 deductions de 50 g de PLA noir entre le 18/11 et le 07/12 (20 jours d'historique au 08/12) :
    300 g / 20 j = 15 g/j ; couverture = 700 / 15 = 46,67 j ; delai 5 j -> point de commande = 15 x 5 = 75 g.
    Avec 3 deductions seulement : pas de rythme (historique insuffisant)."""
    e, r = etat_test(), modele.vide()
    jours = ["2026-11-18 20:00", "2026-11-22 10:00", "2026-11-26 10:00", "2026-11-30 10:00", "2026-12-03 10:00", "2026-12-07 10:00"]
    e["historique"] = [{"t": j, "bobine": "PLA noir", "g": 50, "libelle": "test"} for j in jours]
    modele.maj_hypotheses(r, {"delai_reappro_j": 5})
    s = stock.etat_stock(e, r, [], T)
    assert s["rythme"]["disponible"] and s["rythme"]["n"] == 6
    b1 = s["bobines"][0]
    proche(b1["rythme_g_j"], 15.0)
    proche(b1["couverture_j"], 700 / 15)
    proche(b1["point_commande_g"], 75.0)
    assert not b1["a_commander"] and s["bobines"][1]["rythme_g_j"] is None
    e["bobines"][0]["restant_g"] = 60                     # sous le point de commande de 75 g
    s = stock.etat_stock(e, r, [], T)
    assert s["bobines"][0]["a_commander"] and s["courses"][0]["combien"] == 1      # 15 g/j x 30 j - 60 g = 390 g -> 1 bobine
    e["historique"] = e["historique"][:3]
    assert not stock.etat_stock(e, r, [], T)["rythme"]["disponible"]


def test_besoin_et_fin_de_bobine():
    """Stock cible 80 pieces : besoin PLA noir = 80 x 10 g = 800 g > 700 g -> a commander (1 bobine).
    PLA+ blanc a 100 g (seuil de fin de bobine 150 g) : un jeu en demande 5 g x 1,05 = 5,25 g -> 19 jeux, reste 5 g."""
    e, r = etat_test(), modele.vide()
    e["bobines"][1]["restant_g"] = 100
    c = candidat_test(r, stock_cible=80)
    ans = synthese.analyses(dict(e, rentabilite=r), r, journal.agreger(r, e, T), T)
    s = stock.etat_stock(e, r, ans, T)
    b1, b2 = s["bobines"]
    proche(b1["besoin_g"], 800.0)
    assert b1["a_commander"] and b1["bobines_a_commander"] == 1 and "besoin connu" in b1["raisons"][0]
    assert b2["fin_de_bobine"] and b2["finir_avec"][0]["jeux"] == 19
    proche(b2["finir_avec"][0]["reste_apres_g"], 5.0)
    assert "PLA noir" in stock.texte_courses(s["courses"])
    assert c["id"] == s["besoins"][0]["id"]


def test_pesee():
    e, r = etat_test(), modele.vide()
    l = stock.peser(e, r, "b1", 655.4, T)
    assert e["bobines"][0]["restant_g"] == 655.4 and l["ecart_g"] == -44.6 and e["historique"] == []


# ------------------------------------------------------------------ production
def test_parc_et_remboursement():
    """Sans vente : rien de rembourse. Pour finir au prix de 5,00 : net avant amortissement 2,902356 par piece ->
    289 / 2,902356 = 99,57 -> 100 pieces. Heures dispo 12 h/j : 12 / 0,75 = 16 pieces par jour."""
    e, r = etat_test(), modele.vide()
    modele.maj_hypotheses(r, {"heures_dispo_jour": 12})
    candidat_test(r, prix={"etsy": 5.0})
    e2 = dict(e, rentabilite=r)
    agg = journal.agreger(r, e2, T)
    ans = synthese.analyses(e2, r, agg, T)
    proche(ans[0]["capacite"]["unites_jour"], 16.0)
    p = production.parc(e2, r, agg, ans, T)["imprimantes"][0]
    proche(p["cout_horaire"]["total"], 0.1465253, 1e-6)
    proche(p["remboursement"]["rembourse"], 0.0)
    assert p["remboursement"]["pour_finir"]["unites"] == 100
    proche(p["occupation"]["sur_30j_pct"], 0.0)
    proche(p["potentiel"]["heures_libres_30j"], 360.0)


def test_lot_a_lancer():
    """Fenetre de 4 h, un jeu = 1,5 h. Sans besoin saisi : 1 jeu (plafonne). Stock cible 10 : besoin 5 jeux, 4 h -> 2 jeux
    (3 h, 40 g de noir + 10 g de blanc). Avec 30 g de noir seulement : 1 jeu (limite filament)."""
    e, r = etat_test(), modele.vide()
    c = candidat_test(r, prix={"etsy": 5.0})
    e2 = dict(e, rentabilite=r)

    def lot(**kw):
        ans = synthese.analyses(e2, r, journal.agreger(r, e2, T), T)
        return production.lot_a_lancer(e2, r, ans, {"poste": 4}, T, **kw)
    l = lot()
    assert l["lots"][0]["jeux"] == 1 and l["lots"][0]["plafonne"]
    mcand.maj(c, {"stock_cible": 10}, T)
    l = lot()
    x = l["lots"][0]
    assert x["jeux"] == 2 and x["limite"] == "heures" and x["grammes"] == {"b1": 40.0, "b2": 10.0}
    proche(x["heures"], 3.0)
    proche(l["heures_restantes"]["poste"], 1.0)
    proche(x["valeur_si_vendu"], 4 * 5.0)                      # 4 pieces a 5,00
    proche(x["cout_decaisse"], 4 * 0.427644)
    assert l["stock_apres"]["b1"] == 660.0
    e["bobines"][0]["restant_g"] = 30
    assert lot()["lots"][0]["jeux"] == 1 and lot()["lots"][0]["limite"] == "filament"
    assert lot(nuit=True)["lots"] == [] and "nuit" in lot(nuit=True)["ecartes"][0]["raison"]
    # sans fenetre ni heures disponibles saisies : la carte le dit au lieu d'inventer
    ans = synthese.analyses(e2, r, journal.agreger(r, e2, T), T)
    assert production.lot_a_lancer(e2, r, ans, None, T)["fenetres_manquantes"] == ["Imprimante de ce poste"]


# ------------------------------------------------------------------ calendrier
def test_dates_calculees():
    """Dates connues : Paques 31/03/2024, 20/04/2025, 05/04/2026, 28/03/2027. Fete des meres 26/05/2024, 25/05/2025,
    31/05/2026, 30/05/2027, et 04/06/2023 (le dernier dimanche de mai 2023 etait la Pentecote)."""
    assert [calendrier.paques(a) for a in (2024, 2025, 2026, 2027)] == [date(2024, 3, 31), date(2025, 4, 20), date(2026, 4, 5), date(2027, 3, 28)]
    assert [calendrier.fete_des_meres(a) for a in (2023, 2024, 2025, 2026, 2027)] == \
        [date(2023, 6, 4), date(2024, 5, 26), date(2025, 5, 25), date(2026, 5, 31), date(2027, 5, 30)]
    o = {x["cle"]: x["date"] for x in calendrier.occasions(2027)}
    assert o == {"saint_valentin": "2027-02-14", "grands_meres": "2027-03-07", "paques": "2027-03-28", "fete_meres": "2027-05-30",
                 "fete_peres": "2027-06-20", "halloween": "2027-10-31", "vendredi_noir": "2027-11-26", "noel": "2027-12-25"}
    assert {x["cle"]: x["date"] for x in calendrier.occasions(2026)}["vendredi_noir"] == "2026-11-27"
    p = calendrier.prochaines(T)
    assert (p[0]["nom"], p[0]["jours"]) == ("Noël", 17) and (p[1]["nom"], p[1]["jours"]) == ("Saint-Valentin", 68)


def test_retro_planning():
    """Au 08/12/2026, Saint-Valentin 14/02/2027, livraison 5 j, avance 30 j : mise en ligne 15/01, expedition 09/02,
    fin de production 08/02. Noel 2026 avec 30 j d'avance : mise en ligne le 25/11, deja passee -> pas faisable."""
    r = modele.vide()
    sv = next(o for o in calendrier.prochaines(T) if o["cle"] == "saint_valentin")
    rp = calendrier.retro_planning(sv, T, r)
    assert rp["faisable"] is None and all(j["etat"] == "manquant" for j in rp["jalons"])     # delais non saisis : pas inventes
    modele.maj_hypotheses(r, {"delai_expedition_j": 5, "avance_mise_en_ligne_j": 30})
    j = {x["cle"]: x["date"] for x in calendrier.retro_planning(sv, T, r)["jalons"]}
    assert j == {"mise_en_ligne": "2027-01-15", "derniere_expedition": "2027-02-09", "fin_production": "2027-02-08"}
    noel = calendrier.prochaines(T)[0]
    rp = calendrier.retro_planning(noel, T, r)
    assert rp["faisable"] is False and "jalon dépassé" in rp["raisons"][0]
    r["occasions_perso"].append({"id": "o1", "nom": "Marché de printemps", "date": "2027-04-10"})
    c = calendrier.carte(T, r, [])
    assert any(o["nom"] == "Marché de printemps" and o["nature"] == "saisie" for o in c["occasions"])
    assert c["premiere_cible"] == "saint_valentin_2027" and "Saint-Valentin" in c["message"]   # Noel 2026 : hors d'atteinte
    assert calendrier.carte(T, modele.vide(), [])["premiere_cible"] is None                     # delais inconnus : pas de cible


# ------------------------------------------------------------------ boutique
def test_ajouter_a_la_boutique_et_export():
    e, r = etat_test(), modele.vide()
    c = candidat_test(r, prix={"etsy": 5.0})
    e2 = dict(e, rentabilite=r)
    a = analyse(c, e, r)
    try:
        boutique.ajouter(r, c, a, e2, T)
        assert False, "aurait du refuser : liste de controle incomplete"
    except PermissionError as err:
        assert "Photos faites" in str(err)
    try:
        boutique.ajouter(r, c, a, e2, T, forcer=True)
        assert False, "forcer demande une raison"
    except ValueError:
        pass
    # on complete pour de vrai : impression reussie, fiche, photo, droits
    r["impressions"].append(journal.nouvelle_impression({"pieces_bonnes": 2}, c, a["cout"], T))
    mcand.maj(c, {"fiche": {"titre": "Porte-clé prénom", "description": "Deux couleurs ; imprimé à la commande",
                            "mots_cles": "prénom, cadeau"}, "photo": True, "droits_verifies": True}, T)
    a = analyse(c, e, r)
    assert a["controle"]["pret"] and a["etape"] == "pret"
    f = boutique.ajouter(r, c, a, e2, T)
    assert c["statut"] == "boutique" and len(r["boutique"]) == 1 and f["prix"] == 5.0 and f["controles_forces"] == []
    proche(f["cout_revient"]["complet_unite"], 0.8149, 1e-4)
    proche(f["marge_pct"], 56.6, 0.05)
    proche(f["fabrication"]["poids_piece_g"], 12.5)              # (20 + 5) g / 2 pieces
    assert f["mots_cles"] == ["prénom", "cadeau"] and f["source"]["ref"] == "porte_cle"
    assert analyse(c, e, r)["etape"] == "boutique"
    ex = boutique.export_json(r, T)
    assert ex["format"] == "shw3dlab.boutique" and ex["produits"][0]["ref"] == c["id"]
    json.dumps(ex)                                                # serialisable tel quel
    lignes = list(csv.reader(io.StringIO(boutique.export_csv(r)), delimiter=";"))
    assert lignes[0] == boutique.COLONNES and len(lignes) == 2
    d = dict(zip(lignes[0], lignes[1]))
    assert d["prix"] == "5.0" and d["titre"] == "Porte-clé prénom" and d["matieres"] == "PLA, PLA+"
    assert d["description"] == "Deux couleurs ; imprimé à la commande"         # le point-virgule est protege par des guillemets
    # derive : le filament noir double -> le cout monte, la fiche figee le signale
    e2["bobines"][0]["prix_kg"] = 60.0
    dv = boutique.derive(r["boutique"][0], analyse(c, e2, r))
    assert dv["connue"] and dv["ecart_pct"] > 20 and "augmenté" in dv["alerte"]
    assert boutique.retirer(r, c, c["id"], T, "rupture") and c["statut"] == "actif" and r["boutique"] == []


def test_forcer_inscrit_les_cases_assumees():
    e, r = etat_test(), modele.vide()
    c = candidat_test(r, prix={"etsy": 5.0})
    f = boutique.ajouter(r, c, analyse(c, e, r), dict(e, rentabilite=r), T, forcer=True, raison="essai de mise en ligne")
    assert {x["cle"] for x in f["controles_forces"]} == {"eprouve", "fiche", "photo", "droits"}
    assert all(x["raison"] == "essai de mise en ligne" for x in f["controles_forces"])


# ------------------------------------------------------------------ mesures (tranchages)
def test_mesures_depuis_un_dossier_de_job():
    essais = ICI / "sortie" / "_chantier_8894"
    essais.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(essais)) as tmp:
        d = Path(tmp) / "abcdef1234"
        d.mkdir()
        (d / "plateaux.json").write_text(json.dumps([
            {"id": "b1_1", "bobine": "b1", "nb": 2, "types": ["base"], "tient": True},
            {"id": "b2_1", "bobine": "b2", "nb": 2, "types": ["prenom"], "tient": True}]), encoding="utf8")
        (d / "elements.json").write_text(json.dumps([
            {"piece": 0, "type": "base", "ext": [61.0, 20.5, 3.0]}, {"piece": 0, "type": "prenom", "ext": [44.1, 14.1, 3.2]},
            {"piece": 1, "type": "base", "ext": [84.0, 23.2, 3.0]}, {"piece": 1, "type": "prenom", "ext": [67.1, 16.8, 3.2]}]),
            encoding="utf8")
        # G-code minuscule ecrit a la main : 1000 mm de filament extrude en absolu.
        # grammes = 1000 x pi x 0,875^2 / 1000 x 1,24 = 2,98255 g ; l'en-tete trompeur (TIME:6666) ne doit pas etre lu.
        (d / "b1_1_normal.gcode").write_text(";TIME:6666\n;Filament used: 0m\nM82\nG92 E0\nG1 X0 Y0 Z0.2 F6000\n"
                                             "G1 X100 Y0 E500 F1200\nG1 X0 Y0 E1000 F1200\n", encoding="utf8")
        desc = mesures.decrire_job(d)
        assert desc["pieces"] == 2 and desc["dimensions_mm"] == [84.0, 23.2, 3.2] and desc["multicolore"]
        assert desc["qualites"] == {"normal": {"tranches": ["b1_1"], "manquants": ["b2_1"], "complet": False}}
        assert [j["job"] for j in mesures.lister_jobs(tmp)] == ["abcdef1234"]
        cache, appels = {}, []

        def stats(chemin, matiere):
            appels.append(chemin.name)
            from atelier.noyau.slicer import stats_gcode
            return stats_gcode(chemin, matiere)
        m = mesures.mesurer_job(tmp, "abcdef1234", "normal", etat_test(), cache, stats)
        assert not m["complet"] and m["plateaux_manquants"] == ["b2_1"]
        assert m["a_trancher"] == [{"job": "abcdef1234", "plateau": "b2_1", "qualite": "normal", "bobine": "b2"}]
        pl = m["plateaux"][0]
        proche(pl["filament_g"], 2.98, 0.005)
        assert pl["temps_s"] != 6666 and pl["bobine"] == "b1" and pl["prix_kg"] == 20.0
        # temps : 2 trajets de 100 mm a 20 mm/s = 10 s, + ~0 s de montee ; x 1,08 + 60 s = 70 s (a 1 s pres)
        assert 70 <= pl["temps_s"] <= 71, pl["temps_s"]
        mesures.mesurer_job(tmp, "abcdef1234", "normal", etat_test(), cache, stats)
        assert appels == ["b1_1_normal.gcode"]                    # 2e appel : cache, le G-code n'est pas relu
        for mauvais in ("../x", "ABC", ""):
            try:
                mesures.mesurer_job(tmp, mauvais, "normal", etat_test())
                assert False
            except (ValueError, FileNotFoundError):
                pass


# ------------------------------------------------------------------ synthese
def test_synthese_etat_vide_est_honnete():
    """Etat d'installation (2 bobines par defaut, aucun historique, aucun candidat) : rien d'invente, tout est signale."""
    t = synthese.tableau(etat_test(), None, T)
    assert len(t["cartes"]) == 11 and {c["groupe"] for c in t["cartes"]} == {"decider", "produire", "proteger"}
    b = t["bandeau"]
    assert b["prets"] == 0 and b["meilleur"] is None and b["candidats"] == 0
    proche(b["argent_immobilise"]["total"], 19.5)
    assert b["argent_immobilise"]["nature"] == "a_confirmer"
    assert [a["action"] for a in b["actions"]] == ["creer_candidat", "confirmer_stock", "confirmer_couts"]
    assert t["journal"]["vide"] and t["classement"]["classes"] == [] and t["lot"]["lots"] == []
    assert "marche_etsy" not in t["couts"]                         # la fourchette non sourcee du code n'est pas reprise
    json.dumps(t)


def test_synthese_complete_serialisable():
    e, r = etat_test(), modele.vide()
    c = candidat_test(r, prix={"etsy": 5.0}, occasions=["saint_valentin"])
    r["idees"].append({"id": "d1", "nom": "Marque-page", "prix_vise": 6.0, "canal": "etsy", "statut": "ouverte", "demandes": 2,
                       "cree": "2026-12-01 10:00"})
    cat = [{"genre": "creer", "ref": "porte_cle", "nom": "Porte-clé prénom", "cat": "Créer"},
           {"genre": "c3d", "ref": "vase", "nom": "Vase", "cat": "Création 3D"}]
    proj = [{"id": "p1", "nom": "ServBuddy v2.6", "type": "servbuddy_v26", "famille": "ServBuddy", "archive": True, "date": "2026-10-01 10:00"},
            {"id": "p2", "nom": "ServBuddy v2.7", "type": "servbuddy", "famille": "ServBuddy", "archive": False, "date": "2026-11-01 10:00"}]
    t = synthese.tableau(e, r, T, cat, proj)
    json.dumps(t)
    assert "_candidat" not in t["candidats"][0]
    assert [s["ref"] for s in t["idees"]["deja_generables"]] == ["vase"]            # porte_cle a deja son candidat
    assert [(p["nom"], p["versions"]) for p in t["idees"]["projets"]] == [("ServBuddy v2.7", 2)]   # une ligne par famille
    proche(t["idees"]["saisies"][0]["budget"]["cout_complet_max"], 1.24)
    proche(t["idees"]["saisies"][0]["budget"]["ratio_g_h"], 25.0 / 1.5, 1e-6)       # debit reel des mesures : 25 g en 1,5 h
    assert t["bandeau"]["meilleur"]["id"] == c["id"]
    sv = next(o for o in t["calendrier"]["occasions"] if o["cle"] == "saint_valentin")
    assert sv["candidats"][0]["id"] == c["id"]
    assert t["marge"]["candidats"][0]["repartition"][0]["poste"] == "commande"      # l'emballage pese plus que le filament
    assert t["bandeau"]["fiabilite"]["par_nature"]["tranchage"] >= 1


# ------------------------------------------------------------------ routes (sur une copie des donnees)
def routes():
    """Essai des routes avec le vrai serveur FastAPI en memoire, SHW_DATA pointe sur une COPIE de data/atelier.json."""
    copie = ICI / "sortie" / "_chantier_8894" / "data_tests"
    if copie.exists():
        shutil.rmtree(copie)
    copie.mkdir(parents=True)
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    if vrai.exists():
        shutil.copy(vrai, copie / "atelier.json")
    if "server.app" in sys.modules:
        print("SAUTE routes : server.app deja charge sur d'autres donnees")
        return
    os.environ["SHW_DATA"] = str(copie)
    os.environ["SHW_SYNCHRO"] = "0"
    from fastapi.testclient import TestClient
    import server.app as appli
    assert Path(appli.ETAT).resolve() == (copie / "atelier.json").resolve(), "l'instance de test doit ecrire dans la copie"
    c = TestClient(appli.app)
    ext = c.get("/api/extensions").json()
    assert "rentabilite" in ext["chargees"], ext
    s = c.get("/api/rentabilite/synthese").json()
    assert len(s["cartes"]) == 11 and s["journal"]["vide"]
    print(f"   synthese : {len(s['idees']['deja_generables'])} objets generables sans candidat, "
          f"{len(s['idees']['projets'])} familles de projets, sources indisponibles : {s['sources_indisponibles']}")
    etat0 = c.get("/api/etat").json()
    # --- candidat + mesure saisie
    r = c.post("/api/rentabilite/candidats", json={"nom": "Porte-clé prénom", "source": {"genre": "creer", "ref": "porte_cle"},
                                                   "min_unite": 1.5, "consommables": [{"nom": "anneau", "qte": 1, "prix_unitaire": 0.12},
                                                                                      {"nom": "colle", "qte": 1, "prix_unitaire": 0.03}]})
    assert r.status_code == 200, r.text
    cid = r.json()["candidat"]["id"]
    assert c.post("/api/rentabilite/candidats", json={"nom": ""}).status_code == 400
    assert c.post(f"/api/rentabilite/candidats/{cid}", json={"champ_inconnu": 1}).status_code == 400
    assert c.get("/api/rentabilite/candidats/inconnu").status_code == 404
    b = {x["id"]: x for x in etat0["bobines"]}
    if "b1" in b and "b2" in b and b["b1"]["prix_kg"] == 20.0 and b["b2"]["prix_kg"] == 22.0 and etat0["couts"] == {**etat0["couts"], **{k: v for k, v in COUTS.items()}}:
        r = c.post(f"/api/rentabilite/candidats/{cid}/mesure", json={"plateaux": MESURE["plateaux"], "pieces": 2, "origine": "saisie"})
        assert r.status_code == 200, r.text
        proche(r.json()["analyse"]["cout"]["unite"]["complet"], 0.814894)      # meme calcul a la main que le test du moteur
        proche(r.json()["analyse"]["prix"]["conseille"], 4.767809, 1e-5)
        # --- /api/prix (existant) et le moteur donnent le meme prix sur le cas simple
        ap = c.post("/api/prix", json={"cout_impression_piece": 0.117}).json()
        assert ap["prix_conseille"] == 4.05 and ap["cout_revient"] == 0.92, ap     # 1,397 / 0,345 = 4,0493 ; 0,917 -> 0,92
        # --- simulation sans ecriture
        sim = c.post("/api/rentabilite/prix", json={"candidat": cid, "modifs": {"prix": {"etsy": 5.0}}}).json()
        proche(sim["resultat"]["net"], 2.830106)
        assert c.get(f"/api/rentabilite/candidats/{cid}").json()["candidat"]["prix"] == {}       # rien n'a ete ecrit
        # --- prix, impression declaree (stock deduit), vente
        assert c.post(f"/api/rentabilite/candidats/{cid}", json={"prix": {"etsy": 5.0}}).status_code == 200
        assert c.post(f"/api/rentabilite/candidats/{cid}", json={"statut": "boutique"}).status_code == 409
        assert c.post(f"/api/rentabilite/candidats/{cid}/boutique", json={}).status_code == 409    # pas pret
        r = c.post("/api/rentabilite/journal/impression", json={"candidat": cid, "jeux": 1, "pieces_bonnes": 2, "pieces_ratees": 0,
                                                                "duree_reelle_s": 5600}).json()
        assert r["ligne"]["grammes"] == {"b1": 20.0, "b2": 5.0} and r["ligne"]["deduit"]
        e1 = c.get("/api/etat").json()
        b1 = {x["id"]: x for x in e1["bobines"]}
        proche(b1["b1"]["restant_g"], b["b1"]["restant_g"] - 20.0)
        proche(b1["b2"]["restant_g"], b["b2"]["restant_g"] - 5.0)
        assert len(e1["historique"]) == len(etat0["historique"]) + 2
        assert e1["couts"] == etat0["couts"] and e1["imprimante"] == etat0["imprimante"]         # les autres cles sont intactes
        v = c.post("/api/rentabilite/journal/vente", json={"candidat": cid, "qte": 1, "encaisse": 5.0}).json()["ligne"]
        proche(v["couts"]["complet"], 0.814894 + 0.35)
        j = c.get("/api/rentabilite/journal").json()
        proche(j["ventes"]["net"], 2.830106)
        # --- annulation de l'impression : le filament revient
        assert c.delete(f"/api/rentabilite/journal/impression/{r['ligne']['id']}").json()["ok"]
        e2 = c.get("/api/etat").json()
        proche({x["id"]: x for x in e2["bobines"]}["b1"]["restant_g"], b["b1"]["restant_g"])
        assert len(e2["historique"]) == len(etat0["historique"])
        # --- boutique : force avec raison, export, retrait
        r = c.post(f"/api/rentabilite/candidats/{cid}/boutique", json={"forcer": True, "raison": "essai"})
        assert r.status_code == 200 and r.json()["candidat"]["statut"] == "boutique", r.text
        ex = c.get("/api/rentabilite/boutique").json()
        assert ex["format"] == "shw3dlab.boutique" and ex["produits"][0]["prix"] == 5.0
        csv_ = c.get("/api/rentabilite/boutique.csv")
        assert csv_.status_code == 200 and csv_.text.lstrip("﻿").startswith("ref;nom;titre") and "Porte-clé prénom" in csv_.text
        assert c.delete(f"/api/rentabilite/candidats/{cid}/boutique").json()["ok"]
    else:
        print("   (etat copie different des valeurs par defaut : les controles chiffres des routes sont sautes)")
    # --- mesure sur un VRAI tranchage de l'atelier
    jobs = c.get("/api/rentabilite/tranchages").json()["jobs"]
    print(f"   tranchages reels trouves : {len(jobs)}")
    reel = next((j for j in jobs if j["job"] == "e9a8354d12"), None)
    if reel:
        m = c.post("/api/rentabilite/mesurer", json={"job": "e9a8354d12", "qualite": "rapide"}).json()
        assert m["plateaux"][0]["temps_s"] == 1715 and abs(m["plateaux"][0]["filament_g"] - 8.2) < 0.01, m["plateaux"]
        assert m["plateaux_manquants"] == ["b2_1"] and not m["complet"]
        assert m["a_trancher"] == [{"job": "e9a8354d12", "plateau": "b2_1", "qualite": "rapide", "bobine": "b2"}]
        r = c.post(f"/api/rentabilite/candidats/{cid}/mesure", json={"job": "e9a8354d12", "qualite": "rapide"}).json()
        assert not r["analyse"]["cout"]["complet"]
        assert any(a["code"] == "mesure_incomplete" for a in r["analyse"]["cout"]["alertes"])
        assert not {x["cle"]: x["ok"] for x in r["analyse"]["controle"]["cases"]}["mesure"]
        print("   job reel e9a8354d12 : 1715 s, 8,2 g, plateau b2_1 manquant -> cout marque incomplet")
    complet = next((j for j in jobs if any(q["complet"] for q in j["qualites"].values())), None)
    if complet:
        q = next(k for k, v in complet["qualites"].items() if v["complet"])
        m = c.post("/api/rentabilite/mesurer", json={"job": complet["job"], "qualite": q}).json()
        assert m["complet"] and m["plateaux"] and all(p["temps_s"] > 60 and p["filament_g"] > 0 for p in m["plateaux"])
        print(f"   job reel complet {complet['job']} ({q}) : " + ", ".join(f"{p['id']} {p['temps_s']} s {p['filament_g']} g" for p in m["plateaux"]))
    assert c.post("/api/rentabilite/mesurer", json={"job": "../etc", "qualite": "normal"}).status_code == 400
    assert c.post("/api/rentabilite/mesurer", json={"job": "0000000000", "qualite": "normal"}).status_code == 404
    # --- hypotheses, canaux, confirmations, idees, accessoires, pesee, occasions, lot, calendrier
    h = c.post("/api/rentabilite/hypotheses", json={"valeurs": {"heures_dispo_jour": 10, "delai_expedition_j": 4},
                                                    "heures_dispo_par_imprimante": {"poste": 12},
                                                    "charges_fixes": [{"nom": "abonnement", "montant": 5}]}).json()
    assert h["hypotheses"]["heures_dispo_jour"]["valeur"] == 10 and h["heures_dispo_par_imprimante"] == {"poste": 12.0}
    assert c.post("/api/rentabilite/hypotheses", json={"valeurs": {"inconnue": 1}}).status_code == 400
    assert c.post("/api/rentabilite/hypotheses", json={"heures_dispo_par_imprimante": {"poste": 30}}).status_code == 400
    assert any(x["id"] == "boutique" and x["pct"] == 1.4 for x in c.post("/api/rentabilite/canaux", json={"id": "boutique", "pct": 1.4, "fixe_commande": 0.25}).json())
    assert c.delete("/api/rentabilite/canaux/etsy").status_code == 409
    assert "stock" in c.post("/api/rentabilite/confirmer", json={"quoi": "stock"}).json()
    assert c.post("/api/rentabilite/confirmer", json={"quoi": "autre"}).status_code == 400
    i = c.post("/api/rentabilite/idees", json={"nom": "Marque-page lampe", "prix_vise": 6}).json()
    assert c.post("/api/rentabilite/idees", json={"id": i["id"], "plus_une_demande": True}).json()["demandes"] == 1
    assert c.post("/api/rentabilite/idees", json={"id": i["id"], "statut": "ecartee"}).status_code == 400      # raison exigee
    assert c.post("/api/rentabilite/idees", json={"id": i["id"], "statut": "ecartee", "raison": "droits"}).json()["statut"] == "ecartee"
    acc = c.post("/api/rentabilite/accessoires", json={"nom": "Anneau 25 mm", "prix_unitaire": 0.12, "stock": 40, "seuil": 50}).json()
    assert acc[0]["stock"] == 40
    cons = c.get("/api/rentabilite/consommables").json()
    assert any(x["genre"] == "accessoire" for x in cons["courses"]) and cons["nature"] == "saisie"
    bid = etat0["bobines"][0]["id"]
    p = c.post("/api/rentabilite/pesee", json={"bobine": bid, "grammes": 512.3}).json()
    assert p["pesee"]["apres_g"] == 512.3
    assert c.post("/api/rentabilite/pesee", json={"bobine": "zzz", "grammes": 1}).status_code == 404
    assert c.post("/api/rentabilite/occasions", json={"nom": "Marché", "date": "2027-04-10"}).json()[0]["date"] == "2027-04-10"
    assert c.post("/api/rentabilite/occasions", json={"nom": "Marché", "date": "pas une date"}).status_code == 400
    cal = c.get("/api/rentabilite/calendrier").json()
    assert any(o["nom"] == "Marché" for o in cal["occasions"]) and any(o["cle"] == "paques" for o in cal["occasions"])
    lot = c.post("/api/rentabilite/lot", json={"fenetres": {"poste": 8}}).json()
    assert "lots" in lot and "note" in lot
    parc = c.get("/api/rentabilite/parc").json()
    ids = [i["id"] for i in parc["imprimantes"]]
    cible = next((i for i in parc["imprimantes"] if i["id"] == "poste"), None)
    if cible is None:      # l'onglet Impression a migre la K2 SE dans la cle "imprimantes" : elle n'est plus "poste"
        assert parc["imprimantes"] and parc["imprimantes"][0]["heures_dispo_jour"]["valeur"] == 10, (ids, parc["imprimantes"][0]["heures_dispo_jour"])
    else:
        assert cible["heures_dispo_jour"]["valeur"] == 12, cible["heures_dispo_jour"]
    src = c.get("/api/rentabilite/sources").json()
    assert any(g["genre"] == "creer" and g["ref"] == "porte_cle" for g in src["generables"])
    print(f"   sources : {len(src['generables'])} generables, {len(src['projets'])} projets, indisponibles : {src['indisponibles']}")
    # --- la cle "rentabilite" vit dans l'etat sans casser le reste, et le vrai fichier n'a pas bouge
    e3 = c.get("/api/etat").json()
    assert set(etat0) <= set(e3) and "rentabilite" in e3 and e3["couts"] == etat0["couts"]
    assert c.post("/api/couts", json={"couts": {"marge_cible_pct": 50}}).status_code == 200
    assert c.get("/api/rentabilite/export").json()["candidats"][cid]["nom"] == "Porte-clé prénom"    # /api/couts garde la cle
    assert c.get("/api/rentabilite/synthese").json()["candidats"][0]["prix"]["marge_cible_pct"] == 50
    assert c.delete(f"/api/rentabilite/candidats/{cid}").json()["corbeille"] == 1
    assert (vrai.read_bytes() if vrai.exists() else None) == avant, "le vrai data/atelier.json a ete modifie !"
    print("   vrai data/atelier.json inchange (comparaison octet par octet)")


def test_taux_echec_exige_plusieurs_impressions():
    # 1 seule impression de 10 bonnes pieces : 10 pieces >= 10 mais 1 impression < 5 -> reste "manquant"
    rent = modele.normaliser({})
    t = mcouts.taux_echec({}, rent, {"impressions": 1, "pieces": 10, "ratees": 0})
    assert t["nature"] == "manquant" and t["pct"] == 0.0, t
    assert "1 impression" in t["source"], t["source"]
    # 5 impressions, 12 pieces dont 3 jetees : 3/12 = 25 %
    t = mcouts.taux_echec({}, rent, {"impressions": 5, "pieces": 12, "ratees": 3})
    assert t["nature"] == "mesure" and abs(t["pct"] - 25.0) < 1e-9, t
    # saisie >= 100 refusee a la validation du candidat
    try:
        mcand.maj(mcand.nouveau({"nom": "x"}, T), {"taux_echec_pct": 100}, T)
        raise AssertionError("100 % aurait du etre refuse")
    except ValueError:
        pass


def test_seuil_tresorerie_et_complet():
    # charges 20 EUR/mois, contribution 5 -> 20/5 = 4 commandes ; net 2 -> 20/2 = 10 commandes
    assert mprix.seuil_rentabilite(20, 5)["commandes_mois"] == 4
    assert mprix.seuil_rentabilite(20, 2)["commandes_mois"] == 10


def main():
    quoi = sys.argv[1] if len(sys.argv) > 1 else "tout"
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    if quoi != "moteur":
        tests.append(("routes", routes))
    echecs = 0
    for nom, fn in tests:
        try:
            fn()
            print(f"OK    {nom}")
        except Exception as e:                     # un test qui plante est un echec, et on continue pour tout voir
            echecs += 1
            import traceback
            print(f"ECHEC {nom} : {type(e).__name__} : {e}")
            traceback.print_exc(limit=4)
    print(f"\n{len(tests) - echecs}/{len(tests)} tests reussis")
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
