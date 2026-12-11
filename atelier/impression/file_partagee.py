"""FILE D'ATTENTE PARTAGEE entre les ateliers (Steven : K2 SE ; Hugo : A1 + AMS lite).

Partage : data/bases/file_impression/<poste>.json, mis en commun par la synchro existante (.git-donnees). Comme la
collecte, CHAQUE POSTE N'ECRIT QUE SON FICHIER (aucun conflit git possible) ; la lecture fusionne tous les fichiers.
Un fichier contient :
  - "machines" : les imprimantes du poste (capacites + disponibilite publiee) ;
  - "pieces"   : les pieces que CE poste a mises en file ;
  - "prises"   : les taches que CE poste a prises (verrou).

Verrou : prendre une tache ecrit une prise datee. Sur un meme poste, un verrou de fil d'execution + relecture empeche
le double lancement. Entre deux postes (synchro toutes les ~2 min), si deux prises se croisent, la regle est
DETERMINISTE et la meme partout : la prise la plus ancienne gagne (egalite : nom de poste). Le poste perdant voit
« prise par X » et rend sa prise tout seul a la lecture suivante ; son bouton de lancement disparait.

Attribution : chaque piece en attente recoit la machine libre la mieux adaptee : multicolore -> machine a AMS avec assez
d'emplacements ; sinon la plus rapide (temps estime / vitesse relative) ; la piece doit tenir dans le volume. Les pieces
multicolores sont servies d'abord (l'AMS ne doit pas etre occupe par une piece monochrome qui pouvait aller ailleurs).

Le lancement reste MANUEL sur le poste qui a la machine (parcours existant preparer -> jeton -> confirmation + plateau
vide). Ce module ne parle a aucune imprimante.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from atelier.impression.collecte import poste_local

# Vitesse relative de production (profils officiels : K2 SE 600 mm/s, accel. 20 000 ; A1 500 mm/s, accel. 10 000).
# Sert seulement a departager deux machines libres et compatibles ; le tranchage reel donne ensuite le vrai temps.
VITESSE = {"creality_k2se": 1.0, "bambu_a1": 0.85}
PERIME_S = 15 * 60                      # machine sans nouvelles depuis 15 min : encore proposee, mais signalee
ETATS_PIECE = ("attente", "annulee")
ETATS_PRISE = ("en_cours", "lancee", "terminee", "rendue")
ACTIVES = ("en_cours", "lancee", "terminee")


class Refus(ValueError):
    def __init__(self, statut: int, message: str):
        super().__init__(message)
        self.statut, self.message = statut, message


def tient(dims, vol, marge: float = 6.0) -> bool:
    if not dims or not vol:
        return True
    xy, vxy = sorted(dims[:2]), sorted(vol[:2])
    return xy[0] <= vxy[0] - marge and xy[1] <= vxy[1] - marge and dims[2] <= vol[2]


class FilePartagee:
    def __init__(self, dossier: Path, poste: str | None = None, apres_ecriture=None, horloge=time.time):
        self.dossier = Path(dossier)
        self.poste = poste or poste_local()
        self.apres_ecriture = apres_ecriture
        self.horloge = horloge
        self._verrou = threading.RLock()

    # ------------------------------------------------------------ fichiers
    @property
    def fichier(self) -> Path:
        return self.dossier / f"{self.poste}.json"

    @staticmethod
    def _lire(f: Path) -> dict:
        try:
            d = json.loads(f.read_text(encoding="utf8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict):
            return {}
        for k in ("machines", "pieces", "prises"):
            if not isinstance(d.get(k), list):
                d[k] = []
        return d

    def _mien(self) -> dict:
        d = self._lire(self.fichier)
        return d or {"machines": [], "pieces": [], "prises": []}

    def _ecrire(self, d: dict):
        d.update({"date": self.horloge(), "poste": self.poste, "version": 1})
        self.dossier.mkdir(parents=True, exist_ok=True)
        tmp = self.fichier.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf8")
        tmp.replace(self.fichier)
        if self.apres_ecriture:
            try:
                self.apres_ecriture()
            except Exception:
                pass

    def _tous(self) -> dict:
        out = {}
        if self.dossier.exists():
            for f in sorted(self.dossier.glob("*.json")):
                d = self._lire(f)
                if d:
                    out[str(d.get("poste") or f.stem)] = d
        return out

    # ------------------------------------------------------------ machines du poste
    def publier_machines(self, machines: list) -> bool:
        """machines : [{id, nom, modele, ams, emplacements, volume_mm, disponibilite, phrase}] du poste.
        N'ecrit (et ne declenche la synchro) que si quelque chose a change, ou toutes les 10 min pour dire « en vie »."""
        propres = []
        for m in machines:
            propres.append({"id": str(m["id"]), "nom": m.get("nom") or m["id"], "modele": m.get("modele"),
                            "ams": bool(m.get("ams")), "emplacements": int(m.get("emplacements") or 0),
                            "volume_mm": m.get("volume_mm"), "vitesse": VITESSE.get(m.get("modele"), 1.0),
                            "disponibilite": m.get("disponibilite") or "inconnue", "phrase": m.get("phrase") or ""})
        with self._verrou:
            d = self._mien()
            ancien = [{k: v for k, v in x.items() if k != "maj"} for x in d["machines"]]
            if ancien == propres and self.horloge() - float(d.get("machines_maj") or 0) < 600:
                return False
            maintenant = self.horloge()
            d["machines"] = [dict(x, maj=maintenant) for x in propres]
            d["machines_maj"] = maintenant
            self._ecrire(d)
            return True

    # ------------------------------------------------------------ pieces
    def ajouter(self, *, nom: str, objets: list, couleurs: int = 1, dims_mm=None, temps_s: int | None = None,
                quantite: int = 1, matieres=None, plateau: dict | None = None, auteur: str = "",
                machine: str | None = None, qualite: str | None = None, origine: dict | None = None) -> dict:
        if not objets:
            raise Refus(400, "aucune pièce")
        if not (1 <= int(quantite) <= 500):
            raise Refus(400, "quantité : 1 à 500")
        p = {"id": uuid.uuid4().hex[:12], "nom": str(nom or "pièce")[:120], "objets": objets, "couleurs": max(int(couleurs), 1),
             "dims_mm": dims_mm, "temps_s": temps_s, "quantite": int(quantite), "matieres": list(matieres or []),
             "plateau": plateau, "auteur": auteur, "poste": self.poste, "cree": self.horloge(), "etat": "attente",
             # machine voulue (ex : Hugo imprime sur la K2 de Steven) ; qualite ; origine (commande boutique...)
             **({"machine": str(machine)} if machine else {}), **({"qualite": qualite} if qualite else {}),
             **({"origine": origine} if origine else {})}
        with self._verrou:
            d = self._mien()
            d["pieces"].append(p)
            self._ecrire(d)
        return p

    def annuler(self, pid: str) -> dict:
        with self._verrou:
            d = self._mien()
            p = next((x for x in d["pieces"] if x["id"] == pid), None)
            if p is None:
                raise Refus(403, "seul le poste qui a mis la pièce en file peut la retirer")
            act = self._prise_active(pid, self._tous())
            if act and act["etat"] in ("en_cours", "lancee"):
                raise Refus(409, f"pièce prise par {act['poste']} : qu'il la rende d'abord")
            p["etat"] = "annulee"                               # jamais efface : l'historique reste
            p["annulee"] = self.horloge()
            self._ecrire(d)
            return p

    # ------------------------------------------------------------ verrou
    @staticmethod
    def _toutes_prises(tous: dict) -> list:
        return [dict(pr, poste=pr.get("poste") or po) for po, d in tous.items() for pr in d["prises"]]

    def _prise_active(self, pid: str, tous: dict) -> dict | None:
        """La prise qui fait foi pour une piece : la plus ancienne parmi les actives (egalite : nom de poste)."""
        cand = [pr for pr in self._toutes_prises(tous) if pr.get("piece") == pid and pr.get("etat") in ACTIVES]
        return min(cand, key=lambda pr: (float(pr.get("date") or 0), str(pr.get("poste")), str(pr.get("id")))) if cand else None

    def prendre(self, pid: str, machine: str) -> dict:
        with self._verrou:
            tous = self._tous()
            d = tous.get(self.poste) or self._mien()
            if machine not in {m["id"] for m in d["machines"]}:
                raise Refus(403, "cette machine n'est pas sur ce poste : c'est son poste qui prend la tâche")
            p = next((x for po in tous.values() for x in po["pieces"] if x["id"] == pid), None)
            if p is None or p.get("etat") != "attente":
                raise Refus(404, "pièce introuvable ou retirée")
            act = self._prise_active(pid, tous)
            if act:
                raise Refus(409, f"déjà prise par {act['poste']} sur {act['machine']} ({act['etat']})")
            occ = [pr for pr in self._toutes_prises(tous) if pr.get("machine") == machine and pr.get("etat") in ("en_cours", "lancee")]
            if occ:
                raise Refus(409, "cette machine a déjà une tâche en cours : termine-la ou rends-la")
            m = next(x for x in d["machines"] if x["id"] == machine)
            if not tient(p.get("dims_mm"), m.get("volume_mm")):
                raise Refus(409, "la pièce ne tient pas dans cette machine")
            if p.get("couleurs", 1) > 1 and p["couleurs"] > (m.get("emplacements") or 0):
                raise Refus(409, f"{p['couleurs']} couleurs : AMS avec assez d'emplacements requis")
            pr = {"id": uuid.uuid4().hex[:12], "piece": pid, "machine": machine, "poste": self.poste,
                  "date": self.horloge(), "etat": "en_cours"}
            d["prises"].append(pr)
            self._ecrire(d)
            return pr

    def changer_prise(self, pid: str, etat: str, extra: dict | None = None) -> dict:
        if etat not in ETATS_PRISE:
            raise Refus(400, f"état inconnu : {etat}")
        with self._verrou:
            d = self._mien()
            pr = next((x for x in reversed(d["prises"]) if x.get("piece") == pid and x.get("etat") in ("en_cours", "lancee")), None)
            if pr is None:
                raise Refus(404, "aucune tâche en cours de ce poste sur cette pièce")
            pr["etat"] = etat
            pr[etat] = self.horloge()
            if extra:
                pr.update({k: v for k, v in extra.items() if k in ("job", "fichier", "envoi")})
            self._ecrire(d)
            return pr

    # ------------------------------------------------------------ vue fusionnee + attribution
    def vue(self) -> dict:
        with self._verrou:
            tous = self._tous()
            # le perdant d'un croisement rend sa prise tout seul (on n'ecrit que dans son propre fichier)
            mien = tous.get(self.poste)
            if mien:
                change = False
                for pr in mien["prises"]:
                    if pr.get("etat") in ("en_cours", "lancee"):
                        act = self._prise_active(pr["piece"], tous)
                        if act and act.get("id") != pr.get("id"):
                            pr["etat"], pr["rendue"], pr["perdue_contre"] = "rendue", self.horloge(), act["poste"]
                            change = True
                if change:
                    self._ecrire(mien)
                    tous = self._tous()
        maintenant = self.horloge()
        machines = []
        for po, d in tous.items():
            for m in d["machines"]:
                age = maintenant - float(m.get("maj") or 0)
                machines.append(dict(m, poste=po, perimee=age > PERIME_S, age_s=int(age)))
        prises = self._toutes_prises(tous)
        pieces, en_cours, terminees, annulees = [], [], [], []
        for po, d in tous.items():
            for p in d["pieces"]:
                p = dict(p, poste=p.get("poste") or po)
                act = self._prise_active(p["id"], tous)
                if p.get("etat") == "annulee":
                    annulees.append(p)
                elif act and act["etat"] == "terminee":
                    terminees.append(dict(p, prise=act))
                elif act:
                    en_cours.append(dict(p, prise=act, a_moi=act["poste"] == self.poste))
                else:
                    pieces.append(p)
        pieces.sort(key=lambda p: p.get("cree") or 0)
        occupees = {pr["machine"] for pr in prises if pr.get("etat") in ("en_cours", "lancee")}
        propositions = attribuer(pieces, machines, occupees)
        for p in pieces:
            p["proposition"] = propositions.get(p["id"])
            p["prenable_ici"] = bool(p["proposition"] and p["proposition"].get("poste") == self.poste)
        for m in machines:
            m["occupee"] = m["id"] in occupees
        return {"poste": self.poste, "machines": machines, "attente": pieces, "en_cours": en_cours,
                "terminees": sorted(terminees, key=lambda p: -(p["prise"].get("terminee") or 0))[:30],
                "annulees": len(annulees)}


def _temps_sur(p: dict, m: dict) -> float:
    return float(p.get("temps_s") or 3600) / max(float(m.get("vitesse") or 1.0), 0.1)


def _libre(m: dict) -> bool:
    return m.get("disponibilite") in ("libre", "connexion coupée", "inconnue")


def compatibles(p: dict, machines: list) -> list:
    out = []
    for m in machines:
        if not tient(p.get("dims_mm"), m.get("volume_mm")):
            continue
        if p.get("couleurs", 1) > 1 and p["couleurs"] > (m.get("emplacements") or 0):
            continue
        out.append(m)
    return out


def attribuer(pieces: list, machines: list, occupees: set) -> dict:
    """{piece_id: {machine, poste, nom, raison, temps_s, file}}. Gloutonne, multicolores d'abord, puis par anciennete.
    Une machine libre recoit au plus une piece « maintenant » ; les autres pieces sont mises a la suite de la machine
    compatible qui se liberera le plus tot (file estimee), pour que chacun voie ou va chaque piece."""
    charge = {m["id"]: 0.0 for m in machines}                 # secondes deja promises a chaque machine
    for m in machines:
        if m["id"] in occupees or not _libre(m):
            charge[m["id"]] = 1800.0                           # occupee : fin inconnue, prudence 30 min
    out = {}
    ordre = sorted(pieces, key=lambda p: (-(p.get("couleurs", 1) > 1), p.get("cree") or 0))
    for p in ordre:
        cands = compatibles(p, machines)
        if p.get("machine"):                                   # machine choisie par l'utilisateur : elle et elle seule
            cands = [m for m in cands if m["id"] == p["machine"]]
        if not cands:
            out[p["id"]] = None
            continue
        ams_utile = p.get("couleurs", 1) > 1

        def cle(m):
            # monochrome : garder l'AMS pour le multicolore a temps egal (petite penalite), machine perimee en dernier
            pen = 0.0 if ams_utile or not m.get("emplacements") else 0.05 * _temps_sur(p, m)
            return (m.get("perimee", False), charge[m["id"]] + _temps_sur(p, m) + pen, -min((m.get("volume_mm") or [0])[:2] or [0]))
        m = min(cands, key=cle)
        maintenant = charge[m["id"]] == 0.0
        raison = ("multicolore : AMS" if ams_utile else
                  ("la plus rapide des libres" if maintenant else "à la suite (machines compatibles occupées)"))
        out[p["id"]] = {"machine": m["id"], "nom": m.get("nom"), "poste": m.get("poste"), "raison": raison,
                        "temps_s": int(_temps_sur(p, m)), "maintenant": maintenant, "attente_s": int(charge[m["id"]])}
        charge[m["id"]] += _temps_sur(p, m)
    return out
