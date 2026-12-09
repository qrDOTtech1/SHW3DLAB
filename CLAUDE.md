# SHW 3DLAB : regles pour les sessions Claude

Steven et Hugo travaillent en meme temps, chacun avec sa session Claude, sur le meme depot.

- Lancer l'app : `Lancer SHW 3DLAB.bat` (dashboard http://127.0.0.1:8890). Structure : `atelier/README.md`.
- Avant de commencer : `git pull --no-rebase`. Ne jamais utiliser `git stash`, `--autostash`, `reset --hard`, `push --force`.
- `data/projets`, `data/images`, `data/bases` sont hors du depot de code : sauvegarde automatique sur la branche `donnees` via `.git-donnees`. Ne jamais les committer ici.
- Le code ne part que par tes commits. L'app se met a jour seule sur chaque poste si rien n'y est en cours.
- Petits commits frequents, poussés aussitot (`git pull --no-rebase`, puis `git push`), un sujet par commit. Annonce les fichiers que tu vas modifier.
- Avant de modifier un fichier partage (`atelier/meca.py`, `server/app.py`, `web/index.html`), fais un pull et garde la modification courte.
- Modifier un projet : editer `data/projets/<id>.json`, champ `donnees`. L'app ouverte l'applique toute seule en 2 s.
- Modifier le generateur d'un projet : creer une nouvelle version (`vX_Y.py`), garder l'ancienne en archive dans le catalogue.
- Code modifie : le bandeau "Nouveau code recu" de la fenetre Equipe recharge l'app.
- Imprimante : ne jamais envoyer de commande a la K2 SE (192.168.1.81). L'impression reste le bouton de l'utilisateur.

## SHW Agent Ary (dossier `ary/`) : l'agenda d'équipe, un AUTRE exécutable dans ce même dépôt

- Sources Rust + Tauri dans `ary/src-tauri`, interface dans `ary/ui`. Doc complète : `ary/README.md`. Il n'y a **aucune
  donnée de projet** dans le dépôt : Ary arrive neutre, chacun crée ses projets (données dans `%USERPROFILE%\.shw-ary`, jamais versionnées).
- Les `.exe` compilés sont dans `ary/bin` (+ `ary.json` : version et SHA-256). `atelier/noyau/ary_maj.py` les installe dans
  `%LOCALAPPDATA%\Programs\SHW Agent Ary` : au lancement de 3DLAB et à chaque mise à jour du code, l'Ary DÉJÀ installé suit
  (jamais une première installation en douce). Première installation : `python ary/installer_ary.py [--mcp]`.
- Pour le Claude de Hugo : `git pull --no-rebase` puis `python ary/installer_ary.py --mcp`. Ary **reprend tout seul l'équipe de
  SHW 3DLAB** (prénom, couleur, code d'équipe) : rien à faire si 3DLAB a déjà son équipe ; sinon `shw-agent-ary.exe --equipe Hugo <clé>`
  ou la mini-fenêtre Équipe.
- Ne committer les `.exe` de `ary/bin` que pour une vraie version (`python ary/release.py <target/release>` après `cargo build
  --release -j 2`, version montée dans `Cargo.toml` ET `tauri.conf.json`) : chaque exe pèse ~5 Mo dans l'historique de tout le monde.
- Le lien 3DLAB -> Ary est en LECTURE SEULE (`server/ext/ary.py` : `/api/ary/lien`, `/api/ary/impressions`, boucle locale seulement).
  Ary ne commande jamais une imprimante (règle de l'imprimante ci-dessus).
- Tests : `python tests/test_ary.py` (installation, mise à jour, route) et `cargo test --release --lib -j 2` dans `ary/src-tauri`
  (fusion d'équipe, lien local). Compiler avec `-j 2` : la RAM est partagée avec d'autres programmes du poste.

