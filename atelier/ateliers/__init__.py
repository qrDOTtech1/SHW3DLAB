"""ATELIERS : qui fabrique quoi, ou, avec quel stock.

    modele.py       les trois ateliers (Steven, Hugo, partenaire Nico), fiches editables, atelier du poste, stock par
                    atelier (migration des bobines, publication pour l'autre poste), machine -> atelier
    repartition.py  commande -> taches par atelier (capacites, stock, proximite du client) : prevu pour la boutique
    envoi.py        dossier d'envoi pour l'atelier partenaire Nico (fichiers, README, etiquette A6, zip, suivi manuel)

Python pur : aucune connexion reseau, aucune imprimante contactee (Nico n'est jamais contacte : tout est manuel).
"""
