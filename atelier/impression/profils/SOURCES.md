# Profils officiels des trancheurs : sources et licence

| Machine | Depot | Dossier | Licence |
|---|---|---|---|
| Bambu Lab A1 (+ AMS lite) | https://github.com/bambulab/BambuStudio (master) | resources/profiles/BBL | AGPL-3.0 |
| Creality K2 SE | https://github.com/SoftFever/OrcaSlicer (main) | resources/profiles/Creality | AGPL-3.0 |

Le depot SHW 3DLAB n'est pas sous AGPL : les fichiers JSON ne sont **pas** commites. `atelier/impression/profils_officiels.py`
les telecharge a la demande (fichiers utiles + leurs parents `inherits`) dans `profils/cache/` (ignore par git) :

    python -m atelier.impression.profils_officiels      # ou bouton "Telecharger les profils officiels" de la fenetre Imprimer

Seul `qualites_officielles.json` est versionne : des **valeurs** relevees (hauteur de couche, parois, vitesses...) avec le
chemin du fichier d'origine, pas le texte des profils.

Qualites retenues : Brouillon 0.28 / Standard 0.20 / Fine 0.12 / Vitrine 0.08 mm (presets A1 « Extra Draft », « Standard »,
« Fine », « Extra Fine »). Pour la K2 SE, OrcaSlicer ne publie que 0.16 / 0.20 / 0.24 : brouillon part du 0.24, fine et
vitrine du 0.16, la hauteur de couche est ensuite fixee par `reglages.QUALITES`.
