'use strict';
// SHW Agent Ary - interface. Tout texte venu d'une IA, d'une session MCP, d'un coequipier ou d'un flux externe
// passe par esc() ; aucune commande n'est construite a partir de ces textes.

const T = window.__TAURI__;
const invoke = (cmd, args = {}) => T.core.invoke(cmd, args);
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const state = {
  view: 'today',
  date: null,
  today: null,
  plan: { blocks: [] },
  tasks: [],
  week: null,
  board: null,
  settings: null,
  team: { nom: '', couleur: '', cle: '' },
  filter: localStorage.getItem('shw-ary-filtre') || null,
  info: null,
  rev: null,
  busy: false,
  editingTask: null,
  editingProject: null,
  pick3d: null,
  dirty: false,
};

// ---------------------------------------------------------------- petits outils

const pad = n => String(n).padStart(2, '0');
const fmtDate = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseDate = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parseDate(s); d.setDate(d.getDate() + n); return fmtDate(d); };
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const longDate = s => cap(parseDate(s).toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }));
const shortDate = s => parseDate(s).toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' });
const cur = () => state.settings?.currency || '€';
const money = v => `${(Math.round(v * 100) / 100).toLocaleString('fr-FR', { maximumFractionDigits: 2 })} ${cur()}`;
const hours = min => `${Math.floor(min / 60)} h ${pad(min % 60)}`;
const toMin = s => { const [h, m] = String(s).split(':').map(Number); return (h || 0) * 60 + (m || 0); };
const endTime = (start, dur) => { const t = toMin(start) + dur; return `${pad(Math.floor(t / 60) % 24)}:${pad(t % 60)}`; };
const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`;
const card = pid => (state.board?.cards || []).find(c => c.id === pid);
const byLabel = by => (by === 'app' || by === 'moi' || !by ? '' : by);
const STAGE_NAMES = { actif: 'Actif', idee: 'Idée', pause: 'En pause' };

const me = () => (state.team?.nom || '').trim();
const isMine = t => { const a = (t.assignee || '').trim(); return !a || !me() || a.toLowerCase() === me().toLowerCase(); };
const shownTasks = () => (state.filter === 'all' || !me() ? state.tasks : state.tasks.filter(isMine));

function teamNames() {
  const set = new Set();
  if (me()) set.add(me());
  state.tasks.forEach(t => { if (t.assignee) set.add(t.assignee); });
  (window.ARYEQ?.etat?.().pairs || []).forEach(p => { if (p.nom) set.add(p.nom); });
  return [...set];
}

function dayLabel(s) {
  if (s === state.today) return "Aujourd'hui";
  if (s === addDays(state.today, 1)) return 'Demain';
  if (s === addDays(state.today, -1)) return 'Hier';
  return cap(parseDate(s).toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' }));
}

let toastTimer = null;
function toast(msg, kind = '') {
  const t = $('toast');
  t.textContent = msg;
  t.className = `toast ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add('hidden'), 4600);
}
function showError(msg) {
  $('error-text').textContent = String(msg);
  $('error-box').classList.remove('hidden');
}
const clearError = () => $('error-box').classList.add('hidden');

function confirmBox(title, text) {
  return new Promise(resolve => {
    $('cf-title').textContent = title;
    $('cf-text').textContent = text;
    const m = $('modal-confirm');
    m.classList.remove('hidden');
    const done = v => { m.classList.add('hidden'); $('cf-yes').onclick = $('cf-no').onclick = null; resolve(v); };
    $('cf-yes').onclick = () => done(true);
    $('cf-no').onclick = () => done(false);
  });
}

function setBusy(on, text = '') {
  state.busy = on;
  ['btn-generate', 'btn-multi', 'btn-week-fill', 'btn-week-replan'].forEach(id => { $(id).disabled = on; });
  $('tb-status').textContent = on ? text : '';
  updateGenerateLabel();
}

function updateGenerateLabel() {
  const b = $('btn-generate');
  if (state.busy) { b.textContent = 'Ary planifie…'; return; }
  b.textContent = state.plan.blocks.length ? 'Replanifier le reste' : 'Générer la journée';
}

// ---------------------------------------------------------------- barre de titre et navigation

const emitNav = () => window.dispatchEvent(new CustomEvent('ary:nav', { detail: { vue: state.view, date: state.date } }));

function wireChrome() {
  const win = T.window.getCurrentWindow();
  $('tb-min').onclick = () => win.minimize();
  $('tb-max').onclick = () => win.toggleMaximize();
  $('tb-close').onclick = () => win.close();

  document.querySelectorAll('.nav-btn').forEach(b => b.addEventListener('click', () => switchView(b.dataset.view)));
  $('btn-prev').onclick = () => shift(-1);
  $('btn-next').onclick = () => shift(1);
  $('btn-today').onclick = () => { state.date = state.today; reloadCurrent(); emitNav(); };
  $('btn-generate').onclick = () => generate(state.date, true);
  $('btn-multi').onclick = openMulti;
  $('btn-new-task').onclick = () => openTask(null, { date: state.view === 'projects' ? state.today : state.date });
  $('btn-new-project').onclick = () => openProject(null);
  $('btn-week-fill').onclick = () => planRange(weekStart(), 7, true);
  $('btn-week-replan').onclick = () => planRange(weekStart(), 7, false);
  $('btn-export').onclick = exportReport;
  $('btn-settings').onclick = openSettings;
  $('error-close').onclick = clearError;
  $('flt').onchange = () => { state.filter = $('flt').value; localStorage.setItem('shw-ary-filtre', state.filter); rerender(); };
  $('update-restart').onclick = () => invoke('restart_app').catch(e => toast(String(e), 'error'));
  $('view-today').addEventListener('click', onDayClick);
  $('view-today').addEventListener('keydown', e => {
    if (e.key === 'Enter' && e.target.matches('[data-comment-input]')) onDayClick({ target: e.target.parentElement.querySelector('[data-act="send-comment"]') });
  });
  $('projects').addEventListener('click', onProjectClick);
  $('week').addEventListener('click', onWeekClick);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') ['modal-task', 'modal-multi', 'modal-settings', 'modal-project', 'modal-3d'].forEach(id => $(id).classList.add('hidden'));
  });
}

const weekStart = () => { const d = parseDate(state.date); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return fmtDate(d); };

function shift(n) {
  state.date = addDays(state.date, state.view === 'week' ? 7 * n : n);
  reloadCurrent();
  emitNav();
}

async function reloadCurrent() {
  if (state.view === 'week') return loadWeek();
  if (state.view === 'projects') return loadBoard().then(renderProjects);
  return loadDay();
}

function rerender() {
  if (state.view === 'week') renderWeek();
  else if (state.view === 'projects') renderProjects();
  else renderToday();
}

function switchView(v) {
  state.view = v;
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.view === v));
  document.querySelectorAll('.view').forEach(x => x.classList.remove('active'));
  $(`view-${v}`).classList.add('active');
  ['btn-prev', 'btn-next', 'btn-today'].forEach(id => $(id).classList.toggle('hidden', v === 'projects'));
  ['btn-week-fill', 'btn-week-replan'].forEach(id => $(id).classList.toggle('hidden', v !== 'week'));
  $('btn-new-project').classList.toggle('hidden', v !== 'projects');
  $('pill-earned').classList.toggle('hidden', v === 'week');
  $('btn-export').classList.toggle('hidden', v !== 'today');
  $('flt').classList.toggle('hidden', v === 'projects' || !me());
  if (v === 'today') loadDay();
  if (v === 'week') loadWeek();
  if (v === 'projects') loadBoard().then(renderProjects);
  emitNav();
}

// ---------------------------------------------------------------- vue du jour

async function loadTasks() {
  try { state.tasks = await invoke('get_tasks'); } catch (e) { showError(e); }
}

async function loadTeam() {
  try {
    state.team = await invoke('team_get');
    if (!state.filter) state.filter = me() ? 'mine' : 'all';
    $('flt').value = state.filter;
    $('flt').classList.toggle('hidden', state.view === 'projects' || !me());
  } catch { /* garde l'ancien */ }
}

async function loadDay() {
  try {
    state.plan = await invoke('get_day', { date: state.date });
  } catch (e) {
    state.plan = { date: state.date, blocks: [] };
    showError(e);
  }
  await loadTasks();
  renderToday();
}

function projectButtons(pid, max = 2) {
  const c = card(pid);
  if (!c) return '';
  let h = '';
  if (c.launch_label) h += `<button class="mini accent" data-act="launch" data-pid="${esc(pid)}">${esc(c.launch_label)}</button>`;
  if (c.has_location) h += `<button class="mini" data-act="dir" data-pid="${esc(pid)}">Dossier</button>`;
  c.links.slice(0, max).forEach((l, i) => { h += `<button class="mini" data-act="link" data-pid="${esc(pid)}" data-idx="${i}">${esc(l)}</button>`; });
  return h;
}

function moneyHtml(b) {
  if (b.actual_usd != null) return `<div class="block-usd real">${esc(money(b.actual_usd))}</div><div class="block-basis">encaissé (saisi)</div>`;
  if (b.estimated_usd > 0) return `<div class="block-usd">≈ ${esc(money(b.estimated_usd))}</div><div class="block-basis">${b.basis === 'mesure' ? "d'après l'historique" : 'hypothèse'}</div>`;
  return '';
}

const checkButton = done => `<button class="btn-check ${done ? 'on' : ''}" data-act="toggle"><span class="box">${done ? '✓' : ''}</span>${done ? 'Fait' : 'Marquer fait'}</button>`;

function blockHtml(b, nowMin, focusId) {
  const start = toMin(b.start);
  const isNow = state.date === state.today && !b.done && nowMin >= start && nowMin < start + b.duration_min;
  const cls = ['block', b.done ? 'done' : '', isNow ? 'now' : '', b.project_id && b.project_id === focusId ? 'focus' : ''].join(' ');
  const steps = (b.steps || []).map(s => `<li>${esc(s)}</li>`).join('');
  const tags = (b.tags || []).map(t => `<span class="tag">#${esc(t)}</span>`).join(' ');
  return `
    <div class="${cls}" data-id="${esc(b.id)}">
      <div class="block-time">${esc(b.start)}<small>→ ${esc(endTime(b.start, b.duration_min))}</small><small>${b.duration_min} min</small></div>
      <div class="block-body">
        <div class="block-title">${esc(b.title)}</div>
        <div class="block-sub"><span class="chip ${b.project_id === focusId ? 'focus' : ''}">${esc(b.project)}</span>${tags}</div>
        ${b.rationale ? `<div class="block-rationale">${esc(b.rationale)}</div>` : ''}
        ${steps ? `<ol class="block-steps">${steps}</ol>` : ''}
        ${b.notes ? `<div class="note-preview">${esc(b.notes)}</div>` : ''}
        <div class="block-notes">
          <textarea rows="3" data-notes placeholder="Ce qui a été fait, liens, résultat…">${esc(b.notes || '')}</textarea>
          <div class="nrow">
            <input type="number" step="0.01" data-actual placeholder="encaissé en ${esc(cur())}" value="${b.actual_usd ?? ''}">
            <span>Argent réellement encaissé grâce à ce bloc (vide = rien de mesuré)</span>
            <button class="mini accent" data-act="save-notes">Enregistrer</button>
          </div>
        </div>
      </div>
      <div class="block-right">
        <div class="block-money">${moneyHtml(b)}${b.stake ? `<div class="block-stake">Enjeu : ${esc(b.stake)}</div>` : ''}</div>
        ${checkButton(b.done)}
        <div class="block-actions">${b.project_id ? projectButtons(b.project_id) : ''}<button class="mini" data-act="note">Notes</button><button class="mini danger" data-act="remove" title="Retirer ce bloc du plan sans le compter comme fait">Retirer</button></div>
      </div>
    </div>`;
}

function printChip(t) {
  if (!t.machine_min) return '';
  const end = t.time ? endTime(t.time, t.duration_min + t.machine_min) : '';
  const g = t.link3d?.grams ? ` · ${Math.round(t.link3d.grams)} g` : '';
  return `<span class="chip print" title="La machine tourne seule : ce temps n'occupe personne">Impression ${esc(hours(t.machine_min))}${end ? ` · fin vers ${esc(end)}` : ''}${esc(g)}</span>`;
}

function taskHtml(t, { showDate = false } = {}) {
  const who = byLabel(t.created_by);
  const comments = (t.comments || [])
    .map(c => `<div class="comment"><b>${esc(byLabel(c.by) || 'moi')}</b> <span>${esc(c.ts.slice(5, 16).replace('T', ' '))}</span><div>${esc(c.text)}</div></div>`)
    .join('');
  const time = t.time
    ? `${esc(t.time)}<small>→ ${esc(endTime(t.time, t.duration_min))}</small><small>${t.duration_min} min</small>`
    : `<span class="no-time">Sans heure</span><small>${t.duration_min} min</small>`;
  const other = t.assignee && me() && t.assignee.toLowerCase() !== me().toLowerCase();
  return `
    <div class="block task ${t.done ? 'done' : ''} ${other ? 'other' : ''}" data-task="${esc(t.id)}">
      <div class="block-time">${time}${showDate ? `<small class="late">${esc(shortDate(t.date))}</small>` : ''}</div>
      <div class="block-body">
        <div class="block-title">${esc(t.title)}</div>
        <div class="block-sub"><span class="chip task">${t.assignee ? `Pour ${esc(t.assignee)}` : 'Tâche'}</span>${t.project ? `<span class="chip">${esc(t.project)}</span>` : ''}${printChip(t)}${who ? `<span class="tag">ajoutée par ${esc(who)}</span>` : ''}</div>
        ${t.note ? `<div class="block-rationale pre">${esc(t.note)}</div>` : ''}
        ${comments}
        <div class="comment-box"><input type="text" data-comment-input maxlength="2000" placeholder="Commentaire…"><button class="mini accent" data-act="send-comment">Ajouter</button></div>
      </div>
      <div class="block-right">
        ${checkButton(t.done)}
        <div class="block-actions">
          ${t.link3d ? '<button class="mini" data-act="open3d" title="Ouvrir SHW 3DLAB">SHW 3DLAB</button>' : ''}
          ${t.project_id ? projectButtons(t.project_id, 1) : ''}
          <button class="mini" data-act="edit">Modifier</button>
          <button class="mini" data-act="comment">Commenter</button>
          <button class="mini danger" data-act="delete">Supprimer</button>
        </div>
      </div>
    </div>`;
}

function renderToday() {
  const plan = state.plan || { blocks: [] };
  const blocks = plan.blocks || [];
  const mine = shownTasks();
  const dayTasks = mine.filter(t => t.date === state.date);
  const timed = dayTasks.filter(t => t.time);
  const untimed = dayTasks.filter(t => !t.time);
  const overdue = state.date === state.today ? mine.filter(t => !t.done && t.date < state.today) : [];
  if (state.view === 'today') {
    $('view-title').textContent = dayLabel(state.date);
    $('view-sub').textContent = longDate(state.date);
  }
  const done = blocks.filter(b => b.done);
  $('summary').textContent = plan.summary || (blocks.length ? '' : 'Pas encore de journée planifiée.');
  $('plan-meta').textContent = plan.generated_by ? `Planifié par ${plan.generated_by} le ${plan.generated_at}` : '';
  $('kpi-done').textContent = `${done.length}/${blocks.length}`;
  $('kpi-tasks').textContent = `${dayTasks.filter(t => t.done).length}/${dayTasks.length}`;
  $('kpi-time').textContent = hours(blocks.concat(dayTasks).reduce((s, b) => s + b.duration_min, 0));
  $('kpi-earned').textContent = money(done.reduce((s, b) => s + (b.actual_usd || 0), 0));
  const target = state.settings?.daily_target_usd || 0;
  $('kpi-target-box').classList.toggle('hidden', !(target > 0));
  $('kpi-target').textContent = money(target);
  updateGenerateLabel();

  const now = new Date();
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const focusId = state.board?.focus_id;
  const items = blocks.map(b => ({ at: toMin(b.start), html: blockHtml(b, nowMin, focusId) }))
    .concat(timed.map(t => ({ at: toMin(t.time), html: taskHtml(t) })))
    .sort((a, b) => a.at - b.at);
  $('blocks').innerHTML = items.map(i => i.html).join('');

  $('overdue').classList.toggle('hidden', !overdue.length);
  $('overdue').innerHTML = overdue.length ? `<h3 class="late">En retard (${overdue.length})</h3><div class="blocks">${overdue.map(t => taskHtml(t, { showDate: true })).join('')}</div>` : '';
  $('untimed').classList.toggle('hidden', !untimed.length);
  $('untimed').innerHTML = untimed.length ? `<h3>Tâches sans heure</h3><div class="blocks">${untimed.map(t => taskHtml(t)).join('')}</div>` : '';
  const none = (state.board?.cards || []).every(c => c.stage !== 'actif');
  $('empty-today').classList.toggle('hidden', blocks.length + dayTasks.length + overdue.length > 0);
  $('empty-title').textContent = none ? 'Commence par un projet' : 'Rien de planifié pour ce jour';
  $('empty-text').innerHTML = none
    ? "Ary planifie les journées sur les <strong>projets actifs</strong> de l'équipe. Crée le premier dans l'onglet <strong>Projets</strong> (ou une idée, que tu passeras en actif plus tard), ou ajoute simplement une tâche."
    : "Clique sur <strong>Générer la journée</strong> pour qu'Ary construise les blocs, ou ajoute ta propre tâche.";
}

async function onDayClick(e) {
  const el = e.target?.closest?.('[data-act]');
  if (!el) return;
  const box = el.closest('.block');
  const act = el.dataset.act;
  const taskId = box?.dataset.task;
  const task = state.tasks.find(t => t.id === taskId);
  const block = (state.plan.blocks || []).find(b => b.id === box?.dataset.id);
  try {
    if (act === 'toggle' && task) {
      await invoke('set_task_done', { id: task.id, done: !task.done });
      await loadTasks();
      renderToday();
    } else if (act === 'toggle' && block) {
      state.plan = await invoke('toggle_block', { date: state.date, blockId: block.id, done: !block.done });
      renderToday();
      refreshEarned();
    } else if (act === 'remove' && block) {
      const ok = await confirmBox('Retirer ce bloc ?', `« ${block.title} » sort du plan et ne compte pas comme fait. Une copie reste dans le journal.`);
      if (!ok) return;
      state.plan = await invoke('remove_block', { date: state.date, blockId: block.id });
      renderToday();
      refreshEarned();
      toast('Bloc retiré.', 'ok');
    } else if (act === 'edit' && task) {
      openTask(task);
    } else if (act === 'delete' && task) {
      await deleteTask(task);
    } else if (act === 'open3d') {
      toast(await invoke('link3d_open'), 'ok');
    } else if (act === 'comment' && task) {
      box.classList.toggle('commenting');
      box.querySelector('[data-comment-input]').focus();
    } else if (act === 'send-comment' && task) {
      const text = box.querySelector('[data-comment-input]').value.trim();
      if (!text) return;
      await invoke('comment_task', { id: task.id, text });
      await loadTasks();
      renderToday();
    } else if (act === 'note') {
      box.classList.toggle('editing');
    } else if (act === 'save-notes' && block) {
      const notes = box.querySelector('[data-notes]').value;
      const raw = box.querySelector('[data-actual]').value.trim();
      const actual = raw === '' ? null : Number(raw);
      if (actual !== null && !Number.isFinite(actual)) { toast('Montant illisible.', 'error'); return; }
      state.plan = await invoke('update_block_notes', { date: state.date, blockId: block.id, notes, actualUsd: actual });
      renderToday();
      refreshEarned();
      toast('Notes enregistrées.', 'ok');
    } else {
      await projectAction(act, el.dataset.pid, el.dataset.idx);
    }
  } catch (err) { toast(String(err), 'error'); }
}

async function projectAction(act, pid, idx) {
  if (act === 'launch') { await invoke('launch_project', { projectId: pid }); toast('Lancé.', 'ok'); }
  else if (act === 'dir') await invoke('open_project_dir', { projectId: pid });
  else if (act === 'link') await invoke('open_project_link', { projectId: pid, index: Number(idx) });
}

// ---------------------------------------------------------------- taches

function show3dChip() {
  const l = state.pick3d;
  $('tk-3d-chip').classList.toggle('hidden', !l);
  $('tk-3d-chip').innerHTML = l
    ? `<span>SHW 3DLAB · ${esc(l.name || l.reference)}${l.minutes ? ` · ${esc(hours(l.minutes))}` : ''}${l.grams ? ` · ${Math.round(l.grams)} g` : ''}</span><button class="mini" id="tk-3d-off" type="button">Retirer le lien</button>`
    : '';
  const off = $('tk-3d-off');
  if (off) off.onclick = () => { state.pick3d = null; show3dChip(); };
}

function openTask(task, preset = {}) {
  state.editingTask = task;
  const v = task || { title: '', date: preset.date || state.today, time: preset.time || '', duration_min: 30, project_id: '', note: '', assignee: me(), machine_min: null, link3d: null };
  $('tk-heading').textContent = task ? 'Modifier la tâche' : 'Nouvelle tâche';
  $('tk-title').value = v.title;
  $('tk-date').value = v.date;
  $('tk-time').value = v.time || '';
  $('tk-duration').value = v.duration_min;
  const cards = (state.board?.cards || []);
  $('tk-project').innerHTML = '<option value="">Aucun projet</option>' + cards.map(c => `<option value="${esc(c.id)}">${esc(c.name)}${c.stage !== 'actif' ? ` (${esc((STAGE_NAMES[c.stage] || '').toLowerCase())})` : ''}</option>`).join('');
  $('tk-project').value = cards.some(c => c.id === v.project_id) ? v.project_id : '';
  $('tk-note').value = v.note || '';
  $('tk-assignee').value = v.assignee || '';
  $('tk-names').innerHTML = teamNames().map(n => `<option value="${esc(n)}"></option>`).join('');
  $('tk-assignee-row').classList.toggle('hidden', !me());
  $('tk-machine').value = v.machine_min || '';
  state.pick3d = v.link3d ? { kind: v.link3d.kind, reference: v.link3d.reference, name: v.link3d.name, minutes: v.link3d.minutes, grams: v.link3d.grams } : null;
  $('tk-retrait').checked = !task;
  show3dChip();
  $('tk-error').textContent = '';
  $('tk-delete').classList.toggle('hidden', !task);
  $('modal-task').classList.remove('hidden');
  $('tk-title').focus();
}

async function saveTask() {
  const machine = parseInt($('tk-machine').value, 10) || null;
  const input = {
    title: $('tk-title').value,
    date: $('tk-date').value,
    time: $('tk-time').value || null,
    duration_min: parseInt($('tk-duration').value, 10) || 30,
    project: $('tk-project').value || null,
    note: $('tk-note').value,
    assignee: $('tk-assignee').value.trim() || null,
    machine_min: machine,
    link3d: state.pick3d ? { kind: state.pick3d.kind, reference: state.pick3d.reference, name: state.pick3d.name || '', minutes: state.pick3d.minutes ?? null, grams: state.pick3d.grams ?? null } : null,
  };
  try {
    const t = state.editingTask
      ? await invoke('update_task', { id: state.editingTask.id, input })
      : await invoke('add_task', { input });
    let extra = '';
    // Une impression qui se termine dans la journee : la tache « retirer la piece » se cree toute seule.
    if (!state.editingTask && $('tk-retrait').checked && t.machine_min && t.time) {
      const end = toMin(t.time) + t.duration_min + t.machine_min;
      if (end < 24 * 60) {
        await invoke('add_task', { input: {
          title: `Retirer la pièce : ${t.title}`, date: t.date, time: endTime(t.time, t.duration_min + t.machine_min), duration_min: 15,
          project: t.project_id || null, assignee: t.assignee || null, note: `Fin de l'impression prévue vers ${endTime(t.time, t.duration_min + t.machine_min)}.`,
        } });
        extra = ` « Retirer la pièce » ajoutée à ${endTime(t.time, t.duration_min + t.machine_min)}.`;
      } else extra = " L'impression finit après minuit : pense à noter le retrait demain.";
    }
    $('modal-task').classList.add('hidden');
    toast(`Tâche enregistrée pour ${dayLabel(t.date).toLowerCase()}${t.time ? ` à ${t.time}` : ''}.${extra}`, 'ok');
    await afterTaskChange();
  } catch (e) { $('tk-error').textContent = String(e); }
}

async function deleteTask(task) {
  const ok = await confirmBox('Supprimer cette tâche ?', `« ${task.title} » sera retirée de l'agenda de toute l'équipe. Une copie reste dans le journal de ce PC.`);
  if (!ok) return;
  try {
    await invoke('delete_task', { id: task.id });
    $('modal-task').classList.add('hidden');
    toast('Tâche supprimée.', 'ok');
    await afterTaskChange();
  } catch (e) { toast(String(e), 'error'); }
}

async function afterTaskChange() {
  await loadTasks();
  if (state.view === 'week') renderWeek();
  else if (state.view === 'today') renderToday();
  else loadBoard().then(renderProjects);
}

// ---- choisir une impression deja tranchee dans SHW 3DLAB (lecture seule)
async function open3dPicker() {
  $('modal-3d').classList.remove('hidden');
  $('m3-list').innerHTML = '';
  $('m3-state').textContent = 'Connexion à SHW 3DLAB…';
  $('m3-open').classList.add('hidden');
  try {
    const st = await invoke('link3d_status');
    if (!st.running) {
      $('m3-state').textContent = st.detail || 'SHW 3DLAB ne tourne pas.';
      $('m3-open').classList.remove('hidden');
      $('m3-open').textContent = st.installed ? 'Lancer SHW 3DLAB' : 'Ouvrir';
      $('m3-open').disabled = !st.installed && !st.url;
      return;
    }
    const list = await invoke('link3d_impressions');
    if (!list.length) { $('m3-state').textContent = "Aucune impression tranchée pour l'instant : prépare un plateau dans SHW 3DLAB (onglet Imprimer) puis reviens ici."; return; }
    $('m3-state').textContent = `${plural(list.length, 'impression tranchée', 'impressions tranchées')} dans SHW 3DLAB, de la plus récente à la plus ancienne.`;
    $('m3-list').innerHTML = list.map((i, k) => `
      <button class="m3-row" data-k="${k}" type="button">
        <b>${esc(i.nom || `${i.plateau}`)} <small>· ${esc(i.job.slice(0, 6))}</small></b>
        <span>${i.minutes ? esc(hours(i.minutes)) : 'durée inconnue'}${i.grammes ? ` · ${Math.round(i.grammes)} g` : ''} · ${esc(i.qualite || '')} · ${esc(new Date(i.date * 1000).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }))}</span>
      </button>`).join('');
    $('m3-list').onclick = e => {
      const r = e.target.closest('[data-k]'); if (!r) return;
      const i = list[Number(r.dataset.k)];
      state.pick3d = { kind: 'impression', reference: `${i.job}/${i.plateau}_${i.qualite}`, name: i.nom || i.plateau, minutes: i.minutes, grams: i.grammes };
      if (i.minutes) $('tk-machine').value = i.minutes;
      if (!$('tk-title').value.trim()) $('tk-title').value = `Lancer l'impression : ${state.pick3d.name}`;
      if ($('tk-duration').value === '' || Number($('tk-duration').value) < 10) $('tk-duration').value = 15;
      show3dChip();
      $('modal-3d').classList.add('hidden');
    };
  } catch (e) {
    $('m3-state').textContent = String(e);
    $('m3-open').classList.remove('hidden');
  }
}

function wireTasks() {
  $('tk-save').onclick = saveTask;
  $('tk-cancel').onclick = () => $('modal-task').classList.add('hidden');
  $('tk-delete').onclick = () => deleteTask(state.editingTask);
  $('tk-title').addEventListener('keydown', e => { if (e.key === 'Enter') saveTask(); });
  $('tk-pick3d').onclick = open3dPicker;
  $('m3-close').onclick = () => $('modal-3d').classList.add('hidden');
  $('m3-retry').onclick = open3dPicker;
  $('m3-open').onclick = async () => {
    try { toast(await invoke('link3d_open'), 'ok'); setTimeout(open3dPicker, 6000); } catch (e) { $('m3-state').textContent = String(e); }
  };
  $('mu-cancel').onclick = () => $('modal-multi').classList.add('hidden');
  $('mu-go').onclick = () => {
    $('modal-multi').classList.add('hidden');
    const empty = document.querySelector('input[name="mu-mode"]:checked').value === 'empty';
    planRange($('mu-date').value || state.today, parseInt($('mu-days').value, 10), empty);
  };
}

function openMulti() {
  $('mu-date').value = state.date > state.today ? state.date : state.today;
  $('mu-date').min = state.today;
  $('modal-multi').classList.remove('hidden');
}

// ---------------------------------------------------------------- planification

async function generate(date, ask) {
  if (state.busy) return;
  clearError();
  let plan = state.plan;
  if (date !== state.date) {
    try { plan = await invoke('get_day', { date }); } catch { plan = { blocks: [] }; }
  }
  const pending = plan.blocks.filter(b => !b.done).length;
  const kept = plan.blocks.length - pending;
  if (ask && pending > 0) {
    const ok = await confirmBox(
      'Replanifier cette journée ?',
      `${plural(pending, 'bloc non fait sera remplacé', 'blocs non faits seront remplacés')}. ${kept ? `${plural(kept, 'bloc déjà fait est gardé', 'blocs déjà faits sont gardés')}.` : ''} Tes tâches ne changent pas.`,
    );
    if (!ok) return;
  }
  setBusy(true, 'Ary planifie…');
  try {
    const p = await invoke('generate_day', { date });
    state.date = date;
    state.plan = p;
    if (state.view !== 'today') switchView('today'); else { await loadTasks(); renderToday(); }
    toast(`Journée planifiée par ${p.generated_by}.`, 'ok');
  } catch (e) {
    const msg = String(e);
    if (msg.includes('JOURNEE_FINIE')) {
      setBusy(false);
      toast("La plage de ce jour est terminée : je planifie le suivant.");
      return generate(addDays(date, 1), ask);
    }
    showError(msg);
  } finally {
    setBusy(false);
  }
}

async function planRange(start, days, onlyEmpty) {
  if (state.busy) return;
  clearError();
  const first = start < state.today ? state.today : start;
  const count = start < state.today ? days - Math.round((parseDate(state.today) - parseDate(start)) / 86400000) : days;
  if (count < 1) { toast('Cette semaine est passée.', 'error'); return; }
  if (!onlyEmpty) {
    const ok = await confirmBox(
      `Replanifier ${plural(count, 'jour', 'jours')} ?`,
      'Les blocs non faits de ces jours seront remplacés. Les blocs faits et tes tâches sont gardés.',
    );
    if (!ok) return;
  }
  setBusy(true, 'Ary planifie…');
  try {
    const res = await invoke('generate_range', { date: first, days: count, onlyEmpty });
    const n = s => res.filter(r => r.status === s).length;
    toast([
      plural(n('planifié'), 'jour planifié', 'jours planifiés'),
      n('gardé') ? plural(n('gardé'), 'gardé', 'gardés') : '',
      n('ignoré') ? plural(n('ignoré'), 'ignoré', 'ignorés') : '',
      n('échec') ? plural(n('échec'), 'échec', 'échecs') : '',
    ].filter(Boolean).join(', ') + '.', n('échec') ? 'error' : 'ok');
    const failed = res.filter(r => r.status === 'échec');
    if (failed.length) showError(failed.map(r => `${r.date} : ${r.detail}`).join('\n\n'));
    state.date = first;
    switchView('week');
  } catch (e) {
    showError(e);
  } finally {
    setBusy(false);
  }
}

async function exportReport() {
  try {
    const p = await invoke('export_report', { date: state.date });
    toast(`Rapport écrit : ${p}`, 'ok');
  } catch (e) { toast(String(e), 'error'); }
}

// ---------------------------------------------------------------- vue Semaine (7 jours x 12 heures)

async function loadWeek() {
  try {
    state.week = await invoke('get_week', { date: state.date });
    await loadTasks();
    renderWeek();
  } catch (e) { showError(e); }
}

function renderWeek() {
  const days = state.week || [];
  if (!days.length) return;
  $('view-title').textContent = 'Semaine';
  $('view-sub').textContent = `Du ${longDate(days[0].date).toLowerCase()} au ${longDate(days[6].date).toLowerCase()}`;
  const names = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim'];
  const firstHour = Math.max(0, Math.min(12, Math.floor(toMin(state.settings?.day_start || '09:00') / 60) - 1));
  const focusId = state.board?.focus_id;
  const tasks = shownTasks();
  const rowOf = time => Math.min(firstHour + 11, Math.max(firstHour, Math.floor(toMin(time) / 60)));
  const taskChip = t => `<div class="wblock wtask ${t.done ? 'done' : ''}" data-wtask="${esc(t.id)}" title="${esc(`${t.time || 'Sans heure'} · ${t.title} (${t.duration_min} min)${t.assignee ? ` · pour ${t.assignee}` : ''}${t.machine_min ? ` · impression ${hours(t.machine_min)}` : ''}`)}">${t.time ? `${esc(t.time)} ` : ''}${esc(t.title)}</div>`;

  let html = '<div class="cell corner"></div>';
  days.forEach((d, i) => {
    const dt = tasks.filter(t => t.date === d.date);
    const total = d.blocks.length + dt.length;
    const done = d.blocks.filter(b => b.done).length + dt.filter(t => t.done).length;
    const dd = parseDate(d.date);
    html += `<div class="cell h ${d.date === state.today ? 'today' : ''}" data-day="${esc(d.date)}"><b>${names[i]} ${dd.getDate()}/${dd.getMonth() + 1}</b><small>${total ? `${done}/${total} faits` : '—'}</small></div>`;
  });
  html += '<div class="cell hr">Sans heure</div>';
  days.forEach(d => {
    html += `<div class="cell" data-new="${esc(d.date)}">${tasks.filter(t => t.date === d.date && !t.time).map(taskChip).join('')}</div>`;
  });
  for (let r = 0; r < 12; r++) {
    const h = firstHour + r;
    html += `<div class="cell hr">${pad(h)}:00</div>`;
    days.forEach(d => {
      const items = d.blocks.filter(b => rowOf(b.start) === h).map(b => ({
        at: toMin(b.start),
        html: `<div class="wblock ${b.done ? 'done' : ''} ${b.project_id === focusId ? 'focus' : ''}" data-day="${esc(d.date)}" title="${esc(`${b.start} · ${b.title} (${b.project}, ${b.duration_min} min)`)}">${esc(b.start)} ${esc(b.title)}</div>`,
      })).concat(tasks.filter(t => t.date === d.date && t.time && rowOf(t.time) === h).map(t => ({ at: toMin(t.time), html: taskChip(t) })));
      items.sort((a, b) => a.at - b.at);
      html += `<div class="cell" data-new="${esc(d.date)}" data-hour="${pad(h)}:00">${items.map(i => i.html).join('')}</div>`;
    });
  }
  $('week').innerHTML = html;
}

function onWeekClick(e) {
  const task = e.target.closest('[data-wtask]');
  if (task) {
    const t = state.tasks.find(x => x.id === task.dataset.wtask);
    if (t) openTask(t);
    return;
  }
  const day = e.target.closest('[data-day]');
  if (day) { state.date = day.dataset.day; switchView('today'); return; }
  const cell = e.target.closest('[data-new]');
  if (cell) openTask(null, { date: cell.dataset.new, time: cell.dataset.hour || '' });
}

// ---------------------------------------------------------------- vue Projets

async function loadBoard() {
  try {
    state.board = await invoke('get_projects');
  } catch (e) {
    state.board = state.board || { cards: [], earned_total: 0, focus_id: '', focus_share: 0.6 };
    showError(e);
  }
  renderSide();
}

function renderSide() {
  const b = state.board;
  const f = b ? card(b.focus_id) : null;
  $('side-focus').innerHTML = f
    ? `<div class="lbl">Projet focal</div><div class="val">${esc(f.name)}</div><div>environ ${Math.round((b.focus_share || 0.6) * 100)} % du temps</div>`
    : '';
  const n = b?.done_blocks_total || 0;
  $('pill-earned').innerHTML = b ? `Encaissé saisi : <b>${esc(money(b.earned_total || 0))}</b> · ${plural(n, 'bloc fait', 'blocs faits')}` : '';
}

async function refreshEarned() {
  try { state.board = await invoke('get_projects'); renderSide(); } catch { /* garde l'ancien */ }
}

function projectCard(p) {
  const measured = typeof p.measured_value === 'number'
    ? `<div class="v ${p.measured_value >= 0 ? 'pos' : 'neg'}">${p.measured_value >= 0 ? '+' : ''}${esc(p.measured_value.toLocaleString('fr-FR', { maximumFractionDigits: 2 }))} ${esc(p.measured_unit)}</div>`
    : '<div class="v na">à mesurer</div>';
  const earned = p.earned_blocks > 0 ? `<div class="v pos">${esc(money(p.earned_usd))}</div>` : '<div class="v na">rien de saisi</div>';
  const links = p.links.map((l, i) => `<button class="mini" data-act="link" data-pid="${esc(p.id)}" data-idx="${i}">${esc(l)}</button>`).join('');
  const facts = [
    p.tasks_pending ? plural(p.tasks_pending, 'tâche à faire', 'tâches à faire') : '',
    p.done_blocks ? `${plural(p.done_blocks, 'bloc fait', 'blocs faits')} · ${hours(p.done_minutes)}` : '',
  ].filter(Boolean).join(' · ');
  return `
    <div class="pcard ${p.focus ? 'focus' : ''} stage-${esc(p.stage)}">
      <div class="pcard-head"><span class="kind">${esc(p.kind || 'projet')}</span><span>${p.focus ? '<span class="badge">Focal</span> ' : ''}<span class="stage">${esc(STAGE_NAMES[p.stage] || p.stage)}</span></span></div>
      <h3>${esc(p.name)}</h3>
      ${p.status ? `<div class="status">${esc(p.status)}</div>` : ''}
      <div class="nums">
        <div class="num">${measured}<div class="l">résultat mesuré</div></div>
        <div class="num">${earned}<div class="l">encaissé (journal)</div></div>
      </div>
      ${typeof p.measured_value === 'number' ? `<div class="small">${esc(p.measured_note)}</div>` : ''}
      ${facts ? `<div class="small">${esc(facts)}</div>` : ''}
      <div class="actions">
        ${p.launch_label ? `<button class="mini accent" data-act="launch" data-pid="${esc(p.id)}">${esc(p.launch_label)}</button>` : ''}
        ${p.has_location ? `<button class="mini" data-act="dir" data-pid="${esc(p.id)}">Dossier</button>` : ''}
        ${links}
        ${p.stage === 'actif' && !p.focus ? `<button class="mini" data-act="focus" data-pid="${esc(p.id)}">Mettre en focus</button>` : ''}
        ${p.stage === 'idee' ? `<button class="mini accent" data-act="activate" data-pid="${esc(p.id)}">Passer en actif</button>` : ''}
        <button class="mini" data-act="edit-project" data-pid="${esc(p.id)}">Modifier</button>
      </div>
    </div>`;
}

function renderProjects() {
  $('view-title').textContent = 'Projets et idées';
  $('view-sub').textContent = 'Partagés avec l\'équipe · Ary planifie sur les projets actifs';
  const cards = state.board?.cards || [];
  const c = $('projects');
  if (!cards.length) {
    c.innerHTML = '<div class="empty"><div class="big">Aucun projet pour l\'instant</div><p>Crée le premier avec <strong>+ Projet / idée</strong>. Une idée est gardée sans être planifiée ; un projet actif est celui sur lequel Ary construit les journées.</p></div>';
    return;
  }
  const groups = [['actif', 'Projets actifs'], ['pause', 'En pause'], ['idee', 'Idées']];
  c.innerHTML = groups.map(([stage, title]) => {
    const list = cards.filter(p => p.stage === stage);
    return list.length ? `<h3 class="grp">${title} <span>${list.length}</span></h3><div class="pgrid">${list.map(projectCard).join('')}</div>` : '';
  }).join('');
}

async function onProjectClick(e) {
  const el = e.target.closest('[data-act]');
  if (!el) return;
  try {
    if (el.dataset.act === 'focus') {
      state.board = await invoke('set_focus', { projectId: el.dataset.pid });
      renderSide();
      renderProjects();
      toast('Projet focal changé. La prochaine journée en tiendra compte.', 'ok');
    } else if (el.dataset.act === 'edit-project') {
      openProject(card(el.dataset.pid));
    } else if (el.dataset.act === 'activate') {
      const p = card(el.dataset.pid);
      state.board = await invoke('update_project', { id: p.id, input: inputFromRaw(p.raw, { stage: 'actif' }) });
      renderSide();
      renderProjects();
      toast(`« ${p.name} » est actif : Ary planifie dessus.`, 'ok');
    } else {
      await projectAction(el.dataset.act, el.dataset.pid, el.dataset.idx);
    }
  } catch (err) { toast(String(err), 'error'); }
}

function inputFromRaw(r, over = {}) {
  return {
    name: r.name, kind: r.kind, stage: r.stage, status: r.status, links: r.links || [],
    location: r.location || null, launch_command: r.launch?.command || null, measured: r.measured || null, ...over,
  };
}

function openProject(p) {
  state.editingProject = p;
  const r = p?.raw || { name: '', kind: '', stage: 'idee', status: '', links: [], location: '', launch: null, measured: null };
  $('pj-heading').textContent = p ? 'Modifier le projet' : 'Nouveau projet ou idée';
  $('pj-name').value = r.name;
  $('pj-kind').value = r.kind || '';
  $('pj-stage').value = r.stage || 'idee';
  $('pj-status').value = r.status || '';
  $('pj-links').value = (r.links || []).map(l => `${l.label} | ${l.url}`).join('\n');
  $('pj-location').value = r.location || '';
  $('pj-launch').value = r.launch?.command || '';
  $('pj-mvalue').value = r.measured?.value ?? '';
  $('pj-munit').value = r.measured?.unit || '';
  $('pj-mdate').value = r.measured?.as_of || '';
  $('pj-msource').value = r.measured?.source || '';
  $('pj-error').textContent = '';
  $('pj-delete').classList.toggle('hidden', !p);
  $('modal-project').classList.remove('hidden');
  $('pj-name').focus();
}

function projectInput() {
  const links = $('pj-links').value.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
    const i = l.indexOf('|');
    return i < 0 ? { label: '', url: l } : { label: l.slice(0, i).trim(), url: l.slice(i + 1).trim() };
  });
  const mv = $('pj-mvalue').value.trim();
  return {
    name: $('pj-name').value,
    kind: $('pj-kind').value,
    stage: $('pj-stage').value,
    status: $('pj-status').value,
    links,
    location: $('pj-location').value.trim() || null,
    launch_command: $('pj-launch').value.trim() || null,
    measured: mv === '' ? null : { value: Number(mv), unit: $('pj-munit').value, as_of: $('pj-mdate').value, source: $('pj-msource').value },
  };
}

async function saveProject() {
  try {
    const input = projectInput();
    if (input.measured && !Number.isFinite(input.measured.value)) throw new Error('Résultat mesuré illisible.');
    state.board = state.editingProject
      ? await invoke('update_project', { id: state.editingProject.id, input })
      : await invoke('add_project', { input });
    $('modal-project').classList.add('hidden');
    renderSide();
    renderProjects();
    toast(state.editingProject ? 'Projet enregistré.' : 'Projet créé : il apparaît aussi chez ton équipe.', 'ok');
  } catch (e) { $('pj-error').textContent = String(e); }
}

async function deleteProject() {
  const p = state.editingProject;
  if (!p) return;
  const ok = await confirmBox('Supprimer ce projet ?', `« ${p.name} » disparaît de la liste de toute l'équipe. Les tâches qui le citent gardent son nom.`);
  if (!ok) return;
  try {
    state.board = await invoke('delete_project', { id: p.id });
    $('modal-project').classList.add('hidden');
    renderSide();
    renderProjects();
    toast('Projet supprimé.', 'ok');
  } catch (e) { $('pj-error').textContent = String(e); }
}

// ---------------------------------------------------------------- reglages

const PROVIDER_NAMES = { 'ollama-cloud': 'Ollama Cloud', google: 'Google Gemini', openrouter: 'OpenRouter', anthropic: 'Anthropic' };

function renderKeys() {
  $('st-keys').innerHTML = (state.settings.keys || []).map(k => `
    <div class="key-row">
      <div><div class="who">${esc(PROVIDER_NAMES[k.provider] || k.provider)}</div><div class="src ${k.present ? 'ok' : 'ko'}">${esc(k.source)}</div></div>
      <input type="password" data-key="${esc(k.provider)}" placeholder="${k.present ? 'laisser vide pour garder' : 'coller une clé'}" autocomplete="off">
    </div>`).join('');
}

async function openSettings() {
  try { state.settings = await invoke('get_settings'); } catch (e) { showError(e); return; }
  const s = state.settings;
  $('st-chain').value = s.chain.join('\n');
  $('st-start').value = s.day_start;
  $('st-end').value = s.day_end;
  $('st-work').value = s.work_minutes;
  $('st-blocks').value = s.max_blocks;
  $('st-target').value = s.daily_target_usd;
  $('st-currency').value = s.currency;
  $('st-3d-url').value = s.link3d_url;
  $('st-note').value = s.note || '';
  $('st-auto').checked = !!s.auto_generate;
  $('st-error').textContent = '';
  $('st-test-results').innerHTML = '';
  $('st-test-state').textContent = '';
  $('st-3d-state').textContent = '';
  renderKeys();
  $('st-paths').innerHTML = `Données : <code>${esc(state.info.data_dir)}</code> · version ${esc(state.info.version)}<br>Serveur MCP pour les sessions Claude : <code>${esc(state.info.mcp_path)}</code>`;
  $('modal-settings').classList.remove('hidden');
}

function settingsInput() {
  const newKeys = {};
  document.querySelectorAll('#st-keys [data-key]').forEach(i => { if (i.value.trim()) newKeys[i.dataset.key] = i.value.trim(); });
  return {
    chain: $('st-chain').value.split('\n').map(l => l.trim()).filter(Boolean),
    day_start: $('st-start').value || '09:00',
    day_end: $('st-end').value || '19:00',
    work_minutes: parseInt($('st-work').value, 10) || 480,
    max_blocks: parseInt($('st-blocks').value, 10) || 10,
    daily_target_usd: parseFloat($('st-target').value) || 0,
    currency: $('st-currency').value,
    link3d_url: $('st-3d-url').value,
    note: $('st-note').value,
    auto_generate: $('st-auto').checked,
    new_keys: newKeys,
  };
}

async function saveSettings() {
  try {
    state.settings = await invoke('save_settings', { input: settingsInput() });
    state.info = await invoke('app_info');
    return true;
  } catch (e) {
    $('st-error').textContent = String(e);
    return false;
  }
}

function wireSettings() {
  $('st-cancel').onclick = () => $('modal-settings').classList.add('hidden');
  $('st-save').onclick = async () => {
    if (await saveSettings()) {
      $('modal-settings').classList.add('hidden');
      toast('Réglages enregistrés.', 'ok');
      reloadCurrent();
    }
  };
  $('st-test').onclick = async () => {
    if (!(await saveSettings())) return;
    renderKeys();
    $('st-test').disabled = true;
    $('st-test-state').textContent = 'Test en cours (un petit message par IA)…';
    try {
      const res = await invoke('test_chain');
      $('st-test-results').innerHTML = res.map(r => `<li><span class="${r.ok ? 'ok' : 'ko'}">${r.ok ? '✓' : '✗'}</span><span>${esc(r.step)} <span class="d">· ${r.ms} ms · ${esc(r.detail)}</span></span></li>`).join('');
      $('st-test-state').textContent = `${res.filter(r => r.ok).length}/${res.length} répondent.`;
    } catch (e) { $('st-test-state').textContent = String(e); }
    $('st-test').disabled = false;
  };
  $('st-3d-test').onclick = async () => {
    if (!(await saveSettings())) return;
    $('st-3d-state').textContent = 'Recherche de SHW 3DLAB…';
    try {
      const st = await invoke('link3d_status');
      $('st-3d-state').textContent = st.running ? `Connecté : ${st.detail}` : st.detail;
    } catch (e) { $('st-3d-state').textContent = String(e); }
  };
  $('st-open-sources').onclick = () => invoke('open_data', { what: 'sources' }).catch(e => toast(String(e), 'error'));
  $('st-open-journal').onclick = () => invoke('open_data', { what: 'journal' }).catch(e => toast(String(e), 'error'));
  $('st-open-prompt').onclick = () => invoke('open_data', { what: 'prompt' }).catch(() => toast("Aucune consigne envoyée pour l'instant.", 'error'));
}

// ---------------------------------------------------------------- rafraichissement

// Vrai quand une saisie est en cours : on ne redessine pas sous les doigts.
function typing() {
  if ([...document.querySelectorAll('.modal')].some(m => !m.classList.contains('hidden'))) return true;
  if (document.querySelector('.block.editing, .block.commenting')) return true;
  return false;
}

async function poll() {
  const rev = await invoke('revision').catch(() => null);
  if (rev === null || typing()) return;
  if (rev === state.rev && !state.dirty) return;
  const first = state.rev === null;
  state.rev = rev;
  if (first && !state.dirty) return;
  state.dirty = false;
  await loadTeam();
  await loadBoard();
  if (state.view === 'week') await loadWeek();
  else if (state.view === 'today') await loadDay();
  else renderProjects();
}

// ---------------------------------------------------------------- interface pour l'equipe (equipe.js)

window.ARY = {
  nav(vue, date) {
    if (date && vue !== 'projects') state.date = date;
    switchView(['today', 'week', 'projects'].includes(vue) ? vue : 'today');
  },
  async reload() { if (typing()) { state.dirty = true; return; } await loadTeam(); await loadBoard(); await reloadCurrent(); },
  get vue() { return state.view; },
};

// ---------------------------------------------------------------- demarrage

function checkUpdate() {
  const i = state.info;
  const newer = i.installed_version && i.installed_version !== i.version;
  $('update-bar').classList.toggle('hidden', !newer);
  if (newer) $('update-text').textContent = `Une nouvelle version d'Ary (${i.installed_version}) est installée. Tu utilises encore la ${i.version}.`;
}

async function boot() {
  wireChrome();
  wireSettings();
  wireTasks();
  $('pj-save').onclick = saveProject;
  $('pj-cancel').onclick = () => $('modal-project').classList.add('hidden');
  $('pj-delete').onclick = deleteProject;
  T.event.listen('ary-progress', e => { if (state.busy) $('tb-status').textContent = String(e.payload); });

  state.info = await invoke('app_info');
  state.today = state.info.today;
  state.settings = await invoke('get_settings');
  await loadTeam();
  await loadBoard();
  await poll();
  checkUpdate();

  let date = state.today;
  let plan = await invoke('get_day', { date }).catch(() => ({ date, blocks: [] }));
  if (!plan.blocks.length && state.info.plan_date !== state.today) {
    date = state.info.plan_date;
    plan = await invoke('get_day', { date }).catch(() => ({ date, blocks: [] }));
  }
  state.date = date;
  state.plan = plan;
  await loadTasks();
  renderToday();
  emitNav();

  const hasActive = (state.board?.cards || []).some(c => c.stage === 'actif');
  if (!plan.blocks.length && state.settings.auto_generate && hasActive) {
    if (state.settings.keys.some(k => k.present)) generate(date, false);
    else showError("Aucune clé d'IA trouvée sur ce PC. Ouvre Réglages et colle une clé (Ollama Cloud, Gemini ou Anthropic).");
  }

  setInterval(() => { if (!state.busy) poll(); }, 3000);
  setInterval(async () => {
    const info = await invoke('app_info').catch(() => null);
    if (info) { state.info = info; checkUpdate(); }
    if (info && info.today !== state.today) state.today = info.today;
    if (state.view === 'today' && !typing()) renderToday();
  }, 60000);
}

boot().catch(e => showError(e));
