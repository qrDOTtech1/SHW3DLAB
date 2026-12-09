"""COLLECTE des impressions lancees : reglages, traits de la piece, temps estime / reel, et le retour de l'utilisateur en
un clic (reussie / ratee + raison / note 1-5). Sert a entrainer modele_reglages.py.

Partage : data/bases/reglages_impression/<poste>.json. data/bases est sauvegarde et mis en commun par la synchro
existante (.git-donnees, branche donnees). CHAQUE POSTE ECRIT SON PROPRE FICHIER : deux postes ne modifient jamais le
meme fichier, la synchro ne peut donc pas creer de conflit ; la lecture fusionne tous les fichiers du dossier.
Le fichier porte une cle "date" (la synchro garde la version la plus recente en cas de conflit).
"""
from __future__ import annotations

import json
import re
import socket
import threading
import time
import uuid
from pathlib import Path

RAISONS = {"decollement": "Décollée du plateau", "spaghetti": "Spaghetti / effondrement", "supports": "Supports ratés",
           "fil": "Fils / stringing", "dimensions": "Cotes fausses / ne s'emboîte pas", "aspect": "Aspect décevant",
           "bouchage": "Buse bouchée / sous-extrusion", "autre": "Autre"}
NUMERIQUES = ("couche_mm", "parois", "dessus", "dessous", "remplissage_pct", "vitesse_facteur", "bordure_mm")


def poste_local() -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", socket.gethostname())[:40] or "poste"


class Collecte:
    def __init__(self, dossier: Path, poste: str | None = None, apres_ecriture=None):
        self.dossier = Path(dossier)
        self.poste = poste or poste_local()
        self.apres_ecriture = apres_ecriture            # ex. synchro.planifier : partage au plus tot
        self._verrou = threading.Lock()

    @property
    def fichier(self) -> Path:
        return self.dossier / f"{self.poste}.json"

    def _mien(self) -> dict:
        try:
            d = json.loads(self.fichier.read_text(encoding="utf8"))
            return d if isinstance(d, dict) and isinstance(d.get("impressions"), list) else {"impressions": []}
        except (OSError, ValueError):
            return {"impressions": []}

    def _ecrire(self, d: dict):
        d.update({"date": time.time(), "poste": self.poste, "version": 1})
        self.dossier.mkdir(parents=True, exist_ok=True)
        tmp = self.fichier.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf8")
        tmp.replace(self.fichier)
        if self.apres_ecriture:
            try:
                self.apres_ecriture()
            except Exception:
                pass

    def enregistrer(self, *, modele: str, imprimante: str, qualite: str, reglages: dict, traits: dict,
                    estimation: dict, fichier: str = "", fonction: str = "deco", source: str = "regles",
                    temps_tranche_s: int | None = None) -> dict:
        e = {"id": uuid.uuid4().hex[:12], "lance": time.time(), "poste": self.poste, "modele": modele,
             "imprimante": imprimante, "qualite": qualite, "fonction": fonction, "source": source,
             "reglages": reglages, "traits": traits, "estimation": estimation, "temps_tranche_s": temps_tranche_s,
             "fichier": fichier, "retour": None}
        with self._verrou:
            d = self._mien()
            d["impressions"].append(e)
            self._ecrire(d)
        return e

    def retour(self, iid: str, reussie: bool, raison: str | None = None, note: int | None = None,
               temps_reel_s: int | None = None) -> dict:
        if raison is not None and raison not in RAISONS:
            raise ValueError(f"raison inconnue : {raison!r}")
        if note is not None and not (isinstance(note, int) and 1 <= note <= 5):
            raise ValueError("note : entier de 1 à 5")
        if not reussie and raison is None:
            raison = "autre"
        with self._verrou:
            d = self._mien()
            e = next((x for x in d["impressions"] if x["id"] == iid), None)
            if e is None:
                raise LookupError("impression inconnue sur ce poste")
            e["retour"] = {"reussie": bool(reussie), "raison": None if reussie else raison, "note": note,
                           "temps_reel_s": int(temps_reel_s) if temps_reel_s else None, "date": time.time()}
            self._ecrire(d)
        return e

    def attacher_photo(self, imprimante: str, fichier: str, suivi_id: str, photo: str | None, issue: str | None = None,
                       depuis: float = 0.0) -> dict | None:
        """Rattache la photo de fin (et l'issue constatee) a la derniere impression de CE poste lancee avec ce fichier sur
        cette imprimante : le retour qualite s'affiche avec l'image. Ne note rien a la place de l'utilisateur."""
        with self._verrou:
            d = self._mien()
            e = next((x for x in reversed(d["impressions"]) if x.get("imprimante") == imprimante
                      and x.get("fichier") == fichier and x.get("lance", 0) >= depuis - 120), None)
            if e is None:
                return None
            e["fin"] = {"suivi": suivi_id, "photo": photo, "issue": issue, "date": time.time()}
            self._ecrire(d)
        return e

    def tout(self) -> list:
        """Toutes les impressions de tous les postes (fichiers recus par la synchro compris)."""
        out = []
        for f in sorted(self.dossier.glob("*.json")) if self.dossier.exists() else []:
            try:
                d = json.loads(f.read_text(encoding="utf8"))
                out += [x for x in d.get("impressions", []) if isinstance(x, dict)]
            except (OSError, ValueError):
                continue
        return sorted(out, key=lambda x: x.get("lance", 0))

    def avec_retour(self, modele: str | None = None) -> list:
        return [x for x in self.tout() if x.get("retour") and (modele is None or x.get("modele") == modele)]

    def en_attente(self, n: int = 20) -> list:
        """Impressions de CE poste sans retour (a noter)."""
        return [x for x in self._mien()["impressions"] if not x.get("retour")][-n:][::-1]
