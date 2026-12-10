"""Tests du panneau SUIVI DES IMPRESSIONS (atelier/impression/historique.py) : agregation journal + suivi + collecte +
galerie, resultats, filtres, chiffres, fiche detaillee. Lecture pure, aucune imprimante.

    python tests/test_historique.py
"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.impression import historique as H  # noqa: E402

OK = 0


def ok(c, m):
    global OK
    assert c, m
    OK += 1


NOW = datetime(2026, 12, 10, 18, 0).timestamp()
T1, T2, T3, T4 = NOW - 3 * 3600, NOW - 2 * 3600, NOW - 3600, NOW - 40 * 86400
J = [
    {"ts": T1 - 30, "genre": "preparation", "imprimante": "a1", "nom": "A1", "fichier": "cle_fine.gcode.3mf"},
    {"ts": T1, "genre": "lancement", "imprimante": "a1", "nom": "A1", "fichier": "cle_fine.gcode.3mf", "job": "j1",
     "options": {"nivellement": True}, "calibration": True, "calibration_raison": "1re du jour"},
    {"ts": T1 + 600, "genre": "pause", "imprimante": "a1", "nom": "A1"},
    {"ts": T1 + 700, "genre": "reprise", "imprimante": "a1", "nom": "A1"},
    {"ts": T2, "genre": "lancement", "imprimante": "k2", "nom": "K2", "fichier": "boite_std.gcode", "job": "j2", "options": {}},
    {"ts": T2 + 300, "genre": "annulation", "imprimante": "k2", "nom": "K2"},
    {"ts": T3, "genre": "lancement", "imprimante": "a1", "nom": "A1", "fichier": "cle_fine.gcode.3mf", "job": "j1", "options": {}},
    {"t": datetime.fromtimestamp(T4).strftime("%Y-%m-%d %H:%M:%S"), "genre": "lancement", "imprimante": "k2", "nom": "K2",
     "fichier": "vieux.gcode", "job": "j3"},
]
SUIVI = {"en_cours": {"a1": {"id": "f3", "imprimante": "a1", "job": "j1", "fichier": "cle_fine.gcode.3mf", "debut": T3 + 2,
                             "statut": "en_cours", "progression": 42, "besoins": [{"grammes": 30}]}},
         "fini": [{"id": "f1", "imprimante": "a1", "imprimante_nom": "A1", "job": "j1", "fichier": "cle_fine.gcode.3mf",
                   "debut": T1 + 1, "fin": T1 + 3300, "statut": "terminee", "progression": 100, "photo": "f1.jpg",
                   "besoins": [{"grammes": 30}], "deduction": [{"bobine": "b1", "nom": "PLA", "g": 32.0}]},
                  {"id": "f2", "imprimante": "k2", "job": "j2", "fichier": "boite_std.gcode", "debut": T2 + 1,
                   "fin": T2 + 320, "statut": "arretee", "progression": 10, "deduction": [{"bobine": "b1", "g": 5}]},
                  {"id": "f9", "imprimante": "k2", "job": "j2", "fichier": "boite_std.gcode", "debut": NOW - 5 * 3600,
                   "fin": NOW - 4 * 3600, "statut": "terminee"}]}
COL = [{"id": "c1", "imprimante": "a1", "fichier": "cle_fine.gcode.3mf", "lance": T1 + 3, "qualite": "fine",
        "reglages": {"couche_mm": 0.12}, "retour": {"reussie": True, "note": 4, "date": T1 + 4000}},
       {"id": "c3", "imprimante": "a1", "fichier": "cle_fine.gcode.3mf", "lance": T3 + 3, "qualite": "fine", "retour": None}]
CARTES = [{"job": "j1", "fichier": "cle_fine.gcode.3mf", "nom": "Clé", "projet_nom": "Porte-clé", "matiere": "PLA",
           "couleurs": ["#ff0000", "#000000"], "temps_s": 3000, "grammes": 31},
          {"job": "j2", "fichier": "boite_std.gcode", "nom": "Boîte", "projet_nom": "Boîte", "temps_s": 1800}]
ETAT = {"bobines": [{"id": "b1", "prix_kg": 25.0}], "couts": {"machine_prix": 300, "machine_vie_h": 3000}}

L = H.construire(J, SUIVI, COL, CARTES, ETAT, {"a1": "Steven", "k2": "Hugo"}, NOW)
ok(len(L) == 5, f"5 impressions (4 lancements + 1 suivi seul) : {len(L)}")
ok(L[0]["id"] == "f3" and L[0]["resultat"] == "en_cours" and L[0]["a_noter"], "la plus recente en tete, en cours")
a = next(x for x in L if x["id"] == "f1")
ok(a["resultat"] == "reussie" and a["note"] == 4 and a["photo"] == "f1", "reussie, note, photo")
ok(a["calibration"] and a["pauses"] == 1 and a["changements_couleur"] == 1, "calibration, pause, couleurs")
ok(a["temps_prevu_s"] == 3000 and abs(a["temps_reel_s"] - 3299) < 1, "temps prevu/reel")
ok(a["grammes_prevus"] == 30 and a["grammes_reels"] == 32, "grammes prevus/reels")
ok(a["cout"] == round(32 / 1000 * 25 + 3299 / 3600 * 0.1, 2), f"cout {a['cout']}")
ok(a["atelier"] == "Steven" and a["produit"] == "Porte-clé" and a["qualite"] == "fine", "atelier, produit, qualite")
b = next(x for x in L if x["id"] == "f2")
ok(b["resultat"] == "annulee", "annulation du journal -> annulee")
ok(next(x for x in L if x["id"] == "f9")["resultat"] == "a_noter", "fiche sans lancement au journal gardee")
v = next(x for x in L if x["fichier"] == "vieux.gcode")
ok(v["resultat"] == "inconnue" and v["id"].startswith("j"), "lancement sans suivi : fin non vue, date texte lue")

ok(len(H.filtrer(L, machine="a1")) == 2, "filtre machine")
ok(len(H.filtrer(L, atelier="Hugo")) == 3, "filtre atelier")
ok(len(H.filtrer(L, resultat="annulee")) == 1, "filtre resultat")
ok(len(H.filtrer(L, produit="Boîte")) == 2, "filtre produit")
ok(len(H.filtrer(L, periode="aujourdhui", maintenant=NOW)) == 4, "periode aujourd'hui")
ok(len(H.filtrer(L, periode="mois", maintenant=NOW)) == 4, "periode mois exclut 40 j")
ok(len(H.filtrer(L, q="clé")) == 2, "recherche par nom")

c = H.chiffres(L, NOW)
ok(c["impressions"] == 4 and c["jugees"] == 2 and c["reussite_pct"] == 100, f"chiffres {c}")
ok(c["grammes"] == 37 and c["ecart_temps_pct"] == 55.0, f"grammes / ecart {c}")

d = H.detail(a)
etapes = [x["etape"] for x in d["chronologie"]]
ok(etapes[0] == "Préparation vérifiée" and "Calibration du plateau" in etapes and "Pause" in etapes
   and "Fin constatée" in etapes and etapes[-1] == "Retour noté", f"chronologie {etapes}")
ok(d["reglages"] == {"couche_mm": 0.12} and d["options"] == {"nivellement": True}, "reglages utilises")
ok(not any(k.startswith("_") for k in d) and not any(x.get("fichier") == "boite_std.gcode" for x in d["journal"]),
   "journal brut propre a l'impression")
ok(all(not k.startswith("_") for k in H.publique(a)), "publique sans champs internes")
ok(H.construire([], {}, [], [], None, None, NOW) == [], "vide")
print(f"test_historique : {OK} verifications OK")
