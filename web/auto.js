// MODE AUTO (onglet Atelier, en tete) : interrupteur, regles, decision par machine, bouton « Plateau vide », journal.
// Routes : server/ext/auto_atelier.py. Chaque poste n'agit que sur SES imprimantes ; les pieces voyagent par la file.
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const api = async (u, body) => {
  const r = await fetch(u, body !== undefined ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const toast = m => (window.ATELIER?.toast || alert)(m);
const heure = t => t ? new Date(t * 1000).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '–';

function zone() {
  let z = $('#auto-panneau');
  if (!z) {
    const tab = $('#tab-atelier');
    if (!tab) return null;
    z = document.createElement('div');
    z.id = 'auto-panneau';
    z.className = 'panel';
    z.style.cssText = 'margin:12px';
    tab.insertBefore(z, tab.firstChild);
  }
  return z;
}

async function rendre() {
  const z = zone(); if (!z) return;
  let e, imps = [];
  try { e = await api('/api/auto/etat'); imps = await api('/api/impression/imprimantes'); } catch (er) { z.innerHTML = `<p class="mute">Mode auto indisponible : ${esc(er.message)}</p>`; return; }
  const r = e.reglages, dec = e.decisions || {};
  z.innerHTML = `<h2>Mode auto <span class="badge ${r.actif ? 'ok' : ''}">${r.actif ? 'ACTIVÉ' : 'désactivé'}</span></h2>
    <p class="mute">Activé : les commandes boutique payées et les pièces de la file partagée attribuées à TES machines sont tranchées et lancées seules.
      Si l'imprimante de l'autre atelier est occupée, la pièce vient ici (et inversement). Conditions : imprimante libre, caméra allumée,
      dernière impression terminée et éjectée ou plateau confirmé vide, pas d'inactivité de plus de ${r.inactivite_max_h} h.</p>
    <div style="display:flex;flex-wrap:wrap;gap:14px;align-items:center">
      <label class="coche"><input type="checkbox" id="au-actif"${r.actif ? ' checked' : ''}> Mode auto sur ce poste</label>
      <label>Inactivité max <input type="number" id="au-h" min="0.5" max="168" step="0.5" value="${r.inactivite_max_h}" style="width:70px"> h</label>
      <label class="coche"><input type="checkbox" id="au-cam"${r.camera_obligatoire ? ' checked' : ''}> Caméra obligatoire</label>
      <label class="coche"><input type="checkbox" id="au-bq"${r.boutique ? ' checked' : ''}> Commandes boutique payées</label>
      <button id="au-tour">Faire un tour maintenant</button>
      <span class="mute">dernier tour : ${heure(e.dernier_tour)}</span>
    </div>
    <h3>Mes machines</h3>
    ${imps.length ? imps.map(i => { const d = dec[i.id]; return `<div class="imp-calib">
      <b>${esc(i.nom)}</b> ${d ? (d.lancer ? '<span class="badge ok">prête pour le lancement auto</span>' : '<span class="badge warn">bloquée</span>') : '<span class="mute">pas encore évaluée</span>'}
      ${d ? `<div class="mute">${(d.ok || []).map(x => '✓ ' + esc(x)).join(' · ')}</div>${(d.raisons || []).map(x => `<div class="imp-av">✖ ${esc(x)}</div>`).join('')}` : ''}
      <button data-pv="${esc(i.id)}" style="margin-top:6px">J'ai contrôlé : plateau vide et propre</button></div>`; }).join('') : '<p class="mute">Aucune imprimante sur ce poste.</p>'}
    <details${(e.actions || []).length ? ' open' : ''}><summary>Journal du mode auto (${(e.actions || []).length})</summary>
      ${(e.actions || []).map(a => `<div class="mute">${heure(a.t)} · ${esc(a.texte)}</div>`).join('') || '<p class="mute">Rien pour l’instant.</p>'}</details>`;
  const sauver = async () => {
    try {
      await api('/api/auto/reglages', { actif: $('#au-actif').checked, inactivite_max_h: +$('#au-h').value, camera_obligatoire: $('#au-cam').checked, boutique: $('#au-bq').checked });
      toast($('#au-actif').checked ? 'Mode auto activé' : 'Mode auto désactivé'); rendre();
    } catch (er) { toast(er.message); }
  };
  $('#au-actif').onchange = () => {
    if ($('#au-actif').checked && !confirm('Activer le mode auto ? Les impressions attribuées à tes machines partiront SANS confirmation quand toutes les conditions sont réunies.')) { $('#au-actif').checked = false; return; }
    sauver();
  };
  ['#au-h', '#au-cam', '#au-bq'].forEach(s => $(s).onchange = sauver);
  $('#au-tour').onclick = async () => { $('#au-tour').disabled = true; try { await api('/api/auto/cycle', {}); } catch (er) { toast(er.message); } rendre(); };
  z.querySelectorAll('[data-pv]').forEach(b => b.onclick = async () => {
    try { await api('/api/auto/plateau_vide', { imprimante: b.dataset.pv }); toast('Plateau confirmé vide'); rendre(); } catch (er) { toast(er.message); }
  });
}

document.querySelector('[data-tab="atelier"]')?.addEventListener('click', () => setTimeout(rendre, 50));
setInterval(() => { if (document.getElementById('tab-atelier')?.classList.contains('on')) rendre(); }, 30000);
window.__AUTO = { rendre };
