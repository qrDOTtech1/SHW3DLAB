"""Extensions du serveur SHW 3DLAB : un fichier par chantier (impression, rentabilite...).

Chaque module expose `monter(app, ctx)` et y declare ses routes. `ctx` donne acces a l'etat de l'atelier sans importer
server.app (pas d'import circulaire) : ctx.lire(), ctx.ecrire(d), ctx.DATA, ctx.ICI, ctx.JOBS_DIR, ctx.JOBS, ctx.job(fn, *a),
ctx.pur(o), ctx.cao (verrou des calculs lourds), ctx.verrou (verrou de l'etat).
"""
