"""SIMULATEUR Creality K2 SE sur 127.0.0.1 : rejoue le protocole decrit par OrcaSlicer (CrealityPrint.cpp) et
ha_creality_ws, pour essayer le pilote de bout en bout sans materiel. Ce n'est PAS une K2 SE : il prouve que le pilote
parle le protocole tel qu'il est documente, pas que le vrai firmware se comporte ainsi.

    sim = SimulateurK2().demarrer()        # ports libres choisis par le systeme : sim.port_http, sim.port_ws
    ...
    sim.arreter()

Ce qu'il sait faire : GET /info ; POST /upload/<nom> (multipart, champ « file ») ; WebSocket : heart_beat (attend le
texte « ok »), ReqPrinterPara (etat complet en plusieurs trames PARTIELLES), reqGcodeFile sous les DEUX formes
(retGcodeFileInfo2 ou retGcodeFileInfo) avec un delai d'indexation, opGcodeFile, pause / stop, coupure brutale apres
le lancement (famille K1). Tout ce qu'il recoit est garde pour les verifications des tests.
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from atelier.impression.pilotes import ws as wsp

DOSSIER = "/usr/data/printer_data/gcodes"


def image_jpeg(texte: str = "SIM") -> bytes:
    """Petite image JPEG de test (camera simulee)."""
    import io
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (320, 240), (30, 34, 40))
    d = ImageDraw.Draw(img)
    d.rectangle((60, 150, 260, 200), fill=(255, 120, 40))
    d.text((10, 10), texte, fill=(240, 240, 240))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=80)
    return b.getvalue()


class SimulateurK2:
    def __init__(self, modele: str = "F016", forme_liste: str = "info2", delai_index_s: float = 0.0,
                 coupe_apres_lancement: bool = False, periode_coeur_s: float = 0.4, port_http: int = 0, port_ws: int = 0,
                 vitesse: float = 20.0):
        self.modele = modele
        self.camera = True                          # webcam ajoutee, servie sur le port HTTP (/?action=snapshot)
        self.photos_servies = 0
        self.forme_liste = forme_liste              # "info2" (famille K2) | "info" (famille K1) | "jamais" (non liste)
        self.delai_index_s = delai_index_s
        self.coupe_apres_lancement = coupe_apres_lancement
        self.periode_coeur_s = periode_coeur_s
        self.vitesse = vitesse                      # points de progression par seconde pendant une impression
        self._ports = (port_http, port_ws)
        self.verrou = threading.RLock()
        self.etat = {"state": 0, "deviceState": 0, "printProgress": 0, "dProgress": 0, "printFileName": "",
                     "printJobTime": 0, "printLeftTime": 0, "layer": 0, "TotalLayer": 0, "usedMaterialLength": 0,
                     "nozzleTemp": "25.300000", "targetNozzleTemp": 0, "bedTemp0": "24.100000", "targetBedTemp0": 0,
                     "materialStatus": 0, "withSelfTest": 0, "err": {"errcode": 0, "key": 0},
                     "model": modele, "hostname": "K2SE-SIM"}
        self.fichiers: dict = {}                    # nom -> {"octets": bytes, "t": horodatage, "champs": [noms de champ]}
        self.recus: list = []                       # messages JSON recus par WebSocket
        self.lancements: list = []
        self.connexions_http = 0
        self.connexions_ws = 0
        self.ok_recus = 0
        self.fautes: list = []                      # ecarts de protocole constates (trame non masquee, binaire...)
        self.sous_protocoles: list = []
        self._clients: list = []
        self._stop = threading.Event()
        self._http = None
        self._srv_ws = None

    # ------------------------------------------------------------ cycle de vie
    def demarrer(self):
        sim = self

        class Gestion(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, d):
                corps = json.dumps(d).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def do_GET(self):
                sim.connexions_http += 1
                if self.path == "/info":
                    return self._json(200, {"model": sim.modele, "hostname": "K2SE-SIM", "version": "1.1.3.2-sim"})
                if self.path.split("?", 1)[-1] == "action=snapshot" and sim.camera:     # webcam ajoutee (mjpg-streamer)
                    sim.photos_servies += 1
                    corps = image_jpeg(f"K2 SIM {sim.etat.get('printProgress', 0):.0f} %")
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(corps)))
                    self.end_headers()
                    self.wfile.write(corps)
                    return
                self._json(404, {"erreur": "inconnu"})

            def do_POST(self):
                sim.connexions_http += 1
                if not self.path.startswith("/upload/"):
                    return self._json(404, {"erreur": "inconnu"})
                nom = urllib.parse.unquote(self.path[len("/upload/"):])
                n = int(self.headers.get("Content-Length") or 0)
                corps = self.rfile.read(n)
                type_ = self.headers.get("Content-Type") or ""
                if "boundary=" not in type_:
                    return self._json(400, {"erreur": "multipart attendu"})
                frontiere = ("--" + type_.split("boundary=", 1)[1].strip()).encode()
                champs, fichier = [], None
                for partie in corps.split(frontiere):
                    if b"\r\n\r\n" not in partie:
                        continue
                    tete, contenu = partie.split(b"\r\n\r\n", 1)
                    contenu = contenu[:-2] if contenu.endswith(b"\r\n") else contenu
                    tete = tete.decode("utf8", "replace")
                    if 'name="' in tete:
                        champ = tete.split('name="', 1)[1].split('"', 1)[0]
                        champs.append(champ)
                        if champ == "file":
                            fichier = contenu
                if fichier is None:
                    return self._json(400, {"erreur": "champ file absent"})
                with sim.verrou:
                    sim.fichiers[nom] = {"octets": fichier, "t": time.time(), "champs": champs}
                self._json(200, {"code": 0, "msg": "ok"})

        self._http = ThreadingHTTPServer(("127.0.0.1", self._ports[0]), Gestion)
        self._http.daemon_threads = True
        self.port_http = self._http.server_address[1]
        threading.Thread(target=self._http.serve_forever, name="sim-k2-http", daemon=True).start()
        self._srv_ws = socket.socket()
        self._srv_ws.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv_ws.bind(("127.0.0.1", self._ports[1]))
        self._srv_ws.listen(8)
        self._srv_ws.settimeout(0.3)
        self.port_ws = self._srv_ws.getsockname()[1]
        threading.Thread(target=self._accepter, name="sim-k2-ws", daemon=True).start()
        threading.Thread(target=self._horloge, name="sim-k2-horloge", daemon=True).start()
        return self

    def arreter(self):
        self._stop.set()
        if self._http:
            self._http.shutdown()
            self._http.server_close()
        if self._srv_ws:
            self._srv_ws.close()
        for c in list(self._clients):
            try:
                c.close()
            except OSError:
                pass

    @property
    def clients_ws(self) -> int:
        return len(self._clients)

    # ------------------------------------------------------------ WebSocket
    def _accepter(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._srv_ws.accept()
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                return
            self.connexions_ws += 1
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _envoyer(self, conn, d):
        texte = d if isinstance(d, str) else json.dumps(d)
        try:
            conn.sendall(wsp.trame(wsp.TEXTE, texte.encode("utf8"), False))
        except OSError:
            pass

    def _diffuser(self, d):
        for c in list(self._clients):
            self._envoyer(c, d)

    def _client(self, conn):
        try:
            conn.settimeout(5.0)
            tete = bytearray()
            while b"\r\n\r\n" not in tete:
                b = conn.recv(1)
                if not b:
                    return
                tete += b
            lignes = tete.decode("latin1").split("\r\n")
            entetes = {l.split(":", 1)[0].strip().lower(): l.split(":", 1)[1].strip() for l in lignes[1:] if ":" in l}
            if "sec-websocket-protocol" in entetes:
                self.sous_protocoles.append(entetes["sec-websocket-protocol"])
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {wsp.cle_acceptation(entetes.get('sec-websocket-key', ''))}\r\n\r\n"
                          ).encode())
            self._clients.append(conn)
            conn.settimeout(0.3)
            while not self._stop.is_set():
                try:
                    fin, op, donnees = wsp.lire_trame(conn, exiger_masque=True)
                except (socket.timeout, TimeoutError):
                    continue
                if op == wsp.FERMETURE:
                    return
                if op == wsp.PING:
                    conn.sendall(wsp.trame(wsp.PONG, donnees, False))
                    continue
                if op != wsp.TEXTE:
                    self.fautes.append(f"trame non texte (opcode {op})")
                    continue
                texte = donnees.decode("utf8", "replace")
                if texte == "ok":
                    self.ok_recus += 1
                    continue
                try:
                    d = json.loads(texte)
                except ValueError:
                    self.fautes.append(f"message illisible : {texte[:60]}")
                    continue
                self.recus.append(d)
                if self._traiter(conn, d) == "couper":
                    return
        except wsp.ErreurWs as e:
            if not isinstance(e, wsp.Fermee):
                self.fautes.append(str(e))
        except OSError:
            pass
        finally:
            if conn in self._clients:
                self._clients.remove(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _liste(self):
        maintenant = time.time()
        with self.verrou:
            visibles = {n: f for n, f in self.fichiers.items() if maintenant - f["t"] >= self.delai_index_s}
        if self.forme_liste == "jamais":
            visibles = {}
        if self.forme_liste == "info":
            return {"retGcodeFileInfo": {"fileInfo": ";".join(f"{DOSSIER}:{n}:{len(f['octets'])}:0:0:0"
                                                              for n, f in visibles.items())}}
        return {"retGcodeFileInfo2": [{"path": f"{DOSSIER}/{n}", "name": n, "file_size": len(f["octets"]),
                                       "create_time": int(f["t"])} for n, f in visibles.items()]}

    def _traiter(self, conn, d):
        methode, params = d.get("method"), d.get("params") or {}
        if methode == "get":
            if "ReqPrinterPara" in params:
                with self.verrou:
                    e = dict(self.etat)
                cles = list(e)                                # etat complet, mais en trois trames partielles
                for i in range(3):
                    self._envoyer(conn, {k: e[k] for k in cles[i::3]})
            if "reqGcodeFile" in params:
                self._envoyer(conn, self._liste())
        elif methode == "set":
            if "opGcodeFile" in params:
                return self._lancer(conn, params)
            if "pause" in params:
                with self.verrou:
                    if self.etat["state"] in (1, 5):
                        self.etat["state"] = 5 if params["pause"] else 1
                        self._diffuser({"state": self.etat["state"]})
            if "stop" in params:
                with self.verrou:
                    if self.etat["state"] in (1, 5, 9):
                        self.etat.update({"state": 4, "printLeftTime": 0})
                        self._diffuser({"state": 4, "printLeftTime": 0})

    def _lancer(self, conn, params):
        cible = str(params["opGcodeFile"])
        chemin = cible[len("printprt:"):] if cible.startswith("printprt:") else ""
        nom = chemin.rsplit("/", 1)[-1]
        with self.verrou:
            connu = chemin == f"{DOSSIER}/{nom}" and nom in self.fichiers
            libre = self.etat["state"] in (0, 2, 4) and not self.etat["withSelfTest"]
            if not connu or not libre or self.etat["materialStatus"] == 1:
                self.etat["err"] = {"errcode": 2000 if not connu else (2001 if not libre else 2002), "key": 0}
                self.lancements.append({"params": params, "accepte": False})
                self._diffuser({"err": self.etat["err"]})
                return None
            self.lancements.append({"params": params, "accepte": True, "octets": len(self.fichiers[nom]["octets"])})
            self.etat.update({"state": 1, "printFileName": chemin, "printProgress": 0, "dProgress": 0, "layer": 0,
                              "TotalLayer": 40, "printLeftTime": 600, "printJobTime": 0,
                              "targetNozzleTemp": 220, "targetBedTemp0": 60})
            if self.coupe_apres_lancement:
                return "couper"                                # famille K1 : accepte puis ferme, sans rien dire
            self._diffuser({"state": 1, "printFileName": chemin})
            self._diffuser({"printProgress": 0, "layer": 0, "TotalLayer": 40, "printLeftTime": 600})
            self._diffuser({"targetNozzleTemp": 220, "targetBedTemp0": 60})
        return None

    # ------------------------------------------------------------ vie de l'imprimante
    def _horloge(self):
        dernier_coeur = 0.0
        while not self._stop.wait(0.1):
            if time.time() - dernier_coeur >= self.periode_coeur_s:
                dernier_coeur = time.time()
                self._diffuser({"ModeCode": "heart_beat", "msg": "heart_beat"})
                self._diffuser({"nozzleTemp": "25.400000"})            # telemetrie partielle, sans « state »
            with self.verrou:
                if self.etat["state"] == 1:
                    p = min(100, self.etat["printProgress"] + self.vitesse * 0.1)
                    delta = {"printProgress": int(p), "dProgress": int(p), "layer": int(p * 0.4),
                             "printLeftTime": int(600 * (100 - p) / 100)}
                    self.etat["printProgress"] = p
                    self.etat.update({k: v for k, v in delta.items() if k != "printProgress"})
                    if p >= 100:
                        self.etat["state"] = 0
                        delta["state"] = 0
                    self._diffuser(delta)

    # ------------------------------------------------------------ mise en scene (tests)
    def regler(self, **champs):
        with self.verrou:
            self.etat.update(champs)
            self._diffuser(champs)
