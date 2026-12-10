"""SUIVI D'UNE IMPRESSION LANCEE depuis l'application : de son lancement a sa fin, puis la photo de fin.

Regle de l'onglet Impression respectee : AUCUNE minuterie, aucun ordonnanceur. Le suivi n'avance que lorsque l'etat
d'une imprimante est lu a la demande (Service.etat -> crochet apres_etat) : onglet ouvert, verification avant
lancement... Une impression dont personne ne regarde la fin est constatee a la lecture suivante.

    lancement (Service.apres_lancement)   -> une fiche « en_cours » avec les grammes prevus par bobine
    etat lu : occupee                     -> progression retenue ; PHASE (impression / pause / calibration) chronometree
                                             a chaque lecture : passage en pause -> reprise = temps d'ATTENTE humaine
                                             (pastille NFC, changement de fil), separe du temps machine
    etat lu : libre / erreur apres occupee -> « terminee » (100 %) ou « arretee » (progression atteinte) :
                                             decompte des grammes (bobines.py, par le rappel `deduire`) puis, dans un fil
                                             unique et ponctuel, UNE image de la camera (pilote.photo(), lecture seule)
                                             rangee dans <DATA>/photos_fin/<id>.jpg et rattachee au retour qualite.

Fichier : <DATA>/impression_suivi.json (local au poste, comme le journal d'impression)."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

GARDER = 300


class Suivi:
    def __init__(self, data: Path, deduire=None, attacher=None):
        self.data = Path(data)
        self.fichier = self.data / "impression_suivi.json"
        self.photos = self.data / "photos_fin"
        self.deduire = deduire              # f(fiche, facteur) -> deductions faites (liste)
        self.attacher = attacher            # f(fiche) : rattache la photo au retour qualite (collecte)
        self._verrou = threading.RLock()
        self._prevus: dict = {}             # (imprimante, job, fichier) -> besoins calcules a la preparation
        self._pauses_prevues: dict = {}     # (imprimante, job, fichier) -> pauses programmees lues dans le fichier
        self.fils: list = []                # fils de photo lances (les tests les attendent)

    # ------------------------------------------------------------ stockage
    def _lire(self) -> dict:
        try:
            d = json.loads(self.fichier.read_text(encoding="utf8"))
            if isinstance(d, dict):
                d.setdefault("en_cours", {})
                d.setdefault("fini", [])
                return d
        except (OSError, ValueError):
            pass
        return {"en_cours": {}, "fini": []}

    def _ecrire(self, d: dict):
        d["fini"] = d["fini"][-GARDER:]
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.fichier.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf8")
        tmp.replace(self.fichier)

    # ------------------------------------------------------------ cycle
    def prevoir(self, iid: str, job: str, fichier: str, besoins: list, pauses: int | None = None):
        with self._verrou:
            self._prevus[(iid, job, fichier)] = besoins
            if pauses is not None:
                self._pauses_prevues[(iid, job, fichier)] = int(pauses)

    def lancement(self, imp: dict, job: str | None, fichier: str, besoins: list | None = None) -> dict:
        with self._verrou:
            b = self._prevus.pop((imp.get("id"), job, fichier), None)
            pp = self._pauses_prevues.pop((imp.get("id"), job, fichier), None)
            fiche = {"id": uuid.uuid4().hex[:12], "imprimante": imp.get("id"), "imprimante_nom": imp.get("nom"),
                     "modele": imp.get("modele"), "job": job, "fichier": fichier, "debut": time.time(),
                     "besoins": besoins if besoins is not None else (b or []), "statut": "en_cours", "vu_occupee": False,
                     "progression": None, "fin": None, "deduction": [], "photo": None, "photo_erreur": None,
                     "pauses_prevues": pp, "phase": None, "phase_debut": None, "pause_s": 0.0, "calib_s": 0.0,
                     "pauses_vues": 0}
            d = self._lire()
            ancienne = d["en_cours"].pop(imp.get("id"), None)
            if ancienne:                                   # relancee sans que la fin ait ete vue : on la classe telle quelle
                ancienne.update(statut="inconnue", fin=time.time())
                d["fini"].append(ancienne)
            d["en_cours"][imp.get("id")] = fiche
            self._ecrire(d)
            return fiche

    @staticmethod
    def _issue(e: dict) -> str | None:
        brut = str(e.get("etat_brut") or "").upper()
        phrase = str(e.get("phrase") or "").lower()
        if e.get("disponibilite") == "erreur" or brut == "FAILED" or "arrêtée" in phrase:
            return "arretee"
        if brut == "FINISH" or "terminée" in phrase:
            return "terminee"
        return None

    @staticmethod
    def _phase(e: dict) -> str:
        txt = f"{e.get('phrase') or ''} {e.get('etat_brut') or ''} {e.get('etape') or ''}".lower()
        if "pause" in txt:
            return "pause"
        if "auto-test" in txt or "nivellement" in txt or "calibr" in txt:
            return "calibration"
        return "impression"

    @staticmethod
    def _chrono(f: dict, phase: str | None, t: float) -> bool:
        """Ferme la phase en cours (son temps va a pause_s / calib_s) et ouvre `phase`. Le temps entre deux lectures est
        compte a la phase lue en premier : precision = intervalle des lectures (5 s onglet ouvert)."""
        if f.get("phase") == phase:
            return False
        if f.get("phase") and f.get("phase_debut"):
            dt = max(0.0, t - float(f["phase_debut"]))
            if f["phase"] == "pause":
                f["pause_s"] = round(float(f.get("pause_s") or 0) + dt, 1)
            elif f["phase"] == "calibration":
                f["calib_s"] = round(float(f.get("calib_s") or 0) + dt, 1)
        if phase == "pause":
            f["pauses_vues"] = int(f.get("pauses_vues") or 0) + 1
        f["phase"], f["phase_debut"] = phase, (t if phase else None)
        return True

    def observer(self, imp: dict, e: dict, pilote=None) -> dict | None:
        """Appele a chaque lecture d'etat. Renvoie la fiche si l'impression vient de finir."""
        iid = imp.get("id")
        with self._verrou:
            d = self._lire()
            f = d["en_cours"].get(iid)
            if not f:
                return None
            dispo = e.get("disponibilite")
            if dispo == "occupee":
                p = e.get("progression_pct")
                change = "phase_debut" in f and self._chrono(f, self._phase(e), time.time())
                if not f["vu_occupee"] or (p is not None and p != f["progression"]) or change:
                    f["vu_occupee"], f["progression"] = True, p if p is not None else f["progression"]
                    self._ecrire(d)
                return None
            if dispo not in ("libre", "erreur"):
                return None
            issue = self._issue(e)
            if not f["vu_occupee"] and not (issue == "terminee" and time.time() - f["debut"] > 30):
                return None                               # pas encore demarree (etat libre lu juste apres le lancement)
            issue = issue or ("terminee" if (f["progression"] or 0) >= 99 else "arretee")
            facteur = 1.0 if issue == "terminee" else max(0.0, min(1.0, (f["progression"] or 0) / 100.0))
            if "phase_debut" in f:
                self._chrono(f, None, time.time())
            f.update(statut=issue, fin=time.time(), facteur=facteur,
                     grammes_fin=round(sum(float(x.get("grammes") or 0) for x in f.get("besoins") or []
                                           if isinstance(x, dict)) * facteur, 1) or None)
            d["en_cours"].pop(iid, None)
            d["fini"].append(f)
            self._ecrire(d)
        if self.deduire:
            try:
                self._maj(f["id"], deduction=self.deduire(f, facteur) or [])
            except Exception as ex:
                self._maj(f["id"], deduction_erreur=f"{type(ex).__name__}: {ex}")
        if pilote is not None:
            t = threading.Thread(target=self._photo, args=(f["id"], pilote), daemon=True, name="photo-fin")
            self.fils.append(t)
            t.start()
        return self.fiche(f["id"])

    def _photo(self, fid: str, pilote):
        try:
            img = pilote.photo()
            self.photos.mkdir(parents=True, exist_ok=True)
            (self.photos / f"{fid}.jpg").write_bytes(img)
            self._maj(fid, photo=f"{fid}.jpg", photo_le=time.time())
        except Exception as ex:                           # pas de camera, camera injoignable : dit tel quel
            self._maj(fid, photo_erreur=str(ex)[:300])
        if self.attacher:
            try:
                self.attacher(self.fiche(fid))
            except Exception:
                pass

    def _maj(self, fid: str, **champs):
        with self._verrou:
            d = self._lire()
            for f in d["fini"]:
                if f["id"] == fid:
                    f.update(champs)
                    self._ecrire(d)
                    return f
        return None

    # ------------------------------------------------------------ lecture
    def fiche(self, fid: str) -> dict | None:
        d = self._lire()
        return next((f for f in list(d["fini"]) + list(d["en_cours"].values()) if f["id"] == fid), None)

    def liste(self, n: int = 50) -> dict:
        d = self._lire()
        return {"en_cours": list(d["en_cours"].values()), "fini": d["fini"][-max(1, min(int(n), GARDER)):][::-1]}

    def chemin_photo(self, fid: str) -> Path | None:
        f = self.fiche(fid)
        if not f or not f.get("photo"):
            return None
        p = self.photos / f["photo"]
        return p if p.is_file() else None

    def photos_par_fichier(self) -> dict:
        """(job, fichier) -> id de la derniere fiche avec photo (vignette de la galerie)."""
        out = {}
        for f in self._lire()["fini"]:
            if f.get("photo"):
                out[(f.get("job"), f.get("fichier"))] = f["id"]
        return out
