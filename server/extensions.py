"""Charge les extensions de server/ext/ : chaque module qui expose monter(app, ctx) declare ses routes.
Une extension qui plante au chargement n'empeche pas l'application de demarrer : l'erreur est visible sur /api/extensions."""
from __future__ import annotations

import importlib
import pkgutil
import traceback
from types import SimpleNamespace

ETAT = {"chargees": [], "erreurs": {}}


def charger(app, **contexte):
    from server import ext
    ctx = SimpleNamespace(**contexte)
    for m in sorted(pkgutil.iter_modules(ext.__path__), key=lambda x: x.name):
        if m.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"server.ext.{m.name}")
            if hasattr(mod, "monter"):
                mod.monter(app, ctx)
                ETAT["chargees"].append(m.name)
        except Exception:
            ETAT["erreurs"][m.name] = traceback.format_exc()[-1500:]

    @app.get("/api/extensions")
    def extensions():
        return ETAT
    return ctx
