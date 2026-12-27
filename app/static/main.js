// Screens: upload, progress, the 3D home with rooms and device controls.
import { icons, CATEGORY } from './icons.js';

const app = document.getElementById('app');
const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let cleanup = null;

function toast(text, ms = 2200) {
  const t = $('#toast');
  t.innerHTML = `<span class="dot">${icons.check}</span><span>${esc(text)}</span>`;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, ms);
}

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  return r.json();
}

// ---------- router -----------------------------------------------------------------------------------------
async function route() {
  if (cleanup) { cleanup(); cleanup = null; }
  const [, page, id] = location.hash.split('/');
  if (page === 'upload') return uploadPage();
  if (page === 'progress' && id) return progressPage(id);
  if (page === 'home' && id) return homePage(id);
  if (page === 'homes') return homesPage();
  try {
    const homes = await api('/api/homes');
    location.replace(homes.length ? `#/home/${homes[0].id}` : '#/upload');
  } catch { location.replace('#/upload'); }
}
window.addEventListener('hashchange', route);
route();

// ---------- upload -----------------------------------------------------------------------------------------
function guessRoom(filename) {
  let n = filename.replace(/\.[^.]+$/, '').replace(/[_\-.]+/g, ' ').replace(/\s+/g, ' ').trim();
  if (/^(img|dsc|pxl|photo|image|screenshot)\b/i.test(n) || /^\d+[\d ]*$/.test(n)) return '';
  n = n.replace(/\b\d{3,}\b/g, '').trim();
  return n ? n[0].toUpperCase() + n.slice(1) : '';
}

async function uploadPage() {
  const files = [];
  app.innerHTML = `
  <main class="page">
    <button class="back" id="back" hidden>${icons.back} Back to my home</button>
    <h1>Build your 3D home</h1>
    <p class="lead">Add your floor plans, elevations and photos of each room. The more you add, the better the model. Name each photo after its room, or we'll work it out.</p>
    <label class="drop" id="drop">
      ${icons.upload}
      <b>Add plans and photos</b>
      <span>PDF plans, drawings and room photos (JPG, PNG, HEIC)</span>
      <input type="file" id="pick" multiple accept=".pdf,image/*" hidden>
    </label>
    <ul class="files" id="files"></ul>
    <div class="notice" id="nokey" hidden>No Claude key is set on this computer, so room names, sizes and furniture will be rougher guesses. Add ANTHROPIC_API_KEY to the .env file to fix this.</div>
    <details class="more">
      <summary>Add details (optional)</summary>
      <div class="field"><label for="hname">Home name</label><input id="hname" placeholder="e.g. Flat 12" maxlength="60"></div>
      <div class="field"><label for="notes">Anything that helps read the plans</label><textarea id="notes" rows="3" placeholder="e.g. My flat is 12, the grey one on the sheet. The ceilings are 3 m high."></textarea></div>
    </details>
  </main>
  <div class="bottom-cta"><button class="btn primary" id="go" disabled>Build my 3D home</button></div>`;

  api('/api/status').then((s) => { $('#nokey').hidden = s.claude; }).catch(() => {});
  api('/api/homes').then((h) => { if (h.length) { const b = $('#back'); b.hidden = false; b.onclick = () => { location.hash = `#/home/${h[0].id}`; }; } }).catch(() => {});

  const list = $('#files');
  const render = () => {
    list.innerHTML = '';
    files.forEach((f, i) => {
      const li = document.createElement('li');
      li.className = 'file glass';
      const isImg = f.file.type.startsWith('image/');
      li.innerHTML = `
        <div class="thumb" ${isImg && f.url ? `style="background-image:url('${f.url}')"` : ''}>${isImg ? '' : 'PDF'}</div>
        <div style="min-width:0">
          <div class="name">${esc(f.file.name)}</div>
          <div class="seg"><button data-k="plan" class="${f.kind === 'plan' ? 'on' : ''}">Plan or drawing</button><button data-k="photo" class="${f.kind === 'photo' ? 'on' : ''}">Room photo</button></div>
          ${f.kind === 'photo' ? `<input class="room" placeholder="Which room? (optional)" value="${esc(f.room)}">` : ''}
        </div>
        <button class="icon-btn" aria-label="Remove">${icons.close}</button>`;
      li.querySelectorAll('.seg button').forEach((b) => b.onclick = () => { f.kind = b.dataset.k; render(); });
      const inp = li.querySelector('input.room');
      if (inp) inp.oninput = () => { f.room = inp.value; };
      li.querySelector('.icon-btn').onclick = () => { if (f.url) URL.revokeObjectURL(f.url); files.splice(i, 1); render(); };
      list.appendChild(li);
    });
    $('#go').disabled = !files.some((f) => f.kind === 'plan');
    $('#go').textContent = files.length && !files.some((f) => f.kind === 'plan') ? 'Add at least one floor plan' : 'Build my 3D home';
  };
  const add = (fl) => {
    for (const file of fl) {
      if (!/\.(pdf|png|jpe?g|webp|heic)$/i.test(file.name)) continue;
      const isPdf = /\.pdf$/i.test(file.name);
      const browserCanShow = /\.(png|jpe?g|webp)$/i.test(file.name);
      files.push({ file, kind: isPdf ? 'plan' : 'photo', room: isPdf ? '' : guessRoom(file.name), url: browserCanShow ? URL.createObjectURL(file) : null });
    }
    render();
  };
  $('#pick').onchange = (e) => { add(e.target.files); e.target.value = ''; };
  const drop = $('#drop');
  ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => add(e.dataTransfer.files));

  $('#go').onclick = () => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f.file, f.file.name));
    fd.append('meta', JSON.stringify({ name: $('#hname').value.trim(), notes: $('#notes').value.trim(), files: files.map((f) => ({ kind: f.kind, room: f.room })) }));
    showUploading(fd);
  };
}

function showUploading(fd) {
  app.innerHTML = progressShell();
  setProgress({ percent: 0, message: 'Uploading your files', steps: [] }, 0);
  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/homes');
  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) setProgress({ percent: 0, message: `Uploading your files (${Math.round((e.loaded / e.total) * 100)}%)`, steps: [] }, 0);
  };
  xhr.onload = () => {
    let body = {};
    try { body = JSON.parse(xhr.responseText); } catch { /* ignore */ }
    if (xhr.status >= 200 && xhr.status < 300) location.hash = `#/progress/${body.home_id}`;
    else showError(body.detail || 'The upload failed.');
  };
  xhr.onerror = () => showError('The upload failed. Check this device is on the same network as the home computer.');
  xhr.send(fd);
}

// ---------- progress ---------------------------------------------------------------------------------------
function progressShell() {
  return `
  <main class="progress-page"><div class="progress-card">
    <div class="pct" id="pct">0<small>%</small></div>
    <div class="msg" id="msg">Starting</div>
    <div class="bar"><i id="fill"></i></div>
    <ul class="steps" id="steps"></ul>
    <div class="elapsed" id="elapsed"></div>
    <div id="err"></div>
  </div></main>`;
}
function setProgress(s, elapsed) {
  const pct = Math.floor(s.percent || 0);
  $('#pct').innerHTML = `${pct}<small>%</small>`;
  $('#msg').textContent = s.message || '';
  $('#fill').style.width = `${Math.max(2, s.percent || 0)}%`;
  $('#steps').innerHTML = (s.steps || []).map((st) => `
    <li class="${st.status}"><span class="st">${st.status === 'done' ? icons.check : ''}</span>
    <span>${esc(st.label)}${st.note ? `<span class="note">${esc(st.note)}</span>` : ''}</span></li>`).join('');
  if (elapsed) {
    const m = Math.floor(elapsed / 60), sec = Math.floor(elapsed % 60);
    $('#elapsed').textContent = `${m ? m + ' min ' : ''}${sec} s · usually 2 to 4 minutes`;
  }
}
function showError(msg) {
  const e = $('#err');
  if (!e) { app.innerHTML = progressShell(); return showError(msg); }
  e.innerHTML = `<div class="error-box">${esc(msg)}</div><div class="row-btns"><button class="btn" onclick="location.hash='#/upload'">Try again</button></div>`;
  $('#fill').style.background = 'var(--danger)';
}

function progressPage(id) {
  app.innerHTML = progressShell();
  let stop = false;
  const tick = async () => {
    if (stop) return;
    try {
      const s = await api(`/api/homes/${id}/job`);
      setProgress(s, Date.now() / 1000 - s.started);
      if (s.error) return showError(s.error);
      if (s.done) { setTimeout(() => { if (!stop) location.hash = `#/home/${id}`; }, 900); return; }
    } catch { /* the server may be busy; try again */ }
    setTimeout(tick, 1000);
  };
  tick();
  cleanup = () => { stop = true; };
}

// ---------- list of homes -------------------------------------------------------------------------------
async function homesPage() {
  const homes = await api('/api/homes').catch(() => []);
  app.innerHTML = `<main class="page"><button class="back" onclick="history.back()">${icons.back} Back</button><h1>Your homes</h1>
    <div class="home-list">${homes.map((h) => `<a class="glass" href="#/home/${h.id}">${esc(h.name)}<span>${h.rooms} rooms · ${esc(h.created || '')}</span></a>`).join('')}</div>
    <div class="row-btns" style="justify-content:flex-start;margin-top:20px"><button class="btn primary" onclick="location.hash='#/upload'">Build a new one</button></div></main>`;
}

// ---------- the 3D home ------------------------------------------------------------------------------------
function stateText(d) {
  const s = d.state || {};
  switch (d.category) {
    case 'light': case 'lamp': return s.on ? `On · ${s.brightness ?? 80}%` : 'Off';
    case 'ac': return s.on ? `${s.temp}° · ${s.mode === 'heat' ? 'Heat' : s.mode === 'fan' ? 'Fan' : s.mode === 'auto' ? 'Auto' : 'Cool'}` : `Off · set ${s.temp}°`;
    case 'curtain': return (s.open ?? 100) >= 100 ? 'Open' : (s.open ?? 100) <= 0 ? 'Closed' : `${s.open}% open`;
    case 'voice_spot': return s.on === false ? 'Off' : s.mic === false ? 'Mic muted' : 'Listening';
    default: return '';
  }
}
function isOn(d) {
  const s = d.state || {};
  if (d.category === 'curtain') return (s.open ?? 100) > 0;
  if (d.category === 'voice_spot') return s.on !== false;
  return !!s.on;
}

async function homePage(id) {
  app.innerHTML = `<div class="empty"><div class="msg" style="color:var(--muted)">Loading your home…</div></div>`;
  let home;
  try { home = await api(`/api/homes/${id}`); } catch {
    try { const j = await api(`/api/homes/${id}/job`); if (!j.done) { location.replace(`#/progress/${id}`); return; } } catch { /* fall through */ }
    app.innerHTML = `<div class="empty"><div><h1>Home not found</h1><button class="btn primary" onclick="location.hash='#/upload'">Build a home</button></div></div>`;
    return;
  }
  const { Viewer } = await import('./viewer.js');
  app.innerHTML = `
  <div class="viewer" id="viewer">
    <div id="stage" style="position:absolute;inset:0;z-index:0"></div>
    <header class="top">
      <div class="title-row">
        <div><h1 id="hname" aria-live="polite"></h1><div class="sub" id="hsub"></div></div>
        <div class="title-btns">
          <button class="icon-btn glass" id="walkroom" hidden>${icons.light}</button>
          <button class="icon-btn glass" id="info" aria-label="About this model">${icons.info}</button>
        </div>
      </div>
      <nav class="tabs glass" id="tabs">
        <button data-m="3d" class="on">Home</button>
        <button data-m="plan">Floor plan</button>
        <button data-m="walk">Walk through</button>
      </nav>
    </header>
    <div class="minimap glass" id="minimap" hidden></div>
    <div class="walk-hint glass" id="walkhint" hidden></div>
    <section class="sheet" id="sheet"><div class="grab"></div><div id="sheet-body"></div></section>
    <nav class="tabbar glass" id="tabbar">
      <button data-t="home" class="on">${icons.home}Home</button>
      <button data-t="rooms">${icons.rooms}Rooms</button>
      <button data-t="new">${icons.upload}New</button>
    </nav>
  </div>`;

  const names = {};
  const devices = home.devices;
  let roomByKey = Object.fromEntries(home.rooms.map((r) => [r.key, r]));
  const fixDraft = {};          // what was typed and picked in each room's "Fix this room" box
  const fixResult = {};         // what Claude last did in each room
  // swap in a changed home (after a fix or undo), keeping the same devices list object
  const useHome = (h) => {
    home = h;
    devices.length = 0;
    devices.push(...h.devices);
    roomByKey = Object.fromEntries(h.rooms.map((r) => [r.key, r]));
    viewer.rebuild(h);
    drawMap();
    showTitle();
  };
  let current = null;          // selected room key
  let sheetMode = null;
  let walkKey = null;          // the room you are standing in, when walking through
  let walked = false;          // has walked once, so the hint can go
  let saveTimer = null;
  const save = () => {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      api(`/api/homes/${id}/state`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ devices, names }) }).catch(() => toast('Could not save. Is the home computer on?'));
    }, 500);
  };

  const viewer = new Viewer($('#stage'), home, {
    onRoom: (key) => {
      if (viewer.walk.choosing) { if (key) stepInto(key); return; }
      if (key) openRoom(key); else closeSheet();
    },
    onWalk: (key) => { walkKey = key; showTitle(); showWalk(); },
    onDevice: (devId) => { const d = devices.find((x) => x.id === devId); if (d) { openRoom(d.room, false); openDevice(d); } },
  });
  cleanup = () => viewer.dispose();

  const sheet = $('#sheet'), body = $('#sheet-body');
  // keep the 3D picture centred in the part of the screen the panel leaves free
  const fitInset = () => {
    if (!sheet.isConnected) return;
    $('#viewer').classList.toggle('sheet-open', sheet.classList.contains('open'));
    if (!sheet.classList.contains('open')) return viewer.setInset(0, 0);
    const wide = window.innerWidth >= 900;      // sizes without the slide-in movement
    viewer.setInset(wide ? sheet.offsetWidth + 18 : 0, wide ? 0 : Math.min(sheet.offsetHeight, window.innerHeight * 0.6));
  };
  new MutationObserver(fitInset).observe(sheet, { attributes: true, attributeFilter: ['class'] });
  new ResizeObserver(fitInset).observe(sheet);
  const setTab = (t) => $('#tabbar').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.t === t));
  function closeSheet() {
    sheet.classList.remove('open');
    sheetMode = null;
    current = null;
    viewer.select(null);
    setTab(viewer.walk.active || viewer.walk.choosing ? null : 'home');
  }

  // ----- tabs
  $('#tabs').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    $('#tabs').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
    if (current) { sheet.classList.remove('open'); current = null; viewer.select(null); }
    if (b.dataset.m === 'walk') {
      if (viewer.walk.active) return;
      if (viewer.mode !== '3d') viewer.setMode('3d');
      viewer.walk.choose();
      setTab(null);
    } else { viewer.setMode(b.dataset.m); setTab('home'); }
    showTitle();
    showWalk();
  });
  $('#tabbar').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.t === 'new') { location.hash = '#/upload'; return; }
    if (b.dataset.t === 'home') {
      closeSheet();
      viewer.setMode(viewer.mode === 'plan' ? 'plan' : '3d');
      $('#tabs').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x.dataset.m === viewer.mode));
      setTab('home');
      showTitle();
      showWalk();
      return;
    }
    if (b.dataset.t === 'rooms') { setTab('rooms'); openRoomsList(); }
  });
  $('#info').onclick = openInfo;

  // ----- walking through
  function showTitle() {
    const r = walkKey && roomByKey[walkKey];
    $('#hname').textContent = r ? r.name : home.name;
    $('#hsub').textContent = r ? `${r.area_m2} m² · ${home.name}`
      : `${home.indoor_m2} m² indoors${home.outdoor_m2 ? ` · ${home.outdoor_m2} m² outdoors` : ''} · ${home.rooms.length} rooms`;
    $('#walkroom').hidden = !r;
    if (r) $('#walkroom').setAttribute('aria-label', `Lights and controls in ${r.name}`);
  }
  function showWalk() {
    const w = viewer.walk, hint = $('#walkhint');
    $('#minimap').hidden = !w.active;
    const touch = window.matchMedia('(pointer: coarse)').matches;
    hint.textContent = w.choosing ? 'Tap a room to step inside' : touch ? 'Tap the floor to walk · drag to look around' : 'Click the floor to walk · drag to look around · arrow keys work too';
    hint.hidden = !(w.choosing || (w.active && !walked));
    if (w.active) $('#minimap').querySelectorAll('[data-k]').forEach((p) => p.classList.toggle('on', p.dataset.k === walkKey));
  }
  function stepInto(key) {
    sheet.classList.remove('open');
    current = null;
    viewer.walk.enter(key);
    setTab(null);
    showWalk();
  }
  function drawMap() {
    const [x0, y0, x1, y1] = home.bounds, m = 0.6;
    $('#minimap').innerHTML = `<svg viewBox="${x0 - m} ${y0 - m} ${x1 - x0 + 2 * m} ${y1 - y0 + 2 * m}" role="group" aria-label="Map of the home">
      ${home.rooms.map((r) => `<path data-k="${r.key}" class="${r.outdoor ? 'out' : ''}" d="M${r.outline.map((p) => p.join(' ')).join('L')}Z"><title>${esc(r.name)}</title></path>`).join('')}
      <g id="me"><path class="cone" d="M0 0L-1.9 -3.4A3.9 3.9 0 0 1 1.9 -3.4Z"/><circle r="0.62"/></g></svg>`;
  }
  drawMap();
  showTitle();
  $('#minimap').addEventListener('click', (e) => { const p = e.target.closest('[data-k]'); if (p) viewer.walk.go(p.dataset.k); });
  $('#walkroom').onclick = () => (sheet.classList.contains('open') ? closeSheet() : openRoom(walkKey, false));
  viewer.walk.onPose = (x, y, yaw) => $('#me')?.setAttribute('transform', `translate(${x.toFixed(2)} ${y.toFixed(2)}) rotate(${(-yaw * 180 / Math.PI).toFixed(1)})`);
  viewer.walk.onMove = () => { if (!walked) { walked = true; showWalk(); } };

  // ----- room sheet
  function openRoom(key, fly = true) {
    current = key;
    sheetMode = 'room';
    setTab('rooms');
    renderRoom();
    sheet.classList.add('open');
    fitInset();
    if (fly || viewer.selected !== key) viewer.select(key);
  }
  function renderRoom() {
    const r = roomByKey[current];
    const ds = devices.filter((d) => d.room === current);
    const onCount = ds.filter((d) => (d.category === 'light' || d.category === 'lamp') && d.state.on).length;
    body.innerHTML = `
      <div class="sheet-head">
        <div><h2 id="rname">${esc(r.name)} <button class="icon-btn" id="ren" aria-label="Rename" style="width:32px;height:32px">${icons.pencil}</button></h2>
        <div class="meta">${r.area_m2} m² · ${ds.length} device${ds.length === 1 ? '' : 's'}${onCount ? ` · ${onCount} light${onCount > 1 ? 's' : ''} on` : ''}</div></div>
        <button class="icon-btn" id="x" aria-label="Close">${icons.close}</button>
      </div>
      <div class="sheet-actions">
        ${ds.some((d) => d.category === 'light' || d.category === 'lamp') ? `<button class="chip accent" id="allon">All lights on</button><button class="chip" id="alloff">All off</button>` : ''}
      </div>
      <div class="dev-grid">
        ${ds.map((d) => `
          <div class="dev ${isOn(d) && d.category !== 'curtain' ? 'on' : ''} ${d.category === 'ac' ? 'cool' : ''}" data-id="${d.id}" role="button" tabindex="0">
            <span class="ic">${icons[d.category]}</span>
            <span><div class="nm">${esc(d.name)}</div><div class="stt">${esc(stateText(d))}</div></span>
            <button class="more" data-more="${d.id}" aria-label="Settings">${icons.more}</button>
          </div>`).join('')}
        <button class="dev add" id="add">${icons.plus}<span>Add a device</span></button>
      </div>
      ${r.photos?.length ? `<div class="photos">${r.photos.map((p) => `<img src="${esc(p)}" alt="Photo of ${esc(r.name)}">`).join('')}</div>` : ''}
      <section class="fix">
        <h3>Fix this room</h3>
        <p class="hint">Tell Claude what's wrong and add photos if they help. For example: "There should be a door from here into the bedroom" or "The windows go from floor to ceiling".</p>
        <textarea id="fixtext" rows="3" placeholder="What should change in ${esc(r.name.toLowerCase())}?"></textarea>
        <div class="fix-photos" id="fixphotos"></div>
        <div class="fix-row">
          <label class="btn ghost">${icons.upload} Add photos<input type="file" id="fixpick" accept="image/*" multiple hidden></label>
          <button class="btn primary" id="fixgo">Fix it</button>
        </div>
        <div id="fixstatus"></div>
      </section>`;
    $('#x', body).onclick = closeSheet;
    $('#ren', body).onclick = renameRoom;
    $('#add', body).onclick = openAdd;
    setupFix(r);
    const all = (on) => { ds.forEach((d) => { if (d.category === 'light' || d.category === 'lamp') { d.state.on = on; viewer.updateDevice(d); } }); save(); renderRoom(); toast(`${r.name} · lights ${on ? 'on' : 'off'}`); };
    $('#allon', body) && ($('#allon', body).onclick = () => all(true));
    $('#alloff', body) && ($('#alloff', body).onclick = () => all(false));
    body.querySelectorAll('.dev[data-id]').forEach((el) => {
      el.addEventListener('click', (e) => {
        const d = devices.find((x) => x.id === el.dataset.id);
        if (e.target.closest('[data-more]')) { openDevice(d); return; }
        quickToggle(d);
      });
    });
  }
  function quickToggle(d) {
    const s = d.state;
    if (d.category === 'curtain') s.open = (s.open ?? 100) > 0 ? 0 : 100;
    else if (d.category === 'voice_spot') s.mic = s.mic === false;
    else s.on = !s.on;
    viewer.updateDevice(d);
    save();
    toast(`${roomByKey[d.room].name} · ${d.name} · ${stateText(d)}`);
    if (sheetMode === 'room') renderRoom();
  }
  function renameRoom() {
    const r = roomByKey[current];
    const h = $('#rname', body);
    h.innerHTML = `<input id="rn" value="${esc(r.name)}" maxlength="40">`;
    const inp = $('#rn', body);
    inp.focus();
    inp.select();
    const done = () => {
      const v = inp.value.trim();
      if (v && v !== r.name) {
        r.name = v; names[r.key] = v;
        const lab = viewer.roomObjs[r.key].labelEl; lab.textContent = v;
        save();
      }
      renderRoom();
    };
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') done(); if (e.key === 'Escape') renderRoom(); });
    inp.addEventListener('blur', done);
  }

  // ----- fix this room
  function setupFix(r) {
    const draft = fixDraft[r.key] || (fixDraft[r.key] = { text: '', files: [] });
    const ta = $('#fixtext', body), list = $('#fixphotos', body), go = $('#fixgo', body), status = $('#fixstatus', body);
    ta.value = draft.text;
    ta.oninput = () => { draft.text = ta.value; };
    const showFiles = () => {
      list.innerHTML = draft.files.map((f, i) => `<span class="fp">${f.url ? `<img src="${f.url}" alt="">` : ''}<span>${esc(f.file.name)}</span><button data-i="${i}" aria-label="Remove">${icons.close}</button></span>`).join('');
      list.querySelectorAll('button').forEach((b) => b.onclick = () => { draft.files.splice(Number(b.dataset.i), 1); showFiles(); });
    };
    showFiles();
    $('#fixpick', body).onchange = (e) => {
      for (const file of e.target.files) draft.files.push({ file, url: /\.(png|jpe?g|webp)$/i.test(file.name) ? URL.createObjectURL(file) : null });
      e.target.value = '';
      showFiles();
    };
    const res = fixResult[r.key];
    if (res) showResult(status, res);
    if (draft.busy) showBusy(status, draft.busy);
    go.disabled = !!draft.busy;
    go.onclick = async () => {
      if (!draft.text.trim() && !draft.files.length) { toast('Say what is wrong, or add a photo'); ta.focus(); return; }
      const fd = new FormData();
      fd.append('text', draft.text.trim());
      draft.files.forEach((f) => fd.append('files', f.file, f.file.name));
      draft.busy = { percent: 3, message: 'Sending to Claude' };
      delete fixResult[r.key];
      go.disabled = true;
      showBusy(status, draft.busy);
      try {
        await api(`/api/homes/${id}/rooms/${r.key}/fix`, { method: 'POST', body: fd });
      } catch (e) { draft.busy = null; go.disabled = false; status.innerHTML = `<div class="fix-card err">${esc(e.message)}</div>`; return; }
      pollFix(r.key);
    };
  }
  function showBusy(el, s) {
    el.innerHTML = `<div class="fix-card"><div class="fix-msg">${esc(s.message)}</div><div class="bar small"><i style="width:${Math.max(3, s.percent)}%"></i></div></div>`;
  }
  function showResult(el, res) {
    el.innerHTML = `<div class="fix-card ${res.error ? 'err' : 'ok'}">
      ${res.error ? esc(res.error) : `<b>Done.</b> ${esc(res.summary || 'The room was updated.')}`}
      ${(res.questions || []).map((q) => `<p class="q">${esc(q)}</p>`).join('')}
      ${(res.skipped || []).length ? `<p class="q">Not done: ${esc(res.skipped.join('; '))}</p>` : ''}
      ${res.error ? '' : '<div class="fix-row"><button class="btn ghost" id="undo">Undo this change</button></div>'}</div>`;
    const u = $('#undo', el);
    if (u) u.onclick = undoLast;
  }
  async function pollFix(key) {
    const draft = fixDraft[key];
    for (;;) {
      await new Promise((ok) => setTimeout(ok, 1000));
      let s;
      try { s = await api(`/api/homes/${id}/fix`); } catch { continue; }
      if (s.error) { draft.busy = null; fixResult[key] = { error: s.error }; break; }
      draft.busy = { percent: s.percent, message: s.message };
      if (s.done) {
        draft.busy = null;
        draft.text = '';
        draft.files = [];
        fixResult[key] = s;
        useHome(await api(`/api/homes/${id}`));
        toast('Room updated');
        break;
      }
      if (current === key && sheetMode === 'room') showBusy($('#fixstatus', body), draft.busy);
    }
    if (current === key && sheetMode === 'room') renderRoom();
  }
  async function undoLast() {
    try {
      const r = await api(`/api/homes/${id}/undo`, { method: 'POST' });
      Object.keys(fixResult).forEach((k) => delete fixResult[k]);
      useHome(await api(`/api/homes/${id}`));
      toast('Change undone');
      if (sheetMode === 'room' && roomByKey[current]) renderRoom(); else if (sheetMode === 'info') openInfo();
      return r;
    } catch (e) { toast(e.message); }
  }

  // ----- one device
  function openDevice(d) {
    sheetMode = 'device';
    sheet.classList.add('open');
    const r = roomByKey[d.room];
    const s = d.state;
    const head = `<div class="sheet-head"><div><h2>${esc(d.name)}</h2><div class="meta">${esc(r.name)} · ${CATEGORY[d.category].label}</div></div>
      <button class="icon-btn" id="bk" aria-label="Back to room">${icons.back}</button></div>`;
    let inner = '';
    if (d.category === 'light' || d.category === 'lamp') {
      inner = `<div class="detail"><div class="big" id="val">${s.on ? s.brightness + '%' : 'Off'}</div><div class="lbl">Brightness</div>
        <input type="range" class="slider" id="sl" min="1" max="100" value="${s.brightness}">
        <div class="row-btns"><button class="btn ${s.on ? 'on' : ''}" id="on">On</button><button class="btn ${!s.on ? 'on' : ''}" id="off">Off</button></div></div>`;
    } else if (d.category === 'ac') {
      inner = `<div class="detail"><div class="big" id="val">${s.temp}°</div><div class="lbl" id="lbl">${s.on ? 'Cooling to this' : 'Off'}</div>
        <input type="range" class="slider" id="sl" min="16" max="30" step="0.5" value="${s.temp}">
        <div class="row-btns">${['cool', 'heat', 'fan', 'auto'].map((m) => `<button class="btn ${s.mode === m ? 'on' : ''}" data-mode="${m}">${m[0].toUpperCase() + m.slice(1)}</button>`).join('')}</div>
        <div class="row-btns"><button class="btn ${s.on ? 'on' : ''}" id="on">On</button><button class="btn ${!s.on ? 'on' : ''}" id="off">Off</button></div></div>`;
    } else if (d.category === 'curtain') {
      inner = `<div class="detail"><div class="big" id="val">${s.open}%</div><div class="lbl">Open</div>
        <input type="range" class="slider" id="sl" min="0" max="100" step="5" value="${s.open}">
        <div class="row-btns"><button class="btn" id="on">Open</button><button class="btn" id="off">Close</button></div></div>`;
    } else if (d.category === 'voice_spot') {
      inner = `<div class="detail">
        <div class="lbl" style="margin-top:6px">A speaker and microphone you can talk to in ${esc(r.name.toLowerCase())}.</div>
        ${s.on !== false && s.mic !== false ? '<div class="listening"><i></i><i></i><i></i><i></i></div><div class="lbl">Listening for "hey house"</div>' : `<div class="lbl" style="margin-top:14px">${s.on === false ? 'Switched off' : 'Microphone muted'}</div>`}
        <div class="big" id="val" style="font-size:44px">${s.volume}%</div><div class="lbl">Volume</div>
        <input type="range" class="slider" id="sl" min="0" max="100" step="5" value="${s.volume}">
        <div class="row-btns"><button class="btn ${s.mic !== false ? 'on' : ''}" id="mic">${s.mic !== false ? 'Mute microphone' : 'Unmute microphone'}</button>
        <button class="btn ${s.on !== false ? 'on' : ''}" id="pw">${s.on !== false ? 'Turn off' : 'Turn on'}</button></div></div>`;
    }
    body.innerHTML = head + inner + `<div class="row-btns" style="margin-top:22px"><button class="btn ghost" id="move">Move on the model</button><button class="btn ghost" id="del">${icons.trash.replace('<svg', '<svg style="width:16px;height:16px;vertical-align:-3px"')} Remove</button></div>`;
    $('#bk', body).onclick = () => openRoom(d.room, false);
    const sl = $('#sl', body);
    const paint = () => { if (sl) sl.style.setProperty('--v', `${((sl.value - sl.min) / (sl.max - sl.min)) * 100}%`); };
    paint();
    const commit = (msg) => { viewer.updateDevice(d); save(); if (msg) toast(`${r.name} · ${d.name} · ${msg}`); };
    if (sl) sl.oninput = () => {
      paint();
      const v = Number(sl.value);
      if (d.category === 'light' || d.category === 'lamp') { s.brightness = v; s.on = true; $('#val', body).textContent = v + '%'; }
      if (d.category === 'ac') { s.temp = v; $('#val', body).textContent = v + '°'; }
      if (d.category === 'curtain') { s.open = v; $('#val', body).textContent = v + '%'; }
      if (d.category === 'voice_spot') { s.volume = v; $('#val', body).textContent = v + '%'; }
      viewer.updateDevice(d);
    };
    if (sl) sl.onchange = () => commit(stateText(d));
    const on = $('#on', body), off = $('#off', body);
    if (d.category === 'curtain') {
      on.onclick = () => { s.open = 100; commit('Open'); openDevice(d); };
      off.onclick = () => { s.open = 0; commit('Closed'); openDevice(d); };
    } else if (on) {
      on.onclick = () => { s.on = true; commit('On'); openDevice(d); };
      off.onclick = () => { s.on = false; commit('Off'); openDevice(d); };
    }
    body.querySelectorAll('[data-mode]').forEach((b) => b.onclick = () => { s.mode = b.dataset.mode; s.on = true; commit(stateText(d)); openDevice(d); });
    const mic = $('#mic', body), pw = $('#pw', body);
    if (mic) mic.onclick = () => { s.mic = s.mic === false; commit(stateText(d)); openDevice(d); };
    if (pw) pw.onclick = () => { s.on = s.on === false; commit(stateText(d)); openDevice(d); };
    $('#move', body).onclick = () => {
      toast(`Tap a spot in ${r.name} to move it`, 4000);
      viewer.startPlacing(d.room, (x, y) => { d.x = x; d.y = y; viewer.removeDevice(d.id); viewer.addDevice(d); save(); toast(`${d.name} moved`); });
    };
    $('#del', body).onclick = () => {
      const i = devices.indexOf(d);
      if (i >= 0) devices.splice(i, 1);
      viewer.removeDevice(d.id);
      save();
      toast(`${d.name} removed`);
      openRoom(d.room, false);
    };
  }

  // ----- add a device
  function openAdd() {
    sheetMode = 'add';
    const r = roomByKey[current];
    body.innerHTML = `<div class="sheet-head"><div><h2>Add to ${esc(r.name)}</h2><div class="meta">Pick what to add, then tap where it goes</div></div>
      <button class="icon-btn" id="bk" aria-label="Back">${icons.back}</button></div>
      <div class="pick">${Object.entries(CATEGORY).map(([k, c]) => `<button data-c="${k}">${icons[k]}${c.label}</button>`).join('')}</div>`;
    $('#bk', body).onclick = () => openRoom(current, false);
    body.querySelectorAll('[data-c]').forEach((b) => b.onclick = () => {
      const cat = b.dataset.c;
      const defaults = { light: ['Ceiling light', 2.5, { on: true, brightness: 80 }], lamp: ['Lamp', 1.0, { on: true, brightness: 60 }],
        ac: ['AC', 2.3, { on: false, temp: 23, mode: 'cool' }], curtain: ['Curtain', 1.6, { open: 100 }], voice_spot: ['Voice spot', 1.2, { on: true, volume: 50, mic: true }] }[cat];
      toast(`Tap a spot in ${r.name} for the ${CATEGORY[cat].label.toLowerCase()}`, 5000);
      sheet.classList.remove('open');
      viewer.startPlacing(current, (x, y) => {
        const n = devices.reduce((m, d) => Math.max(m, parseInt(d.id.slice(1), 10) || 0), 0) + 1;
        const d = { id: `d${n}`, room: r.key, category: cat, name: defaults[0], x, y, z: defaults[1], state: { ...defaults[2] } };
        devices.push(d);
        viewer.addDevice(d);
        save();
        toast(`${d.name} added to ${r.name}`);
        openRoom(r.key, false);
      });
    });
  }

  // ----- list of rooms
  function openRoomsList() {
    sheetMode = 'rooms';
    current = null;
    viewer.select(null);
    const group = (title, rs) => rs.length ? `<h3>${title}</h3>${rs.map((r) => {
      const n = devices.filter((d) => d.room === r.key);
      const on = n.filter((d) => (d.category === 'light' || d.category === 'lamp') && d.state.on).length;
      return `<button data-k="${r.key}">${esc(r.name)}<span>${r.area_m2} m²${on ? ` · ${on} on` : ''}</span></button>`;
    }).join('')}` : '';
    const sorted = [...home.rooms].sort((a, b) => b.area_m2 - a.area_m2);
    body.innerHTML = `<div class="sheet-head"><div><h2>Rooms</h2><div class="meta">${viewer.walk.active || viewer.walk.choosing ? 'Tap a room to go there' : 'Tap a room, or tap it on the model'}</div></div>
      <button class="icon-btn" id="x" aria-label="Close">${icons.close}</button></div>
      <div class="rooms-list">${group('Indoors', sorted.filter((r) => !r.outdoor))}${group('Outdoors', sorted.filter((r) => r.outdoor))}</div>`;
    $('#x', body).onclick = closeSheet;
    body.querySelectorAll('[data-k]').forEach((b) => b.onclick = () => (viewer.walk.active || viewer.walk.choosing ? stepInto(b.dataset.k) : openRoom(b.dataset.k)));
    sheet.classList.add('open');
  }

  function openInfo() {
    sheetMode = 'info';
    const m = home.meta || {};
    body.innerHTML = `<div class="sheet-head"><div><h2>About this model</h2><div class="meta">${esc(m.created || '')}</div></div>
      <button class="icon-btn" id="x" aria-label="Close">${icons.close}</button></div>
      ${home.summary ? `<p style="color:var(--muted);line-height:1.45">${esc(home.summary)}</p>` : ''}
      ${home.undo_count ? `<div class="fix-row" style="margin:6px 0 14px"><button class="btn ghost" id="undo-info">Undo the last room fix (${home.undo_count} saved)</button></div>` : ''}
      ${(m.fixes || []).length ? `<b>Room fixes</b><ul class="check-list">${m.fixes.slice(-6).reverse().map((f) => `<li>${esc(roomByKey[f.room]?.name || f.room)}: ${esc(f.summary)}</li>`).join('')}</ul>` : ''}
      <p style="line-height:1.45"><b>Size from:</b> <span style="color:var(--muted)">${esc(m.scale_from || 'unknown')}</span></p>
      ${(m.things_to_check || []).length ? `<b>Worth checking</b><ul class="check-list">${m.things_to_check.map((t) => `<li>${esc(t)}</li>`).join('')}</ul>` : ''}
      ${(m.notes || []).length ? `<ul class="check-list">${m.notes.map((t) => `<li>${esc(t)}</li>`).join('')}</ul>` : ''}
      <div class="row-btns" style="justify-content:flex-start;margin-top:18px">
        <a class="btn ghost" href="/api/homes/${id}/traced.jpg" target="_blank" style="text-decoration:none">See the traced plan</a>
        <button class="btn ghost" onclick="location.hash='#/homes'">All homes</button>
      </div>`;
    $('#x', body).onclick = closeSheet;
    const ui = $('#undo-info', body);
    if (ui) ui.onclick = undoLast;
    sheet.classList.add('open');
  }
}
