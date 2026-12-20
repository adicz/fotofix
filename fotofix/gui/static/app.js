'use strict';
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const S = {
  items: [], byId: new Map(), view: [], sel: new Set(), focus: null, anchor: null,
  rot: {}, network: false, tab: 'info', map: null, layer: null,
  anom: null, anomIds: new Set(),
  clipDate: null, clipGps: null, // „schowek” kopiuj → wklej (id pliku źródłowego)
};

// --- API ---------------------------------------------------------------------------------
async function api(url, body) {
  const r = await fetch(url, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}
function toast(msg, ms = 3500) {
  const t = $('#toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, ms);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// --- formatowanie -------------------------------------------------------------------------
const fmtDate = (d) => (d ? d.replace(/^(\d{4}):(\d{2}):(\d{2})/, '$1-$2-$3') : '—');
function fmtDelta(ms) {
  const s = Math.round(Math.abs(ms) / 1000);
  const sign = ms < 0 ? '−' : '+';
  if (s < 60) return `${sign}${s} s`;
  if (s < 3600) return `${sign}${Math.round(s / 60)} min`;
  if (s < 86400) { const h = Math.floor(s / 3600); return `${sign}${h} h ${Math.round((s % 3600) / 60)} min`; }
  const d = Math.floor(s / 86400); return `${sign}${d} d ${Math.round((s % 86400) / 3600)} h`;
}
const fmtSize = (b) => (b > 1e9 ? (b / 1e9).toFixed(2) + ' GB' : b > 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.round(b / 1e3) + ' KB');
const hasDate = (it) => it.main && !it.main.fromFile;
const thumbUrl = (it) => `/api/thumb/${it.id}?v=${it.mtimeMs}`;

// --- wczytywanie folderu ------------------------------------------------------------------
async function openFolder(folder) {
  if (!folder) return;
  try {
    await api('/api/open', { folder, recursive: $('#recursive').checked });
    localStorage.setItem('lastFolder', folder);
    await waitScan();
  } catch (e) { toast(e.message); }
}
async function waitScan() {
  for (;;) {
    const st = await api('/api/state');
    if (st.folder) $('#folder').value = st.folder;
    S.network = st.network;
    $('#netwarn').hidden = !st.network;
    if (st.scan.running) {
      $('#status').textContent = `Czytam metadane… ${st.scan.done}/${st.scan.total}`;
      await sleep(400);
      continue;
    }
    if (st.scan.error) { $('#status').textContent = 'Błąd: ' + st.scan.error; return; }
    const d = await api('/api/items');
    setItems(d.items);
    S.sel.clear(); S.focus = null; S.rot = {}; S.anom = null; S.anomIds = new Set();
    renderGrid(); updatePanel(); checkLeftovers();
    return;
  }
}
function setItems(items) {
  S.items = items;
  S.byId = new Map(items.map((i) => [i.id, i]));
}
function mergeItems(list) {
  for (const u of list) {
    const i = S.items.findIndex((x) => x.id === u.id);
    if (i >= 0) S.items[i] = u;
    S.byId.set(u.id, u);
    delete S.rot[u.id];
  }
}

// --- siatka -------------------------------------------------------------------------------
function computeView() {
  const f = $('#filter').value;
  let v = S.items.filter((it) => {
    switch (f) {
      case 'nogps': return !it.gps;
      case 'nodate': return !hasDate(it);
      case 'rotate': return S.rot[it.id]?.fixCW > 0;
      case 'anom': return S.anomIds.has(it.id);
      case 'image': return it.kind === 'image';
      case 'video': return it.kind === 'video';
      default: return true;
    }
  });
  if ($('#sort').value === 'name') v.sort((a, b) => a.rel.localeCompare(b.rel, 'pl', { numeric: true }));
  else v.sort((a, b) => (a.main?.ts ?? Infinity) - (b.main?.ts ?? Infinity) || a.rel.localeCompare(b.rel));
  S.view = v;
}

function tileHtml(it) {
  const b = [];
  if (it.kind === 'video') b.push(`<span class="b">🎬${it.duration ? ' ' + Math.round(it.duration) + 's' : ''}</span>`);
  if (!hasDate(it)) b.push('<span class="b nodate" title="Brak daty w metadanych">bez daty</span>');
  if (!it.gps) b.push('<span class="b nogps" title="Brak lokalizacji">bez GPS</span>');
  if (S.anomIds.has(it.id)) b.push('<span class="b anom" title="Podejrzana data — zakładka Anomalie">⚠ data</span>');
  const r = S.rot[it.id];
  if (r?.fixCW) b.push(`<span class="b rot" title="Sugerowany obrót">↻${r.fixCW}° ${Math.round(r.conf * 100)}%</span>`);
  if (!it.writable) b.push('<span class="b ro" title="Tylko do odczytu: exiftool nie zapisuje metadanych w tym formacie (AVI, MKV, MTS, WMV, MPG…). Datę FotoFix ustawi tu jako datę pliku (Immich jej używa, gdy w pliku nie ma daty); lokalizacji i obrotu nie zapisze.">tylko odczyt</span>');
  const time = it.main ? fmtDate(it.main.display).slice(11, 16) : '';
  const cls = `tile${S.sel.has(it.id) ? ' sel' : ''}${S.focus === it.id ? ' focus' : ''}`;
  return `<div class="${cls}" data-id="${it.id}" title="${esc(it.rel)}"><div class="img"><img loading="lazy" src="${thumbUrl(it)}" alt=""></div>` +
    `<div class="badges">${b.join('')}</div><div class="cap"><span class="t">${time}</span> ${esc(it.name)}</div></div>`;
}

function renderGrid() {
  computeView();
  const byDate = $('#sort').value === 'date';
  let html = '';
  let lastDay = null;
  for (const it of S.view) {
    if (byDate) {
      const day = it.main ? fmtDate(it.main.display).slice(0, 10) : 'bez daty';
      if (day !== lastDay) { html += `<div class="day">${day}${it.main?.fromFile ? ' <small>(data pliku)</small>' : ''}</div>`; lastDay = day; }
    }
    html += tileHtml(it);
  }
  $('#grid').innerHTML = html;
  $('#empty').hidden = S.view.length > 0 || !S.items.length;
  const nogps = S.items.filter((i) => !i.gps).length;
  const nodate = S.items.filter((i) => !hasDate(i)).length;
  $('#status').textContent = S.items.length
    ? `${S.items.length} plików (widoczne ${S.view.length}) · bez GPS: ${nogps} · bez daty: ${nodate}`
    : 'Folder nie zawiera zdjęć ani filmów.';
  updateSelInfo();
}

function refreshTiles(ids) {
  for (const id of ids) {
    const el = $(`.tile[data-id="${id}"]`);
    const it = S.byId.get(id);
    if (el && it) el.outerHTML = tileHtml(it);
  }
}
function updateSelClasses() {
  for (const el of $$('.tile')) {
    const id = +el.dataset.id;
    el.classList.toggle('sel', S.sel.has(id));
    el.classList.toggle('focus', S.focus === id);
  }
  updateSelInfo();
}
function updateSelInfo() {
  $('#selinfo').textContent = S.sel.size ? `zaznaczone: ${S.sel.size}` : '';
}

function selected() { return [...S.sel].map((id) => S.byId.get(id)).filter(Boolean); }
function setFocus(id, mode = 'single') {
  const idx = S.view.findIndex((i) => i.id === id);
  if (mode === 'toggle') {
    S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id);
    S.anchor = id;
  } else if (mode === 'range' && S.anchor != null) {
    const a = S.view.findIndex((i) => i.id === S.anchor);
    const [lo, hi] = a < idx ? [a, idx] : [idx, a];
    for (let k = lo; k <= hi; k++) S.sel.add(S.view[k].id);
  } else {
    S.sel.clear(); S.sel.add(id); S.anchor = id;
  }
  S.focus = id;
  updateSelClasses();
  updatePanel();
}

$('#grid').addEventListener('click', (e) => {
  const t = e.target.closest('.tile');
  if (!t) return;
  setFocus(+t.dataset.id, e.shiftKey ? 'range' : (e.ctrlKey || e.metaKey) ? 'toggle' : 'single');
});
$('#grid').addEventListener('dblclick', (e) => {
  const t = e.target.closest('.tile');
  if (t) openViewer(+t.dataset.id);
});
$('#gridwrap').addEventListener('keydown', (e) => {
  if (e.key === 'a' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    S.view.forEach((i) => S.sel.add(i.id));
    updateSelClasses(); updatePanel();
  } else if ((e.key === 'c' || e.key === 'C') && (e.ctrlKey || e.metaKey) && S.focus != null) {
    e.preventDefault(); copyDate(S.focus);
  } else if ((e.key === 'v' || e.key === 'V') && (e.ctrlKey || e.metaKey)) {
    e.preventDefault(); pasteDate();
  } else if (e.key === 'Escape') {
    S.sel.clear(); updateSelClasses(); updatePanel();
  } else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && S.view.length) {
    e.preventDefault();
    const i = S.view.findIndex((x) => x.id === S.focus);
    const n = Math.max(0, Math.min(S.view.length - 1, i + (e.key === 'ArrowRight' ? 1 : -1)));
    setFocus(S.view[n].id, e.shiftKey ? 'range' : 'single');
    $(`.tile[data-id="${S.view[n].id}"]`)?.scrollIntoView({ block: 'nearest' });
  } else if (e.key === 'Enter' && S.focus != null) {
    openViewer(S.focus);
  }
});

// --- panel --------------------------------------------------------------------------------
$('#tabs').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  S.tab = b.dataset.tab;
  $$('#tabs button').forEach((x) => x.classList.toggle('active', x === b));
  $$('.tab').forEach((x) => x.classList.toggle('active', x.id === 'tab-' + S.tab));
  updatePanel();
});

function updatePanel() {
  if (S.tab === 'info') renderInfo();
  if (S.tab === 'date') renderDate();
  if (S.tab === 'geo') renderGeo();
  if (S.tab === 'rot') renderRot();
  if (S.tab === 'hist') renderJournal();
  if (S.tab === 'anom') renderAnom();
}

// --- anomalie dat -------------------------------------------------------------------------
const SEV_LABEL = { high: 'pewne', medium: 'sprawdź', low: 'informacja' };
async function runAnom(quiet) {
  try {
    const { findings } = await api('/api/anomalies');
    S.anom = findings;
    S.anomIds = new Set(findings.filter((f) => f.severity !== 'low').flatMap((f) => f.ids));
    renderGrid(); renderAnom();
    if (!quiet) toast(findings.length ? `Znaleziono ${findings.length} grup podejrzanych plików.` : 'Nie znaleziono anomalii.');
  } catch (e) { if (!quiet) toast(e.message); }
}
function renderAnom() {
  const el = $('#anomList');
  if (!S.anom) { el.innerHTML = ''; return; }
  if (!S.anom.length) { el.innerHTML = '<p class="hint">Brak podejrzanych dat. 👍</p>'; return; }
  el.innerHTML = S.anom.map((f, k) => {
    const n = f.ids.length + (f.related?.length || 0);
    const fix = f.suggestion?.type === 'shift' ? `Przesuń o ${fmtDelta(f.suggestion.seconds * 1000)}…`
      : f.suggestion?.type === 'filename' ? 'Data z nazwy…' : null;
    return `<div class="anom ${f.severity}">
      <div class="anomhead"><span class="sev">${SEV_LABEL[f.severity]}</span> <b>${esc(f.title)}</b></div>
      <p class="hint">${esc(f.detail)}</p>
      <div class="row">
        <button data-anom="${k}" data-act="sel">Zaznacz ${f.ids.length}</button>
        ${f.related?.length ? `<button data-anom="${k}" data-act="selrel" title="Też pliki tego aparatu z tych samych dni, bez GPS">Zaznacz z resztą sesji (${n})</button>` : ''}
        ${fix ? `<button data-anom="${k}" data-act="fix" class="primary">${fix}</button>` : ''}
      </div></div>`;
  }).join('');
}
function selectIds(ids) {
  S.sel = new Set(ids);
  S.focus = ids[0] ?? null;
  S.anchor = S.focus;
  updateSelClasses();
  $(`.tile[data-id="${S.focus}"]`)?.scrollIntoView({ block: 'center' });
}
function switchTab(name) { $(`#tabs button[data-tab="${name}"]`).click(); }
$('#anomRun').onclick = () => runAnom(false);
$('#anomList').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-anom]');
  if (!b) return;
  const f = S.anom[+b.dataset.anom];
  if (b.dataset.act === 'sel') return selectIds(f.ids);
  if (b.dataset.act === 'selrel') return selectIds([...f.ids, ...(f.related || [])]);
  // poprawka: zaznacz i przygotuj formularz w zakładce Data — zapis i tak przez podgląd
  selectIds([...f.ids, ...(f.related || [])]);
  if (f.suggestion.type === 'filename') return $('#fnPreview').click();
  const s = Math.abs(f.suggestion.seconds);
  $('#shSign').value = f.suggestion.seconds < 0 ? '-1' : '1';
  $('#shD').value = Math.floor(s / 86400); $('#shH').value = Math.floor((s % 86400) / 3600);
  $('#shM').value = Math.floor((s % 3600) / 60); $('#shS').value = s % 60;
  switchTab('date');
  toast('Ustawiłem przesunięcie i zaznaczenie — sprawdź i kliknij „Podgląd przesunięcia”.', 5000);
});

function renderInfo() {
  const it = S.byId.get(S.focus);
  if (!it) { $('#info').innerHTML = '<p class="hint">Kliknij miniaturę. Ctrl — dodaj do zaznaczenia, Shift — zakres, Ctrl+A — wszystkie, dwuklik — podgląd.</p>'; return; }
  const rows = [
    ['Plik', esc(it.rel)], ['Rozmiar', fmtSize(it.size)],
    ['Wymiary', it.width ? `${it.width} × ${it.height}` : '—'], ['Aparat', esc(it.model || '—')],
    ['Data główna', it.main ? `${fmtDate(it.main.display)} <small>(${esc(it.main.tag)})</small>` : '—'],
    ['Lokalizacja', it.gps ? `${it.gps.lat.toFixed(6)}, ${it.gps.lon.toFixed(6)}${it.gps.alt != null ? ` · ${Math.round(it.gps.alt)} m` : ''}` : 'brak'],
    [it.kind === 'video' ? 'Rotation' : 'Orientation', esc(it.kind === 'video' ? (it.rotation ?? '—') : (it.orientation ?? '—'))],
    ['Zapis', it.writable ? 'tak' : 'tylko data pliku — exiftool nie zapisuje metadanych w tym formacie'],
  ];
  const dateRows = Object.entries(it.dates).map(([k, v]) => [esc(k), esc(v)]);
  $('#info').innerHTML = `<img class="infoimg" src="${thumbUrl(it)}" alt="" id="infoImg">
    <table class="kv">${rows.map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('')}</table>
    <h4>Wszystkie daty w metadanych</h4>
    <table class="kv">${dateRows.length ? dateRows.map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('') : '<tr><td>brak</td><td></td></tr>'}</table>
    <div class="row" style="margin-top:8px"><button id="reveal">Pokaż w Eksploratorze</button></div>`;
  $('#infoImg').onclick = () => openViewer(it.id);
  $('#reveal').onclick = () => api('/api/reveal', { id: it.id });
}

// --- daty ---------------------------------------------------------------------------------
function renderDate() {
  renderClip();
  const sel = selected();
  const it = S.byId.get(S.focus);
  if (!sel.length) { $('#dateSummary').innerHTML = 'Zaznacz pliki do zmiany daty.'; return; }
  const ts = sel.filter(hasDate).map((i) => i.main.ts).sort((a, b) => a - b);
  const range = ts.length ? `${fmtDate(sel.find((i) => i.main?.ts === ts[0]).main.display)} … ${fmtDate(sel.find((i) => i.main?.ts === ts[ts.length - 1]).main.display)}` : '—';
  $('#dateSummary').innerHTML = `Zaznaczone: <b>${sel.length}</b> · bez daty: ${sel.filter((i) => !hasDate(i)).length}<br>Zakres: ${range}` +
    (it ? `<br>Aktywny: <b>${esc(it.name)}</b> — ${fmtDate(it.main?.display)}` : '');
  if (it?.main) $('#setDate').value = fmtDate(it.main.display).replace(' ', 'T');
}

$('#shPreview').onclick = () => {
  const sec = (+$('#shD').value * 86400 + +$('#shH').value * 3600 + +$('#shM').value * 60 + +$('#shS').value) * +$('#shSign').value;
  if (!sec) return toast('Podaj o ile przesunąć.');
  previewOp({ type: 'shift', ids: [...S.sel], seconds: sec }, `Przesunięcie o ${fmtDelta(sec * 1000)}`);
};
$('#setPreview').onclick = () => {
  const target = $('#setDate').value;
  if (!target) return toast('Wybierz datę.');
  const mode = $('input[name=setMode]:checked').value;
  const op = { type: 'set', ids: [...S.sel], target, mode, refId: S.focus, step: +$('#seqStep').value, order: S.view.map((i) => i.id) };
  if (mode === 'relative' && !S.sel.has(S.focus)) return toast('Aktywny plik musi być zaznaczony.');
  previewOp(op, mode === 'relative' ? 'Synchronizacja dat względem aktywnego' : mode === 'sequence' ? 'Daty kolejno' : 'Ustawienie daty');
};
// --- kopiuj / wklej datę i lokalizację ------------------------------------------------------
function copyDate(id) {
  const it = S.byId.get(id);
  if (!it) return;
  if (!hasDate(it)) return toast(`${it.name} nie ma daty w metadanych — nie ma czego kopiować.`);
  S.clipDate = id;
  renderClip();
  toast(`Skopiowano datę ${fmtDate(it.main.display)} — zaznacz pliki docelowe i wklej (prawy klik albo Ctrl+V).`, 5000);
}
function pasteDate() {
  const src = S.byId.get(S.clipDate);
  if (!src) return toast('Najpierw skopiuj datę (prawy klik na miniaturze → Kopiuj datę).');
  const ids = [...S.sel].filter((id) => id !== src.id);
  if (!ids.length) return toast('Zaznacz pliki, na które wkleić datę.');
  const seq = ids.length > 1 && $('#clipSeq').checked;
  const op = { type: 'set', ids, target: fmtDate(src.main.display).replace(' ', 'T'), mode: seq ? 'sequence' : 'same', step: 1, order: S.view.map((i) => i.id) };
  previewOp(op, `Data z ${src.name}`);
}
function copyGps(id) {
  const it = S.byId.get(id);
  if (!it?.gps) return toast('Ten plik nie ma lokalizacji.');
  S.clipGps = id;
  toast(`Skopiowano lokalizację z ${it.name}.`);
}
function pasteGps() {
  const src = S.byId.get(S.clipGps);
  if (!src) return;
  S.sel.delete(src.id); updateSelClasses();
  setGps(src.gps.lat, src.gps.lon, src.gps.alt, `Lokalizacja z ${src.name}`);
}
function renderClip() {
  const src = S.byId.get(S.clipDate);
  $('#clipEmpty').hidden = !!src;
  $('#clipFull').hidden = !src;
  if (!src) return;
  $('#clipImg').src = thumbUrl(src);
  $('#clipDate').textContent = fmtDate(src.main.display);
  $('#clipName').textContent = src.rel;
  const n = [...S.sel].filter((id) => id !== src.id).length;
  $('#clipPaste').textContent = n ? `Wklej na zaznaczone (${n})…` : 'Wklej na zaznaczone…';
}
$('#clipPaste').onclick = pasteDate;
$('#clipClear').onclick = () => { S.clipDate = null; renderClip(); };

function hideCtx() { $('#ctx').hidden = true; }
$('#grid').addEventListener('contextmenu', (e) => {
  const t = e.target.closest('.tile');
  if (!t) return;
  e.preventDefault();
  const id = +t.dataset.id;
  if (!S.sel.has(id)) setFocus(id); // jak w Eksploratorze: prawy klik poza zaznaczeniem zaznacza ten plik
  const it = S.byId.get(id);
  const dsrc = S.byId.get(S.clipDate);
  const gsrc = S.byId.get(S.clipGps);
  const n = [...S.sel].length;
  const nd = dsrc ? [...S.sel].filter((x) => x !== dsrc.id).length : 0;
  const ng = gsrc ? [...S.sel].filter((x) => x !== gsrc.id).length : 0;
  const m = $('#ctx');
  m.innerHTML = `
    <button data-c="copyDate" ${hasDate(it) ? '' : 'disabled'}>Kopiuj datę <kbd>Ctrl+C</kbd></button>
    <button data-c="pasteDate" ${nd ? '' : 'disabled'} title="${dsrc ? esc(fmtDate(dsrc.main.display) + ' z ' + dsrc.name) : ''}">Wklej datę${dsrc ? ` (${fmtDate(dsrc.main.display).slice(0, 16)}) na ${n === 1 ? 'ten plik' : `zaznaczone (${nd})`}` : ''} <kbd>Ctrl+V</kbd></button>
    <hr>
    <button data-c="copyGps" ${it.gps ? '' : 'disabled'}>Kopiuj lokalizację</button>
    <button data-c="pasteGps" ${ng ? '' : 'disabled'}>Wklej lokalizację${gsrc ? ` na ${n === 1 ? 'ten plik' : `zaznaczone (${ng})`}` : ''}</button>
    <hr>
    <button data-c="info">Szczegóły</button>
    <button data-c="view">Podgląd <kbd>Enter</kbd></button>`;
  m.hidden = false;
  const r = m.getBoundingClientRect();
  m.style.left = Math.min(e.clientX, innerWidth - r.width - 4) + 'px';
  m.style.top = Math.min(e.clientY, innerHeight - r.height - 4) + 'px';
  m.dataset.id = id;
});
$('#ctx').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-c]');
  if (!b || b.disabled) return;
  const id = +$('#ctx').dataset.id;
  hideCtx();
  ({
    copyDate: () => copyDate(id),
    pasteDate,
    copyGps: () => copyGps(id),
    pasteGps,
    info: () => switchTab('info'),
    view: () => openViewer(id),
  })[b.dataset.c]();
});
document.addEventListener('mousedown', (e) => { if (!e.target.closest('#ctx')) hideCtx(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hideCtx(); });
window.addEventListener('blur', hideCtx);
$('#gridwrap').addEventListener('scroll', hideCtx);

$('#gtPreview').onclick = async () => {
  const b = $('#gtPreview');
  b.disabled = true; b.textContent = 'Czytam czas GPS…';
  try { await previewOp({ type: 'gpsTime', ids: [...S.sel] }, 'Data z GPS'); }
  finally { b.disabled = false; b.textContent = 'Podgląd dat z GPS…'; }
};
$('#fnPreview').onclick = () => previewOp({ type: 'filename', ids: [...S.sel] }, 'Data z nazwy pliku');

// --- lokalizacja --------------------------------------------------------------------------
function ensureMap() {
  if (S.map) { setTimeout(() => S.map.invalidateSize(), 0); return; }
  S.map = L.map('map', { zoomControl: true }).setView([52, 19.4], 6);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '&copy; OpenStreetMap',
  }).addTo(S.map);
  S.layer = L.layerGroup().addTo(S.map);
  S.map.on('click', (e) => {
    const n = S.sel.size;
    if (!n) return;
    const { lat, lng } = e.latlng;
    L.popup().setLatLng(e.latlng).setContent(
      `<button id="mapSet">Ustaw tu dla zaznaczonych (${n})</button><br><small>${lat.toFixed(6)}, ${lng.toFixed(6)}</small>`).openOn(S.map);
    setTimeout(() => { const b = $('#mapSet'); if (b) b.onclick = () => { S.map.closePopup(); setGps(lat, lng, null, 'Lokalizacja z mapy'); }; });
  });
}

// pliki z GPS posortowane w czasie
function geoTimeline() { return S.items.filter((i) => i.gps && hasDate(i)).sort((a, b) => a.main.ts - b.main.ts); }

function neighborsOf(it, n = 3) {
  if (!hasDate(it)) return [];
  const tl = geoTimeline().filter((x) => x.id !== it.id);
  const before = tl.filter((x) => x.main.ts <= it.main.ts).slice(-n).reverse();
  const after = tl.filter((x) => x.main.ts > it.main.ts).slice(0, n);
  return [...before, ...after].sort((a, b) => Math.abs(a.main.ts - it.main.ts) - Math.abs(b.main.ts - it.main.ts));
}

function renderGeo() {
  ensureMap();
  const it = S.byId.get(S.focus);
  S.layer.clearLayers();
  const pts = [];
  for (const x of S.items) {
    if (!x.gps) continue;
    const isSel = S.sel.has(x.id);
    const isFocus = x.id === S.focus;
    const m = L.circleMarker([x.gps.lat, x.gps.lon], {
      radius: isFocus ? 9 : isSel ? 6 : 4, weight: 1, color: '#fff',
      fillColor: isFocus ? '#dc2626' : isSel ? '#2563eb' : '#777', fillOpacity: 0.9,
    }).bindTooltip(`${esc(x.name)}<br>${fmtDate(x.main?.display)}`).on('click', (e) => { L.DomEvent.stopPropagation(e); setFocus(x.id); });
    m.addTo(S.layer);
    if (isSel || isFocus) pts.push([x.gps.lat, x.gps.lon]);
  }
  if (pts.length === 1) S.map.setView(pts[0], Math.max(S.map.getZoom(), 13));
  else if (pts.length > 1) S.map.fitBounds(pts, { padding: [30, 30], maxZoom: 15 });
  else if (!S.geoFitted) {
    const all = S.items.filter((x) => x.gps).map((x) => [x.gps.lat, x.gps.lon]);
    if (all.length) { S.map.fitBounds(all, { padding: [30, 30], maxZoom: 14 }); S.geoFitted = true; }
  }

  if (!it) { $('#geoFocus').innerHTML = 'Zaznacz plik.'; $('#neighbors').innerHTML = ''; return; }
  const selNo = selected().filter((x) => !x.gps).length;
  $('#geoFocus').innerHTML = `Aktywny: <b>${esc(it.name)}</b> — ${fmtDate(it.main?.display)}<br>` +
    (it.gps ? `📍 ${it.gps.lat.toFixed(6)}, ${it.gps.lon.toFixed(6)}` : '<span style="color:var(--warn)">brak lokalizacji</span>') +
    `<br>Zaznaczone: ${S.sel.size} (bez GPS: ${selNo})`;
  const nb = neighborsOf(it, 4);
  $('#neighbors').innerHTML = nb.length ? nb.map((x) => `
    <div class="nb" data-id="${x.id}">
      <img src="${thumbUrl(x)}" alt="">
      <div class="meta"><div><span class="dt">${fmtDelta(x.main.ts - it.main.ts)}</span> · ${esc(x.name)}</div>
      <div><small>${x.gps.lat.toFixed(5)}, ${x.gps.lon.toFixed(5)}</small></div></div>
      <button data-copy="${x.id}" title="Skopiuj lokalizację do zaznaczonych">Użyj</button>
    </div>`).join('') : '<p class="hint">Brak plików z lokalizacją i datą w tym folderze.</p>';
}
$('#neighbors').addEventListener('click', (e) => {
  const b = e.target.closest('[data-copy]');
  if (!b) return;
  const src = S.byId.get(+b.dataset.copy);
  if (!S.sel.size) return toast('Zaznacz pliki, do których skopiować lokalizację.');
  setGps(src.gps.lat, src.gps.lon, src.gps.alt, `Lokalizacja z ${src.name}`);
});
$('#neighbors').addEventListener('mouseover', (e) => {
  const r = e.target.closest('.nb');
  if (!r || !S.map) return;
  const x = S.byId.get(+r.dataset.id);
  if (x?.gps) S.map.panTo([x.gps.lat, x.gps.lon]);
});

function setGps(lat, lon, alt, label) {
  if (!S.sel.size) return toast('Najpierw zaznacz pliki.');
  previewOp({ type: 'gps', ids: [...S.sel], gps: { lat, lon, alt } }, label);
}
$('#coordsSet').onclick = () => {
  let v = $('#coords').value.trim();
  if (v.includes(';')) v = v.replace(/,/g, '.'); // "50,0614; 19,9366"
  const m = /(-?\d+(?:\.\d+)?)[\s,;]+(-?\d+(?:\.\d+)?)/.exec(v);
  if (!m) return toast('Wklej współrzędne w formacie „50.0614, 19.9366”.');
  const lat = +m[1], lon = +m[2];
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return toast('Współrzędne poza zakresem.');
  setGps(lat, lon, null, 'Lokalizacja wklejona');
};
$('#gpsClear').onclick = () => {
  if (!S.sel.size) return toast('Najpierw zaznacz pliki.');
  previewOp({ type: 'gpsClear', ids: [...S.sel] }, 'Usunięcie lokalizacji');
};

function fillFromNeighbors(targets) {
  const gap = Math.max(1, +$('#fillGap').value) * 60000;
  const interp = $('#fillInterp').checked;
  const tl = geoTimeline();
  const out = [];
  for (const it of targets) {
    if (it.gps || !hasDate(it)) continue;
    const t = it.main.ts;
    let prev = null, next = null;
    for (const x of tl) { if (x.main.ts <= t) prev = x; else { next = x; break; } }
    const dp = prev ? t - prev.main.ts : Infinity;
    const dn = next ? next.main.ts - t : Infinity;
    if (interp && dp <= gap && dn <= gap && dp + dn > 0) {
      const k = dp / (dp + dn);
      out.push({ id: it.id, lat: prev.gps.lat + (next.gps.lat - prev.gps.lat) * k, lon: prev.gps.lon + (next.gps.lon - prev.gps.lon) * k,
        alt: prev.gps.alt != null && next.gps.alt != null ? prev.gps.alt + (next.gps.alt - prev.gps.alt) * k : null,
        note: `między ${prev.name} (${fmtDelta(-dp)}) a ${next.name} (${fmtDelta(dn)})` });
    } else {
      const src = dp <= dn ? prev : next;
      const d = Math.min(dp, dn);
      if (src && d <= gap) out.push({ id: it.id, lat: src.gps.lat, lon: src.gps.lon, alt: src.gps.alt, note: `z ${src.name} (${fmtDelta(src.main.ts - t)})` });
    }
  }
  return out;
}
function fillPreview(targets) {
  const a = fillFromNeighbors(targets);
  const skipped = targets.filter((i) => !i.gps).length - a.length;
  if (!a.length) return toast('Brak plików do uzupełnienia w zadanym odstępie czasu.');
  previewOp({ type: 'gps', assignments: a }, `Lokalizacja z sąsiadów (${a.length} plików${skipped ? `, ${skipped} bez sąsiada w zasięgu` : ''})`);
}
$('#fillSel').onclick = () => (S.sel.size ? fillPreview(selected()) : toast('Najpierw zaznacz pliki.'));
$('#fillAll').onclick = () => fillPreview(S.items);

// --- obrót --------------------------------------------------------------------------------
$$('[data-rot]').forEach((b) => {
  b.onclick = () => {
    if (!S.sel.size) return toast('Najpierw zaznacz pliki.');
    previewOp({ type: 'rotate', ids: [...S.sel], addCW: +b.dataset.rot }, `Obrót o ${b.dataset.rot}° w prawo`);
  };
});
async function startRot(ids) {
  if (!ids.length) return toast('Brak zdjęć do sprawdzenia.');
  try { await api('/api/rotate/scan', { ids }); } catch (e) { return toast(e.message); }
  pollRot();
}
async function pollRot() {
  for (;;) {
    const st = await api('/api/rotate/status');
    Object.assign(S.rot, st.results);
    let txt = '';
    if (st.downloading) txt = `Pobieram model (jednorazowo): ${(st.downloading.done / 1e6).toFixed(0)} / ${(st.downloading.total / 1e6).toFixed(0)} MB`;
    else if (st.running) txt = `Sprawdzam… ${st.done}/${st.total}`;
    else if (st.error) txt = 'Błąd: ' + st.error;
    else txt = `Sprawdzono ${st.done} zdjęć, sugestii obrotu: ${Object.values(S.rot).filter((r) => r.fixCW > 0).length}.`;
    $('#rotProgress').textContent = txt;
    if (S.tab === 'rot') renderRot(false);
    if (!st.running) { renderGrid(); return; }
    await sleep(700);
  }
}
$('#rotSel').onclick = () => startRot(selected().filter((i) => i.kind === 'image' && i.orientable).map((i) => i.id));
$('#rotAll').onclick = () => startRot(S.items.filter((i) => i.kind === 'image' && i.orientable).map((i) => i.id));
$('#rotThr').oninput = () => { $('#rotThrV').textContent = $('#rotThr').value + '%'; S.rotPicked = null; renderRot(); };

function renderRot() {
  const thr = +$('#rotThr').value / 100;
  const list = Object.entries(S.rot).map(([id, r]) => ({ it: S.byId.get(+id), ...r }))
    .filter((x) => x.it && x.fixCW > 0).sort((a, b) => b.conf - a.conf);
  if (!S.rotPicked) S.rotPicked = new Set();
  for (const x of list) if (x.conf >= thr && !S.rotOff?.has(x.it.id)) S.rotPicked.add(x.it.id);
  $('#rotList').innerHTML = list.map((x) => {
    const on = S.rotPicked.has(x.it.id);
    return `<div class="rotitem${on ? '' : ' off'}" data-id="${x.it.id}">
      <div class="img" title="Kliknij, żeby włączyć/wyłączyć"><img src="${thumbUrl(x.it)}" style="transform:rotate(${x.fixCW}deg)" alt=""></div>
      <label class="chk"><input type="checkbox" ${on ? 'checked' : ''}> ↻${x.fixCW}° · ${Math.round(x.conf * 100)}%</label>
      <div class="hint" style="margin:0">${esc(x.it.name)}</div></div>`;
  }).join('');
  const n = list.filter((x) => S.rotPicked.has(x.it.id)).length;
  $('#rotApply').hidden = !list.length;
  $('#rotApply').textContent = `Zastosuj zaznaczone sugestie (${n})…`;
}
$('#rotList').addEventListener('click', (e) => {
  const box = e.target.closest('.rotitem');
  if (!box) return;
  if (e.target.tagName === 'IMG' && e.detail === 2) return openViewer(+box.dataset.id);
  const id = +box.dataset.id;
  S.rotOff = S.rotOff || new Set();
  if (S.rotPicked.has(id)) { S.rotPicked.delete(id); S.rotOff.add(id); } else { S.rotPicked.add(id); S.rotOff.delete(id); }
  renderRot();
});
$('#rotApply').onclick = () => {
  const a = [...S.rotPicked].filter((id) => S.rot[id]?.fixCW > 0).map((id) => ({ id, addCW: S.rot[id].fixCW }));
  if (!a.length) return toast('Nic nie zaznaczono.');
  previewOp({ type: 'rotate', assignments: a }, `Obrót wg AI (${a.length})`);
};

// --- historia -----------------------------------------------------------------------------
async function renderJournal() {
  const { entries } = await api('/api/journal');
  $('#journal').innerHTML = entries.length ? `<table class="kv">${entries.map((e) => `
    <tr><td>${new Date(e.time).toLocaleString('pl-PL')}</td>
    <td>${esc(e.label)} <small>(${e.count} pl.)</small><br><small>${esc(e.folder)}</small></td>
    <td>${e.undone ? '<small>cofnięte</small>' : e.undoOf ? '' : `<button data-undo="${e.id}">Cofnij</button>`}</td></tr>`).join('')}</table>`
    : '<p class="hint">Brak zapisanych zmian.</p>';
  const c = await api('/api/cache').catch(() => null);
  if (c) $('#cacheInfo').textContent = `Miniatury w pamięci podręcznej: ${c.files} plików, ${fmtSize(c.bytes)}. ` +
    `Sprzątane przy starcie: nieużywane od ${c.maxAgeDays ?? 30} dni i nadmiar ponad ${Math.round((c.maxBytes ?? 1024 ** 3) / 1048576)} MB.`;
}
$('#journal').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-undo]');
  if (!b || !confirm('Przywrócić poprzednie wartości tagów dla tej operacji?')) return;
  try {
    await api('/api/undo', { id: b.dataset.undo, fileDates: localStorage.getItem('fileDates') === '1' });
    await followJob();
  } catch (err) { toast(err.message); }
});
$('#clearCache').onclick = async () => { await api('/api/cache/clear', {}); toast('Wyczyszczono miniatury.'); renderGrid(); renderJournal(); };

// --- podgląd zmian i zapis ----------------------------------------------------------------
async function previewOp(op, label) {
  if (op.ids && !op.ids.length) return toast('Najpierw zaznacz pliki.');
  let d;
  try { d = await api('/api/preview', { op }); } catch (e) { return toast(e.message); }
  const files = d.files;
  const withCh = files.filter((f) => f.changes.length);
  const rows = [];
  const MAX = 400;
  for (const f of files.slice(0, MAX)) {
    if (!f.changes.length) { rows.push(`<tr class="note"><td class="f">${esc(f.name)}</td><td colspan="3">${esc(f.note || 'bez zmian')}</td></tr>`); continue; }
    f.changes.forEach((c, k) => rows.push(`<tr>${k === 0 ? `<td class="f" rowspan="${f.changes.length + (f.note ? 1 : 0)}">${esc(f.name)}</td>` : ''}
      <td>${esc(c.tag)}</td><td class="old">${esc(c.before ?? '—')}</td><td class="new">${esc(c.after ?? '(usunięte)')}</td></tr>`));
    if (f.note) rows.push(`<tr class="note"><td colspan="3">${esc(f.note)}</td></tr>`);
  }
  $('#dlgTitle').textContent = `${label} — ${withCh.length} z ${files.length} plików do zmiany`;
  $('#dlgBody').innerHTML = (S.network ? '<p class="warn">⚠ Folder na dysku sieciowym — zapis przez sieć jest wolniejszy, nie zamykaj okna do końca.</p>' : '') +
    `<table class="diff"><tr><th>Plik</th><th>Tag</th><th>Było</th><th>Będzie</th></tr>${rows.join('')}</table>` +
    (files.length > MAX ? `<p class="hint">…i ${files.length - MAX} kolejnych.</p>` : '');
  // exiftool zapisuje każdy plik od nowa: przez sieć ~3 MB/s (pomiar na starym NAS-ie), lokalnie znacznie szybciej
  const rate = S.network ? 3e6 : 60e6;
  const isFast = () => d.fastCount > 0 && $('input[name=wmode]:checked').value === 'fast';
  const estimate = () => {
    const fast = isFast();
    const bytes = d.bytes - (fast ? d.fastBytes : 0);
    const what = [bytes ? `do przepisania ${fmtSize(bytes)}` : '', fast ? `filmy: sam nagłówek (${d.fastCount})` : ''].filter(Boolean).join(', ');
    $('#dlgEstimate').textContent = what
      ? `Zapis: ${what} — szacunkowo ${fmtDuration(bytes / rate + (fast ? d.fastCount * 0.5 : 0))}${S.network && bytes ? ' (dysk sieciowy, ~3 MB/s)' : ''}.`
      : '';
  };
  $('#dlgMode').hidden = !d.fastCount;
  $('#dlgModeTitle').textContent = `Sposób zapisu filmów (${d.fastCount}, ${fmtSize(d.fastBytes)})`;
  $(`input[name=wmode][value=${localStorage.getItem('wmode') === 'full' ? 'full' : 'fast'}]`).checked = true;
  $$('input[name=wmode]').forEach((r) => { r.onchange = estimate; });
  estimate();
  $('#fileDates').checked = localStorage.getItem('fileDates') === '1';
  $('#dlgBody').hidden = false; $('#dlgOpts').hidden = false; $('#dlgProgress').hidden = true;
  $('#dlgCancel').hidden = false;
  $('#dlgOk').disabled = !withCh.length;
  $('#dlgOk').textContent = `Zapisz (${withCh.length})`;
  const dlg = $('#dlg');
  dlg.showModal();
  $('#dlgCancel').onclick = () => dlg.close();
  $('#dlgOk').onclick = async () => {
    const fileDates = $('#fileDates').checked;
    try { localStorage.setItem('fileDates', fileDates ? '1' : '0'); } catch {}
    const fast = isFast();
    if (d.fastCount) try { localStorage.setItem('wmode', fast ? 'fast' : 'full'); } catch {}
    $('#dlgOk').disabled = true;
    try {
      await api('/api/apply', { op, label, fileDates, fast });
    } catch (e) {
      $('#dlgOk').disabled = false;
      return toast(e.message, 7000);
    }
    await followJob();
  };
}

function fmtDuration(sec) {
  sec = Math.round(sec);
  if (sec < 60) return `${Math.max(1, sec)} s`;
  if (sec < 3600) return `${Math.round(sec / 60)} min`;
  return `${Math.floor(sec / 3600)} h ${Math.round((sec % 3600) / 60)} min`;
}

// Postęp zapisu w oknie dialogowym, aż zadanie się skończy
async function followJob() {
  const dlg = $('#dlg');
  if (!dlg.open) dlg.showModal();
  $('#dlgBody').hidden = true; $('#dlgOpts').hidden = true; $('#dlgProgress').hidden = false;
  $('#dlgCancel').hidden = true; $('#dlgOk').disabled = true; $('#dlgOk').textContent = 'Zapisuję…';
  S.jobRunning = true;
  let job;
  for (;;) {
    job = await api('/api/job').catch(() => null);
    if (!job) { await sleep(1000); continue; }
    $('#dlgTitle').textContent = job.label;
    const pct = job.totalBytes ? job.doneBytes / job.totalBytes : job.done / Math.max(1, job.total);
    $('#dlgBar').style.width = `${Math.round(pct * 100)}%`;
    const el = (Date.now() - job.startedAt) / 1000;
    const left = pct > 0.02 && job.running ? ` · zostało ok. ${fmtDuration(el / pct - el)}` : '';
    $('#dlgProgText').textContent = job.running
      ? `${job.done}/${job.total} plików${job.current ? ` — teraz: ${job.current}` : ''}${left}`
      : `Gotowe: zapisano ${job.written} z ${job.total} plików w ${fmtDuration(el)}.`;
    if (!job.running) break;
    await sleep(800);
  }
  S.jobRunning = false;
  mergeItems(job.items || []);
  renderGrid(); updatePanel(); checkLeftovers();
  if (S.anom) runAnom(true);
  const problems = [...job.errors.map((e) => `${e.name}: ${e.error}`), ...job.warnings.map((w) => `${w.name}: ${w.warning}`)];
  if (problems.length) {
    $('#dlgProgText').textContent += ` Problemy (${problems.length}):`;
    $('#dlgProgress').insertAdjacentHTML('beforeend', `<ul class="hint" id="dlgProblems">${problems.slice(0, 50).map((p) => `<li>${esc(p)}</li>`).join('')}</ul>`);
    $('#dlgOk').textContent = 'Zamknij';
    $('#dlgOk').disabled = false;
    $('#dlgOk').onclick = () => { $('#dlgProblems')?.remove(); dlg.close(); };
  } else {
    dlg.close();
    toast(`Zapisano ${job.written} plików.`);
  }
}
$('#dlg').addEventListener('cancel', (e) => { if (S.jobRunning) e.preventDefault(); });
window.addEventListener('beforeunload', (e) => { if (S.jobRunning) { e.preventDefault(); e.returnValue = ''; } });

async function checkLeftovers() {
  const { files } = await api('/api/leftovers').catch(() => ({ files: [] }));
  $('#leftovers').hidden = !files.length;
  if (!files.length) return;
  const by = (s) => files.filter((f) => f.state === s).map((f) => f.rel);
  const list = (a) => a.slice(0, 5).join(', ') + (a.length > 5 ? '…' : '');
  const [stale, orphan, pending] = [by('stale'), by('orphan'), by('pending')];
  const parts = [];
  if (stale.length) parts.push(`Niedokończone kopie z przerwanego zapisu (${stale.length}): ${list(stale)} — oryginały są całe, kopie można usunąć.`);
  if (orphan.length) parts.push(`Brak oryginału, plik _exiftool_tmp to jedyna pełna wersja (${orphan.length}): ${list(orphan)} — „Napraw” przywróci właściwą nazwę.`);
  if (pending.length) parts.push(`Oryginał w trakcie usuwania, ale trzyma go otwarty inny program (${pending.length}): ${list(pending)} — ` +
    'zamknij odtwarzacz / Eksplorator / starsze okno FotoFix i kliknij „Sprawdź” ponownie. NIE usuwaj tych plików _exiftool_tmp ręcznie.');
  $('#leftoversText').textContent = parts.join(' ');
  $('#leftoversDel').textContent = stale.length || orphan.length ? 'Napraw' : 'Sprawdź';
}
$('#leftoversDel').onclick = async () => {
  if ($('#leftoversDel').textContent === 'Sprawdź') return checkLeftovers();
  if (!confirm('Usunąć niedokończone kopie i przywrócić pliki bez oryginału?')) return;
  try {
    const r = await api('/api/leftovers/fix', {});
    toast(`Usunięto ${r.removed.length}, przywrócono ${r.restored.length}` +
      (r.pending.length ? `, czeka ${r.pending.length}` : '') + (r.failed.length ? `, błędy: ${r.failed.join('; ')}` : '') + '.');
    if (r.restored.length) { await api('/api/rescan', {}); await waitScan(); }
  } catch (e) { toast(e.message); }
  checkLeftovers();
};

// --- podgląd pełnoekranowy ----------------------------------------------------------------
const PLAYABLE = new Set(['mp4', 'm4v', 'mov', 'webm']);
function openViewer(id) {
  S.viewing = id;
  const it = S.byId.get(id);
  if (!it) return;
  $('#viewer').hidden = false;
  $('#vName').textContent = `${it.rel} — ${fmtDate(it.main?.display)}${it.gps ? ' · 📍' : ''}`;
  $('#vStage').innerHTML = it.kind === 'video' && PLAYABLE.has(it.ext)
    ? `<video src="/api/file/${it.id}" controls autoplay poster="/api/view/${it.id}?v=${it.mtimeMs}"></video>`
    : `<img src="/api/view/${it.id}?v=${it.mtimeMs}" alt="">`;
}
function stepViewer(d) {
  const i = S.view.findIndex((x) => x.id === S.viewing);
  const n = S.view[i + d];
  if (n) { openViewer(n.id); setFocus(n.id); }
}
function closeViewer() { $('#viewer').hidden = true; $('#vStage').innerHTML = ''; $('#gridwrap').focus(); }
$('#vClose').onclick = closeViewer;
$('#vPrev').onclick = () => stepViewer(-1);
$('#vNext').onclick = () => stepViewer(1);
document.addEventListener('keydown', (e) => {
  if ($('#viewer').hidden) return;
  if (e.key === 'Escape') closeViewer();
  if (e.key === 'ArrowLeft') stepViewer(-1);
  if (e.key === 'ArrowRight') stepViewer(1);
});

// --- górny pasek --------------------------------------------------------------------------
$('#pick').onclick = async () => {
  $('#pick').disabled = true;
  try {
    const { folder } = await api('/api/pick', { initial: $('#folder').value });
    if (folder) { $('#folder').value = folder; openFolder(folder); }
  } finally { $('#pick').disabled = false; }
};
$('#open').onclick = () => openFolder($('#folder').value.trim());
$('#folder').addEventListener('keydown', (e) => { if (e.key === 'Enter') openFolder($('#folder').value.trim()); });
$('#rescan').onclick = async () => { try { await api('/api/rescan', {}); await waitScan(); } catch (e) { toast(e.message); } };
$('#filter').onchange = renderGrid;
$('#sort').onchange = renderGrid;
$('#zoom').oninput = () => {
  document.documentElement.style.setProperty('--tile', $('#zoom').value + 'px');
  localStorage.setItem('zoom', $('#zoom').value);
};

// --- start --------------------------------------------------------------------------------
(async function init() {
  try {
    const z = localStorage.getItem('zoom');
    if (z) { $('#zoom').value = z; document.documentElement.style.setProperty('--tile', z + 'px'); }
    const last = localStorage.getItem('lastFolder');
    if (last) $('#folder').value = last;
  } catch {}
  const st = await api('/api/state');
  if (st.folder) await waitScan();
  renderInfo();
  const job = await api('/api/job').catch(() => null);
  if (job?.running) followJob(); // np. po odświeżeniu strony w trakcie zapisu
})();
