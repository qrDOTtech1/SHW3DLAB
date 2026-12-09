"""IMPRIMANTES : modeles connus et registre des imprimantes DU POSTE.

Chaque poste a sa liste (Steven : Creality K2 SE ; Hugo : Bambu Lab A1 + AMS lite). Elle vit dans l'etat local
(data/atelier.json, cle "imprimantes", jamais dans git). Rien ici ne parle au reseau.

Deux regles de securite portees par ce fichier :
  * `connexion_active` vaut toujours False a la creation et a la migration : seul l'utilisateur l'active, par la route
    dediee. Changer l'adresse, le modele ou le numero de serie d'une imprimante active COUPE sa connexion.
  * le code d'acces (Bambu) n'est PAS range dans l'etat : /api/etat et /api/consommer renvoient l'etat entier, il y
    fuirait. Il vit a part dans <DATA>/impression_secrets.json ; l'etat ne garde que `code_defini`. Aucune fonction
    d'ici ne le renvoie en dehors de `Secrets.lire` (appelee par le seul service, pour ouvrir la session du pilote).
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path

CLE = "imprimantes"
MASQUE = "\u2022" * 8

# ------------------------------------------------------------------ modeles connus
# Les valeurs viennent des profils officiels relus sur ce poste (Creality Print 7.3) et de la specification du chantier.
# `incertitudes` : ce qui n'a JAMAIS ete verifie sur le materiel reel ; l'interface doit le montrer tel quel.
MODELES = {
    "creality_k2se": {
        "nom": "Creality K2 SE", "marque": "Creality", "pilote": "creality_k2",
        "volume_mm": [220, 215, 245], "cinematique": "CoreXY", "firmware_gcode": "klipper",
        "filaments": 1,
        "changeur": None,                              # compatible CFS, mais pilote ici sans changeur (une matiere par impression)
        "fichier": {"extensions": [".gcode"], "format": "gcode"},
        "trancheur": "curaengine",
        "ports": {"http": 80, "ws": 9999, "camera": 8080},
        "code_reseau": "F016",                         # valeur de "model" attendue sur GET /info
        "champs_requis": ["adresse"],
        "limites": {"buse_max_c": 300, "plateau_max_c": 110},
        "enceinte_fermee": False, "camera": False,
        "pause_gcode": "PAUSE",                        # changement de couleur a une hauteur : PAUSE, pas M600
        "matieres_deconseillees": {"ABS": "pas d'enceinte fermée", "ASA": "pas d'enceinte fermée"},
        "defauts": {"prix_achat": 289.0, "puissance_w": 120.0},
        "aide_connexion": "Adresse IP de l'imprimante (écran : Réglages > Réseau). Aucun code : le seul garde-fou est "
                          "le bouton de lancement et sa confirmation.",
        "incertitudes": [
            "Protocole (HTTP 80 + WebSocket 9999) écrit d'après le code d'OrcaSlicer : jamais essayé sur une K2 SE réelle.",
            "Forme de la liste de fichiers, valeurs de « state » et effet de enableSelfTest à valider sur son firmware.",
            "Le pilote n'a été vérifié que contre le simulateur local.",
        ],
    },
    "bambu_a1": {
        "nom": "Bambu Lab A1", "marque": "Bambu Lab", "pilote": "bambu",
        "volume_mm": [256, 256, 256], "cinematique": "plateau mobile en Y", "firmware_gcode": "marlin",
        "filaments": 1,
        "changeur": {"nom": "AMS lite", "emplacements": 4, "optionnel": True,
                     "matieres_exclues": {"TPU": "TPU souple (95A et plus mou) : bobine externe",
                                          "TPE": "bobine externe", "PVA": "PVA humide exclu"},
                     "matieres_incertaines": {"TPU for AMS": "excepté par le guide officiel, mais refus rapportés par "
                                                             "des utilisateurs"}},
        "fichier": {"extensions": [".gcode.3mf", ".3mf"], "format": "gcode_3mf"},
        "trancheur": "bambu_studio",
        "pause_gcode": "M400 U1",                      # pause de Bambu Studio (machine_pause_gcode du profil officiel A1)
        "ports": {"mqtt": 8883, "ftps": 990, "camera": 6000},
        "champs_requis": ["adresse", "numero_serie", "code_acces"],
        "limites": {"buse_max_c": 300, "plateau_max_c": 100},
        "enceinte_fermee": False, "camera": True,
        "plateaux": {"auto": "Automatique (celui du fichier)", "textured_plate": "PEI texturé",
                     "cool_plate": "Cool Plate", "hot_plate": "Plateau lisse haute température"},
        "url_fichier": {"sdcard": "file:///sdcard/<fichier> (A1, 3 sources)", "ftp": "ftp:///<fichier> (repli)"},
        "defauts": {"prix_achat": None, "puissance_w": None},      # inconnus : a saisir, jamais inventes
        "aide_connexion": "Sur l'écran de l'A1 : Réglages > WLAN > « LAN Only Mode » (le code d'accès s'y affiche), puis "
                          "« Developer Mode » dans le même menu. Éteindre puis rallumer l'imprimante après la première "
                          "activation. Le mode développeur coupe le cloud (Bambu Handy inutilisable).",
        "incertitudes": [
            "Pilote écrit d'après le code de ha-bambulab et de Bambu Studio : jamais essayé sur une A1 réelle.",
            "Aucun rapport daté d'un lancement tiers réussi sur A1 en firmware 01.08 / 01.09, même en mode développeur.",
            "Sans mode développeur l'imprimante refuse le lancement (« mqtt message verify failed ») : repli Bambu Connect.",
            "ams_mapping2 et l'identifiant de la bobine externe (254) à confirmer sur une trame réelle.",
            "Le pilote n'a été vérifié que contre le simulateur local.",
        ],
    },
}

# champs modifiables par l'utilisateur (une cle inconnue est refusee : une faute de frappe ne passe pas en silence)
CHAMPS = ("nom", "modele", "adresse", "numero_serie", "code_acces", "ams", "prix_achat", "puissance_w", "proprietaire",
          "plateau", "url_fichier", "ports", "notes")
# changer l'un de ceux-ci sur une imprimante active coupe sa connexion et oublie l'empreinte TLS
CHAMPS_IDENTITE = ("modele", "adresse", "numero_serie", "ports")


class Invalide(ValueError):
    """Saisie refusee (message affichable tel quel)."""


def modeles_publics() -> dict:
    return json.loads(json.dumps(MODELES))


def modele(mid: str) -> dict:
    if mid not in MODELES:
        raise Invalide(f"modèle inconnu : {mid!r} ; connus : {sorted(MODELES)}")
    return MODELES[mid]


# ------------------------------------------------------------------ secrets (code d'acces), hors de l'etat
class Secrets:
    """<DATA>/impression_secrets.json : {id d'imprimante: code d'acces}. Local, ignore par git (data/*.json)."""

    def __init__(self, fichier: Path):
        self.fichier = Path(fichier)
        self._verrou = threading.Lock()

    def _tout(self) -> dict:
        try:
            return json.loads(self.fichier.read_text(encoding="utf8"))
        except (OSError, ValueError):
            return {}

    def lire(self, iid: str) -> str:
        with self._verrou:
            return str(self._tout().get(iid, ""))

    def definir(self, iid: str, code: str):
        with self._verrou:
            d = self._tout()
            if code:
                d[iid] = code
            else:
                d.pop(iid, None)
            tmp = self.fichier.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")
            tmp.replace(self.fichier)

    def retirer(self, iid: str):
        self.definir(iid, "")


# ------------------------------------------------------------------ validation
def _nombre(v, nom):
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise Invalide(f"{nom} : nombre attendu")
    if x < 0 or x != x or x > 1e6:
        raise Invalide(f"{nom} : valeur hors limites")
    return x


def valider(champs: dict, base: dict | None = None) -> tuple[dict, str | None]:
    """Nettoie une saisie. Renvoie (champs propres SANS le code, code ou None s'il n'est pas fourni).
    `base` : l'imprimante existante lors d'une modification (le modele sert a valider les champs qui en dependent)."""
    if not isinstance(champs, dict):
        raise Invalide("objet attendu")
    inconnues = [k for k in champs if k not in CHAMPS]
    if inconnues:
        raise Invalide(f"champ(s) inconnu(s) : {inconnues} ; acceptés : {list(CHAMPS)}")
    out: dict = {}
    mid = champs.get("modele", (base or {}).get("modele"))
    if base is None and not mid:
        raise Invalide("modèle obligatoire")
    m = modele(mid)
    if "modele" in champs:
        out["modele"] = mid
    if "nom" in champs or base is None:
        nom = str(champs.get("nom") or "").strip() or m["nom"]
        if len(nom) > 60:
            raise Invalide("nom : 60 caractères au plus")
        out["nom"] = nom
    if "adresse" in champs:
        a = str(champs["adresse"] or "").strip()
        if a and not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", a):
            raise Invalide("adresse : adresse IP ou nom d'hôte attendu (sans http://, sans port)")
        out["adresse"] = a
    if "numero_serie" in champs:
        s = str(champs["numero_serie"] or "").strip().upper()
        if s and not re.fullmatch(r"[A-Z0-9]{4,32}", s):
            raise Invalide("numéro de série : lettres et chiffres seulement")
        out["numero_serie"] = s
    code = None
    if "code_acces" in champs and champs["code_acces"] is not None:
        code = str(champs["code_acces"]).strip()
        if code == MASQUE:                       # l'interface a renvoye le masque tel quel : on ne touche pas au code
            code = None
        elif len(code) > 64 or re.search(r"\s", code):
            raise Invalide("code d'accès : 64 caractères au plus, sans espace")
    if "ams" in champs:
        out["ams"] = bool(champs["ams"]) and bool(m.get("changeur"))
        if champs["ams"] and not m.get("changeur"):
            raise Invalide(f"{m['nom']} : pas de changeur de filament géré")
    for k in ("prix_achat", "puissance_w"):
        if k in champs:
            out[k] = _nombre(champs[k], k)
    for k, n in (("proprietaire", 40), ("notes", 400)):
        if k in champs:
            out[k] = str(champs[k] or "").strip()[:n]
    if "plateau" in champs:
        p = str(champs["plateau"] or "auto")
        if p not in m.get("plateaux", {"auto": ""}):
            raise Invalide(f"plateau inconnu : {p!r} ; connus : {sorted(m.get('plateaux', {'auto': ''}))}")
        out["plateau"] = p
    if "url_fichier" in champs:
        u = str(champs["url_fichier"] or "sdcard")
        if u not in m.get("url_fichier", {"sdcard": ""}):
            raise Invalide("url_fichier : « sdcard » ou « ftp »")
        out["url_fichier"] = u
    if "ports" in champs:
        ports = champs["ports"] or {}
        if not isinstance(ports, dict):
            raise Invalide("ports : objet attendu")
        propre = {}
        for k, v in ports.items():
            if k not in m["ports"]:
                raise Invalide(f"port inconnu pour ce modèle : {k!r} ; connus : {sorted(m['ports'])}")
            try:
                p = int(v)
            except (TypeError, ValueError):
                raise Invalide(f"port {k} : entier attendu")
            if not 1 <= p <= 65535:
                raise Invalide(f"port {k} : entre 1 et 65535")
            if p != m["ports"][k]:
                propre[k] = p
        out["ports"] = propre
    return out, code


# ------------------------------------------------------------------ registre dans l'etat
def _neuve(mid: str) -> dict:
    m = modele(mid)
    return {"id": "", "nom": m["nom"], "modele": mid, "adresse": "", "numero_serie": "", "code_defini": False,
            "ams": False, "connexion_active": False, "prix_achat": m["defauts"]["prix_achat"],
            "puissance_w": m["defauts"]["puissance_w"], "proprietaire": "", "plateau": "auto", "url_fichier": "sdcard",
            "ports": {}, "notes": "", "empreintes_tls": {}, "revision": 1}


def normaliser(etat: dict) -> bool:
    """Garantit etat["imprimantes"]. Migration douce de l'ancienne cle "imprimante" (la K2 SE de Steven) : elle devient
    la premiere imprimante du poste, connexion INACTIVE quoi que disait l'ancien reglage. L'ancienne cle est laissee en
    place (l'ancienne route /api/imprimante la lit encore). Renvoie True si l'etat a change (a ecrire)."""
    change = False
    if not isinstance(etat.get(CLE), list):
        liste = []
        ancienne = etat.get("imprimante")
        if isinstance(ancienne, dict):
            imp = _neuve("creality_k2se")
            couts = etat.get("couts") or {}
            imp.update({"id": "k2se", "adresse": str(ancienne.get("adresse") or ""), "connexion_active": False,
                        "origine": "migration",
                        "prix_achat": _nombre(couts.get("machine_prix"), "prix") or imp["prix_achat"],
                        "puissance_w": _nombre(couts.get("puissance_w"), "puissance") or imp["puissance_w"]})
            liste.append(imp)
        etat[CLE] = liste
        change = True
    for imp in etat[CLE]:
        if not isinstance(imp, dict):
            continue
        if imp.get("modele") not in MODELES:
            if imp.get("connexion_active"):
                imp["connexion_active"] = False        # modele inconnu : jamais de connexion
                change = True
            continue
        for k, v in _neuve(imp["modele"]).items():
            if k not in imp:
                imp[k] = v if k != "id" else "imp_" + uuid.uuid4().hex[:6]
                change = True
        if "code_acces" in imp:                         # un code ecrit a la main dans l'etat n'y reste pas
            imp.pop("code_acces")
            change = True
    return change


def trouver(etat: dict, iid: str) -> dict:
    for imp in etat.get(CLE) or []:
        if isinstance(imp, dict) and imp.get("id") == iid:
            return imp
    raise LookupError(f"imprimante inconnue : {iid}")


def port(imp: dict, service: str) -> int:
    return int((imp.get("ports") or {}).get(service) or MODELES[imp["modele"]]["ports"][service])


def manques(imp: dict) -> list[str]:
    """Champs encore vides qui empechent d'activer la connexion."""
    m = MODELES.get(imp.get("modele"))
    if not m:
        return ["modele"]
    out = []
    for k in m["champs_requis"]:
        if k == "code_acces":
            if not imp.get("code_defini"):
                out.append(k)
        elif not imp.get(k):
            out.append(k)
    return out


def publique(imp: dict) -> dict:
    """Ce qu'une route a le droit de renvoyer : jamais le code, seulement un masque et `code_defini`."""
    m = MODELES.get(imp.get("modele"), {})
    out = {k: v for k, v in imp.items() if k != "code_acces"}
    out["code_acces"] = MASQUE if imp.get("code_defini") else ""
    out["modele_nom"] = m.get("nom", imp.get("modele"))
    out["volume_mm"] = m.get("volume_mm")
    out["emplacements"] = (m["changeur"]["emplacements"] if m.get("changeur") and imp.get("ams") else 0)
    out["filaments_max"] = out["emplacements"] or m.get("filaments", 1)
    out["extensions"] = (m.get("fichier") or {}).get("extensions", [])
    out["manques"] = manques(imp)
    out["activable"] = not out["manques"]
    return out


def ajouter(etat: dict, champs: dict) -> tuple[dict, str | None]:
    propre, code = valider(champs, None)
    imp = _neuve(propre["modele"])
    imp.update(propre)
    imp["id"] = "imp_" + uuid.uuid4().hex[:6]
    imp["connexion_active"] = False
    imp["code_defini"] = bool(code)
    etat.setdefault(CLE, []).append(imp)
    return imp, code


def modifier(etat: dict, iid: str, champs: dict) -> tuple[dict, str | None, bool]:
    """Renvoie (imprimante, code ou None, connexion_coupee)."""
    imp = trouver(etat, iid)
    propre, code = valider(champs, imp)
    identite = any(k in propre and propre[k] != imp.get(k) for k in CHAMPS_IDENTITE)
    if "modele" in propre and propre["modele"] != imp["modele"]:
        m = modele(propre["modele"])
        imp["ports"] = {}
        imp["plateau"], imp["url_fichier"] = "auto", "sdcard"
        if not m.get("changeur"):
            imp["ams"] = False
    imp.update(propre)
    coupee = False
    if code is not None:
        imp["code_defini"] = bool(code)
    if identite:
        imp["empreintes_tls"] = {}                 # autre machine au bout du fil : l'empreinte TLS connue ne vaut plus
        imp.pop("origine", None)
    if (identite or code is not None) and imp.get("connexion_active"):
        imp["connexion_active"] = False            # a reactiver par l'utilisateur, en connaissance de cause
        coupee = True
    imp["revision"] = int(imp.get("revision", 1)) + 1
    return imp, code, coupee


def supprimer(etat: dict, iid: str) -> dict:
    imp = trouver(etat, iid)
    etat[CLE] = [x for x in etat[CLE] if x is not imp]
    return imp


def activer(etat: dict, iid: str, active: bool) -> dict:
    imp = trouver(etat, iid)
    if active:
        m = manques(imp)
        if m:
            raise Invalide("connexion impossible, champ(s) à remplir d'abord : " + ", ".join(m))
    imp["connexion_active"] = bool(active)
    imp["revision"] = int(imp.get("revision", 1)) + 1
    return imp
