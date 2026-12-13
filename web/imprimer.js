// CLIC DROIT "Imprimer..." : Creation 3D, Projets et galerie Impression ouvrent cette fenetre.
// Machines compatibles + leur etat, 5 qualites (Brouillon, Standard, Fine, Boutique, Vitrine) cote a cote (reglages adaptes a la piece), couleurs du stock,
// tranchage, puis le parcours de lancement EXISTANT (preparer -> jeton -> confirmation + plateau vide).
// Apres coup : retour en un clic (reussie / ratee + raison / note). Routes : server/ext/imprimer_pieces.py
import { htmlOptions, brancherOptions, carteQualiteFichier } from './options_lancement.js';
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const api = async (u, body, method) => {
  const r = await fetch(u, body !== undefined ? { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method: method || 'GET' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const toast = m => (window.ATELIER?.toast || alert)(m);
const duree = s => { if (!s) return '?'; const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h} h ${String(m).padStart(2, '0')}` : `${m} min`; };
const FONCTIONS = { deco: 'Déco / exposition', fonctionnelle: 'Fonctionnelle', mecanique: 'Mécanique (efforts)', flexible: 'Souple', jouet: 'Jouet' };

// ------------------------------------------------------------------ menu contextuel generique
let menu = null;
export function menuContextuel(e, items) {
  e.preventDefault();
  fermerMenu();
  menu = document.createElement('div');
  menu.className = 'shw-menu';
  menu.innerHTML = items.map((it, i) => `<button data-i="${i}" ${it.inactif ? 'disabled' : ''}>${esc(it.libelle)}</button>`).join('');
  document.body.appendChild(menu);
  const w = menu.offsetWidth, h = menu.offsetHeight;
  menu.style.left = Math.min(e.clientX, innerWidth - w - 4) + 'px';
  menu.style.top = Math.min(e.clientY, innerHeight - h - 4) + 'px';
  menu.onclick = ev => { const b = ev.target.closest('button'); if (!b) return; const it = items[+b.dataset.i]; fermerMenu(); it.action(); };
}
function fermerMenu() { menu?.remove(); menu = null; }
addEventListener('pointerdown', e => { if (menu && !menu.contains(e.target)) fermerMenu(); });
addEventListener('keydown', e => { if (e.key === 'Escape') fermerMenu(); });

// ------------------------------------------------------------------ fenetre
const F = { demande: null, analyse: null, qualite: 'standard', imprimante: null, bobines: {}, fonction: 'deco', tranche: null };

function fenetre(titre) {
  document.querySelector('.imp2-fond')?.remove();
  const f = document.createElement('div');
  f.className = 'imp2-fond';
  f.innerHTML = `<div class="imp2"><header><h2>${esc(titre)}</h2><button class="imp2-x" title="Fermer">✕</button></header><div class="imp2-corps"></div></div>`;
  document.body.appendChild(f);
  f.querySelector('.imp2-x').onclick = () => f.remove();
  f.onclick = e => { if (e.target === f) f.remove(); };
  return f.querySelector('.imp2-corps');
}

function carteMachine(x, choisie) {
  const e = x.etat || {}, c = x.disponible ? 'vert' : e.disponibilite === 'connexion coupée' ? 'gris' : 'jaune';
  return `<label class="imp2-mach ${x.compatible ? '' : 'ko'} ${choisie ? 'on' : ''}">
    <input type="radio" name="imp2-m" value="${esc(x.imprimante.id)}" ${choisie ? 'checked' : ''} ${x.compatible ? '' : 'disabled'}>
    <b>${esc(x.imprimante.nom)}</b> <span class="mute">${esc(x.modele)}${x.ams ? ' · AMS lite' : ''}</span>
    <span class="imp-pas ${c}">${esc(e.phrase || e.disponibilite || '')}${e.progression != null ? ' · ' + Math.round(e.progression) + ' %' : ''}</span>
    ${x.raisons.map(r => `<div class="imp-pb">✖ ${esc(r)}</div>`).join('')}
    ${x.avertissements.map(r => `<div class="imp-av">⚠ ${esc(r)}</div>`).join('')}</label>`;
}

const fr = v => String(v).replace('.', ',');
function carteQualite(k, q) {
  const e = q.estimation, r = q.reglages, pb = q.pause_problemes || [];
  return `<div class="imp2-q ${k === F.qualite ? 'on' : ''}" data-q="${k}">
    <h3>${esc(q.nom)} <span class="mute">${r.couche_mm} mm</span></h3>
    <div class="imp2-chiffres"><span title="${e.methode === 'tranchage' ? 'temps du vrai tranchage' : 'estimation a priori'}">⏱ ${duree(e.temps_s)}${e.methode === 'tranchage' ? '' : ' ≈'}</span><span>${e.grammes} g</span><span>${e.cout_eur.toFixed(2)} €</span></div>
    ${pb.map(p => `<div class="imp-pb">✖ ${esc(p)}</div>`).join('')}
    ${!pb.length && q.pauses?.length ? `<div class="imp-av">⏸ ${q.pauses.map(p => `pause avant la couche ${p.couche}`).join(', ')}</div>` : ''}
    ${q.regeneree ? `<div class="mute">↻ carte NFC refaite en couches de ${fr(r.couche_mm)} mm au tranchage (logement et pause calés)</div>` : ''}
    <ul>${q.points_forts.map(p => `<li>${esc(p)}</li>`).join('')}</ul>
    <p class="mute">${esc(q.limites)}</p>
    <details><summary>Réglages (${q.source === 'modele' ? 'modèle appris' : 'règles'})</summary>
      <div class="mute">${r.parois} parois · ${r.dessus}/${r.dessous} couches pleines · remplissage ${r.remplissage_pct} % ${esc(r.motif)}
        · supports ${esc(r.supports)} · bordure ${r.bordure_mm} mm · vitesse ${Math.round(r.vitesse_facteur * 100)} %${r.lissage ? ' · lissage' : ''}${r.premiere_couche_lente ? ' · 1re couche lente' : ''}</div>
      ${q.raisons.length ? `<ul class="mute">${q.raisons.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}</details></div>`;
}

// options de lancement visibles DES l'ouverture (avant de trancher) : calibration, ejection, entretien
function htmlLancement(L) {
  if (!L) return '';
  F.lanc = F.lanc || {};
  const cal = L.calibration, ej = L.ejection, en = L.entretien;
  const calOn = F.lanc.calib ?? cal?.calibrer, ejOn = !!F.lanc.eject && ej?.eligible;
  const rap = en ? ((en.a_faire || []).length ? en.a_faire : []) : [];
  return `<h3>Lancement</h3><div class="imp2-lanc">
    ${cal && cal.option ? `<div class="imp-calib"><label class="coche"><input type="checkbox" data-lc="calib"${calOn ? ' checked' : ''}> Calibrer le plateau avant l’impression (${cal.option === 'auto_test' ? 'auto-test K2' : 'nivellement A1'})</label>
      <div class="mute">${cal.calibrer ? 'Conseil : calibrer' : 'Conseil : pas besoin'} · ${esc(cal.raison || '')}${cal.compte != null ? ` · ${cal.compte} calibration(s) au journal` : ''}</div></div>` : ''}
    ${ej ? `<div class="imp-calib"><label class="coche"${ej.eligible ? '' : ' style="opacity:.5"'}><input type="checkbox" data-lc="eject"${ejOn ? ' checked' : ''}${ej.eligible ? '' : ' disabled'}> Éjecter la pièce à la fin (série)</label>
      <div class="mute">${ej.eligible ? 'Éligible' : 'Non éligible'} · ${esc(ej.raison || '')}${ej.eligible ? ` · ${esc(ej.consigne)}` : ''} · ${esc(ej.note)}</div>
      ${ej.eligible ? `<div class="mute">⚠ ${esc(ej.avertissement)}</div>` : ''}</div>` : ''}
    ${en ? `<details class="imp-entretien"${rap.length ? ' open' : ''}><summary>🔧 Entretien${rap.length ? ` : ${rap.length} rappel(s)` : ' : à jour'} · ${en.impressions ?? '?'} impression(s) lancée(s)</summary>
      ${(rap.length ? rap : (en.tutos || [])).map(x => `<div class="imp-av"><b>${esc(x.titre)}</b> <span class="mute">(toutes les ${x.tous_les} impressions${x.dans ? `, dans ${x.dans}` : ', maintenant'})</span><br>${esc(x.texte || '')}</div>`).join('')}</details>` : ''}
  </div>`;
}

const SURF = { auto: 'Auto (lignes monotones)', lignes: 'Lignes', concentrique: 'Concentrique', zigzag: 'Zigzag', hilbert: 'Courbe de Hilbert', archimede: 'Cordes d’Archimède', spirale: 'Spirale octogramme' };
const REMP = { '': 'Auto (selon la qualité)', grille: 'Grille', gyroide: 'Gyroïde', lignes: 'Lignes', cubique: 'Cubique', triangles: 'Triangles', trihexagone: 'Tri-hexagone', concentrique: 'Concentrique', zigzag: 'Zigzag', eclair: 'Éclair (rapide, décor)' };

function rendreAnalyse(z) {
  const a = F.analyse, t = a.traits;
  const compat = a.machines.filter(x => x.compatible), autres = a.machines.filter(x => !x.compatible);
  const stock = a.stock.filter(b => (b.restant_g ?? 1) > 0);
  const g = a.qualites[F.qualite]?.estimation.grammes || 0;
  z.innerHTML = `
    <p class="mute">${a.pieces.length} pièce(s) · ${t.dimensions_mm.map(Math.round).join(' × ')} mm · ${t.volume_cm3} cm³
      · surplombs ${t.surplombs_cm2} cm² · paroi mini ${t.epaisseur_min_mm ?? '?'} mm · ${a.couleurs} couleur(s)</p>
    ${a.rangement ? `<p class="imp-av">🧩 ${esc(a.rangement)}</p>` : ''}
    <div class="imp2-ligne"><label>Usage de la pièce <select id="imp2-f">${Object.entries(FONCTIONS).map(([k, v]) => `<option value="${k}" ${k === F.fonction ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      ${a.modele ? `<span class="mute" title="${esc(a.modele.raison)}">Réglages : ${a.modele.actif ? 'modèle appris (' + a.modele.moteur + ')' : `règles (${a.modele.n}/${a.modele.seuil} impressions notées)`}</span>` : ''}</div>
    <h3>Machines</h3>
    <div class="imp2-machs">${compat.length ? compat.map(x => carteMachine(x, x.imprimante.id === F.imprimante)).join('') : '<p class="imp-pb">Aucune machine compatible.</p>'}</div>
    ${autres.length ? `<details class="mute"><summary>${autres.length} machine(s) non compatible(s)</summary>${autres.map(x => carteMachine(x, false)).join('')}</details>` : ''}
    ${(F.distantes || []).length ? `<h3>Machines de l'autre atelier</h3><div class="imp2-dist">${F.distantes.map(m => `<div class="imp-calib">
      <b>${esc(m.nom)}</b> <span class="mute">(poste ${esc(m.poste)}${m.ams ? ', AMS' : ''}) · ${esc(m.phrase || m.disponibilite || '')}${m.perimee ? ' · pas de nouvelles récentes' : ''}</span>
      <button data-dist="${esc(m.id)}" style="margin-left:8px">Envoyer en ${esc((a.qualites[F.qualite] || {}).nom || F.qualite)} sur cette machine</button>
      <div class="mute">La pièce part dans la file partagée ; le 3DLAB de cet atelier la tranche et la lance chez lui (seul en mode auto).</div></div>`).join('')}</div>` : ''}
    <h3>Couleurs (stock disponible)</h3>
    <div class="imp2-coul">${a.pieces.map(p => `<label>${esc(p.nom)} <select data-p="${p.index}">${stock.map(b => `<option value="${esc(b.id)}" ${b.id === (F.bobines[p.index] || p.bobine) ? 'selected' : ''} ${b.restant_g != null && b.restant_g < g / a.pieces.length ? 'disabled' : ''}>${esc(b.nom)} · ${esc(b.matiere)} · ${b.restant_g ?? '?'} g</option>`).join('')}</select>
      <i class="imp-pt" style="background:${esc((stock.find(b => b.id === (F.bobines[p.index] || p.bobine)) || {}).couleur || '#888')}"></i></label>`).join('')}</div>
    ${a.pauses?.length ? `<h3>Pauses programmées (ajoutées toutes seules au fichier)</h3>
      <div class="imp2-pauses">${a.pauses.map(p => `<div class="imp-av">⏸ z = ${fr(p.z_mm.toFixed(2))} mm${(a.qualites[F.qualite]?.pauses || []).find(x => Math.abs(x.z_mm - p.z_mm) < 1e-3) ? `, avant la couche ${(a.qualites[F.qualite].pauses.find(x => Math.abs(x.z_mm - p.z_mm) < 1e-3)).couche}` : ''}
        : ${esc(p.message)} <span class="mute">(${esc(p.pieces.join(', '))})</span></div>`).join('')}
        <div class="mute">À la pause, l'imprimante s'arrête : pose l'objet, puis « Reprendre » sur son écran. Prépare-le avant de lancer.</div></div>` : ''}
    ${htmlLancement(a.lancement)}
    <h3>Qualité</h3>
    <div class="imp2-qs">${Object.entries(a.qualites).map(([k, q]) => carteQualite(k, q)).join('')}</div>
    <div class="imp2-ligne" style="flex-wrap:wrap;gap:12px">
      ${[['motif_dessus', 'Motif du dessus', SURF], ['motif_dessous', 'Motif du dessous (face plateau)', SURF], ['motif', 'Remplissage', REMP]]
        .map(([k, l, o]) => `<label>${l} <select data-mo="${k}">${Object.entries(o).map(([v, t]) => `<option value="${v}"${(F.reglages[k] || (k === 'motif' ? '' : 'auto')) === v ? ' selected' : ''}>${t}</option>`).join('')}</select></label>`).join('')}
      ${['hilbert', 'archimede', 'spirale'].some(x => [F.reglages.motif_dessus, F.reglages.motif_dessous].includes(x))
        ? '<span class="mute">Hilbert / Archimède / spirale : tranchés par OrcaSlicer (K2 et A1). Seulement si OrcaSlicer manque sur le poste, la K2 retombe sur CuraEngine et met du concentrique.</span>' : ''}
    </div>
    <div class="imp2-pied"><span class="mute" id="imp2-msg"></span><button class="primary" id="imp2-tr" ${F.imprimante && compat.length && !(a.qualites[F.qualite]?.pause_problemes || []).length ? '' : 'disabled'}>Trancher en ${esc(a.qualites[F.qualite]?.nom || '')}</button></div>
    <div id="imp2-suite"></div>`;
  z.querySelectorAll('[name=imp2-m]').forEach(i => i.onchange = () => { F.imprimante = i.value; analyser(z); });
  z.querySelectorAll('.imp2-q').forEach(c => c.onclick = e => { if (e.target.closest('summary')) return; F.qualite = c.dataset.q; rendreAnalyse(z); });
  z.querySelectorAll('[data-p]').forEach(s => s.onchange = () => { F.bobines[s.dataset.p] = s.value; analyser(z); });
  z.querySelector('#imp2-f').onchange = e => { F.fonction = e.target.value; analyser(z); };
  z.querySelectorAll('[data-lc]').forEach(c => c.onchange = () => { F.lanc = F.lanc || {}; F.lanc[c.dataset.lc] = c.checked; });
  z.querySelector('#imp2-tr').onclick = () => trancher(z);
  z.querySelectorAll('[data-mo]').forEach(sel => sel.onchange = () => {
    if (sel.value && sel.value !== 'auto') F.reglages[sel.dataset.mo] = sel.value; else delete F.reglages[sel.dataset.mo];
    rendreAnalyse(z);
  });
  z.querySelectorAll('[data-dist]').forEach(b => b.onclick = async () => {
    const m = (F.distantes || []).find(x => x.id === b.dataset.dist);
    if (!confirm(`Envoyer cette pièce sur ${m?.nom || 'la machine'} de l'autre atelier ?`)) return;
    try {
      const p = await api('/api/file/ajouter', { ...F.demande, machine: b.dataset.dist, qualite: F.qualite, bobines: F.bobines, nom: F.titre || '' });
      b.disabled = true; b.textContent = 'Envoyée dans la file partagée';
      toast(`En file pour ${m?.nom || 'l’autre atelier'} (${p.nom || ''})`);
    } catch (er) { toast(er.message); }
  });
}

async function analyser(z) {
  z.querySelector('#imp2-msg')?.replaceChildren('Analyse…');
  if (!F.analyse) z.innerHTML = '<p class="mute">Mesure de la pièce, machines compatibles…</p>';
  try {
    const corps = { ...F.demande, fonction: F.fonction, imprimante: F.imprimante, bobines: F.bobines };
    F.analyse = await api('/api/imprimer/analyser', { ...corps, rapide: true });   // la fenetre s'ouvre tout de suite
    const jeton = F.jetonAnalyse = (F.jetonAnalyse || 0) + 1;
    api('/api/imprimer/analyser', corps).then(a => {        // puis temps / grammes du VRAI tranchage de chaque qualite
      if (jeton !== F.jetonAnalyse || !F.analyse || !z.isConnected) return;
      for (const [k, x] of Object.entries(a.qualites || {})) if (F.analyse.qualites?.[k]) F.analyse.qualites[k].estimation = x.estimation;
      rendreAnalyse(z);
    }).catch(() => {});
    try {                                                  // machines publiees par l'AUTRE poste (file partagee)
      const v = await api('/api/file/vue');
      F.distantes = (v.machines || []).filter(m => m.poste !== v.poste);
    } catch { F.distantes = []; }
    F.imprimante = F.analyse.imprimante;
    rendreAnalyse(z);
  } catch (e) { z.innerHTML = `<div class="imp-recap ko">${esc(e.message)}</div>`; }
}

async function attendreJob(job, msg) {
  for (;;) {
    const j = await api('/api/job/' + job);
    if (msg) msg.textContent = (j.log || []).at(-1) || j.etat;
    if (j.etat === 'termine') return j.resultat;
    if (j.etat === 'erreur') throw new Error((j.log || []).at(-1) || 'erreur');
    await new Promise(r => setTimeout(r, 700));
  }
}

async function trancher(z) {
  const msg = z.querySelector('#imp2-msg'), suite = z.querySelector('#imp2-suite');
  z.querySelector('#imp2-tr').disabled = true;
  try {
    const { job } = await api('/api/imprimer/trancher', { ...F.demande, fonction: F.fonction, imprimante: F.imprimante, qualite: F.qualite, bobines: F.bobines, reglages: Object.keys(F.reglages).length ? F.reglages : undefined });
    const r = await attendreJob(job, msg);
    F.tranche = r;
    msg.textContent = '';
    suite.innerHTML = `<div class="imp-recap ok"><h3>Tranché (${esc(r.trancheur)})</h3>
      <p>${esc(r.fichier)}${r.stats?.temps_s ? ' · ⏱ ' + duree(r.stats.temps_s) : ''}${r.stats?.filament_g ? ' · ' + r.stats.filament_g + ' g' : ''}</p>
      ${(r.stats?.pauses || []).map(p => `<div class="imp-av">⏸ Pause insérée avant la couche ${p.couche} (z ${fr(p.z_couche_mm.toFixed(2))} mm, commande ${esc(p.commande)}) : ${esc(p.message)}</div>`).join('')}
      ${r.note ? `<p class="mute">${esc(r.note)}</p>` : ''}<div id="imp2-prep"></div></div>`;
    const L = F.analyse?.lancement, o = {};            // choix faits avant de trancher -> options de lancement
    if (L?.calibration?.option && F.lanc?.calib != null) o[L.calibration.option] = !!F.lanc.calib;
    if (F.lanc?.eject) o.ejection = true;
    await preparer(suite.querySelector('#imp2-prep'), r.imprimante, r.job, r.fichier, o);
  } catch (e) { msg.textContent = ''; suite.innerHTML = `<div class="imp-recap ko">${esc(e.message)}</div>`; }
  finally { const b = z.querySelector('#imp2-tr'); if (b) b.disabled = false; }
}

// le parcours existant : preparer (controles + jeton) -> case "plateau vide" -> confirmation -> lancer
async function preparer(z, iid, job, fichier, opts = {}) {
  z.innerHTML = '<p class="mute">Vérification (contrôle du fichier + état de l\'imprimante)…</p>';
  try {
    const r = await api('/api/impression/preparer', { imprimante: iid, job, fichier, options: opts });
    z.innerHTML = `${(r.problemes || []).map(p => `<div class="imp-pb">✖ ${esc(p)}</div>`).join('')}
      ${(r.avertissements || []).map(p => `<div class="imp-av">⚠ ${esc(p)}</div>`).join('')}
      ${htmlOptions(r)}
      ${r.ok ? `${(r.a_confirmer || []).map(x => `<div class="mute">• ${esc(x)}</div>`).join('')}
        <label class="coche"><input type="checkbox" id="imp2-vide"> J'ai vérifié : plateau vide et propre, bon filament chargé</label>
        <button class="primary" id="imp2-go" disabled>Lancer l'impression</button> <span class="mute">confirmation valable ${r.expire_dans_s} s</span>`
        : `<p class="mute">Le fichier reste disponible dans l'onglet Impression.</p><button id="imp2-re">Revérifier</button>`}`;
    z.querySelector('#imp2-re')?.addEventListener('click', () => preparer(z, iid, job, fichier, opts));
    brancherOptions(z, r, opts, o => preparer(z, iid, job, fichier, o));   // options de lancement (comme l'onglet Impression)
    if (r.ok) {
      z.querySelector('#imp2-vide').onchange = e => { z.querySelector('#imp2-go').disabled = !e.target.checked; };
      z.querySelector('#imp2-go').onclick = async () => {
        if (!confirm(`Lancer « ${r.fichier.nom} » sur ${r.imprimante.nom} ?`)) return;
        try { await api('/api/impression/lancer', { jeton: r.jeton, plateau_vide: true }); z.innerHTML = '<p>Envoyé. Quand l\'impression est finie, donne ton retour (bouton « Retours d\'impression » de l\'onglet Impression).</p>'; }
        catch (e) { toast(e.message); preparer(z, iid, job, fichier, opts); }
      };
    }
  } catch (e) { z.innerHTML = `<div class="imp-pb">${esc(e.message)}</div>`; }
}

// ------------------------------------------------------------------ points d'entree
export function imprimerPieces(demande, titre, qualite, imprimante) {
  Object.assign(F, { demande, analyse: null, qualite: qualite || 'standard', imprimante: imprimante || demande?.imprimante || null, bobines: {}, fonction: 'deco', tranche: null, titre: (titre || '').replace(/^Imprimer ?/, '').replace(/[«»]/g, '').trim(), lanc: {}, distantes: [], reglages: {} });
  analyser(fenetre(titre || 'Imprimer'));
}

export async function imprimerFichiers(fichiers) {
  const z = fenetre(fichiers.length > 1 ? `Imprimer ${fichiers.length} fichiers` : `Imprimer ${fichiers[0].fichier}`);
  z.innerHTML = '<p class="mute">Machines compatibles…</p>';
  try {
    const { machines } = await api('/api/imprimer/compatibles', { fichiers });
    const ok = machines.filter(x => x.compatible), ko = machines.filter(x => !x.compatible);
    let i = 0;
    z.innerHTML = `<p class="mute">Fichiers déjà tranchés : la qualité est celle du tranchage. Lancés un par un, chacun avec sa confirmation.</p>
      <div class="imp2-machs">${ok.length ? ok.map((x, k) => carteMachine(x, k === 0)).join('') : '<p class="imp-pb">Aucune machine compatible.</p>'}</div>
      ${ko.length ? `<details class="mute"><summary>${ko.length} machine(s) non compatible(s)</summary>${ko.map(x => carteMachine(x, false)).join('')}</details>` : ''}
      <div id="imp2-qf"></div>
      <div class="imp2-pied"><button class="primary" id="imp2-v" ${ok.length ? '' : 'disabled'}>Vérifier ${esc(fichiers[0].fichier)}</button></div><div id="imp2-prep"></div>`;
    if (fichiers.length === 1) carteQualiteFichier(z.querySelector('#imp2-qf'), fichiers[0].job, fichiers[0].fichier);
    z.querySelector('#imp2-v').onclick = () => {
      const iid = z.querySelector('[name=imp2-m]:checked')?.value; if (!iid) return;
      const f = fichiers[i]; preparer(z.querySelector('#imp2-prep'), iid, f.job, f.fichier);
      i = (i + 1) % fichiers.length; z.querySelector('#imp2-v').textContent = `Vérifier ${fichiers[i].fichier}`;
    };
  } catch (e) { z.innerHTML = `<div class="imp-recap ko">${esc(e.message)}</div>`; }
}

export async function retours() {
  const z = fenetre('Retours d\'impression');
  const rendre = async () => {
    const r = await api('/api/imprimer/retours');
    const stats = Object.entries(r.par_machine).map(([m, s]) => `<span>${esc(m)} : ${s.notees} notée(s) / ${s.lancees} · ${s.reussies} réussie(s) · modèle actif à ${r.seuil}</span>`).join(' · ');
    z.innerHTML = `<p class="mute">${stats || 'Aucune impression enregistrée pour l\'instant.'}</p>
      ${r.a_noter.length ? r.a_noter.map(x => `<div class="imp2-ret" data-id="${esc(x.id)}">
        <b>${esc(x.fichier)}</b> <span class="mute">${esc(x.qualite)} · ${new Date(x.lance * 1000).toLocaleString('fr-FR')}</span>
        <div class="row"><button data-r="ok" class="primary">Réussie</button>
          <select data-raison><option value="">Ratée : raison…</option>${Object.entries(r.raisons).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>
          <span>Note ${[1, 2, 3, 4, 5].map(n => `<button data-n="${n}">${n}</button>`).join('')}</span>
          <input data-t type="number" min="1" placeholder="durée réelle (min)" style="width:140px"></div></div>`).join('') : '<p>Rien à noter.</p>'}`;
    z.querySelectorAll('.imp2-ret').forEach(c => {
      const envoyer = async (reussie, raison, note) => {
        try { await api('/api/imprimer/retour', { id: c.dataset.id, reussie, raison: raison || null, note: note || null, temps_reel_min: +c.querySelector('[data-t]').value || null }); toast('Merci, retour enregistré'); rendre(); }
        catch (e) { toast(e.message); }
      };
      c.querySelector('[data-r=ok]').onclick = () => envoyer(true);
      c.querySelector('[data-raison]').onchange = e => e.target.value && envoyer(false, e.target.value);
      c.querySelectorAll('[data-n]').forEach(b => b.onclick = () => envoyer(+b.dataset.n >= 3, +b.dataset.n >= 3 ? null : 'aspect', +b.dataset.n));
    });
  };
  try { await rendre(); } catch (e) { z.innerHTML = `<div class="imp-pb">${esc(e.message)}</div>`; }
}

// pieces d'un generateur (porte-cles prenom, jetons, keycaps, SHWork, projets) : chaque plateau prepare passe par
// CETTE fenetre (qualites, couleurs, options), plus jamais par l'ancien bloc « Plateaux préparés »
export async function imprimerJob(job, titre, e) {
  let r;
  try {
    const rep = await fetch('/api/imprimer/depuis_job', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ job }) });
    r = await rep.json(); if (!rep.ok) throw new Error(r.detail || rep.statusText);
  } catch (er) { (window.ATELIER?.toast || alert)(er.message); return; }
  const ouvrir = p => imprimerPieces({ objets: [p.objet], ...(p.couleur2 ? { couleurs_hauteur: { [p.objet.nom]: p.couleur2 } } : {}) },
    `${titre || 'Imprimer'} · plateau ${p.id}`);
  if (r.plateaux.length === 1) return ouvrir(r.plateaux[0]);
  const ev = e && e.clientX != null ? e : { preventDefault() { }, clientX: innerWidth / 2 - 120, clientY: innerHeight / 3 };
  menuContextuel(ev, r.plateaux.map(p => ({ libelle: `Imprimer le plateau ${p.id} (${p.nb} élément(s))${p.tient ? '' : ' : déborde'}`, action: () => ouvrir(p) })));
}
window.__IMPRIMER = { menuContextuel, imprimerPieces, imprimerFichiers, retours, imprimerJob };

// Projets : clic droit sur une carte de projet
document.addEventListener('contextmenu', e => {
  const c = e.target.closest('.pj-carte');
  if (!c) return;
  const nom = c.querySelector('.pj-corps b')?.firstChild?.textContent || 'projet';
  menuContextuel(e, [{ libelle: 'Imprimer…', action: () => imprimerPieces({ projet: c.dataset.id }, `Imprimer « ${nom} »`) },
    { libelle: 'Plateau automatique…', action: () => window.__FILE?.plateau({ projet: c.dataset.id }, nom) },
    { libelle: 'Mettre en file partagée…', action: () => window.__FILE?.mettreEnFile({ projet: c.dataset.id }, nom) }]);
});
