"""RENTABILITE : le moteur de calcul de l'onglet Rentabilite de SHW 3DLAB.

Python pur, sans dependance au serveur ni a la geometrie : tout se teste hors ligne (tests/test_rentabilite.py).
Chaque fonction recoit l'etat de l'atelier (bobines, couts, historique, imprimantes) et la cle locale "rentabilite"
(candidats, idees, journal, hypotheses) et renvoie des dicts prets pour l'interface.

REGLE D'HONNETETE : aucun chiffre de marche, de vente ou de tendance n'est fabrique ici. Chaque montant porte sa
"nature" (voir modele.NATURES) : tranchage, mesure, saisie, calcul, hypothese, reglage, a_confirmer ou manquant.

    modele      structure de la cle "rentabilite", hypotheses, canaux de vente, imprimantes
    couts       cout horaire machine, cout d'un plateau, cout de revient complet d'une unite
    prix        frais de vente, net, prix plancher / conseille, lots, sensibilite, seuil de rentabilite
    journal     impressions, ventes et achats declares : taux d'echec reel, calage des temps, resultat
    stock       valeur du stock, couverture, reapprovisionnement, fins de bobine, accessoires
    production  parc d'imprimantes, capacite, remboursement, lot a lancer
    candidats   candidat boutique : analyse, liste de controle, classement, a pousser, idees
    calendrier  occasions (dates calculees par regle) et retro-planning
    boutique    liste prete a alimenter la future boutique (export JSON / CSV)
    mesures     lecture des tranchages reels (sortie/jobs) avec cache
    synthese    le tableau de bord complet en un appel
"""
