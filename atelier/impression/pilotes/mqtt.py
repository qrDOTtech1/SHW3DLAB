"""Client MQTT 3.1.1 minimal (bibliotheque standard seulement) : CONNECT, SUBSCRIBE, PUBLISH QoS 0, PING.

Suffisant pour l'imprimante Bambu (un abonnement, des messages JSON en QoS 0) et pour le simulateur, qui reutilise le
meme codage. paho-mqtt n'est pas installe sur les postes : on evite d'ajouter une dependance pour ~150 lignes.
"""
from __future__ import annotations

import select
import socket
import struct
import threading
import time

CONNECT, CONNACK, PUBLISH, PUBACK, SUBSCRIBE, SUBACK = 1, 2, 3, 4, 8, 9
UNSUBSCRIBE, UNSUBACK, PINGREQ, PINGRESP, DISCONNECT = 10, 11, 12, 13, 14
REFUS_CONNACK = {1: "version de protocole refusée", 2: "identifiant client refusé", 3: "service indisponible",
                 4: "utilisateur ou mot de passe incorrect", 5: "non autorisé (code d'accès refusé)"}
TAILLE_MAX = 8 * 1024 * 1024


class ErreurMqtt(Exception):
    pass


class RefusMqtt(ErreurMqtt):
    def __init__(self, rc):
        self.rc = rc
        super().__init__(REFUS_CONNACK.get(rc, f"connexion refusée (code {rc})"))


# ------------------------------------------------------------------ codage
def longueur(n: int) -> bytes:
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def chaine(s) -> bytes:
    b = s if isinstance(s, bytes) else str(s).encode("utf8")
    return struct.pack("!H", len(b)) + b


def paquet(type_: int, drapeaux: int, corps: bytes = b"") -> bytes:
    return bytes([(type_ << 4) | drapeaux]) + longueur(len(corps)) + corps


def paquet_connect(client_id: str, utilisateur: str | None, mot_de_passe: str | None, garde_s: int = 60) -> bytes:
    drapeaux = 0x02                                           # session propre
    charge = chaine(client_id)
    if utilisateur is not None:
        drapeaux |= 0x80
        charge += chaine(utilisateur)
        if mot_de_passe is not None:
            drapeaux |= 0x40
            charge += chaine(mot_de_passe)
    return paquet(CONNECT, 0, chaine("MQTT") + bytes([4, drapeaux]) + struct.pack("!H", garde_s) + charge)


def paquet_subscribe(pid: int, sujet: str, qos: int = 0) -> bytes:
    return paquet(SUBSCRIBE, 0x02, struct.pack("!H", pid) + chaine(sujet) + bytes([qos]))


def paquet_publish(sujet: str, charge: bytes) -> bytes:
    return paquet(PUBLISH, 0, chaine(sujet) + charge)


def _exact(sock, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        morceau = sock.recv(n - len(buf))
        if not morceau:
            raise ConnectionError("connexion fermée par l'autre bout")
        buf += morceau
    return bytes(buf)


def lire_paquet(sock, delai_suite: float = 15.0):
    """Lit un paquet entier -> (type, drapeaux, corps). Le delai du socket ne vaut que pour l'attente du 1er octet :
    une fois un paquet commence, on lui laisse `delai_suite` pour arriver en entier."""
    b0 = _exact(sock, 1)[0]
    ancien = sock.gettimeout()
    sock.settimeout(delai_suite)
    try:
        n, mult = 0, 1
        for _ in range(4):
            b = _exact(sock, 1)[0]
            n += (b & 0x7F) * mult
            mult *= 128
            if not b & 0x80:
                break
        else:
            raise ErreurMqtt("longueur de paquet invalide")
        if n > TAILLE_MAX:
            raise ErreurMqtt(f"paquet trop gros ({n} octets)")
        corps = _exact(sock, n) if n else b""
    except (socket.timeout, TimeoutError):
        raise ErreurMqtt("paquet interrompu en cours de route")   # le flux est desynchronise : la session est perdue
    finally:
        sock.settimeout(ancien)
    return b0 >> 4, b0 & 0x0F, corps


def attendre_lisible(sock, verrou, delai: float) -> bool:
    """Des octets sont-ils lisibles ? L'attente se fait sur le socket du systeme, HORS d'OpenSSL.

    Un socket TLS de Python ne supporte pas une lecture et une ecriture simultanees depuis deux fils : la lecture en
    attente et l'ecriture partagent le meme objet OpenSSL, et la lecture rend alors parfois une fausse fin de connexion
    (constate ici : ~1 session sur 3 coupee des l'abonnement). Regle : tout appel a OpenSSL (lecture, ecriture,
    pending) se fait sous `verrou` ; le fil de lecture n'y entre que lorsque le systeme annonce des octets."""
    with verrou:
        en_attente = getattr(sock, "pending", None)
        if en_attente and en_attente():
            return True
    try:
        pret, _, _ = select.select([sock], [], [], delai)
    except (ValueError, OSError):
        raise ConnectionError("connexion fermée")
    return bool(pret)


def lire_chaine(corps: bytes, i: int):
    n = struct.unpack_from("!H", corps, i)[0]
    return corps[i + 2:i + 2 + n], i + 2 + n


def decoder_publish(drapeaux: int, corps: bytes):
    """-> (sujet, charge, qos, identifiant de paquet ou None)."""
    sujet, i = lire_chaine(corps, 0)
    qos = (drapeaux >> 1) & 3
    pid = None
    if qos:
        pid = struct.unpack_from("!H", corps, i)[0]
        i += 2
    return sujet.decode("utf8", "replace"), corps[i:], qos, pid


# ------------------------------------------------------------------ client
class ClientMqtt:
    """Un socket deja ouvert (TLS compris) -> session MQTT. Les messages recus arrivent dans `sur_message(sujet, charge)`
    depuis le fil de lecture ; `sur_fermeture(erreur ou None)` est appelee une fois, quand la session se termine."""

    def __init__(self, sock, sur_message, sur_fermeture=None, garde_s: int = 60, sur_tic=None):
        self.sock = sock
        self.sur_message = sur_message
        self.sur_fermeture = sur_fermeture
        self.sur_tic = sur_tic                       # appelee ~1 fois par seconde par le fil de lecture (mise au repos)
        self.derniere_reception = time.time()
        self._dernier_tic = time.time()
        self.garde_s = garde_s
        self._envoi = threading.RLock()              # TOUS les appels a OpenSSL sur ce socket passent par ce verrou
        self._pid = 0
        self._ferme = threading.Event()
        self._fil = None
        self._dernier_envoi = time.time()
        self._acks: dict[int, threading.Event] = {}

    def _ecrire(self, octets: bytes):
        with self._envoi:
            self.sock.sendall(octets)
            self._dernier_envoi = time.time()

    def connecter(self, client_id: str, utilisateur: str | None, mot_de_passe: str | None, delai: float = 10.0):
        self.sock.settimeout(delai)
        self._ecrire(paquet_connect(client_id, utilisateur, mot_de_passe, self.garde_s))
        t, _, corps = lire_paquet(self.sock, delai)
        if t != CONNACK or len(corps) < 2:
            raise ErreurMqtt("réponse inattendue à la connexion MQTT")
        if corps[1] != 0:
            raise RefusMqtt(corps[1])
        self.sock.settimeout(1.0)
        self._fil = threading.Thread(target=self._boucle, name="mqtt-lecture", daemon=True)
        self._fil.start()

    def abonner(self, sujet: str, delai: float = 10.0):
        self._pid = self._pid % 65535 + 1
        ev = self._acks[self._pid] = threading.Event()
        self._ecrire(paquet_subscribe(self._pid, sujet))
        if not ev.wait(delai):
            raise ErreurMqtt(f"abonnement à {sujet} sans réponse")
        if getattr(ev, "refuse", False):
            raise ErreurMqtt(f"abonnement à {sujet} refusé")

    def publier(self, sujet: str, charge):
        if self._ferme.is_set():
            raise ErreurMqtt("session MQTT fermée")
        self._ecrire(paquet_publish(sujet, charge if isinstance(charge, bytes) else str(charge).encode("utf8")))

    @property
    def ouvert(self) -> bool:
        return not self._ferme.is_set()

    def _boucle(self):
        erreur = None
        try:
            while not self._ferme.is_set():
                if attendre_lisible(self.sock, self._envoi, 1.0):
                    with self._envoi:                         # lecture et ecriture jamais en meme temps (voir plus haut)
                        try:
                            t, drapeaux, corps = lire_paquet(self.sock)
                        except (socket.timeout, TimeoutError):
                            continue                          # enregistrement TLS incomplet : on y reviendra
                else:
                    if time.time() - self.derniere_reception > self.garde_s * 1.5:
                        raise ErreurMqtt("plus aucune réponse de l'imprimante")
                    if time.time() - self._dernier_envoi > self.garde_s / 2:
                        self._ecrire(paquet(PINGREQ, 0))
                    if self.sur_tic:
                        self.sur_tic()
                    continue
                self.derniere_reception = time.time()
                if self.sur_tic and self.derniere_reception - self._dernier_tic >= 1.0:
                    self._dernier_tic = self.derniere_reception      # une imprimante bavarde ne fait jamais de pause :
                    self.sur_tic()                                   # le tic doit aussi tomber entre deux messages
                    if self._ferme.is_set():
                        break
                if t == PUBLISH:
                    sujet, charge, qos, pid = decoder_publish(drapeaux, corps)
                    if qos == 1 and pid is not None:
                        self._ecrire(paquet(PUBACK, 0, struct.pack("!H", pid)))
                    try:
                        self.sur_message(sujet, charge)
                    except Exception:                 # un message mal forme ne tue pas la session
                        pass
                elif t == SUBACK and len(corps) >= 3:
                    ev = self._acks.pop(struct.unpack_from("!H", corps, 0)[0], None)
                    if ev:
                        ev.refuse = corps[2] == 0x80
                        ev.set()
                elif t == DISCONNECT:
                    break
        except Exception as e:
            if not self._ferme.is_set():
                erreur = e
        finally:
            self._ferme.set()
            try:
                self.sock.close()
            except OSError:
                pass
            if self.sur_fermeture:
                try:
                    self.sur_fermeture(erreur)
                except Exception:
                    pass

    def fermer(self):
        if self._ferme.is_set():
            return
        try:
            self._ecrire(paquet(DISCONNECT, 0))
        except Exception:
            pass
        self._ferme.set()
        try:
            self.sock.close()
        except OSError:
            pass
