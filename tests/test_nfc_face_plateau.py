"""Cartes NFC : finition « recto contre le plateau » (texture carbone / PEI, idée des cartes du commerce de Hugo),
zone de silence du QR, anti-chevauchement des éléments.   python tests/test_nfc_face_plateau.py"""
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ICI))

from atelier.produits import cartes_nfc as cn  # noqa: E402

RES = []


def check(nom, ok, det=""):
    RES.append((nom, bool(ok)))
    print(("OK    " if ok else "ECHEC ") + nom, det)


# --- face contre le plateau : tout grave, piece retournee, pause et changement de couleur relus depuis le recto
for coul in ("une", "hauteur"):
    base = cn.generer({"objet": "carte", "couleurs": coul})
    fp = cn.generer({"objet": "carte", "couleurs": coul, "face_plateau": 1})
    ib, ip = base[0].metadata["infos"]["impression"], fp[0].metadata["infos"]["impression"]
    e = float(fp[0].bounds[1][2])
    check(f"[{coul}] carte retournee posee a z = 0, etanche", abs(fp[0].bounds[0][2]) < 1e-6 and all(m.is_watertight for m in fp),
          f"z {fp[0].bounds[0][2]:.3f} -> {e:.2f}")
    check(f"[{coul}] finition forcee « tout grave »", fp[0].metadata["infos"]["reglages"]["finition"] == "grave")
    check(f"[{coul}] orientation et pas de lissage", ip.get("orientation") == "face_plateau" and not ip.get("lissage_dessus"))
    pb = (ip.get("pauses") or [{}])[0].get("logement") or {}
    pg = (cn.generer({"objet": "carte", "couleurs": coul, "finition": "grave"})[0].metadata["infos"]["impression"]
          .get("pauses") or [{}])[0].get("logement") or {}
    check(f"[{coul}] logement de la pastille retourne (z_bas' = e - z_haut)", pb and pg
          and abs(pb["z_bas"] - (e - pg["z_haut"])) < 1e-3 and abs(pb["z_haut"] - (e - pg["z_bas"])) < 1e-3, f"{pg} -> {pb}")
    if coul == "hauteur":
        zc = (ip.get("changement_couleur_z") or [None])[0]
        check("[hauteur] changement de couleur au fond des gravures DEPUIS le recto (face couleur 1, lettres couleur 2)",
              zc is not None and 0 < zc < 1.0, str(zc))

# --- QR : zone de silence reservee (aucun element a moins de 4 modules)
inf = cn.infos({"objet": "carte", "qr": 1, "qr_face": "recto", "qr_pos": "d"})
check("QR genere avec la zone de silence (bilan present)", "qr" in inf, str(inf.get("qr")))

# --- anti-chevauchement : la carte par defaut n'a plus le logo sur le texte
inf = cn.infos({"objet": "carte"})
check("carte par defaut : logo et texte ne se chevauchent pas",
      not any("chevauche" in r or "touchait" in r for r in inf["remarques"]), str(inf["remarques"]))
inf = cn.infos({"objet": "carte", "police": "georgia_gras", "texte_taille": 3.0, "texte_lignes": 1, "logo_pos": "g",
                "texte_pos": "d"})
check("texte jamais reduit sous la taille lisible pour eviter le logo (c'est le logo qui cede ou le texte qui se decale)",
      inf["texte"][0]["capitales_mm"] >= 6.0 - 1e-6, str(inf["texte"]))

n = sum(1 for _, o in RES if o)
print(f"\n{n}/{len(RES)} OK")
sys.exit(0 if n == len(RES) else 1)
