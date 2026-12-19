// BOUTIQUE SHW3D (shw3d.pro) dans Création 3D, à côté des générateurs : ce qu'il faut imprimer pour la boutique.
//  - Commandes clients : photo, produit, personnalisation, statut ; préparer / ouvrir le fichier d'impression, en fabrication, prête.
//  - Tournée postale du JJ/MM/AAAA (une par lot) : cartes offertes, une par commerce ; « Préparer le plateau » génère
//    toutes les cartes du lot, rangées en plateaux K2 SE (un projet Création 3D par plateau) à vérifier à l'écran.
//  - Connexion : relier ce poste (autorisation dans l'admin de la boutique), rendus photo du configurateur.
// Routes : server/ext/boutique_shw3d.py. Aucune action ici ne lance une impression : le plateau s'imprime depuis
// Création 3D avec le bouton habituel, après confirmation.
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
const LOTS = { preparation: ['En préparation', 'warn'], imprime: ['Imprimée', 'ok'], distribue: ['Distribuée', ''], relance: ['Relance', ''], clos: ['Close', ''] };
const eur = c => (c / 100).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' });
const jour = iso => iso ? new Date(iso).toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' }) : '';
const B = { etat: null, cmds: null, lots: null, vue: 'commandes', ouvert: false };
let minuterie = null;

// ------------------------------------------------------------------ panneau (par-dessus le plan de Création 3D)
function panneau() {
  let p = document.querySelector('#c3d-boutique');
  if (p) return p;
  const stage = document.querySelector('#tab-c3d .c3d-stage'); if (!stage) return null;
  p = document.createElement('div');
  p.id = 'c3d-boutique';
  p.hidden = true;
  stage.appendChild(p);
  return p;
}

function ouvrir(vue) {
  const p = panneau(); if (!p) return;
  if (vue) B.vue = vue;
  B.ouvert = true; p.hidden = false;
  dessiner();
  charger();
}
function fermer() { const p = panneau(); if (p) p.hidden = true; B.ouvert = false; }

function onglets() {
  const lots = B.lots || [];
  const n = (B.cmds || []).filter(c => c.statut === 'recue').length;
  const tabs = [['commandes', `Commandes clients${n ? ` <span class="badge warn">${n}</span>` : ''}`]]
    .concat(lots.map(l => [`lot:${l.id}`, `Tournée postale du ${jour(l.cree)} <span class="badge ${LOTS[l.statut]?.[1] || ''}">${(l.cartes || []).length}</span>`]))
    .concat([['connexion', 'Connexion']]);
  return `<div class="bq-onglets">${tabs.map(([k, t]) => `<button data-vue="${esc(k)}" class="${B.vue === k ? 'on' : ''}">${t}</button>`).join('')}
    <span style="flex:1"></span><button data-fermer title="Revenir au plan 3D">&#10005; Fermer</button></div>`;
}

function dessiner() {
  const p = panneau(); if (!p || p.hidden) return;
  let corps;
  if (!B.etat) corps = '<p class="mute">Chargement…</p>';
  else if (!B.etat.cle_definie && B.vue !== 'connexion') corps = '<p>Ce poste n’est pas encore relié à la boutique : onglet <b>Connexion</b>, puis <b>Connecter ce poste</b>.</p>';
  else if (B.vue === 'commandes') corps = vueCommandes();
  else if (B.vue === 'connexion') corps = vueConnexion();
  else corps = vueLot((B.lots || []).find(l => 'lot:' + l.id === B.vue));
  p.innerHTML = `<div class="bq-tete"><h2>Boutique SHW3D <span class="mute" style="font-weight:normal">— à imprimer</span></h2></div>${onglets()}<div class="bq-corps">${corps}</div>`;
  p.querySelectorAll('[data-vue]').forEach(b => b.onclick = () => { B.vue = b.dataset.vue; dessiner(); });
  p.querySelector('[data-fermer]').onclick = fermer;
  brancher(p);
  majBoutons();
}

function majBoutons() {
  const n = (B.cmds || []).filter(c => c.statut === 'recue').length;
  const l = (B.lots || []).filter(x => x.statut === 'preparation').length;
  const c = document.querySelector('[data-boutique="commandes"] b'); if (c) c.textContent = n ? ` (${n})` : '';
  const t = document.querySelector('[data-boutique="postal"] b'); if (t) t.textContent = l ? ` (${l})` : '';
}

// ------------------------------------------------------------------ commandes clients
function photo(c) {
  const h = c.nfc?.rendu;
  if (h?.statut === 'done' && B.etat?.url) return `<img class="bq-photo" loading="lazy" src="${esc(B.etat.url)}/api/nfc/render/${esc(h.hash)}/trois_quarts" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'bq-photo vide',textContent:'photo indisponible'}))">`;
  return `<div class="bq-photo vide">${h ? 'photo en calcul' : 'sans photo'}</div>`;
}

function ligneCommande(c, local) {
  const p = c.produit || {}, st = STATUTS[c.statut] || [c.statut, ''];
  const prop = c.atelier_impose || c.atelier || c.proposition?.atelier || local;
  const ams = c.ams_requis && local !== c.atelier_impose;     // couleurs « détails séparés » : AMS de Hugo seulement
  const sel = `<select data-at>${Object.entries(ATELIERS).map(([k, n]) => `<option value="${k}"${k === prop ? ' selected' : ''}>${n}</option>`).join('')}</select>`;
  const pourquoi = c.proposition?.raisons?.length ? ` title="${esc(c.proposition.raisons.join(' · '))}"` : '';
  const r = c.nfc?.reglages_3dlab;
  const nfc = r ? `<span class="badge">${esc({ carte: 'Carte', porte_cle: 'Porte-clé', support: 'Support', presentoir: 'Présentoir', souvenir: 'Carte souvenir' }[r.objet] || r.objet)} · ${esc(r.modele || '')}</span>` : '';
  const perso = [r?.nom, r?.ligne2, r?.ligne3].filter(Boolean).join(' · ') || p.personnalisation || '';
  const actions = [
    ams ? '<span class="badge" title="Couleurs « détails séparés » : 2 corps imprimés ensemble, il faut un AMS">Réservée à l’atelier de Hugo (AMS)</span>' : '',
    !ams && !c.atelier_projet && ['recue', 'en_fabrication'].includes(c.statut) ? `<button class="primary" data-prep${pourquoi}>${c.nfc ? 'Générer le fichier d’impression' : 'Lancer la fabrication'}</button>` : '',
    c.atelier_projet ? `<button class="primary" data-ouvrir="${esc(c.atelier_projet)}" title="Ouvre le plateau dans Création 3D : vérifie-le, puis imprime avec le bouton habituel">Ouvrir le fichier d’impression</button>` : '',
    c.statut === 'recue' ? '<button data-fab>En fabrication</button>' : '',
    c.statut === 'en_fabrication' ? '<button data-prete>Prête…</button><button data-photo>Photo de fin…</button>' : '',
    ['recue', 'en_fabrication'].includes(c.statut) ? '<button data-annuler>Annuler</button>' : '',
  ].join('');
  return `<tr data-id="${esc(c.id)}">
    <td>${photo(c)}</td>
    <td><b>#${esc(c.numero)}</b><br><span class="mute">${new Date(c.cree).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}</span><br>${esc(c.client?.nom)}<br><span class="mute">${esc(c.livraison?.mode === 'ship' ? 'Expédition ' + (c.livraison?.code_postal || '') : 'Retrait')}</span></td>
    <td><b>${esc(p.quantite > 1 ? p.quantite + ' × ' : '')}${esc(p.nom)}</b> ${nfc}${p.options?.length ? '<br><span class="mute">' + esc(p.options.join(', ')) + '</span>' : ''}
      ${perso ? `<br><span title="${esc(perso)}">${esc(perso.slice(0, 120))}${perso.length > 120 ? '…' : ''}</span>` : ''}
      <br><span class="mute">${eur(c.total_cents)} · ${c.paye ? 'payée' : 'à la remise'}</span></td>
    <td><span class="badge ${st[1]}">${esc(st[0])}</span><br>${sel}</td>
    <td><div class="bq-actions">${actions}</div></td>
  </tr>`;
}

function vueCommandes() {
  if (B.cmds === null) return '<p class="mute">Chargement des commandes…</p>';
  if (B.cmdsErreur) return `<p class="bad">${esc(B.cmdsErreur)}</p>`;
  if (!B.cmds.length) return '<p class="mute">Aucune commande à fabriquer.</p>';
  return `<table class="tbl bq-table"><thead><tr><th>Photo</th><th>Commande</th><th>Produit et personnalisation</th><th>Statut</th><th></th></tr></thead>
    <tbody>${B.cmds.map(c => ligneCommande(c, B.local)).join('')}</tbody></table>`;
}

// ------------------------------------------------------------------ tournée postale
// K2 SE sans CFS ni AMS : chaque pause est manuelle (poser la puce, changer de bobine), dans l'ordre des hauteurs.
function pausesHtml(ps) {
  if (!ps) return '<p class="bad">Pauses inconnues : prépare le plateau à nouveau.</p>';
  if (!ps.length) return '<p class="mute">Aucune pause : une seule couleur, sans puce.</p>';
  return `<ol class="bq-pauses">${ps.map(p => `<li><b>z = ${p.z_mm.toFixed(2).replace('.', ',')} mm</b> · ${p.type === 'couleur'
    ? '<span class="badge warn">changement de bobine manuel</span>' : '<span class="badge ok">pose</span>'} ${esc(p.quoi)}<br><span class="mute">${esc(p.message)}</span></li>`).join('')}</ol>`;
}
function vueLot(l) {
  if (!l) return '<p class="mute">Tournée introuvable.</p>';
  const st = LOTS[l.statut] || [l.statut, ''];
  const cartes = l.cartes || [];
  const nbPl = Math.ceil(cartes.length / (l.par_plateau || 6));
  const plateaux = (l.plateaux || []).map(p => `<div class="bq-plateau"><b>Plateau ${p.numero}/${l.plateaux.length}</b> <span class="mute">${p.cartes.length} cartes : ${esc(p.cartes.join(', '))}</span>
      <button class="primary" data-plateau="${esc(p.projet)}">Voir le plateau</button></div>${pausesHtml(p.pauses)}`).join('');
  return `<div class="bq-lot-tete">
      <div><h3 style="margin:0">${esc(l.nom)}</h3><span class="mute">créée le ${jour(l.cree)} · ${esc(l.responsable)} · ${cartes.length} cartes offertes</span>
        <span class="badge ${st[1]}">${esc(st[0])}</span>${l.imprime_le ? ` <span class="mute">imprimée le ${jour(l.imprime_le)}</span>` : ''}</div>
      <div class="bq-actions">
        <button class="primary" data-preparer="${esc(l.id)}" title="Génère les ${cartes.length} cartes (nom du commerce, modèle de son métier, QR en fenêtre vers son lien court), rangées en ${nbPl} plateau(x) K2 SE de ${l.par_plateau} cartes au plus">${l.plateaux?.length ? 'Préparer le plateau à nouveau' : 'Préparer le plateau'} (${nbPl} plateau${nbPl > 1 ? 'x' : ''})</button>
        ${l.statut === 'preparation' ? `<button data-imprime="${esc(l.id)}" title="Passe la tournée à « Imprimée » sur shw3d.pro (aucune commande envoyée à l'imprimante)">Marquer imprimée</button>` : ''}
      </div></div>
    ${(l.a_corriger || []).length ? `<div class="bq-defauts"><b class="bad">${l.a_corriger.length} carte(s) écartée(s) du plateau : défaut trouvé au contrôle</b><ul>${l.a_corriger.map(c => `<li><b>${esc(c.entreprise)}</b> (${esc(c.code)}) : ${esc(c.defauts.join(' · '))}</li>`).join('')}</ul></div>` : ''}
    ${plateaux ? `<div class="bq-plateaux">${plateaux}<p class="mute">Ouvre chaque plateau dans Création 3D, vérifie-le à l'écran, puis imprime avec ton bouton habituel (confirmation demandée). Ta K2 SE n'a ni CFS ni AMS : chaque pause ci-dessus est manuelle, dans cet ordre, aucune couleur ne change toute seule. La puce NFC de chaque carte reçoit le même lien court.</p></div>` : ''}
    <table class="tbl bq-table"><thead><tr><th>#</th><th>Entreprise</th><th>Métier</th><th>Ville</th><th>Modèle</th><th>Code de la carte</th><th>Code secret</th><th>Lien court</th></tr></thead>
    <tbody>${cartes.map(c => `<tr><td>${esc(c.ordre ?? '')}</td><td><b>${esc(c.entreprise)}</b></td><td>${esc(c.metier)}</td><td>${esc(c.ville)}</td>
      <td>${esc(c.modele_nom || c.modele)}</td><td class="mono">${esc(c.code)}</td><td class="mono">${esc(c.code_secret ?? '—')}</td>
      <td><a href="${esc(c.lien)}" target="_blank" rel="noopener">${esc(c.lien.replace(/^https?:\/\//, ''))}</a></td></tr>`).join('')}</tbody></table>`;
}

// ------------------------------------------------------------------ connexion
function vueConnexion() {
  const e = B.etat, r = e.rendus || {};
  const rendus = !e.cle_definie ? '<span class="badge warn">poste non relié</span>'
    : !e.rendu_auto ? '<span class="badge">rendus en pause</span>'
    : r.erreur ? `<span class="badge bad" title="${esc(r.erreur)}">${esc(r.erreur.slice(0, 60))}</span>`
    : `<span class="badge ok">rendus actifs</span> <span class="mute">${r.rendus} faits${r.dernier ? ` · dernier ${esc(r.dernier.objet)}/${esc(r.dernier.modele)} en ${r.dernier.secondes} s à ${esc(r.dernier.quand)}` : ''}${r.echecs ? ` · ${r.echecs} échec(s)` : ''}</span>`;
  const l = e.liaison || {};
  const relier = e.cle_definie ? '<button data-deconnecter>Déconnecter ce poste</button>'
    : l.code ? `<p>Dans l’admin de la boutique, vérifiez que le code est bien <b style="font-size:1.5em;letter-spacing:.1em">${esc(l.code)}</b>, puis cliquez sur <b>Autoriser</b>. <a href="${esc(l.url)}" target="_blank" rel="noopener">Ouvrir l’admin</a></p>`
    : `<button data-connecter>Connecter ce poste</button>${l.erreur ? ` <span class="badge bad">${esc(l.erreur)}</span>` : ''}`;
  return `<p>${rendus}</p><div style="margin:8px 0">${relier}</div>
    <div class="row" style="flex-wrap:wrap;gap:6px;margin:6px 0">
      <input data-url value="${esc(e.url)}" placeholder="https://shw3d.pro" style="min-width:240px">
      <label><input type="checkbox" data-auto${e.rendu_auto ? ' checked' : ''}> calculer les rendus photo du site sur ce poste</label>
      <button data-save>Enregistrer</button>
    </div>
    <p class="mute">Les photos du configurateur et de chaque commande sont calculées par le moteur de rendu boutique de ce poste (Steven et Hugo peuvent tourner ensemble : la boutique répartit). Ce poste : <b>${esc(ATELIERS[e.atelier_local] || e.atelier_local)}</b>.</p>`;
}

// Tant que l'accord n'est pas donné dans l'admin, on regarde toutes les 3 secondes.
function suivreLiaison() {
  clearInterval(suivreLiaison.t);
  suivreLiaison.t = setInterval(async () => {
    const e = await api('/api/boutique_shw3d/etat').catch(() => null); if (!e) return;
    if (e.cle_definie || !e.liaison?.code) { clearInterval(suivreLiaison.t); if (e.cle_definie) toast('Poste relié à la boutique'); await charger(); }
  }, 3000);
}

// ------------------------------------------------------------------ actions
function brancher(p) {
  const agir = async (f, msg) => { try { const r = await f(); if (msg) toast(typeof msg === 'function' ? msg(r) : msg); await charger(); } catch (err) { toast(err.message); } };
  const relier = p.querySelector('[data-connecter]');
  if (relier) relier.onclick = async () => {
    const page = window.open('', '_blank');            // ouverte au clic : sinon le navigateur la bloque
    relier.disabled = true;
    try { const r = await api('/api/boutique_shw3d/connecter', {}); if (page) page.location = r.url; suivreLiaison(); }
    catch (err) { page?.close(); toast(err.message); }
    await charger();
  };
  const couper = p.querySelector('[data-deconnecter]');
  if (couper) couper.onclick = () => confirm('Déconnecter ce poste de la boutique ?') && agir(() => api('/api/boutique_shw3d/deconnecter', {}), 'Poste déconnecté');
  const save = p.querySelector('[data-save]');
  if (save) save.onclick = async () => {
    const corps = { url: p.querySelector('[data-url]').value, rendu_auto: p.querySelector('[data-auto]').checked };
    agir(() => api('/api/boutique_shw3d/config', corps), 'Boutique SHW3D : connexion enregistrée');
  };
  p.querySelectorAll('tr[data-id]').forEach(tr => {
    const id = tr.dataset.id, at = () => tr.querySelector('[data-at]').value;
    tr.querySelector('[data-at]').onchange = () => agir(() => api(`/api/boutique_shw3d/commandes/${id}/attribuer`, { atelier: at() }), 'Atelier attribué');
    const prep = tr.querySelector('[data-prep]');
    if (prep) prep.onclick = () => { prep.disabled = true; prep.textContent = 'Génération…';
      agir(() => api(`/api/boutique_shw3d/commandes/${id}/preparer`, { atelier: at() }),
        r => r.projet ? 'Fichier d’impression prêt (projet Création 3D, pause NFC) : commande en fabrication' : 'Commande en fabrication'); };
    tr.querySelector('[data-ouvrir]')?.addEventListener('click', ev => voirProjet(ev.currentTarget.dataset.ouvrir));
    tr.querySelector('[data-fab]')?.addEventListener('click', () => agir(() => api(`/api/boutique_shw3d/commandes/${id}/statut`, { statut: 'en_fabrication' }), 'Commande en fabrication'));
    tr.querySelector('[data-prete]')?.addEventListener('click', () => {
      const suivi = prompt('Numéro de suivi du colis (laisser vide pour un retrait) :', '');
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
  p.querySelectorAll('[data-preparer]').forEach(b => b.onclick = () => {
    const l = (B.lots || []).find(x => x.id === b.dataset.preparer);
    b.disabled = true; b.textContent = `Génération des ${l?.cartes?.length || ''} cartes… (environ 30 s par carte : chaque carte est contrôlée)`;
    agir(() => api(`/api/boutique_shw3d/postal/${b.dataset.preparer}/plateau`, {}),
      r => `${r.plateaux.length} plateau(x) prêt(s)${r.a_corriger?.length ? `, ${r.a_corriger.length} carte(s) écartée(s) pour défaut` : ''} : ouvre-les pour les vérifier avant d'imprimer`);
  });
  p.querySelectorAll('[data-imprime]').forEach(b => b.onclick = () => {
    if (confirm('Marquer cette tournée « Imprimée » sur shw3d.pro ? (Rien n’est envoyé à l’imprimante.)'))
      agir(() => api(`/api/boutique_shw3d/postal/${b.dataset.imprime}/imprime`, {}), 'Tournée marquée imprimée');
  });
  p.querySelectorAll('[data-plateau]').forEach(b => b.onclick = () => voirProjet(b.dataset.plateau));
}

async function voirProjet(id) {
  fermer();
  try { await window.SHWOuvrirProjet?.(id); } catch (err) { toast(err.message); }
}

// ------------------------------------------------------------------ chargement
async function charger() {
  try { B.etat = await api('/api/boutique_shw3d/etat'); } catch (err) { B.etat = null; const p = panneau(); if (p && !p.hidden) p.innerHTML = `<p class="bad">Boutique SHW3D : ${esc(err.message)}</p><button data-fermer>Fermer</button>`; p?.querySelector('[data-fermer]')?.addEventListener('click', fermer); return; }
  if (!B.etat.cle_definie) { B.cmds = []; B.lots = []; dessiner(); return; }
  const [c, l] = await Promise.allSettled([api('/api/boutique_shw3d/commandes'), api('/api/boutique_shw3d/postal')]);
  if (c.status === 'fulfilled') { B.cmds = c.value.commandes; B.local = c.value.atelier_local; B.cmdsErreur = null; } else { B.cmds = []; B.cmdsErreur = c.reason.message; }
  B.lots = l.status === 'fulfilled' ? l.value.lots : [];
  if (B.vue === 'postal') B.vue = B.lots.length ? 'lot:' + B.lots[0].id : 'commandes';
  dessiner();
  majBoutons();
}

function demarrer() {
  document.querySelectorAll('[data-boutique]').forEach(b => b.addEventListener('click', () => ouvrir(b.dataset.boutique)));
  const actif = () => document.querySelector('#tab-c3d')?.classList.contains('on');
  document.querySelector('#tabs [data-tab="c3d"]')?.addEventListener('click', () => setTimeout(() => { if (!B.ouvert) charger(); }, 50));
  if (actif()) charger();
  clearInterval(minuterie);   // liste rafraîchie seulement si le panneau est fermé (la saisie en cours reste intacte)
  minuterie = setInterval(() => { if (actif() && !document.hidden && !B.ouvert) charger(); }, 60_000);
}
window.SHWBoutique = { ouvrir, fermer };
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', demarrer); else demarrer();
