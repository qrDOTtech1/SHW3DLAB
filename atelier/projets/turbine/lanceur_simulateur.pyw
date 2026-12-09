"""SHW Simulateur de turbine : lanceur.

* ouvre le simulateur dans une VRAIE fenetre d'application (Edge ou Chrome en mode --app : pas d'onglets, pas de barre d'adresse) ;
* pose une icone dans la zone de notification (les icones cachees de la barre des taches) :
    clic gauche / "Ouvrir" : ouvre ou ramene la fenetre au premier plan,
    "Fermer le simulateur" : ferme la fenetre ET quitte le lanceur ;
* fermer la fenetre avec la croix quitte aussi le lanceur (rien ne reste en tache de fond) ;
* une seule instance : relancer le raccourci ramene la fenetre existante ; `lanceur_simulateur.pyw --fermer` ferme l'instance en cours.
Autonome : la page (web/simulateur_turbine.html) embarque ses polaires, il ne faut ni serveur ni reseau.
"""
from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parents[2]
PAGE = RACINE / "web" / "simulateur_turbine.html"
ICONE = ICI / "simulateur_turbine.ico"
PORT = 48765                                       # garde d'instance unique + commandes (127.0.0.1 seulement)
NOWIN = 0x08000000 if os.name == "nt" else 0       # CREATE_NO_WINDOW
TITRE = "Simulateur de turbine"                    # sous-chaine du titre de la fenetre

_fenetre: subprocess.Popen | None = None
_icone = None
_verrou = threading.Lock()


def navigateur() -> str | None:
    for c in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              str(Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe")):
        if Path(c).is_file():
            return c
    return None


def _fenetre_systeme():
    """Poignee de la fenetre du simulateur (None si absente)."""
    if os.name != "nt":
        return None
    user32 = ctypes.windll.user32
    trouve = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if TITRE in buf.value and "SHW" in buf.value:
                    trouve.append(hwnd)
        return True
    user32.EnumWindows(proto(cb), 0)
    return trouve[0] if trouve else None


def ouvrir():
    """Ouvre la fenetre, ou la ramene au premier plan si elle existe deja."""
    global _fenetre
    with _verrou:
        if _fenetre is not None and _fenetre.poll() is None:
            h = _fenetre_systeme()
            if h:
                u = ctypes.windll.user32
                u.ShowWindow(h, 9)                  # SW_RESTORE
                u.SetForegroundWindow(h)
            return
        exe = navigateur()
        if not exe:
            webbrowser.open(PAGE.as_uri())          # repli : navigateur par defaut (non fermable d'ici)
            return
        profil = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "SHW3DLAB" / "profil_simulateur"
        profil.mkdir(parents=True, exist_ok=True)
        _fenetre = subprocess.Popen([exe, f"--app={PAGE.as_uri()}", f"--user-data-dir={profil}", "--no-first-run",
                                     "--no-default-browser-check", "--window-size=1320,900", "--disable-extensions"], creationflags=NOWIN)


def fermer_fenetre():
    global _fenetre
    p = _fenetre
    if p is not None and p.poll() is None:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], creationflags=NOWIN, capture_output=True)
    _fenetre = None


def quitter(*_):
    fermer_fenetre()
    if _icone is not None:
        _icone.stop()


def _serveur(srv: socket.socket):
    while True:
        try:
            c, _ = srv.accept()
            with c:
                c.settimeout(2)
                cmd = c.recv(16).decode("ascii", "ignore").strip()
            if cmd == "FERMER":
                quitter()
                return
            ouvrir()
        except Exception:
            time.sleep(0.2)


def _surveille():
    """Quitte quand la fenetre est fermee (croix) : pas d'icone orpheline."""
    t0 = time.time()
    while True:
        time.sleep(1.0)
        if _fenetre is None and time.time() - t0 > 20:
            break
        if _fenetre is not None and _fenetre.poll() is not None:
            break
    if _icone is not None:
        _icone.stop()


def main():
    global _icone
    fermer = "--fermer" in sys.argv
    srv = socket.socket()
    try:
        srv.bind(("127.0.0.1", PORT))
        srv.listen(4)
    except OSError:                                # une instance tourne deja : on lui parle puis on sort
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=2) as c:
                c.sendall(b"FERMER" if fermer else b"OUVRIR")
        except OSError:
            pass
        return
    if fermer:                                     # rien a fermer
        return
    threading.Thread(target=_serveur, args=(srv,), daemon=True).start()
    ouvrir()
    threading.Thread(target=_surveille, daemon=True).start()
    import pystray
    from PIL import Image
    menu = pystray.Menu(pystray.MenuItem("Ouvrir / ramener le simulateur", lambda *_: ouvrir(), default=True),
                        pystray.MenuItem("Fermer le simulateur", quitter))
    _icone = pystray.Icon("shw_simulateur_turbine", Image.open(ICONE), "SHW Simulateur de turbine", menu)
    _icone.run()
    fermer_fenetre()


if __name__ == "__main__":
    main()
