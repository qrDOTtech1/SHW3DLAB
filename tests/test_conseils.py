"""Tests des conseils automatiques de Rentabilite (atelier/rentabilite/conseils.py). Hors ligne, aucune imprimante.

    python tests/test_conseils.py

Valeurs attendues calculees a la main en commentaire."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))

from atelier.rentabilite import conseils as C, modele, synthese  # noqa: E402

T = datetime(2026, 12, 10, 12, 0)
OK = 0


def verif(cond, msg):
    global OK
    assert cond, msg
    OK += 1


def ana(cid, nom, net, mh, cout=2.0, matiere="PLA"):
    return {"id": cid, "nom": nom, "statut": "actif", "resultat": {"net": net, "marge_pct": 40.0} if net is not None else None,
            "resultat_conseille": None, "marge_h_machine": mh, "base_resultat": "fixe" if net is not None else None,
            "cout": {"disponible": True, "unite": {"complet": cout}}, "_candidat": {"impression": {"matiere": matiere}}}


def ts(d):
    return d.timestamp()


def etat_base():
    rent = modele.normaliser({"candidats": {
        "a": {"id": "a", "nom": "Porte-clé", "mesures": [{"job": "jobA"}]},
        "b": {"id": "b", "nom": "Vase", "mesures": [{"job": "jobB"}]},
        "n": {"id": "n", "nom": "Perdant", "mesures": []}}})
    for k in ("a", "b", "n"):
        rent["candidats"][k]["mesures"] = [{"job": "job" + k.upper()}] if k != "n" else []
    hist = [{"t": modele.maintenant_txt(T - timedelta(days=d)), "bobine": "Noir", "bobine_id": "b1", "g": 30.0} for d in (2, 4, 6)]
    etat = {"couts": {"electricite_kwh": 0.25, "puissance_w": 100, "machine_prix": 300.0, "machine_vie_h": 3000, "buse_eur_h": 0.0},
            "bobines": [{"id": "b1", "nom": "Noir", "matiere": "PLA", "restant_g": 90.0, "prix_kg": 20.0, "atelier": "steven"},
                        {"id": "b2", "nom": "Blanc", "matiere": "PLA", "restant_g": 800.0, "prix_kg": 20.0, "atelier": "steven"}],
            "historique": hist, "rentabilite": rent}
    debut = T - timedelta(days=1)
    fini = []
    # Vase : 4 impressions suivies, 2 arretees -> 50 % d'echec
    for i, st in enumerate(("terminee", "arretee", "arretee", "terminee")):
        fini.append({"imprimante": "k2", "imprimante_nom": "K2", "job": "jobB", "fichier": "vase.gcode", "statut": st,
                     "debut": ts(debut) + i * 10000, "fin": ts(debut) + i * 10000 + 3600,
                     "deduction": [{"bobine": "b2", "g": 50.0}]})
    # Porte-cle : 1 terminee, 30 min, 10 g
    fini.append({"imprimante": "k2", "job": "jobA", "fichier": "pc.gcode", "statut": "terminee",
                 "debut": ts(debut), "fin": ts(debut) + 1800, "deduction": [{"bobine": "b1", "g": 10.0}]})
    return etat, rent, {"fini": fini, "en_cours": {}}


def test_moteur():
    etat, rent, suivi = etat_base()
    ans = [ana("a", "Porte-clé", 3.0, 9.0), ana("b", "Vase", 2.0, 4.0), ana("n", "Perdant", -1.5, -2.0)]
    agg = {"par_candidat": {}, "par_imprimante": {}}
    ent = [{"imprimante": "k2", "nom": "K2", "taches": [{"titre": "Graisser les axes", "a_signaler": True}]}]
    stocks = {"hugo": {"bobines": [{"matiere": "PLA", "restant_g": 2000.0}]}}
    r = C.generer(etat, rent, ans, agg, T, suivi, ent, "steven", stocks)
    codes = [c["code"] for c in r["conseils"]]
    verif(len(r["conseils"]) == 5, f"5 conseils au maximum, obtenu {codes}")
    # impacts : marge_negative 100+1.5=101.5 ; echecs 60+50=110 ; entretien 40+20*2+5=85 ; bobine 50+(10-jours)*3 ;
    # bobine Noir : 90 g, 3 deductions de 30 g, la plus ancienne il y a 6 j -> 90/6 = 15 g/j -> 6 j -> impact 62 ; meilleur 30+9=39 ; atelier 25
    verif(codes[0] == "echecs_produit", codes)
    verif(codes[1] == "marge_negative", codes)
    verif(codes[2] == "entretien", codes)
    verif(codes[3] == "bobine", codes)
    verif(codes[4] == "meilleur_produit", codes)
    ech = r["conseils"][0]
    verif(ech["chiffre"].startswith("2 ratée(s) sur 4 (50 %)"), ech["chiffre"])
    verif(ech["source"] == "mesuré (4 impressions)", ech["source"])
    neg = r["conseils"][1]
    verif(neg["chiffre"] == "-1,50 € par vente" and neg["source"].startswith("estimé"), neg)
    verif("2 impression(s) ratée(s) sur 5" in r["conseils"][2]["phrase"], r["conseils"][2]["phrase"])
    bob = r["conseils"][3]
    verif(bob["chiffre"] == "vide dans 6 jour(s)" and bob["source"] == "mesuré (3 déductions)", bob)
    mp = r["conseils"][4]
    verif(mp["cible"] == "a" and mp["chiffre"] == "9,00 €/h de machine", mp)
    verif(mp["source"] == "mesuré (1 impression)", mp["source"])
    # cout reel Porte-cle : 0.5 h x (300/3000 + 0.1 kW x 0.25) = 0.5 x 0.125 = 0.0625 ; + 10 g x 20 €/kg = 0.20 -> 0.2625
    pa = next(p for p in r["indicateurs"]["produits"] if p["id"] == "a")
    verif(abs(pa["reel"]["cout"] - 0.2625) < 1e-3, pa["reel"])
    verif(pa["reel"]["heures"] == 0.5 and pa["reel"]["grammes"] == 10.0, pa["reel"])
    pb = next(p for p in r["indicateurs"]["produits"] if p["id"] == "b")
    verif(pb["impressions"] == 4 and pb["ratees"] == 2 and pb["taux_echec"] == 0.5, pb)
    mk = r["indicateurs"]["machines"][0]
    # heures : 4 x 1 h + 0.5 h = 4.5 ; grammes 4 x 50 + 10 = 210
    verif(mk["impressions"] == 5 and mk["ratees"] == 2 and mk["heures"] == 4.5 and mk["grammes"] == 210, mk)
    verif(r["indicateurs"]["matieres"] == {"steven": {"PLA": 890}, "hugo": {"PLA": 2000}}, r["indicateurs"]["matieres"])


def test_atelier_mieux_place():
    etat, rent, suivi = etat_base()
    ans = [ana("a", "Porte-clé", 3.0, 9.0)]
    r = C.generer(etat, rent, ans, {"par_candidat": {}, "par_imprimante": {}}, T, {"fini": []}, [], "steven",
                  {"hugo": {"bobines": [{"matiere": "PLA", "restant_g": 2000.0}]}})
    at = next((c for c in r["conseils"] if c["code"] == "atelier"), None)
    verif(at and at["cible"] == "hugo" and at["chiffre"] == "2,00 kg de PLA", at)


def test_sans_donnees():
    rent = modele.normaliser({})
    etat = {"couts": {}, "bobines": [], "historique": [], "rentabilite": rent}
    r = C.generer(etat, rent, [], {"par_candidat": {}, "par_imprimante": {}}, T, None, None)
    verif(r["conseils"] == [], r["conseils"])
    verif(len(r["a_mesurer"]) >= 2, r["a_mesurer"])        # rien invente : on dit quoi mesurer


def test_pas_de_taux_sur_peu():
    etat, rent, suivi = etat_base()
    suivi["fini"] = [f for f in suivi["fini"] if f["job"] == "jobB"][:2]      # 2 impressions < 3 : pas de conseil d'echec
    r = C.generer(etat, rent, [ana("b", "Vase", 2.0, 4.0)], {"par_candidat": {}, "par_imprimante": {}}, T, suivi)
    verif(not any(c["code"] == "echecs_produit" for c in r["conseils"]), r["conseils"])


def test_tableau_integre():
    import test_rentabilite as TR
    etat = TR.etat_test()
    t = synthese.tableau(etat, etat.get("rentabilite"), TR.T)
    verif("conseils" in t and "indicateurs" in t["conseils"], "synthese sans conseils")
    avant = synthese.tableau(etat, etat.get("rentabilite"), TR.T)
    verif([a["prix"] for a in avant["candidats"]] == [a["prix"] for a in t["candidats"]], "prix changes")


if __name__ == "__main__":
    sys.path.insert(0, str(ICI / "tests"))
    for f in (test_moteur, test_atelier_mieux_place, test_sans_donnees, test_pas_de_taux_sur_peu, test_tableau_integre):
        f()
    print(f"test_conseils : TOUT OK, {OK} vérifications")
