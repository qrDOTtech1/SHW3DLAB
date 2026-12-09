'use strict';
// EQUIPE (facon SHW 3DLAB) : on voit qui est en ligne, ou il est, sa souris, et les taches / projets se
// partagent en direct.
// Transport : relais MQTT public (WebSocket) pour se trouver, puis lien direct entre les deux PC (WebRTC) quand il
// passe. TOUT est chiffre AES-256-GCM avec une cle derivee de la CLE D'EQUIPE (jamais envoyee) : le relais ne voit
// que du bruit. Les fichiers (taches.json, sources.json) restent chez Rust : ici on ne fait que transporter les
// elements que `team_merge` verifie, nettoie et fusionne.
(() => {
  const T = window.__TAURI__;
  const invoke = (cmd, args = {}) => T.core.invoke(cmd, args);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const RELAIS = ['wss://broker.emqx.io:8084/mqtt', 'wss://broker.hivemq.com:8884/mqtt', 'wss://test.mosquitto.org:8081'];
  const COULEURS = ['#ff8a2a', '#3ddc97', '#4aa3ff', '#f5c542', '#c77dff', '#ff5a8a'];
  const VUES = { today: "Aujourd'hui", week: 'Semaine', projects: 'Projets' };
  const moi = { id: Math.random().toString(36).slice(2, 10), nom: '', couleur: '', vue: 'today', date: '', action: '', actionTs: 0 };
  const pairs = new Map();
  const liens = new Map();                       // lien direct : id -> { pc, dc }
  let cfg = { nom: '', couleur: '', cle: '' };
  let client = null, ckey = null, sujet = '', relais = 0, ok = false, souris = null, dernierEnvoi = 0;
  let suivi = null, avec = null;
  let lastDigest = {}, myDh = '', echange = new Map();

  // ------------------------------------------------------------ chiffrement
  const enc = new TextEncoder(), dec = new TextDecoder();
  const hex = b => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');
  async function preparer(cle) {
    const base = await crypto.subtle.importKey('raw', enc.encode(cle), 'PBKDF2', false, ['deriveKey']);
    ckey = await crypto.subtle.deriveKey({ name: 'PBKDF2', salt: enc.encode('shw-ary-equipe-v1'), iterations: 150000, hash: 'SHA-256' },
      base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
    sujet = 'shw/ary/' + hex(await crypto.subtle.digest('SHA-256', enc.encode('sujet-ary:' + cle))).slice(0, 32);
  }
  async function chiffrer(o) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const c = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, ckey, enc.encode(JSON.stringify(o)));
    const out = new Uint8Array(12 + c.byteLength); out.set(iv); out.set(new Uint8Array(c), 12); return out;
  }
  async function dechiffrer(b) {
    try {
      const u = new Uint8Array(b);
      return JSON.parse(dec.decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: u.slice(0, 12) }, ckey, u.slice(12))));
    } catch { return null; }                     // pas notre equipe, ou message altere : ignore
  }
  // Cle d'equipe : 20 caracteres (100 bits), sans I, O, 0, 1 pour ne pas se tromper en la recopiant.
  function nouvelleCle() {
    const A = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    const r = crypto.getRandomValues(new Uint8Array(20));
    const s = [...r].map(x => A[x % A.length]).join('');
    return s.match(/.{4}/g).join('-');
  }

  // ------------------------------------------------------------ transport
  function connecter() {
    if (!window.mqtt || !ckey) return;
    try { client?.end(true); } catch { }
    client = window.mqtt.connect(RELAIS[relais % RELAIS.length], { clientId: 'shwary_' + moi.id, keepalive: 30, reconnectPeriod: 4000, connectTimeout: 8000, clean: true });
    let echecs = 0;
    client.on('connect', () => { ok = true; echecs = 0; client.subscribe(sujet); envoyer({ t: 'p' }, true); rendre(); });
    client.on('close', () => { ok = false; rendre(); if (++echecs >= 3) { relais++; connecter(); } });
    client.on('message', async (_, b) => {
      const m = await dechiffrer(b);
      if (!m || m.id === moi.id || (m.cible && m.cible !== moi.id)) return;
      recevoir(m);
    });
  }
  async function envoyer(extra = {}, force = false) {
    if (!ok || !client) return;
    const t = performance.now();
    const directs = [...liens.values()].filter(l => l.dc?.readyState === 'open');
    const toutDirect = pairs.size > 0 && directs.length >= pairs.size;
    if (!force && extra.t === 'p' && t - dernierEnvoi < (toutDirect ? 25 : 70)) return;
    if (!force && extra.t === 'p' && !pairs.size) return;      // seul : rien a envoyer
    dernierEnvoi = t;
    const m = { ...moi, souris, dh: myDh, ...extra, ts: Date.now() };
    if (directs.length && m.t !== 'rtc') {
      const txt = JSON.stringify({ ...m, r: 1 });
      directs.forEach(l => { try { l.dc.send(txt); } catch { } });
      if (toutDirect && !extra.relais) return;
    }
    client.publish(sujet, await chiffrer(m), { qos: m.t === 'items' || m.t === 'need' || m.t === 'dg' ? 1 : 0 });
  }

  // ------------------------------------------------------------ lien direct (WebRTC)
  function brancher(id, dc) {
    const l = liens.get(id); l.dc = dc;
    dc.onopen = rendre;
    dc.onclose = () => { liens.delete(id); rendre(); };
    dc.onmessage = ev => {
      try { const m = JSON.parse(ev.data); if (m.r && m.id !== moi.id && (!m.cible || m.cible === moi.id)) recevoir(m); } catch { }
    };
  }
  const creerPC = id => {
    const pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
    liens.set(id, { pc, dc: null });
    pc.ondatachannel = e => brancher(id, e.channel);
    pc.onconnectionstatechange = () => { if (['failed', 'closed'].includes(pc.connectionState)) { liens.delete(id); rendre(); } };
    return pc;
  };
  const icePret = pc => new Promise(res => {
    if (pc.iceGatheringState === 'complete') return res();
    const t = setTimeout(res, 3000);
    pc.addEventListener('icegatheringstatechange', () => { if (pc.iceGatheringState === 'complete') { clearTimeout(t); res(); } });
  });
  async function ouvrirLien(id) {
    const pc = creerPC(id); brancher(id, pc.createDataChannel('ary'));
    await pc.setLocalDescription(await pc.createOffer()); await icePret(pc);
    envoyer({ t: 'rtc', cible: id, sdp: pc.localDescription }, true);
  }
  async function signalRTC(m) {
    if (m.sdp.type === 'offer') {
      liens.get(m.id)?.pc.close();
      const pc = creerPC(m.id);
      await pc.setRemoteDescription(m.sdp);
      await pc.setLocalDescription(await pc.createAnswer()); await icePret(pc);
      envoyer({ t: 'rtc', cible: m.id, sdp: pc.localDescription }, true);
    } else await liens.get(m.id)?.pc.setRemoteDescription(m.sdp);
  }

  // ------------------------------------------------------------ reception
  function recevoir(m) {
    if (m.t === 'bye') { pairs.delete(m.id); retirerCurseur(m.id); if (suivi === m.id) suivi = null; if (avec === m.id) avec = null; return rendre(); }
    const p = pairs.get(m.id) || { id: m.id, premier: Date.now() };
    const nouvelle = m.action && m.action !== p.action;
    if (m.t === 'p' || m.t === 'nav') Object.assign(p, { nom: m.nom, couleur: m.couleur, vue: m.vue, date: m.date, action: m.action, souris: m.souris, dh: m.dh }, { vu: Date.now() });
    else p.vu = Date.now();
    if (nouvelle) p.actionTs = Date.now();
    const neuf = !pairs.has(m.id);
    if (!neuf || m.t === 'p') pairs.set(m.id, p);                // une ligne n'apparait qu'apres sa presence
    if (neuf && m.t === 'p') { rendre(); envoyer({ t: 'p' }, true); }
    if (m.t === 'rtc' && m.cible === moi.id) signalRTC(m);
    if (!liens.has(m.id) && moi.id < m.id && m.t === 'p') ouvrirLien(m.id);   // le plus petit identifiant appelle
    if (m.t === 'ping' && m.cible === moi.id) { envoyer({ t: 'pong', cible: m.id, e: m.e }, true); return; }
    if (m.t === 'pong' && m.cible === moi.id) { p.ping = Math.round(performance.now() - m.e); rendre(); return; }
    if (m.t === 'ww' && m.cible === moi.id) { avec = m.on ? m.id : (avec === m.id ? null : avec); if (m.on) notifier(`${p.nom} travaille avec toi : vos vues sont liées.`, p.couleur); rendre(); return; }
    if (m.t === 'dg') return recevoirDigest(m, p);
    if (m.t === 'need') return recevoirBesoin(m);
    if (m.t === 'items') return recevoirItems(m, p);
    // anti-divergence : l'empreinte annoncee differe de la mienne -> on echange les empreintes completes
    if (m.t === 'p' && m.dh && m.dh !== myDh && Date.now() - (echange.get(m.id) || 0) > 4000) { echange.set(m.id, Date.now()); envoyerDigest(m.id); }
    // « Suivre » : je vais ou il va (presence ou navigation). « Travailler avec » : seulement sur une navigation
    // explicite, sinon une presence en retard me ramenerait en arriere juste apres que j'ai bouge.
    const veutSuivre = (suivi === m.id && (m.t === 'p' || m.t === 'nav')) || (avec === m.id && m.t === 'nav');
    if (veutSuivre && m.vue && (m.vue !== moi.vue || (m.vue === 'today' && m.date && m.date !== moi.date))) allerA(m.vue, m.date);
    dessinerCurseur(p);
    rendre();
  }

  // ------------------------------------------------------------ synchronisation des taches et projets
  const sameKey = (a, b) => a && b && a[0] === b[0] && a[1] === b[1];
  const hash = d => { let h = 5381; for (const k of Object.keys(d).sort()) { const s = k + '=' + d[k][0] + ':' + d[k][1] + ';'; for (let i = 0; i < s.length; i++) h = (h * 33 + s.charCodeAt(i)) | 0; } return String(h); };
  async function envoyerDigest(cible) {
    const d = await invoke('team_digest').catch(() => null); if (!d) return;
    const cles = Object.keys(d);
    for (let i = 0; i < Math.max(1, cles.length); i += 400) {   // par paquets : un message reste petit
      const part = {}; cles.slice(i, i + 400).forEach(k => { part[k] = d[k]; });
      await envoyer({ t: 'dg', cible, d: part, fin: i + 400 >= cles.length }, true);
    }
  }
  async function recevoirDigest(m, p) {
    const local = await invoke('team_digest').catch(() => ({}));
    const besoin = [], offre = [];
    for (const [k, r] of Object.entries(m.d || {})) {
      const l = local[k];
      if (!l || r[0] > l[0] || (r[0] === l[0] && r[1] > l[1])) besoin.push(k);
      else if (!sameKey(l, r)) offre.push(k);
    }
    if (m.fin) {                                  // ce que j'ai et que l'autre n'a pas du tout
      const vus = new Set(Object.keys(m.d || {}));
      Object.keys(local).forEach(k => { if (!vus.has(k)) offre.push(k); });
    }
    if (besoin.length) await envoyer({ t: 'need', cible: m.id, keys: besoin.slice(0, 500) }, true);
    if (offre.length) await pousser(offre, m.id);
  }
  async function recevoirBesoin(m) { await pousser((m.keys || []).slice(0, 500), m.id); }
  async function pousser(cles, cible) {
    const items = await invoke('team_export', { keys: cles }).catch(() => []);
    let lot = [], taille = 0;
    const vider = async () => { if (lot.length) { await envoyer({ t: 'items', cible, items: lot }, true); lot = []; taille = 0; } };
    for (const it of items) {
      const n = JSON.stringify(it).length;
      if (taille + n > 40000) await vider();
      lot.push(it); taille += n;
    }
    await vider();
  }
  async function recevoirItems(m, p) {
    if (!Array.isArray(m.items) || !m.items.length) return;
    const r = await invoke('team_merge', { items: m.items, from: p.nom || 'coéquipier' }).catch(e => { console.warn('équipe : fusion refusée', e); return null; });
    if (!r) return;
    const d = await invoke('team_digest').catch(() => null);
    if (d) m.items.forEach(it => { if (d[it.k]) lastDigest[it.k] = d[it.k]; });   // ne pas renvoyer ce qu'on vient de recevoir
    if (r.applied > 0) {
      window.ARY?.reload?.();
      action(`reçoit ${r.applied} changement${r.applied > 1 ? 's' : ''} de ${p.nom || 'l\'équipe'}`, false);
    }
  }
  // Mes propres modifications (app, session Claude, ligne de commande) partent des qu'elles apparaissent.
  async function surveiller() {
    if (!ok) return;
    const d = await invoke('team_digest').catch(() => null); if (!d) return;
    myDh = hash(d);
    const changes = Object.keys(d).filter(k => !sameKey(d[k], lastDigest[k]));
    if (!Object.keys(lastDigest).length && !surveiller.amorce) { surveiller.amorce = true; lastDigest = d; return; }   // 1er passage : l'etat de depart n'est pas une modification
    if (changes.length && pairs.size) await pousser(changes, undefined);
    lastDigest = d;
  }
  setInterval(() => { surveiller().catch(() => { }); }, 1500);

  // ------------------------------------------------------------ navigation commune
  function allerA(vue, date) {
    if (!window.ARY) return;
    distant = true;
    try { window.ARY.nav(vue, date); } finally { distant = false; }
  }
  let distant = false;
  window.addEventListener('ary:nav', e => {
    moi.vue = e.detail.vue; moi.date = e.detail.date || '';
    [...pairs.values()].forEach(dessinerCurseur);
    if (!distant) {
      if (suivi) { suivi = null; }                                // je navigue moi-meme : je ne suis plus personne
      action(`dans ${VUES[moi.vue] || moi.vue}`);
      if (avec) envoyer({ t: 'nav', cible: avec }, true);
    }
    rendre();
  });

  // ------------------------------------------------------------ curseurs
  const calque = document.createElement('div'); calque.id = 'eq-calque';
  const zone = () => document.querySelector('.main') || document.body;
  function dessinerCurseur(p) {
    let c = document.getElementById('eq-c-' + p.id);
    const visible = p.souris && p.vue === moi.vue && (p.vue !== 'today' || !p.date || !moi.date || p.date === moi.date);
    if (!visible) { if (c) c.style.display = 'none'; return; }
    if (!c) {
      c = document.createElement('div'); c.id = 'eq-c-' + p.id; c.className = 'eq-curseur';
      c.innerHTML = '<svg width="18" height="18" viewBox="0 0 18 18"><path d="M1 1 L1 15 L5 11 L8 17 L10.5 16 L7.6 10 L13 10 Z" stroke="#0d0f13" stroke-width="1.2"/></svg><span></span>';
      calque.appendChild(c);
    }
    const r = zone().getBoundingClientRect();
    c.style.display = 'block';
    c.style.transform = `translate(${r.left + p.souris[0] * r.width}px, ${r.top + p.souris[1] * r.height}px)`;
    c.querySelector('path').setAttribute('fill', p.couleur);
    const s = c.querySelector('span'); s.textContent = p.nom + (p.action ? ' · ' + p.action : ''); s.style.background = p.couleur;
  }
  function retirerCurseur(id) { document.getElementById('eq-c-' + id)?.remove(); }

  // ------------------------------------------------------------ mini-fenetre
  const fen = document.createElement('div'); fen.id = 'eq-fen';
  const ilya = ts => { const s = Math.round((Date.now() - ts) / 1000); return s < 5 ? "à l'instant" : s < 60 ? `il y a ${s} s` : `il y a ${Math.round(s / 60)} min`; };
  function ligne(p, estMoi) {
    const ou = (VUES[p.vue] || p.vue || '?');
    const direct = !estMoi && liens.get(p.id)?.dc?.readyState === 'open';
    const ping = estMoi || p.ping == null ? '' : `<small style="color:${p.ping > 100 ? '#ff5a4f' : p.ping <= 50 ? '#3ddc97' : '#f5c542'}" title="Temps aller-retour">${p.ping} ms</small>`;
    return `<div class="eq-l"><div class="eq-pt2"><i style="background:${esc(p.couleur)}"></i>${ping}</div>
      <div class="eq-t"><b>${esc(p.nom)}${estMoi ? ' (moi)' : ''}</b><span>${esc(ou)}${direct ? ' · lien direct' : ''}</span><em>${esc(p.action || '')}${estMoi || !p.action ? '' : ' · ' + ilya(p.actionTs || p.vu)}</em></div>
      ${estMoi ? '' : `<button data-suivre="${esc(p.id)}" title="Même vue, même jour que lui">${suivi === p.id ? 'Ne plus suivre' : 'Suivre'}</button>
      <button data-avec="${esc(p.id)}" class="${avec === p.id ? 'on' : ''}" title="Vos vues restent liées dans les deux sens">${avec === p.id ? 'Arrêter' : 'Travailler avec'}</button>`}</div>`;
  }
  let rendT = 0;
  function rendre() { if (!rendT) rendT = setTimeout(() => { rendT = 0; rendreMaintenant(); }, 250); }
  function rendreMaintenant() {
    const repli = fen.classList.contains('repli');
    const n = pairs.size;
    if (fen.matches(':hover') && fen.querySelector('button:active')) return;
    const corps = cfg.cle
      ? [...pairs.values()].map(p => ligne(p, false)).join('') + ligne({ ...moi, nom: cfg.nom || 'moi', couleur: moi.couleur }, true)
      : `<p class="eq-v">Travaillez ensemble : tâches, projets et souris en direct. Une clé partagée suffit, rien ne passe par un serveur.</p>
         <div class="eq-actions"><button data-creer class="on">Créer l'équipe</button><button data-rejoindre>Rejoindre avec une clé</button></div>`;
    fen.innerHTML = `<div class="eq-h"><span class="eq-pt" style="background:${ok ? '#3ddc97' : (cfg.cle ? '#f5c542' : '#8b919c')}"></span>
      <b>Équipe</b><span class="eq-n">${cfg.cle ? (ok ? (n ? `${n} en ligne` : "seul pour l'instant") : 'connexion…') : 'non configurée'}</span>
      ${cfg.cle ? '<button data-r title="Mon nom, ma couleur, la clé">&#9881;</button>' : ''}<button data-p title="Replier">${repli ? '&#9650;' : '&#9660;'}</button></div>
      ${avec ? `<div class="eq-avec">Vues liées avec ${esc(pairs.get(avec)?.nom || '…')}</div>` : ''}
      <div class="eq-b">${corps}${cfg.cle && cfg.source === '3dlab' ? '<p class="eq-v">Équipe reprise de SHW 3DLAB (même code).</p>' : ''}</div>`;
  }
  fen.addEventListener('click', async e => {
    if (e.target.closest('[data-p]')) { fen.classList.toggle('repli'); memoFen(); return rendre(); }
    if (e.target.closest('[data-r]')) return reglages();
    if (e.target.closest('[data-creer]')) return creerEquipe();
    if (e.target.closest('[data-rejoindre]')) return rejoindre();
    const w = e.target.closest('[data-avec]');
    if (w) {
      const p = pairs.get(w.dataset.avec); if (!p) return;
      if (avec === p.id) { avec = null; envoyer({ t: 'ww', cible: p.id, on: false }, true); }
      else { avec = p.id; suivi = null; envoyer({ t: 'ww', cible: p.id, on: true }, true); allerA(p.vue, p.date); }
      return rendre();
    }
    const s = e.target.closest('[data-suivre]');
    if (s) {
      const p = pairs.get(s.dataset.suivre); if (!p) return;
      suivi = suivi === p.id ? null : p.id;
      if (suivi) { avec = avec === p.id ? null : avec; allerA(p.vue, p.date); }
      rendre();
    }
  });

  // ------------------------------------------------------------ fenetres de reglage (creation / jonction / profil)
  // La boite reste ouverte tant que `gestion` ne rend pas true ; une erreur s'affiche dedans.
  function dialogue(titre, html, actions, gestion) {
    return new Promise(res => {
      const v = document.createElement('div');
      v.className = 'modal top'; v.id = 'eq-modal';
      v.innerHTML = `<div class="modal-card"><h2>${titre}</h2><div class="form">${html}</div><div class="actions"><span class="form-error" id="eq-err"></span>${actions.map(([k, l, fort]) => `<button class="btn ${fort ? 'primary' : 'ghost'}" data-c="${k}">${l}</button>`).join('')}</div></div>`;
      v.addEventListener('keydown', e => e.stopPropagation());
      v.addEventListener('click', async e => {
        const b = e.target.closest('[data-c]'); if (!b) return;
        const err = v.querySelector('#eq-err'); err.textContent = '';
        try { if (await gestion(b.dataset.c, v, err)) { v.remove(); res(); } } catch (er) { err.textContent = String(er); }
      });
      document.body.appendChild(v);
      v.querySelector('input:not([readonly])')?.focus();
    });
  }
  const copier = async (txt, err) => { try { await navigator.clipboard.writeText(txt); err.textContent = 'Clé copiée.'; } catch { err.textContent = 'Copie impossible : sélectionne la clé et copie-la à la main.'; } };
  async function appliquer(nom, couleur, cle) {
    cfg = await invoke('team_set', { nom, couleur, cle });
    moi.nom = cfg.nom; moi.couleur = cfg.couleur || moi.couleur;
    if (cfg.cle) { await preparer(cfg.cle); connecter(); }
    window.ARY?.reload?.();
    rendre();
  }
  function creerEquipe() {
    const cle = nouvelleCle();
    return dialogue("Créer l'équipe",
      `<label>Ton prénom (vu par l'équipe) <input id="eq-nom" type="text" maxlength="40" value="${esc(cfg.nom)}"></label>
       <label>Clé de l'équipe — à envoyer à ton équipier, elle ne passe par aucun serveur
         <input id="eq-cle" type="text" readonly value="${esc(cle)}" style="font-family:Consolas,monospace;letter-spacing:1px"></label>
       <div class="hint">Garde cette clé secrète : elle chiffre tout ce que vous échangez. Ton équipier ouvre Ary, « Rejoindre avec une clé », et la colle.</div>`,
      [['non', 'Annuler'], ['copier', 'Copier la clé'], ['ok', 'Créer', true]],
      async (c, v, err) => {
        if (c === 'non') return true;
        if (c === 'copier') { await copier(cle, err); return false; }
        await appliquer(v.querySelector('#eq-nom').value, null, cle);
        return true;
      });
  }
  function rejoindre() {
    return dialogue("Rejoindre l'équipe",
      `<label>Ton prénom (vu par l'équipe) <input id="eq-nom" type="text" maxlength="40" value="${esc(cfg.nom)}"></label>
       <label>Clé de l'équipe (reçue de ton équipier) <input id="eq-cle" type="text" placeholder="XXXX-XXXX-XXXX-XXXX-XXXX" style="font-family:Consolas,monospace;letter-spacing:1px"></label>`,
      [['non', 'Annuler'], ['ok', 'Rejoindre', true]],
      async (c, v) => {
        if (c === 'non') return true;
        await appliquer(v.querySelector('#eq-nom').value, null, v.querySelector('#eq-cle').value);
        return true;
      });
  }
  function reglages() {
    return dialogue("Mon profil dans l'équipe",
      `<label>Prénom <input id="eq-nom" type="text" maxlength="40" value="${esc(cfg.nom)}"></label>
       <label>Couleur du curseur <input id="eq-coul" type="color" value="${esc(moi.couleur || '#ff8a2a')}"></label>
       <label>Clé de l'équipe <input id="eq-cle" type="text" readonly value="${esc(cfg.cle)}" style="font-family:Consolas,monospace"></label>
       <div class="hint">${cfg.source === '3dlab'
        ? "Cette équipe est celle de SHW 3DLAB (même code d'équipe) : si le code change là-bas, Ary suit. Le code de 3DLAB est court : pour des tâches confidentielles, quitte-la puis crée une équipe Ary avec sa propre clé solide. Quitter ne supprime rien sur ce PC."
        : "Pour changer d'équipe, quitte celle-ci puis rejoins l'autre avec sa clé. Quitter ne supprime rien sur ce PC."}</div>`,
      [['non', 'Fermer'], ['copier', 'Copier la clé'], ['quitter', "Quitter l'équipe"], ['ok', 'Enregistrer', true]],
      async (c, v, err) => {
        if (c === 'non') return true;
        if (c === 'copier') { await copier(cfg.cle, err); return false; }
        if (c === 'quitter') {
          try { client?.end(true); } catch { }
          client = null; ok = false; pairs.clear(); liens.forEach(l => { try { l.pc.close(); } catch { } }); liens.clear();
          calque.innerHTML = ''; suivi = avec = null;
          cfg = await invoke('team_set', { nom: null, couleur: null, cle: '' }); ckey = null;
          rendre();
          return true;
        }
        await appliquer(v.querySelector('#eq-nom').value, v.querySelector('#eq-coul').value, null);
        envoyer({ t: 'p' }, true);
        return true;
      });
  }

  // deplacable par la barre de titre, position memorisee
  try {
    const m_ = JSON.parse(localStorage.getItem('shw-ary-eq') || '{}');
    if (m_.x != null) Object.assign(fen.style, { left: Math.min(m_.x, innerWidth - 60) + 'px', top: Math.min(m_.y, innerHeight - 30) + 'px', right: 'auto', bottom: 'auto' });
    if (m_.repli) fen.classList.add('repli');
  } catch { }
  const memoFen = () => { try { const r = fen.getBoundingClientRect(); localStorage.setItem('shw-ary-eq', JSON.stringify({ x: fen.style.left ? r.left : null, y: r.top, repli: fen.classList.contains('repli') })); } catch { } };
  fen.addEventListener('pointerdown', e => {
    if (!e.target.closest('.eq-h') || e.target.closest('button')) return;
    const r = fen.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    const bouge = ev => Object.assign(fen.style, { left: Math.max(0, Math.min(innerWidth - 60, ev.clientX - dx)) + 'px', top: Math.max(36, Math.min(innerHeight - 30, ev.clientY - dy)) + 'px', right: 'auto', bottom: 'auto' });
    const fin = () => { removeEventListener('pointermove', bouge); removeEventListener('pointerup', fin); memoFen(); };
    addEventListener('pointermove', bouge); addEventListener('pointerup', fin);
  });

  // ------------------------------------------------------------ ce que JE fais
  function action(txt, envoi = true) { moi.action = txt; moi.actionTs = Date.now(); if (envoi) envoyer({ t: 'p' }, true); rendre(); }
  function notifier(txt, coul) {
    const d = document.createElement('div');
    d.className = 'eq-note'; d.style.borderLeftColor = coul || '#ff8a2a'; d.textContent = txt;
    document.body.appendChild(d); setTimeout(() => d.remove(), 6000);
  }
  const libelle = el => {
    const t = (el.getAttribute('title') && !el.textContent.trim() ? el.getAttribute('title') : el.textContent || '').replace(/\s+/g, ' ').trim();
    return t.length > 34 ? t.slice(0, 32) + '…' : t;
  };
  document.addEventListener('mousemove', e => {
    const r = zone().getBoundingClientRect();
    if (e.clientX < r.left || e.clientY < r.top) { souris = null; return; }
    souris = [+((e.clientX - r.left) / r.width).toFixed(4), +((e.clientY - r.top) / r.height).toFixed(4)];
    envoyer({ t: 'p' });
  }, { passive: true });
  document.addEventListener('mouseleave', () => { souris = null; envoyer({ t: 'p' }, true); });
  document.addEventListener('click', e => {
    if (e.target.closest('#eq-fen, #eq-modal')) return;
    const b = e.target.closest('button');
    if (b && !b.closest('.titlebar')) { const l = libelle(b); if (l) action(`clique « ${l} »`); }
  }, true);
  window.addEventListener('beforeunload', () => envoyer({ t: 'bye' }, true));
  setInterval(() => {                                          // presence, menage des absents, mesure du temps de reponse
    envoyer({ t: 'p', relais: 1 }, true);
    for (const id of pairs.keys()) envoyer({ t: 'ping', cible: id, e: performance.now() }, true);
    for (const [id, p] of pairs) if (Date.now() - p.vu > 20000) { pairs.delete(id); retirerCurseur(id); if (suivi === id) suivi = null; if (avec === id) avec = null; }
    rendre();
  }, 5000);

  // L'equipe de SHW 3DLAB peut apparaitre ou changer de code apres le demarrage d'Ary : on la reprend toute seule.
  async function rafraichirConfig() {
    const c = await invoke('team_get').catch(() => null);
    if (!c || (c.cle === cfg.cle && c.nom === cfg.nom)) return;
    const changeCle = c.cle !== cfg.cle;
    cfg = c; moi.nom = c.nom || moi.nom; moi.couleur = c.couleur || moi.couleur;
    if (changeCle) {
      try { client?.end(true); } catch { }
      client = null; ok = false; pairs.clear(); calque.innerHTML = ''; suivi = avec = null;
      liens.forEach(l => { try { l.pc.close(); } catch { } }); liens.clear();
      ckey = null;
      if (c.cle && c.nom) { await preparer(c.cle); connecter(); }
    }
    window.ARY?.reload?.();
    rendre();
  }
  setInterval(() => { rafraichirConfig().catch(() => { }); }, 20000);

  // ------------------------------------------------------------ demarrage
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'equipe.css'; document.head.appendChild(css);
  document.body.append(calque, fen);
  window.ARYEQ = { etat: () => ({ ok, pairs: [...pairs.values()].map(p => ({ id: p.id, nom: p.nom, vue: p.vue, date: p.date, action: p.action, direct: liens.get(p.id)?.dc?.readyState === 'open' })), suivi, avec, cfg: { nom: cfg.nom, cle: !!cfg.cle }, relais: RELAIS[relais % RELAIS.length] }), appliquer, nouvelleCle };
  (async () => {
    cfg = await invoke('team_get').catch(() => cfg);
    moi.nom = cfg.nom || '';
    moi.couleur = cfg.couleur || COULEURS[[...(cfg.nom || moi.id)].reduce((a, x) => a + x.charCodeAt(0), 0) % COULEURS.length];
    if (cfg.cle && cfg.nom) { await preparer(cfg.cle); connecter(); }
    rendre();
  })();
})();
