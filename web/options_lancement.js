// OPTIONS DE LANCEMENT communes aux DEUX ecrans (fenetre clic droit « Imprimer… » et onglet Impression) :
// calibration (decision + raison), ejection (eligibilite), changement de couleur, options machine (plateau, timelapse,
// calibrage du debit, compensation des vibrations, inspection de couche). Tout vient de la reponse de
// /api/impression/preparer (atelier/impression/service.py) ; un changement relance preparer() avec les nouvelles options.
// Aussi : carteQualiteFichier() = qualite + reglages d'un fichier deja tranche (+ « Retrancher en <qualite> »).
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const MACHINE = [['timelapse', 'Timelapse (vidéo de l’impression)'], ['calibrage_debit', 'Calibrage du débit'],
  ['compensation_vibrations', 'Compensation des vibrations'], ['inspection_couche', 'Inspection de la 1re couche']];

// parties : { calibration, ejection, couleur, machine } (vrai par defaut)
export function htmlOptions(r, parties = {}) {
  const p = { calibration: true, ejection: true, couleur: true, machine: true, ...parties };
  const cal = r.calibration, ej = r.ejection, cc = r.changement_couleur, o = r.options || {};
  let h = '';
  if (p.couleur && (cc?.nombre || cc?.correspondance?.length > 1)) h += `<div class="imp-calib"><b>🎨 Changement de couleur : ${cc.mode === 'auto' ? 'AUTOMATIQUE (AMS)' : 'MANUEL guidé'}</b>
    <div class="mute">${esc(cc.raison || '')}</div>${(cc.correspondance || []).map(x => `<div>${esc(x)}</div>`).join('')}
    ${(cc.lignes || []).map(x => `<div>• ${esc(x)}</div>`).join('')}</div>`;
  if (p.calibration && cal && cal.option) h += `<div class="imp-calib"><label class="coche"><input type="checkbox" data-ol="calib"${cal.calibrer ? ' checked' : ''}> Calibrer le plateau avant l’impression (${cal.option === 'auto_test' ? 'auto-test K2' : 'nivellement A1'})</label>
    <div class="mute">${cal.calibrer ? 'Décision : calibrer' : 'Décision : pas besoin'} · ${esc(cal.raison || '')}${cal.compte != null ? ` · ${cal.compte} calibration(s) au journal${cal.derniere ? `, dernière ${esc(cal.derniere)}` : ''}` : ''}</div></div>`;
  if (p.ejection && ej) h += `<div class="imp-calib"><label class="coche"${ej.eligible ? '' : ' style="opacity:.5"'}><input type="checkbox" data-ol="eject"${ej.active ? ' checked' : ''}${ej.eligible || ej.active ? '' : ' disabled'}> Éjecter la pièce à la fin (série)</label>
    <div class="mute">${ej.eligible ? 'Éligible' : 'Non éligible'} · ${esc(ej.raison || '')}${ej.eligible ? ` · ${esc(ej.consigne || '')}` : ''}</div>
    ${ej.eligible ? `<div class="mute">⚠ ${esc(ej.avertissement || '')}</div>` : ''}</div>`;
  if (p.machine && r.pilote === 'bambu') {
    const pl = r.plateaux || {};
    h += `<div class="imp-calib"><b>Options machine</b>
      ${Object.keys(pl).length ? `<div><label>Plateau <select data-ol="plateau_type">${Object.entries(pl).map(([k, v]) => `<option value="${esc(k)}" ${k === o.plateau_type ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label></div>` : ''}
      ${MACHINE.map(([k, v]) => k in o ? `<label class="coche"><input type="checkbox" data-ol="${k}"${o[k] ? ' checked' : ''}> ${esc(v)}</label>` : '').join('')}
      ${(r.correspondance || []).length ? `<div class="mute">AMS : ${(r.correspondance || []).map(x => esc(typeof x === 'string' ? x : (x.texte || x.phrase || JSON.stringify(x)))).join(' · ')}</div>` : ''}</div>`;
  } else if (p.machine && r.pilote === 'creality_k2') {
    h += `<div class="imp-calib"><b>Options machine</b><div class="mute">K2 SE : auto-test ${o.auto_test ? 'activé' : 'désactivé'} (case de calibration ci-dessus)</div></div>`;
  }
  return h;
}

// branche les controles rendus par htmlOptions dans z : relancer(nouvellesOptions)
export function brancherOptions(z, r, opts, relancer) {
  const cal = r.calibration;
  z.querySelectorAll('[data-ol]').forEach(el => {
    el.onchange = () => {
      const k = el.dataset.ol, v = el.type === 'checkbox' ? el.checked : el.value;
      if (k === 'calib') relancer({ ...opts, [cal.option]: v });
      else if (k === 'eject') relancer({ ...opts, ejection: v });
      else relancer({ ...opts, [k]: v });
    };
  });
}

// qualite + reglages d'un fichier tranche ; s'il vient de pieces connues : « Retrancher en <qualite> »
// (ouvre la fenetre clic droit avec les 5 qualites et leurs temps / grammes / cout du vrai tranchage)
export async function carteQualiteFichier(z, job, fichier, nom) {
  z.innerHTML = '<p class="mute">Qualité du fichier…</p>';
  let s;
  try {
    const r = await fetch(`/api/imprimer/source?job=${encodeURIComponent(job)}&fichier=${encodeURIComponent(fichier)}`);
    s = await r.json(); if (!r.ok) throw new Error(s.detail || r.statusText);
  } catch (e) { z.innerHTML = `<div class="mute">Qualité inconnue : ${esc(e.message)}</div>`; return; }
  const g = s.reglages || {};
  const regl = Object.keys(g).length ? `${g.couche_mm} mm · ${g.parois} parois · ${g.dessus}/${g.dessous} couches pleines${g.dessus_mm ? ` (dessus ${g.dessus_mm} mm)` : ''} · remplissage ${g.remplissage_pct} % ${esc(g.motif || '')} · supports ${esc(g.supports || '')}${g.lissage ? ' · lissage' : ''}${g.premiere_couche_lente ? ' · 1re couche lente' : ''}` : 'réglages non enregistrés (fichier ancien ou importé)';
  const Q = [['brouillon', 'Brouillon'], ['standard', 'Standard'], ['fine', 'Fine'], ['boutique', 'Boutique'], ['vitrine', 'Vitrine']];
  z.innerHTML = `<div class="imp-calib"><b>Qualité : ${esc(s.qualite_nom || s.qualite || 'inconnue')}</b>${s.trancheur ? ` <span class="mute">(${esc(s.trancheur)})</span>` : ''}
    <div class="mute">${regl}${s.pauses ? ` · ${s.pauses} pause(s)` : ''}</div>
    ${s.retranchable ? `<div class="row">${Q.map(([k, v]) => `<button data-rq="${k}" ${k === s.qualite ? 'disabled title="qualité actuelle"' : ''}>Retrancher en ${v}</button>`).join(' ')}</div>
      <div class="mute">Ouvre la fenêtre « Imprimer… » : temps, grammes et coût de chaque qualité, puis tranchage et lancement.</div>`
      : '<div class="mute">Pièces d’origine inconnues pour ce fichier : qualité en lecture seule (retranche depuis Création 3D ou Projets).</div>'}</div>`;
  z.querySelectorAll('[data-rq]').forEach(b => b.onclick = () => window.__IMPRIMER?.imprimerPieces({ ...s.demande }, `Retrancher « ${nom || fichier} »`, b.dataset.rq, s.imprimante));
}
