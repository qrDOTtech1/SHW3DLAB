"""Pilote Creality K2 SE en reseau local : HTTP 80 (/info, /upload) + WebSocket 9999 (etat, commandes).

Ecrit d'apres OrcaSlicer (src/slic3r/Utils/CrealityPrint.cpp) et la reference de ha_creality_ws. JAMAIS essaye sur une
K2 SE reelle (regle de l'atelier : aucune requete vers l'imprimante de Steven) : seulement contre le simulateur local
(atelier/impression/simulateurs/creality_k2.py). Les points a valider sur le vrai firmware sont dans
`etat()["incertitudes"]`.

Regles suivies (source OrcaSlicer, modele F016 = K2 SE, compatible CFS) :
  * GET /info -> "model" (F016 attendu) : sert de preuve qu'on parle a la bonne machine ;
  * POST /upload/<nom encode>, multipart, champ « file », SANS champ « path » ; les espaces deviennent « _ » ;
  * WebSocket sans TLS, sans sous-protocole, trames TEXTE ; un message contenant « heart_beat » recoit le texte « ok » ;
  * le chemin de lancement est celui que l'imprimante liste (retGcodeFileInfo2, ou retGcodeFileInfo sur la famille K1),
    redemande toutes les 500 ms pendant 3 s ; a defaut /usr/data/printer_data/gcodes/<nom> ;
  * lancement sans changeur : {"method":"set","params":{"opGcodeFile":"printprt:<chemin>","enableSelfTest":0}}, et
    JAMAIS de colorMatch vide (le firmware signalerait « pas de matiere ») ;
  * l'imprimante peut couper la connexion juste apres avoir accepte : ce n'est pas un echec.
Il n'y a AUCUNE authentification sur ce protocole : le seul garde-fou est le bouton + la confirmation de l'application.
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
import urllib.parse
import uuid

from atelier.impression import imprimantes as reg
from atelier.impression.pilotes import reseau
from atelier.impression.pilotes.base import (ERREUR, INCONNU, LIBRE, OCCUPEE, ErreurPilote, Injoignable, Pilote, Refus,
                                             entier, fusionner, nombre)
from atelier.impression.pilotes.ws import ClientWs, ErreurWs

MODELES_ANNONCES = {"creality_k2se": ("F016",)}
DOSSIER_REPLI = {"creality_k2se": "/usr/data/printer_data/gcodes"}
SOUS_GCODES = "/printer_data/gcodes/"
DELAI_HTTP, DELAI_WS, DELAI_REPONSE = 5.0, 5.0, 10.0
LISTE_ESSAIS_S, LISTE_PAUSE_S = 3.0, 0.5
PARA_MIN_S = 5.0                                  # pas plus d'une demande d'etat complet toutes les 5 s
SILENCE_MAX_S = 45.0                              # aucune trame (ni telemetrie ni heart_beat) : etat perime, on raccroche

INCERTITUDES = [
    "Pilote jamais essayé sur une K2 SE réelle : vérifié seulement contre le simulateur local.",
    "Valeurs de « state » reprises de ha_creality_ws (vérifiées par eux sur K1C, K2 Pro, K2 Plus ; pas sur K2 SE).",
    "Forme de la liste de fichiers, chemin réel, effet de enableSelfTest : à valider sur le firmware de la K2 SE.",
    "Protocole sans authentification : le seul garde-fou est le bouton de lancement et sa confirmation.",
]


def nom_televerse(nom: str) -> str:
    """OrcaSlicer : les espaces deviennent des « _ » ; le reste du nom est garde."""
    return nom.replace(" ", "_")


def chemin_dans_liste(reponse: dict, nom: str) -> str | None:
    """Chemin complet du fichier `nom` dans une reponse a reqGcodeFile, sous ses DEUX formes :
      retGcodeFileInfo2 (famille K2) : tableau d'objets dont "path" est le chemin complet ;
      retGcodeFileInfo  (famille K1) : fileInfo = « dossier:nom:taille:... » separes par « ; »."""
    v2 = reponse.get("retGcodeFileInfo2")
    if isinstance(v2, list):
        for f in v2:
            if isinstance(f, dict) and isinstance(f.get("path"), str) and f["path"].endswith(SOUS_GCODES + nom):
                return f["path"]
    v1 = reponse.get("retGcodeFileInfo")
    if isinstance(v1, dict):
        v1 = v1.get("fileInfo")
    if isinstance(v1, str):
        champ = ":" + nom + ":"
        at = v1.find(champ)
        if at >= 0:
            debut = v1.rfind(";", 0, at) + 1
            dossier = v1[debut:at]
            if dossier:
                return dossier + "/" + nom
    return None


def deriver(brut: dict) -> dict:
    """Etat cumule -> disponibilite (ordre de ha_creality_ws : erreur, auto-test, termine, pause, arrete, impression,
    traitement, repos). « libre » seulement quand c'est sans ambiguite ; fonction pure (testee par table)."""
    out = {"etat_brut": None, "etape": None, "erreur": None, "alertes": []}
    etat = entier(brut.get("state"))
    if etat is None:
        out.update({"disponibilite": INCONNU, "phrase": "État inconnu"})
        return out
    out["etat_brut"] = etat
    err = brut.get("err")
    code = entier(err.get("errcode") if isinstance(err, dict) else err, 0) or 0
    fichier = str(brut.get("printFileName") or "").strip()
    progres = entier(brut.get("printProgress"))
    if progres is None:                               # « is None », pas « or » : un vrai 0 ne doit pas etre remplace
        progres = entier(brut.get("dProgress"))
    auto_test = entier(brut.get("withSelfTest"), 0) or 0
    en_pause = etat == 5 or any(brut.get(k) for k in ("pause", "paused", "isPaused"))
    reste = entier(brut.get("printLeftTime"))
    if reste is None:
        reste = entier(brut.get("printTimeLeft"))
    if code:
        cle = entier(err.get("key")) if isinstance(err, dict) else None
        out["erreur"] = {"code": str(code) + (f" (clé {cle})" if cle else ""),
                         "texte": "erreur signalée par l'imprimante (voir son écran)"}
        dispo, phrase = ERREUR, f"Erreur {code}"
    elif 1 <= auto_test <= 99:
        dispo, phrase, out["etape"] = OCCUPEE, f"Auto-test en cours ({auto_test} %)", "auto-test"
    elif entier(brut.get("deviceState")) == 7:
        dispo, phrase, out["etape"] = OCCUPEE, "Retour à l'origine", "retour à l'origine"
    elif fichier and progres is not None and progres >= 100 and not (etat in (1, 5) and (reste or 0) > 0):
        dispo, phrase = LIBRE, "Prête (dernière impression terminée)"
    elif fichier and en_pause:
        dispo, phrase = OCCUPEE, "En pause"
    elif fichier and etat == 4:
        dispo, phrase = LIBRE, "Prête (dernière impression arrêtée)"
    elif fichier and etat == 1:
        dispo, phrase = OCCUPEE, "Impression en cours"
    elif fichier and etat in (0, 7, 9):
        dispo, phrase, out["etape"] = OCCUPEE, "Traitement en cours", "traitement"
    elif fichier:
        dispo, phrase = INCONNU, f"État non reconnu : {etat}"
    elif etat in (0, 2, 4):
        dispo, phrase = LIBRE, "Prête"
    else:                                             # sans fichier mais avec un code d'activite : on ne devine pas
        dispo, phrase = INCONNU, f"État non reconnu : {etat}"
    if entier(brut.get("materialStatus")) == 1:
        out["alertes"].append({"code": "materialStatus", "texte": "filament non détecté"})
    occupe = dispo == OCCUPEE
    out.update({"disponibilite": dispo, "phrase": phrase,
                "progression_pct": progres if occupe else None, "reste_s": reste if occupe else None,
                "couche": entier(brut.get("layer")) if occupe else None,
                "couches": entier(brut.get("TotalLayer")) if occupe else None,
                "fichier": (fichier.rsplit("/", 1)[-1] or None) if occupe else None})
    return out


class _Http(http.client.HTTPConnection):
    """HTTP dont le socket passe par reseau.ouvrir() (porte unique, comptee, bridee aux adresses locales en essai)."""

    def connect(self):
        self.sock = reseau.ouvrir(self.host, self.port, self.timeout, motif="http")


class PiloteCrealityK2(Pilote):
    nom = "creality_k2"

    def __init__(self, imp: dict, code: str = "", sur_empreinte=None, data=None, inactivite_s: float = 120.0):
        super().__init__(imp, code=code, sur_empreinte=sur_empreinte, data=data, inactivite_s=inactivite_s)
        self._ws: ClientWs | None = None
        self._donnees = threading.Condition()
        self._brut: dict = {}
        self._vus: dict = {}                       # cle -> nombre de messages recus qui la portaient
        self._derniere: dict = {}                  # cle -> dernier message qui la portait
        self._dernier_message = 0.0
        self._derniere_para = 0.0
        self._info: dict | None = None
        self._pas_avant = 0.0
        self._ouverte_a = self._derniere_trame = 0.0
        self._derniere_erreur: ErreurPilote | None = None

    # ------------------------------------------------------------ HTTP
    def _requete(self, methode: str, chemin: str, corps=None, entetes: dict | None = None, delai: float = DELAI_HTTP):
        self._garde()
        conn = _Http(self.adresse, self._port("http"), timeout=delai)
        try:
            conn.request(methode, chemin, body=corps, headers=entetes or {})
            rep = conn.getresponse()
            return rep.status, rep.read()
        except reseau.ReseauInterdit:
            raise
        except (OSError, http.client.HTTPException) as e:
            raise Injoignable(f"{self.adresse}:{self._port('http')} injoignable ({type(e).__name__}: {e})")
        finally:
            conn.close()

    def info(self) -> dict:
        """GET /info : le modele annonce par la machine (F016 pour une K2 SE)."""
        statut, corps = self._requete("GET", "/info")
        if statut != 200:
            raise Injoignable(f"{self.adresse} : /info répond {statut} (est-ce bien une imprimante Creality ?)")
        try:
            d = json.loads(corps.decode("utf8", "replace"))
        except ValueError:
            raise Injoignable(f"{self.adresse} : /info ne renvoie pas du JSON (est-ce bien une imprimante Creality ?)")
        if not isinstance(d, dict):
            raise Injoignable(f"{self.adresse} : réponse /info inattendue")
        self._info = d
        return d

    def _modele_annonce(self) -> tuple[str | None, bool | None]:
        attendus = MODELES_ANNONCES.get(self.imp.get("modele"))
        annonce = str((self._info or {}).get("model") or "").strip() or None
        if not attendus or annonce is None:
            return annonce, None
        return annonce, annonce.upper() in attendus

    # ------------------------------------------------------------ session WebSocket
    def session_ouverte(self) -> bool:
        return bool(self._ws and not self._ws.ferme)

    def _couper(self):
        with self._verrou:
            ws, self._ws = self._ws, None
        if ws:
            ws.fermer()
        with self._donnees:
            self._donnees.notify_all()

    def _session(self) -> ClientWs:
        with self._verrou:
            self._garde()
            if self.session_ouverte():
                return self._ws
            if time.time() < self._pas_avant and self._derniere_erreur:
                raise self._derniere_erreur             # pas de rafale de tentatives vers une imprimante eteinte
            try:
                if self._info is None:
                    self.info()
                try:
                    sock = reseau.ouvrir(self.adresse, self._port("ws"), DELAI_WS, motif="ws")
                except reseau.ReseauInterdit:
                    raise
                except OSError as e:
                    raise Injoignable(f"{self.adresse}:{self._port('ws')} injoignable : {e}")
                ws = ClientWs(sock)
                try:
                    ws.connecter(self.adresse, self._port("ws"), "/", DELAI_WS)
                except (ErreurWs, OSError) as e:
                    sock.close()
                    raise Injoignable(f"{self.adresse} : poignée de main WebSocket impossible ({e})")
            except ErreurPilote as e:
                self._derniere_erreur, self._pas_avant = e, time.time() + 10.0
                raise
            self._derniere_erreur = None
            sock.settimeout(1.0)
            with self._donnees:
                self._brut, self._vus, self._derniere = {}, {}, {}
            self._derniere_para = 0.0
            self._ouverte_a = self._derniere_trame = time.time()
            self._ws = ws
            threading.Thread(target=self._boucle, args=(ws,), name="creality-ws", daemon=True).start()
            return ws

    def _boucle(self, ws: ClientWs):
        try:
            while self._actif and ws is self._ws and not ws.ferme:
                if self.reposer():                      # personne ne regarde plus : on raccroche, meme si
                    break                               # l'imprimante continue d'envoyer sa telemetrie
                try:
                    msg = ws.recevoir()
                except (socket.timeout, TimeoutError):
                    continue
                self._derniere_trame = time.time()
                if "heart_beat" in msg:
                    ws.envoyer("ok")                    # texte nu, pas du JSON (OrcaSlicer, ha_creality_ws)
                    continue
                if msg.strip() == "ok":
                    continue
                try:
                    d = json.loads(msg)
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                with self._donnees:
                    self._dernier_message = time.time()
                    fusionner(self._brut, d)
                    for k in d:
                        self._vus[k] = self._vus.get(k, 0) + 1
                        self._derniere[k] = d
                    self._donnees.notify_all()
        except Exception:
            pass
        finally:
            ws.fermer()
            with self._verrou:
                if self._ws is ws:
                    self._ws = None
            with self._donnees:
                self._donnees.notify_all()

    def _envoyer(self, message: dict):
        try:
            self._session().envoyer(json.dumps(message, separators=(",", ":")))
        except (ErreurWs, OSError) as e:
            self._couper()
            raise Injoignable(f"{self.adresse} : envoi impossible ({e})")

    def _attendre(self, condition, delai: float) -> bool:
        fin = time.time() + delai
        with self._donnees:
            while not condition():
                reste = fin - time.time()
                if reste <= 0 or not self.session_ouverte():
                    return condition()
                self._donnees.wait(min(reste, 0.25))
            return True

    def _demander_etat(self, force: bool = False):
        if force or time.time() - self._derniere_para > PARA_MIN_S:
            self._derniere_para = time.time()
            self._envoyer({"method": "get", "params": {"ReqPrinterPara": 1}})

    # ------------------------------------------------------------ lecture
    def etat(self, frais: bool = False) -> dict:
        self._garde()
        if self.session_ouverte() and time.time() - self._derniere_trame > SILENCE_MAX_S:
            silence = time.time() - self._derniere_trame
            self._couper()                                 # imprimante eteinte ou reseau coupe : ne pas servir un vieil etat
            raise Injoignable(f"{self.adresse} : plus aucune trame depuis {silence:.0f} s (imprimante éteinte ?)")
        self._session()
        t_demande = time.time()
        self._demander_etat(force=frais)
        if frais:
            # la vraie K2 n'envoie que les champs QUI ONT CHANGE : si son etat n'a pas bouge, "state" ne revient pas.
            # Toute trame recue apres la demande prouve qu'elle repond ; l'etat connu reste a jour par fusion.
            ok = self._attendre(lambda: self._dernier_message >= t_demande and "state" in self._brut, 6.0)
            if not ok:
                self._couper()
                raise Injoignable(f"{self.adresse} : l'imprimante ne répond plus")
        elif not self._attendre(lambda: "state" in self._brut, 6.0):
            if not self.session_ouverte():
                raise Injoignable(f"{self.adresse} : la connexion s'est fermée avant le premier état")
            raise Injoignable(f"{self.adresse} : connectée, mais aucun état reçu")
        if time.time() - self._ouverte_a < 3.0:                   # l'etat complet arrive en plusieurs trames
            self._attendre(lambda: "nozzleTemp" in self._brut and "materialStatus" in self._brut, 0.8)
        with self._donnees:
            brut = json.loads(json.dumps(self._brut))
            age = time.time() - self._dernier_message
        out = deriver(brut)
        annonce, conforme = self._modele_annonce()
        out.update({
            "buse_c": nombre(brut.get("nozzleTemp")), "buse_cible_c": nombre(brut.get("targetNozzleTemp")),
            "plateau_c": nombre(brut.get("bedTemp0")), "plateau_cible_c": nombre(brut.get("targetBedTemp0")),
            "age_s": round(age, 1), "firmware": str((self._info or {}).get("version") or "") or None,
            "modele_annonce": annonce, "modele_conforme": conforme,
            "filament_detecte": None if brut.get("materialStatus") is None else entier(brut.get("materialStatus")) != 1,
            "incertitudes": list(INCERTITUDES), "lu_a": time.time(),
            # champs BRUTS d'avancement tels que la K2 les envoie (diagnostic : leurs noms varient selon les firmwares)
            "brut_suivi": {k: v for k, v in brut.items() if isinstance(v, (int, float, str)) and any(
                m in k.lower() for m in ("progress", "layer", "time", "left", "state", "pause", "job", "file"))}})
        return out

    def bobines(self) -> dict:
        """K2 SE pilotee sans changeur : une seule matiere, celle du porte-bobine."""
        e = self.etat()
        return {"changeur": None,
                "externe": {"present": e["filament_detecte"], "matiere": None, "nom": None, "couleur": None,
                            "id_filament": None, "restant_pct": None, "actif": True},
                "actif": {"type": "externe"},
                "incertitudes": ["L'imprimante ne dit pas quelle matière est chargée : c'est la bobine choisie dans "
                                 "l'application qui fait foi.",
                                 "materialStatus = 1 (« filament non détecté ») repris de ha_creality_ws."]}

    # ------------------------------------------------------------ ecriture (toujours a la demande de l'utilisateur)
    def televerser(self, fichier, nom: str | None = None, sur_progres=None) -> dict:
        self._garde()
        nom = nom_televerse(nom or os.path.basename(str(fichier)))
        if "/" in nom or "\\" in nom or '"' in nom or not nom.lower().endswith(".gcode"):
            raise Refus("nom de fichier distant invalide")
        taille = os.path.getsize(fichier)
        frontiere = "----shw3dlab" + uuid.uuid4().hex
        tete = (f'--{frontiere}\r\nContent-Disposition: form-data; name="file"; filename="{nom}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode("utf8")
        queue = f"\r\n--{frontiere}--\r\n".encode("ascii")
        t0 = time.time()
        conn = _Http(self.adresse, self._port("http"), timeout=60.0)
        try:
            conn.putrequest("POST", "/upload/" + urllib.parse.quote(nom, safe=""))
            conn.putheader("Content-Type", f"multipart/form-data; boundary={frontiere}")
            conn.putheader("Content-Length", str(len(tete) + taille + len(queue)))
            conn.endheaders()
            conn.send(tete)
            envoye = 0
            with open(fichier, "rb") as fp:
                while True:
                    buf = fp.read(65536)
                    if not buf:
                        break
                    conn.send(buf)
                    envoye += len(buf)
                    if sur_progres and taille:
                        sur_progres(envoye / taille)
            conn.send(queue)
            rep = conn.getresponse()
            corps = rep.read()
        except reseau.ReseauInterdit:
            raise
        except (OSError, http.client.HTTPException) as e:
            raise Injoignable(f"{self.adresse} : envoi du fichier interrompu ({type(e).__name__}: {e})")
        finally:
            conn.close()
        if not 200 <= rep.status < 300:
            raise Refus(f"l'imprimante refuse le fichier (HTTP {rep.status}) : {corps[:120].decode('utf8', 'replace')}")
        return {"nom": nom, "octets": envoye, "duree_s": round(time.time() - t0, 2), "taille_verifiee": None,
                "emplacement": "printer_data/gcodes"}

    def chemin_fichier(self, nom: str) -> tuple[str, str]:
        """-> (chemin sur l'imprimante, "liste" | "repli"). L'imprimante peut repondre avant d'avoir indexe le fichier :
        on redemande toutes les 500 ms pendant 3 s (comme OrcaSlicer)."""
        fin = time.time() + LISTE_ESSAIS_S
        cles = ("retGcodeFileInfo2", "retGcodeFileInfo")
        while True:
            n = sum(self._vus.get(k, 0) for k in cles)
            self._envoyer({"method": "get", "params": {"reqGcodeFile": 1}})
            if self._attendre(lambda: sum(self._vus.get(k, 0) for k in cles) > n, DELAI_REPONSE):
                with self._donnees:
                    for k in cles:
                        chemin = chemin_dans_liste(self._derniere.get(k) or {}, nom)
                        if chemin:
                            return chemin, "liste"
            if time.time() + LISTE_PAUSE_S >= fin:
                break
            time.sleep(LISTE_PAUSE_S)
        return DOSSIER_REPLI[self.imp["modele"]] + "/" + nom, "repli"

    def lancer(self, nom_distant: str, options: dict | None = None) -> dict:
        self._garde()
        o = dict(options or {})
        nom = nom_televerse(nom_distant)
        self._session()
        chemin, source = self.chemin_fichier(nom)
        if source == "repli" and not o.get("accepter_chemin_repli", True):
            raise Refus(f"le fichier {nom} n'apparaît pas dans la liste de l'imprimante")
        params = {"opGcodeFile": "printprt:" + chemin, "enableSelfTest": 1 if o.get("auto_test") else 0}
        n = self._vus.get("state", 0)
        self._envoyer({"method": "set", "params": params})
        # lecture « au mieux » : la famille K1 coupe la connexion juste apres avoir accepte, ce n'est pas un echec
        def parti():
            b = self._brut
            return (entier(b.get("state")) == 1 or (entier(b.get("withSelfTest"), 0) or 0) in range(1, 100)
                    ) and str(b.get("printFileName") or "").endswith(nom)
        demarre = self._attendre(lambda: self._vus.get("state", 0) > n and parti(), 8.0)
        coupee = not self.session_ouverte()
        if not demarre and coupee:
            try:                                             # une seule reprise, pour lire l'etat apres la coupure
                self._demander_etat(force=True)
                demarre = self._attendre(parti, 6.0)
            except ErreurPilote:
                pass
        with self._donnees:
            err = self._brut.get("err")
            brut_etat = entier(self._brut.get("state"))
        code = entier(err.get("errcode") if isinstance(err, dict) else err, 0) or 0
        if code and not demarre:
            raise Refus(f"l'imprimante signale l'erreur {code} après la commande de lancement (voir son écran)")
        out = {"commande": {"method": "set", "params": params}, "chemin": chemin, "chemin_source": source,
               "accepte": True if demarre else None, "demarre": True if demarre else None, "etat_brut": brut_etat,
               "connexion_coupee_par_imprimante": coupee}
        if source == "repli":
            out["avertissement"] = ("Le fichier n'apparaissait pas encore dans la liste de l'imprimante : chemin par "
                                    "défaut utilisé.")
        if not demarre:
            out["message"] = "Commande envoyée, mais démarrage non observé : regarde l'écran de l'imprimante."
        return out

    def _commande_simple(self, params: dict, nom: str) -> dict:
        self._garde()
        self._envoyer({"method": "set", "params": params})
        return {"commande": nom, "accepte": None}           # ce protocole n'accuse pas reception : l'etat fera foi

    def annuler(self) -> dict:
        return self._commande_simple({"stop": 1}, "stop")

    def pause(self) -> dict:
        return self._commande_simple({"pause": 1}, "pause")

    def reprendre(self) -> dict:
        return self._commande_simple({"pause": 0}, "reprise")

    # ------------------------------------------------------------ camera (lecture seule)
    def photo(self) -> bytes:
        """Instantane de la webcam (mjpg-streamer des Creality K1/K2 : GET http://<ip>:8080/?action=snapshot). La K2 SE
        n'a PAS de camera d'origine : seulement si une camera a ete ajoutee et declaree (ports.camera dans la fiche).
        Jamais essaye sur la machine reelle (voir POUR_HUGO)."""
        if not reg.MODELES[self.imp["modele"]].get("camera") and "camera" not in (self.imp.get("ports") or {}):
            raise ErreurPilote(f"{self.imp.get('nom', 'imprimante')} : pas de caméra déclarée (la K2 SE n'en a pas "
                               "d'origine ; ajoute « camera » dans les ports de sa fiche si tu en branches une)")
        self._garde()
        conn = _Http(self.adresse, self._port("camera"), timeout=8.0)
        try:
            conn.request("GET", "/?action=snapshot")
            rep = conn.getresponse()
            corps = rep.read()
        except reseau.ReseauInterdit:
            raise
        except (OSError, http.client.HTTPException) as e:
            raise Injoignable(f"{self.adresse}:{self._port('camera')} caméra injoignable ({type(e).__name__}: {e})")
        finally:
            conn.close()
        if rep.status != 200 or not corps.startswith(b"\xff\xd8"):
            raise Refus(f"caméra : réponse {rep.status} sans image JPEG")
        return corps
