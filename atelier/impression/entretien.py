"""ENTRETIEN DES MACHINES : petits rappels et tutos, sur le ton d'un presentateur automobile britannique tres sur de
lui. Les rappels tombent d'apres le nombre d'impressions lancees sur la machine (journal d'impression) ; rien n'est
envoye a l'imprimante, ce sont des conseils affiches dans le recapitulatif de preparation.
"""
from __future__ import annotations

# (tous les N lancements, titre, texte du tuto). Les textes sont des gestes generiques et prudents : machine eteinte
# et froide pour tout ce qui touche la mecanique.
TACHES = {
    "commun": [
        (5, "Plateau : un coup d’alcool",
         "Des traces de doigts sur un plateau, c’est comme mettre du gasoil dans une Ferrari : techniquement ça coule, "
         "moralement c’est un crime. Plateau froid, alcool isopropylique sur un chiffon sans peluche, on essuie, on ne "
         "touche plus. Une fois par semaine : eau chaude + liquide vaisselle, rinçage, séchage. Voilà. Puissance."),
        (20, "Buse : inspection",
         "Regarde la buse avec une lampe. Si elle porte une perruque de plastique cramé, ce n’est pas du caractère, c’est "
         "de la négligence. Chauffe à la température du filament, brosse laiton douce, JAMAIS de brosse acier sur une "
         "buse laiton. Si le filament sort en tire-bouchon : petit nettoyage à froid (cold pull) avant d’accuser le "
         "trancheur."),
        (50, "Courroies et visserie",
         "Machine éteinte. Pince une courroie : elle doit vibrer comme une corde de basse, pas comme un élastique de "
         "bureau. Un tour sur les vis accessibles du châssis, sans forcer comme un gorille. Les vibrations desserrent "
         "tout ; c’est la physique, pas un complot."),
        (100, "Grand entretien",
         "Cent impressions. Félicitations, ta machine a plus de kilomètres que la plupart des voitures de dimanche. "
         "Machine froide et débranchée : aspirateur dans le châssis, contrôle des câbles qui frottent, ventilateurs "
         "dépoussiérés, buse à remplacer si les angles s’arrondissent. Elle te remerciera en ne ratant pas la pièce "
         "de 9 h."),
    ],
    "creality_k2": [
        (50, "K2 SE : guides et tiges",
         "CoreXY, donc tout glisse. Machine éteinte, on essuie les tiges et guides avec un chiffon sec, puis un "
         "film très fin de graisse ou d’huile adaptée (celle conseillée par Creality). Une couche fine. Pas une "
         "marinade. Puis quelques allers-retours à la main pour répartir."),
    ],
    "bambu": [
        (30, "A1 : raclette et goulotte",
         "La petite raclette à gauche essuie la buse après chaque purge. Si elle est encroûtée, elle essuie comme une "
         "éponge à vaisselle de 1987. Machine froide : retire les déchets de la goulotte, nettoie ou change la raclette "
         "(pièce d’usure Bambu)."),
        (50, "A1 : axe Y et rail",
         "Le plateau de l’A1 fait des allers-retours toute la journée, comme un commercial sur l’A6. Machine éteinte, "
         "nettoie le rail Y et le rail X ; lubrifie seulement là où le guide Bambu Lab le prévoit. Ne joue pas au "
         "mécanicien inventif."),
    ],
}


def rappels(journal, imp: dict, pilote: str) -> dict:
    """{"impressions": n, "a_faire": [{titre, texte, tous_les, dans}], "tutos": [...toutes les taches...]}.
    Une tache est « a faire » quand le nombre d'impressions lancees atteint un multiple de sa periode (a 1 pres)."""
    n = len([e for e in journal.lire(10 ** 6, imprimante=imp.get("id")) if e.get("genre") == "lancement"])
    taches = TACHES["commun"] + TACHES.get(pilote, [])
    tutos, a_faire = [], []
    for periode, titre, texte in taches:
        reste = periode - (n % periode) if n % periode else 0
        t = {"titre": titre, "texte": texte, "tous_les": periode, "dans": reste}
        tutos.append(t)
        if n and (n % periode == 0 or reste == 1):
            a_faire.append(t)
    return {"impressions": n, "a_faire": a_faire, "tutos": tutos}


# =====================================================================================================================
# CARNET D'ENTRETIEN PAR MACHINE (chantier 3) : compteurs, tableau par modele, rappels « Fait / Plus tard », tutos.
#
# Compteurs calcules a la lecture, sans minuterie :
#   impressions = lancements du journal d'impression (genre « lancement ») ;
#   heures      = duree des impressions suivies (suivi.py : fin - debut, en cours comptees jusqu'a maintenant) ;
#   metres      = grammes prevus des impressions suivies, ramenes a la proportion imprimee (facteur), convertis en metres
#                 de fil 1,75 mm (PLA 1,24 g/cm3 -> ~2,98 g/m ; c'est une ESTIMATION, dite comme telle).
# Une tache est due quand UN de ses intervalles (heures OU impressions OU jours) est atteint depuis le dernier « Fait ».
# Les textes sont originaux, « facon » presentateur auto britannique : ce n'est pas lui, et les etapes restent exactes.
# Rien n'est jamais envoye a l'imprimante : ce sont des conseils.
# =====================================================================================================================
import json as _json
import math as _math
import threading as _threading
import time as _time
from pathlib import Path as _Path

G_PAR_METRE = 1.24 * _math.pi * (0.175 / 2) ** 2 * 100      # ~2,98 g par metre de fil 1,75 mm (PLA)
BIENTOT = 0.85                                              # a 85 % d'un intervalle : « bientot »
PLUS_TARD_S = 3 * 86400                                     # « Plus tard » repousse le rappel de 3 jours

SRC_BAMBU = {"titre": "Bambu Lab Wiki : A1, maintenance", "url": "https://wiki.bambulab.com/en/a1/maintenance"}
SRC_BAMBU_FW = {"titre": "Bambu Lab Wiki : firmware A1", "url": "https://wiki.bambulab.com/en/a1/manual/a1-firmware-release-history"}
SRC_CREA = {"titre": "Creality Wiki : série K2, entretien", "url": "https://wiki.creality.com/en/k2-flagship-series"}
SRC_CREA_FW = {"titre": "Creality : téléchargements / firmware", "url": "https://www.creality.com/pages/download"}
SRC_FIL = {"titre": "Fiches techniques fabricants de filament (séchage)", "url": "https://wiki.bambulab.com/en/filament-acc/filament/dry-filament"}

TOUTES = ("k2", "a1")


def _t(id, titre, modeles, intervalle, materiel, duree, intro, etapes, fin, sources, chaud=False):
    return {"id": id, "titre": titre, "modeles": list(modeles), "intervalle": intervalle, "materiel": materiel,
            "duree_min": duree, "chaud": chaud, "intro": intro, "etapes": etapes, "conclusion": fin, "sources": sources}


CARNET = [
    _t("plateau", "Plateau PEI : dégraissage", TOUTES, {"impressions": 10, "jours": 7},
       ["Alcool isopropylique 90 % ou plus", "Chiffon microfibre sans peluche", "Liquide vaisselle + eau chaude (lavage hebdo)"], 5,
       "Le plateau, c’est la piste de Dunsfold de ta machine. Et toi, tu l’as recouverte de traces de doigts. Bravo. "
       "Un plateau gras, c’est une première couche qui décolle, une pièce qui part en voyage et toi qui cries sur un objet "
       "inanimé à 3 h du matin. Ça m’est arrivé. Plusieurs fois. Avec du panache.",
       ["Attends que le plateau soit FROID (moins de 35 °C) : de l’alcool sur un plateau chaud, c’est un mauvais plan.",
        "Retire la plaque magnétique et pose-la à plat sur une surface propre.",
        "Une fois par semaine : lave-la à l’eau chaude avec quelques gouttes de liquide vaisselle, frotte avec une éponge douce (côté non abrasif).",
        "Rince abondamment pour ne laisser aucun savon, puis sèche avec un chiffon propre.",
        "Entre deux lavages : alcool isopropylique sur le chiffon (pas directement sur la plaque), essuie toute la surface.",
        "Tiens la plaque par les bords à partir de maintenant. Les doigts, c’est du sébum. Le sébum, c’est l’ennemi.",
        "Repose la plaque bien à plat, contre les ergots arrière, sans débris dessous."],
       "Et voilà : un plateau propre comme une Aston fraîchement cirée. La première couche colle. POWEEEER.",
       [SRC_BAMBU, SRC_CREA]),
    _t("buse_raclette", "Buse et raclette : nettoyage", TOUTES, {"heures": 50, "impressions": 30, "jours": 30},
       ["Brosse en LAITON doux (jamais d’acier sur une buse laiton)", "Pince brucelles", "Gants résistants à la chaleur", "Pièce de rechange : raclette silicone (A1) si usée"], 10,
       "La buse est la plus petite pièce de la machine et pourtant c’est elle qui fait tout le travail. Comme un "
       "hamster qui ferait tourner une centrale électrique. Et quand elle se couvre d’une perruque de plastique cramé, "
       "c’est la qualité de surface qui prend cher.",
       ["Chauffe la buse à la température du dernier filament depuis l’écran de la machine (ex. 220 °C pour du PLA).",
        "ATTENTION : la buse est brûlante. Gants, et aucune partie du corps sous la tête.",
        "Brosse doucement la buse avec la brosse laiton, de haut en bas, pour décoller les résidus.",
        "Retire les gros morceaux à la pince brucelles, jamais avec les doigts.",
        "Laisse refroidir la buse sous 50 °C, puis éteins la machine.",
        "A1 : inspecte la raclette silicone et la goulotte de purge ; vide les déchets ; si la raclette est déchirée ou encroûtée, remplace-la.",
        "K2 SE : nettoie la zone d’essuyage/purge à l’arrière du plateau et vide les chutes.",
        "Si le fil sort en tire-bouchon ou sous-extrude : fais un nettoyage à froid (cold pull) selon le wiki du fabricant."],
       "Buse propre, raclette fraîche. Ta machine a de nouveau la mâchoire carrée.",
       [SRC_BAMBU, SRC_CREA]),
    _t("graissage_k2", "K2 SE : tiges, guides et vis Z", ("k2",), {"heures": 300, "jours": 90},
       ["Graisse/huile conseillée par Creality (fournie ou lithium/PTFE légère)", "Chiffons sans peluche", "Gants nitrile"], 20,
       "Le CoreXY, c’est de la mécanique de précision : tout glisse, tout file, tout est magnifique. Jusqu’au jour où "
       "les guides sont secs et la machine se met à grincer comme une Rover 75 dans un parking à étages.",
       ["Éteins la machine ET débranche-la. Attends que tout soit froid.",
        "Déplace doucement la tête à la main pour accéder à toute la longueur des tiges/guides X et Y.",
        "Essuie chaque tige/guide avec un chiffon sec pour retirer la vieille graisse et la poussière.",
        "Dépose une TOUTE petite quantité de graisse sur le chiffon ou le doigt ganté, puis applique un film fin sur la tige. Fin. Pas une marinade.",
        "Vis de l’axe Z : même principe, un film fin sur le filetage, en essuyant l’excès.",
        "Fais faire plusieurs allers-retours complets à la main pour répartir.",
        "Essuie tout surplus visible (il attrape la poussière), rebranche, puis lance un déplacement d’origine depuis l’écran."],
       "Ça glisse comme sur du verglas, mais dans le bon sens. Magnifique.",
       [SRC_CREA]),
    _t("graissage_a1", "A1 : rails X/Y et vis Z", ("a1",), {"heures": 200, "jours": 90},
       ["Graisse fournie par Bambu Lab (ou celle indiquée par le wiki)", "Chiffons sans peluche", "Gants nitrile"], 20,
       "Le plateau de l’A1 fait des allers-retours toute la journée, comme un commercial sur une rocade. Un jour, il "
       "mérite un peu d’amour. Pas une vidange complète, hein : de l’amour, en petites quantités.",
       ["Éteins la machine et débranche-la. Tout doit être froid.",
        "Pousse doucement le plateau d’avant en arrière pour exposer le rail Y.",
        "Essuie le rail Y et le rail X avec un chiffon sec.",
        "Applique un film fin de graisse UNIQUEMENT aux endroits indiqués par le wiki Bambu Lab (rails et vis Z), pas sur les courroies.",
        "Fais tourner/déplacer les axes à la main plusieurs fois pour répartir.",
        "Essuie l’excès, rebranche, et lance un auto-test depuis l’écran pour vérifier que tout bouge sans bruit."],
       "Silencieuse, fluide, presque arrogante. Comme il se doit.",
       [SRC_BAMBU]),
    _t("courroies", "Courroies : tension et état", TOUTES, {"heures": 200, "jours": 60},
       ["Lampe", "Clé/outil de tension fourni avec la machine", "Smartphone (appli de fréquence) en option"], 10,
       "Une courroie détendue, c’est une suspension molle : tout flotte, les angles sont flous et les cercles "
       "deviennent des patates. Personne ne veut imprimer des patates. Sauf les fans de patates.",
       ["Éteins et débranche la machine.",
        "Inspecte toute la longueur de chaque courroie à la lampe : dents abîmées, effilochage, trace de frottement = à remplacer.",
        "Pince la courroie au milieu de sa longueur : elle doit être ferme, comme une corde de basse, pas un élastique.",
        "Si la tension est faible ou différente entre les deux courroies (CoreXY), règle-la avec le tendeur prévu, selon la procédure du wiki.",
        "Ne serre jamais « à fond » : une courroie trop tendue use les roulements des moteurs.",
        "Rebranche et lance la calibration de résonance (voir la tâche calibration) après tout réglage."],
       "Tension parfaite. Les cercles redeviennent ronds. La civilisation est sauvée.",
       [SRC_BAMBU, SRC_CREA]),
    _t("serrages", "Visserie et serrages", TOUTES, {"heures": 300, "jours": 90},
       ["Clés Allen fournies", "Tournevis"], 15,
       "Les vibrations desserrent tout. Ce n’est pas un complot, c’est de la physique. Et la physique, contrairement "
       "à moi, ne fait jamais d’erreur.",
       ["Éteins et débranche la machine.",
        "Fais le tour des vis accessibles du châssis, du portique et de la tête.",
        "Resserre au contact, puis un léger quart de tour maximum. Tu n’es pas un gorille, c’est de l’aluminium.",
        "Vérifie que le portique ne bouge pas quand tu le secoues doucement à la main.",
        "Contrôle que les câbles ne frottent pas sur une pièce mobile et que les connecteurs sont bien enfoncés."],
       "Tout est serré, rien ne claque. Une machine bien boulonnée est une machine heureuse.",
       [SRC_BAMBU, SRC_CREA]),
    _t("ventilateurs", "Ventilateurs et filtre", TOUTES, {"heures": 300, "jours": 90},
       ["Pinceau souple", "Bombe d’air sec (tenue droite)", "Filtre de rechange (K2 SE si équipée)"], 15,
       "Un ventilateur plein de poussière, c’est un moteur qui respire à travers une chaussette. Ça chauffe, ça "
       "souffle mal, et ça finit en buse bouchée ou en carte mère qui fait la tête.",
       ["Éteins et débranche la machine. Attends que la tête soit froide.",
        "Bloque l’hélice d’un doigt avant de souffler : la faire tourner trop vite à l’air comprimé peut l’abîmer.",
        "Dépoussière au pinceau puis à l’air sec le ventilateur de refroidissement de pièce, celui du bloc de chauffe et ceux de l’électronique.",
        "K2 SE : contrôle le filtre de l’enceinte ; remplace-le s’il est saturé (intervalle selon Creality).",
        "Vérifie qu’aucun fil de plastique n’est enroulé autour d’un axe d’hélice.",
        "Rebranche et écoute : un ventilateur qui claque ou siffle est à remplacer."],
       "Ça respire à nouveau. Comme un V12 avec un filtre à air neuf. Enfin, en plus petit. Beaucoup plus petit.",
       [SRC_BAMBU, SRC_CREA]),
    _t("extrudeur", "Extrudeur : engrenages", TOUTES, {"heures": 400, "jours": 120},
       ["Brosse à dents propre", "Pince brucelles", "Lampe"], 20,
       "Les engrenages de l’extrudeur mordent le filament des milliers de fois par heure. Et comme tous ceux qui "
       "mangent beaucoup, ils laissent des miettes.",
       ["Retire le filament depuis l’écran (déchargement), puis éteins et débranche la machine.",
        "Ouvre le capot/levier d’accès à l’extrudeur selon le wiki du modèle.",
        "Brosse les dents des engrenages pour retirer la poudre de plastique.",
        "Retire les débris à la pince, souffle doucement.",
        "Vérifie que les dents ne sont pas usées ou lisses ; si c’est le cas, commande la pièce d’origine.",
        "Referme, rebranche, recharge le filament et fais une petite extrusion de test."],
       "Les engrenages mordent à nouveau comme un terrier. Grip maximal.",
       [SRC_BAMBU, SRC_CREA]),
    _t("buse_change", "Buse : remplacement", TOUTES, {"heures": 1000, "jours": 365},
       ["Buse de rechange du même diamètre (pièce d’origine)", "Clé/outil de buse fourni", "Gants résistants à la chaleur"], 20,
       "Une buse en laiton s’use. Lentement avec du PLA (plusieurs kilos), très vite avec les filaments chargés "
       "(carbone, verre, pailletés : parfois quelques centaines de grammes). Quand les angles s’arrondissent et que "
       "les détails fins deviennent flous, ce n’est pas toi. Enfin, si : tu as oublié la buse.",
       ["Repère : laiton ≈ 2 à 5 kg de PLA/PETG ; filaments abrasifs = buse acier trempé obligatoire.",
        "Suis la procédure du wiki de TON modèle : A1 (buse à changement rapide, machine froide) ; K2 SE (procédure Creality, selon la tête).",
        "Ne force jamais sur un bloc de chauffe chaud sans le maintenir : risque de casser le capteur ou les fils.",
        "Machine refroidie et débranchée pour les buses à changement rapide ; respecte les gants si la procédure demande la chaleur.",
        "Déclare la nouvelle buse dans la machine si elle le demande (diamètre, matière).",
        "Après remplacement : calibration du décalage Z / auto-test, puis calibration de flux."],
       "Buse neuve, détails au cordeau. Tu croiras avoir acheté une machine neuve. Tu n’as pas acheté de machine neuve.",
       [SRC_BAMBU, SRC_CREA]),
    _t("ptfe", "Tube PTFE : contrôle", TOUTES, {"heures": 500, "jours": 180},
       ["Coupe-tube PTFE (coupe droite)", "Tube PTFE de rechange au bon diamètre"], 15,
       "Le tube PTFE, c’est l’autoroute du filament. Et comme sur l’autoroute, au bout d’un moment, il y a des "
       "nids-de-poule.",
       ["Décharge le filament, éteins et débranche la machine.",
        "Retire le tube de son raccord (bague à pousser, puis tirer le tube).",
        "Inspecte les extrémités : déformées, brunies ou ovalisées = recoupe proprement 1 à 2 mm, bien droit, ou remplace.",
        "Vérifie qu’il n’y a pas de pli serré sur le trajet.",
        "Réinsère jusqu’en butée, sans jeu."],
       "Un PTFE net, c’est un filament qui glisse comme une limousine. Aucun accroc.",
       [SRC_BAMBU, SRC_CREA]),
    _t("firmware", "Firmware : vérifier les mises à jour", TOUTES, {"jours": 30},
       ["Connexion internet (appli constructeur ou écran de la machine)"], 10,
       "Les ingénieurs passent leurs nuits à corriger des choses. Le moins que tu puisses faire, c’est appuyer sur un "
       "bouton. Avec la confiance d’un homme qui ne lit jamais les notes de version.",
       ["Lis quand même les notes de version : certaines changent le mode LAN ou demandent le mode développeur (A1).",
        "Ne mets JAMAIS à jour pendant une impression.",
        "Lance la mise à jour depuis l’écran ou l’appli officielle, imprimante branchée et réseau stable.",
        "Ne coupe pas le courant pendant la mise à jour.",
        "Après mise à jour : vérifie ici que la connexion de 3DLAB fonctionne toujours (bouton Tester)."],
       "Firmware à jour. Ta machine connaît maintenant des choses que tu ignores. Comme toujours.",
       [SRC_BAMBU_FW, SRC_CREA_FW]),
    _t("sechage", "Filament : séchage", TOUTES, {"jours": 14, "impressions": 40},
       ["Séchoir à filament ou plateau chauffant + boîte (selon fabricant)", "Sachets dessicants", "Boîte/sac hermétique"], 10,
       "Le filament boit l’humidité de l’air comme un pilote boit le champagne sur le podium. Résultat : craquements, "
       "fils, bulles et surfaces rugueuses. Le filament humide, c’est le diesel des filaments.",
       ["Signes d’humidité : petits craquements à l’extrusion, fils, surface mate ou bulleuse.",
        "Sèche selon la fiche du fabricant (repères usuels : PLA ~50 °C, PETG ~65 °C, TPU ~55 °C, quelques heures).",
        "Ne dépasse jamais la température de ramollissement indiquée : une bobine fondue, c’est une sculpture, pas un filament.",
        "Range ensuite la bobine en boîte hermétique avec dessicant.",
        "AMS lite : il n’est pas étanche, ne laisse pas une bobine sensible dessus des semaines."],
       "Filament sec, surfaces lisses, zéro craquement. Le silence de l’excellence.",
       [SRC_FIL]),
    _t("calibration", "Calibrations : flux et résonance", TOUTES, {"heures": 150, "jours": 60},
       ["Rien de spécial : la machine fait le travail", "Un plateau propre (fais d’abord la tâche plateau)"], 20,
       "La calibration, c’est l’alignement de la voiture. Personne n’en parle, tout le monde en profite. Et si tu "
       "changes de buse, de courroie ou de filament, c’est OBLIGATOIRE. Je l’ai dit en majuscules, donc c’est vrai.",
       ["Plateau propre et vide, buse propre.",
        "Lance l’auto-test/calibration depuis l’écran : nivellement, résonance (compensation des vibrations), décalage Z.",
        "A1 : depuis Bambu Studio ou l’écran, cochez nivellement + calibration des vibrations ; la calibration de flux se fait par filament.",
        "K2 SE : l’auto-test Creality (option « auto-test » de 3DLAB, activée par défaut) couvre nivellement et résonance ; la calibration de flux se fait par filament dans le trancheur.",
        "Refais la calibration de flux à chaque nouvelle marque/type de filament.",
        "Ne touche pas la machine pendant la calibration de résonance : elle secoue, c’est normal."],
       "Calibrée au millimètre. Enfin, au centième. Sois précis, on n’est pas des sauvages.",
       [SRC_BAMBU, SRC_CREA]),
]
CARNET_PAR_ID = {t["id"]: t for t in CARNET}


def famille(imp: dict) -> str:
    """Modele d'imprimante -> cle du carnet ('k2' ou 'a1')."""
    m = str((imp or {}).get("modele") or "")
    return "a1" if m.startswith("bambu") else "k2"


def taches(fam: str) -> list:
    return [t for t in CARNET if fam in t["modeles"]]


def compteurs(journal, suivi_donnees: dict | None, iid: str, depuis: float = 0.0, maintenant: float | None = None) -> dict:
    """{impressions, heures, metres, grammes} pour une imprimante, a partir de `depuis` (timestamp)."""
    maintenant = _time.time() if maintenant is None else maintenant
    n = 0
    if journal is not None:
        n = sum(1 for e in journal.lire(10 ** 6, imprimante=iid)
                if e.get("genre") == "lancement" and float(e.get("ts") or 0) >= depuis)
    sec, grammes = 0.0, 0.0
    d = suivi_donnees or {}
    fiches = list(d.get("fini") or []) + list((d.get("en_cours") or {}).values())
    for f in fiches:
        if not isinstance(f, dict) or f.get("imprimante") != iid:
            continue
        deb = float(f.get("debut") or 0)
        fin = float(f.get("fin") or maintenant) if f.get("statut") != "en_cours" else maintenant
        if not deb or fin <= depuis:
            continue
        sec += max(0.0, min(fin, maintenant) - max(deb, depuis))
        facteur = f.get("facteur")
        if facteur is None:
            facteur = 1.0 if f.get("statut") == "terminee" else (float(f.get("progression") or 0) / 100.0)
        g = sum(float(b.get("grammes") or 0) for b in (f.get("besoins") or []) if isinstance(b, dict))
        grammes += g * max(0.0, min(1.0, float(facteur)))
    return {"impressions": n, "heures": round(sec / 3600, 2), "grammes": round(grammes, 1),
            "metres": round(grammes / G_PAR_METRE, 1)}


class Carnet:
    """<DATA>/entretien_machines.json : {iid: {tache: {"fait": ts, "plus_tard": ts}}, "_debut": {iid: ts}}."""

    def __init__(self, data, journal=None):
        self.fichier = _Path(data) / "entretien_machines.json"
        self.journal = journal
        self._verrou = _threading.RLock()

    def _lire(self) -> dict:
        try:
            d = _json.loads(self.fichier.read_text(encoding="utf8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _ecrire(self, d: dict):
        self.fichier.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.fichier.with_suffix(".tmp")
        tmp.write_text(_json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")
        tmp.replace(self.fichier)

    def _debut(self, d: dict, iid: str, maintenant: float) -> float:
        """Point de depart des jours quand une tache n'a jamais ete faite : 1er lancement connu, sinon 1re vue."""
        deb = d.setdefault("_debut", {})
        if iid not in deb:
            t0 = maintenant
            if self.journal is not None:
                ts = [float(e.get("ts") or 0) for e in self.journal.lire(10 ** 6, imprimante=iid) if e.get("ts")]
                if ts:
                    t0 = min(ts)
            deb[iid] = t0
            self._ecrire(d)
        return float(deb[iid])

    def etat(self, imp: dict, suivi_donnees: dict | None = None, maintenant: float | None = None) -> dict:
        maintenant = _time.time() if maintenant is None else maintenant
        iid = imp["id"]
        with self._verrou:
            d = self._lire()
            t0 = self._debut(d, iid, maintenant)
            m = d.get(iid) or {}
        total = compteurs(self.journal, suivi_donnees, iid, 0.0, maintenant)
        out = []
        for t in taches(famille(imp)):
            r = m.get(t["id"]) or {}
            depuis = float(r.get("fait") or t0)
            c = compteurs(self.journal, suivi_donnees, iid, depuis, maintenant)
            c["jours"] = round((maintenant - depuis) / 86400, 1)
            ratios = {k: c[k] / v for k, v in t["intervalle"].items() if v}
            cle, ratio = max(ratios.items(), key=lambda kv: kv[1]) if ratios else (None, 0.0)
            reporte = float(r.get("plus_tard") or 0) > maintenant
            statut = "du" if ratio >= 1 else "bientot" if ratio >= BIENTOT else "ok"
            out.append({**{k: t[k] for k in ("id", "titre", "intervalle", "duree_min")},
                        "depuis": c, "ratio": round(ratio, 3), "critere": cle, "statut": statut,
                        "reporte_jusqu": r.get("plus_tard") if reporte else None, "fait_le": r.get("fait"),
                        "a_signaler": statut == "du" and not reporte})
        out.sort(key=lambda x: -x["ratio"])
        return {"imprimante": iid, "nom": imp.get("nom"), "famille": famille(imp), "compteurs": total,
                "taches": out, "dues": sum(1 for x in out if x["a_signaler"])}

    def _marquer(self, imp: dict, tache: str, cle: str, valeur: float, action: str):
        if tache not in CARNET_PAR_ID or famille(imp) not in CARNET_PAR_ID[tache]["modeles"]:
            raise ValueError(f"tâche inconnue pour cette machine : {tache!r}")
        with self._verrou:
            d = self._lire()
            r = d.setdefault(imp["id"], {}).setdefault(tache, {})
            r[cle] = valeur
            if cle == "fait":
                r.pop("plus_tard", None)
            self._ecrire(d)
        if self.journal is not None:
            self.journal.ecrire("entretien", imp, tache=tache, titre=CARNET_PAR_ID[tache]["titre"], action=action)
        return r

    def fait(self, imp: dict, tache: str, maintenant: float | None = None):
        return self._marquer(imp, tache, "fait", _time.time() if maintenant is None else maintenant, "fait")

    def plus_tard(self, imp: dict, tache: str, maintenant: float | None = None):
        m = _time.time() if maintenant is None else maintenant
        return self._marquer(imp, tache, "plus_tard", m + PLUS_TARD_S, "plus_tard")
