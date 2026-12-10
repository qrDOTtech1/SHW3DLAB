// ONGLET ATELIER : une carte par atelier (Steven, Hugo, partenaire Nico) : region, machines + etat (lecture), adresse
// d'expedition, stock resume, travaux. Fenetre « Dossier d'envoi pour Nico » + suivi manuel. Routes : server/ext/ateliers.py
// Aussi : stock des autres ateliers (lecture seule) sous les bobines de l'onglet Filaments.
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const api = async (u, body) => {
  const r = await fetch(u, body !== undefined ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const toast = m => (window.ATELIER?.toast || alert)(m);
const ETATS = { prepare: 'préparé', envoye: 'envoyé', recu: 'reçu', fait: 'fait' };
let V = null;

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

function carte(a) {
  const st = a.stock, t = a.travaux;
  const stock = st.illimite ? '<b>stock illimité</b> <span class="mute">(partenaire : jamais de refus faute de matière)</span>'
    : `${esc(st.texte)}${st.source === 'publie' ? ' <span class="mute">(publié par son poste, lecture seule)</span>' : ''}
      ${st.bobines.length ? `<div class="at-bobs">${st.bobines.map(b => `<span title="${esc(b.matiere)}"><i class="pastille" style="background:${esc(b.couleur || '#888')}"></i>${esc(b.nom)} · ${Math.round(b.restant_g || 0)} g</span>`).join(' ')}</div>` : ''}`;
  const trav = l => l.length ? l.map(x => `<li>${esc(x.nom)}${x.quantite ? ' ×' + x.quantite : ''} <span class="mute">${esc(ETATS[x.etat] || x.etat)}</span></li>`).join('') : '<li class="mute">rien</li>';
  return `<div class="panel at-carte" data-a="${a.id}">
    <div class="row-head"><h2>${esc(a.nom)}${a.local ? ' <span class="badge ok">ce poste</span>' : ''}</h2>
      <span class="badge">${esc(a.type === 'partenaire' ? 'partenaire' : 'interne')}</span></div>
    <p>${esc(a.responsable)} · ${esc(a.ville ? a.ville + ', ' : '')}${esc(a.region)}</p>
    <p class="mute">${esc(a.note || '')}</p>
    <h3>Capacités</h3><p>${a.capacites_noms.map(esc).join(' · ')}</p>
    <h3>Machines</h3><ul>${a.machines.length ? a.machines.map(m => `<li><b>${esc(m.nom)}</b>${m.ams ? ' + AMS lite' : ''}${m.capacite ? ' <span class="mute">' + esc(m.capacite) + '</span>' : ''} · <span class="mute">${esc(m.etat)}</span></li>`).join('') : '<li class="mute">aucune machine connue</li>'}</ul>
    <h3>Stock</h3><div>${stock}</div>
    <h3>Travaux</h3><div class="grid2"><div><b>En attente</b><ul>${trav(t.attente || [])}</ul></div><div><b>En cours</b><ul>${trav(t.en_cours || [])}</ul></div></div>
    <h3>Adresse d'expédition</h3>
    <textarea data-adr rows="3" placeholder="Nom, rue, code postal, ville (à remplir)" style="width:100%">${esc(a.adresse_expedition)}</textarea>
    <div class="row"><input data-ville placeholder="Ville" value="${esc(a.ville)}"><button data-save>Enregistrer</button>
      ${a.id === 'nico' ? '<button data-machines>Machines…</button><button class="primary" data-envoi>Dossier d’envoi pour Nico</button>' : ''}</div>
  </div>`;
}

async function charger() {
  const z = $('#ateliers'); if (!z) return;
  try {
    V = await api('/api/ateliers');
    const env = await api('/api/ateliers/nico/envois');
    z.innerHTML = `<div class="col"><p class="mute">Ce poste : <b>${esc((V.ateliers.find(a => a.local) || {}).nom)}</b>. Chaque atelier n’utilise que son stock ; les autres sont visibles en lecture.</p>
      <div class="at-grille" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px">${V.ateliers.map(carte).join('')}</div>
      <h2>Envois à Nico</h2>${envois(env.envois)}</div>`;
    z.querySelectorAll('.at-carte').forEach(c => {
      const id = c.dataset.a;
      c.querySelector('[data-save]').onclick = async () => {
        try { await api('/api/ateliers/' + id, { adresse_expedition: c.querySelector('[data-adr]').value, ville: c.querySelector('[data-ville]').value }); toast('Atelier enregistré'); charger(); }
        catch (e) { toast(e.message); }
      };
      c.querySelector('[data-envoi]')?.addEventListener('click', dossierNico);
      c.querySelector('[data-machines]')?.addEventListener('click', () => machinesNico(V.ateliers.find(a => a.id === 'nico'), V.capacites));
    });
    z.querySelectorAll('[data-etat]').forEach(b => b.onclick = async () => {
      try { await api(`/api/ateliers/nico/envois/${encodeURIComponent(b.dataset.ref)}/etat`, { etat: b.dataset.etat }); charger(); } catch (e) { toast(e.message); }
    });
    z.querySelectorAll('[data-ouvrir]').forEach(b => b.onclick = async () => {
      try { await api(`/api/ateliers/nico/envois/${encodeURIComponent(b.dataset.ouvrir)}/ouvrir`, {}); } catch (e) { toast(e.message); }
    });
  } catch (e) { z.innerHTML = `<div class="imp-pb">${esc(e.message)}</div>`; }
}

function envois(l) {
  if (!l.length) return '<p class="mute">Aucun dossier préparé.</p>';
  return `<table class="tbl"><tr><th>Référence</th><th>Contenu</th><th>État</th><th>Historique</th><th></th></tr>${l.map(e => `<tr>
    <td><b>${esc(e.reference)}</b><br><span class="mute">${esc(e.poste)}</span></td><td>${e.quantite} pièce(s) : ${esc((e.pieces || []).join(', '))}</td>
    <td>${esc(ETATS[e.etat] || e.etat)}</td>
    <td class="mute">${(e.historique || []).map(h => `${esc(ETATS[h.etat] || h.etat)} ${new Date(h.t * 1000).toLocaleString('fr-FR')}${h.par ? ' (' + esc(h.par) + ')' : ''}`).join('<br>')}</td>
    <td>${Object.entries(ETATS).filter(([k]) => k !== e.etat).map(([k, v]) => `<button data-etat="${k}" data-ref="${esc(e.reference)}">${v}</button>`).join(' ')}
      ${e.a_moi ? `<button data-ouvrir="${esc(e.reference)}">Ouvrir le dossier</button> <a class="btn" target="_blank" href="/api/ateliers/nico/envois/${encodeURIComponent(e.reference)}/etiquette">Étiquette</a>` : ''}</td></tr>`).join('')}</table>`;
}

async function machinesNico(a, caps) {
  const z = fenetre('Machines de l’atelier partenaire Nico');
  const l = (a.machines || []).map(m => ({ ...m }));
  const rendre = () => {
    z.innerHTML = `<p class="mute">Déclarées à la main : aucune connexion réseau vers Nico.</p>
      ${l.map((m, i) => `<div class="row" data-i="${i}"><input data-n value="${esc(m.nom)}"><select data-c>${Object.entries(caps).map(([k, v]) => `<option value="${k}" ${v === m.capacite || k === m.capacite ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>
        <input data-f value="${esc((m.formats || []).join(', '))}" placeholder="formats : svg, dxf, png, stl"><button data-x>Retirer</button></div>`).join('')}
      <div class="row"><button data-plus>+ Machine</button><button class="primary" data-ok>Enregistrer</button></div>`;
    const lire = () => z.querySelectorAll('[data-i]').forEach(r => { const m = l[+r.dataset.i]; m.nom = r.querySelector('[data-n]').value; m.capacite = r.querySelector('[data-c]').value; m.formats = r.querySelector('[data-f]').value.split(',').map(s => s.trim()).filter(Boolean); });
    z.querySelectorAll('[data-x]').forEach(b => b.onclick = () => { lire(); l.splice(+b.closest('[data-i]').dataset.i, 1); rendre(); });
    z.querySelector('[data-plus]').onclick = () => { lire(); l.push({ nom: 'Machine', capacite: 'impression_3d_pro', formats: [] }); rendre(); };
    z.querySelector('[data-ok]').onclick = async () => {
      lire();
      try { await api('/api/ateliers/nico', { machines_manuelles: l }); z.closest('.imp2-fond').remove(); toast('Machines enregistrées'); charger(); } catch (e) { toast(e.message); }
    };
  };
  rendre();
}

async function dossierNico() {
  const z = fenetre('Dossier d’envoi pour Nico');
  z.innerHTML = '<p class="mute">Lecture des pièces générées…</p>';
  try {
    const s = await api('/api/ateliers/nico/sources');
    const opts = s.machines.map(m => `<option value="${esc(m.capacite)}">${esc(m.nom)}</option>`).join('');
    z.innerHTML = `<p class="mute">Choisis les pièces et leurs quantités. Le dossier (fichiers au bon format, README, étiquette A6) et son .zip sont créés dans sortie/envoi_nico. Rien n’est envoyé à Nico.</p>
      <input id="at-f" placeholder="Filtrer…" style="width:100%">
      <div id="at-src" style="max-height:300px;overflow:auto">${s.sources.length ? s.sources.map((x, i) => `<div class="row at-src" data-i="${i}" data-t="${esc((x.nom + ' ' + (x.projet || '')).toLowerCase())}">
        <label style="flex:1"><input type="checkbox" data-c> <b>${esc(x.nom)}</b> <span class="mute">${esc(x.type)}${x.projet ? ' · ' + esc(x.projet) : ''}</span></label>
        <input data-q type="number" min="1" value="1" style="width:60px"><select data-m>${opts}</select>
        <input data-mat placeholder="matière" style="width:90px"><input data-coul placeholder="couleurs" style="width:90px"><input data-fin placeholder="finitions" style="width:110px"></div>`).join('') : '<p class="imp-pb">Aucune pièce générée trouvée (projets Création 3D, plateaux).</p>'}</div>
      <div class="grid2"><label>Référence <input id="at-ref" placeholder="auto"></label><label>Délai <input id="at-del" placeholder="ex : sous 10 jours"></label>
        <label>Contact <input id="at-con" placeholder="téléphone ou mail"></label><label>Remarques <input id="at-not"></label></div>
      <div class="imp2-pied"><span class="mute" id="at-msg"></span><button class="primary" id="at-go">Générer le dossier</button></div><div id="at-res"></div>`;
    z.querySelector('#at-f').oninput = e => z.querySelectorAll('.at-src').forEach(r => { r.hidden = !r.dataset.t.includes(e.target.value.toLowerCase()); });
    z.querySelector('#at-go').onclick = async () => {
      const lignes = [...z.querySelectorAll('.at-src')].filter(r => r.querySelector('[data-c]').checked).map(r => {
        const x = s.sources[+r.dataset.i];
        return { source: x.id, nom: x.nom, quantite: +r.querySelector('[data-q]').value || 1, machine: r.querySelector('[data-m]').value,
          matiere: r.querySelector('[data-mat]').value, couleurs: r.querySelector('[data-coul]').value, finitions: r.querySelector('[data-fin]').value };
      });
      if (!lignes.length) return toast('Choisis au moins une pièce');
      z.querySelector('#at-msg').textContent = 'Génération…';
      try {
        const r = await api('/api/ateliers/nico/dossier', { lignes, reference: z.querySelector('#at-ref').value || null, delai: z.querySelector('#at-del').value,
          contact: z.querySelector('#at-con').value, notes: z.querySelector('#at-not').value });
        z.querySelector('#at-msg').textContent = '';
        z.querySelector('#at-res').innerHTML = `<div class="imp-recap ok"><h3>Dossier ${esc(r.reference)} prêt</h3><p>${r.quantite} pièce(s) · ${esc(r.dossier)}<br>${esc(r.zip)}</p>
          ${r.pieces.flatMap(p => p.notes.map(n => `<div class="imp-av">⚠ ${esc(p.nom)} : ${esc(n)}</div>`)).join('')}
          <button id="at-ouv">Ouvrir le dossier</button> <a class="btn" target="_blank" href="/api/ateliers/nico/envois/${encodeURIComponent(r.reference)}/etiquette">Étiquette A6</a></div>`;
        z.querySelector('#at-ouv').onclick = () => api(`/api/ateliers/nico/envois/${encodeURIComponent(r.reference)}/ouvrir`, {}).catch(e => toast(e.message));
        charger();
      } catch (e) { z.querySelector('#at-msg').textContent = ''; toast(e.message); }
    };
  } catch (e) { z.innerHTML = `<div class="imp-pb">${esc(e.message)}</div>`; }
}

// Filaments : stock des autres ateliers, en lecture seule
async function autresStocks() {
  const z = $('#stock-autres'); if (!z) return;
  try {
    const v = V || await api('/api/ateliers');
    const autres = v.ateliers.filter(a => !a.local);
    z.innerHTML = `<h2>Stock des autres ateliers <span class="mute">(lecture seule)</span></h2>${autres.map(a => `<p><b>${esc(a.nom)}</b> : ${a.stock.illimite ? 'stock illimité'
      : esc(a.stock.texte) + (a.stock.bobines.length ? ' · ' + a.stock.bobines.map(b => `<i class="pastille" style="background:${esc(b.couleur || '#888')}"></i>${esc(b.nom)} ${Math.round(b.restant_g || 0)} g`).join(' · ') : '')}</p>`).join('')}`;
  } catch { z.innerHTML = ''; }
}

document.querySelector('[data-tab="atelier"]')?.addEventListener('click', () => charger());
document.querySelector('[data-tab="filaments"]')?.addEventListener('click', () => { V = null; autresStocks(); });
window.__ATELIERS = { charger, dossierNico };
