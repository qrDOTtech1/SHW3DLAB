"""Boutique SHW3D <-> 3DLAB : client HTTP, repartition des commandes, reglages moteur, objets Creation 3D.

Contrat de l'API de la boutique (depot qrDOTtech1/SHW3DLABSHOP, Bearer ATELIER_API_KEY) :
    POST /api/nfc/worker/next | done | fail       file des rendus photo du configurateur et des commandes
    POST /api/atelier/commandes {etats}           commandes (recue, en_fabrication, prete, annulee, retournee)
    POST /api/atelier/commandes/{id} {action...}  attribuer | projet | statut | photo
    POST /api/atelier/postal {statuts}            tournees postales (lots de courrier) et leurs cartes offertes
    POST /api/atelier/postal/{id} {action:imprime} lot imprime (meme effet que « Marquer imprime » du site)
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import uuid
import urllib.error
import urllib.request

URL_DEFAUT = "https://shw3d.pro"


class ErreurBoutique(Exception):
    pass


class Client:
    def __init__(self, url: str, cle: str, delai: float = 60.0):
        self.url = (url or URL_DEFAUT).rstrip("/")
        self.cle = cle or ""
        self.delai = delai

    def appel(self, chemin: str, corps: dict | None = None) -> dict:
        if not self.cle:
            raise ErreurBoutique("poste non relie a la boutique (Boutique, Connexion, Connecter ce poste)")
        req = urllib.request.Request(self.url + chemin, data=json.dumps(corps or {}).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.cle}",
                                              "User-Agent": "SHW3DLAB-boutique"})
        try:
            with urllib.request.urlopen(req, timeout=self.delai) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read() or b"{}").get("error", "")
            except Exception:
                pass
            if e.code == 401:
                raise ErreurBoutique("ce poste n'est plus autorise par la boutique : Connexion, puis Connecter ce poste") from e
            raise ErreurBoutique(f"boutique : erreur {e.code}{' : ' + detail if detail else ''}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ErreurBoutique(f"boutique injoignable ({getattr(e, 'reason', e)})") from e

    # commandes
    def telecharger(self, chemin: str) -> bytes:
        req = urllib.request.Request(self.url + chemin, headers={"Authorization": f"Bearer {self.cle}", "User-Agent": "SHW3DLAB-boutique"})
        try:
            with urllib.request.urlopen(req, timeout=self.delai) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ErreurBoutique(f"fichier de la boutique indisponible ({getattr(e, 'reason', e)})") from e

    def commandes(self, etats=("recue", "en_fabrication")) -> list:
        return self.appel("/api/atelier/commandes", {"etats": list(etats)}).get("commandes", [])

    def agir(self, cid: str, **corps) -> dict:
        return self.appel(f"/api/atelier/commandes/{cid}", corps).get("commande") or {}

    # tournees postales
    def postal(self, statuts=("preparation", "imprime")) -> list:
        return self.appel("/api/atelier/postal", {"statuts": list(statuts)}).get("lots", [])

    def lot_imprime(self, lot_id: str) -> dict:
        return self.appel(f"/api/atelier/postal/{lot_id}", {"action": "imprime"}).get("lot") or {}

    # rendus
    def prochain_rendu(self) -> dict | None:
        return self.appel("/api/nfc/worker/next").get("job")

    def rendu_fait(self, h: str, images: dict[str, bytes]) -> None:
        self.appel("/api/nfc/worker/done", {"hash": h, "images": {k: base64.b64encode(v).decode() for k, v in images.items()}})

    def rendu_rate(self, h: str, erreur: str) -> None:
        self.appel("/api/nfc/worker/fail", {"hash": h, "error": str(erreur)[:300]})


# ------------------------------------------------------------------ region du client (code postal -> region)
_DEPTS = {
    "auvergne-rhône-alpes": "01 03 07 15 26 38 42 43 63 69 73 74",
    "bourgogne-franche-comté": "21 25 39 58 70 71 89 90",
    "bretagne": "22 29 35 56",
    "centre-val de loire": "18 28 36 37 41 45",
    "corse": "2A 2B 20",
    "grand est": "08 10 51 52 54 55 57 67 68 88",
    "hauts-de-france": "02 59 60 62 80",
    "île-de-france": "75 77 78 91 92 93 94 95",
    "normandie": "14 27 50 61 76",
    "nouvelle-aquitaine": "16 17 19 23 24 33 40 47 64 79 86 87",
    "occitanie": "09 11 12 30 31 32 34 46 48 65 66 81 82",
    "pays de la loire": "44 49 53 72 85",
    "provence-alpes-côte d'azur": "04 05 06 13 83 84",
}
DEPT_REGION = {d: r for r, ds in _DEPTS.items() for d in ds.split()}


def region_du_cp(cp: str | None) -> str | None:
    cp = str(cp or "").strip()
    if len(cp) != 5 or not cp.isdigit():
        return None
    return DEPT_REGION.get(cp[:2])


# ------------------------------------------------------------------ commande -> repartition
GRAMMES = {"presentoir": 95.0, "souvenir": 27.0, "nfc": 9.0, "keychain": 6.0, "card_holder": 45.0, "bookmark": 5.0, "token_clip": 4.0}


def reservee_ailleurs(c: dict, atelier_local: str | None) -> str | None:
    """Commande a couleurs « details separes » (AMS obligatoire) ouverte dans un autre atelier que celui impose par la
    boutique (Hugo) : message de refus, et aucun plateau n'est genere. Sinon None."""
    impose = c.get("atelier_impose")
    if c.get("ams_requis") and impose and atelier_local != impose:
        return ("commande réservée à l'atelier de Hugo (AMS) : couleurs « détails séparés », 2 corps imprimés "
                "ensemble ; aucun plateau n'est généré ici")
    return None


def vers_repartition(c: dict) -> dict:
    """Commande de la boutique -> format de atelier/ateliers/repartition.proposer."""
    p = c.get("produit") or {}
    nfc = (c.get("nfc") or {}).get("reglages_3dlab") or {}
    multi = any("ams" in str(o).lower() or "2 couleurs" in str(o).lower() for o in p.get("options") or [])
    fond = ((nfc.get("couleurs_filament") or {}).get("fond") or {}).get("hex")
    liv = c.get("livraison") or {}
    return {
        "id": c.get("numero") or c.get("id"),
        "client": {"region": region_du_cp(liv.get("code_postal"))},
        "lignes": [{"ref": c.get("id"), "nom": p.get("nom") or "Produit", "procede": "fdm_multi" if multi else "fdm_mono",
                    "quantite": max(1, int(p.get("quantite") or 1)), "matiere": "PLA", "couleur": fond,
                    "grammes": GRAMMES.get(p.get("categorie"), 10.0)}],
    }


# ------------------------------------------------------------------ reglages du configurateur -> moteur cartes_nfc
def params_moteur(cn, mo, d: dict) -> dict:
    """Reglages du site (nfc-catalog.ts : toEngineSettings) -> reglages complets du moteur.

    Le DESIGN vient du modele du moteur (mo.appliquer), l'IDENTITE du client ; ses choix qui s'ecartent du modele
    (police, pictogramme, forme / format, QR) passent par-dessus.
    """
    objet = d["objet"]
    if objet == "souvenir":                                 # carte souvenir : le recto appartient au modele
        return params_souvenir(cn, d)
    identite = {k: d[k] for k in ("nom", "ligne2", "ligne3", "lien", "nfc_forme", "nfc_taille", "nfc_epaisseur",
                                  "nfc_mode") if k in d}
    identite["objet"] = objet
    q = mo.appliquer(identite, d["modele"], cn.defauts(objet))
    if d.get("police_style") != d.get("police_defaut") and d.get("police"):
        q["police"] = d["police"]
    if d.get("picto") != d.get("picto_defaut"):
        q["logo"] = d.get("logo", "aucun")
        q["logo_picto"] = d.get("logo_picto", "")
    q["qr"] = 1 if d.get("qr") else 0
    if d.get("unicolore"):                                   # produit « 1 couleur » : une seule bobine
        q["couleurs"] = "une"
    if d.get("logo_image_local"):                            # logo du client (depose dans data/images par le lien)
        q["logo"], q["logo_image"] = "image", d["logo_image_local"]
        q["logo_methode"] = d.get("logo_methode") or "auto"   # vectorisation choisie par le client (auto par defaut)
    if d.get("finition") in ("modele", "grave", "relief"):   # surface : originale (relief du modele) / lisse (tout grave)
        q["finition"] = d["finition"]
    if d.get("face_plateau") and objet == "carte":          # recto contre le plateau carbone / PEI (premium)
        q["face_plateau"] = 1
    if d.get("sans_nfc"):                            # version QR seul (moins chere) : pas de puce posee, pas de pause,
        q.update(nfc_mode="sans", icone="aucune", appel="", qr=1)   # ni logement, ni symbole « sans contact » ; le QR fait le lien
    if d.get("outil") and objet == "carte":                 # carte-outil (aimant, peigne, regle, jauge) : son modele
        q["outil"] = d["outil"]
    if d.get("grattoir") and objet == "carte":              # bord long biseaute gratte-givre
        q["grattoir"] = 1
    if d.get("braille") and objet != "support":              # nom en braille (offert)
        q["braille"], q["braille_texte"] = 1, str(d.get("braille_texte") or "")[:30]
    if d.get("lumiere") in ("fine", "ajouree") and not d.get("sans_nfc") and not d.get("bi_tag"):   # puce LED
        q.update(lumiere=d["lumiere"], nfc_modele="led", nfc_forme=d.get("nfc_forme", "rond"),
                 nfc_taille=d.get("nfc_taille", 25), nfc_epaisseur=d.get("nfc_epaisseur", 1.0), nfc_mode="noyee")
        if objet == "carte":                # la fenetre lumineuse ne doit traverser ni texte ni logo : puce a droite
            q.update(nfc_x=20.0, texte_pos="g", texte_align="gauche", logo_pos="hg", cadre="aucun",
                     icone="aucune", motif="aucun")      # la fenetre lumineuse dessine deja les ondes
            if not d.get("logo_image_local"):
                q["logo"] = "aucun"
        else:
            q.update(texte_lignes=0)
            if not d.get("logo_image_local"):
                q["logo"] = "aucun"
    if d.get("bi_tag") and objet in ("carte", "porte_cle") and not d.get("sans_nfc"):   # gamme Bi Tag : 2 puces, un lien par face
        q.update(nfc_mode="double", icone="les_deux", icone_pos="pastille",
                 icone_rendu="relief" if q.get("couleurs") == "hauteur" else q.get("icone_rendu", "grave"),   # 1 pause : lisible en couleur 2
                 lien_verso=str(d.get("lien_verso") or ""), appel=str(d.get("appel_recto") or "Mon contact")[:40],
                 appel_verso=str(d.get("appel_verso") or "Laissez un avis")[:40])
        if objet == "porte_cle":            # petite surface : chaque face = l'icone sans contact + sa phrase (modele recto_verso)
            q.update(texte_lignes=0, icone_taille=20)
            if not d.get("logo_image_local"):
                q["logo"] = "aucun"
        else:                               # carte : pastille a droite (icone + phrase), textes a gauche, logo en haut a gauche
            q.update(nfc_x=20.0, icone_taille=18, texte_pos="g", texte_align="gauche", texte_face="recto",
                     logo_face="recto", logo_pos="hg", logo_taille=min(float(q.get("logo_taille") or 14), 14.0), cadre="aucun", bande="aucune")
            if not d.get("logo_image_local"):   # le picto du modele toucherait le nom : la puce sert de signe
                q["logo"] = "aucun"
    if objet == "presentoir":                               # presentoir avis : variante, plaque, etoiles, phrase
        if d.get("variante") in cn.VARIANTES:
            q["variante"] = d["variante"]
        if d.get("plaque") in cn.PLAQUES:
            q["plaque"] = d["plaque"]
        if "etoiles" in d:
            q["etoiles"] = 1 if d.get("etoiles") else 0
        if d.get("appel"):
            q["appel"] = str(d["appel"])[:40]
        if "ligne2" not in d:                               # phrase de la variante (« Laissez-nous un avis »...)
            q["ligne2"] = cn.VARIANTES[q.get("variante", "avis")][1]
        q["qr"] = 0 if d.get("qr") is False else 1          # QR de secours par defaut (telephones sans NFC)
        if d.get("sans_nfc"):
            q.update(icone="aucune", appel="")
        _, w, h = cn.PLAQUES[q.get("plaque", "a6")]            # encombrement a plat (plaque + socle) : rangees en
        q["largeur"], q["hauteur"] = w + 10.0, h + 50.0          # Creation 3D sans chevauchement
    elif objet in ("carte", "support"):
        fmt = d.get("format")
        if fmt and fmt != "eu" and fmt in cn.FORMATS:
            _, w, h, r = cn.FORMATS[fmt]
            q.update(format=fmt, largeur=w, hauteur=h, coins=r)
    else:
        forme = d.get("forme")
        if forme and forme != d.get("forme_defaut") and forme in cn.FORMES:
            _, w, h, anneau, typ = cn.FORMES[forme]
            q.update(forme=forme, largeur=w, hauteur=h, anneau=anneau, anneau_type=typ)
    fond, accent = couleurs_de(d)                     # QR lisible tel quel : la couleur claire fait le fond du QR
    if d.get("couleurs_filament") and q.get("couleurs") in ("hauteur", "details") and not d.get("unicolore"):
        q["qr_clair"] = qr_clair_de(fond, accent)
    q["apercu"] = False
    return fabricable(cn, logo_genereux(cn, q))


def logo_genereux(cn, q: dict) -> dict:
    """Logo du client : les modeles prevoient la place d'un pictogramme (10 a 18 mm, son plus grand cote). Un logo large y
    serait minuscule : il est agrandi tant que rien ne bouge autour. Sur une bande, la bande s'epaissit pour le contenir."""
    if q.get("logo") != "image":
        return q
    sur_bande = q.get("logo_rendu") == "grave" and q.get("bande") in ("bas", "haut", "gauche", "droite")
    if sur_bande and q["bande"] in ("bas", "haut"):
        q = {**q, "bande_taille": max(float(q.get("bande_taille") or 0), 18.0), "logo_dy": 0.0}
    if q.get("motif") not in (None, "", "aucun") and q.get("motif_rendu") == "relief" and q.get("couleurs") == "hauteur":
        q = {**q, "motif": "aucun"}                   # motif dans la couleur du logo (trame « photo ») : le logo s'y perdrait
    def essai(p):
        try:
            return cn.controler(p)
        except ValueError:
            return {}
    l, h = (essai(q).get("logo") or {}).get("dimensions_mm") or (1.0, 1.0)
    r, base = l / max(h, 0.1), max(l, h)
    if r < 1.25:
        return q
    cote = sur_bande and q["bande"] in ("gauche", "droite")       # bande etroite sur le cote : le logo n'y grandit pas
    if q.get("objet") == "presentoir":
        but = min(16.0 * r, 78.0)
    elif q.get("objet") == "carte":
        but = min((10.0 if sur_bande or q.get("nfc_mode") == "double" else 12.0) * r, 60.0)
    else:
        but = min(11.0 * r, float(q.get("largeur") or 60) * 0.7)
    def grandir(q, mini, p_max=0.0):
        for k in (1.0, 0.85, 0.7, 0.6, 0.5, 0.4):
            t = round(but * k, 1)
            if t <= mini:
                break
            if p_max and t > p_max:
                continue
            p = {**q, "logo_taille": t}
            inf = essai(p)
            gene = [x for x in inf.get("remarques") or [] if "(verso)" not in x and any(m in x.lower() for m in ("logo", "texte", "icône"))]
            if inf and not gene and not a_reprendre(inf):
                return p, t
        return None, base
    p, t = (None, base) if cote else grandir(q, base + 0.5, 30.0 if q.get("bande") == "diagonale" else 0.0)   # sans croiser la diagonale
    if q.get("objet") == "carte" and q.get("nfc_mode") != "double" and q.get("lumiere") in (None, "", "aucune") and t < 0.7 * but:
        # pas la place dans ce modele : logo large en haut, textes centres dessous, sans bande ni motif derriere
        haut = {**q, "logo_pos": "h", "logo_face": "recto", "logo_rendu": "relief", "logo_dx": 0.0, "logo_dy": 0.0, "texte_pos": "b",
                "texte_align": "centre", "texte_dx": 0.0, "texte_dy": 0.0, "texte_angle": 0, "bande": "aucune",
                **({"motif": "aucun"} if q.get("motif_face", "recto") == "recto" else {})}
        tt, inter = float(q.get("texte_taille") or 5), float(q.get("interligne") or 0.8)
        for serre in ({}, {"texte_taille": min(tt, 5.0), "interligne": min(inter, 0.55)}):
            p2, t2 = grandir({**haut, **serre}, t * 1.2)
            if p2:
                return p2
    return p or q


def a_reprendre(inf: dict) -> list:
    """Ce qui rend un objet refuse par le moteur, OU livrable mais laid : phrase coupee au bord, element pose sur un autre,
    fenetre lumineuse a travers le texte, element absent."""
    motifs = ("dépasse de la zone", "traverse", "n'est pas généré", " chevauche ", "déplace-le ou réduis les autres")
    return list(dict.fromkeys(list(inf.get("bloquants") or []) + [r for r in inf.get("remarques") or [] if any(m in r for m in motifs)]))


def trop_large(cn, q: dict) -> bool:
    """Une ligne plus large que la carte meme, a sa plus petite taille et dans la police etroite : rien a faire."""
    if q.get("objet") != "carte" or q.get("texte_angle"):
        return False
    _, l, h, _ = cn.FORMATS.get(q.get("format") or "eu", (0, None, None, 0))
    l = float(l or q.get("largeur") or 85.0)
    place = (l - 6.0) / 0.9                                    # meme avec la marge de 10 % (texte_souple)
    n = int(float(q.get("texte_lignes", 3)))
    def mm(t, police, cap):
        b = cn._ligne(t, police, cap).bounds if t else None
        return b[2] - b[0] if b else 0.0
    nom, p2 = q.get("nom") or "", q.get("police2") or "verdana_gras"
    if n >= 1 and mm(nom, q["police"], cn.CAP_CARTE[0]) > place:
        return True
    return any(i < n and t and mm(t, "bebas", 5.0) > place and mm(t, p2, cn.CAP_CARTE[1]) > place
               for i, t in ((1, q.get("ligne2")), (2, q.get("ligne3"))))


def fabricable(cn, q: dict) -> dict:
    """Une commande payee doit toujours pouvoir se fabriquer : si la mise en page du modele est trop serree pour ces textes
    ou ces options (le moteur la refuserait), elle est resserree par petits pas, l'apercu et la fabrication passant par ici.
    Jamais touches : les textes, la police, les couleurs, le lien. Le QR de secours ne s'efface qu'en dernier, et
    seulement si la puce fait deja le lien. Rien ne suffit : reglages rendus tels quels, le moteur dira pourquoi."""
    if q.get("objet") not in ("carte", "porte_cle", "support", "presentoir"):
        return q
    def defauts(p):
        try:
            inf = cn.controler(p)
        except ValueError:
            return ["refus"]
        refus = inf.get("bloquants") or []
        return list(refus) or ["~" + x for x in a_reprendre(inf)]      # « ~ » : laid, mais fabricable
    df = defauts(q)
    if not df:
        return q
    if trop_large(cn, q):                                       # aucune mise en page n'y changera rien : inutile de toutes les essayer
        return q
    moindre = None if not df[0].startswith("~") else q          # a defaut de mieux : au moins fabricable
    lt, tt, inter = float(q.get("logo_taille") or 14), float(q.get("texte_taille") or 5), float(q.get("interligne") or 0.8)
    textes = [{}, {"texte_taille": min(tt, 5.0), "interligne": min(inter, 0.6)}, {"texte_taille": min(tt, 4.5), "interligne": min(inter, 0.45)}]
    textes = [textes[0], textes[2], {**textes[2], "interligne": 0.45, "police2": "bebas"}]
    if q.get("outil") not in (None, "", "aucun") or q.get("nfc_mode") == "double":
        textes.append({**textes[-1], "interligne": 0.3})            # carte-outil : peu de hauteur                     # lignes 2 et 3 (police du modele) : plus etroites
    if q["objet"] == "presentoir":                                    # plaque : le nom part de 9 mm, il a de la marge
        textes = [{}, {"texte_taille": 7.5}, {"texte_taille": 6.0, "interligne": min(inter, 0.5)},
                  {"texte_taille": 6.0, "interligne": min(inter, 0.5), "police2": "bebas"}]
    a_logo = q.get("logo") not in (None, "", "aucun")
    logos = [{}] + ([{"logo_taille": round(lt * k, 1)} for k in (0.8, 0.6)] if a_logo else [])
    led = q.get("lumiere") not in (None, "", "aucune")
    zero = {"logo_dx": 0.0, "logo_dy": 0.0, "texte_dx": 0.0, "texte_dy": 0.0}
    places = [{}]
    if q["objet"] == "carte" and q.get("nfc_mode") == "double":       # Bi Tag : texte sur toute la largeur, icone dessous a droite
        places += [{"icone_taille": 16}] + [{"icone_taille": 16, "nfc_x": 24.0, "nfc_y": y, "texte_pos": "hg", "texte_align": "gauche",
                                           "logo_pos": "bg", "motif": "aucun", "bande": "aucune", **zero} for y in (-3.0, -1.0)]
    elif q["objet"] == "carte" and led:                               # les ondes ajourees ne traversent jamais un texte
        places += [{"nfc_x": x, "nfc_y": y, "bande": "aucune", "texte_pos": t, "texte_align": "gauche", **zero}
                   for t in ("hg", "g", "bg") for x, y in ((24.0, -8.0), (24.0, 0.0), (24.0, 8.0), (27.0, 3.0))]
    elif q["objet"] == "carte" and a_logo and q.get("logo_face") != "verso":    # logo a cote du texte : moins haut
        places += [{"logo_pos": "g", "texte_pos": "d", **zero}, {"logo_pos": "d", "texte_pos": "g", "texte_align": "gauche", **zero}]
    elif q["objet"] == "carte":
        places += [{"texte_pos": t, "texte_align": "gauche", **zero} for t in ("hg", "g", "bg")]
    elif q["objet"] == "support" and a_logo:                          # tablette : logo en haut, textes centres dessous
        places += [{"logo_pos": "h", "texte_pos": "b", "texte_align": "centre", "bande": "aucune", "cadre": "aucun", "motif": "aucun",
                    "marge": min(float(q.get("marge") or 4.0), m), **zero} for m in (4.0, 3.0)]
    elif q["objet"] == "porte_cle":                                   # nom long : porte-cle un peu plus large, jamais le nom coupe
        l, h = float(q.get("largeur") or 0), float(q.get("hauteur") or 0)
        ronde = q.get("forme") in ("cercle", "medaille", "hexagone", "goutte", "bouclier")
        if l and h:
            places += [{"largeur": round(l * k, 1), **({"hauteur": round(h * k, 1)} if ronde else {})} for k in (1.12, 1.25, 1.4, 1.6)]
        # nom vraiment long (pack : le nom de la carte va aussi sur le porte-cle) : forme rectangulaire, a la longueur du nom
        _, rl, rh, ra, rt = cn.FORMES["rectangle"]
        places += [{"forme": "rectangle", "largeur": float(x), "hauteur": rh, "anneau": ra, "anneau_type": rt} for x in (rl, 76, 86, 96)]
    if q["objet"] == "carte" and q.get("nfc_mode") != "double" and not led:
        # dernier recours, toujours possible si chaque ligne tient en largeur : tout centre, logo en haut, ni bande, ni cadre, ni motif
        nu = {"logo_pos": "h", "logo_face": "recto", "logo_rendu": "relief", "texte_align": "centre", "texte_angle": 0, "texte_filet": 0,
              "bande": "aucune", "cadre": "aucun", "marge": min(float(q.get("marge") or 3.5), 3.0), **zero,
              **({"motif": "aucun"} if q.get("motif_face", "recto") == "recto" else {})}
        places += [{**nu, "texte_pos": t} for t in (("b", "c") if a_logo else ("c", "b"))]
    puce = q.get("nfc_mode") in ("noyee", "double", "dessous")
    seul_qr = all("qr code" in x.lower() for x in df)
    def chercher(qrs, textes):
        laid = None
        for qr in qrs:
            for pl in places:
                for lo in logos:
                    for tx in textes:
                        essai = {**q, **qr, **pl, **lo, **tx}
                        if essai == q:
                            continue
                        de = defauts(essai)
                        if not de:
                            return essai, None
                        if laid is None and de[0].startswith("~"):
                            laid = essai
        return None, laid
    bon, laid = chercher([] if seul_qr and puce else [{}], textes)
    if bon:
        return bon
    moindre = moindre or laid
    if moindre is None and not seul_qr:                          # refuse d'un cheveu : textes 10 % sous le minimum, plutot qu'une commande payee
        bon, laid = chercher([{}], [{**t, "texte_souple": 0.9} for t in textes[-2:]])     # impossible a fabriquer
        if bon or laid:
            return bon or laid
    if puce and q.get("qr"):
        bon, laid = chercher([{"qr": 0}], textes)
        if bon:
            return bon
        moindre = moindre or laid
    return moindre or q


def params_souvenir(cn, d: dict) -> dict:
    """Carte souvenir (particuliers) : modele, 3 lignes, lien, police et couleurs. Changement de bobine a la main."""
    cle = str(d.get("souvenir") or "")
    if cle not in cn.SOUV.MODELES:
        raise ValueError(f"carte souvenir : modèle inconnu « {cle} »")
    q = {**{k: d[k] for k in ("nom", "ligne2", "ligne3", "lien", "nfc_forme", "nfc_taille", "nfc_epaisseur") if k in d},
         "objet": "souvenir", "souvenir": cle, "qr": 1, "couleurs": "hauteur", "apercu": False,
         "qr_clair": qr_clair_de(*couleurs_de(d))}
    if d.get("police") and d.get("police") != d.get("police_defaut"):
        q["police"] = d["police"]
    q["largeur"], q["hauteur"] = cn.SOUV.MODELES[cle]["dims"]      # rangement sur le plateau
    return q


def luminance(hexa: str) -> float:
    """Luminance relative (0 noir, 1 blanc) d'une couleur #rrggbb."""
    h = (hexa or "#000000").lstrip("#")
    if len(h) != 6:
        return 0.0
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def qr_clair_de(fond: str, accent: str) -> str:
    """« corps » si la couleur du fond est la plus claire, sinon « decor » (reglage qr_clair du moteur)."""
    return "corps" if luminance(fond) >= luminance(accent) else "decor"


def contraste(a: str, b: str) -> float:
    """Rapport de contraste (1 a 21) entre deux couleurs : un QR se lit bien au-dessus de ~3."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def finitions_de(d: dict) -> list:
    """Finitions de filament choisies sur la boutique -> parametre `finitions` du rendu (soie, mat, paillete, multicolore)."""
    out = []
    for k in ("fond", "accent"):
        c = (d.get("couleurs_filament") or {}).get(k) or {}
        f = {"unie": "pla", "mate": "mat"}.get(c.get("finition"), c.get("finition") or "pla")
        out.append(["multicolore", c.get("degrade") or [c.get("hex", "#808080")], c.get("mode") or "degrade"]
                   if f == "multicolore" else f)
    return out


def logo_local(client: "Client", d: dict, dossier_images) -> dict:
    """Logo du client (carte Pro) : telecharge depuis la boutique et depose dans data/images/<id>.img (format du moteur)."""
    up = d.get("logo_upload")
    if not up:
        return d
    data = client.telecharger(f"/api/atelier/fichiers/{up}")
    ident = hashlib.sha256(data).hexdigest()[:12]
    from pathlib import Path
    f = Path(dossier_images) / f"{ident}.img"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return {**d, "logo_image_local": ident}


def articles(d: dict, quantite: int = 1) -> list[tuple[dict, int, str]]:
    """Ce qu'il faut fabriquer pour une commande : [(reglages, nombre, libelle)].
    Pack : chaque article du pack (meme design) ; equipe : un exemplaire par nom ; sinon : l'objet x quantite."""
    if d.get("pack"):
        out = []
        for it in d["pack"]:
            v = {**d, "objet": it.get("objet", "carte"), "sans_nfc": bool(it.get("sansNfc")), "pack": None}
            if it.get("surface") == "lisse":
                v["finition"] = "grave"
            if v["objet"] != "carte":
                v["face_plateau"] = False
                v.pop("format", None)
                if not v["sans_nfc"]:       # le QR de secours est sur la carte du pack ; porte-cle et support : la puce
                    v["qr"] = 0             # suffit (le QR n'y tient pas toujours : objet refuse = commande infabricable)
            out.append((v, int(it.get("quantite") or 1) * max(1, quantite), it.get("libelle") or v["objet"]))
        return out
    noms = [n for n in (d.get("noms") or []) if n]
    if noms:
        out = [({**d, "nom": n, "noms": []}, 1, n) for n in noms[:quantite]]
        reste = quantite - len(out)
        if reste > 0:
            out.append(({**d, "noms": []}, reste, d.get("nom") or ""))
        return out
    return [(d, max(1, quantite), d.get("nom") or "")]


def couleurs_de(d: dict) -> tuple[str, str]:
    c = d.get("couleurs_filament") or {}
    return (c.get("fond", {}).get("hex", "#1d1d1f"), c.get("accent", {}).get("hex", "#ff6410"))


# ------------------------------------------------------------------ objets Creation 3D d'une commande
def _rgb(h: str):
    h = (h or "#000000").lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else (0, 0, 0)


def bobine_proche(bobines: list, hexa: str, atelier: str | None = None) -> str:
    """Bobine de l'atelier (restante) la plus proche de la couleur voulue ; '' si aucune."""
    cand = [b for b in bobines or [] if (b.get("restant_g") or 0) > 0 and (not atelier or b.get("atelier") in (None, atelier))]
    if not cand:
        return ""
    c = _rgb(hexa)
    return min(cand, key=lambda b: math.dist(_rgb(b.get("couleur")), c)).get("id", "")


def objets_creation3d(generes: list, q: dict, impression: dict | None, quantite: int, largeur: float,
                      bobines: list, couleurs: tuple[str, str], atelier: str | None, nom: str, y: float = 0.0) -> list:
    """Objets d'un projet Creation 3D (meme forme que web/c3d.js, type gen_carte_nfc : regenerable, pause NFC).
    generes : objets rendus par /api/c3d/generer (le 1er = corps, les suivants = decor couleur 2).
    Les exemplaires sont alignes sur le plateau (pas = largeur + 6 mm), 12 au plus."""
    b_corps = bobine_proche(bobines, couleurs[0], atelier)
    b_decor = bobine_proche(bobines, couleurs[1], atelier) or b_corps
    out = []
    n = max(1, min(int(quantite or 1), 12))
    pas = float(largeur or 60) + 6.0
    for k in range(n):
        lot = "nfc" + uuid.uuid4().hex[:6]
        tx = (k - (n - 1) / 2) * pas
        matrice = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, round(tx, 3), round(y, 3), 0, 1]   # colonnes (three.js) : x, y
        for i, g in enumerate(generes):
            role = "corps" if i == 0 else "details"
            out.append({"id": "o" + uuid.uuid4().hex[:5], "nom": nom if i == 0 else nom + " : décor (couleur 2)",
                        "type": "gen_carte_nfc",
                        "params": {**q, "_lot": lot, "_role": role, "_impression": impression},
                        "fichier": g["fichier"], "trou": False, "bobine": b_corps if i == 0 else b_decor,
                        "matrice": matrice, "enfants": None})
    return out


# ------------------------------------------------------------------ tournees postales : cartes offertes
_METIERS = [   # mots du metier du prospect (texte libre) -> modele de carte du moteur (cartes_nfc_modeles)
    ("coiffure", "coiff barb esth institut beaut ongl manucur maquill spa tatou"),
    ("mecanique", "garag mecan auto carross pneu moto contr"),
    ("avocat", "avocat notair juris huissier comptab expert-compt"),
    ("immobilier", "immobil agence immo mandatair syndic"),
    ("restaurant", "restau traiteur boulang patiss boucher charcut caf bar pizz brasser chocolat fromag epicer trait cuisin glac"),
    ("btp", "plomb electric macon menuis peintr couvr chauff carrel serrur btp batiment artisan charpent plaqu vitri"),
    ("sante", "kine osteo infirm medec dent pharma sante podo psych sophro naturo opticien orthop veterin"),
    ("photo", "photo graphi video studio imprim"),
    ("coach", "coach sport fitness yoga pilates danse salle"),
    ("tech", "informat consult tech digital web numer"),
    ("fleuriste", "fleur paysag jardin"),
    ("architecte", "architect decor design interieur"),
]


def modele_du_metier(metier: str, connus=None) -> str:
    """Modele par defaut du metier (texte libre de la prospection) ; « commerce » si aucun mot ne correspond."""
    import unicodedata
    m = unicodedata.normalize("NFD", str(metier or "").lower())
    m = "".join(ch for ch in m if unicodedata.category(ch) != "Mn")
    for cle, mots in _METIERS:
        if (connus is None or cle in connus) and any(w in m for w in mots.split()):
            return cle
    return "commerce"


BLOQUANTS = ("chevauche", "trop grand pour tenir", "dépasse", "illisible", "hors de la carte", "pas généré",
             "ne tient pas")


TEXTE_MIN = 4.0      # mm : en dessous, plus lisible a l'impression (retour d'impression du 10/12)


def defauts(remarques) -> list:
    """Remarques du moteur qui signalent une carte RATEE (chevauchement, texte qui ne tient pas...) : jamais imprimee.
    « ... pour laisser le texte lisible sans chevauchement » est une correction faite, pas un defaut."""
    return [r for r in remarques or [] if any(m in r.lower().replace("sans chevauchement", "") for m in BLOQUANTS)]


ECART_VISUEL = {"logo": 2.0, "cadre": 1.5}   # mm d'air autour du texte : a 0,6 mm (regle du moteur) ils semblent colles
_VERROU_ELEMENTS = __import__("threading").Lock()


def ecarts_trop_justes(cn, q) -> list:
    """Le texte colle-t-il au logo ou au cadre ? Mesure sur les elements poses par le moteur (meme face)."""
    pris = {}
    with _VERROU_ELEMENTS:
        orig = cn._elements

        def capte(*a, **k):
            r = orig(*a, **k)
            pris["els"] = r[0]
            return r
        cn._elements = capte
        try:
            cn.construire(cn.reglages(q))
        finally:
            cn._elements = orig
    els, out = pris.get("els") or [], []
    for i, a in enumerate(els):
        for b in els[i + 1:]:
            if a.face == b.face and "texte" in (a.nom, b.nom) and {a.nom, b.nom} & {"logo", "cadre"}:
                d = a.poly.distance(b.poly)
                autre = b.nom if a.nom == "texte" else a.nom
                if d < ECART_VISUEL[autre]:
                    fr = lambda v: f"{v:.1f}".replace(".", ",")
                    out.append(f"Le texte est à {fr(d)} mm du {autre} ({a.face}) : il semble collé "
                               f"(au moins {fr(ECART_VISUEL[autre])} mm).")
    return out


NOIR_SHW, ORANGE_SHW = "#1d1d1f", "#ff6410"    # couleurs de marque : TOUTES les cartes offertes d'une tournee
MARQUE = "shw3d.pro"


def params_carte_postale(cn, mo, carte: dict, lignes: int = 3, cadre: bool = True, dispo=("g", "d")) -> dict:
    """Carte offerte d'une tournee : style du modele du metier (police, cadre) mais couleurs SHW3D pour tout le plateau
    (corps NOIR, decor ORANGE : une seule bobine a la fois, UNE pause de couleur au meme niveau pour toutes les
    cartes), sans logo. Recto : nom, metier, ville + QR en fenetre vers SON lien court (QR au recto : un seul
    changement de couleur). Verso : symbole sans contact et « shw3d.pro » en petit sur le bord bas. Jamais « demo ».
    lignes : 3 = nom + metier + ville, 2 = nom + metier, 1 = nom seul. dispo : (texte, QR) ; ("hg", "bd") = nom sur
    toute la largeur en haut, QR en bas a droite (noms longs)."""
    modele = modele_du_metier(carte.get("metier"), mo.tous())
    metier = str(carte.get("metier") or "").split("/")[0].strip()[:28]
    ident = {"objet": "carte", "nom": str(carte.get("entreprise") or "")[:40],
             "ligne2": metier[:1].upper() + metier[1:] if lignes >= 2 else "",
             "ligne3": str(carte.get("ville") or "")[:40] if lignes >= 3 else "", "lien": carte["lien"]}
    q = mo.appliquer(ident, modele, cn.defauts("carte"))
    q.update(qr=1, couleurs="hauteur", qr_face="recto", qr_pos=dispo[1], qr_clair=qr_clair_de(NOIR_SHW, ORANGE_SHW),
             logo="aucun", logo_picto="", texte_face="recto", texte_pos=dispo[0], texte_align="gauche",
             icone="verso", icone_pos="b", appel=MARQUE, motif="aucun", bande="aucune", apercu=False,
             texte_dx=0.0, texte_dy=0.0, qr_dx=0.0, qr_dy=0.0, texte_lignes=lignes)   # decalages du modele : autre mise en page
    if not cadre:
        q["cadre"] = "aucun"
    return q


def carte_postale_sure(cn, mo, carte: dict) -> tuple[dict, list, list]:
    """Reglages d'une carte offerte SANS defaut (remarque bloquante du moteur, element non genere, texte colle).
    Essais dans l'ordre : garder toutes les lignes et le style, puis taille, police, cadre, enfin moins de lignes.
    Renvoie (reglages, remarques, defauts) ; defauts non vide = carte a corriger, jamais mise sur un plateau."""
    meilleur = None
    base = float(params_carte_postale(cn, mo, carte, 1).get("texte_taille") or 5.0)
    tailles = [base] + [t for t in (4.6, TEXTE_MIN) if t < base]
    essais = [(n, t, pol, cad, dp) for n in (3, 2, 1) for dp in (("g", "d"), ("hg", "bd")) for cad in (True, False)
              for pol in (False, True) for t in tailles]
    for n, t, pol, cad, dp in essais:
        q = params_carte_postale(cn, mo, carte, n, cad, dp)
        q["texte_taille"] = t
        if pol and q.get("police2"):
            q["police"] = q["police2"]
        try:
            inf = cn.infos(q)
            rem = inf.get("remarques") or []
            # bloquants du moteur (texte qui sort ou colle : export refuse) + ce qu'il ne bloque pas encore pour une
            # carte offerte (QR non genere, element qui ne tient pas) + l'air autour du texte
            df = list(dict.fromkeys((inf.get("bloquants") or []) + defauts(rem))) or ecarts_trop_justes(cn, q)
            if not df and not inf.get("qr"):
                df = ["QR absent de la carte"]
            imp = inf.get("impression") or {}
            if not df and len(imp.get("changement_couleur_z") or []) != 1:
                df = [f"{len(imp.get('changement_couleur_z') or [])} changements de couleur (une seule pause attendue)"]
        except Exception as e:                    # un essai qui fait echouer le moteur ne sort jamais : essai suivant
            rem, df = [], [f"le moteur a échoué sur cet essai ({type(e).__name__})"]
        if not df:
            return q, rem, df
        if meilleur is None or len(df) < len(meilleur[2]):     # a defaut : l'essai le moins mauvais, signale
            meilleur = (q, rem, df)
    return meilleur


def plateaux(n: int, largeur: float, hauteur: float, volume=(220.0, 215.0), marge: float = 8.0, pas: float = 6.0):
    """Repartit n cartes sur des plateaux (K2 SE : 220 x 215 mm) : [[(x, y), ...], ...] centres sur le plateau.
    Garde l'orientation qui loge le plus de cartes (cartes tournees de 90 degres si c'est mieux : rot=True)."""
    def grille(w, h):
        cols = max(1, int((volume[0] - 2 * marge + pas) // (w + pas)))
        rangs = max(1, int((volume[1] - 2 * marge + pas) // (h + pas)))
        return cols, rangs
    c1, r1 = grille(largeur, hauteur)
    c2, r2 = grille(hauteur, largeur)
    rot = c2 * r2 > c1 * r1
    cols, rangs = (c2, r2) if rot else (c1, r1)
    w, h = (hauteur, largeur) if rot else (largeur, hauteur)
    par = cols * rangs
    out = []
    for debut in range(0, max(0, n), par):
        k = min(par, n - debut)
        cl, rg = min(cols, k), math.ceil(k / cols)
        pos = []
        for i in range(k):
            ci, ri = i % cols, i // cols
            pos.append((round((ci - (cl - 1) / 2) * (w + pas), 2), round(((rg - 1) / 2 - ri) * (h + pas), 2)))
        out.append(pos)
    return out, rot, par


def pauses_plateau(impressions: list, bobines: tuple | None = None) -> list:
    """Pauses manuelles d'un plateau, dans l'ordre de hauteur : poses (puce NFC...) et changements de filament.
    Les cartes d'un plateau partagent les memes hauteurs ; des hauteurs differentes donnent des pauses distinctes."""
    vues = {}
    for imp in impressions:
        for pz in (imp or {}).get("pauses") or []:
            z = round(float(pz["z_mm"]), 2)
            t = "couleur" if pz.get("type") == "couleur" else "pose"     # changements de bobine explicites (QR verso)
            vues.setdefault((t, z), {"z_mm": z, "type": t, "quoi": pz.get("objet") or "insert",
                                     "message": pz.get("message") or ""})
        for z in (imp or {}).get("changement_couleur_z") or []:
            z = round(float(z), 2)
            vues.setdefault(("couleur", z), {"z_mm": z, "type": "couleur", "quoi": "changement de bobine",
                                             "message": "Pause : décharge la bobine, charge l'autre couleur, purge, "
                                                        "puis Reprendre. Tout ce qui est au-dessus sort dans cette couleur."})
    out = sorted(vues.values(), key=lambda x: (x["z_mm"], x["type"] != "pose"))
    n = 0
    for i, p in enumerate(out, 1):
        p["ordre"] = i
        if p["type"] == "couleur":
            n += 1
            p["quoi"] = f"changement de bobine n° {n}"
            if bobines and len(bobines) == 2 and sum(x["type"] == "couleur" for x in out) == 1:
                p["quoi"] += f" : bobine {bobines[0]} -> bobine {bobines[1]}"
                p["message"] = (f"Pause : retire la bobine {bobines[0]}, charge la bobine {bobines[1]}, purge jusqu'à "
                                f"la bonne couleur, puis Reprendre. Commence l'impression avec la bobine {bobines[0]}.")
    return out


def objets_plateau(generes: list, q: dict, impression: dict | None, x: float, y: float, rot: bool,
                   bobines: list, couleurs: tuple[str, str], atelier: str | None, nom: str) -> list:
    """Objets Creation 3D d'UNE carte posee en (x, y) (tournee de 90 degres si rot) : meme forme que objets_creation3d."""
    b_corps = bobine_proche(bobines, couleurs[0], atelier)
    b_decor = bobine_proche(bobines, couleurs[1], atelier) or b_corps
    lot = "nfc" + uuid.uuid4().hex[:6]
    m = ([0, 1, 0, 0, -1, 0, 0, 0] if rot else [1, 0, 0, 0, 0, 1, 0, 0]) + [0, 0, 1, 0, round(x, 3), round(y, 3), 0, 1]
    return [{"id": "o" + uuid.uuid4().hex[:5], "nom": nom if i == 0 else nom + " : décor (couleur 2)", "type": "gen_carte_nfc",
             "params": {**q, "_lot": lot, "_role": "corps" if i == 0 else "details", "_impression": impression},
             "fichier": g["fichier"], "trou": False, "bobine": b_corps if i == 0 else b_decor,
             "matrice": m, "enfants": None} for i, g in enumerate(generes)]


def png_vers_jpeg(chemin, qualite: int = 86) -> bytes:
    from PIL import Image
    im = Image.open(chemin)
    if im.mode in ("RGBA", "LA"):
        fond = Image.new("RGB", im.size, (255, 255, 255))
        fond.paste(im, mask=im.split()[-1])
        im = fond
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=qualite, optimize=True)
    return b.getvalue()
