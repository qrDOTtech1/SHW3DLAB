// Onglet RENTABILITE : le tableau de bord ou l'on vient se dire « tiens, ca, on l'ajoute a la boutique ».
// Routes : server/ext/rentabilite.py. Calculs : atelier/rentabilite/ (Python). AUCUN chiffre n'est calcule ici : chaque valeur
// affichee vient de GET /api/rentabilite/synthese, avec sa nature (tranchage, mesure, saisie, calcul, hypothese, reglage,
// a confirmer, manquant). Cet onglet ne parle jamais a une imprimante : il prepare, l'onglet Impression lance.
const racine = document.getElementById('rentabilite');
if (!racine) throw new Error('Onglet Rentabilité : <div id="rentabilite"> introuvable dans index.html');
const A = () => window.ATELIER || {};
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];

// ------------------------------------------------------------------ outils
async function appel(url, corps, methode) {
  const o = corps !== undefined ? { method: methode || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corps) }
    : { method: methode || 'GET' };
  let r;
  try { r = await fetch(url, o); } catch { throw new Error('Le serveur de l\'atelier ne répond pas.'); }
  if (!r.ok) {                                       // le serveur repond {detail: message en francais} : on le montre en entier
    let m = '';
    try { const j = await r.json(); m = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { }
    throw Object.assign(new Error(m || 'Erreur ' + r.status), { status: r.status });
  }
  return r.json();
}
let minuterieToast = 0;
function dire(m, long) {                             // meme bulle que le reste de l'application (#toast), plus longue pour une erreur
  const t = document.getElementById('toast');
  if (!t) return;
  t.textContent = m; t.classList.add('on'); clearTimeout(minuterieToast);
  minuterieToast = setTimeout(() => t.classList.remove('on'), long ? 6500 : 2600);
}
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nf = (v, n = 2) => (v == null || !isFinite(v)) ? '–' : Number(v).toLocaleString('fr-FR', { minimumFractionDigits: n, maximumFractionDigits: n });
const eur = (v, n = 2) => v == null ? '–' : nf(v, n) + ' €';
const pct = (v, n = 1) => v == null ? '–' : nf(v, n) + ' %';
const eurh = v => v == null ? '–' : nf(v, 2) + ' €/h';
const gr = v => v == null ? '–' : nf(v, Math.abs(v) < 100 ? 1 : 0) + ' g';
const ent = v => v == null ? '–' : nf(v, 0);
const signe = (v, n = 2) => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + nf(Math.abs(v), n);
const duree = h => { if (h == null) return '–'; const m = Math.round(h * 60); return m < 60 ? m + ' min' : Math.floor(m / 60) + ' h ' + String(m % 60).padStart(2, '0'); };
// textes venus du moteur : memes mots, mise en forme francaise des nombres (4.90 EUR -> 4,90 €)
const fr = s => esc(String(s ?? '').replace(/(\d)\.(\d+)(?=\s?(?:EUR|€|%|g\b|h\b|min\b|j\b|point|pièce|unité))/g, '$1,$2').replace(/ EUR\b/g, ' €'));
const MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
function dateFr(s, court) {
  const m = /^(\d{4})-(\d\d)-(\d\d)(?:[ T](\d\d):(\d\d))?/.exec(s || '');
  if (!m) return s ? esc(s) : '–';
  return `${+m[3]} ${MOIS[m[2] - 1]}` + (court ? '' : ` ${m[1]}`) + (m[4] && !court ? `, ${m[4]} h ${m[5]}` : '');
}
const moisFr = s => { const m = /^(\d{4})-(\d\d)/.exec(s || ''); return m ? `${MOIS[m[2] - 1]} ${m[1]}` : esc(s); };
const aujourdhui = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const nombre = v => { const x = parseFloat(String(v ?? '').replace(',', '.').replace(/\s/g, '')); return isFinite(x) ? x : null; };
const aller = t => t === 'couts' ? dlgConfirmer('couts') : window.ATELIER?.allerOnglet ? window.ATELIER.allerOnglet(t) : document.querySelector(`#tabs [data-tab="${t}"]`)?.click();   // filaments -> Atelier ; couts -> fenêtre « Coûts de l’atelier » (seul endroit d’édition)
const ONGLETS = { creer: 'Créer', c3d: 'Création 3D', kc: 'Keycaps', sw: 'SHWork', pj: 'Projets', filaments: 'Atelier', couts: 'Coûts de l’atelier', imprimante: 'Impression', imprimer: 'Impression', atelier: 'Atelier' };

// d'ou vient un chiffre : libelles et explications des natures
const NAT = { tranchage: 'tranchage', mesure: 'mesuré', saisie: 'saisi', calcul: 'calcul', hypothese: 'hypothèse', reglage: 'réglage', a_confirmer: 'à confirmer', manquant: 'manquant' };
const NAT_AIDE = {
  tranchage: 'Estimation du trancheur : temps et grammes d\'un G-code réel de l\'atelier.',
  mesure: 'Constaté dans l\'atelier : journal des impressions et des ventes, pesée, valeur réelle saisie.',
  saisie: 'Donnée de l\'atelier saisie par toi (onglet Atelier, Coûts de l’atelier, fiche du candidat).',
  calcul: 'Résultat d\'une formule affichée.',
  hypothese: 'Supposition que tu as saisie. Modifiable à tout moment.',
  reglage: 'Choix de fonctionnement (seuil, limite). Modifiable.',
  a_confirmer: 'Valeur par défaut de l\'application, jamais validée par toi.',
  manquant: 'Donnée absente : le calcul la compte pour zéro et le signale.',
};
const nat = n => NAT[n] ? `<span class="rt-nat ${n}" title="${esc(NAT_AIDE[n])}">${NAT[n]}</span>` : '';
const badge = (t, c = '') => `<span class="rt-badge ${c}">${t}</span>`;
const ACTIONS = {
  mesurer: 'Mesurer', saisir_temps: 'Saisir le temps', fixer_prix: 'Fixer le prix', declarer_impression: 'Déclarer une impression',
  commander: 'Voir la liste de courses', completer_fiche: 'Compléter la fiche', ajouter_photo: 'Déclarer les photos',
  verifier_droits: 'Vérifier les droits', ajouter_boutique: 'Ajouter à la boutique', saisir_hypotheses: 'Saisir les hypothèses',
  confirmer_stock: 'Confirmer le stock', confirmer_couts: 'Confirmer les coûts', creer_candidat: 'Créer un candidat',
  revoir_marge: 'Revoir la marge cible', saisir_purge: 'Saisir la purge', ouvrir_impression: 'Ouvrir Impression',
};
const ETAPES = [['idee', 'Idée'], ['mesure', 'Mesuré'], ['prix', 'Prix fixé'], ['eprouve', 'Éprouvé'], ['pret', 'Prêt'], ['boutique', 'En boutique']];
const CAUSES = { decollement: 'Décollement du plateau', bouchage: 'Buse bouchée', filament_fini: 'Fin de filament', defaut_visuel: 'Défaut visuel', coupure: 'Coupure ou arrêt', autre: 'Autre' };
const POSTES = { impression: 'var(--rt-s1)', machine: 'var(--rt-s2)', humain: 'var(--rt-s3)', consommables: 'var(--rt-s4)', commande: 'var(--rt-s5)' };
const POSTES_HEX = { impression: '#338ced', machine: '#e76624', humain: '#00a888', consommables: '#d28e05', commande: '#e24d8b' };
const encreSombre = hex => { const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(v => v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * c[0] + .7152 * c[1] + .0722 * c[2] > .3; };

// ------------------------------------------------------------------ etat de l'onglet
const S = {
  syn: null, erreur: null, enCours: false,
  cand: null,                 // candidat affiche dans les cartes Cout et Prix
  fiche: null,                // fiche ouverte : {id, candidat, analyse}
  lot: null, lotNuit: false, lotFenetres: {},   // derniere proposition de lot calculee a la demande
  ouvert: new Set(),          // blocs depliants ouverts (gardes d'un rendu a l'autre)
  tranchages: null,
};
const hyp = cle => S.syn?.hypotheses?.[cle];
const avantCharges = () => hyp('cotisations_pct')?.valeur == null;
const cand = id => S.syn?.candidats?.find(c => c.id === id);
const baseTxt = b => b === 'fixe' ? 'au prix fixé' : b === 'conseille' ? 'au prix conseillé' : '';

let file = Promise.resolve();
/** Une modification : appelle le serveur, recharge la synthese, redessine. Les modifications passent l'une apres l'autre. */
function modifier(fn, message) {
  file = file.catch(() => null).then(async () => {
    let r = null;
    try { r = await fn(); if (message) dire(typeof message === 'function' ? message(r) : message); }
    catch (e) { dire(e.message, true); r = null; }
    try { await charger(); } catch (e) { console.error('rentabilite', e); }
    return r;
  });
  return file;
}
async function charger() {
  S.enCours = true;
  try { S.syn = await appel('/api/rentabilite/synthese'); S.erreur = null; }
  catch (e) { S.erreur = e.message; }
  S.enCours = false;
  if (S.syn) {
    if (!cand(S.cand)) S.cand = S.syn.marge?.defaut || S.syn.candidats?.[0]?.id || null;
    if (S.fiche) await rechargerFiche();
    if (S.lotPerso) await calculerLot();             // un lot calcule a la demande suit les donnees a chaque rechargement
  }
  rendre();
  if (S.fiche) rendreFiche();
}
// un rendu remplace le HTML : on retrouve le champ en cours de saisie (et ce qui y etait tape) pour ne rien faire perdre
function memoFocus(zone) {
  const el = document.activeElement;
  if (!el || !zone.contains(el) || !/INPUT|SELECT|TEXTAREA/.test(el.tagName)) return null;
  const sel = e => e.tagName.toLowerCase() + [...e.attributes].filter(x => x.name.startsWith('data-') || x.name === 'name' || x.name === 'type').map(x => `[${x.name}="${x.value.replace(/["\\]/g, '\\$&')}"]`).join('');
  const ctx = el.parentElement?.closest('[data-conso], [data-ligne], [data-form], [data-sim]');
  return { s: (ctx ? sel(ctx) + ' ' : '') + sel(el), v: /checkbox|radio|range/.test(el.type) || el.tagName === 'SELECT' ? null : el.value, a: el.selectionStart, b: el.selectionEnd };
}
function rendFocus(zone, m) {
  if (!m) return;
  let el; try { el = zone.querySelector(m.s); } catch { return; }
  if (!el) return;
  if (m.v != null && el.value !== m.v) {             // du texte tape pendant l'enregistrement precedent : il sera enregistre en quittant le champ
    el.value = m.v; let fait = false;
    el.addEventListener('change', () => { fait = true; }, { once: true });
    el.addEventListener('blur', () => { if (!fait) el.dispatchEvent(new Event('change', { bubbles: true })); }, { once: true });
  }
  el.focus({ preventScroll: true });
  try { if (m.a != null && el.type !== 'number') el.setSelectionRange(m.a, m.b); } catch { }
}

// ------------------------------------------------------------------ petits composants
function bloc(cle, titre, corps, classe = 'rt-plus') {
  return `<details class="${classe}" data-k="${esc(cle)}" ${S.ouvert.has(cle) ? 'open' : ''}><summary>${titre}</summary>${classe === 'rt-calc' ? `<div class="corps">${corps}</div>` : corps}</details>`;
}
const calcul = (cle, corps) => bloc('calc:' + cle, 'Comment c\'est calculé', corps, 'rt-calc');
function alertes(liste, cid) {
  if (!liste?.length) return '';
  const NIV = { bloquant: 'Bloquant', attention: 'Attention', info: 'À savoir' };
  return `<div class="rt-alertes">${liste.map(a => `<div class="rt-alerte ${esc(a.niveau)}"><span><span class="niv">${NIV[a.niveau] || ''}</span>${fr(a.message)}</span>
    ${a.action && ACTIONS[a.action] ? `<button class="rt-lien" data-act="action" data-action="${esc(a.action)}" data-id="${esc(cid || a.candidat || '')}">${ACTIONS[a.action]}</button>` : ''}</div>`).join('')}</div>`;
}
/** Hypothese ou reglage modifiable sur place. La valeur vide efface (retour a « manquant » ou au reglage par defaut). */
function champHyp(cle, libelle) {
  const h = hyp(cle); if (!h) return '';
  return `<label class="rt-hyp ${h.valeur == null ? 'manque' : ''}" title="${esc(h.aide)}"><span>${esc(libelle || h.label)}</span>
    <input class="rt-mini" type="number" step="any" min="0" data-hyp="${esc(cle)}" value="${h.valeur ?? ''}" placeholder="à saisir"><span class="u">${esc(h.unite)}</span>${nat(h.nature)}</label>`;
}
const vide = (texte, bouton = '') => `<div class="rt-vide"><span>${texte}</span>${bouton}</div>`;
const btn = (act, label, attrs = '', cls = '') => `<button class="rt-b ${cls}" data-act="${act}" ${attrs}>${label}</button>`;
function etapes(rang) {
  return `<div class="rt-etapes">${ETAPES.map((_, i) => `<i class="${i <= rang ? 'fait' : ''}"></i>`).join('')}</div>
    <div class="rt-etapes-lab">${ETAPES.map(([, l], i) => `<span class="${i === rang ? 'ici' : ''}">${l}</span>`).join('')}</div>`;
}
const cases = ctl => `<span class="rt-cases" title="${esc(ctl.map(x => (x.ok ? '✓ ' : x.forcee ? '! ' : '○ ') + x.label).join('\n'))}">${ctl.map(x => `<i class="${x.ok ? 'ok' : x.forcee ? 'forcee' : ''}"></i>`).join('')}</span>`;
const jauge = (p, cls = '', titre = '') => `<div class="rt-jauge ${cls}" title="${esc(titre)}"><i style="width:${Math.max(0, Math.min(100, p || 0))}%"></i></div>`;
const chiffre = (lab, val, sous = '', cls = '') => `<div class="rt-chiffre ${cls}"><span>${lab}</span><b>${val}</b>${sous ? `<small>${sous}</small>` : ''}</div>`;

// largeur utile (en pixels reels) d'un graphique : les SVG sont dessines a l'echelle 1, le texte reste net et lisible
function largeur(ou) {
  if (ou === 'fiche') return Math.max(260, Math.min(780, innerWidth) - 40);
  const l = Math.min(1480, racine.clientWidth || innerWidth) - (innerWidth <= 900 ? 24 : 48);
  const deux = innerWidth > 900;
  return Math.max(240, Math.floor((ou === 'large' || !deux ? l : (l - 14) / 2) - 38));
}
const coupe = (s, n) => { s = String(s ?? ''); return s.length > n ? s.slice(0, n - 1).trimEnd() + '…' : s; };
const bulle = (titre, texte) => `data-bulle-t="${esc(titre)}" data-bulle="${esc(texte)}" tabindex="0"`;

/** Barres horizontales a partir de zero (une seule mesure, une seule couleur). items : [{nom, v, texte, bulle, id}]. */
function gBarres(items, { L, fmt, signees, couleur = 'var(--rt-s1)', couleurNeg = '#eb6263', titre = '' }) {
  if (!items.length) return '';
  const lab = Math.min(210, Math.max(96, Math.round(L * .34))), valW = 78, h = 26, e = 14;
  const x0 = lab + 8, x1 = L - valW;
  const mn = Math.min(0, ...items.map(i => i.v)), mx = Math.max(0, ...items.map(i => i.v));
  const etendue = (mx - mn) || 1, X = v => x0 + (v - mn) / etendue * (x1 - x0), z = X(0);
  const car = Math.floor(lab / 6.3);
  let s = `<svg class="rt-svg" role="img" aria-label="${esc(titre)}" viewBox="0 0 ${L} ${items.length * h + 6}" width="${L}" height="${items.length * h + 6}">`;
  s += `<line class="axe" x1="${z}" x2="${z}" y1="0" y2="${items.length * h + 2}"/>`;
  items.forEach((it, i) => {
    const y = i * h + (h - e) / 2 + 2, x = X(it.v), w = Math.abs(x - z), pos = it.v >= 0, r = Math.min(4, w);
    const d = pos ? `M${z},${y}h${w - r}a${r},${r} 0 0 1 ${r},${r}v${e - 2 * r}a${r},${r} 0 0 1 ${-r},${r}h${-(w - r)}z`
      : `M${z},${y}h${-(w - r)}a${r},${r} 0 0 0 ${-r},${r}v${e - 2 * r}a${r},${r} 0 0 0 ${r},${r}h${w - r}z`;
    s += `<g ${it.id ? `data-act="fiche" data-id="${esc(it.id)}" style="cursor:pointer"` : ''}><rect x="0" y="${i * h + 2}" width="${L}" height="${h}" fill="transparent" ${bulle(it.nom, it.bulle || it.texte)}/>
      <text class="t" x="${lab}" y="${y + e - 3}" text-anchor="end">${esc(coupe(it.nom, car))}</text>
      ${w > .5 ? `<path d="${d}" fill="${pos ? couleur : (signees ? couleurNeg : couleur)}" pointer-events="none"/>` : ''}
      <text class="v" x="${pos ? x + 6 : Math.max(z, x) + 6}" y="${y + e - 3}">${esc(it.texte ?? fmt(it.v))}</text></g>`;
  });
  return s + '</svg>';
}
/** Barre segmentee : un tout coupe en parts (repartition d'un cout). parts : [{label, v, couleur, hex, texte}]. */
function gPile(parts, fmt) {
  const tot = parts.reduce((a, p) => a + Math.max(0, p.v), 0);
  if (!(tot > 0)) return '';
  const vis = parts.filter(p => p.v > 0);
  return `<div class="rt-pile" role="img" aria-label="${esc(vis.map(p => `${p.label} ${fmt(p.v)}`).join(', '))}">${vis.map(p => {
    const part = 100 * p.v / tot;
    return `<div class="${encreSombre(p.hex) ? 'sombre' : ''}" style="flex:${p.v} 1 0;background:${p.couleur}" ${bulle(p.label, `${fmt(p.v)} · ${pct(part, 0)} du total` + (p.texte ? '\n' + p.texte : ''))}>${part >= 13 ? pct(part, 0) : ''}</div>`;
  }).join('')}</div>
  <div class="rt-legende">${parts.map(p => `<span><i style="background:${p.couleur}"></i>${esc(p.label)} <b style="color:var(--rt-encre);font-weight:500">${fmt(p.v)}</b></span>`).join('')}</div>`;
}
/** Regle des prix : ou se trouve le prix par rapport aux deux planchers et au prix conseille. */
function gRegle(pr, prixSim, L) {
  if (pr.plancher == null) return '';
  const pts = [pr.plancher, pr.plancher_tresorerie, pr.conseille, pr.fixe, prixSim].filter(v => v != null);
  const mx = Math.max(...pts) * 1.18 || 1, g = 8, d = L - 8, X = v => g + Math.max(0, Math.min(1, v / mx)) * (d - g), y = 46;
  const m = (v, lab, haut, coul, gras) => {
    if (v == null) return '';
    const x = X(v), anc = x < 70 ? 'start' : x > L - 70 ? 'end' : 'middle';
    return `<line x1="${x}" x2="${x}" y1="${haut ? y - 9 - (haut - 1) * 15 : y}" y2="${haut ? y + 8 : y + 17}" stroke="${coul}" stroke-width="${gras ? 3 : 2}" stroke-linecap="round"/>
      <text class="${gras ? 'v' : ''}" x="${x}" y="${haut ? y - 13 - (haut - 1) * 15 : y + 29}" text-anchor="${anc}" ${gras ? 'font-weight="700"' : ''}>${esc(lab)} ${eur(v)}</text>`;
  };
  const proche = pr.conseille != null && pr.fixe != null && Math.abs(X(pr.conseille) - X(pr.fixe)) < 150;
  const xt = X(pr.plancher_tresorerie ?? 0), xp = X(pr.plancher);
  return `<svg class="rt-svg" role="img" aria-label="Règle des prix" viewBox="0 0 ${L} 92" width="${L}" height="92">
    <rect x="${g}" y="${y}" width="${Math.max(0, xt - g - 1)}" height="8" rx="4" fill="#ff4d6d" opacity=".55" ${bulle('Sous le plancher de trésorerie', 'Chaque vente te fait sortir plus d\'argent qu\'elle n\'en rapporte.')}/>
    <rect x="${xt + 1}" y="${y}" width="${Math.max(0, xp - xt - 2)}" height="8" rx="4" fill="#ffd166" opacity=".55" ${bulle('Entre les deux planchers', 'Tes dépenses sont couvertes, mais ni ton temps ni l\'usure de la machine.')}/>
    <rect x="${xp + 1}" y="${y}" width="${Math.max(0, d - xp - 1)}" height="8" rx="4" fill="#3ddc97" opacity=".4" ${bulle('Au-dessus du prix plancher', 'Tous les coûts sont couverts : le reste est ta marge.')}/>
    ${m(pr.plancher_tresorerie, 'trésorerie', 0, '#9aa3b2')}
    ${Math.abs(xp - xt) > 118 ? m(pr.plancher, 'plancher', 0, '#e8eaee') : `<line x1="${xp}" x2="${xp}" y1="${y}" y2="${y + 32}" stroke="#e8eaee" stroke-width="2" stroke-linecap="round"/><text x="${xp}" y="${y + 44}" text-anchor="${xp < 70 ? 'start' : 'middle'}">plancher ${eur(pr.plancher)}</text>`}
    ${m(pr.conseille, 'conseillé', 1, '#8cc0f7')}
    ${m(prixSim ?? pr.fixe, prixSim != null && prixSim !== pr.fixe ? 'essai' : 'prix fixé', proche || prixSim != null ? 2 : 1, 'var(--rt-acc)', true)}
  </svg>`;
}
/** Colonnes groupees par mois (une echelle, en euros). series : [{cle, label, couleur}]. */
function gColonnes(mois, series, L) {
  const H = 170, hb = 22, g = 50, d = L - 6, base = H - hb;
  const vals = mois.flatMap(m => series.map(s => m[s.cle] || 0));
  let mn = Math.min(0, ...vals), mx = Math.max(0, ...vals); if (mx === mn) mx = mn + 1;
  const pas = (() => { const brut = (mx - mn) / 4, p = 10 ** Math.floor(Math.log10(brut)); return [1, 2, 5, 10].map(k => k * p).find(k => k >= brut); })();
  mn = Math.floor(mn / pas) * pas; mx = Math.ceil(mx / pas) * pas;
  const Y = v => 8 + (mx - v) / (mx - mn) * (base - 8), bande = (d - g) / mois.length, e = Math.min(24, (bande - 14) / series.length - 2);
  let s = `<svg class="rt-svg" role="img" aria-label="Résultat par mois" viewBox="0 0 ${L} ${H}" width="${L}" height="${H}">`;
  for (let v = mn; v <= mx + 1e-9; v += pas) s += `<line class="axe" x1="${g}" x2="${d}" y1="${Y(v)}" y2="${Y(v)}" ${Math.abs(v) < 1e-9 ? 'style="stroke:#4a5364"' : ''}/><text x="${g - 6}" y="${Y(v) + 4}" text-anchor="end">${nf(v, pas < 1 ? 2 : 0)} €</text>`;
  mois.forEach((m, i) => {
    const cx = g + bande * (i + .5), larg = series.length * (e + 2) - 2;
    series.forEach((se, k) => {
      const v = m[se.cle] || 0, x = cx - larg / 2 + k * (e + 2), y0 = Y(0), y1 = Y(v), h = Math.abs(y1 - y0), r = Math.min(4, h, e / 2), haut = v >= 0;
      const p = haut ? `M${x},${y0}v${-(h - r)}a${r},${r} 0 0 1 ${r},${-r}h${e - 2 * r}a${r},${r} 0 0 1 ${r},${r}v${h - r}z`
        : `M${x},${y0}v${h - r}a${r},${r} 0 0 0 ${r},${r}h${e - 2 * r}a${r},${r} 0 0 0 ${r},${-r}v${-(h - r)}z`;
      s += `${h > .5 ? `<path d="${p}" fill="${se.couleur}" pointer-events="none"/>` : ''}<rect x="${x - 1}" y="8" width="${e + 2}" height="${base - 8}" fill="transparent" ${bulle(moisFr(m.mois), `${se.label} : ${eur(v)}`)}/>`;
    });
    s += `<text x="${cx}" y="${H - 6}" text-anchor="middle">${esc(moisFr(m.mois))}</text>`;
  });
  return s + '</svg>' + `<div class="rt-legende">${series.map(se => `<span><i style="background:${se.couleur}"></i>${esc(se.label)}</span>`).join('')}</div>`;
}
/** Frise des occasions sur les 12 prochains mois. */
function gFrise(occ, L) {
  const horizon = 366, g = 10, d = L - 10, y = 30, X = j => g + Math.min(1, Math.max(0, j / horizon)) * (d - g);
  const COUL = { true: '#3ddc97', false: '#ff4d6d', null: '#8a93a3' };
  const now = new Date(); let s = `<svg class="rt-svg" role="img" aria-label="Frise des occasions" viewBox="0 0 ${L} 58" width="${L}" height="58"><line class="axe" x1="${g}" x2="${d}" y1="${y}" y2="${y}" style="stroke:#4a5364"/>`;
  for (let i = 0; i <= 12; i++) {
    const dm = new Date(now.getFullYear(), now.getMonth() + i, 1), j = (dm - now) / 864e5;
    if (j < 0 || j > horizon) continue;
    s += `<line class="axe" x1="${X(j)}" x2="${X(j)}" y1="${y - 4}" y2="${y + 4}" style="stroke:#4a5364"/>${L > 420 || i % 2 === 0 ? `<text x="${X(j) + 3}" y="${y + 20}">${MOIS[dm.getMonth()]}</text>` : ''}`;
  }
  s += `<text x="${g}" y="12" class="t">aujourd'hui</text><line x1="${g}" x2="${g}" y1="16" y2="${y + 6}" stroke="var(--rt-acc)" stroke-width="2"/>`;
  occ.filter(o => o.jours <= horizon).forEach(o => {
    const f = o.planning ? o.planning.faisable : null;
    s += `<circle cx="${X(o.jours)}" cy="${y}" r="6" fill="${COUL[String(f)]}" stroke="var(--rt-fond)" stroke-width="2" ${bulle(o.nom, `${dateFr(o.date)} · dans ${o.jours} j\n${f === true ? 'encore atteignable' : f === false ? 'hors d\'atteinte' : 'délais à saisir pour le savoir'}`)}/>`;
  });
  return s + '</svg>';
}

// bulle d'information commune a tous les graphiques (texte pose par textContent, jamais interprete)
const elBulle = document.createElement('div'); elBulle.id = 'rt-bulle'; elBulle.hidden = true; document.body.appendChild(elBulle);
function montrerBulle(cible, x, y) {
  elBulle.replaceChildren();
  if (cible.dataset.bulleT) { const b = document.createElement('b'); b.textContent = cible.dataset.bulleT; elBulle.appendChild(b); }
  elBulle.appendChild(document.createTextNode(cible.dataset.bulle || ''));
  elBulle.hidden = false;
  const r = elBulle.getBoundingClientRect();
  elBulle.style.left = Math.max(6, Math.min(innerWidth - r.width - 6, x + 14)) + 'px';
  elBulle.style.top = Math.max(6, y + 18 + r.height > innerHeight ? y - r.height - 10 : y + 18) + 'px';
}
document.addEventListener('pointermove', e => { const c = e.target.closest?.('[data-bulle]'); if (c) montrerBulle(c, e.clientX, e.clientY); else elBulle.hidden = true; });
document.addEventListener('focusin', e => { const c = e.target.closest?.('[data-bulle]'); if (c) { const r = c.getBoundingClientRect(); montrerBulle(c, r.left + r.width / 2, r.bottom - 12); } });
document.addEventListener('focusout', () => { elBulle.hidden = true; });

// ================================================================== PAGE
function rendre() {
  if (!S.syn) {
    racine.innerHTML = S.erreur
      ? `<div class="rt-erreur"><b>L'onglet Rentabilité n'a pas pu se charger.</b><p class="mute">${esc(S.erreur)}</p>
          <p class="mute">Si l'application vient d'être mise à jour, redémarre-la : les routes /api/rentabilite n'existent qu'après le redémarrage.</p>${btn('actualiser', 'Réessayer', '', 'acc')}</div>`
      : '<div class="rt-attente">Calcul de la rentabilité de l\'atelier…</div>';
    return;
  }
  const y = racine.scrollTop, s = S.syn, foc = memoFocus(racine);
  racine.innerHTML = `<div class="rt-page">${tete()}${bandeau()}${indicateurs()}${avisClaude()}${fiabilite()}${navigation()}
    ${s.groupes.map(g => `<section class="rt-groupe" id="rt-g-${esc(g.cle)}"><h2>${esc(g.titre)}</h2><div class="rt-grille">
      ${s.cartes.filter(c => c.groupe === g.cle).map(carte).join('')}</div></section>`).join('')}
    <p class="rt-note" style="margin-top:22px">Aucun chiffre de marché, de vente ou de tendance n'est inventé ici : chaque valeur vient d'une donnée de l'atelier, d'un calcul expliqué ou d'une hypothèse que tu as saisie. Tout reste sur ce poste.</p></div>`;
  racine.scrollTop = y; rendFocus(racine, foc);
}
function tete() {
  return `<div class="rt-tete"><div><h1>Rentabilité</h1>
      <p class="mute">Ce qu'on ajoute à la boutique, pourquoi, et ce que chaque heure de machine rapporte. Calculé le ${dateFr(S.syn.genere_le)}.</p></div>
    <div class="rt-rapide">${btn('dlg-idee', '+ Idée')}${btn('dlg-vente', '+ Vente')}${btn('dlg-impression', '+ Impression')}
      ${btn('dlg-impression', '+ Impression ratée', 'data-ratee="1"')}${btn('dlg-achat', '+ Achat')}${btn('dlg-candidat', '+ Candidat')}
      ${btn('dlg-hypotheses', 'Hypothèses')}${btn('actualiser', '&#8635;', 'title="Recalculer avec les données actuelles"')}</div></div>`;
}
const boutonAction = (a, cls = 'rt-b acc') => ACTIONS[a.action] ? `<button class="${cls}" data-act="action" data-action="${esc(a.action)}" data-id="${esc(a.candidat || '')}">${ACTIONS[a.action]}</button>` : '';
// « À faire cette semaine » : les conseils automatiques (données réelles) puis les gestes du jour, sans doublon
const pctT = v => v == null ? '–' : Math.round(v * 100) + ' %';
function aFaire() {
  const c = S.syn.conseils || { conseils: [], a_mesurer: [] }, vus = new Set(c.conseils.map(x => x.action + '|' + (x.cible || '')));
  const gestes = (S.syn.bandeau.actions || []).filter(a => !vus.has(a.action + '|' + (a.candidat || '')));
  const ligneC = x => `<li class="rt-conseil"><div class="t"><b>${esc(x.titre)}</b><span class="ch">${esc(x.chiffre)}</span></div>
      <div class="ph">${esc(x.phrase)}</div><div class="pied"><span class="rt-src ${/^mesur/.test(x.source) ? 'mes' : 'est'}">${esc(x.source)}</span>
      <button class="rt-b acc" data-act="conseil" data-action="${esc(x.action)}" data-id="${esc(x.cible || '')}">${esc(x.bouton || 'Voir')}</button></div></li>`;
  const ligneG = a => `<li class="rt-conseil geste"><div class="ph">${fr(a.texte)}</div><div class="pied">${boutonAction(a)}</div></li>`;
  const tout = [...c.conseils.map(ligneC), ...gestes.slice(0, Math.max(0, 6 - c.conseils.length)).map(ligneG)];
  return `<div class="rt-hero"><div class="sur">À faire cette semaine <span class="mute">· analyse automatique du ${dateFr(c.genere_le || S.syn.genere_le)}</span>
      ${btn('actualiser', 'Relancer l’analyse', '', 'rt-lien')}</div>
    ${tout.length ? `<ul class="rt-conseils">${tout.join('')}</ul>` : '<div class="quoi">Rien d’urgent : tout ce qui est mesurable est à jour.</div>'}
    ${c.a_mesurer?.length ? `<div class="rt-amesurer"><b>Pour des conseils plus précis, à mesurer :</b><ul>${c.a_mesurer.map(t => `<li>${esc(t)}</li>`).join('')}</ul></div>` : ''}</div>`;
}
function indicateurs() {
  const i = S.syn.conseils?.indicateurs; if (!i) return '';
  const pr = i.produits.filter(p => p.impressions || p.marge_pct != null || p.cout_unite != null);
  const ma = i.machines, mt = Object.entries(i.matieres || {});
  return `<section class="rt-indic"><h2>Indicateurs automatiques <span class="mute">· ${ent(i.impressions_suivies)} impression(s) suivie(s), ${ent(i.impressions_declarees)} déclarée(s)</span></h2>
    ${pr.length ? `<table class="rt-t"><thead><tr><th>Produit</th><th>Marge</th><th>Gain / h machine</th><th>Coût de revient</th><th>Coût réel mesuré</th><th>Échecs</th></tr></thead><tbody>
      ${pr.map(p => `<tr><td>${p.id ? `<button class="rt-lien" data-act="fiche" data-id="${esc(p.id)}">${esc(p.nom)}</button>` : esc(p.nom)}</td>
        <td>${p.marge_pct == null ? '–' : nf(p.marge_pct) + ' %'}</td><td>${p.marge_h_machine == null ? '–' : eur(p.marge_h_machine) + '/h'}</td>
        <td>${p.cout_unite == null ? '–' : eur(p.cout_unite) + ' <span class="rt-src est">estimé</span>'}</td>
        <td>${p.reel ? `${eur(p.reel.cout)} / impression <span class="rt-src mes">${esc(p.reel.source)}</span>` : '<span class="mute">à mesurer</span>'}</td>
        <td>${p.impressions ? `${p.ratees}/${p.impressions} (${pctT(p.taux_echec)})` : '–'}</td></tr>`).join('')}</tbody></table>`
      : '<p class="mute">Aucun produit chiffré ou imprimé pour l’instant.</p>'}
    <div class="rt-indic-l">
      <div><b>Par machine</b>${ma.length ? `<ul>${ma.map(m => `<li>${esc(m.nom)} : ${m.impressions} impression(s), ${m.ratees} ratée(s) (${pctT(m.taux_echec)}), ${nf(m.heures)} h, ${ent(m.grammes)} g</li>`).join('')}</ul>` : '<p class="mute">Aucune impression suivie.</p>'}</div>
      <div><b>Matière par atelier</b>${mt.length ? `<ul>${mt.map(([a, d]) => `<li>${esc(a)} : ${Object.entries(d).map(([m, g]) => `${esc(m)} ${ent(g)} g`).join(' · ') || 'rien'}</li>`).join('')}</ul>` : '<p class="mute">Aucun stock connu.</p>'}</div>
    </div></section>`;
}
function avisClaude() {
  const a = S.syn.avis_claude || {};
  return `<section class="rt-avis"><h2>Avis de Claude ${a.date ? `<span class="mute">· écrit le ${dateFr(a.date)}</span>` : ''}</h2>
    ${a.present ? `<div class="rt-avis-txt">${esc(a.texte)}</div>`
      : '<p class="mute">Pas encore d’avis. Claude le rédige à partir de l’export ci-dessous et l’enregistre dans data/bases/rentabilite/avis_claude.md (aucun envoi automatique).</p>'}
    <p><a class="rt-lien" href="/api/rentabilite/rentabilite_export.json" target="_blank" rel="noopener">Export des données d’analyse (rentabilite_export.json)</a></p></section>`;
}
function bandeau() {
  const b = S.syn.bandeau, j = S.syn.journal;
  const charges = avantCharges() ? ' · avant charges' : '';
  const m = b.meilleur, im = b.argent_immobilise;
  return `<div class="rt-bandeau">${aFaire()}
    <div class="rt-kpis">
      <div class="rt-kpi"><span class="lab">Prêts pour la boutique</span><span class="val ${b.prets ? '' : 'vide'}">${ent(b.prets)}</span>
        <span class="sous">${ent(b.en_boutique)} déjà dans la liste boutique · ${ent(b.candidats)} candidat${b.candidats > 1 ? 's' : ''} en cours</span>
        <span class="sous">${btn('aller-carte', 'Voir ce qui est en préparation', 'data-cle="sas"', 'rt-lien')}</span></div>
      <div class="rt-kpi"><span class="lab">Meilleur gain par heure de machine</span>
        ${m ? `<span class="val">${nf(m.marge_h_machine)} <small>€/h</small></span><span class="sous"><button class="rt-lien" data-act="fiche" data-id="${esc(m.id)}">${esc(m.nom)}</button> · ${baseTxt(m.base)}${charges}</span>
          ${S.syn.classement.classes.find(c => c.id === m.id)?.mesure_complete === false ? `<span class="sous">${badge('mesure incomplète : gain surestimé', 'att')}</span>` : ''}`
      : `<span class="val vide">–</span><span class="sous">Aucun candidat mesuré pour l'instant. ${btn('dlg-candidat', 'Créer un candidat', '', 'rt-lien')}</span>`}</div>
      <div class="rt-kpi"><span class="lab">Résultat des ventes déclarées</span>
        ${j.ventes.n ? `<span class="val">${nf(j.ventes.net)} <small>€</small></span><span class="sous">${ent(j.ventes.n)} vente${j.ventes.n > 1 ? 's' : ''}, ${eur(j.ventes.encaisse)} encaissés${charges}${j.ventes.sans_cout ? ` · ${j.ventes.sans_cout} sans coût connu` : ''}</span>`
      : `<span class="val vide">–</span><span class="sous">Aucune vente déclarée : rien n'est supposé. ${btn('dlg-vente', 'Déclarer une vente', '', 'rt-lien')}</span>`}</div>
      <div class="rt-kpi" title="${esc(im.formule)}"><span class="lab">Argent immobilisé</span><span class="val">${nf(im.total)} <small>€</small></span>
        <span class="sous">filament ${eur(im.filament)} · accessoires ${eur(im.accessoires)} · produits finis ${eur(im.produits_finis)}</span><span class="sous">${nat(im.nature)}</span></div>
    </div></div>`;
}
function fiabilite() {
  const f = S.syn.bandeau.fiabilite, pn = Object.entries(f.par_nature || {}), tot = pn.reduce((a, [, n]) => a + n, 0);
  const cleHyp = lab => Object.entries(S.syn.hypotheses).find(([, h]) => h.label === lab)?.[0] || '';
  const puces = [
    ...(f.a_confirmer || []).map(l => `<button class="rt-puce" data-act="action" data-action="${/stock/i.test(l) ? 'confirmer_stock' : 'confirmer_couts'}">${esc(l)} : à confirmer</button>`),
    ...(f.hypotheses_manquantes || []).map(l => `<button class="rt-puce" data-act="dlg-hypotheses" data-cle="${esc(cleHyp(l))}">${esc(l)}</button>`)];
  return `<div class="rt-fiab"><b>D'où viennent les chiffres</b>
    ${tot ? `<div class="seg">${pn.map(([n, k]) => `<i class="rt-pt ${esc(n)}" style="flex:${k};margin:0;width:auto" ${bulle(NAT[n] || n, `${k} ligne${k > 1 ? 's' : ''} de coût\n${NAT_AIDE[n] || ''}`)}></i>`).join('')}</div>
      <div class="leg">${pn.map(([n, k]) => `<span>${k} ${nat(n)}</span>`).join('')}</div><span class="mute">lignes de coût des candidats, par origine</span>`
      : '<span class="mute">Aucune ligne de coût pour l\'instant : elles apparaissent dès qu\'un candidat est mesuré.</span>'}
    ${puces.length ? `<div class="puces"><span class="mute">${puces.length} donnée${puces.length > 1 ? 's' : ''} à compléter (comptées pour zéro en attendant) :</span>${puces.join('')}</div>` : ''}</div>`;
}
function navigation() {
  const s = S.syn;
  return `<nav class="rt-nav">${s.groupes.map(g => `<div class="grp"><span class="g">${esc(g.titre)}</span>
    ${s.cartes.filter(c => c.groupe === g.cle).map(c => `<button data-act="aller-carte" data-cle="${esc(c.cle)}">${esc(c.titre)}</button>`).join('')}</div>`).join('')}</nav>`;
}
function carte(c) {
  const f = CARTES[c.cle]; if (!f) return '';
  let r;
  try { r = f(); } catch (e) { console.error('carte', c.cle, e); r = { corps: `<div class="rt-vide">Cette carte n'a pas pu s'afficher (${esc(e.message)}).</div>` }; }
  return `<article class="rt-carte ${r.large ? 'large' : ''}" id="rt-c-${esc(c.cle)}"><header><div><div class="sur">${esc(c.titre)}</div><h3>${esc(c.question)}</h3></div>
    <div class="acts">${r.acts || ''}</div></header>${r.corps}</article>`;
}

// ================================================================== CARTES : DECIDER
function ligneIdee(i) {
  const b = i.budget, ref = b?.references || {};
  let budget;
  if (!b) budget = `<div class="rt-sous">Donne un prix visé : la carte calcule à rebours combien l'objet peut coûter à imprimer.</div>`;
  else if (!b.passe) budget = `<div>${badge('Ne passe pas', 'bad')} <span class="rt-sous">À ${eur(b.prix_vise)} sur ${esc(b.canal)}, il reste ${eur(b.cout_complet_max)} pour tout fabriquer${b.hors_impression ? `, dont ${eur(b.hors_impression)} hors impression` : ''} : rien pour imprimer. Monte le prix ou change de canal.</span></div>`;
  else budget = `<div>${badge('Budget d\'impression ' + eur(b.budget_impression), 'ok')} <span class="rt-sous">pour vendre ${eur(b.prix_vise)} sur ${esc(b.canal)} avec ${pct(ref.marge_cible_pct, 0)} de marge.
      ${b.h_max != null ? `À ton débit moyen (${nf(b.ratio_g_h, 1)} g/h) : au plus <b>${duree(b.h_max)}</b> et <b>${gr(b.g_max)}</b>.`
      : `Au plus <b>${duree(b.h_max_sans_matiere)}</b> si la matière était gratuite, ou <b>${gr(b.g_max_sans_temps)}</b> si le temps l'était : la vraie limite est entre les deux.`}</span></div>
    ${calcul('idee:' + i.id, `<p><code>${fr(b.formule)}</code></p><p>Coût complet maximal : ${eur(b.cout_complet_max)} · hors impression (temps humain, accessoires) : ${eur(b.hors_impression)}.</p>
      <p>Références : ${esc(ref.imprimante || '')} à ${nf(ref.cout_horaire_machine, 3)} €/h, filament médian ${eur(ref.prix_kg)}/kg, marge cible ${pct(ref.marge_cible_pct, 0)}.
      ${b.h_max != null ? '' : 'Le débit moyen de matière sera connu dès qu\'un candidat aura un tranchage rattaché.'}</p>`)}`;
  const lien = /^https?:\/\//i.test(i.lien || '') ? `<a class="rt-lien" href="${esc(i.lien)}" target="_blank" rel="noopener noreferrer">${esc(coupe(i.lien, 48))}</a>` : esc(i.lien || '');
  return `<div class="rt-ligne" style="align-items:flex-start"><div class="corps"><div class="titre">${esc(i.nom)} ${i.demandes ? badge(`${i.demandes} demande${i.demandes > 1 ? 's' : ''} reçue${i.demandes > 1 ? 's' : ''}`, 'acc') : ''}</div>
      ${i.note ? `<div class="rt-sous">${esc(i.note)}</div>` : ''}${lien ? `<div class="rt-sous">${lien}</div>` : ''}
      <div class="rt-hyps"><label class="rt-hyp"><span>Prix visé</span><input class="rt-mini" type="number" step="any" min="0" data-idee="${esc(i.id)}" data-champ="prix_vise" value="${i.prix_vise ?? ''}" placeholder="à saisir"><span class="u">€</span></label>
        <label class="rt-hyp"><span>Temps humain</span><input class="rt-mini" type="number" step="any" min="0" data-idee="${esc(i.id)}" data-champ="min_unite" value="${i.min_unite ?? ''}"><span class="u">min</span></label>
        <label class="rt-hyp"><span>Accessoires</span><input class="rt-mini" type="number" step="any" min="0" data-idee="${esc(i.id)}" data-champ="accessoires" value="${i.accessoires ?? ''}"><span class="u">€</span></label></div>
      ${budget}</div>
    <div class="acts">${btn('idee-demande', '+1 demande', `data-id="${esc(i.id)}" title="Quelqu'un te l'a réellement demandé"`, 'mini')}
      ${btn('idee-candidat', 'En faire un candidat', `data-id="${esc(i.id)}"`, 'mini acc')}${btn('idee-ecarter', 'Écarter', `data-id="${esc(i.id)}"`, 'mini')}</div></div>`;
}
function carteIdees() {
  const d = S.syn.idees, ouvertes = d.saisies.filter(i => i.statut === 'ouverte'), autres = d.saisies.filter(i => i.statut !== 'ouverte');
  const parCat = {};
  d.deja_generables.forEach(g => (parCat[g.cat || 'Autres'] ||= []).push(g));
  const generables = Object.entries(parCat).map(([cat, l]) => `<div class="rt-sous" style="margin:8px 0 2px;text-transform:uppercase;letter-spacing:.05em">${esc(cat)}</div>
    ${l.map(g => `<div class="rt-ligne" style="padding:5px 0"><div class="corps">${esc(g.nom)}</div><div class="acts">
      ${btn('aller-onglet', 'Ouvrir', `data-onglet="${esc(g.onglet)}" title="Onglet ${esc(ONGLETS[g.onglet] || g.onglet)}"`, 'mini')}
      ${btn('candidat-source', 'Candidat', `data-genre="${esc(g.genre)}" data-ref="${esc(g.ref)}" data-nom="${esc(g.nom)}"`, 'mini')}</div></div>`).join('')}`).join('');
  return {
    acts: btn('dlg-idee', '+ Idée', '', 'acc'),
    corps: `<form class="rt-form" data-form="idee-rapide"><label>Une idée ? Note-la avant de l'oublier<input name="nom" maxlength="80" placeholder="ex. marque-page lampe articulée" required></label>
        <label class="court">Prix visé (€)<input name="prix_vise" type="number" step="any" min="0" placeholder="facultatif"></label><button class="rt-b">Ajouter</button></form>
      ${d.rappel ? alertes([{ niveau: 'attention', message: d.rappel }]) : ''}
      ${ouvertes.length ? ouvertes.map(ligneIdee).join('') : `<div class="rt-vide" style="margin-top:10px"><span>Aucune idée notée. Une idée devient intéressante quand son budget d'impression tient : donne-lui un prix visé.</span></div>`}
      ${autres.length ? bloc('idees:autres', `Idées écartées ou converties <span>(${autres.length})</span>`, autres.map(i => `<div class="rt-ligne" style="padding:5px 0"><div class="corps">${esc(i.nom)}
          <span class="rt-sous">${i.statut === 'convertie' ? 'devenue un candidat' : 'écartée : ' + esc(i.raison || 'sans raison')}</span></div><div class="acts">
          ${i.statut === 'ecartee' ? btn('idee-rouvrir', 'Rouvrir', `data-id="${esc(i.id)}"`, 'mini') : ''}${btn('idee-supprimer', '&#10005;', `data-id="${esc(i.id)}" title="Supprimer"`, 'mini danger')}</div></div>`).join('')) : ''}
      ${bloc('idees:gen', `Ce que l'application sait déjà générer <span>(${d.deja_generables.length} sans candidat sur ${d.generables_total})</span>`,
      `<div class="rt-haut">${generables || '<p class="rt-sous">Tout ce qui est générable a déjà son candidat.</p>'}</div>`)}
      ${d.projets.length ? bloc('idees:projets', `Projets enregistrés <span>(${d.projets.length})</span>`, '<div class="rt-haut">' + d.projets.map(p => `<div class="rt-ligne" style="padding:5px 0"><div class="corps">${esc(p.nom)}
          <span class="rt-sous">${esc(p.famille || '')}${p.versions > 1 ? ` · ${p.versions} versions` : ''}${p.date ? ` · ${dateFr(p.date, true)}` : ''}</span></div>
          <div class="acts">${btn('candidat-source', 'Candidat', `data-genre="projet" data-ref="${esc(p.id)}" data-nom="${esc(p.nom)}"`, 'mini')}</div></div>`).join('') + '</div>') : ''}
      <p class="rt-note">${fr(d.note)}</p>`,
  };
}
function carteAPousser() {
  const d = S.syn.a_pousser;
  const lignes = d.lignes.map(l => `<div class="rt-ligne"><div class="corps">
      <div class="titre"><button class="rt-lien" data-act="fiche" data-id="${esc(l.id)}">${esc(l.nom)}</button> ${badge(esc(l.etape_label))}
        ${l.statut === 'pause' ? badge('en pause', 'att') : ''}${l.dort ? ' ' + badge(`dort depuis ${l.jours_sommeil} j`, 'att') : ''}</div>
      <div style="display:flex;gap:10px;align-items:center;margin:5px 0"><div style="flex:1">${jauge(100 * l.faites / l.total, l.restantes <= 2 ? 'ok' : 'acc')}</div><span class="rt-sous" style="white-space:nowrap">${l.faites}/${l.total} cases</span></div>
      <div class="rt-sous">${l.manquantes.length ? 'Manque : ' + l.manquantes.map(esc).join(' · ') : 'Tout est coché.'}</div>
      <div class="rt-sous">${l.marge_h_machine != null ? `${eurh(l.marge_h_machine)} de machine ${baseTxt(l.base)}` : 'gain par heure inconnu sans mesure'}
        ${l.stock_fini ? ` · ${l.stock_fini} pièce${l.stock_fini > 1 ? 's' : ''} finie${l.stock_fini > 1 ? 's' : ''} en stock${l.argent_qui_dort ? ` (${eur(l.argent_qui_dort)} qui dorment)` : ''}` : ''}</div></div>
    <div class="acts">${l.prochaine ? `<button class="rt-b mini acc" data-act="action" data-action="${esc(l.prochaine.action)}" data-id="${esc(l.id)}" title="${esc(l.prochaine.detail || '')}">${esc(l.prochaine.label)}</button>` : ''}
      ${btn('fiche', 'Fiche', `data-id="${esc(l.id)}"`, 'mini')}</div></div>`).join('');
  return {
    corps: `${d.message ? alertes([{ niveau: 'attention', message: d.message }]) : ''}
      ${lignes || vide('<b>Aucun candidat en cours.</b> Un candidat, c\'est un objet que tu envisages de vendre : il avance de l\'idée à la boutique, case par case.', btn('dlg-candidat', 'Créer un candidat', '', 'acc'))}
      ${d.lignes.length ? `<div class="rt-chiffres">${chiffre('En cours', `${d.en_cours} / ${d.limite_en_cours}`, 'limite que tu t\'es fixée')}${chiffre('À deux cases ou moins', ent(d.proches))}
        ${chiffre('Argent qui dort', eur(d.argent_qui_dort), 'pièces finies non vendues, au coût décaissé')}</div>` : ''}
      <div class="rt-hyps">${champHyp('limite_en_cours', 'En cours au maximum')}${champHyp('jours_sommeil_alerte', 'Alerte de sommeil après')}</div>
      ${calcul('a_pousser', '<p>Ordre : les candidats actifs d\'abord, puis ceux à qui il manque le moins de cases, puis le meilleur gain par heure de machine, puis ceux qui dorment depuis le plus longtemps.</p><p>Un candidat « dort » quand rien n\'a bougé (fiche, impression, vente) depuis le nombre de jours réglé ci-dessus.</p>')}`,
  };
}
const ETIQ = { a_pousser: ['à pousser', 'ok'], prix_a_fixer: ['prix à fixer', 'att'], sous_la_cible: ['sous la marge cible', 'att'], a_revoir: ['à revoir', 'bad'] };
function carteClassement() {
  const d = S.syn.classement, L = largeur('large'), charges = avantCharges();
  if (!d.classes.length && !d.incomplets.length) return { large: true, corps: vide('<b>Rien à classer.</b> Le classement apparaît dès qu\'un candidat a un tranchage rattaché : on saura alors ce que rapporte une heure de machine pour chaque produit.', btn('dlg-candidat', 'Créer un candidat', '', 'acc')) };
  const graphe = d.classes.length > 1 ? gBarres(d.classes.map(c => ({
    nom: c.nom, v: c.marge_h_machine, id: c.id, texte: eurh(c.marge_h_machine),
    bulle: `${eurh(c.marge_h_machine)} de machine, ${baseTxt(c.base)} (${eur(c.prix)})\nnet ${eur(c.net)} par commande · marge ${pct(c.marge_pct)}\n${duree(c.heures_machine)} de machine par commande`,
  })), { L: Math.min(L, 760), fmt: eurh, titre: 'Marge nette par heure de machine' }) : '';
  return {
    large: true,
    corps: `${d.classes.length ? `${graphe ? `<div class="rt-sous" style="margin-bottom:4px">Marge nette par heure de machine (€/h)${charges ? ', avant charges' : ''}</div>${graphe}` : ''}
      <div class="rt-defile" style="margin-top:10px"><table class="rt-tbl"><tr><th>#</th><th>Produit</th><th>Étape</th><th class="n">Prix</th><th class="n">Net / commande</th><th class="n">Marge</th>
        <th class="n">€/h machine</th><th class="n" title="Avant main d'œuvre et amortissement">Contribution €/h</th><th class="n" title="Ce que le produit paie ton heure de travail">€/h humaine</th><th></th></tr>
      ${d.classes.map(c => `<tr class="clic" data-act="fiche" data-id="${esc(c.id)}"><td>${c.rang}</td><td><b>${esc(c.nom)}</b>${c.mesure_complete ? '' : ' ' + badge('mesure incomplète', 'att')}<br><small>${esc(c.canal)}${c.lot > 1 ? ` · lot de ${c.lot}` : ''}</small></td>
        <td>${esc(c.etape_label)}</td><td class="n">${eur(c.prix)}<br><small>${c.base === 'fixe' ? 'fixé' : 'conseillé'}</small></td><td class="n">${eur(c.net)}</td><td class="n">${pct(c.marge_pct)}</td>
        <td class="n"><b>${eurh(c.marge_h_machine)}</b></td><td class="n">${eurh(c.contribution_h_machine)}</td><td class="n">${eurh(c.gain_h_humaine)}</td>
        <td>${badge(...(ETIQ[c.etiquette] || [esc(c.etiquette), '']))}</td></tr>`).join('')}</table></div>` : ''}
      ${d.incomplets.length ? `<div class="rt-sous" style="margin:12px 0 2px">Pas encore classés (donnée manquante)</div>${d.incomplets.map(i => `<div class="rt-ligne" style="padding:6px 0"><div class="corps">
        <button class="rt-lien" data-act="fiche" data-id="${esc(i.id)}">${esc(i.nom)}</button> <span class="rt-sous">${esc(i.etape_label)}${i.manque?.detail ? ' · ' + fr(i.manque.detail) : ''}</span></div>
        <div class="acts">${i.manque ? `<button class="rt-b mini acc" data-act="action" data-action="${esc(i.manque.action)}" data-id="${esc(i.id)}">${esc(i.manque.label)}</button>` : ''}</div></div>`).join('')}` : ''}
      <p class="rt-note">${fr(d.note)}</p>
      ${calcul('classement', `<p><code>marge par heure de machine = net de la commande / heures de machine de la commande</code></p>
        <p><code>net = prix − frais du canal − cotisations − coût de revient complet</code> (filament, électricité, amortissement, usure, accessoires, temps humain, emballage).</p>
        <p>La contribution s'arrête avant la main d'œuvre et l'amortissement : c'est ce qu'il reste pour payer ton temps et la machine. Sans prix fixé, le calcul se fait au prix conseillé et la ligne l'indique.</p>`)}`,
  };
}
function carteSas() {
  const d = S.syn.sas;
  const attente = d.candidats.map(c => `<div class="rt-ligne"><div class="corps"><div class="titre"><button class="rt-lien" data-act="fiche" data-id="${esc(c.id)}">${esc(c.nom)}</button>
        ${c.pret ? badge('prêt', 'ok') : c.pret_force ? badge('prêt (cases assumées)', 'att') : badge(esc(c.etape_label))}</div>
      <div style="margin:4px 0">${cases(c.cases)} <span class="rt-sous">${c.faites}/${c.total}${c.prochaine && c.prochaine.cle !== 'boutique' ? ` · prochaine case : ${esc(c.prochaine.label.toLowerCase())}` : ''}</span></div>
      <div class="rt-sous">${c.prix != null ? `prix ${eur(c.prix)}` : 'prix non fixé'}${c.marge_pct != null ? ` · marge ${pct(c.marge_pct)}` : ''}${c.marge_h_machine != null ? ` · ${eurh(c.marge_h_machine)} de machine` : ''}</div></div>
    <div class="acts">${c.pret || c.pret_force ? btn('boutique-ajouter', 'Ajouter à la boutique', `data-id="${esc(c.id)}"`, 'acc')
      : (c.prochaine ? `<button class="rt-b mini acc" data-act="action" data-action="${esc(c.prochaine.action)}" data-id="${esc(c.id)}">${esc(c.prochaine.label)}</button>` : '') + btn('boutique-forcer', 'Ajouter quand même…', `data-id="${esc(c.id)}"`, 'mini')}</div></div>`).join('');
  const liste = d.boutique.length ? `<div class="rt-defile"><table class="rt-tbl"><tr><th>Produit</th><th class="n">Prix</th><th class="n">Plancher</th><th class="n">Marge</th><th class="n">€/h machine</th><th class="n">Stock fini</th><th>Ajouté</th><th></th></tr>
    ${d.boutique.map(f => `<tr><td><button class="rt-lien" data-act="fiche" data-id="${esc(f.ref)}"><b>${esc(f.titre || f.nom)}</b></button>
        ${f.controles_forces?.length ? ' ' + `<span class="rt-badge att" title="${esc(f.controles_forces.map(x => `${x.label} : ${x.raison}`).join('\n'))}">${f.controles_forces.length} case${f.controles_forces.length > 1 ? 's' : ''} assumée${f.controles_forces.length > 1 ? 's' : ''}</span>` : ''}
        ${f.derive?.alerte ? `<br><small style="color:var(--rt-att)">${fr(f.derive.alerte)}</small>` : ''}<br><small>${esc(f.canal)}${f.lot_vente > 1 ? ` · lot de ${f.lot_vente}` : ''}${f.sur_commande ? ' · sur commande' : ''}</small></td>
      <td class="n"><b>${eur(f.prix)}</b></td><td class="n">${eur(f.prix_plancher)}</td><td class="n">${pct(f.marge_pct)}</td><td class="n">${eurh(f.marge_h_machine)}</td><td class="n">${ent(f.stock_fini)}</td>
      <td>${dateFr(f.ajoute_le, true)}</td><td class="n">${f.derive?.alerte ? btn('boutique-ajouter', 'Mettre à jour', `data-id="${esc(f.ref)}" title="Refige la fiche avec les coûts d'aujourd'hui"`, 'mini acc') : ''}
        ${btn('boutique-retirer', 'Retirer', `data-id="${esc(f.ref)}"`, 'mini danger')}</td></tr>`).join('')}</table></div>` : '';
  return {
    large: true,
    acts: d.boutique.length ? `<a class="rt-b" style="text-decoration:none;border:1px solid var(--rt-trait);background:var(--btn);color:var(--rt-encre)" href="${esc(d.exports.csv)}" download="shw3dlab_boutique.csv">Exporter en CSV</a>
      <a class="rt-b" style="text-decoration:none;border:1px solid var(--rt-trait);background:var(--btn);color:var(--rt-encre)" href="${esc(d.exports.json)}" download="shw3dlab_boutique.json">Exporter en JSON</a>` : '',
    corps: `<div class="rt-sous" style="margin-bottom:2px">En préparation, avant la boutique (${d.candidats.length})</div>
      ${attente || vide('Aucun produit en préparation. Les candidats y arrivent dès leur création et en sortent quand leurs dix cases sont cochées.', btn('dlg-candidat', 'Créer un candidat', '', 'acc'))}
      <div class="rt-sous" style="margin:14px 0 2px">Liste prête pour la boutique (${d.boutique.length})</div>
      ${liste || vide('La liste est vide. « Ajouter à la boutique » y fige le prix, le coût et la marge du jour : c\'est le fichier que la future boutique lira.')}
      <p class="rt-note">${fr(d.note)}</p>
      ${calcul('sas', '<p>Dix cases, chacune vérifiée par une donnée et jamais par une impression : tranchage complet, temps humain, prix fixé, prix au-dessus du plancher, marge cible atteinte, impression réelle réussie, matière en stock, fiche rédigée, photos faites, droits vérifiés.</p><p>Une case peut être assumée (« Ajouter quand même ») : la raison est alors inscrite dans la fiche exportée.</p><p>L\'export CSV compte 34 colonnes (séparateur point-virgule, décimales avec un point) ; l\'export JSON porte le format <code>shw3dlab.boutique</code> version 1.</p>')}`,
  };
}

// ================================================================== CARTES : PRODUIRE
const nomBobine = id => S.syn.consommables.bobines.find(b => b.id === id)?.nom || id;
const nomCanal = id => S.syn.canaux.find(c => c.id === id)?.nom || id || '';
function carteConsommables() {
  const d = S.syn.consommables, conf = S.syn.confirmations?.stock;
  const bobines = d.bobines.map(b => {
    const cls = b.pct == null ? '' : b.pct < 15 ? 'bad' : b.pct < 35 ? 'att' : 'ok';
    const infos = [
      b.rythme_g_j != null ? `rythme ${nf(b.rythme_g_j, 1)} g/j${b.couverture_j != null ? ` : tient ${nf(b.couverture_j, 0)} j, rupture vers le ${dateFr(b.rupture_le, true)}` : ''}` : 'rythme de consommation inconnu',
      b.point_commande_g != null ? `point de commande ${gr(b.point_commande_g)}` : '',
      b.besoin_g ? `besoin des lots prévus ${gr(b.besoin_g)}` : '',
      ...b.usages.slice(0, 3).map(u => `de quoi faire ${u.unites_faisables} × ${esc(u.nom)}`),
    ].filter(Boolean).join(' · ');
    return `<div class="rt-bob"><i class="c" style="background:${esc(b.couleur || '#888')}"></i>
      <div><b>${esc(b.nom)}</b> <span class="rt-sous">${esc(b.matiere || '')} · ${eur(b.prix_kg)}/kg</span> ${b.a_commander ? badge(`à commander${b.bobines_a_commander > 1 ? ' × ' + b.bobines_a_commander : ''}`, 'bad') : ''}${b.fin_de_bobine ? ' ' + badge('fin de bobine', 'att') : ''}</div>
      ${jauge(b.pct, cls, `${gr(b.restant_g)} sur ${gr(b.initial_g)}`)}
      <div style="text-align:right;white-space:nowrap"><b>${gr(b.restant_g)}</b> <span class="rt-sous">${eur(b.valeur)}</span> ${btn('aller-onglet', 'Gérer dans Atelier', 'data-onglet="atelier" title="Pesée, chargement, bobine vide : onglet Atelier, section Bobines"', 'mini')}</div>
      <div class="d">${infos}${b.raisons.length ? `<br><span style="color:var(--rt-att)">${b.raisons.map(fr).join(' ; ')}</span>` : ''}
        ${b.finir_avec.length ? `<br>Pour finir la bobine : ${b.finir_avec.map(f => `<button class="rt-lien" data-act="fiche" data-id="${esc(f.id)}">${esc(f.nom)}</button> (${f.jeux} jeu${f.jeux > 1 ? 'x' : ''}, ${f.unites} pièce${f.unites > 1 ? 's' : ''}, reste ${gr(f.reste_apres_g)})`).join(' · ')}` : ''}</div></div>`;
  }).join('');
  const courses = d.courses.length ? `<table class="rt-tbl">${d.courses.map(c => `<tr><td><b>${esc(c.quoi)}</b><br><small>${fr(c.pourquoi)}</small></td>
      <td class="n">${c.combien != null ? ent(c.combien) + ' ' + esc(c.unite) : 'quantité à décider'}</td><td class="n">${c.cout_estime != null ? '≈ ' + eur(c.cout_estime) : '–'} ${nat(c.nature_cout)}</td></tr>`).join('')}</table>
      <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">${btn('copier-courses', 'Copier la liste de courses')}${btn('dlg-achat', 'Déclarer un achat')}</div>`
    : `<div class="rt-sous">${fr(d.courses_texte)}</div>`;
  const acc = `${d.accessoires.length ? `<div class="rt-defile"><table class="rt-tbl"><tr><th>Accessoire</th><th class="n">Stock</th><th class="n">Seuil</th><th class="n">Prix unitaire</th><th class="n">Valeur</th><th></th></tr>
      ${d.accessoires.map(a => `<tr><td><b>${esc(a.nom)}</b> ${a.a_commander ? badge('à commander', 'bad') : ''}<br><small>${a.utilise_par?.length ? 'utilisé par ' + a.utilise_par.map(u => esc(u.nom || u)).join(', ') : 'rattaché à aucun candidat'}${a.compte_le ? ` · compté le ${dateFr(a.compte_le, true)}` : ''}</small></td>
        <td class="n"><input class="rt-mini" type="number" step="any" min="0" data-accessoire="${esc(a.id)}" data-champ="stock" value="${a.stock ?? ''}" placeholder="à compter"></td>
        <td class="n"><input class="rt-mini" type="number" step="any" min="0" data-accessoire="${esc(a.id)}" data-champ="seuil" value="${a.seuil ?? ''}"></td>
        <td class="n"><input class="rt-mini" type="number" step="any" min="0" data-accessoire="${esc(a.id)}" data-champ="prix_unitaire" value="${a.prix_unitaire ?? ''}"> €</td>
        <td class="n">${eur(a.valeur)}</td><td class="n">${btn('accessoire-supprimer', '&#10005;', `data-id="${esc(a.id)}" title="Supprimer"`, 'mini danger')}</td></tr>`).join('')}</table></div>`
    : '<p class="rt-sous">Anneaux, sachets, colle, étiquettes : ce qui n\'est pas du filament. Rattache-les ensuite à un candidat dans sa fiche pour qu\'ils entrent dans son coût.</p>'}
    <form class="rt-form" data-form="accessoire" style="margin-top:8px"><label>Nouvel accessoire<input name="nom" maxlength="60" placeholder="ex. anneau brisé 25 mm" required></label>
      <label class="court">Prix unitaire (€)<input name="prix_unitaire" type="number" step="any" min="0"></label><label class="court">En stock<input name="stock" type="number" step="any" min="0"></label>
      <label class="court">Seuil d'alerte<input name="seuil" type="number" step="any" min="0"></label><button class="rt-b">Ajouter</button></form>`;
  return {
    acts: conf ? `<span class="rt-badge ok" title="Tu as attesté que ce stock est le tien">stock confirmé le ${dateFr(conf, true)}</span>${btn('dlg-confirmer', 'Revoir', 'data-quoi="stock"', 'mini')}` : btn('dlg-confirmer', 'Confirmer le stock', 'data-quoi="stock"', 'acc'),
    corps: `${alertes(d.alertes)}${bobines || vide('Aucune bobine enregistrée.', btn('aller-onglet', 'Gérer dans Atelier', 'data-onglet="atelier"'))}
      <div class="rt-chiffres">${chiffre('Stock total (filament, accessoires, produits finis)', eur(d.valeur.total), nat(d.valeur.nature))}
        ${chiffre('Consommation', d.rythme.disponible ? nf(d.rythme.total_g_j, 1) + ' g/j' : '–', d.rythme.disponible ? `sur ${d.rythme.fenetre_j} j, ${d.rythme.n} déductions` : 'historique insuffisant')}
        ${chiffre('À commander', ent(d.courses.length), d.courses.length ? 'voir la liste ci-dessous' : 'rien d\'après les données')}</div>
      <div class="rt-hyps">${champHyp('delai_reappro_j', 'Livraison du filament')}${champHyp('reserve_bobine_g', 'Fond de bobine gardé')}${champHyp('seuil_fin_bobine_g', 'Fin de bobine sous')}${champHyp('horizon_reappro_j', 'Couvrir')}</div>
      <div class="rt-sous" style="margin:10px 0 4px">Liste de courses</div>${courses}
      ${bloc('conso:accessoires', `Accessoires et emballages <span>(${d.accessoires.length})</span>`, acc)}
      ${calcul('consommables', `<p>Valeur : <code>${fr(d.valeur.formule)}</code></p><p>Rythme : grammes réellement déduits du stock sur la fenêtre réglée, par bobine. Il faut au moins 5 déductions sur 14 jours, sinon aucun rythme n'est affiché.</p>
        <p>Point de commande : <code>rythme × délai de livraison + réserve</code>. Fin de bobine : sous le seuil réglé, la carte propose le produit qui la vide le mieux (5 % de marge de sécurité sur les grammes).</p>
        ${d.rythme.message ? `<p>${fr(d.rythme.message)}</p>` : ''}`)}`,
  };
}
function carteParc() {
  const d = S.syn.parc;
  const corps = d.imprimantes.map(i => {
    const ch = i.cout_horaire, r = i.remboursement, o = i.occupation, hd = i.heures_dispo_jour, p = i.potentiel;
    const propre = S.syn.hypotheses && hd.valeur != null && hd.source !== 'hypothèse générale';
    return `<div style="padding:4px 0 12px;border-bottom:1px solid var(--rt-trait);margin-bottom:10px">
      <div style="font-weight:600;font-size:14.5px">${esc(i.nom)} <span class="rt-sous">${esc(i.modele || '')}${i.couleurs > 1 ? ` · ${i.couleurs} couleurs` : ''}</span>
        ${i.origine === 'couts' ? `<span class="rt-badge" title="Aucune imprimante déclarée : reconstituée depuis les Coûts de l’atelier">depuis Coûts de l’atelier</span>` : ''}</div>
      <div class="rt-chiffres">${chiffre('Coût de l\'heure', nf(ch.total, 3) + ' €/h', Object.values(i.natures || {}).includes('a_confirmer') ? nat('a_confirmer') : nat('saisie'))}
        ${chiffre('Occupation sur 7 j', o ? pct(o.sur_7j_pct, 0) : '–', o ? `${duree(i.journal.heures_7j)} déclarées` : 'heures disponibles à saisir')}
        ${chiffre('Occupation sur 30 j', o ? pct(o.sur_30j_pct, 0) : '–', o ? `${duree(i.journal.heures_30j)} déclarées` : '')}
        ${chiffre('Usure', pct(i.usure_vie_pct, 1), `${duree(i.journal.heures)} sur ${ent(i.vie_h)} h de vie`)}</div>
      ${gPile([{ label: 'Amortissement', v: ch.amortissement, couleur: 'var(--rt-s1)', hex: '#338ced' }, { label: 'Usure (buse, plateau)', v: ch.usure, couleur: 'var(--rt-s2)', hex: '#e76624' },
        { label: 'Électricité', v: ch.energie, couleur: 'var(--rt-s3)', hex: '#00a888' }], v => nf(v, 3) + ' €/h')}
      <div class="rt-hyps"><label class="rt-hyp ${hd.valeur == null ? 'manque' : ''}" title="${esc(hd.source || '')}"><span>Heures d'impression possibles par jour</span>
        <input class="rt-mini" type="number" step="any" min="0" max="24" data-hdispo="${esc(i.id)}" value="${propre ? hd.valeur : ''}" placeholder="${hd.valeur ?? 'à saisir'}"><span class="u">h</span>${nat(hd.nature)}</label></div>
      <div style="margin:8px 0 4px;font-size:12.5px">Remboursement de la machine : <b>${eur(r.rembourse)}</b> sur ${eur(r.prix_achat)} (${pct(r.pct, 0)}) ${nat(r.nature)}</div>${jauge(r.pct, 'ok')}
      <div class="rt-sous" style="margin-top:4px">${r.pour_finir ? `Encore ${ent(r.pour_finir.unites)} unité${r.pour_finir.unites > 1 ? 's' : ''} de « ${esc(r.pour_finir.nom)} » ${baseTxt(r.pour_finir.base)} (≈ ${duree(r.pour_finir.heures)} d'impression) pour la rembourser.` : 'Aucun candidat à prix connu sur cette machine : impossible de dire combien de ventes la rembourseraient.'}</div>
      ${p ? `<div class="rt-sous" style="margin-top:6px">Potentiel : ${duree(p.heures_libres_30j)} libres sur 30 jours, soit jusqu'à <b style="color:var(--rt-encre)">${eur(p.eur, 0)}</b> avec « ${esc(p.produit)} ». ${fr(p.note)}</div>` : ''}
      <div class="rt-sous" style="margin-top:6px">Calage des durées : ${i.coef_temps.valeur != null ? `les impressions durent ×${nf(i.coef_temps.valeur, 2)} le temps du trancheur (${i.coef_temps.n} mesures)` : fr(i.coef_temps.message)}.</div>
      ${calcul('parc:' + i.id, `<p>Coût de l'heure : <code>${fr(ch.formule)}</code> = ${nf(ch.amortissement, 4)} + ${nf(ch.usure, 4)} + ${nf(ch.energie, 4)} €/h, avec ${eur(i.prix_achat)} d'achat, ${ent(i.vie_h)} h de vie et ${ent(i.puissance_w)} W.</p>
        ${o ? `<p>Occupation : <code>${fr(o.formule)}</code></p>` : ''}<p>Remboursement : ${fr(r.note)}${r.pour_finir ? ` <code>${fr(r.pour_finir.formule)}</code>` : ''}</p>`)}</div>`;
  }).join('');
  return { acts: btn('dlg-confirmer', 'Coûts de l’atelier', 'data-quoi="couts"', 'mini'), corps: corps + alertes(d.alertes) };
}
function carteLot() {
  const d = S.lot || S.syn.lot, imps = S.syn.parc.imprimantes;
  const LIM = { besoin: 'limité par le besoin', heures: 'limité par les heures', filament: 'limité par le filament' };
  const lots = d.lots.map(l => `<div class="rt-ligne" style="align-items:flex-start"><div class="corps"><div class="titre"><button class="rt-lien" data-act="fiche" data-id="${esc(l.id)}">${esc(l.nom)}</button>
        ${badge(`${l.jeux} jeu${l.jeux > 1 ? 'x' : ''} de plateaux`, 'acc')} ${badge(LIM[l.limite] || esc(l.limite || ''))}</div>
      <div class="rt-sous">${esc(l.imprimante.nom)} · ${l.pieces_lancees} pièce${l.pieces_lancees > 1 ? 's' : ''} lancée${l.pieces_lancees > 1 ? 's' : ''}${l.pieces_bonnes_attendues !== l.pieces_lancees ? `, ${nf(l.pieces_bonnes_attendues, 1)} bonnes attendues` : ''}
        · ${duree(l.heures)} · ${Object.entries(l.grammes).map(([b, g]) => `${gr(g)} de ${esc(nomBobine(b))}`).join(' + ')}${l.qualite ? ` · qualité ${esc(l.qualite)}` : ''}</div>
      <div class="rt-sous">Coût décaissé ${eur(l.cout_decaisse)} · si tout se vend ${baseTxt(l.base_prix)} : ${eur(l.valeur_si_vendu)} encaissés, <b style="color:var(--rt-encre)">${eur(l.net_si_vendu)}</b> nets (${eurh(l.marge_h_machine)} de machine)</div>
      ${l.plafonne ? `<div class="rt-sous" style="color:var(--rt-att)">Plafonné à un jeu : aucun besoin saisi (stock cible ou commandes en attente). On ne fabrique pas un stock que personne n'a demandé.</div>` : l.besoin_connu ? `<div class="rt-sous">Besoin connu : ${ent(l.besoin_unites)} unité${l.besoin_unites > 1 ? 's' : ''}.</div>` : ''}
      ${l.note ? `<div class="rt-sous">${fr(l.note)}</div>` : ''}</div></div>`).join('');
  return {
    corps: `<form class="rt-form" data-form="lot">${imps.map(i => `<label>${esc(i.nom)} : heures disponibles maintenant<input name="h:${esc(i.id)}" type="number" step="any" min="0" value="${S.lotFenetres[i.id] ?? ''}"
          placeholder="${i.heures_dispo_jour.valeur != null ? 'par défaut ' + nf(i.heures_dispo_jour.valeur, 1) + ' h' : 'à saisir'}"></label>`).join('')}
        <label class="chk" style="flex:0 0 auto" title="Écarte les candidats non autorisés à imprimer sans surveillance"><input type="checkbox" name="nuit" ${S.lotNuit ? 'checked' : ''}> Lot de nuit</label><button class="rt-b acc">Calculer le lot</button></form>
      ${d.message ? alertes([{ niveau: 'info', message: d.message, action: d.fenetres_manquantes?.length ? 'saisir_hypotheses' : '' }]) : ''}
      ${lots || (d.message ? '' : `<div class="rt-vide" style="margin-top:10px"><span>Aucun lot à proposer : il faut au moins un candidat entièrement mesuré, avec du filament en stock et une durée qui tient dans la fenêtre.</span></div>`)}
      ${d.lots.length ? `<div class="rt-chiffres">${chiffre('Durée totale', duree(d.total.heures))}${chiffre('Filament', gr(d.total.grammes))}${chiffre('Coût décaissé', eur(d.total.cout_decaisse))}
        ${chiffre('Net si tout se vend', eur(d.total.net_si_vendu), 'potentiel, pas une prévision')}</div>
        <div class="rt-sous">Stock après ce lot : ${Object.entries(d.stock_apres).map(([b, g]) => `${esc(nomBobine(b))} ${gr(g)}`).join(' · ')}.
          Heures restantes : ${Object.entries(d.heures_restantes).map(([i, h]) => `${esc(imps.find(x => x.id === i)?.nom || i)} ${duree(h)}`).join(' · ') || '–'}.</div>
        <div style="margin-top:10px">${btn('lot-preparer', 'Préparer dans l\'onglet Impression', '', 'acc')} <span class="rt-sous">Rien n'est lancé d'ici : l'impression reste ton bouton, suivi d'une confirmation.</span></div>` : ''}
      ${d.ecartes?.length ? bloc('lot:ecartes', `Candidats écartés de ce lot <span>(${d.ecartes.length})</span>`, d.ecartes.map(e => `<div class="rt-ligne" style="padding:5px 0"><div class="corps">
        <button class="rt-lien" data-act="fiche" data-id="${esc(e.id)}">${esc(e.nom)}</button> <span class="rt-sous">${fr(e.raison)}</span></div></div>`).join('')) : ''}
      <p class="rt-note">${fr(d.note)}</p>
      ${calcul('lot', '<p>Remplissage par gain décroissant : le candidat qui rapporte le plus par heure de machine passe en premier, tant que la durée d\'un jeu de plateaux tient dans les heures restantes et que chaque bobine a assez de filament (réserve déduite).</p><p>Le nombre de jeux est borné par le besoin connu (stock cible + commandes en attente − stock fini). Sans besoin saisi : un seul jeu.</p>')}`,
  };
}
const ETAT_JALON = { ok: 'ok', a_risque: 'att', depasse: 'bad', manquant: '' };
function carteCalendrier() {
  const d = S.syn.calendrier, L = largeur();
  const ligne = o => {
    const p = o.planning?.jalons?.some(j => j.date) ? o.planning : null, f = p ? p.faisable : null;   // sans delais saisis : la date seule
    return `<div class="rt-occ"><div class="j">${o.jours}<small>jour${o.jours > 1 ? 's' : ''}</small></div>
      <div><b>${esc(o.nom)}</b> <span class="rt-sous" title="${esc(o.regle)}">${dateFr(o.date)}</span> ${o.id === d.premiere_cible ? badge('première cible', 'acc') : ''}
        ${p ? `<div class="rt-jalons">${p.jalons.map(j => `<span class="rt-badge ${ETAT_JALON[j.etat] || ''}" title="${esc(j.formule + (j.manque ? ' · manque : ' + j.manque : ''))}">${esc(j.label.toLowerCase())} : ${j.date ? dateFr(j.date, true) : '?'}${j.etat === 'depasse' ? ' (dépassé)' : j.etat === 'a_risque' ? ' (serré)' : ''}</span>`).join('')}</div>` : ''}
        ${p?.raisons?.length ? `<div class="rt-sous">${p.raisons.map(fr).join(' ; ')}</div>` : ''}
        ${o.candidats?.length ? `<div class="rt-sous">Candidats visés : ${o.candidats.map(c => `<button class="rt-lien" data-act="fiche" data-id="${esc(c.id)}">${esc(c.nom)}</button>${c.faisable === false ? ' (hors d\'atteinte)' : c.faisable ? ' (atteignable)' : ''}`).join(', ')}</div>` : ''}</div>
      <div>${f === true ? badge('atteignable', 'ok') : f === false ? badge('hors d\'atteinte', 'bad') : badge('à déterminer')}
        ${o.nature === 'saisie' ? btn('occasion-supprimer', '&#10005;', `data-id="${esc(o.id)}" title="Supprimer cette date"`, 'mini danger') : ''}</div></div>`;
  };
  const proches = d.occasions.slice(0, 5), suite = d.occasions.slice(5);
  return {
    corps: `${d.message ? alertes([{ niveau: d.premiere_cible ? 'info' : 'attention', message: d.message }]) : ''}
      ${gFrise(d.occasions, L)}
      <div class="rt-legende"><span><i style="background:#3ddc97;border-radius:50%"></i>atteignable</span><span><i style="background:#ff4d6d;border-radius:50%"></i>hors d'atteinte</span><span><i style="background:#8a93a3;border-radius:50%"></i>à déterminer</span></div>
      <div class="rt-hyps">${champHyp('avance_mise_en_ligne_j', 'Annonce en ligne')}${champHyp('delai_expedition_j', 'Livraison au client')}</div>
      ${proches.map(ligne).join('')}
      ${suite.length ? bloc('cal:suite', `Occasions suivantes <span>(${suite.length})</span>`, suite.map(ligne).join('')) : ''}
      ${bloc('cal:perso', 'Ajouter une date à toi <span>(marché local, rentrée, soldes…)</span>', `<form class="rt-form" data-form="occasion" style="margin-top:8px"><label>Nom<input name="nom" maxlength="60" placeholder="ex. marché de Noël du village" required></label>
        <label class="court" style="flex-basis:150px">Date<input name="date" type="date" min="${aujourdhui()}" required></label><button class="rt-b">Ajouter</button></form>`)}
      <p class="rt-note">${fr(d.note)} Pour viser une occasion avec un produit, coche-la dans la fiche du candidat.</p>
      ${calcul('calendrier', '<p>Jalons calculés à rebours depuis la date : <code>dernière expédition = date − délai de livraison au client</code>, <code>fin de production = dernière expédition − 1 jour</code>, <code>annonce en ligne = date − avance de mise en ligne</code>.</p><p>Pour un candidat visé, la fin de production tient aussi compte de sa capacité (heures disponibles par jour ÷ heures de machine par unité).</p><p>Aucune saisonnalité de ventes n\'est supposée : ce sont des dates, pas des prévisions.</p>')}`,
  };
}

// ================================================================== CARTES : PROTEGER
function choixCandidat() {
  const l = S.syn.candidats.filter(c => c.statut !== 'ecarte');
  return l.length > 1 ? `<select data-choix-candidat aria-label="Candidat affiché" style="width:auto;max-width:240px;margin:0">${l.map(c => `<option value="${esc(c.id)}" ${c.id === S.cand ? 'selected' : ''}>${esc(c.nom)}</option>`).join('')}</select>` : '';
}
const sansCandidat = quoi => vide(`<b>Aucun candidat.</b> ${quoi}`, btn('dlg-candidat', 'Créer un candidat', '', 'acc'));
const sansMesure = a => vide(`<b>« ${esc(a.nom)} » n'est pas encore mesuré.</b> Le coût se calcule à partir d'un tranchage réel (temps et grammes) ou, à défaut, de valeurs que tu saisis.`, btn('action', 'Mesurer', `data-action="mesurer" data-id="${esc(a.id)}"`, 'acc'));
const ORIGINES = { tranchage: 'tranchage', saisie: 'saisie à la main', reel: 'impression réelle chronométrée' };
function blocCout(a, ou) {
  const c = a.cout, u = c.unite, m = c.mesure || {};
  return `${alertes(c.alertes, a.id)}
    <div class="rt-chiffres">${chiffre('Coût complet par unité', eur(u.complet, 3), c.complet ? '' : 'mesure incomplète', c.complet ? '' : 'mauvais')}${chiffre('Dont décaissé', eur(u.decaisse, 3), 'filament, électricité, accessoires')}
      ${chiffre('Par commande', eur(c.commande.complet), 'emballage et temps')}${chiffre('Machine par unité', duree(c.heures_machine_unite), `${gr(c.grammes_unite)} de filament`)}
      ${chiffre('Taux d\'échec compté', pct(c.taux_echec.pct, 1), nat(c.taux_echec.nature))}</div>
    <div class="rt-sous">Où part l'argent d'une commande de ${a.lot_vente > 1 ? a.lot_vente + ' unités' : 'une unité'} :</div>
    ${gPile(Object.keys(POSTES).map(k => c.repartition.find(r => r.poste === k)).filter(Boolean).map(r => ({ label: r.label, v: r.montant, couleur: POSTES[r.poste], hex: POSTES_HEX[r.poste] })), v => eur(v))}
    <div class="rt-defile"><table class="rt-tbl"><tr><th>Poste</th><th class="n">Montant</th><th>Portée</th><th>D'où vient le chiffre</th></tr>
    ${c.lignes.map(l => `<tr title="${fr(l.formule)}"><td><i class="rt-pt" style="background:${POSTES[l.poste] || '#8a93a3'}"></i>${esc(l.label)}${l.decaisse ? '' : ' <small title="Ne sort pas de la caisse à chaque vente">(non décaissé)</small>'}</td>
      <td class="n">${eur(l.montant, 3)}</td><td>${l.portee === 'commande' ? 'par commande' : 'par unité'}</td><td>${nat(l.nature)}</td></tr>`).join('')}</table></div>
    <div class="rt-sous" style="margin-top:6px">Mesure : ${esc(ORIGINES[m.origine] || m.origine || '–')}${m.job ? ` du job ${esc(m.job)}` : ''}${m.qualite ? `, qualité ${esc(m.qualite)}` : ''}${m.date ? `, le ${dateFr(m.date, true)}` : ''}
      · ${c.pieces} pièce${c.pieces > 1 ? 's' : ''} sur ${c.plateaux} plateau${c.plateaux > 1 ? 'x' : ''} · ${esc(c.imprimante.nom)} à ${nf(c.imprimante.cout_horaire, 3)} €/h${c.coef_temps && c.coef_temps !== 1 ? ` · durées ×${nf(c.coef_temps, 2)} (calage réel)` : ''}</div>
    ${calcul(`cout:${ou}:${a.id}`, c.lignes.map(l => `<p><b>${esc(l.label)}</b> : <code>${fr(l.formule)}</code> = ${eur(l.montant, 4)}</p>`).join('') + `<p>Taux d'échec : ${fr(c.taux_echec.source || '')}. Seule l'impression est majorée par les pièces jetées, pas l'emballage.</p>`)}`;
}
function carteCout() {
  const a = cand(S.cand);
  if (!a) return { corps: sansCandidat('Le coût de revient se calcule par candidat : filament, électricité, machine, accessoires, temps humain, emballage.') };
  return { acts: choixCandidat() + btn('fiche', 'Ouvrir la fiche', `data-id="${esc(a.id)}"`, 'mini'), corps: a.cout.disponible ? blocCout(a, 'carte') : sansMesure(a) };
}
function resultatsSim(r, pr, base) {
  const sous = r && pr.plancher != null && r.prix < pr.plancher - 0.005;
  return `${chiffre('Net par commande', r ? eur(r.net) : '–', avantCharges() ? 'avant charges' : 'après charges', r ? (r.net > 0 ? 'bon' : 'mauvais') : '')}
    ${chiffre('Marge nette (sur le prix hors port)', r ? pct(r.marge_pct) : '–', `cible ${pct(pr.marge_cible_pct, 0)}`, r && r.marge_pct != null ? (r.marge_pct >= pr.marge_cible_pct - .05 ? 'bon' : sous ? 'mauvais' : '') : '')}
    ${chiffre('Par heure de machine', r ? eurh(r.marge_h_machine) : '–', r ? `${duree(r.heures_machine)} par commande` : '')}
    ${chiffre('Ton heure payée', r && r.gain_h_humaine != null ? eurh(r.gain_h_humaine) : '–', r && r.heures_humaines ? `${nf(r.heures_humaines * 60, 1)} min par commande` : 'temps humain à saisir')}
    ${chiffre('Frais du canal', r ? eur(r.frais_plateforme) : '–', base || '')}`;
}
function blocPrix(a, ou) {
  const pr = a.prix, r = a.resultat || a.resultat_conseille, canal = a.canal, L = largeur(ou === 'fiche' ? 'fiche' : '');
  const depart = pr.fixe ?? pr.conseille ?? pr.plancher, maxi = Math.ceil(Math.max(depart || 0, pr.conseille || 0, pr.plancher || 0) * 1.8) || 10;
  const natCanal = k => { const v = Object.values(k.natures || {}); return nat(v.includes('manquant') ? 'manquant' : v.includes('a_confirmer') ? 'a_confirmer' : v[0]); };
  const principal = a.sensibilite?.find(s => s.principal);
  return `${alertes(a.alertes.filter(x => ['sous_plancher', 'marge_inatteignable', 'goulot_humain', 'cotisations_manquantes', 'canal_incomplet', 'canal_a_verifier'].includes(x.code)), a.id)}
    <div class="rt-chiffres">${chiffre('Prix plancher', eur(pr.plancher), 'en dessous, tu perds')}${chiffre('Plancher de trésorerie', eur(pr.plancher_tresorerie), 'couvre seulement les dépenses')}
      ${chiffre('Prix conseillé', pr.conseille != null ? eur(pr.conseille) : 'inatteignable', `pour ${pct(pr.marge_cible_pct, 0)} de marge nette`, pr.conseille == null ? 'mauvais' : '')}
      ${chiffre('Prix fixé', pr.fixe != null ? eur(pr.fixe) : 'non fixé', `${esc(canal.nom)}${pr.lot > 1 ? ` · lot de ${pr.lot}` : ''}`)}</div>
    <div class="rt-sim" data-sim="${esc(a.id)}" data-canal="${esc(canal.id)}" data-ou="${ou}">
      <div class="regle">${gRegle(pr, null, L - 26)}</div>
      <div class="cmd"><span class="rt-sous">Essayer un prix${pr.lot > 1 ? ` (lot de ${pr.lot})` : ''}</span><input type="range" min="0" max="${maxi}" step="0.05" value="${depart ?? 0}" data-sim-prix aria-label="Prix à essayer">
        <input type="number" min="0" step="0.05" value="${depart != null ? depart.toFixed(2) : ''}" data-sim-prix aria-label="Prix à essayer en euros"> €
        ${btn('fixer-prix', pr.fixe != null ? 'Changer le prix' : 'Fixer ce prix', `data-id="${esc(a.id)}"`, 'acc')}</div>
      <div class="rt-chiffres" data-sim-res>${resultatsSim(r, pr, a.base_resultat === 'fixe' ? 'au prix fixé' : 'au prix conseillé')}</div>
      ${pr.arrondis.length ? `<div class="rt-arrondis">Prix ronds proches du conseillé : ${pr.arrondis.map(x => `<button class="rt-b mini" data-act="sim-arrondi" data-prix="${x.prix}" title="marge ${pct(x.marge_pct)}">${eur(x.prix)}</button>`).join('')}</div>` : ''}
    </div>
    <div class="rt-hyps">${champHyp('cotisations_pct', 'Cotisations et impôts')}<span class="rt-hyp"><span>Marge nette visée</span><b>${pct(pr.marge_cible_pct, 0)}</b>${btn('dlg-confirmer', 'modifier', 'data-quoi="couts"', 'rt-lien')}</span></div>
    ${a.par_canal?.length ? bloc(`prix:canaux:${ou}`, `Comparer les canaux de vente <span>(${a.par_canal.length})</span>`, `<div class="rt-defile"><table class="rt-tbl"><tr><th>Canal</th><th class="n">Frais</th><th class="n">Plancher</th><th class="n">Conseillé</th><th class="n">Prix fixé</th><th class="n">Net</th><th class="n">€/h machine</th></tr>
      ${a.par_canal.map(k => `<tr><td><b>${esc(k.nom)}</b>${k.canal === canal.id ? ' ' + badge('canal du candidat', 'acc') : ''}</td>
        <td class="n">${pct(k.pct, 1)} + ${eur((k.fixe_commande || 0) + (k.annonce || 0))} ${natCanal(k)}</td>
        <td class="n">${eur(k.plancher)}</td><td class="n">${k.conseille != null ? eur(k.conseille) : 'inatteignable'}</td>
        <td class="n"><input class="rt-mini" type="number" step="0.05" min="0" data-prix-canal="${esc(k.canal)}" data-id="${esc(a.id)}" value="${k.prix_fixe ?? ''}" placeholder="–"> €</td>
        <td class="n">${k.resultat ? eur(k.resultat.net) : '–'}<br><small>${k.base === 'fixe' ? 'au prix fixé' : k.base ? 'au conseillé' : ''}</small></td><td class="n">${k.resultat ? eurh(k.resultat.marge_h_machine) : '–'}</td></tr>`).join('')}</table></div>
      <p class="rt-sous">Les frais de chaque canal se règlent dans ${btn('dlg-hypotheses', 'Hypothèses', 'data-cle="canaux"', 'rt-lien')}.</p>`) : ''}
    ${a.lots?.length ? bloc(`prix:lots:${ou}`, 'Vendre par lot <span>(remise maximale sans perdre la marge)</span>', `<div class="rt-defile"><table class="rt-tbl"><tr><th>Lot</th><th class="n">Plancher</th><th class="n">Conseillé</th><th class="n">Soit par unité</th><th class="n">Remise maximale</th><th class="n">Net du lot</th><th class="n">€/h machine</th></tr>
      ${a.lots.map(l => `<tr><td>${l.lot} unité${l.lot > 1 ? 's' : ''}</td><td class="n">${eur(l.plancher)}</td><td class="n">${l.conseille != null ? eur(l.conseille) : '–'}</td><td class="n">${eur(l.prix_unite)}</td>
        <td class="n">${l.remise_max_pct != null ? pct(l.remise_max_pct, 0) : '–'}</td><td class="n">${l.resultat ? eur(l.resultat.net) : '–'}</td><td class="n">${l.resultat ? eurh(l.resultat.marge_h_machine) : '–'}</td></tr>`).join('')}</table></div>
      <p class="rt-sous">Les frais fixes d'une commande (annonce, paiement, emballage) ne sont payés qu'une fois par lot : c'est ce qui autorise la remise.</p>`) : ''}
    ${a.sensibilite?.length ? bloc(`prix:sens:${ou}`, 'Qu\'est-ce qui fait bouger la marge ? <span>(effet sur le net d\'une commande)</span>', `<div style="margin-top:8px">${gBarres([...a.sensibilite].sort((x, y) => Math.abs(y.ecart_net) - Math.abs(x.ecart_net)).map(s => ({
      nom: s.label.replace(/ EUR/g, ' €'), v: s.ecart_net, texte: signe(s.ecart_net) + ' €', bulle: `net ${eur(s.net)} · marge ${pct(s.marge_pct)} · ${eurh(s.marge_h_machine)} de machine`,
    })), { L: L - 4, fmt: v => signe(v) + ' €', signees: true, titre: 'Effet sur le net d\'une commande' })}</div>
      <div class="rt-legende"><span><i style="background:var(--rt-s1)"></i>le net monte</span><span><i style="background:#eb6263"></i>le net baisse</span></div>
      <p class="rt-sous">Chaque barre rejoue tout le calcul avec une seule donnée changée. ${principal ? `Premier levier de coût : <b style="color:var(--rt-encre)">${fr(principal.label.toLowerCase())}</b>.` : ''}</p>`) : ''}
    ${calcul(`prix:${ou}:${a.id}`, `<p><code>prix plancher = (coût complet + frais fixes du canal + port payé − port facturé) / (1 − commission − cotisations)</code> : le prix où le net vaut zéro.</p>
      <p><code>prix conseillé = même calcul avec la marge cible ajoutée au dénominateur</code>. S'il est « inatteignable », commission + cotisations + marge dépassent 100 % du prix.</p>
      <p>Plancher de trésorerie : même calcul avec le seul coût décaissé (sans ton temps ni l'amortissement).</p>
      <p>Canal ${esc(canal.nom)} : ${pct(canal.pct, 1)} de commission, ${eur(canal.fixe_commande)} fixe par commande, ${eur(canal.annonce)} d'annonce. ${fr(canal.note || '')}</p>`)}`;
}
function cartePrix() {
  const a = cand(S.cand);
  if (!a) return { corps: sansCandidat('Le prix plancher et le prix conseillé se calculent à partir du coût de revient et des frais du canal de vente.') };
  return { acts: choixCandidat() + btn('fiche', 'Ouvrir la fiche', `data-id="${esc(a.id)}"`, 'mini'), corps: a.cout.disponible ? blocPrix(a, 'carte') : sansMesure(a) };
}
function ligneJournal(l) {
  const quand = dateFr(l.t, true);
  if (l.genre === 'vente') return `<tr><td>${quand}</td><td>${badge('vente', 'ok')}</td><td><b>${esc(l.nom || 'hors candidat')}</b> × ${l.qte}<br><small>${esc(nomCanal(l.canal))}${l.frais_reels != null ? ` · frais réels ${eur(l.frais_reels)}` : ' · frais calculés'}${l.port_paye ? ` · port payé ${eur(l.port_paye)}` : ''}${l.couts ? '' : ' · coût inconnu à cette date'}</small></td>
    <td class="n"><b>${eur(l.encaisse)}</b></td><td class="n">${btn('journal-annuler', 'Retirer', `data-genre="vente" data-id="${esc(l.id)}"`, 'mini danger')}</td></tr>`;
  if (l.genre === 'achat') return `<tr><td>${quand}</td><td>${badge('achat')}</td><td><b>${esc(l.libelle || l.nature)}</b><br><small>${esc(l.nature)}${l.grammes ? ` · ${gr(l.grammes)}` : ''}</small></td>
    <td class="n"><b>− ${eur(l.montant)}</b></td><td class="n">${btn('journal-annuler', 'Retirer', `data-genre="achat" data-id="${esc(l.id)}"`, 'mini danger')}</td></tr>`;
  const g = Object.entries(l.grammes || {}).map(([b, x]) => `${gr(x)} de ${esc(nomBobine(b))}`).join(' + ');
  return `<tr><td>${quand}</td><td>${l.pieces_ratees ? badge(l.pieces_bonnes ? 'impression, avec rebut' : 'impression ratée', 'bad') : badge('impression', 'acc')}</td>
    <td><b>${esc(l.nom || 'hors candidat')}</b> · ${l.pieces_bonnes} bonne${l.pieces_bonnes > 1 ? 's' : ''}${l.pieces_ratees ? `, ${l.pieces_ratees} jetée${l.pieces_ratees > 1 ? 's' : ''}` : ''}${l.cause ? ` (${esc((CAUSES[l.cause] || l.cause).toLowerCase())})` : ''}
      <br><small>${l.jeux} jeu${l.jeux > 1 ? 'x' : ''}${l.duree_reelle_s ? ` · ${duree(l.duree_reelle_s / 3600)} réelles` : ''}${l.duree_prevue_s ? ` · ${duree(l.duree_prevue_s / 3600)} prévues` : ''}${g ? ` · ${g}${l.deduit ? ' déduits du stock' : ' (non déduits ici)'}` : ''}</small></td>
    <td class="n"></td><td class="n">${btn('journal-annuler', 'Retirer', `data-genre="impression" data-id="${esc(l.id)}" ${l.deduit ? 'data-rend="1"' : ''}`, 'mini danger')}</td></tr>`;
}
function carteJournal() {
  const d = S.syn.journal, v = d.ventes, seuil = S.syn.marge.seuil_rentabilite, L = largeur('large');
  const mois = [...d.mois].filter(m => m.mois !== '?').sort((a, b) => a.mois.localeCompare(b.mois)).slice(-12);
  const charges = avantCharges() ? ' (avant charges)' : '';
  return {
    large: true,
    acts: btn('dlg-vente', '+ Vente', '', 'acc') + btn('dlg-impression', '+ Impression') + btn('dlg-achat', '+ Achat'),
    corps: `${d.message ? vide(fr(d.message)) : ''}
      ${v.n || d.achats.n ? `<div class="rt-chiffres">${chiffre('Encaissé', eur(v.encaisse), `${v.n} vente${v.n > 1 ? 's' : ''}, ${v.unites} unité${v.unites > 1 ? 's' : ''}`)}
        ${chiffre('Frais des canaux', eur(v.frais), v.frais_calcules ? `${v.frais_calcules} calculés, non relevés` : 'tous relevés')}
        ${chiffre('Marge de trésorerie', eur(v.marge_tresorerie), 'encaissé − frais − coût décaissé' + charges, v.marge_tresorerie > 0 ? 'bon' : v.n ? 'mauvais' : '')}
        ${chiffre('Net', eur(v.net), 'après ton temps et la machine' + charges, v.net > 0 ? 'bon' : v.n ? 'mauvais' : '')}
        ${chiffre('Achats déclarés', eur(d.achats.total), `${d.achats.n} achat${d.achats.n > 1 ? 's' : ''}`)}
        ${chiffre('Trésorerie du journal', eur(d.tresorerie), 'entré − sorti, tout compris', d.tresorerie > 0 ? 'bon' : d.tresorerie < 0 ? 'mauvais' : '')}</div>` : ''}
      ${mois.length >= 2 ? `<div class="rt-sous" style="margin-top:8px">Par mois, en euros</div>${gColonnes(mois, [{ cle: 'encaisse', label: 'Encaissé', couleur: 'var(--rt-s1)' }, { cle: 'net', label: 'Net (après tous les coûts)', couleur: 'var(--rt-s2)' }], Math.min(L, 860))}` : ''}
      ${mois.length ? bloc('journal:mois', `Détail par mois <span>(${mois.length})</span>`, `<div class="rt-defile"><table class="rt-tbl"><tr><th>Mois</th><th class="n">Commandes</th><th class="n">Encaissé</th><th class="n">Frais</th><th class="n">Coût décaissé</th><th class="n">Marge de trésorerie</th><th class="n">Net</th><th class="n">Achats</th><th class="n">Charges fixes</th><th class="n">Résultat</th></tr>
        ${[...mois].reverse().map(m => `<tr><td>${esc(moisFr(m.mois))}</td><td class="n">${m.commandes}</td><td class="n">${eur(m.encaisse)}</td><td class="n">${eur(m.frais)}</td><td class="n">${eur(m.cout_decaisse)}</td><td class="n">${eur(m.marge_tresorerie)}</td>
          <td class="n">${eur(m.net)}</td><td class="n">${eur(m.achats)}</td><td class="n">${eur(m.charges_fixes)}</td><td class="n"><b>${eur(m.resultat)}</b></td></tr>`).join('')}</table></div>
        <p class="rt-sous">Résultat = marge de trésorerie − charges fixes du mois.</p>`) : ''}
      <div class="rt-sous" style="margin:10px 0 2px">Seuil de trésorerie mensuel (hors temps humain et amortissement) : ${seuil.disponible ? `<b style="color:var(--rt-encre)">${ent(seuil.commandes_mois)} commande${seuil.commandes_mois > 1 ? 's' : ''} par mois</b>${seuil.complet && seuil.complet.disponible ? ` ; seuil complet (temps payé, machine amortie) : <b style="color:var(--rt-encre)">${ent(seuil.complet.commandes_mois)} commande${seuil.complet.commandes_mois > 1 ? 's' : ''}</b>` : ''} pour couvrir ${eur(d.charges_fixes_mois)} de charges fixes <span title="${esc(seuil.base || '')}">(${fr(seuil.formule || '')})</span>` : fr(seuil.message || '')}
        ${btn('dlg-hypotheses', 'Charges fixes', 'data-cle="charges"', 'rt-lien')}</div>
      ${d.dernieres.length ? `<div class="rt-sous" style="margin:12px 0 2px">Dernières lignes${d.nb_lignes > d.dernieres.length ? ` (${d.dernieres.length} sur ${d.nb_lignes})` : ''}</div>
        <div class="rt-defile"><table class="rt-tbl">${d.dernieres.map(ligneJournal).join('')}</table></div>` : ''}
      <p class="rt-note">${fr(d.note)}</p>
      ${calcul('journal', '<p><code>marge de trésorerie = encaissé − frais du canal − port payé − cotisations − coût décaissé des unités vendues</code></p><p><code>net = même calcul avec le coût complet</code> (ton temps et l\'amortissement compris).</p><p><code>trésorerie du journal = encaissé − frais − port − cotisations − achats déclarés</code></p><p>Le coût de revient est recopié dans chaque vente au moment où elle est saisie : une hausse de coût ultérieure ne réécrit pas le passé. Annuler une impression rend son filament au stock.</p>')}`,
  };
}
const CARTES = { idees: carteIdees, a_pousser: carteAPousser, classement: carteClassement, sas: carteSas, consommables: carteConsommables, parc: carteParc, lot: carteLot, calendrier: carteCalendrier, cout: carteCout, prix: cartePrix, journal: carteJournal };

// ================================================================== FICHE D'UN CANDIDAT (tiroir)
// Le parcours central : reperer un candidat -> son cout, sa marge, son gain par heure -> « Ajouter a la boutique ».
const elTiroir = document.createElement('aside'); elTiroir.className = 'rt-tiroir'; elTiroir.id = 'rt-tiroir';
async function ouvrirFiche(id, section) {
  try {
    const r = await appel('/api/rentabilite/candidats/' + encodeURIComponent(id));
    const meme = S.fiche?.id === id;
    S.fiche = { id, candidat: r.candidat, analyse: r.analyse, m: meme ? S.fiche.m : { manuel: [{}] }, y: meme ? S.fiche.y : 0 };
    S.cand = id;
  } catch (e) { dire(e.message, true); return; }
  if (!elTiroir.isConnected) document.body.appendChild(elTiroir);
  rendreFiche();
  const s = section && elTiroir.querySelector('#rtf-' + section);
  if (s) { s.scrollIntoView({ block: 'start' }); s.querySelector('input:not([type=checkbox]):not([type=hidden]),select,textarea')?.focus({ preventScroll: true }); S.fiche.y = elTiroir.querySelector('.corps').scrollTop; }
  if (!S.tranchages) chargerTranchages();
}
async function chargerTranchages() {
  try {
    const [t, q] = await Promise.all([appel('/api/rentabilite/tranchages?tous=1'), S.qualites ? S.qualites : appel('/api/qualites').catch(() => ({}))]);
    S.tranchages = t.jobs; S.qualites = q;
    if (S.fiche) rendreFiche();
  } catch (e) { S.tranchages = []; }
}
async function rechargerFiche() {
  try { const r = await appel('/api/rentabilite/candidats/' + encodeURIComponent(S.fiche.id)); S.fiche.candidat = r.candidat; S.fiche.analyse = r.analyse; }
  catch { fermerFiche(); }
}
function fermerFiche() { S.fiche = null; elTiroir.remove(); }
const INDICES = [
  ['couche_mm', 'Hauteur de couche (mm)', 'num'], ['parois', 'Parois (périmètres)', 'num'], ['remplissage_pct', 'Remplissage (%)', 'num'],
  ['motif_remplissage', 'Motif de remplissage', { grille: 'grille', gyroide: 'gyroïde', lignes: 'lignes', concentrique: 'concentrique', nid_abeille: 'nid d\'abeille' }],
  ['dessus_dessous', 'Couches pleines dessus / dessous', 'num'], ['supports', 'Supports', { non: 'aucun', auto: 'automatiques', arbre: 'en arbre', plateau_seulement: 'depuis le plateau seulement' }],
  ['bordure_mm', 'Bordure d\'adhérence (mm)', 'num'], ['orientation', 'Orientation', { a_plat: 'à plat', debout: 'debout', tel_quel: 'tel quel' }],
  ['matiere', 'Matière conseillée', { PLA: 'PLA', 'PLA+': 'PLA+', PETG: 'PETG', TPU: 'TPU', ABS: 'ABS' }], ['vitesse', 'Vitesse', { normale: 'normale', lente: 'lente' }],
  ['joint', 'Couture', { cache: 'cachée', aligne: 'alignée', aleatoire: 'aléatoire' }], ['precision', 'Précision', { fonctionnelle: 'fonctionnelle (jeux à respecter)', visuelle: 'visuelle' }],
  ['premiere_couche_soignee', 'Première couche soignée', 'bool'], ['lissage_dessus', 'Lissage du dessus', 'bool'], ['remarques', 'Remarques', 'txt'],
];
const champC = (cle, label, c, o = {}) => `<label>${label}<input type="${o.type || 'number'}" ${o.type ? '' : 'step="any" min="0"'} data-cchamp="${cle}" data-ctype="${o.t || (o.type ? 'txt' : 'num')}" value="${esc(c[cle] ?? '')}" placeholder="${esc(o.ph || '')}" ${o.max ? `maxlength="${o.max}"` : ''}></label>`;
function sectionMesure(c, a) {
  const f = S.fiche, m = (c.mesures || []).find(x => x.id === c.mesure_active), jobs = S.tranchages, ap = f.m.apercu;
  const actif = m ? `<div class="rt-defile"><table class="rt-tbl"><tr><th>Plateau</th><th class="n">Temps</th><th class="n">Filament</th><th>Bobine</th></tr>
      ${m.plateaux.map(p => `<tr><td>${esc(p.id)}${p.nb ? ` <small>${p.nb} élément${p.nb > 1 ? 's' : ''}</small>` : ''}</td><td class="n">${duree(p.temps_s / 3600)}</td><td class="n">${gr(p.filament_g)}${p.purge_g ? ` <small>+ ${gr(p.purge_g)} de purge</small>` : ''}</td><td>${esc(p.bobine_nom || nomBobine(p.bobine) || '–')}</td></tr>`).join('')}</table></div>
    <div class="rt-sous" style="margin-top:4px">${esc(ORIGINES[m.origine] || m.origine)}${m.job ? ` du job ${esc(m.job)}` : ''}${m.qualite ? `, qualité ${esc(m.qualite)}` : ''}, le ${dateFr(m.date, true)} · <b style="color:var(--rt-encre)">${m.pieces} pièce${m.pieces > 1 ? 's' : ''} vendable${m.pieces > 1 ? 's' : ''}</b> ${nat(m.origine === 'tranchage' ? 'tranchage' : m.origine === 'reel' ? 'mesure' : 'saisie')}
      ${m.dimensions_mm ? ` · ${m.dimensions_mm.map(x => nf(x, 1)).join(' × ')} mm` : ''}</div>
    ${m.complet ? '' : alertes([{ niveau: 'attention', message: `Mesure incomplète : plateau${m.plateaux_manquants.length > 1 ? 'x' : ''} ${m.plateaux_manquants.join(', ')} non tranché${m.plateaux_manquants.length > 1 ? 's' : ''} dans cette qualité. Le coût affiché est sous-estimé.` }])}
    ${(c.mesures || []).length > 1 ? `<div class="rt-form" style="margin-top:8px"><label>Mesure utilisée pour les calculs<select data-cchamp="mesure_active" data-ctype="txt">${c.mesures.map(x => `<option value="${esc(x.id)}" ${x.id === c.mesure_active ? 'selected' : ''}>${dateFr(x.date, true)} · ${esc(ORIGINES[x.origine] || x.origine)}${x.qualite ? ' · ' + esc(x.qualite) : ''} · ${x.pieces} pièce${x.pieces > 1 ? 's' : ''}${x.complet ? '' : ' · incomplète'}</option>`).join('')}</select></label>
      ${btn('mesure-retirer', 'Retirer cette mesure', `data-mid="${esc(m.id)}"`, 'danger')}</div>` : `<div style="margin-top:6px">${btn('mesure-retirer', 'Retirer cette mesure', `data-mid="${esc(m.id)}"`, 'mini danger')}</div>`}`
    : `<div class="rt-vide"><span><b>Aucune mesure.</b> Sans temps ni grammes, aucun coût ne peut être calculé. Rattache un tranchage réel de l'atelier, ou saisis des valeurs à la main en attendant.</span></div>`;
  // choix d'un tranchage reel
  const courant = A().S?.gen?.job, jobSel = f.m.job || (jobs || []).find(j => j.job === courant)?.job || (c.source?.params?.job) || (jobs || []).find(x => Object.values(x.qualites).some(q => q.complet))?.job || jobs?.[0]?.job || '';
  const j = (jobs || []).find(x => x.job === jobSel);
  const qs = [...new Set([...Object.keys(j?.qualites || {}), ...Object.keys(S.qualites || {})])];
  const qSel = f.m.qualite && qs.includes(f.m.qualite) ? f.m.qualite : (Object.entries(j?.qualites || {}).find(([, v]) => v.complet)?.[0] || Object.keys(j?.qualites || {})[0] || qs[0] || 'normal');
  const etatQ = q => { const v = j?.qualites?.[q]; return v ? (v.complet ? 'tranché' : `${v.tranches.length} plateau${v.tranches.length > 1 ? 'x' : ''} sur ${j.plateaux.length}`) : 'à trancher'; };
  const tranchage = jobs == null ? '<p class="rt-sous">Lecture des objets générés…</p>' : !jobs.length ? `<p class="rt-sous">Aucun objet généré dans l'atelier pour l'instant. Génère-le dans un onglet de création, tranche-le dans l'onglet Impression (Plateaux préparés), puis reviens ici.</p>`
    : `<div class="rt-form"><label style="flex:3 1 260px">Objet généré dans l'atelier<select data-m="job">${jobs.map(x => `<option value="${esc(x.job)}" ${x.job === jobSel ? 'selected' : ''}>${dateFr(x.date, true)} · ${x.pieces} pièce${x.pieces > 1 ? 's' : ''} · ${esc(coupe(x.types.join(', '), 34))} · ${Object.keys(x.qualites).length ? 'tranché' : 'jamais tranché'}${x.job === courant ? ' · généré à l\'instant' : ''}</option>`).join('')}</select></label>
        <label class="court" style="flex-basis:150px">Qualité<select data-m="qualite">${qs.map(q => `<option value="${esc(q)}" ${q === qSel ? 'selected' : ''}>${esc(S.qualites?.[q]?.label || q)} (${etatQ(q)})</option>`).join('')}</select></label>
        <label class="court">Pièces vendables<input type="number" min="1" step="1" data-m="pieces" value="${esc(f.m.pieces ?? '')}" placeholder="${j ? j.pieces + ' détectée' + (j.pieces > 1 ? 's' : '') : ''}"></label>
        ${btn('mesure-apercu', 'Relire le tranchage', `data-job="${esc(jobSel)}" data-qualite="${esc(qSel)}"`)}</div>
      ${j ? `<p class="rt-sous">Job ${esc(j.job)} · ${j.plateaux.length} plateau${j.plateaux.length > 1 ? 'x' : ''}${j.multicolore ? ' · plusieurs bobines' : ''} · ${j.dimensions_mm.map(x => nf(x, 1)).join(' × ')} mm. Un tranchage n'est ni une impression ni une vente : il sert seulement à chiffrer l'objet.</p>` : ''}
      ${ap && ap.job === jobSel && ap.qualite === qSel ? `<div class="rt-sim">${ap.plateaux.length ? `<table class="rt-tbl">${ap.plateaux.map(p => `<tr><td>${esc(p.id)}</td><td class="n">${duree(p.temps_s / 3600)}</td><td class="n">${gr(p.filament_g)}</td><td>${esc(p.bobine_nom || p.bobine || '')}</td></tr>`).join('')}
            <tr><td><b>Total pour ${ap.pieces} pièce${ap.pieces > 1 ? 's' : ''}</b></td><td class="n"><b>${duree(ap.plateaux.reduce((s, p) => s + p.temps_s, 0) / 3600)}</b></td><td class="n"><b>${gr(ap.plateaux.reduce((s, p) => s + p.filament_g, 0))}</b></td><td>${nat('tranchage')}</td></tr></table>` : ''}
          ${ap.a_trancher.length ? `<div class="rt-alerte attention" style="margin:8px 0"><span>${ap.a_trancher.length} plateau${ap.a_trancher.length > 1 ? 'x' : ''} pas encore tranché${ap.a_trancher.length > 1 ? 's' : ''} dans cette qualité : ${ap.plateaux_manquants.map(esc).join(', ')}.</span>
            ${btn('mesure-trancher', 'Trancher maintenant', '', 'mini acc')}</div><div class="rt-sous" id="rtf-tranche-etat">Le tranchage se fait sur ce poste (aucune imprimante n'est contactée) et prend de quelques secondes à quelques minutes.</div>` : ''}
          <div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap">${ap.plateaux.length ? btn('mesure-rattacher', ap.complet ? 'Rattacher cette mesure' : 'Rattacher quand même (incomplète)', '', ap.complet ? 'acc' : '') : ''}
            <span class="rt-sous">${fr(ap.note || '')}</span></div></div>` : ''}`;
  const manuel = `${S.syn.consommables.bobines.length ? '' : alertes([{ niveau: 'attention', message: "Aucune bobine dans le stock : sans prix au kilo, la matière sera comptée pour zéro. Enregistre d'abord la bobine dans l'onglet Atelier (section Bobines)." }])}<div data-manuel>${f.m.manuel.map((r, i) => `<div class="rt-form" style="margin-bottom:6px" data-ligne="${i}"><label class="court">Heures<input type="number" min="0" step="1" data-mm="h" value="${esc(r.h ?? '')}"></label><label class="court">Minutes<input type="number" min="0" max="59" step="1" data-mm="min" value="${esc(r.min ?? '')}"></label>
      <label class="court">Filament (g)<input type="number" min="0" step="any" data-mm="g" value="${esc(r.g ?? '')}"></label>
      <label>Bobine<select data-mm="bobine">${S.syn.consommables.bobines.map(b => `<option value="${esc(b.id)}" ${b.id === r.bobine ? 'selected' : ''}>${esc(b.nom)} (${eur(b.prix_kg)}/kg)</option>`).join('')}</select></label>
      ${f.m.manuel.length > 1 ? btn('manuel-moins', '&#10005;', `data-i="${i}" title="Retirer ce plateau"`, 'mini danger') : ''}</div>`).join('')}
    <div class="rt-form"><label class="court">Pièces vendables<input type="number" min="1" step="1" data-mm-pieces value="${esc(f.m.manuelPieces ?? '')}"></label>
      <label style="flex:2 1 220px">D'où viennent ces valeurs<select data-mm-origine><option value="saisie" ${f.m.manuelOrigine !== 'reel' ? 'selected' : ''}>Estimation (autre trancheur, à la louche)</option><option value="reel" ${f.m.manuelOrigine === 'reel' ? 'selected' : ''}>Impression réelle chronométrée et pesée</option></select></label>
      ${btn('manuel-plus', '+ plateau')}${btn('manuel-rattacher', 'Enregistrer cette mesure', '', 'acc')}</div></div>`;
  return `<section id="rtf-mesure"><h4>Mesure : temps et matière</h4>${actif}
    ${bloc('fiche:tranchage', 'Rattacher un tranchage réel de l\'atelier', `<div style="margin-top:8px">${tranchage}</div>`)}
    ${bloc('fiche:manuel', 'Saisir le temps et les grammes à la main', `<div style="margin-top:8px">${manuel}</div>`)}</section>`;
}
function sectionReglages(c, a) {
  const canaux = S.syn.canaux, imps = S.syn.parc.imprimantes, accs = S.syn.consommables.accessoires, te = hyp('taux_echec_pct');
  const conso = (c.consommables || []).map((x, i) => `<div class="rt-form" style="margin-bottom:6px" data-conso="${i}"><label>Accessoire<input data-ck="nom" maxlength="60" value="${esc(x.nom)}" list="rt-accessoires"></label>
      <label class="court">Quantité par pièce<input type="number" min="0" step="any" data-ck="qte" value="${esc(x.qte ?? 1)}"></label><label class="court">Prix unitaire (€)<input type="number" min="0" step="any" data-ck="prix_unitaire" value="${esc(x.prix_unitaire ?? 0)}"></label>
      <input type="hidden" data-ck="accessoire" value="${esc(x.accessoire || '')}">${x.accessoire ? badge('lié au stock', 'ok') : ''}${btn('conso-moins', '&#10005;', `data-i="${i}" title="Retirer"`, 'mini danger')}</div>`).join('');
  return `<section id="rtf-temps"><h4>Réglages du produit</h4>
    <div class="g4">${champC('min_unite', 'Temps humain par pièce (min)', c, { ph: 'à chronométrer' })}${champC('taux_echec_pct', 'Taux d\'échec supposé (%)', c, { ph: te?.valeur != null ? `hypothèse générale ${te.valeur}` : 'hypothèse générale' })}
      ${champC('emballage', 'Emballage par commande (€)', c, { ph: `par défaut ${nf(S.syn.couts.emballage)}` })}${champC('lot_vente', 'Vendu par lot de', c, { t: 'int' })}</div>
    <div class="g4"><label>Canal de vente<select data-cchamp="canal" data-ctype="txt">${canaux.map(k => `<option value="${esc(k.id)}" ${k.id === a.canal.id ? 'selected' : ''}>${esc(k.nom)}</option>`).join('')}</select></label>
      <label>Type de vente<select data-cchamp="type_vente" data-ctype="txt"><option value="standard" ${c.type_vente !== 'personnalise' ? 'selected' : ''}>Standard (stockable)</option><option value="personnalise" ${c.type_vente === 'personnalise' ? 'selected' : ''}>Personnalisé (sur commande)</option></select></label>
      ${champC('port_facture', 'Port facturé au client (€)', c)}${champC('port_paye', 'Port payé au transporteur (€)', c)}</div>
    ${imps.length > 1 ? `<label>Imprimante affectée<select data-cchamp="imprimante" data-ctype="txt"><option value="">Celle de la mesure, sinon la première du parc</option>${imps.map(i => `<option value="${esc(i.id)}" ${i.id === c.imprimante ? 'selected' : ''}>${esc(i.nom)} (${nf(i.cout_horaire.total, 3)} €/h)</option>`).join('')}</select></label>` : ''}
    <div class="rt-sous" style="margin:10px 0 4px">Accessoires de chaque pièce (anneau, aimant, sachet…)</div>${conso}
    <datalist id="rt-accessoires">${accs.map(x => `<option value="${esc(x.nom)}"></option>`).join('')}</datalist>
    ${btn('conso-plus', '+ accessoire', '', 'mini')} <span class="rt-sous">Un nom identique à un accessoire du stock (carte Consommables) le relie et reprend son prix.</span></section>`;
}
function sectionFiche(c) {
  const fi = c.fiche || {};
  return `<section id="rtf-fiche"><h4>Fiche pour la boutique</h4>
    <label>Titre de l'annonce<input data-cfiche="titre" maxlength="140" value="${esc(fi.titre || '')}" placeholder="ce que le client lira en premier"></label>
    <label>Description<textarea data-cfiche="description" rows="4" maxlength="4000" placeholder="matière, dimensions, ce qui est personnalisable, ce qui est inclus">${esc(fi.description || '')}</textarea></label>
    <div class="g2"><label>Mots-clés (séparés par des virgules)<input data-cfiche="mots_cles" maxlength="300" value="${esc(fi.mots_cles || '')}"></label>
      <label>Entretien et précautions<input data-cfiche="entretien" maxlength="600" value="${esc(fi.entretien || '')}" placeholder="ex. ne pas laisser en plein soleil (PLA)"></label></div>
    <label class="chk"><input type="checkbox" data-cchamp="photo" data-ctype="bool" ${c.photo ? 'checked' : ''}> Les photos de l'annonce sont faites</label>
    <label class="chk"><input type="checkbox" data-cchamp="droits_verifies" data-ctype="bool" ${c.droits_verifies ? 'checked' : ''}> Les droits sont vérifiés : police, modèle 3D, image ou marque utilisés peuvent être vendus</label>
    <label>Ce qui a été vérifié (licence de la police, source du modèle…)<input data-cchamp="droits_note" data-ctype="txt" maxlength="300" value="${esc(c.droits_note || '')}"></label></section>`;
}
function sectionSuivi(c, a) {
  const st = a.stock, cap = a.capacite, occ = S.syn.calendrier.occasions, vus = new Set();
  const choix = occ.filter(o => { const k = o.nature === 'saisie' ? o.id : o.cle; if (vus.has(k)) return false; vus.add(k); return true; });
  return `<section id="rtf-suivi"><h4>Stock, besoin et occasions</h4>
    <div class="rt-chiffres">${chiffre('Pièces finies en stock', ent(st.fini), 'initial + bonnes − vendues')}${chiffre('Faisables avec le stock', st.unites_faisables != null ? ent(st.unites_faisables) : '–', st.limite_par ? `limite : ${esc(st.limite_par)}` : 'inconnu sans mesure')}
      ${chiffre('Capacité', cap ? nf(cap.unites_jour, 1) + ' / jour' : '–', cap ? nat(cap.nature) : 'heures disponibles à saisir')}</div>
    <div class="g3">${champC('stock_initial', 'Pièces finies déjà comptées', c)}${champC('stock_cible', 'Stock cible à tenir', c, { ph: 'aucun' })}${champC('commandes_en_attente', 'Unités commandées à produire', c)}</div>
    <label>Impression sans surveillance (lot de nuit)<select data-cchamp="nuit_autorisee" data-ctype="tri"><option value="" ${c.nuit_autorisee == null ? 'selected' : ''}>Non précisé</option><option value="1" ${c.nuit_autorisee === true ? 'selected' : ''}>Autorisée</option><option value="0" ${c.nuit_autorisee === false ? 'selected' : ''}>Jamais la nuit</option></select></label>
    <div class="rt-sous" style="margin:8px 0 4px">Occasions visées par ce produit</div>
    <div style="display:flex;flex-wrap:wrap;gap:4px 14px">${choix.map(o => { const k = o.nature === 'saisie' ? o.id : o.cle; return `<label class="chk" style="margin:2px 0"><input type="checkbox" data-occ="${esc(k)}" ${(c.occasions || []).includes(k) || (c.occasions || []).includes(o.id) ? 'checked' : ''}> ${esc(o.nom)}</label>`; }).join('')}</div>
    <label>Notes<textarea data-cchamp="notes" data-ctype="txt" rows="2" maxlength="2000">${esc(c.notes || '')}</textarea></label></section>`;
}
function sectionIndices(c) {
  const d = c.impression || {}, listes = Object.entries(d).filter(([k]) => !INDICES.some(i => i[0] === k));
  return `<section id="rtf-indices"><h4>Meilleure façon de l'imprimer</h4>
    <p class="rt-sous" style="margin-top:0">Des intentions, indépendantes de la machine : l'onglet Impression les traduit en réglages pour chaque imprimante. Vide = laissé au choix de l'onglet Impression.</p>
    <div class="g3">${INDICES.filter(i => i[2] !== 'bool' && i[2] !== 'txt').map(([k, l, t]) => t === 'num'
      ? `<label>${l}<input type="number" step="any" min="0" data-indice="${k}" data-itype="num" value="${esc(d[k] ?? '')}"></label>`
      : `<label>${l}<select data-indice="${k}" data-itype="choix"><option value="">non précisé</option>${Object.entries(t).map(([v, lab]) => `<option value="${esc(v)}" ${(d[k] === false ? 'non' : d[k]) === v ? 'selected' : ''}>${esc(lab)}</option>`).join('')}</select></label>`).join('')}</div>
    <div style="display:flex;gap:6px 18px;flex-wrap:wrap">${INDICES.filter(i => i[2] === 'bool').map(([k, l]) => `<label class="chk"><input type="checkbox" data-indice="${k}" data-itype="bool" ${d[k] ? 'checked' : ''}> ${l}</label>`).join('')}</div>
    <label>Remarques<input data-indice="remarques" data-itype="txt" maxlength="200" value="${esc(d.remarques || '')}"></label>
    ${listes.length ? `<p class="rt-sous">Aussi transmis par le générateur (conservé tel quel) : ${listes.map(([k, v]) => `<code>${esc(k)}</code> = ${esc(JSON.stringify(v))}`).join(' · ')}</p>` : ''}</section>`;
}
function rendreFiche() {
  const f = S.fiche; if (!f) return;
  const c = f.candidat, a = f.analyse, ctl = a.controle, pr = a.prix, r = a.resultat || a.resultat_conseille, j = a.journal;
  const corpsEl = elTiroir.querySelector('.corps'), foc = memoFocus(elTiroir); if (corpsEl) f.y = corpsEl.scrollTop;
  const STATUT = { actif: ['en cours', 'acc'], pause: ['en pause', 'att'], boutique: ['dans la liste boutique', 'ok'], ecarte: ['écarté', 'bad'] };
  const SRC = { creer: 'onglet Créer', c3d: 'Création 3D', catalogue: 'catalogue SHWork', keycaps: 'Keycaps', projet: 'projet enregistré', libre: 'idée libre' };
  const base = a.base_resultat === 'fixe' ? 'au prix fixé' : a.base_resultat ? 'au prix conseillé' : '';
  const fin = c.statut === 'boutique' ? btn('boutique-retirer', 'Retirer de la liste boutique', `data-id="${esc(c.id)}"`, 'danger')
    : c.statut === 'pause' ? btn('candidat-statut', 'Reprendre ce candidat', `data-id="${esc(c.id)}" data-statut="actif"`)
      : c.statut === 'ecarte' ? btn('candidat-statut', 'Rouvrir ce candidat', `data-id="${esc(c.id)}" data-statut="actif"`)
        : btn('candidat-statut', 'Mettre en pause', `data-id="${esc(c.id)}" data-statut="pause"`) + btn('candidat-ecarter', 'Écarter…', `data-id="${esc(c.id)}"`);
  const cta = c.statut === 'boutique' ? `${btn('boutique-ajouter', 'Mettre la fiche boutique à jour', `data-id="${esc(c.id)}" title="Refige prix, coût et marge avec les données d'aujourd'hui"`, 'acc')}`
    : ctl.pret || ctl.pret_force ? btn('boutique-ajouter', 'Ajouter à la boutique', `data-id="${esc(c.id)}"`, 'acc')
      : `${ctl.prochaine ? `<button class="rt-b acc" data-act="action" data-action="${esc(ctl.prochaine.action)}" data-id="${esc(c.id)}">${esc(ctl.prochaine.label)}</button>` : ''}${btn('boutique-forcer', 'Ajouter quand même…', `data-id="${esc(c.id)}"`)}`;
  elTiroir.innerHTML = `<header><div class="l1"><input class="nom" data-cchamp="nom" data-ctype="txt" maxlength="80" value="${esc(c.nom)}" aria-label="Nom du candidat">
      ${badge(...(STATUT[c.statut] || [esc(c.statut), '']))}<button class="rt-x" data-act="fiche-fermer" title="Fermer (Échap)">&#10005;</button></div>
      ${etapes(a.etape_rang)}
      <div class="rt-sous" style="margin-top:6px">${esc(SRC[c.source?.genre] || '')}${c.source?.ref ? ` « ${esc(c.source.ref)} »` : ''} · créé le ${dateFr(c.cree, true)} · modifié le ${dateFr(c.date, true)}${c.statut === 'ecarte' && c.raison ? ` · écarté : ${esc(c.raison)}` : ''}</div></header>
    <div class="corps">
      <section id="rtf-resume"><div class="rt-chiffres">${chiffre('Coût complet', a.cout.disponible ? eur(a.cout.unite.complet) : '–', 'par unité')}${chiffre('Prix plancher', eur(pr.plancher))}
        ${chiffre('Prix', pr.fixe != null ? eur(pr.fixe) : pr.conseille != null ? eur(pr.conseille) : '–', pr.fixe != null ? 'fixé' : pr.conseille != null ? 'conseillé, non fixé' : '')}
        ${chiffre('Net par commande', r ? eur(r.net) : '–', base + (avantCharges() && r ? ', avant charges' : ''), r ? (r.net > 0 ? 'bon' : 'mauvais') : '')}${chiffre('Marge nette (sur le prix hors port)', r ? pct(r.marge_pct) : '–', `cible ${pct(pr.marge_cible_pct, 0)}`)}
        ${chiffre('Par heure de machine', r ? eurh(r.marge_h_machine) : '–', base, r && r.marge_h_machine > 0 ? 'bon' : '')}${chiffre('Ton heure payée', r && r.gain_h_humaine != null ? eurh(r.gain_h_humaine) : '–', base)}</div>
        ${alertes(a.alertes.filter(x => x.niveau !== 'info'), c.id)}</section>
      <section id="rtf-controle"><h4>Avant la boutique <span class="rt-badge ${ctl.pret ? 'ok' : ''}">${ctl.faites} / ${ctl.total} cases</span></h4>
        <div class="rt-controle">${ctl.cases.map(x => `<div class="rt-case ${x.ok ? 'ok' : x.forcee ? 'forcee' : ''}"><span class="m">${x.ok ? '&#10003;' : x.forcee ? '!' : ''}</span><div class="c">${esc(x.label)}<small>${fr(x.detail)}${x.forcee ? ' · assumée' : ''}</small></div>
          ${x.ok ? '' : `<button class="rt-lien" data-act="action" data-action="${esc(x.action)}" data-id="${esc(c.id)}">${esc(x.action_label)}</button>`}</div>`).join('')}</div>
        ${(c.controles_forces || []).length ? `<div class="rt-sous">Cases assumées : ${c.controles_forces.map(x => `${esc(x.label)} (« ${esc(x.raison)} », le ${dateFr(x.le, true)})`).join(' ; ')}</div>` : ''}</section>
      ${sectionMesure(c, a)}
      ${a.cout.disponible ? `<section id="rtf-cout"><h4>Coût de revient</h4>${blocCout(a, 'fiche')}</section>` : ''}
      ${sectionReglages(c, a)}
      <section id="rtf-prix"><h4>Prix, plancher et canaux</h4>${a.cout.disponible ? blocPrix(a, 'fiche') : '<div class="rt-vide"><span>Le prix plancher et le prix conseillé apparaissent dès que le candidat est mesuré.</span></div>'}</section>
      ${sectionFiche(c)}${sectionSuivi(c, a)}${sectionIndices(c)}
      <section id="rtf-journal"><h4>Vérité terrain <span>${btn('dlg-impression', '+ Impression', `data-id="${esc(c.id)}"`, 'mini')} ${btn('dlg-vente', '+ Vente', `data-id="${esc(c.id)}"`, 'mini')}</span></h4>
        ${j ? `<div class="rt-chiffres">${chiffre('Impressions déclarées', ent(j.impressions), `${j.reussies} réussie${j.reussies > 1 ? 's' : ''}`)}${chiffre('Pièces', `${j.bonnes} bonnes`, fr(j.taux_echec_texte))}
          ${chiffre('Taux d\'échec réel', j.taux_echec != null ? pct(100 * j.taux_echec, 0) : '–', j.intervalle ? `entre ${pct(100 * j.intervalle[0], 0)} et ${pct(100 * j.intervalle[1], 0)} (95 %)` : `utilisé dans les coûts dès ${hyp('pieces_min_taux_reel')?.valeur ?? 10} pièces`)}
          ${chiffre('Vendues', ent(j.vendues), `${j.commandes} commande${j.commandes > 1 ? 's' : ''}, ${eur(j.encaisse)}`)}${chiffre('Temps d\'impression réel', duree(j.heures))}</div>
          ${Object.keys(j.causes || {}).length ? `<div class="rt-sous">Causes des rebuts : ${Object.entries(j.causes).map(([k, n]) => `${esc((CAUSES[k] || k).toLowerCase())} × ${n}`).join(' · ')}</div>` : ''}`
      : '<div class="rt-vide"><span>Rien de déclaré pour ce candidat : ni impression, ni vente. Ses chiffres restent des estimations tant qu\'il n\'a pas été imprimé pour de vrai.</span></div>'}</section>
      <section id="rtf-fin"><h4>Devenir du candidat</h4><div style="display:flex;gap:8px;flex-wrap:wrap">${fin}${btn('candidat-supprimer', 'Supprimer', `data-id="${esc(c.id)}"`, 'danger')}</div>
        <p class="rt-sous">Un candidat supprimé est gardé dans une corbeille (50 derniers) : ses ventes et impressions déclarées restent au journal.</p></section>
    </div>
    <div class="rt-pied"><span class="rt-sous" ${c.statut === 'boutique' && !ctl.pret_force ? 'style="color:var(--rt-att)"' : ''}>${c.statut === 'boutique' ? (ctl.pret_force ? 'Dans la liste boutique.' : `Dans la liste boutique, mais ${ctl.restantes} case${ctl.restantes > 1 ? 's ne sont' : " n'est"} plus cochée${ctl.restantes > 1 ? 's' : ''} : ${ctl.manquantes.map(x => esc(x.toLowerCase())).join(', ')}.`)
      : ctl.pret ? 'Les dix cases sont cochées.' : ctl.pret_force ? 'Prêt, avec des cases assumées.' : `Encore ${ctl.restantes} case${ctl.restantes > 1 ? 's' : ''} avant la boutique.`}</span><span style="display:flex;gap:8px;flex-wrap:wrap">${cta}</span></div>`;
  elTiroir.querySelector('.corps').scrollTop = f.y || 0; rendFocus(elTiroir, foc);
}

// ================================================================== DIALOGUES
let elDialogue = null;
function fermerDialogue(valeur) { if (!elDialogue) return; const d = elDialogue; elDialogue = null; d.remove(); d._fin?.(valeur); }
/** Boite de dialogue. surOk(donnees du formulaire, formulaire) : renvoyer false garde la boite ouverte. */
function dialogue({ titre, corps, large, surOk, okLabel = 'Enregistrer', nonLabel = 'Annuler', pied = '', fin }) {
  fermerDialogue();
  const v = document.createElement('div'); v.className = 'rt-voile';
  v.innerHTML = `<form class="rt-boite ${large ? 'large' : ''}" novalidate><header><h3>${titre}</h3><button type="button" class="rt-x" data-act="dlg-fermer" title="Fermer (Échap)">&#10005;</button></header>
    <div class="corps">${corps}</div><footer>${pied}<button type="button" class="rt-b" data-act="dlg-fermer">${surOk ? nonLabel : 'Fermer'}</button>${surOk ? `<button class="rt-b acc" data-ok>${okLabel}</button>` : ''}</footer></form>`;
  v._fin = fin;
  v.addEventListener('mousedown', e => { if (e.target === v) fermerDialogue(); });
  const f = v.querySelector('form');
  f.addEventListener('submit', async e => {
    e.preventDefault(); if (!surOk) return;
    if (!f.reportValidity()) return;
    const b = f.querySelector('[data-ok]'); b.disabled = true;
    try { const garde = await surOk(Object.fromEntries(new FormData(f)), f); if (garde !== false && elDialogue === v) fermerDialogue(true); }
    catch (err) { dire(err.message, true); }
    b.disabled = false;
  });
  document.body.appendChild(v); elDialogue = v;
  (v.querySelector('[autofocus]') || v.querySelector('.corps input, .corps select, .corps textarea'))?.focus();
  return v;
}
/** Demande une confirmation (remplace confirm() : meme style que l'onglet, ne bloque pas la page). */
const confirmer = (titre, texte, okLabel = 'Confirmer') => new Promise(res => dialogue({ titre, corps: `<p style="margin:4px 0">${texte}</p>`, okLabel, nonLabel: 'Retour', surOk: () => { res(true); }, fin: v => { if (!v) res(false); } }));
/** Demande un texte court (une raison). */
const demander = (titre, texte, label, okLabel = 'Valider') => new Promise(res => dialogue({
  titre, okLabel, corps: `<p style="margin:4px 0 8px">${texte}</p><label>${label}<input name="texte" maxlength="300" required autofocus></label>`,
  surOk: d => { if (!d.texte.trim()) { dire('Ce champ est nécessaire.', true); return false; } res(d.texte.trim()); }, fin: v => { if (!v) res(null); },
}));
const optionsCandidats = (sel, hors) => `${hors ? '<option value="">Hors candidat (objet non suivi)</option>' : ''}${S.syn.candidats.filter(c => c.statut !== 'ecarte').map(c => `<option value="${esc(c.id)}" ${c.id === sel ? 'selected' : ''}>${esc(c.nom)}</option>`).join('')}`;
const optionsCanaux = sel => S.syn.canaux.map(k => `<option value="${esc(k.id)}" ${k.id === sel ? 'selected' : ''}>${esc(k.nom)}</option>`).join('');
const horodate = j => j && j !== aujourdhui() ? j + ' 12:00' : undefined;        // une date passee saisie a la main ; aujourd'hui = heure du serveur

function dlgIdee() {
  dialogue({
    titre: 'Noter une idée', okLabel: 'Noter l\'idée',
    corps: `<label>Quoi ?<input name="nom" maxlength="80" required autofocus placeholder="ex. jeton de caddie à clip pour la liste de courses"></label>
      <div class="g2"><label>Prix de vente visé (€)<input name="prix_vise" type="number" step="any" min="0" placeholder="facultatif"></label><label>Canal envisagé<select name="canal">${optionsCanaux('etsy')}</select></label>
        <label>Temps humain estimé par pièce (min)<input name="min_unite" type="number" step="any" min="0" placeholder="facultatif"></label><label>Accessoires par pièce (€)<input name="accessoires" type="number" step="any" min="0" placeholder="facultatif"></label></div>
      <label>Note<textarea name="note" rows="2" maxlength="1000" placeholder="d'où vient l'idée, pour qui, ce qui la rend différente"></textarea></label>
      <label>Lien ou référence<input name="lien" maxlength="300" placeholder="facultatif"></label>
      <p class="rt-sous">Avec un prix visé, la carte Idées calcule à rebours le budget d'impression que l'objet doit tenir. Aucune donnée de marché n'est ajoutée.</p>`,
    surOk: d => modifier(() => appel('/api/rentabilite/idees', { nom: d.nom, note: d.note, lien: d.lien, canal: d.canal, prix_vise: nombre(d.prix_vise), min_unite: nombre(d.min_unite), accessoires: nombre(d.accessoires) }), 'Idée notée'),
  });
}
function dlgVente(cid) {
  const maj = f => {
    const a = cand(f.candidat.value), p = a?.prix?.fixe;
    f.canal.value = a?.canal?.id || f.canal.value;
    f.querySelector('[data-aide]').textContent = a ? (p != null ? `Prix fixé de ce produit : ${eur(p)}${a.lot_vente > 1 ? ` pour un lot de ${a.lot_vente}` : ''}. Saisis ce que le client a réellement payé, port compris.` : 'Aucun prix fixé pour ce produit. Saisis ce que le client a réellement payé, port compris.') : 'Vente hors candidat : elle compte dans l\'encaissé, sans coût de revient connu.';
    f.nom.closest('label').hidden = !!a;
  };
  const v = dialogue({
    titre: 'Déclarer une vente', okLabel: 'Enregistrer la vente',
    corps: `<label>Produit vendu<select name="candidat">${optionsCandidats(cid || S.cand, true)}</select></label>
      <label hidden>Nom de l'objet<input name="nom" maxlength="80"></label>
      <div class="g3"><label>Unités vendues<input name="qte" type="number" min="1" step="1" value="1" required></label><label>Encaissé au total (€)<input name="encaisse" type="number" min="0" step="any" required autofocus></label>
        <label>Canal<select name="canal">${optionsCanaux('etsy')}</select></label>
        <label>Frais réels du canal (€)<input name="frais_reels" type="number" min="0" step="any" placeholder="vide = calculés"></label><label>Port payé (€)<input name="port_paye" type="number" min="0" step="any" placeholder="0"></label>
        <label>Date<input name="date" type="date" value="${aujourdhui()}" max="${aujourdhui()}"></label></div>
      <label class="chk"><input type="checkbox" name="solde_attente"> Cette vente solde une commande qui était en attente de production</label>
      <label>Note<input name="note" maxlength="300"></label><p class="rt-sous" data-aide></p>`,
    surOk: d => modifier(() => appel('/api/rentabilite/journal/vente', { candidat: d.candidat || undefined, nom: d.nom, qte: nombre(d.qte), encaisse: nombre(d.encaisse), canal: d.canal, frais_reels: nombre(d.frais_reels) ?? undefined,
      port_paye: nombre(d.port_paye) ?? 0, t: horodate(d.date), solde_attente: !!d.solde_attente, note: d.note }), 'Vente enregistrée'),
  });
  const f = v.querySelector('form'); f.candidat.addEventListener('change', () => maj(f)); maj(f);
}
function dlgImpression(cid, ratee) {
  const maj = (f, init) => {
    const a = cand(f.candidat.value), c = a?.cout?.disponible ? a.cout : null, jeux = Math.max(1, nombre(f.jeux.value) || 1), n = c ? c.pieces * jeux : null;
    if (n != null && (init || f._auto)) { f.pieces_bonnes.value = ratee ? 0 : n; f.pieces_ratees.value = ratee ? n : 0; }
    f.querySelector('[data-aide]').textContent = c ? `Un jeu de plateaux = ${c.pieces} pièce${c.pieces > 1 ? 's' : ''}, ${duree(c.heures_machine_jeu)} prévues, ${Object.entries(c.grammes_jeu_par_bobine).map(([b, g]) => `${gr(g)} de ${nomBobine(b)}`).join(' + ')}.`
      : a ? 'Ce candidat n\'est pas mesuré : aucun gramme ne sera déduit automatiquement.' : 'Impression hors candidat : notée au journal, sans déduction automatique de filament.';
    f.nom.closest('label').hidden = !!a;
    f.cause.closest('label').hidden = !(nombre(f.pieces_ratees.value) > 0);
    f.pct_atteint.closest('label').hidden = !(nombre(f.pieces_ratees.value) > 0);
  };
  const imps = S.syn.parc.imprimantes;
  const v = dialogue({
    titre: ratee ? 'Déclarer une impression ratée' : 'Déclarer une impression terminée', okLabel: 'Enregistrer l\'impression',
    corps: `<label>Produit imprimé<select name="candidat">${optionsCandidats(cid || S.cand, true)}</select></label><label hidden>Nom de l'objet<input name="nom" maxlength="80"></label>
      <div class="g3"><label>Jeux de plateaux lancés<input name="jeux" type="number" min="1" step="1" value="1" required></label><label>Pièces bonnes<input name="pieces_bonnes" type="number" min="0" step="1" value="${ratee ? 0 : 1}" required></label>
        <label>Pièces jetées<input name="pieces_ratees" type="number" min="0" step="1" value="${ratee ? 1 : 0}" required></label>
        <label>Cause du rebut<select name="cause"><option value="">non précisée</option>${Object.entries(CAUSES).map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select></label>
        <label>Arrêtée à (% du plateau)<input name="pct_atteint" type="number" min="0" max="100" step="1" placeholder="100"></label>
        <label>Date<input name="date" type="date" value="${aujourdhui()}" max="${aujourdhui()}"></label>
        <label>Durée réelle : heures<input name="h" type="number" min="0" step="1" placeholder="facultatif"></label><label>minutes<input name="min" type="number" min="0" max="59" step="1" placeholder="facultatif"></label>
        ${imps.length > 1 ? `<label>Imprimante<select name="imprimante"><option value="">celle du candidat</option>${imps.map(i => `<option value="${esc(i.id)}">${esc(i.nom)}</option>`).join('')}</select></label>` : ''}</div>
      <p class="rt-sous" data-aide></p>
      <div class="rt-sim"><div style="font-size:12.5px;margin-bottom:4px">Le filament de cette impression a-t-il déjà été déduit du stock ?</div>
        <label class="chk"><input type="radio" name="deduire" value="1" checked> Non : le déduire maintenant</label>
        <label class="chk"><input type="radio" name="deduire" value="0"> Oui, par le bouton « Imprimé : déduire » de l'onglet Impression, Plateaux préparés (ne pas le compter deux fois)</label></div>
      <label>Note<input name="note" maxlength="300"></label>
      <p class="rt-sous">La durée réelle sert à caler les temps du trancheur (dès 3 impressions chronométrées). Les pièces jetées nourrissent le taux d'échec réel.</p>`,
    surOk: async d => {
      const s = (nombre(d.h) || 0) * 3600 + (nombre(d.min) || 0) * 60;
      const r = await modifier(() => appel('/api/rentabilite/journal/impression', { candidat: d.candidat || undefined, nom: d.nom, jeux: nombre(d.jeux), pieces_bonnes: nombre(d.pieces_bonnes), pieces_ratees: nombre(d.pieces_ratees),
        cause: nombre(d.pieces_ratees) > 0 ? d.cause : '', pct_atteint: nombre(d.pieces_ratees) > 0 ? nombre(d.pct_atteint) ?? undefined : undefined, duree_reelle_s: s || undefined, imprimante: d.imprimante || undefined, t: horodate(d.date),
        deduire: d.deduire !== '0', note: d.note }), x => x.deductions?.length ? `Impression enregistrée : ${x.deductions.map(z => `${gr(z.g)} déduits de ${nomBobine(z.bobine)}`).join(', ')}` : 'Impression enregistrée (aucun filament déduit)');
      if (!r) return false;
      try { await A().chargerEtat?.(); } catch { }               // le stock affiche dans le reste de l'application suit
    },
  });
  const f = v.querySelector('form'); f._auto = true;
  f.candidat.addEventListener('change', () => maj(f, true)); f.jeux.addEventListener('input', () => maj(f));
  ['pieces_bonnes', 'pieces_ratees'].forEach(k => f[k].addEventListener('input', () => { f._auto = false; maj(f); }));
  maj(f, true);
}
function dlgAchat() {
  dialogue({
    titre: 'Déclarer un achat', okLabel: 'Enregistrer l\'achat',
    corps: `<div class="g2"><label>Nature<select name="nature"><option value="bobine">Bobine de filament</option><option value="accessoire">Accessoire ou emballage</option><option value="machine">Machine ou pièce de machine</option><option value="autre">Autre</option></select></label>
        <label>Montant payé (€)<input name="montant" type="number" min="0" step="any" required autofocus></label>
        <label>Libellé<input name="libelle" maxlength="120" placeholder="ex. PLA+ blanc 1 kg"></label><label>Grammes achetés (bobine)<input name="grammes" type="number" min="0" step="any" placeholder="facultatif"></label>
        <label>Date<input name="date" type="date" value="${aujourdhui()}" max="${aujourdhui()}"></label></div>
      <p class="rt-sous">Un achat sort de la trésorerie du journal. Il n'ajoute rien au stock : une nouvelle bobine s'enregistre dans l'onglet Atelier (section Bobines).</p>`,
    surOk: d => modifier(() => appel('/api/rentabilite/journal/achat', { nature: d.nature, montant: nombre(d.montant), libelle: d.libelle, grammes: nombre(d.grammes) ?? undefined, t: horodate(d.date) }), 'Achat enregistré'),
  });
}
function dlgCandidat(pre = {}) {
  const i = S.syn.idees, parCat = {};
  i.deja_generables.forEach(g => (parCat[g.cat || 'Autres'] ||= []).push(g));
  const courant = A().S?.gen?.job;
  dialogue({
    titre: 'Créer un candidat', okLabel: 'Créer et chiffrer',
    corps: `<p class="rt-sous" style="margin-top:0">Un candidat est un objet que tu envisages de vendre. Il avance en dix cases, de la mesure à la boutique.</p>
      <label>Nom du produit<input name="nom" maxlength="80" required autofocus value="${esc(pre.nom || '')}" placeholder="ex. porte-clé prénom deux couleurs"></label>
      <label>D'où vient l'objet<select name="source"><option value="libre:">Autre : objet décrit à la main</option>
        ${Object.entries(parCat).map(([cat, l]) => `<optgroup label="${esc(cat)}">${l.map(g => `<option value="${esc(g.genre + ':' + g.ref)}" ${pre.genre === g.genre && pre.ref === g.ref ? 'selected' : ''}>${esc(g.nom)}</option>`).join('')}</optgroup>`).join('')}
        ${i.projets.length ? `<optgroup label="Projets enregistrés">${i.projets.map(p => `<option value="projet:${esc(p.id)}" ${pre.genre === 'projet' && pre.ref === p.id ? 'selected' : ''}>${esc(p.nom)}</option>`).join('')}</optgroup>` : ''}</select></label>
      <label>Type de vente<select name="type_vente"><option value="standard">Standard : le même objet pour tous, stockable</option><option value="personnalise">Personnalisé : fabriqué à la commande</option></select></label>
      ${courant ? `<p class="rt-sous">L'objet généré à l'instant dans cette session (job ${esc(courant)}) sera proposé en premier pour la mesure.</p>` : ''}`,
    surOk: async d => {
      const [genre, ...ref] = d.source.split(':');
      const r = await modifier(() => appel('/api/rentabilite/candidats', { nom: d.nom, source: { genre, ref: ref.join(':') }, type_vente: d.type_vente, idee: pre.idee || undefined }), 'Candidat créé');
      if (!r) return false;
      S.ouvert.add('fiche:tranchage'); fermerDialogue(true); ouvrirFiche(r.candidat.id, 'mesure');
    },
  });
}
const COUTS_LAB = { electricite_kwh: ['Électricité', '€/kWh'], puissance_w: ['Puissance moyenne de l\'imprimante', 'W'], machine_prix: ['Prix de la machine', '€'], machine_vie_h: ['Durée de vie de la machine', 'h'],
  buse_eur_h: ['Usure buse et plateau', '€/h'], emballage: ['Emballage par commande', '€'], etsy_annonce: ['Etsy : mise en annonce', '€'], etsy_transaction_pct: ['Etsy : commission de transaction', '%'],
  etsy_paiement_pct: ['Etsy : frais de paiement', '%'], etsy_paiement_fixe: ['Etsy : fixe de paiement', '€'], main_oeuvre_h: ['Ta main d\'œuvre', '€/h'], anneau: ['Anneau par pièce', '€'], colle: ['Colle par pièce', '€'], temps_assemblage_min: ['Assemblage par pièce', 'min'], marge_cible_pct: ['Marge nette visée', '%'] };
function dlgConfirmer(quoi) {
  const conf = S.syn.confirmations?.[quoi], stock = quoi === 'stock';
  const corps = stock
    ? `<p style="margin-top:0">Ces bobines sont-elles bien celles de ton étagère, avec le bon poids et le bon prix ? Tout le chiffrage matière en dépend.</p>
      <table class="rt-tbl"><tr><th>Bobine</th><th class="n">Restant</th><th class="n">Prix</th><th class="n">Valeur</th></tr>${S.syn.consommables.bobines.map(b => `<tr><td><i class="rt-pt" style="background:${esc(b.couleur || '#888')}"></i><b>${esc(b.nom)}</b> <small>${esc(b.matiere || '')} ${esc(b.marque || '')}</small></td>
        <td class="n">${gr(b.restant_g)} / ${gr(b.initial_g)}</td><td class="n">${eur(b.prix_kg)}/kg</td><td class="n">${eur(b.valeur)}</td></tr>`).join('')}</table>
      <p class="rt-sous">Pour corriger : onglet Atelier, section Bobines (pesée, prix, nouvelle bobine).</p>`
    : `<p style="margin-top:0">Ces valeurs entrent dans chaque coût de revient et chaque prix conseillé : c’est le SEUL endroit où elles se modifient. Celles posées par défaut par l’application ne sont que des points de départ.</p>
      <table class="rt-tbl">${Object.entries(COUTS_LAB).map(([k, [l, u]]) => `<tr><td>${l}</td><td class="n" style="white-space:nowrap"><input class="rt-mini" type="number" step="any" min="0" name="k:${k}" value="${S.syn.couts[k] ?? ''}"> ${u}</td></tr>`).join('')}</table>
      <label class="chk"><input type="checkbox" name="confirme" ${conf ? '' : 'checked'}> Je confirme : ce sont mes valeurs</label>
      <p class="rt-sous">Les frais Etsy sont à vérifier sur la grille officielle d’Etsy : l’application ne les a pas contrôlés.</p>`;
  dialogue({
    titre: stock ? 'Confirmer le stock de filament' : 'Coûts de l’atelier', okLabel: stock ? (conf ? 'Confirmer à nouveau' : 'Je confirme : ce sont mes valeurs') : 'Enregistrer',
    corps: corps + (conf ? `<p class="rt-sous">Confirmé le ${dateFr(conf)}.</p>` : ''),
    pied: `${stock ? btn('aller-onglet', 'Gérer dans Atelier', 'data-onglet="atelier" data-ferme="1"') : ''}${conf ? btn('confirmation-annuler', 'Retirer la confirmation', `data-quoi="${quoi}"`) : ''}`,
    surOk: stock ? () => modifier(() => appel('/api/rentabilite/confirmer', { quoi }), 'Stock confirmé') : async d => {
      const c = {}, bad = [];
      for (const k of Object.keys(COUTS_LAB)) { const x = nombre(d['k:' + k]); if (x == null || x < 0) bad.push(COUTS_LAB[k][0]); else if (x !== S.syn.couts[k]) c[k] = x; }
      if (bad.length) { dire('Valeur manquante ou invalide : ' + bad.join(', '), true); return false; }
      const r = await modifier(async () => {
        if (Object.keys(c).length) await appel('/api/couts', { couts: c });
        if (d.confirme) await appel('/api/rentabilite/confirmer', { quoi });
        return true;
      }, d.confirme ? 'Coûts enregistrés et confirmés' : 'Coûts enregistrés');
      if (!r) return false;
      try { await A().chargerEtat?.(); } catch { }
    },
  });
}
function dlgPesee(bid) {
  const b = S.syn.consommables.bobines.find(x => x.id === bid); if (!b) return;
  dialogue({
    titre: `Peser « ${esc(b.nom)} »`, okLabel: 'Recaler le stock',
    corps: `<p style="margin-top:0">L'application compte ${gr(b.restant_g)} sur cette bobine. Pèse-la, retire le poids du moyeu vide, et saisis le filament seul.</p>
      <label>Filament restant, tare déduite (g)<input name="grammes" type="number" min="0" step="any" required autofocus></label>
      <p class="rt-sous">L'écart entre le compté et le pesé est gardé : il dit si les grammes du trancheur sont fiables.</p>`,
    surOk: async d => {
      const r = await modifier(() => appel('/api/rentabilite/pesee', { bobine: bid, grammes: nombre(d.grammes) }), x => `Stock recalé : ${gr(x.pesee.apres_g)} (écart ${signe(x.pesee.ecart_g, 1)} g)`);
      if (!r) return false;
      try { await A().chargerEtat?.(); } catch { }
    },
  });
}
function dlgHypotheses(cle) {
  const H = S.syn.hypotheses, imps = S.syn.parc.imprimantes, canaux = S.syn.canaux, charges = S.syn.journal.charges_fixes || [];
  const ligne = ([k, h]) => `<tr id="rth-${esc(k)}"><td><b>${esc(h.label)}</b><br><small>${esc(h.aide)}</small></td>
    <td class="n" style="white-space:nowrap"><input class="rt-mini" type="number" step="any" min="0" name="h:${esc(k)}" value="${h.saisie || h.genre === 'reglage' ? h.valeur ?? '' : ''}" placeholder="${h.defaut ?? 'à saisir'}"> ${esc(h.unite)}</td><td>${nat(h.nature)}</td></tr>`;
  const lCanal = (k, i) => `<tr data-canal="${esc(k.id)}"><td><input name="c:${i}:nom" value="${esc(k.nom)}" maxlength="60" style="margin:0;min-width:120px"><input type="hidden" name="c:${i}:id" value="${esc(k.id)}">
      <br><small>${k.source === 'couts' ? 'frais lus dans Coûts de l’atelier' : fr(k.note || '')}${k.verifie_le ? ` · vérifié le ${dateFr(k.verifie_le, true)}` : ' · jamais vérifié'}</small></td>
    ${['pct', 'fixe_commande', 'annonce'].map(c => `<td class="n"><input class="rt-mini" type="number" step="any" min="0" name="c:${i}:${c}" value="${k.source === 'couts' || k.natures?.[c] !== 'manquant' ? k[c] ?? '' : ''}" ${k.source === 'couts' ? 'disabled title="À modifier dans Coûts de l’atelier"' : ''} placeholder="à saisir"></td>`).join('')}
    <td><label class="chk" style="margin:0;white-space:nowrap"><input type="checkbox" name="c:${i}:verifie"> vérifié aujourd'hui</label></td>
    <td>${['etsy', 'boutique', 'direct'].includes(k.id) ? '' : btn('canal-supprimer', '&#10005;', `data-id="${esc(k.id)}" title="Supprimer ce canal"`, 'mini danger')}</td></tr>`;
  const lCharge = (x, i) => `<div class="rt-form" style="margin-bottom:6px"><label>Charge mensuelle<input name="f:${i}:nom" maxlength="60" value="${esc(x.nom || '')}" placeholder="ex. abonnement, assurance"></label><label class="court">Montant (€ / mois)<input name="f:${i}:montant" type="number" step="any" min="0" value="${esc(x.montant ?? '')}"></label></div>`;
  const hs = Object.entries(H);
  const v = dialogue({
    titre: 'Hypothèses et réglages', large: true, okLabel: 'Enregistrer',
    corps: `<p class="rt-sous" style="margin-top:0">Rien n'est supposé à ta place : une hypothèse vide compte pour zéro et l'onglet le signale partout où elle joue. Efface une valeur pour revenir à « manquant ».</p>
      <p class="rt-sous">Électricité, machine, emballage, frais Etsy, main d’œuvre, marge : ${btn('dlg-confirmer', 'Coûts de l’atelier', 'data-quoi="couts"', 'rt-lien')}.</p>
      <h2 id="rth-hyp">Hypothèses</h2><table class="rt-tbl">${hs.filter(([, h]) => h.genre === 'hypothese').map(ligne).join('')}</table>
      ${imps.length ? `<h2>Heures d'impression possibles par imprimante</h2><table class="rt-tbl">${imps.map(i => `<tr><td><b>${esc(i.nom)}</b><br><small>${esc(i.heures_dispo_jour.source || '')}</small></td>
        <td class="n"><input class="rt-mini" type="number" step="any" min="0" max="24" name="i:${esc(i.id)}" value="${i.heures_dispo_jour.valeur != null && i.heures_dispo_jour.source !== 'hypothèse générale' ? i.heures_dispo_jour.valeur : ''}" placeholder="générale"> h / jour</td></tr>`).join('')}</table>` : ''}
      <h2 id="rth-canaux">Canaux de vente</h2><div class="rt-defile"><table class="rt-tbl"><tr><th>Canal</th><th class="n">Commission (%)</th><th class="n">Fixe par commande (€)</th><th class="n">Annonce (€)</th><th></th><th></th></tr>
        ${canaux.map(lCanal).join('')}
        <tr><td><input name="c:n:nom" maxlength="60" placeholder="+ nouveau canal (marché, site…)" style="margin:0;min-width:120px"></td>${['pct', 'fixe_commande', 'annonce'].map(c => `<td class="n"><input class="rt-mini" type="number" step="any" min="0" name="c:n:${c}"></td>`).join('')}<td></td><td></td></tr></table></div>
      <h2 id="rth-charges">Charges fixes mensuelles</h2>${[...charges, {}].map(lCharge).join('')}
      <p class="rt-sous">Elles donnent le seuil de rentabilité : combien de commandes par mois pour les couvrir. Laisse le nom vide pour retirer une ligne.</p>
      <h2>Réglages</h2><table class="rt-tbl">${hs.filter(([, h]) => h.genre === 'reglage').map(ligne).join('')}</table>`,
    surOk: async (d, f) => {
      const valeurs = {}, heures = {}, fixes = [], cx = {};
      for (const [k, val] of Object.entries(d)) {
        const [t, a, b] = k.split(':');
        if (t === 'h') { const x = nombre(val); if (x !== (H[a].saisie || H[a].genre === 'reglage' ? H[a].valeur : null)) valeurs[a] = x; }
        else if (t === 'i') heures[a] = nombre(val);
        else if (t === 'c') (cx[a] ||= {})[b] = val;
        else if (t === 'f') (fixes[+a] ||= {})[b] = val;
      }
      const lignes = fixes.filter(x => x && String(x.nom || '').trim() && nombre(x.montant) != null).map(x => ({ nom: x.nom.trim(), montant: nombre(x.montant) }));
      const r = await modifier(async () => {
        await appel('/api/rentabilite/hypotheses', { valeurs, heures_dispo_par_imprimante: heures, charges_fixes: lignes });
        for (const [i, c] of Object.entries(cx)) {
          if (i === 'n') { if (c.nom.trim()) await appel('/api/rentabilite/canaux', { nom: c.nom.trim(), pct: nombre(c.pct), fixe_commande: nombre(c.fixe_commande), annonce: nombre(c.annonce) }); continue; }
          const k = canaux[+i], corps = { id: c.id };
          if (c.nom.trim() !== k.nom) corps.nom = c.nom.trim();
          if (k.source !== 'couts') for (const z of ['pct', 'fixe_commande', 'annonce']) { const x = nombre(c[z]); if (x !== (k.natures?.[z] === 'manquant' ? null : k[z])) corps[z] = x; }
          if (c.verifie) corps.verifie = true;
          if (Object.keys(corps).length > 1) await appel('/api/rentabilite/canaux', corps);
        }
        return true;
      }, 'Hypothèses enregistrées');
      if (!r) return false;
    },
  });
  const cible = cle && v.querySelector('#rth-' + String(cle).replace(/[^a-z0-9_]/gi, ''));
  if (cible) { cible.scrollIntoView({ block: 'center' }); (cible.querySelector('input') || cible.nextElementSibling?.querySelector?.('input'))?.focus({ preventScroll: true }); }
}

// ================================================================== GESTES
async function ajouterBoutique(id, forcer) {
  let raison = '';
  if (forcer) {
    const a = cand(id), manque = a?.controle?.manquantes || [];
    raison = await demander('Ajouter à la boutique sans toutes les cases', `Cases non cochées : <b>${manque.map(esc).join(' · ') || 'aucune'}</b>.<br>Elles seront inscrites comme « assumées » dans la fiche exportée, avec ta raison.`, 'Pourquoi l\'ajouter quand même ?', 'Ajouter en l\'assumant');
    if (!raison) return;
  }
  const r = await modifier(() => appel(`/api/rentabilite/candidats/${encodeURIComponent(id)}/boutique`, forcer ? { forcer: true, raison } : {})
    .catch(e => { throw new Error(e.message.replace('Pas encore prêt pour la boutique : ', 'Pas encore prêt pour la boutique. Cases encore à cocher : ')); }),
    x => `« ${x.fiche.titre || x.fiche.nom} » est dans la liste boutique à ${eur(x.fiche.prix)}`);
  if (r) { const c = racine.querySelector('#rt-c-sas'); if (!S.fiche && c) allerCarte('sas'); }
}
function allerCarte(cle) {
  const c = racine.querySelector('#rt-c-' + cle); if (!c) return;
  c.scrollIntoView({ block: 'start', behavior: 'smooth' }); c.classList.remove('flash'); void c.offsetWidth; c.classList.add('flash');
}
const SECTION = { mesurer: 'mesure', saisir_temps: 'temps', fixer_prix: 'prix', completer_fiche: 'fiche', ajouter_photo: 'fiche', verifier_droits: 'fiche' };
/** Les « actions » nommees par le moteur (alertes, prochaine case, gestes du jour). */
function faireAction(action, id) {
  if (SECTION[action] && id) { if (action === 'mesurer') S.ouvert.add('fiche:tranchage'); return ouvrirFiche(id, SECTION[action]); }
  switch (action) {
    case 'declarer_impression': return dlgImpression(id);
    case 'ajouter_boutique': return ajouterBoutique(id);
    case 'commander': fermerFiche(); return allerCarte('consommables');
    case 'saisir_hypotheses': return dlgHypotheses();
    case 'saisir_purge': return dlgHypotheses('purge_g_par_changement');
    case 'revoir_marge': fermerFiche(); return aller('couts');
    case 'confirmer_stock': return dlgConfirmer('stock');
    case 'confirmer_couts': return dlgConfirmer('couts');
    case 'creer_candidat': return dlgCandidat();
    case 'ouvrir_impression': fermerFiche(); return aller('imprimante');
    default: if (id) return ouvrirFiche(id);
  }
}
const majCandidat = (id, corps, message) => modifier(() => appel('/api/rentabilite/candidats/' + encodeURIComponent(id), corps), message);
const majIdee = (corps, message) => modifier(() => appel('/api/rentabilite/idees', corps), message);
function lireManuel() {                                 // garde ce qui est tape dans la saisie a la main d'un rendu a l'autre
  const z = elTiroir.querySelector('[data-manuel]'); if (!z || !S.fiche) return;
  S.fiche.m.manuel = $$('[data-ligne]', z).map(l => Object.fromEntries($$('[data-mm]', l).map(i => [i.dataset.mm, i.value])));
  S.fiche.m.manuelPieces = z.querySelector('[data-mm-pieces]').value; S.fiche.m.manuelOrigine = z.querySelector('[data-mm-origine]').value;
}
async function apercuMesure() {
  const f = S.fiche, z = elTiroir.querySelector('#rtf-mesure');
  f.m.job = z.querySelector('[data-m=job]').value; f.m.qualite = z.querySelector('[data-m=qualite]').value; f.m.pieces = z.querySelector('[data-m=pieces]').value;
  const b = z.querySelector('[data-act="mesure-apercu"]'); if (b) { b.disabled = true; b.textContent = 'Lecture du G-code…'; }
  try { f.m.apercu = await appel('/api/rentabilite/mesurer', { job: f.m.job, qualite: f.m.qualite, pieces: nombre(f.m.pieces) ?? undefined }); }
  catch (e) { f.m.apercu = null; dire(e.message, true); }
  rendreFiche();
}
async function trancherManquants() {
  const f = S.fiche, ap = f?.m?.apercu; if (!ap?.a_trancher?.length) return;
  const etat = t => { const e = elTiroir.querySelector('#rtf-tranche-etat'); if (e) e.textContent = t; };
  elTiroir.querySelectorAll('[data-act="mesure-trancher"], [data-act="mesure-rattacher"]').forEach(b => b.disabled = true);
  try {
    for (const [n, req] of ap.a_trancher.entries()) {
      etat(`Tranchage du plateau ${req.plateau} (${n + 1} sur ${ap.a_trancher.length})…`);
      const { job } = await appel('/api/trancher', req);
      for (;;) {
        const j = await appel('/api/job/' + job);
        if (j.etat === 'termine') break;
        if (j.etat === 'erreur') throw new Error('Le tranchage a échoué : ' + (j.log?.at(-1) || 'erreur inconnue'));
        etat(`Plateau ${req.plateau} (${n + 1} sur ${ap.a_trancher.length}) : ${j.etat === 'en attente' ? 'en file d\'attente' : (j.log?.at(-1) || 'démarrage')} · ${j.duree_s ?? 0} s`);
        await new Promise(r => setTimeout(r, 700));
      }
    }
    S.tranchages = null; chargerTranchages();
    if (S.fiche === f) await apercuMesure();
    const reste = S.fiche === f ? f.m.apercu?.a_trancher?.length : 0;
    dire(reste ? `Tranchage terminé, mais ${reste} plateau${reste > 1 ? 'x manquent' : ' manque'} encore : relis le tranchage.` : 'Plateaux tranchés : la mesure est complète, tu peux la rattacher.', !!reste);
  } catch (e) { dire(e.message, true); if (S.fiche === f) rendreFiche(); }
}
async function calculerLot() {
  try { S.lot = await appel('/api/rentabilite/lot', { fenetres: S.lotFenetres, nuit: S.lotNuit }); }
  catch (e) { S.lot = null; dire(e.message, true); }
}
const ACTES = {
  actualiser: () => charger().then(() => dire('Chiffres recalculés')),
  action: d => faireAction(d.action, d.id),
  conseil: d => d.action === 'fiche' ? (d.id && ouvrirFiche(d.id)) : d.action === 'ouvrir_entretien' ? aller('imprimante')
    : d.action === 'ouvrir_atelier' ? aller('atelier') : faireAction(d.action, d.id),
  fiche: d => ouvrirFiche(d.id),
  'fiche-fermer': () => fermerFiche(),
  'aller-carte': d => allerCarte(d.cle),
  'aller-onglet': d => { if (d.ferme) fermerDialogue(); fermerFiche(); aller(d.onglet); },
  'dlg-fermer': () => fermerDialogue(),
  'dlg-idee': () => dlgIdee(),
  'dlg-vente': d => dlgVente(d.id),
  'dlg-impression': d => dlgImpression(d.id, !!d.ratee),
  'dlg-achat': () => dlgAchat(),
  'dlg-candidat': () => dlgCandidat(),
  'dlg-hypotheses': d => dlgHypotheses(d.cle),
  'dlg-confirmer': d => dlgConfirmer(d.quoi),
  'dlg-pesee': d => dlgPesee(d.id),
  'confirmation-annuler': d => { fermerDialogue(); modifier(() => appel('/api/rentabilite/confirmer', { quoi: d.quoi, annuler: true }), 'Confirmation retirée'); },
  'candidat-source': d => dlgCandidat({ genre: d.genre, ref: d.ref, nom: d.nom }),
  'idee-demande': d => majIdee({ id: d.id, plus_une_demande: true }, 'Demande comptée'),
  'idee-candidat': d => { const i = S.syn.idees.saisies.find(x => x.id === d.id); dlgCandidat({ nom: i?.nom, idee: d.id }); },
  'idee-ecarter': async d => { const r = await demander('Écarter cette idée', 'La raison est gardée : elle évite de réétudier deux fois la même idée.', 'Pourquoi l\'écarter ?', 'Écarter'); if (r) majIdee({ id: d.id, statut: 'ecartee', raison: r }, 'Idée écartée'); },
  'idee-rouvrir': d => majIdee({ id: d.id, statut: 'ouverte' }, 'Idée rouverte'),
  'idee-supprimer': async d => { if (await confirmer('Supprimer cette idée', 'Elle disparaît de la liste, avec sa raison.', 'Supprimer')) modifier(() => appel('/api/rentabilite/idees/' + encodeURIComponent(d.id), undefined, 'DELETE'), 'Idée supprimée'); },
  'boutique-ajouter': d => ajouterBoutique(d.id),
  'boutique-forcer': d => ajouterBoutique(d.id, true),
  'boutique-retirer': async d => {
    const r = await demander('Retirer de la liste boutique', 'Le produit redevient un candidat en cours. Sa fiche n\'est plus exportée.', 'Pourquoi le retirer ?', 'Retirer');
    if (r) modifier(() => appel(`/api/rentabilite/candidats/${encodeURIComponent(d.id)}/boutique?raison=${encodeURIComponent(r)}`, undefined, 'DELETE'), 'Retiré de la liste boutique');
  },
  'candidat-statut': d => majCandidat(d.id, { statut: d.statut }, d.statut === 'pause' ? 'Candidat mis en pause' : 'Candidat repris'),
  'candidat-ecarter': async d => { const r = await demander('Écarter ce candidat', 'Il sort du classement et des lots. La raison est gardée.', 'Pourquoi l\'écarter ?', 'Écarter'); if (r) majCandidat(d.id, { statut: 'ecarte', raison: r }, 'Candidat écarté'); },
  'candidat-supprimer': async d => {
    if (!await confirmer('Supprimer ce candidat', 'Il est retiré de l\'onglet et de la liste boutique, et gardé dans une corbeille. Les lignes du journal restent.', 'Supprimer')) return;
    fermerFiche(); modifier(() => appel('/api/rentabilite/candidats/' + encodeURIComponent(d.id), undefined, 'DELETE'), 'Candidat supprimé (gardé dans la corbeille)');
  },
  'fixer-prix': (d, el) => {
    const box = el.closest('.rt-sim'), p = nombre(box.querySelector('input[type=number][data-sim-prix]').value);
    if (p == null || p <= 0) return dire('Saisis un prix supérieur à zéro.', true);
    majCandidat(d.id, { prix: { [box.dataset.canal]: p } }, `Prix fixé à ${eur(p)}`);
  },
  'sim-arrondi': (d, el) => { const box = el.closest('.rt-sim'); box.querySelectorAll('[data-sim-prix]').forEach(i => i.value = d.prix); simuler(box); },
  'mesure-apercu': () => apercuMesure(),
  'mesure-trancher': () => trancherManquants(),
  'mesure-rattacher': async () => {
    const f = S.fiche, ap = f.m.apercu;
    const r = await modifier(() => appel(`/api/rentabilite/candidats/${encodeURIComponent(f.id)}/mesure`, { job: ap.job, qualite: ap.qualite, pieces: ap.pieces }), `Mesure rattachée : ${ap.pieces} pièce${ap.pieces > 1 ? 's' : ''}`);
    if (r && S.fiche) { S.fiche.m.apercu = null; S.ouvert.delete('fiche:tranchage'); rendreFiche(); }
  },
  'mesure-retirer': async d => { if (await confirmer('Retirer cette mesure', 'Les coûts seront recalculés avec la mesure précédente, s\'il y en a une.', 'Retirer')) modifier(() => appel(`/api/rentabilite/candidats/${encodeURIComponent(S.fiche.id)}/mesure/${encodeURIComponent(d.mid)}`, undefined, 'DELETE'), 'Mesure retirée'); },
  'manuel-plus': () => { lireManuel(); S.fiche.m.manuel.push({}); rendreFiche(); },
  'manuel-moins': d => { lireManuel(); S.fiche.m.manuel.splice(+d.i, 1); rendreFiche(); },
  'manuel-rattacher': async () => {
    lireManuel(); const m = S.fiche.m;
    const plateaux = m.manuel.map(r => ({ temps_s: (nombre(r.h) || 0) * 3600 + (nombre(r.min) || 0) * 60, filament_g: nombre(r.g), bobine: r.bobine }));
    if (plateaux.some(p => !p.temps_s || !(p.filament_g > 0))) return dire('Chaque plateau demande une durée et des grammes.', true);
    if (!(nombre(m.manuelPieces) >= 1)) return dire('Indique combien de pièces vendables sortent de ces plateaux.', true);
    const r = await modifier(() => appel(`/api/rentabilite/candidats/${encodeURIComponent(S.fiche.id)}/mesure`, { plateaux, pieces: nombre(m.manuelPieces), origine: m.manuelOrigine || 'saisie' }), 'Mesure enregistrée');
    if (r && S.fiche) { S.fiche.m.manuel = [{}]; S.fiche.m.manuelPieces = ''; S.ouvert.delete('fiche:manuel'); rendreFiche(); }
  },
  'conso-plus': () => { const l = lireConso(); l.push({ nom: 'accessoire', qte: 1, prix_unitaire: 0 }); majCandidat(S.fiche.id, { consommables: l }); },
  'conso-moins': d => { const l = lireConso(); l.splice(+d.i, 1); majCandidat(S.fiche.id, { consommables: l }, 'Accessoire retiré'); },
  'accessoire-supprimer': async d => { if (await confirmer('Supprimer cet accessoire', 'Il sort du stock d\'accessoires. Les candidats qui l\'utilisent gardent son nom et son prix.', 'Supprimer')) modifier(() => appel('/api/rentabilite/accessoires/' + encodeURIComponent(d.id), undefined, 'DELETE'), 'Accessoire supprimé'); },
  'occasion-supprimer': d => modifier(() => appel('/api/rentabilite/occasions/' + encodeURIComponent(d.id), undefined, 'DELETE'), 'Date supprimée'),
  'canal-supprimer': async d => { fermerDialogue(); await modifier(() => appel('/api/rentabilite/canaux/' + encodeURIComponent(d.id), undefined, 'DELETE'), 'Canal supprimé'); dlgHypotheses('canaux'); },
  'journal-annuler': async d => {
    const quoi = { vente: 'cette vente', achat: 'cet achat', impression: 'cette impression' }[d.genre];
    if (!await confirmer('Retirer ' + quoi + ' du journal', d.rend ? 'La ligne est retirée du journal et son filament est rendu au stock.' : 'La ligne est retirée du journal.', 'Retirer la ligne')) return;
    const r = await modifier(() => appel(`/api/rentabilite/journal/${d.genre}/${encodeURIComponent(d.id)}`, undefined, 'DELETE'), x => x.rendus?.length ? `Ligne retirée : ${x.rendus.map(z => `${gr(z.g)} rendus à ${nomBobine(z.bobine)}`).join(', ')}` : 'Ligne retirée du journal');
    if (r?.rendus?.length) { try { await A().chargerEtat?.(); } catch { } }
  },
  'copier-courses': async () => {
    const t = S.syn.consommables.courses_texte || '';
    try { await navigator.clipboard.writeText(t); dire('Liste de courses copiée'); }
    catch { dialogue({ titre: 'Liste de courses', corps: `<textarea rows="8" readonly style="width:100%">${esc(t)}</textarea><p class="rt-sous">Copie impossible automatiquement : sélectionne le texte.</p>` }); }
  },
  'lot-preparer': () => {
    const lot = S.lot || S.syn.lot;
    window.RENTABILITE = Object.assign(window.RENTABILITE || {}, { lot });                    // point d'entree pour l'onglet Impression
    window.dispatchEvent(new CustomEvent('rentabilite:lot', { detail: lot }));
    aller('imprimante'); dire('Lot à préparer dans l\'onglet Impression. Rien n\'a été envoyé à une imprimante.', true);
  },
};
function lireConso() {
  return $$('[data-conso]', elTiroir).map(l => {
    const o = Object.fromEntries($$('[data-ck]', l).map(i => [i.dataset.ck, i.value]));
    const stock = S.syn.consommables.accessoires.find(a => a.nom.trim().toLowerCase() === o.nom.trim().toLowerCase());
    return { nom: o.nom.trim() || 'accessoire', qte: nombre(o.qte) ?? 1, prix_unitaire: stock && stock.id !== o.accessoire && stock.prix_unitaire != null ? stock.prix_unitaire : nombre(o.prix_unitaire) ?? 0, accessoire: stock ? stock.id : '' };
  });
}
async function simuler(box) {
  const p = nombre(box.querySelector('input[type=number][data-sim-prix]').value); if (p == null) return;
  const id = box.dataset.sim, jeton = box._n = (box._n || 0) + 1, a0 = S.fiche?.id === id && box.dataset.ou === 'fiche' ? S.fiche.analyse : cand(id);
  try {
    const a = await appel('/api/rentabilite/prix', { candidat: id, modifs: { prix: { [box.dataset.canal]: p } } });
    if (box._n !== jeton || !box.isConnected) return;
    box.querySelector('[data-sim-res]').innerHTML = resultatsSim(p > 0 ? a.resultat : null, a.prix, 'à ' + eur(p));
    box.querySelector('.regle').innerHTML = gRegle(a0?.prix || a.prix, p, largeur(box.dataset.ou === 'fiche' ? 'fiche' : '') - 26);
  } catch (e) { dire(e.message, true); }
}

// ================================================================== EVENEMENTS
const dansOnglet = el => el.closest?.('#rentabilite, .rt-tiroir, .rt-voile');
document.addEventListener('click', e => {
  if (!dansOnglet(e.target)) return;
  const el = e.target.closest('[data-act]'); if (!el || el.disabled) return;
  const f = ACTES[el.dataset.act]; if (!f) return;
  e.preventDefault(); f(el.dataset, el, e);
});
document.addEventListener('toggle', e => { const d = e.target; if (d.dataset?.k && dansOnglet(d)) d.open ? S.ouvert.add(d.dataset.k) : S.ouvert.delete(d.dataset.k); }, true);
document.addEventListener('submit', e => {
  const f = e.target; if (!f.dataset?.form || !dansOnglet(f)) return;
  e.preventDefault();
  const d = Object.fromEntries(new FormData(f));
  if (f.dataset.form === 'idee-rapide') majIdee({ nom: d.nom, prix_vise: nombre(d.prix_vise) }, 'Idée notée');
  else if (f.dataset.form === 'accessoire') modifier(() => appel('/api/rentabilite/accessoires', { nom: d.nom, prix_unitaire: nombre(d.prix_unitaire), stock: nombre(d.stock), seuil: nombre(d.seuil) }), 'Accessoire ajouté');
  else if (f.dataset.form === 'occasion') modifier(() => appel('/api/rentabilite/occasions', { nom: d.nom, date: d.date }), 'Date ajoutée au calendrier');
  else if (f.dataset.form === 'lot') {
    S.lotFenetres = {}; S.lotNuit = !!d.nuit;
    for (const [k, v] of Object.entries(d)) if (k.startsWith('h:') && nombre(v) != null) S.lotFenetres[k.slice(2)] = nombre(v);
    S.lotPerso = true; calculerLot().then(rendre);
  }
});
document.addEventListener('change', e => {
  const t = e.target, d = t.dataset; if (!d || !dansOnglet(t) || t.closest('.rt-voile')) return;
  if (d.hyp) return modifier(() => appel('/api/rentabilite/hypotheses', { valeurs: { [d.hyp]: nombre(t.value) } }), nombre(t.value) == null ? 'Valeur effacée' : 'Enregistré');
  if (d.hdispo) return modifier(() => appel('/api/rentabilite/hypotheses', { heures_dispo_par_imprimante: { [d.hdispo]: nombre(t.value) } }), 'Heures disponibles enregistrées');
  if (d.idee) return majIdee({ id: d.idee, [d.champ]: nombre(t.value) });
  if (d.accessoire) return modifier(() => appel('/api/rentabilite/accessoires', { id: d.accessoire, [d.champ]: nombre(t.value) }), 'Accessoire mis à jour');
  if ('choixCandidat' in d) { S.cand = t.value; return rendre(); }
  if (d.prixCanal) return majCandidat(d.id, { prix: { [d.prixCanal]: nombre(t.value) || 0 } }, nombre(t.value) ? 'Prix fixé sur ce canal' : 'Prix retiré de ce canal');
  if (d.m === 'job' || d.m === 'qualite') { const f = S.fiche; f.m[d.m] = t.value; if (d.m === 'job') { f.m.qualite = null; f.m.pieces = ''; } f.m.apercu = null; return rendreFiche(); }
  if (!S.fiche) return;
  const id = S.fiche.id;
  if (d.cchamp) {
    const v = d.ctype === 'bool' ? t.checked : d.ctype === 'num' ? nombre(t.value) : d.ctype === 'int' ? Math.max(1, Math.round(nombre(t.value) || 1)) : d.ctype === 'tri' ? (t.value === '' ? null : t.value === '1') : t.value;
    if (d.cchamp === 'nom' && !String(v).trim()) { t.value = S.fiche.candidat.nom; return dire('Le nom ne peut pas être vide.', true); }
    return majCandidat(id, { [d.cchamp]: v }, 'Enregistré');
  }
  if (d.cfiche) return majCandidat(id, { fiche: { [d.cfiche]: t.value } }, 'Fiche enregistrée');
  if (d.ck) return majCandidat(id, { consommables: lireConso() }, 'Accessoires enregistrés');
  if (d.occ) return majCandidat(id, { occasions: $$('[data-occ]', elTiroir).filter(i => i.checked).map(i => i.dataset.occ) }, 'Occasions enregistrées');
  if (d.indice) {
    const brut = S.fiche.candidat.impression || {}, ind = Object.fromEntries(Object.entries(brut).filter(([k]) => !INDICES.some(i => i[0] === k)));
    $$('[data-indice]', elTiroir).forEach(i => {
      const k = i.dataset.indice, ty = i.dataset.itype;
      if (ty === 'bool') { if (i.checked) ind[k] = true; }
      else if (ty === 'num') { const x = nombre(i.value); if (x != null) ind[k] = x; }
      else if (i.value) ind[k] = k === 'supports' && i.value === 'non' ? false : i.value;
    });
    return majCandidat(id, { impression: ind }, 'Indices d\'impression enregistrés');
  }
});
const minuteries = new WeakMap();
document.addEventListener('input', e => {
  const t = e.target; if (!t.matches?.('[data-sim-prix]')) return;
  const box = t.closest('.rt-sim'); box.querySelectorAll('[data-sim-prix]').forEach(i => { if (i !== t) i.value = t.value; });
  clearTimeout(minuteries.get(box)); minuteries.set(box, setTimeout(() => simuler(box), 180));
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  if (elDialogue) { e.preventDefault(); fermerDialogue(); } else if (S.fiche && racine.offsetParent) { e.preventDefault(); fermerFiche(); }
});
const visible = () => !!racine.offsetParent;
let minuterieTaille = 0;
addEventListener('resize', () => { clearTimeout(minuterieTaille); minuterieTaille = setTimeout(() => { if (visible() && S.syn) { rendre(); if (S.fiche) rendreFiche(); } }, 200); });
// la fiche et les dialogues n'ont de sens que dans cet onglet : on les range quand on le quitte
document.addEventListener('click', e => {
  const b = e.target.closest?.('#tabs [data-tab], #at-rail [data-m]'); if (!b) return;
  if (b.dataset.tab === 'rentabilite') { rendre(); charger(); } else { fermerDialogue(); fermerFiche(); }
});

// ================================================================== DEMARRAGE
rendre();
if (visible()) charger();
window.RENTABILITE = Object.assign(window.RENTABILITE || {}, { ouvrir: () => aller('rentabilite'), recharger: () => charger(), fiche: id => ouvrirFiche(id), couts: async () => { if (!S.syn) await charger(); if (S.syn) dlgConfirmer('couts'); } });
