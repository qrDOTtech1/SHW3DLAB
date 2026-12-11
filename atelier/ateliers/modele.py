"""LES ATELIERS et LE STOCK PAR ATELIER.

Trois ateliers (decision de Steven) :
  steven  Atelier Steven            Ile-de-France   Creality K2 SE (sans CFS)        machines = onglet Impression du poste
  hugo    Atelier Hugo              Bretagne        Bambu Lab A1 + AMS lite          machines = onglet Impression du poste
  nico    Atelier partenaire Nico   Nice (PACA)     UV, laser, graveuse, 3D pro      machines declarees a la main,
                                                    AUCUNE connexion reseau, stock ILLIMITE (jamais de refus faute de matiere)

Le poste courant sait a quel atelier il appartient par l'equipe existante (data/equipe.json, prenom Steven / Hugo ;
inconnu -> Steven).

Stockage (tout passe par la synchro existante data/bases -> branche donnees, chaque poste n'ecrit QUE ses fichiers) :
  data/bases/ateliers/fiche_<atelier>.json   champs editables d'une fiche (adresse d'expedition, ville, machines de Nico)
  data/bases/ateliers/stock_<atelier>.json   stock publie par le poste de l'atelier (lecture seule pour l'autre poste)

Le stock reel reste l'etat local (data/atelier.json, cle "bobines") : chaque bobine recoit un champ "atelier".
Migration sans perte : une bobine sans atelier prend l'atelier du poste qui l'a creee (= ce poste, l'etat est local),
sinon Steven. Aucune bobine n'est supprimee ni modifiee en dehors de ce champ.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

STEVEN, HUGO, NICO = "steven", "hugo", "nico"

CAPACITES = {
    "fdm_mono": "Impression 3D FDM une couleur",
    "fdm_multi": "Impression 3D FDM multicolore",
    "impression_3d_pro": "Impression 3D pro",
    "uv": "Impression UV",
    "laser": "Découpe / marquage laser",
    "gravure": "Gravure",
}

DEFAUTS = {
    STEVEN: {"id": STEVEN, "nom": "Atelier Steven", "responsable": "Steven", "region": "Île-de-France", "ville": "",
             "adresse_expedition": "", "type": "interne", "connexion": True, "stock_illimite": False,
             "modeles": ["creality_k2se"], "capacites": ["fdm_mono"],
             "note": "Creality K2 SE sans CFS : une couleur par impression (changement manuel à une hauteur)."},
    HUGO: {"id": HUGO, "nom": "Atelier Hugo", "responsable": "Hugo", "region": "Bretagne", "ville": "",
           "adresse_expedition": "", "type": "interne", "connexion": True, "stock_illimite": False,
           "modeles": ["bambu_a1"], "capacites": ["fdm_mono", "fdm_multi"],
           "note": "Bambu Lab A1 + AMS lite (4 emplacements)."},
    NICO: {"id": NICO, "nom": "Atelier partenaire Nico", "responsable": "Nico", "region": "Provence-Alpes-Côte d'Azur",
           "ville": "Nice", "adresse_expedition": "", "type": "partenaire", "connexion": False, "stock_illimite": True,
           "modeles": [], "capacites": ["uv", "laser", "gravure", "impression_3d_pro", "fdm_mono", "fdm_multi"],
           "machines_manuelles": [
               {"id": "nico_uv", "nom": "Imprimante UV", "capacite": "uv", "formats": ["png"]},
               {"id": "nico_laser", "nom": "Laser", "capacite": "laser", "formats": ["svg", "dxf"]},
               {"id": "nico_gravure", "nom": "Graveuse", "capacite": "gravure", "formats": ["svg", "dxf"]},
               {"id": "nico_3d", "nom": "Imprimante 3D pro", "capacite": "impression_3d_pro", "formats": ["stl", "3mf"]},
           ],
           "note": "Partenaire : machines déclarées à la main, aucune connexion, stock considéré illimité. "
                   "Les travaux partent par dossier d'envoi."},
}
ORDRE = [STEVEN, HUGO, NICO]
EDITABLES = ("responsable", "region", "ville", "adresse_expedition", "note", "machines_manuelles", "contact")


# ------------------------------------------------------------------ atelier du poste
def atelier_local(data: Path) -> str:
    """Prenom de l'equipe (data/equipe.json) -> atelier. Hugo -> hugo ; tout le reste (Steven, vide) -> steven."""
    try:
        nom = str(json.loads((Path(data) / "equipe.json").read_text(encoding="utf8")).get("nom") or "")
    except (OSError, ValueError, AttributeError):
        nom = ""
    return HUGO if nom.strip().lower().startswith("hugo") else STEVEN


def _lire(f: Path, defaut):
    try:
        return json.loads(Path(f).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return defaut


def _ecrire(f: Path, d) -> None:
    f = Path(f)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")
    tmp.replace(f)


def dossier(data: Path) -> Path:
    return Path(data) / "bases" / "ateliers"


# ------------------------------------------------------------------ fiches
def fiche(data: Path, aid: str) -> dict:
    if aid not in DEFAUTS:
        raise KeyError(f"atelier inconnu : {aid}")
    f = json.loads(json.dumps(DEFAUTS[aid]))
    sauve = _lire(dossier(data) / f"fiche_{aid}.json", {})
    if isinstance(sauve, dict):
        f.update({k: v for k, v in sauve.items() if k in EDITABLES})
    return f


def fiches(data: Path) -> list:
    return [fiche(data, a) for a in ORDRE]


def modifier_fiche(data: Path, aid: str, champs: dict) -> dict:
    if aid not in DEFAUTS:
        raise KeyError(f"atelier inconnu : {aid}")
    f = dossier(data) / f"fiche_{aid}.json"
    sauve = _lire(f, {})
    sauve = sauve if isinstance(sauve, dict) else {}
    for k, v in (champs or {}).items():
        if k not in EDITABLES:
            continue
        if k == "machines_manuelles":
            if aid != NICO:
                raise ValueError("seules les machines de l'atelier partenaire se déclarent à la main")
            v = [{"id": str(m.get("id") or f"nico_{i}"), "nom": str(m.get("nom") or "Machine")[:60],
                  "capacite": m.get("capacite") if m.get("capacite") in CAPACITES else "impression_3d_pro",
                  "formats": [str(x).lower() for x in (m.get("formats") or [])][:6]}
                 for i, m in enumerate(v or []) if isinstance(m, dict)]
        else:
            v = str(v or "")[:600]
        sauve[k] = v
    sauve["maj"] = time.time()
    _ecrire(f, sauve)
    return fiche(data, aid)


# ------------------------------------------------------------------ bobines : migration et filtre
def migrer_bobines(etat: dict, atelier: str) -> int:
    """Donne un atelier a chaque bobine qui n'en a pas (celui du poste, sinon Steven). Rend le nombre de bobines
    migrees. Idempotent, aucune perte : seul le champ « atelier » est ajoute."""
    a = atelier if atelier in (STEVEN, HUGO) else STEVEN
    n = 0
    for b in etat.get("bobines") or []:
        if isinstance(b, dict) and not b.get("atelier"):
            b["atelier"] = a
            n += 1
    return n


def atelier_bobine(b: dict, local: str) -> str:
    return (b or {}).get("atelier") or local


def bobines_de(etat: dict, atelier: str, local: str) -> list:
    """Bobines de l'etat local qui appartiennent a l'atelier (une bobine sans atelier = atelier du poste)."""
    return [b for b in etat.get("bobines") or [] if isinstance(b, dict) and atelier_bobine(b, local) == atelier]


def atelier_imprimante(etat: dict, iid: str | None, local: str, data: Path | None = None) -> str:
    """Atelier d'une machine : champ « atelier » de l'imprimante s'il existe ; une imprimante de l'onglet Impression du
    poste = l'atelier du poste ; une machine publiee par un autre poste = l'atelier de ce poste ; machine de Nico = nico."""
    if iid and str(iid).startswith("nico_"):
        return NICO
    for i in etat.get("imprimantes") or []:
        if isinstance(i, dict) and i.get("id") == iid:
            return i.get("atelier") or local
    if data is not None and iid:
        for s in stocks(data).values():
            if any(m.get("id") == iid for m in s.get("machines") or []):
                return s["atelier"]
    return local


def stock_pour_machine(etat: dict, iid: str | None, local: str, data: Path | None = None) -> list:
    return bobines_de(etat, atelier_imprimante(etat, iid, local, data), local)


# ------------------------------------------------------------------ publication / lecture des stocks
CHAMPS_BOBINE = ("id", "nom", "marque", "matiere", "couleur", "couleurs", "restant_g", "initial_g", "prix_kg", "imprimante",
                 "emplacement")   # couleurs : filament multicolore (bicolore rouge/noir...), couleur = teinte dominante


# ------------------------------------------------------------------ depot de bobines pour l'atelier d'un autre poste
# Steven saisit des bobines achetees par Hugo : elles vont dans a_importer_<atelier>.json (synchronise) et sont visibles
# tout de suite dans stock_<atelier>.json ; le poste de l'atelier les integre a SON stock au demarrage (sans doublon).
def deposer_bobines(data: Path, atelier: str, bobines: list, poste: str) -> list:
    boite = dossier(data) / f"a_importer_{atelier}.json"
    b0 = _lire(boite, {}) if isinstance(_lire(boite, {}), dict) else {}
    deja = list(b0.get("bobines") or [])
    ids = {x.get("id") for x in deja}
    nouv = [{k: b.get(k) for k in CHAMPS_BOBINE if b.get(k) is not None} for b in bobines if b.get("id") not in ids]
    _ecrire(boite, {"atelier": atelier, "depose_par": poste, "maj": time.time(), "bobines": deja + nouv,
                    "importees": b0.get("importees") or []})
    st = dossier(data) / f"stock_{atelier}.json"         # visibles tout de suite (lecture) avant l'import par Hugo
    s = _lire(st, None)
    s = s if isinstance(s, dict) else {"atelier": atelier, "poste": "(depot)", "machines": [], "bobines": []}
    sid = {x.get("id") for x in s.get("bobines") or []}
    s["bobines"] = list(s.get("bobines") or []) + [b for b in nouv if b["id"] not in sid]
    s["maj"] = time.time()
    _ecrire(st, s)
    return nouv


def importer_depot(data: Path, etat: dict, local: str) -> int:
    """Au demarrage du poste de l'atelier : integre les bobines deposees pour lui (une seule fois chacune)."""
    boite = dossier(data) / f"a_importer_{local}.json"
    b0 = _lire(boite, None)
    if not isinstance(b0, dict):
        return 0
    faites = set(b0.get("importees") or [])
    presentes = {b.get("id") for b in etat.get("bobines") or []}
    n = 0
    for b in b0.get("bobines") or []:
        if b.get("id") in faites:
            continue
        if b.get("id") not in presentes:
            etat.setdefault("bobines", []).append({**b, "atelier": local})
            n += 1
        faites.add(b.get("id"))
    if faites != set(b0.get("importees") or []):
        _ecrire(boite, {**b0, "importees": sorted(x for x in faites if x)})
    return n


def publier_stock(data: Path, etat: dict, local: str, poste: str) -> bool:
    """Ecrit stock_<atelier local>.json (seulement si quelque chose a change). Rend True si ecrit."""
    f = dossier(data) / f"stock_{local}.json"
    bobs = [{k: b.get(k) for k in CHAMPS_BOBINE} for b in bobines_de(etat, local, local)]
    machines = [{"id": i.get("id"), "nom": i.get("nom"), "modele": i.get("modele"), "ams": bool(i.get("ams"))}
                for i in etat.get("imprimantes") or [] if isinstance(i, dict) and (i.get("atelier") or local) == local]
    ancien = _lire(f, {})
    if isinstance(ancien, dict) and ancien.get("bobines") == bobs and ancien.get("machines") == machines \
            and ancien.get("poste") == poste:
        return False
    _ecrire(f, {"atelier": local, "poste": poste, "maj": time.time(), "bobines": bobs, "machines": machines})
    return True


def stocks(data: Path) -> dict:
    out = {}
    for a in (STEVEN, HUGO):
        s = _lire(dossier(data) / f"stock_{a}.json", None)
        if isinstance(s, dict):
            s["atelier"] = a
            s.setdefault("bobines", [])
            s.setdefault("machines", [])
            out[a] = s
    return out


def stock_atelier(data: Path, aid: str, etat: dict | None = None, local: str | None = None) -> dict:
    """Stock d'un atelier en LECTURE : le sien depuis l'etat local (a jour), l'autre depuis sa publication.
    Nico : illimite."""
    if aid == NICO:
        return {"atelier": NICO, "illimite": True, "bobines": [], "texte": "stock illimité", "editable": False}
    if etat is not None and aid == local:
        bobs = [{k: b.get(k) for k in CHAMPS_BOBINE} for b in bobines_de(etat, aid, local)]
        src, maj, editable = "local", time.time(), True
    else:
        s = stocks(data).get(aid) or {}
        bobs, src, maj, editable = s.get("bobines") or [], "publie" if s else "inconnu", s.get("maj"), False
    tot = sum(float(b.get("restant_g") or 0) for b in bobs)
    return {"atelier": aid, "illimite": False, "bobines": bobs, "total_g": round(tot), "source": src, "maj": maj,
            "editable": editable,
            "texte": f"{len(bobs)} bobine(s), {tot / 1000:.2f} kg" if bobs else
                     ("aucune bobine publiée" if src == "inconnu" else "aucune bobine")}


def resume_stock(stock: dict) -> dict:
    """matiere -> grammes, pour la repartition."""
    if stock.get("illimite"):
        return {"illimite": True}
    out = {}
    for b in stock.get("bobines") or []:
        k = (str(b.get("matiere") or "PLA").upper(), str(b.get("couleur") or "").lower())
        out[k] = out.get(k, 0.0) + float(b.get("restant_g") or 0)
    return out
