"""Client WebSocket minimal (RFC 6455, bibliotheque standard seulement) : trames TEXTE, ping/pong, fermeture.

Sert au pilote Creality (ws://<ip>:9999, sans TLS ni sous-protocole, comme OrcaSlicer) ; le simulateur reutilise le
meme codage. Le client masque ses trames (obligatoire), le serveur non.
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXTE, BINAIRE, FERMETURE, PING, PONG, SUITE = 0x1, 0x2, 0x8, 0x9, 0xA, 0x0
TAILLE_MAX = 16 * 1024 * 1024


class ErreurWs(Exception):
    pass


class Fermee(ErreurWs):
    pass


def cle_acceptation(cle: str) -> str:
    return base64.b64encode(hashlib.sha1((cle + GUID).encode()).digest()).decode()


def trame(opcode: int, donnees: bytes, masquer: bool) -> bytes:
    n = len(donnees)
    tete = bytearray([0x80 | opcode])
    bit = 0x80 if masquer else 0
    if n < 126:
        tete.append(bit | n)
    elif n < 65536:
        tete.append(bit | 126)
        tete += struct.pack("!H", n)
    else:
        tete.append(bit | 127)
        tete += struct.pack("!Q", n)
    if not masquer:
        return bytes(tete) + donnees
    masque = os.urandom(4)
    return bytes(tete) + masque + bytes(b ^ masque[i % 4] for i, b in enumerate(donnees))


def _exact(sock, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        morceau = sock.recv(n - len(buf))
        if not morceau:
            raise Fermee("connexion fermée par l'autre bout")
        buf += morceau
    return bytes(buf)


def lire_trame(sock, delai_suite: float = 15.0, exiger_masque: bool = False):
    """-> (fin, opcode, donnees). Le delai du socket ne vaut que pour le premier octet.
    `exiger_masque` (cote serveur) : une trame cliente non masquee est une faute de protocole."""
    b0 = _exact(sock, 1)[0]
    ancien = sock.gettimeout()
    sock.settimeout(delai_suite)
    try:
        b1 = _exact(sock, 1)[0]
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack("!H", _exact(sock, 2))[0]
        elif n == 127:
            n = struct.unpack("!Q", _exact(sock, 8))[0]
        if n > TAILLE_MAX:
            raise ErreurWs(f"trame trop grosse ({n} octets)")
        if exiger_masque and not b1 & 0x80:
            raise ErreurWs("trame cliente non masquée")
        masque = _exact(sock, 4) if b1 & 0x80 else None
        donnees = _exact(sock, n) if n else b""
    except TimeoutError:                                 # socket.timeout en est un alias
        raise ErreurWs("trame interrompue en cours de route")     # flux desynchronise : la connexion est perdue
    finally:
        sock.settimeout(ancien)
    if masque:
        donnees = bytes(b ^ masque[i % 4] for i, b in enumerate(donnees))
    return bool(b0 & 0x80), b0 & 0x0F, donnees


def lire_message(sock, envoyer, delai_suite: float = 15.0):
    """Assemble un message (fragments compris), repond aux pings. -> texte, ou leve Fermee."""
    morceaux, type_ = [], None
    while True:
        fin, op, donnees = lire_trame(sock, delai_suite)
        if op == PING:
            envoyer(PONG, donnees)
            continue
        if op == PONG:
            continue
        if op == FERMETURE:
            raise Fermee("fermeture demandée par l'autre bout")
        if op in (TEXTE, BINAIRE):
            type_, morceaux = op, [donnees]
        elif op == SUITE and type_ is not None:
            morceaux.append(donnees)
        else:
            raise ErreurWs(f"trame inattendue (opcode {op})")
        if fin:
            return b"".join(morceaux).decode("utf8", "replace")


class ClientWs:
    """Poignee de main sur un socket deja ouvert, puis envoi / reception de messages texte."""

    def __init__(self, sock):
        self.sock = sock
        import threading
        self._envoi = threading.Lock()
        self.ferme = False

    def connecter(self, hote: str, port: int, chemin: str = "/", delai: float = 5.0):
        self.sock.settimeout(delai)
        cle = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {chemin} HTTP/1.1\r\nHost: {hote}:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {cle}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        tete = bytearray()
        while b"\r\n\r\n" not in tete:
            b = self.sock.recv(1)
            if not b:
                raise ErreurWs("poignée de main interrompue")
            tete += b
            if len(tete) > 8192:
                raise ErreurWs("réponse de poignée de main trop longue")
        lignes = tete.decode("latin1").split("\r\n")
        if " 101" not in lignes[0]:
            raise ErreurWs(f"poignée de main refusée : {lignes[0][:80]}")
        entetes = {l.split(":", 1)[0].strip().lower(): l.split(":", 1)[1].strip() for l in lignes[1:] if ":" in l}
        if entetes.get("sec-websocket-accept") != cle_acceptation(cle):
            raise ErreurWs("poignée de main : clé d'acceptation incorrecte")

    def _trame(self, opcode: int, donnees: bytes):
        with self._envoi:
            self.sock.sendall(trame(opcode, donnees, True))

    def envoyer(self, texte: str):
        if self.ferme:
            raise Fermee("connexion fermée")
        self._trame(TEXTE, texte.encode("utf8"))

    def recevoir(self) -> str:
        """Bloque au plus le delai du socket (socket.timeout / TimeoutError sinon)."""
        return lire_message(self.sock, self._trame)

    def fermer(self):
        if self.ferme:
            return
        self.ferme = True
        try:
            self._trame(FERMETURE, struct.pack("!H", 1000))
        except Exception:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
