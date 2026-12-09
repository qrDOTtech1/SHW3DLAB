"""Pilote Bambu Lab (A1, AMS lite) en reseau local : MQTT TLS 8883 (etat, commandes) + FTPS implicite 990 (fichier).

Ecrit d'apres le code de ha-bambulab, bambulabs_api, Bambu Studio et OpenBambuAPI (voir la specification du chantier).
JAMAIS essaye sur une A1 reelle : seulement contre le simulateur local (atelier/impression/simulateurs/bambu.py).
Chaque point incertain est renvoye dans `etat()["incertitudes"]` et rien n'est presente comme prouve.

Regles suivies :
  * utilisateur « bblp », mot de passe = code d'acces LAN ; le certificat est controle AVANT l'envoi du code (tls.py) ;
  * l'A1 n'envoie que les champs modifies : l'etat est cumule par fusion recursive apres un « pushall » ;
  * pas plus d'un pushall par 5 minutes (limite ecrite pour le P1P) ;
  * fichier depose a la racine de la carte SD, sans conn.unwrap() apres STOR, session TLS reutilisee sur le canal de
    donnees ; lancement par project_file avec file:///sdcard/<fichier> (repli ftp:///<fichier> au choix de l'utilisateur) ;
  * ams_mapping : une entree par filament DU PROJET, valeur = ams*4 + emplacement, -1 si non utilise ; la bobine
    externe n'y figure jamais (elle vaut -1) et n'apparait que dans ams_mapping2 ({ams_id: 254, slot_id: 0}).
"""
from __future__ import annotations

import ftplib
import json
import os
import threading
import time
import uuid

from atelier.impression.pilotes import reseau, tls
from atelier.impression.pilotes.base import (ERREUR, INCONNU, LIBRE, OCCUPEE, ErreurPilote, Injoignable, Pilote, Refus,
                                             entier, fusionner, nombre)
from atelier.impression.pilotes.mqtt import ClientMqtt, ErreurMqtt, RefusMqtt

UTILISATEUR = "bblp"
ETAPES = {0: "impression", 1: "nivellement du plateau", 2: "préchauffe du plateau", 3: "compensation de vibration",
          4: "changement de filament", 5: "pause (M400)", 6: "pause : fin de filament", 7: "chauffe de la buse",
          8: "calibration de l'extrusion", 13: "retour à l'origine", 14: "nettoyage de la buse",
          16: "pause demandée", 22: "déchargement du filament", 24: "chargement du filament"}
REPOS = (255, -1)
ETATS_LIBRES = ("IDLE", "FINISH", "FAILED")
ETATS_OCCUPES = ("PREPARE", "RUNNING", "PAUSE", "SLICING")
PHRASES = {"IDLE": "Prête", "FINISH": "Prête (dernière impression terminée)",
           "FAILED": "Prête (dernière impression interrompue)", "PREPARE": "Préparation",
           "RUNNING": "Impression en cours", "PAUSE": "En pause", "SLICING": "Tranchage en cours"}
ERREUR_ANNULATION = 0x0300400C          # 50348044 : « impression annulee » (ha-bambulab), retombe a 0 seule
BIT_SIGNATURE = 0x20000000              # print.fun : commande signee exigee (controle d'autorisation actif)
BIT_FLAG3_AUTORISATION, BIT_FLAG3_PRISE_EN_CHARGE = 0x10, 0x10000
REFUS_SIGNATURE = ("verify failed", "84033547")
MODELES_ANNONCES = {"bambu_a1": {"produit": "Bambu Lab A1", "projet": "N2S"}}
PLATEAUX = ("auto", "textured_plate", "cool_plate", "hot_plate")
PUSHALL_MIN_S = 300.0

INCERTITUDES = [
    "Pilote jamais essayé sur une A1 réelle : vérifié seulement contre le simulateur local.",
    "Lecture du contrôle d'autorisation (print.fun / print.flag3) issue de la rétro-ingénierie de ha-bambulab.",
    "ams_mapping2 et l'identifiant 254 de la bobine externe : à confirmer sur une trame réelle.",
    "Forme de l'accusé de réception de project_file sur A1 inconnue : un lancement sans accusé est dit « non confirmé ».",
]


def code_erreur(v) -> str:
    """50348044 -> « 0300-400C » (forme des pages d'aide Bambu)."""
    h = f"{int(v) & 0xFFFFFFFF:08X}"
    return f"{h[:4]}-{h[4:]}"


def lire_autorisation(fun, flag3) -> dict:
    """Le firmware exige-t-il des commandes signees (donc le mode developpeur pour nous) ? None = inconnu."""
    if isinstance(fun, str) and fun.strip():
        try:
            v = int(fun.strip(), 16)
            return {"signature_exigee": bool(v & BIT_SIGNATURE), "source": "fun"}
        except ValueError:
            pass
    f3 = entier(flag3)
    if f3 is not None:
        return {"signature_exigee": bool(f3 & BIT_FLAG3_AUTORISATION), "source": "flag3",
                "prise_en_charge": bool(f3 & BIT_FLAG3_PRISE_EN_CHARGE)}
    return {"signature_exigee": None, "source": None}


def _est_emplacement(c) -> bool:
    return isinstance(c, int) and not isinstance(c, bool)


def correspondance_ams(corr) -> tuple[bool, list, list]:
    """`corr` : une entree par filament DU PROJET (indice i = filament i+1 du trancheur = outil T<i>) :
    entier ams*4 + emplacement | "externe" | None (filament non utilise sur ce plateau).
    -> (use_ams, ams_mapping, ams_mapping2), tels que Bambu Studio les envoie."""
    if not isinstance(corr, (list, tuple)) or not corr:
        raise ValueError("correspondance : une entrée par filament du projet attendue")
    if any(c == "externe" for c in corr) and any(_est_emplacement(c) for c in corr):
        raise ValueError("bobine externe et changeur dans la même impression : non géré")
    m1, m2 = [], []
    for c in corr:
        if c is None:
            m1.append(-1)
            m2.append({"ams_id": 255, "slot_id": 255})
        elif c == "externe":
            m1.append(-1)                                     # jamais 254 dans ams_mapping (source Bambu Studio)
            m2.append({"ams_id": 254, "slot_id": 0})
        elif _est_emplacement(c) and 0 <= c < 16:
            m1.append(c)
            m2.append({"ams_id": c // 4, "slot_id": c % 4})
        else:
            raise ValueError(f"correspondance invalide : {c!r}")
    return any(v >= 0 for v in m1), m1, m2


def commande_project_file(fichier: str, *, sequence: str, correspondance, plateau: int = 1, url: str = "sdcard",
                          plateau_type: str = "auto", timelapse: bool = False, nivellement: bool = True,
                          calibrage_debit: bool = True, compensation_vibrations: bool = True,
                          inspection_couche: bool = False) -> dict:
    """La commande de lancement, sans effet de bord (testee champ par champ contre la specification)."""
    if url not in ("sdcard", "ftp"):
        raise ValueError("url : « sdcard » ou « ftp »")
    if plateau_type not in PLATEAUX:
        raise ValueError(f"plateau inconnu : {plateau_type!r}")
    if not isinstance(plateau, int) or isinstance(plateau, bool) or plateau < 1:
        raise ValueError("numéro de plateau invalide")
    if "/" in fichier or "\\" in fichier or not fichier.lower().endswith(".3mf"):
        raise ValueError("nom de fichier distant invalide")
    use_ams, m1, m2 = correspondance_ams(correspondance)
    base = fichier[:-len(".gcode.3mf")] if fichier.lower().endswith(".gcode.3mf") else fichier[:-len(".3mf")]
    return {"print": {
        "sequence_id": str(sequence), "command": "project_file", "param": f"Metadata/plate_{plateau}.gcode",
        "url": ("file:///sdcard/" if url == "sdcard" else "ftp:///") + fichier, "file": fichier, "md5": "",
        "subtask_name": base, "project_id": "0", "profile_id": "0", "task_id": "0", "subtask_id": "0",
        "bed_type": plateau_type, "timelapse": bool(timelapse),
        "bed_leveling": bool(nivellement), "auto_bed_leveling": 1 if nivellement else 0,
        "flow_cali": bool(calibrage_debit), "extrude_cali_flag": 1 if calibrage_debit else 0,
        "vibration_cali": bool(compensation_vibrations), "layer_inspect": bool(inspection_couche),
        "use_ams": use_ams, "ams_mapping": m1, "ams_mapping2": m2}}


def couleur(v) -> str | None:
    """« FF6410FF » (RRGGBBAA) -> « #ff6410 »."""
    s = str(v or "").strip().lstrip("#")
    if len(s) >= 6 and all(c in "0123456789abcdefABCDEF" for c in s[:6]):
        return "#" + s[:6].lower()
    return None


def lire_emplacement(t: dict, present: bool | None) -> dict:
    matiere = str(t.get("tray_type") or "").strip()
    if present is None:
        present = bool(matiere)
    reste = entier(t.get("remain"))
    return {"present": bool(present), "matiere": (matiere or None) if present else None,
            "nom": (str(t.get("tray_sub_brands") or "").strip() or None) if present else None,
            "couleur": couleur(t.get("tray_color")) if present else None,
            "id_filament": (str(t.get("tray_info_idx") or "").strip() or None) if present else None,
            "restant_pct": reste if present and reste is not None and 0 <= reste <= 100 else None,
            "temp_min_c": entier(t.get("nozzle_temp_min")), "temp_max_c": entier(t.get("nozzle_temp_max"))}


def lire_bobines(brut: dict, modules: list) -> dict:
    """Emplacements du changeur et bobine externe, depuis l'etat cumule."""
    ams = brut.get("ams") if isinstance(brut.get("ams"), dict) else {}
    unites = [u for u in (ams.get("ams") or []) if isinstance(u, dict)]
    try:
        bits_unites = int(str(ams.get("ams_exist_bits") or "0"), 16)
    except ValueError:
        bits_unites = 0
    try:
        bits = int(str(ams.get("tray_exist_bits")), 16) if ams.get("tray_exist_bits") not in (None, "") else None
    except ValueError:
        bits = None
    actif_brut = entier(ams.get("tray_now"), 255)
    nom_changeur = None
    for m in modules or []:
        n = str(m.get("name") or "")
        if n.startswith("ams_f1"):
            nom_changeur = "AMS lite"
        elif n.startswith("ams/") and not nom_changeur:
            nom_changeur = "AMS"
    changeur = None
    if unites or bits_unites:
        emplacements = []
        for u in unites[:1]:                                  # A1 : une seule unite (AMS lite)
            uid = entier(u.get("id"), 0)
            for t in sorted((x for x in (u.get("tray") or []) if isinstance(x, dict)),
                            key=lambda x: entier(x.get("id"), 0)):
                i = entier(t.get("id"), 0)
                absolu = uid * 4 + i
                e = lire_emplacement(t, None if bits is None else bool(bits >> absolu & 1))
                e.update({"index": absolu, "numero": i + 1, "actif": actif_brut == absolu})
                emplacements.append(e)
        changeur = {"present": True, "nom": nom_changeur or "changeur", "emplacements": emplacements}
    vt = brut.get("vt_tray") if isinstance(brut.get("vt_tray"), dict) else None
    externe = None
    if vt is not None:
        externe = lire_emplacement(vt, bool(str(vt.get("tray_type") or "").strip()))
        externe.update({"id": entier(vt.get("id"), 254), "actif": actif_brut == 254})
    if actif_brut == 255:
        actif = {"type": "aucun"}
    elif actif_brut == 254:
        actif = {"type": "externe"}
    else:
        actif = {"type": "emplacement", "index": actif_brut}
    return {"changeur": changeur, "externe": externe, "actif": actif}


def deriver(brut: dict) -> dict:
    """Etat cumule -> disponibilite. Fonction pure (testee par table)."""
    gs = str(brut.get("gcode_state") or "").upper()
    stg = entier(brut.get("stg_cur"))
    err = entier(brut.get("print_error"), 0) or 0
    hms = [h for h in (brut.get("hms") or []) if isinstance(h, dict)]
    out = {"etat_brut": gs or None, "etape": None if stg in REPOS or stg is None else ETAPES.get(stg, f"étape {stg}"),
           "erreur": None, "alertes": []}
    for h in hms:
        out["alertes"].append({"code": f"{(entier(h.get('attr'), 0) or 0) & 0xFFFFFFFF:08X}-"
                                       f"{(entier(h.get('code'), 0) or 0) & 0xFFFFFFFF:08X}", "source": "hms"})
    if not gs:
        dispo, phrase = INCONNU, "État inconnu"
    elif gs in ETATS_OCCUPES:
        dispo, phrase = OCCUPEE, PHRASES[gs]
    elif gs in ETATS_LIBRES:
        dispo, phrase = LIBRE, PHRASES[gs]
        if stg is not None and stg not in REPOS:              # une etape en cours alors que le travail est dit fini
            dispo, phrase = OCCUPEE, f"Occupée ({out['etape']})"
    else:
        dispo, phrase = INCONNU, f"État non reconnu : {gs}"
    if err and err != ERREUR_ANNULATION:
        out["erreur"] = {"code": code_erreur(err), "texte": "erreur signalée par l'imprimante (voir son écran)"}
        if dispo != OCCUPEE:
            dispo, phrase = ERREUR, f"Erreur {code_erreur(err)}"
    elif hms and dispo == LIBRE:
        dispo, phrase = ERREUR, f"Alerte {out['alertes'][0]['code']} (voir l'écran de l'imprimante)"
    out.update({"disponibilite": dispo, "phrase": phrase})
    return out


class _FtpImplicite(ftplib.FTP_TLS):
    """FTPS implicite : TLS des la connexion. Tous les sockets passent par reseau.ouvrir() ; le canal de donnees
    reutilise la session TLS du canal de commande (exige par l'imprimante)."""

    def __init__(self, canal: tls.Canal, delai: float):
        super().__init__(context=canal.ctx, timeout=delai)
        self._canal = canal

    def connect(self, host="", port=0, timeout=-999, source_address=None):
        self.host, self.port = host, port
        try:
            brut = reseau.ouvrir(host, port, self.timeout, motif="ftps")
        except reseau.ReseauInterdit:
            raise
        except OSError as e:
            raise Injoignable(f"{host}:{port} injoignable (transfert de fichier) : {e}")
        self.af = brut.family
        self.sock = self._canal.envelopper(brut, "ftps", host)
        self.sock.settimeout(self.timeout)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        hote, port = self.makepasv()                # ftplib garde l'adresse du canal de commande, pas celle du 227
        conn = reseau.ouvrir(hote, port, self.timeout, motif="ftps-donnees")
        try:
            if rest is not None:
                self.sendcmd(f"REST {rest}")
            rep = self.sendcmd(cmd)
            if rep[0] == "2":
                rep = self.getresp()
            if rep[0] != "1":
                raise ftplib.error_reply(rep)
        except Exception:
            conn.close()
            raise
        if self._prot_p:
            conn = self._canal.envelopper(conn, "ftps", hote, session=self.sock.session)
            conn.settimeout(self.timeout)
        return conn, None

    def deposer(self, nom: str, fp, taille: int, sur_progres=None, bloc: int = 65536) -> int:
        """STOR sans conn.unwrap() : l'imprimante ne repond pas au close_notify, ftplib.storbinary y resterait bloque
        (ha-bambulab : storbinary_no_unwrap ; bambulabs_api : meme chose)."""
        self.voidcmd("TYPE I")
        conn, _ = self.ntransfercmd(f"STOR {nom}")
        envoye = 0
        try:
            while True:
                buf = fp.read(bloc)
                if not buf:
                    break
                conn.sendall(buf)
                envoye += len(buf)
                if sur_progres and taille:
                    sur_progres(envoye / taille)
        finally:
            conn.close()
        self.voidresp()
        return envoye


class PiloteBambu(Pilote):
    nom = "bambu"

    def __init__(self, imp: dict, code: str = "", sur_empreinte=None, data=None, inactivite_s: float = 120.0):
        super().__init__(imp, code=code, sur_empreinte=sur_empreinte, data=data, inactivite_s=inactivite_s)
        self.serie = str(imp.get("numero_serie") or "").strip()
        self.canal = tls.Canal(self.serie, imp.get("empreintes_tls"), sur_empreinte, data)
        self._mqtt: ClientMqtt | None = None
        self._donnees = threading.Condition()
        self._brut: dict = {}
        self._modules: list = []
        self._complets = 0                      # nombre de trames d'etat completes recues sur cette session
        self._demarrages: list = []             # etats « occupes » atteints depuis un etat libre (PREPARE, PAUSE...)
        self._versions = 0
        self._accuses: dict = {}
        self._autorisation = {"signature_exigee": None, "source": None}
        self._dernier_message = 0.0
        self._dernier_pushall = 0.0
        self._seq = 20000
        self._pas_avant = 0.0
        self._derniere_erreur: ErreurPilote | None = None

    # ------------------------------------------------------------ session MQTT
    def session_ouverte(self) -> bool:
        return bool(self._mqtt and self._mqtt.ouvert)

    def _couper(self):
        with self._verrou:
            client, self._mqtt = self._mqtt, None
        if client:
            client.fermer()

    def _sujet(self, sens: str) -> str:
        return f"device/{self.serie}/{sens}"

    def _session(self) -> ClientMqtt:
        with self._verrou:
            self._garde()
            if self.session_ouverte():
                return self._mqtt
            if not self.serie:
                raise Refus("numéro de série manquant")
            if not self._code:
                raise Refus("code d'accès manquant : saisis-le dans la fiche de l'imprimante")
            if time.time() < self._pas_avant and self._derniere_erreur:
                raise self._derniere_erreur         # pas de rafale de tentatives (mauvais code, imprimante eteinte)
            try:
                client = self._ouvrir_session()
            except ErreurPilote as e:
                self._derniere_erreur, self._pas_avant = e, time.time() + 15.0
                raise
            self._derniere_erreur = None
            self._mqtt = client
            return client

    def _ouvrir_session(self) -> ClientMqtt:
        sock = self.canal.ouvrir(self.adresse, self._port("mqtt"), "mqtt")
        client = ClientMqtt(sock, self._sur_message, self._sur_fermeture, garde_s=60, sur_tic=self.reposer)
        try:
            client.connecter(f"shw3dlab_{uuid.uuid4().hex[:10]}", UTILISATEUR, self._code)
            client.abonner(self._sujet("report"))
        except RefusMqtt as e:
            client.fermer()
            raise Refus(f"l'imprimante refuse la connexion : {e}. Vérifie le code d'accès (écran : Réglages > WLAN) "
                        "et que le mode LAN est activé.")
        except (ErreurMqtt, OSError) as e:
            client.fermer()
            raise Injoignable(f"{self.adresse} : session MQTT impossible ({e})")
        with self._donnees:
            self._brut, self._modules, self._complets, self._versions = {}, [], 0, 0
            self._accuses.clear()
            self._autorisation = {"signature_exigee": None, "source": None}
        self._publier_sur(client, {"pushing": {"sequence_id": "0", "command": "pushall"}})
        self._dernier_pushall = time.time()
        self._publier_sur(client, {"info": {"sequence_id": "0", "command": "get_version"}})
        return client

    def _publier_sur(self, client: ClientMqtt, message: dict):
        try:
            client.publier(self._sujet("request"), json.dumps(message))
        except (ErreurMqtt, OSError) as e:
            raise Injoignable(f"{self.adresse} : envoi impossible ({e})")

    def _publier(self, message: dict):
        self._publier_sur(self._session(), message)

    def _sequence(self) -> str:
        with self._verrou:
            self._seq += 1
            return str(self._seq)

    def _sur_fermeture(self, erreur):
        with self._donnees:
            self._donnees.notify_all()

    def _sur_message(self, sujet: str, charge: bytes):
        try:
            d = json.loads(charge)
        except ValueError:
            return
        if not isinstance(d, dict):
            return
        with self._donnees:
            self._dernier_message = time.time()
            p = d.get("print")
            if isinstance(p, dict):
                if p.get("command") == "push_status":
                    avant = str(self._brut.get("gcode_state") or "")
                    fusionner(self._brut, {k: v for k, v in p.items() if k not in ("command", "sequence_id", "msg")})
                    apres = str(self._brut.get("gcode_state") or "")
                    if apres in ETATS_OCCUPES and avant not in ETATS_OCCUPES and self._complets:
                        self._demarrages.append(apres)      # memoire d'un depart, meme si le travail finit vite
                    if "gcode_state" in p:
                        self._complets += 1
                    if "fun" in p or "flag3" in p:           # suivi dans les deux sens, a chaque trame qui les porte
                        a = lire_autorisation(self._brut.get("fun"), self._brut.get("flag3"))
                        if a["signature_exigee"] is not None:
                            self._autorisation = a
                elif p.get("command"):
                    self._accuses[str(p.get("sequence_id"))] = p
            i = d.get("info")
            if isinstance(i, dict) and i.get("command") == "get_version":
                if isinstance(i.get("module"), list):
                    self._modules = [m for m in i["module"] if isinstance(m, dict)]
                self._versions += 1
            self._donnees.notify_all()

    def _attendre(self, condition, delai: float) -> bool:
        fin = time.time() + delai
        with self._donnees:
            while not condition():
                reste = fin - time.time()
                if reste <= 0 or not self.session_ouverte():
                    return condition()
                self._donnees.wait(min(reste, 0.5))
            return True

    def _aller_retour(self, delai: float = 6.0):
        """Prouve que l'imprimante repond MAINTENANT (avant un lancement) : pushall si le dernier date de plus de
        5 minutes, sinon get_version (leger, sans limite connue)."""
        if time.time() - self._dernier_pushall > PUSHALL_MIN_S:
            n = self._complets
            self._publier({"pushing": {"sequence_id": "0", "command": "pushall"}})
            self._dernier_pushall = time.time()
            ok = self._attendre(lambda: self._complets > n, delai)
        else:
            n = self._versions
            self._publier({"info": {"sequence_id": "0", "command": "get_version"}})
            ok = self._attendre(lambda: self._versions > n, delai)
        if not ok:
            self._couper()
            raise Injoignable(f"{self.adresse} : l'imprimante ne répond plus")

    # ------------------------------------------------------------ lecture
    def _modele_annonce(self, modules: list) -> tuple[str | None, bool | None]:
        attendu = MODELES_ANNONCES.get(self.imp.get("modele"))
        produit = next((str(m["product_name"]) for m in modules if m.get("product_name")), None)
        projet = next((str(m["project_name"]) for m in modules if m.get("project_name")), None)
        if not attendu or not (produit or projet):
            return produit or projet, None
        if produit:
            return produit, produit.strip().lower() == attendu["produit"].lower()
        return projet, projet.strip().upper() == attendu["projet"]

    def _premier_etat(self):
        self._session()
        if not self._attendre(lambda: self._complets > 0, 8.0):
            if not self.session_ouverte():
                raise Injoignable(f"{self.adresse} : la session s'est fermée avant le premier état")
            raise Injoignable(f"{self.adresse} : connectée, mais aucun état reçu (numéro de série {self.serie} exact ?)")

    def etat(self, frais: bool = False) -> dict:
        self._garde()
        self._premier_etat()
        if frais:
            self._aller_retour()
        else:
            self._attendre(lambda: self._versions > 0, 2.0)   # le modele annonce arrive juste apres le premier etat
        with self._donnees:
            brut = json.loads(json.dumps(self._brut))
            modules = list(self._modules)
            autorisation = dict(self._autorisation)
            age = time.time() - self._dernier_message
        out = deriver(brut)
        reste_min = entier(brut.get("mc_remaining_time"))
        annonce, conforme = self._modele_annonce(modules)
        firmware = next((str(m.get("sw_ver")) for m in modules if m.get("name") == "ota" and m.get("sw_ver")), None)
        if autorisation["signature_exigee"]:
            autorisation["message"] = ("L'imprimante semble exiger des commandes signées : sans le mode développeur "
                                       "(Réglages > WLAN > Developer Mode) elle refusera le lancement.")
        occupe = out["disponibilite"] == OCCUPEE
        out.update({
            "progression_pct": entier(brut.get("mc_percent")) if occupe else None,
            "reste_s": reste_min * 60 if occupe and reste_min is not None else None,
            "couche": entier(brut.get("layer_num")) if occupe else None,
            "couches": entier(brut.get("total_layer_num")) if occupe else None,
            "fichier": (str(brut.get("subtask_name") or brut.get("gcode_file") or "") or None) if occupe else None,
            "buse_c": nombre(brut.get("nozzle_temper")), "buse_cible_c": nombre(brut.get("nozzle_target_temper")),
            "plateau_c": nombre(brut.get("bed_temper")), "plateau_cible_c": nombre(brut.get("bed_target_temper")),
            "age_s": round(age, 1), "firmware": firmware, "modele_annonce": annonce, "modele_conforme": conforme,
            "autorisation": autorisation, "tls": self.canal.resume(), "incertitudes": list(INCERTITUDES),
            "lu_a": time.time()})
        return out

    def bobines(self) -> dict:
        self._garde()
        self._premier_etat()
        self._attendre(lambda: self._versions > 0, 2.0)
        with self._donnees:
            out = lire_bobines(self._brut, self._modules)
        out["incertitudes"] = ["Identifiant de la bobine externe (254) à confirmer sur une trame réelle (print.vt_tray.id)."]
        return out

    # ------------------------------------------------------------ ecriture (toujours a la demande de l'utilisateur)
    def televerser(self, fichier, nom: str | None = None, sur_progres=None) -> dict:
        self._garde()
        if not self._code:
            raise Refus("code d'accès manquant")
        nom = nom or os.path.basename(str(fichier))
        if "/" in nom or "\\" in nom:
            raise Refus("nom de fichier distant invalide")
        taille = os.path.getsize(fichier)
        t0 = time.time()
        ftp = _FtpImplicite(self.canal, delai=30.0)
        try:
            ftp.connect(self.adresse, self._port("ftps"))
            try:
                ftp.login(UTILISATEUR, self._code)
            except ftplib.error_perm as e:
                raise Refus(f"le service de fichiers de l'imprimante refuse le code d'accès ({e})")
            ftp.prot_p()
            with open(fichier, "rb") as fp:
                try:
                    envoye = ftp.deposer(nom, fp, taille, sur_progres)
                except ftplib.error_perm as e:
                    raise Refus(f"l'imprimante refuse le fichier ({e}) : carte microSD absente, pleine ou protégée ?")
            verifiee = None
            try:
                verifiee = ftp.size(nom) == taille
            except (ftplib.Error, OSError):
                pass                                          # SIZE non garanti sur le firmware : controle « au mieux »
            if verifiee is False:
                raise Refus(f"taille du fichier déposé différente de l'original ({nom}) : envoi à refaire")
            try:
                ftp.quit()
            except (ftplib.Error, OSError, EOFError):
                pass
        except (ErreurPilote, reseau.ReseauInterdit):
            raise
        except (ftplib.Error, OSError, EOFError) as e:
            raise Injoignable(f"{self.adresse} : transfert de fichier interrompu ({type(e).__name__}: {e})")
        finally:
            try:
                ftp.close()
            except Exception:
                pass
        return {"nom": nom, "octets": envoye, "duree_s": round(time.time() - t0, 2), "taille_verifiee": verifiee,
                "emplacement": "racine de la carte microSD"}

    def lancer(self, nom_distant: str, options: dict | None = None) -> dict:
        self._garde()
        o = dict(options or {})
        try:
            cmd = commande_project_file(
                nom_distant, sequence=self._sequence(), correspondance=o.get("correspondance") or [None],
                plateau=int(o.get("plateau", 1)), url=o.get("url_fichier") or self.imp.get("url_fichier") or "sdcard",
                plateau_type=o.get("plateau_type") or self.imp.get("plateau") or "auto",
                timelapse=bool(o.get("timelapse", False)), nivellement=bool(o.get("nivellement", True)),
                calibrage_debit=bool(o.get("calibrage_debit", True)),
                compensation_vibrations=bool(o.get("compensation_vibrations", True)),
                inspection_couche=bool(o.get("inspection_couche", False)))
        except ValueError as e:
            raise Refus(str(e))
        seq = cmd["print"]["sequence_id"]
        self._premier_etat()
        n = len(self._demarrages)
        self._publier(cmd)
        if self._attendre(lambda: seq in self._accuses or len(self._demarrages) > n, 10.0):
            self._attendre(lambda: seq in self._accuses, 1.0)       # l'accuse peut suivre de peu le changement d'etat
        accuse = self._accuses.get(seq)
        out = {"commande": dict(cmd["print"]), "accepte": None, "demarre": None}
        if accuse is not None:
            resultat = str(accuse.get("result") or "").lower()
            raison = str(accuse.get("reason") or "")
            err = accuse.get("err_code")
            if resultat in ("fail", "failed") or (entier(err, 0) or 0) != 0:
                signature = any(s in (raison + " " + str(err)).lower() for s in REFUS_SIGNATURE)
                msg = f"l'imprimante refuse le lancement : {raison or 'sans motif'}" + (f" (code {err})" if err else "")
                if signature:
                    msg += (". Elle exige une commande signée : active le mode développeur (Réglages > WLAN > "
                            "Developer Mode), ou envoie le fichier par Bambu Connect.")
                raise Refus(msg)
            out["accepte"] = True
        parti = self._attendre(lambda: len(self._demarrages) > n, 12.0)
        with self._donnees:
            premier = self._demarrages[n] if len(self._demarrages) > n else None
            out["etat_brut"] = str(self._brut.get("gcode_state") or "") or None
        if premier == "PAUSE":                                # un mappage faux met l'imprimante en pause au lieu de demarrer
            out["demarre"] = False
            out["message"] = ("L'imprimante s'est mise en pause au lieu de démarrer : bobine absente ou correspondance "
                              "des filaments fausse. Regarde son écran, puis reprends ou annule.")
        elif parti:
            out["demarre"] = True
        elif out["accepte"] is None:
            out["message"] = ("Commande envoyée, mais ni accusé de réception ni démarrage observé : regarde l'écran de "
                              "l'imprimante.")
        return out

    def _commande_simple(self, commande: str) -> dict:
        self._garde()
        seq = self._sequence()
        self._publier({"print": {"sequence_id": seq, "command": commande, "param": ""}})
        self._attendre(lambda: seq in self._accuses, 6.0)
        accuse = self._accuses.get(seq)
        if accuse is not None and str(accuse.get("result") or "").lower() in ("fail", "failed"):
            raise Refus(f"l'imprimante refuse la commande « {commande} » : {accuse.get('reason') or 'sans motif'}")
        return {"commande": commande, "accepte": True if accuse is not None else None}

    def annuler(self) -> dict:
        return self._commande_simple("stop")

    def pause(self) -> dict:
        return self._commande_simple("pause")

    def reprendre(self) -> dict:
        return self._commande_simple("resume")

    # ------------------------------------------------------------ camera (lecture seule)
    def photo(self) -> bytes:
        """Une image de la camera de l'A1 / P1 : TLS sur le port 6000 (meme certificat que MQTT, epingle a part sous le
        service « camera »), paquet d'authentification de 80 octets (0x40, 0x3000, 0, 0, « bblp », code d'acces), puis
        des trames : en-tete de 16 octets (taille JPEG en petit-boutiste) + JPEG. On lit UNE image et on ferme.
        Protocole repris de ha-bambulab (camera « chamber image ») : jamais essaye sur l'A1 reelle (voir POUR_HUGO)."""
        import struct
        self._garde()
        if not self._code:
            raise Refus("code d'accès manquant : caméra non lue")
        sock = self.canal.ouvrir(self.adresse, self._port("camera"), "camera")
        try:
            sock.settimeout(8.0)
            auth = struct.pack("<IIII", 0x40, 0x3000, 0, 0) + b"bblp".ljust(32, b"\0") + self._code.encode()[:32].ljust(32, b"\0")
            sock.sendall(auth)

            def lire(n):
                buf = b""
                while len(buf) < n:
                    m = sock.recv(n - len(buf))
                    if not m:
                        raise Injoignable(f"{self.adresse} : caméra fermée avant la fin de l'image")
                    buf += m
                return buf
            taille = struct.unpack("<I", lire(16)[:4])[0]
            if not 100 <= taille <= 8_000_000:
                raise Refus(f"caméra : taille d'image incohérente ({taille} octets), code d'accès refusé ?")
            img = lire(taille)
            if not (img.startswith(b"\xff\xd8") and img.rstrip(b"\0").endswith(b"\xff\xd9")):
                raise Refus("caméra : la réponse n'est pas une image JPEG")
            return img
        except OSError as e:
            raise Injoignable(f"{self.adresse} : caméra injoignable ({type(e).__name__}: {e})")
        finally:
            try:
                sock.close()
            except OSError:
                pass
