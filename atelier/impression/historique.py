"""HISTORIQUE DES IMPRESSIONS : une ligne par impression lancee depuis l'application, en agregeant ce qui existe deja.

    journal  (<DATA>/impression_journal.json)   preparation, lancement (options, calibration), pause, reprise, annulation
    suivi    (<DATA>/impression_suivi.json)      debut, fin, issue terminee/arretee, grammes deduits, photo de fin
    collecte (data/bases/reglages_impression)   qualite, reglages, retour de l'utilisateur (reussie / ratee + raison / note)
    galerie  (cartes des fichiers tranches)      temps et grammes prevus, matiere, couleurs, produit

TEMPS : temps_reel_s = debut -> fin (horloge murale), decoupe en
    temps_machine_s   impression hors pauses et calibration : c'est LUI qui compare au temps prevu (ecart, Rentabilite)
    temps_pause_s     attente humaine (pastille NFC, changement de fil) : mesuree par le suivi (phase lue a chaque etat),
                      sinon deduite des pause -> reprise du journal ; None = inconnue (pause prevue mais non chronometree)
    temps_calib_s     auto-test / nivellement vus pendant l'impression
GRAMMES : grammes_reels = decompte des bobines a la fin ; sinon grammes_fin du suivi (prevu x part imprimee, source
« prevu ») ; une impression sans fin vue n'a que ses grammes prevus.

Rien n'est ecrit ici : lecture pure (le panneau de suivi de l'onglet Impression et ses tests). Le rapprochement se fait
par (imprimante, fichier) et l'heure : un lancement du journal, la fiche du suivi qui a demarre dans les 2 min, le
retour de la collecte lance dans les 2 min. Une impression vue seulement par le suivi (journal tronque) garde sa ligne.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

FENETRE_S = 180.0
RESULTATS = {"reussie": "Réussie", "ratee": "Ratée", "annulee": "Annulée", "en_cours": "En cours",
             "a_noter": "Finie, à noter", "inconnue": "Fin non vue"}
_QUALITE = re.compile(r"_(?P<q>[a-z]+)\.gcode(?:\.3mf)?$")


def _num(v):
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def _ts(e: dict) -> float | None:
    if _num(e.get("ts")):
        return float(e["ts"])
    try:
        return datetime.strptime(str(e.get("t")), "%Y-%m-%d %H:%M:%S").timestamp()
    except (TypeError, ValueError):
        return None


def _proche(liste: list, iid, fichier, t: float, cle_t: str, pris: set):
    best, ecart = None, None
    for x in liste:
        if id(x) in pris or x.get("imprimante") != iid or x.get("fichier") != fichier:
            continue
        v = _num(x.get(cle_t))
        if v is None or abs(v - t) > FENETRE_S:
            continue
        if ecart is None or abs(v - t) < ecart:
            best, ecart = x, abs(v - t)
    if best is not None:
        pris.add(id(best))
    return best


def _cout_heure(couts: dict) -> float:
    c = couts or {}
    prix, vie = _num(c.get("machine_prix")) or 0.0, _num(c.get("machine_vie_h")) or 0.0
    kwh, w = _num(c.get("electricite_kwh")) or 0.0, _num(c.get("puissance_w")) or 0.0
    return (prix / vie if vie else 0.0) + kwh * w / 1000.0 + (_num(c.get("buse_eur_h")) or 0.0)


def construire(journal: list, suivi: dict, collecte: list, cartes: list, etat: dict | None = None,
               ateliers: dict | None = None, maintenant: float | None = None) -> list:
    """Toutes les impressions, de la plus recente a la plus ancienne. `journal` : entrees dans n'importe quel ordre.
    `ateliers` : {id imprimante: nom de l'atelier}."""
    etat, ateliers = etat or {}, ateliers or {}
    now = maintenant or time.time()
    J = sorted((e for e in journal or [] if isinstance(e, dict)), key=lambda e: _ts(e) or 0)
    fiches = [f for f in list((suivi or {}).get("fini") or []) + list(((suivi or {}).get("en_cours") or {}).values())
              if isinstance(f, dict)]
    cartes_i = {(c.get("job"), c.get("fichier")): c for c in cartes or [] if isinstance(c, dict)}
    cartes_f = {c.get("fichier"): c for c in cartes or [] if isinstance(c, dict)}
    bobines = {b.get("id"): b for b in etat.get("bobines") or [] if isinstance(b, dict)}
    cout_h = _cout_heure(etat.get("couts"))
    pris_f, pris_c = set(), set()

    bruts = []
    for e in J:
        if e.get("genre") == "lancement":
            t = _ts(e) or 0
            bruts.append({"lancement": e, "t": t, "imprimante": e.get("imprimante"), "fichier": e.get("fichier"),
                          "job": e.get("job"), "fiche": _proche(fiches, e.get("imprimante"), e.get("fichier"), t, "debut",
                                                                pris_f)})
    for f in fiches:                                   # suivi sans lancement au journal (journal tronque)
        if id(f) not in pris_f:
            bruts.append({"lancement": None, "t": _num(f.get("debut")) or 0, "imprimante": f.get("imprimante"),
                          "fichier": f.get("fichier"), "job": f.get("job"), "fiche": f})
    bruts.sort(key=lambda b: b["t"])
    # bornes : une impression finit au plus tard au lancement suivant sur la meme machine
    suivant = {}
    for b in reversed(bruts):
        b["borne"] = suivant.get(b["imprimante"], now + 1)
        suivant[b["imprimante"]] = b["t"]

    out = []
    for b in bruts:
        e, f, t = b["lancement"], b["fiche"] or {}, b["t"]
        iid, fichier, job = b["imprimante"], b["fichier"], b["job"] or f.get("job")
        col = _proche(collecte or [], iid, fichier, t, "lance", pris_c) or {}
        carte = cartes_i.get((job, fichier)) or cartes_f.get(fichier) or {}
        fin = _num(f.get("fin"))
        borne = min(b["borne"], (fin + 60) if fin else b["borne"])
        evts = [x for x in J if x.get("imprimante") == iid and t - 3600 <= (_ts(x) or 0) < borne
                and (x.get("genre") not in ("preparation", "preparation_refusee") or x.get("fichier") == fichier)]
        prep = [x for x in evts if x.get("genre") == "preparation" and (_ts(x) or 0) <= t]
        evts = [x for x in evts if (_ts(x) or 0) >= t - 5 or x is (prep[-1] if prep else None)]
        annulee = any(x.get("genre") == "annulation" and (_ts(x) or 0) >= t for x in evts)
        pauses = sum(1 for x in evts if x.get("genre") == "pause")
        retour = col.get("retour") or None
        statut = f.get("statut") or ("en_cours" if not fin else "inconnue")
        if not f and e:
            statut = "inconnue"
        if retour:
            resultat = "reussie" if retour.get("reussie") else "ratee"
        elif annulee:
            resultat = "annulee"
        elif statut == "en_cours":
            resultat = "en_cours"
        elif statut == "arretee":
            resultat = "ratee"
        elif statut == "terminee":
            resultat = "a_noter"
        else:
            resultat = "inconnue"
        opts = (e or {}).get("options") or {}
        couleurs = list(carte.get("couleurs") or [])
        prevu_g = sum(_num(x.get("grammes")) or 0 for x in f.get("besoins") or [] if isinstance(x, dict)) or \
            _num(carte.get("grammes"))
        reel_g = sum(_num(x.get("g")) or 0 for x in f.get("deduction") or [] if isinstance(x, dict)) or None
        g_source = "deduction" if reel_g else None
        if reel_g is None and _num(f.get("grammes_fin")):
            reel_g, g_source = _num(f.get("grammes_fin")), "prevu"
        reel_s = (fin - _num(f.get("debut"))) if fin and _num(f.get("debut")) else \
            _num((retour or {}).get("temps_reel_s"))
        # attente en pause : chronometree par le suivi, sinon pause -> reprise du journal, sinon inconnue si pause prevue
        pause_s, calib_s, pause_source = None, _num(f.get("calib_s")) or 0.0, None
        if "pause_s" in f:
            pause_s, pause_source = _num(f.get("pause_s")) or 0.0, "suivi"
            if f.get("phase") == "pause" and _num(f.get("phase_debut")) and not fin:
                pause_s += max(0.0, now - _num(f["phase_debut"]))
        if not pause_s:
            ouv, tot, vu = None, 0.0, False
            for x in evts:
                if x.get("genre") == "pause" and (_ts(x) or 0) >= t:
                    ouv = _ts(x)
                elif x.get("genre") == "reprise" and ouv is not None:
                    tot, ouv, vu = tot + max(0.0, (_ts(x) or ouv) - ouv), None, True
            if vu:
                pause_s, pause_source = tot, "journal"
        n_pauses_prevues = _num(f.get("pauses_prevues")) or _num(carte.get("pauses_prevues"))   # fiche, sinon fichier
        if pause_source is None and (pauses or n_pauses_prevues):
            pause_s = None                              # il y a eu des pauses, mais leur duree n'a pas ete vue
        elif pause_source is None:
            pause_s, pause_source = 0.0, "aucune"
        machine_s = None
        if reel_s and pause_s is not None:
            machine_s = max(0.0, reel_s - pause_s - calib_s)
        prevu_s = _num(carte.get("temps_s")) or _num(col.get("temps_tranche_s"))
        cout = None
        g_cout = reel_g if reel_g is not None else (prevu_g if resultat in ("reussie", "a_noter") else None)
        if g_cout is not None or reel_s:
            cf = 0.0
            ded = [x for x in f.get("deduction") or [] if isinstance(x, dict)]
            if ded:
                for x in ded:
                    cf += (_num(x.get("g")) or 0) / 1000.0 * (_num(bobines.get(x.get("bobine"), {}).get("prix_kg")) or 20.0)
            elif g_cout:
                cf = g_cout / 1000.0 * 20.0
            cout = round(cf + ((machine_s or reel_s or prevu_s or 0) / 3600.0) * cout_h, 2)
        m = _QUALITE.search(fichier or "")
        out.append({
            "id": f.get("id") or f"j{int(t * 1000):x}", "t": t, "date": datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
            if t else None, "fin": fin, "imprimante": iid, "imprimante_nom": (e or {}).get("nom") or f.get("imprimante_nom") or iid,
            "atelier": ateliers.get(iid) or "", "job": job, "fichier": fichier, "nom": carte.get("nom") or fichier,
            "produit": carte.get("projet_nom") or "", "reference": carte.get("reference") or "",
            "client": carte.get("client") or "", "entreprise": carte.get("entreprise") or "", "matiere": carte.get("matiere") or "", "couleurs": couleurs[:4],
            "qualite": col.get("qualite") if col.get("qualite") not in (None, "?") else (m["q"] if m else ""),
            "temps_prevu_s": prevu_s, "temps_reel_s": reel_s, "temps_machine_s": machine_s, "temps_pause_s": pause_s,
            "temps_calib_s": calib_s or None, "pause_source": pause_source,
            "pauses_prevues": int(n_pauses_prevues) if n_pauses_prevues else None, "grammes_source": g_source, "grammes_prevus": round(prevu_g, 1) if prevu_g else None,
            "grammes_reels": round(reel_g, 1) if reel_g else None, "cout": cout, "resultat": resultat,
            "resultat_txt": RESULTATS[resultat], "statut_suivi": f.get("statut"), "progression": f.get("progression"),
            "raison": (retour or {}).get("raison"), "note": (retour or {}).get("note"), "collecte_id": col.get("id"),
            "a_noter": bool(col.get("id")) and not retour, "photo": f.get("id") if f.get("photo") else None,
            "pauses": pauses, "changements_couleur": max(0, len(couleurs) - 1),
            "calibration": bool((e or {}).get("calibration") or opts.get("auto_test") or opts.get("nivellement")),
            "ejection": bool(opts.get("ejection")),
            "_evts": evts, "_col": col, "_fiche": f, "_lancement": e})
    out.sort(key=lambda x: x["t"], reverse=True)
    return out


def publique(ligne: dict) -> dict:
    return {k: v for k, v in ligne.items() if not k.startswith("_")}


def _periode(p: str | None, now: float) -> float | None:
    d = datetime.fromtimestamp(now)
    debut = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if p == "aujourdhui":
        return debut.timestamp()
    if p == "semaine":
        return (debut - timedelta(days=6)).timestamp()
    if p == "mois":
        return (debut - timedelta(days=29)).timestamp()
    return None


def filtrer(lignes: list, machine=None, atelier=None, produit=None, resultat=None, periode=None, q=None,
            maintenant: float | None = None, client=None) -> list:
    depuis = _periode(periode, maintenant or time.time())
    q = (q or "").strip().lower()
    return [x for x in lignes if (not machine or x["imprimante"] == machine) and (not atelier or x["atelier"] == atelier)
            and (not produit or x["produit"] == produit) and (not resultat or x["resultat"] == resultat)
            and (depuis is None or x["t"] >= depuis)
            and (not client or client.strip().lower() in f"{x.get('client', '')} {x.get('entreprise', '')}".lower())
            and (not q or q in f"{x['nom']} {x['fichier']} {x['produit']} {x.get('reference', '')} "
                               f"{x.get('client', '')} {x.get('entreprise', '')}".lower())]


def chiffres(lignes: list, maintenant: float | None = None) -> dict:
    """En-tete du panneau : les 7 derniers jours."""
    L = filtrer(lignes, periode="semaine", maintenant=maintenant)
    jugees = [x for x in L if x["resultat"] in ("reussie", "ratee", "a_noter")]
    ok = sum(1 for x in jugees if x["resultat"] in ("reussie", "a_noter"))
    h = sum(x.get("temps_machine_s") or 0 for x in L) / 3600.0      # attente inconnue : hors heures machine
    attente = sum(x.get("temps_pause_s") or 0 for x in L) / 3600.0
    sans_attente = sum(1 for x in L if x["temps_reel_s"] and x.get("temps_pause_s") is None)
    g_mes = sum(x["grammes_reels"] or 0 for x in L if x.get("grammes_source") == "deduction")
    g_prevu = sum((x["grammes_reels"] if x.get("grammes_source") == "prevu" else x["grammes_prevus"]) or 0
                  for x in L if x.get("grammes_source") != "deduction" and x["resultat"] != "annulee")
    # ecart prevu / reel sur le temps MACHINE (hors attente en pause) : une pause non chronometree est ecartee
    ecarts = [(x["temps_machine_s"] - x["temps_prevu_s"]) / x["temps_prevu_s"] for x in L
              if x["resultat"] in ("reussie", "a_noter") and x.get("temps_machine_s") and x["temps_prevu_s"]]
    return {"impressions": len(L), "jugees": len(jugees), "reussite_pct": round(100 * ok / len(jugees)) if jugees else None,
            "heures": round(h, 1), "heures_pause": round(attente, 1), "pause_inconnue_n": sans_attente,
            "grammes": round(g_mes), "grammes_mesures": round(g_mes), "grammes_prevus": round(g_prevu),
            "ecart_temps_pct": round(100 * sum(ecarts) / len(ecarts), 1) if ecarts else None, "ecart_n": len(ecarts)}


ETAPES = {"preparation": "Préparation vérifiée", "televersement": "Fichier envoyé", "lancement": "Impression lancée",
          "pause": "Pause", "reprise": "Reprise", "annulation": "Annulation", "lancement_echec": "Échec de l’envoi",
          "liaison_erreur": "Liaison perdue", "liaison_retablie": "Liaison rétablie"}


def detail(ligne: dict) -> dict:
    """Fiche detaillee : chronologie, reglages utilises, journal brut."""
    chrono = []
    for x in ligne["_evts"]:
        g = x.get("genre")
        if g not in ETAPES:
            continue
        txt = ETAPES[g]
        if g == "lancement" and ligne["calibration"]:
            chrono.append({"t": _ts(x), "etape": "Calibration du plateau", "texte": x.get("calibration_raison") or ""})
        chrono.append({"t": _ts(x), "etape": txt, "texte": x.get("message") or x.get("motif") or ""})
    f = ligne["_fiche"]
    if f.get("fin"):
        chrono.append({"t": f["fin"], "etape": {"terminee": "Fin constatée", "arretee": "Arrêtée"}.get(f.get("statut"),
                       "Fin"), "texte": f"{f.get('progression')} %" if f.get("progression") is not None else ""})
    col = ligne["_col"]
    if (col.get("retour") or {}).get("date"):
        chrono.append({"t": col["retour"]["date"], "etape": "Retour noté", "texte": ligne["resultat_txt"]})
    chrono.sort(key=lambda c: c["t"] or 0)
    return {**publique(ligne), "chronologie": chrono, "reglages": col.get("reglages") or {},
            "options": (ligne["_lancement"] or {}).get("options") or {}, "estimation": col.get("estimation") or {},
            "deduction": f.get("deduction") or [], "journal": ligne["_evts"]}
