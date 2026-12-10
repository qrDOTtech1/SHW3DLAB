// IMAGES BOUTIQUE : partout où une vignette de pièce s'affiche (galerie Impression, suivi, Projets, Atelier /
// Rentabilité), l'image produit HD calculée par le serveur (server/ext/rendu_boutique.py) remplace la vue 3D brute dès
// qu'elle est prête ; clic sur l'image = vue 3D manipulable, bouton « Image » = retour.
// window.__RB.fenetre(objets, nom) : fenêtre « Générer image store » (aperçu instantané three.js, même cadrage, puis
// images finales du serveur ; Copier / Enregistrer sous chaque image, fond blanc ou transparent).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';

const toast = m => (window.ATELIER?.toast || alert)(m);
const VUES = [['trois_quarts', 'Trois quarts'], ['face', 'Face'], ['dessus', 'Dessus'], ['detail', 'Détail']];
const CAMS = { trois_quarts: [35, -24, 1], face: [63, -10, 1], dessus: [89.5, 0, 1], detail: [35, -24, 1.6], situation: [35, -24, 1] };
const loader = new STLLoader();

// ------------------------------------------------------------------ vignettes : remplacement automatique
const MOTIFS = [
  [/^\/api\/impression\/vignette\/([^/?]+)\/([^/?]+)(\?.*)?$/, (m) => ({ img: `/api/rendu/boutique/vignette/${m[1]}/${m[2]}${m[3] || ''}`,
    modele: `/api/rendu/boutique/modele?job=${m[1]}&fichier=${m[2]}${m[3] ? '&' + m[3].slice(1) : ''}` })],
  [/^\/api\/projets\/([A-Za-z0-9_-]+)\/miniature/, (m) => ({ img: `/api/rendu/boutique/projet/${m[1]}`, modele: `/api/rendu/boutique/modele?projet_id=${m[1]}` })],
];
function cible(img) {
  if (img.dataset.rb) return null;
  let u; try { u = new URL(img.src, location.href); } catch { return null; }
  if (u.origin !== location.origin) return null;
  for (const [re, f] of MOTIFS) { const m = (u.pathname + u.search).match(re); if (m) return f(m); }
  return null;
}
// sonde d'abord (fetch) : 202 = rendu en file -> on reessaie, 204 = pas de maillage source -> on garde la vignette
// d'origine sans redemander (plus aucune erreur 404 rouge dans la console pour les anciens fichiers)
async function essayer(img, c, n = 0) {
  let st = 0;
  try { st = (await fetch(c.img, { method: 'GET' })).status; } catch { st = 0; }
  if (!img.isConnected || st === 204) return;
  if (st !== 200) { if (n < 8 && st !== 400 && st !== 404) setTimeout(() => essayer(img, c, n + 1), 4000 + n * 2000); return; }
  const t = new Image();
  t.onload = () => {
    if (!img.isConnected) return;
    img.dataset.rb = 'ok'; img.dataset.rbModele = c.modele; img.src = t.src;
    img.classList.add('rb-img'); img.title = 'Image boutique - clic : vue 3D manipulable';
  };
  t.onerror = () => { if (n < 8 && img.isConnected) setTimeout(() => essayer(img, c, n + 1), 4000 + n * 2000); };   // rendu en file sur le serveur
  t.src = c.img;
}
function examiner(racine) {
  const imgs = racine.tagName === 'IMG' ? [racine] : racine.querySelectorAll?.('img') || [];
  for (const img of imgs) { const c = cible(img); if (c) { img.dataset.rb = 'attente'; essayer(img, c); } }
}
new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) examiner(n); })
  .observe(document.body, { childList: true, subtree: true });
examiner(document.body);

// ------------------------------------------------------------------ studio three.js (aperçu instantané et vue 3D)
function studio(fond) {
  const sc = new THREE.Scene(); if (fond) sc.background = new THREE.Color(fond);
  sc.add(new THREE.HemisphereLight(0xffffff, 0xe8e2d8, 0.9));
  const cle = new THREE.DirectionalLight(0xffffff, 1.6); cle.castShadow = true; cle.shadow.mapSize.set(2048, 2048); cle.shadow.radius = 6;
  const app = new THREE.DirectionalLight(0xffffff, 0.45), contre = new THREE.DirectionalLight(0xffffff, 0.7);
  sc.add(cle, cle.target, app, contre);
  const sol = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.22 })); sol.receiveShadow = true; sc.add(sol);
  return { sc, cle, app, contre, sol };
}
function cadrer(st, cam, groupe, vue) {
  const b = new THREE.Box3().setFromObject(groupe), c = b.getCenter(new THREE.Vector3()), r = Math.max(b.getSize(new THREE.Vector3()).length() / 2, 1);
  const [el, az, zoom] = CAMS[vue] || CAMS.trois_quarts, e = THREE.MathUtils.degToRad(el), a = THREE.MathUtils.degToRad(az);
  const d = new THREE.Vector3(Math.sin(a) * Math.cos(e), -Math.cos(a) * Math.cos(e), Math.sin(e));
  cam.up.set(0, 0, 1); cam.position.copy(c).addScaledVector(d, r / Math.tan(THREE.MathUtils.degToRad(cam.fov / 2)) * 1.12 / zoom); cam.lookAt(c);
  cam.near = r / 50; cam.far = r * 50; cam.updateProjectionMatrix();
  const lum = (L, daz, del, k) => { const aa = a + THREE.MathUtils.degToRad(daz), ee = THREE.MathUtils.degToRad(del); L.position.set(c.x + Math.sin(aa) * Math.cos(ee) * r * k, c.y - Math.cos(aa) * Math.cos(ee) * r * k, c.z + Math.sin(ee) * r * k); L.target?.position.copy(c); };
  lum(st.cle, -125, 40, 6); lum(st.app, 70, 32, 6); lum(st.contre, 160, 35, 6);
  Object.assign(st.cle.shadow.camera, { left: -r * 2, right: r * 2, top: r * 2, bottom: -r * 2, near: 0.1, far: r * 20 }); st.cle.shadow.camera.updateProjectionMatrix();
  st.sol.scale.set(r * 40, r * 40, 1); st.sol.position.set(c.x, c.y, b.min.z);
  return c;
}
const materiau = coul => new THREE.MeshStandardMaterial({ color: coul, roughness: 0.62, metalness: 0 });
async function groupeDepuis(pieces) {
  const g = new THREE.Group();
  for (const p of pieces) {
    const geo = await new Promise((ok, ko) => loader.load(p.url, ok, undefined, ko)); geo.computeVertexNormals();
    const m = new THREE.Mesh(geo, materiau(p.couleur || '#e8e3d8')); m.castShadow = m.receiveShadow = true;
    if (p.matrice) { m.matrixAutoUpdate = false; m.matrix.fromArray(p.matrice); }
    g.add(m);
  }
  g.updateMatrixWorld(true); const b = new THREE.Box3().setFromObject(g); g.position.z -= b.min.z;
  return g;
}

// clic sur une image boutique : vue 3D à la même place, bouton « Image » pour revenir
document.addEventListener('click', async e => {
  const img = e.target.closest?.('img.rb-img'); if (!img) return;
  e.preventDefault(); e.stopPropagation();
  const w = Math.max(img.clientWidth, 120), h = Math.max(img.clientHeight, 100);
  const boite = document.createElement('span'); boite.className = 'rb-3d';
  boite.style.cssText = `display:inline-block;position:relative;width:${w}px;height:${h}px;vertical-align:top`;
  const ren = new THREE.WebGLRenderer({ antialias: true }); ren.setPixelRatio(devicePixelRatio); ren.setSize(w, h); ren.shadowMap.enabled = true; ren.shadowMap.type = THREE.PCFSoftShadowMap;
  ren.domElement.style.borderRadius = getComputedStyle(img).borderRadius;
  const retour = document.createElement('button'); retour.textContent = 'Image'; retour.title = 'Revenir à l’image boutique';
  retour.style.cssText = 'position:absolute;right:4px;bottom:4px;font-size:11px;padding:2px 7px';
  boite.append(ren.domElement, retour); img.replaceWith(boite);
  let vivant = true;
  const fin = ev => { ev?.stopPropagation(); vivant = false; ren.dispose(); boite.replaceWith(img); };
  retour.onclick = fin;
  boite.addEventListener('click', ev => ev.stopPropagation());
  try {
    const r = await (await fetch(img.dataset.rbModele)).json();
    const st = studio('#ffffff'), cam = new THREE.PerspectiveCamera(30, w / h), g = await groupeDepuis(r.pieces || []);
    st.sc.add(g); const c = cadrer(st, cam, g, 'trois_quarts');
    const orb = new OrbitControls(cam, ren.domElement); orb.target.copy(c); orb.enableDamping = true; orb.update();
    const boucle = () => { if (!vivant || !boite.isConnected) return ren.dispose(); orb.update(); ren.render(st.sc, cam); requestAnimationFrame(boucle); };
    boucle();
  } catch (er) { fin(); toast('Vue 3D indisponible : ' + er.message); }
}, true);

// ------------------------------------------------------------------ fenêtre « Générer image store »
function apercuInstantane(meshes, vue, W = 640, H = 480) {
  const st = studio('#ffffff'), cam = new THREE.PerspectiveCamera(30, W / H), g = new THREE.Group();
  for (const o of meshes) {
    o.updateMatrixWorld(); const m = new THREE.Mesh(o.geometry, materiau(o.material?.color ? '#' + o.material.color.getHexString() : '#e8e3d8'));
    m.matrixAutoUpdate = false; m.matrix.copy(o.matrixWorld); m.castShadow = m.receiveShadow = true; g.add(m);
  }
  st.sc.add(g); cadrer(st, cam, g, vue);
  const ren = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }); ren.setSize(W, H); ren.shadowMap.enabled = true; ren.shadowMap.type = THREE.PCFSoftShadowMap;
  ren.render(st.sc, cam); const url = ren.domElement.toDataURL('image/png'); ren.dispose(); ren.forceContextLoss?.();
  return url;
}
async function copier(url) {
  try {
    const b = await (await fetch(url)).blob();
    await navigator.clipboard.write([new ClipboardItem({ 'image/png': b.type === 'image/png' ? b : new Blob([b], { type: 'image/png' }) })]);
    toast('Image copiée : colle-la dans ta boutique (Ctrl+V).');
  } catch (e) { toast('Copie impossible dans ce navigateur : utilise Enregistrer. (' + e.message + ')'); }
}
function enregistrer(url, nom) { const a = document.createElement('a'); a.href = url; a.download = nom; document.body.appendChild(a); a.click(); a.remove(); }

async function fenetre(objets, meshes, nom) {
  if (!objets?.length) return toast('Rien à photographier : ajoute ou sélectionne une pièce.');
  document.querySelector('#rb-fen')?.remove();
  const nomF = (nom || 'piece').replace(/[^\w-]+/g, '_').slice(0, 50) || 'piece';
  const d = document.createElement('div'); d.id = 'rb-fen';
  d.style.cssText = 'position:fixed;inset:0;z-index:9400;background:#0009;display:flex;align-items:center;justify-content:center';
  d.innerHTML = `<div style="background:#1b1e24;color:#e9ebef;border-radius:12px;padding:14px 16px;max-width:min(1100px,94vw);max-height:92vh;overflow:auto;box-shadow:0 10px 40px #000a">
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:10px"><b style="font-size:15px">Images store</b>
      <span data-etat style="color:#8b919c;font-size:12px">Aperçu instantané ; images finales en calcul...</span>
      <span style="flex:1"></span>
      <label style="font-size:12px">Fond <select data-fond><option value="blanc">Blanc</option><option value="transparent">Transparent</option></select></label>
      <label style="font-size:12px"><input type="checkbox" data-situ> En situation (bois)</label>
      <button data-x title="Fermer (Échap)">&#10005;</button></div>
    <div data-grille style="display:grid;grid-template-columns:repeat(2,minmax(260px,1fr));gap:12px"></div></div>`;
  document.body.appendChild(d);
  const fermer = () => { d.remove(); removeEventListener('keydown', esc); };
  const esc = e => { if (e.key === 'Escape') fermer(); };
  addEventListener('keydown', esc);
  d.addEventListener('click', e => { if (e.target === d || e.target.closest('[data-x]')) fermer(); });
  const grille = d.querySelector('[data-grille]'), etat = d.querySelector('[data-etat]');
  let num = 0;
  const vuesActives = () => d.querySelector('[data-situ]').checked ? [...VUES, ['situation', 'En situation']] : VUES;
  const cartes = () => {
    grille.innerHTML = vuesActives().map(([v, lib]) => `<figure data-v="${v}" style="margin:0;background:#ffffff;border-radius:8px;overflow:hidden">
      <img alt="${lib}" style="display:block;width:100%;aspect-ratio:4/3;object-fit:contain;background-image:linear-gradient(45deg,#eee 25%,transparent 25%,transparent 75%,#eee 75%),linear-gradient(45deg,#eee 25%,transparent 25%,transparent 75%,#eee 75%);background-size:16px 16px;background-position:0 0,8px 8px">
      <figcaption style="display:flex;gap:6px;align-items:center;padding:6px 8px;background:#262a31"><span style="flex:1;font-size:12px">${lib} <i data-q style="color:#8b919c;font-style:normal">(aperçu)</i></span>
      <button data-copier disabled>Copier</button><button data-enr disabled>Enregistrer</button></figcaption></figure>`).join('');
  };
  const lancer = async () => {
    const n = ++num, fond = d.querySelector('[data-fond]').value, vues = vuesActives();
    cartes();
    if (meshes?.length) for (const [v] of vues) { try { grille.querySelector(`[data-v="${v}"] img`).src = apercuInstantane(meshes, v); } catch { } }
    etat.textContent = 'Aperçu instantané ; images finales en calcul (quelques secondes par vue)...';
    try {
      for (const [v] of vues) {                    // une vue à la fois : chaque image arrive dès qu'elle est prête
        const r = await fetch('/api/rendu/boutique', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ objets, vues: [v], fond, nom: nomF }) }).then(async x => { const j = await x.json(); if (!x.ok) throw new Error(j.detail || x.statusText); return j; });
        if (n !== num) return;
        const im = r.images[0], f = grille.querySelector(`[data-v="${v}"]`);
        f.querySelector('img').src = im.url; f.querySelector('[data-q]').textContent = fond === 'transparent' ? '(PNG transparent)' : '';
        f.querySelector('[data-copier]').disabled = f.querySelector('[data-enr]').disabled = false;
        f.querySelector('[data-copier]').onclick = () => copier(im.url);
        f.querySelector('[data-enr]').onclick = () => enregistrer(im.url, `${nomF}_${v}_${fond}.png`);
        etat.textContent = `Moteur : ${r.moteur === 'blender' ? 'Blender' : 'rendu interne (lancer de rayons)'}${r.rangees ? ' - rangées avec la pièce' : ''}`;
      }
    } catch (e) { if (n === num) etat.textContent = 'Échec du rendu final : ' + e.message; }
  };
  d.querySelector('[data-fond]').onchange = lancer; d.querySelector('[data-situ]').onchange = lancer;
  lancer();
}

window.__RB = { fenetre, apercuInstantane };
