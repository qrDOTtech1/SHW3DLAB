"""MODELE APPRIS des reglages : prevoit reussite, note et ecart de temps d'une impression a partir des traits de la
piece et des reglages, puis explore des centaines de combinaisons DANS LES BORNES SURES (reglages.BORNES) autour des
reglages des regles et garde la meilleure pour chaque qualite.

S'active seulement au-dela de SEUIL impressions notees PAR MODELE DE MACHINE (et s'il y a au moins une reussite ET un
echec) ; sinon `actif` est False et les regles s'appliquent seules. Moteur : XGBoost s'il est installe, sinon
GradientBoosting de scikit-learn, sinon un gradient boosting d'arbres ecrit ici en numpy (le venv de 3DLAB n'a ni l'un ni
l'autre : aucune installation imposee sur les postes).
"""
from __future__ import annotations

import random

import numpy as np

from atelier.impression import reglages as R

SEUIL = 25
TRAITS = ("hauteur_mm", "volume_cm3", "surface_cm2", "surface_plateau_cm2", "contact_pct", "elancement",
          "surplombs_cm2", "surplombs_pct", "ponts_cm2", "epaisseur_min_mm", "parois_fines_pct", "petits_details_pct")
REGL = ("couche_mm", "parois", "dessus", "dessous", "remplissage_pct", "vitesse_facteur", "bordure_mm")
MOTIFS = R.BORNES["motif"]
SUPPORTS = R.BORNES["supports"]

try:                                                    # pragma: no cover - depend du poste
    import xgboost as _xgb
    MOTEUR = "xgboost"
except Exception:
    _xgb = None
    try:
        import sklearn.ensemble  # noqa: F401
        MOTEUR = "sklearn"
    except Exception:
        MOTEUR = "numpy"


# ------------------------------------------------------------------ repli numpy : gradient boosting d'arbres
class _Arbre:
    """Arbre de regression (profondeur limitee, seuils aux quantiles) ajuste sur des residus."""

    def __init__(self, profondeur=3, feuille_min=4):
        self.p, self.fm = profondeur, feuille_min

    def fit(self, X, g):
        self.n = self._construire(X, g, 0)
        return self

    def _construire(self, X, g, d):
        if d >= self.p or len(g) < 2 * self.fm:
            return float(g.mean())
        meilleur, base = None, ((g - g.mean()) ** 2).sum()
        for j in range(X.shape[1]):
            col = X[:, j]
            for s in np.unique(np.quantile(col, [0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9])):
                gauche = col <= s
                ng = gauche.sum()
                if ng < self.fm or len(g) - ng < self.fm:
                    continue
                a, b = g[gauche], g[~gauche]
                gain = base - ((a - a.mean()) ** 2).sum() - ((b - b.mean()) ** 2).sum()
                if meilleur is None or gain > meilleur[0]:
                    meilleur = (gain, j, s, gauche)
        if meilleur is None or meilleur[0] <= 1e-12:
            return float(g.mean())
        _, j, s, gauche = meilleur
        return (j, s, self._construire(X[gauche], g[gauche], d + 1), self._construire(X[~gauche], g[~gauche], d + 1))

    def predict(self, X):
        out = np.empty(len(X))
        for i, x in enumerate(X):
            n = self.n
            while isinstance(n, tuple):
                n = n[2] if x[n[0]] <= n[1] else n[3]
            out[i] = n
        return out


class _GB:
    def __init__(self, classif, n=80, lr=0.15, profondeur=3):
        self.classif, self.n, self.lr, self.prof = classif, n, lr, profondeur

    def fit(self, X, y):
        y = np.asarray(y, float)
        if self.classif:
            p = min(max(y.mean(), 1e-3), 1 - 1e-3)
            self.f0 = float(np.log(p / (1 - p)))
        else:
            self.f0 = float(y.mean())
        f = np.full(len(y), self.f0)
        self.arbres = []
        for _ in range(self.n):
            r = y - (1 / (1 + np.exp(-f)) if self.classif else f)
            a = _Arbre(self.prof).fit(X, r)
            f += self.lr * a.predict(X)
            self.arbres.append(a)
        return self

    def _brut(self, X):
        return self.f0 + self.lr * sum(a.predict(X) for a in self.arbres)

    def predict(self, X):
        return self._brut(X)

    def predict_proba(self, X):
        p = 1 / (1 + np.exp(-self._brut(X)))
        return np.column_stack([1 - p, p])


def vecteur(traits: dict, r: dict) -> list:
    v = [float(traits.get(k) if traits.get(k) is not None else 0.0) for k in TRAITS]
    v += [float(r.get(k, 0) or 0) for k in REGL]
    v += [1.0 if r.get("motif") == m else 0.0 for m in MOTIFS]
    v += [1.0 if r.get("supports") == s else 0.0 for s in SUPPORTS]
    v += [1.0 if r.get("lissage") else 0.0, 1.0 if r.get("premiere_couche_lente") else 0.0]
    return v


def _classif():
    if _xgb is not None:
        return _xgb.XGBClassifier(n_estimators=150, max_depth=4, learning_rate=0.08, eval_metric="logloss")
    if MOTEUR == "numpy":
        return _GB(True)
    from sklearn.ensemble import GradientBoostingClassifier
    return GradientBoostingClassifier(n_estimators=150, max_depth=3, learning_rate=0.08, random_state=0)


def _regress():
    if _xgb is not None:
        return _xgb.XGBRegressor(n_estimators=150, max_depth=4, learning_rate=0.08)
    if MOTEUR == "numpy":
        return _GB(False)
    from sklearn.ensemble import GradientBoostingRegressor
    return GradientBoostingRegressor(n_estimators=150, max_depth=3, learning_rate=0.08, random_state=0)


class Modele:
    def __init__(self, modele_machine: str, seuil: int = SEUIL):
        self.machine = modele_machine
        self.seuil = seuil
        self.n = 0
        self.actif = False
        self.raison = "pas encore entraîné"
        self._reussite = self._note = self._temps = None

    def entrainer(self, impressions: list) -> "Modele":
        L = [x for x in impressions if x.get("modele") == self.machine and x.get("retour")]
        self.n = len(L)
        if self.n < self.seuil:
            self.actif, self.raison = False, f"{self.n}/{self.seuil} impressions notées sur cette machine : règles seules"
            return self
        X = np.array([vecteur(x["traits"], x["reglages"]) for x in L], float)
        y = np.array([1 if x["retour"]["reussie"] else 0 for x in L])
        if len(set(y)) < 2:
            self.actif, self.raison = False, "toutes les impressions ont le même résultat : rien à apprendre encore"
            return self
        self._reussite = _classif().fit(X, y)
        notes = [(v, x["retour"]["note"]) for v, x in zip(X, L) if x["retour"].get("note")]
        if len(notes) >= max(8, self.seuil // 3):
            self._note = _regress().fit(np.array([a for a, _ in notes]), np.array([b for _, b in notes], float))
        tps = [(v, x["retour"]["temps_reel_s"] / max(x["estimation"]["temps_s"], 1)) for v, x in zip(X, L)
               if x["retour"].get("temps_reel_s") and (x.get("estimation") or {}).get("temps_s")]
        if len(tps) >= 8:
            self._temps = _regress().fit(np.array([a for a, _ in tps]), np.array([b for _, b in tps], float))
        self.actif, self.raison = True, f"modèle {MOTEUR} entraîné sur {self.n} impressions"
        return self

    def predire(self, traits: dict, r: dict) -> dict:
        v = np.array([vecteur(traits, r)], float)
        p = float(self._reussite.predict_proba(v)[0][1])
        note = float(self._note.predict(v)[0]) if self._note is not None else 1 + 4 * p
        return {"p_reussite": p, "note": min(max(note, 1.0), 5.0)}

    def correction_temps(self, traits: dict, r: dict) -> float:
        if self._temps is None:
            return 1.0
        return float(min(max(self._temps.predict(np.array([vecteur(traits, r)], float))[0], 0.5), 2.0))

    def candidats(self, base: dict, n: int = 400, graine: int = 0) -> list:
        """n combinaisons autour de `base`, toutes bornees. La hauteur de couche reste celle de la qualite."""
        rnd = random.Random(graine)
        out = [dict(base)]
        for _ in range(n - 1):
            c = dict(base)
            c["parois"] = base["parois"] + rnd.randint(-1, 2)
            c["dessus"] = base["dessus"] + rnd.randint(-1, 2)
            c["dessous"] = base["dessous"] + rnd.randint(-1, 2)
            c["remplissage_pct"] = base["remplissage_pct"] * rnd.choice([0.6, 0.8, 1, 1, 1.3, 1.7, 2.5])
            c["vitesse_facteur"] = base["vitesse_facteur"] * rnd.choice([0.6, 0.75, 0.9, 1, 1, 1.1])
            c["bordure_mm"] = rnd.choice([base["bordure_mm"], 0.0, 3.0, 5.0, 8.0])
            c["supports"] = rnd.choice([base["supports"]] * 3 + list(SUPPORTS))
            c["motif"] = rnd.choice([base["motif"]] * 3 + list(MOTIFS))
            c["premiere_couche_lente"] = rnd.choice([base["premiere_couche_lente"], True])
            out.append(R.borner(c))
        return out

    def choisir(self, traits: dict, base: dict, n: int = 400) -> dict | None:
        """Meilleure combinaison : reussite d'abord, puis note, puis temps (a reussite egale on prefere plus court)."""
        if not self.actif:
            return None
        cands = self.candidats(base, n)
        X = np.array([vecteur(traits, c) for c in cands], float)
        p = self._reussite.predict_proba(X)[:, 1]
        notes = self._note.predict(X) if self._note is not None else 1 + 4 * p
        temps = np.array([R.estimer(traits, c)["temps_s"] for c in cands], float)
        score = 3.0 * p + 0.4 * np.clip(notes, 1, 5) - 0.3 * temps / max(temps.max(), 1)
        i = int(np.argmax(score))
        return {"reglages": cands[i], "p_reussite": float(p[i]), "note": float(np.clip(notes[i], 1, 5)),
                "explores": len(cands), "p_base": float(p[0])}


_CACHE: dict = {}


def pour_machine(modele_machine: str, impressions: list) -> Modele:
    """Modele entraine, mis en cache tant que le nombre d'impressions notees ne change pas."""
    n = sum(1 for x in impressions if x.get("modele") == modele_machine and x.get("retour"))
    c = _CACHE.get(modele_machine)
    if c is None or c[0] != n:
        _CACHE[modele_machine] = (n, Modele(modele_machine).entrainer(impressions))
    return _CACHE[modele_machine][1]
