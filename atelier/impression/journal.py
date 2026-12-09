"""JOURNAL de l'onglet Impression : tout ce qui touche une imprimante y est ecrit (ajout, connexion activee ou coupee,
preparation, refus, televersement, lancement, annulation, erreur de liaison).

Fichier local <DATA>/impression_journal.json (ignore par git : data/*.json), une liste d'entrees, les plus recentes a
la fin, plafonnee a MAX entrees. Ni le code d'acces ni un jeton de confirmation n'y entrent jamais : `ecrire` retire
ces cles ou qu'elles soient.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

MAX = 2000
INTERDITES = ("code_acces", "code", "jeton", "mot_de_passe", "password")


def _propre(o):
    if isinstance(o, dict):
        return {str(k): _propre(v) for k, v in o.items() if str(k) not in INTERDITES}
    if isinstance(o, (list, tuple)):
        return [_propre(v) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    return str(o)


class Journal:
    def __init__(self, fichier: Path):
        self.fichier = Path(fichier)
        self._verrou = threading.Lock()

    def _tout(self) -> list:
        try:
            d = json.loads(self.fichier.read_text(encoding="utf8"))
            return d if isinstance(d, list) else []
        except (OSError, ValueError):
            return []

    def ecrire(self, genre: str, imprimante: dict | None = None, **champs) -> dict:
        entree = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "ts": round(time.time(), 3), "genre": genre}
        if imprimante:
            entree["imprimante"] = imprimante.get("id")
            entree["nom"] = imprimante.get("nom")
        entree.update(_propre(champs))
        with self._verrou:
            tout = self._tout()
            tout.append(entree)
            tmp = self.fichier.with_suffix(".tmp")
            tmp.write_text(json.dumps(tout[-MAX:], ensure_ascii=False, indent=0), encoding="utf8")
            tmp.replace(self.fichier)
        return entree

    def lire(self, n: int = 100, imprimante: str | None = None) -> list:
        with self._verrou:
            tout = self._tout()
        if imprimante:
            tout = [e for e in tout if e.get("imprimante") == imprimante]
        return tout[-max(1, min(int(n), MAX)):][::-1]
