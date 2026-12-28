/* Independent full-dashboard vehicle/resident statistics view.
   Loaded after core.js and dashboard.js; all names are vs-prefixed. */
'use strict';

const vsState = {
  bound: false,
  request: 0,
  eventRequest: 0,
  data: null,
  selectedVehicle: null,
  residentId: null,
};

function vsPad(value) { return String(value).padStart(2, '0'); }
function vsISODate(date) {
  return `${date.getFullYear()}-${vsPad(date.getMonth() + 1)}-${vsPad(date.getDate())}`;
}
function vsSetDefaultRange(days = 30) {
  const end = new Date();
  const start = new Date(end.getFullYear(), end.getMonth(), end.getDate() - Number(days) + 1);
  const from = $('#vsFrom');
  const to = $('#vsTo');
  if (from) from.value = vsISODate(start);
  if (to) to.value = vsISODate(end);
}
function vsDayLabel(value) {
  const match = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return value || '—';
  const parts = toJalali(Number(match[1]), Number(match[2]), Number(match[3]));
  return `${fa(vsPad(parts[2]))}/${fa(vsPad(parts[1]))}/${fa(parts[0])}`;
}
function vsCount(value) { return fa(Math.max(0, Math.round(Number(value || 0)))); }
function vsDuration(value) {
  if (value === null || value === undefined || value === '') return '—';
  return `${fmtNum(value, 1)} دقیقه`;
}
function vsStatus(message, isError = false) {
  const el = $('#vsStatus');
  if (!el) return;
  el.textContent = message || '';
  el.classList.toggle('err', !!isError);
}
function vsOverviewParams() {
  const params = new URLSearchParams();
  const q = $('#vsSearch')?.value.trim() || '';
  const from = $('#vsFrom')?.value || '';
  const to = $('#vsTo')?.value || '';
  if (q) params.set('q', q);
  if (from) params.set('from', from);
  if (to) params.set('to', to);
  if (vsState.residentId) params.set('resident_id', String(vsState.residentId));
  return params;
}
function vsEventParams(vehicle) {
  const params = new URLSearchParams({ limit: '200' });
  const from = $('#vsFrom')?.value || '';
  const to = $('#vsTo')?.value || '';
  if (from) params.set('from', from);
  if (to) params.set('to', to);
  const id = vehicle?.vehicle_id ?? vehicle?.id;
  if (id !== null && id !== undefined && id !== '') params.set('vehicle_id', String(id));
  else if (vehicle?.plate_key) params.set('plate_key', vehicle.plate_key);
  return params;
}
function vsVehicleId(vehicle) { return vehicle?.vehicle_id ?? vehicle?.id ?? null; }
function vsFindVehicle(id, plate) {
  const data = vsState.data || {};
  const collections = [data.vehicles || [], data.top_vehicles || [], (data.matches || {}).vehicles || []];
  for (const rows of collections) {
    const found = rows.find((v) => {
      const sameId = id !== null && id !== undefined && id !== '' && Number(vsVehicleId(v)) === Number(id);
      const samePlate = plate && String(v.plate_key || '') === String(plate);
      return sameId || samePlate;
    });
    if (found) return found;
  }
  return null;
}

function vsPhotoButton(photo, large = false) {
  if (!photo || !photo.available || !photo.url) return '<span class="vs-no-photo">عکس در دسترس نیست</span>';
  const cls = large ? 'vs-photo-large' : 'vs-photo-button';
  return `<button type="button" class="${cls}" data-vs-photo-url="${esc(photo.url)}" aria-label="نمایش عکس خودرو">
    <img data-vs-photo-img src="${esc(photo.url)}" alt="عکس خودرو" loading="lazy">
  </button>`;
}
function vsPhotoFailed(image) {
  const box = image.closest('.vs-photo-button, .vs-photo-large');
  if (!box) return;
  box.innerHTML = '<span class="vs-no-photo">عکس در دسترس نیست</span>';
  box.removeAttribute('data-vs-photo-url');
  box.disabled = true;
}

function vsRenderMatches(data) {
  const box = $('#vsMatches');
  if (!box) return;
  const matches = data.matches || { residents: [], vehicles: [] };
  const q = $('#vsSearch')?.value.trim() || '';
  if (!q && !vsState.residentId) { box.innerHTML = ''; return; }
  const parts = [];
  if (vsState.residentId) {
    parts.push(`<button type="button" class="vs-match" data-vs-action="clear-resident">فیلتر ساکن انتخابی · پاک کردن ×</button>`);
  }
  const residentMatches = vsState.residentId ? [] : (matches.residents || []);
  const vehicleMatches = vsState.residentId ? [] : (matches.vehicles || []);
  for (const r of residentMatches) {
    parts.push(`<button type="button" class="vs-match" data-vs-action="resident" data-id="${r.id}" data-name="${esc(r.full_name || '')}">
      <span>${esc(r.full_name || '—')}</span><small>${esc(r.unit || '')} · ${vsCount(r.vehicle_count)} خودرو</small>
    </button>`);
  }
  for (const v of vehicleMatches) {
    parts.push(`<button type="button" class="vs-match" data-vs-action="vehicle" data-id="${vsVehicleId(v) ?? ''}" data-plate="${esc(v.plate_key || '')}">
      <span>${esc(v.plate_display || v.plate_key || '—')}</span><small>${esc(v.resident_name || 'بدون مالک')} · ${esc(v.unit || '')}</small>
    </button>`);
  }
  if (!parts.length) parts.push('<span class="vs-no-photo">نتیجه‌ای برای این جستجو یافت نشد</span>');
  box.innerHTML = parts.join('');
  if (q && !residentMatches.length && !vehicleMatches.length) {
    box.innerHTML = '<span class="vs-no-photo">برای این فیلتر رکوردی یافت نشد؛ بازهٔ تاریخ را بزرگ‌تر کنید</span>';
  }
}

function vsRenderKpis(data) {
  const box = $('#vsKpis');
  if (!box) return;
  const s = data.summary || {};
  const items = [
    ['بازدید مجاز', vsCount(s.visits), 'ورودهای مجاز', 'info'],
    ['پلاک منحصربه‌فرد', vsCount(s.unique_plates), 'در بازهٔ انتخابی', ''],
    ['خروج مجاز', vsCount(s.exits), 'خروج‌های ثبت‌شده', 'ok'],
    ['نیازمند توجه', vsCount(Number(s.denied || 0) + Number(s.unregistered || 0)), 'غیرمجاز + ثبت‌نشده', 'warn'],
    ['میانگین توقف', vsDuration(s.average_duration), `${vsCount(s.completed_visits)} توقف کامل`, ''],
    ['باز در پایان بازه', vsCount(s.open_at_end), `${vsCount(s.open_in_period)} ورود در این بازه`, 'bad'],
  ];
  box.innerHTML = items.map((item) => `<div class="kpi ${item[3]}"><div class="n">${item[1]}</div><div class="t">${item[0]}<span>· ${item[2]}</span></div></div>`).join('');
}

function vsRenderDaily(data) {
  const body = $('#vsDailyBody');
  if (!body) return;
  const rows = data.daily || [];
  if (!rows.length) { body.innerHTML = '<tr><td colspan="6" class="empty">داده‌ای برای این بازه نیست</td></tr>'; return; }
  const max = Math.max(1, ...rows.map((r) => Number(r.unique_plates || 0)));
  const visible = rows.length <= 31 ? rows : rows.slice().reverse();
  body.innerHTML = visible.map((r) => {
    const width = Math.round((Number(r.unique_plates || 0) / max) * 100);
    return `<tr>
      <td>${vsDayLabel(r.date)}</td>
      <td class="num"><b>${vsCount(r.active_plates)}</b></td>
      <td><span class="vs-day-bar" aria-hidden="true"><i style="width:${width}%"></i></span><b>${vsCount(r.unique_plates)}</b></td>
      <td class="num">${vsCount(r.entries)}</td><td class="num">${vsCount(r.exits)}</td>
      <td class="num">${vsCount(Number(r.denied || 0) + Number(r.unregistered || 0))}</td>
    </tr>`;
  }).join('');
}

function vsRenderTopResidents(data) {
  const box = $('#vsTopResidents');
  if (!box) return;
  const rows = data.top_residents || [];
  if (!rows.length) { box.innerHTML = '<div class="vs-empty">هنوز تردد مجاز در این بازه ثبت نشده است</div>'; return; }
  box.innerHTML = rows.map((r, index) => `<button type="button" class="vs-top-item" data-vs-action="resident" data-id="${r.resident_id}" data-name="${esc(r.resident_name || '')}">
    <span class="vs-rank">${fa(index + 1)}</span>
    <span><b>${esc(r.resident_name || 'بدون نام')}</b><small>${esc(r.unit || 'بدون واحد')} · ${vsCount(r.vehicle_count)} خودرو</small></span>
    <span class="vs-top-number">${vsCount(r.visits)}</span>
  </button>`).join('');
}

function vsRenderVehicles(data) {
  const body = $('#vsVehiclesBody');
  const count = $('#vsVehiclesCount');
  if (!body) return;
  const rows = data.vehicles || [];
  if (count) count.textContent = `${vsCount(data.vehicles_total ?? rows.length)} خودرو`;
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="9" class="empty">خودرویی با تردد در این بازه یافت نشد — می‌توانید پلاک یا نام را جستجو کنید</td></tr>';
    return;
  }
  body.innerHTML = rows.map((v, index) => {
    const id = vsVehicleId(v);
    const plate = v.plate_display || v.plate_key || '—';
    const person = `${esc(v.resident_name || 'بدون مالک ثبت‌شده')}<div class="small" style="color:var(--faint)">${esc(v.unit || '—')}</div>`;
    return `<tr>
      <td class="vs-rank">${fa(index + 1)}</td>
      <td>${vsPhotoButton(v.photo)}</td>
      <td>${plateInlineHtml(plate, { size: 'xs' })}</td>
      <td class="wrap">${person}</td>
      <td class="num"><b>${vsCount(v.visits)}</b></td>
      <td class="num">${vsCount(v.entries)} / ${vsCount(v.exits)}</td>
      <td>${vsDuration(v.average_duration)}<div class="small" style="color:var(--faint)">میانه: ${vsDuration(v.median_duration)}</div></td>
      <td class="small">${v.last_ts ? fmtTime(v.last_ts) : '—'}</td>
      <td class="acts"><button type="button" class="btn sm ghost" data-vs-action="detail" data-id="${id ?? ''}" data-plate="${esc(v.plate_key || '')}">جزئیات</button></td>
    </tr>`;
  }).join('');
}

function vsRender(data) {
  vsRenderMatches(data);
  vsRenderKpis(data);
  vsRenderDaily(data);
  vsRenderTopResidents(data);
  vsRenderVehicles(data);
}

async function loadVehicleStats() {
  initVehicleStats();
  const request = ++vsState.request;
  vsStatus('در حال محاسبهٔ آمار…');
  try {
    const data = await api('/api/vehicle-stats/overview?' + vsOverviewParams().toString());
    if (request !== vsState.request) return;
    vsState.data = data;
    vsRender(data);
    vsStatus(`آمار تا ${fmtTime(data.generated_at)} به‌روز شد · ${vsCount(data.summary?.visits)} بازدید مجاز`);
  } catch (err) {
    if (request !== vsState.request) return;
    vsStatus(err.message || 'محاسبهٔ آمار ممکن نشد', true);
    toast(err.message || 'محاسبهٔ آمار ممکن نشد', 'err');
  }
}

function vsRenderDetailSummary(vehicle) {
  const box = $('#vsDetailSummary');
  if (!box || !vehicle) return;
  const plate = vehicle.plate_display || vehicle.plate_key || '—';
  const stats = [
    ['بازدید', vsCount(vehicle.visits)], ['ورود', vsCount(vehicle.entries)],
    ['خروج', vsCount(vehicle.exits)], ['میانگین توقف', vsDuration(vehicle.average_duration)],
  ];
  box.innerHTML = `<div>${plateInlineHtml(plate, { size: 'xs' })}</div>
    <div class="vs-detail-person"><b>${esc(vehicle.resident_name || 'بدون مالک ثبت‌شده')}</b><small>${esc(vehicle.unit || 'بدون واحد')} ${vehicle.make ? '· ' + esc(vehicle.make) : ''} ${vehicle.color ? '· ' + esc(vehicle.color) : ''}</small></div>
    <div class="vs-detail-stats">${stats.map((s) => `<span class="vs-detail-stat">${s[0]}<b>${s[1]}</b></span>`).join('')}</div>`;
}

function vsRenderEvents(data, vehicle) {
  const body = $('#vsEventsBody');
  const meta = $('#vsEventsMeta');
  if (!body) return;
  if (meta) meta.textContent = `${vsCount(data.matched)} رخداد${data.has_more ? ' · نمایش ۲۰۰ رخداد اخیر' : ''}`;
  const rows = data.events || [];
  if (!rows.length) { body.innerHTML = '<tr><td colspan="6" class="empty">رخدادی برای این خودرو در بازهٔ انتخابی نیست</td></tr>'; return; }
  body.innerHTML = rows.map((e) => {
    const st = STATUS[e.status] || { cls: 'muted', label: e.status_text || '—' };
    const source = e.decision_source === 'manual' ? 'دستی' : 'خودکار';
    return `<tr>
      <td class="small">${fmtTime(e.ts)}</td>
      <td>${dirLabel(e.direction)} <span class="chip ${st.cls}">${esc(st.label)}</span></td>
      <td class="small">${source}<div style="color:var(--faint)">${esc(e.camera || '—')}</div></td>
      <td>${vsDuration(e.duration_minutes)}</td>
      <td>${vsPhotoButton(e.photo)}</td><td>${vsPhotoButton(e.plate_photo)}</td>
    </tr>`;
  }).join('');
}

async function loadVehicleEvents(vehicle) {
  const request = ++vsState.eventRequest;
  const meta = $('#vsEventsMeta');
  if (meta) meta.textContent = 'در حال بارگذاری رخدادها…';
  try {
    const data = await api('/api/vehicle-stats/events?' + vsEventParams(vehicle).toString());
    if (request !== vsState.eventRequest) return;
    vsRenderEvents(data, vehicle);
  } catch (err) {
    if (request !== vsState.eventRequest) return;
    if (meta) meta.textContent = err.message || 'بارگذاری رخدادها ممکن نشد';
    toast(err.message || 'بارگذاری رخدادها ممکن نشد', 'err');
  }
}

function vsOpenDetail(vehicle) {
  if (!vehicle) return;
  vsState.selectedVehicle = vehicle;
  const card = $('#vsDetailCard');
  if (card) card.classList.remove('hidden');
  const title = $('#vsDetailTitle');
  if (title) title.textContent = `جزئیات ${vehicle.plate_display || vehicle.plate_key || 'خودرو'}`;
  vsRenderDetailSummary(vehicle);
  const photo = $('#vsDetailPhoto');
  if (photo) photo.innerHTML = `${vsPhotoButton(vehicle.photo, true)}<div class="hint">${vehicle.photo?.ts ? 'آخرین عکس در دسترس: ' + fmtTime(vehicle.photo.ts) : 'عکس خودرو در این بازه ثبت نشده است'}</div>`;
  const body = $('#vsEventsBody');
  if (body) body.innerHTML = '<tr><td colspan="6" class="empty">در حال بارگذاری…</td></tr>';
  loadVehicleEvents(vehicle);
  card?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function vsCsvCell(value) { return '"' + String(value ?? '').replace(/"/g, '""') + '"'; }
function vsExportCsv() {
  const rows = vsState.data?.vehicles || [];
  if (!rows.length) { toast('داده‌ای برای خروجی نیست', 'err'); return; }
  const head = ['رتبه', 'پلاک', 'ساکن', 'واحد', 'بازدید', 'ورود', 'خروج', 'میانگین توقف', 'میانه توقف', 'آخرین تردد', 'عکس'];
  const lines = [head].concat(rows.map((v, index) => [
    index + 1, v.plate_display || v.plate_key || '', v.resident_name || '', v.unit || '',
    v.visits || 0, v.entries || 0, v.exits || 0, v.average_duration ?? '', v.median_duration ?? '',
    v.last_ts || '', v.photo?.url || '',
  ].map(vsCsvCell).join(',')));
  const blob = new Blob(['\ufeff' + lines.map((line) => Array.isArray(line) ? line.join(',') : line).join('\r\n')], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'vehicle-traffic-stats.csv';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast('خروجی CSV ساخته شد', 'ok');
}

function vsApplyPreset(value) {
  const end = new Date();
  let start = new Date(end.getFullYear(), end.getMonth(), end.getDate());
  if (value === 'month') start = new Date(end.getFullYear(), end.getMonth(), 1);
  else if (value !== 'today') start.setDate(start.getDate() - Number(value) + 1);
  const from = $('#vsFrom');
  const to = $('#vsTo');
  if (from) from.value = vsISODate(start);
  if (to) to.value = vsISODate(end);
  loadVehicleStats();
}

function initVehicleStats() {
  if (vsState.bound) return;
  vsState.bound = true;
  if (!$('#vsFrom')?.value || !$('#vsTo')?.value) vsSetDefaultRange(30);
  $('#vsFilterForm')?.addEventListener('submit', (e) => {
    e.preventDefault();
    vsState.residentId = null;
    loadVehicleStats();
  });
  $('#vsPreset')?.addEventListener('change', (e) => vsApplyPreset(e.target.value));
  $('#vsClear')?.addEventListener('click', () => {
    if ($('#vsSearch')) $('#vsSearch').value = '';
    vsState.residentId = null;
    vsState.selectedVehicle = null;
    vsState.eventRequest += 1;
    $('#vsDetailCard')?.classList.add('hidden');
    const preset = $('#vsPreset');
    if (preset) preset.value = '30';
    vsSetDefaultRange(30);
    loadVehicleStats();
  });
  $('#vsExport')?.addEventListener('click', vsExportCsv);
  $('#vsDetailClose')?.addEventListener('click', () => {
    vsState.eventRequest += 1;
    vsState.selectedVehicle = null;
    $('#vsDetailCard')?.classList.add('hidden');
  });
  document.addEventListener('error', (e) => {
    if (e.target?.matches?.('[data-vs-photo-img]')) vsPhotoFailed(e.target);
  }, true);
  document.addEventListener('click', (e) => {
    const photo = e.target.closest('[data-vs-photo-url]');
    if (photo) { showFrame(photo.dataset.vsPhotoUrl); return; }
    const action = e.target.closest('[data-vs-action]');
    if (!action) return;
    const d = action.dataset;
    if (d.vsAction === 'clear-resident') {
      vsState.residentId = null;
      if ($('#vsSearch')) $('#vsSearch').value = '';
      loadVehicleStats();
      return;
    }
    if (d.vsAction === 'resident') {
      vsState.residentId = Number(d.id);
      if ($('#vsSearch')) $('#vsSearch').value = d.name || '';
      loadVehicleStats();
      return;
    }
    if (d.vsAction === 'vehicle') {
      vsState.residentId = null;
      if ($('#vsSearch')) $('#vsSearch').value = d.plate || '';
      loadVehicleStats();
      return;
    }
    if (d.vsAction === 'detail') {
      const vehicle = vsFindVehicle(d.id, d.plate) || {
        vehicle_id: Number(d.id), plate_key: d.plate, plate_display: d.plate,
        resident_name: '', unit: '', photo: null, visits: 0, entries: 0, exits: 0,
      };
      vsOpenDetail(vehicle);
    }
  });
}

document.addEventListener('DOMContentLoaded', initVehicleStats);
