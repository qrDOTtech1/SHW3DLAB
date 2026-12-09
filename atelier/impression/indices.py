"""INDICES D'IMPRESSION : ce qu'un generateur d'objet sait de la meilleure facon de l'imprimer.

Un generateur les attache a ce qu'il renvoie (cle "impression" de son dict d'infos, ou attribut metadata["impression"] du
maillage trimesh). L'onglet Impression les traduit ensuite en reglages reels pour CHAQUE imprimante (K2 SE, Bambu A1...).
Ce sont des intentions, independantes de la machine et du trancheur : jamais de parametre propre a un trancheur ici.

    from atelier.impression.indices import indices
    info["impression"] = indices(couche_mm=0.12, parois=4, remplissage_pct=100, premiere_couche_soignee=True,
                                 remarques="lame de 0.6 mm : 3 couches pleines")
"""
from __future__ import annotations

VOCABULAIRE = {
    "couche_mm": "hauteur de couche conseillee (0.08 a 0.28)",
    "parois": "nombre de perimetres",
    "remplissage_pct": "0 a 100",
    "motif_remplissage": "grille | gyroide | lignes | concentrique | nid_abeille",
    "dessus_dessous": "nombre de couches pleines dessus / dessous",
    "supports": "False | 'auto' | 'arbre' | 'plateau_seulement'",
    "bordure_mm": "largeur de bordure d'adherence (brim), 0 = aucune",
    "orientation": "'a_plat' | 'debout' | 'tel_quel' : l'objet est-il deja pose dans le bon sens",
    "matiere": "matiere conseillee : PLA | PLA+ | PETG | TPU | ABS",
    "premiere_couche_soignee": "True : premiere couche lente (lames fines, grandes surfaces visibles)",
    "lissage_dessus": "True : repassage (ironing) de la face superieure",
    "vitesse": "'normale' | 'lente' (petits details, ponts, pieces flexibles fines)",
    "joint": "'cache' | 'aligne' | 'aleatoire' : position de la couture",
    "couleurs": "liste [{'element': nom, 'role': 'corps' | 'detail' | 'texte'}] pour le multicolore (AMS / changement manuel)",
    "changement_couleur_z": "liste de hauteurs (mm) ou changer de filament quand l'objet est d'une seule piece",
    "pauses": "liste de pauses pour POSER un objet pendant l'impression (pastille NFC, aimant, ecrou), repere de la piece "
              "posee a plat : [{'z_mm', 'type': 'insertion', 'objet', 'message', 'logement': {'z_bas', 'z_haut', "
              "'epaisseur'}}] ; inserees automatiquement au tranchage (atelier/impression/pauses.py)",
    "precision": "'fonctionnelle' : jeux et emboitements a respecter (compensation dimensionnelle), sinon 'visuelle'",
    "remarques": "phrase courte affichee a l'utilisateur",
}


def indices(**kw) -> dict:
    """Valide les cles (une faute de frappe ne doit pas etre ignoree en silence) et renvoie le dict."""
    inconnues = [k for k in kw if k not in VOCABULAIRE]
    if inconnues:
        raise KeyError(f"indice(s) d'impression inconnu(s) : {inconnues} ; connus : {sorted(VOCABULAIRE)}")
    return dict(kw)
