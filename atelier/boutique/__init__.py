"""BOUTIQUE SHW3D (shw3d.pro) : le lien entre la boutique en ligne et les ateliers.

    shw3d.py   client de l'API atelier de la boutique, commande -> repartition (atelier/ateliers/repartition.py),
               reglages du configurateur -> reglages complets du moteur cartes_nfc, objets Creation 3D d'une commande.

Python pur : connexions SORTANTES vers la boutique seulement (cle ATELIER_API_KEY), aucune imprimante contactee.
Routes et fils de fond : server/ext/boutique_shw3d.py. Fenetre : web/boutique_shw3d.js (onglet Atelier).
"""
