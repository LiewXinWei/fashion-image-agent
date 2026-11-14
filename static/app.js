'use strict';

const $ = (s, root = document) => root.querySelector(s);
const state = { user: null, config: {}, refs: [], brief: null, history: { offset: 0 }, admin: { offset: 0 } };
const PAGE = 20;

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

async function api(path, { method, json, form } = {}) {
  method = method || (json !== undefined || form ? 'POST' : 'GET');
  const opts = { method, headers: { 'X-Studio': '1' }, credentials: 'same-origin' };
  if (json !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(json); }
  if (form) opts.body = form;
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    if (res.status === 401 && state.user) { state.user = null; route(); }
    const msg = data && data.detail ? (Array.isArray(data.detail) ? data.detail.map(d => d.msg).join('; ') : data.detail) : `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return data;
}

const fmt = iso => iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—';
const imgUrl = (kind, id) => `/api/images/${kind}/${id}`;
const STATUS = {
  prompt_refined: 'Refined', prompt_edited: 'Edited', prompt_composed: 'Not refined',
  refine_failed: 'Refine failed', image_generated: 'Image generated',
};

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
    state.user = await api(`/api/auth/${authMode}`, { json: { email: f.email.value, password: f.password.value } });
    f.reset();
    location.hash = '#studio';
    route();
  } catch (ex) { err.textContent = ex.message; }
  finally { $('#auth-submit').disabled = false; }
});

$('#btn-logout').addEventListener('click', async () => {
  try { await api('/api/auth/logout', { method: 'POST' }); } catch { /* ignore */ }
  state.user = null; state.brief = null; renderBrief(); setAuthMode('login'); route();
});

$('#btn-password').addEventListener('click', () => { $('#pw-error').textContent = ''; $('#form-pw').reset(); $('#pw-dialog').showModal(); });
$('#form-pw').addEventListener('submit', async e => {
  if (e.submitter && e.submitter.value === 'cancel') return;
  e.preventDefault();
  const f = e.target;
  try {
    await api('/api/auth/password', { method: 'POST', json: { current_password: f.current.value, new_password: f.new.value } });
    $('#pw-dialog').close();
  } catch (ex) { $('#pw-error').textContent = ex.message; }
});

// ---------- Images on creative-direction fields ----------
// Each field takes text OR images. Adding an image hides the text box and shows the image inside it.

const FIELD_LABELS = {
  '': 'Reference', location: 'Location', model_notes: 'Model', mood: 'Mood', pose: 'Pose',
  lighting: 'Lighting', clothing_requirements: 'Clothing', avoid: 'Avoid',
};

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

// ---------- Brief creation ----------

$('#form-brief').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, err = $('#brief-error'), btn = $('#brief-submit');
  err.textContent = '';
  if (!f.prompt.value.trim()) { err.textContent = 'Please describe the image you want.'; return; }
  const details = {};
  for (const k of ['location', 'mood', 'aspect_ratio', 'model_notes', 'pose', 'lighting', 'clothing_requirements', 'avoid']) details[k] = f[k].value;
  const form = new FormData();
  form.append('prompt', f.prompt.value);
  form.append('details', JSON.stringify(details));
  form.append('refine', f.refine.checked ? 'true' : 'false');
  form.append('notes', JSON.stringify(state.refs.map(r => r.note)));
  form.append('fields', JSON.stringify(state.refs.map(r => r.field)));
  state.refs.forEach(r => form.append('images', r.file, r.file.name));

  btn.disabled = true;
  btn.textContent = f.refine.checked ? 'Qwen is refining…' : 'Saving…';
  try {
    const { brief, warning } = await api('/api/briefs', { method: 'POST', form });
    state.refs.forEach(r => URL.revokeObjectURL(r.url));
    state.refs = [];
    renderRefs();
    openBrief(brief, warning);
  } catch (ex) { err.textContent = ex.message; }
  finally { btn.disabled = false; btn.textContent = 'Save & refine brief'; }
});

function openBrief(brief, warning = null) {
  state.brief = brief;
  renderBrief(warning);
  $('#gen-results').replaceChildren();
  if (location.hash !== '#studio') location.hash = '#studio';
}

function renderBrief(warning = null) {
  const b = state.brief;
  $('#refined-empty').hidden = !!b;
  $('#refined-box').hidden = !b;
  $('#gen-empty').hidden = !!b;
  $('#gen-box').hidden = !b;
  if (!b) return;
  $('#refined').value = b.refined_prompt;
  $('#edit-status').textContent = '';
  $('#refine-warning').hidden = !warning;
  $('#refine-warning').textContent = warning || '';
  $('#gen-aspect').value = b.creative_direction.aspect_ratio || '1:1';
  $('#use-refs-row').hidden = !b.references.length;
  $('#active-refs').replaceChildren(...b.references.map(refThumb));
  $('#confirm-paid').checked = false;
  $('#btn-generate').disabled = true;
  $('#gen-error').textContent = '';
}

$('#btn-save-edit').addEventListener('click', async () => {
  try {
    state.brief = await api(`/api/briefs/${state.brief.id}`, { method: 'PATCH', json: { refined_prompt: $('#refined').value } });
    $('#edit-status').textContent = 'Saved.';
  } catch (ex) { $('#edit-status').textContent = ''; $('#gen-error').textContent = ex.message; }
});
$('#btn-copy').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText($('#refined').value); $('#edit-status').textContent = 'Copied.'; }
  catch { $('#refined').select(); }
});
$('#confirm-paid').addEventListener('change', e => { $('#btn-generate').disabled = !e.target.checked; });

$('#btn-generate').addEventListener('click', async () => {
  const btn = $('#btn-generate'), err = $('#gen-error');
  err.textContent = '';
  btn.disabled = true;
  btn.textContent = 'Gemini is generating…';
  try {
    const res = await api(`/api/briefs/${state.brief.id}/generate`, { method: 'POST', json: {
      prompt: $('#refined').value, aspect_ratio: $('#gen-aspect').value, use_references: $('#use-refs').checked } });
    state.brief = res.brief;
    const url = imgUrl('gen', res.generation_id);
    $('#gen-results').prepend(h('div', { class: 'result' },
      h('img', { src: url, alt: 'Generated image', onclick: () => viewImage(url) }),
      h('div', { class: 'row' }, h('a', { class: 'btn', href: `${url}?download=1` }, 'Download PNG'))));
  } catch (ex) { err.textContent = ex.message; }
  finally { btn.textContent = 'Generate image'; btn.disabled = !$('#confirm-paid').checked; }
});

// ---------- Shared rendering ----------

function viewImage(url) {
  $('#viewer-img').src = url;
  $('#viewer-dl').href = `${url}?download=1`;
  $('#viewer').showModal();
}
$('#viewer-close').addEventListener('click', () => $('#viewer').close());
$('#viewer').addEventListener('click', e => { if (e.target.id === 'viewer') $('#viewer').close(); });

function refThumb(r) {
  const url = imgUrl('ref', r.id);
  return h('div', { class: 'thumb', title: r.note || r.original_name || '', onclick: () => viewImage(url) },
    h('img', { src: url, alt: r.note || 'Reference image', loading: 'lazy' }),
    h('span', { class: 'tag' }, `${r.position + 1} · ${FIELD_LABELS[r.field || ''] || 'Reference'}${r.note ? ' · ' + r.note : ''}`));
}

function briefEntry(b, { admin = false } = {}) {
  const okGens = b.generations.filter(g => g.status === 'success');
  const failed = b.status === 'refine_failed';
  const minis = [...b.references.slice(0, 2).map(r => imgUrl('ref', r.id)), ...okGens.slice(0, 3).map(g => imgUrl('gen', g.id))];
  const d = b.creative_direction || {};
  const dirRows = Object.entries(d).filter(([, v]) => v);

  return h('details', { class: 'entry' },
    h('summary', {},
      h('div', { class: 'grow' },
        h('div', { class: 'title' }, b.original_prompt),
        h('div', { class: 'meta' },
          admin ? `${b.owner_email} · ` : '', fmt(b.created_at),
          h('span', { class: failed ? 'pill bad' : 'pill' }, STATUS[b.status] || b.status),
          b.references.length ? h('span', { class: 'pill' }, `${b.references.length} ref`) : null,
          b.generations.length ? h('span', { class: 'pill' }, `${okGens.length}/${b.generations.length} images`) : null)),
      h('div', { class: 'mini' }, minis.map(src => h('img', { src, alt: '', loading: 'lazy' })))),
    h('div', { class: 'body' },
      h('h4', {}, 'Original prompt'), h('p', {}, b.original_prompt),
      h('h4', {}, `Refined prompt · ${b.refinement_model}`), h('p', {}, b.refined_prompt),
      dirRows.length ? [h('h4', {}, 'Creative direction'),
        h('dl', { class: 'kv' }, dirRows.map(([k, v]) => [h('dt', {}, k.replace(/_/g, ' ')), h('dd', {}, v)]))] : null,
      b.references.length ? [h('h4', {}, 'Reference images'), h('div', { class: 'refs-view' }, b.references.map(refThumb))] : null,
      h('h4', {}, 'Generations'),
      b.generations.length ? h('div', { class: 'gens' }, b.generations.map(g => h('div', { class: 'gen' },
        g.status === 'success'
          ? h('img', { src: imgUrl('gen', g.id), alt: 'Generated', loading: 'lazy', onclick: () => viewImage(imgUrl('gen', g.id)) })
          : h('div', { class: 'fail' }, g.error || 'Failed'),
        `${fmt(g.created_at)} · ${g.aspect_ratio} · ${(g.duration_ms / 1000).toFixed(1)}s`,
        g.prompt_used !== b.refined_prompt ? h('details', {}, h('summary', {}, 'Prompt used'), h('p', {}, g.prompt_used)) : null)))
        : h('p', { class: 'muted' }, 'No images generated yet.'),
      admin ? null : h('div', { class: 'row' }, h('button', { onclick: () => openBrief(b) }, 'Open in Studio'))));
}

function debounce(fn, ms = 300) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// ---------- History ----------

async function loadHistory(reset) {
  const list = $('#history-list');
  if (reset) { state.history.offset = 0; list.replaceChildren(); }
  try {
    const q = encodeURIComponent($('#history-q').value.trim());
    const { items, total } = await api(`/api/briefs?limit=${PAGE}&offset=${state.history.offset}&q=${q}`);
    list.append(...items.map(b => briefEntry(b)));
    state.history.offset += items.length;
    $('#history-more').hidden = state.history.offset >= total;
    if (!total) list.replaceChildren(h('p', { class: 'empty' }, q ? 'No matching briefs.' : 'No briefs yet. Create one in Image Studio.'));
  } catch (ex) { list.replaceChildren(h('p', { class: 'error' }, ex.message)); }
}
$('#history-more').addEventListener('click', () => loadHistory(false));
$('#history-q').addEventListener('input', debounce(() => loadHistory(true)));

// ---------- Admin ----------

async function loadAdmin(reset) {
  if (reset) {
    try {
      const { stats, users } = await api('/api/admin/overview');
      $('#admin-stats').replaceChildren(...[
        ['Users', stats.users], ['Briefs', stats.briefs], ['Generations', stats.generations],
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
    const { items, total } = await api(`/api/admin/briefs?limit=${PAGE}&offset=${state.admin.offset}&q=${q}&user_id=${uid}`);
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

(async function boot() {
  try { state.config = await api('/api/config'); } catch { /* defaults */ }
  $('#tab-register').hidden = state.config.allow_signup === false;
  $('#model-name').textContent = state.config.image_model || 'Gemini';
  setupFieldImages();
  renderRefs();
  setAuthMode('login');
  try { state.user = await api('/api/auth/me'); } catch { state.user = null; }
  route();
})();
