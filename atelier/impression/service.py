"""SERVICE Impression : la seule porte entre les routes et les pilotes. Il porte les regles de securite :

  1. aucune communication avec une imprimante dont la connexion n'a pas ete activee par l'utilisateur (aucun pilote
     n'existe pour elle ; `etat()` repond « connexion non activee » sans ouvrir de socket) ;
  2. aucune interrogation en arriere-plan : ce service n'a ni minuterie ni ordonnanceur. Une session reseau ne s'ouvre
     que sur une demande (route), et se referme seule apres `inactivite_s` sans demande ; couper la connexion, modifier
     ou supprimer l'imprimante la ferme tout de suite ;
  3. lancement en deux temps : `preparer()` controle tout et rend un recapitulatif + un jeton a usage unique, de courte
     duree, lie a l'imprimante (et a sa revision), au fichier (empreinte SHA-256) et aux options ; `lancer()` exige ce
     jeton et l'affirmation « plateau vide », puis refait les controles. Aucune methode ne lance en un seul appel ;
  4. refus si l'imprimante est occupee, en erreur ou d'etat inconnu, si le fichier ne correspond pas au modele (type,
     modele vise, volume) ou s'il ne passe pas le controle de securite G-code ;
  5. tout est journalise (journal.py), sans jamais y ecrire le code d'acces ni un jeton.
"""
from __future__ import annotations

import re
import secrets as _secrets
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from atelier.impression import calibration as CAL, controle, imprimantes as reg, pilotes
from atelier.impression.journal import Journal
from atelier.impression.pilotes import reseau
from atelier.impression.pilotes.base import LIBRE, ConnexionInactive, ErreurPilote, nom_distant

DUREE_JETON_S = 120.0
A_CONFIRMER = ["Le plateau est vide et propre.", "La bonne bobine est chargée et le filament est sec.",
               "Personne ne touche à l'imprimante."]
OPTIONS = {"commun": ("plateau", "nom", "ejection"),
           "bambu": ("correspondance", "plateau_type", "timelapse", "nivellement", "calibrage_debit",
                     "compensation_vibrations", "inspection_couche"),
           "creality_k2": ("auto_test",)}


class Refuse(Exception):
    """Demande refusee : `statut` HTTP et message affichable tel quel."""

    def __init__(self, statut: int, message: str, **plus):
        super().__init__(message)
        self.statut, self.message, self.plus = statut, message, plus


def _ecart_couleur(a: str | None, b: str | None) -> float:
    try:
        ra, rb = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
        return float(sum((x - y) ** 2 for x, y in zip(ra, rb)))
    except (TypeError, ValueError, IndexError):
        return 1e9


def _matiere(v) -> str:
    return str(v or "").strip().upper()


class Service:
    def __init__(self, lire, ecrire, verrou, data: Path, jobs_dir: Path, inactivite_s: float = 120.0):
        self._lire_etat, self._ecrire_etat, self._verrou_etat = lire, ecrire, verrou
        self.data, self.jobs_dir = Path(data), Path(jobs_dir)
        self.inactivite_s = inactivite_s
        self.secrets = reg.Secrets(self.data / "impression_secrets.json")
        self.journal = Journal(self.data / "impression_journal.json")
        self._sessions: dict = {}
        self._verrou = threading.RLock()            # sessions, jetons, envois (jamais tenu pendant un appel reseau long)
        self._jetons: dict = {}
        self._envois: dict = {}
        self._en_cours: dict = {}                   # id d'imprimante -> id d'envoi en cours
        self._liaison: dict = {}                    # id -> derniere erreur de liaison journalisee (pas de doublon)
        self.apres_lancement: list = []            # f(imprimante, job, fichier, reponse) : collecte des reglages
        self.apres_etat: list = []                 # f(imprimante, etat, pilote) : suivi de fin d'impression (a la demande)
        self.controles_preparation: list = []      # f(imprimante, job, fichier, correspondance) -> avertissements

    # ------------------------------------------------------------ etat local
    def _etat(self) -> dict:
        with self._verrou_etat:
            d = self._lire_etat()
            if reg.normaliser(d):
                self._ecrire_etat(d)
            return d

    def _changer(self, fn):
        with self._verrou_etat:
            d = self._lire_etat()
            reg.normaliser(d)
            r = fn(d)
            self._ecrire_etat(d)
            return r

    def _imprimante(self, iid: str) -> dict:
        try:
            return reg.trouver(self._etat(), iid)
        except LookupError:
            raise Refuse(404, "imprimante inconnue")

    def _epingler(self, iid: str, service: str, empreinte: str):
        """Premier contact TLS : l'empreinte du certificat est gardee dans l'etat local (et journalisee)."""
        def fn(d):
            imp = reg.trouver(d, iid)
            imp.setdefault("empreintes_tls", {})[service] = empreinte
            return imp
        try:
            imp = self._changer(fn)
            self.journal.ecrire("certificat_epingle", imp, service=service, empreinte=empreinte[:16])
        except LookupError:
            pass

    # ------------------------------------------------------------ sessions (pilotes)
    def _fermer_session(self, iid: str):
        with self._verrou:
            p = self._sessions.pop(iid, None)
        if p:
            p.fermer()

    def _menage(self, etat: dict | None = None):
        """Ferme les sessions d'imprimantes disparues, desactivees ou modifiees, et met au repos celles que personne ne
        regarde plus. Appele a chaque demande : pas de minuterie."""
        etat = etat or self._etat()
        connues = {i["id"]: i for i in etat.get(reg.CLE, []) if isinstance(i, dict)}
        with self._verrou:
            sessions = list(self._sessions.items())
        for iid, p in sessions:
            imp = connues.get(iid)
            if not imp or not imp.get("connexion_active") or imp.get("revision") != p.revision or not p.actif:
                self._fermer_session(iid)
            elif iid not in self._en_cours:
                p.reposer()

    def _pilote(self, imp: dict):
        """Le pilote d'une imprimante ACTIVE. Leve ConnexionInactive sinon : aucun objet reseau n'est cree."""
        if not imp.get("connexion_active"):
            raise ConnexionInactive(f"{imp.get('nom', 'imprimante')} : connexion non activée, aucune communication")
        iid = imp["id"]
        with self._verrou:
            p = self._sessions.get(iid)
            if p and (p.revision != imp.get("revision") or not p.actif):
                p.fermer()
                p = None
            if not p:
                besoin_code = "code_acces" in reg.modele(imp["modele"])["champs_requis"]
                p = pilotes.creer(imp, code=self.secrets.lire(iid) if besoin_code else "",
                                  sur_empreinte=lambda s, e: self._epingler(iid, s, e), data=self.data,
                                  inactivite_s=self.inactivite_s)
                p.revision = imp.get("revision")
                self._sessions[iid] = p
            return p

    def sessions_ouvertes(self) -> list:
        with self._verrou:
            return [iid for iid, p in self._sessions.items() if p.session_ouverte()]

    def fermer_tout(self):
        with self._verrou:
            ids = list(self._sessions)
        for iid in ids:
            self._fermer_session(iid)

    # ------------------------------------------------------------ registre
    def modeles(self) -> dict:
        return reg.modeles_publics()

    def liste(self) -> list:
        etat = self._etat()
        self._menage(etat)
        out = []
        for imp in etat.get(reg.CLE, []):
            if isinstance(imp, dict):
                p = reg.publique(imp)
                p["envoi_en_cours"] = self._en_cours.get(imp["id"])
                out.append(p)
        return out

    def ajouter(self, champs: dict) -> dict:
        try:
            imp, code = self._changer(lambda d: reg.ajouter(d, champs))
        except reg.Invalide as e:
            raise Refuse(400, str(e))
        if code:
            self.secrets.definir(imp["id"], code)
        self.journal.ecrire("ajout", imp, modele=imp["modele"], adresse=imp["adresse"])
        return reg.publique(imp)

    def modifier(self, iid: str, champs: dict) -> dict:
        self._imprimante(iid)
        if iid in self._en_cours:
            raise Refuse(409, "un envoi est en cours vers cette imprimante : attends sa fin")
        try:
            imp, code, coupee = self._changer(lambda d: reg.modifier(d, iid, champs))
        except reg.Invalide as e:
            raise Refuse(400, str(e))
        if code is not None:
            self.secrets.definir(iid, code)
        self._fermer_session(iid)                    # nouvelle revision : la session en cours ne vaut plus
        self._oublier_jetons(iid)
        self.journal.ecrire("modification", imp, champs=sorted(k for k in champs if k != "code_acces"),
                            code_change=code is not None, connexion_coupee=coupee)
        out = reg.publique(imp)
        out["connexion_coupee"] = coupee
        return out

    def supprimer(self, iid: str) -> dict:
        self._imprimante(iid)
        if iid in self._en_cours:
            raise Refuse(409, "un envoi est en cours vers cette imprimante : attends sa fin")
        self._fermer_session(iid)
        self._oublier_jetons(iid)
        imp = self._changer(lambda d: reg.supprimer(d, iid))
        self.secrets.retirer(iid)
        self.journal.ecrire("suppression", imp)
        return {"supprimee": iid}

    def connexion(self, iid: str, active: bool) -> dict:
        self._imprimante(iid)
        if not active:
            self._fermer_session(iid)                # d'abord couper le fil, ensuite l'ecrire
            self._oublier_jetons(iid)
        try:
            imp = self._changer(lambda d: reg.activer(d, iid, bool(active)))
        except reg.Invalide as e:
            raise Refuse(400, str(e))
        self._fermer_session(iid)
        self._liaison.pop(iid, None)
        self.journal.ecrire("connexion_activee" if active else "connexion_coupee", imp, adresse=imp["adresse"])
        return reg.publique(imp)

    # ------------------------------------------------------------ lecture d'une imprimante
    def _liaison_ko(self, imp: dict, e: Exception) -> dict:
        genre = getattr(e, "code", "reseau_interdit" if isinstance(e, reseau.ReseauInterdit) else "pilote")
        if self._liaison.get(imp["id"]) != (genre, str(e)):
            self._liaison[imp["id"]] = (genre, str(e))
            self.journal.ecrire("liaison_erreur", imp, motif=genre, message=str(e))
        return {"ok": False, "motif": genre, "message": str(e)}

    def _liaison_ok(self, imp: dict) -> dict:
        if self._liaison.pop(imp["id"], None):
            self.journal.ecrire("liaison_retablie", imp)
        return {"ok": True}

    def etat(self, iid: str, frais: bool = False) -> dict:
        etat = self._etat()
        self._menage(etat)
        try:
            imp = reg.trouver(etat, iid)
        except LookupError:
            raise Refuse(404, "imprimante inconnue")
        base = {"id": iid, "nom": imp.get("nom"), "modele": imp.get("modele"),
                "connexion_active": bool(imp.get("connexion_active")), "envoi_en_cours": self._en_cours.get(iid)}
        if not imp.get("connexion_active"):
            return {**base, "disponibilite": "inconnu", "phrase": "Connexion non activée", "liaison": None,
                    "message": "Aucune communication avec cette imprimante tant que tu n'actives pas sa connexion."}
        try:
            pilote = self._pilote(imp)
            e = pilote.etat(frais=frais)
        except (ErreurPilote, reseau.ReseauInterdit) as err:
            return {**base, "disponibilite": "inconnu", "phrase": "Injoignable", "liaison": self._liaison_ko(imp, err)}
        out = {**base, **e, "liaison": self._liaison_ok(imp)}
        for f in list(self.apres_etat):                # jamais bloquant : le suivi ne gene pas la lecture de l'etat
            try:
                f(imp, out, pilote)
            except Exception:
                pass
        return out

    def bobines(self, iid: str) -> dict:
        imp = self._imprimante(iid)
        self._menage()
        m = reg.modele(imp["modele"])
        base = {"id": iid, "connexion_active": bool(imp.get("connexion_active")),
                "changeur_declare": bool(imp.get("ams")), "changeur_modele": (m.get("changeur") or {}).get("nom")}
        if not imp.get("connexion_active"):
            return {**base, "changeur": None, "externe": None, "liaison": None,
                    "message": "Connexion non activée : les bobines chargées ne sont pas lues."}
        try:
            b = self._pilote(imp).bobines()
        except (ErreurPilote, reseau.ReseauInterdit) as err:
            return {**base, "changeur": None, "externe": None, "liaison": self._liaison_ko(imp, err)}
        return {**base, **b, "liaison": self._liaison_ok(imp)}

    # ------------------------------------------------------------ fichier a imprimer
    def chemin_fichier(self, job: str, fichier: str) -> Path:
        """Un fichier produit par l'application : sortie/jobs/<job>/<fichier>, rien d'autre (pas de traversee)."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(job or "")):
            raise Refuse(400, "travail invalide")
        if not re.fullmatch(r"[^/\\:*?\"<>|\x00-\x1f]{1,160}", str(fichier or "")) or ".." in fichier:
            raise Refuse(400, "nom de fichier invalide")
        racine = self.jobs_dir.resolve()
        rest = getattr(self, "restaurer_job", None)          # job archive par D-Kompressor : decompresse a la volee
        if rest is not None and not (racine / job).exists():
            rest(job)
        f = (racine / job / fichier).resolve()
        if racine not in f.parents or not f.is_file():
            raise Refuse(404, "fichier introuvable")
        return f

    # ------------------------------------------------------------ options et correspondance des filaments
    def _options(self, imp: dict, m: dict, resume: dict, bobines: dict, options: dict, calibrer: bool = True):
        """-> (options effectives, problemes, avertissements, correspondance detaillee pour l'affichage)."""
        pb, av = [], []
        permises = OPTIONS["commun"] + OPTIONS[m["pilote"]]
        inconnues = [k for k in options if k not in permises]
        if inconnues:
            raise Refuse(400, f"option(s) inconnue(s) pour {m['nom']} : {inconnues} ; acceptées : {list(permises)}")
        eff: dict = {}
        detail: list = []
        if m["pilote"] == "creality_k2":
            if not isinstance(options.get("auto_test", calibrer), bool):
                raise Refuse(400, "option auto_test : vrai ou faux attendu")
            eff["auto_test"] = options.get("auto_test", calibrer)
            return eff, pb, av, detail
        # ---- Bambu
        plateau_type = options.get("plateau_type") or imp.get("plateau") or "auto"
        if plateau_type not in m["plateaux"]:
            raise Refuse(400, f"plateau inconnu : {plateau_type!r} ; connus : {sorted(m['plateaux'])}")
        eff.update({"plateau": int(resume.get("plateau") or 1), "plateau_type": plateau_type,
                    "url_fichier": imp.get("url_fichier") or "sdcard"})
        for k, defaut in (("timelapse", False), ("nivellement", calibrer), ("calibrage_debit", True),
                          ("compensation_vibrations", True), ("inspection_couche", False)):
            if not isinstance(options.get(k, defaut), bool):
                raise Refuse(400, f"option {k} : vrai ou faux attendu")
            eff[k] = options.get(k, defaut)
        projet = resume.get("filaments_projet") or []
        utilises = list(resume.get("filaments_utilises") or [])
        if not projet:
            return eff, pb, av, detail                  # fichier deja refuse par le controle
        changeur = (bobines or {}).get("changeur") if imp.get("ams") else None
        emplacements = {e["index"]: e for e in (changeur or {}).get("emplacements", [])}
        voulue = options.get("correspondance")
        if voulue is not None:
            if not isinstance(voulue, list) or len(voulue) != len(projet):
                raise Refuse(400, f"correspondance : une entrée par filament du projet attendue ({len(projet)})")
            corr = []
            for i, c in enumerate(voulue):
                if i not in utilises:
                    corr.append(None)
                elif c == "externe" or (isinstance(c, int) and not isinstance(c, bool) and 0 <= c < 16):
                    corr.append(c)
                else:
                    raise Refuse(400, f"correspondance du filament {i + 1} invalide : {c!r} "
                                      "(numéro d'emplacement à partir de 0, ou « externe »)")
        else:
            corr = [None] * len(projet)
            from atelier.impression import changement_couleur as CC
            decl_ok = imp.get("ams") and any(b.get("imprimante") == imp.get("id") and str(b.get("emplacement") or "").isdigit()
                                             for b in self._etat().get("bobines", []) or [] if isinstance(b, dict))
            if decl_ok:                                  # declaration de l'appli (Bobines dans l'AMS) : prioritaire
                corr, pbd, _ = CC.correspondance_declaree(self._etat(), imp["id"], projet, utilises)
                pris_d = {c for c in corr if c is not None}
                for k, i in enumerate([i for i in utilises if corr[i] is None]):
                    f = projet[i] if i < len(projet) else {}
                    vus = [e for e in emplacements.values() if e.get("present") and e["index"] not in pris_d
                           and _matiere(e.get("matiere")) == _matiere(f.get("type"))
                           and CC.distance(e.get("couleur"), f.get("couleur")) <= CC.TOLERANCE_COULEUR]
                    if vus:                                  # l'imprimante la voit : on la prend, la declaration est a revoir
                        e = min(vus, key=lambda e: CC.distance(e.get("couleur"), f.get("couleur")))
                        corr[i] = e["index"]
                        pris_d.add(e["index"])
                        av.append(f"Couleur {f.get('couleur')} : pas dans la déclaration « Bobines dans l'AMS », mais "
                                  f"l'imprimante la voit en AMS {e['index'] + 1} : mets la déclaration à jour.")
                        pbd = [x for x in pbd if f"filament {i + 1})" not in x]
                pb += pbd
                for i, c in enumerate(corr):
                    e = emplacements.get(c) if c is not None else None
                    f = projet[i] if i < len(projet) else {}
                    if e and e.get("present") and e.get("couleur") and CC.distance(e["couleur"], f.get("couleur")) > CC.TOLERANCE_COULEUR:
                        av.append(f"AMS {c + 1} : l'imprimante y voit {e['couleur']}, l'appli y a déclaré {f.get('couleur')} : "
                                  "vérifie la bobine")
            elif changeur:
                pris: set = set()
                for i in utilises:
                    f = projet[i] if i < len(projet) else {}
                    candidats = [e for e in emplacements.values() if e["present"] and e["index"] not in pris
                                 and _matiere(e["matiere"]) == _matiere(f.get("type"))]
                    if not candidats:
                        pb.append(f"aucune bobine {f.get('type') or '?'} libre dans le changeur pour le filament {i + 1}")
                        continue
                    choix = min(candidats, key=lambda e: _ecart_couleur(e["couleur"], f.get("couleur")))
                    pris.add(choix["index"])
                    corr[i] = choix["index"]
            elif len(utilises) == 1:
                corr[utilises[0]] = "externe"
            else:
                pb.append(f"le fichier utilise {len(utilises)} filaments : il faut le changeur "
                          f"({(m.get('changeur') or {}).get('nom', 'AMS')}), déclaré et détecté sur cette imprimante")
        if any(c == "externe" for c in corr) and any(isinstance(c, int) for c in corr):
            pb.append("bobine externe et changeur dans la même impression : non géré")
        exclues = (m.get("changeur") or {}).get("matieres_exclues", {})
        for i in utilises:
            f = projet[i] if i < len(projet) else {}
            c = corr[i] if i < len(corr) else None
            ligne = {"filament": i + 1, "type": f.get("type"), "couleur": f.get("couleur"),
                     "grammes": f.get("grammes"), "vers": c, "bobine": None}
            if c is None:
                if not pb:
                    pb.append(f"filament {i + 1} sans bobine attribuée")
            elif c == "externe":
                ext = (bobines or {}).get("externe") or {}
                ligne["bobine"] = {"nom": "bobine externe", "matiere": ext.get("matiere"), "couleur": ext.get("couleur")}
                if ext.get("matiere") and f.get("type") and _matiere(ext["matiere"]) != _matiere(f["type"]):
                    pb.append(f"filament {i + 1} : le fichier attend du {f['type']}, la bobine externe est déclarée "
                              f"en {ext['matiere']}")
                else:
                    av.append("Bobine externe : l'imprimante ne sait pas toujours ce qui y est chargé, vérifie-la.")
            else:
                e = emplacements.get(c)
                if not imp.get("ams"):
                    pb.append("correspondance vers le changeur, mais aucun changeur n'est déclaré sur cette imprimante")
                elif not changeur:
                    pb.append("le changeur n'est pas détecté par l'imprimante")
                elif not e or not e["present"]:
                    pb.append(f"filament {i + 1} : l'emplacement {c + 1} du changeur est vide "
                              "(l'imprimante se mettrait en pause au lieu de démarrer)")
                else:
                    ligne["bobine"] = {"nom": e.get("nom") or f"emplacement {e['numero']}", "matiere": e.get("matiere"),
                                       "couleur": e.get("couleur"), "numero": e["numero"],
                                       "restant_pct": e.get("restant_pct")}
                    if not e.get("matiere"):
                        av.append(f"Emplacement {e['numero']} : matière inconnue de l'imprimante, vérifie la bobine.")
                    elif f.get("type") and _matiere(e["matiere"]) != _matiere(f["type"]):
                        pb.append(f"filament {i + 1} : le fichier attend du {f['type']}, l'emplacement {e['numero']} "
                                  f"contient du {e['matiere']}")
                    if _matiere(f.get("type")) in exclues:
                        av.append(f"{f['type']} dans le changeur : {exclues[_matiere(f['type'])]}. Seul le « TPU for "
                                  "AMS » est prévu, et des refus par la machine sont rapportés.")
            detail.append(ligne)
        eff["correspondance"] = corr
        return eff, pb, sorted(set(av)), detail

    # ------------------------------------------------------------ calibration du plateau « au mieux »
    @staticmethod
    def _texte_gcode(chemin: Path) -> str:
        if str(chemin).endswith(".3mf"):
            import zipfile
            with zipfile.ZipFile(chemin) as z:
                n = [x for x in z.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", x)]
                return z.read(n[0]).decode("utf8", "replace") if n else ""
        return Path(chemin).read_text(encoding="utf8", errors="replace")

    def _changements(self, imp: dict, m: dict, chemin: Path, detail: list) -> dict:
        """Recapitulatif « changement de couleur » : cycle auto (AMS) ou manuel, et la liste des changements."""
        from atelier.impression import changement_couleur as CC
        cyc = CC.cycle(imp, m)
        try:
            texte = self._texte_gcode(chemin)
        except Exception:
            texte = ""
        couleurs = {int(x["filament"]) - 1: x.get("couleur") for x in detail or [] if x.get("couleur")}
        r = CC.resume_fichier(texte, couleurs)
        lignes = [f"couche {c['couche']} (z {c['z_mm']:.2f} mm) : {c['de']} → {c['vers']} (à la main)" for c in r["manuels"]]
        lignes += [f"z {t['z_mm']:.2f} mm : filament {t['de']} → filament {t['vers']} (AMS, automatique)" for t in r["outils"]]
        corr = [f"couleur {x.get('couleur') or '?'} → AMS {x['vers'] + 1}" for x in detail or []
                if isinstance(x.get("vers"), int)]
        return {**cyc, "manuels": r["manuels"], "outils": r["outils"], "purge_g": r["purge_g"], "lignes": lignes,
                "correspondance": corr, "nombre": len(r["manuels"]) + len(r["outils"])}

    def changements_en_cours(self, iid: str, couche: int | None = None) -> dict:
        """Pendant une pause : quel changement de couleur est attendu (dernier fichier lance sur cette imprimante)."""
        from atelier.impression import changement_couleur as CC
        imp = self._imprimante(iid)
        lances = [e for e in self.journal.lire(200, iid) if e.get("genre") == "lancement"]   # le plus recent d'abord
        if not lances:
            return {"changements": [], "actuel": None}
        der = lances[0]
        try:
            texte = self._texte_gcode(self.chemin_fichier(der.get("job"), der.get("fichier")))
        except Exception:
            return {"changements": [], "actuel": None}
        ch = CC.lire_changements(texte)
        return {"imprimante": imp["id"], "fichier": der.get("fichier"), "changements": ch, "actuel": CC.actuel(ch, couche)}

    def _calibration(self, imp: dict, m: dict, chemin: Path, resume: dict, options: dict) -> dict:
        """Decision par machine (calibration.py) + choix force par l'utilisateur dans le recapitulatif."""
        opt = CAL.option_de(m["pilote"])
        try:
            mes = CAL.mesures_fichier(chemin, resume or {}, m.get("volume_mm"))
            d = CAL.decider(self.journal, imp, self.data, mes)
        except Exception as ex:                       # jamais bloquant : en cas de doute, on calibre
            mes, d = {}, {"calibrer": True, "raisons": [f"décision impossible ({type(ex).__name__})"],
                          "raison": "Calibration par prudence (décision impossible)", "compte": None,
                          "derniere": None, "depuis": None}
        forcee = opt is not None and isinstance(options.get(opt), bool)
        out = {**d, "option": opt, "conseil": d["calibrer"], "forcee": forcee, "mesures": mes}
        if forcee:
            out["calibrer"] = options[opt]
            out["raison"] = (("Calibration demandée" if options[opt] else "Calibration refusée")
                             + " par l'utilisateur (conseil : " + ("calibrer" if d["calibrer"] else "ne pas calibrer")
                             + ")")
        return out

    def _entretien(self, imp: dict, m: dict):
        try:
            from atelier.impression import entretien
            return entretien.rappels(self.journal, imp, m["pilote"])
        except Exception:
            return None

    @staticmethod
    def _cal_journal(cal: dict) -> dict:
        return {k: cal.get(k) for k in ("calibrer", "conseil", "forcee", "raisons", "compte", "depuis")}

    # ------------------------------------------------------------ lancement en deux temps
    def _oublier_jetons(self, iid: str | None = None):
        with self._verrou:
            maintenant = time.time()
            for j in [j for j, v in self._jetons.items() if v["expire"] < maintenant or v["imprimante"] == iid]:
                self._jetons.pop(j, None)

    def preparer(self, iid: str, job: str, fichier: str, options: dict | None = None) -> dict:
        """Premier temps : controle tout, n'ecrit RIEN sur l'imprimante. Rend un recapitulatif et, s'il n'y a aucun
        probleme, un jeton de confirmation a usage unique valable DUREE_JETON_S secondes."""
        options = dict(options or {})
        etat = self._etat()
        self._menage(etat)
        try:
            imp = reg.trouver(etat, iid)
        except LookupError:
            raise Refuse(404, "imprimante inconnue")
        m = reg.modele(imp["modele"])
        if not imp.get("connexion_active"):
            self.journal.ecrire("preparation_refusee", imp, motif="connexion_inactive", fichier=str(fichier))
            raise Refuse(409, f"{imp['nom']} : connexion non activée. Active-la d'abord dans sa fiche ; rien n'a été "
                              "envoyé.")
        chemin = self.chemin_fichier(job, fichier)
        plateau = options.get("plateau", 1)
        if not isinstance(plateau, int) or isinstance(plateau, bool) or not 1 <= plateau <= 64:
            raise Refuse(400, "plateau : entier attendu")
        # ejection automatique (serie) : jamais par defaut, eligibilite calculee depuis la geometrie du G-code
        from atelier.impression import ejection as EJ
        voulu_ej = options.pop("ejection", False)
        if not isinstance(voulu_ej, bool):
            raise Refuse(400, "option ejection : vrai ou faux attendu")
        ej = EJ.evaluer(chemin, m["volume_mm"], plateau)
        ej.update({"active": False, "consigne": EJ.MACHINES[m["pilote"]]["consigne"], "avertissement": EJ.AVERTISSEMENT,
                   "incertitude": "Sens « avant = Y 0 » et attente du refroidissement jamais vérifiés sur la machine réelle."})
        pb_ej = []
        if voulu_ej:
            if not ej["eligible"]:
                pb_ej.append("éjection automatique impossible : " + ej["raison"] + " (décoche l’option)")
            else:
                try:
                    chemin, _ = EJ.ecrire_copie(chemin, m["volume_mm"], m["pilote"], plateau)
                    ej["active"] = True
                    ej["fichier"] = chemin.name
                except Exception as ex:
                    pb_ej.append(f"éjection : copie du G-code impossible ({ex})")
        ctrl = controle.controler(chemin, imp["modele"], plateau)
        problemes = list(ctrl["problemes"]) + pb_ej
        avertissements = list(ctrl["avertissements"])
        if ej["active"]:
            avertissements += [ej["consigne"], EJ.AVERTISSEMENT]
        e = self.etat(iid, frais=True)
        if not (e.get("liaison") or {}).get("ok"):
            problemes.append("imprimante injoignable : " + ((e.get("liaison") or {}).get("message") or "état inconnu"))
        elif e["disponibilite"] != LIBRE:
            problemes.append(f"imprimante non disponible : {e.get('phrase')} (lancement refusé tant qu'elle n'est pas "
                             "libre et sans erreur)")
        if (e.get("liaison") or {}).get("ok"):
            if e.get("modele_conforme") is False:
                problemes.append(f"la machine à l'adresse {imp['adresse']} s'annonce « {e.get('modele_annonce')} », "
                                 f"pas {m['nom']} : lancement refusé")
            elif e.get("modele_conforme") is None:
                if m["pilote"] == "creality_k2":      # protocole sans authentification : le modele doit etre prouve
                    problemes.append(f"la machine n'annonce pas son modèle : impossible de vérifier que c'est une {m['nom']}")
                else:
                    avertissements.append("L'imprimante n'a pas annoncé son modèle : il n'a pas pu être vérifié.")
            if e.get("filament_detecte") is False:
                problemes.append("filament non détecté par l'imprimante")
            if (e.get("autorisation") or {}).get("signature_exigee"):
                avertissements.append(e["autorisation"].get("message") or "Commande signée exigée par l'imprimante.")
        b = self.bobines(iid) if (e.get("liaison") or {}).get("ok") else {}
        cal = self._calibration(imp, m, chemin, ctrl["resume"], options)
        eff, pb, av, detail = self._options(imp, m, ctrl["resume"], b, {k: v for k, v in options.items()},
                                            calibrer=cal["calibrer"])
        problemes += pb
        avertissements += av
        eff["ejection"] = ej["active"]
        for f in list(self.controles_preparation):     # ex. le poids restant des bobines : avertit, ne bloque pas
            try:
                avertissements += [str(x) for x in (f(imp, job, chemin.name, detail, ctrl["resume"]) or [])]
            except Exception:
                pass
        suffixe = ".gcode.3mf" if m["fichier"]["format"] == "gcode_3mf" else ".gcode"
        libelle = str(options.get("nom") or chemin.name)
        base = nom_distant(libelle, "")[:40].rstrip("._-") or "impression"
        distant = f"{base}_{(ctrl['sha256'] or '0' * 6)[:6]}{suffixe}"
        recap = {
            "ok": not problemes, "imprimante": reg.publique(imp),
            "fichier": {"job": job, "nom": chemin.name, "type": ctrl["type"], "taille": ctrl["taille"],
                        "sha256": ctrl["sha256"], "nom_sur_imprimante": distant},
            "controle": ctrl["resume"], "calibration": cal, "entretien": self._entretien(imp, m), "etat": e, "bobines": b, "correspondance": detail, "options": eff, "ejection": ej,
            "problemes": problemes, "avertissements": avertissements, "incertitudes": m.get("incertitudes", []),
            "a_confirmer": A_CONFIRMER, "jeton": None, "expire_dans_s": None,
        }
        recap["changement_couleur"] = self._changements(imp, m, chemin, detail)
        recap["pilote"], recap["plateaux"] = m.get("pilote"), m.get("plateaux") or {}   # options machine (2 ecrans)
        if m["pilote"] == "bambu":
            # sans mode developpeur l'imprimante refuse nos commandes : Bambu Connect (logiciel officiel) peut alors
            # recevoir le fichier. Lien documente par le wiki Bambu, jamais essaye ici.
            recap["repli"] = {"bambu_connect": "bambu-connect://import-file?path=" + quote(str(chemin), safe="")
                              + "&name=" + quote(chemin.name, safe="") + "&version=1.0.0",
                              "note": "À ouvrir seulement si l'imprimante refuse le lancement (mode développeur coupé). "
                                      "Lien jamais essayé ; Bambu Connect doit être installé."}
        if problemes:
            self.journal.ecrire("preparation_refusee", imp, fichier=chemin.name, problemes=problemes,
                                calibration=self._cal_journal(cal))
            return recap
        jeton = _secrets.token_urlsafe(24)
        with self._verrou:
            self._oublier_jetons(iid)                 # un seul jeton en attente par imprimante
            self._jetons[jeton] = {"imprimante": iid, "revision": imp.get("revision"), "calibration": cal, "chemin": str(chemin),
                                   "sha256": ctrl["sha256"], "taille": ctrl["taille"], "options": eff,
                                   "distant": distant, "expire": time.time() + DUREE_JETON_S, "job": job,
                                   "fichier": chemin.name, "resume": ctrl["resume"]}
        recap.update({"jeton": jeton, "expire_dans_s": int(DUREE_JETON_S)})
        self.journal.ecrire("preparation", imp, fichier=chemin.name, sha256=ctrl["sha256"][:12], options=eff,
                            avertissements=avertissements, calibration=self._cal_journal(cal))
        return recap

    def lancer(self, jeton: str, plateau_vide: bool = False) -> dict:
        """Second temps : exige le jeton de `preparer()` et l'affirmation « plateau vide ». Refait les controles, puis
        televerse et lance dans un fil dedie ; rend l'identifiant de l'envoi a suivre."""
        if plateau_vide is not True:
            raise Refuse(400, "confirme d'abord que le plateau est vide (plateau_vide) ; rien n'a été envoyé")
        with self._verrou:
            v = self._jetons.pop(str(jeton or ""), None)        # usage unique : retire avant tout le reste
        if not v or v["expire"] < time.time():
            self.journal.ecrire("lancement_refuse", None, motif="jeton" if not v else "jeton_expire",
                                id_imprimante=(v or {}).get("imprimante"))
            raise Refuse(403, "jeton de confirmation inconnu, déjà utilisé ou expiré : refais « Préparer ». Rien n'a "
                              "été envoyé.")
        iid = v["imprimante"]
        try:
            imp = reg.trouver(self._etat(), iid)
        except LookupError:
            raise Refuse(404, "imprimante inconnue")

        def refus(statut, motif, message):
            self.journal.ecrire("lancement_refuse", imp, motif=motif, fichier=v["fichier"], message=message)
            return Refuse(statut, message + " Rien n'a été envoyé.")

        if not imp.get("connexion_active"):
            raise refus(409, "connexion_inactive", f"{imp['nom']} : connexion non activée.")
        if imp.get("revision") != v["revision"]:
            raise refus(409, "imprimante_modifiee", "La fiche de l'imprimante a changé depuis la préparation.")
        chemin = Path(v["chemin"])
        if not chemin.is_file() or chemin.stat().st_size != v["taille"] or controle.empreinte_fichier(chemin) != v["sha256"]:
            raise refus(409, "fichier_modifie", "Le fichier a changé depuis la préparation.")
        ctrl = controle.controler(chemin, imp["modele"], int(v["options"].get("plateau", 1)))
        if not ctrl["ok"]:
            raise refus(409, "controle", "Le fichier ne passe plus le contrôle : " + " ; ".join(ctrl["problemes"]))
        with self._verrou:
            if iid in self._en_cours:
                raise refus(409, "envoi_en_cours", "Un envoi est déjà en cours vers cette imprimante.")
            eid = uuid.uuid4().hex[:10]
            self._en_cours[iid] = eid
            self._envois[eid] = {"id": eid, "imprimante": iid, "nom": imp["nom"], "fichier": v["fichier"],
                                 "nom_sur_imprimante": v["distant"], "etape": "controle", "progres": 0.0,
                                 "debut": time.time(), "fin": None, "resultat": None, "erreur": None}
            for vieux in sorted(self._envois, key=lambda k: self._envois[k]["debut"])[:-30]:
                self._envois.pop(vieux, None)
        try:
            e = self.etat(iid, frais=True)
            if not (e.get("liaison") or {}).get("ok") or e["disponibilite"] != LIBRE:
                raise refus(409, "non_disponible", f"Imprimante non disponible : {e.get('phrase')}.")
            pilote = self._pilote(imp)
        except BaseException:
            self._finir(eid, iid, erreur="refusé avant l'envoi")
            raise
        threading.Thread(target=self._envoyer, args=(eid, imp, pilote, chemin, v), name=f"envoi-{eid}",
                         daemon=True).start()
        return {"envoi": eid, "imprimante": iid, "nom_sur_imprimante": v["distant"]}

    def _finir(self, eid: str, iid: str, resultat=None, erreur=None):
        with self._verrou:
            env = self._envois.get(eid)
            if env:
                env.update({"etape": "erreur" if erreur else "termine", "fin": time.time(), "resultat": resultat,
                            "erreur": erreur, "progres": env["progres"] if erreur else 1.0})
            if self._en_cours.get(iid) == eid:
                self._en_cours.pop(iid, None)

    def _envoyer(self, eid: str, imp: dict, pilote, chemin: Path, v: dict):
        iid, env = imp["id"], self._envois[eid]
        try:
            env["etape"] = "televersement"
            t = pilote.televerser(chemin, v["distant"], sur_progres=lambda f: env.__setitem__("progres", 0.9 * f))
            self.journal.ecrire("televersement", imp, fichier=v["fichier"], nom_sur_imprimante=t["nom"],
                                octets=t["octets"], duree_s=t["duree_s"])
            env["etape"] = "verification"
            e = pilote.etat(frais=True)                        # l'imprimante a pu etre lancee a la main entre-temps
            if e["disponibilite"] != LIBRE:
                raise ErreurPilote(f"l'imprimante n'est plus libre ({e.get('phrase')}) : fichier déposé, impression "
                                   "NON lancée")
            env["etape"] = "lancement"
            r = pilote.lancer(t["nom"], v["options"])
            self.journal.ecrire("lancement", imp, fichier=v["fichier"], job=v.get("job"), nom_sur_imprimante=t["nom"],
                                sha256=v["sha256"][:12], options=v["options"], accepte=r.get("accepte"),
                                calibration=bool(v["options"].get("auto_test") or v["options"].get("nivellement")),
                                calibration_raison=(v.get("calibration") or {}).get("raison"),
                                revision=imp.get("revision"),
                                demarre=r.get("demarre"), commande=r.get("commande"))
            for f in list(self.apres_lancement):         # jamais bloquant : la collecte ne gene pas l'envoi
                try:
                    f(imp, v.get("job"), v["fichier"], r)
                except Exception:
                    pass
            self._finir(eid, iid, resultat={"televersement": t, "lancement": r})
        except (ErreurPilote, reseau.ReseauInterdit) as e:
            self.journal.ecrire("lancement_echec", imp, fichier=v["fichier"], etape=env["etape"], message=str(e))
            self._finir(eid, iid, erreur=str(e))
        except Exception as e:                                  # jamais d'envoi qui reste « en cours » pour toujours
            self.journal.ecrire("lancement_echec", imp, fichier=v["fichier"], etape=env["etape"],
                                message=f"{type(e).__name__}: {e}")
            self._finir(eid, iid, erreur=f"erreur interne ({type(e).__name__}: {e})")

    def envoi(self, eid: str) -> dict:
        with self._verrou:
            env = self._envois.get(eid)
            if not env:
                raise Refuse(404, "envoi inconnu")
            return dict(env)

    # ------------------------------------------------------------ commandes sur une impression en cours
    def commande(self, iid: str, action: str, confirme: bool = False) -> dict:
        """annuler | pause | reprendre : toujours un geste de l'utilisateur, confirme dans l'interface."""
        if action not in ("annuler", "pause", "reprendre"):
            raise Refuse(400, "action inconnue")
        imp = self._imprimante(iid)
        if confirme is not True:
            raise Refuse(400, "confirmation manquante (confirme) ; rien n'a été envoyé")
        if not imp.get("connexion_active"):
            self.journal.ecrire(action + "_refuse", imp, motif="connexion_inactive")
            raise Refuse(409, f"{imp['nom']} : connexion non activée ; rien n'a été envoyé")
        try:
            r = getattr(self._pilote(imp), action)()
        except (ErreurPilote, reseau.ReseauInterdit) as e:
            self.journal.ecrire(action + "_echec", imp, message=str(e))
            raise Refuse(502, str(e))
        self.journal.ecrire({"annuler": "annulation", "pause": "pause", "reprendre": "reprise"}[action], imp,
                            accepte=r.get("accepte"))
        return r
