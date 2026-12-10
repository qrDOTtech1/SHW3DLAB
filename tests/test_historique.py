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
# f1 : 3299 s murales - 100 s de pause (journal pause -> reprise) = 3199 s machine pour 3000 prevues ; f9 : +100 %
ok(c["grammes"] == 37 and c["ecart_temps_pct"] == 53.3, f"grammes / ecart sur le temps machine {c}")
ok(a["temps_pause_s"] == 100 and a["pause_source"] == "journal" and a["temps_machine_s"] == 3199, "pause du journal")

d = H.detail(a)
etapes = [x["etape"] for x in d["chronologie"]]
ok(etapes[0] == "Préparation vérifiée" and "Calibration du plateau" in etapes and "Pause" in etapes
   and "Fin constatée" in etapes and etapes[-1] == "Retour noté", f"chronologie {etapes}")
ok(d["reglages"] == {"couche_mm": 0.12} and d["options"] == {"nivellement": True}, "reglages utilises")
ok(not any(k.startswith("_") for k in d) and not any(x.get("fichier") == "boite_std.gcode" for x in d["journal"]),
   "journal brut propre a l'impression")
ok(all(not k.startswith("_") for k in H.publique(a)), "publique sans champs internes")
ok(H.construire([], {}, [], [], None, None, NOW) == [], "vide")

# ---- temps machine / attente en pause / grammes : cas de la carte NFC Standard (21 min prevues, 1 h 15 murales)
import tempfile  # noqa: E402
B = NOW - 3 * 3600
from atelier.impression.suivi import Suivi  # noqa: E402
import atelier.impression.suivi as SM  # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    horloge = [B + 1000.0]
    _vrai_time = SM.time.time
    SM.time.time = lambda: horloge[0]
    su = Suivi(Path(tmp))
    su.prevoir("k2", "jn", "carte_std.gcode", [{"bobine": None, "grammes": 9.0}], pauses=1)
    imp = {"id": "k2", "nom": "K2"}
    su.lancement(imp, "jn", "carte_std.gcode")
    etats = [(1010, "occupee", "Impression en cours", 5), (1200, "occupee", "Auto-test en cours (40 %)", None),
             (1260, "occupee", "Impression en cours", 10), (1500, "occupee", "En pause", 30),
             (1500 + 3240, "occupee", "Impression en cours", 31), (1000 + 4500, "libre", "Prête (dernière impression terminée)", 100)]
    for t, dispo, phrase, pct in etats:
        horloge[0] = B + float(t)
        su.observer(imp, {"disponibilite": dispo, "phrase": phrase, "progression_pct": pct,
                          "etat_brut": "FINISH" if dispo == "libre" else None})
    SM.time.time = _vrai_time
    fi = su._lire()["fini"][-1]
    ok(fi["pause_s"] == 3240 and fi["calib_s"] == 60 and fi["pauses_vues"] == 1 and fi["pauses_prevues"] == 1,
       f"suivi : pause et calibration chronometrees {fi}")
    ok(fi["grammes_fin"] == 9.0 and fi["deduction"] == [], "grammes de fin gardes meme sans bobine connue")
    CN = [{"job": "jn", "fichier": "carte_std.gcode", "nom": "Carte NFC", "temps_s": 21 * 60, "grammes": 9}]
    Ln = H.construire([], su._lire(), [], CN, {}, {}, B + 5600)
    x = Ln[0]
    ok(x["temps_reel_s"] == 4500 and x["temps_pause_s"] == 3240 and x["temps_machine_s"] == 4500 - 3240 - 60,
       f"temps machine = mural - pause - calibration {x['temps_machine_s']}")
    ok(x["grammes_reels"] == 9.0 and x["grammes_source"] == "prevu", "grammes de fin (source prevu) remontes")
    cn = H.chiffres(Ln, B + 5600)
    ok(cn["ecart_temps_pct"] == round(100 * (1200 - 1260) / 1260, 1) and cn["heures_pause"] == 0.9,
       f"ecart sur le temps machine, attente a part {cn}")
    ok(cn["grammes"] == 0 and cn["grammes_prevus"] == 9, "en-tete : 0 g mesure mais 9 g prevus (jamais 0 trompeur)")
    # ancienne fiche : pause prevue mais non chronometree -> inconnue, hors ecart
    vieux = {"fini": [{"id": "v1", "imprimante": "k2", "job": "jn", "fichier": "carte_std.gcode", "debut": B + 1000.0,
                       "fin": B + 5500.0, "statut": "terminee", "pauses_prevues": 1, "besoins": []}], "en_cours": {}}
    y = H.construire([], vieux, [], CN, {}, {}, B + 5600)[0]
    ok(y["temps_pause_s"] is None and y["temps_machine_s"] is None, "pause non chronometree : inconnue")
    cy = H.chiffres([y], B + 5600)
    ok(cy["ecart_temps_pct"] is None and cy["pause_inconnue_n"] == 1, "hors ecart et signalee")
    from atelier.rentabilite import conseils as CO  # noqa: E402
    from datetime import datetime as _dt  # noqa: E402
    ls = CO.impressions_suivies(su._lire(), {}, _dt.now())
    ok(ls[0]["duree_s"] == 1200 and ls[0]["duree_murale_s"] == 4500, "Rentabilite : temps machine")
    ok(CO.impressions_suivies(vieux, {}, _dt.now())[0]["duree_s"] is None, "Rentabilite : pause inconnue -> pas de duree")
# nom lisible : jamais la qualite seule (« Standard ») dans le suivi, le meme que la galerie
from atelier.impression import references as REFN  # noqa: E402
cg = {"job": "jc", "fichier": "SHW-S-0001_p1_standard.gcode", "nom": "corps, decor ×1 · standard", "projet": None, "projet_nom": None}
nm = REFN.nom_carte({"reference": "SHW-S-0001", "produit": "", "perso": "", "client": "", "entreprise": ""}, cg, "standard")
ok(nm == "corps, decor ×1 · Standard", f"nom sans produit : description galerie + qualite ({nm})")
ok(REFN.nom_carte({"produit": "carte_nfc", "client": "Hugo"}, cg, "boutique") == "Carte NFC · Hugo · Boutique", "nom avec produit/client")
ok(REFN.nom_carte({"produit": ""}, dict(cg, projet_nom="Création 3D"), "standard").startswith("Création 3D · "), "projet de la galerie repris")
Lg = H.construire([{"t": 1000.0, "genre": "lancement", "imprimante": "k2", "job": "jc", "fichier": cg["fichier"]}], {"fini": [], "en_cours": {}},
                  [], [dict(cg, nom=nm)], {}, {}, 2000.0)
ok(not Lg or Lg[0]["nom"] == nm, f"suivi : meme nom que la galerie {[x['nom'] for x in Lg]}")
print(f"test_historique : {OK} verifications OK")
