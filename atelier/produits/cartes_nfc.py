"""CARTES DE VISITE NFC (SHW 3DLAB) : trois objets generatifs de l'onglet Creation 3D, une pastille NFC dans chacun.

    carte      carte de visite (Europe 85 x 55, CB, US, Japon, carree, mini, sur mesure) : logo, nom + 2 lignes,
               QR de secours, icone sans contact, motif de surface, cadre, trou de porte-cle ou fente de badge
    porte_cle  porte-cle (capsule, rectangle, cercle, ovale, hexagone, ecusson, goutte, etiquette, medaille, contour du
               logo) avec patte ou trou d'anneau
    support    presentoir de bureau pour les cartes en carton (bloc ou berceau) : tablette avant « approchez votre
               telephone » avec la pastille dessous, logo et nom
    presentoir plaque debout de comptoir (avis Google, Instagram, rendez-vous, Wi-Fi) : plaque A6 / carree imprimee a plat
               (pastille noyee, QR de secours, etoiles, logo, nom, appel) + SOCLE a fente inclinee imprime a cote,
               sans support ; le socle est dimensionne pour que l'ensemble ne bascule pas (angles de basculement au bilan)

Pastille : ronde ou carree (taille, epaisseur, jeu), NOYEE (pause d'impression : la pastille est scellee) ou par DESSOUS
(logement ouvert sur la face du plateau, pastille autocollante, aucune pause). Le logement est cale sur la grille des
couches : la hauteur de pause tombe entre deux couches (convention de slicer.inserer_pause : pause avant la 1re couche
dont le milieu depasse z).

Decor : chaque element (logo, texte, QR, icone, cadre, motif) va sur une face (recto = dessus ; verso = face du plateau,
lue carte retournee : miroir automatique ; support = tablette), par une ancre (9 positions ou « sur la pastille ») + un
decalage, en relief ou grave. Couleurs : une seule, changement de filament a la hauteur du dessus, ou details separes
(AMS / CFS) emboites dans le corps.

Repere : mm, Z vers le haut, objet imprime A PLAT face decoree vers le haut, sans support. Les pieces sortent posees sur
z = 0 et centrees en X / Y. Tout en shapely (2D) + manifold3d (3D) : rapide (apercu en direct) et sans OpenCascade.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import math
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import manifold3d as mf
import numpy as np
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box as sbox
from shapely.ops import polylabel, unary_union

from atelier.impression.indices import indices
from atelier.noyau.c3d import PLATEAU, section, vers_trimesh
from atelier.noyau.marque_pages import _a_plat, _geoms, _glyphe, _police
from atelier.produits import cartes_nfc_decors as DEC
from atelier.produits import cartes_nfc_souvenir as SOUV
from atelier.produits import pictos as PIC

RACINE = Path(__file__).resolve().parents[2]

# ================================================================== catalogue
OBJETS = {"carte": "Carte de visite", "porte_cle": "Porte-clé", "support": "Support de cartes",
          "presentoir": "Présentoir avis (plaque + socle)",
          "souvenir": "Carte souvenir"}
PREPARES = ("souvenir",)      # objets prets dans le moteur, pas encore proposes (ni onglet 3DLAB, ni boutique) : choix de Steven attendu
PLAQUES = {   # presentoir : cle -> (libelle, largeur, hauteur) ; portrait sauf le carre
    "a6": ("A6 105 × 148", 105.0, 148.0),
    "carre": ("Carré 120 × 120", 120.0, 120.0),
}
VARIANTES = {  # presentoir : cle -> (libelle, phrase par defaut (ligne 2), etoiles) ; jamais de logo de marque deposee
    "avis": ("Avis Google", "Laissez-nous un avis", 1),
    "instagram": ("Instagram", "Suivez-nous", 0),
    "rdv": ("Prise de rendez-vous", "Prenez rendez-vous", 0),
    "wifi": ("Wi-Fi", "Wi-Fi gratuit", 0),
}
SOCLE_ANGLE = 12.0           # inclinaison de la plaque vers l'arriere dans le socle (degres)
SOCLE_CACHE = 13.0           # hauteur de plaque cachee dans le socle (aucun decor dans cette bande)
BASCULE_MIN = 14.0           # basculement : il faut incliner l'ensemble d'au moins ce nombre de degres (avant et arriere)
FORMATS = {   # cle -> (libelle, largeur, hauteur, rayon de coin conseille) ; paysage
    "eu": ("Europe 85 × 55", 85.0, 55.0, 3.0),
    "cb": ("Carte bancaire 85,6 × 54", 85.6, 53.98, 3.18),
    "us": ("US 89 × 51", 88.9, 50.8, 3.0),
    "jp": ("Japon 91 × 55", 91.0, 55.0, 3.0),
    "carre": ("Carrée 65 × 65", 65.0, 65.0, 4.0),
    "mini": ("Mini 70 × 28", 70.0, 28.0, 3.0),
    "perso": ("Sur mesure", None, None, 3.0),
}
FORMES = {    # cle -> (libelle, largeur, hauteur, position de l'anneau, type d'anneau) : valeurs conseillees
    "capsule": ("Capsule", 66.0, 34.0, "gauche", "patte"),
    "rectangle": ("Rectangle arrondi", 62.0, 36.0, "gauche", "patte"),
    "cercle": ("Cercle", 40.0, 40.0, "haut", "patte"),
    "ovale": ("Ovale", 64.0, 40.0, "gauche", "patte"),
    "hexagone": ("Hexagone", 46.0, 40.0, "haut", "patte"),
    "bouclier": ("Écusson", 42.0, 50.0, "haut", "patte"),
    "goutte": ("Goutte", 38.0, 56.0, "haut", "trou"),
    "etiquette": ("Étiquette", 66.0, 36.0, "gauche", "trou"),
    "medaille": ("Médaille festonnée", 44.0, 44.0, "haut", "patte"),
    "contour_logo": ("Contour du logo", 50.0, 40.0, "gauche", "patte"),
}
STYLES = {"bloc": "Bloc (fente dans la masse)", "berceau": "Berceau (léger)"}
PASTILLES = {  # modeles du commerce : libelle, forme, taille (diametre ou cote), epaisseur
    "rond25": ("Ronde Ø25 (NTAG213/215, la plus courante)", "rond", 25.0, 0.35),
    "rond30": ("Ronde Ø30", "rond", 30.0, 0.30),
    "rond20": ("Ronde Ø20", "rond", 20.0, 0.35),
    "rond18": ("Ronde Ø18 (mini)", "rond", 18.0, 0.35),
    "rond12": ("Ronde Ø12 (anti-métal)", "rond", 12.0, 0.60),
    "carre18": ("Carrée 18 × 18", "carre", 18.0, 0.40),
    "carre25": ("Carrée 25 × 25", "carre", 25.0, 0.35),
    "jeton25": ("Jeton PVC Ø25 × 1", "rond", 25.0, 1.00),
    "led": ("NFC à LED (« LED detector » NTAG213, mesure-la)", "rond", 25.0, 1.00),
}
ANCRES = {"hg": "Haut gauche", "h": "Haut", "hd": "Haut droite", "g": "Gauche", "c": "Centre", "d": "Droite",
          "bg": "Bas gauche", "b": "Bas", "bd": "Bas droite", "pastille": "Sur la pastille"}
FACES = {"recto": "Recto (dessus)", "verso": "Verso (dessous, gravé)"}
RENDUS = {"relief": "En relief", "grave": "Gravé"}
COULEURS = {"une": "Une seule couleur", "hauteur": "Changement de filament à la hauteur du dessus",
            "details": "Détails séparés en couleur 2 (AMS / CFS)"}
ZONES_MOTIF = {"fond": "Tout le fond", "bandeau": "Bandeau en bas", "haut": "Bandeau en haut", "pourtour": "Pourtour",
               "gauche": "Tiers gauche", "droite": "Tiers droit", "coin": "Coin en bas à droite",
               "halo": "Autour de la pastille", "bande": "Dans la bande décorative"}
BANDES = {"aucune": "Aucune", "bas": "En bas", "haut": "En haut", "gauche": "À gauche", "droite": "À droite",
          "diagonale": "En diagonale (écharpe)"}
MOTIFS = {"alveoles": "Nid d'abeille", "hexa_bombe": "Hexagones", "gaufre": "Grille", "triangles": "Triangles",
          "voronoi": "Cellules organiques", "pierre": "Pierre", "mosaique": "Mosaïque", "ecailles": "Écailles",
          "briques": "Briques", "diamant": "Losanges", "rainures": "Rainures", "cannelures": "Cannelures",
          "vagues": "Vagues", "chevrons": "Chevrons", "tressage": "Tressage", "picots": "Picots", "damier": "Damier",
          "bois": "Bois", "cuir": "Cuir", "bruit": "Grain"}
CADRES = {"aucun": "Aucun", "filet": "Filet fin", "double": "Double filet", "bord": "Bord relevé",
          "coins": "Coins Art déco"}
BORDS = {"droit": "Droit", "chanfrein": "Chanfreiné", "arrondi": "Arrondi"}
OUTILS = {"aucun": "Aucun", "aimant": "Aimants : la carte tient sur le frigo", "peigne": "Peigne (bord du bas)",
          "regle": "Règle graduée (bord du haut)", "jauge": "Jauge de diamètres (vis, forets)",
          "pied": "Pied à coulisse 0-45 mm (curseur imprimé en place)",
          "denudeur": "Dénudeur 1,5 à 6 mm² (lame de cutter noyée)",
          "essai": "Carte d'essai : tailles, espacements, polices, traits fins (réglages de l'imprimante)"}
# fils rigides H07V-U : (section, diametre du cuivre, diametre isolant) en mm
FILS = ((1.5, 1.38, 3.0), (2.5, 1.78, 3.6), (4.0, 2.26, 4.2), (6.0, 2.76, 4.8))
JAUGE = (3.0, 4.0, 5.0, 6.0, 8.0, 10.0)
# braille francais (6 points : 1 2 3 a gauche de haut en bas, 4 5 6 a droite) ; chiffres : notation Antoine (prefixe 6)
BRAILLE = {"a": "1", "b": "12", "c": "14", "d": "145", "e": "15", "f": "124", "g": "1245", "h": "125", "i": "24",
           "j": "245", "k": "13", "l": "123", "m": "134", "n": "1345", "o": "135", "p": "1234", "q": "12345",
           "r": "1235", "s": "234", "t": "2345", "u": "136", "v": "1236", "w": "2456", "x": "1346", "y": "13456",
           "z": "1356", "é": "123456", "à": "12356", "è": "2346", "ù": "23456", "â": "16", "ê": "126", "î": "146",
           "ô": "1456", "û": "156", "ë": "1246", "ï": "12456", "ü": "1256", "ç": "12346", "œ": "246",
           "1": "16", "2": "126", "3": "146", "4": "1456", "5": "156", "6": "1246", "7": "12456", "8": "1256",
           "9": "246", "0": "3456", "-": "36", "'": "3", ".": "256", ",": "2", "@": "345"}
LUMIERES = {"aucune": "Aucune", "fine": "Ondes amincies : la LED les éclaire (filament blanc ou clair)",
            "ajouree": "Ondes ajourées jusqu'à la LED (filament foncé)"}
MODES_NFC = {"noyee": "Noyée (pause pendant l'impression)", "dessous": "Par dessous (autocollante, sans pause)", "sans": "Sans puce (QR seul) : carte pleine",
             "double": "Recto / verso : 2 pastilles + écran alu (une par face)"}
FINITIONS = {"modele": "Celle du modèle (relief et gravure)", "grave": "Tout gravé : carte plate, rien ne dépasse",
             "relief": "Tout en relief"}
COUCHES = (0.08, 0.12, 0.16, 0.2, 0.24, 0.28)          # Vitrine, Fine, -, Standard, -, Brouillon
EP_MIN = 0.4                 # aucune epaisseur imprimee en dessous (2 couches de 0.2)
PIED = 0.15                  # 1re couche en retrait : pas de « pied d'elephant » sur le contour
CARTON = 0.40                # epaisseur d'une carte en carton de 350 g/m2 (mm)
CAP_MIN = 4.0                # capitales des lignes secondaires : jamais moins (retours d'impression : 3 puis 3,6 mm pas assez nets)
CAP_NOM_MIN = 5.5            # capitales du nom : jamais moins (retour d'impression 14/12)
CAP_CARTE = (5.5, 4.5)       # carte de visite (85 mm) : lignes (telephone...) une taille au-dessus (retour du 15/12) ;
                             # porte-cles et supports, plus petits, gardent CAP_NOM_MIN / CAP_MIN
ESPACE_LETTRES = (0.05, 0.05)  # espace ajoute entre les lettres = 0,05 mm + 5 % des capitales (15/12 : chiffres colles)
ARRONDI = 0.15               # coins vifs arrondis (lettres, logos) : la buse ne deborde plus dans les angles (15/12)
CAP_VERSO_MIN = 4.5          # tout texte du verso (grave contre le plateau, moins net) : jamais moins
EP_VERSO = 0.6               # profondeur mini d'une gravure du verso (lisible au doigt et a l'oeil)
QR_FENETRE_MODULE = 1.0      # QR en fenetre : modules d'au moins 1 mm (ilots sombres et trous clairs de 2 lignes de buse)
QR_FENETRE_PROF = 0.6        # profondeur de la fenetre : 3 couches de 0,2 de blanc -> blanc opaque sur fond noir
ICONE_MIN = 16.0             # symbole « sans contact » : jamais plus petit
LOGO_MIN = {"picto": 12.0, "monogramme": 16.0, "shwork": 36.0, "shw3dlab": 44.0, "shw3dlab_v": 28.0, "image": 14.0}
POLICE_MIN = {"georgia_gras": 6.0, "georgia_italique": 6.0, "palatino_gras": 6.5, "constantia_gras": 6.0,
              "cambria_gras": 5.0, "lobster": 4.5, "gabriola": 6.0, "script": 5.0, "manuscrite": 5.0,
              # polices serrees : en dessous, les creux (a, e, R...) se bouchent au nettoyage buse 0,4 (mesure 14/12 :
              # Impact +9 % de matiere a 5 mm, +1 % a 6 mm)
              "impact": 6.0, "bangers": 7.0, "chewy": 6.0, "pacifico": 6.0, "titan": 5.0, "bebas": 5.0,
              "luckiest": 5.0, "marker": 5.0, "comic_gras": 4.5}
# polices a traits fins (empattements, calligraphie) : capitales mini pour qu'aucun trait ne disparaisse (mesure)
ANGLE_MIN = 6.0              # inclinaison mini des cartes dans le support : elles s'appuient toujours sur le dossier

COMMUNS = {   # identite : gardee quand on passe d'un objet a l'autre
    "nom": "Steven Martin", "ligne2": "Fondateur · SHWork", "ligne3": "06 12 34 56 78", "lien": "https://shwork.fr", "lien_verso": "", "appel_verso": "Laissez-nous un avis", "nfc_ecran": 0.45, "braille": 0, "braille_texte": "", "outil": "aucun",
    "aimant_d": 10.0, "aimant_e": 1.0, "lumiere": "aucune", "grattoir": 0,
    "police": "bebas", "police2": "verdana_gras",
    "logo": "shwork", "logo_image": "", "logo_seuil": 0, "logo_inverser": 0, "logo_methode": "seuil",
    "nfc_forme": "rond", "nfc_taille": 25.0, "nfc_epaisseur": 0.35, "nfc_jeu": 0.3, "nfc_mode": "noyee",
    "nfc_plafond": 0.6, "couche": 0.2, "couleurs": "une", "finition": "modele", "face_plateau": 0,
}
_ELEMENTS = {  # mise en page par defaut (commune), completee par objet
    "logo_dx": 0.0, "logo_dy": 0.0, "texte_dx": 0.0, "texte_dy": 0.0, "qr": 0, "qr_dx": 0.0, "qr_dy": 0.0,
    "qr_rendu": "grave", "icone_dx": 0.0, "icone_dy": 0.0, "icone_rendu": "grave", "texte_ratio": 0.62,
    "interligne": 0.8, "motif": "aucun", "motif_zone": "fond", "motif_rendu": "grave", "motif_taille": 5.0,
    "motif_rotation": 0.0, "motif_profondeur": 0.3, "cadre": "aucun", "cadre_largeur": 1.0, "nfc_x": 0.0, "nfc_y": 0.0,
    "logo_picto": "", "texte_filet": 0, "texte_angle": 0, "bande": "aucune", "bande_taille": 12.0, "bande_rendu": "relief",
}
DEFAUTS = {
    "carte": {**_ELEMENTS, "format": "eu", "orientation": "paysage", "largeur": 85.0, "hauteur": 55.0, "coins": 3.0,
              "epaisseur": 2.0, "bord": "chanfrein", "trou": "aucun", "marge": 3.5,
              "logo_face": "recto", "logo_pos": "hg", "logo_taille": 26.0, "logo_rendu": "relief",
              "texte_lignes": 3, "texte_face": "recto", "texte_pos": "bg", "texte_taille": 5.0, "texte_align": "gauche",
              "texte_rendu": "relief", "qr_face": "verso", "qr_pos": "d", "qr_taille": 24.0,
              "icone": "verso", "icone_pos": "pastille", "icone_taille": 20.0, "appel": "Approchez votre téléphone",
              "motif_face": "recto", "relief": 0.4, "gravure": 0.4},
    "porte_cle": {**_ELEMENTS, "forme": "capsule", "largeur": 66.0, "hauteur": 34.0, "epaisseur": 3.0,
                  "bord": "arrondi", "anneau": "gauche", "anneau_type": "patte", "anneau_d": 5.0, "marge": 2.5,
                  "logo_face": "verso", "logo_pos": "h", "logo_taille": 22.0, "logo_rendu": "grave",
                  "texte_lignes": 1, "texte_face": "recto", "texte_pos": "c", "texte_taille": 6.0,
                  "texte_align": "centre", "texte_rendu": "relief", "qr_face": "verso", "qr_pos": "c",
                  "qr_taille": 22.0, "icone": "verso", "icone_pos": "pastille", "icone_taille": 18.0, "appel": "",
                  "motif_face": "verso", "relief": 0.6, "gravure": 0.6},
    "support": {**_ELEMENTS, "style": "bloc", "format": "eu", "orientation": "paysage", "largeur": 85.0,
                "hauteur": 55.0, "capacite": 8.0, "angle": 15.0, "tablette": 40.0, "epaisseur": 4.0, "encoche": 1,
                "patins": 1, "marge": 4.0, "nfc_x": 24.0,
                "logo_face": "recto", "logo_pos": "hg", "logo_taille": 26.0, "logo_rendu": "relief",
                "texte_lignes": 2, "texte_face": "recto", "texte_pos": "bg", "texte_taille": 5.0,
                "texte_align": "gauche", "texte_rendu": "relief", "qr_face": "recto", "qr_pos": "c",
                "qr_taille": 22.0, "icone": "recto", "icone_pos": "pastille", "icone_taille": 18.0, "icone_rendu": "relief",
                "appel": "Approchez votre téléphone", "motif_face": "recto", "relief": 0.6, "gravure": 0.6},
    "presentoir": {**_ELEMENTS, "variante": "avis", "plaque": "a6", "epaisseur": 4.0, "coins": 6.0,
                   "bord": "chanfrein", "marge": 5.0, "nom": "Votre établissement", "ligne2": "Laissez-nous un avis",
                   "ligne3": "", "logo": "aucun", "logo_face": "recto", "logo_pos": "h", "logo_taille": 22.0,
                   "logo_rendu": "relief", "texte_lignes": 2, "texte_face": "recto", "texte_pos": "h",
                   "texte_taille": 9.0, "texte_ratio": 0.62, "texte_align": "centre", "texte_rendu": "relief",
                   "qr": 1, "qr_face": "recto", "qr_pos": "bd", "qr_taille": 28.0, "qr_rendu": "relief",
                   "icone": "recto", "icone_pos": "pastille", "icone_taille": 18.0, "icone_rendu": "relief",
                   "appel": "Approchez votre téléphone", "motif_face": "recto", "relief": 0.6, "gravure": 0.6,
                   "couleurs": "hauteur", "police": "bebas", "police2": "verdana_gras",
                   "lien": "https://g.page/r/votre-fiche/review"},
}
DEFAUTS["souvenir"] = {**DEFAUTS["carte"], "souvenir": "chanson", "epaisseur": 3.0, "logo": "aucun", "texte_lignes": 0,
                       "couleurs": "hauteur", "relief": 0.6, "gravure": 0.6, "qr": 1, "icone": "verso",
                       "icone_pos": "pastille", "icone_taille": 20.0, "appel": "", "marge": 4.0}


def defauts(objet="carte") -> dict:
    """Tous les reglages par defaut d'un objet (l'interface s'en sert pour regler ses champs)."""
    if objet not in DEFAUTS:
        raise ValueError(f"objet inconnu : {objet} (connus : {', '.join(OBJETS)})")
    if objet == "souvenir":
        return {"objet": objet, **COMMUNS, **DEFAUTS[objet], **_souvenir("chanson")}
    return {"objet": objet, **COMMUNS, **DEFAUTS[objet]}   # le presentoir remplace aussi des communs (nom, lien...)


def _souvenir(cle) -> dict:
    """Reglages propres a un modele de carte souvenir : exemple, polices, place du QR et de la pastille au dos."""
    m = SOUV.MODELES[cle]
    return {**m["exemple"], "police": m["police"], "police2": m["police2"], **m["dos"]}


def polices_permises() -> dict:
    """Polices installees ET dont la licence permet de vendre un texte personnalise (cle -> libelle)."""
    from atelier.produits.porte_cles import POLICES, POLICES_INFO
    return {k: POLICES_INFO[k][1] for k in POLICES if POLICES_INFO.get(k, (0, 0, 0, False))[3]}


def _modeles():
    from atelier.produits import cartes_nfc_modeles as MO
    return {k: {x: v[x] for x in ("nom", "idee", "couleurs", "exemple", "identite", "carte", "porte_cle", "support", "presentoir",
                                   "exemple_presentoir") if x in v} for k, v in MO.tous().items()}


def _methodes_logo() -> dict:
    from atelier.noyau.image2d import METHODES
    return dict(METHODES)


def catalogue() -> dict:
    vus = {o: n for o, n in OBJETS.items() if o not in PREPARES}
    return {"objets": vus, "formats": {k: {"nom": v[0], "largeur": v[1], "hauteur": v[2], "coins": v[3]}
                                          for k, v in FORMATS.items()},
            "formes": {k: {"nom": v[0], "largeur": v[1], "hauteur": v[2], "anneau": v[3], "anneau_type": v[4]}
                       for k, v in FORMES.items()},
            "styles": STYLES, "plaques": {k: {"nom": v[0], "largeur": v[1], "hauteur": v[2]} for k, v in PLAQUES.items()},
            "variantes": {k: {"nom": v[0], "phrase": v[1], "etoiles": bool(v[2])} for k, v in VARIANTES.items()},
            "pastilles": {k: {"nom": v[0], "forme": v[1], "taille": v[2], "epaisseur": v[3]}
                                            for k, v in PASTILLES.items()},
            "ancres": ANCRES, "faces": FACES, "rendus": RENDUS, "couleurs": COULEURS, "zones_motif": ZONES_MOTIF,
            "bandes": BANDES, "logos": LOGOS, "finitions": FINITIONS, "modes_nfc": MODES_NFC, "outils": OUTILS, "lumieres": LUMIERES, "methodes_logo": _methodes_logo(),
            "modeles": _modeles(),
            "motifs": _motifs(), "tailles_motif": dict(DEC.TAILLES), "pictos": dict(PIC.PICTOS), "cadres": CADRES, "bords": BORDS, "couches": list(COUCHES),
            "polices": polices_permises(), "communs": list(COMMUNS), "defauts": {o: defauts(o) for o in vus}}


# ================================================================== reglages
def _fr(v, n=2):
    """Nombre a la francaise pour les messages : 2,40 (n decimales) ou 0,35 (n=None : sans zeros inutiles)."""
    return (f"{v:g}" if n is None else f"{v:.{n}f}").replace(".", ",")


def _f(p, k, d, mini, maxi):
    v = p.get(k, d)
    if v in (None, ""):
        v = d
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"réglage « {k} » : nombre attendu")
    if not math.isfinite(v):
        raise ValueError(f"réglage « {k} » : nombre attendu")
    return float(np.clip(v, mini, maxi))


def _b(p, k, d=0):
    v = p.get(k, d)
    if v is None or (isinstance(v, str) and not v.strip()):
        return bool(d)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "oui", "on", "yes", "vrai"):
            return True
        if s in ("false", "non", "off", "no", "faux"):
            return False
        try:
            return float(s.replace(",", ".")) != 0
        except ValueError:
            raise ValueError(f"réglage « {k} » : oui / non attendu")
    return bool(v)


LIEN_MAX = {"NTAG213": 130, "NTAG215": 490, "NTAG216": 860}   # caracteres d'URL que tient chaque puce (environ)


def _c(p, k, d, permis):
    v = p.get(k, d)
    v = d if v in (None, "") else str(v)
    if v not in permis:
        raise ValueError(f"réglage « {k} » inconnu : {v} (connus : {', '.join(permis)})")
    return v


def _t(p, k, d="", n=60):
    v = p.get(k, d)
    return " ".join(str(d if v is None else v).split())[:n]


def reglages(p: dict) -> dict:
    """Complete (valeurs par defaut de l'objet) et borne tous les reglages. Les cles inconnues sont ignorees."""
    p = dict(p or {})
    objet = _c(p, "objet", "carte", OBJETS)
    d = defauts(objet)
    q = {"objet": objet, "apercu": _b(p, "apercu", 0)}
    if objet == "souvenir":                             # le recto appartient au modele : seuls textes et couleurs changent
        q["souvenir"] = _c(p, "souvenir", d["souvenir"], SOUV.MODELES)
        d.update(_souvenir(q["souvenir"]))
        for k in ("texte_lignes", "logo", "icone", "cadre", "motif", "bande", "finition", "braille", "qr_face",
                  *SOUV.MODELES[q["souvenir"]]["dos"]):
            p.pop(k, None)
        if p.get("nfc_mode") == "double":
            p["nfc_mode"] = "noyee"
        if p.get("couleurs") == "details":              # changement de bobine a la main : jamais d'AMS exige
            p["couleurs"] = "hauteur"
    # --- identite
    if objet == "presentoir":
        q["variante"] = _c(p, "variante", d["variante"], VARIANTES)
        if p.get("ligne2") is None:                     # phrase de la variante tant que le client n'en a pas ecrit
            p["ligne2"] = VARIANTES[q["variante"]][1]
        q["etoiles"] = _b(p, "etoiles", VARIANTES[q["variante"]][2])
        q["plaque"] = _c(p, "plaque", d["plaque"], PLAQUES)
    for k, n in (("nom", 40), ("ligne2", 50), ("ligne3", 50), ("appel", 40)):
        q[k] = _t(p, k, d[k], n)
    q["lien"] = str(p.get("lien", d["lien"]) or "").strip()      # jamais coupe : une URL tronquee est une URL fausse
    if len(q["lien"]) > LIEN_MAX["NTAG216"]:
        raise ValueError(f"lien trop long ({len(q['lien'])} caractères) : une pastille NTAG216 en tient environ "
                         f"{LIEN_MAX['NTAG216']}, une NTAG215 {LIEN_MAX['NTAG215']} ; raccourcis-le (lien court)")
    pol = polices_permises()
    for k in ("police", "police2"):
        v = str(p.get(k) or d[k])
        if v not in pol:
            from atelier.produits.porte_cles import POLICES, POLICES_INFO
            if v in POLICES_INFO and v in POLICES:
                raise ValueError(f"police « {POLICES_INFO[v][1]} » : sa licence interdit de vendre un texte personnalisé")
            if v in POLICES_INFO:
                raise ValueError(f"police « {POLICES_INFO[v][1]} » : fichier absent de ce poste")
            raise ValueError(f"police inconnue : {v}")
        q[k] = v
    q["logo"] = _c(p, "logo", d["logo"], LOGOS)
    q["logo_picto"] = str(p.get("logo_picto") or d.get("logo_picto") or "")
    if q["logo"] == "picto" and q["logo_picto"] not in PIC.PICTOS:
        raise ValueError(f"pictogramme inconnu : {q['logo_picto'] or '(aucun)'} (connus : {', '.join(PIC.PICTOS) or 'aucun'})")
    q["logo_image"] = str(p.get("logo_image", "") or "")
    q["logo_seuil"] = int(_f(p, "logo_seuil", 0, 0, 255))
    q["logo_inverser"] = _b(p, "logo_inverser", 0)
    from atelier.noyau.image2d import METHODES as _METHODES_LOGO
    q["logo_methode"] = _c(p, "logo_methode", d.get("logo_methode", "seuil"), _METHODES_LOGO)
    # --- pastille
    q["nfc_forme"] = _c(p, "nfc_forme", d["nfc_forme"], ("rond", "carre"))
    q["nfc_taille"] = _f(p, "nfc_taille", d["nfc_taille"], 8.0, 45.0)
    q["nfc_epaisseur"] = _f(p, "nfc_epaisseur", d["nfc_epaisseur"], 0.08, 2.0)
    q["nfc_jeu"] = _f(p, "nfc_jeu", d["nfc_jeu"], 0.1, 1.0)
    q["nfc_mode"] = _c(p, "nfc_mode", d["nfc_mode"], MODES_NFC)
    q["nfc_ecran"] = _f(p, "nfc_ecran", 0.45, 0.0, 3.0)
    q["outil"] = _c(p, "outil", "aucun", OUTILS) if objet == "carte" else "aucun"
    q["lumiere"] = _c(p, "lumiere", "aucune", LUMIERES) if q["nfc_mode"] == "noyee" else "aucune"
    q["aimant_d"] = _f(p, "aimant_d", 10.0, 4.0, 20.0)          # aimants neodyme du commerce : 10 x 1 mm par defaut
    q["aimant_e"] = _f(p, "aimant_e", 1.0, 0.5, 3.0)
    q["grattoir"] = _b(p, "grattoir", 0) and objet == "carte"
    if objet == "presentoir" and q["nfc_mode"] == "double":   # une plaque debout se lit d'un seul cote
        q["nfc_mode"] = "noyee"
    q["braille"] = _b(p, "braille", 0) and objet not in ("support", "presentoir")
    q["braille_texte"] = _t(p, "braille_texte", "", 30)
    q["braille_pos"] = _c(p, "braille_pos", "bd", ANCRES)        # ferrite + alu + ferrite entre les 2 pastilles (mode double)
    q["lien_verso"] = str(p.get("lien_verso", "") or "").strip()
    q["appel_verso"] = _t(p, "appel_verso", "Laissez-nous un avis", 40)
    q["nfc_plafond"] = _f(p, "nfc_plafond", d["nfc_plafond"], 0.4, 3.0)
    q["nfc_x"] = _f(p, "nfc_x", d["nfc_x"], -100, 100)
    q["nfc_y"] = _f(p, "nfc_y", d["nfc_y"], -100, 100)
    couche = _f(p, "couche", d["couche"], 0.08, 0.32)
    q["couche"] = min(COUCHES, key=lambda c: abs(c - couche))
    q["couleurs"] = _c(p, "couleurs", d["couleurs"], COULEURS)
    # --- elements
    for el in ("logo", "texte", "qr"):
        q[f"{el}_face"] = _c(p, f"{el}_face", d[f"{el}_face"], FACES) if objet != "support" else "recto"
        q[f"{el}_pos"] = _c(p, f"{el}_pos", d[f"{el}_pos"], ANCRES)
        q[f"{el}_dx"] = _f(p, f"{el}_dx", d[f"{el}_dx"], -80, 80)
        q[f"{el}_dy"] = _f(p, f"{el}_dy", d[f"{el}_dy"], -80, 80)
        q[f"{el}_rendu"] = _c(p, f"{el}_rendu", d[f"{el}_rendu"], RENDUS)
    q["logo_taille"] = _f(p, "logo_taille", d["logo_taille"], 6.0, 120.0)
    q["logo_taille"] = max(q["logo_taille"], LOGO_MIN.get(q["logo"], 0.0))   # details du logo imprimables proprement
    q["texte_lignes"] = int(_f(p, "texte_lignes", d["texte_lignes"], 0, 3))
    q["texte_taille"] = _f(p, "texte_taille", d["texte_taille"], 1.5, 25.0)
    q["texte_ratio"] = _f(p, "texte_ratio", d["texte_ratio"], 0.3, 1.0)
    q["texte_souple"] = _f(p, "texte_souple", 1.0, 0.9, 1.0)   # boutique, dernier recours : tailles minimales abaissees de 10 % au plus
    q["texte_align"] = _c(p, "texte_align", d["texte_align"], ("gauche", "centre", "droite"))
    q["texte_filet"] = _b(p, "texte_filet", d["texte_filet"])
    try:
        q["texte_angle"] = int(round(float(p.get("texte_angle", d["texte_angle"]) or 0)))
    except (TypeError, ValueError):
        raise ValueError(f"réglage « texte_angle » : nombre illisible ({p.get('texte_angle')!r})") from None
    if q["texte_angle"] not in (0, 90, -90):
        raise ValueError(f"réglage « texte_angle » : 0, 90 ou -90 (reçu {q['texte_angle']})")
    q["interligne"] = _f(p, "interligne", d["interligne"], 0.2, 2.0)
    q["qr"] = _b(p, "qr", d["qr"])
    q["qr_taille"] = _f(p, "qr_taille", d["qr_taille"], 8.0, 80.0)
    # QR EN FENETRE : le fond clair du QR (et sa zone de silence) est creuse a travers le dessus et rempli de la
    # couleur 2 (blanc), a fleur ; les modules sombres restent dans la matiere du corps. Polarite normale.
    q["qr_fenetre"] = _b(p, "qr_fenetre", 0) and q["qr"]
    # couleur la plus CLAIRE des deux (la boutique la deduit de la palette) : le QR est alors dessine pour etre lu en
    # polarite normale (modules sombres sur fond clair), avec UNE SEULE pause de couleur (pas d'AMS / CFS)
    q["qr_clair"] = _c(p, "qr_clair", "", ("", "corps", "decor"))
    q["icone"] = _c(p, "icone", d["icone"], ("aucune", "recto", "verso", "les_deux"))
    if q["nfc_mode"] == "double" and q["icone"] in ("recto", "verso"):   # 2 pastilles : une icone par face
        q["icone"] = "les_deux"
    if objet == "support" and q["icone"] == "verso":
        q["icone"] = "recto"
    q["icone_pos"] = _c(p, "icone_pos", d["icone_pos"], ANCRES)
    q["icone_dx"] = _f(p, "icone_dx", d["icone_dx"], -80, 80)
    q["icone_dy"] = _f(p, "icone_dy", d["icone_dy"], -80, 80)
    q["icone_taille"] = _f(p, "icone_taille", d["icone_taille"], ICONE_MIN, 40.0)
    q["icone_rendu"] = _c(p, "icone_rendu", d["icone_rendu"], RENDUS)
    q["motif"] = _c(p, "motif", d["motif"], ("aucun", *_motifs()))
    q["motif_face"] = _c(p, "motif_face", d["motif_face"], FACES) if objet != "support" else "recto"
    q["motif_zone"] = _c(p, "motif_zone", d["motif_zone"], ZONES_MOTIF)
    q["motif_rendu"] = _c(p, "motif_rendu", d["motif_rendu"], RENDUS)
    q["motif_taille"] = _f(p, "motif_taille", d["motif_taille"], 2.5, 30.0)
    q["motif_rotation"] = _f(p, "motif_rotation", d["motif_rotation"], -90, 90)
    q["motif_profondeur"] = _f(p, "motif_profondeur", d["motif_profondeur"], 0.1, 1.2)
    q["cadre"] = _c(p, "cadre", d["cadre"], CADRES)
    q["bande"] = _c(p, "bande", d["bande"], BANDES)
    q["bande_taille"] = _f(p, "bande_taille", d["bande_taille"], 3.0, 40.0)
    q["bande_rendu"] = _c(p, "bande_rendu", d["bande_rendu"], RENDUS)
    q["cadre_largeur"] = _f(p, "cadre_largeur", d["cadre_largeur"], 0.6, 4.0)
    q["relief"] = _f(p, "relief", d["relief"], 0.2, 2.0)
    q["gravure"] = _f(p, "gravure", d["gravure"], 0.2, 1.5)
    q["finition"] = _c(p, "finition", "modele", FINITIONS)
    # FACE CONTRE LE PLATEAU (idee des cartes du commerce de Hugo) : le recto s'imprime sur le plateau texture / carbone,
    # surface parfaite sans lissage ; rien ne peut depasser du recto -> tout grave, piece retournee a l'export
    q["face_plateau"] = _b(p, "face_plateau", d.get("face_plateau", 0)) if objet == "carte" else 0
    if q["face_plateau"]:
        q["finition"] = "grave"
    if q["finition"] != "modele":                   # finition globale : tout le decor du dessus grave (ou en relief)
        for k in ("logo_rendu", "texte_rendu", "qr_rendu", "icone_rendu", "motif_rendu", "bande_rendu"):
            q[k] = q["finition"]
    if q["finition"] == "grave":                    # une seule profondeur, assez franche pour la lecture et la couleur
        q["gravure"] = max(q["gravure"], 0.6)
        q["motif_profondeur"] = q["gravure"]
    _polarite_qr(q, p, objet)
    q["marge"] = _f(p, "marge", d["marge"], 1.0, 12.0)
    # --- forme de l'objet
    if objet in ("carte", "support"):
        q["format"] = _c(p, "format", d["format"], FORMATS)
        q["orientation"] = _c(p, "orientation", d["orientation"], ("paysage", "portrait"))
        q["largeur"] = _f(p, "largeur", d["largeur"], 25.0, 160.0)
        q["hauteur"] = _f(p, "hauteur", d["hauteur"], 20.0, 160.0)
    if objet == "carte":
        q["coins"] = _f(p, "coins", d["coins"], 0.0, 15.0)
        q["epaisseur"] = _f(p, "epaisseur", d["epaisseur"], 0.8, 6.0)
        if q["finition"] == "grave":                # graver 0,6 au recto ET au verso au-dessus de la pastille
            q["epaisseur"] = max(q["epaisseur"], 2.4)
        if q["nfc_mode"] == "double":               # pile de 2 pastilles + gravures pleines des 2 cotes au-dessus
            q["epaisseur"] = max(q["epaisseur"], 3.2)
        if q.get("outil") == "pied":                # regle a queue d'aronde + pont du curseur
            q["epaisseur"] = max(q["epaisseur"], 3.0)
        if q.get("outil") == "denudeur":            # lame noyee a mi-epaisseur, 0,8 mm de plastique de chaque cote
            q["epaisseur"] = max(q["epaisseur"], 2.4)
        q["bord"] = _c(p, "bord", d["bord"], BORDS)
        q["trou"] = _c(p, "trou", d["trou"], ("aucun", "coin", "fente"))
    elif objet == "souvenir":
        q["epaisseur"] = _f(p, "epaisseur", d["epaisseur"], 2.4, 5.0)
        q["bord"] = _c(p, "bord", d["bord"], BORDS)
        q["trou"], q["outil"] = "aucun", "aucun"
    elif objet == "presentoir":                     # plaque rigide : 3,2 mm mini (elle tient debout dans le socle)
        q["coins"] = _f(p, "coins", d["coins"], 0.0, 20.0)
        q["epaisseur"] = _f(p, "epaisseur", d["epaisseur"], 3.2, 6.0)
        q["bord"] = _c(p, "bord", d["bord"], BORDS)
        q["trou"], q["outil"], q["face_plateau"] = "aucun", "aucun", 0
        if q["plaque"] != "a6" and q["logo"] != "aucun":    # plaque plus basse : logo plus petit, tout tient au-dessus
            q["logo_taille"] = max(min(q["logo_taille"], 15.0), LOGO_MIN.get(q["logo"], 0.0))
    elif objet == "porte_cle":
        q["forme"] = _c(p, "forme", d["forme"], FORMES)
        fo = FORMES[q["forme"]]                         # forme choisie sans ses cotes : celles de la forme, pas du defaut
        q["largeur"] = _f(p, "largeur", fo[1], 18.0, 120.0)
        q["hauteur"] = _f(p, "hauteur", fo[2], 18.0, 120.0)
        q["epaisseur"] = _f(p, "epaisseur", d["epaisseur"], 1.6, 8.0)
        if q["nfc_mode"] == "double":
            q["epaisseur"] = max(q["epaisseur"], 3.4)
        q["bord"] = _c(p, "bord", d["bord"], BORDS)
        q["anneau"] = _c(p, "anneau", fo[3], ("haut", "gauche", "droite", "coin"))
        q["anneau_type"] = _c(p, "anneau_type", fo[4], ("patte", "trou"))
        q["anneau_d"] = _f(p, "anneau_d", d["anneau_d"], 3.0, 10.0)
    elif objet == "support":
        q["style"] = _c(p, "style", d["style"], STYLES)
        q["capacite"] = _f(p, "capacite", d["capacite"], 2.0, 30.0)
        q["angle"] = _f(p, "angle", d["angle"], ANGLE_MIN, 25.0)   # en dessous, une carte seule penche au hasard
        q["tablette"] = _f(p, "tablette", d["tablette"], 20.0, 90.0)
        q["epaisseur"] = _f(p, "epaisseur", d["epaisseur"], 2.0, 10.0)
        q["encoche"] = _b(p, "encoche", d["encoche"])
        q["patins"] = _b(p, "patins", d["patins"])
    return q


def _polarite_qr(q, p, objet):
    """QR lisible TEL QUEL : la couleur visible du QR (decor en relief ou incruste, ou fond des gravures d'une carte
    gravee a la hauteur) est comparee a la couleur la plus claire. Claire : on dessine le FOND du QR et sa zone de
    silence (fenetre) ; sombre : on dessine les modules. Changement a la hauteur (pause manuelle) : le verso est d'une
    seule couleur, le QR passe au recto."""
    if not q["qr"]:
        q["qr_fenetre"] = False
        return
    if q["qr_clair"] and q["couleurs"] in ("hauteur", "details"):
        if q["couleurs"] == "hauteur" and q["qr_face"] == "verso" and objet in ("carte", "porte_cle", "souvenir"):
            # PAUSE MANUELLE, QR au verso : les 3 premieres couches (la « semelle ») sortent dans la couleur du DECOR,
            # le QR y est creuse et montre la couleur du CORPS imprimee juste au-dessus (2e changement : retour au
            # decor pour le relief ou le dessus grave). Modules creuses si le decor est clair, fond creuse sinon.
            q["_qr_semelle"] = True
            q["qr_rendu"] = "grave"
            visible = "corps"
        elif q["couleurs"] == "hauteur":
            if q["qr_face"] == "verso":
                q["qr_face"] = "recto"
                q["_qr_recto"] = True
            q["qr_rendu"] = "grave" if q["finition"] == "grave" else "relief"
            visible = "corps" if q["qr_rendu"] == "grave" else "decor"
        else:
            visible = "decor"
        q["qr_fenetre"] = visible == q["qr_clair"]
    elif q["qr_fenetre"]:
        q["qr_rendu"] = "grave"
    if q["qr_fenetre"] and objet == "carte" and p.get("nfc_x") in (None, "") and q["nfc_x"] == 0.0:
        cote_qr = 1.0 if q["qr_pos"] in ("d", "hd", "bd") else -1.0          # fenetre de 33 mm : l'icone a cote
        q["nfc_x"] = -19.0 * cote_qr * (-1.0 if q["qr_face"] == "verso" else 1.0)   # verso : lu en miroir
    if q["qr_fenetre"] and objet == "carte" and q["icone"] == q["qr_face"]:   # 85 x 55 : fenetre + ondes seules
        q["appel"] = ""


# ================================================================== outils 2D / 3D
def _poly(g):
    """N'importe quelle geometrie shapely -> Polygon ou MultiPolygon (vide : Polygon())."""
    gs = _geoms(g)
    if not gs:
        return Polygon()
    u = unary_union(gs)
    if isinstance(u, (Polygon, MultiPolygon)):
        return u
    gs = _geoms(u)
    return unary_union(gs) if gs else Polygon()


def _propre(g, r=0.2, aire_min=0.3):
    """Retire les traits plus fins que 2r et bouche les fentes plus etroites que 2r (buse de 0.4)."""
    g = _poly(g)
    if g.is_empty:
        return g
    g = g.buffer(-r, 4).buffer(r, 4)
    g = g.buffer(r + 0.01, 4).buffer(-r - 0.01, 4)
    g = _poly(unary_union([x for x in _geoms(g) if x.area >= aire_min]))
    return _poly(g.simplify(0.01))           # 10 microns : 7 fois moins de sommets, rien de visible avec une buse de 0.4


def _arrondir(g, r=None):
    """Arrondit les coins vifs saillants de r mm (ouverture) : la buse ne deborde plus en tournant dans les angles.
    Sans effet sur les traits (deja >= 0,4 mm apres _propre) ni sur les creux."""
    r = ARRONDI if r is None else r
    g = _poly(g)
    if g.is_empty or r <= 0:
        return g
    o = _poly(g.buffer(-r, 2).buffer(r, 2).simplify(0.02))        # 2 segments par quart : arrondi suffisant, maillage leger
    return o if not o.is_empty and o.area > 0.9 * g.area else g


def _epaissir(g, trait=0.5, gain=0.08, coeur=0.07, lisse=0.1, paliers=4, pas=0.03):
    """Epaissit seulement les traits plus fins que `trait` (courbe du S, deliés), jusqu'a `gain` mm de chaque cote :
    ils tiennent sur la couche de finition, sans boucher les creux ni grossir le reste de la lettre.
    L'ouverture laisse aussi des eclats de quelques centiemes le long des courbes : epaissis, ils faisaient des dents sur
    tout le contour (defaut du 19/12). Seules comptent les zones d'au moins 2 x `coeur` mm de large, et le renfort
    est progressif (plus le trait est fin, plus il grossit) : pas de marche au debut d'un delié."""
    g = _poly(g)
    if g.is_empty:
        return g
    parts = [g]
    for k in range(paliers):
        t = trait - k * pas
        fins = _poly(g.difference(g.buffer(-t / 2, 4).buffer(t / 2, 4)))
        noyau = fins.buffer(-coeur, 4)
        if noyau.is_empty:
            break
        parts.append(noyau.buffer(t / 2, 4).intersection(fins).buffer(gain * (k + 1) / paliers, 4))
    if len(parts) == 1:
        return g
    u = unary_union(parts).buffer(lisse, 4).buffer(-2 * lisse, 4).buffer(lisse, 4)      # raccords adoucis
    return _poly(_poly(u).simplify(0.01))


TRAIT_MIN = 0.44           # largeur d'un delié sauve : au-dessus de ce que _propre supprime (2 x 0,2 mm)
JOUR_MIN = 0.56            # jour garde entre deux pieces (accent, lettre voisine) : en dessous, _propre les soude


@lru_cache(maxsize=1024)
def _delies(chemin, nom, k):
    """Matiere a AJOUTER a un glyphe (mm) pour que ses traits trop fins pour la buse atteignent TRAIT_MIN au lieu
    d'etre supprimes par _propre (« e », « s » coupes en Georgia, « @ » en Palatino...). Renfort progressif."""
    jeu, _, _ = _police(chemin)
    u = _poly(affinity.scale(_glyphe(jeu, nom).buffer(0), k, k, origin=(0, 0)).simplify(0.005))
    ajouts, pas, n = [], 0.06, 0
    while TRAIT_MIN - n * pas > 0.07 and not u.is_empty:
        t = TRAIT_MIN - n * pas
        fins = _poly(u.difference(u.buffer(-t / 2, 4).buffer(t / 2, 4)))
        noyau = _poly(fins.buffer(-min(0.035, t / 2 - 0.01), 4))     # ni eclats de courbe...
        noyau = _poly(unary_union([c for c in _geoms(noyau)          # ... ni pointes de coin (polices grasses)
                                   if math.hypot(c.bounds[2] - c.bounds[0], c.bounds[3] - c.bounds[1]) >= 0.25]))
        if noyau.is_empty:
            break
        n += 1
        ajouts.append(noyau.buffer(t / 2, 4).intersection(fins).buffer(pas / 2 * n, 4))
    return _poly(unary_union(ajouts)) if ajouts else Polygon()


def _sauver_fins(u, ajouts):
    """u + ajouts, sans jamais combler le jour avec une autre piece : l'accent reste detache, les lettres aussi."""
    if ajouts.is_empty:
        return u
    pieces = list(_geoms(u))
    for i, p in enumerate(pieces):
        a = ajouts.intersection(p.buffer(0.25, 4))
        if a.is_empty:
            continue
        x0, y0, x1, y1 = p.bounds
        boite = sbox(x0 - 1, y0 - 1, x1 + 1, y1 + 1)
        voisins = [v for j, v in enumerate(pieces) if j != i and boite.intersects(v)]
        if voisins:
            a = a.difference(unary_union(voisins).buffer(JOUR_MIN, 4))
        pieces[i] = unary_union([p, a])
    return _poly(unary_union(pieces))


def _prisme(poly, z0, z1):
    poly = _poly(poly)
    if poly.is_empty or z1 - z0 <= 1e-6:
        return mf.Manifold()
    return mf.Manifold.extrude(section(poly), z1 - z0).translate((0, 0, z0))


def _union(sols):
    sols = [s for s in sols if not s.is_empty()]
    if not sols:
        return mf.Manifold()
    return sols[0] if len(sols) == 1 else mf.Manifold.batch_boolean(sols, mf.OpType.Add)


def _miroir(g):
    return affinity.scale(g, -1, 1, origin=(0, 0))


def _rect_arrondi(w, h, r, n=24):
    r = max(0.0, min(r, w / 2 - 0.01, h / 2 - 0.01))
    b = sbox(-w / 2, -h / 2, w / 2, h / 2)
    return b.buffer(-r, n).buffer(r, n) if r > 0.01 else b


def _centrer(g):
    x0, y0, x1, y1 = g.bounds
    return affinity.translate(g, -(x0 + x1) / 2, -(y0 + y1) / 2)


def _profil_yz(poly_yz, largeur):
    """Profil dessine dans le plan (Y, Z) -> solide extrude le long de X, centre en X (permutation circulaire :
    une vraie rotation, pas de miroir)."""
    s = _prisme(poly_yz, 0.0, largeur)
    if s.is_empty():
        return s
    return s.transform(np.array([[0, 0, 1, -largeur / 2], [1, 0, 0, 0], [0, 1, 0, 0]], float))


def _profil_xz(poly_xz, y0, y1):
    """Profil dessine dans le plan (X, Z) -> solide de y0 a y1 (rotation de +90 deg autour de X)."""
    s = _prisme(poly_xz, 0.0, y1 - y0)
    if s.is_empty():
        return s
    return s.rotate((90, 0, 0)).translate((0, y1, 0))


# ================================================================== texte (fontTools, sans OpenCascade)
def _chemin_police(police):
    from atelier.produits.porte_cles import POLICES
    return POLICES.get(police) or POLICES.get("bebas") or next(iter(POLICES.values()))


@lru_cache(maxsize=24)
def _capitale(chemin):
    """Hauteur des capitales (unites de la police) : OS/2.sCapHeight, sinon la hauteur du H."""
    from fontTools.ttLib import TTFont
    f = TTFont(chemin, fontNumber=0, lazy=True)
    cap = float(getattr(f["OS/2"], "sCapHeight", 0) or 0) if "OS/2" in f else 0.0
    if cap <= 0:
        jeu, cmap, em = _police(chemin)
        g = _glyphe(jeu, cmap.get(ord("H"), next(iter(cmap.values()))))
        cap = g.bounds[3] if not g.is_empty else 0.7 * em
    return cap


@lru_cache(maxsize=256)
def _ligne(texte, police, h_cap):
    """Une ligne -> polygone en mm : ligne de base y = 0, capitales de hauteur h_cap, debut de chasse x = 0."""
    chemin = _chemin_police(police)
    jeu, cmap, em = _police(chemin)
    absents = sorted({c for c in texte if not c.isspace() and ord(c) not in cmap})
    if absents:
        raise ValueError(f"la police « {police} » ne sait pas dessiner : {' '.join(absents)}")
    k = h_cap / _capitale(chemin)
    espace = (ESPACE_LETTRES[0] + ESPACE_LETTRES[1] * h_cap) / k      # en unites de la police
    x, formes, ajouts = 0.0, [], []
    for c in texte:
        nom = cmap.get(ord(c))
        if nom is None:                                  # espace absent de la table : un tiers de cadratin
            x += em / 3
            continue
        if not c.isspace():
            g = _glyphe(jeu, nom)
            if not g.is_empty:
                formes.append(affinity.translate(g, x, 0))
                d = _delies(chemin, nom, round(k, 9))
                if not d.is_empty:
                    ajouts.append(affinity.translate(d, x * k, 0))
        x += jeu[nom].width + espace
    if not formes:
        return Polygon()
    u = affinity.scale(unary_union(formes).buffer(0), k, k, origin=(0, 0))
    sauve = _sauver_fins(_poly(u), _poly(unary_union(ajouts))) if ajouts else u
    net = _arrondir(_propre(sauve, 0.2, 0.05))
    net = _poly(unary_union([_epaissir(x) for x in _geoms(net)]))      # lettre par lettre : jamais de soudure entre voisines
    _PERTE[(texte, police, h_cap)] = 1.0 - net.area / u.area if u.area > 0 else 0.0
    return net


_PERTE = {}   # part des traits perdus au nettoyage (trop fins pour la buse), par ligne


def _caps(q):
    """(nom, lignes) : capitales minimales du texte pour cet objet."""
    return CAP_CARTE if q.get("objet") == "carte" else (CAP_NOM_MIN, CAP_MIN)


def _bloc_texte(q):
    """Les lignes non vides (nom, ligne 2, ligne 3), alignees, centrees sur (0, 0). -> (poly, bilan) ou (None, None)."""
    textes = [q["nom"], q["ligne2"], q["ligne3"]][:q["texte_lignes"]]
    lignes, y, h_prec, info, perdues = [], 0.0, None, [], []
    for i, t in enumerate(textes):
        if not t:
            continue
        pol = q["police"] if i == 0 else q["police2"]
        h = max(_caps(q)[0] if i == 0 else _caps(q)[1], POLICE_MIN.get(pol, 0.0),
                CAP_VERSO_MIN if q.get("texte_face") == "verso" else 0.0,
                q["texte_taille"] * (1.0 if i == 0 else q["texte_ratio"]))
        if h_prec is not None:
            y -= h + q["interligne"] * h_prec + 0.35 * h_prec          # jambages de la ligne du dessus
        u = _ligne(t, pol, round(h, 3))
        if u.is_empty:                                    # traits tous plus fins que la buse : signale, jamais muet
            perdues.append(t)
            continue
        lignes.append((u, y))
        info.append({"texte": t, "police": pol, "capitales_mm": round(h, 2)})
        if _PERTE.get((t, pol, round(h, 3)), 0.0) > 0.06:    # des traits fins disparaissent : caracteres incomplets
            perdues.append(("abime", t, pol))
        h_prec = h
    if not lignes:
        return None, None, perdues
    filet = q["texte_filet"] and len(lignes) >= 2
    if filet:                                             # place du filet entre le nom et les lignes suivantes
        lignes = [lignes[0]] + [(u, y - 1.6) for u, y in lignes[1:]]
    larg = max(u.bounds[2] - u.bounds[0] for u, _ in lignes)
    out = []
    for u, y in lignes:
        x0, _, x1, _ = u.bounds
        dx = {"gauche": -x0, "centre": (larg - (x1 - x0)) / 2 - x0, "droite": larg - x1}[q["texte_align"]]
        out.append(affinity.translate(u, dx, y))
    if filet:                                             # filet de 0,6 mm sous le nom, de la largeur du nom
        b0, b1 = out[0].bounds, out[1].bounds
        yf = (b0[1] + b1[3]) / 2
        out.append(sbox(b0[0], yf - 0.3, b0[2], yf + 0.3))
    return _centrer(_poly(unary_union(out))), info, perdues


# ================================================================== logo, QR, icone
def _dossier_images():
    return Path(os.environ.get("SHW_DATA") or (RACINE / "data")) / "images"


@lru_cache(maxsize=24)
def _logo_image(ident, taille, seuil, inverser, methode="seuil"):
    if not re.fullmatch(r"[0-9a-f]{12}", ident or ""):
        raise ValueError("logo : choisis une image (bouton « Choisir le logo »), ou passe le logo sur Aucun / SHWork")
    f = _dossier_images() / f"{ident}.img"
    if not f.exists():
        raise ValueError("logo : image introuvable sur ce poste, recharge-la")
    from atelier.noyau.image2d import image_vers_polygone, masque
    data = f.read_bytes()
    try:
        if methode and methode != "seuil":                     # autres methodes : leur propre detection du fond
            poly, rep = image_vers_polygone(data, taille, seuil or None, bool(inverser), detail_min_mm=0.45, methode=methode)
            return poly, rep
        auto = masque(data, seuil or None, None)[2]           # inversion choisie par la detection automatique
        poly, rep = image_vers_polygone(data, taille, seuil or None, (not auto) if inverser else auto,
                                        detail_min_mm=0.45)
    except IndexError:
        raise ValueError("logo : tous les traits sont trop fins à cette taille, agrandis le logo")
    except ValueError:
        raise
    except Exception:                                         # image tronquee ou illisible (OSError, PIL, cv2...)
        raise ValueError("logo : image illisible ou incomplète, recharge-la (PNG ou JPG)")
    return poly, rep


LOGOS = {"aucun": "Aucun", "image": "Mon image", "shw3dlab": "SHW 3DLAB (horizontal)",
         "shw3dlab_v": "SHW 3DLAB (empilé)", "shwork": "SHWork", "monogramme": "Monogramme SHW",
         "picto": "Pictogramme métier"}


@lru_cache(maxsize=4)
def _shw3dlab(vertical):
    """Logo SHW 3DLAB : le mot SHWork vectorise + « 3DLAB » en Arial Black incline comme le mot (bandeau de l'appli).
    Horizontal : 3DLAB a droite, pied aligne ; empile : 3DLAB centre dessous. Plus grand cote = 1."""
    from atelier.noyau.logo import logo_polygone
    mot = logo_polygone(60.0, "mot")
    x0, y0, x1, y1 = mot.bounds
    h = y1 - y0
    if vertical:
        t = _ligne("3DLAB", "arial_black", 10.0)
        tb = t.bounds
        k = (x1 - x0) * 0.66 / (tb[2] - tb[0])
        t = affinity.skew(affinity.scale(t, k, k, origin=(0, 0)), xs=-12, origin=(0, 0))
        tb = t.bounds
        t = affinity.translate(t, (x0 + x1) / 2 - (tb[0] + tb[2]) / 2, y0 - h * 0.24 - tb[3])
    else:
        t = affinity.skew(_ligne("3DLAB", "arial_black", round(h * 0.78, 3)), xs=-12, origin=(0, 0))
        tb = t.bounds
        t = affinity.translate(t, x1 + h * 0.24 - tb[0], y0 - tb[1])
    g = _centrer(_poly(unary_union([mot, t])))
    b = g.bounds
    k = 1.0 / max(b[2] - b[0], b[3] - b[1])
    return affinity.scale(g, k, k, origin=(0, 0))


@lru_cache(maxsize=24)
def _logo_net(source, ident, taille, seuil, inverser, methode="seuil"):
    unite = None                                             # dessins normalises (plus grand cote = 1)
    if source == "shwork":
        from atelier.noyau.logo import logo_polygone
        poly, rep = logo_polygone(taille, "tout" if taille >= 36 else "mot"), {"source": "SHWork"}
    elif source in ("shw3dlab", "shw3dlab_v"):
        unite, rep = _shw3dlab(source == "shw3dlab_v"), {"source": "SHW 3DLAB"}
    elif source == "monogramme":
        from atelier.noyau.logo import monogramme_polygone
        poly, rep = monogramme_polygone(taille), {"source": "Monogramme SHW"}
    elif source == "picto":
        unite, rep = PIC.picto(ident), {"source": "pictogramme", "picto": PIC.PICTOS.get(ident, ident)}
    else:
        poly, rep = _logo_image(ident, taille, seuil, inverser, methode)
        rep = {"source": "image", **rep}
    if unite is not None:
        b = unite.bounds
        k = taille / max(b[2] - b[0], b[3] - b[1])
        poly = affinity.scale(_centrer(unite), k, k, origin=(0, 0))
    poly = _arrondir(_propre(poly, 0.2, 0.08))
    if poly.is_empty:
        raise ValueError("logo : rien d'imprimable à cette taille, agrandis-le")
    return _centrer(poly), rep


def _logo(q):
    """-> (polygone centre, bilan) ou (None, None)."""
    if q["logo"] == "aucun":
        return None, None
    ident = q["logo_image"] if q["logo"] == "image" else q["logo_picto"] if q["logo"] == "picto" else ""
    poly, rep = _logo_net(q["logo"], ident, round(q["logo_taille"], 2), q["logo_seuil"], q["logo_inverser"],
                          q.get("logo_methode", "seuil"))
    return poly, dict(rep)


@lru_cache(maxsize=16)
def _qr(texte, cote):
    """QR code (correction L : modules plus gros) -> (polygone des modules sombres centre, module_mm, n)."""
    import qrcode
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=0)
    qr.add_data(texte)
    qr.make(fit=True)
    M = np.array(qr.get_matrix(), dtype=bool)
    n = M.shape[0]
    mod = cote / n
    bx = []                                                   # une boite par SUITE de modules sombres d'une rangee
    for i in range(n):
        j = 0
        while j < n:
            if not M[i, j]:
                j += 1
                continue
            k = j
            while k < n and M[i, k]:
                k += 1
            bx.append(sbox(-cote / 2 + j * mod, cote / 2 - (i + 1) * mod, -cote / 2 + k * mod, cote / 2 - i * mod))
            j = k
    # +0,03 mm : deux modules qui ne se touchent que par un coin se recouvrent franchement (sinon pointe degeneree,
    # et le decor couleur 2 chevaucherait le corps) ; invisible a l'impression
    return _poly(unary_union(bx).buffer(0.03, join_style=2)), mod, n


@lru_cache(maxsize=32)
def _icone_net(s, appel, police, verso=False):
    w = max(1.3, s * 0.1)                                 # ondes epaisses : nettes meme gravees contre le plateau
    ondes = []
    for k in range(4):
        r = s * (0.16 + 0.27 * k)
        a = np.radians(np.linspace(-46, 46, 28))
        ondes.append(LineString(np.c_[r * np.cos(a), r * np.sin(a)]).buffer(w / 2, 8))
    ic = unary_union(ondes)
    x0, y0, x1, y1 = ic.bounds
    k = s / max(x1 - x0, y1 - y0)
    ic = affinity.scale(_centrer(ic), k, k, origin=(0, 0))
    out, info = [ic], {"taille_mm": round(s, 1)}
    if appel:
        h = max(CAP_VERSO_MIN if verso else CAP_MIN, s * 0.2)
        mots = appel.split()
        lignes = [appel]
        t = _ligne(appel, police, round(h, 3))
        if len(mots) > 1 and t.bounds[2] - t.bounds[0] > 2.0 * s:        # trop large : 2 lignes equilibrees
            coupe = min(range(1, len(mots)), key=lambda i: abs(len(" ".join(mots[:i])) - len(" ".join(mots[i:]))))
            lignes = [" ".join(mots[:coupe]), " ".join(mots[coupe:])]
        y = -s / 2 - 2.0
        for ln in lignes:
            t = _ligne(ln, police, round(h, 3))
            if t.is_empty:
                continue
            tb = t.bounds
            out.append(affinity.translate(t, -(tb[0] + tb[2]) / 2, y - tb[3]))
            y -= h * 1.75
        info["appel_capitales_mm"] = round(h, 2)
        info["appel_lignes"] = len(lignes)
    return _poly(unary_union(out)), info


def _icone(q):
    """Symbole « sans contact » (4 ondes) + phrase d'appel dessous -> (polygone centre sur l'ICONE, bilan)."""
    pol = q["police2"] if q["police2"] not in POLICE_MIN else "verdana_gras"   # phrase en sans-serif grasse
    g, info = _icone_net(round(max(ICONE_MIN, q["icone_taille"]), 2), q["appel"], pol, q["icone"] == "verso")
    return g, dict(info)


# ================================================================== formes de base
def _forme_porte_cle(q, logo):
    forme, W, H = q["forme"], q["largeur"], q["hauteur"]
    if forme == "capsule":
        f = _rect_arrondi(W, H, min(W, H) / 2)
    elif forme == "rectangle":
        f = _rect_arrondi(W, H, min(W, H) * 0.18)
    elif forme == "cercle":
        f = Point(0, 0).buffer(H / 2, 96)
    elif forme == "ovale":
        f = affinity.scale(Point(0, 0).buffer(1.0, 96), W / 2, H / 2)
    elif forme == "hexagone":                               # pointes a gauche et a droite, plats en haut et en bas
        f = Polygon([(W / 2, 0), (W / 4, H / 2), (-W / 4, H / 2), (-W / 2, 0), (-W / 4, -H / 2), (W / 4, -H / 2)])
        f = f.buffer(-2.0, 16).buffer(2.0, 16)
    elif forme == "bouclier":
        t = np.linspace(0, 1, 24)[:, None]
        p0, p1, p2 = np.array([W / 2, -H * 0.02]), np.array([W / 2, -H * 0.30]), np.array([0.0, -H / 2])
        cote = (1 - t) ** 2 * p0 + 2 * (1 - t) * t * p1 + t ** 2 * p2
        droite = np.vstack([[W / 2, H / 2], cote])
        gauche = droite[::-1] * [-1, 1]
        f = Polygon(np.vstack([droite, gauche[1:]])).buffer(0).buffer(-2.5, 16).buffer(2.5, 16)
    elif forme == "goutte":
        r = min(W, H * 0.9) / 2
        f = unary_union([Point(0, -H / 2 + r).buffer(r, 96), Point(0, H / 2).buffer(0.01)]).convex_hull
        f = f.buffer(-1.6, 16).buffer(1.6, 16)
    elif forme == "etiquette":
        c = min(H * 0.3, W * 0.4)                           # jamais plus que la largeur : polygone toujours valide
        f = Polygon([(-W / 2 + c, H / 2), (W / 2, H / 2), (W / 2, -H / 2), (-W / 2 + c, -H / 2), (-W / 2, -H / 2 + c),
                     (-W / 2, H / 2 - c)]).buffer(-2.0, 16).buffer(2.0, 16)
    elif forme == "medaille":
        R = H / 2 / 1.22
        lobes = [Point(R * math.cos(a), R * math.sin(a)).buffer(R * 0.22, 32) for a in np.linspace(0, 2 * math.pi, 15)[:-1]]
        f = unary_union([Point(0, 0).buffer(R, 96), *lobes])
    else:                                                   # contour du logo
        if logo is None:
            return _rect_arrondi(W, H, min(W, H) / 2), "contour du logo : aucun logo, capsule à la place"
        f = unary_union([Polygon(g.exterior) for g in _geoms(logo.buffer(q["marge"] + 1.4, 24))])
        for r in (1.5, 3.0, 5.0, 8.0):
            if isinstance(f, Polygon):
                break
            f = f.buffer(r, 24).buffer(-r, 24)
        if not isinstance(f, Polygon):
            f = f.convex_hull
        return Polygon(f.exterior), None                    # PAS recentre : le logo reste en (0, 0) dans sa silhouette
    f = _centrer(_poly(f))
    if forme not in ("cercle", "medaille"):                 # la forme occupe exactement largeur x hauteur
        x0, y0, x1, y1 = f.bounds
        f = affinity.scale(f, W / (x1 - x0), H / (y1 - y0), origin=(0, 0))
    return f, None


def _bord_point(forme, centre, u):
    """Point du contour le plus loin du centre dans la direction u."""
    ray = LineString([centre, (centre[0] + u[0] * 1000, centre[1] + u[1] * 1000)])
    inter = ray.intersection(forme.exterior)
    coords = [c for g in getattr(inter, "geoms", [inter]) if not g.is_empty for c in g.coords]
    if not coords:
        return np.array(centre, float)
    return np.array(max(coords, key=lambda c: (c[0] - centre[0]) ** 2 + (c[1] - centre[1]) ** 2), float)


_DIRS = {"haut": (0.0, 1.0), "gauche": (-1.0, 0.0), "droite": (1.0, 0.0), "coin": (-math.sqrt(0.5), math.sqrt(0.5))}


def _anneau(forme, q, chanfrein=0.0):
    """Patte exterieure (disque raccorde par des conges) ou trou dans la forme -> (forme, trou, zone interdite, bilan).
    Le chanfrein de l'arete du dessus ronge le mur des DEUX cotes (bord exterieur et trou) : il est compte deux fois pour
    garder 2,8 mm de mur jusqu'a la derniere couche."""
    d, mur = q["anneau_d"], 2.8 + 2 * chanfrein
    R = d / 2 + mur
    u = np.array(_DIRS[q["anneau"]])
    c0 = np.array(polylabel(forme, 0.1).coords[0])
    b = _bord_point(forme, c0, u)
    if q["anneau_type"] == "patte":
        c = b + u * R * 0.55
        disque = Point(c).buffer(R, 64)
        ferme = unary_union([forme, disque]).buffer(3.0, 24).buffer(-3.0, 24)
        forme = _poly(unary_union([forme, disque, ferme.intersection(Point(c).buffer(R * 2.4, 64))]))
        if isinstance(forme, MultiPolygon):
            forme = max(forme.geoms, key=lambda g: g.area)
    else:
        if not Point(c0).buffer(R).within(forme):
            raise ValueError("porte-clé trop petit pour un trou d'anneau : choisis une patte ou agrandis-le")
        lo, hi = 0.0, float(np.linalg.norm(b - c0))
        for _ in range(30):
            m = (lo + hi) / 2
            if Point(b - u * m).buffer(R, 32).within(forme):
                hi = m
            else:
                lo = m
        c = b - u * hi
    trou = Point(c).buffer(d / 2, 48)
    return forme, trou, Point(c).buffer(R + 0.8, 48), {"position": q["anneau"], "type": q["anneau_type"],
                                                         "diametre_mm": round(d, 1), "mur_mm": round(mur - 2 * chanfrein, 2),
                                                         "centre": [round(float(c[0]), 2), round(float(c[1]), 2)]}


def _chanfrein(e, couche, bord):
    """Hauteur (= retrait) de l'arete du dessus chanfreinee ou arrondie : un nombre entier de couches."""
    if bord == "droit":
        return 0.0
    return max(1, int(round(min(0.8, (e - 2 * _premiere(couche)) * 0.45) / couche))) * couche


def _plaque(contour, e, couche, bord):
    """Plaque d'epaisseur e : 1re couche (celle du trancheur) en retrait contre le pied d'elephant, arete du haut
    chanfreinee ou arrondie en gradins cales sur les couches. Les trous du contour recoivent le meme traitement.
    -> (solide, contour du dessus plat)."""
    h0 = _premiere(couche)
    parts = [_prisme(contour.buffer(-PIED, 16), 0.0, h0)]
    c = _chanfrein(e, couche, bord)
    if not c:
        parts.append(_prisme(contour, h0, e))
        return _union(parts), contour
    n = int(round(c / couche))
    parts.append(_prisme(contour, h0, e - c))
    for k in range(n):
        t = (k + 0.5) / n if bord == "arrondi" else (k + 1) / n      # arrondi : retrait pris au milieu de la marche
        off = c * t if bord == "chanfrein" else c * (1 - math.sqrt(max(0.0, 1 - t * t)))
        if bord == "arrondi" and k == n - 1:
            off = max(off, c * 0.6)
        parts.append(_prisme(contour.buffer(-off, 16), e - c + k * couche, e - c + (k + 1) * couche))
    return _union(parts), _poly(contour.buffer(-c, 16))


# ================================================================== pastille
def _poche(q, x, y):
    j = q["nfc_jeu"]
    if q["nfc_forme"] == "rond":
        return Point(x, y).buffer(q["nfc_taille"] / 2 + j, 96)
    return affinity.translate(_rect_arrondi(q["nfc_taille"] + 2 * j, q["nfc_taille"] + 2 * j, 1.0 + j, 12), x, y)


def _caler_poche(q, zone, cible, depart):
    """Place la pastille au point voulu, ou le plus pres possible en reculant vers `depart`, en gardant 1.2 mm de paroi."""
    if q["nfc_mode"] == "sans":                         # aucune puce : le point ne sert que de repere (ondes, halo)
        return np.array(cible, float), None
    def tient(p):
        return _poche(q, p[0], p[1]).buffer(1.2, 16).within(zone)
    cible, depart = np.array(cible, float), np.array(depart, float)
    if tient(cible):
        return cible, None
    if not tient(depart):                  # centre pris (trou d'anneau...) : on repart du point le plus degage de la zone
        z = max(_geoms(zone), key=lambda g: g.area) if not zone.is_empty else None
        libre = np.array(polylabel(z, 0.05).coords[0]) if z is not None else depart
        if not tient(libre):
            raise ValueError(f"pastille {_fr(q['nfc_taille'], None)} mm trop grande pour cet objet : agrandis-le ou prends "
                             "une pastille plus petite")
        depart = libre
    lo, hi = 0.0, 1.0                      # fraction du chemin depart -> cible
    for _ in range(30):
        m = (lo + hi) / 2
        if tient(depart + (cible - depart) * m):
            lo = m
        else:
            hi = m
    return depart + (cible - depart) * lo, "la pastille touchait le bord : rapprochée du centre"


def _premiere(h):
    """1re couche des trancheurs : 0,2 mm pour une couche de 0,2 ou moins (CuraEngine comme Bambu / Orca), sinon la
    couche elle-meme (CuraEngine). La grille des couches est donc 0, h0, h0 + h, h0 + 2h..."""
    return 0.2 if h <= 0.2 + 1e-9 else h


def _haut(z, h):
    """Plus petite hauteur de la grille des couches qui vaut au moins z."""
    h0 = _premiere(h)
    if z <= 1e-9:
        return 0.0
    if z <= h0 + 1e-9:
        return h0
    return round(h0 + math.ceil((z - h0) / h - 1e-6) * h, 4)


def _grille(q, e, rem):
    """Epaisseur et logement cales sur la VRAIE grille des couches du trancheur (1re couche h0 puis h) : le logement
    imprime a exactement la profondeur prevue et la pause tombe entre deux couches.
    -> (e, {prof, plaf, planch_min, prof_dessous})."""
    h = q["couche"]
    n = lambda v: int(math.ceil(v / h - 1e-6))
    prof = n(_pile(q) + 0.05) * h
    prof_dessous = _haut(q["nfc_epaisseur"] + 0.05, h)
    plaf = max(2, n(q["nfc_plafond"])) * h
    e_cale = _haut(e, h)
    if abs(e_cale - e) > 0.011:
        rem.append(f"Épaisseur portée à {_fr(e_cale)} mm : calée sur les couches ({_fr(_premiere(h), None)} mm puis "
                   f"{_fr(h, None)} mm).")
    e = e_cale
    noyee = q["nfc_mode"] in ("noyee", "double")
    planch_min = _haut(max(EP_MIN, 2 * h), h) if noyee else 0.0
    if q["nfc_mode"] == "double":                   # la pastille du verso se lit a travers le plancher : aussi fin
        planch_min = _haut(plaf, h)                 # que la couverture du dessus
    e_min = (planch_min + prof if noyee else prof_dessous) + plaf
    if e < e_min - 1e-6:
        rem.append(f"Épaisseur portée à {_fr(e_min)} mm pour loger la pastille "
                   f"({_fr(planch_min)} dessous + {_fr(prof if noyee else prof_dessous)} de logement + {_fr(plaf)} dessus).")
        e = round(e_min, 4)
    return e, {"prof": prof, "plaf": plaf, "planch_min": planch_min, "prof_dessous": prof_dessous}


def _pile(q):
    """Epaisseur a loger : 1 pastille, ou (mode double) 2 pastilles + l'ecran ferrite / alu / ferrite."""
    return q["nfc_epaisseur"] * (2 if q["nfc_mode"] == "double" else 1) + (q["nfc_ecran"] if q["nfc_mode"] == "double" else 0.0)


def _decoupe(q):
    """Diametre (ou cote) des disques d'alu et de ferrite : le logement moins 0,3 mm (ils entrent sans forcer) mais
    au moins la pastille + 0,4 mm (l'ecran deborde la pastille : le champ ne passe pas autour)."""
    return max(q["nfc_taille"] + 0.4, q["nfc_taille"] + 2 * q["nfc_jeu"] - 0.3)


def gabarit(p: dict):
    """Gabarit de decoupe imprimable : plaque de 1,2 mm percee a la cote exacte de l'ecran (alu / ferrite). On le pose
    sur l'alu de canette aplati et on decoupe au cutter le long du bord du trou. -> trimesh."""
    q = reglages(p)
    dc = _decoupe(q)
    trou = Point(0, 0).buffer(dc / 2, 96) if q["nfc_forme"] == "rond" else _rect_arrondi(dc, dc, 1.0 + q["nfc_jeu"] - 0.15)
    ext = _rect_arrondi(dc + 22, dc + 16, 4.0)
    plaque = _poly(ext.difference(trou))
    t = _ligne(f"{'Ø' if q['nfc_forme'] == 'rond' else ''}{_fr(dc, 1)}", "verdana_gras", 3.6)
    tb = t.bounds
    t = affinity.translate(t, -(tb[0] + tb[2]) / 2, -(dc + 16) / 2 + 1.6 - tb[1])
    corps = _prisme(plaque, 0.0, 1.2) + _prisme(_poly(t.intersection(plaque.buffer(-0.3))), 1.18, 1.8)
    m = vers_trimesh(corps)
    m.metadata["nom"] = f"Gabarit de découpe {_fr(dc, 1)} mm"
    return m


def _hauteurs_poche(q, pl, els):
    """Hauteur du logement : le plus pres possible du dessus (meilleure lecture), mais assez profond pour qu'une gravure
    du recto qui le survole garde sa pleine profondeur, et assez haut pour une gravure du verso. -> (z_bas, z_haut)."""
    h, e, g = q["couche"], pl["e"], pl["grille"]
    prof, plaf, pmin = g["prof"], g["plaf"], g["planch_min"]
    if q["nfc_mode"] == "dessous":
        return 0.0, g["prof_dessous"]
    autour = pl["poche"].buffer(1.0, 16)
    n = lambda v: math.ceil(v / h - 1e-6) * h
    survol = lambda face, haut: max([_sur_couches(x.h, h, haut) - x.base for x in els if x.rendu == "grave"
                                     and x.face == face and x.poly.intersects(autour)], default=0.0)
    d_h, d_b = survol("recto", True), survol("verso", False)
    ep = n(EP_MIN)                                                 # matiere minimale en couches entieres
    couv = max(plaf, d_h + ep if d_h else 0.0)                     # multiple de h : e - couv reste sur la grille
    planch = max(pmin, _haut(d_b + ep, h) if d_b else 0.0)         # point de la grille
    if q["nfc_mode"] == "double":                   # 2 pastilles : plancher ET couverture les plus fins possible ;
        lo, hi = planch, e - couv - prof            # pas la place pour toutes les gravures : le plancher reste au mini
        if hi >= lo - 1e-6:                         # et les gravures du verso s'adaptent (jamais la couverture)
            return lo, lo + prof
        z = max(pmin, min(lo, e - plaf - prof))
        return z, z + prof
    if e - couv - prof >= planch - 1e-6:            # tout tient : pastille juste sous la gravure du dessus
        return e - couv - prof, e - couv
    if e - planch - prof >= plaf - 1e-6:            # priorite au verso, le dessus garde au moins sa couverture
        return planch, planch + prof
    return e - plaf - prof, e - plaf


# ================================================================== decor
@dataclass
class Face:
    nom: str
    zone: object        # ou le decor peut aller (repere LOCAL de la face)
    plat: object        # surface plate de la face (local) : rien ne doit en deborder
    z: float            # hauteur de la face (monde)
    haut: bool          # True : face tournee vers le haut ; False : face du plateau
    miroir: bool        # local (u, v) -> monde (-u, v) ?
    e: float            # epaisseur de matiere sous la face


@dataclass
class Element:
    nom: str
    face: str
    poly: object        # repere MONDE
    rendu: str
    couleur2: bool
    h: float            # hauteur du relief ou profondeur de gravure
    base: float = 0.0   # decalage vertical : relief pose SUR une bande en relief (+), texture creusee dans la bande
    incruste: bool = True   # gravure en couleur 2 : remplie (incrustation) ; False = laisse voir le corps
    perce_decor: bool = False   # gravure qui traverse aussi le decor couleur 2 (bande en couleur 2)


_NOMS_EL = {"logo": "le logo", "texte": "le texte", "qr": "le QR code", "icone": "l'icône", "motif": "le motif",
            "cadre": "le cadre", "bande": "la bande", "braille": "le braille", "outil": "l'outil", "dessin": "le dessin"}
_DU = {"logo": "du logo", "texte": "du texte", "qr": "du QR code", "icone": "de l'icône", "motif": "du motif",
       "cadre": "du cadre", "bande": "de la bande", "braille": "du braille", "outil": "de l'outil"}


def _placer(g, zone, ancre, dx, dy, pastille):
    """Pose g (centre sur (0, 0)) dans `zone` : ancre puis decalage ; recule vers le centre si ca deborde."""
    x0, y0, x1, y1 = zone.bounds
    b = g.bounds
    if ancre == "pastille":           # l'ORIGINE de g va sur la pastille (icone : le centre des ondes, pas la phrase)
        tx, ty = pastille[0], pastille[1]
    else:
        v = ancre[0] if ancre[0] in "hb" else "c"
        hz = ancre[-1] if ancre[-1] in "gd" else "c"
        tx = {"g": x0 - b[0], "d": x1 - b[2], "c": (x0 + x1) / 2 - (b[0] + b[2]) / 2}[hz]
        ty = {"h": y1 - b[3], "b": y0 - b[1], "c": (y0 + y1) / 2 - (b[1] + b[3]) / 2}[v]
    p = affinity.translate(g, tx + dx, ty + dy)
    if ancre != "pastille" and (dx, dy) == (0, 0):
        zb = _zone_preparee(zone)
        if not zb.contains(p):
            c = np.array(zone.centroid.coords[0]) - np.array(p.centroid.coords[0])
            L = float(np.linalg.norm(c))
            if L > 1e-6:
                for k in range(1, 81):
                    pk = affinity.translate(p, *(c / L * min(L, 0.5 * k)))
                    if zb.contains(pk):
                        return pk
                    if 0.5 * k >= L:
                        break
    return p


_ZONES: dict = {}


ECART_ELEMENTS = 0.6       # mm minimum (une ligne de buse) entre deux elements d'une meme face (logo, texte, QR, icone)
ECART_TEXTE = 1.8          # texte <-> logo, icone, QR : en dessous, l'oeil les lit colles (« L'Atelier Gourmet », 17/12)
ECART_TEXTE_MIN = 1.5      # en dessous : remarque BLOQUANTE (la carte n'est pas exportee)


def _ecart(a, b):
    return ECART_TEXTE if "texte" in (a, b) and {a, b} & {"logo", "icone", "qr"} else ECART_ELEMENTS


def _zone_preparee(zone, marge=0.02):
    """Zone elargie de `marge`, preparee pour des tests d'inclusion rapides (gardee pour les appels suivants)."""
    cle = (zone.wkb, marge)
    z = _ZONES.get(cle)
    if z is None:
        import shapely
        z = zone.buffer(marge)
        shapely.prepare(z)
        if len(_ZONES) > 64:
            _ZONES.clear()
        _ZONES[cle] = z
    return z


def _elements(q, faces, pastille_monde, exclu_monde, rem, centre_logo=None):
    """Tous les elements de decor, places, en repere monde."""
    els, info = [], {}
    det = q["couleurs"] == "details"

    silence = {}                                       # marge propre a un element (QR : zone de silence)

    def poser(nom, g, face, ancre, dx, dy, rendu, h, centre=None, reduire=True, echelle_min=0.5):
        f = faces[face]
        pl = (-pastille_monde[0], pastille_monde[1]) if f.miroir else pastille_monde
        place = lambda x: _placer(x, f.zone, "pastille", 0.0, 0.0, centre) if centre is not None \
            else _placer(x, f.zone, ancre, dx, dy, pl)
        p, echelle = place(g), 1.0
        occupe = [(_miroir(e.poly) if f.miroir else e.poly).buffer(_ecart(e.nom, nom) + silence.get(e.nom, 0.0)
                                                                     + silence.get(nom, 0.0))
                  for e in els if e.face == face and e.nom != "motif"
                  and not (q["objet"] == "presentoir" and "texte" in (e.nom, nom) or q["objet"] == "presentoir" and "logo" in (e.nom, nom))]
        if occupe:                                         # presentoir : logo et texte sont re-empiles ensuite                                         # jamais par-dessus un element deja pose (logo sur le texte...)
            libre = f.zone.difference(unary_union(occupe))
            zone = _zone_preparee(libre, 0.3) if not libre.is_empty else _zone_preparee(f.zone, 0.3)
            if not zone.contains(p) and nom == "texte" and any(e.face == face and e.nom == "logo" for e in els):
                # le TEXTE reste lisible (jamais reduit sous sa taille mini) : c'est le logo qui cede la place
                k = next(i for i, e in enumerate(els) if e.face == face and e.nom == "logo")
                lo_ = els[k]
                base = _miroir(lo_.poly) if f.miroir else lo_.poly
                c0 = base.centroid
                for sc in (0.9, 0.8, 0.7, 0.6, 0.5):
                    lg2 = affinity.scale(base, sc, sc, origin=c0)
                    if not p.intersects(lg2.buffer(ECART_TEXTE)):
                        els[k] = dataclasses.replace(lo_, poly=_miroir(lg2) if f.miroir else lg2)
                        occ2 = [(_miroir(e.poly) if f.miroir else e.poly).buffer(_ecart(e.nom, nom) + silence.get(e.nom, 0.0))
                                for e in els if e.face == face and e.nom != "motif"]
                        lib2 = f.zone.difference(unary_union(occ2))
                        zone = _zone_preparee(lib2 if not lib2.is_empty else f.zone, 0.3)
                        rem.append(f"Le logo a été réduit à {round(sc * 100)} % ({face}) pour laisser le texte "
                                   "lisible sans chevauchement.")
                        break
                # sinon : la zone libre reste celle sans le logo -> le texte est DECALE juste apres (taille gardee)
            if not zone.contains(p):                       # d'abord DECALER (taille gardee : texte toujours lisible)
                essais = sorted(((dxx, dyy) for dxx in np.arange(-20.0, 20.01, 1.0) for dyy in np.arange(-12.0, 12.01, 1.0)),
                                key=lambda t: t[0] ** 2 + t[1] ** 2)
                env = p.convex_hull if p.convex_hull.area < 1.6 * p.area + 4 else p.simplify(0.25)   # contour leger
                pos = next((t for t in essais if zone.contains(affinity.translate(env, t[0], t[1]))), None)
                if pos is None:                            # l'enveloppe est prudente : essai fin sur la vraie forme
                    pos = next((t for t in essais[:150] if zone.contains(affinity.translate(p, t[0], t[1]))), None)
                if pos is not None:
                    dx0, dy0 = pos
                    p = affinity.translate(p, dx0, dy0)
                    place = (lambda base: (lambda x: affinity.translate(base(x), dx0, dy0)))(place)
                    rem.append(f"{_NOMS_EL[nom].capitalize()} touchait un autre élément ({face}) : décalé de "
                               f"{_fr(math.hypot(dx0, dy0), 1)} mm pour garder l'écart.")
                else:
                    rem.append(f"{_NOMS_EL[nom].capitalize()} touchait un autre élément ({face}) : "
                               + ("réduit pour garder l'écart." if reduire else "déplace-le ou réduis les autres."))
        else:
            zone = _zone_preparee(f.zone, 0.3)
        if not zone.contains(p) and not reduire:           # QR : ni reduit (modules trop fins) ni rogne (illisible)
            rem.append(f"{_NOMS_EL[nom].capitalize()} ne tient pas à cet endroit ({face}) : déplace-le ou change sa "
                       "taille ; il n'est pas généré.")
            return 0.0
        if not zone.contains(p):                           # trop grand pour la zone : on reduit plutot que de rogner
            env = g.simplify(0.05)                         # dichotomie sur un contour leger, nettoyage une seule fois
            emin = min(1.0, max(0.5, echelle_min))          # texte : jamais reduit sous la taille lisible
            if emin < 1.0 and zone.contains(place(affinity.scale(env, emin, emin, origin=(0, 0)))):
                lo, hi = emin, 1.0
                for _ in range(7):
                    m = (lo + hi) / 2
                    lo, hi = (m, hi) if zone.contains(place(affinity.scale(env, m, m, origin=(0, 0)))) else (lo, m)
                echelle = math.floor(lo * 100) / 100
                gs = _propre(affinity.scale(g, echelle, echelle, origin=(0, 0)), 0.2, 0.05)
                p = place(gs)
                rem.append(f"Taille {_DU[nom]} réduite à {round(echelle * 100)} % pour tenir sur le {face}.")
            else:
                if echelle_min > 0.5:
                    rem.append(f"{_NOMS_EL[nom].capitalize()} : trop grand pour tenir en restant lisible ({face}) : "
                               "raccourcis le texte, enlève une ligne, ou agrandis l'objet.")
                else:
                    rem.append(f"{_NOMS_EL[nom].capitalize()} dépasse de la zone utile ({face}) : réduis ou déplace l'élément.")
                if emin < 1.0:
                    p = place(_propre(affinity.scale(g, emin, emin, origin=(0, 0)), 0.2, 0.05))
                    echelle = emin
                p = _propre(p.intersection(f.plat.buffer(-0.6)), 0.2, 0.05)     # pas d'ilot plus fin que la buse
        if p.is_empty:
            return 1.0
        if not f.haut and rendu == "relief":
            rendu = "grave"
        if not f.haut:
            h = max(h, EP_VERSO)
        els.append(Element(nom, face, _miroir(p) if f.miroir else p, rendu, det, h))
        return echelle

    hauteur = lambda r: q["relief"] if r == "relief" else q["gravure"]
    lg, li = _logo(q)
    if lg is not None:
        info["logo"] = {**li, "dimensions_mm": [round(lg.bounds[2] - lg.bounds[0], 1), round(lg.bounds[3] - lg.bounds[1], 1)]}
        if q["objet"] == "porte_cle" and q["forme"] == "contour_logo":     # la silhouette a ete dessinee autour du logo
            poser("logo", lg, "recto", "c", 0.0, 0.0, q["logo_rendu"], hauteur(q["logo_rendu"]),
                  centre=centre_logo or (0.0, 0.0))
        else:
            poser("logo", lg, q["logo_face"], q["logo_pos"], q["logo_dx"], q["logo_dy"], q["logo_rendu"],
                  hauteur(q["logo_rendu"]))
    tx, ti, perdues = _bloc_texte(q)
    if tx is not None and q["texte_angle"]:                # texte vertical (le long d'une bande, d'un bord)
        tx = affinity.rotate(tx, q["texte_angle"], origin=(0, 0))
    for t in perdues:
        if isinstance(t, tuple):
            rem.append(f"Ligne « {t[1]} » : des traits de la police sont trop fins pour la buse, certains caractères "
                       "seront incomplets (prends une police plus grasse ou agrandis le texte).")
        else:
            rem.append(f"Ligne « {t} » effacée : ses traits sont plus fins que la buse à cette taille "
                       "(agrandis le texte ou change de police).")
    if tx is not None:
        s = poser("texte", tx, q["texte_face"], q["texte_pos"], q["texte_dx"], q["texte_dy"], q["texte_rendu"],
                  hauteur(q["texte_rendu"]), echelle_min=q["texte_souple"] * max(
                      (CAP_VERSO_MIN if q["texte_face"] == "verso" else _caps(q)[1]) / min(x["capitales_mm"] for x in ti),
                      _caps(q)[0] / ti[0]["capitales_mm"]))
        info["texte"] = [{**x, "capitales_mm": round(x["capitales_mm"] * s, 2)} for x in ti]
        petit = min(x["capitales_mm"] for x in info["texte"])
        if petit < CAP_MIN - 0.05:
            rem.append(f"Lettres de {_fr(petit, 1)} mm : à la limite de la lisibilité avec une buse de 0,4.")
    if q["qr"]:
        if not q["lien"]:
            rem.append("QR code : aucun lien saisi, QR non généré.")
        else:
            cote = round(q["qr_taille"], 2)
            g, mod, n = _qr(q["lien"], cote)
            if mod < 0.6:                                  # modules plus fins que la buse : QR agrandi d'office
                cote = round(math.ceil(n * 0.6 * 10) / 10, 2)
                g, mod, n = _qr(q["lien"], cote)
                rem.append(f"QR code agrandi à {_fr(cote, 1)} mm : des modules de moins de 0,6 mm ne s'impriment pas "
                           "avec une buse de 0,4 (ou raccourcis le lien).")
            elif mod < 0.8:
                rem.append(f"QR code dense (module de {_fr(mod)} mm) : agrandis-le ou raccourcis le lien "
                           "(au moins 0,8 mm conseillé).")
            # zone de silence normalisee (4 modules vides) RESERVEE autour du QR : aucun autre element n'y entre
            # (un cadre colle au QR empeche sa lecture tant qu'il est a moins de 6 modules : verifie au decodeur)
            silence["qr"] = 4 * mod
            if q.get("_qr_recto"):
                rem.append("QR passé au recto : avec un seul changement de couleur, le verso est d'une seule "
                           "couleur et le QR n'y serait pas lisible.")
            if q["qr_fenetre"]:                          # le fond clair (zone de silence comprise) devient la gravure
                if mod < QR_FENETRE_MODULE - 1e-6:
                    cote = round(math.ceil(n * QR_FENETRE_MODULE * 10) / 10, 2)
                    g, mod, n = _qr(q["lien"], cote)
                    rem.append(f"QR en fenêtre agrandi à {_fr(cote, 1)} mm : modules d'au moins "
                               f"{_fr(QR_FENETRE_MODULE, None)} mm (îlots et trous nets avec une buse de 0,4).")
                cadre_qr = sbox(-cote / 2 - 4 * mod, -cote / 2 - 4 * mod, cote / 2 + 4 * mod, cote / 2 + 4 * mod)
                g = _poly(cadre_qr.difference(g.buffer(-0.03, join_style=2)))
                silence["qr"] = 0.0
                if q.get("_qr_semelle") or (q["couleurs"] == "hauteur" and q["qr_face"] == "recto"):
                    pass                                  # 1 pause : le fond creuse montre la couleur du dessous
                elif q["couleurs"] != "details":
                    rem.append("QR en fenêtre : il faut 2 couleurs en détails séparés (AMS / CFS), ou le QR au recto "
                               "avec le changement de couleur à la hauteur ; sinon le fond du QR reste de la même couleur.")
            if q["couleurs"] == "une" or (q["couleurs"] == "hauteur" and q["qr_rendu"] != "relief" and q["finition"] != "grave"
                                          and not q.get("_qr_semelle")):
                rem.append("QR code d'une seule couleur : il se lit mieux en 2 couleurs (détails séparés).")
            if poser("qr", g, q["qr_face"], q["qr_pos"], q["qr_dx"], q["qr_dy"], q["qr_rendu"],
                     max(hauteur(q["qr_rendu"]), QR_FENETRE_PROF) if q["qr_fenetre"] else hauteur(q["qr_rendu"]),
                     reduire=False):
                info["qr"] = {"module_mm": round(mod, 2), "modules": n, "cote_mm": round(cote, 1),
                              **({"fenetre": True, "profondeur_mm": QR_FENETRE_PROF} if q["qr_fenetre"] else {})}
    faces_ic = {"aucune": [], "recto": [("recto", q["appel"])], "verso": [("verso", q["appel"])],
                "les_deux": [("recto", q["appel"]), ("verso", q["appel_verso"])]}[q["icone"]]
    if q["objet"] == "support":
        faces_ic = faces_ic[:1]
    for face_ic, appel in faces_ic:                    # mode double : une icone (et sa phrase) sur chaque face
        if face_ic == "verso" and q["nfc_mode"] == "dessous" and q["icone_pos"] == "pastille":
            face_ic = "recto"
            rem.append("Icône passée au recto : au verso, le logement de la pastille est ouvert.")
        g, ii = _icone({**q, "appel": appel, "icone": face_ic})
        info["icone" if face_ic == "recto" or "icone" not in info else "icone_verso"] = ii
        pos_ic = q["icone_pos"]
        if pos_ic == "pastille" and appel and face_ic == "verso":   # icone + phrase : le bloc entier au centre
            pos_ic = "c"
        s = poser("icone", g, face_ic, pos_ic, q["icone_dx"], q["icone_dy"], q["icone_rendu"],
                  hauteur(q["icone_rendu"]), echelle_min=((CAP_VERSO_MIN if face_ic == "verso" else CAP_MIN) / ii["appel_capitales_mm"]
                               if "appel_capitales_mm" in ii else ICONE_MIN / ii["taille_mm"]))
        if s and s < 1.0:                                  # bilan aux tailles reellement imprimees
            ii["taille_mm"] = round(ii["taille_mm"] * s, 1)
            if "appel_capitales_mm" in ii:
                ii["appel_capitales_mm"] = round(ii["appel_capitales_mm"] * s, 2)
        if s and ii.get("appel_capitales_mm", 9) < CAP_MIN - 0.05:
            rem.append(f"Phrase sous l'icône en lettres de {_fr(ii['appel_capitales_mm'], 1)} mm : à la limite de la "
                       "lisibilité, raccourcis-la ou agrandis la zone.")
    # cadre (dessus seulement)
    if q["cadre"] != "aucun":
        g = _cadre(q, faces["recto"])
        g = _propre(g.difference(exclu_monde.buffer(0.6)), 0.25, 0.3)
        if not g.is_empty:
            gr = q["finition"] == "grave"
            els.append(Element("cadre", "recto", g, "grave" if gr else "relief", det, q["gravure"] if gr else q["relief"]))
    # bande decorative (dessus) : ce qui la survole est pose dessus (relief) ou la traverse (gravure, texte en negatif)
    bande = _bande(q, faces["recto"], exclu_monde)
    if bande is not None:
        els.append(Element("bande", "recto", bande, q["bande_rendu"], det,
                           q["relief"] if q["bande_rendu"] == "relief" else q["gravure"]))
    # texte colle a un autre element (logo, icone, QR) : illisible, carte refusee (presentoir : verifie apres empilement)
    if q["objet"] != "presentoir":
        for t_ in [x for x in els if x.nom == "texte"]:
            for o_ in [x for x in els if x.face == t_.face and x.nom in ("logo", "icone", "qr")]:
                dist = t_.poly.distance(o_.poly)
                if dist < ECART_TEXTE_MIN - 1e-6:
                    rem.append(f"Le texte touche {_NOMS_EL[o_.nom]} ({t_.face}, {_fr(dist, 1)} mm) : illisible, "
                               "déplace l'un des deux ou réduis le logo.")
    # chevauchements (meme face) ; la bande est faite pour etre survolee
    for i, a in enumerate(els):
        for b in els[i + 1:]:
            if "bande" in (a.nom, b.nom):
                continue
            if q["objet"] == "presentoir" and {a.nom, b.nom} & {"logo", "texte"}:   # verifie apres l'empilement
                continue
            if a.face == b.face and a.poly.intersection(b.poly).area > 0.5:
                rem.append(f"{_NOMS_EL[a.nom].capitalize()} chevauche {_NOMS_EL[b.nom]} ({a.face}) : déplace l'un des deux.")
    # motif : sur ce qui reste de la zone
    if q["motif"] != "aucun":
        f = faces[q["motif_face"]]
        zl = f.zone
        x0, y0, x1, y1 = zl.bounds
        zm = _zone_motif(q, f, zl, pastille_monde, bande)
        if zm.is_empty and q["motif_zone"] == "bande":
            rem.append("Motif « dans la bande décorative » : choisis d'abord une bande (Motif de surface et cadre).")
        zm = _miroir(zm) if f.miroir else zm
        zb = zm.bounds if not zm.is_empty else (0, 0, 0, 0)
        boite = tuple(round(v, 1) for v in zb)                   # rectangle de la zone (effets en degrade)
        centre = None
        if q["motif"] in DEC.MOTIFS_NFC:                          # effets centres sur la pastille (ondes, rosaces)
            centre = (round(pastille_monde[0], 2), round(pastille_monde[1], 2))   # motif calcule en repere monde
        autres = [e.poly.buffer(1.4, 8) for e in els if e.face == q["motif_face"]]
        zm = _poly(zm.difference(unary_union(autres))) if autres else _poly(zm)
        if not zm.is_empty:
            ref = _miroir(f.zone) if f.miroir else f.zone          # grille du motif fixe : le cache tient quand on bouge
            bx = tuple([math.floor(v) for v in ref.bounds[:2]] + [math.ceil(v) for v in ref.bounds[2:]])
            rendu = q["motif_rendu"] if f.haut else "grave"
            g, brut = _motif_net(q["motif"], round(q["motif_taille"], 2), round(q["motif_rotation"], 1), bx, rendu, zm,
                                 centre, boite if q["motif"] in DEC.MOTIFS_NFC else None)
            if g.is_empty and not zm.is_empty:
                rem.append(f"Motif « {_motifs()[q['motif']]} » trop fin pour une buse de 0,4 à cette taille : rien "
                           "d'imprimable, agrandis ses cellules.")
            else:
                if g.area < 0.5 * brut:
                    rem.append(f"Motif « {_motifs()[q['motif']]} » en grande partie trop fin pour la buse "
                               f"({round(100 * g.area / max(brut, 1e-9))} % gardé) : agrandis ses cellules.")
                els.append(Element("motif", q["motif_face"], g, rendu, False, q["motif_profondeur"]))
                info["motif"] = {"nom": _motifs()[q["motif"]], "aire_mm2": round(g.area, 1)}
    return els, info


def _motifs():
    """Motifs communs (atelier/noyau/motifs.py) + effets propres aux cartes (cartes_nfc_decors.py)."""
    return {**MOTIFS, **DEC.MOTIFS_NFC}


@lru_cache(maxsize=16)
def _braille(texte):
    """Points de braille (diametre 1,5 mm, 2,5 mm entre points, 6 mm entre cellules) centres en (0, 0).
    Sans signe de majuscule (place) ; chiffres : prefixe point 6 (notation Antoine). -> (polygone ou None, inconnus)."""
    pos = {"1": (0, 0), "2": (0, 1), "3": (0, 2), "4": (1, 0), "5": (1, 1), "6": (1, 2)}
    cellules, inconnus, chiffres = [], set(), False
    for c in texte:
        if c == " ":
            cellules.append("")
            chiffres = False
            continue
        if c.isdigit():
            if not chiffres:
                cellules.append("6")
                chiffres = True
            cellules.append(BRAILLE[c])
            continue
        chiffres = False
        b = BRAILLE.get(c.lower())
        if b is None:
            inconnus.add(c)
            continue
        cellules.append(b)                        # pas de signe de majuscule : 13 cellules de plus par carte
    pts = []
    for i, cel in enumerate(cellules):
        for p_ in cel:
            cx, cy = pos[p_]
            pts.append(Point(i * 6.0 + cx * 2.5, -cy * 2.5).buffer(0.75, 24))
    if not pts:
        return None, inconnus
    return _centrer(unary_union(pts)), inconnus


def _fenetre_led(q, centre):
    """Ondes « sans contact » au-dessus de la pastille LED (traits de 1,2 mm, dans le logement moins 2 mm)."""
    r = q["nfc_taille"] / 2 - 2.0
    w = 1.2
    ondes = [Point(0, 0).buffer(1.6, 32)]
    for k in range(1, 4):
        rk = r * k / 3.2
        a = np.radians(np.linspace(-50, 50, 30))
        ondes.append(LineString(np.c_[rk * np.cos(a) - r * 0.35, rk * np.sin(a)]).buffer(w / 2, 8))
    g = unary_union(ondes)
    return affinity.translate(g, centre[0], centre[1])


def _bande(q, f, exclu):
    """Bande decorative du dessus (repere monde = repere du recto) : jusqu'au bord du dessus plat, hors anneau."""
    if q["bande"] == "aucune":
        return None
    P = f.plat
    x0, y0, x1, y1 = P.bounds
    b = q["bande_taille"]
    W, H = x1 - x0, y1 - y0
    if q["bande"] == "diagonale":                       # echarpe a travers le coin bas droit
        a = math.atan2(0.62 * H, 0.5 * W)
        c = (x1 - 0.25 * W, y0 + 0.31 * H)
        L = W + H
        d = (math.cos(a) * L, math.sin(a) * L)
        r = LineString([(c[0] - d[0], c[1] - d[1]), (c[0] + d[0], c[1] + d[1])]).buffer(b / 2, cap_style=2)
    else:
        r = {"bas": sbox(x0 - 1, y0 - 1, x1 + 1, y0 + b), "haut": sbox(x0 - 1, y1 - b, x1 + 1, y1 + 1),
             "gauche": sbox(x0 - 1, y0 - 1, x0 + b, y1 + 1), "droite": sbox(x1 - b, y0 - 1, x1 + 1, y1 + 1)}[q["bande"]]
    g = P.intersection(r)
    if not exclu.is_empty:
        g = g.difference(exclu.buffer(0.6))
    g = _propre(g, 0.25, 0.5)
    return None if g.is_empty else g


def _zone_motif(q, f, zl, pastille_monde, bande):
    """Zone du motif (repere LOCAL de la face, comme zl)."""
    x0, y0, x1, y1 = zl.bounds
    W, H = x1 - x0, y1 - y0
    z = q["motif_zone"]
    if z == "fond":
        return zl
    if z == "bandeau":
        return zl.intersection(sbox(x0, y0, x1, y0 + 0.34 * H))
    if z == "haut":
        return zl.intersection(sbox(x0, y1 - 0.34 * H, x1, y1))
    if z == "pourtour":
        return zl.difference(zl.buffer(-6.0, 16))
    if z == "gauche":
        return zl.intersection(sbox(x0, y0, x0 + W / 3, y1))
    if z == "droite":
        return zl.intersection(sbox(x1 - W / 3, y0, x1, y1))
    if z == "coin":
        return zl.intersection(Polygon([(x1 - 0.5 * W, y0), (x1, y0), (x1, y0 + 0.7 * H)]))
    if z == "halo":                                     # anneau autour de la pastille (le geste « approchez ici »)
        px = -pastille_monde[0] if f.miroir else pastille_monde[0]
        r0 = q["nfc_taille"] / 2 * (1.0 if q["nfc_forme"] == "rond" else math.sqrt(2)) + 1.5
        r1 = r0 + max(6.0, 1.6 * q["motif_taille"])
        return zl.intersection(Point(px, pastille_monde[1]).buffer(r1, 64).difference(Point(px, pastille_monde[1]).buffer(r0, 64)))
    if z == "bande":
        if bande is None or not f.haut:
            return Polygon()
        return bande.buffer(-0.6, 8).intersection(f.plat)
    return zl


def _cadre(q, f):
    """Cadre du dessus : filet, double filet, bord releve ou coins Art deco."""
    w, P = q["cadre_largeur"], f.plat
    if q["cadre"] == "bord":
        return P.difference(P.buffer(-w, 16))
    ext = P.buffer(-0.9, 16)
    if q["cadre"] == "filet":
        return ext.difference(ext.buffer(-w, 16))
    if q["cadre"] == "double":
        w2 = max(0.6, 0.6 * w)
        i0 = ext.buffer(-(w + 1.2), 16)
        return unary_union([ext.difference(ext.buffer(-w, 16)), i0.difference(i0.buffer(-w2, 16))])
    # coins Art deco : equerres a gradins dans les 4 coins du dessus
    x0, y0, x1, y1 = ext.bounds
    L = min(14.0, 0.24 * min(x1 - x0, y1 - y0))
    morceaux = []
    for sx, sy, cx, cy in ((1, 1, x0, y0), (-1, 1, x1, y0), (1, -1, x0, y1), (-1, -1, x1, y1)):
        for k, l in ((0.0, L), (w + 0.9, 0.62 * L)):          # equerre exterieure + equerre interieure plus courte
            ox, oy = cx + sx * k, cy + sy * k
            morceaux.append(sbox(min(ox, ox + sx * l), min(oy, oy + sy * w), max(ox, ox + sx * l), max(oy, oy + sy * w)))
            morceaux.append(sbox(min(ox, ox + sx * w), min(oy, oy + sy * l), max(ox, ox + sx * w), max(oy, oy + sy * l)))
    return unary_union(morceaux).intersection(ext)


@lru_cache(maxsize=12)
def _champ_motif(nom, taille, rotation, bx, res, centre=None, boite=None):
    """Motif HAUT sur la grille raster du rectangle bx : calcule une fois par reglage de motif. centre (pastille) et
    boite (zone) ne servent qu'aux effets des cartes qui en dependent (ondes, degrades)."""
    x0, y0, x1, y1 = bx
    nx, ny = int((x1 - x0) / res) + 2, int((y1 - y0) / res) + 2
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    if nom in DEC.MOTIFS_NFC:
        return np.asarray(DEC.champ(nom, X, Y, taille, rotation, centre or (0.0, 0.0), boite or bx), dtype=bool)
    from atelier.noyau.motifs import champ
    return champ(nom, X, Y, {"taille": taille, "rotation": rotation}) >= 0.5


def _ouvrir_fermer(m, k):
    """Ouverture puis fermeture (uint8 0 / 255). cv2 a deja leve « Unknown C++ exception » sur ce point (non reproduit :
    appels concurrents de plusieurs fils d'execution, ou tableau vide) : tableau vide rendu tel quel, et en cas d'erreur
    cv2 le meme calcul par scipy (plus lent, meme resultat aux bords pres)."""
    import cv2
    if m.size == 0 or min(m.shape) < 1 or not m.any():
        return m
    try:
        return cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, k), cv2.MORPH_CLOSE, k)
    except Exception:                                   # cv2.error (« Unknown C++ exception »)
        from scipy import ndimage
        st = k.astype(bool)
        b = ndimage.binary_closing(ndimage.binary_opening(m > 0, structure=st), structure=st)
        return (b * 255).astype(np.uint8)


def _motif_net(nom, taille, rotation, bx, rendu, zone, centre=None, boite=None):
    """Matiere du motif dans `zone` (relief : parties hautes ; grave : parties basses), NETTOYEE sur le raster (ouverture
    puis fermeture de 0,4 mm : ce qui reste s'imprime avec une buse de 0,4) -> (polygone, aire avant nettoyage).
    Meme resolution en apercu et a l'export : l'apercu montre ce qui sera imprime."""
    import cv2
    res = max(0.05, min(0.1, taille / 40))
    haut = _champ_motif(nom, taille, rotation, bx, res, centre, boite)
    x0, y0 = bx[0], bx[1]
    ny, nx = haut.shape
    zr = np.zeros((ny, nx), np.uint8)
    px = lambda c: np.round((np.asarray(c)[:, :2] - [x0, y0]) / res).astype(np.int32)
    for p in _geoms(zone):
        cv2.fillPoly(zr, [px(p.exterior.coords)], 255)
        for t in p.interiors:
            cv2.fillPoly(zr, [px(t.coords)], 0)
    m = (((haut if rendu == "relief" else ~haut) & (zr > 0)) * 255).astype(np.uint8)
    brut = float(np.count_nonzero(m)) * res * res
    r = max(1, int(math.ceil(0.2 / res)))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    m = _ouvrir_fermer(np.ascontiguousarray(m), k) & zr
    m = cv2.copyMakeBorder(m, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    cs, hi = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hi is None:
        return Polygon(), brut
    hi = hi[0]
    pts = lambda c: (c[:, 0, :].astype(float) - 1) * res + [x0, y0]
    polys = []
    for i, c in enumerate(cs):
        if hi[i][3] != -1 or len(c) < 3:
            continue
        trous, j = [], hi[i][2]
        while j != -1:
            if len(cs[j]) >= 3:
                trous.append(pts(cs[j]))
            j = hi[j][0]
        p = Polygon(pts(c), trous).buffer(0)
        if p.area >= 0.3:
            polys.append(p)
    if not polys:
        return Polygon(), brut
    g = unary_union(polys).simplify(res * 0.6)
    return _poly(unary_union([x for x in _geoms(g) if x.area >= 0.3])), brut      # la simplification ne cree pas de miette


def _bander(els, q):
    """Elements du dessus qui survolent la bande decorative, decoupes en « dans la bande » / « hors bande » :
    - bande EN RELIEF : un relief est pose SUR la bande ; une gravure la TRAVERSE (texte en negatif ; en couleur 2 elle
      laisse voir le corps) ; un motif « dans la bande » est une texture creusee dans son epaisseur ;
    - bande CREUSEE : un relief est pose au fond (incrustee en couleur 2 : sur l'incrustation) ; une gravure descend
      d'autant (et traverse l'incrustation)."""
    bd = next((e for e in els if e.nom == "bande"), None)
    if bd is None:
        return els
    c = q["couche"]
    hb = max(c, round(bd.h / c) * c) if bd.rendu == "relief" else _sur_couches(bd.h, c, True)
    out = []
    for e in els:
        if e is bd or e.face != "recto" or e.nom == "cadre":
            out.append(e)
            continue
        dans = _propre(e.poly.intersection(bd.poly), 0.15, 0.05)
        if dans.is_empty:
            out.append(e)
            continue
        hors = _propre(e.poly.difference(bd.poly), 0.15, 0.05)
        if not hors.is_empty:
            out.append(Element(e.nom, e.face, hors, e.rendu, e.couleur2, e.h, e.base, e.incruste, e.perce_decor))
        n = Element(e.nom, e.face, dans, e.rendu, e.couleur2, e.h)
        if bd.rendu == "relief":
            if e.rendu == "relief":
                n.base = hb
            elif e.nom == "motif":                          # texture dans l'epaisseur de la bande
                n.base, n.h, n.incruste, n.perce_decor = hb, min(e.h, hb), False, True
            else:                                           # traverse la bande : lettres en negatif
                n.incruste, n.perce_decor = False, True
        else:
            if e.rendu == "relief":
                n.base = 0.0 if bd.couleur2 else -hb
            elif q.get("finition") == "grave":             # carte plate : texte EN RESERVE dans la bande creusee
                bd.poly = _poly(bd.poly.difference(dans.buffer(0.05)))   # (lettres au niveau du dessus, couleur 2)
                continue
            else:
                n.h, n.incruste, n.perce_decor = e.h + hb, False, True
        out.append(n)
    return out


def _sur_couches(d, h, face_haut):
    """Profondeur calee sur la grille des couches : le fond d'une gravure du dessus tombe a e - k.h (e est sur la grille),
    celui d'une gravure du verso sur un point de la grille (0, h0, h0 + h...). Jamais moins d'une couche."""
    if face_haut:
        return max(h, round(d / h) * h)
    h0 = _premiere(h)
    return max(h0, h0 + round((d - h0) / h) * h) if d > h0 else h0


def _appliquer(els, faces, poche, z_poche, q, rem, creux_dessous=None):
    """-> dict reliefs / graves / det / poses (reliefs au fond d une bande creusee, apres les gravures) / coupes_det
    (gravures qui traversent aussi le decor couleur 2). Profondeurs et hauteurs calees sur les couches ; il
    reste toujours au moins EP_MIN de matiere EN COUCHES PLEINES (sous une gravure, au-dessus et sous la pastille, au-dessus
    des creux de patins) ; les gravures ne percent jamais le logement NFC."""
    z_b, z_h = z_poche
    h = q["couche"]
    ep = math.ceil(EP_MIN / h - 1e-6) * h                     # matiere minimale, en couches entieres
    bas = lambda v: math.floor(v / h + 1e-6) * h              # arrondi au multiple de couche inferieur
    autour = poche.buffer(1.0, 16)
    reliefs, graves, det, poses, coupes_det = [], [], [], [], []
    vus = set()
    prof_face = {}
    for el in els:
        if el.rendu == "grave":
            prof_face[el.face] = max(prof_face.get(el.face, 0.0),
                                     _sur_couches(el.h, h, faces[el.face].haut) - el.base)
    for el in els:
        f = faces[el.face]
        if el.rendu == "relief":
            hr = max(h, round(el.h / h) * h)
            z0 = f.z + el.base
            if el.couleur2:
                det.append(_prisme(el.poly, z0, z0 + hr))
            elif el.base < 0:
                poses.append(_prisme(el.poly, z0 - 0.02, z0 + hr))
            else:
                reliefs.append(_prisme(el.poly, z0 - 0.02, z0 + hr))
            continue
        if el.base > 0:                                 # texture creusee dans une bande en relief : ne touche pas la face
            d = min(_sur_couches(el.h, h, True), el.base)
            cut = _prisme(el.poly, f.z + el.base - d, f.z + 5.0)
            graves.append(cut)
            if el.perce_decor:
                coupes_det.append(cut)
            continue
        # gravure : limitee par la face opposee, le logement et les creux de patins
        d0 = _sur_couches(el.h, h, f.haut)
        oppose = prof_face.get("verso" if el.face == "recto" else "recto", 0.0) if len(faces) > 1 else 0.0
        lim = bas(f.e - ep - oppose)
        d = min(d0, max(h, lim))
        if d < d0 - 1e-6 and ("epais", el.face) not in vus:
            vus.add(("epais", el.face))
            rem.append(f"Gravure {el.face} ramenée à {_fr(d)} mm pour garder {_fr(ep)} mm de matière.")
        g = el.poly
        if creux_dessous and f.haut and g.intersects(creux_dessous[0]):     # au-dessus d'un logement de patin
            lim_c = bas(f.e - _haut(creux_dessous[1], h) - ep)
            if lim_c < h:
                g = _poly(g.difference(creux_dessous[0].buffer(0.6, 16)))
                rem.append(f"{_NOMS_EL[el.nom].capitalize()} n'est pas gravé au-dessus des patins (tablette trop fine).")
            elif lim_c < d:
                rem.append(f"Gravure de {_NOMS_EL[el.nom]} ramenée à {_fr(lim_c)} mm au-dessus des patins.")
                d = lim_c
        if g.intersects(autour):            # l'element survole la pastille : UNE profondeur pour tout l'element
            if f.haut:                      # (jamais de marche visible a l'aplomb du logement)
                lim_p, garde, mot = bas((f.z - z_h) - ep), f.z - z_h, "couverture"
            elif q["nfc_mode"] in ("noyee", "double"):
                lim_p, garde, mot = (_sur_couches(z_b - ep, h, False) if z_b - ep >= _premiere(h) - 1e-6 else 0.0), \
                    z_b, "plancher"
            else:                           # logement ouvert dessous : on ne grave pas dans le trou
                lim_p, garde, mot = d, 0.0, ""
                g = _poly(g.difference(autour))
            if lim_p < d - 1e-6:
                if lim_p < h - 1e-6:
                    rem.append(f"Pas assez de matière à l'aplomb de la pastille pour graver {_NOMS_EL[el.nom]} ({el.face}) : "
                               f"choisis le rendu En relief ou déplace l'élément.")
                    continue
                rem.append(f"{_NOMS_EL[el.nom].capitalize()} ({el.face}) survole la pastille : gravure de {_fr(lim_p)} mm "
                           f"au lieu de {_fr(d)} ({mot} de {_fr(garde)} mm).")
                d = lim_p
        if g.is_empty:
            continue
        if f.haut:
            cut = _prisme(g, f.z - d, f.z + 5.0)               # + 5 : coupe aussi un relief de 2 mm qui la chevauche
            graves.append(cut)
            if el.couleur2 and el.incruste:
                det.append(_prisme(g, f.z - d, f.z))
            if el.perce_decor:
                coupes_det.append(cut)
        else:
            graves.append(_prisme(g, -1.0, d))
            if el.couleur2 and el.incruste:
                det.append(_prisme(g, 0.0, d))
    return {"reliefs": reliefs, "graves": graves, "det": det, "poses": poses, "coupes_det": coupes_det}


# ================================================================== les trois objets
def _plan_carte(q, rem):
    fmt = FORMATS[q["format"]]
    W, H = (q["largeur"], q["hauteur"]) if q["format"] == "perso" else (fmt[1], fmt[2])
    if q["format"] != "perso" and (q["orientation"] == "portrait") == (W > H):   # sur mesure : cotes prises telles quelles
        W, H = H, W
    contour = _rect_arrondi(W, H, q["coins"], 24)
    trous, exclu = [], []
    if q["trou"] == "coin":                    # sur la diagonale du coin, a 4,8 mm de l'arrondi (quel que soit son rayon)
        r = min(q["coins"], W / 2 - 0.01, H / 2 - 0.01)
        dc = max(5.5, r * (1 - math.sqrt(0.5)) + 4.8)
        c = (-W / 2 + dc, H / 2 - dc)
        trous.append(Point(c).buffer(2.4, 48))
        exclu.append(Point(c).buffer(5.2, 32))
    elif q["trou"] == "fente":
        L = min(16.0, W * 0.35)
        f = LineString([(-L / 2 + 1.6, H / 2 - 4.6), (L / 2 - 1.6, H / 2 - 4.6)]).buffer(1.6, 16)
        trous.append(f)
        exclu.append(f.buffer(2.6, 16))
    outil = _outil(q, W, H, trous, exclu)
    if outil.get("ajout") is not None:                         # pied a coulisse : bec fixe sous la carte
        contour = _poly(unary_union([contour, outil["ajout"]]))
    grat = None
    if q["grattoir"]:                                          # gratte-givre : bord long biseaute jusqu'a 0,6 mm
        haut = q["outil"] != "regle"
        if not haut and q["outil"] in ("peigne", "jauge", "pied", "denudeur"):
            rem.append("Gratte-givre : les deux bords longs sont pris par l'outil, pas de gratte-givre.")
        else:
            yg = H / 2 if haut else -H / 2
            grat = {"y": yg, "sens": 1 if haut else -1, "largeur": 8.0}
            grat["zone"] = sbox(-W / 2 - 1, yg - 9.5, W / 2 + 1, yg + 1) if haut else sbox(-W / 2 - 1, yg - 1, W / 2 + 1, yg + 9.5)
    ex_outil = unary_union(exclu) if exclu else Polygon()      # trous, dents, graduations : la pastille les evite
    if grat:
        ex_outil = ex_outil.union(grat["zone"])
    ex_recto = [grat["zone"]] if grat else []                 # zones reservees au recto seulement (braille, biseau)
    braille = _bande_braille(q, W, H, ex_recto, rem) if q["braille"] else None   # le braille, lui, peut la survoler
    plein = _poly(contour.difference(unary_union(trous))) if trous else contour
    e, g = _grille(q, q["epaisseur"], rem)
    base, plat = _plaque(plein, e, q["couche"], q["bord"])
    ex = unary_union(exclu) if exclu else Polygon()
    zone_poche = _poly(plat.difference(ex_outil)) if outil.get("garder") else plat
    centre, msg = _caler_poche(q, zone_poche, (q["nfc_x"], q["nfc_y"]), (0.0, 0.0))   # les trous sont deja hors de `plat`
    if msg:
        rem.append(msg.capitalize() + ".")
    info = {"format": FORMATS[q["format"]][0], "largeur_mm": round(W, 2), "hauteur_mm": round(H, 2)}
    if q["outil"] != "aucun":
        info["outil"] = {"type": OUTILS[q["outil"]], **{k: v for k, v in outil.items() if k in ("aimants", "jauge_mm", "regle_cm")}}
    return {"base": base, "contour": plein, "plat": plat, "e": e, "grille": g,
            "pastille": tuple(centre), "exclu": ex, "dims": (W, H), "outil": outil, "braille": braille, "grattoir": grat,
            "exclu_recto": unary_union(ex_recto) if ex_recto else Polygon(), "info": info}


def _bande_braille(q, W, H, exclu, rem):
    """Braille sur toute la largeur, dans sa propre bande (en bas, en haut si l'outil prend le bas) : -> polygone."""
    txt = q["braille_texte"] or q["nom"]
    dispo = W - 2 * max(q["marge"], 3.0)
    g, inconnus = _braille(txt)
    if g is not None and g.bounds[2] - g.bounds[0] > dispo and " " in txt.strip():
        court = txt.strip().split()[0]                 # trop long : le prenom seul (12 a 13 cellules par ligne)
        rem.append(f"Braille : « {txt} » ne tient pas sur une ligne ({len(txt)} cellules), « {court} » seulement.")
        txt = court
        g, inconnus = _braille(txt)
    if inconnus:
        rem.append(f"Braille : caractères non transcrits ({' '.join(sorted(inconnus))}).")
    if g is None or g.bounds[2] - g.bounds[0] > dispo:
        rem.append("Braille trop long pour la carte : mets un texte plus court (champ Braille).")
        return None
    haut = q["outil"] in ("peigne", "jauge")
    m = max(q["marge"], 3.0)
    y = (H / 2 - m - 3.0) if haut else (-H / 2 + m + 3.0)
    exclu.append(sbox(-W / 2, y - 5.5, W / 2, y + 5.5))
    gb = g.bounds
    q["_braille_info"] = {"texte": txt, "cellules": len(txt)}
    return affinity.translate(g, -(gb[0] + gb[2]) / 2, y - (gb[1] + gb[3]) / 2)


def _pied_geo(W, H):
    """Cotes du pied a coulisse (repere de la carte) : regle = bande du bas (b) en queue d'aronde, fente au-dessus,
    bec fixe a gauche (face x_f), curseur de longueur Ls imprime a 10 mm d'ouverture."""
    yE, b, hf, Dj, Ls = -H / 2, 6.0, 4.6, 13.0, 18.0
    x_f = -W / 2 + 8.0
    x_fin = W / 2 - 5.0
    course = int(math.floor(x_fin - Ls - 0.3 - x_f))
    return {"yE": yE, "b": b, "ys0": yE + b, "ys1": yE + b + hf, "Dj": Dj, "Ls": Ls, "x_f": x_f, "x_fin": x_fin,
            "course": course, "zt": 2.0, "dov": 0.7, "g": 0.3, "ouverture": 10.0}


def _pied_3d(P, e):
    """-> (enlevements sur la carte, curseur). Regle : z 0 -> zt, plus etroite en bas (queue d'aronde a 45 deg) ;
    curseur : pont au-dessus de la regle, levres sous la queue d'aronde, jeu 0,3 partout ; vernier 1/10 grave."""
    yE, ys0, ys1, zt, dv, g = P["yE"], P["ys0"], P["ys1"], P["zt"], P["dov"], P["g"]
    x0, x1 = P["x_f"], P["x_fin"]
    L = x1 - x0
    xc = (x0 + x1) / 2
    regle = Polygon([(yE + dv, 0), (ys0 - dv, 0), (ys0, dv), (ys0, zt), (yE, zt), (yE, dv)])
    vide_regle = sbox(yE - 1, 0, ys0, e + 1).difference(regle)            # tout ce qui n'est pas la regle, sous le pont
    enl = [_profil_yz(vide_regle, L).translate((xc, 0, 0)),
           _prisme(sbox(x0, ys0, x1, ys1), -1.0, e + 1.0)]               # la fente du curseur
    xs = x0 + P["ouverture"]
    prof = sbox(yE - 2.2, 0, ys1 - g, e).difference(regle.buffer(g, join_style=2))
    cur = _profil_yz(prof, P["Ls"]).translate((xs + P["Ls"] / 2, 0, 0))
    cur = cur + _prisme(sbox(xs, yE - P["Dj"], xs + 5.0, yE - 2.0), 0.0, e)  # bec mobile
    # vernier au 1/10 : 10 divisions en 9 mm, sur le dessus du curseur, contre la fente
    ver = [sbox(xs + k * 0.9 - 0.17, ys1 - g - (2.4 if k % 5 == 0 else 1.5), xs + k * 0.9 + 0.17, ys1 - g + 0.5)
           for k in range(11)]
    cur = cur - _prisme(unary_union(ver), e - 0.4, e + 1.0)
    return _union(enl), cur


def _mire_essai(W, H):
    """Mire de la carte d'essai (recto) -> {"relief": poly, "graver": poly}.
    Ligne 1-2 : « S06 » en 4 / 4,5 / 5 mm, espacement actuel puis double ; ligne 3 : polices du nom (5,5 et 6 mm) ;
    ligne 4 : traits de 0,4 a 1 mm + picto a angles vifs ; ligne 5 : la meme mesure en GRAVE (finition lisse).
    Chaque bloc porte sa taille : on lit directement la plus petite qui sort propre."""
    global ESPACE_LETTRES
    rel, grv, x0, ys = [], [], -W / 2 + 3.5, [H / 2 - 4.0 - i * 10.0 for i in range(5)]

    def poser(g, x, y_haut, liste):
        b = g.bounds
        liste.append(affinity.translate(g, x - b[0], y_haut - b[3]))
        return x + (b[2] - b[0])

    base = ESPACE_LETTRES
    for ligne, esp in ((0, base), (1, (base[0] * 2, base[1] * 2))):
        ESPACE_LETTRES = esp
        x = x0
        for h in (4.0, 4.5, 5.0):                       # ligne 2 = memes blocs, espacement double
            x = poser(_ligne_brute(f"{_fr(h, None)}S06", "verdana_gras", h), x, ys[ligne], rel) + 3.4
    ESPACE_LETTRES = base
    x = x0
    for pol, h in (("impact", 6.0), ("bebas", 5.5), ("georgia_gras", 6.0), ("segoe_gras", 5.5)):
        x = poser(_ligne_brute("Sas", pol, h), x, ys[2], rel) + 3.0
    x = x0
    for e in (0.4, 0.5, 0.6, 0.8, 1.0):                 # traits verticaux : le plus fin qui sort entier = limite de la buse
        rel.append(sbox(x, ys[3] - 6.0, x + e, ys[3]))
        x += e + 2.4
    x = poser(_ligne_brute("0,4-1", "verdana_gras", 4.0), x + 0.6, ys[3], rel) + 3.0
    from atelier.produits import pictos as PIC
    pic = PIC.picto("casque")
    b = pic.bounds
    k = 7.0 / max(b[2] - b[0], b[3] - b[1])
    poser(_arrondir(_propre(affinity.scale(pic, k, k, origin=(0, 0)), 0.2, 0.08)), x, ys[3] + 0.5, rel)
    x = x0
    for h in (4.0, 4.5, 5.0):
        x = poser(_ligne_brute(f"{_fr(h, None)}S06", "verdana_gras", h), x, ys[4], grv) + 3.4
    return {"relief": unary_union(rel), "graver": unary_union(grv)}


def _ligne_brute(texte, police, h_cap):
    """Comme _ligne, sans cache (la mire fait varier l'espacement des lettres)."""
    return _ligne.__wrapped__(texte, police, h_cap)


def _outil(q, W, H, trous, exclu):
    """Carte-outil : ajoute ses trous (peigne, jauge) et ses zones interdites au decor ; renvoie ce qu'il faut graver
    (regle, chiffres de la jauge) et les logements d'aimants. Toujours hors de la zone de la pastille."""
    o, out = q["outil"], {}
    if o == "peigne":                                  # dents de 1,4 mm, fentes de 1,4 mm, 11 mm de long, bord du bas
        hp, pas, x = 11.0, 2.8, -W / 2 + 6.0
        while x + 1.4 <= W / 2 - 6.0:
            trous.append(sbox(x, -H / 2 - 1.0, x + 1.4, -H / 2 + hp).buffer(0.0))
            x += pas
        exclu.append(sbox(-W / 2, -H / 2 - 1, W / 2, -H / 2 + hp + 2.0))
        out["garder"] = True
    elif o == "jauge":                                 # trous de controle Ø3 a Ø10 (+0,15 : un trou FDM sort plus petit)
        y = -H / 2 + 9.0
        larg = sum(JAUGE) + 4.2 * (len(JAUGE) - 1)
        x = -larg / 2
        num = []
        for dj in JAUGE:
            c = (x + dj / 2, y)
            trous.append(Point(c).buffer(dj / 2 + 0.15, 64))
            t = _ligne(_fr(dj, 0), "verdana_gras", CAP_MIN)
            tb = t.bounds
            num.append(affinity.translate(t, c[0] - (tb[0] + tb[2]) / 2, y + 6.4 - tb[1]))
            x += dj + 4.2
        exclu.append(sbox(-W / 2, -H / 2, W / 2, y + 6.4 + CAP_MIN + 1.6))
        out.update(graver=unary_union(num), jauge_mm=list(JAUGE), garder=True)
    elif o == "regle":                                 # graduations sur le bord du haut : mm, 5 mm, cm + chiffres
        y0 = H / 2 - 0.9
        x0 = -W / 2 + 4.0
        n = int((W - 8.0) // 1)
        traits, num = [], []
        for i in range(n + 1):
            L = 5.0 if i % 10 == 0 else 3.4 if i % 5 == 0 else 2.0
            traits.append(sbox(x0 + i - 0.22, y0 - L, x0 + i + 0.22, y0 + 2.0))
            if i % 10 == 0:
                t = _ligne(str(i // 10), "verdana_gras", CAP_MIN)
                tb = t.bounds
                num.append(affinity.translate(t, x0 + i - (tb[0] + tb[2]) / 2, y0 - 6.0 - CAP_MIN - tb[1]))
        exclu.append(sbox(-W / 2, y0 - 6.0 - CAP_MIN - 1.6, W / 2, H / 2 + 1))
        out.update(graver=unary_union(traits + num), regle_cm=n // 10, garder=True)
    elif o == "pied":                                  # pied a coulisse : voir _pied_3d pour le volume
        P = _pied_geo(W, H)
        g = 0.3
        traits, num = [], []
        for i in range(P["course"] + 1):               # echelle principale (mm) au-dessus de la fente
            L = 3.6 if i % 10 == 0 else 2.6 if i % 5 == 0 else 1.6
            x = P["x_f"] + i
            traits.append(sbox(x - 0.2, P["ys1"] + 0.05, x + 0.2, P["ys1"] + L))
            if i % 10 == 0:
                t = _ligne(str(i // 10), "verdana_gras", CAP_MIN)
                tb = t.bounds
                num.append(affinity.translate(t, x - (tb[0] + tb[2]) / 2, P["ys1"] + 4.4 - tb[1]))
        exclu.append(sbox(-W / 2 - 1, -H / 2 - P["Dj"] - 1, W / 2 + 1, P["ys1"] + 4.4 + CAP_MIN + 4.0))
        bec = _rect_arrondi(P["x_f"] + W / 2 + 4.0, P["Dj"] + 8.0, 3.0)
        bec = affinity.translate(bec, (-W / 2 + P["x_f"]) / 2 - 2.0, -H / 2 - P["Dj"] / 2 + 4.0)
        bec = _poly(bec.intersection(sbox(-W / 2, -H / 2 - P["Dj"], P["x_f"], -H / 2 + 1.0)))
        out.update(graver=unary_union(traits + num), ajout=bec, pied=P, garder=True)
    elif o == "denudeur":                              # trous calibres + tranchant d'une lame de cutter noyee
        yb = -H / 2 + 12.0                             # ligne du tranchant ; la lame (9 mm) est dessous
        xs = W / 2 - 41.0
        trous_f, num = [], []
        for i, (sec, dc, di) in enumerate(FILS):
            x = xs + i * 10.5
            c = (x, yb + dc / 2 + 0.05)                # le tranchant entame l'isolant, pas le cuivre
            trous_f.append(Point(c).buffer(di / 2 + 0.15, 64))
            t = _ligne(_fr(sec, 1).replace(",0", ""), "verdana_gras", CAP_MIN)
            tb = t.bounds
            num.append(affinity.translate(t, x - (tb[0] + tb[2]) / 2, yb + di + 2.2 - tb[1]))
        trous.extend(trous_f)
        lame = sbox(xs - 4.4, yb - 9.2, xs + 3 * 10.5 + 4.4, yb)
        exclu.append(sbox(xs - 7.0, -H / 2 - 1, W / 2 + 1, yb + 4.8 + 2.2 + CAP_MIN + 2.0))
        t = _ligne("mm²", "verdana_gras", CAP_MIN)
        tb = t.bounds
        num.append(affinity.translate(t, xs - 6.5 - tb[2], yb + 4.8 + 2.2 - tb[1]))
        out.update(graver=unary_union(num), lame=lame, lame_long=round(3 * 10.5 + 8.8, 1), garder=True)
    elif o == "essai":                                 # carte d'essai : imprimee comme une carte client, revele les reglages
        out.update(_mire_essai(W, H), garder=True)     # pas de zone interdite : la pastille reste noyee sous la mire
    elif o == "aimant":                                # 4 aimants noyes dans les coins, du cote du verso (contre le frigo)
        r = q["aimant_d"] / 2 + 0.15
        dx, dy = W / 2 - r - 4.5, H / 2 - r - 4.5
        disques = [Point(sx * dx, sy * dy).buffer(r, 48) for sx in (-1, 1) for sy in (-1, 1)]
        exclu.extend(d.buffer(1.0, 16) for d in disques)
        out.update(aimants=len(disques), disques=disques)
    return out


def _plan_porte_cle(q, rem):
    lg, _ = _logo(q) if q["forme"] == "contour_logo" else (None, None)
    forme, msg = _forme_porte_cle(q, lg)
    if msg:
        rem.append(msg.capitalize() + ".")
    centre0 = np.array(polylabel(forme, 0.1).coords[0])
    if q["forme"] == "contour_logo" and lg is not None:        # la silhouette englobe aussi la pastille (paroi + arrondi)
        forme = _poly(unary_union([forme, _poche(q, *centre0).buffer(3.4, 16)]).buffer(2.0, 16).buffer(-2.0, 16))
        if isinstance(forme, MultiPolygon):
            forme = Polygon(forme.convex_hull.exterior)
    e, g = _grille(q, q["epaisseur"], rem)
    forme, trou, exclu, ia = _anneau(forme, q, _chanfrein(e, q["couche"], q["bord"]))
    plein = _poly(forme.difference(trou))
    base, plat = _plaque(plein, e, q["couche"], q["bord"])
    # le trou d'anneau est deja hors du dessus plat : la paroi de 1.2 mm autour de la pastille le respecte aussi
    centre, msg = _caler_poche(q, plat, tuple(centre0 + [q["nfc_x"], q["nfc_y"]]), tuple(centre0))
    if msg:
        rem.append(msg.capitalize() + ".")
    b = plein.bounds
    return {"base": base, "contour": plein, "plat": plat, "e": e, "grille": g,
            "pastille": tuple(centre), "exclu": exclu, "dims": (b[2] - b[0], b[3] - b[1]),
            "centre_logo": (0.0, 0.0) if lg is not None else None,
            "info": {"forme": FORMES[q["forme"]][0], "anneau": ia}}


def _plan_support(q, rem):
    fmt = FORMATS[q["format"]]
    cw, ch = (q["largeur"], q["hauteur"]) if q["format"] == "perso" else (fmt[1], fmt[2])
    cw, ch = (max(cw, ch), min(cw, ch)) if q["orientation"] == "paysage" else (min(cw, ch), max(cw, ch))
    jeu, paroi, fw, bw = 0.6, 3.0, 3.0, 3.0
    Ls = cw + 2 * jeu
    W = Ls + 2 * paroi
    T = q["tablette"]
    a = math.radians(q["angle"])
    ta, ca = math.tan(a), math.cos(a)
    t = q["capacite"] + 1.0
    dy = t / ca
    e, g = _grille(q, q["epaisseur"], rem)
    parts = [_profil_yz(sbox(0.0, 0.0, T + 1.0, e), W)]                 # tablette (dessus a z = e)
    creux = []
    pente = 1.0                                     # fond de fente plus haut devant : le pied des cartes glisse au dossier
    if q["style"] == "bloc":
        zf = 2.4
        ds = min(18.0, max(10.0, 0.28 * ch))
        H = zf + pente + ds * ca
        ys0 = T + fw
        D = ys0 + (H - zf) * ta + dy + bw
        parts.append(_profil_yz(sbox(T, 0.0, D, H), W))
        fente = Polygon([(ys0, zf + pente), (ys0 + dy, zf), (ys0 + dy + (H + 2 - zf) * ta, H + 2),
                         (ys0 + (H + 2 - zf) * ta, H + 2)])
        creux.append(_profil_yz(fente, Ls))
        if q["encoche"]:
            ue = min(26.0, Ls * 0.3)
            zb = max(zf + 3.5, e + 1.0)
            u = unary_union([sbox(-ue / 2, zb + ue / 2, ue / 2, H + 5), Point(0, zb + ue / 2).buffer(ue / 2, 32)])
            creux.append(_profil_xz(u, T - 1.0, ys0 + (H - zf) * ta + 0.4))
        cartes = {"bas": [0.0, ys0 + dy / 2, zf], "angle_deg": q["angle"]}
    else:                                                               # berceau
        # levre assez haute pour qu'une carte seule ne bascule jamais en avant par-dessus (55 mm : ~10 ; 85 : ~15)
        eb, bt = 2.4, 3.0
        hl = float(np.clip(0.16 * ch + 1.0, 9.0, 16.0))
        zf = eb
        ys1 = T + fw + dy
        hb = min(0.55 * ch * ca, 34.0)
        D = ys1 + bt / ca + hb * ta
        parts.append(_profil_yz(sbox(T, 0.0, D, eb), W))
        parts.append(_profil_yz(sbox(T, 0.0, T + fw, zf + hl), W))
        parts.append(_profil_yz(Polygon([(T + fw - 0.5, eb - 0.01), (T + fw - 0.5, eb + pente), (ys1, eb - 0.01)]), Ls))
        dossier = Polygon([(ys1, 0.0), (ys1 + bt / ca, 0.0), (ys1 + bt / ca + hb * ta, hb), (ys1 + hb * ta, hb)])
        parts.append(_profil_yz(dossier, W))
        for s in (-1, 1):                                               # joues : les cartes ne glissent pas de cote
            x = s * (Ls / 2 + paroi / 2)
            parts.append(_profil_yz(sbox(T, 0.0, ys1 + 0.01, zf + 6.0), paroi).translate((x, 0, 0)))
        if q["encoche"]:
            ue = min(26.0, Ls * 0.3)
            zb = zf + 2.0
            u = unary_union([sbox(-ue / 2, zb + ue / 2, ue / 2, zf + hl + 3), Point(0, zb + ue / 2).buffer(ue / 2, 32)])
            creux.append(_profil_xz(u, T - 0.5, T + fw + 0.5))
        cartes = {"bas": [0.0, T + fw + dy / 2, zf], "angle_deg": q["angle"]}
        H = max(zf + hl, hb)
    # stabilite : la pile pleine penche vers l'arriere ; son centre de gravite doit rester au-dessus de la semelle
    y_pile = cartes["bas"][1] + math.sin(a) * ch / 2
    if y_pile > D - 3.0:
        talon = y_pile + 8.0
        parts.append(_profil_yz(sbox(D - 1.0, 0.0, talon, 2.4), W))
        rem.append(f"Talon arrière de {_fr(talon - D, 0)} mm ajouté : la pile pleine ferait basculer le support.")
        D = talon
    contour = affinity.translate(_rect_arrondi(W, D, 6.0, 24), 0.0, D / 2)
    sol = _union(parts) ^ _prisme(contour, -1.0, 200.0)
    plat = _poly(contour.intersection(sbox(-W / 2, 0.0, W / 2, T)).buffer(-0.01))
    centre, msg = _caler_poche(q, plat, (q["nfc_x"], T / 2 + q["nfc_y"]), (0.0, T / 2))
    if msg:
        rem.append(msg.capitalize() + ".")
    patins = []
    if q["patins"]:                         # 4 appuis aux coins ; un patin qui croiserait la pastille est DEPLACE
        garde = _poche(q, *centre).buffer(1.5, 16)
        dedans = contour.buffer(-1.0, 16)
        for sx in (-1, 1):
            for avant in (True, False):
                xs = [W / 2 - 9.0, W / 2 - 7.0, W / 2 - 5.5]
                ys = [9.0, 7.0, 5.5, 13.0, 17.0, 21.0] if avant else [D - 9.0, D - 7.0, D - 5.5, D - 13.0, D - 17.0]
                for x, y in sorted(((x, y) for x in xs for y in ys),
                                   key=lambda c: abs(c[0] - xs[0]) + abs(c[1] - (9.0 if avant else D - 9.0))):
                    disque = Point(sx * x, y).buffer(4.5, 32)
                    if disque.within(dedans) and not disque.intersects(garde):
                        patins.append(disque)
                        break
                else:
                    rem.append("Un patin croisait le logement de la pastille et n'a pas pu être déplacé : retiré.")
        zp = _haut(1.0, q["couche"])                               # logement de patin de ~1 mm, cale sur les couches
        creux += [_prisme(p_, -1.0, zp) for p_ in patins]
    if creux:
        sol = sol - _union(creux)
    if q["angle"] > 0 and q["style"] == "bloc":
        rem.append(f"Fente inclinée de {_fr(q['angle'], None)}° : imprimable sans support (moins de 45°).")
    n = int(q["capacite"] / CARTON + 1e-6)
    return {"base": sol, "contour": contour, "plat": plat, "e": e, "grille": g,
            "pastille": tuple(centre), "exclu": Polygon(), "dims": (W, D),
            "creux_dessous": (unary_union(patins), _haut(1.0, q["couche"])) if patins else None,
            "info": {"style": STYLES[q["style"]], "patins": len(patins),
                     "cartes": {"format_mm": [round(cw, 1), round(ch, 1)], "capacite": n,
                                "pile_mm": round(q["capacite"], 1), **cartes},
                     "hauteur_mm": round(H, 1)}}


def _etoile(r, n=5, creux=0.45):
    """Etoile a n branches de rayon r (pointe en haut), angles arrondis pour la buse."""
    pts = [((r if k % 2 == 0 else r * creux) * math.sin(math.pi * k / n),
            (r if k % 2 == 0 else r * creux) * math.cos(math.pi * k / n)) for k in range(2 * n)]
    return Polygon(pts).buffer(-0.3, 8).buffer(0.3, 8)


def _etoiles(largeur, r_max=6.0):
    """Rangee de 5 etoiles en relief, centree sur (0, 0) : jamais plus petites que 9 mm de haut."""
    r = float(np.clip(largeur / 12.5, 4.8, r_max))
    pas = 2.3 * r
    g = unary_union([affinity.translate(_etoile(r), (k - 2) * pas, 0.0) for k in range(5)])
    return _centrer(g)


def _socle(q, W, H, e):
    """Socle du presentoir : bloc a fente inclinee (la plaque s'y glisse, penchee de SOCLE_ANGLE vers l'arriere),
    imprime a plat a cote de la plaque, sans support. Profondeur allongee jusqu'a ce que l'ensemble plaque + socle
    resiste a BASCULE_MIN degres d'inclinaison vers l'avant ET vers l'arriere (centre de gravite au-dessus de la semelle).
    Repere local : avant du socle en y = 0, semelle en z = 0. -> (solide, bilan)."""
    jeu, paroi, fw = 0.35, 4.0, 4.0
    a = math.radians(SOCLE_ANGLE)
    ta, ca, sa = math.tan(a), math.cos(a), math.sin(a)
    t = e + 2 * jeu                                     # fente un peu plus large que la plaque (bords chanfreines)
    dy = t / ca
    zf = 3.0                                            # fond de fente
    Hs = zf + SOCLE_CACHE * ca                          # la fente cache SOCLE_CACHE mm de plaque
    Ls = W + 2 * jeu + 0.6
    Ws = Ls + 2 * paroi
    ys0 = fw
    y_haut_fente = ys0 + dy + (Hs - zf) * ta            # arriere de la fente au ras du dessus
    fente = Polygon([(ys0, zf), (ys0 + dy, zf), (ys0 + dy + (Hs + 2 - zf) * ta, Hs + 2), (ys0 + (Hs + 2 - zf) * ta, Hs + 2)])
    # plaque : centre de gravite a mi-hauteur le long de la pente, depuis le milieu du fond de fente
    yp = ys0 + dy / 2 + sa * (H / 2)
    zp = zf + ca * (H / 2)
    mp = e * W * H                                      # masses ~ volumes (meme matiere, plein)
    queue_h = 6.0                                       # arriere du socle plus bas : moins de matiere, meme semelle
    D = y_haut_fente + paroi
    while True:
        prof = Polygon([(0, 0), (D, 0), (D, queue_h), (y_haut_fente + paroi, queue_h), (y_haut_fente + paroi, Hs),
                        (0, Hs)]) if D > y_haut_fente + paroi + 1 else sbox(0, 0, D, Hs)
        sec = prof.difference(fente)
        ms_ = sec.area * Ls + prof.area * 2 * paroi
        c = sec.centroid
        Y = (mp * yp + ms_ * c.x) / (mp + ms_)
        Z = (mp * zp + ms_ * c.y) / (mp + ms_)
        arr = math.degrees(math.atan2(D - Y, Z))
        av = math.degrees(math.atan2(Y, Z))
        if arr >= BASCULE_MIN or D > 160:
            break
        D += 1.0
    sol = _profil_yz(prof, Ws) - _profil_yz(fente, Ls)
    sol = sol - _profil_yz(sbox(-1, -1, D + 1, PIED), Ws + 2) + _profil_yz(sbox(PIED, 0, D - PIED, PIED), Ws - 2 * PIED)
    info = {"largeur_mm": round(Ws, 1), "profondeur_mm": round(D, 1), "hauteur_mm": round(Hs, 1),
            "fente_mm": round(t, 2), "angle_deg": SOCLE_ANGLE, "plaque_cachee_mm": SOCLE_CACHE,
            "bascule_avant_deg": round(av, 1), "bascule_arriere_deg": round(arr, 1),
            "volume_mm3": round(ms_, 0)}
    return sol, info


def _plan_presentoir(q, rem):
    lib, W, H = PLAQUES[q["plaque"]]
    contour = _rect_arrondi(W, H, q["coins"], 24)
    e, g = _grille(q, q["epaisseur"], rem)
    base, plat = _plaque(contour, e, q["couche"], q["bord"])
    cache = sbox(-W / 2 - 1, -H / 2 - 1, W / 2 + 1, -H / 2 + SOCLE_CACHE + 1.0)   # bande glissee dans le socle
    m = q["marge"]
    yb = -H / 2 + SOCLE_CACHE + 1.0 + m                 # bas de la zone decoree
    a_qr = q["qr"] and bool(q["lien"])
    # la pastille sous l'icone ; bloc icone + phrase en bas a gauche (QR a droite) ou centre (sans QR)
    s = max(ICONE_MIN, q["icone_taille"])
    xg = plat.bounds[0] + m                             # bord gauche de la zone decoree
    if q["icone"] != "aucune":
        gi, _ = _icone({**q, "icone": "recto"})         # bloc icone + phrase : il tient en entier dans la zone
        bi = gi.bounds
        cible = (xg - bi[0] + 0.6 if a_qr else 0.0, yb - bi[1] + 0.6)
    else:
        cible = (xg + 16.0 if a_qr else 0.0, yb + 16.0)
    cible = (cible[0] + q["nfc_x"], cible[1] + q["nfc_y"])
    zone = _poly(plat.difference(cache))
    centre, msg = _caler_poche(q, zone, cible, (0.0, 0.0))
    if msg:
        rem.append(msg.capitalize() + ".")
    socle, si = _socle(q, W, H, e)
    if si["bascule_arriere_deg"] < BASCULE_MIN or si["bascule_avant_deg"] < BASCULE_MIN:
        rem.append(f"Stabilité limite : il suffit d'incliner le présentoir de {_fr(min(si['bascule_avant_deg'], si['bascule_arriere_deg']), 0)}° pour le renverser.")
    ecart = 6.0
    socle = socle.translate((0.0, -H / 2 - ecart - si["profondeur_mm"], 0.0))
    info = {"plaque": lib, "variante": VARIANTES[q["variante"]][0], "largeur_mm": W, "hauteur_mm": H, "socle": si,
            "debout_mm": [round(si["largeur_mm"], 1), round(si["profondeur_mm"], 1),
                          round(3.0 + H * math.cos(math.radians(SOCLE_ANGLE)), 1)]}
    return {"base": base, "contour": contour, "plat": plat, "e": e, "grille": g, "pastille": tuple(centre),
            "exclu": cache, "dims": (W, H), "socle": socle, "zone_bas": yb, "info": info}


def _plan_souvenir(q, rem):
    """Plaque a la forme du modele (disque et lecteur, arche, nuage, timbre) ; trou de ruban pour le nuage."""
    m = SOUV.MODELES[q["souvenir"]]
    contour, t = SOUV.contour(q["souvenir"]), SOUV.trou(q["souvenir"])
    exclu = Polygon()
    if t:
        contour = _poly(contour.difference(Point(t[0], t[1]).buffer(t[2], 48)))
        exclu = Point(t[0], t[1]).buffer(t[2] + 2.0, 32)
    e, g = _grille(q, q["epaisseur"], rem)
    base, plat = _plaque(contour, e, q["couche"], q["bord"])
    centre, msg = _caler_poche(q, _poly(plat.difference(exclu)), (q["nfc_x"], q["nfc_y"]), (0.0, 0.0))
    if msg:
        rem.append(msg.capitalize() + ".")
    b = contour.bounds
    return {"base": base, "contour": contour, "plat": plat, "e": e, "grille": g, "pastille": tuple(centre), "exclu": exclu,
            "dims": (b[2] - b[0], b[3] - b[1]),
            "info": {"souvenir": m["nom"], "largeur_mm": round(b[2] - b[0], 2), "hauteur_mm": round(b[3] - b[1], 2)}}


def _decor_souvenir(q, els, pl, info, rem):
    """Recto de la carte souvenir : dessin du modele et lignes du client, en relief dans la couleur 2."""
    dessin, texte, lignes, remarques = SOUV.recto(q["souvenir"], q, _ligne, _propre, POLICE_MIN)
    for x in lignes:                                   # caracteres incomplets : meme avertissement que les autres objets
        if _PERTE.get((x["texte"], x["police"], x["capitales_mm"]), 0.0) > 0.06:
            rem.append(f"Ligne « {x['texte']} » : des traits de la police sont trop fins pour la buse, certains "
                       "caractères seront incomplets (prends une police plus grasse ou agrandis le texte).")
    rem += remarques
    dedans = pl["plat"].difference(pl["exclu"]).buffer(-0.4)
    if not dedans.contains(unary_union([dessin, texte])):
        rem.append("Le texte : trop grand pour tenir (il sort de la forme) : raccourcis-le.")
    info["texte"] = lignes
    for nom, g in (("dessin", dessin), ("texte", texte)):
        if not g.is_empty:
            els.append(Element(nom, "recto", g, "relief", False, q["relief"]))


def _empiler_presentoir(q, els, pl, rem):
    """Presentoir : logo, nom + phrase, etoiles empiles depuis le haut, centres ; l'icone et le QR restent en bas."""
    plat = pl["plat"]
    x0, y0, x1, y1 = _poly(plat.buffer(-q["marge"], 16)).bounds
    det = q["couleurs"] == "details"
    pile = [x for x in els if x.face == "recto" and x.nom in ("logo", "texte")]
    pile.sort(key=lambda x: 0 if x.nom == "logo" else 1)
    if q["etoiles"]:
        st = _etoiles(x1 - x0, 6.0 if q["plaque"] == "a6" else 5.0)
        pile.append(Element("etoiles", "recto", st, "relief" if q["finition"] != "grave" else "grave", det,
                            q["relief"] if q["finition"] != "grave" else q["gravure"]))
        els.append(pile[-1])
    bas = [x for x in els if x.face == "recto" and x.nom in ("icone", "qr")]
    haut_bas = max([x.poly.bounds[3] + (4 * (pl.get("_module_qr") or 0) if x.nom == "qr" else 0.0) for x in bas],
                   default=pl["zone_bas"])
    ecart = 4.0
    if pile:                                    # l'espace libre se repartit entre les elements (jamais moins de 4 mm)
        libre = (y1 - haut_bas - 2.0) - sum(x.poly.bounds[3] - x.poly.bounds[1] for x in pile) - ecart * (len(pile) - 1)
        ecart += max(0.0, min(libre / (len(pile) + 1), 8.0))
    y = y1
    for x in pile:
        b = x.poly.bounds
        x.poly = affinity.translate(x.poly, -(b[0] + b[2]) / 2, y - b[3])
        y = x.poly.bounds[1] - ecart
    if bas:
        if y + ecart < haut_bas + 2.0:              # 2 mm de jour entre le haut et le bas du decor
            rem.append("Le haut du présentoir (logo, nom, étoiles) touche l'icône ou le QR : réduis le logo, "
                       "enlève une ligne ou prends la plaque A6.")
    if pile and pile[-1].poly.bounds[1] < pl["zone_bas"]:
        rem.append("Le décor descend dans la partie cachée par le socle : réduis le logo ou le texte.")
    return els


# ================================================================== assemblage
def _faces(q, pl):
    m = q["marge"]
    plat, e = pl["plat"], pl["e"]
    if q["objet"] == "support":
        zone = _poly(plat.buffer(-m, 16))
        if zone.is_empty:
            raise ValueError("tablette trop petite pour sa marge de décor : agrandis la tablette ou réduis la marge")
        return {"recto": Face("recto", zone, plat, e, True, False, e)}
    ex = pl["exclu"].buffer(0.4) if not pl["exclu"].is_empty else Polygon()
    reserve = {"aucun": 0.0, "double": 1.6 * q["cadre_largeur"] + 3.4}.get(q["cadre"], q["cadre_largeur"] + 1.6)
    zr = _poly(plat.buffer(-max(m, reserve), 16).difference(ex))
    if not pl.get("exclu_recto", Polygon()).is_empty:          # bande du braille : recto seulement
        zr = _poly(zr.difference(pl["exclu_recto"]))
    fond = _poly(pl["contour"].buffer(-PIED, 16))
    zv = _poly(fond.buffer(-m, 16).difference(ex))
    if q["nfc_mode"] == "dessous":
        zv = _poly(zv.difference(pl["poche"].buffer(0.8, 16)))
    if zr.is_empty or zv.is_empty:
        raise ValueError("objet trop petit pour sa marge de décor : réduis la marge ou agrandis l'objet")
    return {"recto": Face("recto", zr, plat, e, True, False, e),
            "verso": Face("verso", _miroir(zv), _miroir(fond), 0.0, False, True, e)}


def _led_gene(els, fen, rem):
    """Ondes de la puce lumineuse a travers un texte, un logo... : remarque."""
    touche = sorted({_NOMS_EL.get(x.nom, x.nom) for x in els if x.face == "recto" and x.nom != "motif"
                     and x.poly.intersects(fen.buffer(0.8))})
    if touche:
        rem.append(f"La fenêtre lumineuse traverse {', '.join(touche)} : déplace la pastille (Position X / Y) vers "
                   "une zone libre du recto.")


def controler(q) -> dict:
    """Mise en page seulement (aucun solide) : memes remarques et memes refus que construire(), bien plus vite. Sert aux essais de
    mise en page de la boutique (atelier/boutique/shw3d.py). Le motif de fond est ignore : il se decoupe autour du reste."""
    q = reglages({**q, "motif": "aucun"})
    cle = _cle(q)
    if cle not in _PLATS:
        if len(_PLATS) > 400:
            _PLATS.clear()
        _PLATS[cle] = construire(q, plat=True)
    return copy.deepcopy(_PLATS[cle])


_PLATS: dict = {}


def construire(q, plat=False):
    """-> (corps, details, bilan). Manifolds dans le repere final (pose sur z = 0, centre en X / Y)."""
    rem = []
    pl = {"carte": _plan_carte, "porte_cle": _plan_porte_cle, "support": _plan_support,
          "presentoir": _plan_presentoir, "souvenir": _plan_souvenir}[q["objet"]](q, rem)
    poche = _poche(q, *pl["pastille"])
    pl["poche"] = poche
    faces = _faces(q, pl)
    els, info = _elements(q, faces, pl["pastille"], pl["exclu"], rem, pl.get("centre_logo"))
    if q["objet"] == "souvenir":
        _decor_souvenir(q, els, pl, info, rem)
    if q["objet"] == "presentoir":
        pl["_module_qr"] = (info.get("qr") or {}).get("module_mm")
        els = _empiler_presentoir(q, els, pl, rem)
        if q["etoiles"]:
            info["etoiles"] = {"nombre": 5, "hauteur_mm": round(next(x for x in els if x.nom == "etoiles").poly.bounds[3]
                                                                 - next(x for x in els if x.nom == "etoiles").poly.bounds[1], 1)}
    ot = pl.get("outil") or {}
    if ot.get("relief") is not None and not ot["relief"].is_empty:        # carte d'essai : la mire en relief
        g = _propre(ot["relief"].intersection(pl["plat"]), 0.1, 0.05)
        grave = q.get("finition") == "grave"          # carte lisse : la mire est gravee comme tout le reste
        els.append(Element("outil", "recto", g, "grave" if grave else "relief", q["couleurs"] == "details",
                           max(q["gravure"], 0.6) if grave else max(q["relief"], 0.4)))
    if ot.get("graver") is not None and not ot["graver"].is_empty:
        g = _propre(ot["graver"].intersection(pl["plat"]), 0.1, 0.05)
        els.append(Element("outil", "recto", g, "grave", q["couleurs"] == "details", max(q["gravure"], 0.6)))
    if pl.get("braille") is not None:                 # braille : relief tactile de 0,6 mm, jamais reduit ni grave
        els.append(Element("braille", "recto", pl["braille"], "relief", q["couleurs"] == "details", 0.6))
        info["braille"] = q.get("_braille_info")
    els = _bander(els, q)
    z_b, z_h = _hauteurs_poche(q, pl, els)
    pl["z_poche"], pl["couv"], pl["plancher"] = (z_b, z_h), pl["e"] - z_h, z_b
    sans = q["nfc_mode"] == "sans"
    if plat:
        if q["lumiere"] != "aucune":
            _led_gene(els, _fenetre_led(q, pl["pastille"]), rem)
        rem = list(dict.fromkeys(rem))
        return {**info, "remarques": rem, "bloquants": bloquants(rem)}
    ap = _appliquer(els, faces, Polygon() if sans else poche, pl["z_poche"], q, rem, pl.get("creux_dessous"))
    reliefs, graves, det = ap["reliefs"], ap["graves"], ap["det"]
    vide = mf.Manifold() if sans else _prisme(poche, z_b if q["nfc_mode"] in ("noyee", "double") else -1.0, z_h)
    if q["lumiere"] != "aucune":                       # LED NFC : la lumiere sort par des ondes amincies ou ajourees
        fen = _fenetre_led(q, pl["pastille"])
        z0 = z_h if q["lumiere"] == "ajouree" else min(pl["e"] - q["couche"], z_h + 2 * q["couche"])   # peau : 2 couches
        vide = vide + _prisme(fen, z0, pl["e"] + 5.0)
        pl["fenetre_led"] = {"type": LUMIERES[q["lumiere"]], "peau_mm": round(max(0.0, z0 - z_h), 2)}
        _led_gene(els, fen, rem)
    if ot.get("lame") is not None:                   # lame de cutter a plat, a mi-epaisseur, tranchant dans les trous
        h = q["couche"]
        zl0 = _haut(max(0.8, (pl["e"] - 0.6) / 2), h)
        zl1 = _haut(zl0 + 0.45, h)
        vide = vide + _prisme(ot["lame"], zl0, zl1)
        pl["lame_z"] = (zl0, zl1)
    if ot.get("disques"):                             # logements d'aimants fermes, cales sur les couches, pres du verso
        h = q["couche"]
        za = _haut(max(EP_MIN, 2 * h), h)
        zb = _haut(za + q["aimant_e"] + 0.1, h)
        if zb > pl["e"] - EP_MIN + 1e-6:
            raise ValueError(f"carte trop fine pour des aimants de {_fr(q['aimant_e'], None)} mm : "
                             f"épaisseur mini {_fr(zb + EP_MIN, None)} mm")
        vide = vide + _prisme(unary_union(ot["disques"]), za, zb)
        pl["aimants_z"] = (za, zb)
        d_nfc = min(Point(pl["pastille"]).distance(dq) for dq in ot["disques"]) - q["nfc_taille"] / 2
        if d_nfc < 12.0:
            rem.append(f"Aimants à {_fr(d_nfc, 0)} mm de la pastille : le métal réduit la portée NFC (12 mm conseillés).")
    # nettoyage AVANT de creuser le logement : une cavite fermee (pastille noyee) est une coque de volume negatif que
    # decompose / compose de _propre3d perdraient -> le logement disparaitrait du maillage exporte
    corps = _union([pl["base"], *reliefs]) - _union(graves)
    if pl.get("grattoir"):                             # gratte-givre : biseau du dessus, tranchant de 0,6 mm au bord
        G = pl["grattoir"]
        y, sg, L = G["y"], G["sens"], G["largeur"]
        tri = Polygon([(y - sg * L, pl["e"] + 0.01), (y + sg * 2.0, pl["e"] + 0.01), (y + sg * 2.0, 0.6), (y, 0.6)])
        corps = corps - _profil_yz(_poly(tri), 400.0)
        rem.append("Gratte-givre : le bord biseauté est fin (0,6 mm) ; imprime en PETG ou PLA+ pour qu'il ne casse pas au froid.")
    if (pl.get("outil") or {}).get("pied"):            # pied a coulisse : regle + fente, curseur imprime en place
        enl, curseur = _pied_3d(pl["outil"]["pied"], pl["e"])
        corps = (corps - enl) + curseur
        rem.append("Pied à coulisse : imprime en Fine ou Vitrine (vernier au 1/10) ; au 1er usage, fais coulisser le "
                   "curseur d'un bout à l'autre pour le libérer.")
    if ap["poses"]:                                     # reliefs au fond d'une bande creusee : apres les gravures
        corps = corps + _union(ap["poses"])
    corps = _propre3d(corps) - vide
    if pl.get("socle") is not None:                    # presentoir : le socle s'imprime a cote de la plaque
        corps = corps + pl["socle"]
    details = _union(det)
    if ap["coupes_det"] and not details.is_empty():     # texte en negatif a travers une bande en couleur 2
        details = details - _union(ap["coupes_det"])
    details = _propre3d(details)
    if not details.is_empty():
        details = details - vide
    if corps.status() != mf.Error.NoError or corps.is_empty():
        raise ValueError("géométrie vide : vérifie les réglages")
    bb = _boite(corps, details)
    d = (-(bb[0] + bb[3]) / 2, -(bb[1] + bb[4]) / 2, -bb[2])
    corps, details = corps.translate(d), (details.translate(d) if not details.is_empty() else details)
    bilan = _bilan(q, pl, info, els, rem, corps, details, d)
    return corps, details, bilan


def _boite(corps, details):
    bb = corps.bounding_box()
    if not details.is_empty():
        bd = details.bounding_box()
        bb = (min(bb[0], bd[0]), min(bb[1], bd[1]), min(bb[2], bd[2]), max(bb[3], bd[3]), max(bb[4], bd[4]), max(bb[5], bd[5]))
    return bb


def _propre3d(s):
    """Allege (2 microns) puis retire les eclats de volume nul ; l'eventuelle cavite du logement noye reste."""
    if s.is_empty():
        return s
    s = _a_plat(s.as_original().simplify(0.002))
    ps = s.decompose()
    if len(ps) <= 1:
        return s
    gros = [x for x in ps if abs(x.volume()) > 0.02]
    return mf.Manifold.compose(gros) if gros else mf.Manifold()


def _bilan(q, pl, info, els, rem, corps, details, d):
    bb = _boite(corps, details)
    dims = [round(bb[3] - bb[0], 1), round(bb[4] - bb[1], 1), round(bb[5] - bb[2], 2)]
    z_b, z_h = pl["z_poche"]
    h = q["couche"]
    cx, cy = float(pl["pastille"][0] + d[0]), float(pl["pastille"][1] + d[1])
    j = q["nfc_jeu"]
    noyee = q["nfc_mode"] in ("noyee", "double")
    double = q["nfc_mode"] == "double"
    from atelier.impression.pauses import couche_de
    k_pause = couche_de(z_h, _premiere(h), h)[0]
    tag = (f"Ø{_fr(q['nfc_taille'], None)}" if q["nfc_forme"] == "rond" else f"{_fr(q['nfc_taille'], None)} × {_fr(q['nfc_taille'], None)}") \
        + f" × {_fr(q['nfc_epaisseur'], None)} mm"
    nfc = {"forme": q["nfc_forme"], "taille_mm": q["nfc_taille"], "epaisseur_mm": q["nfc_epaisseur"], "mode": q["nfc_mode"],
           "logement_mm": [round(q["nfc_taille"] + 2 * j, 2), round(z_h - z_b, 2)], "z_bas": round(z_b, 3),
           "z_haut": round(z_h, 3), "couverture_mm": round(pl["couv"], 2), "plancher_mm": round(pl["plancher"], 2),
           "centre": [round(cx, 2), round(cy, 2), round((z_b + z_h) / 2 + d[2], 3)], "pastille": tag}
    sans = q["nfc_mode"] == "sans"
    if noyee:
        nfc["pause_z"] = round(z_h, 3)
        nfc["couche_pause"] = k_pause
    lien = q["lien"] or "ton lien"
    if double:
        dc = _decoupe(q)
        nfc["double"] = {"pile_mm": round(_pile(q), 2), "decoupe_mm": round(dc, 1), "lien_recto": q["lien"],
                         "lien_verso": q["lien_verso"]}
        etapes = [f"Programme les 2 pastilles AVANT d'imprimer (NFC Tools > Écrire > URL) : pastille RECTO = {lien} ; "
                  f"pastille VERSO = {q['lien_verso'] or 'le 2e lien'}. Marque-les au feutre (R / V) et teste-les.",
                  f"Découpe au cutter, avec le gabarit imprimé (bouton « Gabarit de découpe »), 1 disque d'alu de canette "
                  f"et 2 de feuille ferrite (ou prends 2 pastilles « anti-métal », qui ont déjà la ferrite) : "
                  f"{'Ø' if q['nfc_forme'] == 'rond' else 'côté '}{_fr(dc, 1)} mm. Aplatis bien l'alu."]
    else:
        etapes = [f"Programme la pastille AVANT de l'imprimer : appli NFC Tools > Écrire > Ajouter un enregistrement > "
                  f"URL : {lien}. Teste-la avec ton téléphone."]
    if noyee:
        etapes += [f"Imprime depuis 3DLAB (« Envoyer en impression » ou clic droit > Imprimer…) : la PAUSE est ajoutée "
                   f"toute seule à z = {_fr(z_h)} mm, avant la couche n°{k_pause} (couches de {_fr(h, None)} mm). "
                   f"Si tu tranches ailleurs : Bambu / Orca, clic droit sur la couche {k_pause} > Ajouter une pause ; "
                   f"Cura, Post-traitement > Pause à la hauteur {_fr(z_h)} mm.",
                   (f"À la pause, empile À PLAT dans le logement, dans cet ordre : pastille VERSO, ferrite, alu, "
                    f"ferrite, pastille RECTO ({_fr(_pile(q))} mm en tout), puis reprends : {_fr(pl['couv'])} mm de "
                    "plastique la recouvrent. Teste chaque face : chacune ne doit ouvrir QUE son lien."
                    if double else
                    f"À la pause, pose la pastille bien à plat au fond du logement (sans colle), puis reprends : "
                    f"{_fr(pl['couv'])} mm de plastique la recouvrent.")]
    else:
        etapes += [f"Imprime sans pause : le logement est ouvert sous l'objet (profondeur {_fr(z_h)} mm). "
                   "Active les ponts (bridging) : le plafond du logement est imprimé dans le vide.",
                   "Colle la pastille autocollante au fond du logement, face imprimée vers l'objet."]
    if sans:
        etapes = ["Imprime sans pause de puce : la carte est pleine, le QR code fait le lien."]
    else:
        etapes.append("Aucun métal à moins de 3 cm de la pastille (aimant, clé, plaque) : il bloque la lecture.")
    ip = _indices(q, pl, els, details)
    if q.get("face_plateau"):
        ip = _retourner_indices(q, pl, ip, rem)
    quinc = [] if sans else [f"Pastille NFC NTAG215 {tag}" + (" autocollante" if not noyee else "")]
    if q.get("outil") == "denudeur":
        quinc.append("Lame de cutter 9 mm (6 segments) pour le dénudeur")
        etapes.append("Dénudeur : passe le fil dans le trou de sa section, tourne la carte 2 tours autour du fil, puis "
                      "tire la gaine. Le tranchant n'est accessible que dans les trous.")
    if q.get("outil") == "aimant":
        quinc.append(f"{(pl.get('outil') or {}).get('aimants', 4)} aimants néodyme Ø{_fr(q['aimant_d'], None)} × "
                     f"{_fr(q['aimant_e'], None)} mm")
    if double:
        quinc = [f"2 pastilles NFC NTAG215 {tag} (ou 2 « anti-métal », ferrite intégrée)",
                 "Feuille ferrite NFC 0,1-0,2 mm (2 disques) + alu de canette aplati (1 disque)"]
    if q["objet"] == "porte_cle":
        quinc.append("Anneau brisé Ø25 mm (+ chaînette si besoin)")
    if q["objet"] == "presentoir":
        si = pl["info"]["socle"]
        etapes.append(f"Glisse la plaque dans la fente du socle, décor vers l'avant : elle se penche de "
                      f"{_fr(SOCLE_ANGLE, None)}° et reste stable (il faut incliner l'ensemble de "
                      f"{_fr(min(si['bascule_avant_deg'], si['bascule_arriere_deg']), 0)}° pour le renverser).")
        quinc.append("4 patins silicone adhésifs Ø8 mm sous le socle (conseillés sur un comptoir lisse)")
    if q["objet"] == "support" and pl["info"].get("patins"):
        quinc.append(f"{pl['info']['patins']} patins silicone adhésifs Ø8 × 2 mm")
    if len(q["lien"]) > LIEN_MAX["NTAG213"] and not sans:
        rem.append(f"Lien de {len(q['lien'])} caractères : trop long pour une NTAG213 (~{LIEN_MAX['NTAG213']}), "
                   "prends une NTAG215 ou NTAG216.")
    if not noyee and not sans and q["nfc_taille"] + 2 * j > 30:
        rem.append(f"Logement par dessous : son plafond est un pont de {_fr(q['nfc_taille'] + 2 * j, 1)} mm imprimé "
                   "dans le vide ; active les ponts du trancheur (ou choisis la pastille noyée).")
    if q["objet"] == "carte" and q["trou"] == "fente":
        quinc.append("Clip de badge ou cordon tour de cou")
    out = {"objet": q["objet"], "nom": OBJETS[q["objet"]], "dimensions_mm": dims,
           "tient_sur_plateau": dims[0] <= PLATEAU[0] and dims[1] <= PLATEAU[1],
           "volume_mm3": round(corps.volume() + (0 if details.is_empty() else details.volume()), 1),
           "pieces": (2 if q["objet"] == "presentoir" else 1) + (0 if details.is_empty() else 1), "nfc": nfc, "etapes": etapes, "quincaillerie": quinc,
           "remarques": list(dict.fromkeys(rem)), "impression": ip, "reglages": {k: v for k, v in q.items() if k != "apercu"},
           **pl["info"], **info, **({"lumiere": pl["fenetre_led"]} if pl.get("fenetre_led") else {})}
    if q["objet"] == "support":
        c = out["cartes"]
        c["bas"] = [round(c["bas"][0] + d[0], 2), round(c["bas"][1] + d[1], 2), round(c["bas"][2] + d[2], 2)]
    if out.get("anneau"):                                 # repere final (piece recentree), comme la pastille
        out["anneau"] = {**out["anneau"], "centre": [round(out["anneau"]["centre"][0] + d[0], 2),
                                                     round(out["anneau"]["centre"][1] + d[1], 2)]}
    if q.get("_qr_semelle") and q["couleurs"] == "hauteur":     # photos : 3 tranches de couleur (decor, corps, decor)
        zs = [p_["z_mm"] for p_ in ip.get("pauses") or [] if p_.get("type") == "couleur"]
        out["tranches_couleur"] = {"z": [round(z + d[2], 3) for z in zs], "roles": ["decor", "corps", "decor"]}
    out["remarques"] = list(dict.fromkeys(rem))
    out["bloquants"] = bloquants(out["remarques"])
    return out


BLOQUANTS = ("Le texte : trop grand pour tenir", "Le texte touche", "Le haut du présentoir", "Le décor descend",
             "Le qr code ne tient pas")     # carte sans son QR : invendable


def bloquants(remarques) -> list:
    """Remarques qui rendent l'objet INVENDABLE (texte qui sort ou colle a un autre element) : l'export est refuse."""
    out = [r for r in remarques or [] if r.startswith(BLOQUANTS)]
    out += [r for r in remarques or [] if " chevauche " in r and "texte" in r]
    return list(dict.fromkeys(out))


def _retourner_indices(q, pl, ip, rem):
    """Carte imprimee RECTO CONTRE LE PLATEAU (piece retournee a l'export, generer()) : les hauteurs se lisent depuis le
    recto. Pause pastille au nouveau dessus du logement ; 2 couleurs sans AMS : la face (couleurs 1) jusqu'au fond des
    gravures, puis couleur 2 -> les lettres creusees dans la face montrent la couleur 2, comme une incrustation."""
    e, h = pl["e"], q["couche"]
    ip = copy.deepcopy(ip)
    for p in ip.get("pauses") or []:
        lg = p.get("logement")
        if lg:
            zb, zh = round(e - lg["z_haut"], 3), round(e - lg["z_bas"], 3)
            p["logement"] = {**lg, "z_bas": zb, "z_haut": zh}
            p["z_mm"] = zh
        else:
            p["z_mm"] = round(e - p["z_mm"], 3)
    if q["couleurs"] == "hauteur":
        zc = round(_sur_couches(q["gravure"], h, False), 2)
        ip["changement_couleur_z"] = [zc]
        ip["couleurs"] = [{"element": "face (contre le plateau)", "role": "corps"},
                          {"element": "fond des lettres et motifs gravés", "role": "detail"}]
        rem.append(f"Face contre le plateau en 2 couleurs : changement de filament à z = {_fr(zc)} mm ; la face sort en "
                   "couleur 1 (texture du plateau), les lettres gravées montrent la couleur 2.")
    ip["orientation"] = "face_plateau"
    ip["lissage_dessus"] = False
    ip["remarques"] = ("Recto CONTRE LE PLATEAU : la face prend la texture du plateau (PEI texturé, carbone…), sans "
                       "lissage ; plateau propre, première couche soignée. " + str(ip.get("remarques") or ""))
    rem.append("Carte retournée : le recto s'imprime contre le plateau (texture carbone / PEI) ; rien ne dépasse du recto.")
    return ip


def _indices(q, pl, els, details):
    h = q["couche"]
    e = pl["e"]
    noyee = q["nfc_mode"] in ("noyee", "double")
    relief_dessus = any(x.rendu == "relief" and x.face == "recto" for x in els)
    plein = q["objet"] != "support"
    k = {"couche_mm": h, "parois": 3, "remplissage_pct": 100 if plein else 20,
         "motif_remplissage": "lignes" if plein else "gyroide",
         "dessus_dessous": max(4, int(math.ceil(pl["couv"] / h)) + 1), "supports": False, "bordure_mm": 0,
         "orientation": "a_plat", "matiere": "PLA", "premiere_couche_soignee": True,
         "lissage_dessus": q["objet"] == "carte" and not relief_dessus,
         "vitesse": "lente" if q["objet"] != "support" else "normale", "joint": "cache", "precision": "fonctionnelle"}
    rem = [f"À plat, face décorée vers le haut, sans support, couches de {_fr(h, None)} mm."]
    if noyee:
        z_b, z_h = pl["z_poche"]
        tag = (f"Ø{_fr(q['nfc_taille'], None)}" if q["nfc_forme"] == "rond" else
               f"{_fr(q['nfc_taille'], None)} × {_fr(q['nfc_taille'], None)}") + f" × {_fr(q['nfc_epaisseur'], None)} mm"
        double = q["nfc_mode"] == "double"
        k["pauses"] = [{"z_mm": round(z_h, 3), "type": "insertion",
                        "objet": f"2 pastilles NFC {tag} + écran" if double else f"pastille NFC {tag}",
                        "message": (f"Empile à plat : pastille VERSO, ferrite, alu, ferrite, pastille RECTO "
                                    f"(programmées et testées), puis Reprendre." if double else
                                    f"Pose la pastille NFC {tag} (programmée et testée) bien à plat au fond du "
                                    "logement, sans colle, puis Reprendre."),
                        "logement": {"z_bas": round(z_b, 3), "z_haut": round(z_h, 3),
                                     "epaisseur": round(_pile(q), 3)}}]   # mode double : toute la pile
        rem.append(f"PAUSE à z = {_fr(z_h)} mm pour poser la pastille NFC (ajoutée automatiquement au tranchage).")
    if q["couleurs"] == "hauteur" and q["finition"] == "grave":
        # carte plate en 2 couleurs SANS AMS : changement au fond des gravures -> le dessus sort en couleur 2,
        # les lettres et motifs graves montrent la couleur 1 au fond
        zc = round(e - _sur_couches(q["gravure"], h, True), 2)
        k["changement_couleur_z"] = [zc]
        k["couleurs"] = [{"element": "fond des gravures", "role": "corps"}, {"element": "dessus", "role": "detail"}]
        rem.append(f"Changement de filament à z = {_fr(zc)} mm (fond des gravures) : le dessus sort en couleur 2 et "
                   "tout ce qui est gravé montre la couleur 1. Mets la couleur la plus claire en 2e.")
    elif q["couleurs"] == "hauteur":
        k["changement_couleur_z"] = [round(e, 2)]
        k["couleurs"] = [{"element": OBJETS[q["objet"]].lower(), "role": "corps"}, {"element": "relief", "role": "detail"}]
        rem.append(f"Changement de filament à z = {_fr(e)} mm : tout ce qui dépasse sort en couleur 2"
                   + (" (le porte-cartes au-dessus de la tablette aussi)." if q["objet"] == "support" else "."))
    elif q["couleurs"] == "details" and not details.is_empty():
        k["couleurs"] = [{"element": OBJETS[q["objet"]].lower(), "role": "corps"}, {"element": "décor", "role": "detail"}]
        rem.append("Deux corps emboîtés : l'objet et son décor en couleur 2 (AMS / CFS).")
    if pl.get("lame_z"):                              # denudeur : pause pour poser la lame de cutter
        zl0, zl1 = pl["lame_z"]
        lg = (pl.get("outil") or {}).get("lame_long", 33)
        k.setdefault("pauses", []).append({
            "z_mm": round(zl1, 3), "type": "insertion", "objet": f"lame de cutter 9 mm ({lg:.0f} mm, soit 6 segments)",
            "message": "Pose à plat la lame de cutter 9 mm (6 segments cassés ensemble), tranchant vers les trous, bien "
                       "poussée au fond du logement, puis Reprendre. Attention aux doigts.",
            "logement": {"z_bas": round(zl0, 3), "z_haut": round(zl1, 3), "epaisseur": 0.4}})
        k["pauses"].sort(key=lambda x: x["z_mm"])
        rem.append(f"PAUSE à z = {_fr(zl1)} mm pour poser la lame du dénudeur.")
    if pl.get("aimants_z"):                           # aimants : leur propre pause, plus bas que la pastille
        za, zb = pl["aimants_z"]
        n_a = (pl.get("outil") or {}).get("aimants", 4)
        k.setdefault("pauses", []).append({
            "z_mm": round(zb, 3), "type": "insertion", "objet": f"{n_a} aimants Ø{_fr(q['aimant_d'], None)} × {_fr(q['aimant_e'], None)} mm",
            "message": f"Pose les {n_a} aimants à plat dans les logements des coins (même sens d'aimantation : "
                       "fais-les coller tous sur une même plaque avant), puis Reprendre.",
            "logement": {"z_bas": round(za, 3), "z_haut": round(zb, 3), "epaisseur": round(q["aimant_e"], 3)}})
        k["pauses"].sort(key=lambda x: x["z_mm"])
        rem.append(f"PAUSE à z = {_fr(zb)} mm pour poser les aimants.")
    if q.get("_qr_semelle") and q["couleurs"] == "hauteur":   # 2 changements de bobine, messages explicites
        zs = _haut(max(q["gravure"], EP_VERSO), h)
        zc = (k.pop("changement_couleur_z", None) or [round(e, 2)])[0]
        k.setdefault("pauses", []).extend([
            {"z_mm": round(zs, 3), "type": "couleur", "objet": "bobine du FOND (couleur 1)",
             "message": "Couleur : retire la bobine du DÉCOR (couleur 2) et mets celle du FOND (couleur 1), purge, puis "
                        "Reprendre. Le QR du verso est terminé."},
            {"z_mm": round(zc, 3), "type": "couleur", "objet": "bobine du DÉCOR (couleur 2)",
             "message": "Couleur : remets la bobine du DÉCOR (couleur 2), purge, puis Reprendre."}])
        k["pauses"].sort(key=lambda x: x["z_mm"])
        k["couleurs"] = [{"element": "verso (semelle) et décor du dessus", "role": "detail"},
                         {"element": "corps de la carte", "role": "corps"}]
        rem.append(f"Pause manuelle, 2 changements de bobine : COMMENCE avec la couleur du décor ; à z = {_fr(zs)} mm "
                   f"mets la couleur du fond, à z = {_fr(zc)} mm remets celle du décor. Le QR du verso se lit en "
                   "couleur du fond sur couleur du décor.")
    k["remarques"] = " ".join(rem)
    return indices(**k)


# ================================================================== entree du generateur (c3d.generer)
_BILANS: dict = {}


def _cle(q):
    return json.dumps(q, sort_keys=True, ensure_ascii=False)


def _memoriser(q, inf):
    while len(_BILANS) >= 24:
        _BILANS.pop(next(iter(_BILANS)), None)
    _BILANS[_cle(q)] = copy.deepcopy(inf)


def generer(p: dict) -> list:
    """[corps] ou [corps, decor couleur 2] : trimesh etanches, poses sur z = 0, centres en X / Y. Le bilan (pastille,
    pause, etapes, indices d'impression) est dans .metadata["infos"] et reste disponible pour infos()."""
    if p.get("gabarit"):                              # gabarit de decoupe de l'ecran (mode recto / verso)
        return [gabarit(p)]
    q = reglages(p)
    corps, details, inf = construire(q)
    _memoriser(q, inf)
    if not q["apercu"] and inf.get("bloquants") and not p.get("forcer"):
        raise ValueError("objet refusé, il ne serait pas lisible : " + " ".join(inf["bloquants"]))
    out = []
    for nom, s in ((OBJETS[q["objet"]], corps), ("Décor (couleur 2)", details)):
        if s.is_empty():
            continue
        m = vers_trimesh(s)
        m.metadata["nom"] = nom
        m.metadata["impression"] = inf["impression"]
        m.metadata["infos"] = inf
        out.append(m)
    if p.get("monte") and q["objet"] == "presentoir" and out:   # PHOTOS seulement : plaque debout dans son socle
        out = _monter(q, out, inf)
    if q.get("face_plateau") and out:                 # recto contre le plateau : demi-tour autour de X, MEME decalage
        import trimesh as _tm                          # pour toutes les pieces (le decor reste dans ses gravures)
        rot = _tm.transformations.rotation_matrix(math.pi, [1, 0, 0])
        for m in out:
            m.apply_transform(rot)
        dz = -min(float(m.bounds[0][2]) for m in out)
        for m in out:
            m.apply_translation([0, 0, dz])
    return out


def _monter(q, out, inf):
    """Presentoir ASSEMBLE pour les photos de la boutique (jamais pour imprimer) : la plaque est relevee, penchee de
    SOCLE_ANGLE vers l'arriere, posee au fond de la fente du socle. 2 couleurs a la hauteur : le relief de la plaque
    (au-dessus de son epaisseur) devient un maillage a part -> [corps (plaque + socle), decor]."""
    import trimesh as _tm
    corps = out[0]
    parts = corps.split(only_watertight=False)
    parts = sorted(parts, key=lambda m: -m.volume)
    socle = min(parts[:2], key=lambda m: m.extents[1])            # le socle : le moins long en Y
    plaque = _tm.util.concatenate([m for m in parts if m is not socle])
    e = float(inf["reglages"]["epaisseur"])
    decor = list(out[1:])
    if q["couleurs"] == "hauteur":                                 # au-dessus du changement de bobine = couleur 2
        zc = ((inf.get("impression") or {}).get("changement_couleur_z") or [e])[0] + 0.02   # dessus grave : e - 0,6 ; +0,02 : la coupe ne tombe pas sur le fond des gravures
        haut = plaque.slice_plane([0, 0, zc], [0, 0, 1], cap=True)
        plaque = plaque.slice_plane([0, 0, zc], [0, 0, -1], cap=True)
        decor = [haut]
    a = math.radians(SOCLE_ANGLE)
    R = _tm.transformations.rotation_matrix(math.pi / 2 - a, [1, 0, 0])   # dessus de la plaque vers l'avant (-Y)
    pieces = [plaque, *decor]
    for m in pieces:
        m.apply_transform(R)
    bp = _tm.util.concatenate(pieces).bounds
    bs = socle.bounds
    t = [(bs[0][0] + bs[1][0]) / 2 - (bp[0][0] + bp[1][0]) / 2, bs[0][1] + 4.0 + 0.05 - bp[0][1], 3.0 - bp[0][2]]
    for m in pieces:
        m.apply_translation(t)
    res = [_tm.util.concatenate([plaque, socle]), *decor]
    for m in res:
        m.metadata.update({"nom": "Présentoir monté (photo)", "infos": {**inf, "monte": True}, "impression": inf["impression"]})
    return res


def pour_photo(ms, couleurs):
    """Maillages + couleurs a passer au rendu photo -> (maillages, couleurs, coupe_z). Carte a 2 changements de bobine
    (QR au verso en pause manuelle) : la piece est coupee en 3 tranches (decor, corps, decor) ; un seul changement a la
    hauteur : coupe_z ; sinon tel quel. couleurs = [fond (corps), accent (decor)]."""
    inf = ms[0].metadata.get("infos") or {}
    fond, accent = (list(couleurs) + ["#e8e3d8", "#d4a017"])[:2]
    tr = inf.get("tranches_couleur")
    if tr and len(ms) == 1:
        m = ms[0]
        solide = mf.Manifold(mf.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))
        if solide.status() != mf.Error.NoError or solide.is_empty():
            raise ValueError("photo : pièce non étanche")
        z1, z2 = tr["z"]                                  # 0,02 mm a cote des surfaces : sinon les 2 couleurs y scintillent
        bornes = [None, z1 - 0.02, z2 + 0.02, None]
        out, cols = [], []
        for i, role in enumerate(tr["roles"]):
            # decoupe exacte (manifold) : celle de trimesh bouchait mal les modules du QR qui se touchent par un coin
            x = solide
            if bornes[i] is not None:
                x = x.trim_by_plane((0.0, 0.0, 1.0), bornes[i])
            if bornes[i + 1] is not None:
                x = x.trim_by_plane((0.0, 0.0, -1.0), -bornes[i + 1])
            if not x.is_empty():
                out.append(vers_trimesh(x))
                cols.append(accent if role == "decor" else fond)
        return out, cols, None
    reg = inf.get("reglages") or {}
    coupe = reg.get("epaisseur") if reg.get("couleurs") == "hauteur" and not inf.get("monte") else None
    if coupe is not None:
        zc = (inf.get("impression") or {}).get("changement_couleur_z") or [coupe]
        coupe = zc[0]
    return list(ms), [fond, accent], coupe


def infos(p: dict) -> dict:
    """Bilan : repris tel quel si l'apercu des memes reglages vient d'etre genere (pas de second calcul)."""
    q = reglages({**(p or {}), "apercu": True})
    deja = _BILANS.get(_cle(q)) or _BILANS.get(_cle({**q, "apercu": False}))   # apercu ou export : meme bilan
    if deja is not None:
        return copy.deepcopy(deja)
    _, _, inf = construire(q)
    _memoriser(q, inf)
    return inf
