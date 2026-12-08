'use strict';

const $ = (s, root = document) => root.querySelector(s);
const state = { user: null, config: {}, refs: [], run: null, pollTimer: null, history: { offset: 0 }, admin: { offset: 0 } };
const PAGE = 20;

// ---------- API connection ----------

const store = {
  get: k => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* private mode */ } },
};
const apiBase = () => (store.get('studio.api') || window.STUDIO_API_URL || '').replace(/\/+$/, '');
const abs = path => path ? (/^https?:/.test(path) ? path : apiBase() + path) : '';

async function api(path, { method, json, form } = {}) {
  method = method || (json !== undefined || form ? 'POST' : 'GET');
  const headers = {};
  const token = store.get('studio.token');
  if (token) headers.Authorization = `Bearer ${token}`;
  let body;
  if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
  if (form) body = form;
  let res;
  try {
    res = await fetch(apiBase() + path, { method, headers, body });
  } catch {
    throw new Error(`Can't reach the API at ${apiBase() || location.origin}. Is the server running?`);
  }
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    if (res.status === 401 && state.user) signedOut();
    const d = data && data.detail;
    throw new Error(d ? (Array.isArray(d) ? d.map(x => x.msg).join('; ') : d) : `Request failed (${res.status})`);
  }
  return data;
}

// Build DOM safely (text is never parsed as HTML).
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat(Infinity)) if (c !== null && c !== undefined && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}

const fmt = iso => iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—';
const secs = ms => ms == null ? '' : `${(ms / 1000).toFixed(1)}s`;
const STATUS = {
  created: 'Created', prompt_refined: 'Refined', prompt_edited: 'Edited', prompt_composed: 'Not refined',
  refine_failed: 'Refine failed', image_generated: 'Image generated',
};
const FIELD_LABELS = {
  '': 'Reference', location: 'Location', model_notes: 'Model', mood: 'Mood', pose: 'Pose',
  lighting: 'Lighting', clothing_requirements: 'Clothing', avoid: 'Avoid',
};
function debounce(fn, ms = 300) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// ---------- Routing ----------

function show(view) {
  document.querySelectorAll('.view').forEach(v => v.hidden = v.id !== `view-${view}`);
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('active', a.dataset.view === view));
}

function route() {
  const signedIn = !!state.user;
  $('#nav').hidden = !signedIn;
  $('#who').hidden = !signedIn;
  if (!signedIn) return show('auth');
  $('#who-email').textContent = `${state.user.email} · ${state.user.role}`;
  $('#nav-admin').hidden = state.user.role !== 'admin';
  let view = location.hash.slice(1) || 'studio';
  if (view === 'admin' && state.user.role !== 'admin') view = 'studio';
  if (!['studio', 'history', 'admin'].includes(view)) view = 'studio';
  show(view);
  if (view === 'history') loadHistory(true);
  if (view === 'admin') loadAdmin(true);
}
window.addEventListener('hashchange', route);

// ---------- Auth ----------

let authMode = 'login';
function setAuthMode(mode) {
  authMode = mode;
  document.querySelectorAll('[data-auth]').forEach(b => b.classList.toggle('active', b.dataset.auth === mode));
  const reg = mode === 'register';
  $('#confirm-row').hidden = !reg;
  $('#pw-hint').hidden = !reg;
  $('#form-auth').password.autocomplete = reg ? 'new-password' : 'current-password';
  $('#auth-submit').textContent = reg ? 'Create account' : 'Sign in';
  $('#auth-error').textContent = '';
}
document.querySelectorAll('[data-auth]').forEach(b => b.addEventListener('click', () => setAuthMode(b.dataset.auth)));

$('#form-auth').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, err = $('#auth-error');
  err.textContent = '';
  if (authMode === 'register' && f.password.value !== f.confirm.value) { err.textContent = 'Passwords do not match.'; return; }
  $('#auth-submit').disabled = true;
  try {
    const res = await api(`/api/v1/auth/${authMode}`, { json: { email: f.email.value, password: f.password.value } });
    store.set('studio.token', res.access_token);
    state.user = res.user;
    f.reset();
    location.hash = '#studio';
    route();
  } catch (ex) { err.textContent = ex.message; }
  finally { $('#auth-submit').disabled = false; }
});

function signedOut() {
  store.set('studio.token', null);
  state.user = null;
  stopPolling();
  state.run = null;
  renderRun();
  setAuthMode('login');
  route();
}

$('#btn-logout').addEventListener('click', async () => {
  try { await api('/api/v1/auth/logout', { method: 'POST' }); } catch { /* ignore */ }
  signedOut();
});

$('#btn-password').addEventListener('click', () => { $('#pw-error').textContent = ''; $('#form-pw').reset(); $('#pw-dialog').showModal(); });
$('#form-pw').addEventListener('submit', async e => {
  if (e.submitter && e.submitter.value === 'cancel') return;
  e.preventDefault();
  const f = e.target;
  try {
    const res = await api('/api/v1/auth/password', { json: { current_password: f.current.value, new_password: f.new.value } });
    store.set('studio.token', res.access_token);
    $('#pw-dialog').close();
  } catch (ex) { $('#pw-error').textContent = ex.message; }
});

// API server setting (needed when the page is on GitHub Pages)
function renderServer() {
  $('#server-label').textContent = apiBase() || 'this site';
  $('#form-server').url.value = store.get('studio.api') || '';
  $('#docs-link').href = `${apiBase()}/docs`;
}
$('#form-server').addEventListener('submit', async e => {
  e.preventDefault();
  const url = e.target.url.value.trim().replace(/\/+$/, '');
  const status = $('#server-status');
  status.textContent = '';
  store.set('studio.api', url || null);
  renderServer();
  try { await loadConfig(); status.className = 'ok'; status.textContent = 'Connected.'; }
  catch (ex) { status.className = 'error'; status.textContent = ex.message; }
});
$('#server-reset').addEventListener('click', () => { store.set('studio.api', null); renderServer(); loadConfig().catch(() => {}); });

// ---------- Images on creative-direction fields (text OR images per field) ----------

function addRefs(files, field) {
  const err = $('#brief-error');
  err.textContent = '';
  const max = state.config.max_references || 10, perField = state.config.max_per_field || 3, maxMb = state.config.max_upload_mb || 10;
  for (const file of files) {
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) { err.textContent = `${file.name}: only PNG, JPEG or WebP.`; continue; }
    if (file.size > maxMb * 1048576) { err.textContent = `${file.name} is larger than ${maxMb} MB.`; continue; }
    if (state.refs.length >= max) { err.textContent = `Up to ${max} images per brief.`; break; }
    if (state.refs.filter(r => r.field === field).length >= perField) { err.textContent = `Up to ${perField} images for ${FIELD_LABELS[field]}.`; break; }
    state.refs.push({ file, note: '', field, url: URL.createObjectURL(file) });
  }
  renderRefs();
}

function removeRef(r) {
  URL.revokeObjectURL(r.url);
  state.refs.splice(state.refs.indexOf(r), 1);
  renderRefs();
}

function renderRefs() {
  const perField = state.config.max_per_field || 3;
  document.querySelectorAll('.field-box').forEach(box => {
    const field = box.dataset.field;
    const control = $(`[name="${field}"]`, box);
    const imgs = state.refs.filter(r => r.field === field);
    control.hidden = imgs.length > 0;
    if (imgs.length) control.value = '';
    box.classList.toggle('has-imgs', imgs.length > 0);
    $('.chips', box).replaceChildren(...imgs.map(r => h('span', { class: 'chip', title: r.file.name },
      h('img', { src: r.url, alt: '' }),
      h('button', { type: 'button', class: 'x', 'aria-label': 'Remove image', onclick: () => removeRef(r) }, '×'))));
    const attach = box.nextElementSibling;
    attach.textContent = imgs.length ? '+ Add another image' : '+ Use an image instead';
    attach.hidden = imgs.length >= perField;
  });
}

function setupFieldImages() {
  for (const field of Object.keys(FIELD_LABELS).filter(Boolean)) {
    const control = $(`#form-brief [name="${field}"]`);
    if (!control) continue;
    const label = control.closest('label');
    const picker = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp', multiple: true, hidden: true });
    picker.addEventListener('change', () => { addRefs(picker.files, field); picker.value = ''; });
    const box = h('div', { class: 'field-box', 'data-field': field });
    control.replaceWith(box);
    box.append(control, h('div', { class: 'chips' }));
    label.append(h('button', { type: 'button', class: 'attach', onclick: () => picker.click() }), picker);
    label.addEventListener('dragover', e => { e.preventDefault(); label.classList.add('over'); });
    label.addEventListener('dragleave', () => label.classList.remove('over'));
    label.addEventListener('drop', e => { e.preventDefault(); label.classList.remove('over'); addRefs(e.dataTransfer.files, field); });
  }
}

// ---------- Start agents ----------

function updatePaidRow() {
  // The paid confirmation is only needed now if the run won't stop before the image step.
  const pause = $('#form-brief').pause.checked;
  $('#paid-row').hidden = pause;
}
$('#form-brief').pause.addEventListener('change', updatePaidRow);

$('#form-brief').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, err = $('#brief-error'), btn = $('#brief-submit');
  err.textContent = '';
  if (!f.prompt.value.trim()) { err.textContent = 'Please describe the image you want.'; return; }
  if (!f.pause.checked && !$('#confirm-paid').checked) { err.textContent = 'Tick the paid quota box, or let the agents stop before the image step.'; return; }
  const details = {};
  for (const k of ['location', 'mood', 'aspect_ratio', 'model_notes', 'pose', 'lighting', 'clothing_requirements', 'avoid']) details[k] = f[k].value;
  const options = { refine: f.refine.checked, pause_after_prompt: f.pause.checked, review: f.review.checked, retries: f.retry.checked ? 1 : 0 };
  const form = new FormData();
  form.append('prompt', f.prompt.value);
  form.append('details', JSON.stringify(details));
  form.append('options', JSON.stringify(options));
  form.append('fields', JSON.stringify(state.refs.map(r => r.field)));
  form.append('notes', JSON.stringify(state.refs.map(r => r.note)));
  state.refs.forEach(r => form.append('images', r.file, r.file.name));

  btn.disabled = true;
  btn.textContent = 'Handing brief to the agents…';
  try {
    const { run } = await api('/api/v1/briefs', { form });
    state.refs.forEach(r => URL.revokeObjectURL(r.url));
    state.refs = [];
    renderRefs();
    $('#confirm-paid').checked = false;
    openRun(run);
  } catch (ex) { err.textContent = ex.message; }
  finally { btn.disabled = false; btn.textContent = 'Start agents'; }
});

// ---------- Run display + polling ----------

function stopPolling() { clearTimeout(state.pollTimer); state.pollTimer = null; }

function openRun(run) {
  stopPolling();
  state.run = run;
  $('#cp-prompt').dataset.runId = '';
  renderRun();
  if (location.hash !== '#studio') location.hash = '#studio';
  schedulePoll();
}

function schedulePoll() {
  stopPolling();
  if (!state.run || !['queued', 'running'].includes(state.run.status)) return;
  state.pollTimer = setTimeout(async () => {
    try {
      state.run = await api(`/api/v1/runs/${state.run.id}`);
      renderRun();
    } catch (ex) { $('#run-error').textContent = ex.message; }
    schedulePoll();
  }, 1200);
}

const ICON = { done: '✓', failed: '✕', running: '', skipped: '–', pending: '' };

function stepDetail(step) {
  const o = step.output || {};
  if (step.agent === 'prompt' && o.prompt) {
    return h('details', { class: 'step-more' }, h('summary', {}, 'Prompt'), h('p', {}, o.prompt),
      o.warning ? h('p', { class: 'warn' }, o.warning) : null);
  }
  if ((step.agent === 'image' || step.agent === 'edit') && o.url) {
    return h('img', { class: 'step-img', src: abs(o.url), alt: 'Generated image', onclick: () => viewImage(abs(o.url), o.generation_id) });
  }
  if (step.agent === 'review' && o.issues && o.issues.length) {
    return h('ul', { class: 'issues' }, o.issues.map(i => h('li', {}, i)));
  }
  if (step.agent === 'brief' && o.spec && o.spec.references.length) {
    return h('p', { class: 'muted small' }, o.spec.references.map(r => `#${r.number} ${r.label}`).join(' · '));
  }
  return null;
}

function renderRun() {
  const run = state.run;
  $('#run-empty').hidden = !!run;
  $('#run-box').hidden = !run;
  if (!run) return;
  const agents = (run.kind === 'edit' ? state.config.edit_agents : state.config.agents) || [];
  const active = ['queued', 'running', 'waiting'].includes(run.status);

  const items = run.steps.map(s => {
    const meta = agents.find(a => a.name === s.agent) || { role: '' };
    return h('li', { class: `agent ${s.status}` },
      h('span', { class: 'dot' }, ICON[s.status]),
      h('div', { class: 'agent-body' },
        h('div', { class: 'agent-head' }, h('strong', {}, s.title), h('span', { class: 'muted small' }, s.status === 'running' ? 'working…' : secs(s.duration_ms))),
        h('div', { class: 'muted small' }, meta.role),
        s.summary ? h('div', { class: 'summary' }, s.summary) : null,
        s.error ? h('div', { class: 'error small' }, s.error) : null,
        stepDetail(s)));
  });
  // Agents that haven't started yet in this pass.
  const lastIndex = run.steps.length ? agents.findIndex(a => a.name === run.steps[run.steps.length - 1].agent) : -1;
  agents.slice(lastIndex + 1).forEach((a, n) => {
    const label = !active ? 'not run' : n === 0 ? (run.status === 'waiting' ? 'waiting for you' : 'next') : 'queued';
    items.push(h('li', { class: `agent ${active ? 'pending' : 'notrun'}` },
      h('span', { class: 'dot' }),
      h('div', { class: 'agent-body' },
        h('div', { class: 'agent-head' }, h('strong', {}, a.title), h('span', { class: 'muted small' }, label)),
        h('div', { class: 'muted small' }, a.role))));
  });
  const head = run.kind === 'edit' ? h('li', { class: 'edit-head' },
    h('img', { src: abs(run.source_url), alt: 'Original', onclick: () => viewImage(abs(run.source_url)) }),
    h('div', {}, h('div', { class: 'kicker' }, 'Editing'), h('div', {}, run.edit_instruction))) : null;
  $('#agents').replaceChildren(...[head, ...items].filter(Boolean));
  $('#run-error').textContent = run.status === 'failed' ? (run.error || 'Run failed.') : '';

  // Checkpoint after the prompt agent
  const waiting = run.status === 'waiting';
  $('#checkpoint').hidden = !waiting;
  if (waiting && $('#cp-prompt').dataset.runId !== run.id) {
    $('#cp-prompt').dataset.runId = run.id;
    $('#cp-prompt').value = run.prompt || '';
    $('#cp-paid').checked = false;
    $('#cp-aspect').value = run.aspect_ratio || '1:1';
    const spec = (run.steps.find(s => s.agent === 'brief') || {}).output?.spec;
    $('#cp-refs-row').hidden = !(spec && spec.references.length);
  }

  renderResults(run);
}

function renderResults(run) {
  const box = $('#results');
  if (run.status !== 'done' || !run.generation_ids.length) { box.replaceChildren(); return; }
  const imageSteps = run.steps.filter(s => (s.agent === 'image' || s.agent === 'edit') && s.output.url);
  const last = imageSteps[imageSteps.length - 1];
  const review = run.review;
  const url = abs(last.output.url);
  const genId = last.output.generation_id;
  const failedEdit = run.kind === 'edit' && review && !review.passed && review.suggested_prompt;

  box.replaceChildren(h('div', { class: 'result' },
    h('div', { class: 'kicker' }, run.kind === 'edit' ? '03 / Edited image' : '03 / Result'),
    h('img', { src: url, alt: 'Generated image', onclick: () => viewImage(url, genId) }),
    h('div', { class: 'row' },
      h('a', { class: 'btn', href: `${url}&download=1` }, 'Download PNG'),
      h('button', { class: 'btn-accent', onclick: () => openEdit(genId, url) }, 'Edit this image'),
      failedEdit ? h('button', { onclick: () => openEdit(run.source_generation_id, abs(run.source_url), review.suggested_prompt) }, "Retry with the review's suggestion") : null),
    review ? h('div', { class: review.passed ? 'status' : 'warn' },
      h('strong', {}, `Review: ${review.score}/10 · ${review.passed ? 'passed' : 'needs work'}`),
      review.issues.length ? h('ul', { class: 'issues' }, review.issues.map(i => h('li', {}, i))) : null) : null,
    run.kind === 'edit' ? null : h('details', { class: 'card again' },
      h('summary', {}, 'Generate again'),
      h('textarea', { id: 'again-prompt', rows: 6, maxlength: 4000 }, review && !review.passed && review.suggested_prompt ? review.suggested_prompt : last.output.prompt_used),
      h('p', { class: 'muted small' }, review && !review.passed && review.suggested_prompt ? "Pre-filled with the review agent's improved prompt." : 'Edit the prompt, then run the image and review agents again.'),
      h('label', { class: 'check' }, h('input', { type: 'checkbox', id: 'again-paid' }), ' I understand this uses paid Gemini quota.'),
      h('button', { class: 'primary', onclick: generateAgain }, 'Run agents again'),
      h('p', { class: 'error', id: 'again-error' }))));
}

async function generateAgain() {
  const err = $('#again-error');
  err.textContent = '';
  if (!$('#again-paid').checked) { err.textContent = 'Tick the paid quota box first.'; return; }
  try {
    const run = await api(`/api/v1/briefs/${state.run.brief_id}/runs`, { json: {
      prompt: $('#again-prompt').value, pause_after_prompt: false,
      review: state.run.options.review, retries: 0, aspect_ratio: state.run.aspect_ratio } });
    openRun(run);
  } catch (ex) { err.textContent = ex.message; }
}

$('#btn-continue').addEventListener('click', async () => {
  const btn = $('#btn-continue');
  if (!$('#cp-paid').checked) { $('#run-error').textContent = 'Tick the paid quota box first.'; return; }
  btn.disabled = true;
  try {
    const run = await api(`/api/v1/runs/${state.run.id}/continue`, { json: {
      prompt: $('#cp-prompt').value, aspect_ratio: $('#cp-aspect').value, use_references: $('#cp-refs').checked } });
    openRun(run);
  } catch (ex) { $('#run-error').textContent = ex.message; }
  finally { btn.disabled = false; }
});

// ---------- Edit agent (change background, expression, outfit...) ----------

const PRESETS = [
  ['Background', 'Change the background to '],
  ['Expression', 'Change the facial expression to '],
  ['Outfit', 'Change the outfit to '],
  ['Colour', 'Change the colour of the  to '],
  ['Lighting', 'Change the lighting to '],
  ['Hair', 'Change the hairstyle to '],
  ['Remove', 'Remove the '],
  ['Add', 'Add '],
];
const edit = { genId: null, refs: [] };

function openEdit(genId, url, instruction = '') {
  edit.genId = genId;
  edit.refs.forEach(r => URL.revokeObjectURL(r.url));
  edit.refs = [];
  const f = $('#form-edit');
  f.reset();
  f.instruction.value = instruction;
  $('#edit-source').src = url;
  $('#edit-error').textContent = '';
  renderEditRefs();
  if ($('#viewer').open) $('#viewer').close();
  $('#edit-dialog').showModal();
  f.instruction.focus();
}

$('#edit-presets').replaceChildren(...PRESETS.map(([label, text]) => h('button', { type: 'button', class: 'preset', onclick: () => {
  const t = $('#form-edit').instruction;
  t.value = text;
  t.focus();
  // put the cursor where the user should type (inside "the  to" for Colour)
  const pos = text.includes('the  to') ? text.indexOf('the  to') + 4 : text.length;
  t.setSelectionRange(pos, pos);
} }, label)));

$('#edit-add-img').addEventListener('click', () => $('#edit-file').click());
$('#edit-file').addEventListener('change', e => {
  const err = $('#edit-error');
  err.textContent = '';
  for (const file of e.target.files) {
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) { err.textContent = `${file.name}: only PNG, JPEG or WebP.`; continue; }
    if (edit.refs.length >= 3) { err.textContent = 'Up to 3 extra images per edit.'; break; }
    edit.refs.push({ file, note: '', url: URL.createObjectURL(file) });
  }
  e.target.value = '';
  renderEditRefs();
});

function renderEditRefs() {
  $('#edit-refs').replaceChildren(...edit.refs.map(r => h('div', { class: 'ref-item sm' },
    h('img', { src: r.url, alt: '' }),
    h('div', {}, h('input', { value: r.note, maxlength: 200, placeholder: 'e.g. use as the new background', oninput: e => { r.note = e.target.value; } })),
    h('button', { type: 'button', class: 'link', onclick: () => { URL.revokeObjectURL(r.url); edit.refs.splice(edit.refs.indexOf(r), 1); renderEditRefs(); } }, 'Remove'))));
  $('#edit-add-img').hidden = edit.refs.length >= 3;
}

$('#form-edit').addEventListener('submit', async e => {
  if (e.submitter && e.submitter.value === 'cancel') return;
  e.preventDefault();
  const f = e.target, err = $('#edit-error'), btn = $('#edit-submit');
  err.textContent = '';
  if (f.instruction.value.trim().length < 3) { err.textContent = 'Say what should change.'; return; }
  if (!f.paid.checked) { err.textContent = 'Tick the paid quota box first.'; return; }
  const form = new FormData();
  form.append('instruction', f.instruction.value);
  form.append('options', JSON.stringify({ review: f.review.checked, retries: f.retry.checked ? 1 : 0 }));
  form.append('notes', JSON.stringify(edit.refs.map(r => r.note)));
  edit.refs.forEach(r => form.append('images', r.file, r.file.name));
  btn.disabled = true;
  btn.textContent = 'Sending to the edit agent…';
  try {
    const run = await api(`/api/v1/generations/${edit.genId}/edits`, { form });
    $('#edit-dialog').close();
    openRun(run);
  } catch (ex) { err.textContent = ex.message; }
  finally { btn.disabled = false; btn.textContent = 'Apply edit'; }
});

// ---------- Shared rendering ----------

function viewImage(url, genId = null) {
  $('#viewer-img').src = url;
  $('#viewer-dl').href = url + (url.includes('?') ? '&' : '?') + 'download=1';
  const btn = $('#viewer-edit');
  btn.hidden = !genId;
  btn.onclick = () => openEdit(genId, url);
  $('#viewer').showModal();
}
$('#viewer-close').addEventListener('click', () => $('#viewer').close());
$('#viewer').addEventListener('click', e => { if (e.target.id === 'viewer') $('#viewer').close(); });

function refThumb(r) {
  const url = abs(r.url);
  return h('div', { class: 'thumb', title: r.note || r.original_name || '', onclick: () => viewImage(url) },
    h('img', { src: url, alt: FIELD_LABELS[r.field || ''] || 'Reference', loading: 'lazy' }),
    h('span', { class: 'tag' }, `${r.position + 1} · ${FIELD_LABELS[r.field || ''] || 'Reference'}${r.note ? ' · ' + r.note : ''}`));
}

async function openLatestRun(b) {
  try { openRun(await api(`/api/v1/runs/${b.runs[0].id}`)); }
  catch (ex) { alertInline(ex.message); }
}
async function rerunBrief(b) {
  try { openRun(await api(`/api/v1/briefs/${b.id}/runs`, { json: { pause_after_prompt: true } })); }
  catch (ex) { alertInline(ex.message); }
}
function alertInline(msg) { $('#history-list').prepend(h('p', { class: 'error' }, msg)); }

function briefEntry(b, { admin = false } = {}) {
  const okGens = b.generations.filter(g => g.status === 'success');
  const failed = b.status === 'refine_failed';
  const minis = [...b.references.slice(0, 2).map(r => abs(r.url)), ...okGens.slice(0, 3).map(g => abs(g.url))];
  const dirRows = Object.entries(b.creative_direction || {}).filter(([, v]) => v);

  return h('details', { class: 'entry' },
    h('summary', {},
      h('div', { class: 'grow' },
        h('div', { class: 'title' }, b.original_prompt),
        h('div', { class: 'meta' },
          admin ? `${b.owner_email} · ` : '', fmt(b.created_at),
          h('span', { class: failed ? 'pill bad' : 'pill' }, STATUS[b.status] || b.status),
          b.references.length ? h('span', { class: 'pill' }, `${b.references.length} ref`) : null,
          b.runs.length ? h('span', { class: 'pill' }, `${b.runs.length} run${b.runs.length > 1 ? 's' : ''}`) : null,
          b.generations.length ? h('span', { class: 'pill' }, `${okGens.length}/${b.generations.length} images`) : null)),
      h('div', { class: 'mini' }, minis.map(src => h('img', { src, alt: '', loading: 'lazy' })))),
    h('div', { class: 'body' },
      h('h4', {}, 'Original prompt'), h('p', {}, b.original_prompt),
      b.refined_prompt ? [h('h4', {}, `Prompt · ${b.refinement_model || 'agent'}`), h('p', {}, b.refined_prompt)] : null,
      dirRows.length ? [h('h4', {}, 'Creative direction'),
        h('dl', { class: 'kv' }, dirRows.map(([k, v]) => [h('dt', {}, k.replace(/_/g, ' ')), h('dd', {}, v)]))] : null,
      b.references.length ? [h('h4', {}, 'Reference images'), h('div', { class: 'refs-view' }, b.references.map(refThumb))] : null,
      h('h4', {}, 'Generations'),
      b.generations.length ? h('div', { class: 'gens' }, b.generations.map(g => h('div', { class: 'gen' },
        g.status === 'success'
          ? h('img', { src: abs(g.url), alt: 'Generated', loading: 'lazy', onclick: () => viewImage(abs(g.url), admin ? null : g.id) })
          : h('div', { class: 'fail' }, g.error || 'Failed'),
        g.parent_id ? h('div', { class: 'edit-tag' }, `✎ Edit: ${g.edit_instruction}`) : null,
        g.edit_references && g.edit_references.length ? h('div', { class: 'mini' }, g.edit_references.map(r => h('img', { src: abs(r.url), alt: 'Edit image', title: r.note || '' }))) : null,
        `${fmt(g.created_at)} · ${g.aspect_ratio} · ${secs(g.duration_ms)}`,
        g.review ? h('div', { class: g.review.passed ? 'ok small' : 'error small' }, `Review ${g.review.score}/10`) : null,
        !admin && g.status === 'success' ? h('button', { class: 'tiny', onclick: () => openEdit(g.id, abs(g.url)) }, 'Edit') : null,
        g.parent_id ? null : h('details', {}, h('summary', {}, 'Prompt used'), h('p', {}, g.prompt_used)))))
        : h('p', { class: 'muted' }, 'No images generated yet.'),
      admin ? (b.runs.length ? h('div', { class: 'row' }, h('button', { onclick: () => openLatestRun(b) }, 'View latest agent run')) : null)
        : h('div', { class: 'row' },
          b.runs.length ? h('button', { onclick: () => openLatestRun(b) }, 'Open latest run') : null,
          h('button', { onclick: () => rerunBrief(b) }, 'Run agents again'))));
}

// ---------- History ----------

async function loadHistory(reset) {
  const list = $('#history-list');
  if (reset) { state.history.offset = 0; list.replaceChildren(); }
  try {
    const q = encodeURIComponent($('#history-q').value.trim());
    const { items, total } = await api(`/api/v1/briefs?limit=${PAGE}&offset=${state.history.offset}&q=${q}`);
    list.append(...items.map(b => briefEntry(b)));
    state.history.offset += items.length;
    $('#history-more').hidden = state.history.offset >= total;
    if (!total) list.replaceChildren(h('p', { class: 'empty' }, q ? 'No matching briefs.' : 'No briefs yet. Start one in Image Studio.'));
  } catch (ex) { list.replaceChildren(h('p', { class: 'error' }, ex.message)); }
}
$('#history-more').addEventListener('click', () => loadHistory(false));
$('#history-q').addEventListener('input', debounce(() => loadHistory(true)));

// ---------- Admin ----------

async function loadAdmin(reset) {
  if (reset) {
    try {
      const { stats, users } = await api('/api/v1/admin/overview');
      $('#admin-stats').replaceChildren(...[
        ['Users', stats.users], ['Briefs', stats.briefs], ['Agent runs', stats.agent_runs], ['Images', stats.generations], ['Edits', stats.edits],
        ['Failed', stats.generations_failed], ['Reference images', stats.reference_images],
      ].map(([k, v]) => h('div', { class: 'stat' }, h('b', {}, v), h('span', {}, k))));
      $('#admin-users').replaceChildren(
        h('tr', {}, ['Email', 'Role', 'Created', 'Last sign-in', 'Briefs', 'Images'].map(t => h('th', {}, t))),
        ...users.map(u => h('tr', {}, [u.email, u.role, fmt(u.created_at), fmt(u.last_login_at), u.briefs, u.generations].map(t => h('td', {}, t)))));
      const sel = $('#admin-user'), cur = sel.value;
      sel.replaceChildren(h('option', { value: '' }, 'All users'), ...users.map(u => h('option', { value: u.id }, u.email)));
      sel.value = cur;
    } catch (ex) { $('#admin-stats').replaceChildren(h('p', { class: 'error' }, ex.message)); return; }
    state.admin.offset = 0;
    $('#admin-list').replaceChildren();
  }
  const list = $('#admin-list');
  try {
    const q = encodeURIComponent($('#admin-q').value.trim()), uid = encodeURIComponent($('#admin-user').value);
    const { items, total } = await api(`/api/v1/admin/briefs?limit=${PAGE}&offset=${state.admin.offset}&q=${q}&user_id=${uid}`);
    list.append(...items.map(b => briefEntry(b, { admin: true })));
    state.admin.offset += items.length;
    $('#admin-more').hidden = state.admin.offset >= total;
    if (!total) list.replaceChildren(h('p', { class: 'empty' }, 'No prompts found.'));
  } catch (ex) { list.replaceChildren(h('p', { class: 'error' }, ex.message)); }
}
$('#admin-more').addEventListener('click', () => loadAdmin(false));
$('#admin-q').addEventListener('input', debounce(() => loadAdmin(true)));
$('#admin-user').addEventListener('change', () => loadAdmin(true));

// ---------- Boot ----------

async function loadConfig() {
  state.config = await api('/api/v1/config');
  $('#tab-register').hidden = state.config.allow_signup === false;
  $('#refine-label').textContent = `Prompt agent uses ${state.config.prompt_provider === 'gemini' ? 'Gemini' : 'Qwen (local)'}`;
  if (state.config.allow_signup === false && authMode === 'register') setAuthMode('login');
}

(async function boot() {
  renderServer();
  setupFieldImages();
  renderRefs();
  updatePaidRow();
  setAuthMode('login');
  try { await loadConfig(); } catch (ex) { $('#auth-error').textContent = ex.message; }
  if (store.get('studio.token')) {
    try { state.user = await api('/api/v1/auth/me'); } catch { store.set('studio.token', null); state.user = null; }
  }
  route();
})();
