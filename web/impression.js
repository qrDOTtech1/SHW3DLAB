// ONGLET IMPRESSION : mes imprimantes (K2 SE, Bambu A1 + AMS lite...), fichiers prets, lancement en DEUX temps
// (preparer -> recapitulatif + jeton -> confirmation explicite). Aucune communication tant que la connexion
// d'une imprimante n'est pas activee par l'utilisateur. Routes : server/ext/impression.py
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
const S = { modeles: {}, imprimantes: [], fichiers: [], etats: {}, choix: null };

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
    <div class="panel"><h2>Mes imprimantes</h2><div id="imp-liste"></div>
      <details class="imp-ajout"><summary>+ Ajouter une imprimante</summary><div id="imp-form"></div></details></div>
    <div class="panel"><h2>Imprimer un fichier prêt</h2>
      <p class="mute">Fichiers déjà tranchés (onglet Imprimer). Le lancement demande toujours une confirmation.</p>
      <div id="imp-fichiers"></div><div id="imp-recap"></div></div>
    <div class="panel imp-large"><h2>Journal des envois</h2><div id="imp-journal" class="mute">…</div></div>
  </div>`;
  formulaire(); liste(); fichiers(); journal();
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
      </div>${inc}<div id="imp-edit-${i.id}"></div></div>`;
  }).join('');
  z.querySelectorAll('[data-a]').forEach(b => b.onclick = () => action(b.closest('[data-id]').dataset.id, b.dataset.a));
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
  liste();
}

function fichiers() {
  const z = $('#imp-fichiers');
  if (!S.fichiers.length) { z.innerHTML = '<p class="mute">Aucun fichier tranché. Prépare un plateau dans l\'onglet Imprimer.</p>'; return; }
  const actives = S.imprimantes.filter(i => i.connexion_active);
  z.innerHTML = `<div class="imp-form">
    <label>Fichier<select id="imp-f">${S.fichiers.map((f, k) => `<option value="${k}">${esc(f.fichier)} · ${(f.taille / 1e6).toFixed(1)} Mo · ${new Date(f.date * 1000).toLocaleString('fr-FR')}</option>`).join('')}</select></label>
    <label>Imprimante<select id="imp-i">${actives.length ? actives.map(i => `<option value="${i.id}">${esc(i.nom)}</option>`).join('') : '<option value="">aucune connexion active</option>'}</select></label>
    <button class="primary" id="imp-prep" ${actives.length ? '' : 'disabled'}>Vérifier avant lancement</button></div>
    <p class="mute">Bambu A1 : un fichier <code>.gcode.3mf</code> tranché pour l'A1 (Bambu Studio / OrcaSlicer). K2 SE : un <code>.gcode</code>.</p>`;
  $('#imp-prep').onclick = preparer;
}

async function preparer() {
  const f = S.fichiers[+$('#imp-f').value], iid = $('#imp-i').value, z = $('#imp-recap');
  z.innerHTML = '<p class="mute">Vérification (contrôle du fichier + état de l\'imprimante)…</p>';
  try {
    const r = await api('/api/impression/preparer', { imprimante: iid, job: f.job, fichier: f.fichier, options: {} });
    const c = r.controle || {};
    z.innerHTML = `<div class="imp-recap ${r.ok ? 'ok' : 'ko'}">
      <h3>${r.ok ? 'Prêt à lancer' : 'Lancement impossible'}</h3>
      <p><b>${esc(r.imprimante?.nom)}</b> · ${esc(r.fichier?.nom)}${c.duree_h ? ` · ${c.duree_h} h` : ''}${c.grammes ? ` · ${c.grammes} g` : ''}</p>
      ${(r.problemes || []).map(p => `<div class="imp-pb">✖ ${esc(p)}</div>`).join('')}
      ${(r.avertissements || []).map(p => `<div class="imp-av">⚠ ${esc(p)}</div>`).join('')}
      ${r.ok ? `<label class="coche"><input type="checkbox" id="imp-vide"> J'ai vérifié : plateau vide et propre, bon filament chargé</label>
        <button class="primary" id="imp-go" disabled>Lancer l'impression</button>
        <span class="mute">confirmation valable ${r.expire_dans_s} s</span>` : ''}
      ${r.repli?.bambu_connect ? `<p class="mute">Si l'A1 refuse (mode développeur coupé) : <a href="${esc(r.repli.bambu_connect)}">ouvrir dans Bambu Connect</a> (non essayé).</p>` : ''}</div>`;
    if (r.ok) {
      $('#imp-vide').onchange = e => { $('#imp-go').disabled = !e.target.checked; };
      $('#imp-go').onclick = async () => {
        if (!confirm(`Lancer « ${r.fichier.nom} » sur ${r.imprimante.nom} ?`)) return;
        try { const l = await api('/api/impression/lancer', { jeton: r.jeton, plateau_vide: true }); z.innerHTML = `<div class="imp-recap ok"><h3>Envoyé</h3><p>${esc(l.message || 'Impression lancée.')}</p></div>`; tester(iid); journal(); }
        catch (e) { toast(e.message); preparer(); }
      };
    }
  } catch (e) { z.innerHTML = `<div class="imp-recap ko">${esc(e.message)}</div>`; }
}

async function journal() {
  try {
    const j = await api('/api/impression/journal?n=30'), L = Array.isArray(j) ? j : (j.lignes || j.entrees || []);
    $('#imp-journal').innerHTML = L.length ? '<table class="imp-tab">' + L.slice().reverse().map(e => `<tr><td>${esc(new Date((e.t || e.date || 0) * 1000).toLocaleString('fr-FR'))}</td><td>${esc(e.imprimante_nom || e.imprimante || '')}</td><td>${esc(e.evenement || e.type || '')}</td><td>${esc(e.fichier || e.motif || '')}</td></tr>`).join('') + '</table>' : 'Aucun envoi pour l\'instant.';
  } catch { $('#imp-journal').textContent = 'Journal indisponible.'; }
}

async function charger() {
  [S.modeles, S.imprimantes, S.fichiers] = await Promise.all([api('/api/impression/modeles'), api('/api/impression/imprimantes'), api('/api/impression/fichiers')]);
  if (!$('#imp-liste')) rendre(); else { liste(); fichiers(); }
}
// chargement quand on ouvre l'onglet (rien n'est contacte : seules les imprimantes ACTIVEES sont interrogees, a la demande)
document.querySelector('[data-tab="imprimante"]')?.addEventListener('click', () => charger().catch(e => toast(e.message)));
setInterval(() => { if (document.getElementById('tab-imprimante')?.classList.contains('on')) S.imprimantes.filter(i => i.connexion_active && S.etats[i.id]?.disponibilite === 'occupee').forEach(i => tester(i.id)); }, 10000);
