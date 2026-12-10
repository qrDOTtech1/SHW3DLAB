"""REFERENCES DE PIECE + CLIENT / ENTREPRISE : « qu'on s'y retrouve vraiment ».

Chaque piece generee (un dossier de travail sortie/jobs/<job> d'un generateur, un projet Creation 3D, une carte NFC...)
recoit UNE reference unique, attribuee a la generation et gardee partout (fiche meta du job, meta des fichiers tranches,
galerie, suivi, dossier d'envoi Nico, rendus boutique, Rentabilite) :

    SHW-S-0042   piece nee sur le poste de Steven      SHW-H-0042   piece nee sur le poste de Hugo

Pas de collision entre les deux postes : chaque poste a SA lettre et SON compteur, dans SON fichier synchronise
(data/bases/references/refs_<atelier>.json, branche « donnees » comme les autres bases ; un poste n'ecrit que son
fichier, donc jamais de conflit de synchro). Une correction du client faite sur l'autre poste va dans le fichier du
poste qui corrige (« corrections », horodatees) : a la lecture, la plus recente gagne.

Nom lisible : produit + personnalisation + client + qualite, ex. « Carte NFC · Steven Franco · SHW Studio · Fine ».
Nom de fichier tranche : <nom court>_<reference>_<nom d'origine> (ex. CarteNFC-Steven_SHW-S-0042_piece_fin.gcode) ;
l'ecran de la K2 affiche le nom du fichier televerse. En tete du G-code : un commentaire reference + client ; dans un
.gcode.3mf : Metadata/shw_reference.txt (le G-code du plateau n'est pas touche, son empreinte md5 reste juste).

Migration sans perte : un job sans reference en recoit une a la volee (fiche meta.json du job completee) ; les fichiers
deja tranches ou deja lances ne sont JAMAIS renommes.
"""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
import zipfile
from pathlib import Path

LETTRES = {"steven": "S", "hugo": "H"}
FORMAT = re.compile(r"^SHW-[A-Z]-\d{4,}$")
DANS_NOM = re.compile(r"SHW-[A-Z]-\d{4,}")
PRODUITS = {"porte_cle": "Porte-clés", "porte_jeton": "Porte-jeton", "porte_cle_jeton": "Porte-clés jeton",
            "porte_serviette": "Porte-serviette", "creation": "Création 3D", "keycaps": "Keycaps", "test": "Essai",
            "carte_nfc": "Carte NFC", "cartes_nfc": "Carte NFC", "marque_page": "Marque-page",
            "marque_pages": "Marque-page", "jeton": "Jeton", "clip_papier": "Clip"}
QUALITES = {"rapide": "Rapide", "brouillon": "Brouillon", "normal": "Normale", "standard": "Standard", "fin": "Fine",
            "fine": "Fine", "art": "Art", "detail": "Détail", "solide": "Solide", "boutique": "Boutique",
            "vitrine": "Vitrine"}
_verrou = threading.RLock()


# ------------------------------------------------------------------ outils
def _lire(f: Path, defaut):
    try:
        return json.loads(Path(f).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return defaut


def _ecrire(f: Path, d) -> None:
    f = Path(f)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")
    tmp.replace(f)


def _txt(v, n: int = 60) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def nom_court(*morceaux, n: int = 24) -> str:
    """Morceau de nom de fichier sans accents ni espaces ni « _ » (le « _ » separe les champs du nom)."""
    s = " ".join(str(m) for m in morceaux if m)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    mots = re.findall(r"[A-Za-z0-9]+", s)
    return "-".join(mots)[:n].strip("-") or "piece"


def libelle_produit(produit: str | None) -> str:
    return PRODUITS.get(str(produit or ""), str(produit or "").replace("_", " ").capitalize() or "Pièce")


def libelle_qualite(q: str | None) -> str:
    return QUALITES.get(str(q or ""), str(q or "").capitalize())


def nom_lisible(info: dict, qualite: str | None = None) -> str:
    """« Carte NFC · Steven Franco · SHW Studio · Fine » (les morceaux vides sont omis, pas de doublon)."""
    parts = []
    for p in (libelle_produit(info.get("produit")) if info.get("produit") else "", info.get("perso"),
              info.get("client"), info.get("entreprise"), libelle_qualite(qualite) if qualite else ""):
        p = _txt(p)
        if p and p.lower() not in (x.lower() for x in parts):
            parts.append(p)
    return " · ".join(parts)


def client_de_params(produit: str | None, params: dict | None) -> dict:
    """Pre-remplissage evident : carte NFC -> nom + entreprise (2e ligne « Fonction · Entreprise ») ; porte-cle ->
    prenom. Rend {perso, client, entreprise} (vides si rien d'evident)."""
    p = params if isinstance(params, dict) else {}
    out = {"perso": "", "client": "", "entreprise": ""}
    if p.get("entreprise") or p.get("societe"):
        out["entreprise"] = _txt(p.get("entreprise") or p.get("societe"))
    if p.get("client"):
        out["client"] = _txt(p["client"])
    nom = _txt(p.get("nom"))
    if nom and str(produit or "").startswith("carte"):
        out["client"] = out["client"] or nom
        out["perso"] = nom
        l2 = _txt(p.get("ligne2"))
        if l2 and not out["entreprise"]:
            morceaux = [m.strip() for m in re.split(r"[·|\-–—,]", l2) if m.strip()]
            if len(morceaux) > 1:
                out["entreprise"] = morceaux[-1]
    noms = p.get("noms")
    if isinstance(noms, list) and noms and not out["perso"]:
        out["perso"] = _txt(", ".join(str(x) for x in noms if x), 60)
        if len([x for x in noms if x]) == 1:
            out["client"] = out["client"] or _txt(noms[0])
    if p.get("texte") and not out["perso"]:
        out["perso"] = _txt(p["texte"])
    if out["perso"] and out["perso"] == out["client"]:
        out["perso"] = "" if str(produit or "").startswith("carte") else out["perso"]
    return out


# ------------------------------------------------------------------ registre synchronise
class Registre:
    """Compteur + liste des references d'un poste. dossier = data/bases/references ; atelier = steven | hugo."""

    def __init__(self, dossier: Path, atelier: str):
        self.dossier = Path(dossier)
        self.atelier = atelier if atelier in LETTRES else "steven"
        self.lettre = LETTRES[self.atelier]
        self.f = self.dossier / f"refs_{self.atelier}.json"

    def _moi(self) -> dict:
        d = _lire(self.f, {})
        d.setdefault("atelier", self.atelier)
        d.setdefault("compteur", 0)
        d.setdefault("refs", {})
        d.setdefault("corrections", {})
        return d

    def nouvelle(self, produit=None, perso="", client="", entreprise="", source="", job=None) -> dict:
        with _verrou:
            d = self._moi()
            pris = set(d["refs"])
            n = int(d["compteur"])
            while True:                                      # jamais deux fois le meme numero, meme fichier abime
                n += 1
                ref = f"SHW-{self.lettre}-{n:04d}"
                if ref not in pris:
                    break
            d["compteur"] = n
            info = {"reference": ref, "produit": produit or "", "perso": _txt(perso), "client": _txt(client),
                    "entreprise": _txt(entreprise), "source": source or "", "job": job or "", "date": time.time(),
                    "maj": time.time(), "atelier": self.atelier}
            d["refs"][ref] = info
            _ecrire(self.f, d)
            return dict(info)

    def tout(self) -> dict:
        """Toutes les references des deux postes, corrections appliquees (la plus recente gagne)."""
        refs, corr = {}, {}
        for f in sorted(self.dossier.glob("refs_*.json")):
            d = _lire(f, {})
            for r, i in (d.get("refs") or {}).items():
                if isinstance(i, dict):
                    refs[r] = dict(i)
            for r, c in (d.get("corrections") or {}).items():
                if isinstance(c, dict) and (c.get("maj") or 0) >= (corr.get(r, {}).get("maj") or 0):
                    corr[r] = c
        for r, c in corr.items():
            if r in refs and (c.get("maj") or 0) >= (refs[r].get("maj") or 0):
                refs[r].update({k: c[k] for k in ("client", "entreprise", "perso") if k in c})
                refs[r]["maj"] = c["maj"]
        return refs

    def info(self, ref: str) -> dict | None:
        return self.tout().get(ref)

    def par_source(self, source: str) -> dict | None:
        if not source:
            return None
        for i in self.tout().values():
            if i.get("source") == source:
                return i
        return None

    def modifier(self, ref: str, **champs) -> dict:
        if not FORMAT.match(str(ref or "")):
            raise ValueError("référence invalide")
        ch = {k: _txt(v) for k, v in champs.items() if k in ("client", "entreprise", "perso") and v is not None}
        with _verrou:
            tout = self.tout()
            if ref not in tout:
                raise KeyError("référence inconnue")
            d = self._moi()
            maj = max(time.time(), (tout[ref].get("maj") or 0) + 0.001)
            actuel = {k: tout[ref].get(k, "") for k in ("client", "entreprise", "perso")}   # corrections d'ailleurs gardees
            if ref in d["refs"]:
                d["refs"][ref].update(actuel)
                d["refs"][ref].update(ch)
                d["refs"][ref]["maj"] = maj
                d["corrections"].pop(ref, None)
            else:
                d["corrections"][ref] = dict(actuel, **ch, maj=maj)
            _ecrire(self.f, d)
            return dict(tout[ref], **ch, maj=maj)

    def clients(self) -> list:
        """Petite liste des clients : nom, entreprise, nombre de pieces (pas un CRM)."""
        par = {}
        for i in self.tout().values():
            c, e = _txt(i.get("client")), _txt(i.get("entreprise"))
            if not c and not e:
                continue
            k = (c.lower(), e.lower())
            x = par.setdefault(k, {"client": c, "entreprise": e, "pieces": 0, "references": [], "derniere": 0})
            x["pieces"] += 1
            x["references"].append(i["reference"])
            x["derniere"] = max(x["derniere"], i.get("date") or 0)
        return sorted(par.values(), key=lambda x: (-x["pieces"], x["client"].lower(), x["entreprise"].lower()))


def registre(data: Path) -> Registre:
    from atelier.ateliers import modele as AT
    return Registre(Path(data) / "bases" / "references", AT.atelier_local(data))


# ------------------------------------------------------------------ jobs (dossier sortie/jobs/<job>)
def lire_job(dossier: Path) -> dict:
    m = _lire(Path(dossier) / "meta.json", {})
    return m if isinstance(m, dict) else {}


def assurer_job(reg: Registre, dossier: Path, produit=None, params=None, source: str = "", **champs) -> dict:
    """Reference du job (dossier de travail) : lue dans meta.json, sinon attribuee (generation OU migration a la volee).
    `params` : parametres du generateur (pre-remplissage du client) ; `champs` : perso / client / entreprise imposes.
    Rend {reference, produit, perso, client, entreprise}. Ne renomme rien."""
    dossier = Path(dossier)
    with _verrou:
        m = lire_job(dossier)
        if FORMAT.match(str(m.get("reference") or "")):
            i = reg.info(m["reference"])           # le client a pu etre corrige ailleurs (galerie, suivi, autre poste)
            if i:
                for k in ("client", "entreprise", "perso"):
                    m[k] = i.get(k, m.get(k, ""))
            return {k: m.get(k, "") for k in ("reference", "produit", "perso", "client", "entreprise")}
        produit = produit or m.get("produit") or ""
        pre = client_de_params(produit, params)
        for k in ("perso", "client", "entreprise"):
            if champs.get(k):
                pre[k] = _txt(champs[k])
        deja = reg.par_source(source) if source else None
        i = deja or reg.nouvelle(produit, source=source or f"job:{dossier.name}", job=dossier.name, **pre)
        m.update({"reference": i["reference"], "produit": produit, "perso": i.get("perso", ""),
                  "client": i.get("client", ""), "entreprise": i.get("entreprise", "")})
        if dossier.is_dir():
            _ecrire(dossier / "meta.json", m)
        return {k: m.get(k, "") for k in ("reference", "produit", "perso", "client", "entreprise")}


def changer_client_job(reg: Registre, dossier: Path, client=None, entreprise=None) -> dict:
    info = assurer_job(reg, dossier)
    i = reg.modifier(info["reference"], client=client, entreprise=entreprise)
    m = lire_job(dossier)
    m.update({k: i.get(k, "") for k in ("client", "entreprise")})
    if Path(dossier).is_dir():
        _ecrire(Path(dossier) / "meta.json", m)
    return dict(info, client=i.get("client", ""), entreprise=i.get("entreprise", ""))


# ------------------------------------------------------------------ fichiers tranches
def entete(info: dict) -> str:
    lignes = [f"; SHW reference: {info.get('reference', '')}"]
    if info.get("client") or info.get("entreprise"):
        lignes.append("; SHW client: " + " / ".join(x for x in (info.get("client"), info.get("entreprise")) if x))
    if info.get("nom"):
        lignes.append(f"; SHW piece: {info['nom']}")
    return "\n".join(l.replace("\r", " ").replace("\n", " ") for l in lignes) + "\n"


def etiqueter(chemin: Path, info: dict, renommer: bool = True) -> Path:
    """Fichier tranche NEUF : commentaire reference + client (en tete du G-code, Metadata/shw_reference.txt dans un
    .gcode.3mf), puis renommage <nom court>_<reference>_<nom>. Un fichier deja etiquete n'est pas retouche."""
    chemin = Path(chemin)
    ref = info.get("reference") or ""
    if not FORMAT.match(ref):
        return chemin
    if chemin.name.endswith(".gcode.3mf"):
        with zipfile.ZipFile(chemin) as z:
            deja = "Metadata/shw_reference.txt" in z.namelist()
        if not deja:
            with zipfile.ZipFile(chemin, "a", zipfile.ZIP_DEFLATED) as z:
                z.writestr("Metadata/shw_reference.txt", entete(info))
    elif chemin.suffix == ".gcode":
        t = chemin.read_bytes()
        if b"; SHW reference:" not in t[:2000]:
            chemin.write_bytes(entete(info).encode("utf8") + t)
    if not renommer or ref in chemin.name:
        return chemin
    court = nom_court(libelle_produit(info.get("produit")), info.get("perso") or info.get("client"))
    neuf = chemin.with_name(f"{court}_{ref}_{chemin.name}")
    chemin.replace(neuf)
    for suffixe in (".meta.json",):                         # fiche ecrite avant le renommage : elle suit le fichier
        a = chemin.with_name(chemin.name + suffixe)
        if a.exists():
            a.replace(neuf.with_name(neuf.name + suffixe))
    return neuf


def ref_du_nom(fichier: str) -> str | None:
    m = DANS_NOM.search(str(fichier or ""))
    return m.group(0) if m else None


def sans_prefixe(fichier: str) -> str:
    """b1_1_normal.gcode d'origine, sans « <nom court>_<reference>_ » devant."""
    m = re.match(r"^[A-Za-z0-9-]*_SHW-[A-Z]-\d{4,}_(.+)$", str(fichier or ""))
    return m.group(1) if m else str(fichier or "")


def completer_cartes(reg: Registre, jobs_dir: Path, cartes: list) -> list:
    """Galerie : chaque carte recoit reference + client + nom lisible ; un job sans reference en recoit une (migration
    a la volee, sans renommer aucun fichier)."""
    vus = {}
    for c in cartes:
        job = c.get("job")
        if not job:
            continue
        if job not in vus:
            try:
                vus[job] = assurer_job(reg, Path(jobs_dir) / job, produit=c.get("projet"))
            except OSError:
                vus[job] = {}
        i = vus[job]
        if not i:
            continue
        m = re.search(r"_(?P<q>[a-z]+)\.gcode(?:\.3mf)?$", c.get("fichier") or "")
        q = c.get("qualite") or (m["q"] if m else "")
        c.update({"reference": i["reference"], "client": i.get("client", ""), "entreprise": i.get("entreprise", ""),
                  "perso": i.get("perso", ""), "nom_origine": c.get("nom"),
                  "nom": nom_carte(i, c, q)})
    return cartes


def nom_carte(info: dict, carte: dict, qualite: str | None) -> str:
    """Nom lisible d'une carte de galerie, le MEME partout (galerie, suivi, historique) : jamais la qualite seule
    (« Standard ») ; sans produit ni client connu, on garde la description de la galerie (« corps, decor ×1 ») + qualite."""
    produit = info.get("produit") or carte.get("projet")
    if produit or any(info.get(k) for k in ("perso", "client", "entreprise")):
        n = nom_lisible(dict(info, produit=produit), qualite)
        if n and n.lower() != libelle_qualite(qualite).lower():
            return n
    orig = _txt(carte.get("nom"), 120)
    if orig and qualite:                          # « xxx · standard » -> « xxx · Standard »
        orig = re.sub(r"(?i)(?:^|(?<= · ))" + re.escape(qualite) + r"$", libelle_qualite(qualite), orig)
    morceaux = [m for m in (_txt(carte.get("projet_nom")), orig) if m]
    if len(morceaux) == 2 and morceaux[0].lower() in morceaux[1].lower():
        morceaux = morceaux[1:]
    return " · ".join(morceaux) or nom_lisible(info, qualite) or str(carte.get("fichier") or "")


def filtrer_cartes(cartes: list, q: str | None = None, client: str | None = None) -> list:
    q, client = (q or "").strip().lower(), (client or "").strip().lower()
    out = []
    for c in cartes:
        cl = f"{c.get('client', '')} {c.get('entreprise', '')}".lower()
        if client and client not in cl:
            continue
        if q and q not in f"{c.get('nom', '')} {c.get('fichier', '')} {c.get('reference', '')} {cl} " \
                          f"{c.get('projet_nom') or ''}".lower():
            continue
        out.append(c)
    return out
