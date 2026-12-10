// ENTRETIEN DES MACHINES (ajout a l'onglet Impression, rien n'est deplace) : un encart « Entretien » ajoute en bas de la
// grille, un petit badge sur la fiche d'une machine quand un entretien est du, des tutos « façon » présentateur auto
// britannique. Routes : server/ext/entretien.py. Rien n'est jamais envoye a une imprimante.
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const toast = m => window.ATELIER?.toast?.(m);
const api = async (u, method) => {
  const r = await fetch(u, { method: method || 'GET' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.statusText);
  return d;
};
const E = { carnet: null, etat: null, charge: 0 };
const UNITE = { heures: 'h', impressions: 'impressions', jours: 'jours' };
const intervalle = iv => Object.entries(iv).map(([k, v]) => `${v} ${UNITE[k] || k}`).join(' ou ');
const STATUT = { du: ['rouge', 'à faire'], bientot: ['jaune', 'bientôt'], ok: ['vert', 'ok'] };

async function charger(annoncer) {
  try {
    if (!E.carnet) E.carnet = await api('/api/entretien/carnet');
    E.etat = await api('/api/entretien/etat');
  } catch (e) { return; }
  dessiner();
  if (annoncer) {
    const dues = E.etat.machines.reduce((n, m) => n + m.dues, 0);
    if (dues) toast(`🔧 ${dues} entretien(s) en retard. Ta machine te regarde avec des yeux tristes.`);
  }
}

function badges() {
  if (!E.etat) return;
  for (const m of E.etat.machines) {
    const tete = document.querySelector(`#impression .imp-carte[data-id="${window.CSS.escape(m.imprimante)}"] .imp-tete`);
    if (!tete) continue;
    let b = tete.querySelector('.ent-badge');
    if (!m.dues) { b?.remove(); continue; }
    if (!b) { b = document.createElement('span'); b.className = 'ent-badge'; tete.appendChild(b); b.onclick = () => $('#ent-panneau')?.scrollIntoView({ behavior: 'smooth' }); }
    const t = `🔧 ${m.dues}`;
    if (b.textContent !== t) { b.textContent = t; b.title = `${m.dues} entretien(s) dû(s) : voir l’encart Entretien`; }
  }
}

function dessiner() {
  const grille = document.querySelector('#impression .imp-grille');
  if (!grille || !E.etat) return;
  let p = $('#ent-panneau');
  if (!p) { p = document.createElement('div'); p.id = 'ent-panneau'; p.className = 'panel imp-large'; grille.appendChild(p); }
  const ms = E.etat.machines;
  p.innerHTML = `<h2>Entretien</h2>${!ms.length ? '<p class="mute">Aucune imprimante enregistrée.</p>' : ms.map(m => `
    <details class="ent-machine"${m.dues ? ' open' : ''}><summary><b>${esc(m.nom)}</b>
      <span class="mute">· ${m.compteurs.heures} h · ${m.compteurs.impressions} impression(s) · ~${m.compteurs.metres} m de filament</span>
      ${m.dues ? `<span class="imp-pas rouge">${m.dues} à faire</span>` : '<span class="imp-pas vert">à jour</span>'}</summary>
      <div class="ent-liste">${m.taches.map(t => {
        const [c, lib] = STATUT[t.statut] || STATUT.ok;
        const rep = t.reporte_jusqu ? ` · reporté au ${new Date(t.reporte_jusqu * 1000).toLocaleDateString('fr-FR')}` : '';
        return `<div class="ent-tache" data-i="${esc(m.imprimante)}" data-t="${esc(t.id)}">
          <div class="ent-barre"><i class="${c}" style="width:${Math.min(100, Math.round(t.ratio * 100))}%"></i></div>
          <div class="ent-txt"><a href="#" data-a="tuto">${esc(t.titre)}</a> <span class="imp-pas ${c}">${lib}</span>
            <span class="mute">tous les ${esc(intervalle(t.intervalle))} · depuis : ${t.depuis.heures} h, ${t.depuis.impressions} impr., ${t.depuis.jours} j${rep}</span></div>
          <div class="ent-act"><button data-a="tuto">Tuto</button><button data-a="fait">Fait</button>${t.statut !== 'ok' ? '<button data-a="plus_tard">Plus tard</button>' : ''}</div></div>`;
      }).join('')}</div></details>`).join('')}
    <p class="mute ent-note">Compteurs lus dans le journal et le suivi des impressions (mètres estimés depuis les grammes, fil 1,75 mm). Tutos « façon » présentateur auto britannique : textes originaux, la notice du fabricant a toujours raison.</p>`;
  p.querySelectorAll('[data-a]').forEach(b => b.onclick = ev => { ev.preventDefault(); const d = b.closest('[data-t]'); action(d.dataset.i, d.dataset.t, b.dataset.a); });
  badges();
}

async function action(iid, tache, a) {
  if (a === 'tuto') return tuto(tache, iid);
  try {
    await api(`/api/entretien/${encodeURIComponent(iid)}/${encodeURIComponent(tache)}/${a}`, 'POST');
    toast(a === 'fait' ? 'Entretien noté. Compteur remis à zéro. Magnifique.' : `Rappel repoussé de ${E.carnet?.plus_tard_jours || 3} jours. Lâche, mais légal.`);
    $('#ent-modale')?.remove();
    await charger(false);
  } catch (e) { toast(e.message); }
}

function tuto(id, iid) {
  const t = (E.carnet?.taches || []).find(x => x.id === id); if (!t) return;
  $('#ent-modale')?.remove();
  const f = document.createElement('div'); f.id = 'ent-modale'; f.className = 'ent-fond';
  f.innerHTML = `<div class="ent-fiche" role="dialog" aria-label="${esc(t.titre)}">
    <button class="ent-x" title="Fermer">×</button>
    <h2>🔧 ${esc(t.titre)}</h2>
    <p class="mute">Tous les ${esc(intervalle(t.intervalle))} · ~${t.duree_min} min${t.chaud ? ' · ⚠ pièces chaudes' : ''}</p>
    <p class="ent-intro">${esc(t.intro)}</p>
    <h3>Matériel</h3><ul>${t.materiel.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
    <h3>Étapes</h3><ol>${t.etapes.map(x => `<li>${esc(x)}</li>`).join('')}</ol>
    <p class="ent-intro"><b>${esc(t.conclusion)}</b></p>
    <p class="mute">Sources : ${t.sources.map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.titre)}</a>`).join(' · ')}</p>
    <p class="mute">${esc(E.carnet?.avertissement || '')}</p>
    ${iid ? `<div class="row"><button class="primary" data-a="fait">Fait</button><button data-a="plus_tard">Plus tard</button></div>` : ''}</div>`;
  document.body.appendChild(f);
  f.onclick = ev => { if (ev.target === f || ev.target.classList.contains('ent-x')) f.remove(); };
  f.querySelectorAll('[data-a]').forEach(b => b.onclick = () => action(iid, id, b.dataset.a));
}

// on suit les re-rendus de l'onglet Impression (la liste des machines est redessinee) sans rien y changer
const racine = document.getElementById('impression');
if (racine) new MutationObserver(() => {
  if (document.querySelector('#impression .imp-grille') && !$('#ent-panneau') && E.etat) dessiner(); else badges();
}).observe(racine, { childList: true, subtree: true });
document.querySelector('[data-tab="imprimante"]')?.addEventListener('click', () => setTimeout(() => charger(true), 400));
