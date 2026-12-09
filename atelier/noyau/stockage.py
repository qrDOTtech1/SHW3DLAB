"""D-KOMPRESSOR : gestion NATIVE du stockage de sortie/ (sans interface).

Au repos (aucun job, tranchage, generation ni impression en cours), les vieux jobs (sortie/jobs/<id>/ : elements,
plateaux, gcode) et les vieux caches de calcul (sortie/cache_projets/*.pkl) sont compresses dans une archive zip LZMA.
L'original n'est libere QU'APRES verification : chaque fichier est relu DEPUIS l'archive et son SHA-256 compare a celui
de l'original. Au moindre ecart, rien n'est supprime (l'archive incomplete est ecartee, l'original reste en place).

Si C: est presque plein, l'archive part sur E: (DEPOT_SECOURS) : c'est transparent, l'index garde le chemin.
Rouvrir un job archive le decompresse a la volee (restaurer_job), avec la meme verification SHA-256 avant de liberer
l'archive.

JAMAIS : data/ (projets, images, bases), .git-donnees, ni rien hors des dossiers cibles ci-dessous.
Journal tournant a taille limitee : sortie/_kompressor/journal.log (+ journal.1.log), cumul dans etat.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

AGE_JOURS = 14                     # un job / cache non touche depuis AGE_JOURS est archive
LIBRE_MIN_C = 15 * 1024 ** 3       # en dessous de 15 Go libres sur le disque de sortie/ ...
LIBRE_MIN_PCT = 0.08               # ... ou de 8 % : l'archive part sur E:
DEPOT_SECOURS = Path(os.environ.get("SHW_KOMPRESSOR_DEPOT") or r"E:\SHW-3DLAB-ARCHIVES")
JOURNAL_MAX = 512 * 1024           # taille max du journal avant rotation (un seul ancien gardé : journal.1.log)
GAIN_MIN = 0.03                    # si l'archive ne fait pas gagner au moins 3 %, on n'y touche pas
INTERDITS = ("projets", ".git-donnees", "images", "bases")    # garde-fou : noms de dossiers jamais traites

_verrou = threading.RLock()
_RE_JOB = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _sha(f: Path) -> str:
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _humain(n: float) -> str:
    for u in ("o", "Ko", "Mo", "Go", "To"):
        if abs(n) < 1024 or u == "To":
            return (f"{n:.0f} {u}" if u == "o" else f"{n:.1f} {u}").replace(".", ",")
        n /= 1024
    return str(n)


class Stockage:
    """sortie : dossier sortie/ de l'atelier. Tout le reste (jobs, caches, archives, journal) en derive."""

    def __init__(self, sortie: Path, age_jours: float = AGE_JOURS, depot_secours: Path | None = DEPOT_SECOURS):
        self.sortie = Path(sortie).resolve()
        self.jobs = self.sortie / "jobs"
        self.caches = self.sortie / "cache_projets"
        self.rep = self.sortie / "_kompressor"
        self.archives_locales = self.rep / "archives"
        self.age_s = age_jours * 86400
        self.depot_secours = Path(depot_secours) if depot_secours else None
        self.f_index = self.rep / "index.json"
        self.f_etat = self.rep / "etat.json"
        self.f_journal = self.rep / "journal.log"

    # ------------------------------------------------------------ fichiers d'etat
    def _lire(self, f: Path, defaut):
        try:
            return json.loads(f.read_text(encoding="utf8"))
        except Exception:
            return defaut

    def _ecrire(self, f: Path, d):
        self.rep.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f".{uuid.uuid4().hex[:6]}.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")
        tmp.replace(f)

    def index(self) -> dict:
        return self._lire(self.f_index, {})

    def etat(self) -> dict:
        e = self._lire(self.f_etat, {})
        e.setdefault("cumul_libere", 0)
        e.setdefault("passes", 0)
        e.setdefault("dernier", None)
        e.setdefault("seq", 0)
        return e

    def journal(self, ligne: str):
        """Journal tournant : au-dela de JOURNAL_MAX, journal.log devient journal.1.log (l'ancien .1 est remplace)."""
        self.rep.mkdir(parents=True, exist_ok=True)
        try:
            if self.f_journal.exists() and self.f_journal.stat().st_size > JOURNAL_MAX:
                self.f_journal.replace(self.rep / "journal.1.log")
        except OSError:
            pass
        with open(self.f_journal, "a", encoding="utf8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + ligne + "\n")

    # ------------------------------------------------------------ garde-fous
    def _autorise(self, p: Path) -> bool:
        """Seuls les enfants directs de sortie/jobs et sortie/cache_projets sont traites. Jamais data/, .git-donnees..."""
        try:
            p = p.resolve()
        except OSError:
            return False
        if p.parent not in (self.jobs.resolve(), self.caches.resolve()):
            return False
        if any(x.lower() in INTERDITS for x in p.parts[len(self.sortie.parts):]):
            return False
        return not p.is_symlink()

    def _fichiers(self, p: Path) -> list[Path]:
        if p.is_file():
            return [p]
        return sorted(f for f in p.rglob("*") if f.is_file() and not f.is_symlink())

    def _age(self, p: Path) -> float:
        fs = self._fichiers(p)
        recent = max([f.stat().st_mtime for f in fs] + [p.stat().st_mtime]) if fs else p.stat().st_mtime
        return time.time() - recent

    def _destination(self, besoin: int) -> Path:
        """Archives a cote de sortie/, sauf si ce disque est presque plein : alors E: (si present et plus spacieux)."""
        self.rep.mkdir(parents=True, exist_ok=True)
        du = shutil.disk_usage(self.sortie)
        plein = du.free < LIBRE_MIN_C or du.free < du.total * LIBRE_MIN_PCT
        if plein and self.depot_secours is not None:
            try:
                ancre = Path(self.depot_secours.anchor or self.depot_secours)
                if ancre.exists() and shutil.disk_usage(ancre).free > max(du.free, besoin * 3):
                    self.depot_secours.mkdir(parents=True, exist_ok=True)
                    return self.depot_secours
            except OSError:
                pass
        self.archives_locales.mkdir(parents=True, exist_ok=True)
        return self.archives_locales

    def candidats(self) -> list[tuple[str, Path]]:
        out = []
        idx = self.index()
        for genre, racine in (("job", self.jobs), ("cache", self.caches)):
            if not racine.is_dir():
                continue
            for p in sorted(racine.iterdir()):
                cle = f"{genre}:{p.name}"
                if cle in idx or p.name.startswith(".") or p.name.endswith(".tmp") or (genre == "job" and p.name.startswith("_")):
                    continue
                if genre == "job" and not p.is_dir():
                    continue
                if genre == "cache" and not (p.is_file() and p.suffix == ".pkl"):
                    continue
                out.append((genre, p))
        return out

    # ------------------------------------------------------------ archiver un element
    def archiver(self, genre: str, p: Path, occupe=lambda: False) -> dict:
        """Compresse p, verifie chaque fichier par SHA-256 relu depuis l'archive, puis seulement libere l'original."""
        r = {"cle": f"{genre}:{p.name}", "genre": genre, "nom": p.name, "statut": "ignore", "raison": ""}
        if not self._autorise(p):
            r["raison"] = "hors des dossiers autorises (garde-fou)"
            return r
        fs = self._fichiers(p)
        if not fs:
            r["raison"] = "vide"
            return r
        if self._age(p) < self.age_s:
            r["raison"] = f"utilise il y a moins de {self.age_s / 86400:g} j"
            return r
        base = p if p.is_dir() else p.parent
        manifeste = {}
        for f in fs:
            st = f.stat()
            manifeste[f.relative_to(base).as_posix()] = {"taille": st.st_size, "sha256": _sha(f), "mtime": st.st_mtime}
        avant = sum(v["taille"] for v in manifeste.values())
        dest_rep = self._destination(avant)
        arch = dest_rep / f"{genre}_{p.name}_{uuid.uuid4().hex[:6]}.zip"
        tmp = arch.with_suffix(".zip.tmp")
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_LZMA) as z:
                for rel in manifeste:
                    if occupe():
                        raise InterruptedError("l'atelier s'est remis au travail : archivage reporte")
                    z.write(base / rel, rel)
            # verification : relecture integrale DEPUIS l'archive
            with zipfile.ZipFile(tmp) as z:
                noms = set(z.namelist())
                if noms != set(manifeste):
                    raise ValueError("contenu de l'archive different de l'original")
                for rel, v in manifeste.items():
                    h = hashlib.sha256()
                    with z.open(rel) as fh:
                        for b in iter(lambda: fh.read(1 << 20), b""):
                            h.update(b)
                    if h.hexdigest() != v["sha256"]:
                        raise ValueError(f"SHA-256 different pour {rel}")
            apres = tmp.stat().st_size
            if apres > avant * (1 - GAIN_MIN):
                tmp.unlink()
                r["raison"] = f"deja compact ({_humain(avant)} -> {_humain(apres)}), laisse tel quel"
                return r
            # l'original a-t-il bouge pendant l'archivage ? alors on ne touche a rien
            for rel, v in manifeste.items():
                st = (base / rel).stat()
                if st.st_size != v["taille"] or st.st_mtime != v["mtime"]:
                    tmp.unlink()
                    r["raison"] = f"{rel} modifie pendant l'archivage, reporte"
                    return r
            if self._fichiers(p) != fs:
                tmp.unlink()
                r["raison"] = "nouveau fichier apparu pendant l'archivage, reporte"
                return r
            tmp.replace(arch)
            sha_arch = _sha(arch)
        except InterruptedError as e:
            tmp.unlink(missing_ok=True)
            r.update(statut="reporte", raison=str(e))
            return r
        except Exception as e:
            tmp.unlink(missing_ok=True)
            r.update(statut="erreur", raison=str(e),
                     marche_a_suivre="Rien n'a ete supprime. Verifier l'espace libre et les droits sur " + str(dest_rep))
            return r
        with _verrou:
            idx = self.index()
            idx[r["cle"]] = {"genre": genre, "nom": p.name, "archive": str(arch), "sha256_archive": sha_arch,
                             "manifeste": manifeste, "avant": avant, "apres": apres, "date": time.time(),
                             "dossier": p.is_dir()}
            self._ecrire(self.f_index, idx)
        # liberation : uniquement les fichiers verifies, puis les dossiers devenus vides
        for rel in manifeste:
            (base / rel).unlink()
        if p.is_dir():
            for d in sorted((x for x in p.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)):
                try:
                    d.rmdir()
                except OSError:
                    pass
            try:
                p.rmdir()
            except OSError:
                pass
        r.update(statut="archive", avant=avant, apres=apres, taux=round(1 - apres / avant, 3) if avant else 0,
                 emplacement=str(arch), sha="OK", fichiers=len(manifeste))
        return r

    # ------------------------------------------------------------ restaurer (a la volee)
    def restaurer(self, cle: str) -> bool:
        """Decompresse un element archive a sa place. Verifie chaque SHA-256 AVANT de liberer l'archive.
        Renvoie True si quelque chose a ete restaure."""
        with _verrou:
            idx = self.index()
            e = idx.get(cle)
            if not e:
                return False
            genre, nom = cle.split(":", 1)
            racine = self.jobs if genre == "job" else self.caches
            cible = racine / nom
            arch = Path(e["archive"])
            if not arch.exists():
                self.journal(f"ERREUR restauration {cle} : archive absente ({arch}). Marche a suivre : rebrancher le "
                             f"disque qui la contient (E: ?) puis rouvrir le job.")
                return False
            if _sha(arch) != e["sha256_archive"]:
                self.journal(f"ERREUR restauration {cle} : SHA-256 de l'archive different, archive gardee intacte. "
                             f"Marche a suivre : ne rien supprimer, copier {arch} et prevenir.")
                return False
            tmp = racine / f".restaure_{nom}_{uuid.uuid4().hex[:6]}"
            tmp.mkdir(parents=True)
            try:
                with zipfile.ZipFile(arch) as z:
                    for rel, v in e["manifeste"].items():
                        dst = (tmp / rel).resolve()
                        if tmp.resolve() not in dst.parents:
                            raise ValueError(f"chemin refuse dans l'archive : {rel}")
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(rel) as src, open(dst, "wb") as out:
                            shutil.copyfileobj(src, out, 1 << 20)
                        if _sha(dst) != v["sha256"]:
                            raise ValueError(f"SHA-256 different pour {rel}")
                        os.utime(dst, (v["mtime"], v["mtime"]))
                if e.get("dossier", True):
                    cible.mkdir(parents=True, exist_ok=True)
                    for rel in e["manifeste"]:
                        d = cible / rel
                        d.parent.mkdir(parents=True, exist_ok=True)
                        if not d.exists():
                            (tmp / rel).replace(d)
                else:
                    if not cible.exists():
                        (tmp / nom).replace(cible)
            except Exception as ex:
                self.journal(f"ERREUR restauration {cle} : {ex}. L'archive {arch} est gardee intacte.")
                shutil.rmtree(tmp, ignore_errors=True)
                return False
            shutil.rmtree(tmp, ignore_errors=True)
            # l'element est de nouveau "recent" : sa date d'acces repart de maintenant
            maint = time.time()
            for f in self._fichiers(cible):
                os.utime(f, (maint, maint))
            del idx[cle]
            self._ecrire(self.f_index, idx)
            arch.unlink()
            self.journal(f"RESTAURE {cle} depuis {arch} ({len(e['manifeste'])} fichiers, SHA OK)")
            return True

    def restaurer_job(self, jid: str) -> bool:
        if not _RE_JOB.fullmatch(jid or ""):
            return False
        return self.restaurer(f"job:{jid}")

    def restaurer_cache(self, fichier: Path) -> bool:
        return self.restaurer(f"cache:{Path(fichier).name}")

    # ------------------------------------------------------------ une passe complete
    def passe(self, occupe=lambda: False, max_elements: int = 10_000) -> dict:
        t0 = time.time()
        res = {"archives": [], "ignores": [], "erreurs": [], "reportes": []}
        for genre, p in self.candidats()[:max_elements]:
            if occupe():
                res["reportes"].append({"cle": f"{genre}:{p.name}", "raison": "atelier au travail"})
                break
            r = self.archiver(genre, p, occupe)
            {"archive": res["archives"], "erreur": res["erreurs"], "reporte": res["reportes"]}.get(
                r["statut"], res["ignores"]).append(r)
        avant = sum(r["avant"] for r in res["archives"])
        apres = sum(r["apres"] for r in res["archives"])
        libere = avant - apres
        with _verrou:
            et = self.etat()
            et["passes"] += 1
            et["cumul_libere"] += libere
            bilan = {"date": time.time(), "duree_s": round(time.time() - t0, 1),
                     "jobs": sum(1 for r in res["archives"] if r["genre"] == "job"),
                     "caches": sum(1 for r in res["archives"] if r["genre"] == "cache"),
                     "avant": avant, "apres": apres, "libere": libere,
                     "taux": round(libere / avant, 3) if avant else 0,
                     "ignores": len(res["ignores"]), "erreurs": len(res["erreurs"]), "cumul_libere": et["cumul_libere"]}
            if res["archives"]:
                et["seq"] += 1
                bilan["seq"] = et["seq"]
                bilan["message"] = self.message(bilan)
            et["dernier"] = bilan
            self._ecrire(self.f_etat, et)
        self._journaliser(res, bilan)
        res["bilan"] = bilan
        return res

    @staticmethod
    def message(b: dict) -> str:
        parts = []
        if b["jobs"]:
            parts.append(f"{b['jobs']} job{'s' if b['jobs'] > 1 else ''}")
        if b["caches"]:
            parts.append(f"{b['caches']} cache{'s' if b['caches'] > 1 else ''}")
        return f"D-Kompressor : {' + '.join(parts)} archivé{'s' if b['jobs'] + b['caches'] > 1 else ''}, " \
               f"{_humain(b['libere'])} libérés"

    def _journaliser(self, res, b):
        if not (res["archives"] or res["erreurs"]):
            if res["reportes"]:
                self.journal(f"PASSE reportee : {res['reportes'][0]['raison']}")
            return
        self.journal(f"PASSE : {b['jobs']} jobs + {b['caches']} caches archives, avant {_humain(b['avant'])} -> apres "
                     f"{_humain(b['apres'])} (taux {b['taux'] * 100:.0f} %, libere {_humain(b['libere'])}), "
                     f"{b['ignores']} ignores, {b['erreurs']} erreurs, cumul economise {_humain(b['cumul_libere'])}")
        for r in res["archives"]:
            self.journal(f"  ARCHIVE {r['cle']} : {_humain(r['avant'])} -> {_humain(r['apres'])} "
                         f"(taux {r['taux'] * 100:.0f} %), {r['fichiers']} fichiers, SHA OK, {r['emplacement']}")
        for r in res["erreurs"]:
            self.journal(f"  ERREUR {r['cle']} : {r['raison']}. Marche a suivre : {r.get('marche_a_suivre', '')}")
        raisons = {}
        for r in res["ignores"]:
            raisons[r["raison"]] = raisons.get(r["raison"], 0) + 1
        for k, n in raisons.items():
            self.journal(f"  IGNORES ({n}) : {k}")

    def resume(self) -> dict:
        idx = self.index()
        et = self.etat()
        return {"archives": len(idx), "volume_avant": sum(e["avant"] for e in idx.values()),
                "volume_archives": sum(e["apres"] for e in idx.values()), "cumul_libere": et["cumul_libere"],
                "dernier": et["dernier"], "seq": et["seq"], "age_jours": self.age_s / 86400,
                "journal": str(self.f_journal)}
