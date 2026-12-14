'use strict';
/* Alle Daten aus fremden Quellen (Bios, Namen, URLs) gelangen nur ueber textContent in die Seite, nie als HTML. */

const $ = (s, r = document) => r.querySelector(s);
const el = (tag, props = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') n.className = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) n.setAttribute(k, v === true ? '' : v);
  }
  n.append(...kids.flat().filter((x) => x != null));
  return n;
};
const fmt = new Intl.NumberFormat('de-DE');
const STATUS = { new: 'neu', running: 'läuft', done: 'fertig', paused: 'pausiert', budget: 'Limit erreicht' };
const TYPES = {
  username: { name: 'Benutzername', dark: '#7fb0e0', light: '#2f6aa3', shape: 'ellipse', r: '50%' },
  account: { name: 'Konto', dark: '#7fcfa0', light: '#2f7d57', shape: 'round-rectangle', r: '3px' },
  email: { name: 'E-Mail', dark: '#e3b341', light: '#a56d0a', shape: 'diamond', r: '1px' },
  url: { name: 'Webseite', dark: '#a0c4e8', light: '#4a7fb0', shape: 'round-tag', r: '3px 8px 3px 8px' },
  domain: { name: 'Domain', dark: '#d49ac8', light: '#8e4a82', shape: 'hexagon', r: '4px' },
  key: { name: 'Schlüssel', dark: '#f0925f', light: '#b8531f', shape: 'star', r: '1px' },
  tracker: { name: 'Tracker-ID', dark: '#c2b2a0', light: '#7a6650', shape: 'vee', r: '1px' },
  token: { name: 'DNS-Token', dark: '#a2afb9', light: '#708090', shape: 'tag', r: '1px' },
};
const CLUSTER_COLORS = ['#f0925f', '#7fb0e0', '#7fcfa0', '#d49ac8', '#e3b341', '#a0c4e8', '#c2b2a0', '#a2afb9'];
const SEEDS = {
  username: { name: 'Benutzername', ph: 'z. B. alice', help: 'Sucht das Konto bei GitHub, GitLab und auf rund 300 weiteren Plattformen und folgt den Angaben in den Profilen.' },
  email: { name: 'E-Mail', ph: 'z. B. alice@example.org', help: 'Findet verifizierte Konten über Gravatar und leitet Benutzername und eigene Domain ab.' },
  domain: { name: 'Domain', ph: 'z. B. example.org', help: 'Liest die Webseite, DNS-Token, Zertifikate und Registrierungsdaten und findet Tracker-IDs.' },
  url: { name: 'Webseite', ph: 'z. B. https://example.org/about', help: 'Liest Profil-Links (rel="me"), Kontaktadressen und Tracker-IDs der Seite.' },
};
const theme = () => document.documentElement.dataset.theme;
const tcol = (t) => TYPES[t]?.[theme()] || '#888';

const st = { tunnel: null, caseId: null, cursor: { n: 0, e: 0 }, token: 0, cy: null, min: 0.3, hidden: new Set(), clusters: false, layoutAt: 0,
  tunnelTimer: 0, wasOk: false, feed: [], sources: {}, sort: { k: 'conf', dir: -1 }, q: '', tab: 'netz', fitted: false, needFit: false,
  pending: null, actionsKey: '', seed: 'username', lastStatus: null };

// localStorage kann fehlen oder werfen (z. B. in eingebetteten Ansichten): dann ohne Merken weiterarbeiten
function store(k, v) {
  try { return v === undefined ? localStorage.getItem(k) : localStorage.setItem(k, v); } catch { return null; }
}

/* ---------- Farbschema: Standard = System, Wahl wird gemerkt ---------- */

function setTheme(t, remember) {
  document.documentElement.dataset.theme = t;
  $('#theme-text').textContent = t === 'dark' ? 'Thema: Dunkel' : 'Thema: Hell';
  if (remember) store('theme', t);
  if (st.cy) st.cy.style(styleSheet());
  document.querySelectorAll('.type').forEach((b) => b.style.setProperty('--c', tcol(b.dataset.t)));
  renderTable();
}
setTheme(store('theme') || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'));

async function api(path, opt = {}) {
  const r = await fetch('/api' + path, opt);
  if (!r.ok) {
    let m = r.statusText;
    try { m = (await r.json()).detail || m; } catch { /* keine JSON-Antwort */ }
    throw new Error(typeof m === 'string' ? m : 'Ungültige Eingabe');
  }
  return r.json();
}
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

/* ---------- Tunnel ---------- */

async function pollTunnel() {
  clearTimeout(st.tunnelTimer);
  try { st.tunnel = await api('/vpn'); } catch { st.tunnel = { ok: false, has_conf: false, error: 'Backend nicht erreichbar', info: {} }; }
  renderTunnel();
  st.tunnelTimer = setTimeout(pollTunnel, st.tunnel.ok ? 8000 : 1500);
}

function renderTunnel() {
  const t = st.tunnel, chip = $('#tunnel-chip');
  const where = [t.info?.city, t.info?.country].filter(Boolean).join(', ');
  chip.dataset.state = t.ok ? 'ok' : t.has_conf ? 'wait' : 'bad';
  $('#tunnel-text').textContent = t.ok ? `Mullvad · ${where || t.info?.ip || 'verbunden'}` : t.has_conf ? 'Verbinde …' : 'Kein Tunnel';
  $('#gate').hidden = t.ok;
  if (!t.ok) showView(null);
  const info = $('#vpn-info');
  info.replaceChildren(...(t.ok ? [['IP', t.info.ip], ['Standort', where], ['Server', t.info.server]] : [['Status', t.error || 'Kein VPN geladen']])
    .flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, v || '–')]));
  $('#step-file').className = t.has_conf ? 'done' : 'now';
  $('#step-conn').className = t.ok ? 'done' : t.has_conf ? 'now' : '';
  $('#step-exit').className = t.ok ? 'done' : '';
  $('#gate-remove').hidden = !t.has_conf;
  if (t.has_conf && !t.ok && t.error && t.error !== 'Verbinde ...') $('#gate-error').textContent = `Noch nicht bestätigt: ${t.error}`;
  else if (!$('#gate-error').dataset.sticky) $('#gate-error').textContent = '';
  if (t.ok && !st.wasOk) { initGraph(); route(); }
  st.wasOk = t.ok;
}

async function uploadConf(file) {
  const err = $('#gate-error');
  delete err.dataset.sticky;
  if (!file) return;
  if (file.size > 10000) { err.textContent = 'Das ist keine WireGuard-Konfiguration (Datei zu groß).'; err.dataset.sticky = '1'; return; }
  try {
    await api('/vpn', { method: 'PUT', headers: { 'Content-Type': 'text/plain' }, body: await file.text() });
    err.textContent = '';
  } catch (e) { err.textContent = e.message; err.dataset.sticky = '1'; }
  closePop(true);
  pollTunnel();
}

async function removeConf() { await api('/vpn', { method: 'DELETE' }); closePop(true); pollTunnel(); }

function setupGate() {
  const drop = $('#drop');
  $('#vpn-file').addEventListener('change', (e) => uploadConf(e.target.files[0]));
  $('#vpn-replace').addEventListener('change', (e) => uploadConf(e.target.files[0]));
  ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => uploadConf(e.dataTransfer.files[0]));
  $('#gate-remove').addEventListener('click', removeConf);
  $('#vpn-delete').addEventListener('click', removeConf);
  $('#tunnel-chip').addEventListener('click', () => togglePop());
}

function togglePop(force, instant) {
  const pop = $('#vpn-pop'), open = force ?? !pop.classList.contains('open');
  pop.classList.toggle('instant', !!instant);
  pop.classList.toggle('open', open);
  pop.setAttribute('aria-hidden', String(!open));
  $('#tunnel-chip').setAttribute('aria-expanded', String(open));
}
const closePop = (instant) => togglePop(false, instant);

/* ---------- Ansichten: #faelle, #neu, #fall/<id>/netz|funde|verlauf ---------- */

function showView(name) {
  for (const v of ['cases', 'new', 'case']) $(`#v-${v}`).hidden = v !== name;
}

function route() {
  if (!st.tunnel?.ok) return;
  closePop(true);
  const h = location.hash.slice(1);
  const m = h.match(/^fall\/([a-f0-9]{12})(?:\/(netz|funde|verlauf))?$/);
  if (m) return showCase(m[1], m[2] || 'netz');
  leaveCase();
  if (h === 'neu') showNew(); else showCases();
}
window.addEventListener('hashchange', route);

/* ---------- Faelle ---------- */

async function showCases() {
  showView('cases');
  try {
    const list = await api('/cases');
    $('#cases').replaceChildren(...list.map((c) => el('li', {}, el('a', { href: `#fall/${c.id}/netz` },
      el('b', {}, c.title),
      el('small', {}, `${new Date(c.created_at * 1000).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' })} · Tiefe ${c.max_depth} · max. ${fmt.format(c.budget)} Abfragen`),
      el('span', { class: 'badge', 'data-s': c.status }, STATUS[c.status] || c.status)))));
    $('#cases-empty').hidden = list.length > 0;
  } catch (e) { $('#cases-empty').hidden = true; }
}

/* ---------- Neue Suche ---------- */

function showNew() {
  showView('new');
  $('#form-error').textContent = '';
  setSeed(st.seed);
  $('#seed-value').focus();
}

function setSeed(type) {
  st.seed = type;
  const d = SEEDS[type];
  $('#seed-value').placeholder = d.ph;
  $('#seed-help').textContent = d.help;
  document.querySelectorAll('#seed-types button').forEach((b) => { b.setAttribute('aria-checked', String(b.dataset.t === type)); b.tabIndex = b.dataset.t === type ? 0 : -1; });
}

function setupForm() {
  const box = $('#seed-types');
  box.append(...Object.entries(SEEDS).map(([t, d]) => el('button', { type: 'button', role: 'radio', 'data-t': t, onclick: () => setSeed(t) }, d.name)));
  box.addEventListener('keydown', (e) => {
    const keys = Object.keys(SEEDS), i = keys.indexOf(st.seed);
    const d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!d) return;
    e.preventDefault();
    setSeed(keys[(i + d + keys.length) % keys.length]);
    box.querySelector(`[data-t="${st.seed}"]`).focus();
  });
  $('#seed-form').addEventListener('submit', startCase);
}

async function startCase(ev) {
  ev.preventDefault();
  const err = $('#form-error');
  err.textContent = '';
  const value = $('#seed-value').value.trim();
  if (!value) return;
  try {
    const { id } = await api('/cases', json('POST', { seeds: [{ type: st.seed, value }], max_depth: +$('#depth').value, budget: +$('#budget').value }));
    $('#seed-value').value = '';
    location.hash = `#fall/${id}/netz`;
  } catch (e) { err.textContent = e.message; }
}

/* ---------- Fall ---------- */

function leaveCase() {
  st.token++; st.caseId = null;
  closeDrawer(true);
  if (st.cy) st.cy.elements().remove();
}

function showCase(id, tab) {
  showView('case');
  if (st.caseId !== id) {
    st.caseId = id; st.token++;
    st.cursor = { n: 0, e: 0 }; st.feed = []; st.sources = {}; st.fitted = false; st.actionsKey = ''; st.lastStatus = null;
    st.cy.elements().remove();
    closeDrawer(true);
    $('#c-title').textContent = '…'; $('#run-state').textContent = '';
    $('#c-actions').replaceChildren(); $('#empty').hidden = false;
    loop(st.token);
  }
  setTab(tab);
}

function setTab(tab) {
  st.tab = tab;
  for (const [t, p] of [['netz', 'p-net'], ['funde', 'p-tbl'], ['verlauf', 'p-log']]) {
    $(`#${p}`).hidden = t !== tab;
    const a = $(`#tab-${t}`);
    a.href = `#fall/${st.caseId}/${t}`;
    t === tab ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  }
  $('#strip').href = `#fall/${st.caseId}/verlauf`;
  if (tab === 'netz') {
    st.cy.resize();
    if (st.needFit) fitView();
    if (st.pending) { const n = st.cy.getElementById(st.pending); st.pending = null; if (n.nonempty()) { n.select(); showNode(n, true); st.cy.center(n); } }
  }
  if (tab === 'funde') renderTable();
}

function confirmButton(label, ask, action) {
  let timer;
  const b = el('button', { class: 'btn small danger', type: 'button' }, label);
  b.addEventListener('click', () => {
    if (b.dataset.armed) { clearTimeout(timer); action(); return; }
    b.dataset.armed = '1'; b.textContent = ask;
    timer = setTimeout(() => { delete b.dataset.armed; b.textContent = label; }, 3000);
  });
  return b;
}

async function resume(id) {
  try { await api(`/cases/${id}/resume`, { method: 'POST' }); st.token++; loop(st.token); } catch (e) { alert(e.message); }
}

async function removeCase(id) {
  await api(`/cases/${id}`, { method: 'DELETE' });
  location.hash = '#faelle';
}

async function loop(token) {
  if (token !== st.token) return;
  const id = st.caseId;
  let live = true;
  try {
    const g = await api(`/cases/${id}/graph?n=${st.cursor.n}&e=${st.cursor.e}`);
    if (token !== st.token) return;
    addToGraph(g);
    collect(g);
    st.cursor = { n: g.n, e: g.e };
    const s = await api(`/cases/${id}`);
    if (token !== st.token) return;
    renderStatus(s);
    live = ['running', 'new'].includes(s.status);
    if (!live && !st.fitted && st.cy.nodes().nonempty()) { st.fitted = true; layout(true); }
    if (!live && !g.nodes.length && !g.edges.length) { refreshClusters(); return; }
    if (g.nodes.length || g.edges.length) { applyFilters(); updateLabels(); updateTypeChips(); if (st.clusters) refreshClusters(); }
  } catch (e) { setTimeout(() => loop(token), 3000); return; }
  setTimeout(() => loop(token), live ? 1000 : 300);
}

function collect(g) {
  const name = (id) => st.cy.getElementById(id).data('label') || id;
  for (const e of g.edges) {
    st.sources[e.source] = (st.sources[e.source] || 0) + 1;
    st.feed.push({ text: `${name(e.src)} → ${name(e.dst)}`, via: e.source, conf: e.confidence });
  }
  st.feed = st.feed.slice(-30);
}

function renderStatus(s) {
  const c = s.counts, pct = Math.min(100, Math.round((c.requests / s.budget) * 100));
  $('#c-title').textContent = s.title;
  const state = $('#run-state');
  state.textContent = STATUS[s.status] || s.status;
  state.dataset.s = s.status;
  // Aktionen nur bei Statuswechsel neu bauen, damit die zweistufige Loeschen-Schaltflaeche stehen bleibt
  const key = s.id + s.status;
  if (key !== st.actionsKey) {
    st.actionsKey = key;
    $('#c-actions').replaceChildren(...[
      ['paused', 'budget'].includes(s.status) ? el('button', { class: 'btn small', type: 'button', onclick: () => resume(s.id) }, 'Fortsetzen') : null,
      el('a', { class: 'btn small', href: `/api/cases/${s.id}/export` }, 'Export'),
      confirmButton('Löschen', 'Wirklich?', () => removeCase(s.id))].filter(Boolean));
  }
  $('#nums').replaceChildren(...[['nodes', 'Knoten'], ['edges', 'Verbindungen'], ['open', 'offen']]
    .map(([k, l]) => el('div', {}, el('b', {}, fmt.format(c[k])), el('span', {}, l))));
  for (const f of ['#meter-fill', '#strip-fill']) $(f).style.width = pct + '%';
  $('.meter.big').setAttribute('aria-valuenow', String(pct));
  $('#meter-text').textContent = `${fmt.format(c.requests)} von ${fmt.format(s.budget)} Abfragen`;
  $('#strip-text').textContent = `${fmt.format(c.nodes)} Knoten · ${fmt.format(c.edges)} Verbindungen · ${fmt.format(c.requests)} / ${fmt.format(s.budget)}`;
  $('#sources').replaceChildren(...Object.entries(st.sources).sort((a, b) => b[1] - a[1]).map(([k, n]) => el('span', {}, k, el('b', {}, fmt.format(n)))));
  $('#feed').replaceChildren(...st.feed.slice(-30).reverse().map((f) => el('li', {}, el('span', {}, f.text), el('small', {}, `${f.via} · ${f.conf.toFixed(2)}`))));
  $('#errors').replaceChildren(...(c.errors ? [el('div', { class: 'card' }, el('details', {}, el('summary', {}, `${fmt.format(c.errors)} Fehler`),
    el('ul', {}, s.errors.map((x) => el('li', {}, `${x.source}: ${x.msg} (${x.entity})`)))))] : []));
}

/* ---------- Graph ---------- */

const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

function styleSheet() {
  const ink = css('--ink'), bg = css('--bg');
  return [
    { selector: 'node', style: { 'background-color': (n) => tcol(n.data('type')), shape: (n) => TYPES[n.data('type')]?.shape || 'ellipse',
      width: (n) => 16 + Math.min(18, n.degree() * 2), height: (n) => 16 + Math.min(18, n.degree() * 2),
      label: '', color: ink, 'font-size': 11, 'text-valign': 'bottom', 'text-margin-y': 5, 'text-wrap': 'ellipsis', 'text-max-width': 130,
      'text-background-color': bg, 'text-background-opacity': 0.85, 'text-background-padding': 2, 'text-background-shape': 'roundrectangle',
      'border-width': 0, 'transition-property': 'opacity', 'transition-duration': 120 } },
    { selector: 'node.lbl, node.hov', style: { label: 'data(label)' } },
    { selector: 'node[cl]', style: { 'border-width': 3, 'border-color': (n) => CLUSTER_COLORS[n.data('cl') % CLUSTER_COLORS.length] } },
    { selector: 'node[depth = 0]', style: { 'font-weight': 'bold', 'border-width': 3, 'border-color': ink } },
    { selector: 'edge', style: { width: (e) => 1 + 3 * e.data('conf'), 'line-color': css('--edge'), opacity: (e) => 0.25 + 0.65 * e.data('conf'),
      'line-style': (e) => (e.data('conf') < 0.5 ? 'dashed' : 'solid'), 'curve-style': 'bezier', 'transition-property': 'opacity', 'transition-duration': 120 } },
    { selector: ':selected', style: { 'overlay-color': css('--accent'), 'overlay-opacity': 0.2, 'overlay-padding': 7 } },
    { selector: '.dim', style: { opacity: 0.12 } },
    { selector: '.gone', style: { display: 'none' } },
  ];
}

// Beschriftung nur, wo sie hilft: Startknoten, Knoten mit vielen Verbindungen, Auswahl samt Nachbarn, bei Zoom alle
function updateLabels() {
  const cy = st.cy, z = cy.zoom();
  cy.batch(() => cy.nodes().forEach((n) => n.toggleClass('lbl', z >= 1.1 || n.data('depth') === 0 || n.degree() >= 4 || n.selected() || n.hasClass('nb'))));
}

function focusNode(node) {
  const cy = st.cy;
  cy.batch(() => {
    cy.elements().removeClass('nb').addClass('dim');
    const hood = node.closedNeighborhood();
    hood.removeClass('dim');
    hood.nodes().not(node).addClass('nb');
  });
  updateLabels();
}

function clearFocus() {
  if (!st.cy) return;
  st.cy.elements().removeClass('dim nb');
  updateLabels();
}

function initGraph() {
  if (st.cy) return;
  st.cy = cytoscape({ container: $('#cy'), style: styleSheet(), minZoom: 0.1, maxZoom: 3 });
  st.cy.on('tap', 'node', (e) => showNode(e.target, false));
  st.cy.on('mouseover', 'node', (e) => e.target.addClass('hov'));
  st.cy.on('mouseout', 'node', (e) => e.target.removeClass('hov'));
  let zt;
  st.cy.on('zoom', () => { clearTimeout(zt); zt = setTimeout(updateLabels, 80); });
  st.cy.on('tap', (e) => { if (e.target === st.cy) closeDrawer(); });
}

function label(n) {
  const v = n.value;
  const s = n.type === 'url' ? v.replace(/^https?:\/\//, '') : n.type === 'key' ? v.slice(0, 16) + '…' : v;
  return s.length > 30 ? s.slice(0, 29) + '…' : s;
}

// Startposition aus der ID statt aus Math.random: derselbe Fall ergibt immer dasselbe Bild
function unit(id, salt) {
  let h = 2166136261 ^ salt;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 16777619);
  return ((h >>> 0) % 10000) / 10000;
}

function addToGraph(g) {
  const cy = st.cy;
  const fresh = [];
  for (const n of g.nodes) {
    if (cy.getElementById(n.id).nonempty()) continue;
    fresh.push({ group: 'nodes', data: { id: n.id, type: n.type, label: label(n), value: n.value, attrs: n.attrs, depth: n.depth } });
  }
  cy.add(fresh);
  const edges = [];
  for (const e of g.edges) {
    if (cy.getElementById(e.src).empty() || cy.getElementById(e.dst).empty()) continue;
    edges.push({ group: 'edges', data: { id: 'e' + e.id, source: e.src, target: e.dst, rel: e.type, via: e.source, conf: e.confidence, evidence: e.evidence } });
  }
  cy.add(edges);
  // neue Knoten starten neben einem bekannten Nachbarn, damit sich das Bild nicht wild umsortiert
  for (const f of fresh) {
    const node = cy.getElementById(f.data.id);
    const nb = node.neighborhood('node').filter((x) => x.id() !== node.id() && x.scratch('placed'));
    const base = nb.nonempty() ? nb[0].position() : { x: 300, y: 200 };
    node.position({ x: base.x + (unit(f.data.id, 1) - 0.5) * 80, y: base.y + (unit(f.data.id, 2) - 0.5) * 80 });
    node.scratch('placed', true);
  }
  if (fresh.length || edges.length) layout(cy.nodes().length === fresh.length);
  $('#empty').hidden = cy.nodes().nonempty();
}

function layout(first) {
  const now = Date.now();
  if (!first && now - st.layoutAt < 1500) return;
  st.layoutAt = now;
  st.cy.layout({ name: 'cose', animate: false, randomize: false, fit: false, nodeDimensionsIncludeLabels: true,
    numIter: 800, idealEdgeLength: () => 110, nodeRepulsion: () => 40000, nodeOverlap: 40, gravity: 0.6, componentSpacing: 100 }).run();
  if (first) fitView();
}

// Kleine Faelle werden nicht riesig aufgezogen; ist der Reiter verborgen, passiert es beim Einblenden
function fitView() {
  const cy = st.cy;
  if (!$('#cy').offsetWidth) { st.needFit = true; return; }
  st.needFit = false;
  cy.resize();
  cy.fit(undefined, 60);
  if (cy.zoom() > 1) { cy.zoom(1); cy.center(); }
  updateLabels();
}

function applyFilters() {
  const cy = st.cy;
  cy.batch(() => {
    cy.edges().forEach((e) => e.toggleClass('gone', e.data('conf') < st.min));
    cy.nodes().forEach((n) => {
      const typeOff = st.hidden.has(n.data('type'));
      const orphan = n.data('depth') > 0 && n.connectedEdges().filter((e) => !e.hasClass('gone')).empty();
      n.toggleClass('gone', typeOff || orphan);
    });
    cy.edges().forEach((e) => { if (e.source().hasClass('gone') || e.target().hasClass('gone')) e.addClass('gone'); });
  });
}

async function refreshClusters() {
  const cy = st.cy;
  if (!st.caseId || !cy) return;
  if (!st.clusters) { cy.nodes().forEach((n) => n.removeData('cl')); return; }
  try {
    const map = await api(`/cases/${st.caseId}/clusters?min_conf=${Math.max(st.min, 0.5)}`);
    const sizes = {};
    Object.values(map).forEach((c) => { sizes[c] = (sizes[c] || 0) + 1; });
    cy.batch(() => cy.nodes().forEach((n) => {
      const c = map[n.id()];
      if (c !== undefined && sizes[c] > 1) n.data('cl', c); else n.removeData('cl');
    }));
  } catch { /* naechster Durchlauf */ }
}

// Nur Typen anbieten, die im Fall vorkommen
function updateTypeChips() {
  const present = new Set(st.cy.nodes().map((n) => n.data('type')));
  document.querySelectorAll('.type').forEach((b) => { b.hidden = !present.has(b.dataset.t); });
}

function setupTools() {
  const box = $('#types');
  for (const [t, d] of Object.entries(TYPES)) {
    const b = el('button', { class: 'type', type: 'button', 'aria-pressed': 'true', hidden: true }, el('i'), d.name);
    b.dataset.t = t;
    b.style.setProperty('--c', tcol(t));
    b.style.setProperty('--r', d.r);
    b.addEventListener('click', () => {
      const off = !st.hidden.has(t);
      off ? st.hidden.add(t) : st.hidden.delete(t);
      b.setAttribute('aria-pressed', String(!off));
      applyFilters();
    });
    box.append(b);
  }
  let timer;
  $('#min-conf').addEventListener('input', (e) => {
    st.min = +e.target.value;
    $('#min-out').textContent = st.min.toFixed(2);
    applyFilters();
    clearTimeout(timer);
    timer = setTimeout(refreshClusters, 250);
  });
  $('#cluster-on').addEventListener('change', (e) => { st.clusters = e.target.checked; refreshClusters(); });
  $('#fit').addEventListener('click', fitView);
}

/* ---------- Detail-Leiste ---------- */

function showNode(node, instant) {
  const d = node.data(), drawer = $('#drawer');
  const kind = TYPES[d.type]?.name || d.type;
  const attrs = Object.entries(d.attrs || {}).filter(([, v]) => v !== null && v !== '');
  const links = node.connectedEdges().filter((e) => !e.hasClass('gone')).sort((a, b) => b.data('conf') - a.data('conf'));
  $('#drawer-body').replaceChildren(
    el('h3', {}, d.value), el('div', { class: 'kind' }, `${kind} · Tiefe ${d.depth}${d.cl !== undefined ? ` · Cluster ${d.cl + 1}` : ''}`),
    attrs.length ? el('dl', {}, attrs.flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, String(v))])) : null,
    el('h2', {}, `Verbindungen (${links.length})`),
    el('ul', { class: 'links' }, links.map((e) => {
      const other = e.source().id() === node.id() ? e.target() : e.source();
      return el('li', { onclick: () => { other.select(); st.cy.center(other); showNode(other, true); } },
        el('b', {}, other.data('value')),
        el('small', {}, `${e.data('rel')} · ${e.data('via')} · Vertrauen ${e.data('conf').toFixed(2)}`),
        e.data('evidence') ? el('small', {}, e.data('evidence')) : null);
    })));
  focusNode(node);
  drawer.classList.toggle('instant', !!instant);
  drawer.classList.add('open');
  drawer.setAttribute('aria-hidden', 'false');
}

function closeDrawer(instant) {
  const drawer = $('#drawer');
  drawer.classList.toggle('instant', !!instant);
  drawer.classList.remove('open');
  drawer.setAttribute('aria-hidden', 'true');
  if (st.cy) { st.cy.elements(':selected').unselect(); clearFocus(); }
}

/* ---------- Funde ---------- */

function rows() {
  return st.cy.nodes().not('.gone').map((n) => {
    const es = n.connectedEdges().not('.gone');
    return { n, value: n.data('value'), type: TYPES[n.data('type')]?.name || n.data('type'), t: n.data('type'),
      conf: es.length ? Math.max(...es.map((e) => e.data('conf'))) : 0, deg: es.length, src: [...new Set(es.map((e) => e.data('via')))].join(', ') };
  });
}

function renderTable() {
  if (st.tab !== 'funde' || !st.cy || !st.caseId) return;
  const q = st.q.toLowerCase(), { k, dir } = st.sort;
  const all = rows(), list = all.filter((r) => !q || `${r.value} ${r.type} ${r.src}`.toLowerCase().includes(q))
    .sort((a, b) => (typeof a[k] === 'number' ? a[k] - b[k] : String(a[k]).localeCompare(String(b[k]), 'de')) * dir);
  $('#tbl-count').textContent = `${fmt.format(list.length)} von ${fmt.format(all.length)}`;
  document.querySelectorAll('#p-tbl th').forEach((th) => {
    const on = th.querySelector('button').dataset.k === k;
    on ? th.setAttribute('aria-sort', dir > 0 ? 'ascending' : 'descending') : th.removeAttribute('aria-sort');
  });
  const pick = (r) => { st.pending = r.n.id(); location.hash = `#fall/${st.caseId}/netz`; };
  $('#tbl-body').replaceChildren(...list.slice(0, 500).map((r) => {
    const tr = el('tr', { tabindex: '0', onclick: () => pick(r), onkeydown: (e) => { if (e.key === 'Enter') pick(r); } },
      el('td', { title: r.value }, r.value), el('td', {}, el('i'), r.type), el('td', { class: 'num' }, r.conf.toFixed(2)),
      el('td', { class: 'num' }, String(r.deg)), el('td', {}, r.src));
    tr.querySelector('i').style.setProperty('--c', tcol(r.t));
    return tr;
  }));
}

function setupTable() {
  let t;
  $('#tbl-q').addEventListener('input', (e) => { st.q = e.target.value; clearTimeout(t); t = setTimeout(renderTable, 120); });
  document.querySelectorAll('#p-tbl th button').forEach((b) => b.addEventListener('click', () => {
    st.sort = { k: b.dataset.k, dir: st.sort.k === b.dataset.k ? -st.sort.dir : (['value', 'type', 'src'].includes(b.dataset.k) ? 1 : -1) };
    renderTable();
  }));
  // waehrend der Suche neue Funde nachladen, ohne bei jedem Takt neu zu zeichnen
  setInterval(renderTable, 2000);
}

/* ---------- Start ---------- */

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { closeDrawer(true); closePop(true); }  // Tastatur: ohne Animation
});
document.addEventListener('click', (e) => { if (!e.target.closest('.bar-right')) closePop(); });
$('#drawer-close').addEventListener('click', () => closeDrawer());
$('#theme-btn').addEventListener('click', () => setTheme(theme() === 'dark' ? 'light' : 'dark', true));
setupGate();
setupForm();
setupTools();
setupTable();
pollTunnel();
