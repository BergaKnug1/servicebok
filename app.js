// Servicebok – gränssnitt. Pratar med Python (pywebview, datorn) eller med webstore.js (mobil/webb).
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const idOf = v => (v === '' || v == null || v === 'null') ? null : (/^\d+$/.test(String(v)) ? Number(v) : String(v));
const fmtKm = km => (km || km === 0) ? Number(km).toLocaleString('sv-SE') + ' km' : '–';

const S = { cars: [], car: null, entries: [], lists: {}, types: [], statuses: {}, config: {},
  editing: null, pending: [], connected: false, lastRead: null, exploreSgbd: null, lastResult: '', web: false, drive: {} };
const MUTATING = new Set(['save_car', 'delete_car', 'set_car_photo', 'choose_car_photo', 'save_entry', 'delete_entry',
  'add_attachment', 'delete_attachment', 'save_purchase', 'set_purchase_status', 'delete_purchase', 'set_specs', 'save_job', 'complete_job', 'delete_job', 'car_read', 'set_car_vin', 'car_write', 'import_from_car', 'import_backup', 'fetch_vehicle_data', 'import_inspections', 'set_vehicle_info']);

let api;
async function call(name, ...args) {
  try {
    const r = await api[name](...args);
    if (r && r.error && r.ok === false) throw new Error(r.error);
    if (MUTATING.has(name)) scheduleSync();
    return r;
  } catch (e) {
    toast('⚠ ' + (e.message || e), 5000);
    throw e;
  }
}

function toast(text, ms = 2500) {
  const t = $('#toast'); t.textContent = text; t.classList.add('show');
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), ms);
}

// ---- Bakåt-knappen: appen har egen historik så att bakåt stannar i appen.
// Varje sidbyte, dialog och bildvisare lägger en post; bakåt stänger dialogen eller går till förra sidan.
let modalDone = null, skipPop = 0;
function pushOverlay(kind) { history.pushState({ overlay: kind, page: history.state?.page || 'home' }, '', location.pathname + location.search); }
function popOverlay() { if (history.state?.overlay) { skipPop++; history.back(); } }
function modal(title, html, okText = 'OK', cancel = true) {
  return new Promise(res => {
    if (modalDone) modalDone(false, true);      // en äldre dialog som inte stängts
    $('#modalTitle').textContent = title; $('#modalBody').innerHTML = html;
    $('#modalOk').textContent = okText; $('#modalCancel').hidden = !cancel;
    $('#modalCancel').textContent = typeof cancel === 'string' ? cancel : 'Avbryt';
    $('#modal').hidden = false;
    pushOverlay('modal');
    modalDone = (v, fromBack) => { modalDone = null; $('#modal').hidden = true; if (!fromBack) popOverlay(); res(v); };
    $('#modalOk').onclick = () => modalDone && modalDone(true); $('#modalCancel').onclick = () => modalDone && modalDone(false);
  });
}
function openViewer(src) { $('#viewerImg').src = src; $('#viewer').hidden = false; pushOverlay('viewer'); }
function closeViewer(fromBack) { if ($('#viewer').hidden) return; $('#viewer').hidden = true; if (!fromBack) popOverlay(); }
window.addEventListener('popstate', e => {
  if (skipPop) { skipPop--; return; }
  if (modalDone) { modalDone(false, true); return; }
  if (!$('#viewer').hidden) { closeViewer(true); return; }
  showPage(e.state?.page || 'home');
});
// Sidan visas från telefonens minne (bakåt/återuppväckt): stäng kvarblivna dialoger
window.addEventListener('pageshow', e => {
  if (!e.persisted) return;
  if (modalDone) modalDone(false, true);
  $('#viewer').hidden = true; $('#modal').hidden = true;
});

function readFileB64(file) {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result.split(',')[1]); r.onerror = rej; r.readAsDataURL(file);
  });
}

// ------------------------------------------------------------- hopfällbara rubriker
// <x class="fold-head" data-fold="nyckel" data-fold-default="closed|open"> styr [data-fold-body="nyckel"]. Läget sparas.
function foldOpen(key, def) { const v = localStorage['fold_' + key]; return v ? v === 'open' : def !== 'closed'; }
function applyFolds(root = document) {
  root.querySelectorAll('.fold-head[data-fold]').forEach(h => {
    const open = foldOpen(h.dataset.fold, h.dataset.foldDefault);
    h.classList.toggle('closed', !open);
    document.querySelectorAll(`[data-fold-body="${h.dataset.fold}"]`).forEach(b => { b.hidden = !open; });
  });
}
document.addEventListener('click', e => {
  const h = e.target.closest('.fold-head[data-fold]');
  if (!h || e.target.closest('button, a, input, select, [data-copy]')) return;
  const open = h.classList.contains('closed');
  localStorage['fold_' + h.dataset.fold] = open ? 'open' : 'closed';
  applyFolds(h.closest('.card') || document);
});

// ------------------------------------------------------------- kopiera
const copyBtn = t => t ? `<button type="button" class="copy" data-copy="${esc(t)}" title="Kopiera">📋</button>` : '';
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); }
  catch {   // reserv (t.ex. äldre webbläsare/fönster utan urklippsbehörighet)
    const ta = document.createElement('textarea'); ta.value = t; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
  }
  toast('Kopierat: ' + t);
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-copy]'); if (!b) return;
  e.preventDefault(); e.stopPropagation(); copyText(b.dataset.copy);
}, true);

// ------------------------------------------------------------- navigering
function go(page) {
  const cur = history.state?.page;
  if (cur !== page) history.pushState({ page }, '', location.pathname + location.search);
  showPage(page);
}
function showPage(page) {
  if (page === 'entry' && !S.editing) newEntry();
  $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + page));
  $$('#nav a').forEach(a => a.classList.toggle('active', a.dataset.page === page));
  if (page === 'home') renderHome();
  if (page === 'log') renderLog();
  if (page === 'car') renderCarForm();
  if (page === 'backup') renderDrive();
  if (page === 'buy') renderBuy();
  if (page !== 'entry') S.editing = null;
}
// Menyn reagerar redan när fingret nuddar (pointerdown). Annars kan första trycket i mobilen gå förlorat:
// det stänger tangentbordet, bottenmenyn hoppar ner och "klicket" hamnar bredvid.
function navTo(page) {
  if (page === 'entry') S.editing = null;          // "Ny service" i menyn ger alltid ett tomt formulär
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  go(page);
}
let navHandledAt = 0;
document.addEventListener('pointerdown', e => {
  const n = e.target.closest('#nav a'); if (!n || e.button > 0) return;
  e.preventDefault(); navHandledAt = Date.now(); navTo(n.dataset.page);
});
document.addEventListener('click', e => {
  const g = e.target.closest('[data-goto]'); if (g) { e.preventDefault(); go(g.dataset.goto); }
  const n = e.target.closest('#nav a');
  if (n && Date.now() - navHandledAt > 600) navTo(n.dataset.page);   // reserv (t.ex. tangentbord/skärmläsare)
});

// --------------------------------------------------------------------- bil
function carImageHtml(car) {
  if (!car) return '';
  return car.photo_url ? `<img src="${car.photo_url}">`
    : `<div class="no-photo"><b>📷</b>Ingen bild än.<br><a href="#" data-goto="car">Hämta bild på riktig bil</a></div>`;
}

async function loadCars(selectId) {
  S.cars = await call('list_cars');
  if (!S.cars.length) {
    S.car = await api.save_car({ name: S.web ? 'Min bil' : 'Min BMW', chassis: S.web ? '' : 'F11', body: S.web ? 'sedan' : 'touring',
      profile: S.web ? null : 'f-cas4' });
    S.cars = [S.car];
  }
  const id = selectId || (S.car && S.car.id) || idOf(localStorage.carId) || S.cars[0].id;
  S.car = S.cars.find(c => c.id === id) || S.cars[0];
  localStorage.carId = S.car.id;
  $('#carSelect').innerHTML = S.cars.map(c => `<option value="${c.id}" ${c.id === S.car.id ? 'selected' : ''}>${esc(c.name)}</option>`).join('');
  S.entries = await call('list_entries', S.car.id);
}
$('#carSelect').onchange = async e => { await loadCars(idOf(e.target.value)); S.lastRead = null; go('home'); };

async function renderHome() {
  const c = S.car; if (!c) return;
  $('#heroImg').innerHTML = carImageHtml(c);
  $('#heroCredit').textContent = c.photo_url ? (c.photo_credit || '') : '';
  $('#heroName').textContent = c.name;
  const ch = S.lists.chassis?.find(x => x.code === c.chassis);
  $('#heroModel').textContent = [c.model, c.chassis && `(${ch?.show || c.chassis}${ch && yearsText(ch) ? ', ' + yearsText(ch) : ''})`].filter(Boolean).join(' ');
  const facts = [['Reg.nr', c.regnr], ['VIN', c.vin], ['Årsmodell', c.year], ['Färg', [c.paint_code, c.paint_name].filter(Boolean).join(' ')],
    ['Drivmedel', c.vehicle_info?.fuel], ['Effekt', c.vehicle_info?.power_hp ? `${c.vehicle_info.power_hp} hk${c.vehicle_info.power_kw ? ' (' + c.vehicle_info.power_kw + ' kW)' : ''}` : null],
    ['Växellåda', c.vehicle_info?.gearbox], ['Drivning', c.vehicle_info?.drive],
    ['Mätarställning', fmtKm(c.mileage)], ['Antal servicer', S.entries.length]];
  const factHtml = list => list.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}${['VIN', 'Reg.nr'].includes(k) ? copyBtn(String(v)) : ''}</dd>`).join('');
  const shown = facts.filter(f => f[1]), main = shown.filter(f => ['Reg.nr', 'Mätarställning', 'Antal servicer'].includes(f[0])),
    more = shown.filter(f => !main.includes(f));
  $('#heroFacts').innerHTML = `<dl class="facts">${factHtml(main)}</dl>` + (more.length
    ? `<div class="fold-head fold-link" data-fold="herofacts" data-fold-default="closed">Fler uppgifter (${more.length})</div>
       <dl class="facts" data-fold-body="herofacts" style="margin-top:6px">${factHtml(more)}</dl>` : '');
  applyFolds($('#page-home'));
  renderSpecCard();

  const snap = S.lastRead || (await call('latest_snapshot', c.id));
  const cbs = snap && snap.cbs || [];
  $('#cbsList').innerHTML = cbs.length ? cbs.map(x => {
    const p = x.percent ?? 0, col = p < 15 ? 'var(--bad)' : p < 40 ? 'var(--warn)' : 'var(--ok)';
    const extra = [x.km && fmtKm(x.km), x.date].filter(Boolean).join(' · ');
    return `<div class="cbs-row"><span>${esc(x.type)}</span><div class="bar"><div style="width:${p}%;background:${col}"></div></div><small>${esc(extra || p + ' %')}</small></div>`;
  }).join('') + `<small class="muted">Läst ${esc(snap.read_at || snap.taken_at || '')}</small>`
    : (S.web ? `<div class="empty">Ingen CBS-data än. Den läses från bilen i datorprogrammet och synkas hit.</div>`
      : `<div class="empty">Ingen CBS-data än. Anslut bilen under <a href="#" data-goto="live">Bilen live</a>.</div>`);
  const low = cbs.filter(x => (x.percent ?? 100) < 40).length;
  $('#cbsSum').textContent = cbs.length ? (low ? `· ${low} behöver åtgärdas snart` : '· inget akut') : '';
  backupReminder();
  renderReg();
  renderBuyCard();

  $('#timeline').innerHTML = S.entries.slice(0, 6).map(e =>
    `<li data-id="${e.id}"><b>${esc(e.date)} · ${fmtKm(e.km)}</b><span class="muted">${esc(e.types.join(', ') || e.notes || '')}</span></li>`).join('')
    || '<div class="empty">Inga servicer än.</div>';
  $$('#timeline li').forEach(li => li.onclick = () => editEntry(idOf(li.dataset.id)));
  applyFolds($('#page-home'));
}

// ----------------------------------------------------------- servicebok
const STATUS_BADGE = { ej_skriven: 'warn', skriven: 'ok', importerad: 'info', ej_aktuellt: 'off' };
function renderLog() {
  const q = $('#logSearch').value.trim().toLowerCase();
  const list = S.entries.filter(e => !q || JSON.stringify([e.date, e.km, e.types, e.notes, e.parts, e.performed_by]).toLowerCase().includes(q));
  $('#logList').innerHTML = list.map(e => `
    <div class="card entry" data-id="${e.id}">
      <div><div class="date">${esc(e.date)}</div><div class="km">${fmtKm(e.km)}</div></div>
      <div>
        <div class="chips">${e.types.map(t => `<span class="chip">${esc(t)}</span>`).join('')}</div>
        ${e.parts ? `<div style="margin-top:6px;font-size:13px"><span class="muted">Delar:</span> ${esc(e.parts)}${copyBtn(e.parts)}</div>` : ''}
        ${e.notes ? `<div class="muted" style="margin-top:6px">${esc(e.notes)}</div>` : ''}
        <div class="mini-thumbs" data-thumbs="${e.id}">${e.attachments.length ? '' : ''}</div>
      </div>
      <div style="text-align:right">
        <span class="badge ${STATUS_BADGE[e.car_status] || 'off'}">${esc(S.statuses[e.car_status] || e.car_status)}</span>
        ${e.cost != null ? `<div style="margin-top:6px;font-weight:600">${Number(e.cost).toLocaleString('sv-SE')} kr</div>` : ''}
        ${e.attachments.length ? `<div class="muted" style="margin-top:4px">📎 ${e.attachments.length}</div>` : ''}
      </div>
    </div>`).join('') || '<div class="empty card">Inga poster. Klicka på <b>Ny service</b> för att lägga till din första.</div>';
  $$('#logList .entry').forEach(el => el.onclick = () => editEntry(idOf(el.dataset.id)));
  list.forEach(async e => {
    const imgs = e.attachments.filter(a => a.is_image).slice(0, 4);
    if (!imgs.length) return;
    const box = document.querySelector(`[data-thumbs="${e.id}"]`);
    for (const a of imgs) { const u = await api.thumb(a.id); if (u && box) box.insertAdjacentHTML('beforeend', `<img src="${u}">`); }
  });
}
$('#logSearch').oninput = renderLog;

// --------------------------------------------------------- ny/redigera
function fillEntryForm(e) {
  const f = $('#entryForm');
  f.date.value = e.date || new Date().toISOString().slice(0, 10);
  f.km.value = e.km ?? ''; f.performed_by.value = e.performed_by || '';
  f.parts.value = e.parts || ''; f.notes.value = e.notes || ''; f.cost.value = e.cost ?? '';
  f.car_status.innerHTML = Object.entries(S.statuses).map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
  f.car_status.value = e.car_status || 'ej_skriven';
  $('#typeChips').innerHTML = S.types.map(t => `<span class="chip ${e.types?.includes(t) ? 'on' : ''}" data-t="${esc(t)}">${esc(t)}</span>`).join('');
  $$('#typeChips .chip').forEach(c => c.onclick = () => { c.classList.toggle('on'); renderBuyPick(true); renderSpecHint(); });
  renderSpecHint();
  renderBuyPick(false);
  $('#entryTitle').textContent = e.id ? `Service ${e.date}` : 'Ny service';
  $('#entryDelete').hidden = !e.id;
  renderAttachments();
}
function newEntry() {
  S.fromJob = null;
  S.editing = { types: [], performed_by: 'Egen service', km: S.car?.mileage || '' };
  S.pending = []; fillEntryForm(S.editing);
}
async function editEntry(id) {
  S.editing = await call('get_entry', id); S.pending = [];
  fillEntryForm(S.editing);
  if (history.state?.page !== 'entry') history.pushState({ page: 'entry' }, '', location.pathname + location.search);
  $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-entry'));
  $$('#nav a').forEach(a => a.classList.toggle('active', a.dataset.page === 'entry'));
}

async function renderAttachments() {
  const box = $('#attList'); box.innerHTML = '';
  const saved = S.editing?.attachments || [];
  const icon = n => /\.pdf$/i.test(n) ? '📄' : '📎';
  for (const a of saved) {
    const el = document.createElement('div'); el.className = 'thumb';
    el.innerHTML = `<div class="pic">${icon(a.filename)}</div><div class="name" title="${esc(a.filename)}">${esc(a.filename)}</div><button type="button" class="x">✕</button>`;
    box.appendChild(el);
    if (a.is_image) api.thumb(a.id).then(u => { if (u) el.querySelector('.pic').innerHTML = `<img src="${u}">`; });
    el.querySelector('.pic').onclick = async () => {
      if (a.is_image) openViewer(await call('attachment_url', a.id));
      else call('open_attachment', a.id);
    };
    el.querySelector('.x').onclick = async () => {
      if (!await modal('Ta bort bilaga?', `<p>${esc(a.filename)} tas bort permanent från servicebokens mapp.</p>`, 'Ta bort')) return;
      await call('delete_attachment', a.id);
      S.editing.attachments = S.editing.attachments.filter(x => x.id !== a.id); renderAttachments();
    };
  }
  S.pending.forEach((p, i) => {
    const el = document.createElement('div'); el.className = 'thumb';
    const isImg = /^image\//.test(p.type);
    el.innerHTML = `<div class="pic">${isImg ? `<img src="data:${p.type};base64,${p.b64}">` : icon(p.name)}</div><div class="name">${esc(p.name)} <i class="muted">(ej sparad)</i></div><button type="button" class="x">✕</button>`;
    el.querySelector('.x').onclick = () => { S.pending.splice(i, 1); renderAttachments(); };
    box.appendChild(el);
  });
}
async function addFiles(files) {
  for (const f of files) {
    if (f.size > 40 * 1024 * 1024) { toast(`${f.name} är större än 40 MB och hoppas över`); continue; }
    S.pending.push({ name: f.name, type: f.type, b64: await readFileB64(f) });
  }
  renderAttachments();
}
const dz = $('#dropZone');
['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('over'); }));
dz.addEventListener('drop', e => addFiles(e.dataTransfer.files));
window.addEventListener('dragover', e => e.preventDefault());
window.addEventListener('drop', e => e.preventDefault());
$('#pickFiles').onclick = () => $('#fileInput').click();
$('#pickFiles2').onclick = () => $('#fileInput').click();
$('#btnCamera').onclick = () => $('#cameraInput').click();
$('#cameraInput').onchange = e => { addFiles([...e.target.files].map((f, i) => f.name && f.name !== 'image.jpg' ? f
  : new File([f], `kvitto_${new Date().toISOString().slice(0, 19).replace(/[T:]/g, '-')}${i ? '_' + i : ''}.jpg`, { type: f.type })));
  e.target.value = ''; };
$('#fileInput').onchange = e => { addFiles(e.target.files); e.target.value = ''; };
$('#viewer').onclick = () => closeViewer();

$('#entryForm').onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  const entry = { ...S.editing, car_id: S.car.id, date: f.date.value, km: f.km.value, performed_by: f.performed_by.value,
    parts: f.parts.value, notes: f.notes.value, cost: f.cost.value, car_status: f.car_status.value,
    types: $$('#typeChips .chip.on').map(c => c.dataset.t) };
  delete entry.attachments;
  if (!entry.types.length && !entry.notes) { toast('Välj minst en åtgärd eller skriv en anteckning'); return; }
  if (S.car.mileage && entry.km && Number(entry.km) < S.car.max_logged_km && !entry.id) {
    if (!await modal('Lägre mätarställning', `<p>${fmtKm(entry.km)} är lägre än den senaste loggade (${fmtKm(S.car.max_logged_km)}). Spara ändå?</p>`, 'Spara')) return;
  }
  // Saker från inköpslistan som användes: lägg till under Delar och markera som köpta
  const picked = (S.buyPickItems || []).filter(p => document.querySelector(`#buyPick input[data-id="${p.id}"]`)?.checked);
  if (picked.length) {
    const add = picked.map(p => p.name + (p.part_no ? ` (${p.part_no})` : '') + (p.qty && p.qty !== 1 ? ` ×${p.qty}` : ''))
      .filter(t => !(entry.parts || '').includes(t));
    if (add.length) entry.parts = [entry.parts, add.join(', ')].filter(Boolean).join(entry.parts ? ', ' : '');
  }
  const saved = await call('save_entry', entry);
  for (const p of picked) await call('set_purchase_status', p.id, 'kopt');
  const doneJob = S.fromJob; S.fromJob = null;
  if (doneJob) await call('complete_job', doneJob.id, saved.uid);
  for (const p of S.pending) await call('add_attachment', saved.id, p.name, p.b64);
  S.pending = []; S.editing = null;
  await loadCars(S.car.id);
  toast((doneJob ? `✓ Jobbet "${doneJob.title}" klart` : '✓ Sparad') + (picked.length ? ` – ${picked.length} del(ar) bockade som köpta` : '')); go('log');
};
$('#entryDelete').onclick = async () => {
  const e = S.editing;
  if (!await modal('Ta bort service?', `<p>Posten ${esc(e.date)} och dess ${e.attachments.length} bilagor tas bort permanent från loggboken. Ta en backup först om du är osäker.</p>`, 'Ta bort')) return;
  await call('delete_entry', e.id); S.editing = null; await loadCars(S.car.id); go('log');
};

// ---------------------------------------------------------- specifikationer
// [rubrik, exempel, åtgärder den hör till (visas som tips i Ny service)]
const SPEC_FIELDS = [
  ['Motorolja', '5W-30, BMW Longlife-04', ['Motorolja']],
  ['Oljemängd inkl. filter', '5,2 l', ['Motorolja']],
  ['Oljefilter', 'Artikelnummer, t.ex. 11428575211', ['Motorolja']],
  ['Oljeplugg', 'Packning/åtdragning, t.ex. 25 Nm', ['Motorolja']],
  ['Luftfilter', 'Artikelnummer', ['Luftfilter']],
  ['Mikrofilter (kupéfilter)', 'Artikelnummer', ['Mikrofilter']],
  ['Bränslefilter', 'Artikelnummer', ['Bränslefilter']],
  ['Tändstift', 'Artikelnummer, åtdragning', ['Tändstift']],
  ['Bromsvätska', 'DOT 4 LV, ca 1 l', ['Bromsvätska']],
  ['Bromsklossar fram', 'Artikelnummer', ['Bromsar fram']],
  ['Bromsskivor fram', 'Artikelnummer, mått, minsta tjocklek', ['Bromsar fram']],
  ['Bromsklossar bak', 'Artikelnummer', ['Bromsar bak']],
  ['Bromsskivor bak', 'Artikelnummer, mått', ['Bromsar bak']],
  ['Kylvätska', 'Typ och mängd, t.ex. BMW G48', ['Kylvätska']],
  ['Växellådsolja', 'Typ och mängd', ['Växellådsolja']],
  ['Slutväxel/bakaxel', 'Oljetyp och mängd', []],
  ['Däck sommar', 'T.ex. 245/45 R18', ['Däck']],
  ['Däck vinter', 'T.ex. 225/55 R17', ['Däck']],
  ['Däcktryck', 'Fram/bak, kalla däck', ['Däck']],
  ['Hjulbultar', 'Åtdragning, t.ex. 140 Nm', ['Däck']],
  ['Batteri', 'Typ och storlek, t.ex. AGM 90 Ah', ['Batteri']],
  ['Torkarblad', 'Längd fram/bak', []],
  ['Glödlampor', 'Halvljus, helljus, dimljus …', []],
];
let specEditing = false;
function renderSpecCard() {
  const c = S.car, box = $('#specCard'); if (!c || !box) return;
  const specs = c.specs || [];
  if (specEditing) {
    const val = k => specs.find(s => s.k === k)?.v || '';
    const custom = specs.filter(s => !SPEC_FIELDS.some(f => f[0] === s.k));
    box.innerHTML = `<div class="buy-group-head"><h2>🔧 Specifikationer</h2></div>
      <p class="muted" style="margin-top:0">Fyll i det du vill ha till hands – tomma rader visas inte.</p>
      <div class="spec-edit">${SPEC_FIELDS.map(([k, ph]) => `<label>${esc(k)}<input data-sk="${esc(k)}" value="${esc(val(k))}" placeholder="${esc(ph)}"></label>`).join('')}</div>
      <h2 style="margin-top:16px">Egna rader</h2>
      <div class="spec-edit" id="specCustom">${custom.map(s => `<div class="custom"><input class="ck" value="${esc(s.k)}" placeholder="Rubrik"><input class="cv" value="${esc(s.v)}" placeholder="Värde"></div>`).join('')}</div>
      <div class="row gap wrap" style="margin-top:12px"><button class="ghost small" id="specAddRow">➕ Egen rad</button><span class="spacer"></span>
        <button class="ghost" id="specCancel">Avbryt</button><button class="primary" id="specSave">Spara</button></div>`;
    $('#specAddRow').onclick = () => { $('#specCustom').insertAdjacentHTML('beforeend', '<div class="custom"><input class="ck" placeholder="Rubrik, t.ex. Kamrem"><input class="cv" placeholder="Värde"></div>'); $('#specCustom .custom:last-child .ck').focus(); };
    $('#specCancel').onclick = () => { specEditing = false; renderSpecCard(); };
    $('#specSave').onclick = async () => {
      const out = $$('#specCard [data-sk]').map(i => ({ k: i.dataset.sk, v: i.value }))
        .concat($$('#specCustom .custom').map(r => ({ k: r.querySelector('.ck').value, v: r.querySelector('.cv').value })));
      await call('set_specs', c.id, out); specEditing = false;
      await loadCars(c.id); renderSpecCard(); toast('✓ Specifikationer sparade');
    };
    return;
  }
  box.innerHTML = `<h2 class="fold-head" data-fold="specs" data-fold-default="closed">🔧 Specifikationer${specs.length ? ` <span class="muted fold-sum">(${specs.length})</span>` : ''}
      <button class="ghost small" id="specEdit">✎ ${specs.length ? 'Redigera' : 'Fyll i'}</button></h2>
    <div data-fold-body="specs">${specs.length ? `<div class="spec-list">${specs.map(s => `<div><span class="k">${esc(s.k)}</span><b>${esc(s.v)}${copyBtn(s.v)}</b></div>`).join('')}</div>`
      : '<div class="muted">Oljemängd, oljetyp, filter-artikelnummer, däcktryck, åtdragningsmoment … allt du vill ha till hands vid service.</div>'}</div>`;
  applyFolds(box);
  $('#specEdit').onclick = () => { specEditing = true; renderSpecCard(); };
}
// Ny service: visa specifikationer som hör till valda åtgärder (t.ex. oljemängd vid Motorolja)
function renderSpecHint() {
  const box = $('#specHint'); if (!box) return;
  const types = $$('#typeChips .chip.on').map(c => c.dataset.t);
  const rows = (S.car?.specs || []).filter(s => SPEC_FIELDS.find(f => f[0] === s.k)?.[2].some(t => types.includes(t)));
  box.innerHTML = rows.length ? `<div class="pick-list"><b>🔧 Specifikationer</b> ${rows.map(s => `<span style="margin-right:12px;white-space:nowrap"><span class="muted">${esc(s.k)}:</span> ${esc(s.v)}${copyBtn(s.v)}</span>`).join('')}</div>` : '';
}

// ---------------------------------------------------------- inköpslista
const PRIO_BADGE = { akut: 'akut', nasta_service: 'warn', kan_vanta: 'off' };
const kr = n => n != null && n !== '' ? Number(n).toLocaleString('sv-SE', { maximumFractionDigits: 2 }) + ' kr' : '';
let buyEditing = null;
async function fetchBuy(carScope = true, includeDone = false) {
  return call('list_purchases', carScope ? S.car?.id ?? null : null, includeDone);
}
function buyForm(p = {}) {
  const f = $('#buyForm');
  f.name.value = p.name || ''; f.part_no.value = p.part_no || ''; f.supplier.value = p.supplier || '';
  f.qty.value = p.qty ?? ''; f.price.value = p.price ?? ''; f.url.value = p.url || ''; f.notes.value = p.notes || '';
  f.service_type.innerHTML = '<option value="">– ingen –</option>' + S.types.map(t => `<option ${p.service_type === t ? 'selected' : ''}>${esc(t)}</option>`).join('');
  f.all_cars.checked = !!p.id && !p.car_id;
  f.job_uid.innerHTML = '<option value="">– inget –</option>' + (S.openJobs || []).map(j => `<option value="${esc(j.uid)}" ${p.job_uid === j.uid ? 'selected' : ''}>${esc(j.title)}</option>`).join('');
  const prio = p.priority || 'nasta_service';
  $('#buyPrio').innerHTML = Object.entries(S.prio).map(([k, v]) => `<span class="chip ${k === prio ? 'on' : ''}" data-k="${k}">${esc(v)}</span>`).join('');
  $$('#buyPrio .chip').forEach(c => c.onclick = () => { $$('#buyPrio .chip').forEach(x => x.classList.remove('on')); c.classList.add('on'); });
  buyEditing = p.id ? p : null;
  $('#buySubmit').textContent = p.id ? 'Spara ändring' : '➕ Lägg till';
}
async function renderBuy() {
  await renderPlanJobs();
  if (!$('#buyForm').dataset.ready) { buyForm(); $('#buyForm').dataset.ready = 1; }
  else { const sel = $('#buyForm').job_uid, v = sel.value;   // uppdatera jobblistan i formuläret
    sel.innerHTML = '<option value="">– inget –</option>' + (S.openJobs || []).map(j => `<option value="${esc(j.uid)}">${esc(j.title)}</option>`).join(''); sel.value = v; }
  const scopeCar = $('#buyScope').value === 'car', showDone = $('#buyShowDone').checked;
  const r = await fetchBuy(scopeCar, showDone);
  $('#supplierList').innerHTML = (r.suppliers || []).concat(['Autodoc', 'Biltema', 'Skruvat', 'Mekonomen', 'BMW-handlare', 'Bildelsbasen'])
    .filter((s, i, a) => a.findIndex(x => x.toLowerCase() === s.toLowerCase()) === i).map(s => `<option value="${esc(s)}">`).join('');
  const groups = {};
  r.items.forEach(p => { const k = (p.supplier || '').toLowerCase() || '~'; (groups[k] = groups[k] || { name: p.supplier || 'Ingen butik vald', items: [] }).items.push(p); });
  const carName = id => S.cars.find(c => c.id === id)?.name;
  const keys = Object.keys(groups).sort((a, b) => a === '~' ? 1 : b === '~' ? -1 : groups[b].items.length - groups[a].items.length);
  $('#buyList').innerHTML = keys.map(k => {
    const g = groups[k], open = g.items.filter(p => p.status === 'att_kopa');
    const sum = g.items.filter(p => p.status !== 'kopt').reduce((s, p) => s + (p.price || 0) * (p.qty || 1), 0);
    return `<div class="card"><div class="buy-group-head"><h2>${esc(g.name)}</h2>
      <span class="muted">${g.items.filter(p => p.status !== 'kopt').length} st${sum ? ' · ca ' + kr(Math.round(sum)) : ''}</span>
      ${open.length && k !== '~' ? `<button class="ghost small" data-order="${esc(k)}">📦 Beställer härifrån nu</button>` : ''}</div>
      ${g.items.map(p => `<div class="buy-item ${p.status === 'kopt' ? 'done' : ''}">
        <label class="bought" title="Markera som köpt"><input type="checkbox" data-done="${p.id}" ${p.status === 'kopt' ? 'checked' : ''}><span>Köpt</span></label>
        <div><div class="title"><b>${esc(p.name)}</b>${p.qty && p.qty !== 1 ? ` ×${p.qty}` : ''}${p.part_no ? ` <span class="muted">· ${esc(p.part_no)}</span>${copyBtn(p.part_no)}` : ''}</div>
          <div class="meta"><span class="badge ${PRIO_BADGE[p.priority] || 'off'}">${esc(S.prio[p.priority] || '')}</span>
            ${p.status === 'bestallt' ? `<span class="badge info">Beställd ${esc(p.status_date || '')}</span>` : ''}
            ${p.status === 'kopt' ? `<span class="badge ok">Köpt ${esc(p.status_date || '')}</span>` : ''}
            ${p.service_type ? `<span class="chip">${esc(p.service_type)}</span>` : ''}
            ${p.job_uid && jobTitle(p.job_uid) ? `<span class="badge info">🔧 ${esc(jobTitle(p.job_uid))}</span>` : ''}
            ${!scopeCar || !p.car_id ? `<span class="muted">${p.car_id ? esc(carName(p.car_id) || '') : 'Alla bilar'}</span>` : ''}
            ${p.price != null ? `<span>${kr(p.price)}${p.qty && p.qty !== 1 ? '/st' : ''}</span>` : ''}
            ${p.notes ? `<span class="muted">${esc(p.notes)}</span>` : ''}</div></div>
        <div class="acts">${p.url ? `<a class="ghost" href="${esc(p.url)}" target="_blank" rel="noopener" style="border:1px solid var(--line);border-radius:8px;text-decoration:none">↗</a>` : ''}
          ${p.status === 'att_kopa' ? `<button class="ghost" data-ordered="${p.id}" title="Markera som beställd">📦</button>` : ''}
          <button class="ghost" data-edit="${p.id}" title="Ändra">✎</button><button class="ghost danger" data-del="${p.id}" title="Ta bort">✕</button></div>
      </div>`).join('')}</div>`;
  }).join('') || `<div class="card empty">Inget på listan${scopeCar ? ' för den här bilen' : ''}. Lägg till saker du behöver men kan vänta med att beställa.</div>`;
  $$('[data-done]').forEach(b => b.onchange = async () => { await call('set_purchase_status', idOf(b.dataset.done), b.checked ? 'kopt' : 'att_kopa'); renderBuy(); });
  $$('[data-ordered]').forEach(b => b.onclick = async () => { await call('set_purchase_status', idOf(b.dataset.ordered), 'bestallt'); renderBuy(); });
  $$('[data-edit]').forEach(b => b.onclick = () => { buyForm(r.items.find(p => p.id === idOf(b.dataset.edit))); openBuyForm(); });
  $$('[data-del]').forEach(b => b.onclick = async () => {
    const p = r.items.find(x => x.id === idOf(b.dataset.del));
    if (!await modal('Ta bort från listan?', `<p>${esc(p.name)}</p>`, 'Ta bort')) return;
    await call('delete_purchase', p.id); renderBuy();
  });
  $$('[data-order]').forEach(b => b.onclick = async () => {
    const g = groups[b.dataset.order], open = g.items.filter(p => p.status === 'att_kopa');
    if (!await modal(`Beställer från ${g.name}`, `<p>Glöm inte de här sakerna:</p><ul>${open.map(p => `<li><b>${esc(p.name)}</b>${p.part_no ? ' – ' + esc(p.part_no) : ''}${p.qty && p.qty !== 1 ? ' ×' + p.qty : ''}</li>`).join('')}</ul>
      <p class="muted">Markera dem som beställda?</p>`, 'Markera som beställda')) return;
    for (const p of open) await call('set_purchase_status', p.id, 'bestallt');
    renderBuy();
  });
}
$('#buyScope').onchange = renderBuy;
$('#buyShowDone').onchange = renderBuy;
$('#buyCancel').onclick = () => { buyForm(); $('#buyForm').hidden = true; };
$('#btnNewBuy').onclick = () => { buyForm(S.lastSupplier ? { supplier: S.lastSupplier } : {}); openBuyForm(); };
function openBuyForm() { const f = $('#buyForm'); f.hidden = false; f.scrollIntoView({ behavior: 'smooth', block: 'start' }); setTimeout(() => f.name.focus(), 250); }
$('#buyForm').onsubmit = async e => {
  e.preventDefault(); const f = e.target;
  const p = { ...(buyEditing || {}), name: f.name.value, part_no: f.part_no.value.trim(), supplier: f.supplier.value, qty: f.qty.value,
    price: f.price.value, url: f.url.value.trim(), notes: f.notes.value.trim(), service_type: f.service_type.value || null,
    job_uid: f.job_uid.value || null,
    priority: $('#buyPrio .chip.on')?.dataset.k || 'nasta_service', status: buyEditing?.status || 'att_kopa',
    car_id: f.all_cars.checked ? null : (buyEditing ? (buyEditing.car_id ?? S.car.id) : S.car.id) };
  await call('save_purchase', p);
  toast(buyEditing ? '✓ Ändrad' : `✓ ${p.name} tillagd${p.job_uid ? ' till jobbet' : ''}`);
  if (!buyEditing && p.supplier) S.lastSupplier = p.supplier;   // föreslås nästa gång
  buyForm(); f.hidden = true; renderBuy();
};
async function renderBuyCard() {
  const box = $('#buyCard'); if (!S.car) return;
  const r = await api.list_purchases(S.car.id, false);
  const items = r?.items || [];
  const jobHtml = await renderJobCard();
  box.hidden = !items.length && !jobHtml;
  if (!items.length && !jobHtml) return;
  const akut = items.filter(p => p.priority === 'akut' && p.status === 'att_kopa'), next = items.filter(p => p.priority === 'nasta_service' && p.status === 'att_kopa');
  const ordered = items.filter(p => p.status === 'bestallt');
  const suppliers = [...new Set(items.filter(p => p.status === 'att_kopa' && p.supplier).map(p => p.supplier))];
  box.innerHTML = `<div class="buy-group-head"><h2>🛠 Planering${items.length ? ` · ${items.length} att köpa` : ''}</h2><button class="ghost small" data-goto="buy">Visa</button></div>${jobHtml || ''}
    <div class="meta" style="display:flex;gap:8px;flex-wrap:wrap">
      ${akut.length ? `<span class="badge akut">${akut.length} akut: ${esc(akut.slice(0, 3).map(p => p.name).join(', '))}</span>` : ''}
      ${next.length ? `<span class="badge warn">${next.length} till nästa service</span>` : ''}
      ${ordered.length ? `<span class="badge info">${ordered.length} beställda</span>` : ''}
      ${suppliers.length ? `<span class="muted">Butiker: ${esc(suppliers.join(', '))}</span>` : ''}</div>`;
}
// ---------------------------------------------------------- planerade jobb
let jobEditing = null;
const jobTitle = uid => (S.allJobs || []).find(j => j.uid === uid)?.title;
function jobDue(j) {
  const out = [];
  if (j.due_date) {
    const d = Math.round((new Date(j.due_date + 'T12:00:00') - new Date()) / 864e5);
    out.push({ cls: d < 0 ? 'akut' : d <= 30 ? 'warn' : 'off', text: `${j.due_date} (${d < 0 ? -d + ' dagar sen' : d === 0 ? 'idag' : 'om ' + d + ' dagar'})` });
  }
  if (j.due_km) {
    const left = S.car?.mileage ? j.due_km - S.car.mileage : null;
    out.push({ cls: left != null && left < 0 ? 'akut' : left != null && left <= 1500 ? 'warn' : 'off',
      text: `${fmtKm(j.due_km)}${left != null ? ` (${left < 0 ? fmtKm(-left) + ' över' : 'om ' + fmtKm(left)})` : ''}` });
  }
  return out;
}
function partsProgress(j) {
  const n = j.parts.length, got = j.parts.filter(p => p.status === 'kopt').length, ord = j.parts.filter(p => p.status === 'bestallt').length;
  if (!n) return '<span class="muted">Inga delar kopplade ännu</span>';
  if (got === n) return '<span class="badge ok">✓ Alla delar finns – redo att göras</span>';
  return `<span class="badge warn">${got} av ${n} delar köpta${ord ? `, ${ord} beställda` : ''}</span>`;
}
function jobForm(j = null) {
  const f = $('#jobForm'); jobEditing = j;
  f.hidden = false;
  f.title.value = j?.title || ''; f.due_date.value = j?.due_date || ''; f.due_km.value = j?.due_km || ''; f.notes.value = j?.notes || '';
  $('#jobTypes').innerHTML = S.types.map(t => `<span class="chip ${j?.types?.includes(t) ? 'on' : ''}" data-t="${esc(t)}">${esc(t)}</span>`).join('');
  $$('#jobTypes .chip').forEach(c => c.onclick = () => c.classList.toggle('on'));
  $('#jobSubmit').textContent = j ? 'Spara ändring' : 'Spara jobb';
  f.title.focus();
}
$('#btnNewJob').onclick = () => jobForm();
$('#jobCancel').onclick = () => { $('#jobForm').hidden = true; jobEditing = null; };
$('#jobShowDone').onchange = () => renderPlanJobs();
$('#jobForm').onsubmit = async e => {
  e.preventDefault(); const f = e.target;
  const j = { ...(jobEditing || {}), car_id: jobEditing?.car_id ?? S.car.id, title: f.title.value, due_date: f.due_date.value || null,
    due_km: f.due_km.value, notes: f.notes.value, types: $$('#jobTypes .chip.on').map(c => c.dataset.t) };
  delete j.parts;
  await call('save_job', j);
  $('#jobForm').hidden = true; toast(jobEditing ? '✓ Jobbet ändrat' : '✓ Jobbet planerat'); jobEditing = null;
  renderBuy();
};
async function renderPlanJobs() {
  if (!S.car) return;
  const all = await call('list_jobs', S.car.id, true);
  S.allJobs = all; S.openJobs = all.filter(j => j.status !== 'klar');
  const list = $('#jobShowDone').checked ? all : S.openJobs;
  $('#planJobs').innerHTML = list.map(j => `<div class="card job">
      <div class="buy-group-head"><h2>${j.status === 'klar' ? '✓ ' : '🔧 '}${esc(j.title)}</h2>
        ${j.status === 'klar' ? `<span class="badge ok">Klar ${esc(j.done_date || '')}</span>` : jobDue(j).map(d => `<span class="badge ${d.cls}">${esc(d.text)}</span>`).join('')}</div>
      ${j.types.length ? `<div class="chips">${j.types.map(t => `<span class="chip">${esc(t)}</span>`).join('')}</div>` : ''}
      ${j.notes ? `<div class="muted" style="margin-top:6px;white-space:pre-wrap">${esc(j.notes)}</div>` : ''}
      <div class="parts">${j.parts.map(p => `<div class="buy-item ${p.status === 'kopt' ? 'done' : ''}">
          <label class="bought" title="Markera som köpt"><input type="checkbox" data-jpart="${p.id}" ${p.status === 'kopt' ? 'checked' : ''}><span>Köpt</span></label>
          <div><div class="title"><b>${esc(p.name)}</b>${p.qty && p.qty !== 1 ? ` ×${p.qty}` : ''}${p.part_no ? ` <span class="muted">· ${esc(p.part_no)}</span>${copyBtn(p.part_no)}` : ''}</div>
            <div class="meta">${p.supplier ? `<span>${esc(p.supplier)}</span>` : ''}${p.price != null ? `<span>${kr(p.price)}</span>` : ''}
              ${p.status === 'bestallt' ? `<span class="badge info">Beställd</span>` : ''}</div></div><div></div></div>`).join('')}</div>
      <div class="progress">${partsProgress(j)}</div>
      <div class="job-acts">${j.status !== 'klar' ? `<button class="primary small" data-jdo="${j.id}">🔧 Utför → Ny service</button>
        <button class="ghost small" data-jadd="${j.id}">➕ Del</button>` : ''}
        <button class="ghost small" data-jedit="${j.id}">✎ Ändra</button><button class="ghost small danger" data-jdel="${j.id}">✕</button></div>
    </div>`).join('') || `<div class="card empty">Inga planerade jobb. Tryck <b>Nytt jobb</b> för att planera t.ex. nästa oljebyte, och knyt delar till det.</div>`;
  const find = id => all.find(j => String(j.id) === String(id));
  $$('[data-jpart]').forEach(b => b.onchange = async () => { await call('set_purchase_status', idOf(b.dataset.jpart), b.checked ? 'kopt' : 'att_kopa'); renderBuy(); });
  $$('[data-jedit]').forEach(b => b.onclick = () => { jobForm(find(b.dataset.jedit)); $('#jobForm').scrollIntoView({ behavior: 'smooth' }); });
  $$('[data-jdel]').forEach(b => b.onclick = async () => {
    const j = find(b.dataset.jdel);
    if (!await modal('Ta bort jobbet?', `<p><b>${esc(j.title)}</b></p>${j.parts.length ? `<p class="muted">De ${j.parts.length} delarna ligger kvar i inköpslistan.</p>` : ''}`, 'Ta bort')) return;
    await call('delete_job', j.id); renderBuy();
  });
  $$('[data-jadd]').forEach(b => b.onclick = () => {
    const j = find(b.dataset.jadd);
    buyForm({ job_uid: j.uid, service_type: j.types[0] || null, priority: 'nasta_service', supplier: S.lastSupplier || '' });
    openBuyForm();
  });
  $$('[data-jdo]').forEach(b => b.onclick = () => startJob(find(b.dataset.jdo)));
}
// Utför ett jobb: öppna Ny service ifylld med jobbets åtgärder, och bocka i jobbets delar
async function startJob(j) {
  navTo('entry');
  S.fromJob = j;
  $$('#typeChips .chip').forEach(c => c.classList.toggle('on', j.types.includes(c.dataset.t)));
  renderSpecHint();
  const f = $('#entryForm');
  if (j.notes && !f.notes.value) f.notes.value = j.notes;
  $('#entryTitle').textContent = 'Utför: ' + j.title;
  await renderBuyPick(false);
}
async function renderJobCard() {
  if (!S.car) return null;
  const jobs = (await api.list_jobs(S.car.id, false)) || [];
  if (!Array.isArray(jobs) || !jobs.length) return '';
  const j = jobs[0], due = jobDue(j);
  return `<div style="margin-top:8px">🔧 <b>Nästa jobb:</b> ${esc(j.title)}${due.length ? ' – ' + due.map(d => esc(d.text)).join(', ') : ''}
    <div style="margin-top:4px">${partsProgress(j)}${jobs.length > 1 ? ` <span class="muted">+ ${jobs.length - 1} till</span>` : ''}</div></div>`;
}

// Ny service: visa öppna saker för bilen och föreslå de som hör till valda åtgärder
async function renderBuyPick(onlyAutoCheck) {
  const box = $('#buyPick'); if (!box || !S.car) return;
  if (!onlyAutoCheck) {
    // Öppna saker, plus redan köpta delar som hör till jobbet som utförs (det är nu de används)
    const r = await api.list_purchases(S.car.id, true);
    S.buyPickItems = (r?.items || []).filter(p => p.status !== 'kopt' || (S.fromJob && p.job_uid === S.fromJob.uid));
  }
  const items = S.buyPickItems || [];
  if (!items.length) { box.innerHTML = ''; return; }
  const types = $$('#typeChips .chip.on').map(c => c.dataset.t);
  const prevChecked = new Set($$('#buyPick input:checked').map(i => i.dataset.id));
  box.innerHTML = `<div class="pick-list"><b>Från inköpslistan</b> <span class="muted">– bocka i det du använde, så läggs det under Delar och bockas av som köpt</span>
    ${items.map(p => `<label class="check"><input type="checkbox" data-id="${p.id}" ${prevChecked.has(String(p.id)) || (p.service_type && types.includes(p.service_type)) || (S.fromJob && p.job_uid === S.fromJob.uid) ? 'checked' : ''}>
      ${esc(p.name)}${p.part_no ? ` <span class="muted">(${esc(p.part_no)})</span>${copyBtn(p.part_no)}` : ''}${p.service_type ? ` <span class="chip">${esc(p.service_type)}</span>` : ''}
      ${p.status === 'bestallt' ? '<span class="badge info">beställd</span>' : ''}</label>`).join('')}</div>`;
}

// ---------------------------------------------------------- bilen live
function setConn(on, mock) {
  S.connected = on;
  const b = $('#connBadge');
  b.className = 'badge desktop-only ' + (on ? (mock ? 'info' : 'ok') : 'off');
  b.textContent = on ? (mock ? 'Demoläge' : 'Ansluten (ENET)') : 'Ej ansluten';
  $('#btnRead').disabled = !on;
}
async function connect(mock) {
  $('#liveMsg').className = 'msg'; $('#liveMsg').textContent = 'Ansluter…';
  try {
    const r = await call('car_connect', mock);
    setConn(true, r.mock);
    $('#liveMsg').className = 'msg ok';
    $('#liveMsg').textContent = r.mock ? 'Demoläge: en låtsad F11 svarar. Inget skrivs till någon riktig bil.' : 'Ansluten.';
  } catch (e) { $('#liveMsg').className = 'msg err'; $('#liveMsg').textContent = e.message; setConn(false); }
}
$('#btnConnect').onclick = () => connect(false);
$('#btnDemo').onclick = () => connect(true);
$('#btnDisconnect').onclick = async () => { await call('car_disconnect'); setConn(false); $('#liveMsg').textContent = ''; };
$('#btnRead').onclick = readCar;

async function readCar() {
  $('#liveMsg').className = 'msg'; $('#liveMsg').textContent = 'Läser bilen…';
  const r = await call('car_read', S.car.id);
  S.lastRead = r.data;
  $('#liveMsg').className = 'msg ok'; $('#liveMsg').textContent = 'Läsning klar och sparad som ögonblicksbild.';
  await loadCars(S.car.id);
  renderLive(r);
}

// VIN från bilen (ENET), sparat i appen och från registret – med markering om de stämmer
function vinRows(vc, carVin) {
  vc = vc || { car: carVin };
  const same = (a, b) => a && b && a.slice(-7) === b.slice(-7);
  const mark = v => !v || !vc.car ? '' : same(v, vc.car) ? ' <span class="badge ok">✓ stämmer</span>' : ' <span class="badge bad">skiljer sig</span>';
  let html = `<tr><th>VIN i bilen (ENET)</th><td><b>${esc(vc.car || '–')}</b></td></tr>
    <tr><th>VIN sparat i appen</th><td>${esc(vc.saved || '–')}${mark(vc.saved)}</td></tr>`;
  if (vc.registry) html += `<tr><th>VIN i registret</th><td>${esc(vc.registry)}${mark(vc.registry)}</td></tr>`;
  if (vc.car && vc.car.length === 17 && vc.saved && !same(vc.saved, vc.car))
    html += `<tr><td colspan="2"><button class="ghost small" id="btnUseCarVin">Använd bilens VIN i appen</button></td></tr>`;
  return html;
}

function histRow(h) { return `<td>${esc(h.date)}</td><td>${fmtKm(h.km)}</td><td>${esc((h.types || []).join(', '))}</td>`; }

function renderLive(r) {
  const d = r.data, cmp = r.compare;
  const errs = Object.entries(d.errors || {});
  let html = '';
  if (!d.verified) html += `<div class="card alert"><b>Profilen är inte verifierad.</b> Jobbnamnen för ${esc(d.profile)} är kandidater. Läsning provas, men skrivning är avstängd tills du har kontrollerat jobben under <a href="#" data-goto="explore">Utforska</a>.${d.mock ? ' (Demoläget kan skriva till den låtsade bilen.)' : ''}</div>`;
  if (r.notes?.length) html += `<div class="card alert">${r.notes.map(esc).join('<br>')}</div>`;
  html += `<div class="grid2"><div class="card"><h2>Bilen</h2><table>
    ${vinRows(r.vin_check, d.vin)}
    <tr><th>Mätarställning</th><td>${fmtKm(d.mileage)}</td></tr>
    <tr><th>Chassi (FA)</th><td>${esc(d.fa?.chassis || '–')}</td></tr>
    <tr><th>Färgkod (FA)</th><td>${esc(d.fa?.paint_code || '–')}</td></tr>
    <tr><th>Produktion</th><td>${esc(d.fa?.production || '–')}</td></tr></table>
    ${errs.length ? `<details style="margin-top:10px"><summary class="muted">${errs.length} saker kunde inte läsas</summary><pre class="pre">${errs.map(([k, v]) => k + ': ' + v).map(esc).join('\n')}</pre></details>` : ''}
    </div>
    <div class="card"><h2>Servicehistorik i bilen (${d.history.length})</h2>
    <table><tr><th>Datum</th><th>Km</th><th>Åtgärder</th></tr>${d.history.map(h => `<tr>${histRow(h)}</tr>`).join('') || '<tr><td colspan=3 class="muted">Ingen historik kunde läsas</td></tr>'}</table></div></div>`;

  if (cmp.disappeared_since_last.length) html += `<div class="card alert bad"><h2>⚠ Poster har försvunnit ur bilen sedan förra läsningen</h2>
    <table>${cmp.disappeared_since_last.map(h => `<tr>${histRow(h)}</tr>`).join('')}</table>
    <p class="muted">De finns kvar i ögonblicksbilderna. Om de också finns i loggboken kan du skriva tillbaka dem nedan.</p></div>`;
  html += `<div class="card"><h2>I loggboken men saknas i bilen (${cmp.missing_in_car.length})</h2>
    <table>${cmp.missing_in_car.map(e => `<tr>${histRow(e)}<td><span class="badge ${STATUS_BADGE[e.car_status]}">${esc(S.statuses[e.car_status])}</span></td>
    <td style="text-align:right"><button class="primary small" data-write="${e.id}">Skriv till bilen</button></td></tr>`).join('') || '<tr><td class="muted">Allt i loggboken finns i bilen 👍</td></tr>'}</table></div>`;
  html += `<div class="card"><h2>I bilen men saknas i loggboken (${cmp.only_in_car.length})</h2>
    <table>${cmp.only_in_car.map((h, i) => `<tr>${histRow(h)}<td style="text-align:right"><button class="ghost small" data-import="${i}">Importera</button></td></tr>`).join('') || '<tr><td class="muted">Inget att importera</td></tr>'}</table></div>`;
  $('#liveResult').innerHTML = html;
  const uv = $('#btnUseCarVin'); if (uv) uv.onclick = async () => {
    await call('set_car_vin', S.car.id, r.vin_check.car); await loadCars(S.car.id); toast('✓ VIN uppdaterat från bilen');
    r.vin_check.saved = r.vin_check.car; renderLive(r);
  };
  $$('[data-write]').forEach(b => b.onclick = () => writeEntry(idOf(b.dataset.write)));
  $$('[data-import]').forEach(b => b.onclick = async () => {
    await call('import_from_car', S.car.id, cmp.only_in_car[Number(b.dataset.import)]);
    toast('✓ Importerad till loggboken'); await loadCars(S.car.id); readCar();
  });
}

async function writeEntry(entryId) {
  const pv = await call('car_write_preview', S.car.id, entryId);
  const ok = await modal('Skriv service till bilen', `
    <p>Följande skickas till styrenheten${pv.mock ? ' <b>(demoläge, ingen riktig bil)</b>' : ''}:</p>
    <table><tr><th>SGBD</th><td><code>${esc(pv.sgbd)}</code></td></tr><tr><th>Jobb</th><td><code>${esc(pv.job)}</code></td></tr>
    <tr><th>Argument</th><td><code>${esc(pv.args)}</code></td></tr></table>
    <p class="muted">Innan skrivningen läses och sparas bilens nuvarande historik som backup. Efteråt läses den in igen för kontroll.
    Skriv bara in service som faktiskt har utförts. Ha batteriladdare ansluten och tändningen på.</p>`, 'Skriv till bilen');
  if (!ok) return;
  const r = await call('car_write', S.car.id, entryId);
  toast(r.verified ? '✓ Skriven och kontrollerad i bilen' : '⚠ Skriven, men hittades inte vid omläsning', 5000);
  await loadCars(S.car.id); readCar();
}

// ------------------------------------------------------------ utforska
$('#btnSgbd').onclick = async () => {
  if (!S.connected) { toast('Anslut först under Bilen live'); return; }
  const r = await call('explore_sgbd', $('#sgbdPattern').value.split(/\s+/).filter(Boolean));
  $('#sgbdList').innerHTML = r.files.map(f => `<button class="ghost small" data-sgbd="${esc(f.replace(/\.(prg|grp)$/i, ''))}">${esc(f)}</button>`).join('') || '<span class="muted">Inga filer matchade</span>';
  $$('[data-sgbd]').forEach(b => b.onclick = () => loadJobs(b.dataset.sgbd));
};
async function loadJobs(sgbd) {
  S.exploreSgbd = sgbd; $('#jobSgbd').textContent = sgbd;
  const r = await call('explore_jobs', sgbd); S.jobs = r.jobs; renderJobs();
}
function renderJobs() {
  let re; try { re = new RegExp($('#jobFilter').value || '.', 'i'); } catch { re = /./; }
  const jobs = (S.jobs || []).filter(j => re.test(j.name));
  $('#jobList').innerHTML = jobs.map(j => `<div class="${j.read ? '' : 'write'}" data-job="${esc(j.name)}" title="${j.read ? 'Läsjobb – klicka för att köra' : 'Skriv/styrjobb – kan inte köras här'}">${j.read ? '▶' : '🔒'} ${esc(j.name)}</div>`).join('') || '<span class="muted">Inga jobb</span>';
  $$('[data-job]').forEach(el => el.onclick = () => runJob(el.dataset.job));
}
$('#jobFilter').oninput = renderJobs;
async function runJob(job) {
  $('#resTitle').textContent = `${S.exploreSgbd} / ${job}`;
  $('#jobResult').textContent = 'Kör…';
  try {
    const r = await call('explore_run', S.exploreSgbd, job, $('#jobArgs').value);
    S.lastResult = r.text; $('#jobResult').textContent = r.text;
  } catch (e) { $('#jobResult').textContent = e.message; }
}
$('#btnSaveRes').onclick = async () => {
  if (!S.lastResult) return;
  const r = await call('save_research', $('#resTitle').textContent, S.lastResult);
  toast('Sparad: ' + r.path);
};

// ---------------------------------------------------------- backup
$('#btnBackup').onclick = async () => {
  const r = await call('backup_zip'); if (r.path) { $('#backupMsg').className = 'msg ok'; $('#backupMsg').textContent = '✓ ' + r.path; }
};
$('#btnPdf').onclick = async () => {
  const r = await call('export_pdf', S.car.id); if (r.path) { $('#pdfMsg').className = 'msg ok'; $('#pdfMsg').textContent = '✓ ' + r.path; }
};
$('#btnOpenData').onclick = () => call('open_data_dir');
$('#btnImport').onclick = async () => {
  const r = await call('import_backup'); if (!r.stats) return;
  const s = r.stats;
  $('#backupMsg').className = 'msg ok';
  $('#backupMsg').textContent = `✓ Importerat: ${s.cars} bilar, ${s.entries} poster, ${s.attachments} bilagor, ${s.files} filer (bara nyare versioner tas in).`;
  await loadCars(S.car?.id); renderHome();
};

// ---------------------------------------------------------- google drive
// Vad märket ska visa: [klass, text, förklaring]. Grönt bara när allt här är uppladdat.
function syncState(d) {
  const last = d.last_sync ? 'Senast synkad ' + d.last_sync : '';
  const err = d.error || S.syncError;
  const waiting = 'Det finns ändringar som inte är uppladdade till Google Drive.';
  if (syncBusy) return ['info', '☁ Synkar…', ''];
  if (S.web && !navigator.onLine) return d.unsynced ? ['warn', '☁ Ej synkad – offline', waiting] : ['off', '☁ Offline', last];
  if (S.web && !d.token_valid) return d.unsynced ? ['warn', '☁ Ej synkad – logga in', waiting + ' Tryck för att logga in igen.'] : ['ok', '☁ Synkad', last];
  if (err) return ['warn', '☁ Ej synkad', err];
  return d.unsynced ? ['warn', '☁ Ej synkad', waiting] : ['ok', '☁ Synkad', last];
}
let syncRender = 0;
async function renderSync() {
  const n = ++syncRender, status = await api.drive_status() || {};
  if (n !== syncRender) return;      // en nyare uppdatering är på väg
  const d = S.drive = status, b = $('#syncBadge'), [cls, label, title] = syncState(d);
  b.hidden = !d.connected;
  b.className = 'badge ' + cls; b.textContent = label; b.title = title;
  $('#btnDriveConnect').hidden = !!d.connected;
  $('#btnDriveSync').hidden = $('#btnDriveDisconnect').hidden = !d.connected;
  let txt = !d.configured ? 'Inte inställt ännu – fyll i Google-inställningarna nedan (se README).'
    : d.connected ? `Inloggad. ${d.last_sync ? 'Senast synkad ' + d.last_sync + '.' : 'Inte synkad än.'}` : 'Inte inloggad.';
  if (d.connected && d.unsynced) txt += ' Det finns ändringar som inte är uppladdade än.';
  if (S.web && d.connected && !navigator.onLine) txt += ' Du är offline.';
  else if (S.web && d.connected && !d.token_valid) txt += ' Tryck Synka nu för att logga in igen (Google kräver det varje timme).';
  if (S.web && !d.connected) txt += ' Tips: på iPhone kan Safari radera webbappars data efter flera veckor utan användning – Drive-synk eller backup skyddar mot det.';
  $('#driveStatus').textContent = txt;
}
async function renderDrive() {
  await renderSync();
  const g = $('#googleForm');
  g.google_web_client_id.value = S.config.google_web_client_id || '';
  g.google_client_id.value = S.config.google_client_id || '';
  g.google_client_secret.value = S.config.google_client_secret || '';
}
let syncTimer = null, syncBusy = false;
function scheduleSync(delay = 4000) {
  if (!S.drive?.connected) return;
  clearTimeout(syncTimer); syncTimer = setTimeout(() => runSync(false), delay);
}
async function runSync(manual) {
  if (syncBusy) return;
  if (manual && S.web && !navigator.onLine) { toast('Du är offline. Prova igen när du har nät.'); return; }
  syncBusy = true;
  const b = $('#syncBadge'); b.hidden = false; b.className = 'badge info'; b.textContent = '☁ Synkar…';
  try {
    const r = manual ? await api.drive_sync() : await (S.web ? api.drive_sync_silent() : api.drive_sync());
    if (r && r.skipped) return;
    if (r && r.ok === false) throw new Error(r.error);
    S.syncError = null;
    const s = r.stats || {};
    if ((s.cars || s.entries || s.attachments || s.snapshots || s.files) && !$('#page-entry').classList.contains('active')) {
      await loadCars(S.car?.id); const p = $('.page.active').id.replace('page-', ''); if (p !== 'live') go(p);
    }
    if (manual) toast('✓ Synkad med Google Drive');
  } catch (e) {
    S.syncError = e.message;
    if (manual) toast('⚠ ' + e.message, 6000);
  } finally {
    syncBusy = false; await renderDrive();
    // Något ändrades medan synken pågick: ta det i en ny omgång
    if (S.drive.unsynced && S.drive.token_valid && navigator.onLine && !S.syncError) scheduleSync();
  }
}
$('#btnDriveConnect').onclick = async () => {
  if (!S.web) toast('Ett webbläsarfönster öppnas för inloggning hos Google…', 6000);
  const r = await call('drive_connect'); if (r) { toast('✓ Inloggad och synkad'); await loadCars(S.car?.id); go('backup'); }
  await renderDrive();
};
$('#btnDriveSync').onclick = () => runSync(true);
$('#syncBadge').onclick = () => runSync(true);
$('#btnDriveDisconnect').onclick = async () => {
  if (!await modal('Logga ut från Google Drive?', '<p>Serviceboken finns kvar både här och i Drive, men synkas inte längre från den här enheten.</p>', 'Logga ut')) return;
  await call('drive_disconnect'); await renderDrive();
};
$('#googleForm').onsubmit = async e => {
  e.preventDefault(); const f = e.target;
  const cfg = { google_web_client_id: f.google_web_client_id.value };
  if (!S.web) Object.assign(cfg, { google_client_id: f.google_client_id.value, google_client_secret: f.google_client_secret.value });
  S.config = { ...S.config, ...(await call('save_config', cfg)) }; toast('✓ Google-inställningar sparade'); renderDrive();
};
window.addEventListener('online', () => { if (api) renderSync(); scheduleSync(1000); });
window.addEventListener('offline', () => { if (api) renderSync(); });
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') scheduleSync(500); });

function backupReminder() {
  if (!S.web || S.drive?.connected || !S.entries.length) return;
  const last = S.lastBackup ? new Date(S.lastBackup) : null;
  if (!last || Date.now() - last > 30 * 864e5) {
    if (sessionStorage.sbRemind) return; sessionStorage.sbRemind = 1;
    toast('💾 Det var länge sedan du tog backup. Slå på Google Drive-synk eller gör en backup under Synk & backup.', 7000);
  }
}

// ------------------------------------------------------- bilinställningar
function opt(v, t, sel) { return `<option value="${esc(v ?? '')}" ${String(sel ?? '') === String(v ?? '') ? 'selected' : ''}>${esc(t)}</option>`; }
function renderCarForm(car = S.car) {
  const f = $('#carForm'), L = S.lists;
  $('#carTitle').textContent = car.id ? car.name : 'Ny bil';
  f.name.value = car.name || ''; f.vin.value = car.vin || ''; f.model.value = car.model || '';
  f.year.value = car.year || ''; f.mileage.value = car.mileage || '';
  f.regnr.value = car.regnr || ''; f.next_inspection.value = car.next_inspection || '';
  $('#regForm').biluppgifter_api_key.value = S.config.biluppgifter_api_key || '';
  // Chassin grupperade per serie, med produktionsår
  const groups = {};
  L.chassis.forEach(c => { const g = c.series ? (/^\d$/.test(c.series) ? `${c.series}-serie` : c.series) : 'Övrigt'; (groups[g] = groups[g] || []).push(c); });
  f.chassis.innerHTML = opt('', '– välj –', car.chassis) + Object.entries(groups).map(([g, cs]) =>
    `<optgroup label="${esc(g)}">${cs.map(c => opt(c.code, `${c.show || c.code} · ${c.desc}${yearsText(c) ? ' (' + yearsText(c) + ')' : ''}`, car.chassis)).join('')}</optgroup>`).join('');
  f.paint_code.value = car.paint_code || '';
  f.dataset.paintName = car.paint_name || '';
  showPaintInfo();
  f.dataset.body = car.body || 'sedan';
  f.profile.innerHTML = L.profiles.map(p => opt(p.id, p.name, car.profile)).join('');
  $('#vinInfo').textContent = '';
  f.dataset.id = car.id || '';
  updatePreview();
  const cf = $('#cfgForm'); cf.ediabas_dir.value = S.config.ediabas_dir || ''; cf.python32.value = S.config.python32 || '';
}
function formCar() {
  const f = $('#carForm');
  const typed = f.paint_code.value.trim().toUpperCase();
  const code = /^[A-Z0-9]{1,4}$/.test(typed) ? typed : null;   // ett halvskrivet namn sparas inte som kod
  const p = S.lists.paints.find(x => x.code === code);
  const cur = S.cars.find(x => x.id === idOf(f.dataset.id));
  // Okänd kod eller ingen kod: behåll färgnamnet bilen redan har (t.ex. "Svart metallic" från registret)
  const keepName = !p && (!code || code === cur?.paint_code) ? (f.dataset.paintName || null) : null;
  return { id: idOf(f.dataset.id), name: f.name.value, vin: f.vin.value, chassis: f.chassis.value,
    model: f.model.value, year: Number(f.year.value) || null, body: f.dataset.body, paint_code: code,
    paint_name: p ? p.name : keepName, paint_hex: p ? p.hex : (cur?.paint_hex || null), profile: f.profile.value || null, mileage: Number(f.mileage.value) || null,
    regnr: f.regnr.value.trim() || null, next_inspection: f.next_inspection.value || null };
}
function updatePreview() {
  const cur = S.cars.find(x => x.id === formCar().id);
  $('#carPreview').innerHTML = carImageHtml(cur || {});
  $('#photoCredit').textContent = cur?.photo_url ? (cur.photo_credit || '') : '';
}
// ------------------------------------------------- modellförslag
const yearsText = c => c.years?.[0] ? `${c.years[0]}–${c.years[1] || 'idag'}` : '';
function modelSuggestions(raw) {
  const q = raw.toLowerCase().trim();
  if (q.length < 2) return [];
  const code = (q.match(/\b([efg]\d{2}(?:\/\d)?)/) || [])[1];
  const xz = q.match(/\b([xz])\s?(\d)\b/);
  const m = q.match(/\bm\s?([1-8])\b/);
  const num = q.match(/\b([1-8])(?:\d{2})?\s?(?:[a-z]{1,3})?\b|\b([1-8])[\s-]*serie/);
  const series = xz ? (xz[1] + xz[2]).toUpperCase() : m ? m[1] : num ? (num[1] || num[2]) : null;
  const yearM = q.match(/\b(19[5-9]\d|20[0-4]\d)\b/), year = yearM ? +yearM[1] : null;
  const body = /touring|kombi|herrgård/.test(q) ? 'touring' : /cab|cabriolet|roadster/.test(q) ? 'cab' : /coup[eé]/.test(q) ? 'coup'
    : /compact/.test(q) ? 'compact' : /\bgt\b|gran turismo/.test(q) ? 'gran turismo' : /sedan/.test(q) ? 'sedan' : null;
  const out = [];
  for (const c of S.lists.chassis) {
    if (c.code === 'Annan') continue;
    let s = 0;
    const show = (c.show || c.code).toLowerCase(), desc = c.desc.toLowerCase();
    if (code) { if (show === code || c.code.toLowerCase() === code) s += 120; else if (show.startsWith(code)) s += 90; else continue; }
    if (series) {
      const cs = c.series || '';
      if (cs === series || (m && cs === 'M' + m[1])) s += 50;
      else if (!code) continue;
    }
    if (!code && !series) { if (desc.includes(q)) s += 30; else continue; }
    if (body) s += (desc.includes(body) || (body === 'cab' && /cabriolet|roadster/.test(desc))) ? 25 : -15;
    if (m && c.series === 'M' + m[1]) s += 20;
    if (year && c.years?.[0]) s += (year >= c.years[0] && year <= (c.years[1] || 2100)) ? 40 : -30;
    out.push([s, c]);
  }
  return out.sort((a, b) => b[0] - a[0] || (a[1].years?.[0] || 0) - (b[1].years?.[0] || 0)).slice(0, 10).map(x => x[1]);
}
// Behåll det användaren skrev om det ser ut som en modellbeteckning (325i, 530d xDrive, M3), annars chassits beskrivning
function modelText(raw, c) {
  const q = raw.replace(/\b(19[5-9]\d|20[0-4]\d)\b/g, '').replace(/\s{2,}/g, ' ').trim();
  if (/\b(?:[1-8]\d{2}[a-z]{0,3}|m[1-8]|x[1-7]|z[1-8])\b/i.test(q) && !/^[efg]\d{2}$/i.test(q)) {
    const fixed = q.replace(/\b([1-8]\d{2})([a-z]{0,3})\b/gi, (_, n, l) => n + l.toLowerCase())
      .replace(/\b(m|x|z)([1-8])\b/gi, (_, l, n) => l.toUpperCase() + n)
      .replace(/\b(touring|sedan|coupé|coupe|cabriolet|compact|xdrive|sdrive)\b/gi, w => ({ xdrive: 'xDrive', sdrive: 'sDrive' })[w.toLowerCase()] || w[0].toUpperCase() + w.slice(1).toLowerCase());
    return /touring|sedan|coup|cabriolet|compact|roadster|gran/i.test(fixed) || !/touring|cabriolet|coupé|compact/i.test(c.desc) || c.desc.includes('/')
      ? fixed : `${fixed} ${c.desc.replace(/^\d-serie\s*/, '')}`;
  }
  return c.desc;
}
// ------------------------------------------------- färgkoder
function showPaintInfo() {
  const f = $('#carForm'), code = f.paint_code.value.trim().toUpperCase();
  const p = S.lists.paints.find(x => x.code === code);
  $('#paintInfo').innerHTML = p ? `<span class="swatch" style="background:${p.hex}"></span>${esc(p.name)}`
    : code && !/^[A-Z0-9]{1,4}$/.test(code) ? '<span class="muted">Välj en färg i listan</span>'
    : code ? `<span class="muted">Okänd kod – sparas ändå${f.dataset.paintName ? ' (' + esc(f.dataset.paintName) + ')' : ''}</span>`
    : (f.dataset.paintName ? `<span class="muted">${esc(f.dataset.paintName)} (ingen kod)</span>` : '');
}
function paintSuggestions(raw) {
  const q = raw.trim().toLowerCase(); if (!q) return [];
  const out = [];
  for (const p of S.lists.paints) {
    const c = p.code.toLowerCase(), n = p.name.toLowerCase();
    let s = c === q ? 200 : c.startsWith(q) ? 120 : 0;
    if (!s && q.length >= 3 && n.includes(q)) s = n.split(/\s+/).some(w => w.startsWith(q)) ? 80 : 50;
    if (s) out.push([s, p]);
  }
  return out.sort((a, b) => b[0] - a[0] || a[1].code.localeCompare(b[1].code, 'sv', { numeric: true })).slice(0, 12).map(x => x[1]);
}
let pIdx = -1, pList = [];
function renderPaintSuggest() {
  const box = $('#paintSuggest');
  pList = paintSuggestions($('#carForm').paint_code.value);
  box.hidden = !pList.length;
  box.innerHTML = pList.map((p, i) => `<div data-i="${i}" class="${i === pIdx ? 'on' : ''}"><span class="swatch" style="background:${p.hex}"></span><b>${esc(p.code)}</b><span>${esc(p.name)}</span></div>`).join('');
  $$('#paintSuggest div').forEach(d => d.onmousedown = e => { e.preventDefault(); pickPaint(+d.dataset.i); });
}
function pickPaint(i) {
  const p = pList[i]; if (!p) return;
  const f = $('#carForm'); f.paint_code.value = p.code; f.dataset.paintName = p.name;
  $('#paintSuggest').hidden = true; pIdx = -1; showPaintInfo();
}
{
  const pc = $('#carForm').paint_code;
  pc.addEventListener('input', () => { pIdx = -1; renderPaintSuggest(); showPaintInfo(); });
  pc.addEventListener('focus', renderPaintSuggest);
  pc.addEventListener('blur', () => setTimeout(() => { $('#paintSuggest').hidden = true; }, 150));
  pc.addEventListener('keydown', e => {
    if ($('#paintSuggest').hidden) return;
    if (e.key === 'ArrowDown') { pIdx = Math.min(pIdx + 1, pList.length - 1); renderPaintSuggest(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { pIdx = Math.max(pIdx - 1, 0); renderPaintSuggest(); e.preventDefault(); }
    else if (e.key === 'Enter' && pIdx >= 0) { pickPaint(pIdx); e.preventDefault(); }
    else if (e.key === 'Escape') $('#paintSuggest').hidden = true;
  });
}

let sugIdx = -1, sugList = [];
function renderSuggest() {
  const box = $('#modelSuggest'), inp = $('#carForm').model;
  sugList = modelSuggestions(inp.value);
  box.hidden = !sugList.length;
  box.innerHTML = sugList.map((c, i) => `<div data-i="${i}" class="${i === sugIdx ? 'on' : ''}"><b>${esc(c.show || c.code)}</b><span>${esc(c.desc)}</span><span class="yrs">${yearsText(c)}${c.profile ? ' · 🔌' : ''}</span></div>`).join('');
  $$('#modelSuggest div').forEach(d => d.onmousedown = e => { e.preventDefault(); pickSuggest(+d.dataset.i); });
}
function pickSuggest(i) {
  const c = sugList[i]; if (!c) return;
  const f = $('#carForm'), typed = f.model.value;
  f.chassis.value = c.code; f.dataset.body = c.body; f.profile.value = c.profile ?? '';
  f.model.value = modelText(typed, c);
  const y = typed.match(/\b(19[5-9]\d|20[0-4]\d)\b/);
  if (y && !f.year.value) f.year.value = y[1];
  $('#modelSuggest').hidden = true; sugIdx = -1;
  toast(`Chassi ${c.show || c.code} (${c.desc}${yearsText(c) ? ', ' + yearsText(c) : ''}) valt – tryck Spara bil`);
}
$('#carForm').model.addEventListener('input', () => { sugIdx = -1; renderSuggest(); });
$('#carForm').model.addEventListener('focus', renderSuggest);
$('#carForm').model.addEventListener('blur', () => setTimeout(() => { $('#modelSuggest').hidden = true; }, 150));
$('#carForm').model.addEventListener('keydown', e => {
  if ($('#modelSuggest').hidden) return;
  if (e.key === 'ArrowDown') { sugIdx = Math.min(sugIdx + 1, sugList.length - 1); renderSuggest(); e.preventDefault(); }
  else if (e.key === 'ArrowUp') { sugIdx = Math.max(sugIdx - 1, 0); renderSuggest(); e.preventDefault(); }
  else if (e.key === 'Enter' && sugIdx >= 0) { pickSuggest(sugIdx); e.preventDefault(); }
  else if (e.key === 'Escape') $('#modelSuggest').hidden = true;
});

$('#carForm').chassis.onchange = e => {
  const c = S.lists.chassis.find(x => x.code === e.target.value); if (!c) return;
  const f = $('#carForm'); f.dataset.body = c.body; f.profile.value = c.profile ?? '';
  if (!f.model.value && c.code !== 'Annan') f.model.value = c.desc;
};
$('#btnDecode').onclick = async () => {
  const f = $('#carForm'), d = await call('decode_vin', f.vin.value);
  // Tre källor: själva VIN-numret, det programmet har lärt sig om typnyckeln, och registeruppgifterna för bilen
  const cur = S.cars.find(x => x.id === idOf(f.dataset.id));
  const reg = cur?.vehicle_info && (!cur.vehicle_info.vin || cur.vehicle_info.vin === d.vin) ? cur.vehicle_info : null;
  const rows = [];
  if (d.valid) {
    rows.push(['Tillverkare', d.manufacturer], ['Typnyckel (pos 4–7)', d.type_key], ['Serienummer', d.serial],
      ['Årsmodell', d.year || 'kodas inte (europeiskt VIN)']);
    if (d.source) rows.push(['Chassi', d.chassis ? `${d.chassis}${d.chassis_desc ? ' · ' + d.chassis_desc : ''}` : null], ['Modell', d.model],
      ['Drivmedel', d.fuel], ['Effekt', d.power_hp ? d.power_hp + ' hk' : null], ['Växellåda', d.gearbox], ['Drivning', d.drive]);
  }
  const okColor = PasteParser.VALID.color.test(String(reg?.color || '').trim()) ? reg.color : null;
  if (reg) rows.push(['Färg (registret)', [reg.paint_code, okColor].filter(Boolean).join(' ') || null],
    ['Modellår (registret)', reg.model_year || reg.vehicle_year], ['Modell (registret)', reg.model_name || reg.model]);
  const form = { chassis: f.chassis.value, model: f.model.value, year: f.year.value, paint_code: f.paint_code.value };
  const filled = [];
  const set = (field, val, label) => { if (val && !form[field]) { f[field].value = val; filled.push(label); } };
  if (d.chassis && !form.chassis) { f.chassis.value = d.chassis; f.chassis.onchange({ target: f.chassis }); filled.push('chassi'); }
  const defModel = S.lists.chassis.find(x => x.code === f.chassis.value)?.desc;
  const model = reg?.model_name || reg?.model || d.model;
  if (model && (!form.model || form.model === defModel || f.model.value === defModel)) { f.model.value = model; filled.push('modell'); }
  set('year', d.year || reg?.model_year || reg?.vehicle_year, 'årsmodell');
  const code = String(reg?.paint_code || '').toUpperCase();
  if (code && S.lists.paints.some(p => p.code === code)) { set('paint_code', code, 'färg'); showPaintInfo(); }
  if (!d.chassis && d.body) f.dataset.body = d.body;
  $('#vinInfo').className = 'msg ' + (d.valid ? 'ok' : 'err');
  $('#vinInfo').innerHTML = (rows.length ? `<table>${rows.filter(r => r[1]).map(([k, v]) => `<tr><td class="muted">${k}</td><td><b>${esc(v)}</b></td></tr>`).join('')}</table>` : '')
    + (d.warnings.length ? '<div class="muted">' + d.warnings.map(esc).join('<br>') + '</div>' : '')
    + (filled.length ? `<div>✓ Ifyllt: ${filled.join(', ')} – tryck <b>Spara bil</b>.</div>` : '')
    + (d.valid && !d.source && !reg ? '<div class="muted">Ett VIN säger inte vilket chassi eller vilken modell det är. Klistra in uppgifter från Biluppgifter eller läs bilen via ENET, så kommer programmet ihåg typnyckeln till nästa gång.</div>' : '');
};
$('#carForm').onsubmit = async e => {
  e.preventDefault();
  const saved = await call('save_car', formCar());
  await loadCars(saved.id); renderCarForm(); toast('✓ Bilen sparad');
};
$('#btnNewCar').onclick = () => renderCarForm({ body: 'sedan', paint_hex: '#3a4a5c', profile: null });
$('#btnDeleteCar').onclick = async () => {
  const c = formCar(); if (!c.id) return;
  if (S.cars.length < 2) { toast('Det måste finnas minst en bil'); return; }
  if (!await modal('Ta bort bil?', `<p><b>${esc(c.name)}</b> med alla servicer och bilagor tas bort permanent. Ta en backup först.</p>`, 'Ta bort')) return;
  await call('delete_car', c.id); S.car = null; await loadCars(); go('home');
};
$('#btnFindPhoto').onclick = async () => {
  const id = formCar().id; if (!id) { toast('Spara bilen först'); return; }
  await call('save_car', formCar());
  $('#photoResults').innerHTML = '<span class="muted">Söker bilder på Wikimedia Commons…</span>';
  try {
    const r = await call('find_car_photos', id);
    $('#photoResults').innerHTML = r.photos.map((p, i) => `<img src="${p.thumb}" data-i="${i}" title="${esc(p.title)} – ${esc(p.artist)} · ${esc(p.license)}">`).join('')
      + '<small class="muted" style="grid-column:1/-1">Klicka på en bild för att välja den. Bilderna är fritt licensierade från Wikimedia Commons.</small>';
    $$('#photoResults img').forEach(img => img.onclick = async () => {
      img.style.opacity = .4;
      await call('choose_car_photo', id, r.photos[Number(img.dataset.i)]);
      $('#photoResults').innerHTML = ''; await loadCars(id); renderCarForm(); toast('✓ Bild vald');
    });
  } catch (e) { $('#photoResults').innerHTML = ''; }
};
$('#btnPhoto').onclick = () => $('#photoInput').click();
$('#photoInput').onchange = async e => {
  const f = e.target.files[0]; if (!f) return; const id = formCar().id;
  if (!id) { toast('Spara bilen först'); return; }
  await call('set_car_photo', id, f.name, await readFileB64(f)); e.target.value = '';
  await loadCars(id); renderCarForm(); toast('✓ Foto sparat');
};
$('#btnPhotoRemove').onclick = async () => {
  const id = formCar().id; if (!id) return;
  await call('set_car_photo', id, '', null); await loadCars(id); renderCarForm();
};
$('#cfgForm').onsubmit = async e => {
  e.preventDefault(); const f = e.target;
  S.config = { ...S.config, ...(await call('save_config', { ediabas_dir: f.ediabas_dir.value, python32: f.python32.value })) }; toast('✓ Inställningar sparade');
};

// ------------------------------------------------- besiktning & register
function addMonths(iso, n) { const d = new Date(iso + 'T12:00:00'); d.setMonth(d.getMonth() + n); return d.toISOString().slice(0, 10); }
function nextInspection(c) {
  if (c.next_inspection) return { date: c.next_inspection, how: c.vehicle_info?.inspection_valid_until === c.next_inspection ? 'enligt registret' : 'inlagt av dig' };
  const last = S.entries.filter(e => e.types.includes('Besiktning')).map(e => e.date).sort().pop();
  if (last) return { date: addMonths(last, 14), how: 'beräknat: senaste besiktning + 14 månader (vanligt för bilar äldre än 5 år – kontrollera)' };
  return null;
}
// "Besiktigad2025-11-28" -> "Besiktigad"; visar händelsetypen bara om texten inte redan säger samma sak
function histLabel(h) {
  const t = PasteParser.cleanText(h.text || '');
  const stem = (h.kind || '').toLowerCase().slice(0, 5);
  if (!t) return h.kind ? h.kind[0].toUpperCase() + h.kind.slice(1) : '';
  return stem && !t.toLowerCase().includes(stem) && !t.toLowerCase().includes(stem.slice(0, 4)) ? `${h.kind} – ${t}` : t;
}
// En händelse i registerhistoriken. Strukturerade händelser (rubrik + beskrivning) visas med resultatmärkning.
function regHistItem(h) {
  if (h.title && !/^[a-zåäö]+$/i.test(h.title)) return '';   // skräp från äldre inklistring (t.ex. diagramtext)
  const date = h.approx_month ? h.date.slice(0, 7) : h.date;
  if (!h.title) return `<li><b>${esc(date)}</b><span>${esc(histLabel(h))}${h.meter ? ' · ' + fmtKm(h.meter) : ''}</span></li>`;
  const bad = h.result && /ej godkänd|underkänd|körförbud/.test(h.result);
  const badge = h.result ? ` <span class="badge ${bad ? 'bad' : 'ok'}">${esc(h.result[0].toUpperCase() + h.result.slice(1))}</span>` : '';
  const desc = (h.text || '').replace(/^(ej\s+godkänd|underkänd|godkänd\s+med\s+anmärkning|godkänd)\s*/i, '');
  const title = h.kind === 'påställd' ? 'Påställd' : h.kind === 'avställd' ? 'Avställd' : h.title[0].toUpperCase() + h.title.slice(1);
  return `<li><b>${esc(date)}</b><span><b>${esc(title)}</b>${badge}<br><span class="muted">${esc(desc[0] ? desc[0].toUpperCase() + desc.slice(1) : '')}</span></span></li>`;
}
function renderReg() {
  const c = S.car, box = $('#regCard'); if (!c) return;
  const v = c.vehicle_info || null, nx = nextInspection(c), reg = c.regnr;
  let due = '<div class="due"><span class="muted">Nästa besiktning</span><b>–</b><small class="muted">Lägg in under Bil, eller hämta från registret</small></div>';
  if (nx) {
    const days = Math.round((new Date(nx.date + 'T12:00:00') - new Date()) / 864e5);
    const cls = days < 0 ? 'bad' : days <= 30 ? 'warn' : 'ok';
    const txt = days < 0 ? `${-days} dagar sedan!` : days === 0 ? 'idag' : `om ${days} dagar`;
    due = `<div class="due"><span class="muted">Nästa besiktning senast</span><b>${esc(nx.date)} <span class="badge ${cls === 'bad' ? 'warn' : cls}" style="${cls === 'bad' ? 'background:rgba(214,69,69,.15);color:var(--bad)' : ''}">${txt}</span></b>
      <small class="muted">${esc(nx.how)}${v?.next_inspection_from && v?.next_inspection_to ? ` · besiktningsperiod ${esc(v.next_inspection_from)} – ${esc(v.next_inspection_to)}` : ''}</small></div>`;
    if (days <= 30 && !sessionStorage['insp' + c.id]) { sessionStorage['insp' + c.id] = 1; setTimeout(() => toast(`🔧 Besiktning ${days < 0 ? 'är försenad' : txt} (${nx.date})`, 6000), 600); }
  }
  const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
  const facts = v ? [['Senaste besiktning', v.latest_inspection ? v.latest_inspection + (v.latest_result ? ' – ' + cap(v.latest_result) : '') : null],
    ['Besiktningsstation', v.latest_station], ['Mätarställning vid besiktning', v.meter != null ? fmtKm(v.meter) : null],
    ['Besiktningar', v.inspections_count ? `${v.inspections_count} st${v.inspections_failed ? `, ${v.inspections_failed} ej godkänd` : ''}` : null],
    ['Status', v.status], ['Antal ägare', v.number_of_owners], ['Ägarbyten', v.owner_changes], ['Senaste ägarbyte', v.latest_owner_change],
    ['Tillverkad', v.manufactured], ['Senaste annons', v.last_ad ? `${v.last_ad.date}: ${Number(v.last_ad.price).toLocaleString('sv-SE')} kr${v.last_ad.meter ? ', ' + fmtKm(v.last_ad.meter) : ''}` : null],
    ['I trafik första gången', v.first_registered], ['I Sverige sedan', v.first_on_swedish_roads],
    ['Importerad', v.imported == null ? null : (v.imported ? 'Ja' : 'Nej')], ['Leasing', v.leasing == null ? null : (v.leasing ? 'Ja' : 'Nej')],
    ['Fordonsskatt', v.tax != null ? `${v.tax} kr/år${v.tax_month ? ' (' + v.tax_month + ')' : ''}` : null]]
    .filter(f => f[1] != null && f[1] !== '') : [];
  const hist = v?.history || [];
  const isMobile = /iPhone|iPad|Android/i.test(navigator.userAgent);
  const sms = reg ? (/iPhone|iPad/i.test(navigator.userAgent) ? `sms:71640&body=${reg}` : `sms:71640?body=${reg}`) : '';
  box.innerHTML = `<h2>Besiktning & fordonsregister</h2>
    <div class="reg-top">${reg ? `<span class="plate">${esc(reg.replace(/^([A-ZÅÄÖ]{3})(\w{3})$/, '$1 $2'))}</span>` : ''}${due}</div>
    ${v?.warning ? `<div class="msg err">${esc(v.warning)}</div>` : ''}
    <div class="fold-head fold-link" data-fold="regdetails" data-fold-default="${v || !reg ? 'closed' : 'open'}">${v ? 'Visa registeruppgifter, historik och genvägar' : 'Hämta eller klistra in registeruppgifter'}</div>
    <div data-fold-body="regdetails">
    ${facts.length ? `<div class="reg-facts">${facts.map(([k, x]) => `<div><span>${k}</span><b>${esc(x)}</b></div>`).join('')}</div>
      <small class="muted">Från ${esc(v.source)}, hämtat ${esc((v.fetched_at || '').replace('T', ' ').slice(0, 16))}</small>` : ''}
    ${hist.length ? `<details style="margin-top:10px"><summary>Historik i registret (${v.history.length})</summary><ul class="hist">
      ${hist.map(regHistItem).join('')}</ul></details>` : ''}
    <div class="reg-links">
      ${!reg ? '<a class="ghost small" href="#" data-goto="car" style="padding:7px 12px;border:1px solid var(--line);border-radius:9px">➕ Lägg till registreringsnummer</a>' : ''}
      ${reg && S.config.biluppgifter_api_key ? '<button class="primary small" id="btnRegFetch">🔄 Hämta från registret</button>' : ''}
      <button class="${S.config.biluppgifter_api_key ? 'ghost' : 'primary'} small" id="btnRegPaste">📋 Klistra in fordonsuppgifter</button>
      ${v ? '<button class="ghost small" id="btnRegImport">Importera besiktningar till serviceboken</button>' : ''}
      ${reg ? `<a class="ghost small" target="_blank" rel="noopener" href="https://www.transportstyrelsen.se/sv/vagtrafik/fordon/fordons-agaruppgift/sok-fordons-och-agaruppgifter/" style="padding:7px 12px;border:1px solid var(--line);border-radius:9px">Transportstyrelsen ↗</a>
        <a class="ghost small" target="_blank" rel="noopener" href="https://biluppgifter.se/fordon/${encodeURIComponent(reg)}" style="padding:7px 12px;border:1px solid var(--line);border-radius:9px">Biluppgifter ↗</a>
        ${isMobile ? `<a class="ghost small" href="${sms}" style="padding:7px 12px;border:1px solid var(--line);border-radius:9px">SMS till 71640</a>` : ''}
        <button class="ghost small" id="btnRegCopy">📋 Kopiera reg.nr</button>` : ''}
    </div></div>`;
  applyFolds(box);
  const f = $('#btnRegFetch'); if (f) f.onclick = async () => {
    f.disabled = true; f.textContent = 'Hämtar…';
    try { const saved = await call('fetch_vehicle_data', c.id); await loadCars(c.id); toast('✓ Registeruppgifter hämtade' + filledText(saved), 6000); renderHome(); }
    catch { f.disabled = false; f.textContent = '🔄 Hämta från registret'; }
  };
  const im = $('#btnRegImport'); if (im) im.onclick = async () => {
    const r = await call('import_inspections', c.id); await loadCars(c.id); renderHome();
    toast(r.imported ? `✓ ${r.imported} besiktningar lades till i serviceboken` : 'Alla besiktningar från registret finns redan i serviceboken');
  };
  $('#btnRegPaste').onclick = () => pasteVehicleInfo(c);
  const cp = $('#btnRegCopy'); if (cp) cp.onclick = async () => {
    try { await navigator.clipboard.writeText(reg); toast('Kopierat: ' + reg); } catch { toast(reg); }
  };
}
const PASTE_LABELS = { latest_inspection: 'Senaste besiktning', inspection_valid_until: 'Nästa besiktning senast',
  next_inspection_from: 'Besiktningsperiod från', next_inspection_to: 'Besiktningsperiod till', meter: 'Mätarställning',
  number_of_owners: 'Antal ägare', latest_owner_change: 'Senaste ägarbyte', first_registered: 'I trafik första gången',
  first_on_swedish_roads: 'I Sverige sedan', tax: 'Fordonsskatt', status: 'Status', regnr: 'Registreringsnummer',
  vin: 'VIN / chassinummer', model_year: 'Modellår', vehicle_year: 'Fordonsår', color: 'Färg',
  paint_code: 'Färgkod', make: 'Märke', model_name: 'Modell', fuel: 'Drivmedel', power_hp: 'Effekt (hk)', power_kw: 'Effekt (kW)',
  gearbox: 'Växellåda', body_type: 'Kaross', drive: 'Drivning',
  latest_result: 'Senaste resultat', latest_station: 'Besiktningsstation', inspections_count: 'Antal besiktningar',
  inspections_failed: 'Varav ej godkända', owner_changes: 'Ägarbyten', manufactured: 'Tillverkad', last_ad: 'Senaste annons' };
const FILLED_SV = { vin: 'VIN', regnr: 'reg.nr', model: 'modell', year: 'årsmodell', paint_code: 'färgkod', paint_name: 'färg', body: 'kaross' };
const filledText = saved => saved?.filled?.length ? ` · Ifyllt i Min bil: ${saved.filled.map(k => FILLED_SV[k] || k).join(', ')}` : '';
async function pasteVehicleInfo(c) {
  const html = `<ol class="muted" style="margin:0 0 10px 18px;padding:0">
      <li>Öppna bilens sida hos <b>Biluppgifter</b> eller <b>Transportstyrelsen</b> (eller sms-svaret från 71640).</li>
      <li>Markera allt (Ctrl+A / <i>Markera alla</i>) och kopiera.</li>
      <li>Klistra in här nedanför.</li></ol>
    <textarea id="pasteText" class="paste-box" placeholder="Klistra in texten här…"></textarea>
    ${navigator.clipboard?.readText ? '<button type="button" class="ghost small" id="pasteFromClip" style="margin-top:6px">📋 Klistra in från urklipp</button>' : ''}
    <div id="pastePreview" class="paste-preview msg"></div>`;
  let parsed = null;
  const p = modal('Klistra in fordonsuppgifter', html, 'Spara uppgifterna');
  const ta = $('#pasteText'), pv = $('#pastePreview');
  const update = () => {
    parsed = ta.value.trim() ? PasteParser.parse(ta.value) : null;
    const inf = parsed?.info || {}, keys = Object.keys(PASTE_LABELS).filter(k => inf[k] != null);
    const fmt = (k, v) => k === 'meter' ? fmtKm(v) : k === 'tax' ? v + ' kr'
      : k === 'last_ad' ? `${v.date}: ${Number(v.price).toLocaleString('sv-SE')} kr${v.meter ? ', ' + fmtKm(v.meter) : ''}` : v;
    pv.innerHTML = !parsed ? '' : keys.length || inf.history
      ? `<b>Hittade:</b><table>${keys.map(k => `<tr><td>${PASTE_LABELS[k]}</td><td><b>${esc(fmt(k, inf[k]))}</b></td></tr>`).join('')}
         ${inf.history ? `<tr><td>Historik</td><td><b>${inf.history.length} händelser</b> (${esc([...new Set(inf.history.map(h => h.kind))].join(', '))})</td></tr>` : ''}</table>
         ${inf.regnr && c.regnr && inf.regnr !== c.regnr ? `<div class="msg err">⚠ Texten gäller ${esc(inf.regnr)}, men bilen har ${esc(c.regnr)}.</div>` : ''}
         ${inf.vin && c.vin && inf.vin !== c.vin ? `<div class="msg err">⚠ VIN i texten (${esc(inf.vin)}) skiljer sig från bilens sparade VIN (${esc(c.vin)}).</div>` : ''}`
      : '<span class="err">Hittade inga fordonsuppgifter i texten. Kopiera hela sidan och försök igen.</span>';
  };
  ta.addEventListener('input', update); ta.focus();
  const clip = $('#pasteFromClip');
  if (clip) clip.onclick = async () => { try { ta.value = await navigator.clipboard.readText(); update(); } catch { toast('Tillåt urklipp, eller håll fingret i rutan och välj Klistra in'); } };
  if (!await p) return;
  const inf = parsed?.info;
  if (!inf || !Object.keys(inf).some(k => k !== 'regnr')) { toast('Inga uppgifter att spara'); return; }
  if (inf.regnr && c.regnr && inf.regnr !== c.regnr &&
      !await modal('Fel bil?', `<p>Texten gäller <b>${esc(inf.regnr)}</b> men bilen har registreringsnummer <b>${esc(c.regnr)}</b>. Spara ändå?</p>`, 'Spara ändå')) return;
  const old = c.vehicle_info || {}, { regnr, history, ...fields } = inf;
  // Inklistrad strukturerad historik (från Biluppgifter) är komplett – den ersätter den gamla. Annars slås de ihop.
  const hist = history?.some(h => h.title) ? history : [...(history || []), ...(old.history || [])];
  const seen = new Set();
  const info = { ...old, ...fields, source: 'Inklistrat (Biluppgifter/Transportstyrelsen)', fetched_at: new Date().toISOString().slice(0, 16).replace('T', ' '),
    history: hist.filter(h => { const k = h.date + h.kind; if (seen.has(k)) return false; seen.add(k); return true; }).sort((a, b) => b.date.localeCompare(a.date)) };
  delete info.warning;
  // Uppdatera bilens egna uppgifter: tomma fält fylls i, avvikande VIN frågar vi om
  const carUpd = {};
  if (!c.regnr && regnr) carUpd.regnr = regnr;
  if (fields.vin && fields.vin !== c.vin) {
    if (!c.vin) carUpd.vin = fields.vin;
    else if (await modal('Annat VIN i registret', `<p>Registret anger VIN <b>${esc(fields.vin)}</b>, men bilen har <b>${esc(c.vin)}</b> sparat.</p>
        <p class="muted">Om du har skrivit in VIN för hand kan det vara felskrivet. Om du har läst det från bilen via ENET stämmer bilens oftast.</p>`,
        'Använd registrets VIN', 'Behåll nuvarande')) carUpd.vin = fields.vin;
  }
  if (!c.year && (fields.model_year || fields.vehicle_year)) carUpd.year = fields.model_year || fields.vehicle_year;
  if (Object.keys(carUpd).length) await call('save_car', { ...c, ...carUpd });
  const saved = await call('set_vehicle_info', c.id, info);
  await loadCars(c.id); renderHome();
  toast(`✓ Sparade ${Object.keys(fields).length} uppgifter${history ? ` och ${history.length} historikhändelser` : ''}${filledText(saved)}`, 6000);
}

$('#regForm').onsubmit = async e => {
  e.preventDefault();
  S.config = { ...S.config, ...(await call('save_config', { biluppgifter_api_key: e.target.biluppgifter_api_key.value })) };
  toast('✓ API-nyckel sparad');
};

// ---------------------------------------------------------------- tema
function applyTheme(t) { document.documentElement.classList.toggle('dark', t === 'dark'); localStorage.theme = t; }
$('#themeBtn').onclick = () => applyTheme(document.documentElement.classList.contains('dark') ? 'light' : 'dark');
applyTheme(localStorage.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));

// ---------------------------------------------------------------- start
async function firstRunWeb() {
  // Ny telefon: hämta från Drive först, så att det inte blir en dubblettbil
  const cars = await api.list_cars();
  if (cars.length || S.drive.connected) return;
  const fromDrive = await modal('Välkommen till Servicebok',
    `<p>Har du redan en servicebok på datorn? Logga in på Google Drive så hämtas allt hit.</p>
     <p class="muted">Du kan också börja från början och koppla Drive senare under Synk & backup.</p>`, 'Hämta från Google Drive', 'Börja från början');
  if (fromDrive) {
    if (!S.config.google_web_client_id) { toast('Fyll först i Google webbklient-ID under Synk & backup'); return; }
    await api.drive_connect();
  }
}

let started = false;
async function start(backend) {
  if (started) return; started = true;
  api = backend;
  const init = await call('init');
  S.web = init.platform === 'web';
  document.body.classList.toggle('web', S.web);
  if (S.web) api._onChange(renderSync);      // märket uppdateras direkt när något sparas
  Object.assign(S, { lists: init.lists, types: init.service_types, statuses: init.statuses, config: init.config,
    lastBackup: init.last_backup, prio: init.purchase_priority, pstatus: init.purchase_status, jstatus: init.job_status });
  await renderDrive();
  if (S.web) {
    if (api._justLoggedIn) await runSync(false);
    else await firstRunWeb();
  }
  await loadCars();
  const st = await api.car_status(); setConn(st.connected, st.mock);
  // Startsidan är botten i historiken – bakåt därifrån lämnar appen som vanligt
  const first = api._justLoggedIn ? 'backup' : 'home';
  history.replaceState({ page: 'home' }, '', location.pathname + location.search);
  if (first !== 'home') go(first); else showPage('home');
  if (!S.web && S.drive.connected) runSync(false);
  else if (S.web && !api._justLoggedIn) scheduleSync(800);
  if (S.web && 'serviceWorker' in navigator && location.protocol.startsWith('http')) navigator.serviceWorker.register('sw.js').catch(() => {});
}
// Datorn: pywebview injicerar sitt API och skickar 'pywebviewready'. Annars: webb-/mobilläge.
window.addEventListener('pywebviewready', () => start(window.pywebview.api));
if (window.pywebview && window.pywebview.api && window.pywebview.api.init) start(window.pywebview.api);
setTimeout(() => { if (!started && !(window.pywebview && window.pywebview.api && window.pywebview.api.init)) start(window.WEBSTORE); },
  window.pywebview ? 5000 : 400);
