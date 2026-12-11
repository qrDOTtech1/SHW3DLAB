// ONGLET ATELIER : une carte par atelier (Steven, Hugo, partenaire Nico) : region, machines + etat (lecture), adresse
// d'expedition, stock resume, travaux. Fenetre « Dossier d'envoi pour Nico » + suivi manuel. Routes : server/ext/ateliers.py
// Section « Bobines » = SEUL endroit de gestion du stock (atelier du poste) ; stock des autres ateliers en lecture seule ; Matières.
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
    : a.local ? '<div data-stock-local class="mute">Lecture du stock…</div>'
    : `${esc(st.texte)}${st.source === 'publie' ? ' <span class="mute">(publié par son poste, lecture seule)</span>' : ''}${listeLecture(st.bobines)}`;
  const trav = l => l.length ? l.map(x => `<li>${esc(x.nom)}${x.quantite ? ' ×' + x.quantite : ''} <span class="mute">${esc(ETATS[x.etat] || x.etat)}</span></li>`).join('') : '<li class="mute">rien</li>';
  return `<div class="panel at-carte" data-a="${a.id}"${a.local ? ' style="grid-column:1/-1"' : ''}>
    <div class="row-head"><h2>${esc(a.nom)}${a.local ? ' <span class="badge ok">ce poste</span>' : ''}</h2>
      <span class="badge">${esc(a.type === 'partenaire' ? 'partenaire' : 'interne')}</span></div>
    <p>${esc(a.responsable)} · ${esc(a.ville ? a.ville + ', ' : '')}${esc(a.region)}</p>
    <p class="mute">${esc(a.note || '')}</p>
    <h3>Capacités</h3><p>${a.capacites_noms.map(esc).join(' · ')}</p>
    <h3>Machines</h3><ul>${a.machines.length ? a.machines.map(m => `<li><b>${esc(m.nom)}</b>${m.ams ? ' + AMS lite' : ''}${m.capacite ? ' <span class="mute">' + esc(m.capacite) + '</span>' : ''} · <span class="mute">${esc(m.etat)}</span></li>`).join('') : '<li class="mute">aucune machine connue</li>'}</ul>
    <h3>Bobines</h3><div>${stock}</div>${a.local ? '<h3>Matières</h3><div data-matieres class="mute">…</div><details><summary><b>Historique de consommation</b></summary><table class="tbl" data-histo></table></details>' : ''}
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
      if (c.querySelector('[data-stock-local]')) stockLocal(c);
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

// ------------------------------------------------------------------ BOBINES : le seul endroit de gestion du stock
// (Impression et Rentabilité le lisent). Routes : /api/ateliers/stock*, /api/bobines/affecter, /api/rentabilite/pesee.
const barre = (pct, coul) => `<span class="at-barre" style="display:inline-block;width:90px;height:8px;border-radius:4px;background:#262c36;vertical-align:middle;overflow:hidden"><span style="display:block;height:100%;width:${Math.max(0, Math.min(100, pct))}%;background:${coul}"></span></span>`;
const coulPct = (p, c) => p < 15 ? 'var(--bad)' : p < 35 ? 'var(--warn)' : esc(c || '#888');
const empl = b => (b.emplacement === null || b.emplacement === undefined || b.emplacement === '') ? 'externe' : String(b.emplacement);   // chargee sans emplacement = porte-bobine
const lieu = (b, machines) => {
  if (!b.imprimante) return 'en réserve';
  const nom = (machines || []).find(m => m.id === b.imprimante)?.nom || b.imprimante, e = empl(b);
  return `sur ${nom} · ${e === 'externe' ? 'porte-bobine' : /^\d+$/.test(e) ? 'AMS ' + (+e + 1) : e}`;
};
const badgeLieu = (b, machines) => `<span class="badge ${b.imprimante ? 'ok' : ''}" style="white-space:nowrap">${esc(lieu(b, machines))}</span>`;
const marqueTxt = m => (!m || m === '?') ? '<span class="mute">marque inconnue</span>' : esc(m);

function listeLecture(bobs) {          // stock d'un autre atelier : lecture seule
  if (!bobs?.length) return '';
  return `<div style="overflow-x:auto"><table class="tbl at-stock"><tr><th></th><th>Matière</th><th>Marque</th><th>Restant</th><th>Prix/kg</th><th>Emplacement</th></tr>${bobs.map(b => {
    const p = 100 * (b.restant_g || 0) / (b.initial_g || 1000);
    return `<tr><td><i class="pastille" style="background:${esc((b.couleurs || []).length > 1 ? `linear-gradient(135deg, ${b.couleurs[0]} 50%, ${b.couleurs[1]} 50%)` : (b.couleur || '#888'))}"></i> ${esc(b.nom)}</td><td>${esc(b.matiere || '')}</td><td>${marqueTxt(b.marque)}</td>
      <td>${barre(p, coulPct(p, b.couleur))} ${Math.round(b.restant_g || 0)} g</td><td>${b.prix_kg != null ? esc(b.prix_kg) + ' €' : '–'}</td><td>${badgeLieu(b)}</td></tr>`;
  }).join('')}</table></div>`;
}

async function stockLocal(c) {
  const z = c.querySelector('[data-stock-local]'), zm = c.querySelector('[data-matieres]'), zh = c.querySelector('[data-histo]');
  let s; try { s = await api('/api/ateliers/stock'); } catch (e) { z.innerHTML = `<div class="imp-pb">${esc(e.message)}</div>`; return; }
  const places = [{ v: '', l: 'en réserve' }, ...s.machines.flatMap(m => [{ v: `${m.id}|externe`, l: `sur ${m.nom} · porte-bobine` },
    ...(m.ams ? [0, 1, 2, 3].map(k => ({ v: `${m.id}|${k}`, l: `sur ${m.nom} · AMS ${k + 1}` })) : [])])];
  // bobine chargee sur une machine hors liste (autre atelier, machine renommee) : son etat reste affiche tel quel
  for (const b of s.bobines) if (b.imprimante && !places.some(p => p.v === `${b.imprimante}|${empl(b)}`)) places.push({ v: `${b.imprimante}|${empl(b)}`, l: lieu(b, s.machines) });
  const mats = s.matieres.map(m => m.matiere);
  z.classList.remove('mute');
  z.innerHTML = `${s.alertes.map(a => `<div class="imp-av">⚠ ${esc(a.message)}</div>`).join('')}
    <p class="mute">${s.bobines.length} bobine(s) · ${(s.total_g / 1000).toFixed(2).replace('.', ',')} kg · valeur ${String(s.valeur.toFixed(2)).replace('.', ',')} €</p>
    ${s.bobines.length ? `<div class="at-stock">${s.bobines.map(b => `<div data-b="${esc(b.id)}" style="border:1px solid #2a313c;border-radius:10px;padding:8px 10px;margin:6px 0${b.vide ? ';opacity:.55' : ''}">
      <div style="display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center">
        <b style="min-width:160px"><i class="pastille" style="background:${esc((b.couleurs || []).length > 1 ? `linear-gradient(135deg, ${b.couleurs[0]} 50%, ${b.couleurs[1]} 50%)` : (b.couleur || '#888'))}"></i> ${esc(b.nom)}</b>
        <span>${esc(b.matiere || '')}</span>
        <span>${(!b.marque || b.marque === '?') ? `<span class="mute">marque inconnue</span> <input data-marque placeholder="corriger la marque" style="width:150px">` : `${esc(b.marque)} <button class="mini" data-marque-edit title="Corriger la marque">✎</button>`}</span>
        <span>${barre(b.pct, coulPct(b.pct, b.couleur))} <b>${Math.round(b.restant_g)} g</b> <span class="mute">/ ${Math.round(b.initial_g)} g</span>${b.vide ? ' <span class="mute">vide</span>' : b.presque_vide ? ' <span class="badge bad">presque vide</span>' : ''}</span>
        <span class="mute">${esc(b.prix_kg)} €/kg</span>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin-top:6px">
        ${badgeLieu(b, s.machines)}
        <label style="margin:0;display:flex;gap:6px;align-items:center;white-space:nowrap">Changer : <select data-place>${places.map(p => `<option value="${esc(p.v)}" ${p.v === (b.imprimante ? `${b.imprimante}|${empl(b)}` : '') ? 'selected' : ''}>${esc(p.l)}</option>`).join('')}</select></label>
        <span style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap"><button data-peser title="Pèse la bobine (filament seul) pour recaler son poids">Pesée</button>${b.vide ? '' : '<button data-vide>Vide</button>'}<button data-dup title="Nouvelle bobine pleine identique">J’ai racheté la même</button></span>
      </div></div>`).join('')}</div>` : '<p class="mute">Aucune bobine dans cet atelier.</p>'}
    <details><summary class="primary">+ Ajouter une bobine</summary><form data-ajout class="grid2" style="margin-top:6px">
      <label>Matière <input name="matiere" list="at-mats" value="PLA" required></label><datalist id="at-mats">${mats.map(m => `<option value="${esc(m)}">`).join('')}</datalist>
      <label>Couleur <input name="couleur" type="color" value="#888888"></label>
      <label>Nom de la couleur <input name="couleur_nom" placeholder="ex : noir"></label>
      <label>Marque <input name="marque" placeholder="ex : Bambu, Creality"></label>
      <label>Poids (g) <input name="poids_g" type="number" min="1" step="any" value="1000"></label>
      <label>Prix (€/kg) <input name="prix_kg" type="number" min="0" step="any" value="20"></label>
      <button class="primary">Ajouter au stock de cet atelier</button></form></details>`;
  const re = () => { stockLocal(c); window.ATELIER?.chargerEtat?.(); };
  z.querySelectorAll('[data-b]').forEach(r => {
    const id = r.dataset.b, b = s.bobines.find(x => x.id === id);
    r.querySelector('[data-place]').onchange = async e => {
      const [imprimante, emplacement] = e.target.value ? e.target.value.split('|') : [null, null];
      try { await api('/api/bobines/affecter', { bobine: id, imprimante, emplacement }); toast('Emplacement enregistré'); re(); } catch (er) { toast(er.message); re(); }
    };
    const corrigerMarque = async m => {
      try { await api(`/api/ateliers/stock/${encodeURIComponent(id)}/corriger`, { marque: m }); toast('Marque enregistrée'); re(); } catch (er) { toast(er.message); }
    };
    r.querySelector('[data-marque]')?.addEventListener('change', e => { if (e.target.value.trim()) corrigerMarque(e.target.value.trim()); });
    r.querySelector('[data-marque-edit]')?.addEventListener('click', () => { const m = prompt(`Marque de « ${b.nom} »`, b.marque || ''); if (m !== null) corrigerMarque(m.trim()); });
    r.querySelector('[data-peser]').onclick = async () => {
      const v = prompt(`Pesée de « ${b.nom} » : grammes de filament seul (moyeu vide déduit). L’appli compte ${Math.round(b.restant_g)} g.`, Math.round(b.restant_g));
      if (v === null) return; const g = parseFloat(String(v).replace(',', '.')); if (!(g >= 0)) return toast('Poids invalide');
      try { await api('/api/rentabilite/pesee', { bobine: id, grammes: g }); toast('Poids recalé'); re(); } catch (er) { toast(er.message); }
    };
    r.querySelector('[data-vide]')?.addEventListener('click', async () => {
      if (!confirm(`Marquer « ${b.nom} » comme vide (0 g, retirée de sa machine) ?`)) return;
      try { await api(`/api/ateliers/stock/${encodeURIComponent(id)}/vide`, {}); toast('Bobine marquée vide'); re(); } catch (er) { toast(er.message); }
    });
    r.querySelector('[data-dup]').onclick = async () => {
      try { await api(`/api/ateliers/stock/${encodeURIComponent(id)}/dupliquer`, {}); toast('Nouvelle bobine ajoutée (en réserve)'); re(); } catch (er) { toast(er.message); }
    };
  });
  z.querySelector('[data-ajout]').onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    try { await api('/api/ateliers/stock/ajouter', { ...f, poids_g: +f.poids_g || 1000, prix_kg: +f.prix_kg }); toast('Bobine ajoutée'); re(); } catch (er) { toast(er.message); }
  };
  // Matières : températures et réglages
  zm.classList.remove('mute');
  zm.innerHTML = `<table class="tbl"><tr><th>Matière</th><th>Buse (°C)</th><th>Plateau (°C)</th><th>Réglages</th><th>Bobines</th><th></th></tr>${s.matieres.map(m => `<tr data-m="${esc(m.matiere)}">
    <td><b>${esc(m.matiere)}</b></td><td><input data-buse type="number" min="150" max="320" value="${m.buse ?? ''}" style="width:70px"></td>
    <td><input data-plateau type="number" min="0" max="130" value="${m.plateau ?? ''}" style="width:70px"> <small class="mute" title="Origine de la valeur proposée">${esc(m.source || '')}</small></td><td><input data-note value="${esc(m.note || '')}" style="width:100%"></td>
    <td>${m.bobines}</td><td><button data-ok>Enregistrer</button></td></tr>`).join('')}</table>`;
  zm.querySelectorAll('[data-m]').forEach(r => r.querySelector('[data-ok]').onclick = async () => {
    try { await api('/api/ateliers/matieres', { matiere: r.dataset.m, buse: +r.querySelector('[data-buse]').value, plateau: +r.querySelector('[data-plateau]').value, note: r.querySelector('[data-note]').value }); toast('Matière enregistrée'); re(); }
    catch (er) { toast(er.message); }
  });
  try {
    const h = (await api('/api/etat')).historique.slice(-30).reverse();
    zh.innerHTML = '<tr><th>Date</th><th>Bobine</th><th>Grammes</th><th>Impression</th></tr>' + (h.length ? h.map(x => `<tr><td>${esc(x.t)}</td><td>${esc(x.bobine)}</td><td>${esc(x.g)} g</td><td>${esc(x.libelle)}</td></tr>`).join('') : '<tr><td colspan=4 class="mute">Rien encore.</td></tr>');
  } catch { }
}

document.querySelector('[data-tab="atelier"]')?.addEventListener('click', () => charger());
window.__ATELIERS = { charger, dossierNico };
