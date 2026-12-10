// FILE PARTAGEE (les deux ateliers) + PLATEAU AUTOMATIQUE. Routes : server/ext/plateau_file.py
// La file montre ce qui est en attente / en cours / termine chez tout le monde, et la machine proposee pour chaque piece.
// « Prendre » pose un verrou ; « Lancer… » ouvre la fenetre Imprimer habituelle (preparer -> jeton -> confirmation).
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const api = async (u, body) => {
  const r = await fetch(u, body !== undefined ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const toast = m => (window.ATELIER?.toast || alert)(m);
const duree = s => { if (!s) return '?'; const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h} h ${String(m).padStart(2, '0')}` : `${m} min`; };
const racine = document.querySelector('#file-plateau');

// ------------------------------------------------------------------ file partagee
async function rendreFile() {
  if (!racine) return;
  let v;
  try { v = await api('/api/file/vue'); } catch (e) { racine.innerHTML = `<div class="panel"><h2>File partagée</h2><div class="imp-pb">${esc(e.message)}</div></div>`; return; }
  const nomMachine = id => v.machines.find(m => m.id === id)?.nom || id;
  const machines = v.machines.map(m => `<span class="imp-pas ${m.occupee ? 'jaune' : m.disponibilite === 'libre' ? 'vert' : 'gris'}"
      title="${esc(m.phrase)}">${esc(m.nom)} · ${esc(m.poste)}${m.ams ? ' · AMS ' + m.emplacements : ''}${m.occupee ? ' · occupée' : ''}${m.perimee ? ' · pas de nouvelles' : ''}</span>`).join(' ');
  const ligne = (p, actions) => `<div class="imp2-ret" data-id="${esc(p.id)}"><b>${esc(p.nom)}</b>
      <span class="mute">${p.quantite > 1 ? '×' + p.quantite + ' · ' : ''}${p.couleurs > 1 ? p.couleurs + ' couleurs · ' : ''}${duree(p.temps_s)} · de ${esc(p.poste)}</span> ${actions}</div>`;
  const attente = v.attente.map(p => {
    const pr = p.proposition;
    const ou = pr ? `→ <b>${esc(pr.nom)}</b> (${esc(pr.poste)}) : ${esc(pr.raison)}${pr.maintenant ? '' : ', libre dans ~' + duree(pr.attente_s)}` : '<span class="imp-pb">aucune machine compatible</span>';
    return ligne(p, `<div class="mute">${ou}</div><div class="row">
      ${p.prenable_ici ? `<button class="primary" data-a="prendre" data-m="${esc(pr.machine)}">Prendre sur ${esc(pr.nom)}</button>` : ''}
      ${p.poste === v.poste ? '<button data-a="annuler">Retirer</button>' : ''}</div>`);
  }).join('') || '<p class="mute">Rien en attente.</p>';
  const cours = v.en_cours.map(p => ligne(p, `<div class="mute">${esc(nomMachine(p.prise.machine))} chez ${esc(p.prise.poste)} · ${p.prise.etat === 'lancee' ? 'lancée' : 'prise, à lancer'}</div>
      ${p.a_moi ? `<div class="row"><button class="primary" data-a="lancer" data-m="${esc(p.prise.machine)}">Lancer…</button>
        <button data-a="terminee">Terminée</button><button data-a="rendre">Rendre à la file</button></div>` : ''}`)).join('') || '<p class="mute">Rien en cours.</p>';
  const fini = v.terminees.slice(0, 8).map(p => `<div class="mute">✔ ${esc(p.nom)} · ${esc(nomMachine(p.prise.machine))} (${esc(p.prise.poste)})</div>`).join('');
  racine.innerHTML = `<div class="panel imp-large"><h2>File partagée des deux ateliers <button id="fp-maj" style="float:right">Actualiser</button></h2>
    <p class="mute">Partagée par la synchro (~2 min entre postes). Chaque pièce reçoit la machine libre la mieux adaptée : AMS si multicolore,
      sinon la plus rapide, et elle doit tenir dans le volume. « Prendre » verrouille la tâche ; le lancement reste ton clic + confirmation.</p>
    <div>${machines || '<span class="mute">Aucune machine publiée.</span>'}</div>
    <div class="grid2"><div><h3>En attente (${v.attente.length})</h3>${attente}</div><div><h3>En cours (${v.en_cours.length})</h3>${cours}
      ${fini ? '<h3>Terminées</h3>' + fini : ''}</div></div></div>`;
  racine.querySelector('#fp-maj').onclick = rendreFile;
  racine.querySelectorAll('[data-a]').forEach(b => b.onclick = async () => {
    const id = b.closest('[data-id]').dataset.id, a = b.dataset.a;
    try {
      if (a === 'prendre') await api(`/api/file/${id}/prendre`, { machine: b.dataset.m });
      else if (a === 'lancer') {
        const p = v.en_cours.find(x => x.id === id);
        if (p.quantite > 1 && !p.plateau) { plateau({ objets: p.objets.map(o => ({ ...o, quantite: p.quantite })) }, p.nom, b.dataset.m, id); return; }
        window.__IMPRIMER?.imprimerPieces({ objets: p.objets, imprimante: b.dataset.m }, `Lancer « ${p.nom} »`);
        await api(`/api/file/${id}/lancee`, {});
      } else if (a === 'annuler' && !confirm('Retirer cette pièce de la file ? (elle reste dans l\'historique)')) return;
      else await api(`/api/file/${id}/${a}`, {});
      rendreFile();
    } catch (e) { toast(e.message); rendreFile(); }
  });
}

export async function mettreEnFile(demande, nom) {
  const q = +prompt(`Mettre « ${nom} » dans la file partagée. Combien d'exemplaires ?`, '1');
  if (!q) return;
  try { await api('/api/file/ajouter', { ...demande, nom, quantite: q }); toast('Ajouté à la file partagée'); rendreFile(); }
  catch (e) { toast(e.message); }
}

// ------------------------------------------------------------------ plateau automatique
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

export async function plateau(demande, nom, imprimante, pieceFile) {
  const z = fenetre(`Plateau automatique · ${nom || 'pièces'}`);
  let imps = [];
  try { imps = (await api('/api/impression/imprimantes')).imprimantes || []; } catch { /* modele seul */ }
  const q0 = demande.objets?.[0]?.quantite || demande.quantite || 15;
  z.innerHTML = `<div class="row">
      <label>Machine <select id="pl-m">${imps.map(i => `<option value="i:${esc(i.id)}" ${i.id === imprimante ? 'selected' : ''}>${esc(i.nom)} (${esc(i.modele_nom)})</option>`).join('')}
        <option value="m:creality_k2se">Modèle K2 SE</option><option value="m:bambu_a1">Modèle Bambu A1</option></select></label>
      <label>Exemplaires <input id="pl-q" type="number" min="1" max="400" value="${q0}" style="width:70px"></label>
      <label>Espacement <input id="pl-e" type="number" min="0" max="50" step="0.5" value="3" style="width:60px"> mm</label>
      <label>Bordure <input id="pl-b" type="number" min="0" max="50" step="0.5" value="5" style="width:60px"> mm</label>
      <label class="chk"><input id="pl-r" type="checkbox" checked> Rotations 90°</label>
      <label>Qualité <select id="pl-ql"><option value="brouillon">Brouillon</option><option value="standard" selected>Standard</option><option value="fine">Fine</option><option value="boutique">Boutique</option><option value="vitrine">Vitrine</option></select></label>
      <button class="primary" id="pl-go">Calculer</button></div><div id="pl-res" class="mute">…</div>`;
  const corps = () => {
    const m = z.querySelector('#pl-m').value, q = +z.querySelector('#pl-q').value || 1;
    const objets = (demande.objets || []).map(o => ({ ...o, quantite: q }));
    return { ...(demande.projet ? { projet: demande.projet, quantite: q } : { objets }), imprimante: m.startsWith('i:') ? m.slice(2) : null,
      modele: m.startsWith('m:') ? m.slice(2) : null, espacement: +z.querySelector('#pl-e').value, bordure: +z.querySelector('#pl-b').value,
      rotation: z.querySelector('#pl-r').checked, qualite: z.querySelector('#pl-ql').value };
  };
  const calc = async () => {
    const res = z.querySelector('#pl-res');
    res.textContent = 'Placement…';
    try {
      const r = await api('/api/plateau/calculer', corps());
      res.innerHTML = `<p><b>${r.total.pieces} pièce(s)</b> sur ${r.plateaux.length} plateau(x) de ${r.machine.plateau_mm.join(' × ')} mm ·
          ${duree(r.total.temps_s)} · ${r.total.cout_eur.toFixed(2)} € <span class="mute">(estimation avant tranchage)</span></p>
        ${r.plateaux.map(p => p.trop_grand ? `<div class="imp-pb">${p.non_places.length} pièce(s) trop grande(s) pour ce plateau</div>` : `
          <div class="imp2-ret"><b>Plateau ${p.numero}</b> · ${p.pieces} pièces · ${duree(p.temps_s)} · ${p.grammes} g · ${p.cout_eur.toFixed(2)} €
            (${p.cout_piece_eur.toFixed(2)} €/pièce) · densité ${Math.round(p.densite * 100)} % (rect. ${Math.round(p.densite_rect * 100)} %)
            ${p.problemes.length ? `<div class="imp-pb">${p.problemes.map(esc).join('<br>')}</div>` : ''}
            <div>${p.apercu_svg}</div>
            <div class="row"><button class="primary" data-imp="${p.numero}">Imprimer ce plateau…</button>
              <button data-file="${p.numero}">Mettre en file partagée</button></div></div>`).join('')}
        <button id="pl-x">Exporter les plateaux (3MF + STL)</button> <span id="pl-liens"></span>`;
      res.querySelectorAll('[data-imp]').forEach(b => b.onclick = () => {
        const p = r.plateaux.find(x => x.numero === +b.dataset.imp);
        window.__IMPRIMER?.imprimerPieces({ objets: p.objets, imprimante: r.machine.id }, `Plateau ${p.numero} · ${nom || ''}`);
        if (pieceFile) api(`/api/file/${pieceFile}/lancee`, {}).then(rendreFile).catch(() => {});
      });
      res.querySelectorAll('[data-file]').forEach(b => b.onclick = async () => {
        const p = r.plateaux.find(x => x.numero === +b.dataset.file);
        try { await api('/api/file/ajouter', { nom: `${nom || 'plateau'} · plateau ${p.numero} (${p.pieces})`, objets: p.objets, plateau: { pieces: p.pieces, machine: r.machine.modele } }); toast('Plateau ajouté à la file'); rendreFile(); }
        catch (e) { toast(e.message); }
      });
      res.querySelector('#pl-x').onclick = async () => {
        try {
          const x = await api('/api/plateau/exporter', corps());
          res.querySelector('#pl-liens').innerHTML = x.export.fichiers.map(f => `<a href="/api/plateau/fichier/${x.export.id}/${f}" download>${esc(f)}</a>`).join(' · ');
        } catch (e) { toast(e.message); }
      };
    } catch (e) { res.innerHTML = `<div class="imp-pb">${esc(e.message)}</div>`; }
  };
  z.querySelector('#pl-go').onclick = calc;
  calc();
}

window.__FILE = { plateau, mettreEnFile, rendre: rendreFile };
rendreFile();
setInterval(() => { if (document.querySelector('#tab-imprimante.on')) rendreFile(); }, 30000);
