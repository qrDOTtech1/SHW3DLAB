// ONGLET IMPRESSION : mes imprimantes (K2 SE, Bambu A1 + AMS lite...), fichiers prets, lancement en DEUX temps
// (preparer -> recapitulatif + jeton -> confirmation explicite). Aucune communication tant que la connexion
// d'une imprimante n'est pas activee par l'utilisateur. Routes : server/ext/impression.py
import { htmlOptions, brancherOptions, carteQualiteFichier } from './options_lancement.js';
const $ = s => document.querySelector(s);
const racine = $('#impression');
const api = async (u, body, method) => {
  const r = await fetch(u, body !== undefined ? { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method: method || 'GET' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const toast = m => (window.ATELIER?.toast || alert)(m);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const S = { modeles: {}, imprimantes: [], fichiers: [], etats: {}, choix: null, photos: {} };
const PP = () => window.__PIECE;

const AIDE = {
  bambu_a1: `<b>Mise en service Bambu A1</b> (sur l'écran de l'imprimante) :<ol>
    <li>Paramètres → Réseau : noter l'<b>adresse IP</b> et le <b>code d'accès</b> (8 caractères).</li>
    <li>Paramètres → Appareil : noter le <b>numéro de série</b>.</li>
    <li>Activer le <b>mode LAN</b>, puis le <b>mode développeur</b> s'il est proposé (firmwares récents : sans lui, l'imprimante refuse les commandes venues d'un autre logiciel).</li>
    <li>Ici : remplir la fiche, enregistrer, puis <b>Activer la connexion</b> et <b>Tester</b>.</li></ol>`,
  creality_k2se: `<b>Mise en service K2 SE</b> : noter l'adresse IP (écran → réseau). La connexion reste coupée tant que tu ne l'actives pas.`,
};

function rendre() {
  racine.innerHTML = `
  <div class="imp-grille">
    <div class="panel imp-large"><h2>En cours</h2><div id="imp-encours" class="mute">…</div></div>
    <div class="panel"><h2>Mes imprimantes</h2><div id="imp-liste"></div>
      <details class="imp-ajout" open><summary class="primary">+ Ajouter une imprimante (K2 SE, Bambu A1 + AMS lite…)</summary><div id="imp-form"></div></details></div>
    <div class="panel"><h2>Imprimer un fichier prêt</h2>
      <p class="mute">Fichiers déjà tranchés (plateaux préparés plus bas, ou clic droit Imprimer…). Le lancement demande toujours une confirmation.</p>
      <div id="imp-fichiers"></div><div id="imp-recap"></div></div>
    <div class="panel"><h2>Mes bobines</h2><div id="imp-bobines" class="mute">…</div></div>
    <div class="panel imp-large"><h2>Suivi des impressions <button id="imp-retours" style="float:right">Retours d'impression</button></h2><div id="imp-journal" class="mute">…</div></div>
  </div>`;
  formulaire(); liste(); fichiers(); journal(); enCours();
  PP()?.panneauBobines($('#imp-bobines'));
  $('#imp-retours').onclick = () => window.__IMPRIMER?.retours();
}

function formulaire(imp) {
  const m = Object.entries(S.modeles);
  const v = imp || { modele: m[0]?.[0] || 'creality_k2se' };
  const zone = imp ? document.getElementById('imp-edit-' + imp.id) : $('#imp-form');
  zone.innerHTML = `<div class="imp-form">
    <label>Modèle<select data-k="modele">${m.map(([k, x]) => `<option value="${k}" ${k === v.modele ? 'selected' : ''}>${esc(x.nom)}</option>`).join('')}</select></label>
    <label>Nom<input data-k="nom" value="${esc(v.nom || '')}" placeholder="ex. A1 de Hugo"></label>
    <label>Adresse IP<input data-k="adresse" value="${esc(v.adresse || '')}" placeholder="192.168.1.xx"></label>
    <label class="bambu">Numéro de série<input data-k="numero_serie" value="${esc(v.numero_serie || '')}"></label>
    <label class="bambu">Code d'accès<input data-k="code_acces" type="password" placeholder="${v.code_defini ? '(enregistré, laisser vide pour garder)' : '8 caractères'}"></label>
    <label class="bambu coche"><input data-k="ams" type="checkbox" ${v.ams ? 'checked' : ''}> AMS lite branché</label>
    <div class="aide"></div>
    <button class="primary">${imp ? 'Enregistrer' : 'Ajouter'}</button></div>`;
  const sel = zone.querySelector('[data-k=modele]');
  const maj = () => { const b = sel.value.startsWith('bambu'); zone.querySelectorAll('.bambu').forEach(e => e.style.display = b ? '' : 'none'); zone.querySelector('.aide').innerHTML = AIDE[sel.value] || ''; };
  sel.onchange = maj; maj();
  zone.querySelector('button').onclick = async () => {
    const c = {};
    zone.querySelectorAll('[data-k]').forEach(e => { c[e.dataset.k] = e.type === 'checkbox' ? e.checked : e.value.trim(); });
    if (!c.code_acces) delete c.code_acces;
    try { imp ? await api('/api/impression/imprimantes/' + imp.id, c, 'PUT') : await api('/api/impression/imprimantes', c); toast('Imprimante enregistrée'); await charger(); }
    catch (e) { toast(e.message); }
  };
}

function pastille(e) {
  if (!e) return '<span class="imp-pas gris">connexion coupée</span>';
  if (e.erreur) return `<span class="imp-pas rouge">${esc(e.erreur)}</span>`;
  const ok = e.liaison?.ok, c = !ok ? 'rouge' : e.disponibilite === 'libre' ? 'vert' : 'jaune';
  return `<span class="imp-pas ${c}">${esc(ok ? (e.phrase || e.disponibilite) : (e.liaison?.message || 'injoignable'))}</span>`;
}

function liste() {
  const z = $('#imp-liste');
  const aj = document.querySelector(".imp-ajout"); if (aj && !aj.dataset.vu) { aj.open = !S.imprimantes.length; aj.dataset.vu = "1"; }
  if (!S.imprimantes.length) { z.innerHTML = '<p class="mute">Aucune imprimante. Ajoute la tienne ci-dessous.</p>'; return; }
  z.innerHTML = S.imprimantes.map(i => {
    const e = S.etats[i.id], m = S.modeles[i.modele] || {};
    const pct = e?.progression != null ? ` · ${Math.round(e.progression)} %` : '';
    const inc = (e?.incertitudes || []).length ? `<details class="mute"><summary>${e.incertitudes.length} point(s) non vérifié(s) sur ce modèle</summary><ul>${e.incertitudes.map(x => `<li>${esc(x)}</li>`).join('')}</ul></details>` : '';
    return `<div class="imp-carte" data-id="${i.id}">
      <div class="imp-tete"><b>${esc(i.nom)}</b> <span class="mute">${esc(m.nom || i.modele)} · ${esc(i.adresse || 'adresse ?')}${i.ams ? ' · AMS lite' : ''}</span></div>
      <div>${i.connexion_active ? pastille(e) : pastille(null)}${pct}</div>
      ${e?.bobines?.length ? `<div class="imp-bob">${e.bobines.map(b => `<span title="${esc(b.matiere || '')}" style="background:${esc(b.couleur || '#444')}"></span>`).join('')}</div>` : ''}
      <div class="row">
        <button data-a="connexion">${i.connexion_active ? 'Couper la connexion' : 'Activer la connexion'}</button>
        <button data-a="tester" ${i.connexion_active ? '' : 'disabled title="Active d\'abord la connexion"'}>Tester</button>
        <button data-a="editer">Modifier</button><button data-a="suppr">Supprimer</button>
        ${e?.disponibilite === 'occupee' ? '<button data-a="pause">Pause</button><button data-a="reprendre">Reprendre</button><button data-a="annuler">Annuler l\'impression</button>' : ''}
      </div>${inc}${i.ams ? `<div class="imp-ams" id="imp-ams-${i.id}"></div>` : ''}<div id="imp-edit-${i.id}"></div></div>`;
  }).join('');
  z.querySelectorAll('[data-a]').forEach(b => b.onclick = () => action(b.closest('[data-id]').dataset.id, b.dataset.a));
  S.imprimantes.filter(i => i.ams).forEach(i => editeurAms(i));
}

// « Bobines dans l'AMS » : LECTURE du stock (le chargement se declare dans l'onglet Atelier, section Bobines) ;
// l'appli en tire la correspondance des couleurs au lancement. Route /api/bobines/suivi.
async function editeurAms(i) {
  const z = document.getElementById('imp-ams-' + i.id); if (!z) return;
  let d; try { d = await api('/api/bobines/suivi'); } catch (e) { z.innerHTML = `<p class="mute">${esc(e.message)}</p>`; return; }
  const B = d.bobines || [], dans = k => B.find(b => b.imprimante === i.id && b.emplacement === String(k));
  z.innerHTML = `<details open><summary><b>Bobines dans l’AMS</b> <span class="mute">(ce qui est déclaré chargé : l’appli choisit l’emplacement de chaque couleur)</span></summary>
    <div class="imp-ams-grille">${[0, 1, 2, 3].map(k => { const b = dans(k); return `<div class="imp-ams-slot"><span class="imp-ams-pastille" style="background:${esc(b?.couleur || '#3a3d42')}"></span> AMS ${k + 1}
      <b>${b ? esc(b.nom) : '— vide —'}</b> <span class="mute">${b ? esc(b.matiere || '') + ' · ' + Math.round(b.restant_g) + ' g' : ''}</span></div>`; }).join('')}</div>
    <button class="rt-lien" data-gerer-atelier>Gérer dans Atelier</button></details>`;
  z.querySelector('[data-gerer-atelier]').onclick = () => document.querySelector('#tabs [data-tab="atelier"]')?.click();
}

async function action(id, a) {
  const i = S.imprimantes.find(x => x.id === id);
  try {
    if (a === 'connexion') {
      const on = !i.connexion_active;
      if (on && !confirm(`Activer la connexion avec « ${i.nom} » (${i.adresse}) ? L'atelier pourra lire son état. Aucune impression ne partira sans ta confirmation.`)) return;
      await api(`/api/impression/imprimantes/${id}/connexion`, { active: on }); if (!on) delete S.etats[id]; await charger(); if (on) await tester(id);
    } else if (a === 'tester') await tester(id);
    else if (a === 'editer') formulaire(i);
    else if (a === 'suppr') { if (confirm(`Supprimer « ${i.nom} » de la liste ?`)) { await api('/api/impression/imprimantes/' + id, undefined, 'DELETE'); await charger(); } }
    else if (['pause', 'reprendre', 'annuler'].includes(a)) {
      if (!confirm(`${a === 'annuler' ? 'ANNULER l\'impression en cours' : a === 'pause' ? 'Mettre en pause' : 'Reprendre'} sur « ${i.nom} » ?`)) return;
      await api(`/api/impression/imprimantes/${id}/${a}`, { confirme: true }); toast('Commande envoyée'); await tester(id);
    }
  } catch (e) { toast(e.message); }
}

async function tester(id) {
  try {
    const e = await api(`/api/impression/imprimantes/${id}/etat`);
    try { const b = await api(`/api/impression/imprimantes/${id}/bobines`); e.bobines = b.emplacements || b.bobines || []; } catch { }
    S.etats[id] = e;
  } catch (er) { S.etats[id] = { erreur: er.message }; }
  liste(); enCours();
}

// ------------------------------------------------------------------ galerie des fichiers prets
const G = { q: '', etat: 'tous', projet: '', imp: '', client: '', sel: [] };          // sel : cles "job/fichier" dans l'ordre des clics
const cle = f => f.job + '/' + f.fichier;
const duree = s => { if (!s) return null; const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h} h ${String(m).padStart(2, '0')}` : `${m} min`; };
const taille = o => o >= 1e6 ? (o / 1e6).toFixed(1) + ' Mo' : Math.max(1, Math.round(o / 1e3)) + ' ko';

function filtres(L) {
  const q = G.q.trim().toLowerCase(), imp = S.imprimantes.find(i => i.id === G.imp);
  return L.filter(f => (!q || (f.nom + ' ' + f.fichier + ' ' + (f.projet_nom || '') + ' ' + (f.reference || '') + ' ' + (f.client || '') + ' ' + (f.entreprise || '')).toLowerCase().includes(q))
    && (!G.client || ((f.client || '') + ' · ' + (f.entreprise || '')) === G.client)
    && (G.etat === 'tous' || (G.etat === 'imprime') === !!f.imprime)
    && (!G.projet || (f.projet || '?') === G.projet)
    && (!imp || (f.compatibles || []).includes(imp.modele)));
}

function carte(f, vedette) {
  const k = cle(f), rang = G.sel.indexOf(k);
  const coul = (f.couleurs || [])[0] || '', photo = S.photos[k];
  const info = [f.matiere ? `<span title="matière : ${esc(f.matiere_source || '')}">${esc(f.matiere)}${f.matiere_source && f.matiere_source !== 'fichier' && f.matiere_source !== 'tranchage' ? ' ?' : ''}</span>` : '<span class="mute">matière ?</span>',
    duree(f.temps_s) ? `⏱ ${duree(f.temps_s)}` : '', f.grammes != null ? `${Math.round(f.grammes * 10) / 10} g` : '<span class="mute" title="calcul en cours, recharger">… g</span>'].filter(Boolean).join(' · ');
  const compat = (f.compatibles || []).map(m => S.modeles[m]?.nom || m).join(', ') || 'aucune imprimante connue';
  return `<div class="imp-fc${rang >= 0 ? ' sel' : ''}${vedette ? ' vedette' : ''}" data-k="${esc(k)}" title="${esc(f.fichier)}\nCompatible : ${esc(compat)}">
    ${vedette ? '<div class="imp-ved">Dernière pièce générée</div>' : ''}
    ${rang >= 0 ? `<div class="imp-rang">${rang + 1}</div>` : ''}
    <div class="imp-mini">${photo ? `<img loading="lazy" alt="photo de fin" title="Photo prise à la fin de l'impression" src="/api/impression/suivi/${photo}/photo">` : ''}<img ${photo ? 'hidden ' : ''}loading="lazy" alt="" src="/api/impression/vignette/${encodeURIComponent(f.job)}/${encodeURIComponent(f.fichier)}${coul ? '?couleur=' + encodeURIComponent(coul) : ''}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'mute',textContent:'pas d\'aperçu'}))"></div>
    <div class="imp-fn">${esc(f.nom)}</div>
    ${f.reference ? `<div class="imp-fi"><b>${esc(f.reference)}</b> · ${f.client || f.entreprise ? esc([f.client, f.entreprise].filter(Boolean).join(' · ')) : '<span class="mute">client ?</span>'} <button class="rt-lien" data-cli="${esc(f.job)}" title="Client / entreprise de cette pièce">✎</button></div>` : ''}
    <div class="imp-fi">${info}</div>
    <div class="imp-fi mute">${taille(f.taille)} · ${esc(new Date(f.date * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }))}${f.projet_nom ? ' · ' + esc(f.projet_nom) : ''}</div>
    <div class="imp-fi">${f.imprime ? `<span class="imp-pas vert" title="${esc(f.imprime_sur || '')}">imprimé ${esc((f.imprime_le || '').slice(0, 10))}</span>` : '<span class="imp-pas gris">à imprimer</span>'}
      ${(f.couleurs || []).map(c => `<i class="imp-pt" style="background:${esc(c)}"></i>`).join('')}</div>
    ${PP() ? PP().bloc(f.job, f.fichier) : ''}</div>`;
}

function fichiers() {
  const z = $('#imp-fichiers');
  if (!S.fichiers.length) { z.innerHTML = '<p class="mute">Aucun fichier tranché. Prépare un plateau (bloc « Plateaux préparés » plus bas).</p>'; return; }
  G.sel = G.sel.filter(k => S.fichiers.some(f => cle(f) === k));
  const actives = S.imprimantes.filter(i => i.connexion_active);
  const projets = [...new Map(S.fichiers.map(f => [f.projet || '?', f.projet_nom || 'Projet inconnu'])).entries()];
  if (!$('#imp-gal')) {
    z.innerHTML = `<div class="imp-outils">
      <input id="imp-q" type="search" placeholder="Rechercher (nom, référence, client)…">
      <select id="imp-etat"><option value="tous">Tous</option><option value="a_imprimer">À imprimer</option><option value="imprime">Déjà imprimés</option></select>
      <select id="imp-projet"></select><select id="imp-client"></select><select id="imp-fimp"></select></div>
      <div id="imp-gal" class="imp-gal"></div>
      <div class="imp-selbar"><span id="imp-selinfo" class="mute"></span>
        <label>Imprimante <select id="imp-i"></select></label>
        <button class="primary" id="imp-prep">Vérifier avant lancement</button>
        <button id="imp-qual" title="Qualité et réglages du fichier choisi ; retrancher dans une autre qualité">Qualité / retrancher…</button></div>
      <div id="imp-qualz"></div>
      <p class="mute">Clic : choisir un fichier · Ctrl+clic : en ajouter plusieurs (vérifiés et lancés un par un, chacun avec sa confirmation). Bambu A1 : <code>.gcode.3mf</code> · K2 SE : <code>.gcode</code>.</p>
      <details id="imp-clients"><summary class="mute">Clients</summary><div class="mute">…</div></details>`;
    $('#imp-clients').ontoggle = async e => { if (!e.target.open) return; const z = e.target.querySelector('div'); try { const L = (await api('/api/references/clients')).clients; z.innerHTML = L.length ? `<table class="imp-tab"><thead><tr><th>Client</th><th>Entreprise</th><th>Pièces</th></tr></thead><tbody>${L.map(c => `<tr data-cl="${esc((c.client || '') + ' · ' + (c.entreprise || ''))}" style="cursor:pointer" title="Filtrer la galerie"><td>${esc(c.client || '—')}</td><td>${esc(c.entreprise || '—')}</td><td>${c.pieces}</td></tr>`).join('')}</tbody></table>` : 'Aucun client renseigné.'; z.onclick = ev => { const tr = ev.target.closest('[data-cl]'); if (tr) { G.client = tr.dataset.cl; fichiers(); } }; } catch (er) { z.textContent = er.message; } };
    $('#imp-q').oninput = e => { G.q = e.target.value; galerie(); };
    $('#imp-etat').onchange = e => { G.etat = e.target.value; galerie(); };
    $('#imp-projet').onchange = e => { G.projet = e.target.value; galerie(); };
    $('#imp-fimp').onchange = e => { G.imp = e.target.value; galerie(); };
    $('#imp-client').onchange = e => { G.client = e.target.value; galerie(); };
    $('#imp-prep').onclick = () => preparer();
    $('#imp-qual').onclick = () => {                     // une carte Qualité / Retrancher PAR fichier choisi
      const fs = G.sel.map(k => S.fichiers.find(x => cle(x) === k)).filter(Boolean), z = $('#imp-qualz');
      if (!fs.length) { z.innerHTML = '<div class="mute">Choisis un fichier dans la galerie.</div>'; return; }
      z.innerHTML = fs.map((f, i) => `<div class="imp-qualf"><b>${esc(f.nom || f.fichier)}</b><div data-qf="${i}"></div></div>`).join('');
      fs.forEach((f, i) => carteQualiteFichier(z.querySelector(`[data-qf="${i}"]`), f.job, f.fichier, f.nom));
    };
    PP()?.brancher($('#imp-gal'), (j, fi) => S.fichiers.find(x => x.job === j && x.fichier === fi)?.nom);
    $('#imp-gal').oncontextmenu = e => {                 // clic droit : "Imprimer..." la ou les cartes choisies
      const c = e.target.closest('.imp-fc'); if (!c || !window.__IMPRIMER) return;
      if (!G.sel.includes(c.dataset.k)) { G.sel = [c.dataset.k]; galerie(); }
      const fs = G.sel.map(k => S.fichiers.find(f => cle(f) === k)).filter(Boolean).map(f => ({ job: f.job, fichier: f.fichier }));
      window.__IMPRIMER.menuContextuel(e, [{ libelle: fs.length > 1 ? `Imprimer ces ${fs.length} fichiers…` : 'Imprimer…', action: () => window.__IMPRIMER.imprimerFichiers(fs) }]);
    };
    $('#imp-gal').onclick = e => {
      const cb = e.target.closest('[data-cli]'); if (cb) { changerClient(cb.dataset.cli); return; }
      const c = e.target.closest('.imp-fc'); if (!c || e.target.closest('[data-ppb]')) return;
      const k = c.dataset.k;
      if (e.ctrlKey || e.metaKey) G.sel = G.sel.includes(k) ? G.sel.filter(x => x !== k) : [...G.sel, k];
      else G.sel = G.sel.length === 1 && G.sel[0] === k ? [] : [k];
      galerie();
    };
  }
  $('#imp-projet').innerHTML = '<option value="">Tous les projets</option>' + projets.map(([k, n]) => `<option value="${esc(k)}" ${k === G.projet ? 'selected' : ''}>${esc(n)}</option>`).join('');
  const clients = [...new Set(S.fichiers.filter(f => f.client || f.entreprise).map(f => (f.client || '') + ' · ' + (f.entreprise || '')))].sort();
  $('#imp-client').innerHTML = '<option value="">Tous les clients</option>' + clients.map(c => `<option value="${esc(c)}" ${c === G.client ? 'selected' : ''}>${esc(c.replace(/^ · | · $/g, ''))}</option>`).join('');
  $('#imp-fimp').innerHTML = '<option value="">Toutes imprimantes</option>' + S.imprimantes.map(i => `<option value="${i.id}" ${i.id === G.imp ? 'selected' : ''}>Compatible ${esc(i.nom)}</option>`).join('');
  const avant = $('#imp-i').value;
  $('#imp-i').innerHTML = actives.length ? actives.map(i => `<option value="${i.id}" ${i.id === avant ? 'selected' : ''}>${esc(i.nom)}</option>`).join('') : '<option value="">aucune connexion active</option>';
  galerie();
}

function galerie() {
  const L = filtres(S.fichiers), dernier = S.fichiers[0];
  const filtre = G.q || G.etat !== 'tous' || G.projet || G.imp || G.client;
  const vedette = !filtre && dernier ? carte(dernier, true) : '';
  const reste = (vedette ? L.filter(f => f !== dernier) : L).map(f => carte(f, false)).join('');
  $('#imp-gal').innerHTML = vedette + reste || '<p class="mute">Aucun fichier ne correspond.</p>';
  const choisis = G.sel.map(k => S.fichiers.find(f => cle(f) === k)).filter(Boolean);
  const t = choisis.reduce((a, f) => a + (f.temps_s || 0), 0), g = choisis.reduce((a, f) => a + (f.grammes || 0), 0);
  $('#imp-selinfo').textContent = choisis.length ? `${choisis.length} fichier(s) choisi(s)${t ? ' · ' + duree(t) : ''}${g ? ' · ' + Math.round(g) + ' g' : ''}` : 'Aucun fichier choisi';
  $('#imp-prep').disabled = !choisis.length || !S.imprimantes.some(i => i.connexion_active);
  $('#imp-prep').textContent = choisis.length > 1 ? `Vérifier le 1er des ${choisis.length}` : 'Vérifier avant lancement';
}

async function preparer(opts = {}) {
  const f = S.fichiers.find(x => cle(x) === G.sel[0]), iid = $('#imp-i').value, z = $('#imp-recap');
  if (!f) { z.innerHTML = '<div class="imp-recap ko">Choisis un fichier dans la galerie.</div>'; return; }
  const suite = G.sel.length - 1;
  z.innerHTML = '<p class="mute">Vérification (contrôle du fichier + état de l\'imprimante)…</p>';
  try {
    const r = await api('/api/impression/preparer', { imprimante: iid, job: f.job, fichier: f.fichier, options: opts });
    const c = r.controle || {}, cal = r.calibration;
    z.innerHTML = `<div class="imp-recap ${r.ok ? 'ok' : 'ko'}">
      <h3>${r.ok ? 'Prêt à lancer' : 'Lancement impossible'}</h3>
      <p><b>${esc(r.imprimante?.nom)}</b> · ${esc(r.fichier?.nom)}${c.duree_h ? ` · ${c.duree_h} h` : ''}${c.grammes ? ` · ${c.grammes} g` : ''}</p>
      ${(r.problemes || []).map(p => `<div class="imp-pb">✖ ${esc(p)}</div>`).join('')}
      ${(r.avertissements || []).map(p => `<div class="imp-av">⚠ ${esc(p)}</div>`).join('')}
      ${r.changement_couleur?.nombre || r.changement_couleur?.correspondance?.length > 1 ? `<div class="imp-calib"><b>🎨 Changement de couleur : ${r.changement_couleur.mode === 'auto' ? 'AUTOMATIQUE (AMS)' : 'MANUEL guidé'}</b>
        <div class="mute">${esc(r.changement_couleur.raison || '')}</div>
        ${(r.changement_couleur.correspondance || []).map(x => `<div>${esc(x)}</div>`).join('')}
        ${(r.changement_couleur.lignes || []).map(x => `<div>• ${esc(x)}</div>`).join('')}
        ${r.changement_couleur.mode === 'auto' && r.changement_couleur.purge_g ? `<div class="mute">Purges estimées : ${r.changement_couleur.purge_g} g</div>` : ''}
        ${r.changement_couleur.mode !== 'auto' && r.changement_couleur.nombre ? '<div class="mute">À chaque changement : la K2 lève la buse, décharge le fil et se met en pause ; l’écran « En cours » te dit quoi faire.</div>' : ''}</div>` : ''}
      ${cal && cal.option ? `<div class="imp-calib"><label class="coche"><input type="checkbox" id="imp-calib"${cal.calibrer ? ' checked' : ''}> Calibrer le plateau avant l’impression (${cal.option === 'auto_test' ? 'auto-test K2' : 'nivellement A1'})</label>
        <div class="mute">${esc(cal.raison || '')}${cal.compte != null ? ` · ${cal.compte} calibration(s) au journal${cal.derniere ? `, dernière ${esc(cal.derniere)}` : ''}` : ''}</div></div>` : ''}
      ${r.ejection ? `<div class="imp-calib"><label class="coche"${r.ejection.eligible ? '' : ' style="opacity:.5"'}><input type="checkbox" id="imp-eject"${r.ejection.active ? ' checked' : ''}${r.ejection.eligible || r.ejection.active ? '' : ' disabled'}> Éjecter la pièce à la fin (série)</label>
        <div class="mute">${esc(r.ejection.raison || '')}${r.ejection.eligible ? ` · ${esc(r.ejection.consigne || '')}` : ''}</div>
        ${r.ejection.eligible ? `<div class="mute">⚠ ${esc(r.ejection.avertissement || '')}</div>` : ''}</div>` : ''}
      ${r.entretien ? `<details class="imp-entretien"${r.entretien.a_faire.length ? ' open' : ''}><summary>🔧 Entretien${r.entretien.a_faire.length ? ` : ${r.entretien.a_faire.length} rappel(s)` : ''} · ${r.entretien.impressions} impression(s) lancée(s) sur cette machine</summary>
        ${(r.entretien.a_faire.length ? r.entretien.a_faire : r.entretien.tutos).map(x => `<div class="imp-av"><b>${esc(x.titre)}</b> <span class="mute">(toutes les ${x.tous_les} impressions${x.dans ? `, dans ${x.dans}` : ', maintenant'})</span><br>${esc(x.texte)}</div>`).join('')}</details>` : ''}
      ${htmlOptions(r, { calibration: false, ejection: false, couleur: false })}
      <div id="imp-recap-q"></div>
      ${r.ok ? `<label class="coche"><input type="checkbox" id="imp-vide"> J'ai vérifié : plateau vide et propre, bon filament chargé</label>
        <button class="primary" id="imp-go" disabled>Lancer l'impression</button>
        <span class="mute">confirmation valable ${r.expire_dans_s} s</span>` : ''}
      ${r.repli?.bambu_connect ? `<p class="mute">Si l'A1 refuse (mode développeur coupé) : <a href="${esc(r.repli.bambu_connect)}">ouvrir dans Bambu Connect</a> (non essayé).</p>` : ''}</div>`;
    brancherOptions(z, r, opts, o => preparer(o));        // options machine (comme la fenetre clic droit)
    if (r.fichier?.job) carteQualiteFichier($('#imp-recap-q'), f.job, f.fichier, f.nom);   // qualite (comme la fenetre clic droit)
    if ($('#imp-eject')) $('#imp-eject').onchange = e => preparer({ ...opts, ejection: e.target.checked });
    if ($('#imp-calib')) $('#imp-calib').onchange = e => preparer({ ...opts, [cal.option]: e.target.checked });
    if (r.ok) {
      $('#imp-vide').onchange = e => { $('#imp-go').disabled = !e.target.checked; };
      $('#imp-go').onclick = async () => {
        if (!confirm(`Lancer « ${r.fichier.nom} » sur ${r.imprimante.nom} ?`)) return;
        try { const l = await api('/api/impression/lancer', { jeton: r.jeton, plateau_vide: true }); G.sel = G.sel.slice(1); z.innerHTML = `<div class="imp-recap ok"><h3>Envoyé</h3><p>${esc(l.message || 'Impression lancée.')}</p>${suite ? `<p>${suite} fichier(s) encore choisi(s). Le suivant se vérifie quand le plateau est de nouveau vide.${r.ejection?.active ? ' Éjection prévue : attends l’état « Terminé » de l’imprimante et regarde que le plateau est vide avant le suivant.' : ''}</p><button id="imp-suiv">Vérifier le suivant</button>` : ''}</div>`; if ($('#imp-suiv')) $('#imp-suiv').onclick = () => preparer(); tester(iid); journal(); charger().catch(() => {}); }
        catch (e) { toast(e.message); preparer(); }
      };
    }
  } catch (e) { z.innerHTML = `<div class="imp-recap ko">${esc(e.message)}</div>`; }
}

// SUIVI DES IMPRESSIONS (remplace « Journal des envois » + « Impressions suivies ») : route /api/impression/historique
const H = { f: { machine: '', atelier: '', produit: '', client: '', resultat: '', periode: '', q: '' }, lignes: [], total: 0, raisons: null };
const RCLS = { reussie: 'vert', a_noter: 'vert', ratee: 'rouge', annulee: 'gris', en_cours: '', inconnue: 'gris' };
const gr = g => g == null ? '–' : Math.round(g) + ' g';
async function journal(plus) {
  const z = $('#imp-journal'); if (!z) return;
  if (!$('#hi-liste')) {
    z.classList.remove('mute');
    z.innerHTML = `<div id="hi-chiffres" class="hi-chiffres"></div>
      <div class="imp-outils"><input id="hi-q" type="search" placeholder="Rechercher (nom, référence, client)…">
        <select data-hf="periode"><option value="">Toute période</option><option value="aujourdhui">Aujourd’hui</option><option value="semaine">7 derniers jours</option><option value="mois">30 derniers jours</option></select>
        <select data-hf="machine"></select><select data-hf="atelier"></select><select data-hf="produit"></select><select data-hf="client"></select><select data-hf="resultat"></select></div>
      <table class="imp-tab hi-tab"><thead><tr><th></th><th>Fichier</th><th>Machine</th><th>Matière</th><th>Qualité</th><th>Temps prévu / machine</th><th>Grammes prévus / réels</th><th>Coût</th><th>Résultat</th><th>Note</th><th>Faits</th></tr></thead><tbody id="hi-liste"></tbody></table>
      <div id="hi-plus"></div><div id="hi-fiche"></div>`;
    let tq; $('#hi-q').oninput = e => { clearTimeout(tq); tq = setTimeout(() => { H.f.q = e.target.value; journal(); }, 250); };
    z.querySelectorAll('[data-hf]').forEach(s => s.onchange = () => { H.f[s.dataset.hf] = s.value; journal(); });
    $('#hi-liste').onclick = e => {
      const b = e.target.closest('[data-note]');
      if (b) { e.stopPropagation(); noter(b.dataset.cid, b.dataset.note); return; }
      const tr = e.target.closest('tr[data-id]'); if (tr) fiche(tr.dataset.id);
    };
  }
  const p = new URLSearchParams({ n: 30, depuis: plus ? H.lignes.length : 0 });
  Object.entries(H.f).forEach(([k, v]) => v && p.set(k, v));
  let r; try { r = await api('/api/impression/historique?' + p); } catch (e) { $('#hi-liste').innerHTML = `<tr><td colspan="11" class="mute">Suivi indisponible : ${esc(e.message)}</td></tr>`; return; }
  H.lignes = plus ? [...H.lignes, ...r.lignes] : r.lignes; H.total = r.total;
  const c = r.chiffres;
  $('#hi-chiffres').innerHTML = `<span><b>${c.impressions}</b> impression(s) sur 7 jours</span><span>Réussite <b>${c.reussite_pct == null ? '–' : c.reussite_pct + ' %'}</b>${c.jugees ? ` <span class="mute">(${c.jugees} jugée(s))</span>` : ''}</span><span><b>${c.heures} h</b> machine${c.heures_pause ? ` <span class="mute">+ ${c.heures_pause} h d’attente en pause</span>` : ''}${c.pause_inconnue_n ? ` <span class="mute" title="Pause prévue mais non chronométrée (impression d’avant le suivi des pauses)">(${c.pause_inconnue_n} attente(s) inconnue(s))</span>` : ''}</span><span>${c.grammes || !c.grammes_prevus ? `<b>${c.grammes} g</b> de filament${c.grammes_prevus ? ` <span class="mute">+ ${c.grammes_prevus} g prévus</span>` : ''}` : `<b>${c.grammes_prevus} g</b> de filament <span class="mute">(prévu, pas encore décompté)</span>`}</span><span title="Temps machine (hors attente en pause et calibration) comparé au temps prévu">Écart temps prévu/machine <b>${c.ecart_temps_pct == null ? '–' : (c.ecart_temps_pct > 0 ? '+' : '') + c.ecart_temps_pct + ' %'}</b></span>`;
  const opt = (k, tous, L) => { const s = $(`[data-hf="${k}"]`); s.innerHTML = `<option value="">${tous}</option>` + L.map(([v, t]) => `<option value="${esc(v)}" ${v === H.f[k] ? 'selected' : ''}>${esc(t)}</option>`).join(''); };
  opt('machine', 'Toutes machines', r.choix.machines); opt('atelier', 'Tous ateliers', r.choix.ateliers.map(a => [a, a]));
  opt('produit', 'Tous produits', r.choix.produits.map(a => [a, a])); opt('client', 'Tous clients', (r.choix.clients || []).map(a => [a, a])); opt('resultat', 'Tous résultats', Object.entries(r.choix.resultats));
  $('#hi-liste').innerHTML = H.lignes.length ? H.lignes.map(ligne).join('') : `<tr><td colspan="11" class="mute">${Object.values(H.f).some(Boolean) ? 'Aucune impression ne correspond.' : 'Aucune impression lancée depuis l’application pour l’instant.'}</td></tr>`;
  $('#hi-plus').innerHTML = H.lignes.length < H.total ? `<button id="hi-more">Afficher plus (${H.total - H.lignes.length} restantes)</button>` : '';
  if ($('#hi-more')) $('#hi-more').onclick = () => journal(true);
}
function mini(x) {
  if (x.photo) return `<img class="hi-mini" loading="lazy" alt="photo de fin" src="/api/impression/suivi/${x.photo}/photo">`;
  if (!x.job) return '';
  return `<img class="hi-mini" loading="lazy" alt="" src="/api/impression/vignette/${encodeURIComponent(x.job)}/${encodeURIComponent(x.fichier)}${x.couleurs[0] ? '?couleur=' + encodeURIComponent(x.couleurs[0]) : ''}" onerror="this.remove()">`;
}
function tps(x) {                               // temps prevu / temps MACHINE (hors attente en pause), attente a part
  const m = x.temps_machine_s != null ? x.temps_machine_s : (x.temps_pause_s == null && x.temps_reel_s ? null : x.temps_reel_s);
  const att = x.temps_pause_s ? `<br><span class="mute">+ ${hm(x.temps_pause_s)} en pause</span>` : x.temps_reel_s && x.temps_pause_s == null ? `<br><span class="mute" title="Pause prévue, durée non chronométrée">${hm(x.temps_reel_s)} au total, pause inconnue</span>` : '';
  const cal = x.temps_calib_s ? `<br><span class="mute">+ ${hm(x.temps_calib_s)} calibration</span>` : '';
  return `${hm(x.temps_prevu_s)} / <b>${hm(m)}</b>${att}${cal}`;
}
function ligne(x) {
  const res = x.resultat === 'en_cours' && x.progression != null ? `En cours ${x.progression} %` : x.resultat_txt + (x.raison ? ` : ${H.raisons?.[x.raison] || x.raison}` : '');
  const note = x.note ? '★'.repeat(x.note) + '☆'.repeat(5 - x.note) : x.a_noter ? `<span class="hi-noter" title="Noter en un clic (réussie)">${[1, 2, 3, 4, 5].map(n => `<button class="rt-lien" data-cid="${esc(x.collecte_id)}" data-note="${n}">${n}★</button>`).join('')}<button class="rt-lien" data-cid="${esc(x.collecte_id)}" data-note="ratee">Ratée</button></span>` : '–';
  const faits = [x.calibration ? 'calibration' : '', x.pauses ? `${x.pauses} pause(s)` : '', x.changements_couleur ? `${x.changements_couleur} chgt couleur` : '', x.ejection ? 'éjection' : ''].filter(Boolean).join(', ') || '–';
  return `<tr data-id="${esc(x.id)}" style="cursor:pointer" title="Voir la fiche détaillée">
    <td>${mini(x)}</td><td><b>${esc(x.nom)}</b><br><span class="mute">${esc(x.date || '')}${x.produit ? ' · ' + esc(x.produit) : ''}${x.reference ? ' · ' + esc(x.reference) : ''}</span></td>
    <td>${esc(x.imprimante_nom || '')}${x.atelier ? `<br><span class="mute">${esc(x.atelier)}</span>` : ''}</td>
    <td>${x.couleurs.map(c => `<i class="imp-pt" style="background:${esc(c)}"></i>`).join('')} ${esc(x.matiere || '')}</td><td>${esc(x.qualite || '–')}</td>
    <td>${tps(x)}</td><td>${gr(x.grammes_prevus)} / <b>${x.grammes_source === 'prevu' ? `<span title="Aucune bobine décomptée : grammes prévus × part imprimée">≈${gr(x.grammes_reels)}</span>` : gr(x.grammes_reels)}</b></td>
    <td>${x.cout == null ? '–' : x.cout.toFixed(2) + ' €'}</td><td><span class="imp-pas ${RCLS[x.resultat] || ''}">${esc(res)}</span></td><td>${note}</td><td class="mute">${esc(faits)}</td></tr>`;
}
async function changerClient(job) {            // client / entreprise d'une piece (reference gardee) ; rend true si change
  const f = S.fichiers.find(x => x.job === job) || {};
  const c = prompt('Client (nom) :', f.client || ''); if (c == null) return false;
  const e = prompt('Entreprise :', f.entreprise || ''); if (e == null) return false;
  try { await api('/api/references/client', { job, client: c, entreprise: e }); toast('Client enregistré.'); S.fichiers = await api('/api/impression/fichiers'); fichiers(); journal(); return true; } catch (er) { toast(er.message); return false; }
}
async function noter(cid, n) {
  let corps;
  if (n === 'ratee') {
    if (!H.raisons) { try { H.raisons = (await api('/api/imprimer/retours')).raisons; } catch { H.raisons = {}; } }
    const L = Object.entries(H.raisons), choix = prompt('Raison de l’échec :\n' + L.map(([, t], i) => `${i + 1}. ${t}`).join('\n'), String(L.length));
    if (choix == null) return;
    corps = { id: cid, reussie: false, raison: L[(+choix || L.length) - 1]?.[0] || 'autre' };
  } else corps = { id: cid, reussie: true, note: +n };
  try { await api('/api/imprimer/retour', corps); toast('Retour enregistré.'); journal(); } catch (e) { toast(e.message); }
}
async function fiche(id) {
  const z = $('#hi-fiche');
  let d; try { d = await api('/api/impression/historique/' + encodeURIComponent(id)); } catch (e) { toast(e.message); return; }
  const h = t => t ? new Date(t * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'medium' }) : '';
  const regl = Object.entries({ ...d.reglages, ...d.options }).filter(([, v]) => v !== null && v !== '' && typeof v !== 'object');
  z.innerHTML = `<div class="imp-recap"><button class="imp2-x" style="float:right" id="hi-x">✕</button><h3>${esc(d.nom)} · ${esc(d.imprimante_nom || '')}</h3>
    ${d.reference ? `<p><b>${esc(d.reference)}</b> · Client : ${esc([d.client, d.entreprise].filter(Boolean).join(' · ') || '—')} ${d.job ? `<button class="rt-lien" id="hi-cli">Modifier le client</button>` : ''}</p>` : ''}
    <p>${esc(d.resultat_txt)} · ${hm(d.temps_prevu_s)} prévu / ${hm(d.temps_machine_s)} d’impression machine · ${d.temps_pause_s == null ? (d.temps_reel_s ? 'attente en pause inconnue' : '') : hm(d.temps_pause_s) + ' en pause (attente)'}${d.temps_calib_s ? ' · ' + hm(d.temps_calib_s) + ' de calibration' : ''} · ${hm(d.temps_reel_s)} au total · ${gr(d.grammes_prevus)} prévus / ${gr(d.grammes_reels)} ${d.grammes_source === 'prevu' ? 'estimés (aucune bobine décomptée)' : 'réels'}${d.cout != null ? ` · ${d.cout.toFixed(2)} €` : ''}</p>
    <h4>Chronologie</h4><ol>${d.chronologie.map(c => `<li><span class="mute">${esc(h(c.t))}</span> <b>${esc(c.etape)}</b>${c.texte ? ' : ' + esc(c.texte) : ''}</li>`).join('') || '<li class="mute">rien au journal</li>'}</ol>
    ${regl.length ? `<h4>Réglages utilisés</h4><p>${regl.map(([k, v]) => `${esc(k)} = <b>${esc(v)}</b>`).join(' · ')}</p>` : ''}
    ${d.deduction.length ? `<p class="mute">${d.deduction.map(x => `−${x.g} g ${esc(x.nom)}`).join(' · ')}</p>` : ''}
    <details><summary>Journal brut (${d.journal.length})</summary><pre style="white-space:pre-wrap;max-height:240px;overflow:auto">${esc(d.journal.map(e => JSON.stringify(e)).join('\n'))}</pre></details>
    <div class="ec-actions">${d.job ? '<button class="primary" id="hi-reimp">Réimprimer pareil</button>' : ''}${d.job && PP() ? '<button id="hi-bout">Ajouter à la boutique</button>' : ''}</div></div>`;
  $('#hi-x').onclick = () => { z.innerHTML = ''; };
  if ($('#hi-cli')) $('#hi-cli').onclick = async () => { if (await changerClient(d.job)) fiche(id); };
  if ($('#hi-bout')) $('#hi-bout').onclick = () => PP().boutique(d.job, d.fichier, d.nom);
  if ($('#hi-reimp')) $('#hi-reimp').onclick = () => {        // repasse par la verification + confirmation habituelles
    const k = d.job + '/' + d.fichier;
    if (!S.fichiers.some(f => cle(f) === k)) { toast('Ce fichier n’est plus dans la galerie des fichiers prêts.'); return; }
    G.sel = [k]; galerie();
    if ([...$('#imp-i').options].some(o => o.value === d.imprimante)) $('#imp-i').value = d.imprimante;
    else toast('Connexion de ' + (d.imprimante_nom || 'cette machine') + ' non activée : vérification sur l’imprimante choisie.');
    $('#imp-recap').scrollIntoView({ behavior: 'smooth', block: 'center' }); preparer();
  };
  z.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

async function charger() {
  [S.modeles, S.imprimantes, S.fichiers, S.photos] = await Promise.all([api('/api/impression/modeles'), api('/api/impression/imprimantes'), api('/api/impression/fichiers'), api('/api/impression/photos').catch(() => ({}))]);
  if (!$('#imp-liste')) rendre(); else { liste(); fichiers(); PP()?.panneauBobines($('#imp-bobines')); journal(); }
  if (PP()) PP().chiffrer(S.fichiers.map(f => ({ job: f.job, fichier: f.fichier }))).then(() => { if ($('#imp-gal')) galerie(); });
}
// chargement quand on ouvre l'onglet (rien n'est contacte : seules les imprimantes ACTIVEES sont interrogees, a la demande)
document.addEventListener('pieces-prix-maj', () => { if ($('#imp-gal') && PP()) PP().chiffrer(S.fichiers.map(f => ({ job: f.job, fichier: f.fichier }))).then(() => galerie()); });
document.querySelector('[data-tab="imprimante"]')?.addEventListener('click', () => charger().catch(e => toast(e.message)));
// panneau « En cours » : on RELIT l'etat des imprimantes activees (lecture seule) toutes les 5 s quand l'onglet est ouvert
setInterval(() => { if (document.getElementById('tab-imprimante')?.classList.contains('on')) S.imprimantes.filter(i => i.connexion_active).forEach(i => tester(i.id)); }, 5000);

const CAM = {};                                   // id -> false si pas de camera (on ne reessaie qu'au rechargement)
const hm = s => { if (s == null) return '–'; s = Math.max(0, +s); const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h} h ${String(m).padStart(2, '0')}` : `${m} min`; };
const temp = (v, c) => v == null ? '–' : `${Math.round(v)}°${c ? ` <span class="mute">/ ${Math.round(c)}°</span>` : ''}`;
function enCours() {
  const z = $('#imp-encours'); if (!z) return;
  const act = S.imprimantes.filter(i => i.connexion_active);
  if (!act.length) { z.innerHTML = 'Aucune imprimante connectée : active la connexion d\'une imprimante ci-dessous pour suivre ses impressions ici.'; return; }
  z.classList.remove('mute');
  z.innerHTML = '<div class="ec-grille">' + act.map(i => {
    const e = S.etats[i.id];
    if (!e) return `<div class="ec-carte"><b>${esc(i.nom)}</b><p class="mute">Lecture de l'état…</p></div>`;
    const ko = e.erreur || (e.liaison && !e.liaison.ok);
    const pause = /pause/i.test(e.phrase || ''), occ = e.disponibilite === 'occupee';
    const pct = e.progression_pct, fin = e.reste_s != null ? new Date(Date.now() + e.reste_s * 1000).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : null;
    const etiq = ko ? ['bad', 'Injoignable'] : pause ? ['warn', 'En pause'] : occ ? ['ok', 'Impression'] : e.disponibilite === 'libre' ? ['', 'Libre'] : ['warn', e.phrase || 'Inconnu'];
    const cam = CAM[i.id] === false ? '' : `<img class="ec-cam" alt="caméra" src="/api/impression/imprimantes/${i.id}/camera?t=${Date.now()}" onerror="this.remove();window.__IMPCAM&&window.__IMPCAM('${i.id}')">`;
    return `<div class="ec-carte${pause ? ' ec-pause' : ''}">
      <div class="ec-tete"><b>${esc(i.nom)}</b> <span class="badge ${etiq[0]}">${esc(etiq[1])}</span></div>
      ${ko ? `<p class="mute">${esc(e.erreur || e.liaison?.message || '')}</p>` : `
      <p>${esc(e.phrase || '')}${e.fichier ? ` · <b>${esc(e.fichier)}</b>` : ''}</p>
      ${occ && pct ? `<div class="ec-barre"><i style="width:${Math.max(0, Math.min(100, pct))}%"></i><span>${pct} %</span></div>` : ''}
      <div class="ec-chiffres">
        ${occ ? `${e.couches ? `<span>Couche <b>${e.couche ?? '–'}</b> / ${e.couches}</span>` : ''}${e.reste_s ? `<span>Reste <b>${hm(e.reste_s)}</b>${fin ? ` (fin ≈ ${fin})` : ''}</span>` : ''}${!pct && !e.couches && !e.reste_s ? '<span class="mute">avancement non transmis par l’imprimante</span>' : ''}` : ''}
        <span>Buse ${temp(e.buse_c, e.buse_cible_c)}</span><span>Plateau ${temp(e.plateau_c, e.plateau_cible_c)}</span>
        ${e.filament_detecte === false ? '<span class="badge bad">filament non détecté</span>' : ''}
      </div>
      ${(e.alertes || []).map(a => `<p class="badge warn">${esc(a.texte)}</p>`).join('')}
      ${e.erreur?.texte ? `<p class="badge bad">${esc(e.erreur.code)} : ${esc(e.erreur.texte)}</p>` : ''}
      ${pause ? bandeauPause(i.id, e) : ''}
      ${pause && !CHG[i.id]?.actuel ? `<div class="ec-bandeau">Pause prévue : pose la pastille NFC ou change le filament comme indiqué, puis reprends (ici ou sur l'écran de l'imprimante).</div>` : ''}
      ${cam}
      <div class="ec-actions">
        ${pause ? `<button class="primary" data-ec="reprendre" data-id="${i.id}">${CHG[i.id]?.actuel ? 'J’ai changé le fil, reprendre' : 'J’ai fini, reprendre'}</button>` : ''}
        ${occ && !pause ? `<button data-ec="pause" data-id="${i.id}">Pause</button>` : ''}
        ${occ ? `<button class="danger" data-ec="annuler" data-id="${i.id}">Annuler</button>` : ''}
      </div>`}
    </div>`;
  }).join('') + '</div>';
  z.querySelectorAll('[data-ec]').forEach(b => b.onclick = () => action(b.dataset.id, b.dataset.ec));
}
window.__IMPCAM = id => { CAM[id] = false; };

// pause de CHANGEMENT DE COULEUR (K2 SE, cycle manuel) : quelle couleur retirer / mettre, lu dans le fichier lance
const CHG = {};                                   // id -> {cle, actuel} (relu quand la couche change)
function bandeauPause(id, e) {
  const cle = id + '/' + (e.couche ?? '');
  if (!CHG[id] || CHG[id].cle !== cle) {
    CHG[id] = { cle, actuel: CHG[id]?.actuel || null };
    api(`/api/impression/imprimantes/${id}/changement_couleur${e.couche != null ? '?couche=' + e.couche : ''}`)
      .then(r => { const avant = JSON.stringify(CHG[id].actuel); CHG[id].actuel = r.actuel; if (JSON.stringify(r.actuel) !== avant) enCours(); }).catch(() => {});
  }
  const c = CHG[id].actuel; if (!c) return '';
  return `<div class="ec-bandeau ec-couleur"><b>🎨 Changement de couleur</b> (couche ${c.couche}, z ${c.z_mm.toFixed(2)} mm) : la machine a déchargé le fil, buse chaude.
    <ol><li>Retire le fil <b>${esc(c.de)}</b> (tire-le doucement vers l’arrière).</li>
    <li>Insère <b>${esc(c.vers)}</b> jusqu’à la buse.</li>
    <li>Clique « J’ai changé le fil, reprendre » : elle purge la nouvelle couleur loin de la pièce, essuie, et repart à la hauteur exacte.</li></ol></div>`;
}
