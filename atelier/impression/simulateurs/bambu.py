"""SIMULATEUR Bambu Lab A1 + AMS lite sur 127.0.0.1 : courtier MQTT minimal en TLS + serveur FTPS implicite, pour
essayer le pilote de bout en bout sans materiel. Ce n'est PAS une A1 : il rejoue le protocole tel que le decrivent
ha-bambulab, Bambu Studio et OpenBambuAPI ; il ne prouve rien sur le vrai firmware.

    sim = SimulateurBambu(serie="SIM0A1000000001", code="12345678").demarrer()   # sim.port_mqtt, sim.port_ftp
    ...
    sim.arreter()

Comportements reproduits :
  * MQTT : utilisateur bblp + code (sinon CONNACK 5), abonnement a device/<serie>/report seulement, pushall -> etat
    complet, puis SEULEMENT les champs modifies ; get_version (module ota + ams_f1/0) ; project_file / stop / pause /
    resume avec accuse ; refus « mqtt message verify failed » (84033547) quand le mode developpeur est coupe ;
    mappage AMS faux -> PAUSE au lieu de demarrer ; annulation -> FAILED + print_error 0300-400C qui retombe a 0.
  * FTPS : TLS des la connexion, bblp + code, PROT P, PASV, STOR / SIZE / NLST ; la session TLS du canal de commande
    doit etre REUTILISEE sur le canal de donnees (sinon 522) ; le serveur ne repond pas a un close_notify (un client
    qui ferait conn.unwrap() resterait bloque `blocage_unwrap_s` secondes, comme sur la vraie imprimante).
Tout ce qui est recu est garde (`commandes`, `fichiers`, compteurs) pour les verifications des tests.
"""
from __future__ import annotations

import io
import json
import socket
import ssl
import struct
import threading
import time
import zipfile
from pathlib import Path

from atelier.impression.pilotes import mqtt as mq

CERTS = Path(__file__).resolve().parent / "certs"
FUN_SIGNATURE_EXIGEE, FUN_DEVELOPPEUR = "3EC1AFFF9CFF", "3EC18FFF9CFF"     # exemples de ha-bambulab (bit 0x20000000)

BOBINES_DEFAUT = [
    {"id": "0", "tray_type": "PLA", "tray_sub_brands": "PLA Basic", "tray_color": "FF6410FF", "tray_info_idx": "GFA00",
     "remain": 80, "nozzle_temp_min": "190", "nozzle_temp_max": "230"},
    {"id": "1", "tray_type": "PLA", "tray_sub_brands": "PLA Matte", "tray_color": "151515FF", "tray_info_idx": "GFA01",
     "remain": 55, "nozzle_temp_min": "190", "nozzle_temp_max": "230"},
    {"id": "2"},                                                            # emplacement vide
    {"id": "3", "tray_type": "PETG", "tray_sub_brands": "PETG Basic", "tray_color": "F4F4F2FF", "tray_info_idx": "GFG00",
     "remain": -1, "nozzle_temp_min": "230", "nozzle_temp_max": "260"},
]


class SimulateurBambu:
    def __init__(self, serie: str = "SIM0A1000000001", code: str = "12345678", ams: bool = True,
                 mode_developpeur: bool = True, certificat: str = "a1_sim", firmware: str = "01.07.01.00",
                 produit: str = "Bambu Lab A1", carte_sd: bool = True, exiger_reprise_session: bool = True,
                 blocage_unwrap_s: float = 20.0, accuse: bool = True, port_mqtt: int = 0, port_ftp: int = 0,
                 vitesse: float = 25.0):
        self.serie, self.code = serie, code
        self.ams, self.mode_developpeur = ams, mode_developpeur
        self.firmware, self.produit, self.carte_sd = firmware, produit, carte_sd
        self.exiger_reprise_session, self.blocage_unwrap_s, self.accuse = exiger_reprise_session, blocage_unwrap_s, accuse
        self.vitesse = vitesse
        self._ports = (port_mqtt, port_ftp, 0)
        self.photos_servies = 0
        self.auth_camera: list = []                 # codes recus sur la camera (preuve du protocole d'authentification)
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(str(CERTS / f"{certificat}.pem"), str(CERTS / f"{certificat}.cle.pem"))
        self.verrou = threading.RLock()
        self.etat = {
            "gcode_state": "IDLE", "stg_cur": 255, "mc_percent": 0, "mc_remaining_time": 0, "layer_num": 0,
            "total_layer_num": 0, "subtask_name": "", "gcode_file": "", "print_error": 0, "hms": [],
            "nozzle_temper": 25.0, "nozzle_target_temper": 0, "bed_temper": 24.0, "bed_target_temper": 0, "spd_lvl": 2,
            "fun": FUN_DEVELOPPEUR if mode_developpeur else FUN_SIGNATURE_EXIGEE,
            "vt_tray": {"id": "254", "tray_type": "", "tray_color": "00000000", "remain": 0},
        }
        if ams:
            self.etat["ams"] = {"ams": [{"id": "0", "humidity": "4", "temp": "0.0",
                                         "tray": json.loads(json.dumps(BOBINES_DEFAUT))}],
                                "ams_exist_bits": "1", "tray_exist_bits": "b", "tray_now": "255", "version": 3}
        else:
            self.etat["ams"] = {"ams": [], "ams_exist_bits": "0", "tray_exist_bits": "0", "tray_now": "255"}
        self.fichiers: dict = {}                    # nom -> octets (la « carte SD »)
        self.commandes: list = []                   # tout ce qui est publie sur device/<serie>/request
        self.lancements: list = []
        self.connexions_mqtt = self.connexions_ftp = 0
        self.sessions_mqtt_ouvertes = 0
        self.refus_mqtt = self.refus_ftp = 0
        self.pushall = 0
        self.transferts: list = []                  # {"nom", "octets", "session_reutilisee", "close_notify"}
        self.erreurs: list = []                     # sessions MQTT terminees autrement que par DISCONNECT
        self.mots_de_passe_vus: list = []           # preuve qu'aucun code n'arrive quand le certificat est refuse
        self._abonnes: list = []
        self._stop = threading.Event()
        self._serveurs: list = []
        self._seq = 0

    # ------------------------------------------------------------ cycle de vie
    def _ecoute(self, port: int) -> socket.socket:
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        s.listen(8)
        s.settimeout(0.3)
        self._serveurs.append(s)
        return s

    def demarrer(self):
        sm, sf = self._ecoute(self._ports[0]), self._ecoute(self._ports[1])
        self.port_mqtt, self.port_ftp = sm.getsockname()[1], sf.getsockname()[1]
        threading.Thread(target=self._accepter, args=(sm, self._client_mqtt), name="sim-a1-mqtt", daemon=True).start()
        threading.Thread(target=self._accepter, args=(sf, self._client_ftp), name="sim-a1-ftp", daemon=True).start()
        sc = self._ecoute(self._ports[2])
        self.port_camera = sc.getsockname()[1]
        threading.Thread(target=self._accepter, args=(sc, self._client_camera), name="sim-a1-camera", daemon=True).start()
        threading.Thread(target=self._horloge, name="sim-a1-horloge", daemon=True).start()
        return self

    # ------------------------------------------------------------ camera (port 6000 sur la vraie A1)
    def _client_camera(self, brut):
        from atelier.impression.simulateurs.creality_k2 import image_jpeg
        try:
            conn = self._tls(brut)
            auth = b""
            while len(auth) < 80:
                m = conn.recv(80 - len(auth))
                if not m:
                    return
                auth += m
            a, b, _, _ = struct.unpack("<IIII", auth[:16])
            user = auth[16:48].rstrip(b"\0").decode(errors="replace")
            code = auth[48:80].rstrip(b"\0").decode(errors="replace")
            self.auth_camera.append(code)
            if (a, b, user, code) != (0x40, 0x3000, "bblp", self.code):
                conn.close()                         # la vraie camera coupe sans rien envoyer
                return
            with self.verrou:
                txt = f"A1 SIM {self.etat.get('gcode_state')} {self.etat.get('mc_percent')} %"
            img = image_jpeg(txt)
            conn.sendall(struct.pack("<IIII", len(img), 0, 1, 0) + img)
            self.photos_servies += 1
            time.sleep(0.2)
            conn.close()
        except (ssl.SSLError, OSError):
            pass

    def arreter(self):
        self._stop.set()
        for s in self._serveurs:
            s.close()
        for c, _ in list(self._abonnes):
            try:
                c.close()
            except OSError:
                pass

    def _accepter(self, srv, traiter):
        while not self._stop.is_set():
            try:
                conn, _ = srv.accept()
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                return
            threading.Thread(target=traiter, args=(conn,), daemon=True).start()

    def _tls(self, conn):
        conn.settimeout(5.0)
        return self.ctx.wrap_socket(conn, server_side=True, suppress_ragged_eofs=False)

    # ------------------------------------------------------------ MQTT
    def _publier(self, d: dict, a=None):
        paquet = mq.paquet_publish(f"device/{self.serie}/report", json.dumps(d).encode())
        for conn, verrou in ([a] if a else list(self._abonnes)):
            try:
                with verrou:
                    conn.sendall(paquet)
            except OSError:
                pass

    def _sequence(self) -> str:
        self._seq += 1
        return str(self._seq)

    def _delta(self, **champs):
        """Change l'etat et ne publie QUE les champs modifies (comme l'A1)."""
        with self.verrou:
            self.etat.update(champs)
        self._publier({"print": {"command": "push_status", "msg": 1, "sequence_id": self._sequence(), **champs}})

    def _client_mqtt(self, brut):
        self.connexions_mqtt += 1
        try:
            conn = self._tls(brut)
        except (ssl.SSLError, OSError):
            brut.close()
            return
        abonne = (conn, threading.Lock())
        ouverte = False
        try:
            t, _, corps = mq.lire_paquet(conn)
            if t != mq.CONNECT:
                return
            _, i = mq.lire_chaine(corps, 0)
            drapeaux = corps[i + 1]
            i += 4
            _, i = mq.lire_chaine(corps, i)                       # identifiant client
            utilisateur = mot = b""
            if drapeaux & 0x80:
                utilisateur, i = mq.lire_chaine(corps, i)
            if drapeaux & 0x40:
                mot, i = mq.lire_chaine(corps, i)
            self.mots_de_passe_vus.append(mot.decode("utf8", "replace"))
            if utilisateur != b"bblp" or mot.decode("utf8", "replace") != self.code:
                self.refus_mqtt += 1
                conn.sendall(mq.paquet(mq.CONNACK, 0, bytes([0, 5])))
                return
            conn.sendall(mq.paquet(mq.CONNACK, 0, bytes([0, 0])))
            ouverte = True
            self.sessions_mqtt_ouvertes += 1
            conn.settimeout(0.3)
            while not self._stop.is_set():
                if not mq.attendre_lisible(conn, abonne[1], 0.3):
                    continue
                with abonne[1]:                               # jamais de lecture pendant une ecriture (voir mqtt.py)
                    try:
                        t, drap, corps = mq.lire_paquet(conn)
                    except (socket.timeout, TimeoutError):
                        continue
                if t == mq.SUBSCRIBE:
                    pid = struct.unpack_from("!H", corps, 0)[0]
                    sujet, _ = mq.lire_chaine(corps, 2)
                    bon = sujet.decode() == f"device/{self.serie}/report"
                    with abonne[1]:
                        conn.sendall(mq.paquet(mq.SUBACK, 0, struct.pack("!H", pid) + bytes([0 if bon else 0x80])))
                    if bon:
                        self._abonnes.append(abonne)
                elif t == mq.PUBLISH:
                    sujet, charge, _, _ = mq.decoder_publish(drap, corps)
                    if sujet == f"device/{self.serie}/request":
                        try:
                            self._traiter(json.loads(charge), abonne)
                        except ValueError:
                            pass
                elif t == mq.PINGREQ:
                    with abonne[1]:
                        conn.sendall(mq.paquet(mq.PINGRESP, 0))
                elif t == mq.DISCONNECT:
                    return
        except (ConnectionError, ssl.SSLError, OSError, mq.ErreurMqtt) as e:
            if not self._stop.is_set():
                self.erreurs.append(f"mqtt : {type(e).__name__}: {e}")
        except Exception as e:
            self.erreurs.append(f"mqtt (interne) : {type(e).__name__}: {e}")
        finally:
            if abonne in self._abonnes:
                self._abonnes.remove(abonne)
            if ouverte:
                self.sessions_mqtt_ouvertes -= 1
            try:
                conn.close()
            except OSError:
                pass

    def _traiter(self, d: dict, abonne):
        self.commandes.append(d)
        if "pushing" in d and d["pushing"].get("command") == "pushall":
            self.pushall += 1
            with self.verrou:
                e = json.loads(json.dumps(self.etat))
            self._publier({"print": {"command": "push_status", "msg": 0, "sequence_id": self._sequence(), **e}}, abonne)
        elif "info" in d and d["info"].get("command") == "get_version":
            modules = [{"name": "ota", "project_name": "N2S", "product_name": self.produit, "sw_ver": self.firmware,
                        "hw_ver": "OTA", "sn": self.serie}]
            if self.ams:
                modules.append({"name": "ams_f1/0", "project_name": "", "sw_ver": "00.00.07.94", "hw_ver": "AMS_F102",
                                "sn": "SIMAMS0000000001"})
            self._publier({"info": {"command": "get_version", "sequence_id": d["info"].get("sequence_id", "0"),
                                    "module": modules}}, abonne)
        elif "print" in d:
            p = d["print"]
            cmd, seq = p.get("command"), p.get("sequence_id")
            if cmd == "project_file":
                self._project_file(p, abonne)
            elif cmd in ("stop", "pause", "resume"):
                with self.verrou:
                    gs = self.etat["gcode_state"]
                if cmd == "stop" and gs in ("PREPARE", "RUNNING", "PAUSE"):
                    self._delta(gcode_state="FAILED", stg_cur=255, print_error=0x0300400C)
                    threading.Timer(0.6, lambda: self._delta(print_error=0)).start()
                elif cmd == "pause" and gs == "RUNNING":
                    self._delta(gcode_state="PAUSE", stg_cur=16)
                elif cmd == "resume" and gs == "PAUSE":
                    self._delta(gcode_state="RUNNING", stg_cur=0)
                if self.accuse:
                    self._publier({"print": {"command": cmd, "sequence_id": seq, "result": "success", "reason": ""}}, abonne)

    def _repondre(self, p, abonne, resultat, raison="", **plus):
        if self.accuse:
            self._publier({"print": {"command": "project_file", "sequence_id": p.get("sequence_id"), "result": resultat,
                                     "reason": raison, **plus}}, abonne)

    def _project_file(self, p: dict, abonne):
        trace = {"commande": p, "accepte": False}
        self.lancements.append(trace)
        if not self.mode_developpeur:
            trace["motif"] = "signature"
            return self._repondre(p, abonne, "failed", "mqtt message verify failed", err_code=84033547)
        url = str(p.get("url") or "")
        nom = next((url[len(pre):] for pre in ("file:///sdcard/", "ftp:///") if url.startswith(pre)), None)
        with self.verrou:
            gs = self.etat["gcode_state"]
            contenu = self.fichiers.get(nom) if nom else None
        if gs not in ("IDLE", "FINISH", "FAILED"):
            trace["motif"] = "occupee"
            return self._repondre(p, abonne, "failed", "printer is busy")
        if contenu is None:
            trace["motif"] = "fichier"
            return self._repondre(p, abonne, "failed", "file not found")
        try:
            dans_zip = zipfile.ZipFile(io.BytesIO(contenu)).namelist()
        except zipfile.BadZipFile:
            dans_zip = []
        if p.get("param") not in dans_zip:
            trace["motif"] = "plateau"
            return self._repondre(p, abonne, "failed", "plate gcode not found")
        self._repondre(p, abonne, "success")
        with self.verrou:
            presents = int(self.etat["ams"].get("tray_exist_bits") or "0", 16)
        mapping = p.get("ams_mapping") or []
        mauvais = [v for v in mapping if isinstance(v, int) and v >= 0 and not presents >> v & 1]
        if p.get("use_ams") and (mauvais or not self.ams):
            trace["motif"] = "mappage"                          # mappage faux : PAUSE au lieu de demarrer
            return self._delta(gcode_state="PAUSE", stg_cur=6, subtask_name=p.get("subtask_name", ""))
        trace["accepte"] = True
        self._delta(gcode_state="PREPARE", stg_cur=2, subtask_name=p.get("subtask_name", ""), gcode_file=nom,
                    mc_percent=0, layer_num=0, total_layer_num=50, mc_remaining_time=12, bed_target_temper=65)
        threading.Timer(0.3, lambda: self._delta(gcode_state="RUNNING", stg_cur=0, nozzle_target_temper=220)).start()

    def _horloge(self):
        while not self._stop.wait(0.1):
            with self.verrou:
                en_cours = self.etat["gcode_state"] == "RUNNING"
                p = self.etat["mc_percent"]
            if en_cours:
                p = min(100.0, p + self.vitesse * 0.1)
                if p >= 100:
                    self._delta(mc_percent=100, layer_num=50, mc_remaining_time=0, gcode_state="FINISH", stg_cur=255)
                else:
                    self._delta(mc_percent=p, layer_num=int(p / 2), mc_remaining_time=int(12 * (100 - p) / 100))

    # ------------------------------------------------------------ FTPS implicite
    def _client_ftp(self, brut):
        self.connexions_ftp += 1
        try:
            conn = self._tls(brut)
        except (ssl.SSLError, OSError):
            brut.close()
            return
        f = conn.makefile("rb")
        ecoute = None

        def dire(ligne):
            conn.sendall((ligne + "\r\n").encode())

        def donnees():
            d, _ = ecoute.accept()
            d.settimeout(10.0)
            t = self.ctx.wrap_socket(d, server_side=True, suppress_ragged_eofs=False)
            return t

        try:
            dire("220 SIMULATEUR Bambu (essais locaux)")
            utilisateur, connecte = "", False
            while not self._stop.is_set():
                ligne = f.readline()
                if not ligne:
                    return
                cmd, _, arg = ligne.decode("utf8", "replace").strip().partition(" ")
                cmd = cmd.upper()
                if cmd == "USER":
                    utilisateur = arg
                    dire("331 mot de passe ?")
                elif cmd == "PASS":
                    self.mots_de_passe_vus.append(arg)
                    connecte = utilisateur == "bblp" and arg == self.code
                    if not connecte:
                        self.refus_ftp += 1
                    dire("230 bienvenue" if connecte else "530 Login incorrect.")
                elif cmd == "QUIT":
                    dire("221 au revoir")
                    return
                elif not connecte:
                    dire("530 Please login with USER and PASS.")
                elif cmd in ("PBSZ", "PROT", "TYPE", "CWD", "NOOP"):
                    dire("200 ok" if cmd != "CWD" else "250 ok")
                elif cmd == "PWD":
                    dire('257 "/"')
                elif cmd == "SYST":
                    dire("215 UNIX Type: L8")
                elif cmd == "FEAT":
                    dire("211 fin")
                elif cmd == "PASV":
                    if ecoute:
                        ecoute.close()
                    ecoute = socket.socket()
                    ecoute.bind(("127.0.0.1", 0))
                    ecoute.listen(1)
                    ecoute.settimeout(10.0)
                    port = ecoute.getsockname()[1]
                    dire(f"227 Entering Passive Mode (127,0,0,1,{port >> 8},{port & 255}).")
                elif cmd == "SIZE":
                    with self.verrou:
                        contenu = self.fichiers.get(arg.lstrip("/"))
                    dire(f"213 {len(contenu)}" if contenu is not None else "550 introuvable")
                elif cmd == "DELE":
                    with self.verrou:
                        ok = self.fichiers.pop(arg.lstrip("/"), None) is not None
                    dire("250 ok" if ok else "550 introuvable")
                elif cmd in ("NLST", "LIST"):
                    dire("150 liste")
                    d = donnees()
                    with self.verrou:
                        d.sendall(("\r\n".join(self.fichiers) + "\r\n").encode())
                    d.close()
                    dire("226 fin")
                elif cmd == "STOR":
                    if not self.carte_sd:
                        dire("553 Could not create file.")
                        continue
                    if not ecoute:
                        dire("425 Use PASV first.")
                        continue
                    dire("150 pret")
                    try:
                        d = donnees()
                    except (ssl.SSLError, OSError):
                        dire("425 canal de donnees impossible")
                        continue
                    trace = {"nom": arg.lstrip("/"), "session_reutilisee": bool(d.session_reused), "close_notify": False}
                    if self.exiger_reprise_session and not d.session_reused:
                        d.close()
                        self.transferts.append({**trace, "octets": 0})
                        dire("522 SSL connection failed; session reuse required")
                        continue
                    morceaux = []
                    try:
                        while True:
                            m = d.recv(65536)
                            if not m:                              # close_notify recu : le client a fait unwrap()
                                trace["close_notify"] = True
                                time.sleep(self.blocage_unwrap_s)  # la vraie imprimante n'y repond pas
                                break
                            morceaux.append(m)
                    except (ssl.SSLEOFError, ConnectionError, ssl.SSLError, OSError):
                        pass                                       # fermeture sans close_notify : le cas attendu
                    d.close()
                    contenu = b"".join(morceaux)
                    with self.verrou:
                        self.fichiers[trace["nom"]] = contenu
                    self.transferts.append({**trace, "octets": len(contenu)})
                    dire("226 Transfer complete.")
                else:
                    dire("502 commande non geree")
        except (ConnectionError, ssl.SSLError, OSError):
            pass
        finally:
            if ecoute:
                ecoute.close()
            try:
                conn.close()
            except OSError:
                pass

    # ------------------------------------------------------------ mise en scene (tests)
    def regler(self, **champs):
        self._delta(**champs)

    def regler_bobine(self, index: int, **champs):
        """Change un emplacement de l'AMS et ne publie que lui (trame partielle avec liste par identifiant)."""
        with self.verrou:
            self.etat["ams"]["ams"][0]["tray"][index].update(champs)
        self._publier({"print": {"command": "push_status", "msg": 1, "sequence_id": self._sequence(),
                                 "ams": {"ams": [{"id": "0", "tray": [{"id": str(index), **champs}]}]}}})
