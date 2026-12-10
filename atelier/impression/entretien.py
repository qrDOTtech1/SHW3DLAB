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
