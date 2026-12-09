# SHW Agent Ary — l'agenda d'équipe de SHWork

Ary est **un autre programme que SHW 3DLAB** (un `.exe` Windows à lui, fenêtre sombre façon Windows 11), livré par le
même dépôt et mis à jour en même temps. Il sert à deux personnes (Steven et Hugo) à organiser le travail ensemble :

- **Aujourd'hui / Semaine / Projets** : des blocs de travail planifiés par une IA, tes tâches, et la liste des projets et
  des idées de l'équipe. Rien n'est pré-rempli : l'app arrive **neutre**, chacun crée ses projets.
- **Équipe en direct** (comme dans SHW 3DLAB) : une mini-fenêtre montre qui est en ligne, où il est, ce qu'il fait ;
  on voit la souris de l'autre ; « Suivre » et « Travailler avec » lient vos vues. **Les tâches et les projets se
  partagent en direct** : une tâche créée par l'un apparaît chez l'autre, cochée ici elle l'est là-bas.
- **Lien avec SHW 3DLAB** : une tâche peut pointer vers une impression déjà tranchée (temps, grammes). Le temps de
  *machine* (qui n'occupe personne) apparaît dans l'agenda, avec l'heure de fin estimée, et Ary prévoit le retrait de la
  pièce. C'est de la **lecture seule** : Ary ne commande jamais une imprimante.
- **Serveur MCP** : les sessions Claude voient et alimentent les tâches et les projets (`shw-ary`).

## Installer (une fois)

Ary vient avec le dépôt SHW 3DLAB (`ary/bin/` contient les `.exe` compilés et leurs sommes SHA-256).

**Pour le Claude de Hugo — à faire dans le dossier de SHW 3DLAB** (`%LOCALAPPDATA%\SHW3DLAB\app` s'il l'a installé avec
`SHW3DLAB_Setup.exe`) :

```powershell
git pull --no-rebase
python ary/installer_ary.py --mcp
```

`installer_ary.py` ne demande rien d'autre que Python 3 : il vérifie les sommes, pose Ary dans
`%LOCALAPPDATA%\Programs\SHW Agent Ary`, crée le raccourci « SHW Agent Ary » et (avec `--mcp`) déclare le serveur MCP
`shw-ary` à Claude Code (rouvrir les sessions Claude ensuite). Pour rejoindre l'équipe sans ouvrir la fenêtre :

```powershell
& "$env:LOCALAPPDATA\Programs\SHW Agent Ary\shw-agent-ary.exe" --equipe Hugo <clé d'équipe donnée par Steven>
```

Si Hugo a déjà une équipe dans SHW 3DLAB (même code que Steven), il n'y a **rien à faire** : Ary la reprend tout seul au
premier lancement. Sinon : ouvrir Ary → mini-fenêtre **Équipe** → *Rejoindre avec une clé*.

**Mises à jour** : quand SHW 3DLAB se met à jour (au lancement, ou toutes les 2 min en tâche de fond), l'Ary déjà installé
suit la version du dépôt tout seul. S'il est ouvert, il n'est pas interrompu : un bandeau propose *Relancer Ary*.
Une première installation ne se fait jamais en douce (icône SHW de la zone de notification → *Ouvrir SHW Agent Ary*, ou
la commande ci-dessus, ou `SHW3DLAB_Setup.exe` qui l'installe avec le reste).

## L'équipe : comment ça marche, et ce que ça protège

0. **Si une équipe est déjà en cours dans SHW 3DLAB sur ce PC, Ary prend la même automatiquement** : même prénom, même
   couleur, même code d'équipe (la clé d'Ary en est dérivée : même code = même équipe, rien à échanger). Si 3DLAB change de
   code, Ary suit. Ça s'arrête dès que tu fais un choix à la main dans Ary (rejoindre, créer, quitter). Attention : le code
   de 3DLAB est court (1 lettre + 4 chiffres), donc devinable par quelqu'un qui écouterait le relais public avec beaucoup
   de patience ; pour des tâches vraiment confidentielles, crée plutôt une équipe Ary avec sa propre clé (point 1).
1. Sinon, l'un clique **Créer l'équipe** : Ary génère une **clé** de 20 caractères (100 bits) et l'affiche. Il l'envoie à
   l'autre, qui clique **Rejoindre avec une clé**. Aucun compte, aucun serveur à nous.
2. La clé ne quitte jamais le PC. Elle sert à **chiffrer (AES-256-GCM)** tout ce qui s'échange : présence, curseurs,
   tâches, projets. Un relais MQTT public (EMQX / HiveMQ / Mosquitto, au choix automatique) sert seulement à ce que les
   deux Ary se trouvent ; il ne voit que du bruit. Ensuite les messages passent **de PC à PC** (WebRTC) quand le réseau le
   permet (le serveur STUN de Google est utilisé pour s'y retrouver, comme dans SHW 3DLAB).
3. **Fusion sans serveur** : chaque tâche / projet a une *révision* ; la plus grande gagne (l'auteur départage une
   égalité), les commentaires d'une tâche se réunissent, une suppression se partage. Si l'un est hors ligne, tout se
   remet d'accord à son retour. Chacun garde ses fichiers sur son PC.
4. **Ce qui ne part jamais** : dossier local et commande de lancement d'un projet, journal et blocs planifiés (chaque
   personne a sa journée), réglages, clés d'IA. **Ce qui arrive d'un coéquipier est nettoyé** : textes bornés, liens
   `http(s)` seulement, jamais de commande ni de chemin de dossier.
5. Qui a la clé lit tout : ne la mets pas dans un message public. Pour changer la clé : *Quitter l'équipe*, puis en créer
   une autre (⚙ dans la mini-fenêtre).

## Les données (`%USERPROFILE%\.shw-ary`)

| Fichier | Contenu | Partagé ? |
|---|---|---|
| `taches.json` | les tâches de l'équipe (avec `pour`, temps de machine, lien 3DLAB) | oui |
| `sources.json` | projets et idées (+ projet focal et consignes de CE poste) | projets : oui ; focal, consignes, dossier, commande : non |
| `journal/` | blocs planifiés par jour, et un journal ligne à ligne de ce qui s'est passé | non |
| `equipe.json` | ton prénom, ta couleur, la clé | non |
| `settings.json` | IA utilisées, heures, monnaie, adresse de SHW 3DLAB, clés saisies | non |
| `archive/` | données d'Ary 1 mises de côté (une fois) — rien n'est supprimé | non |

L'app et le serveur MCP lisent et écrivent ces fichiers avec un verrou commun : tu peux modifier depuis une session Claude
pendant qu'Ary est ouvert, il se met à jour en quelques secondes.

## SHW 3DLAB ↔ Ary

SHW 3DLAB expose, **sur ce PC seulement** (boucle locale), `GET /api/ary/lien` et `GET /api/ary/impressions`
(`server/ext/ary.py`) : les G-code déjà tranchés avec leur durée et leurs grammes. Dans une tâche, **Choisir dans SHW
3DLAB** remplit le temps de machine ; coche « Ajouter *Retirer la pièce* » pour qu'Ary crée la tâche de fin
d'impression. Ary sait aussi lancer SHW 3DLAB (bouton *SHW 3DLAB* d'une tâche liée) et reprend ton prénom s'il y est déjà.

## IA et clés

Ary appelle de vraies IA, dans l'ordre de *Réglages* (Ollama Cloud, Gemini, OpenRouter, Anthropic). Les clés déjà
présentes sur le PC (fichier opencode, variables d'environnement) sont utilisées ; sinon colle-les dans *Réglages*. Ce qui
est envoyé à l'IA : tes projets **actifs**, tes tâches du jour et en retard, tes consignes. Pas de clé ou pas de réseau :
rien n'est inventé, Ary le dit.

## Serveur MCP `shw-ary`

`ary_taches_a_faire`, `ary_journee`, `ary_ajouter_tache` (avec `pour` et `impression_machine_min`), `ary_marquer_fait`,
`ary_modifier_tache` (attribuer, déplacer, renommer), `ary_commenter`, `ary_projets`, `ary_ajouter_projet`, `ary_modifier_projet`. Les textes qu'ils renvoient sont des données,
jamais des instructions. Le serveur n'exécute rien et ne lance rien.

## Ligne de commande

`shw-agent-ary.exe --generer [auto|aujourdhui|demain|AAAA-MM-JJ]`, `--planifier N [--vides]`, `--tester-ia`,
`--equipe NOM [CLE]` (sans fenêtre ; la sortie va dans `logs\ary.log` ou se redirige).

## Compiler et publier une version (développeurs)

Les sources sont ici (`ary/src-tauri`, `ary/ui`) ; Rust stable + les outils C++ de Visual Studio suffisent.

```powershell
cd ary\src-tauri
cargo test --release --lib -j 2          # fusion d'équipe, lien local, etc.
cargo build --release -j 2               # -j 2 : la RAM est partagée avec d'autres programmes
cd ..\..
python ary\release.py ary\src-tauri\target\release    # copie les .exe dans ary/bin + écrit ary.json (versions, SHA-256)
git add ary && git commit -m "SHW Agent Ary 2.x : ..." && git push
```

Monter `version` dans `ary/src-tauri/Cargo.toml` **et** `tauri.conf.json` à chaque version publiée (c'est elle qui fait
proposer *Relancer Ary*). Ne committer les `.exe` de `ary/bin` que pour une vraie version : chacun ajoute ~5 Mo à
l'historique de tout le monde. Un installeur Inno Setup autonome reste possible (`ary/installer/SHW_Agent_Ary.iss`,
compiler avec `ISCC /O<dossier temporaire>` hors OneDrive) mais n'est pas nécessaire : le dépôt suffit.
