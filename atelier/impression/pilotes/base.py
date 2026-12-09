"""Interface commune des pilotes d'imprimante.

Un pilote = une session avec UNE imprimante dont l'utilisateur a active la connexion. Il n'existe pas de pilote pour une
imprimante inactive : le constructeur refuse, et `fermer()` rend l'objet definitivement muet (un fil d'execution qui
garderait une reference ne peut plus rien ouvrir).

    etat()                       -> dict : disponibilite ("libre" | "occupee" | "erreur" | "inconnu"), progression...
    bobines()                    -> dict : emplacements du changeur, bobine externe
    televerser(fichier, nom)     -> dict : depose le fichier sur l'imprimante (ne lance rien)
    lancer(nom_distant, options) -> dict : demarre l'impression d'un fichier deja televerse
    annuler() / pause() / reprendre()
    photo()                      -> bytes JPEG : une image de la camera (LECTURE SEULE, aucune commande d'impression)
    fermer()

Aucun pilote ne decide seul d'ecrire sur une imprimante : televerser / lancer / annuler ne sont appeles que par le
service, apres le bouton de l'utilisateur et son jeton de confirmation.
"""
from __future__ import annotations

import threading
import time

from atelier.impression import imprimantes as reg

LIBRE, OCCUPEE, ERREUR, INCONNU = "libre", "occupee", "erreur", "inconnu"


class ErreurPilote(Exception):
    """Message affichable tel quel a l'utilisateur."""
    code = "pilote"


class ConnexionInactive(ErreurPilote):
    code = "connexion_inactive"


class Injoignable(ErreurPilote):
    code = "injoignable"


class Refus(ErreurPilote):
    """L'imprimante a repondu non (code d'acces, autorisation, fichier inconnu...)."""
    code = "refus"


class CertificatChange(ErreurPilote):
    code = "certificat_change"


class Pilote:
    nom = ""

    def __init__(self, imp: dict, code: str = "", sur_empreinte=None, data=None, inactivite_s: float = 120.0):
        if not imp.get("connexion_active"):
            raise ConnexionInactive(f"{imp.get('nom', 'imprimante')} : connexion non activée, aucune communication")
        self.imp = dict(imp)
        self.id = imp["id"]
        self.adresse = imp.get("adresse", "")
        self._code = code
        self._sur_empreinte = sur_empreinte          # appelee (service, empreinte) au premier contact TLS
        self._data = data                            # dossier de donnees local (fichier d'autorite TLS eventuel)
        self._actif = True
        self.inactivite_s = inactivite_s
        self.dernier_usage = time.time()
        self._verrou = threading.RLock()

    # ------------------------------------------------------------ garde
    def _garde(self):
        """A appeler avant TOUTE ouverture de socket."""
        if not self._actif:
            raise ConnexionInactive(f"{self.imp.get('nom', 'imprimante')} : connexion coupée")
        self.dernier_usage = time.time()

    def _port(self, service: str) -> int:
        return reg.port(self.imp, service)

    @property
    def actif(self) -> bool:
        return self._actif

    def fermer(self):
        """Definitif : coupe la session reseau et interdit toute reouverture."""
        self._actif = False
        self._couper()

    def _couper(self):
        """Ferme les sockets ouverts (a definir par chaque pilote). L'objet reste utilisable s'il est encore actif."""

    def inactif_depuis(self) -> float:
        return time.time() - self.dernier_usage

    def session_ouverte(self) -> bool:
        return False

    def reposer(self):
        """Ferme la session reseau si personne ne s'en est servi depuis `inactivite_s` (appele par le fil de lecture
        du pilote lui-meme et par le service) : une imprimante que personne ne regarde n'est pas interrogee."""
        if self.session_ouverte() and self.inactif_depuis() > self.inactivite_s:
            self._couper()
            return True
        return False

    # ------------------------------------------------------------ interface
    def etat(self, frais: bool = False) -> dict:
        """`frais=True` : exige un aller-retour avec l'imprimante maintenant (avant un lancement)."""
        raise NotImplementedError

    def bobines(self) -> dict:
        raise NotImplementedError

    def televerser(self, fichier, nom: str | None = None, sur_progres=None) -> dict:
        raise NotImplementedError

    def lancer(self, nom_distant: str, options: dict | None = None) -> dict:
        raise NotImplementedError

    def annuler(self) -> dict:
        raise NotImplementedError

    def pause(self) -> dict:
        raise NotImplementedError

    def reprendre(self) -> dict:
        raise NotImplementedError

    def photo(self) -> bytes:
        """Une image JPEG de la camera de l'imprimante. Lecture seule : rien n'est ecrit sur la machine."""
        raise ErreurPilote(f"{self.imp.get('nom', 'imprimante')} : pas de caméra lisible par ce pilote")


def nom_distant(nom: str, suffixe: str) -> str:
    """Nom de fichier sur pour l'imprimante : ASCII, sans espace, suffixe impose, 80 caracteres au plus."""
    import re
    import unicodedata
    base = nom
    for s in (".gcode.3mf", ".3mf", ".gcode"):
        if base.lower().endswith(s):
            base = base[:-len(s)]
            break
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "impression"
    return base[:80 - len(suffixe)] + suffixe


def nombre(v, defaut=None):
    """Les imprimantes Creality envoient des nombres sous forme de texte ("25.000000")."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return defaut


def fusionner(base: dict, delta: dict) -> dict:
    """Fusion recursive d'une trame partielle dans l'etat cumule. Une liste d'objets portant "id" est fusionnee par
    identifiant (les imprimantes n'envoient que les emplacements modifies) ; toute autre liste est remplacee."""
    for k, v in delta.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            fusionner(base[k], v)
        elif (isinstance(v, list) and isinstance(base.get(k), list) and v and base[k]
              and all(isinstance(x, dict) and "id" in x for x in v)
              and all(isinstance(x, dict) and "id" in x for x in base[k])):
            par_id = {str(x["id"]): x for x in base[k]}
            for x in v:
                if str(x["id"]) in par_id:
                    fusionner(par_id[str(x["id"])], x)
                else:
                    base[k].append(x)
        else:
            base[k] = v
    return base


def entier(v, defaut=None):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return defaut
