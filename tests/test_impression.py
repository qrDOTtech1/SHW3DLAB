"""Tests du socle Impression : registre des imprimantes, pilotes (Bambu A1, Creality K2 SE) contre leurs SIMULATEURS
locaux, controle des fichiers, regles de securite du service et routes /api/impression/*.

AUCUNE imprimante reelle n'est contactee, par construction :
  * SHW_IMPRESSION_LOCAL_SEUL=1 : la porte reseau des pilotes (pilotes/reseau.py) refuse toute adresse non locale ;
  * en plus, socket.create_connection est enveloppe ici : une adresse autre que la boucle locale fait echouer le test
    AVANT toute connexion ;
  * l'imprimante heritee de l'ancien onglet (adresse de la K2 SE de Steven) n'est jamais activee dans ces tests.
Les routes tournent sur une COPIE des donnees (SHW_DATA -> sortie/_chantier_8891/data_tests) : le vrai
data/atelier.json est compare octet par octet a la fin.

    python tests/test_impression.py            # tout
    python tests/test_impression.py unites     # sans simulateur ni serveur
    python tests/test_impression.py pilotes    # unites + pilotes contre simulateurs
"""
import copy
import ftplib
import hashlib
import json
import os
import shutil
import socket
import sys
import time
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ICI))
os.environ["SHW_IMPRESSION_LOCAL_SEUL"] = "1"
ESSAIS = ICI / "sortie" / "_chantier_8891"
ESSAIS.mkdir(parents=True, exist_ok=True)

# ------------------------------------------------------------------ garde-fou reseau des tests
_connexion_origine = socket.create_connection
HORS_BOUCLE = []


def _connexion_gardee(adresse, *a, **kw):
    if adresse[0] not in ("127.0.0.1", "localhost", "::1"):
        HORS_BOUCLE.append(adresse)
        raise AssertionError(f"un test a tente de joindre {adresse} : interdit")
    return _connexion_origine(adresse, *a, **kw)


socket.create_connection = _connexion_gardee

from atelier.impression import controle, imprimantes as reg, pilotes  # noqa: E402
from atelier.impression.pilotes import bambu, creality_k2, mqtt, reseau, tls  # noqa: E402
from atelier.impression.pilotes.base import (CertificatChange, ConnexionInactive, Injoignable, Refus,  # noqa: E402
                                             fusionner, nom_distant)
from atelier.impression.simulateurs import fichiers  # noqa: E402
from atelier.impression.simulateurs.bambu import CERTS, SimulateurBambu  # noqa: E402
from atelier.impression.simulateurs.creality_k2 import SimulateurK2  # noqa: E402

ADRESSE_K2_STEVEN = "192.168.1.81"          # ne sert qu'a la migration : jamais activee, jamais contactee
ADRESSE_INTERDITE = "192.0.2.10"            # TEST-NET-1 (RFC 5737), non routable : sert a prouver le refus


def attendre(condition, delai=8.0, pas=0.05):
    fin = time.time() + delai
    while time.time() < fin:
        if condition():
            return True
        time.sleep(pas)
    return bool(condition())


def leve(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc as e:
        return e
    raise AssertionError(f"{exc.__name__} attendue")


def sha(octets: bytes) -> str:
    return hashlib.sha256(octets).hexdigest()


def imp_bambu(sim, **plus):
    d = {"id": "a1", "nom": "A1 de test", "modele": "bambu_a1", "adresse": "127.0.0.1", "numero_serie": sim.serie,
         "connexion_active": True, "ams": True, "ports": {"mqtt": sim.port_mqtt, "ftps": sim.port_ftp},
         "empreintes_tls": {}, "url_fichier": "sdcard", "plateau": "auto"}
    d.update(plus)
    return d


def imp_k2(sim, **plus):
    d = {"id": "k2", "nom": "K2 de test", "modele": "creality_k2se", "adresse": "127.0.0.1", "connexion_active": True,
         "ports": {"http": sim.port_http, "ws": sim.port_ws}}
    d.update(plus)
    return d


# ================================================================== UNITES (aucun socket)
def test_u01_modeles_connus():
    k, a = reg.MODELES["creality_k2se"], reg.MODELES["bambu_a1"]
    assert k["volume_mm"] == [220, 215, 245] and k["filaments"] == 1 and k["changeur"] is None
    assert a["volume_mm"] == [256, 256, 256]
    assert a["changeur"]["nom"] == "AMS lite" and a["changeur"]["emplacements"] == 4 and a["changeur"]["optionnel"]
    assert a["incertitudes"] and k["incertitudes"], "les modeles doivent dire ce qui n'est pas verifie"
    assert k["pilote"] == "creality_k2" and a["pilote"] == "bambu"
    assert pilotes.classe("bambu").__name__ == "PiloteBambu" and pilotes.classe("creality_k2").__name__ == "PiloteCrealityK2"


def test_u02_migration_ancienne_cle():
    # l'ancien reglage disait "active" : la migration doit quand meme rendre une connexion INACTIVE
    etat = {"imprimante": {"connexion_active": True, "adresse": ADRESSE_K2_STEVEN},
            "couts": {"machine_prix": 289.0, "puissance_w": 120}}
    assert reg.normaliser(etat) is True
    assert len(etat["imprimantes"]) == 1
    imp = etat["imprimantes"][0]
    assert imp["modele"] == "creality_k2se" and imp["adresse"] == ADRESSE_K2_STEVEN and imp["id"] == "k2se"
    assert imp["connexion_active"] is False and imp["origine"] == "migration"
    assert imp["prix_achat"] == 289.0 and imp["puissance_w"] == 120.0
    assert etat["imprimante"] == {"connexion_active": True, "adresse": ADRESSE_K2_STEVEN}, "ancienne cle laissee intacte"
    assert reg.normaliser(etat) is False, "la migration ne se rejoue pas"
    reg.supprimer(etat, "k2se")
    assert reg.normaliser(etat) is False and etat["imprimantes"] == [], "une imprimante supprimee ne revient pas"
    # un etat sans ancienne cle : liste vide
    vide = {}
    reg.normaliser(vide)
    assert vide["imprimantes"] == []
    # un code ecrit a la main dans l'etat n'y reste pas ; un modele inconnu ne peut pas rester actif
    sale = {"imprimantes": [{"id": "x", "modele": "bambu_a1", "code_acces": "SECRET", "connexion_active": True},
                            {"id": "y", "modele": "inconnu", "connexion_active": True}]}
    assert reg.normaliser(sale) is True
    assert "code_acces" not in sale["imprimantes"][0] and sale["imprimantes"][1]["connexion_active"] is False


def test_u03_registre_et_validation():
    etat = {"imprimantes": []}
    imp, code = reg.ajouter(etat, {"modele": "bambu_a1", "nom": "A1 Hugo", "adresse": "192.168.1.50",
                                   "numero_serie": "sim0a1000000001", "code_acces": "12345678", "ams": True})
    assert code == "12345678" and imp["code_defini"] is True and "code_acces" not in imp
    assert imp["connexion_active"] is False and imp["numero_serie"] == "SIM0A1000000001" and imp["ams"] is True
    assert imp["prix_achat"] is None and imp["puissance_w"] is None, "prix et puissance de l'A1 ne sont pas inventes"
    # on ne peut pas creer une imprimante deja active, ni glisser un champ inconnu
    leve(reg.Invalide, reg.ajouter, etat, {"modele": "bambu_a1", "connexion_active": True})
    leve(reg.Invalide, reg.ajouter, etat, {"modele": "creality_k2se", "ams": True})
    leve(reg.Invalide, reg.ajouter, etat, {"modele": "creality_k2se", "adresse": "http://192.168.1.9"})
    leve(reg.Invalide, reg.ajouter, etat, {"modele": "inconnu"})
    leve(reg.Invalide, reg.ajouter, etat, {"modele": "bambu_a1", "ports": {"http": 80}})
    # activation : refusee tant qu'il manque un champ requis
    k, _ = reg.ajouter(etat, {"modele": "creality_k2se"})
    assert reg.manques(k) == ["adresse"]
    leve(reg.Invalide, reg.activer, etat, k["id"], True)
    reg.modifier(etat, k["id"], {"adresse": "127.0.0.1"})
    assert reg.activer(etat, k["id"], True)["connexion_active"] is True
    # changer l'adresse d'une imprimante active coupe sa connexion et oublie l'empreinte TLS
    reg.activer(etat, imp["id"], True)
    imp["empreintes_tls"] = {"mqtt": "abc"}
    rev = imp["revision"]
    m, code2, coupee = reg.modifier(etat, imp["id"], {"adresse": "192.168.1.51"})
    assert coupee and m["connexion_active"] is False and m["empreintes_tls"] == {} and m["revision"] == rev + 1
    assert code2 is None
    # changer seulement le nom ne coupe rien
    reg.activer(etat, imp["id"], True)
    _, _, coupee = reg.modifier(etat, imp["id"], {"nom": "A1 de Hugo"})
    assert not coupee and imp["connexion_active"] is True
    # changer le code coupe aussi (a reactiver en connaissance de cause)
    _, code3, coupee = reg.modifier(etat, imp["id"], {"code_acces": "87654321"})
    assert coupee and code3 == "87654321"


def test_u04_code_masque():
    etat = {"imprimantes": []}
    imp, code = reg.ajouter(etat, {"modele": "bambu_a1", "code_acces": "CODE-TRES-SECRET"})
    pub = reg.publique(imp)
    assert pub["code_acces"] == reg.MASQUE and pub["code_defini"] is True
    assert "CODE-TRES-SECRET" not in json.dumps(pub) and "CODE-TRES-SECRET" not in json.dumps(etat)
    # l'interface renvoie le masque tel quel : le code n'est pas touche
    _, code2, _ = reg.modifier(etat, imp["id"], {"code_acces": reg.MASQUE, "nom": "x"})
    assert code2 is None and imp["code_defini"] is True
    s = reg.Secrets(ESSAIS / "secrets_unite.json")
    s.definir("i1", "abc")
    assert s.lire("i1") == "abc" and s.lire("autre") == ""
    s.retirer("i1")
    assert s.lire("i1") == ""
    (ESSAIS / "secrets_unite.json").unlink()


def test_u05_commande_project_file_conforme_a_la_specification():
    # exemple de la specification, recopie champ par champ : A1 + AMS lite, filament 1 -> emplacement 1, 2 -> 3
    attendu = {"print": {
        "sequence_id": "20001", "command": "project_file", "param": "Metadata/plate_1.gcode",
        "url": "file:///sdcard/jeton.gcode.3mf", "file": "jeton.gcode.3mf", "md5": "", "subtask_name": "jeton",
        "project_id": "0", "profile_id": "0", "task_id": "0", "subtask_id": "0", "bed_type": "auto", "timelapse": False,
        "bed_leveling": True, "auto_bed_leveling": 1, "flow_cali": True, "extrude_cali_flag": 1, "vibration_cali": True,
        "layer_inspect": False, "use_ams": True, "ams_mapping": [0, 2],
        "ams_mapping2": [{"ams_id": 0, "slot_id": 0}, {"ams_id": 0, "slot_id": 2}]}}
    assert bambu.commande_project_file("jeton.gcode.3mf", sequence="20001", correspondance=[0, 2]) == attendu
    # bobine externe, projet a 1 filament : use_ams false, ams_mapping [-1], ams_mapping2 [{254, 0}] ; JAMAIS 254 dans ams_mapping
    p = bambu.commande_project_file("jeton.gcode.3mf", sequence="1", correspondance=["externe"])["print"]
    assert (p["use_ams"], p["ams_mapping"], p["ams_mapping2"]) == (False, [-1], [{"ams_id": 254, "slot_id": 0}])
    # une entree par filament DU PROJET : 4 filaments, seuls le 1er et le 3e utilises
    p = bambu.commande_project_file("x.gcode.3mf", sequence="1", correspondance=[1, None, 3, None])["print"]
    assert p["ams_mapping"] == [1, -1, 3, -1]
    assert p["ams_mapping2"] == [{"ams_id": 0, "slot_id": 1}, {"ams_id": 255, "slot_id": 255},
                                 {"ams_id": 0, "slot_id": 3}, {"ams_id": 255, "slot_id": 255}]
    p = bambu.commande_project_file("x.gcode.3mf", sequence="1", correspondance=[0], url="ftp", plateau=2,
                                    plateau_type="textured_plate", nivellement=False, calibrage_debit=False)["print"]
    assert p["url"] == "ftp:///x.gcode.3mf" and p["param"] == "Metadata/plate_2.gcode"
    assert (p["bed_leveling"], p["auto_bed_leveling"], p["flow_cali"], p["extrude_cali_flag"]) == (False, 0, False, 0)
    assert p["bed_type"] == "textured_plate"
    for mauvais in ([254], [0, "externe"], [True], [16], [], ["dehors"]):
        leve(ValueError, bambu.commande_project_file, "x.gcode.3mf", sequence="1", correspondance=mauvais)
    leve(ValueError, bambu.commande_project_file, "../x.gcode.3mf", sequence="1", correspondance=[0])
    leve(ValueError, bambu.commande_project_file, "x.gcode", sequence="1", correspondance=[0])
    leve(ValueError, bambu.commande_project_file, "x.gcode.3mf", sequence="1", correspondance=[0], plateau_type="eng_plate")


def test_u06_bambu_autorisation_et_etats():
    # exemples de ha-bambulab : bit 0x20000000 de print.fun
    assert bambu.lire_autorisation("3EC1AFFF9CFF", None) == {"signature_exigee": True, "source": "fun"}
    assert bambu.lire_autorisation("3EC18FFF9CFF", None) == {"signature_exigee": False, "source": "fun"}
    assert bambu.lire_autorisation("", 0x10010)["signature_exigee"] is True
    assert bambu.lire_autorisation(None, 0x10000) == {"signature_exigee": False, "source": "flag3", "prise_en_charge": True}
    assert bambu.lire_autorisation(None, None)["signature_exigee"] is None
    assert bambu.code_erreur(50348044) == "0300-400C"
    table = [
        ({"gcode_state": "IDLE", "stg_cur": 255}, "libre"),
        ({"gcode_state": "FINISH", "stg_cur": 255}, "libre"),
        ({"gcode_state": "FAILED", "stg_cur": 255, "print_error": 50348044}, "libre"),      # annulee : pas une erreur
        ({"gcode_state": "FAILED", "stg_cur": 255, "print_error": 0x05004003}, "erreur"),
        ({"gcode_state": "IDLE", "stg_cur": 255, "hms": [{"attr": 50336000, "code": 131073}]}, "erreur"),
        ({"gcode_state": "IDLE", "stg_cur": 1}, "occupee"),                                 # nivellement en cours
        ({"gcode_state": "IDLE", "stg_cur": -1}, "libre"),                                  # repos facon X1
        ({"gcode_state": "PREPARE", "stg_cur": 2}, "occupee"),
        ({"gcode_state": "RUNNING", "stg_cur": 0}, "occupee"),
        ({"gcode_state": "PAUSE", "stg_cur": 16}, "occupee"),
        ({"gcode_state": "SLICING"}, "occupee"),
        ({"gcode_state": "RUNNING", "print_error": 0x05004003}, "occupee"),
        ({"gcode_state": "NOUVEAU"}, "inconnu"),
        ({}, "inconnu"),
    ]
    for brut, attendu in table:
        assert bambu.deriver(brut)["disponibilite"] == attendu, (brut, bambu.deriver(brut))
    assert bambu.deriver({"gcode_state": "RUNNING", "stg_cur": 4})["etape"] == "changement de filament"
    assert bambu.deriver({"gcode_state": "IDLE", "stg_cur": 255})["etape"] is None


def test_u07_fusion_des_trames_partielles():
    base = {"gcode_state": "IDLE", "ams": {"tray_now": "255", "ams": [{"id": "0", "tray": [
        {"id": "0", "tray_type": "PLA", "remain": 80}, {"id": "1", "tray_type": "PETG", "remain": 40}]}]}}
    fusionner(base, {"mc_percent": 12, "ams": {"ams": [{"id": "0", "tray": [{"id": "1", "remain": 39}]}]}})
    assert base["gcode_state"] == "IDLE" and base["mc_percent"] == 12 and base["ams"]["tray_now"] == "255"
    assert base["ams"]["ams"][0]["tray"] == [{"id": "0", "tray_type": "PLA", "remain": 80},
                                             {"id": "1", "tray_type": "PETG", "remain": 39}]
    fusionner(base, {"hms": [{"attr": 1, "code": 2}]})
    fusionner(base, {"hms": []})
    assert base["hms"] == [], "une liste sans identifiants est remplacee, pas fusionnee"
    b = bambu.lire_bobines({"ams": {"ams": [{"id": "0", "tray": [{"id": "0", "tray_type": "PLA", "tray_color": "FF6410FF"},
                                                                {"id": "1"}]}],
                                    "ams_exist_bits": "1", "tray_exist_bits": "1", "tray_now": "0"},
                            "vt_tray": {"id": "254", "tray_type": "TPU", "tray_color": "112233FF"}},
                           [{"name": "ams_f1/0", "hw_ver": "AMS_F102"}])
    assert b["changeur"]["nom"] == "AMS lite" and b["actif"] == {"type": "emplacement", "index": 0}
    e0, e1 = b["changeur"]["emplacements"]
    assert (e0["present"], e0["matiere"], e0["couleur"], e0["actif"], e0["numero"]) == (True, "PLA", "#ff6410", True, 1)
    assert e1["present"] is False and e1["matiere"] is None
    assert b["externe"]["matiere"] == "TPU" and b["externe"]["id"] == 254
    assert bambu.lire_bobines({"ams": {"tray_now": "254"}}, [])["actif"] == {"type": "externe"}
    assert bambu.lire_bobines({}, [])["changeur"] is None


def test_u08_creality_etats_et_liste_de_fichiers():
    d = creality_k2.deriver
    table = [
        ({}, "inconnu"),
        ({"state": 0}, "libre"),
        ({"state": 0, "printFileName": "/a/b.gcode", "printProgress": 30}, "occupee"),      # traitement
        ({"state": 1, "printFileName": "/a/b.gcode", "printProgress": 30}, "occupee"),
        ({"state": 5, "printFileName": "/a/b.gcode", "printProgress": 30}, "occupee"),
        ({"state": 9, "printFileName": "/a/b.gcode"}, "occupee"),
        ({"state": 7, "printFileName": "/a/b.gcode"}, "occupee"),
        ({"state": 4, "printFileName": "/a/b.gcode", "printProgress": 30}, "libre"),        # arretee
        ({"state": 2, "printFileName": "/a/b.gcode", "printProgress": 100}, "libre"),       # terminee
        ({"state": 1, "printFileName": "/a/b.gcode", "printProgress": 100, "printLeftTime": 30}, "occupee"),
        ({"state": 0, "withSelfTest": 40}, "occupee"),
        ({"state": 0, "deviceState": 7}, "occupee"),
        ({"state": 0, "err": {"errcode": 2000, "key": 3}}, "erreur"),
        ({"state": 1, "printFileName": "/a/b.gcode", "err": 12}, "erreur"),
        ({"state": 3, "printFileName": "/a/b.gcode", "printProgress": 5}, "inconnu"),       # code inconnu : pas de pari
        ({"state": 1}, "inconnu"),
    ]
    for brut, attendu in table:
        assert d(brut)["disponibilite"] == attendu, (brut, d(brut))
    # printProgress absent : repli sur dProgress ; un vrai 0 n'est pas remplace
    assert d({"state": 1, "printFileName": "/x.gcode", "dProgress": 42})["progression_pct"] == 42
    assert d({"state": 1, "printFileName": "/x.gcode", "printProgress": 0, "dProgress": 100})["progression_pct"] == 0
    assert d({"state": 0, "materialStatus": 1})["alertes"][0]["texte"] == "filament non détecté"
    c = creality_k2.chemin_dans_liste
    v2 = {"retGcodeFileInfo2": [{"path": "/usr/data/printer_data/gcodes/autre.gcode"},
                                {"path": "/usr/data/printer_data/gcodes/jeton.gcode"}]}
    assert c(v2, "jeton.gcode") == "/usr/data/printer_data/gcodes/jeton.gcode"
    assert c(v2, "eton.gcode") is None, "le nom entier doit correspondre, pas sa fin"
    v1 = {"retGcodeFileInfo": {"fileInfo": "/mnt/UDISK/printer_data/gcodes:a.gcode:10:0;"
                                           "/mnt/UDISK/printer_data/gcodes:jeton.gcode:1234:0:0"}}
    assert c(v1, "jeton.gcode") == "/mnt/UDISK/printer_data/gcodes/jeton.gcode"
    assert c(v1, "a.gcode") == "/mnt/UDISK/printer_data/gcodes/a.gcode"
    assert c(v1, "absent.gcode") is None and c({}, "x.gcode") is None
    assert creality_k2.nom_televerse("mon jeton 2.gcode") == "mon_jeton_2.gcode"
    assert nom_distant("Jeton éléphant n°2.gcode", ".gcode") == "Jeton_elephant_n2.gcode"


def test_u09_codage_mqtt_et_certificats():
    for n in (0, 127, 128, 16383, 16384, 2097151):
        p = mqtt.paquet(mqtt.PUBLISH, 0, b"x" * n)
        assert p[1:1 + len(mqtt.longueur(n))] == mqtt.longueur(n) and len(p) == 1 + len(mqtt.longueur(n)) + n
    assert mqtt.longueur(127) == b"\x7f" and mqtt.longueur(128) == b"\x80\x01" and mqtt.longueur(16384) == b"\x80\x80\x01"
    c = mqtt.paquet_connect("id", "bblp", "code")
    assert c[0] == 0x10 and b"\x00\x04MQTT\x04\xc2" in c and c.endswith(b"\x00\x04bblp\x00\x04code")
    assert mqtt.decoder_publish(0, mqtt.chaine("a/b") + b"{}") == ("a/b", b"{}", 0, None)
    import ssl
    der = ssl.PEM_cert_to_DER_cert((CERTS / "a1_sim.pem").read_text())
    assert tls.noms_cn(der) == ["AC SIMULATEUR SHW 3DLAB (essais locaux)", "SIM0A1000000001"]
    der2 = ssl.PEM_cert_to_DER_cert((CERTS / "autre_machine.pem").read_text())
    assert "SIM0A1999999999" in tls.noms_cn(der2)
    canal = tls.Canal("SIM0A1000000001")
    assert canal.niveau == "empreinte"
    e = leve(Refus, canal.verifier_certificat, "mqtt", der2, "127.0.0.1")
    assert "SIM0A1999999999" in str(e) and "non envoyé" in str(e)
    canal.verifier_certificat("mqtt", der, "127.0.0.1")
    assert canal.connues["mqtt"] == tls.empreinte(der)
    der3 = ssl.PEM_cert_to_DER_cert((CERTS / "a1_autre_cle.pem").read_text())
    leve(CertificatChange, canal.verifier_certificat, "mqtt", der3, "127.0.0.1")
    leve(Refus, canal.verifier_certificat, "mqtt", None, "127.0.0.1")


def test_u10_controle_gcode_k2():
    d = ESSAIS / "controle"
    d.mkdir(exist_ok=True)
    bon = controle.controler(fichiers.gcode_k2(d / "bon.gcode"), "creality_k2se")
    assert bon["ok"] and bon["type"] == "gcode" and len(bon["sha256"]) == 64, bon
    assert bon["resume"]["zone_extrudee_mm"]["X"] == [100.0, 150.0] and bon["resume"]["temp_buse"] == [220.0]
    hors = controle.controler(fichiers.gcode_k2(d / "hors.gcode", x_max=230), "creality_k2se")
    assert not hors["ok"] and any("hors volume" in p for p in hors["problemes"]), hors["problemes"]
    sans = controle.controler(fichiers.gcode_k2(d / "sans.gcode", start_print=False), "creality_k2se")
    assert not sans["ok"] and any("START_PRINT" in p for p in sans["problemes"])
    chaud = controle.controler(fichiers.gcode_k2(d / "chaud.gcode", temp_buse=320), "creality_k2se")
    assert not chaud["ok"] and any("temperature buse" in p for p in chaud["problemes"])
    pause = controle.controler(fichiers.gcode_k2(d / "pause.gcode", pause=True), "creality_k2se")
    assert pause["ok"] and pause["resume"]["pauses"] == 1 and "pause" in pause["avertissements"][0]
    # mauvais type de fichier pour le modele
    f3 = fichiers.gcode_3mf_a1(d / "a1.gcode.3mf")
    r = controle.controler(f3, "creality_k2se")
    assert not r["ok"] and ".gcode" in r["problemes"][0]
    r = controle.controler(d / "bon.gcode", "bambu_a1")
    assert not r["ok"] and ".gcode.3mf" in r["problemes"][0]
    assert not controle.controler(d / "absent.gcode", "creality_k2se")["ok"]
    (d / "vide.gcode").write_bytes(b"")
    assert controle.controler(d / "vide.gcode", "creality_k2se")["problemes"] == ["fichier vide"]


def test_u11_controle_3mf_a1():
    d = ESSAIS / "controle"
    d.mkdir(exist_ok=True)
    # le fichier d'essai contient EXPRES le G-code de demarrage qui sort du plateau (X -48,2, purge a Y -0,5, X 267) :
    # il doit passer, sinon tout fichier reel serait refuse
    bon = controle.controler(fichiers.gcode_3mf_a1(d / "bon.gcode.3mf"), "bambu_a1")
    assert bon["ok"], bon["problemes"]
    r = bon["resume"]
    assert r["modele_imprimante"] == "Bambu Lab A1" and r["modele_id"] == "N2S" and r["plateau"] == 1
    assert r["zone_extrudee_mm"]["X"] == [100.0, 150.0] and r["zone_extrudee_mm"]["Z"] == [0.2, 0.6]
    assert r["temps_s"] == 754.0 and r["poids_g"] == 3.6 and r["couches"] == 3 and r["changements_filament"] == 0
    assert [f["type"] for f in r["filaments_projet"]] == ["PLA"] and r["filaments_utilises"] == [0]
    # deux filaments : un changement compte, deplacements vers la goulotte acceptes
    deux = controle.controler(fichiers.gcode_3mf_a1(d / "deux.gcode.3mf", filaments=2), "bambu_a1")
    assert deux["ok"] and deux["resume"]["changements_filament"] == 1 and deux["resume"]["filaments_utilises"] == [0, 1]
    # projet a 4 filaments dont le 1er et le 3e utilises : la longueur vient du PROJET (specification, erreur E2)
    q = controle.controler(fichiers.gcode_3mf_a1(d / "quatre.gcode.3mf", projet=4, utilises=[1, 3]), "bambu_a1")
    assert q["ok"] and len(q["resume"]["filaments_projet"]) == 4 and q["resume"]["filaments_utilises"] == [0, 2]
    hors = controle.controler(fichiers.gcode_3mf_a1(d / "hors.gcode.3mf", x_max=262), "bambu_a1")
    assert not hors["ok"] and any("hors du volume" in p for p in hors["problemes"]), hors["problemes"]
    loin = controle.controler(fichiers.gcode_3mf_a1(d / "loin.gcode.3mf", x_max=300), "bambu_a1")
    assert any("course de la machine" in p for p in loin["problemes"])
    p1s = controle.controler(fichiers.gcode_3mf_a1(d / "p1s.gcode.3mf", modele="Bambu Lab P1S", modele_id="C12"), "bambu_a1")
    assert not p1s["ok"] and any("autre imprimante" in p for p in p1s["problemes"]), p1s["problemes"]
    # une seule source contredit (identifiant de modele d'une A1 mini) : refuse aussi
    mini = controle.controler(fichiers.gcode_3mf_a1(d / "mini.gcode.3mf", modele_id="N1"), "bambu_a1")
    assert not mini["ok"] and any("N1" in p for p in mini["problemes"])
    projet = controle.controler(fichiers.gcode_3mf_a1(d / "projet.3mf", tranche=False), "bambu_a1")
    assert not projet["ok"] and "aucun plateau tranché" in projet["problemes"][0]
    chaud = controle.controler(fichiers.gcode_3mf_a1(d / "chaud.gcode.3mf", temp_buse=330), "bambu_a1")
    assert not chaud["ok"] and any("température de buse" in p for p in chaud["problemes"])
    assert not controle.controler(fichiers.gcode_3mf_a1(d / "bon.gcode.3mf"), "bambu_a1", plateau=2)["ok"]
    (d / "faux.gcode.3mf").write_bytes(b"ceci n'est pas une archive")
    assert "illisible" in controle.controler(d / "faux.gcode.3mf", "bambu_a1")["problemes"][0]
    # sans marqueur de fin de demarrage : corps delimite par la premiere couche, signale
    sm = controle.controler(fichiers.gcode_3mf_a1(d / "sm.gcode.3mf", marqueurs=False), "bambu_a1")
    assert sm["ok"] and any("marqueur" in a for a in sm["avertissements"])
    # modele introuvable : refuse (on ne lance pas a l'aveugle)
    f = d / "anonyme.gcode.3mf"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("Metadata/plate_1.gcode", "; MACHINE_START_GCODE_END\n; CHANGE_LAYER\nG90\nM83\nG1 X10 Y10 Z0.2\nG1 X20 Y10 E1\n")
    an = controle.controler(f, "bambu_a1")
    assert not an["ok"] and any("introuvable" in p for p in an["problemes"])


def test_u12_porte_reseau_locale_seulement():
    avant = dict(reseau.TOTAL)
    assert reseau.local_seul() is True
    e = leve(reseau.ReseauInterdit, reseau.ouvrir, ADRESSE_INTERDITE, 80, 1.0, "essai")
    assert ADRESSE_INTERDITE in str(e)
    assert reseau.TOTAL["ouvertures"] == avant["ouvertures"] and reseau.TOTAL["refus"] == avant["refus"] + 1
    assert HORS_BOUCLE == [], "le refus doit tomber avant socket.create_connection"
    assert reseau.est_local("127.0.0.1") and reseau.est_local("localhost") and not reseau.est_local("192.168.1.81")
    leve(reseau.ReseauInterdit, reseau.ouvrir, "", 80)


# ================================================================== PILOTES contre SIMULATEURS (127.0.0.1)
def test_p01_aucun_pilote_pour_une_imprimante_inactive():
    sim, k = SimulateurBambu().demarrer(), SimulateurK2().demarrer()
    try:
        avant = reseau.TOTAL["ouvertures"]
        leve(ConnexionInactive, pilotes.creer, imp_bambu(sim, connexion_active=False), code=sim.code)
        leve(ConnexionInactive, pilotes.creer, imp_k2(k, connexion_active=False))
        time.sleep(0.3)
        assert reseau.TOTAL["ouvertures"] == avant
        assert (sim.connexions_mqtt, sim.connexions_ftp, k.connexions_http, k.connexions_ws) == (0, 0, 0, 0)
        # un pilote ferme est muet pour toujours
        p = pilotes.creer(imp_k2(k))
        p.fermer()
        for fn in (p.etat, p.bobines, p.annuler, p.pause, p.reprendre, lambda: p.lancer("x.gcode"),
                   lambda: p.televerser(__file__, "x.gcode")):
            leve(ConnexionInactive, fn)
        assert (k.connexions_http, k.connexions_ws) == (0, 0) and reseau.TOTAL["ouvertures"] == avant
    finally:
        sim.arreter()
        k.arreter()


def test_p02_bambu_bout_en_bout():
    sim = SimulateurBambu().demarrer()
    epingles = {}
    p = pilotes.creer(imp_bambu(sim), code=sim.code, sur_empreinte=epingles.__setitem__)
    try:
        e = p.etat()
        assert (e["disponibilite"], e["etat_brut"], e["etape"]) == ("libre", "IDLE", None)
        assert e["firmware"] == "01.07.01.00" and e["modele_annonce"] == "Bambu Lab A1" and e["modele_conforme"] is True
        assert e["autorisation"]["signature_exigee"] is False and e["tls"]["niveau"] == "empreinte"
        assert e["incertitudes"], "l'etat doit rappeler ce qui n'est pas verifie sur materiel"
        assert sim.commandes[0] == {"pushing": {"sequence_id": "0", "command": "pushall"}}
        assert sim.commandes[1] == {"info": {"sequence_id": "0", "command": "get_version"}}
        b = p.bobines()
        em = b["changeur"]["emplacements"]
        assert b["changeur"]["nom"] == "AMS lite" and len(em) == 4
        assert [x["present"] for x in em] == [True, True, False, True]
        assert (em[0]["matiere"], em[0]["couleur"], em[0]["id_filament"], em[0]["restant_pct"]) == ("PLA", "#ff6410", "GFA00", 80)
        assert em[3]["matiere"] == "PETG" and em[3]["restant_pct"] is None, "remain -1 = inconnu, pas un pourcentage"
        assert b["externe"]["present"] is False and b["actif"] == {"type": "aucun"}
        # trame partielle : un seul emplacement, un seul champ
        sim.regler_bobine(0, remain=12)
        assert attendre(lambda: p.bobines()["changeur"]["emplacements"][0]["restant_pct"] == 12)
        em = p.bobines()["changeur"]["emplacements"]
        assert em[0]["matiere"] == "PLA" and em[1]["restant_pct"] == 55, "le reste de l'etat est conserve"
        # televersement : session TLS reutilisee, pas de close_notify, octets identiques
        f = fichiers.gcode_3mf_a1(ESSAIS / "p02.gcode.3mf", filaments=2)
        progres = []
        t0 = time.time()
        t = p.televerser(f, "p02_abc123.gcode.3mf", sur_progres=progres.append)
        assert time.time() - t0 < 8, "un unwrap() aurait bloque 20 s"
        assert t["octets"] == f.stat().st_size and t["taille_verifiee"] is True and progres[-1] == 1.0
        assert sim.transferts == [{"nom": "p02_abc123.gcode.3mf", "session_reutilisee": True, "close_notify": False,
                                   "octets": f.stat().st_size}]
        assert sha(sim.fichiers["p02_abc123.gcode.3mf"]) == sha(f.read_bytes())
        assert sim.lancements == [], "televerser ne lance rien"
        assert epingles.keys() == {"mqtt", "ftps"} and len(epingles["mqtt"]) == 64
        # lancement : la commande recue par le simulateur est exactement celle de la specification
        r = p.lancer("p02_abc123.gcode.3mf", {"correspondance": [0, 1]})
        assert r["accepte"] is True and r["demarre"] is True
        recu = sim.lancements[0]["commande"]
        assert recu == bambu.commande_project_file("p02_abc123.gcode.3mf", sequence=recu["sequence_id"],
                                                   correspondance=[0, 1])["print"]
        assert recu["url"] == "file:///sdcard/p02_abc123.gcode.3mf" and recu["ams_mapping"] == [0, 1]
        assert sim.lancements[0]["accepte"] is True
        # l'A1 n'envoie plus que des champs modifies : la progression se lit sur l'etat cumule
        assert attendre(lambda: (p.etat()["progression_pct"] or 0) >= 5)
        e = p.etat()
        assert (e["disponibilite"], e["phrase"], e["couches"], e["fichier"]) == ("occupee", "Impression en cours", 50, "p02_abc123")
        assert e["buse_c"] == 25.0 and e["plateau_cible_c"] == 65, "champs du premier etat conserves, cible mise a jour"
        # un second lancement pendant l'impression est refuse par l'imprimante, et le pilote le dit
        err = leve(Refus, p.lancer, "p02_abc123.gcode.3mf", {"correspondance": [0, 1]})
        assert "busy" in str(err)
        assert p.pause()["accepte"] is True and attendre(lambda: p.etat()["phrase"] == "En pause")
        assert p.etat()["etape"] == "pause demandée"
        assert p.reprendre()["accepte"] is True and attendre(lambda: p.etat()["phrase"] == "Impression en cours")
        assert p.annuler()["accepte"] is True
        assert attendre(lambda: p.etat()["etat_brut"] == "FAILED")
        e = p.etat()
        assert e["disponibilite"] == "libre" and e["erreur"] is None, "0300-400C (annulation) n'est pas une erreur"
        assert p.etat(frais=True)["disponibilite"] == "libre"
        assert sim.pushall == 1, "un seul pushall par session (limite de 5 minutes)"
        assert sim.connexions_mqtt == 1, "une seule session MQTT pour tout l'essai"
    finally:
        p.fermer()
        assert attendre(lambda: sim.sessions_mqtt_ouvertes == 0), "fermer() coupe la session"
        leve(ConnexionInactive, p.etat)
        sim.arreter()


def test_p03_bambu_mauvais_code_sans_rafale():
    sim = SimulateurBambu().demarrer()
    p = pilotes.creer(imp_bambu(sim), code="mauvais")
    try:
        e = leve(Refus, p.etat)
        assert "code d'accès" in str(e) and sim.refus_mqtt == 1
        for _ in range(5):
            leve(Refus, p.etat)
        leve(Refus, p.bobines)
        assert sim.connexions_mqtt == 1, "pas de nouvelle tentative pendant le delai de garde"
        e = leve(Refus, p.televerser, fichiers.gcode_3mf_a1(ESSAIS / "p03.gcode.3mf"), "p03.gcode.3mf")
        assert "refuse le code" in str(e) and sim.fichiers == {}
        sans = pilotes.creer(imp_bambu(sim, id="a2"), code="")
        assert "code d'accès manquant" in str(leve(Refus, sans.etat))
        assert sim.connexions_mqtt == 1, "sans code, aucune connexion"
        sans.fermer()
    finally:
        p.fermer()
        sim.arreter()


def test_p04_bambu_certificat_controle_avant_le_code():
    # (a) le certificat ne porte pas le numero de serie saisi : refus, et le code n'est JAMAIS parti
    sim = SimulateurBambu(certificat="autre_machine").demarrer()
    p = pilotes.creer(imp_bambu(sim), code=sim.code)
    try:
        e = leve(Refus, p.etat)
        assert "SIM0A1999999999" in str(e) and "non envoyé" in str(e)
        leve(Refus, p.televerser, fichiers.gcode_3mf_a1(ESSAIS / "p04.gcode.3mf"), "p04.gcode.3mf")
        time.sleep(0.3)
        assert sim.mots_de_passe_vus == [] and sim.sessions_mqtt_ouvertes == 0 and sim.fichiers == {}
    finally:
        p.fermer()
        sim.arreter()
    # (b) empreinte epinglee au premier contact, puis le certificat change : refus avant l'envoi du code
    sim = SimulateurBambu().demarrer()
    epingles = {}
    p = pilotes.creer(imp_bambu(sim), code=sim.code, sur_empreinte=epingles.__setitem__)
    p.etat()
    p.fermer()
    sim.arreter()
    assert "mqtt" in epingles
    sim2 = SimulateurBambu(certificat="a1_autre_cle").demarrer()
    p = pilotes.creer(imp_bambu(sim2, empreintes_tls=dict(epingles)), code=sim2.code)
    try:
        e = leve(CertificatChange, p.etat)
        assert "a changé" in str(e)
        time.sleep(0.3)
        assert sim2.mots_de_passe_vus == []
    finally:
        p.fermer()
        sim2.arreter()
    # (c) fichier d'autorite fourni : chaine verifiee ; un certificat autosigne est refuse
    data = ESSAIS / "data_autorite"
    data.mkdir(exist_ok=True)
    shutil.copy(CERTS / "ac_sim.pem", data / "impression_ac_bambu.pem")
    sim = SimulateurBambu().demarrer()
    p = pilotes.creer(imp_bambu(sim), code=sim.code, data=data)
    try:
        e = p.etat()
        assert e["tls"]["niveau"] == "autorite" and e["disponibilite"] == "libre"
    finally:
        p.fermer()
        sim.arreter()
    sim = SimulateurBambu(certificat="a1_autre_cle").demarrer()
    p = pilotes.creer(imp_bambu(sim), code=sim.code, data=data)
    try:
        e = leve(Refus, p.etat)
        assert "autorité" in str(e)
        time.sleep(0.3)
        assert sim.mots_de_passe_vus == []
    finally:
        p.fermer()
        sim.arreter()


def test_p05_bambu_sans_mode_developpeur():
    sim = SimulateurBambu(mode_developpeur=False).demarrer()
    p = pilotes.creer(imp_bambu(sim), code=sim.code)
    try:
        e = p.etat()
        assert e["autorisation"]["signature_exigee"] is True and "mode développeur" in e["autorisation"]["message"]
        f = fichiers.gcode_3mf_a1(ESSAIS / "p05.gcode.3mf")
        p.televerser(f, "p05.gcode.3mf")
        err = leve(Refus, p.lancer, "p05.gcode.3mf", {"correspondance": [0]})
        assert "verify failed" in str(err) and "84033547" in str(err) and "mode développeur" in str(err)
        assert sim.lancements[0]["accepte"] is False and p.etat()["disponibilite"] == "libre"
        # le bit est suivi dans les deux sens : mode developpeur active ensuite
        sim.regler(fun="3EC18FFF9CFF")
        assert attendre(lambda: p.etat()["autorisation"]["signature_exigee"] is False)
    finally:
        p.fermer()
        sim.arreter()


def test_p06_bambu_bobine_externe_url_ftp_et_sans_accuse():
    sim = SimulateurBambu(ams=False, accuse=False).demarrer()
    p = pilotes.creer(imp_bambu(sim, ams=False, url_fichier="ftp", plateau="textured_plate"), code=sim.code)
    try:
        b = p.bobines()
        assert b["changeur"] is None and b["externe"] is not None
        p.televerser(fichiers.gcode_3mf_a1(ESSAIS / "p06.gcode.3mf"), "p06.gcode.3mf")
        r = p.lancer("p06.gcode.3mf", {"correspondance": ["externe"]})
        c = sim.lancements[0]["commande"]
        assert (c["use_ams"], c["ams_mapping"], c["ams_mapping2"]) == (False, [-1], [{"ams_id": 254, "slot_id": 0}])
        assert c["url"] == "ftp:///p06.gcode.3mf" and c["bed_type"] == "textured_plate"
        # pas d'accuse de reception : on ne pretend pas « accepte », on constate le demarrage
        assert r["accepte"] is None and r["demarre"] is True
    finally:
        p.fermer()
        sim.arreter()
    # mappage vers un emplacement vide : l'imprimante se met en pause au lieu de demarrer ; le pilote le rapporte
    sim = SimulateurBambu().demarrer()
    p = pilotes.creer(imp_bambu(sim), code=sim.code)
    try:
        p.televerser(fichiers.gcode_3mf_a1(ESSAIS / "p06b.gcode.3mf"), "p06b.gcode.3mf")
        r = p.lancer("p06b.gcode.3mf", {"correspondance": [2]})
        assert r["etat_brut"] == "PAUSE" and sim.lancements[0]["motif"] == "mappage"
        assert r["demarre"] is False and "pause au lieu de démarrer" in r["message"]
        assert p.etat()["etape"] == "pause : fin de filament"
        # fichier absent de la carte
        p.annuler()
        attendre(lambda: p.etat()["etat_brut"] == "FAILED")
        assert "file not found" in str(leve(Refus, p.lancer, "absent.gcode.3mf", {"correspondance": [0]}))
    finally:
        p.fermer()
        sim.arreter()


def test_p07_bambu_regles_ftps_du_simulateur():
    """Prouve que le simulateur punit bien les deux fautes classiques : sans cela, les assertions de p02 ne
    prouveraient rien."""
    sim = SimulateurBambu(blocage_unwrap_s=2.5).demarrer()
    try:
        canal = tls.Canal(sim.serie)
        f = fichiers.gcode_3mf_a1(ESSAIS / "p07.gcode.3mf")
        # (a) client qui fait conn.unwrap() comme ftplib.storbinary : bloque le temps du simulateur
        ftp = bambu._FtpImplicite(canal, delai=15.0)
        ftp.connect("127.0.0.1", sim.port_ftp)
        ftp.login("bblp", sim.code)
        ftp.prot_p()
        t0 = time.time()
        with open(f, "rb") as fp:
            try:
                ftplib.FTP.storbinary(ftp, "STOR lent.gcode.3mf", fp)     # version d'origine : avec unwrap()
            except Exception:
                pass
        assert time.time() - t0 >= 2.0 and sim.transferts[-1]["close_notify"] is True
        ftp.close()

        # (b) client qui ne reutilise pas la session TLS sur le canal de donnees : 522
        class SansReprise(bambu._FtpImplicite):
            def ntransfercmd(self, cmd, rest=None):
                hote, port = self.makepasv()
                conn = reseau.ouvrir(hote, port, self.timeout, motif="essai")
                self.sendcmd(cmd)
                return self._canal.ctx.wrap_socket(conn, server_hostname=sim.serie), None

        ftp = SansReprise(canal, delai=10.0)
        ftp.connect("127.0.0.1", sim.port_ftp)
        ftp.login("bblp", sim.code)
        ftp.prot_p()
        with open(f, "rb") as fp:
            e = leve(ftplib.error_perm, ftp.deposer, "sansreprise.gcode.3mf", fp, f.stat().st_size)
        assert str(e).startswith("522") and sim.transferts[-1]["session_reutilisee"] is False
        assert "sansreprise.gcode.3mf" not in sim.fichiers
        ftp.close()
    finally:
        sim.arreter()
    # carte microSD absente : refus clair
    sim = SimulateurBambu(carte_sd=False).demarrer()
    p = pilotes.creer(imp_bambu(sim), code=sim.code)
    try:
        assert "microSD" in str(leve(Refus, p.televerser, f, "x.gcode.3mf"))
    finally:
        p.fermer()
        sim.arreter()


def test_p08_bambu_mise_au_repos():
    sim = SimulateurBambu().demarrer()
    p = pilotes.creer(imp_bambu(sim), code=sim.code, inactivite_s=1.0)
    try:
        assert p.etat()["disponibilite"] == "libre" and sim.sessions_mqtt_ouvertes == 1
        assert attendre(lambda: sim.sessions_mqtt_ouvertes == 0, 5.0), "sans demande, la session se ferme seule"
        assert not p.session_ouverte()
        n = sim.connexions_mqtt
        time.sleep(1.5)
        assert sim.connexions_mqtt == n, "aucune reconnexion tant que personne ne demande rien"
        assert p.etat()["disponibilite"] == "libre" and sim.connexions_mqtt == n + 1, "elle se rouvre a la demande"
        # une imprimante qui imprime envoie des trames sans arret : la mise au repos doit tomber quand meme
        sim.vitesse = 1.0
        sim.regler(gcode_state="RUNNING", stg_cur=0, mc_percent=1)
        assert attendre(lambda: sim.sessions_mqtt_ouvertes == 0, 5.0), "session fermee malgre le flux de trames"
    finally:
        p.fermer()
        sim.arreter()


def test_p09_k2_bout_en_bout():
    sim = SimulateurK2().demarrer()
    p = pilotes.creer(imp_k2(sim))
    try:
        e = p.etat()
        assert (e["disponibilite"], e["phrase"]) == ("libre", "Prête")
        assert e["modele_annonce"] == "F016" and e["modele_conforme"] is True
        assert e["buse_c"] == 25.3 and e["plateau_c"] == 24.1 and e["filament_detecte"] is True
        assert e["incertitudes"]
        assert sim.recus[0] == {"method": "get", "params": {"ReqPrinterPara": 1}}
        b = p.bobines()
        assert b["changeur"] is None and b["actif"] == {"type": "externe"}
        assert attendre(lambda: sim.ok_recus >= 1, 3.0), "heart_beat -> texte « ok »"
        f = fichiers.gcode_k2(ESSAIS / "mon jeton.gcode")
        t = p.televerser(f)
        assert t["nom"] == "mon_jeton.gcode", "espaces -> « _ » (OrcaSlicer)"
        assert sim.fichiers["mon_jeton.gcode"]["octets"] == f.read_bytes()
        assert sim.fichiers["mon_jeton.gcode"]["champs"] == ["file"], "aucun champ « path » pour un modele compatible CFS"
        assert sim.lancements == [], "televerser ne lance rien"
        r = p.lancer(t["nom"])
        chemin = "/usr/data/printer_data/gcodes/mon_jeton.gcode"
        assert r["chemin"] == chemin and r["chemin_source"] == "liste" and r["demarre"] is True
        assert sim.lancements == [{"params": {"opGcodeFile": "printprt:" + chemin, "enableSelfTest": 0},
                                   "accepte": True, "octets": f.stat().st_size}]
        assert not any("colorMatch" in json.dumps(m) or "multiColorPrint" in json.dumps(m) for m in sim.recus)
        assert attendre(lambda: (p.etat()["progression_pct"] or 0) >= 4)
        e = p.etat()
        assert (e["disponibilite"], e["couches"], e["fichier"]) == ("occupee", 40, "mon_jeton.gcode")
        assert e["buse_cible_c"] == 220, "etat cumule a partir de trames partielles"
        p.pause()
        assert attendre(lambda: p.etat()["phrase"] == "En pause")
        p.reprendre()
        assert attendre(lambda: p.etat()["phrase"] == "Impression en cours")
        p.annuler()
        assert attendre(lambda: p.etat()["phrase"] == "Prête (dernière impression arrêtée)")
        assert p.etat(frais=True)["disponibilite"] == "libre"
        assert sim.fautes == [], f"trames texte masquees attendues : {sim.fautes}"
        assert sim.sous_protocoles == [] and sim.connexions_ws == 1
        p.televerser(f, "auto.gcode")
        p.lancer("auto.gcode", {"auto_test": True})
        assert sim.lancements[-1]["params"]["enableSelfTest"] == 1
    finally:
        p.fermer()
        assert attendre(lambda: sim.clients_ws == 0), "fermer() coupe la connexion"
        sim.arreter()


def test_p10_k2_liste_famille_k1_indexation_tardive_et_repli():
    f = fichiers.gcode_k2(ESSAIS / "p10.gcode")
    # forme retGcodeFileInfo (famille K1)
    sim = SimulateurK2(forme_liste="info").demarrer()
    p = pilotes.creer(imp_k2(sim))
    try:
        p.televerser(f)
        r = p.lancer("p10.gcode")
        assert r["chemin_source"] == "liste" and r["chemin"] == "/usr/data/printer_data/gcodes/p10.gcode" and r["demarre"]
    finally:
        p.fermer()
        sim.arreter()
    # l'imprimante repond avant d'avoir indexe le fichier : on redemande (500 ms) jusqu'a le voir
    sim = SimulateurK2(delai_index_s=1.2).demarrer()
    p = pilotes.creer(imp_k2(sim))
    try:
        p.televerser(f)
        r = p.lancer("p10.gcode")
        demandes = sum(1 for m in sim.recus if m.get("params", {}).get("reqGcodeFile"))
        assert r["chemin_source"] == "liste" and demandes >= 2 and r["demarre"] is True, (r, demandes)
    finally:
        p.fermer()
        sim.arreter()
    # jamais liste : chemin par defaut de la K2 SE (/usr/data), signale comme repli
    sim = SimulateurK2(forme_liste="jamais").demarrer()
    p = pilotes.creer(imp_k2(sim))
    try:
        p.televerser(f)
        r = p.lancer("p10.gcode")
        assert r["chemin_source"] == "repli" and r["chemin"] == "/usr/data/printer_data/gcodes/p10.gcode"
        assert "avertissement" in r and r["demarre"] is True
        # un fichier jamais televerse : l'imprimante signale une erreur, le pilote ne dit pas « lance »
        p.annuler()
        attendre(lambda: p.etat()["disponibilite"] == "libre")
        assert "erreur 2000" in str(leve(Refus, p.lancer, "inconnu.gcode"))
    finally:
        p.fermer()
        sim.arreter()


def test_p11_k2_coupure_apres_lancement_modele_et_filament():
    f = fichiers.gcode_k2(ESSAIS / "p11.gcode")
    sim = SimulateurK2(coupe_apres_lancement=True).demarrer()
    p = pilotes.creer(imp_k2(sim))
    try:
        p.televerser(f)
        r = p.lancer("p11.gcode")                       # la famille K1 ferme juste apres avoir accepte : pas un echec
        assert r["connexion_coupee_par_imprimante"] is True and r["demarre"] is True, r
        assert sim.lancements[0]["accepte"] is True and sim.connexions_ws == 2, "une seule reprise pour relire l'etat"
    finally:
        p.fermer()
        sim.arreter()
    sim = SimulateurK2(modele="F008").demarrer()        # une K2 Plus a cette adresse
    p = pilotes.creer(imp_k2(sim))
    try:
        e = p.etat()
        assert e["modele_annonce"] == "F008" and e["modele_conforme"] is False
        sim.regler(materialStatus=1)
        assert attendre(lambda: p.etat()["filament_detecte"] is False)
        sim.regler(err={"errcode": 2500, "key": 7})
        assert attendre(lambda: p.etat()["disponibilite"] == "erreur")
        assert p.etat()["erreur"]["code"] == "2500 (clé 7)"
    finally:
        p.fermer()
        sim.arreter()
    # imprimante eteinte : injoignable, et pas de rafale de tentatives
    mort = imp_k2(sim)
    p = pilotes.creer(mort)
    try:
        n = reseau.TOTAL["ouvertures"]
        leve(Injoignable, p.etat)
        for _ in range(4):
            leve(Injoignable, p.etat)
        assert reseau.TOTAL["ouvertures"] == n + 1
    finally:
        p.fermer()


def test_p13_k2_etat_perime():
    sim = SimulateurK2().demarrer()
    p = pilotes.creer(imp_k2(sim))
    ancien = creality_k2.SILENCE_MAX_S
    try:
        assert p.etat()["disponibilite"] == "libre"
        sim.periode_coeur_s = 1e9                       # l'imprimante se tait (eteinte, cable debranche) sans fermer
        creality_k2.SILENCE_MAX_S = 1.0
        time.sleep(1.6)
        e = leve(Injoignable, p.etat)
        assert "plus aucune trame" in str(e), "un vieil etat « libre » ne doit pas etre servi"
        assert attendre(lambda: sim.clients_ws == 0, 3.0)
    finally:
        creality_k2.SILENCE_MAX_S = ancien
        p.fermer()
        sim.arreter()


def test_p12_k2_mise_au_repos():
    sim = SimulateurK2().demarrer()
    p = pilotes.creer(imp_k2(sim), inactivite_s=1.0)
    try:
        assert p.etat()["disponibilite"] == "libre" and sim.clients_ws == 1
        assert attendre(lambda: sim.clients_ws == 0, 5.0), "sans demande, la connexion se ferme seule"
        n = (sim.connexions_ws, sim.connexions_http)
        time.sleep(1.5)
        assert (sim.connexions_ws, sim.connexions_http) == n, "aucune reconnexion tant que personne ne demande rien"
        assert p.etat()["disponibilite"] == "libre" and sim.connexions_ws == n[0] + 1
    finally:
        p.fermer()
        sim.arreter()


# ================================================================== ROUTES et regles de securite du service
COUTS = {"electricite_kwh": 0.2516, "puissance_w": 120, "machine_prix": 289.0, "machine_vie_h": 3000}
CODE = "CODE-A1-SECRET-42"


def _suivre(c, eid, delai=20.0):
    fin = time.time() + delai
    while time.time() < fin:
        e = c.get(f"/api/impression/envois/{eid}").json()
        if e["etape"] in ("termine", "erreur"):
            return e
        time.sleep(0.1)
    raise AssertionError("envoi jamais termine")


def routes():
    copie = ESSAIS / "data_tests"
    if copie.exists():
        shutil.rmtree(copie)
    copie.mkdir(parents=True)
    vrai = ICI / "data" / "atelier.json"
    avant = vrai.read_bytes() if vrai.exists() else None
    # etat de depart : l'ancien onglet, avec l'adresse de la K2 SE de Steven et un reglage « actif » a NE PAS croire
    etat0 = {"bobines": [{"id": "b1", "nom": "PLA noir", "matiere": "PLA", "couleur": "#151515", "restant_g": 700,
                          "initial_g": 1000, "prix_kg": 20.0}],
             "couts": copy.deepcopy(COUTS), "historique": [],
             "imprimante": {"connexion_active": True, "adresse": ADRESSE_K2_STEVEN}}
    (copie / "atelier.json").write_text(json.dumps(etat0), encoding="utf8")
    if "server.app" in sys.modules:
        print("SAUTE routes : server.app deja charge sur d'autres donnees")
        return
    os.environ["SHW_DATA"] = str(copie)
    os.environ["SHW_SYNCHRO"] = "0"
    from fastapi.testclient import TestClient
    import server.app as appli
    import server.ext.impression as ext
    from atelier.impression import service as msvc
    assert Path(appli.ETAT).resolve() == (copie / "atelier.json").resolve(), "l'instance de test doit ecrire dans la copie"
    c = TestClient(appli.app)
    assert "impression" in c.get("/api/extensions").json()["chargees"], c.get("/api/extensions").json()
    svc = ext.SERVICE
    jobs = ESSAIS / "jobs"
    if jobs.exists():
        shutil.rmtree(jobs)
    (jobs / "essai1").mkdir(parents=True)
    svc.jobs_dir = jobs
    J = jobs / "essai1"
    fichiers.gcode_3mf_a1(J / "jeton.gcode.3mf")
    fichiers.gcode_3mf_a1(J / "bicolore.gcode.3mf", filaments=2)
    fichiers.gcode_3mf_a1(J / "petg.gcode.3mf", types=["PETG"])
    fichiers.gcode_3mf_a1(J / "hors.gcode.3mf", x_max=262)
    fichiers.gcode_3mf_a1(J / "p1s.gcode.3mf", modele="Bambu Lab P1S", modele_id="C12")
    fichiers.gcode_k2(J / "plateau.gcode")
    fichiers.gcode_k2(J / "hors.gcode", x_max=230)
    fichiers.gcode_k2(J / "sans_start.gcode", start_print=False)
    sim = SimulateurBambu(code=CODE, vitesse=2.0).demarrer()     # impressions simulees lentes : le temps de les observer
    k2 = SimulateurK2(vitesse=2.0).demarrer()
    jetons_vus = []

    def texte_etat():
        return (copie / "atelier.json").read_text(encoding="utf8")

    try:
        # ---------------------------------------------------------- modeles, migration
        m = c.get("/api/impression/modeles").json()
        assert set(m) == {"creality_k2se", "bambu_a1"} and m["bambu_a1"]["changeur"]["emplacements"] == 4
        liste = c.get("/api/impression/imprimantes").json()
        assert len(liste) == 1 and liste[0]["id"] == "k2se" and liste[0]["adresse"] == ADRESSE_K2_STEVEN
        assert liste[0]["connexion_active"] is False, "migration : inactive meme si l'ancien reglage disait actif"
        assert liste[0]["volume_mm"] == [220, 215, 245] and liste[0]["filaments_max"] == 1
        disque = json.loads(texte_etat())
        assert disque["imprimante"] == etat0["imprimante"] and disque["imprimantes"][0]["connexion_active"] is False
        assert c.get("/api/imprimante").json()["adresse"] == ADRESSE_K2_STEVEN, "l'ancienne route repond toujours"
        print("   migration : ancienne cle -> 1 imprimante K2 SE inactive, ancienne cle intacte")

        # ---------------------------------------------------------- imprimante inactive : zero reseau
        ouvertures = reseau.TOTAL["ouvertures"]
        refus = reseau.TOTAL["refus"]
        for _ in range(3):
            e = c.get("/api/impression/imprimantes/k2se/etat").json()
            assert e["connexion_active"] is False and e["disponibilite"] == "inconnu" and e["liaison"] is None
            assert c.get("/api/impression/imprimantes/k2se/bobines").json()["liaison"] is None
        r = c.post("/api/impression/preparer", json={"imprimante": "k2se", "job": "essai1", "fichier": "plateau.gcode"})
        assert r.status_code == 409 and "connexion non activée" in r.json()["detail"]
        for action in ("annuler", "pause", "reprendre"):
            assert c.post(f"/api/impression/imprimantes/k2se/{action}", json={"confirme": True}).status_code == 409
        # la meme chose avec une imprimante inactive qui pointe sur un simulateur : il ne voit RIEN arriver
        r = c.post("/api/impression/imprimantes", json={"modele": "creality_k2se", "nom": "K2 simulée",
                                                        "adresse": "127.0.0.1",
                                                        "ports": {"http": k2.port_http, "ws": k2.port_ws}})
        assert r.status_code == 200 and r.json()["connexion_active"] is False
        kid = r.json()["id"]
        for _ in range(4):
            c.get(f"/api/impression/imprimantes/{kid}/etat")
            c.get(f"/api/impression/imprimantes/{kid}/bobines")
            c.get("/api/impression/imprimantes")
        c.post("/api/impression/preparer", json={"imprimante": kid, "job": "essai1", "fichier": "plateau.gcode"})
        time.sleep(1.2)
        assert (k2.connexions_http, k2.connexions_ws) == (0, 0), "imprimante inactive : aucune connexion, meme en fond"
        assert reseau.TOTAL["ouvertures"] == ouvertures and reseau.TOTAL["refus"] == refus
        assert svc.sessions_ouvertes() == []
        print("   imprimante inactive : 0 socket ouvert (etat, bobines, preparer, annuler), simulateur jamais contacte")

        # ---------------------------------------------------------- ajout Bambu, masquage du code
        r = c.post("/api/impression/imprimantes", json={"modele": "bambu_a1", "nom": "A1 de Hugo", "ams": True,
                                                        "adresse": "127.0.0.1", "code_acces": CODE,
                                                        "ports": {"mqtt": sim.port_mqtt, "ftps": sim.port_ftp}})
        assert r.status_code == 200, r.text
        a1 = r.json()
        aid = a1["id"]
        assert a1["code_acces"] == reg.MASQUE and a1["code_defini"] and CODE not in r.text
        assert a1["manques"] == ["numero_serie"] and a1["activable"] is False and a1["emplacements"] == 4
        r = c.post(f"/api/impression/imprimantes/{aid}/connexion", json={"active": True})
        assert r.status_code == 400 and "numero_serie" in r.json()["detail"], "activation refusee : champ manquant"
        r = c.put(f"/api/impression/imprimantes/{aid}", json={"numero_serie": sim.serie, "code_acces": reg.MASQUE})
        assert r.status_code == 200 and r.json()["activable"] is True
        assert json.loads((copie / "impression_secrets.json").read_text(encoding="utf8")) == {aid: CODE}, \
            "renvoyer le masque ne change pas le code"
        for chemin in ("/api/etat", "/api/impression/imprimantes", "/api/impression/journal", "/api/impression/modeles",
                       f"/api/impression/imprimantes/{aid}/etat", f"/api/impression/imprimantes/{aid}/bobines"):
            assert CODE not in c.get(chemin).text, f"le code sort en clair de {chemin}"
        assert CODE not in texte_etat(), "le code n'est pas dans atelier.json (que /api/etat renvoie en entier)"
        assert c.post("/api/impression/imprimantes", json={"modele": "bambu_a1", "connexion_active": True}).status_code == 400
        assert c.put("/api/impression/imprimantes/inconnue", json={"nom": "x"}).status_code == 404
        print("   code d'acces : masque dans toutes les routes, absent de atelier.json, range a part")

        # ---------------------------------------------------------- activation, etat, bobines
        assert sim.connexions_mqtt == 0, "avant activation : rien"
        r = c.post(f"/api/impression/imprimantes/{aid}/connexion", json={"active": True})
        assert r.status_code == 200 and r.json()["connexion_active"] is True
        assert sim.connexions_mqtt == 0, "activer n'ouvre rien : c'est la premiere demande d'etat qui connecte"
        e = c.get(f"/api/impression/imprimantes/{aid}/etat").json()
        assert e["liaison"] == {"ok": True} and e["disponibilite"] == "libre" and e["modele_conforme"] is True, e
        b = c.get(f"/api/impression/imprimantes/{aid}/bobines").json()
        assert [x["present"] for x in b["changeur"]["emplacements"]] == [True, True, False, True]
        assert json.loads(texte_etat())["imprimantes"][-1]["empreintes_tls"].keys() == {"mqtt"}, "empreinte epinglee"
        assert CODE not in c.get(f"/api/impression/imprimantes/{aid}/etat").text

        # ---------------------------------------------------------- aucun lancement en un seul appel
        routes_imp = sorted((list(r.methods)[0], r.path) for r in appli.app.routes
                            if getattr(r, "path", "").startswith("/api/impression"))
        ecrivent = [p for mth, p in routes_imp if mth != "GET"]
        assert ecrivent.count("/api/impression/lancer") == 1 and len(routes_imp) == 24, routes_imp   # 24 : + GET historique et historique/{id} (panneau Suivi des impressions, lecture seule), + GET changement_couleur (bandeau de pause, lecture seule), + GET camera (panneau En cours), GET fichiers, GET vignette (galerie), GET suivi, GET photo de fin, GET photos (lecture seule)
        r = c.post("/api/impression/lancer", json={"jeton": "", "plateau_vide": True})
        assert r.status_code == 403
        r = c.post("/api/impression/lancer", json={"jeton": "jeton-invente-0123456789", "plateau_vide": True})
        assert r.status_code == 403 and "Rien n'a été envoyé" in r.json()["detail"]
        assert c.post("/api/impression/lancer", json={"plateau_vide": True}).status_code == 422
        # aucune autre route n'accepte de quoi lancer : on les essaie toutes avec un corps « de lancement »
        corps = {"imprimante": aid, "job": "essai1", "fichier": "jeton.gcode.3mf", "plateau_vide": True, "confirme": True,
                 "lancer": True, "options": {}}
        for mth, p in routes_imp:
            if mth == "POST" and p.endswith(("/annuler", "/pause", "/reprendre")):
                c.post(p.replace("{iid}", aid), json=corps)
        assert sim.lancements == [] and sim.transferts == [] and sim.fichiers == {}
        print("   lancer sans jeton / avec un jeton invente : 403, rien n'arrive sur l'imprimante")

        # une page web d'un autre site (en-tete Origin) ou un nom de domaine detourne (en-tete Host) : refuses
        for entetes in ({"origin": "http://site-malveillant.example"}, {"host": "site-malveillant.example:8890"}):
            for methode, chemin, corps_ in (("post", "/api/impression/preparer", corps), ("get", "/api/impression/imprimantes", None),
                                            ("post", "/api/impression/lancer", {"jeton": "x", "plateau_vide": True}),
                                            ("post", f"/api/impression/imprimantes/{aid}/connexion", {"active": False})):
                r = getattr(c, methode)(chemin, headers=entetes, **({"json": corps_} if corps_ else {}))
                assert r.status_code == 403 and r.json()["detail"] == "route locale seulement", (entetes, chemin, r.status_code)
        assert c.get("/api/impression/imprimantes", headers={"origin": "http://127.0.0.1:8890"}).status_code == 200
        assert c.get("/api/impression/imprimantes", headers={"host": "localhost:8890"}).status_code == 200
        assert c.get(f"/api/impression/imprimantes/{aid}/etat").json()["connexion_active"] is True
        # ---------------------------------------------------------- preparer : recapitulatif + jeton, rien n'est envoye
        r = c.post("/api/impression/preparer", json={"imprimante": aid, "job": "essai1", "fichier": "jeton.gcode.3mf",
                                                     "options": {"nom": "Jeton de caddie"}})
        assert r.status_code == 200, r.text
        recap = r.json()
        assert recap["ok"] and recap["problemes"] == [] and recap["expire_dans_s"] == 120 and len(recap["jeton"]) >= 30
        jetons_vus.append(recap["jeton"])
        assert recap["fichier"]["nom_sur_imprimante"] == f"Jeton_de_caddie_{recap['fichier']['sha256'][:6]}.gcode.3mf"
        assert recap["options"]["correspondance"] == [0], "filament orange PLA -> emplacement 1 (PLA orange)"
        assert recap["correspondance"][0]["bobine"]["numero"] == 1 and recap["a_confirmer"] and recap["incertitudes"]
        assert recap["controle"]["modele_imprimante"] == "Bambu Lab A1" and CODE not in r.text
        assert recap["repli"]["bambu_connect"].startswith("bambu-connect://import-file?path=")
        assert recap["repli"]["bambu_connect"].endswith("&name=jeton.gcode.3mf&version=1.0.0")
        assert sim.lancements == [] and sim.transferts == [], "preparer n'ecrit rien sur l'imprimante"
        # sans l'affirmation « plateau vide » : 400, et le jeton reste valable
        r = c.post("/api/impression/lancer", json={"jeton": recap["jeton"]})
        assert r.status_code == 400 and sim.transferts == []
        r = c.post("/api/impression/lancer", json={"jeton": recap["jeton"], "plateau_vide": True})
        assert r.status_code == 200, r.text
        env = _suivre(c, r.json()["envoi"])
        assert env["etape"] == "termine" and env["erreur"] is None, env
        assert env["resultat"]["lancement"]["demarre"] is True and env["resultat"]["televersement"]["taille_verifiee"] is True
        distant = recap["fichier"]["nom_sur_imprimante"]
        assert sha(sim.fichiers[distant]) == recap["fichier"]["sha256"], "le fichier recu est celui qui a ete controle"
        cmd = sim.lancements[0]["commande"]
        assert cmd["url"] == "file:///sdcard/" + distant and cmd["ams_mapping"] == [0] and cmd["use_ams"] is True
        assert sim.lancements[0]["accepte"] is True and len(sim.lancements) == 1
        # jeton a usage unique
        r = c.post("/api/impression/lancer", json={"jeton": recap["jeton"], "plateau_vide": True})
        assert r.status_code == 403 and len(sim.lancements) == 1
        print("   preparer -> jeton -> lancer : fichier identique (SHA-256), commande conforme, jeton refuse au 2e usage")

        # ---------------------------------------------------------- imprimante occupee : refus
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "occupee")
        r = c.post("/api/impression/preparer", json={"imprimante": aid, "job": "essai1", "fichier": "jeton.gcode.3mf"}).json()
        assert r["ok"] is False and r["jeton"] is None and any("non disponible" in p for p in r["problemes"]), r["problemes"]
        assert r["pilote"] == "bambu" and "textured_plate" in r["plateaux"] and "timelapse" in r["options"], r.get("plateaux")
        # annuler exige la confirmation
        def arrets():
            return sum(1 for x in sim.commandes if x.get("print", {}).get("command") == "stop")

        n_arrets = arrets()
        r = c.post(f"/api/impression/imprimantes/{aid}/annuler", json={})
        assert r.status_code == 400
        assert c.post(f"/api/impression/imprimantes/{aid}/annuler", json={"confirme": False}).status_code == 400
        assert c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "occupee"
        assert arrets() == n_arrets, "sans confirmation, aucune commande d'arret ne part"
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["etat_brut"] == "RUNNING")
        assert c.post(f"/api/impression/imprimantes/{aid}/pause", json={"confirme": True}).status_code == 200
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["phrase"] == "En pause")
        assert c.post(f"/api/impression/imprimantes/{aid}/reprendre", json={"confirme": True}).status_code == 200
        assert c.post(f"/api/impression/imprimantes/{aid}/annuler", json={"confirme": True}).json()["accepte"] is True
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "libre")
        time.sleep(0.8)                                    # le code d'annulation retombe a 0

        def preparer(fichier, **options):
            r = c.post("/api/impression/preparer", json={"imprimante": aid, "job": "essai1", "fichier": fichier,
                                                         "options": options})
            assert r.status_code == 200, r.text
            if r.json()["jeton"]:
                jetons_vus.append(r.json()["jeton"])
            return r.json()

        def lancer(jeton):
            return c.post("/api/impression/lancer", json={"jeton": jeton, "plateau_vide": True})

        n_fichiers, n_lancements = len(sim.transferts), len(sim.lancements)

        def rien_de_plus():
            return len(sim.transferts) == n_fichiers and len(sim.lancements) == n_lancements

        # ---------------------------------------------------------- en erreur, etat inconnu : refus
        sim.regler(print_error=0x05004003)
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "erreur")
        r = preparer("jeton.gcode.3mf")
        assert not r["ok"] and r["jeton"] is None and any("0500-4003" in p for p in r["problemes"]), r["problemes"]
        sim.regler(print_error=0, gcode_state="ETAT_INEDIT")
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "inconnu")
        r = preparer("jeton.gcode.3mf")
        assert not r["ok"] and r["jeton"] is None
        sim.regler(gcode_state="IDLE")
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "libre")
        # ---------------------------------------------------------- l'imprimante devient occupee entre preparer et lancer
        r = preparer("jeton.gcode.3mf")
        assert r["ok"]
        sim.regler(gcode_state="RUNNING", stg_cur=0, mc_percent=0)
        sim.vitesse = 0.0
        rl = lancer(r["jeton"])
        assert rl.status_code == 409 and "non disponible" in rl.json()["detail"] and rien_de_plus()
        assert lancer(r["jeton"]).status_code == 403, "le jeton est consomme meme quand le lancement est refuse"
        sim.regler(gcode_state="IDLE", stg_cur=255)
        sim.vitesse = 2.0
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "libre")
        # ---------------------------------------------------------- fichier inadapte au modele
        r = preparer("plateau.gcode")                      # G-code de K2 SE vers une A1
        assert not r["ok"] and r["jeton"] is None and ".gcode.3mf" in r["problemes"][0]
        r = preparer("hors.gcode.3mf")
        assert not r["ok"] and any("hors du volume" in p for p in r["problemes"])
        r = preparer("p1s.gcode.3mf")
        assert not r["ok"] and any("autre imprimante" in p for p in r["problemes"])
        # ---------------------------------------------------------- correspondance des filaments
        r = preparer("bicolore.gcode.3mf")
        assert r["ok"] and r["options"]["correspondance"] == [0, 1], "orange -> emplacement 1, noir -> emplacement 2"
        assert r["controle"]["changements_filament"] == 1
        r = preparer("bicolore.gcode.3mf", correspondance=[0, 2])
        assert not r["ok"] and any("emplacement 3 du changeur est vide" in p for p in r["problemes"]), r["problemes"]
        r = preparer("bicolore.gcode.3mf", correspondance=[0, 3])
        assert not r["ok"] and any("attend du PLA" in p and "PETG" in p for p in r["problemes"]), r["problemes"]
        r = preparer("petg.gcode.3mf")
        assert r["ok"] and r["options"]["correspondance"] == [3], "PETG -> le seul emplacement PETG"
        r = preparer("jeton.gcode.3mf", correspondance=["externe"])
        assert r["ok"] and any("externe" in a for a in r["avertissements"])
        assert c.post("/api/impression/preparer", json={"imprimante": aid, "job": "essai1", "fichier": "jeton.gcode.3mf",
                                                        "options": {"correspondance": [0, 1]}}).status_code == 400
        assert c.post("/api/impression/preparer", json={"imprimante": aid, "job": "essai1", "fichier": "jeton.gcode.3mf",
                                                        "options": {"vitesse": 9}}).status_code == 400
        # ---------------------------------------------------------- traversee de dossier
        for job, fichier in (("essai1", "../../data_tests/atelier.json"), ("..", "atelier.json"),
                             ("essai1", "..\\..\\data_tests\\atelier.json"), ("essai1", "absent.gcode.3mf"),
                             ("essai1/..", "x"), ("essai1", "C:/Windows/win.ini")):
            r = c.post("/api/impression/preparer", json={"imprimante": aid, "job": job, "fichier": fichier})
            assert r.status_code in (400, 404), (job, fichier, r.status_code)
        # ---------------------------------------------------------- jeton : un seul en attente, courte duree
        r1 = preparer("jeton.gcode.3mf")
        r2 = preparer("jeton.gcode.3mf")
        assert lancer(r1["jeton"]).status_code == 403, "un nouveau « preparer » annule le jeton precedent"
        msvc.DUREE_JETON_S = 0.4
        r3 = preparer("jeton.gcode.3mf")
        time.sleep(0.7)
        assert lancer(r3["jeton"]).status_code == 403, "jeton expire"
        assert lancer(r2["jeton"]).status_code == 403
        msvc.DUREE_JETON_S = 120.0
        # ---------------------------------------------------------- fichier modifie entre preparer et lancer
        r = preparer("jeton.gcode.3mf")
        sauvegarde = (J / "jeton.gcode.3mf").read_bytes()
        fichiers.gcode_3mf_a1(J / "jeton.gcode.3mf", couches=4)
        rl = lancer(r["jeton"])
        assert rl.status_code == 409 and "fichier a changé" in rl.json()["detail"]
        (J / "jeton.gcode.3mf").write_bytes(sauvegarde)
        # ---------------------------------------------------------- imprimante modifiee ou desactivee entre les deux
        r = preparer("jeton.gcode.3mf")
        assert c.put(f"/api/impression/imprimantes/{aid}", json={"notes": "posée sur l'étagère"}).status_code == 200
        assert lancer(r["jeton"]).status_code == 403, "modifier la fiche annule le jeton"
        r = preparer("jeton.gcode.3mf")
        assert sim.sessions_mqtt_ouvertes == 1
        assert c.post(f"/api/impression/imprimantes/{aid}/connexion", json={"active": False}).json()["connexion_active"] is False
        assert attendre(lambda: sim.sessions_mqtt_ouvertes == 0, 3.0), "couper la connexion ferme la session tout de suite"
        assert lancer(r["jeton"]).status_code == 403
        n = (sim.connexions_mqtt, sim.connexions_ftp)
        for _ in range(4):
            assert c.get(f"/api/impression/imprimantes/{aid}/etat").json()["liaison"] is None
        time.sleep(1.0)
        assert (sim.connexions_mqtt, sim.connexions_ftp) == n, "connexion coupee : plus aucun contact"
        assert rien_de_plus(), "aucun des refus ci-dessus n'a rien envoye a l'imprimante"
        print("   refus prouves : occupee, erreur, etat inconnu, fichier inadapte / hors volume / autre modele, jeton "
              "expire / remplace / reutilise, fichier modifie, fiche modifiee, connexion coupee")

        # ---------------------------------------------------------- modifier l'adresse d'une imprimante active la coupe
        c.post(f"/api/impression/imprimantes/{aid}/connexion", json={"active": True})
        assert c.get(f"/api/impression/imprimantes/{aid}/etat").json()["disponibilite"] == "libre"
        r = c.put(f"/api/impression/imprimantes/{aid}", json={"adresse": "localhost"}).json()
        assert r["connexion_coupee"] is True and r["connexion_active"] is False and r["empreintes_tls"] == {}
        assert attendre(lambda: sim.sessions_mqtt_ouvertes == 0, 3.0)
        c.put(f"/api/impression/imprimantes/{aid}", json={"adresse": "127.0.0.1"})

        # ---------------------------------------------------------- garde-fou des essais : adresse non locale refusee
        r = c.post("/api/impression/imprimantes", json={"modele": "creality_k2se", "nom": "hors boucle",
                                                        "adresse": ADRESSE_INTERDITE}).json()
        c.post(f"/api/impression/imprimantes/{r['id']}/connexion", json={"active": True})
        ouv, ref = reseau.TOTAL["ouvertures"], reseau.TOTAL["refus"]
        e = c.get(f"/api/impression/imprimantes/{r['id']}/etat").json()
        assert e["liaison"]["motif"] == "reseau_interdit" and e["disponibilite"] == "inconnu"
        assert reseau.TOTAL["ouvertures"] == ouv and reseau.TOTAL["refus"] == ref + 1 and HORS_BOUCLE == []
        assert c.delete(f"/api/impression/imprimantes/{r['id']}").json() == {"supprimee": r["id"]}

        # ---------------------------------------------------------- Creality K2 SE par les routes
        c.post(f"/api/impression/imprimantes/{kid}/connexion", json={"active": True})
        e = c.get(f"/api/impression/imprimantes/{kid}/etat").json()
        assert e["disponibilite"] == "libre" and e["modele_annonce"] == "F016" and e["filament_detecte"] is True
        for mauvais, mot in (("hors.gcode", "hors volume"), ("sans_start.gcode", "START_PRINT"),
                             ("jeton.gcode.3mf", ".gcode")):
            r = c.post("/api/impression/preparer", json={"imprimante": kid, "job": "essai1", "fichier": mauvais}).json()
            assert not r["ok"] and r["jeton"] is None and any(mot in p for p in r["problemes"]), (mauvais, r["problemes"])
        k2.regler(materialStatus=1)
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{kid}/etat").json()["filament_detecte"] is False)
        r = c.post("/api/impression/preparer", json={"imprimante": kid, "job": "essai1", "fichier": "plateau.gcode"}).json()
        assert not r["ok"] and any("filament non détecté" in p for p in r["problemes"])
        k2.regler(materialStatus=0)
        assert attendre(lambda: c.get(f"/api/impression/imprimantes/{kid}/etat").json()["filament_detecte"] is True)
        assert k2.fichiers == {} and k2.lancements == []
        r = c.post("/api/impression/preparer", json={"imprimante": kid, "job": "essai1", "fichier": "plateau.gcode"}).json()
        assert r["ok"] and r["controle"]["controle"] == "tests/verif_gcode.py", r["problemes"]
        jetons_vus.append(r["jeton"])
        nom_k2 = r["fichier"]["nom_sur_imprimante"]
        env = _suivre(c, c.post("/api/impression/lancer", json={"jeton": r["jeton"], "plateau_vide": True}).json()["envoi"])
        assert env["etape"] == "termine" and env["resultat"]["lancement"]["demarre"] is True, env
        assert k2.fichiers[nom_k2]["octets"] == (J / "plateau.gcode").read_bytes()
        # calibration du plateau SYSTEMATIQUE par defaut (demande de Steven du 10/12) : enableSelfTest = 1
        assert k2.lancements == [{"params": {"opGcodeFile": f"printprt:/usr/data/printer_data/gcodes/{nom_k2}",
                                             "enableSelfTest": 1}, "accepte": True,
                                  "octets": (J / "plateau.gcode").stat().st_size}]
        # une K2 Plus a la place de la K2 SE : refus (protocole sans authentification, le modele doit etre prouve)
        assert c.post(f"/api/impression/imprimantes/{kid}/annuler", json={"confirme": True}).status_code == 200
        k2.modele = "F008"
        c.post(f"/api/impression/imprimantes/{kid}/connexion", json={"active": False})
        assert attendre(lambda: k2.clients_ws == 0, 3.0)
        c.post(f"/api/impression/imprimantes/{kid}/connexion", json={"active": True})
        r = c.post("/api/impression/preparer", json={"imprimante": kid, "job": "essai1", "fichier": "plateau.gcode"}).json()
        assert not r["ok"] and any("F008" in p for p in r["problemes"]), r["problemes"]
        print("   K2 SE (simulateur) : controle G-code existant applique, lancement en deux temps, modele F016 exige")

        # ---------------------------------------------------------- journal
        j = c.get("/api/impression/journal?n=500").json()
        genres = [x["genre"] for x in j]
        for attendu in ("ajout", "modification", "connexion_activee", "connexion_coupee", "certificat_epingle",
                        "preparation", "preparation_refusee", "televersement", "lancement", "lancement_refuse",
                        "annulation", "pause", "reprise", "suppression", "liaison_erreur", "annuler_refuse"):
            assert attendu in genres, f"« {attendu} » absent du journal : {sorted(set(genres))}"
        lancement = next(x for x in j if x["genre"] == "lancement" and x["imprimante"] == aid)
        assert lancement["commande"]["command"] == "project_file" and lancement["demarre"] is True
        brut = (copie / "impression_journal.json").read_text(encoding="utf8")
        assert CODE not in brut and not any(t in brut for t in jetons_vus), "ni code ni jeton dans le journal"
        assert len(jetons_vus) >= 8
        assert c.get(f"/api/impression/journal?imprimante={kid}").json()[0]["imprimante"] == kid
        # ---------------------------------------------------------- suppression : le secret part avec
        assert c.delete(f"/api/impression/imprimantes/{aid}").status_code == 200
        assert json.loads((copie / "impression_secrets.json").read_text(encoding="utf8")) == {}
        assert c.delete(f"/api/impression/imprimantes/{aid}").status_code == 404
        assert CODE not in texte_etat() and CODE not in c.get("/api/etat").text
        # l'imprimante heritee n'a jamais ete activee ni contactee
        assert c.get("/api/impression/imprimantes/k2se/etat").json()["connexion_active"] is False
        assert not any(h == ADRESSE_K2_STEVEN for _, h, _, _ in reseau.CONNEXIONS), "adresse de la K2 SE jamais ouverte"
        assert all(reseau.est_local(h) for _, h, _, _ in reseau.CONNEXIONS) and HORS_BOUCLE == []
    finally:
        svc.fermer_tout()
        sim.arreter()
        k2.arreter()
    assert (vrai.read_bytes() if vrai.exists() else None) == avant, "le vrai data/atelier.json a ete modifie !"
    print("   vrai data/atelier.json inchange (comparaison octet par octet) ; toutes les connexions en 127.0.0.1")


def main():
    quoi = sys.argv[1] if len(sys.argv) > 1 else "tout"
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)
             and (quoi != "unites" or k.startswith("test_u"))]
    if quoi == "tout":
        tests.append(("routes", routes))
    echecs = 0
    t0 = time.time()
    for nom, fn in tests:
        try:
            fn()
            print(f"OK    {nom}")
        except Exception as e:                     # un test qui plante est un echec, et on continue pour tout voir
            echecs += 1
            import traceback
            print(f"ECHEC {nom} : {type(e).__name__} : {e}")
            traceback.print_exc(limit=5)
    print(f"\n{len(tests) - echecs}/{len(tests)} tests reussis en {time.time() - t0:.0f} s ; "
          f"{reseau.TOTAL['ouvertures']} connexions ouvertes, toutes locales : "
          f"{all(reseau.est_local(h) for _, h, _, _ in reseau.CONNEXIONS)} ; hors boucle : {HORS_BOUCLE}")
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
