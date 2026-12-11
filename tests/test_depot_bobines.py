"""Depot de bobines pour l'atelier d'un autre poste (Steven saisit les bobines achetees par Hugo) : visibles tout de
suite en lecture, integrees une seule fois au stock de l'atelier par son poste.   python tests/test_depot_bobines.py"""
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ICI))

from atelier.ateliers import modele as M  # noqa: E402

RES = []


def check(nom, ok, det=""):
    RES.append(bool(ok))
    print(("OK    " if ok else "ECHEC ") + nom, det)


with tempfile.TemporaryDirectory() as t:
    D = Path(t)
    b = lambda i, nom, c, cs=None: {"id": i, "nom": nom, "matiere": "PLA", "couleur": c, **({"couleurs": cs} if cs else {}),
                                    "restant_g": 1000, "initial_g": 1000, "prix_kg": 20.0}
    n = M.deposer_bobines(D, "hugo", [b("h1", "PLA blanc", "#f4f2ee"), b("h2", "Bicolore", "#7a1f26", ["#d7263d", "#1d1d1f"])], "SUPER")
    check("2 bobines deposees", len(n) == 2)
    st = M.stock_atelier(D, "hugo")
    check("visibles tout de suite dans le stock publie de Hugo (lecture)", len(st["bobines"]) == 2 and not st["editable"], st["texte"])
    check("bicolore : ses 2 couleurs gardees", any(x.get("couleurs") == ["#d7263d", "#1d1d1f"] for x in st["bobines"]))
    n2 = M.deposer_bobines(D, "hugo", [b("h1", "PLA blanc", "#f4f2ee")], "SUPER")
    check("redeposer la meme bobine : pas de doublon", n2 == [] and len(M.stock_atelier(D, "hugo")["bobines"]) == 2)
    etat = {"bobines": [{"id": "b1", "nom": "PLA noir", "atelier": "hugo", "restant_g": 500}]}
    k = M.importer_depot(D, etat, "hugo")
    check("poste de Hugo : 2 bobines integrees a SON stock", k == 2 and len(etat["bobines"]) == 3
          and all(x.get("atelier") == "hugo" for x in etat["bobines"]))
    check("import une seule fois (2e demarrage : rien)", M.importer_depot(D, etat, "hugo") == 0 and len(etat["bobines"]) == 3)
    etat_s = {"bobines": []}
    check("le poste de Steven n'importe pas les bobines de Hugo", M.importer_depot(D, etat_s, "steven") == 0 and not etat_s["bobines"])
    M.publier_stock(D, etat, "hugo", "HUGO-PC")
    check("publication par le poste de Hugo : stock complet (3 bobines, couleurs gardees)",
          len(M.stock_atelier(D, "hugo")["bobines"]) == 3
          and any(x.get("couleurs") for x in M.stock_atelier(D, "hugo")["bobines"]))

print(f"\n{sum(RES)}/{len(RES)} OK")
sys.exit(0 if all(RES) else 1)
