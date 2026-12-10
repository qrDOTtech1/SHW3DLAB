// PRIX DES PIECES + BOBINES PAR LE POIDS + PHOTOS DE FIN (routes : server/ext/suivi_atelier.py)
// Utilise par la galerie de l'onglet Impression et par les plateaux prepares (Creation 3D -> onglet Impression, Plateaux prepares).
// Les chiffres viennent du moteur de l'onglet Rentabilite (atelier/rentabilite/piece.py) : rien n'est recalcule ici.
const api = async (u, body, method) => {
  const r = await fetch(u, body !== undefined ? { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method: method || 'GET' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const toast = m => (window.ATELIER?.toast || alert)(m);
const eur = v => v == null ? '?' : (Math.round(v * 100) / 100).toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €';
const CACHE = {};                           // "job/fichier" -> chiffrage

async function chiffrer(fichiers) {
  const manque = fichiers.filter(f => !CACHE[f.job + '/' + f.fichier]);
  for (let i = 0; i < manque.length; i += 60) {
    try { Object.assign(CACHE, await api('/api/piece/chiffrage', { fichiers: manque.slice(i, i + 60) })); } catch { /* carte sans prix */ }
  }
  return CACHE;
}

// petit bloc de prix pour une carte : cout reel / prix conseille / marge par heure machine + bouton boutique
function bloc(job, fichier) {
  const c = CACHE[job + '/' + fichier];
  const k = esc(job + '/' + fichier);
  if (!c) return `<div class="pp-bloc mute" data-pp="${k}">prix…</div>`;
  if (!c.disponible) return `<div class="pp-bloc mute" data-pp="${k}" title="${esc(c.message || '')}">prix indisponible</div>`;
  const u = c.cout, prix = c.prix_fixe || c.prix_conseille;
  const det = `Par pièce (${c.portee || 'fichier'}, ${c.pieces} pièce(s)) sur ${c.imprimante?.nom || '?'}\n`
    + `Matière ${eur(u.matiere)} · électricité ${eur(u.electricite)} · usure machine ${eur(u.usure)}\n`
    + `Taux d'échec moyen ${(u.taux_echec_pct || 0).toFixed(1)} % (${u.taux_echec_nature})\n`
    + `Coût décaissé ${eur(u.decaisse)} · coût complet ${eur(u.complet)}\n`
    + `Prix ${c.prix_fixe ? 'fixé' : 'conseillé'} ${eur(prix)} sur ${c.canal?.nom} (marge visée ${c.marge_cible_pct} %, plancher ${eur(c.prix_plancher)})\n`
    + (c.alertes || []).map(a => '⚠ ' + a.message).join('\n');
  return `<div class="pp-bloc" data-pp="${k}" title="${esc(det)}">
    <span>coût <b>${eur(u.decaisse)}</b></span><span>prix <b>${eur(prix)}</b></span>
    <span>${c.marge_h_machine != null ? `<b>${eur(c.marge_h_machine)}</b>/h machine` : 'marge/h ?'}</span>
    ${c.suivi ? `<span class="pp-suivi">${esc(c.suivi.statut === 'boutique' ? 'en boutique' : c.suivi.etape)}</span>` : ''}
    <button class="pp-btn" data-ppb="${k}" title="Préparer la fiche boutique (rendus, description, variantes couleur)">+ Boutique</button></div>`;
}

// fenetre "Ajouter a la boutique" : description, prix, variantes de couleur selon le stock (et l'AMS)
async function boutique(job, fichier, nom) {
  let v;
  try { v = await api(`/api/piece/variantes?job=${encodeURIComponent(job)}&fichier=${encodeURIComponent(fichier)}`); } catch (e) { return toast(e.message); }
  const c = CACHE[job + '/' + fichier] || {};
  const fond = document.createElement('div');
  fond.className = 'imp2-fond';
  fond.innerHTML = `<div class="imp2" style="width:min(720px,96vw)"><header><h2>Ajouter à la boutique</h2><button class="imp2-x">✕</button></header>
    <div class="imp2-corps">
      <p><b>${esc(nom || fichier)}</b> · coût ${eur(c.cout?.decaisse)} · prix conseillé ${eur(c.prix_conseille)}${c.marge_h_machine != null ? ` · ${eur(c.marge_h_machine)}/h machine` : ''}</p>
      <div style="display:flex;gap:10px;align-items:flex-start"><img src="/api/impression/vignette/${encodeURIComponent(job)}/${encodeURIComponent(fichier)}" style="width:120px;height:120px;object-fit:contain;background:#111;border-radius:6px">
      <label style="flex:1">Description<textarea id="pp-desc" rows="5" style="width:100%" placeholder="Ce que voit le client (matière, taille, usage)"></textarea></label></div>
      <label>Prix de vente (vide = prix conseillé arrondi) <input id="pp-prix" type="number" step="0.1" min="0" placeholder="${c.prix_conseille ? (Math.ceil(c.prix_conseille * 10) / 10).toFixed(2) : ''}"></label>
      <h3>Variantes de couleur (stock ${esc(v.matiere || '')})</h3>
      <div class="pp-vars">${(v.variantes || []).map(x => `<label class="pp-var${x.disponible ? '' : ' ko'}" title="${esc(x.nom)} : ${Math.round(x.restant_g)} g restants${x.pieces_faisables != null ? ', ' + x.pieces_faisables + ' pièce(s) faisable(s)' : ''}">
        <input type="checkbox" value="${esc(x.bobine)}" ${x.disponible ? 'checked' : 'disabled'}><i class="imp-pt" style="background:${esc(x.couleur || '#888')}"></i>
        ${esc(x.nom)} <span class="mute">${Math.round(x.restant_g)} g${x.chargee ? ' · chargée' : ''}</span></label>`).join('') || '<p class="mute">Aucune bobine de cette matière dans le stock.</p>'}</div>
      <p class="mute">La fiche est rangée dans la liste « prête pour la boutique » (onglet Rentabilité, export JSON/CSV). Ce qui manque encore à sa liste de contrôle y est noté.</p>
      <div class="imp2-pied"><button class="primary" id="pp-ok">Préparer la fiche</button></div></div></div>`;
  document.body.appendChild(fond);
  const fermer = () => fond.remove();
  fond.querySelector('.imp2-x').onclick = fermer;
  fond.onclick = e => { if (e.target === fond) fermer(); };
  fond.querySelector('#pp-ok').onclick = async () => {
    const vars = [...fond.querySelectorAll('.pp-vars input:checked')].map(i => i.value);
    const prix = parseFloat(fond.querySelector('#pp-prix').value);
    try {
      const r = await api('/api/piece/boutique', { job, fichier, description: fond.querySelector('#pp-desc').value, prix: prix > 0 ? prix : null, variantes: vars });
      delete CACHE[job + '/' + fichier];
      fermer();
      toast(`Fiche boutique prête : ${r.fiche.titre} à ${eur(r.fiche.prix)}` + (r.a_terminer.length ? ` (à finir : ${r.a_terminer.join(', ')})` : ''));
      document.dispatchEvent(new CustomEvent('pieces-prix-maj'));
    } catch (e) { toast(e.message); }
  };
}

// branche les boutons d'une zone (delegation)
function brancher(zone, noms) {
  zone.addEventListener('click', e => {
    const b = e.target.closest('[data-ppb]'); if (!b) return;
    e.stopPropagation();
    const [job, ...f] = b.dataset.ppb.split('/'), fichier = f.join('/');
    boutique(job, fichier, noms?.(job, fichier));
  }, true);
}

// ------------------------------------------------------------------ bobines (machine, emplacement AMS, poids)
async function panneauBobines(zone) {
  let r;
  try { r = await api('/api/bobines/suivi'); } catch (e) { zone.innerHTML = `<p class="mute">${esc(e.message)}</p>`; return; }
  const empl = i => { const n = i.ams ? 4 : 0; return ['externe', ...Array.from({ length: n }, (_, k) => String(k))]; };
  const lab = e => e === 'externe' ? 'porte-bobine' : `AMS ${+e + 1}`;
  zone.innerHTML = (r.rachat.length ? r.rachat.map(a => `<div class="imp-av">⚠ ${esc(a.message)}</div>`).join('') : '')
    + `<table class="imp-tab pp-bob">${r.bobines.map(b => `<tr><td><i class="imp-pt" style="background:${esc(b.couleur || '#888')}"></i> ${esc(b.nom)}</td>
      <td>${esc(b.matiere || '')}</td><td><b>${Math.round(b.restant_g)} g</b> <span class="mute">(${b.pct} %)</span>${b.a_racheter ? ' <span class="imp-pas gris">à racheter</span>' : ''}</td>
      <td><select data-bob="${esc(b.id)}"><option value="">non chargée</option>${r.imprimantes.flatMap(i => empl(i).map(e => `<option value="${esc(i.id)}|${e}" ${b.imprimante === i.id && b.emplacement === e ? 'selected' : ''}>${esc(i.nom)} · ${lab(e)}</option>`)).join('')}</select></td></tr>`).join('')}</table>
    <p class="mute">Indique où chaque bobine est chargée : les grammes sont décomptés à la fin de chaque impression lancée d'ici, et la vérification avant lancement dit si la pièce tient dans le reste. Pèse une bobine pour recaler son poids (onglet Rentabilité).</p>`;
  zone.querySelectorAll('[data-bob]').forEach(s => s.onchange = async () => {
    const [imprimante, emplacement] = s.value ? s.value.split('|') : [null, null];
    try { await api('/api/bobines/affecter', { bobine: s.dataset.bob, imprimante, emplacement }); panneauBobines(zone); }
    catch (e) { toast(e.message); }
  });
}

// ------------------------------------------------------------------ impressions suivies + photo de fin
async function panneauSuivi(zone) {
  let r;
  try { r = await api('/api/impression/suivi?n=12'); } catch { zone.textContent = 'Suivi indisponible.'; return; }
  const L = [...r.en_cours, ...r.fini];
  const etat = { en_cours: 'en cours', terminee: 'terminée', arretee: 'arrêtée', inconnue: 'fin non vue' };
  zone.innerHTML = L.length ? `<div class="pp-suivis">${L.map(f => `<div class="pp-sv">
    ${f.photo ? `<a href="/api/impression/suivi/${f.id}/photo" target="_blank"><img src="/api/impression/suivi/${f.id}/photo" alt="photo de fin"></a>` : `<div class="pp-sv-vide mute">${f.statut === 'en_cours' ? (f.progression != null ? f.progression + ' %' : '…') : (f.photo_erreur ? 'pas de photo' : '…')}</div>`}
    <div><b>${esc(f.fichier)}</b><br><span class="mute">${esc(f.imprimante_nom || '')} · ${etat[f.statut] || f.statut}</span>
    ${(f.deduction || []).map(d => `<br><span class="mute">−${d.g} g ${esc(d.nom)} (reste ${Math.round(d.restant_g)} g)</span>`).join('')}
    ${f.photo_erreur ? `<br><span class="mute" title="${esc(f.photo_erreur)}">caméra : ${esc(f.photo_erreur.slice(0, 60))}</span>` : ''}</div></div>`).join('')}</div>`
    : '<p class="mute">Aucune impression suivie : elles apparaissent ici après un lancement depuis l\'application.</p>';
}

window.__PIECE = { chiffrer, bloc, boutique, brancher, panneauBobines, panneauSuivi, cache: CACHE };
