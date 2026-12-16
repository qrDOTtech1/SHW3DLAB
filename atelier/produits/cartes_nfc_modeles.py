"""MODELES de cartes NFC par metier (+ cartes de demonstration SHW 3DLAB).

Un modele regle le DESIGN des trois objets (disposition, polices, logo / pictogramme, bande, motif, cadre, couleurs) ;
il garde l'IDENTITE du client (nom, lignes, lien, pastille, couche) et son logo s'il a charge une image.
Une demo regle aussi l'identite (cartes de prospection de Steven et Hugo).
"""
from __future__ import annotations

IDENTITE = ("nom", "ligne2", "ligne3", "lien", "appel", "nfc_forme", "nfc_taille", "nfc_epaisseur", "nfc_jeu", "nfc_mode",
            "nfc_plafond", "couche", "logo_image", "logo_seuil", "logo_inverser", "finition", "lien_verso", "nfc_ecran",
            "braille", "braille_texte", "outil", "aimant_d", "aimant_e", "lumiere", "grattoir")

_PC = {"carte": {}, "porte_cle": {}, "support": {}}


def _m(nom, idee, couleurs, exemple, carte, porte_cle, support):
    return {"nom": nom, "idee": idee, "couleurs": couleurs, "exemple": exemple,
            "carte": carte, "porte_cle": porte_cle, "support": support}


NOIR, OR, BLANC = ["Noir", "#1d1d1f"], ["Or soie", "#c9a227"], ["Blanc", "#f4f2ee"]
ORANGE_SHW = ["Orange SHWork", "#ff6410"]

MODELES = {
    "avocat": _m(
        "Avocat · Notaire", "Classique et sobre : balance, serif, double filet, guilloché au verso.", [NOIR, OR],
        {"nom": "Me Claire Duval", "ligne2": "Avocate · Lyon", "ligne3": "04 78 00 00 00"},
        {"police": "georgia_gras", "police2": "segoe_gras", "texte_lignes": 3, "texte_pos": "b", "texte_align": "centre",
         "texte_taille": 4.2, "texte_ratio": 0.55, "texte_filet": 1, "texte_dy": 2.0, "texte_rendu": "relief",
         "logo": "picto", "logo_picto": "balance", "logo_pos": "h", "logo_taille": 10.5, "logo_rendu": "relief",
         "logo_dy": -1.0, "cadre": "filet", "cadre_largeur": 0.8, "couleurs": "details", "bord": "chanfrein",   # filet simple (15/12)
         "motif": "guilloche", "motif_face": "verso", "motif_zone": "fond", "motif_rendu": "grave",
         "icone": "verso", "icone_pos": "pastille", "qr": 0},
        {"forme": "ovale", "largeur": 80, "hauteur": 44, "logo": "picto", "logo_picto": "balance", "logo_face": "recto",
         "logo_pos": "c", "logo_taille": 20, "logo_rendu": "relief", "cadre": "filet", "cadre_largeur": 0.8,
         "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "georgia_gras", "couleurs": "details"},
        {"police": "georgia_gras", "police2": "segoe_gras", "logo": "picto", "logo_picto": "balance", "logo_pos": "h",
         "logo_taille": 12, "texte_pos": "b", "texte_align": "centre", "texte_filet": 1, "cadre": "double",
         "couleurs": "details", "icone": "aucune"}),
    "immobilier": _m(
        "Agent immobilier", "Moderne : bandeau couleur, maison en négatif, lignes de niveau au verso.", [BLANC, ["Bleu nuit", "#1f2a44"]],
        {"nom": "Julien Morel", "ligne2": "Conseiller immobilier", "ligne3": "06 00 00 00 00"},
        {"police": "segoe_gras", "police2": "calibri_gras", "texte_lignes": 3, "texte_pos": "hg", "texte_align": "gauche",
         "texte_taille": 4.4, "texte_rendu": "relief", "bande": "bas", "bande_taille": 14, "bande_rendu": "relief",
         "logo": "picto", "logo_picto": "maison", "logo_pos": "bd", "logo_taille": 10, "logo_rendu": "grave", "logo_dy": 1.0,
         "couleurs": "hauteur", "bord": "chanfrein", "motif": "topographie", "motif_face": "verso", "motif_rendu": "grave",
         "qr": 1, "qr_face": "verso", "qr_pos": "d", "qr_taille": 22, "icone": "aucune", "nfc_x": -14},
        {"forme": "rectangle", "logo": "picto", "logo_picto": "maison", "logo_face": "recto", "logo_pos": "g",
         "logo_taille": 16, "texte_lignes": 1, "texte_pos": "d", "texte_face": "recto", "police": "segoe_gras",
         "bande": "aucune", "couleurs": "hauteur"},
        {"police": "segoe_gras", "police2": "calibri_gras", "logo": "picto", "logo_picto": "maison", "logo_pos": "hg",
         "texte_pos": "bg", "bande": "bas", "bande_taille": 9, "couleurs": "hauteur"}),
    "mecanique": _m(
        "Garage · Mécanicien", "Industriel : bande en tôle larmée, clé et engrenage, police compacte.",
        [["Gris anthracite", "#3a3d42"], ["Orange", "#f26b1d"]],
        {"nom": "Garage Lefèvre", "ligne2": "Mécanique auto", "ligne3": "05 00 00 00 00"},
        {"police": "impact", "police2": "verdana_gras", "texte_lignes": 3, "texte_pos": "d", "texte_align": "gauche",
         "texte_taille": 5.0, "texte_dy": 4.0, "texte_rendu": "relief", "logo": "picto", "logo_picto": "garage",
         "logo_pos": "g", "logo_taille": 15, "logo_dy": 4.0, "logo_rendu": "relief", "bande": "bas", "bande_taille": 12,
         "bande_rendu": "relief", "motif": "tole", "motif_zone": "bande", "motif_rendu": "grave",
         "couleurs": "details", "bord": "droit", "coins": 1.5, "icone": "verso", "icone_pos": "pastille"},
        {"forme": "hexagone", "logo": "picto", "logo_picto": "garage", "logo_face": "recto", "logo_pos": "c",
         "logo_taille": 22, "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "impact",
         "couleurs": "details", "motif": "tole", "motif_face": "recto", "motif_zone": "pourtour", "motif_rendu": "grave"},
        {"police": "impact", "police2": "verdana_gras", "logo": "picto", "logo_picto": "garage", "logo_pos": "g",
         "texte_pos": "d", "motif": "tole", "motif_zone": "fond", "motif_rendu": "grave", "couleurs": "details"}),
    "coiffure": _m(
        "Coiffeur · Barbier · Beauté", "Élégant : ciseaux, coins Art déco, éventails au verso.", [NOIR, OR],
        {"nom": "Atelier Léa", "ligne2": "Coiffure · Barbier", "ligne3": "06 00 00 00 00"},
        {"police": "georgia_italique", "police2": "segoe_gras", "texte_lignes": 3, "texte_pos": "b", "texte_align": "centre",
         "texte_taille": 5.2, "texte_ratio": 0.5, "texte_dy": 3.0, "logo": "picto", "logo_picto": "ciseaux", "logo_pos": "h",
         "logo_taille": 13, "logo_dy": -2.0, "cadre": "coins", "cadre_largeur": 1.0, "couleurs": "details",
         "motif": "art_deco", "motif_face": "verso", "motif_rendu": "grave", "icone": "verso", "icone_pos": "pastille"},
        {"forme": "medaille", "largeur": 52, "hauteur": 52, "logo": "picto", "logo_picto": "ciseaux", "logo_face": "recto", "logo_pos": "c",
         "logo_taille": 20, "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "segoe_gras",   # nom grave au verso d'un petit porte-cle : serif trop large a 6 mm
         "couleurs": "details"},
        {"police": "georgia_italique", "police2": "segoe_gras", "logo": "picto", "logo_picto": "ciseaux", "logo_pos": "g",
         "texte_pos": "d", "texte_align": "centre", "cadre": "coins", "couleurs": "details"}),
    "restaurant": _m(
        "Restaurant · Chef · Traiteur", "Chaleureux : toque, nom manuscrit, toile de lin en fond.",
        [["Crème", "#efe6d2"], ["Bordeaux", "#6d1f2c"]],
        {"nom": "Chez Marius", "ligne2": "Cuisine de saison", "ligne3": "04 00 00 00 00"},
        {"police": "lobster", "police2": "candara_gras", "texte_lignes": 3, "texte_pos": "d", "texte_align": "centre",
         "texte_taille": 6.0, "texte_ratio": 0.45, "logo": "picto", "logo_picto": "toque", "logo_pos": "g",
         "logo_taille": 18, "logo_rendu": "relief", "motif": "toile", "motif_zone": "pourtour", "motif_rendu": "grave",
         "cadre": "filet", "cadre_largeur": 0.7, "couleurs": "details", "bord": "arrondi", "coins": 4, "icone": "verso", "icone_pos": "pastille"},
        {"forme": "ovale", "logo": "picto", "logo_picto": "couverts", "logo_face": "recto", "logo_pos": "g",
         "logo_taille": 16, "texte_lignes": 1, "texte_pos": "d", "texte_face": "recto", "police": "lobster",
         "couleurs": "details"},
        {"police": "lobster", "police2": "candara_gras", "logo": "picto", "logo_picto": "toque", "logo_pos": "g",
         "texte_pos": "d", "texte_align": "centre", "motif": "toile", "motif_rendu": "grave", "couleurs": "details"}),
    "btp": _m(
        "Artisan du bâtiment", "Robuste : écharpe diagonale jaune chantier, casque, police épaisse.",
        [NOIR, ["Jaune chantier", "#f5c400"]],
        {"nom": "Durand Rénovation", "ligne2": "Électricité", "ligne3": "06 00 00 00 00"},
        {"police": "impact", "police2": "verdana_gras", "texte_lignes": 3, "texte_pos": "hg", "texte_align": "gauche",
         "texte_taille": 5.0, "logo": "picto", "logo_picto": "casque", "logo_pos": "bg", "logo_taille": 13,
         "logo_rendu": "relief", "bande": "diagonale", "bande_taille": 10, "bande_rendu": "relief",
         "couleurs": "hauteur", "bord": "droit", "icone": "verso", "icone_pos": "pastille"},
        {"forme": "etiquette", "logo": "picto", "logo_picto": "marteau", "logo_face": "recto", "logo_pos": "g",
         "logo_taille": 15, "texte_lignes": 1, "texte_pos": "d", "texte_face": "recto", "police": "impact",
         "couleurs": "hauteur"},
        {"police": "impact", "police2": "verdana_gras", "logo": "picto", "logo_picto": "casque", "logo_pos": "g",
         "texte_pos": "d", "bande": "diagonale", "bande_taille": 8, "couleurs": "hauteur"}),
    "sante": _m(
        "Santé · Bien-être", "Doux : cœur-pouls, ondes autour de la pastille, formes arrondies.",
        [BLANC, ["Vert d'eau", "#4fa89a"]],
        {"nom": "Sophie Martin", "ligne2": "Kinésithérapeute", "ligne3": "06 00 00 00 00"},
        {"police": "candara_gras", "police2": "candara_gras", "texte_lignes": 3, "texte_pos": "g", "texte_align": "gauche",
         "texte_taille": 4.4, "logo": "picto", "logo_picto": "coeur_pouls", "logo_pos": "hg", "logo_taille": 11,
         "motif": "ondes", "motif_zone": "halo", "motif_rendu": "relief", "motif_taille": 3.0, "nfc_x": 24,
         "couleurs": "details", "bord": "arrondi", "coins": 6, "icone": "aucune"},
        {"forme": "goutte", "logo": "picto", "logo_picto": "coeur_pouls", "logo_face": "recto", "logo_pos": "c",
         "logo_taille": 18, "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "candara_gras",
         "couleurs": "details"},
        {"police": "candara_gras", "police2": "candara_gras", "logo": "picto", "logo_picto": "coeur_pouls",
         "logo_pos": "g", "texte_pos": "d", "couleurs": "details"}),
    "photo": _m(
        "Photographe · Créatif", "Graphique : trame en dégradé sur toute la carte, appareil photo.", [NOIR, BLANC],
        {"nom": "Inès Garnier", "ligne2": "Photographe", "ligne3": "inesgarnier.fr"},
        {"police": "bebas", "police2": "segoe_gras", "texte_lignes": 3, "texte_pos": "bg", "texte_align": "gauche",
         "texte_taille": 6.0, "texte_ratio": 0.42, "logo": "picto", "logo_picto": "appareil_photo", "logo_pos": "hd",
         "logo_taille": 11, "motif": "trame", "motif_zone": "fond", "motif_rendu": "relief", "couleurs": "hauteur",
         "bord": "droit", "coins": 1, "icone": "verso", "icone_pos": "pastille"},
        {"forme": "rectangle", "logo": "picto", "logo_picto": "appareil_photo", "logo_face": "recto", "logo_pos": "g",
         "logo_taille": 15, "texte_lignes": 1, "texte_pos": "d", "texte_face": "recto", "police": "bebas",
         "couleurs": "hauteur"},
        {"police": "bebas", "police2": "segoe_gras", "logo": "picto", "logo_picto": "appareil_photo", "logo_pos": "hg",
         "texte_pos": "bg", "motif": "trame", "motif_zone": "droite", "motif_rendu": "relief", "couleurs": "hauteur"}),
    "coach": _m(
        "Coach sportif · Salle", "Dynamique : bande carbone à gauche, haltère en négatif, police condensée.",
        [NOIR, ["Rouge", "#d7263d"]],
        {"nom": "Karim Benali", "ligne2": "Coach sportif", "ligne3": "06 00 00 00 00"},
        {"police": "bebas", "police2": "verdana_gras", "texte_lignes": 3, "texte_pos": "d", "texte_align": "gauche",
         "texte_taille": 6.5, "texte_ratio": 0.42, "bande": "gauche", "bande_taille": 22, "bande_rendu": "relief",
         "logo": "picto", "logo_picto": "haltere", "logo_pos": "g", "logo_taille": 15, "logo_rendu": "grave",
         "motif": "carbone", "motif_zone": "bande", "motif_rendu": "grave", "couleurs": "hauteur", "bord": "droit",
         "icone": "verso", "icone_pos": "pastille"},
        {"forme": "capsule", "logo": "picto", "logo_picto": "haltere", "logo_face": "recto", "logo_pos": "c",
         "logo_taille": 22, "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "bebas",
         "motif": "carbone", "motif_face": "recto", "motif_rendu": "grave", "couleurs": "hauteur"},
        {"police": "bebas", "police2": "verdana_gras", "logo": "picto", "logo_picto": "haltere", "logo_pos": "g",
         "texte_pos": "d", "motif": "carbone", "motif_zone": "gauche", "motif_rendu": "grave", "couleurs": "hauteur"}),
    "tech": _m(
        "Tech · Conseil · Start-up", "Épuré : circuit imprimé dans le coin, puce, texte aligné à gauche, QR.",
        [BLANC, ["Bleu", "#1f6feb"]],
        {"nom": "Thomas Roux", "ligne2": "Développeur freelance", "ligne3": "thomasroux.dev"},
        {"police": "segoe_gras", "police2": "segoe_gras", "texte_lignes": 3, "texte_pos": "g", "texte_align": "gauche",
         "texte_taille": 4.4, "logo": "picto", "logo_picto": "puce", "logo_pos": "hd", "logo_taille": 9,
         "motif": "circuit", "motif_zone": "coin", "motif_rendu": "relief", "couleurs": "details", "bord": "chanfrein",
         "qr": 1, "qr_face": "verso", "qr_pos": "c", "qr_taille": 24, "icone": "aucune"},
        {"forme": "rectangle", "logo": "picto", "logo_picto": "puce", "logo_face": "recto", "logo_pos": "g",
         "logo_taille": 14, "texte_lignes": 1, "texte_pos": "d", "texte_face": "recto", "police": "segoe_gras",
         "couleurs": "details"},
        {"police": "segoe_gras", "police2": "segoe_gras", "logo": "picto", "logo_picto": "puce", "logo_pos": "hg",
         "texte_pos": "bg", "motif": "circuit", "motif_zone": "droite", "motif_rendu": "relief", "couleurs": "details"}),
    "fleuriste": _m(
        "Fleuriste · Paysagiste", "Naturel : fleur, nom en italique, cellules organiques en pourtour.",
        [BLANC, ["Vert sauge", "#7d9a6f"]],
        {"nom": "Rose & Sauge", "ligne2": "Artisan fleuriste", "ligne3": "06 00 00 00 00"},
        {"police": "georgia_italique", "police2": "candara_gras", "texte_lignes": 3, "texte_pos": "c",
         "texte_align": "centre", "texte_taille": 5.2, "texte_ratio": 0.5, "texte_dy": -6.0, "logo": "picto",
         "logo_picto": "fleur", "logo_pos": "h", "logo_taille": 12, "logo_dy": -3.0, "motif": "marbre",
         "motif_zone": "pourtour", "motif_rendu": "relief", "couleurs": "details", "bord": "arrondi", "coins": 5,
         "icone": "verso", "icone_pos": "pastille"},
        {"forme": "goutte", "logo": "picto", "logo_picto": "feuille", "logo_face": "recto", "logo_pos": "c",
         "logo_taille": 18, "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "segoe_gras",   # nom grave au verso d'un petit porte-cle : serif trop large a 6 mm
         "couleurs": "details"},
        {"police": "georgia_italique", "police2": "candara_gras", "logo": "picto", "logo_picto": "fleur", "logo_pos": "g",
         "texte_pos": "d", "texte_align": "centre", "couleurs": "details"}),
    "architecte": _m(
        "Architecte · Décoration", "Minimal : équerre et compas, terrazzo dans le tiers droit, grande marge.",
        [["Gris béton", "#b8b5ae"], NOIR],
        {"nom": "Atelier Vidal", "ligne2": "Architecture intérieure", "ligne3": "atelier-vidal.fr"},
        {"police": "segoe_gras", "police2": "calibri_gras", "texte_lignes": 3, "texte_pos": "bg", "texte_align": "gauche",
         "texte_taille": 4.0, "logo": "picto", "logo_picto": "equerre", "logo_pos": "hg", "logo_taille": 10,
         "motif": "terrazzo", "motif_zone": "droite", "motif_rendu": "relief", "couleurs": "details", "bord": "droit",
         "coins": 0.5, "marge": 5.0, "icone": "verso", "icone_pos": "pastille"},
        {"forme": "rectangle", "logo": "picto", "logo_picto": "equerre", "logo_face": "recto", "logo_pos": "g",
         "logo_taille": 15, "texte_lignes": 1, "texte_pos": "d", "texte_face": "recto", "police": "segoe_gras",
         "couleurs": "details"},
        {"police": "segoe_gras", "police2": "calibri_gras", "logo": "picto", "logo_picto": "equerre", "logo_pos": "hg",
         "texte_pos": "bg", "motif": "terrazzo", "motif_zone": "droite", "motif_rendu": "relief", "couleurs": "details"}),
    "commerce": _m(
        "Boutique · Commerce", "Accueillant : sac, bandeau rayé en haut, nom centré.", [BLANC, ["Corail", "#ff6f61"]],
        {"nom": "La Petite Boutique", "ligne2": "Mode · Cadeaux", "ligne3": "06 00 00 00 00"},
        {"police": "righteous", "police2": "candara_gras", "texte_lignes": 3, "texte_pos": "c", "texte_align": "centre",
         "texte_taille": 5.0, "texte_dy": -10.0, "logo": "picto", "logo_picto": "sac", "logo_pos": "c", "logo_dy": 9.5,
         "logo_taille": 9, "bande": "haut", "bande_taille": 9, "motif": "rayures", "motif_zone": "bande",
         "motif_rendu": "grave", "couleurs": "hauteur", "bord": "arrondi", "coins": 4, "icone": "verso",
         "icone_pos": "pastille"},
        {"forme": "rectangle", "largeur": 76, "hauteur": 36, "logo": "picto", "logo_picto": "sac", "logo_face": "recto", "logo_pos": "c",
         "logo_taille": 18, "texte_lignes": 1, "texte_pos": "c", "texte_face": "verso", "texte_rendu": "grave", "police": "righteous",
         "couleurs": "hauteur"},
        {"police": "righteous", "police2": "candara_gras", "logo": "picto", "logo_picto": "sac", "logo_pos": "h",
         "texte_pos": "b", "texte_align": "centre", "bande": "haut", "bande_taille": 8, "couleurs": "hauteur"}),   # nom long : sous le logo
}

MODELES["recto_verso"] = _m(
    "NFC recto / verso (2 liens)", "Une pastille par face, séparées par un écran alu : recto = contact, verso = avis.",
    [NOIR, ORANGE_SHW],
    {"nom": "Camille Durand", "ligne2": "Artisan", "ligne3": "06 00 00 00 00", "lien": "https://exemple.fr",
     "lien_verso": "https://g.page/r/exemple/review"},
    {"nfc_mode": "double", "icone": "les_deux", "icone_pos": "pastille", "nfc_x": 20.0, "appel": "Mon contact",
     "appel_verso": "Laissez un avis", "icone_taille": 18, "texte_lignes": 3, "texte_pos": "g", "texte_align": "gauche",
     "texte_taille": 5.0, "police": "segoe_gras", "police2": "segoe_gras", "logo": "aucun", "couleurs": "details",
     "bord": "chanfrein", "qr": 0},
    {"forme": "capsule", "largeur": 70, "hauteur": 36, "nfc_mode": "double", "icone": "les_deux", "icone_pos": "pastille",
     "appel": "", "appel_verso": "", "icone_taille": 20, "texte_lignes": 0, "logo": "aucun", "couleurs": "details"},
    {"nfc_mode": "noyee", "logo": "aucun", "texte_lignes": 2, "texte_pos": "bg", "couleurs": "details"})

def _outil_carte(outil, picto, police, extra=None):
    """Carte-outil : texte et picto ramasses dans ce qui reste au-dessus / au-dessous de la bande de l'outil."""
    bas = outil in ("peigne", "jauge")                   # l'outil prend le bas : texte en haut
    c = {"outil": outil, "logo": "picto", "logo_picto": picto, "logo_pos": "hd" if not bas else "hg", "logo_taille": 12,
         "texte_lignes": 3, "texte_pos": "hg" if bas else "bg", "texte_align": "gauche", "texte_taille": 5.0,
         "texte_ratio": 0.72, "interligne": 0.5, "police": police, "police2": "segoe_gras", "couleurs": "details",
         "bord": "droit", "coins": 2.0, "icone": "verso", "icone_pos": "pastille", "icone_taille": 16,
         "appel": "Scannez-moi", "qr": 0}
    if bas:
        c["logo_pos"], c["texte_dx"] = "hd", 0.0
    c.update(extra or {})
    return c


MODELES["outil_aimant"] = _m(
    "Carte-aimant (frigo) · plombier, dépannage", "4 aimants noyés : le client la colle sur son frigo, elle y reste des années.",
    [BLANC, ["Bleu", "#1f6feb"]], {"nom": "Durand", "ligne2": "Plomberie 7j/7", "ligne3": "06 00 00 00 00"},
    _outil_carte("aimant", "goutte", "segoe_gras", {"texte_pos": "bg", "logo_pos": "d", "logo_taille": 12.5}), {}, {})
MODELES["outil_peigne"] = _m(
    "Carte-peigne · coiffeur, barbier", "Le bas de la carte est un vrai peigne : le client la garde dans sa poche.",
    [NOIR, OR], {"nom": "Atelier Léa", "ligne2": "Coiffure · Barbier", "ligne3": "06 00 00 00 00"},
    _outil_carte("peigne", "ciseaux", "georgia_italique"), {}, {})
MODELES["outil_regle"] = _m(
    "Carte-règle · bâtiment, architecte", "Règle graduée de 7 cm sur le bord du haut : la carte qu'on sort sur le chantier.",
    [["Jaune chantier", "#f5c400"], NOIR], {"nom": "Durand Rénovation", "ligne2": "Menuiserie", "ligne3": "06 00 00 00 00"},
    _outil_carte("regle", "equerre", "segoe_gras", {"logo": "aucun"}), {}, {})   # la regle sert de signe : pas de picto (place du texte agrandi)
MODELES["outil_jauge"] = _m(
    "Carte-jauge · garage, mécanique", "Trous de contrôle Ø3 à Ø10 : vis, forets, axes, dans la boîte à outils.",
    [["Gris anthracite", "#3a3d42"], ["Orange", "#f26b1d"]], {"nom": "Garage Lefèvre", "ligne2": "Mécanique", "ligne3": "05 00 00 00 00"},
    _outil_carte("jauge", "garage", "segoe_gras", {"interligne": 0.3, "nfc_modele": "rond20", "nfc_taille": 20.0, "appel": "Scannez-moi"}), {}, {})

MODELES["essai"] = _m(
    "Carte d'essai · réglages de l'imprimante", "Tailles, espacements, polices, traits fins, gravé : imprimée comme une "
    "carte client, elle montre les plus petits détails qui sortent propres.",
    [NOIR, ["Blanc", "#f4f2ee"]], {"nom": "", "ligne2": "", "ligne3": "06 00 00 00 00"},
    {"outil": "essai", "logo": "aucun", "texte_lignes": 0, "icone": "verso", "icone_pos": "pastille", "appel": "Essai",
     "couleurs": "details", "bord": "droit", "coins": 3.0, "cadre": "aucun", "motif": "aucun", "qr": 0}, {}, {})

MODELES["outil_pied"] = _m(
    "Carte pied à coulisse · garage, mécanique", "Un vrai pied à coulisse 0-45 mm au 1/10, curseur imprimé en place.",
    [["Gris anthracite", "#3a3d42"], ["Orange", "#f26b1d"]], {"nom": "Garage Lefèvre", "ligne2": "05 00 00 00 00", "ligne3": ""},
    _outil_carte("pied", "garage", "segoe_gras", {"texte_lignes": 2, "texte_pos": "hg", "logo_pos": "hd",
                                                  "nfc_modele": "rond20", "nfc_taille": 20.0}), {}, {})
MODELES["outil_denudeur"] = _m(
    "Carte dénudeur · électricien", "Trous de 1,5 à 6 mm² et lame noyée : on tourne la carte autour du fil, la gaine part.",
    [BLANC, ["Bleu", "#1f6feb"]], {"nom": "Martin Électricité", "ligne2": "06 00 00 00 00", "ligne3": ""},
    _outil_carte("denudeur", "eclair", "segoe_gras", {"texte_lignes": 2, "texte_pos": "hg", "logo_pos": "hd"}), {}, {})

# ------------------------------------------------------------------ cartes de demonstration SHW 3DLAB
_SHW = [NOIR, ORANGE_SHW]
_STEVEN = {"nom": "Steven Franco", "ligne2": "SHW 3DLAB", "ligne3": "07 57 83 57 77", "lien": "https://detaildesk.pro"}
_HUGO = {"nom": "Hugo Bourgain", "ligne2": "SHW 3DLAB", "ligne3": "07 57 83 57 77", "lien": "https://detaildesk.pro"}

_D_SIGNATURE = {
    "carte": {"logo": "shw3dlab", "logo_pos": "h", "logo_taille": 54, "logo_dy": -1.5, "logo_rendu": "relief",
              "bande": "bas", "bande_taille": 15, "bande_rendu": "relief", "texte_lignes": 1, "texte_pos": "b",
              "texte_align": "centre", "texte_taille": 6.0, "texte_dy": 1.2, "texte_rendu": "grave", "police": "bebas",
              "couleurs": "details", "bord": "chanfrein", "motif": "ondes", "motif_face": "verso", "motif_rendu": "grave",
              "qr": 0, "icone": "verso", "icone_pos": "pastille", "appel": "Approchez votre téléphone"},
    "porte_cle": {"forme": "capsule", "logo": "shw3dlab", "logo_face": "recto", "logo_pos": "c", "logo_taille": 54,
                  "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "bebas",
                  "couleurs": "details"},
    "support": {"logo": "shw3dlab", "logo_pos": "h", "logo_taille": 60, "texte_lignes": 1, "texte_pos": "b",
                "texte_align": "centre", "police": "bebas", "couleurs": "details", "icone": "aucune"},
}
_D_ONDES = {
    "carte": {"logo": "shw3dlab_v", "logo_pos": "hg", "logo_taille": 30, "logo_rendu": "relief",
              "texte_lignes": 3, "texte_pos": "bg", "texte_align": "gauche", "texte_taille": 4.6, "texte_ratio": 0.5,
              "texte_filet": 1, "police": "segoe_gras", "police2": "segoe_gras", "texte_rendu": "relief",
              "motif": "ondes", "motif_zone": "halo", "motif_rendu": "relief", "motif_taille": 3.0, "nfc_x": 22,
              "couleurs": "details", "bord": "chanfrein", "icone": "aucune", "qr": 0},
    "porte_cle": {"forme": "capsule", "largeur": 72, "hauteur": 34, "logo": "monogramme", "logo_face": "recto", "logo_pos": "c", "logo_taille": 24,
                  "motif": "ondes", "motif_face": "recto", "motif_zone": "fond", "motif_rendu": "grave",
                  "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "segoe_gras",
                  "couleurs": "details"},
    "support": {"logo": "shw3dlab_v", "logo_pos": "g", "logo_taille": 28, "texte_lignes": 2, "texte_pos": "d",
                "police": "segoe_gras", "police2": "segoe_gras", "texte_filet": 1, "couleurs": "details", "icone": "aucune"},
}
_D_ECHARPE = {
    "carte": {"logo": "shw3dlab_v", "logo_pos": "c", "logo_taille": 30.5, "logo_dx": 5.0, "logo_dy": 6.0,
              "bande": "diagonale", "bande_taille": 9, "bande_rendu": "relief", "texte_lignes": 3, "texte_angle": 90,
              "texte_pos": "g", "texte_taille": 4.6, "texte_ratio": 0.55, "police": "bebas", "police2": "segoe_gras",
              "couleurs": "hauteur", "bord": "droit", "coins": 2, "icone": "verso", "icone_pos": "pastille"},
    "porte_cle": {"forme": "etiquette", "logo": "shw3dlab_v", "logo_face": "recto", "logo_pos": "c", "logo_taille": 34,
                  "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "bebas",
                  "couleurs": "hauteur"},
    "support": {"logo": "shw3dlab", "logo_pos": "h", "logo_taille": 60, "bande": "diagonale", "bande_taille": 8,
                "texte_lignes": 1, "texte_pos": "bg", "police": "bebas", "couleurs": "hauteur", "icone": "aucune"},
}
_D_PRESTIGE = {
    "carte": {"logo": "monogramme", "logo_pos": "h", "logo_taille": 22, "logo_dy": -1.0, "logo_rendu": "relief",
              "texte_lignes": 3, "texte_pos": "b", "texte_align": "centre", "texte_taille": 4.4, "texte_ratio": 0.5,
              "texte_filet": 1, "texte_dy": 2.0, "police": "georgia_gras", "police2": "segoe_gras", "cadre": "double",
              "cadre_largeur": 0.8, "couleurs": "details", "bord": "chanfrein", "motif": "guilloche", "motif_face": "verso",
              "motif_rendu": "grave", "icone": "verso", "icone_pos": "pastille"},
    "porte_cle": {"forme": "ovale", "largeur": 72, "hauteur": 40, "logo": "monogramme", "logo_face": "recto",
                  "logo_pos": "c", "logo_taille": 26, "cadre": "filet", "texte_lignes": 1, "texte_face": "verso",
                  "texte_rendu": "grave", "police": "georgia_gras", "couleurs": "details"},
    "support": {"logo": "shw3dlab", "logo_pos": "h", "logo_taille": 50, "texte_lignes": 1, "texte_pos": "b",
                "texte_align": "centre", "police": "georgia_gras", "cadre": "double", "couleurs": "details", "icone": "aucune"},
}
_D_INDUS = {
    "carte": {"logo": "shw3dlab", "logo_pos": "h", "logo_taille": 50, "logo_rendu": "relief", "bande": "bas",
              "bande_taille": 16, "bande_rendu": "relief", "motif": "tole", "motif_zone": "bande", "motif_rendu": "grave",
              "texte_lignes": 2, "texte_pos": "c", "texte_align": "centre", "texte_taille": 5.2, "texte_ratio": 0.5,
              "texte_dy": 3.0, "police": "impact", "police2": "verdana_gras", "couleurs": "details", "bord": "droit",
              "coins": 1.5, "icone": "verso", "icone_pos": "pastille"},
    "porte_cle": {"forme": "hexagone", "logo": "monogramme", "logo_face": "recto", "logo_pos": "c", "logo_taille": 24,
                  "motif": "tole", "motif_zone": "pourtour", "motif_rendu": "grave", "texte_lignes": 1,
                  "texte_face": "verso", "texte_rendu": "grave", "police": "impact", "couleurs": "details"},
    "support": {"logo": "shw3dlab", "logo_pos": "h", "logo_taille": 50, "motif": "tole", "motif_zone": "bandeau",
                "motif_rendu": "grave", "texte_lignes": 1, "texte_pos": "c", "police": "impact", "couleurs": "details",
                "icone": "aucune"},
}
_D_TRAME = {
    "carte": {"logo": "shw3dlab_v", "logo_pos": "hg", "logo_taille": 28, "logo_rendu": "relief", "motif": "trame",
              "motif_zone": "droite", "motif_rendu": "relief", "texte_lignes": 3, "texte_pos": "bg", "texte_align": "gauche",
              "texte_taille": 5.6, "texte_ratio": 0.42, "police": "bebas", "police2": "segoe_gras", "couleurs": "hauteur",
              "bord": "droit", "coins": 1.5, "icone": "verso", "icone_pos": "pastille"},
    "porte_cle": {"forme": "rectangle", "logo": "shw3dlab_v", "logo_face": "recto", "logo_pos": "c", "logo_taille": 30,
                  "texte_lignes": 1, "texte_face": "verso", "texte_rendu": "grave", "police": "bebas", "couleurs": "hauteur"},
    "support": {"logo": "shw3dlab", "logo_pos": "hg", "logo_taille": 40, "motif": "trame", "motif_zone": "droite",
                "motif_rendu": "relief", "texte_lignes": 1, "texte_pos": "bg", "police": "bebas", "couleurs": "hauteur",
                "icone": "aucune"},
}
_OR = [NOIR, OR]
DEMOS = {
    "demo_steven_signature": {"nom": "Steven Franco · Signature", "idee": "Logo SHW 3DLAB, bande orange, nom en négatif.",
                              "couleurs": _SHW, "identite": _STEVEN, **_D_SIGNATURE},
    "demo_hugo_signature": {"nom": "Hugo Bourgain · Signature", "idee": "Logo SHW 3DLAB, bande orange, nom en négatif.",
                            "couleurs": _SHW, "identite": _HUGO, **_D_SIGNATURE},
    "demo_steven_ondes": {"nom": "Steven Franco · Ondes NFC", "idee": "Ondes autour de la pastille : le geste se devine.",
                          "couleurs": _SHW, "identite": _STEVEN, **_D_ONDES},
    "demo_hugo_ondes": {"nom": "Hugo Bourgain · Ondes NFC", "idee": "Ondes autour de la pastille : le geste se devine.",
                        "couleurs": _SHW, "identite": _HUGO, **_D_ONDES},
    "demo_steven_echarpe": {"nom": "Steven Franco · Écharpe", "idee": "Écharpe orange, nom vertical, 2 couleurs sans AMS.",
                            "couleurs": _SHW, "identite": _STEVEN, **_D_ECHARPE},
    "demo_hugo_echarpe": {"nom": "Hugo Bourgain · Écharpe", "idee": "Écharpe orange, nom vertical, 2 couleurs sans AMS.",
                          "couleurs": _SHW, "identite": _HUGO, **_D_ECHARPE},
}
for _p, _ident in (("steven", _STEVEN), ("hugo", _HUGO)):
    DEMOS[f"demo_{_p}_prestige"] = {"nom": f"{_ident['nom']} · Prestige", "idee": "Monogramme SHW, serif, double filet, guilloché au verso.",
                                    "couleurs": _OR, "identite": _ident, **_D_PRESTIGE}
    DEMOS[f"demo_{_p}_industriel"] = {"nom": f"{_ident['nom']} · Industriel", "idee": "Bande en tôle larmée, logo SHW 3DLAB, police compacte.",
                                      "couleurs": [["Gris anthracite", "#3a3d42"], ORANGE_SHW], "identite": _ident, **_D_INDUS}
    DEMOS[f"demo_{_p}_trame"] = {"nom": f"{_ident['nom']} · Trame", "idee": "Trame en dégradé, 2 couleurs sans AMS (changement à la hauteur).",
                                 "couleurs": [BLANC, NOIR], "identite": _ident, **_D_TRAME}


# ------------------------------------------------------------------ presentoirs (plaque avis + socle) par metier
# Mise en page fixe du presentoir (logo, nom, phrase, etoiles en haut ; icone sur la pastille + QR en bas) : le modele
# donne le style (polices, pictogramme, cadre, motif de fond, couleurs). Jamais de logo de marque (Google, Instagram).
_P_BASE = {"logo_pos": "h", "texte_pos": "h", "texte_align": "centre", "icone": "recto", "icone_pos": "pastille",
           "qr": 1, "qr_pos": "bd", "qr_rendu": "relief", "logo_rendu": "relief", "texte_rendu": "relief"}
_P_STYLE = {   # metier -> (police du nom, police des lignes, pictogramme, cadre, motif de fond, couleurs du rendu, phrase d'exemple)
    "avocat": ("georgia_gras", "segoe_gras", "balance", "double", "aucun", "details", "Cabinet Duval"),
    "immobilier": ("segoe_gras", "calibri_gras", "maison", "filet", "aucun", "hauteur", "Agence du Centre"),
    "mecanique": ("impact", "verdana_gras", "garage", "aucun", "aucun", "hauteur", "Garage du Centre"),
    "coiffure": ("bebas", "segoe_gras", "ciseaux", "filet", "aucun", "hauteur", "Salon Élégance"),
    "restaurant": ("georgia_gras", "segoe_gras", "couverts", "double", "aucun", "details", "Le Bistrot du Port"),
    "btp": ("impact", "verdana_gras", "casque", "aucun", "aucun", "hauteur", "Bâti Rénov"),
    "sante": ("segoe_gras", "calibri_gras", "coeur_pouls", "filet", "aucun", "hauteur", "Cabinet Santé"),
    "photo": ("bebas", "segoe_gras", "appareil_photo", "aucun", "aucun", "hauteur", "Studio Lumière"),
    "coach": ("impact", "verdana_gras", "haltere", "aucun", "aucun", "hauteur", "Salle Énergie"),
    "tech": ("segoe_gras", "verdana_gras", "puce", "filet", "aucun", "hauteur", "Atelier Numérique"),
    "fleuriste": ("georgia_gras", "segoe_gras", "fleur", "filet", "aucun", "details", "Fleurs de Saison"),
    "architecte": ("segoe_gras", "calibri_gras", "equerre", "filet", "aucun", "hauteur", "Atelier Archi"),
    "commerce": ("bebas", "segoe_gras", "sac", "filet", "aucun", "hauteur", "La Boutique"),
}


def _presentoir(cle):
    pol, pol2, picto, cadre, motif, coul, nom = _P_STYLE.get(cle, ("bebas", "verdana_gras", "", "aucun", "aucun", "hauteur", "Votre établissement"))
    d = {**_P_BASE, "police": pol, "police2": pol2, "cadre": cadre, "motif": motif, "couleurs": coul}
    d.update({"logo": "picto", "logo_picto": picto, "logo_taille": 18} if picto else {"logo": "aucun"})
    return d


for _cle in list(MODELES) + list(DEMOS):
    _base = MODELES.get(_cle) or DEMOS[_cle]
    if _cle in DEMOS:                                       # demos SHW 3DLAB : logo SHW, identite de la demo
        _base["presentoir"] = {**_P_BASE, "logo": "shw3dlab_v", "logo_taille": 30, "police": "bebas",
                               "police2": "segoe_gras", "couleurs": "details", "cadre": "aucun"}
    else:
        _base["presentoir"] = _presentoir(_cle)
for _cle, _m_ in MODELES.items():                         # exemple du presentoir : un nom d'etablissement
    _m_["exemple_presentoir"] = {"nom": _P_STYLE[_cle][6] if _cle in _P_STYLE else _m_["exemple"]["nom"]}


def tous():
    return {**MODELES, **DEMOS}


def appliquer(p: dict, cle: str, defauts_objet: dict, exemple=False) -> dict:
    """Reglages de l'objet p["objet"] avec le design du modele `cle` : defauts de l'objet, puis le modele, puis
    l'identite de p (ou celle de la demo ; ou l'exemple du metier si exemple=True). Le logo image du client est garde."""
    m = tous().get(cle)
    if m is None:
        raise ValueError(f"modèle inconnu : {cle} (connus : {', '.join(tous())})")
    objet = p.get("objet") or defauts_objet.get("objet", "carte")
    q = {**defauts_objet, **m.get(objet, {}), "objet": objet, "modele": cle}
    for k in IDENTITE:                      # identite du client, sauf ce que le modele impose (ex. mode recto / verso)
        if k in p and k not in m.get(objet, {}):
            q[k] = p[k]
    if p.get("logo") == "image" and p.get("logo_image"):
        q["logo"] = "image"
    if objet != "carte" and "icone" not in m.get(objet, {}):          # petits objets : l'icone ne doit pas croiser le texte
        q["icone"] = "aucune"
    if objet == "porte_cle" and q.get("logo_face", "recto") == q.get("texte_face", "recto") == "recto"             and q.get("logo", "aucun") != "aucun":            # logo et nom cote a cote sur le porte-cle
        q["logo_taille"] = min(q.get("logo_taille", 14), 12)
        q["texte_taille"] = min(q.get("texte_taille", 5), 4.0)
        q["texte_pos"], q["logo_pos"], q["texte_dx"] = "d", "g", 0.0
    if objet == "porte_cle" and q.get("texte_face") == "verso":
        q["texte_taille"] = min(q.get("texte_taille", 5), 4.2)
    if objet == "support" and q.get("logo", "aucun") != "aucun":
        q["texte_taille"] = min(q.get("texte_taille", 5), 4.4)
        if q.get("logo_pos") in ("hg", "g", "bg") and q.get("texte_pos") in ("hg", "g", "bg"):
            q["texte_pos"] = "d"
        q["logo_taille"] = min(q.get("logo_taille", 26), 26 if q.get("logo", "").startswith("shw3dlab") else 16)
    if "identite" in m:
        q.update(m["identite"])
    elif exemple and objet == "presentoir":                 # un etablissement, pas une personne ; phrase de la variante
        q.update(m.get("exemple_presentoir") or {"nom": m["exemple"]["nom"]})
    elif exemple:
        q.update(m["exemple"])
    return q
