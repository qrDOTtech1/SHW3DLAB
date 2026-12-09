# Bambu A1 + AMS lite : mise en service (pour Hugo et son Claude)

Le pilote Bambu a été écrit d'après la doc publique (ha-bambulab, bambulabs_api, OpenBambuAPI, Bambu Studio) et testé
**uniquement contre un simulateur local**. Il n'a jamais parlé à une vraie A1 : c'est ton poste qui fait le premier essai.

## Côté imprimante
1. Écran → Réseau : noter l'**IP** et le **code d'accès** (8 caractères). Appareil : noter le **numéro de série**.
2. Activer le **mode LAN**, puis le **mode développeur** s'il existe sur ton firmware (sans lui, les firmwares récents
   refusent les commandes d'un logiciel tiers : l'app le signale et propose le repli « Bambu Connect »).

## Côté SHW 3DLAB
Onglet **Impression** → Ajouter une imprimante → Bambu Lab A1 → IP, n° de série, code, AMS lite → Activer la connexion → **Tester**.
Le test lit l'état et les 4 bobines de l'AMS sans rien imprimer. Le lancement passe toujours par
« Vérifier avant lancement » → recap → case « plateau vide » → confirmation.

Fichier à envoyer : un `.gcode.3mf` tranché pour l'A1 (Bambu Studio ou OrcaSlicer). Le tranchage automatique pour l'A1
depuis l'app **n'est pas encore fait** (aucun trancheur Bambu sur le poste de Steven).

## Pour le Claude de Hugo : ordre de vérification
Code : `atelier/impression/pilotes/bambu.py` (MQTT TLS 8883 + FTPS 990), `pilotes/tls.py`, `pilotes/mqtt.py`,
simulateur `atelier/impression/simulateurs/`, service `atelier/impression/service.py`, routes `server/ext/impression.py`.
1. **Connexion MQTT** (utilisateur `bblp`, mot de passe = code d'accès, certificat de l'imprimante) : premier point à valider.
2. **Lecture d'état** après `pushall` (l'A1 n'envoie que des champs modifiés, l'état est fusionné).
3. **AMS lite** : correspondance emplacements / `ams_mapping` (une entrée par filament du projet, -1 si non utilisé).
4. **Envoi FTPS** à la racine de la SD puis `project_file` avec `file:///sdcard/<fichier>` (repli `ftp:///` possible).
5. **Mode développeur / signature** : si l'imprimante exige une commande signée, le pilote le détecte et refuse proprement.
Les points non prouvés sont listés dans `etat()["incertitudes"]` et affichés dans l'onglet.
Tests : `python tests/test_impression.py` (simulateurs, aucune vraie imprimante). Corriger le pilote, ajouter un test qui
reproduit la vraie réponse de l'A1, committer avec un message clair (il s'affiche dans le changelog).

## Règles (de Steven)
Rien ne part vers une imprimante sans clic + confirmation. Pas d'interrogation d'une imprimante dont la connexion est coupée.
Le code d'accès ne sort jamais en clair (ni API, ni journal, ni git).

## Clic droit « Imprimer… » + réglages auto (chantier du 09/12)

- Sur le poste de Steven, ni Bambu Studio ni OrcaSlicer ne sont installés (volontairement) : l'A1 n'y est donc **jamais
  tranchée** (CuraEngine ne sait pas produire de `.gcode.3mf`). La fenêtre l'affiche comme « non compatible » avec la raison.
- Sur ton poste, `atelier/impression/trancheurs.py` détecte `Bambu Studio\bambu-studio.exe` (ou OrcaSlicer) dans Program
  Files, ou le chemin de la variable `SHW_BAMBU_STUDIO`. Il appelle :
  `bambu-studio.exe --slice 0 --load-settings "machine.json;process.json" --load-filaments "f1.json;f2.json" --outputdir <job> --export-3mf piece.gcode.3mf pieces.3mf`
  avec les profils officiels aplatis (téléchargés à la demande depuis GitHub, licence AGPL, jamais commités) + nos réglages.
  **Jamais essayé sur une vraie installation** : si la commande échoue, l'erreur du CLI s'affiche dans la fenêtre ; envoie-la.
- Multicolore AMS : chaque pièce = un objet du 3MF, filament attribué par `Metadata/model_settings.config` (clé `extruder`),
  dans l'ordre des couleurs choisies dans le stock. Vérifier sur ton A1 que les emplacements correspondent avant de lancer.
- Après chaque impression, onglet Impression → « Retours d'impression » : réussie / ratée + raison / note. Les retours vont
  dans `data/bases/reglages_impression/<poste>.json` (synchro). Le modèle appris s'active à 25 impressions notées par machine.
