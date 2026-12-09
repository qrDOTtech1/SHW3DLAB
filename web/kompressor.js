// D-KOMPRESSOR : bouton "Ajouter une archive" (Création 3D et Projets) + toast discret de fin des passes de stockage.
// L'explorateur Windows est ouvert par le serveur local (selecteur natif, multi-selection .zip/.rar/.7z) ; l'extraction
// passe par SHW D-Kompresor s'il est installe, sinon zipfile (Python) pour les .zip.
const $ = s => document.querySelector(s);
const A = () => window.ATELIER;
const api = (u, b) => A().api(u, b);
const toast = m => A().toast(m);
const attendre = ms => new Promise(r => setTimeout(r, ms));

async function importerArchives({ projet = false } = {}) {
  let ch;
  try { ch = await api('/api/kompressor/choisir', {}); } catch (e) { return toast(e.message); }
  if (!ch.chemins.length) return;
  const noms = ch.chemins.map(p => p.split(/[\\/]/).pop());
  const charge = window.SHWCharge.debut(`Kompressor en cours · ${noms[0]} · 1/${noms.length}`, { cle: 'kompressor' });
  let st;
  try {
    const { id } = await api('/api/kompressor/importer', { chemins: ch.chemins });
    for (;;) {
      await attendre(400);
      st = await api(`/api/kompressor/import/${id}`);
      charge.texte(st.texte);
      if (st.etat !== 'en cours') break;
    }
  } catch (e) { charge.fin(); return toast(e.message); }
  try {
    if (st.objets.length) {
      $('[data-tab="c3d"]').click(); await attendre(60);
      const C = window.__C3D, I = C._int;
      if (projet) await C.vider?.();
      const ajoutes = []; let x = 0;
      for (const o of st.objets) {
        const l = (o.analyse?.dimensions_mm || [40])[0];
        const ob = await I.ajouterObjet({ type: 'import', fichier: o.fichier, nom: o.nom }, { placer: { x: x + l / 2, y: 0 } });
        ajoutes.push(ob); x += l + 8;
      }
      I.selectionner(ajoutes); I.memo();
      if (projet) {
        const nom = noms.length === 1 ? noms[0].replace(/\.(zip|rar|7z)$/i, '') : `archives (${noms.length})`;
        const r = await api('/api/projets', { nom, type: 'creation3d', donnees: C.exporter(), miniature: C.miniature?.() || '',
          description: `depuis ${noms.join(', ')}` });
        window.__PJ?.definirCourant('creation3d', r.id, nom);
      }
    }
  } finally { charge.fin(); }
  const msg = [`${st.objets.length} objet(s) importé(s)` + (st.moteur ? ` (${st.moteur})` : '')];
  if (st.ignores.length) msg.push(`${st.ignores.length} ignoré(s)`);
  if (st.erreurs.length) msg.push(st.erreurs.map(e => `${e.archive} : ${e.erreur}`).join(' ; '));
  toast(msg.join(' · '));
}
$('#c3-archive')?.addEventListener('click', () => importerArchives());
$('#pj-archive')?.addEventListener('click', () => importerArchives({ projet: true }));

// toast discret quand une passe de stockage a libere de la place (une seule fois par passe et par navigateur)
async function surveiller() {
  try {
    const s = await (await fetch('/api/kompressor/stockage')).json();
    const brut = localStorage.getItem('kompressor-seq');
    if (brut === null) return localStorage.setItem('kompressor-seq', s.seq || 0);   // 1er lancement : pas d'historique
    if (s.seq > +brut) {
      localStorage.setItem('kompressor-seq', s.seq);
      if (s.dernier?.message) toast(s.dernier.message);
    }
  } catch { }
}
surveiller(); setInterval(surveiller, 120000);
