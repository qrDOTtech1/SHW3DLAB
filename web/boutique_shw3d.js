// BOUTIQUE SHW3D (shw3d.pro) dans l'onglet Atelier : connexion, rendus photo du configurateur, commandes a fabriquer.
// Une commande NFC « Préparer » -> projet Création 3D prêt à imprimer (pause NFC), attribuée et passée en fabrication.
// Routes : server/ext/boutique_shw3d.py. Aucune action ici ne lance une impression (bouton de l'utilisateur).
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const api = async (u, body) => {
  const r = await fetch(u, body !== undefined ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const toast = m => (window.ATELIER?.toast || alert)(m);
const ATELIERS = { steven: 'Atelier Steven', hugo: 'Atelier Hugo', nico: 'Partenaire Nico' };
const STATUTS = { recue: ['Reçue', 'warn'], en_fabrication: ['En fabrication', 'ok'], prete: ['Prête / expédiée', ''], annulee: ['Annulée', 'bad'] };
const eur = c => (c / 100).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' });
let zone = null, minuterie = null;

function racine() {
  if (zone && document.body.contains(zone)) return zone;
  const tab = document.querySelector('#tab-atelier'); if (!tab) return null;
  zone = document.createElement('div');
  zone.id = 'boutique-shw3d';
  zone.className = 'panel';
  zone.style.marginBottom = '12px';
  tab.insertBefore(zone, tab.firstChild);
  return zone;
}

function ligne(c, local) {
  const p = c.produit || {}, st = STATUTS[c.statut] || [c.statut, ''];
  const prop = c.atelier || c.proposition?.atelier || local;
  const sel = `<select data-at>${Object.entries(ATELIERS).map(([k, n]) => `<option value="${k}"${k === prop ? ' selected' : ''}>${n}</option>`).join('')}</select>`;
  const pourquoi = c.proposition?.raisons?.length ? ` title="${esc(c.proposition.raisons.join(' · '))}"` : '';
  const nfc = c.nfc ? `<span class="badge">NFC ${esc(c.nfc.reglages_3dlab?.objet === 'carte' ? 'carte' : 'porte-clé')} · ${esc(c.nfc.reglages_3dlab?.modele || '')}</span>` : '';
  const actions = [
    c.statut === 'recue' ? `<button class="primary" data-prep${pourquoi}>${c.nfc ? 'Préparer (projet 3D)' : 'Lancer la fabrication'}</button>` : '',
    c.atelier_projet ? `<button data-ouvrir="${esc(c.atelier_projet)}">Ouvrir le projet</button>` : '',
    c.statut === 'en_fabrication' ? '<button data-prete>Prête / expédiée…</button><button data-photo>Photo de fin…</button>' : '',
    ['recue', 'en_fabrication'].includes(c.statut) ? '<button data-annuler>Annuler</button>' : '',
  ].join('');
  return `<tr data-id="${esc(c.id)}">
    <td><b>#${esc(c.numero)}</b><br><span class="mute">${new Date(c.cree).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}</span></td>
    <td>${esc(c.client?.nom)}<br><span class="mute">${esc(c.livraison?.mode === 'ship' ? 'Expédition ' + (c.livraison?.code_postal || '') : 'Retrait')}</span></td>
    <td>${esc(p.quantite > 1 ? p.quantite + ' × ' : '')}${esc(p.nom)} ${nfc}${p.options?.length ? '<br><span class="mute">' + esc(p.options.join(', ')) + '</span>' : ''}
      ${p.personnalisation ? `<br><span class="mute" title="${esc(p.personnalisation)}">${esc(p.personnalisation.slice(0, 90))}${p.personnalisation.length > 90 ? '…' : ''}</span>` : ''}</td>
    <td>${eur(c.total_cents)}<br><span class="badge ${c.paye ? 'ok' : 'warn'}">${c.paye ? 'payée' : 'à la remise'}</span></td>
    <td><span class="badge ${st[1]}">${esc(st[0])}</span></td>
    <td>${sel}</td>
    <td class="row" style="gap:4px;flex-wrap:wrap">${actions}</td>
  </tr>`;
}

async function charger() {
  const z = racine(); if (!z) return;
  let e;
  try { e = await api('/api/boutique_shw3d/etat'); } catch (err) { z.innerHTML = `<p class="mute">Boutique SHW3D : ${esc(err.message)}</p>`; return; }
  const r = e.rendus || {};
  const rendus = !e.cle_definie ? '<span class="badge warn">clé à renseigner</span>'
    : !e.rendu_auto ? '<span class="badge">rendus en pause</span>'
    : r.erreur ? `<span class="badge bad" title="${esc(r.erreur)}">${esc(r.erreur.slice(0, 60))}</span>`
    : `<span class="badge ok">rendus actifs</span> <span class="mute">${r.rendus} faits${r.dernier ? ` · dernier ${esc(r.dernier.objet)}/${esc(r.dernier.modele)} en ${r.dernier.secondes} s à ${esc(r.dernier.quand)}` : ''}${r.echecs ? ` · ${r.echecs} échec(s)` : ''}</span>`;
  z.innerHTML = `<div class="row-head"><h2>Boutique SHW3D <span class="mute" style="font-weight:normal">— ${esc(e.url)}</span></h2>${rendus}</div>
    <details${e.cle_definie ? '' : ' open'}><summary><b>Connexion</b></summary>
      <div class="row" style="flex-wrap:wrap;gap:6px;margin:6px 0">
        <input data-url value="${esc(e.url)}" placeholder="https://shw3d.pro" style="min-width:240px">
        <input data-cle type="password" placeholder="${e.cle_definie ? 'clé enregistrée (laisser vide pour la garder)' : 'ATELIER_API_KEY (même valeur que sur Railway)'}" style="min-width:300px">
        <label><input type="checkbox" data-auto${e.rendu_auto ? ' checked' : ''}> calculer les rendus photo du site sur ce poste</label>
        <button data-save>Enregistrer</button>
      </div>
      <p class="mute">Les photos du configurateur et de chaque commande sont calculées par le moteur de rendu boutique de ce poste (Steven et Hugo peuvent tourner ensemble : la boutique répartit). Ce poste : <b>${esc(ATELIERS[e.atelier_local] || e.atelier_local)}</b>.</p>
    </details>
    <div data-cmds class="mute">${e.cle_definie ? 'Chargement des commandes…' : ''}</div>`;
  z.querySelector('[data-save]').onclick = async () => {
    const corps = { url: z.querySelector('[data-url]').value, rendu_auto: z.querySelector('[data-auto]').checked };
    const cle = z.querySelector('[data-cle]').value.trim(); if (cle) corps.cle = cle;
    try { await api('/api/boutique_shw3d/config', corps); toast('Boutique SHW3D : connexion enregistrée'); charger(); } catch (err) { toast(err.message); }
  };
  if (e.cle_definie) commandes();
}

async function commandes() {
  const z = zone?.querySelector('[data-cmds]'); if (!z) return;
  let d;
  try { d = await api('/api/boutique_shw3d/commandes'); } catch (err) { z.innerHTML = `<span class="bad">${esc(err.message)}</span>`; return; }
  if (!d.commandes.length) { z.innerHTML = 'Aucune commande à fabriquer.'; return; }
  z.classList.remove('mute');
  z.innerHTML = `<table class="tbl" style="width:100%"><thead><tr><th>Commande</th><th>Client</th><th>Produit</th><th>Total</th><th>Statut</th><th>Atelier</th><th></th></tr></thead>
    <tbody>${d.commandes.map(c => ligne(c, d.atelier_local)).join('')}</tbody></table>`;
  z.querySelectorAll('tr[data-id]').forEach(tr => {
    const id = tr.dataset.id, at = () => tr.querySelector('[data-at]').value;
    const agir = async (f, msg) => { try { const r = await f(); if (msg) toast(typeof msg === 'function' ? msg(r) : msg); commandes(); } catch (err) { toast(err.message); } };
    tr.querySelector('[data-at]').onchange = () => agir(() => api(`/api/boutique_shw3d/commandes/${id}/attribuer`, { atelier: at() }), 'Atelier attribué');
    const prep = tr.querySelector('[data-prep]');
    if (prep) prep.onclick = () => { prep.disabled = true; prep.textContent = 'Génération…';
      agir(() => api(`/api/boutique_shw3d/commandes/${id}/preparer`, { atelier: at() }),
        r => r.projet ? 'Projet Création 3D créé (pause NFC à l’impression) — commande en fabrication' : 'Commande en fabrication'); };
    tr.querySelector('[data-ouvrir]')?.addEventListener('click', ev => window.SHWOuvrirProjet?.(ev.target.dataset.ouvrir));
    tr.querySelector('[data-prete]')?.addEventListener('click', () => {
      const suivi = prompt('Numéro de suivi du colis (laisser vide pour un retrait) :', '') ?? null;
      if (suivi === null) return;
      agir(() => api(`/api/boutique_shw3d/commandes/${id}/statut`, { statut: 'prete', suivi }), 'Client prévenu : commande prête');
    });
    tr.querySelector('[data-annuler]')?.addEventListener('click', () => {
      if (confirm('Annuler cette commande ? Le client est prévenu par email (remboursement éventuel depuis le back-office du site).'))
        agir(() => api(`/api/boutique_shw3d/commandes/${id}/statut`, { statut: 'annulee' }), 'Commande annulée');
    });
    tr.querySelector('[data-photo]')?.addEventListener('click', () => {
      const f = document.createElement('input'); f.type = 'file'; f.accept = 'image/jpeg,image/png';
      f.onchange = () => { const fi = f.files[0]; if (!fi) return; if (fi.size > 2_000_000) return toast('Photo trop lourde (2 Mo max)');
        const lr = new FileReader(); lr.onload = () => agir(() => api(`/api/boutique_shw3d/commandes/${id}/photo`, { image: lr.result }), 'Photo envoyée au client'); lr.readAsDataURL(fi); };
      f.click();
    });
  });
}

function demarrer() {
  const bouton = document.querySelector('#tabs [data-tab="atelier"]');
  const actif = () => document.querySelector('#tab-atelier')?.classList.contains('on');
  bouton?.addEventListener('click', () => setTimeout(charger, 50));
  if (actif()) charger();
  clearInterval(minuterie);
  minuterie = setInterval(() => { if (actif() && !document.hidden) commandes(); }, 60_000);   // la liste seulement : la saisie en cours reste intacte
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', demarrer); else demarrer();
