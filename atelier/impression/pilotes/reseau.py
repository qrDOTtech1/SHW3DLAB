"""Porte UNIQUE vers le reseau pour les pilotes d'imprimante : tout socket s'ouvre par `ouvrir()`.

  * `SHW_IMPRESSION_LOCAL_SEUL=1` (instances de test, simulateurs) : toute adresse autre que la boucle locale est refusee
    avant le moindre paquet. C'est le garde-fou des essais : un test ne peut pas toucher une vraie imprimante.
  * chaque ouverture est comptee dans CONNEXIONS : les tests prouvent ainsi qu'une imprimante inactive n'est jamais
    contactee (zero ouverture), sans dependre de ce que le simulateur voit.
"""
from __future__ import annotations

import collections
import ipaddress
import os
import socket
import time

CONNEXIONS: collections.deque = collections.deque(maxlen=1000)      # (horodatage, hote, port, motif)
TOTAL = {"ouvertures": 0, "refus": 0}


class ReseauInterdit(PermissionError):
    pass


def est_local(hote: str) -> bool:
    h = (hote or "").strip().lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def local_seul() -> bool:
    return os.environ.get("SHW_IMPRESSION_LOCAL_SEUL", "") not in ("", "0")


def verifier(hote: str):
    if not hote:
        raise ReseauInterdit("adresse vide")
    if local_seul() and not est_local(hote):
        TOTAL["refus"] += 1
        raise ReseauInterdit(f"instance d'essai (SHW_IMPRESSION_LOCAL_SEUL) : {hote} n'est pas une adresse locale, "
                             "aucune connexion ouverte")


def ouvrir(hote: str, port: int, delai: float = 5.0, motif: str = "") -> socket.socket:
    verifier(hote)
    CONNEXIONS.append((time.time(), hote, int(port), motif))
    TOTAL["ouvertures"] += 1
    return socket.create_connection((hote, int(port)), timeout=delai)
