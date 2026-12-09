"""TLS vers une imprimante Bambu : jamais de CERT_NONE silencieux.

Le certificat d'une imprimante Bambu est signe par l'autorite Bambu, avec CN = numero de serie (OpenBambuAPI tls.md).
Deux niveaux, du plus fort au plus faible ; le niveau reellement obtenu est renvoye dans l'etat du pilote :

  1. « autorite » : si un fichier d'autorite est fourni (<DATA>/impression_ac_bambu.pem, ou certs/bambu.pem a cote de
     ce fichier), la chaine est verifiee par OpenSSL. Aucun fichier d'autorite n'est livre avec l'application : ce
     niveau n'a ete essaye que contre le simulateur (autorite d'essai).
  2. « empreinte » : sans fichier d'autorite, la chaine n'est pas verifiable ; on exige alors que le certificat porte
     le numero de serie saisi (CN), et on EPINGLE son empreinte SHA-256 au premier contact. Tout changement ulterieur
     est refuse (CertificatChange) AVANT l'envoi du code d'acces.

Dans les deux cas : SNI = numero de serie, check_hostname coupe (on joint l'imprimante par son adresse IP, le certificat
porte le numero de serie), TLS 1.2 au plus (certains firmwares Bambu ne repondent pas en TLS 1.3 ; ha-bambulab fait de
meme), VERIFY_X509_STRICT retire (Python 3.13+ l'active, les certificats Bambu ne le passent pas).
"""
from __future__ import annotations

import hashlib
import ssl
from pathlib import Path

from atelier.impression.pilotes import reseau
from atelier.impression.pilotes.base import CertificatChange, Injoignable, Refus

AC_LIVREE = Path(__file__).resolve().parent / "certs" / "bambu.pem"
_OID_CN = b"\x06\x03\x55\x04\x03"


def noms_cn(der: bytes) -> list[str]:
    """Tous les CN (emetteur puis sujet) d'un certificat DER, sans dependance : on cherche l'OID 2.5.4.3 suivi d'une
    chaine ASN.1 courte. Suffisant pour comparer au numero de serie ; ce n'est PAS une verification de signature."""
    out, i = [], 0
    while True:
        i = der.find(_OID_CN, i)
        if i < 0:
            return out
        j = i + len(_OID_CN)
        if j + 2 <= len(der) and der[j] in (0x0C, 0x13, 0x14, 0x16, 0x1E) and der[j + 1] < 0x80:
            n = der[j + 1]
            brut = der[j + 2:j + 2 + n]
            out.append(brut.decode("utf-16-be" if der[j] == 0x1E else "utf8", "replace"))
        i = j


def empreinte(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def fichier_autorite(data: Path | None) -> Path | None:
    for f in ([Path(data) / "impression_ac_bambu.pem"] if data else []) + [AC_LIVREE]:
        if f.is_file():
            return f
    return None


def contexte(autorite: Path | None) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    strict = getattr(ssl, "VERIFY_X509_STRICT", 0)
    if strict:
        ctx.verify_flags &= ~strict
    if autorite:
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cafile=str(autorite))
    else:
        ctx.verify_mode = ssl.CERT_NONE          # jamais seul : verifier_certificat() est appele juste apres la poignee
    return ctx


class Canal:
    """Regle TLS d'UNE imprimante, partagee par ses services (mqtt, ftps).
    `connues` : {service: empreinte} deja epinglees ; `sur_empreinte(service, empreinte)` est appelee au premier
    contact pour l'enregistrer (le service l'ecrit dans l'etat local)."""

    def __init__(self, serie: str, connues: dict | None = None, sur_empreinte=None, data: Path | None = None):
        self.serie = (serie or "").strip()
        self.connues = dict(connues or {})
        self.sur_empreinte = sur_empreinte
        self.autorite = fichier_autorite(data)
        self.ctx = contexte(self.autorite)
        self.constat: dict = {}

    @property
    def niveau(self) -> str:
        return "autorite" if self.autorite else "empreinte"

    def verifier_certificat(self, service: str, der: bytes | None, adresse: str):
        """Leve AVANT tout envoi d'identifiant si le certificat n'est pas celui attendu."""
        if not der:
            raise Refus(f"{adresse} n'a présenté aucun certificat : code d'accès non envoyé")
        cns = noms_cn(der)
        if not any(c.strip().upper() == self.serie.upper() for c in cns):
            raise Refus(f"le certificat présenté par {adresse} ne porte pas le numéro de série {self.serie} "
                        f"(noms trouvés : {', '.join(cns) or 'aucun'}). Vérifie le numéro de série et l'adresse ; "
                        "code d'accès non envoyé.")
        e = empreinte(der)
        connue = self.connues.get(service)
        if connue and connue != e:
            raise CertificatChange(
                f"le certificat de {adresse} ({service}) a changé depuis le premier contact : ce n'est peut-être plus "
                "ton imprimante. Code d'accès non envoyé. Si l'imprimante a été réinitialisée ou remplacée, modifie "
                "son adresse ou son numéro de série (ou supprime-la puis recrée-la) pour repartir d'un premier contact.")
        premier = not connue
        if premier:
            self.connues[service] = e
            if self.sur_empreinte:
                self.sur_empreinte(service, e)
        if service not in self.constat:                 # le canal de donnees FTP repasse ici : on garde le 1er constat
            self.constat[service] = {"empreinte": e[:16], "premier_contact": premier, "niveau": self.niveau}

    def envelopper(self, sock, service: str, adresse: str, session=None, verifier: bool = True):
        """Poignee de main TLS sur un socket deja ouvert par reseau.ouvrir(), puis verification du certificat."""
        try:
            tls = self.ctx.wrap_socket(sock, server_hostname=self.serie or None, session=session)
        except ssl.SSLCertVerificationError as e:
            sock.close()
            raise Refus(f"certificat de {adresse} refusé par le fichier d'autorité ({self.autorite.name}) : "
                        f"{e.verify_message}. Code d'accès non envoyé.")
        except (ssl.SSLError, OSError) as e:
            sock.close()
            raise Injoignable(f"{adresse} : poignée de main TLS impossible ({type(e).__name__}: {e})")
        if verifier:
            try:
                self.verifier_certificat(service, tls.getpeercert(binary_form=True), adresse)
            except Exception:
                tls.close()
                raise
        return tls

    def ouvrir(self, adresse: str, port: int, service: str, delai: float = 8.0):
        try:
            sock = reseau.ouvrir(adresse, port, delai, motif=service)
        except reseau.ReseauInterdit:
            raise
        except OSError as e:
            raise Injoignable(f"{adresse}:{port} injoignable ({service}) : {e}")
        return self.envelopper(sock, service, adresse)

    def resume(self) -> dict:
        return {"niveau": self.niveau,
                "explication": ("chaîne vérifiée par le fichier d'autorité " + self.autorite.name) if self.autorite else
                               "chaîne non vérifiable (pas de fichier d'autorité Bambu) : numéro de série exigé dans le "
                               "certificat et empreinte épinglée au premier contact",
                "services": dict(self.constat)}
