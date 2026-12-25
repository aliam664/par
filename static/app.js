/* ═══════════════════════════════════════════════════════════════════════════
   پارکینگ هوشمند — app.js
   Single-file vanilla JS: no build step, no framework.
   Sections: utils · api · audio · views · stats · cameras · pipeline · sounds
             residents/vehicles · log · settings · boot
   ═══════════════════════════════════════════════════════════════════════════ */
'use strict';

/* ───────────────────────────── utils ───────────────────────────── */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const fa = (n) => String(n ?? '').replace(/[0-9]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'[+d]);
const en = (s) => String(s ?? '').replace(/[۰-۹]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtNum = (n, d = 2) => fa(Number(n ?? 0).toFixed(d));
/* Gregorian -> Jalali (no dependency) */
function toJalali(g_y, g_m, g_d) {
  const g_days_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
  let jy = g_y <= 1600 ? 0 : 979;
  g_y -= g_y <= 1600 ? 621 : 1600;
  const gy2 = g_m > 2 ? g_y + 1 : g_y;
  let days = 365 * g_y + Math.floor((gy2 + 3) / 4) - Math.floor((gy2 + 99) / 100) + Math.floor((gy2 + 399) / 400) - 80 + g_d + g_days_m[g_m - 1];
  jy += 33 * Math.floor(days / 12053); days %= 12053;
  jy += 4 * Math.floor(days / 1461); days %= 1461;
  if (days > 365) { jy += Math.floor((days - 1) / 365); days = (days - 1) % 365; }
  const jm = days < 186 ? 1 + Math.floor(days / 31) : 7 + Math.floor((days - 186) / 30);
  const jd = 1 + (days < 186 ? days % 31 : (days - 186) % 30);
  return [jy, jm, jd];
}
const fmtTime = (t) => {
  try {
    const d = new Date(String(t).replace(' ', 'T'));
    if (isNaN(d)) return t;
    const [jy, jm, jd] = toJalali(d.getFullYear(), d.getMonth() + 1, d.getDate());
    const p = (n) => fa(String(n).padStart(2, '0'));
    return `${p(jd)}/${p(jm)}/${fa(jy)} · ${p(d.getHours())}:${p(d.getMinutes())}`;
  } catch { return t; }
};
const fmtClock = (t) => {
  try { return new Intl.DateTimeFormat('fa-IR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(new Date(String(t).replace(' ', 'T'))); }
  catch { return t; }
};
const frameUrl = (f) => (f ? '/frames/' + String(f).split('/').pop() : '');
const photoUrl = (p) => (p ? '/photos/' + String(p).split('/').pop() : '');
const dirLabel = (d) => (d === 'exit' ? 'خروج' : d === 'entry' ? 'ورود' : '—');

const STATUS = {
  1: { cls: 's1', label: 'مجاز', icon: '✓', color: 'var(--ok)' },
  0: { cls: 's0', label: 'غیرمجاز', icon: '✕', color: 'var(--bad)' },
  2: { cls: 's2', label: 'ثبت‌نشده', icon: '!', color: 'var(--warn)' },
};

function toast(msg, kind = '') {
  const wrap = $('#toastWrap');
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateY(6px)'; setTimeout(() => el.remove(), 300); }, 3200);
}

/* ── «دفتر خطاها»: هر خطایی که اپراتور می‌بیند، اینجا هم ثبت می‌شود ───────── */
const _errSeen = new Map();
function logError(source, title, detail = '', code = '', hint = '', severity = 'error') {
  const key = code + '|' + title;
  const now = Date.now();
  const last = _errSeen.get(key) || 0;
  _errSeen.set(key, now);
  if (now - last < 5 * 60000) return;        // same problem within 5 min → server counts it instead
  try {
    fetch('/api/errors', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, title, detail: String(detail || '').slice(0, 500), code, hint, severity }),
    }).then(() => refreshErrBadge()).catch(() => {});
  } catch { /* logging must never break the page */ }
}

/* خطای سرور/شبکه را به زبان آدمیزاد درمی‌آورد */
function humanErr(e, url = '') {
  const msg = String((e && e.message) || e || '');
  if (/Failed to fetch|NetworkError|Load failed|network/i.test(msg)) {
    return 'ارتباط با سامانه قطع شد — مطمئن شوید برنامه روشن است (پنجرهٔ run.bat باز باشد) و صفحه را با F5 تازه کنید';
  }
  if (/^HTTP 5/.test(msg) || /Internal Server Error/i.test(msg)) {
    return 'خطای داخلی سامانه — جزئیات در صفحهٔ «خطاهای سامانه» ثبت شد';
  }
  if (/^HTTP 4/.test(msg)) return 'درخواست پذیرفته نشد — ' + msg;
  return msg || 'خطای نامشخص';
}

async function api(url, opts = {}) {
  const o = { ...opts };
  if (o.body && !(o.body instanceof FormData) && typeof o.body === 'object') {
    o.body = JSON.stringify(o.body);
    o.headers = { 'Content-Type': 'application/json', ...(o.headers || {}) };
  }
  let r;
  try {
    r = await fetch(url, o);
  } catch (netErr) {
    const msg = humanErr(netErr, url);
    logError('مرورگر', 'ارتباط با سامانه برقرار نشد', `${o.method || 'GET'} ${url} — ${netErr.message || netErr}`, 'net', 'بررسی کنید برنامه روشن باشد (پنجرهٔ run.bat) و آدرس درست باز شده باشد؛ بعد F5 بزنید.');
    throw new Error(msg);
  }
  const txt = await r.text();
  let data = null;
  try { data = txt ? JSON.parse(txt) : null; } catch { data = txt; }
  if (!r.ok) {
    let msg = (data && (data.detail || data.message)) || '';
    if (Array.isArray(msg)) msg = msg.map((x) => x.msg || '').filter(Boolean).join('، ');
    if (!msg) msg = r.status >= 500 ? 'خطای داخلی سامانه' : (r.statusText || 'خطای سرور');
    if (r.status >= 500) logError('سرور', 'خطای داخلی سامانه', `${o.method || 'GET'} ${url} → ${r.status} ${typeof msg === 'string' ? msg : ''}`, 'server');
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  return data;
}

/* ───────────────────────────── state ───────────────────────────── */
const state = {
  view: 'scan',
  cams: [],
  camTimer: null,
  tileTimer: null,
  tileFast: null,
  refreshTimer: null,
  sound: { enabled: true, volume: 0.8, selected: {}, muted: {}, files: [] },
  lastDecision: null,
  session: 'web-' + Math.random().toString(36).slice(2, 9),
  webcamActive: false,
  voteProgress: 0,
  liveOutside: [],
  stats: {},
  simple: true,           // «حالت ساده» برای کاربر غیرفنی (پیش‌فرض روشن)
  big: false,             // «نوشته‌های بزرگ‌تر»
  errCount: 0,
};

/* ───────────────────────────── حالت ساده / بزرگ‌نمایی ───────────────────────────── */
const LS_SIMPLE = 'parking.simple';
const LS_BIG = 'parking.big';
const LS_EZCAM_A = 'parking.ezCamA';   // v1.10.0: دوربین انتخاب‌شدهٔ کاشی اول در حالت ساده
const LS_EZCAM_B = 'parking.ezCamB';   // v1.10.0: دوربین انتخاب‌شدهٔ کاشی دوم

function applySeniorMode() {
  document.body.classList.toggle('simple', state.simple);
  document.documentElement.dataset.big = state.big ? '1' : '0';
  const sChk = $('#simpleChk'); if (sChk) sChk.checked = state.simple;
  const bBtn = $('#btnBig'); if (bBtn) bBtn.textContent = state.big ? '🔠 کوچک‌تر' : '🔠 بزرگ';
  // the giant start/stop buttons follow whatever source is selected
  syncBigButtons();
}

function bigSource() {
  const v = $('#cameraSel')?.value || 'webcam';
  if (String(v).startsWith('cam:')) {
    const id = Number(String(v).slice(4));
    const c = state.cams.find((x) => Number(x.id) === id);
    const st = (c && c.status) || {};
    return { kind: 'cam', id, name: c ? c.name : 'دوربین', on: st.state === 'live' || st.state === 'connecting' };
  }
  return { kind: 'webcam', name: 'وب‌کم', on: !!state.webcamActive };
}

function syncBigButtons() {
  const bs = $('#btnBigStart'), bp = $('#btnBigStop'), lbl = $('#bigSourceLbl');
  if (!bs || !bp) return;
  const src = bigSource();
  bs.disabled = src.on;
  bp.disabled = !src.on;
  bs.textContent = src.kind === 'cam' ? `▶ شروع ${src.name}` : '▶ شروع وب‌کم';
  if (lbl) lbl.textContent = src.kind === 'cam' ? src.name : 'وب‌کم این دستگاه';
}

async function bigStart() {
  const src = bigSource();
  if (src.kind === 'cam') return startCam(src.id);
  return startCamFeed();
}

async function bigStop() {
  const src = bigSource();
  if (src.kind === 'cam') return stopCam(src.id);
  return stopCamFeed();
}

function setSimple(on) {
  state.simple = !!on;
  try { localStorage.setItem(LS_SIMPLE, state.simple ? '1' : '0'); } catch { /* ignore */ }
  if (!state.simple) {
    // v1.15.0 — خروج از حالت ساده، دوربین‌ها و حلقه‌های همین صفحه را هم می‌بندد
    // (قبلاً ورکر دوربین IP روشن می‌ماند و CPU بی‌دلیل مصرف می‌شد)
    if (typeof ezStop === 'function') ezStop(true);
    clearInterval(ez._clockTimer);
    clearInterval(ez._histTimer);
    clearInterval(ez._sysTimer);
  }
  applySeniorMode();
  if (state.simple) { refreshEasy(); return; }
  if (!['scan', 'cameras', 'residents', 'log', 'errors'].includes(state.view)) switchView('scan');
}

function setBig(on) {
  state.big = !!on;
  try { localStorage.setItem(LS_BIG, state.big ? '1' : '0'); } catch { /* ignore */ }
  applySeniorMode();
  toast(state.big ? 'نوشته‌ها بزرگ‌تر شد' : 'نوشته‌ها به اندازهٔ معمولی برگشت', 'ok');
}

/* «این چیست؟» — توضیح حالت ساده با زبان خیلی ساده */
function simpleHelpModal() {
  const html = `
    <div class="simple-help">
      <div class="help-hero">
        <span class="b">👴</span>
        <div><b>حالت ساده</b> برای کسی نوشته شده که با کامپیوتر راحت نیست: دکمه‌ها بزرگ‌تر، گزینه‌ها کمتر،
        و همه‌چیز با جمله‌های کوتاه فارسی.</div>
      </div>
      <h3>در حالت ساده چه چیزی می‌بینید؟</h3>
      <ol>
        <li>یک دکمهٔ بزرگ <b>«▶ شروع دوربین»</b> و یک دکمهٔ <b>«■ توقف دوربین»</b>.</li>
        <li>کادر <b>«نتیجهٔ تشخیص»</b> که با حروف درشت می‌گوید: <b>مجاز</b>، <b>غیرمجاز</b> یا <b>ثبت‌نشده</b> — و زیرش می‌نویسد چه کار کنید.</li>
        <li>صفحهٔ <b>«خطاهای سامانه»</b> که هر مشکلی را با زبان ساده توضیح می‌دهد.</li>
      </ol>
      <h3>سؤال‌های رایج</h3>
      <div class="q">دوربین تصویر نمی‌دهد، چه کار کنم؟</div>
      <div class="a">۱) دکمهٔ سبز «شروع دوربین» را بزنید. ۲) اگر پیام خطا آمد، همان پیام را بخوانید — دقیقاً می‌گوید مشکل چیست.
      ۳) اگر نوشته بود «اجازهٔ دوربین داده نشد»، در مرورگر روی 🔒 کنار آدرس بزنید و «دوربین» را روی «اجازه» بگذارید.
      برای دوربین گوشی یا دوربین IP به صفحهٔ «دوربین‌ها» بروید.</div>
      <div class="q">نوشته‌ها را نمی‌بینم!</div>
      <div class="a">دکمهٔ <b>«🔠 بزرگ»</b> بالای صفحه را بزنید؛ همه‌چیز بزرگ‌تر می‌شود.</div>
      <div class="q">حالت ساده را از کجا خاموش کنم؟</div>
      <div class="a">در نوار کنار صفحه (سمت راست) سوییچ <b>«حالت ساده»</b> را بردارید تا همهٔ بخش‌های فنی و تنظیمات دیده شود.</div>
      <div class="q">«مجاز» و «غیرمجاز» یعنی چه؟</div>
      <div class="a"><b>مجاز</b>: پلاک ثبت شده و اجازهٔ ورود دارد (صدای تأیید). <b>غیرمجاز</b>: پلاک ثبت شده ولی مجوز ندارد یا مسدود است.
      <b>ثبت‌نشده</b>: این پلاک اصلاً در سامانه نیست.</div>
    </div>`;
  openModal('راهنمای ساده', html, null);
}

/* ───────────────────────────── audio ───────────────────────────── */
const audio = new Audio();
audio.preload = 'auto';

function soundFileFor(state_) {
  const s = state.sound;
  return s.selected[String(state_)] || (state_ === 1 ? 'confirm_chime.wav' : state_ === 0 ? 'denied_low.wav' : 'warn_triple.wav');
}
function playSoundForState(st) {
  if (!$('#soundChk')?.checked) return;
  if (st === 0 && state.sound.muted?.['0']) return;
  if (state.sound.enabled === false) return;
  playFile(soundFileFor(st));
}
function playFile(file) {
  if (!file) return;
  try {
    audio.pause();
    audio.src = '/sounds/' + encodeURIComponent(file) + '?t=' + Date.now();
    audio.volume = Number(state.sound.volume ?? 0.8);
    audio.play().catch(() => {});
  } catch (e) { /* autoplay blocked until a user gesture — harmless */ }
}

async function loadSounds() {
  try {
    const d = await api('/api/sounds');
    state.sound = {
      enabled: d.enabled !== false,
      volume: Number(d.volume ?? 0.8),
      selected: d.selected || {},
      muted: d.muted_states || {},
      builtin: d.builtin || [],
      custom: d.custom || [],
    };
  } catch (e) { /* keep defaults */ }
}

/* ───────────────────────────── views ───────────────────────────── */
const TITLES = {
  scan: 'تردد و تشخیص', cameras: 'دوربین‌ها', residents: 'ساکنان و خودروها',
  log: 'سوابق تردد', sounds: 'صداها', settings: 'تنظیمات', errors: 'خطاهای سامانه',
};

function switchView(name) {
  if (!TITLES[name]) name = 'scan';
  state.view = name;
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
  $$('.side-nav button').forEach((b) => b.classList.toggle('active', b.dataset.view === name));
  $('#pageTitle').textContent = TITLES[name];
  closeSide();
  if (name === 'scan') { loadStats(); loadRecent(); loadCameras(); }
  if (name === 'cameras') loadCamerasTable();
  if (name === 'residents') { loadResidents(); loadVehicles(); loadUnregistered(); }
  if (name === 'log') loadLog();
  if (name === 'sounds') loadSoundsPage();
  if (name === 'settings') loadSettings();
  if (name === 'errors') loadErrors();
}

function openSide() { $('#sidebar').classList.add('open'); $('#sideBackdrop').classList.add('open'); }
function closeSide() { $('#sidebar').classList.remove('open'); $('#sideBackdrop').classList.remove('open'); }

/* ───────────────────────────── KPI + charts ───────────────────────────── */
async function loadStats() {
  try {
    const s = await api('/api/stats');
    state.stats = s;
    state.liveOutside = s.inside_list || [];
    const cap = Math.max(1, Number(s.capacity || 40));
    const pct = Math.min(100, Math.round((s.inside / cap) * 100));
    $('#statsRow').innerHTML = `
      <div class="kpi info"><div class="n">${fa(s.inside)}<span style="font-size:13px;color:var(--faint);font-weight:500"> / ${fa(s.capacity)}</span></div>
        <div class="t">داخل پارکینگ</div><div class="bar"><i style="width:${pct}%"></i></div></div>
      <div class="kpi ok"><div class="n">${fa(s.today_allowed)}</div><div class="t">مجاز امروز</div></div>
      <div class="kpi bad"><div class="n">${fa(s.today_denied)}</div><div class="t">غیرمجاز امروز</div></div>
      <div class="kpi warn"><div class="n">${fa(s.today_unregistered)}</div><div class="t">ثبت‌نشده امروز</div></div>
      <div class="kpi"><div class="n">${fa(s.vehicles)}</div><div class="t">خودروی ثبت‌شده</div></div>
      <div class="kpi"><div class="n">${fa(s.residents)}</div><div class="t">ساکن فعال</div></div>`;
    // donut
    const tot = Math.max(1, s.today_total || 0);
    const okD = (s.today_allowed / tot) * 360;
    const badD = okD + (s.today_denied / tot) * 360;
    const donut = $('#donut');
    donut.style.setProperty('--ok-d', okD + 'deg');
    donut.style.setProperty('--bad-d', badD + 'deg');
    $('#donutTotal').textContent = fa(s.today_total || 0);
    $('#lgOk').textContent = fa(s.today_allowed || 0);
    $('#lgBad').textContent = fa(s.today_denied || 0);
    $('#lgWarn').textContent = fa(s.today_unregistered || 0);
    renderInside();
  } catch (e) { /* silent */ }
}

function renderInside() {
  const box = $('#insideList');
  const rows = state.liveOutside || [];
  if (!rows.length) { box.innerHTML = ''; return; }
  box.innerHTML = `<span class="lbl" style="width:100%;margin-bottom:2px">اکنون داخل:</span>` +
    rows.slice(0, 30).map((r) => `<span class="pill">${esc(r.plate_display || r.plate_key || r.plate || '—')}</span>`).join('');
}

async function loadHourChart() {
  try {
    const rows = await api('/api/events?limit=400');
    const bins = new Array(12).fill(0);      // 2-hour bins over the last 24h
    const now = Date.now();
    for (const e of rows) {
      const t = new Date(String(e.ts).replace(' ', 'T')).getTime();
      const h = (now - t) / 3600000;
      if (h >= 0 && h < 24) bins[Math.min(11, Math.floor((23 - h) / 2))] += 1;
    }
    const max = Math.max(1, ...bins);
    $('#hourChart').innerHTML = bins.map((v, i) => {
      const pct = Math.max(4, (v / max) * 100);
      const h1 = String(24 - i * 2 - 2).padStart(2, '0');
      const h2 = String(24 - i * 2 - 4).padStart(2, '0');
      const label = `ساعت ${fa(h1)} تا ${fa(h2)} پیش`;
      return `<div class="bar" style="height:${pct}%" title="${label}: ${fa(v)}"><b>${fa(v)}</b></div>`;
    }).join('');
  } catch (e) { /* silent */ }
}

/* ───────────────────────────── recent feed ───────────────────────────── */
async function loadRecent() {
  try {
    const rows = await api('/api/events?limit=7');
    const box = $('#recentBody');
    if (!rows.length) { box.innerHTML = '<div class="empty">فعلاً رخدادی ثبت نشده است</div>'; return; }
    box.innerHTML = rows.map((e) => {
      const st = STATUS[e.status] || { cls: 'muted', label: e.status_text || '—' };
      const src = e.decision_source === 'manual' ? ' · ثبت دستی' : (e.camera && e.camera !== 'manual' ? ' · ' + esc(e.camera) : '');
      return `<div class="item">
        ${e.frame ? `<img class="thumb" src="${frameUrl(e.frame)}" loading="lazy" onerror="this.style.visibility='hidden'" onclick="showFrame('${frameUrl(e.frame)}')" alt="">`
                  : '<div class="thumb" style="display:grid;place-items:center;color:#334">—</div>'}
        <div class="body">
          ${plateInlineHtml(e.plate_display || e.plate_key || '—', { size: 'xs' })}
          <div class="small">${fmtTime(e.ts)} · ${dirLabel(e.direction)}${src}</div>
        </div>
        <span class="chip ${st.cls}">${esc(st.label)}</span>
      </div>`;
    }).join('');
  } catch (e) { /* silent */ }
}

function showFrame(src) {
  if (!src) return;
  openModal('تصویر رخداد', `<img src="${src}" style="width:100%;border-radius:14px;border:1px solid var(--line)" alt="">`, null, '');
}

/* ───────────────────────────── خطاهای سامانه ───────────────────────────── */
const ERR_SRC_ICON = { 'دوربین': '📷', 'تشخیص': '🔎', 'سرور': '🖥', 'مرورگر': '🌐', 'تصمیم': '⚖️' };

async function refreshErrBadge() {
  try {
    const d = await api('/api/errors?limit=1');
    state.errCount = Number(d.count || 0);
    const b = $('#navErrBadge');
    if (b) { b.textContent = state.errCount ? fa(state.errCount) : ''; b.classList.toggle('on', !!state.errCount); }
  } catch { /* silent */ }
}

async function loadErrors() {
  const box = $('#errList');
  if (!box) return;
  box.innerHTML = '<div class="err-empty">در حال خواندن…</div>';
  try {
    const d = await api('/api/errors?limit=200');
    state.errCount = Number(d.count || 0);
    const b = $('#navErrBadge');
    if (b) { b.textContent = state.errCount ? fa(state.errCount) : ''; b.classList.toggle('on', !!state.errCount); }
    const items = d.items || [];
    if (!items.length) {
      box.innerHTML = '<div class="err-empty">✅ هیچ خطایی ثبت نشده — سامانه سالم است.</div>';
      return;
    }
    box.innerHTML = items.map((e) => {
      const sev = e.severity === 'warn' ? 'warn' : e.severity === 'info' ? 'info' : '';
      const icon = ERR_SRC_ICON[e.source] || '⚠';
      return `<div class="err-item ${sev}">
        <div class="eh">
          <span>${icon}</span>
          <span class="et">${esc(e.title || 'خطا')}</span>
          <span class="es">${esc(e.source || '')}</span>
          <span class="es" dir="ltr" style="font-variant-numeric:tabular-nums">${esc(e.ts || '')}</span>
          ${e.count && e.count > 1 ? `<span class="es ecount">${fa(e.count)} بار</span>` : ''}
        </div>
        ${e.detail ? `<div class="ed">${esc(e.detail)}</div>` : ''}
        ${e.hint ? `<div class="ehint">👉 چه کار کنید: ${esc(e.hint)}</div>` : ''}
      </div>`;
    }).join('');
  } catch (e) {
    box.innerHTML = `<div class="err-empty">خواندن فهرست خطاها ممکن نشد: ${esc(humanErr(e))}</div>`;
  }
}

/* ───────────────────────────── cameras ───────────────────────────── */
const CAM_TYPE_LABEL = { rtsp: 'RTSP', http: 'HTTP', mjpeg: 'MJPEG', file: 'فایل', webcam: 'وب‌کم' };
const CAM_PRESETS = [
  { key: 'phone_ipwebcam', label: '📱 IP Webcam (اندروید)', type: 'mjpeg', url: 'http://PHONE-IP:8080/video' },
  { key: 'phone_droidcam', label: '📱 DroidCam (اندروید/iOS)', type: 'mjpeg', url: 'http://PHONE-IP:4747/video' },
  { key: 'hikvision', label: 'Hikvision', type: 'rtsp', url: 'rtsp://admin:PASSWORD@192.168.1.64:554/Streaming/Channels/101' },
  { key: 'dahua', label: 'Dahua', type: 'rtsp', url: 'rtsp://admin:PASSWORD@192.168.1.65:554/cam/realmonitor?channel=1&subtype=0' },
  { key: 'axis', label: 'Axis', type: 'rtsp', url: 'rtsp://admin:PASSWORD@192.168.1.66:554/axis-media/media.amp' },
  { key: 'mjpeg', label: 'MJPEG', type: 'mjpeg', url: 'http://192.168.1.67:8080/video' },
  { key: 'webcam', label: 'وب‌کم', type: 'webcam', url: '0' },
];

async function loadCameras() {
  try {
    state.cams = await api('/api/cameras');
    renderCamGrid();
    renderCamSelect();
    updateCamBadge();
  } catch (e) { /* silent */ }
}

function camLastDecision(st) {
  // server sends last_decision = {ts, plate, key, decision:{status, display, status_text, ...}}
  const ld = (st || {}).last_decision;
  if (!ld) return null;
  const d = ld.decision || {};
  return { plate: d.display || ld.plate || '', status: d.status, ts: ld.ts || 0 };
}

function renderCamGrid() {
  const grid = $('#camGrid');
  if (!state.cams.length) {
    grid.innerHTML = `<div class="empty" style="grid-column:1/-1">هیچ دوربینی ثبت نشده — «افزودن دوربین IP» را بزنید.</div>`;
    return;
  }
  grid.innerHTML = state.cams.map((c) => {
    const st = c.status || {};
    const stateTxt = ((c.status || {}).state || 'stopped');
    const live = stateTxt === 'live';
    const connecting = stateTxt === 'connecting' || stateTxt === 'reconnecting';
    const failed = stateTxt === 'error';
    const name = c.name || 'دوربین';
    const badge = live ? `${fa(((st.stream_fps ?? st.fps ?? 0)).toFixed(1))} fps`
      : connecting ? 'در حال اتصال…'
      : failed ? 'وصل نشد'
      : 'خاموش';
    return `<div class="cam-tile ${live ? 'live' : connecting ? 'connecting' : 'off'}" data-cam="${c.id}">
      ${live ? `<img src="/api/cameras/${c.id}/stream" alt="" loading="lazy" data-fb=""
                    onerror="this.onerror=null;this.dataset.fb='1';this.src='/api/cameras/${c.id}/frame?t='+Date.now()">`
             : failed ? `<div class="ph"><div><b>${esc(name)}</b><span style="color:var(--bad)">اتصال برقرار نشد</span>
                    <small style="display:block;margin-top:4px;color:var(--muted)">دوربین را روشن کنید یا آدرس را بررسی کنید</small></div></div>`
             : connecting ? `<div class="ph"><div><b>${esc(name)}</b>در حال اتصال به دوربین…</div></div>`
             : `<div class="ph"><div><b>${esc(name)}</b>خاموش است — «▶» را بزنید</div></div>`}
      <span class="badge-live ${failed ? 'err' : connecting ? 'warn' : ''}"><i></i><span>${badge}</span></span>
      <span class="tile-act">
        ${live || connecting ? `<button title="توقف" data-act="stop" data-id="${c.id}">■</button>`
               : `<button title="اتصال" data-act="start" data-id="${c.id}">▶</button>`}
        <button title="تشخیص فوری" data-act="scan" data-id="${c.id}">◎</button>
      </span>
      <div class="name">${esc(name)}<div class="meta">${(() => {
        const ld = camLastDecision(st);
        if (!ld || !ld.plate) return 'بدون تصمیم';
        const m = STATUS[ld.status] || {};
        return `${esc(ld.plate)} <span class="chip ${m.cls || 'muted'}" style="margin-inline-start:4px">${esc(m.label || '')}</span>`;
      })()}</div></div>
    </div>`;
  }).join('');
}

function renderCamSelect() {
  const sel = $('#cameraSel');
  if (!sel) return;
  const cur = sel.value;
  sel.innerHTML = `<option value="webcam">وب‌کم این دستگاه</option>` +
    state.cams.map((c) => `<option value="cam:${c.id}">${esc(c.name)}</option>`).join('');
  if (cur) sel.value = cur;
  syncBigButtons();
}

function updateCamBadge() {
  const live = state.cams.filter((c) => (c.status || {}).state === 'live' || c.running).length;
  const badge = $('#navCamBadge');
  badge.textContent = live ? fa(live) : '';
  badge.classList.toggle('on', live > 0);
}

async function startCam(id) {
  try {
    await api(`/api/cameras/${id}/start`, { method: 'POST' });
    toast('دوربین در حال اتصال… چند ثانیه صبر کنید');
    await loadCameras(); startTileLoop(); syncBigButtons();
  } catch (e) { toast(humanErr(e), 'err'); logError('دوربین', 'روشن کردن دوربین ممکن نشد', e.message || String(e), 'cam_connect'); }
}
async function stopCam(id) {
  try {
    await api(`/api/cameras/${id}/stop`, { method: 'POST' });
    toast('دوربین خاموش شد');
    await loadCameras(); syncBigButtons();
    if (state.view === 'cameras') loadCamerasTable();
  } catch (e) { toast(humanErr(e), 'err'); }
}
async function scanCamNow(id) {
  try {
    toast('در حال گرفتن یک تصویر و تشخیص پلاک…');
    const r = await api(`/api/cameras/${id}/recognize`, { method: 'POST' });
    if (r && r.decision) { renderDecision(r); toast('تصمیم صادر شد', 'ok'); }
    else {
      const why = (r && r.read && r.read.reason) || 'پلاک واضحی در تصویر نبود';
      toast('تصمیمی صادر نشد — ' + why, 'err');
      logError('تشخیص', 'در تصویر دوربین پلاکی خوانده نشد', why, 'frame_read', '', 'warn');
    }
  } catch (e) { toast(humanErr(e), 'err'); logError('دوربین', 'گرفتن تصویر از دوربین ممکن نشد', e.message || String(e), 'cam_no_frame'); }
}

const _camErrLogged = new Map();

function startTileLoop() {
  if (state.tileTimer) return;
  // v1.14.0 — تصویر کاشی‌ها استریم زندهٔ MJPEG است و خودش تازه می‌شود؛ این حلقه فقط
  // کاشی‌هایی را که به عکس تکی برگشته‌اند (قطعی استریم) تازه نگه می‌دارد و وضعیت
  // دوربین‌ها هر ۱.۸ ثانیه پول می‌شود.
  state.tileFast = setInterval(() => {
    if (state.view !== 'scan' && state.view !== 'cameras') return;
    const now = Date.now();
    for (const c of state.cams) {
      if ((c.status || {}).state !== 'live') continue;
      const img = document.querySelector(`.cam-tile[data-cam="${c.id}"] img`);
      if (!img) continue;
      if (img.dataset.fb === '1') {   // fallback: عکس تکی
        if (!img.complete && now - Number(img.dataset.fpsTs || 0) < 600) continue;
        img.dataset.fpsTs = now;
        img.src = `/api/cameras/${c.id}/frame?t=${now}`;
      } else if (!img.getAttribute('src') || !img.getAttribute('src').includes('/stream')) {
        img.src = `/api/cameras/${c.id}/stream`;
      }
    }
  }, 250);
  state.tileTimer = setInterval(async () => {
    if (state.view !== 'scan' && state.view !== 'cameras') return;
    try {
      const fresh = await api('/api/cameras');
      const keyOf = (c) => [c.id, c.running, (c.status || {}).state, (c.status || {}).last_error || '',
                            (camLastDecision(c.status || {}) || {}).ts || 0];
      const changed = JSON.stringify(fresh.map(keyOf)) !== JSON.stringify(state.cams.map(keyOf));
      // a camera that just failed gets ONE plain-language line in the error log
      for (const c of fresh) {
        const st = c.status || {};
        const sig = `${c.id}|${st.last_error || ''}`;
        if (st.state === 'error' && st.last_error) {
          if (_camErrLogged.get(c.id) !== sig) {
            _camErrLogged.set(c.id, sig);
            logError('دوربین', `دوربین «${c.name}» وصل نشد`, st.last_error, 'cam_connect');
          }
        } else if (st.state === 'live') {
          _camErrLogged.delete(c.id);
        }
      }
      state.cams = fresh;
      if (changed) { renderCamGrid(); renderCamSelect(); updateCamBadge(); if (state.view === 'cameras') loadCamerasTable(); }
    } catch (e) { /* silent */ }
  }, 1800);
}

/* ───────────────────────────── cameras table ───────────────────────────── */
async function loadCamerasTable() {
  try {
    const list = await api('/api/cameras');
    state.cams = list;
    const body = $('#camTableBody');
    if (!list.length) { body.innerHTML = '<tr><td colspan="8" class="empty">دوربینی ثبت نشده است</td></tr>'; return; }
    body.innerHTML = list.map((c) => {
      const st = c.status || {};
      const stateTxt = st.state || 'stopped';
      const live = stateTxt === 'live';
      const connecting = stateTxt === 'connecting' || stateTxt === 'reconnecting';
      const failed = stateTxt === 'error';
      const ld = camLastDecision(st);
      return `<tr>
        <td><b>${esc(c.name)}</b>${c.note ? `<div class="small" style="color:var(--faint)">${esc(c.note)}</div>` : ''}</td>
        <td><span class="chip muted">${CAM_TYPE_LABEL[c.type] || c.type}</span></td>
        <td class="mono" style="font-size:11.5px;direction:ltr;text-align:left;max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(c.url)}">${esc(c.url)}</td>
        <td>${c.direction === 'exit' ? 'خروج' : c.direction === 'entry' ? 'ورود' : 'دوجهته'}</td>
        <td><span class="chip ${live ? 'ok' : failed ? 's0' : connecting ? 's2' : 'muted'}">${live ? 'زنده' : connecting ? 'در حال اتصال' : failed ? 'وصل نشد' : 'خاموش'}</span>
            ${st.last_error ? `<div class="small" style="color:var(--bad);max-width:230px;line-height:1.7" title="${esc(st.last_error)}">${esc(st.last_error)}</div>` : ''}
            ${live && st.resolution ? `<div class="small" style="color:var(--faint)">${esc(st.resolution)}</div>` : ''}</td>
        <td class="num">${live ? fa((st.stream_fps ?? st.fps ?? 0).toFixed(1)) + (st.analysis_fps != null ? `<div class="small" style="color:var(--faint)">تحلیل ${fa(Number(st.analysis_fps).toFixed(1))}</div>` : '') : '—'}</td>
        <td>${ld && ld.plate ? `<span class="plate-cell" style="font-size:13px">${esc(ld.plate)}</span>
              <span class="chip ${STATUS[ld.status]?.cls || 'muted'}" style="margin-inline-start:6px">${STATUS[ld.status]?.label || ''}</span>` : '—'}</td>
        <td style="white-space:nowrap;text-align:end">
          <button class="btn sm ${live ? '' : 'ok'}" data-act="${live ? 'stop' : 'start'}" data-id="${c.id}">${live ? 'توقف' : 'اتصال'}</button>
          <button class="btn sm ghost" data-act="test" data-id="${c.id}">تست</button>
          <button class="btn sm ghost" data-act="edit" data-id="${c.id}">ویرایش</button>
          <button class="btn sm ghost" data-act="del" data-id="${c.id}">حذف</button>
        </td>
      </tr>`;
    }).join('');
  } catch (e) { /* silent */ }
}

async function testCam(id) {
  toast('در حال تست اتصال… (تا ۱۰ ثانیه صبر کنید)');
  try {
    const r = await api(`/api/cameras/${id}/test`, { method: 'POST' });
    if (r.ok) {
      toast(`اتصال برقرار است — ${r.elapsed_ms ?? '?'} میلی‌ثانیه${r.resolution ? ' · ' + r.resolution : ''}`, 'ok');
    } else {
      const msg = r.error || 'خطای نامشخص';
      toast('اتصال برقرار نشد: ' + msg, 'err');
      logError('دوربین', 'تست اتصال دوربین ناموفق بود', msg + (r.detail ? ' — ' + r.detail : ''), 'cam_connect');
    }
  } catch (e) { toast(humanErr(e), 'err'); logError('دوربین', 'تست اتصال دوربین ناموفق بود', e.message || String(e), 'cam_connect'); }
}

/* ───────────────────────────── pipeline (frames) ───────────────────────────── */
const TARGET_FPS = 4;

function setNextStep(text, kind = '') {
  const el = $('#verdictNext');
  if (!el) return;
  if (!text) { el.classList.add('hidden'); el.textContent = ''; el.className = 'next-step hidden'; return; }
  el.className = 'next-step ' + kind;
  el.textContent = text;
  el.classList.remove('hidden');
}

function renderIdle(msg, sub) {
  $('#verdict').className = 'verdict idle';
  $('#verdictIcon').textContent = '◌';
  $('#verdictBig').textContent = msg || 'در انتظار تصویر';
  $('#verdictSub').textContent = sub || '';
  $('#charsWrap').classList.add('hidden');
  $('#residentBox').innerHTML = '';
  $('#steps').innerHTML = '';
  $('#voteHint').textContent = '';
  $('#soundTag').classList.add('hidden');
  setNextStep('');
}

const FRAME_ERR_TEXT = {
  plate_not_found: 'در این فریم پلاکی دیده نشد — دوربین را کمی نزدیک‌تر یا مقابل خودرو بگیرید',
  low_plate_confidence: 'پلاک دیده شد ولی هنوز واضح نیست — چند لحظه صبر کنید',
  empty_plate_crop: 'کادر پلاک خالی بود — دوباره تلاش می‌کنیم',
  no_characters: 'پلاک پیدا شد ولی کاراکترها خوانده نشد',
  plate_incomplete: 'پلاک ناقص خوانده شد — چند فریم دیگر لازم است',
  blurry: 'تصویر تار است — دوربین را ثابت نگه دارید',
};

function renderPending(read, plateTxt) {
  $('#verdict').className = 'verdict idle';
  $('#verdictIcon').textContent = '◌';
  $('#verdictBig').textContent = 'در حال تأیید…';
  $('#verdictSub').textContent = read?.reason || 'چند فریم دیگر لازم است';
  const why = FRAME_ERR_TEXT[read?.error || read?.reason] || '';
  if (why) $('#verdictSub').textContent = why;
  setNextStep('خودرو را مقابل دوربین نگه دارید تا پلاک کامل خوانده شود…');
  $('#soundTag').classList.add('hidden');
  $('#residentBox').innerHTML = '';
  if (plateTxt) {
    $('#charsWrap').classList.remove('hidden');
    $('#plateWidget').innerHTML = `<div class="plate-wrap">${plateWidgetHtml(plateTxt, { plain: true })}
      <div class="plate-caption">در حال تأیید — چند فریم دیگر</div></div>`;
  }
  renderSteps({ read, decision: null });
}

/* ---- پلاک ایران: تبدیل متن به قطعه‌های ویجت --------------------------------
   ورودی می‌تواند «۲۸ ی ۶۸۹ - ۲۳» یا «28-ی-689-23» باشد.                     */
function plateParts(plateText) {
  const t = String(plateText || '').replace(/[۰-۹]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d));
  const digits = (t.match(/\d/g) || []);
  const letters = (t.match(/[\u0600-\u06FFA-Za-z]/g) || []).filter((c) => c.trim());
  if (digits.length < 7 || !letters.length) return null;
  return { a: digits.slice(0, 2).join(''), letter: letters[0], c: digits.slice(2, 5).join(''), code: digits.slice(5, 7).join('') };
}

const PLATE_TYPE_CLASS = {
  'شخصی': '', 'تاکسی': 'type-taxi', 'دولتی': 'type-red', 'دیپلماتیک': 'type-diplomatic',
  'معلولین و جانبازان': 'type-green', 'عمومی': 'type-yellow', 'کشاورزی': 'type-yellow',
  'پلیس': 'type-green', 'نظامی': 'type-green', 'سپاه': 'type-green', 'سازمانی': 'type-green',
};

function plateWidgetHtml(plateText, opts = {}) {
  const p = plateParts(plateText);
  const cls = ['plate-widget', opts.size || '', PLATE_TYPE_CLASS[opts.type] || '', opts.plain ? 'plain' : ''].filter(Boolean).join(' ');
  if (!p) return `<div class="${cls}"><div class="digits">${esc(plateText || '—')}</div></div>`;
  const d = (x) => fa(x);
  return `<div class="${cls}" title="${esc(plateText)}" dir="ltr">
    <div class="pw-flag"><i></i><span>I.R.<br>IRAN</span></div>
    <div class="digits">${d(p.a)}</div>
    <div class="letter">${esc(p.letter)}</div>
    <div class="digits">${d(p.c)}</div>
    <div class="pw-prov"><b>ایران</b><span class="code">${p.code ? d(p.code) : '<span class="q">؟</span>'}</span></div>
  </div>`;
}

/* ویجت کوچک برای استفاده داخل جدول‌ها */
function plateInlineHtml(plateText, opts = {}) {
  return `<span class="plate-inline">${plateWidgetHtml(plateText, { ...opts, size: opts.size || 'xs', plain: true })}</span>`;
}

function renderDecision(out) {
  const d = out.decision;
  if (!d) { return; }
  state.lastDecision = out;
  const meta = STATUS[d.status] || { cls: 'muted', label: d.status_text || '—' };
  const cls = d.status === 1 ? 'allowed' : d.status === 0 ? 'denied' : 'unreg';
  $('#verdict').className = 'verdict ' + cls;
  $('#verdictIcon').textContent = d.status === 1 ? '✓' : d.status === 0 ? '✕' : '!';
  $('#verdictBig').textContent = (d.status_text || meta.label) + (d.duplicate ? ' (تکراری)' : '');
  $('#verdictSub').textContent = d.reason || '';
  const tag = $('#soundTag');
  tag.classList.remove('hidden');
  tag.textContent = d.sound === 'confirm' ? 'صدای تأیید' : d.sound === 'warning' ? 'صدای هشدار' : 'بدون صدا';

  // یک جملهٔ روشن: اپراتور باید بداند الان چه کار کند
  if (d.status === 1) {
    const who = d.resident && d.resident.full_name ? ` — ${d.resident.full_name}` : '';
    setNextStep(`این خودرو مجاز است${who}. اجازهٔ ورود بدهید.`, 'ok');
  } else if (d.status === 0) {
    setNextStep('این خودرو مجوز ندارد. اجازهٔ ورود ندهید.', 'bad');
  } else if (d.status === 2) {
    setNextStep('این پلاک در سامانه ثبت نشده است. اگر باید وارد شود، از پایین همین صفحه «ثبت خودرو» را بزنید.', 'warn');
  } else {
    setNextStep('');
  }

  $('#charsWrap').classList.remove('hidden');
  const ptype = (out.grammar && out.grammar.type) || '';
  const ptext = d.plate || out.plate || '';
  $('#plateWidget').innerHTML = `<div class="plate-wrap">${plateWidgetHtml(ptext, { type: ptype })}
    <div class="plate-caption"><span class="dot" style="background:${meta.color || 'var(--muted)'}"></span>${esc(ptype || d.status_text || '')}${out.grammar && out.grammar.province ? ' · ' + esc(out.grammar.province) : ''}${out.grammar && out.grammar.code ? ' · کد ' + fa(out.grammar.code) : ''}</div></div>`;

  const lat = $('#latencyTag');
  if (lat && out.elapsed_ms != null) lat.textContent = fa(out.elapsed_ms) + ' میلی‌ثانیه';

  renderSteps(out);
  renderOwner(d);
  renderFullMedia(out);
  showManual(d);
  playSoundForState(d.status);
  loadStats(); loadRecent(); loadHourChart();
}

/* v1.9.2 — عکس خودروی خوانده‌شده + عکس صاحب خودرو + دقت تشخیص در حالت کامل */
function renderFullMedia(out) {
  const box = $('#fcMedia');
  if (!box) return;
  const d = out.decision || {};
  const key = d.key || out.canonical || '';
  const carUrl = out.car_photo || out.frame ? frameUrl(out.car_photo || out.frame) : '';
  const ownerPhoto = out.owner_photo || (d.resident && d.resident.photo) || '';
  const ownerUrl = ownerPhoto ? photoUrl(ownerPhoto) + '?role=staff' : '';
  if (!carUrl && !key) { box.classList.add('hidden'); return; }
  box.classList.remove('hidden');

  const car = $('#fcCarImg');
  if (car) {
    if (carUrl) { car.src = carUrl; car.style.display = ''; } else { car.removeAttribute('src'); car.style.display = 'none'; }
  }
  const oImg = $('#fcOwnerImg'), oPh = $('#fcOwnerPh');
  if (oImg && oPh) {
    if (ownerUrl) { oImg.src = ownerUrl; oImg.style.display = ''; oPh.style.display = 'none'; }
    else { oImg.removeAttribute('src'); oImg.style.display = 'none'; oPh.style.display = ''; }
  }
  const nm = $('#fcOwnerName'), cf = $('#fcOwnerConf');
  if (nm) nm.textContent = (d.resident && d.resident.full_name) || (d.status === 1 ? 'مالک ثبت نشده' : '—');
  if (cf) {
    const sc = typeof (out.read && out.read.score) === 'number' ? out.read.score : d.confidence;
    cf.textContent = (sc != null && isFinite(sc)) ? `دقت تشخیص: ${fa(Math.round(Number(sc) * 100))}٪` : '';
  }
  state._fcKey = key;
  state._fcPlate = d.plate || out.plate || key;
}

function renderSteps(out) {
  const d = out.decision;
  const read = out.read || {};
  const steps = [
    { label: 'خواندن پلاک', ok: !!out.plate, run: !out.plate },
    { label: `تأیید چندفریمی (${fa(read.n_reads ?? 0)} قرائت)`, ok: read.status === 'confirmed', fail: read.status === 'unreadable' },
    { label: 'اعتبارسنجی گرامر پلاک', ok: out.grammar ? out.grammar.ok : !!d, fail: out.grammar && !out.grammar.ok },
    { label: 'تصمیم موتور تردد', ok: !!d, fail: false },
  ];
  $('#steps').innerHTML = steps.map((s) => `<div class="step ${s.ok ? 'done' : s.fail ? 'fail' : s.run ? 'run' : ''}">
    <i>${s.ok ? '✓' : s.fail ? '✕' : '·'}</i><span>${esc(s.label)}</span></div>`).join('');
  $('#voteHint').textContent = read.reason || '';
  const p = read.status === 'confirmed' ? 100 : Math.min(90, (read.n_reads ?? 0) * 25);
  const bar = $('#voteProgress');
  bar.style.display = read.status === 'confirmed' ? 'none' : 'block';
  bar.firstElementChild.style.width = p + '%';
}

function renderOwner(d) {
  const box = $('#residentBox');
  if (d.status !== 1 || !d.reveal_owner || !d.resident) { box.innerHTML = ''; return; }
  const r = d.resident;
  const photo = r.photo ? `<img src="${photoUrl(r.photo)}?role=staff" alt="">` : `<div class="avatar">${esc((r.full_name || '؟').slice(0, 1))}</div>`;
  box.innerHTML = `<div class="owner-box">
    ${photo}
    <div><b>${esc(r.full_name || '—')}</b><small>${esc(r.unit || '')}</small>
      ${r.phone ? `<small dir="ltr" style="text-align:right">${esc(r.phone)}</small>` : ''}</div>
    <span class="chip ok" style="margin-inline-start:auto">${esc(d.reason || 'مجاز')}</span>
  </div>`;
}

function showManual(d) {
  const box = $('#manualBox');
  if (d.status === 2 || d.status === 0) {
    box.classList.remove('hidden');
    $('#manualHint').textContent = d.status === 2
      ? 'این پلاک در پایگاه داده نیست. اگر باید مجاز باشد، ابتدا آن را در «ساکنان و خودروها» ثبت کنید.'
      : 'این پلاک مجوز معتبر ندارد یا مسدود است.';
    ensureManualPlateInput();
    const pre = plateParts(d.plate || '');
    if (pre) {
      $('#pi-manual-a').value = pre.a;
      $('#pi-manual-letter').value = pre.letter;
      $('#pi-manual-c').value = pre.c;
      $('#pi-manual-code').value = pre.code;
      $('#pi-manual-code').dispatchEvent(new Event('input', { bubbles: true }));
    } else {
      ['a', 'letter', 'c', 'code'].forEach((n) => { const el = $('#pi-manual-' + n); if (el) el.value = ''; });
      $('#pi-manual-a')?.dispatchEvent(new Event('input', { bubbles: true }));
    }
  } else box.classList.add('hidden');
}

async function sendFrame(b64, opts = {}) {
  // /api/stream/frame takes JSON (it used to be sent as multipart → every frame 422'd)
  const val = $('#cameraSel')?.value || 'webcam';
  let selLabel = $('#cameraSel')?.selectedOptions[0]?.textContent?.trim() || 'وب‌کم';
  const payload = {
    image_b64: b64,
    session: opts.session || state.session,
    camera: opts.camera || selLabel,
    mode: opts.mode || $('#modeSel')?.value || 'live',
  };
  if (opts.camera_id) payload.camera_id = Number(opts.camera_id);
  else if (!opts.camera && String(val).startsWith('cam:')) payload.camera_id = Number(String(val).slice(4));
  if (opts.direction) payload.direction = opts.direction;
  // v1.10.1 — optional per-call timeout: the easy-mode loops pass one so a
  // single hung request can never freeze recognition until a manual restart.
  // Callers that pass no timeoutMs keep the exact old behaviour.
  const ctrl = opts.timeoutMs ? new AbortController() : null;
  const killer = ctrl ? setTimeout(() => ctrl.abort(), opts.timeoutMs) : null;
  try {
    const r = await fetch('/api/stream/frame', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      ...(ctrl ? { signal: ctrl.signal } : {}),
    });
    if (!r.ok) {
      let msg = 'خطا در پردازش فریم (' + r.status + ')';
      try { const j = await r.json(); if (j && j.detail) msg += ' — ' + (typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)); } catch { /* keep */ }
      throw new Error(msg);
    }
    return await r.json();
  } finally {
    if (killer) clearTimeout(killer);
  }
}

async function submitFile(file, isVideo = false) {
  if (!file) return;
  if (isVideo) return scanVideoFile(file);
  const fd = new FormData();
  fd.append('file', file);
  fd.append('mode', $('#modeSel')?.value || 'live');
  fd.append('single', '1');
  setLive('آپلود تصویر');
  try {
    const out = await api('/api/recognize', { method: 'POST', body: fd });
    if (out.decision) renderDecision(out); else renderPending(out.read, out.plate);
  } catch (e) { toast(e.message, 'err'); renderIdle('خواندن تصویر ممکن نشد', e.message); }
  finally { setLive('آماده'); }
}

function setLive(txt) {
  const el = $('#liveText');
  if (el) el.textContent = txt;
  const d = $('#liveDot');
  if (d) d.querySelector('i').style.background = txt === 'آماده' ? 'var(--faint)' : 'var(--ok)';
}

function showFrameInBox(src) {
  $('#previewCard').classList.remove('hidden');
  const img = $('#still'), vid = $('#video'), ph = $('#videoPlaceholder');
  ph.classList.add('hidden');
  vid.classList.add('hidden');
  img.classList.remove('hidden');
  img.src = src;
  // a still is a frozen frame, not a live view — say so honestly
  if ($('#sourceTag')) $('#sourceTag').textContent = (src || '').startsWith('blob:') ? 'فیلم (فریم ثابت)' : 'تصویر';
  setLive('آماده');
}

const grabFrame = () => {
  const video = $('#video');
  if (!video || !video.videoWidth) return null;
  const c = document.createElement('canvas');
  c.width = video.videoWidth; c.height = video.videoHeight;
  c.getContext('2d').drawImage(video, 0, 0);
  return c.toDataURL('image/jpeg', 0.9);
};

/* Live webcam loop with back-pressure: never more than one frame in flight, and an
   adaptive interval (4 fps → down to ~1 fps) when the server/CPU is slow. Without this
   a slow machine queues frames faster than it can read them and the whole tab crawls. */
let _camBusy = false;
const _camBackoff = { ms: 1000 / 4, min: 1000 / 4, max: 1100, errs: 0 };

async function tick() {
  if (state.view !== 'scan' || !state.webcamActive || _camBusy) return;
  const b64 = grabFrame();
  if (!b64) return;
  _camBusy = true;
  const t0 = performance.now();
  try {
    const out = await sendFrame(b64);
    _camBackoff.errs = 0;
    if (out.decision) renderDecision(out);
    else if (out.read) renderPending(out.read, out.plate);
  } catch (e) {
    _camBackoff.errs += 1;
    if (_camBackoff.errs === 3) toast('پردازش فریم‌ها کند است — فاصلهٔ فریم‌ها بیشتر شد', 'err');
  } finally {
    _camBusy = false;
  }
  const took = performance.now() - t0;
  // v1.2.0 — ددلاین: دورهٔ کل = clamp(took×1.15) و فاصله فقط باقی‌ماندهٔ آن است.
  // قبلاً فاصله روی زمان پردازش اضافه می‌شد (دوره ≈ took×2.15) و سرعت عملاً نصف می‌شد.
  const period = Math.min(_camBackoff.max, Math.max(_camBackoff.min, took * 1.15));
  const gap = Math.max(0, period - took);
  if (gap !== _camBackoff.ms) {
    _camBackoff.ms = gap;
    scheduleCamTick();
  }
}

function scheduleCamTick() {
  clearTimeout(state.camTimer);
  state.camTimer = null;
  if (!state.webcamActive) return;
  state.camTimer = setTimeout(async () => { await tick(); scheduleCamTick(); }, _camBackoff.ms);
}

/* ═══════════ وب‌کم: چرا کار نمی‌کند و چطور راهش بیندازیم ═══════════ */
function camRequirement() {
  // getUserMedia only exists in a secure context (https, or http on localhost/127.0.0.1)
  const host = location.hostname;
  const local = ['localhost', '127.0.0.1', '::1', '[::1]'].includes(host) || location.protocol === 'https:';
  return { ok: local, host, secure: window.isSecureContext !== false };
}

function showCamProblem(html) {
  const box = $('#camProblem');
  if (!box) return;
  if (!html) { box.classList.add('hidden'); box.innerHTML = ''; return; }
  box.innerHTML = html;
  box.classList.remove('hidden');
}

function camErrText(err) {
  const name = (err && err.name) || '';
  if (name === 'NotAllowedError' || name === 'PermissionDeniedError' || name === 'SecurityError')
    return ['دسترسی وب‌کم رد شد', 'در نوار آدرس مرورگر روی آیکون 🔒 / دوربین بزنید و «دوربین» را روی Allow (اجازه) بگذارید، بعد صفحه را رفرش کنید. اگر ویندوز اجازه را بسته، از Settings → Privacy & security → Camera هم روشنش کنید.'];
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError')
    return ['وب‌کمی پیدا نشد', 'هیچ دوربینی به این دستگاه وصل نیست یا ویندوز آن را نمی‌بیند. یک وب‌کم USB وصل کنید، یا از «تصویر» / «فیلم کوتاه» / «تصویر نمونه» استفاده کنید (همه بدون دوربین کار می‌کنند).'];
  if (name === 'NotReadableError' || name === 'TrackStartError')
    return ['وب‌کم مشغول است', 'یک برنامهٔ دیگر (Teams، Zoom، Camera، مرورگر دیگر) دارد از دوربین استفاده می‌کند. آن را ببندید و دوباره «شروع وب‌کم» را بزنید.'];
  return ['وب‌کم باز نشد', String((err && err.message) || err || 'خطای ناشناخته')];
}

async function listCamDevices() {
  const sel = $('#camDeviceSel');
  if (!sel || !navigator.mediaDevices?.enumerateDevices) return [];
  try {
    const all = await navigator.mediaDevices.enumerateDevices();
    const cams = all.filter((d) => d.kind === 'videoinput');
    const cur = sel.value;
    sel.innerHTML = '<option value="">— خودکار —</option>' + cams.map((d, i) =>
      `<option value="${esc(d.deviceId)}">${esc(d.label || ('دوربین ' + fa(i + 1)))}</option>`).join('');
    if (cur) sel.value = cur;
    return cams;
  } catch { return []; }
}

async function startCamFeed() {
  stopCamFeed(true);                                   // never stack two streams
  const req = camRequirement();
  if (!req.ok || !navigator.mediaDevices?.getUserMedia) {
    const msg = req.secure ? 'این مرورگر از وب‌کم پشتیبانی نمی‌کند.'
      : `برای وب‌کم باید برنامه را از <b dir="ltr">http://localhost:8000</b> یا <b dir="ltr">https</b> باز کنید، نه از <b dir="ltr">${esc(req.host)}</b>. مرورگرها روی آدرس IP معمولی اجازهٔ دوربین نمی‌دهند.`;
    showCamProblem(`<b>وب‌کم روی این آدرس کار نمی‌کند.</b><br>${msg}`);
    toast('وب‌کم روی این آدرس مجاز نیست — روی همین کامپیوتر localhost:8000 را باز کنید', 'err');
    return;
  }
  const wantId = $('#camDeviceSel')?.value || '';
  $('#btnCam').disabled = true;
  try {
    // زنجیرهٔ جایگزین (v1.9.1): اگر محدودیت سخت‌گیرانه رد شد، ساده‌تر امتحان می‌کنیم.
    // قبلاً روی خیلی از وب‌کم‌های دسکتاپ OverconstrainedError می‌داد و «وب‌کم باز نشد».
    const stream = await ezOpenUserCamera(wantId);
    showCamProblem('');
    $('#previewCard').classList.remove('hidden');
    const video = $('#video');
    video.srcObject = stream;
    video.classList.remove('hidden');
    video.muted = true;
    video.setAttribute('playsinline', '');
    $('#still').classList.add('hidden');
    $('#videoPlaceholder').classList.add('hidden');
    const track = stream.getVideoTracks()[0];
    const lbl = (track?.label || '').replace(/\s*\(.*?\)\s*$/, '');
    $('#sourceTag').textContent = lbl ? 'وب‌کم: ' + lbl : 'وب‌کم';
    state.webcamActive = true;
    $('#btnStopCam').disabled = false;
    applySeniorMode();
    setLive('زنده');
    try { await video.play(); } catch { /* autoplay may still settle */ }
    listCamDevices();
    _camBackoff.ms = _camBackoff.min; _camBackoff.errs = 0; _camBusy = false;
    scheduleCamTick();
    toast(lbl ? `وب‌کم فعال شد (${lbl}) — تشخیص آغاز شد` : 'وب‌کم فعال شد — تشخیص آغاز شد', 'ok');
  } catch (e) {
    const [title, help] = camErrText(e);
    showCamProblem(`<b>${esc(title)}</b><br>${esc(help)}`);
    toast(title + ' — راهنما زیر دکمه‌ها آمد', 'err');
    logError('دوربین', title, (e && (e.name || e.message)) || String(e), 'webcam', help);
    $('#btnCam').disabled = false;
    applySeniorMode();
  }
}

function stopCamFeed(silent = false) {
  state.webcamActive = false;
  clearInterval(state.camTimer); clearTimeout(state.camTimer); state.camTimer = null; _camBusy = false;
  const video = $('#video');
  if (video?.srcObject) video.srcObject.getTracks().forEach((t) => t.stop());
  if (video) { video.srcObject = null; video.classList.add('hidden'); }
  if ($('#btnCam')) $('#btnCam').disabled = false;
  if ($('#btnStopCam')) $('#btnStopCam').disabled = true;
  applySeniorMode();
  if ($('#sourceTag')) $('#sourceTag').textContent = 'غیرفعال';
  if (!silent) {
    setLive('آماده');
    $('#previewCard').classList.add('hidden');
  }
}

/* راهنمای وب‌کم: تشخیص گام‌به‌گام و بررسی محیط */
function camHelpModal() {
  const req = camRequirement();
  const supported = !!(navigator.mediaDevices?.getUserMedia);
  const onPhone = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent || '');
  const rows = [
    ['آدرس باز شده', `<b dir="ltr">${esc(location.href.split('#')[0])}</b> ${req.ok ? '<span class="chip ok">مجاز</span>' : '<span class="chip bad">غیرمجاز</span>'}`],
    ['پشتیبانی مرورگر از دوربین', supported ? '<span class="chip ok">بله</span>' : '<span class="chip bad">خیر</span>'],
    ['محیط امن (secure context)', req.secure ? '<span class="chip ok">بله</span>' : '<span class="chip bad">خیر</span>'],
  ].map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('');

  const html = `
    <div class="table-wrap"><table class="tight"><tbody>${rows}</tbody></table></div>
    <h3 style="margin-top:16px">اگر وب‌کم باز نمی‌شود</h3>
    <ol class="help-list">
      <li>برنامه را روی <b dir="ltr">http://localhost:8000</b> باز کنید (نه با IP مثل <span dir="ltr">192.168.x.x</span>). مرورگرها دوربین را فقط روی localhost یا https می‌دهند.</li>
      <li>کنار نوار آدرس روی آیکون قفل/دوربین بزنید → «دوربین» را <b>اجازه (Allow)</b> کنید → صفحه را با <b>F5</b> تازه کنید.</li>
      <li>در ویندوز: <b>Settings → Privacy &amp; security → Camera</b> → «Camera access» و «Let apps access your camera» روشن باشد، و اجازهٔ Desktop apps هم روی On.</li>
      <li>اگر برنامهٔ دیگری (Teams/Zoom/Camera/مرورگر دیگر) از دوربین استفاده می‌کند، ببندیدش.</li>
      <li>در «دوربین (وب‌کم) این دستگاه» دوربین درست را انتخاب کنید (لپ‌تاپ‌ها گاهی دو دوربین دارند).</li>
      <li>اگر باز هم نشد، اصلاً لازم نیست: از دکمه‌های <b>«تصویر»</b>، <b>«فیلم کوتاه»</b> یا <b>«تصویر نمونه»</b> استفاده کنید — همه بدون وب‌کم کار می‌کنند.</li>
    </ol>
    <h3 style="margin-top:14px">برای استفادهٔ واقعی در پارکینگ</h3>
    <p class="hint">به‌جای وب‌کم، یک <b>دوربین IP</b> (RTSP/HTTP/MJPEG) در صفحهٔ «دوربین‌ها» ثبت کنید؛ آنجا روی سرور کار می‌کند،
      به مرورگر و اجازهٔ دوربین نیازی ندارد و از گوشی هم می‌توانید ببینید.
      <br><b>دوربین گوشی؟</b> با برنامهٔ <b>IP Webcam</b> گوشی را به یک دوربین IP تبدیل کنید —
      در «دوربین‌ها» → «افزودن دوربین IP» → دکمهٔ <b>«راهنمای کامل دوربین گوشی»</b>.</p>
    ${onPhone ? `<div class="warn-note" style="margin-top:12px"><b>شما این صفحه را از گوشی باز کرده‌اید.</b>
      مرورگرها روی گوشی فقط در اتصال <b>https</b> اجازهٔ دوربین می‌دهند؛ پس دکمهٔ «شروع وب‌کم» روی گوشی معمولاً کار نمی‌کند.
      برای دوربین گوشی از راه <b>IP Webcam</b> (بالا) استفاده کنید، یا همین صفحه را روی کامپیوتر با
      <span dir="ltr">http://localhost:8000</span> باز کنید.</div>` : ''}`;
  openModal('راهنمای وب‌کم', html, null);
}

/* ═══════════ فیلم کوتاه: پخش + خط زمان نتایج ═══════════ */
const clipState = { url: null, dur: 0, frames: [], out: null, local: null };

function clearClip() {
  const v = $('#clipVideo');
  if (v) { v.pause(); v.removeAttribute('src'); v.load(); }
  if (clipState.url) { URL.revokeObjectURL(clipState.url); clipState.url = null; }
  clipState.frames = []; clipState.dur = 0; clipState.out = null; clipState.local = null;
  $('#clipCard')?.classList.add('hidden');
  $('#clipCard')?.classList.remove('no-video');
}

function clipStatusMeta(st) {
  if (st === 1) return { cls: 'ok', label: 'مجاز' };
  if (st === 0) return { cls: 'bad', label: 'غیرمجاز' };
  if (st === 2) return { cls: 'warn', label: 'ثبت‌نشده' };
  return { cls: 'muted', label: 'بدون تصمیم' };
}

function showClipPlayer(file, out) {
  const vid = out.video || {};
  const dur = Number(vid.duration_s || 0);
  clearClip();
  clipState.dur = dur;
  clipState.frames = vid.frames || [];
  clipState.out = out;
  clipState.local = file || null;
  const v = $('#clipVideo');
  const card = $('#clipCard');
  card.classList.remove('hidden');
  card.classList.remove('no-video');
  $('#clipInfo').textContent = `مدت ${fa(dur.toFixed(1))} ثانیه · ${fa(vid.frames_sampled || 0)} فریم بررسی شد`;
  $('#clipSeek').value = '0';
  $('#clipTime').textContent = `0.0 / ${dur.toFixed(1)}`;
  v.loop = $('#clipLoop')?.checked || false;
  $('#clipWarn').classList.add('hidden');
  $('#clipThumbs').innerHTML = '';

  drawTimeline();
  wireClipPlayer();

  // Prefer what the server kept (same file, guaranteed same as what was analysed);
  // if the server did not keep it, fall back to the local file the user picked.
  if (vid.src) {
    clipState.url = null;
    v.src = vid.src;
  } else if (file) {
    clipState.url = URL.createObjectURL(file);
    v.src = clipState.url;
  }
  probeClip();
}

/* If this browser cannot decode the clip (e.g. HEVC/MKV or a codec Chrome lacks),
   say so plainly and show the frames we did read instead of an empty black box. */
async function probeClip() {
  const v = $('#clipVideo');
  const ok = await new Promise((resolve) => {
    let done = false;
    const finish = (val) => { if (!done) { done = true; resolve(val); } };
    const good = () => { if (v.readyState >= 1) finish(true); };
    v.addEventListener('loadedmetadata', good, { once: true });
    v.addEventListener('loadeddata', good, { once: true });
    v.addEventListener('canplay', good, { once: true });
    v.addEventListener('error', () => finish(false), { once: true });
    if (v.readyState >= 1) finish(true);
    // metadata arrives in a few hundred ms for a decodable clip; give it a fair chance
    setTimeout(() => finish(v.readyState >= 1), 4500);
  });
  if (ok) {
    $('#clipCard').classList.remove('no-video');
    $('#clipWarn').classList.add('hidden');
    v.play().catch(() => {});
    return;
  }
  $('#clipCard').classList.add('no-video');
  showClipThumbs();
}

function showClipThumbs() {
  const frames = clipState.frames || [];
  const box = $('#clipThumbs');
  box.innerHTML = frames.length ? frames.map((f, i) => {
    const m = clipStatusMeta(f.status ?? null);
    const disp = (f.display || f.plate || '').trim() || '—';
    return `<button class="clip-thumb" data-clip-t="${f.t != null ? f.t : i}">
      ${f.thumb ? `<img src="${frameUrl(f.thumb)}" alt="" loading="lazy" onerror="this.style.display='none'">` : '<span class="ph">—</span>'}
      <span class="ct-time">${fa((Number(f.t) || 0).toFixed(1))}s</span>
      <span class="ct-plate">${esc(disp)}</span>
      <span class="chip ${m.cls}">${m.label}</span>
    </button>`;
  }).join('') : '<div class="empty">فریمی ذخیره نشده است</div>';
  box.querySelectorAll('[data-clip-t]').forEach((b) => {
    b.addEventListener('click', () => {
      const t = Number(b.dataset.clipT) || 0;
      const v = $('#clipVideo');
      if (v?.src && !$('#clipCard').classList.contains('no-video')) v.currentTime = t;
    });
  });
  $('#clipWarn').classList.remove('hidden');
  $('#clipWarn').innerHTML = `<b>این مرورگر نمی‌تواند این فرمت فیلم را پخش کند.</b><br>
    فایل شما ذخیره شد و تشخیص انجام شد؛ فقط پخش تصویری در مرورگر ممکن نشد.
    برای پخش، فیلم را با فرمت <b dir="ltr">MP4 (H.264)</b> ذخیره کنید. فریم‌هایی که برنامه واقعاً خواند این پایین است:`;
  box.classList.remove('hidden');
}

function drawTimeline() {
  const tl = $('#clipTimeline');
  const span = Math.max(1, clipState.dur || 1);
  const marks = (clipState.frames || []).map((f, i) => {
    const m = clipStatusMeta(f.status ?? null);
    const t = f.t != null ? Number(f.t) : (span * (i + 0.5) / Math.max(1, clipState.frames.length));
    const pct = Math.min(100, Math.max(0, (t / span) * 100));
    const disp = (f.display || f.plate || '').trim() || '—';
    const tip = `${disp} · ${m.label}${f.elapsed_ms != null ? ' · ' + f.elapsed_ms + 'ms' : ''}${f.reason ? ' · ' + f.reason : ''}`;
    // labels near the start/end are anchored inward so they don't spill out of the track;
    // neighbouring labels alternate rows so close markers never overlap
    const align = pct < 9 ? 'left:0;transform:translateY(-6px);' : (pct > 91 ? 'right:0;transform:translateY(-6px);' : '');
    const row = i % 2 ? 'cm-label low' : '';
    return `<button class="clip-mark ${m.cls}" style="left:${pct.toFixed(2)}%" data-clip-t="${t}" title="${esc(tip)}">
      <span class="cm-dot"></span>
      <span class="cm-label ${row}" style="${align}">${esc(disp)}</span>
    </button>`;
  }).join('');
  tl.innerHTML = marks + '<div class="clip-cursor" id="clipCursor" style="left:0%"></div>';
  tl.querySelectorAll('[data-clip-t]').forEach((b) => {
    b.addEventListener('click', () => {
      const t = Number(b.dataset.clipT) || 0;
      const v = $('#clipVideo');
      if (v && v.src && !$('#clipCard').classList.contains('no-video')) {
        v.currentTime = Math.max(0, Math.min(t, (isFinite(v.duration) ? v.duration : span) - 0.05));
        v.pause();
        $('#btnClipPlay').textContent = '▶ پخش';
      }
    });
  });
}

function wireClipPlayer() {
  const v = $('#clipVideo');
  if (!v || v.dataset.wired) return;
  v.dataset.wired = '1';
  const dur = () => (isFinite(v.duration) && v.duration > 0 ? v.duration : (clipState.dur || 1));
  const sync = () => {
    const d = dur();
    const t = v.currentTime || 0;
    const pct = Math.min(100, Math.max(0, (t / d) * 100));
    const cur = $('#clipCursor');
    if (cur) cur.style.left = pct.toFixed(2) + '%';
    if ($('#clipSeek') && !$('#clipSeek').matches(':active')) $('#clipSeek').value = String(pct);
    if ($('#clipTime')) $('#clipTime').textContent = `${t.toFixed(1)} / ${d.toFixed(1)}`;
  };
  v.addEventListener('timeupdate', sync);
  v.addEventListener('loadedmetadata', () => { if (v.duration) clipState.dur = v.duration; sync(); });
  v.addEventListener('ended', () => { if ($('#btnClipPlay')) $('#btnClipPlay').textContent = '▶ پخش'; });
  v.addEventListener('play', () => { if ($('#btnClipPlay')) $('#btnClipPlay').textContent = '⏸ توقف'; });
  v.addEventListener('pause', () => { if ($('#btnClipPlay')) $('#btnClipPlay').textContent = '▶ پخش'; });
  $('#btnClipPlay')?.addEventListener('click', () => {
    if ($('#clipCard').classList.contains('no-video')) return;
    if (v.paused) v.play().catch(() => {}); else v.pause();
  });
  $('#clipSeek')?.addEventListener('input', (e) => {
    if ($('#clipCard').classList.contains('no-video')) return;
    const d = dur();
    v.currentTime = Math.max(0, Math.min(d - 0.02, (Number(e.target.value) / 100) * d));
  });
  $('#clipLoop')?.addEventListener('change', (e) => { v.loop = e.target.checked; });
  $('#btnClipClose')?.addEventListener('click', clearClip);
}

async function scanVideoFile(file) {
  if (!file) return;
  toast('در حال پردازش فیلم روی سرور…');
  setLive('پردازش فیلم');
  try { showFrameInBox(URL.createObjectURL(file)); } catch { /* preview only */ }
  const fd = new FormData();
  fd.append('file', file);
  fd.append('mode', $('#modeSel')?.value || 'live');
  fd.append('session', state.session);
  try {
    const out = await api('/api/recognize-video', { method: 'POST', body: fd });
    if (out.decision) renderDecision(out); else renderPending(out.read, out.plate);
    showClipPlayer(file, out);
    wireClipPlayer();
    if (out.video) toast(`فیلم بررسی شد — ${fa(out.video.frames_sampled)} فریم از ${fa(out.video.duration_s)} ثانیه`, 'ok');
    $('#clipCard')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (e) { toast(e.message, 'err'); }
  setLive('آماده');
}

/* ───────────────────────────── sounds page ───────────────────────────── */
const SOUND_STATES = [
  { id: 1, title: 'مجاز', hint: 'پلاک ثبت‌شده با مجوز فعال', color: 'var(--ok)' },
  { id: 0, title: 'غیرمجاز', hint: 'بدون مجوز معتبر یا مسدود — پیش‌فرض بی‌صدا', color: 'var(--bad)' },
  { id: 2, title: 'ثبت‌نشده', hint: 'پلاک در سامانه ثبت نشده است', color: 'var(--warn)' },
];

async function loadSoundsPage() {
  await loadSounds();
  const S = state.sound;
  const all = (S.builtin || []).map((f) => ({ file: f, label: f.replace(/\.wav$/, '') }))
    .concat((S.custom || []).map((c) => ({ file: c.file, label: c.label || c.file, custom: true, id: c.id })));

  $('#soundStates').innerHTML = SOUND_STATES.map((st) => {
    const cur = S.selected[String(st.id)] || '';
    const opts = all.map((s) => `<option value="${esc(s.file)}" ${s.file === cur ? 'selected' : ''}>${esc(s.label)}</option>`).join('');
    return `<div class="sound-card">
      <h4><i class="dot" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${st.color}"></i>${st.title}</h4>
      <select data-snd-state="${st.id}">${opts}</select>
      <div class="small" style="color:var(--faint)">${st.hint}</div>
      <div class="toolbar">
        <button class="btn sm ghost" data-snd-play="${st.id}">▶ پخش</button>
        ${st.id === 0 ? `<label class="switch" style="font-size:12px"><input type="checkbox" data-snd-mute="0" ${S.muted?.['0'] ? 'checked' : ''}><i></i><span>بی‌صدا</span></label>` : ''}
      </div>
    </div>`;
  }).join('');

  const listHtml = (arr) => arr.map((s) => `<div class="sound-item">
      <b title="${esc(s.label)}">${esc(s.label)}</b>
      <button data-play-file="${esc(s.file)}" title="پخش">▶</button>
      ${s.custom ? `<button data-del-file="${esc(s.file)}" title="حذف">✕</button>` : ''}
    </div>`).join('');

  $('#soundList').innerHTML = listHtml((S.builtin || []).map((f) => ({ file: f, label: f.replace(/\.wav$/, '').replace(/_/g, ' ') })));
  $('#customSoundList').innerHTML = (S.custom || []).length
    ? listHtml((S.custom || []).map((c) => ({ file: c.file, label: c.label || c.file, custom: true })))
    : '<div class="empty" style="grid-column:1/-1">صدای شخصی اضافه نکرده‌اید</div>';

  const vol = $('#volRange');
  vol.value = S.volume ?? 0.8;
  $('#volLabel').textContent = fa(Math.round((S.volume ?? 0.8) * 100)) + '٪';
}

async function setSoundState(st, file) {
  try {
    // JSON endpoint (it accepts form data too, but JSON lets api() surface a
    // proper Persian error instead of silently throwing away a 4xx response)
    await api('/api/sounds/select', { method: 'POST', body: { state: Number(st), file } });
    await loadSounds();
    toast('صدا ذخیره شد', 'ok');
  } catch (e) { toast(e.message, 'err'); }
}

async function uploadSound() {
  const f = $('#sndFile')?.files?.[0];
  if (!f) return toast('ابتدا یک فایل صوتی انتخاب کنید', 'err');
  const fd = new FormData();
  fd.append('file', f);
  fd.append('label', $('#sndLabel')?.value?.trim() || 'صدای شخصی');
  fd.append('state', $('#sndForState')?.value || '1');
  try {
    const r = await api('/api/sounds/upload', { method: 'POST', body: fd });
    toast('صدا آپلود شد: ' + (r.label || ''), 'ok');
    $('#sndLabel').value = ''; $('#sndFile').value = '';
    await loadSoundsPage();
  } catch (e) { toast(e.message, 'err'); }
}

/* ───────────────────────────── residents / vehicles ───────────────────────────── */
const ROLE_LABEL = { resident: 'ساکن', tenant: 'مستأجر', owner: 'مالک', guest: 'مهمان', staff: 'کارمند' };

async function loadResidents() {
  try {
    const rows = await api('/api/residents');
    const body = $('#residentsBody');
    if (!rows.length) { body.innerHTML = '<tr><td colspan="7" class="empty">ساکنی ثبت نشده است</td></tr>'; return; }
    body.innerHTML = rows.map((r) => `<tr>
      <td><b>${esc(r.full_name)}</b>
        <div class="small" style="color:var(--faint)">${ROLE_LABEL[r.role] || r.role || '—'}${r.active ? '' : ' · غیرفعال'}</div></td>
      <td class="wrap">${esc(r.unit || '—')}</td>
      <td class="mono small" dir="ltr" style="text-align:right">${esc(r.phone || '—')}</td>
      <td class="num">${fa(r.vehicle_count ?? 0)}</td>
      <td class="acts">
        <button class="btn sm ghost" data-res-edit="${r.id}" title="ویرایش">✎</button>
        <button class="btn sm ghost" data-res-del="${r.id}" title="حذف">🗑</button>
      </td>
    </tr>`).join('');
  } catch (e) { /* silent */ }
}

async function loadVehicles() {
  try {
    const rows = await api('/api/vehicles');
    state.vehicles = rows;
    const body = $('#vehiclesBody');
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="6" class="empty">خودرویی ثبت نشده است — «+ خودرو جدید» را بزنید</td></tr>';
      loadResidentsExtra(rows);
      return;
    }
    // v1.9.2 — هر ردیف: عکس مالک، پلاک، مالک/واحد، تلفن، وضعیت و دکمه‌ها (یک قالب واحد)
    body.innerHTML = rows.map((v) => {
      const ph = v.resident_photo
        ? `<img class="thumb ov-thumb" src="${photoUrl(v.resident_photo)}?role=staff" alt="" loading="lazy"
                onclick="ownerPhotoModal(${v.resident_id || 0}, '${esc(v.resident_name || '')}', '${esc(v.plate_key || '')}')">`
        : `<div class="avatar ov-thumb" title="بدون عکس — برای افزودن کلیک کنید"
                onclick="ownerPhotoModal(${v.resident_id || 0}, '${esc(v.resident_name || '')}', '${esc(v.plate_key || '')}')">${esc((v.resident_name || '؟').slice(0, 1))}</div>`;
      return `<tr>
      <td>${ph}</td>
      <td>${plateInlineHtml(v.plate_display, { type: v.plate_type })}
        <div class="small" style="color:var(--faint);margin-top:4px">${esc(v.make || '')} ${esc(v.color || '')}${v.plate_type ? ' · ' + esc(v.plate_type) : ''}</div></td>
      <td class="wrap">${esc(v.resident_name || '—')}<div class="small" style="color:var(--faint)">${esc(v.unit || '')}</div></td>
      <td class="mono small" dir="ltr" style="text-align:right">${esc(v.resident_phone || '—')}</td>
      <td>${v.active_permits ? `<span class="chip ok">مجوز فعال</span>` : `<span class="chip s0">بدون مجوز</span>`}
          ${v.blocked ? `<span class="chip bad" style="margin-top:4px">مسدود</span>` : ''}</td>
      <td class="acts">
        <button class="btn sm ghost" data-veh-permits="${v.id}" title="مجوزها">🎫</button>
        <button class="btn sm ghost" data-veh-edit="${v.id}" title="ویرایش">✎</button>
        <button class="btn sm ghost" data-veh-toggle="${v.id}" title="${v.blocked ? 'رفع مسدودی' : 'مسدود کردن'}">${v.blocked ? '🔓' : '🔒'}</button>
        <button class="btn sm ghost" data-veh-del="${v.id}" title="حذف">🗑</button>
      </td>
    </tr>`; }).join('');
    loadResidentsExtra(rows);
  } catch (e) { /* silent */ }
}

/* مالکانی که خودرو دارند در جدول بالا دیده می‌شوند؛ این کارت فقط مالکان بی‌خودرو
   (یا اگر چیزی جز آن‌ها نبود، همه) را نشان می‌دهد تا صفحه شلوغ نشود. */
function loadResidentsExtra(vehicles) {
  const card = $('#residentsCard');
  const body = $('#residentsBody');
  if (!card || !body) return;
  api('/api/residents').then((rows) => {
    const withCar = new Set((vehicles || []).map((v) => Number(v.resident_id)).filter(Boolean));
    const lonely = rows.filter((r) => !withCar.has(Number(r.id)));
    // v1.9.2: only owners WITHOUT a car appear here; when everyone already has a
    // vehicle this card stays closed (the unified table above already shows them)
    if (!lonely.length) { card.classList.add('hidden'); return; }
    const list = lonely;
    card.classList.remove('hidden');
    body.innerHTML = list.map((r) => `<tr>
      <td><b>${esc(r.full_name)}</b>
        <div class="small" style="color:var(--faint)">${ROLE_LABEL[r.role] || r.role || '—'}${r.active ? '' : ' · غیرفعال'}</div></td>
      <td class="wrap">${esc(r.unit || '—')}</td>
      <td class="mono small" dir="ltr" style="text-align:right">${esc(r.phone || '—')}</td>
      <td class="num">${fa(r.vehicle_count ?? 0)}</td>
      <td class="acts">
        <button class="btn sm ghost" data-res-edit="${r.id}" title="ویرایش">✎</button>
        <button class="btn sm ghost" data-res-del="${r.id}" title="حذف">🗑</button>
      </td>
    </tr>`).join('');
  }).catch(() => {});
}

/* ——— عکس مالک: دیدن / آپلود / حذف از همان جدول ——— */
function ownerPhotoModal(rid, name, plateKey) {
  const key = plateKey || '';
  const html = `<div class="owner-ph-wrap" id="opWrap"></div>
    <div class="hint" style="margin-top:10px">
      عکس فقط در حالت مجاز و برای نگهبان/مدیر نمایش داده می‌شود. عکس بزرگ‌تر از ۶۴۰ پیکسل
      خودکار کوچک می‌شود.
    </div>
    <input id="opFile" type="file" accept="image/*" class="hidden">`;
  openModal(`عکس صاحب خودرو${name ? ' — ' + name : ''}`, html, async () => true, 'بستن');
  const wrap = $('#opWrap');
  const loadPhoto = async () => {
    try {
      const rows = await api('/api/residents');
      const me = rows.find((r) => Number(r.id) === Number(rid)) || null;
      const p = me && me.photo ? `/photos/${String(me.photo).split('/').pop()}?role=staff` : '';
      renderOwnerPhotoBox(wrap, p, me, plateKey);
    } catch { renderOwnerPhotoBox(wrap, '', null, plateKey); }
  };
  loadPhoto();
}

function renderOwnerPhotoBox(wrap, photoUrl_, me, plateKey) {
  if (!wrap) return;
  wrap.innerHTML = `
    <div style="display:grid;grid-template-columns:140px 1fr;gap:14px;align-items:center">
      ${photoUrl_ ? `<img src="${photoUrl_}?t=${Date.now()}" style="width:140px;height:140px;object-fit:cover;border-radius:16px;border:1px solid var(--line-2)">`
                  : `<div class="avatar" style="width:140px;height:140px;font-size:44px;border-radius:16px;display:grid;place-items:center">${esc((me && me.full_name || '؟').slice(0, 1))}</div>`}
      <div>
        <div style="font-weight:800;margin-bottom:4px">${esc((me && me.full_name) || 'بدون نام')}</div>
        <div class="small" style="color:var(--muted)">${esc((me && me.unit) || '')}</div>
        <div class="toolbar" style="margin-top:12px">
          <button class="btn primary sm" id="opPick" type="button">${photoUrl_ ? 'تغییر عکس' : 'افزودن عکس'}</button>
          ${photoUrl_ ? '<button class="btn danger sm" id="opDel" type="button">حذف عکس</button>' : ''}
        </div>
      </div>
    </div>`;
  $('#opPick')?.addEventListener('click', () => {
    const inp = $('#opFile');
    if (!inp) return;
    inp.onchange = async () => {
      const f = inp.files && inp.files[0];
      inp.value = '';
      if (!f) return;
      const fd = new FormData();
      if (me && me.id) { fd.append('file', f); await sendResidentPhoto(me.id, fd, wrap, me, plateKey); }
      else { fd.append('plate', plateKey); fd.append('file', f); await sendPlatePhoto(plateKey, fd, wrap, me, plateKey); }
    };
    inp.click();
  });
  $('#opDel')?.addEventListener('click', async () => {
    if (!me || !me.id) return;
    try {
      await api(`/api/residents/${me.id}`, { method: 'PUT', body: { photo: null } });
      toast('عکس حذف شد', 'ok');
      renderOwnerPhotoBox(wrap, '', me, plateKey);
      loadVehicles();
    } catch (e) { toast(e.message, 'err'); }
  });
}

async function sendResidentPhoto(rid, fd, wrap, me, plateKey) {
  try {
    const r = await api(`/api/residents/${rid}/photo`, { method: 'POST', body: fd });
    toast('عکس ذخیره شد', 'ok');
    renderOwnerPhotoBox(wrap, r.url || `/photos/${r.photo}?role=staff`, me, plateKey);
    loadVehicles();
  } catch (e) { toast(e.message || 'ذخیرهٔ عکس ممکن نشد', 'err'); }
}

async function sendPlatePhoto(plateKey, fd, wrap, me, plateKey2) {
  try {
    const r = await api('/api/owner-photo', { method: 'POST', body: fd });
    toast('عکس ذخیره شد', 'ok');
    renderOwnerPhotoBox(wrap, r.url || `/photos/${r.photo}?role=staff`, me, plateKey2);
    loadVehicles();
  } catch (e) { toast(e.message || 'ذخیرهٔ عکس ممکن نشد', 'err'); }
}

async function loadUnregistered() {
  try {
    const rows = await api('/api/unregistered?only_open=true');
    const card = $('#unregisteredCard');
    if (!rows.length) { card.classList.add('hidden'); return; }
    card.classList.remove('hidden');
    $('#unregBody').innerHTML = rows.map((u) => `<tr>
      <td class="small">${fmtTime(u.ts)}</td>
      <td>${plateInlineHtml(u.plate_display || u.plate_key, { size: 'xs' })}</td>
      <td class="num">${fmtNum(u.confidence ?? 0)}</td>
      <td>${u.frame ? `<img class="thumb" style="width:46px;height:32px;border-radius:7px;object-fit:cover;cursor:zoom-in" loading="lazy" onerror="this.style.visibility='hidden'" src="${frameUrl(u.frame)}" onclick="showFrame('${frameUrl(u.frame)}')" alt="">` : '—'}</td>
      <td style="white-space:nowrap"><button class="btn sm primary" data-unreg-add="${u.id}" data-plate="${esc(u.plate_display || '')}">ثبت خودرو</button>
        <button class="btn sm ghost" data-unreg-resolve="${u.id}" title="بستن بدون ثبت">حل شد</button></td>
    </tr>`).join('');
  } catch (e) { /* silent */ }
}

/* ───────────────────────────── log ───────────────────────────── */
async function loadLog() {
  try {
    const p = new URLSearchParams({ limit: '300' });
    const st = $('#fStatus').value, dir = $('#fDir').value, plate = en($('#fPlate').value.trim()), days = $('#fDays').value;
    if (st !== '') p.set('status', st);
    if (dir) p.set('direction', dir);
    if (plate) p.set('plate', plate);
    if (days) p.set('days', days);
    const rows = await api('/api/events?' + p.toString());
    state.logRows = rows;
    const body = $('#logBody');
    if (!rows.length) { body.innerHTML = '<tr><td colspan="10" class="empty">رخدادی یافت نشد</td></tr>'; return; }
    body.innerHTML = rows.map((e) => {
      const stt = STATUS[e.status] || { cls: 'muted', label: e.status_text || '—' };
      const src = e.decision_source === 'manual' ? 'دستی' : e.decision_source === 'auto-single' ? 'تک‌فریم' : 'خودکار';
      return `<tr>
        <td class="small mono" style="white-space:nowrap">${fmtTime(e.ts)}</td>
        <td>${plateInlineHtml(e.plate_display || e.plate_key || '—', { size: 'xs' })}</td>
        <td>${dirLabel(e.direction)}</td>
        <td><span class="chip ${stt.cls}">${esc(stt.label)}</span></td>
        <td><span class="chip muted">${src}</span></td>
        <td class="num">${e.confidence != null ? fmtNum(e.confidence) : '—'}</td>
        <td class="small wrap" style="max-width:300px">${esc(e.reason || '—')}</td>
        <td class="small">${e.decision_source === 'manual' ? 'اپراتور' : esc(e.camera || '—')}</td>
        <td>${e.frame ? `<img class="thumb" style="width:46px;height:32px;border-radius:7px;object-fit:cover;cursor:zoom-in" loading="lazy" onerror="this.style.visibility='hidden'" src="${frameUrl(e.frame)}" onclick="showFrame('${frameUrl(e.frame)}')" alt="">` : '—'}</td>
        <td class="num">${e.duration_minutes != null ? fa(Math.round(e.duration_minutes)) + ' دقیقه' : '—'}</td>
      </tr>`;
    }).join('');
  } catch (e) { /* silent */ }
}

function exportLogCsv() {
  const rows = state.logRows || [];
  if (!rows.length) return toast('داده‌ای برای خروجی نیست', 'err');
  const head = ['زمان', 'پلاک', 'جهت', 'وضعیت', 'منبع', 'اطمینان', 'توضیح', 'دوربین', 'مدت توقف'];
  const lines = [head.join(',')].concat(rows.map((e) => [
    e.ts, e.plate_display || e.plate_key || '', dirLabel(e.direction), STATUS[e.status]?.label || e.status_text || '',
    e.decision_source || '', e.confidence ?? '', (e.reason || '').replace(/,/g, ' '), e.camera || '', e.duration_minutes ?? '',
  ].map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')));
  const blob = new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'parking-log-' + new Date().toISOString().slice(0, 10) + '.csv';
  a.click();
  toast('فایل CSV ساخته شد', 'ok');
}

/* ───────────────────────────── settings ───────────────────────────── */
async function loadSettings() {
  try {
    const s = await api('/api/settings');
    $('#setSiteName').value = s.site_name || '';
    $('#setCapacity').value = en(s.capacity || '40');
    $('#setRetention').value = en(s.retention_days || '30');
    $('#setMinAgree').value = en(s.min_agree || '2');
    $('#setMinScore').value = en(s.min_score || '0.62');
    $('#setCamMinConf').value = en(s.camera_min_conf || '0.55');
    $('#setDedupe').value = en(s.dedupe_seconds || '20');
    $('#setSpeed').value = s.speed_profile || 'fast';
    $('#setEngine').value = s.engine || 'yolo11';
    // v1.9.2 — «چند ثانیه صبر» و اینکه در کارت نتیجه چه دیده شود
    if ($('#setHold')) $('#setHold').value = en(s.hold_seconds ?? '6');
    if ($('#setVoteWindow')) $('#setVoteWindow').value = en(s.vote_window ?? '12');
    if ($('#setHoldSkip')) $('#setHoldSkip').value = String(s.hold_skip_on_new_plate ?? '1');
    const _chk = (id, key, dflt) => { const el = $(id); if (el) el.checked = String(s[key] ?? dflt) === '1'; };
    _chk('#setShowOwnerPhoto', 'show_owner_photo', '1');
    _chk('#setShowCarPhoto', 'show_car_photo', '1');
    _chk('#setShowConfidence', 'show_confidence', '1');
    _chk('#setShowPlateCard', 'show_plate_card', '1');
    updateEngineHint();
    updateSpeedHint();
    const h = await api('/api/health');
    let ver = {};
    try { ver = await api('/api/version'); } catch (e) { /* optional */ }
    const hist = (ver.history || []).slice().reverse();
    $('#sysInfo').innerHTML = `
      <div>وضعیت موتور: <b class="chip ${h.ok ? 'ok' : 'bad'}">${h.ok ? 'فعال' : 'خطا'}</b></div>
      <div>نسخه سامانه: <b>${esc(ver.version || h.version || '—')}</b></div>
      <div>موتور تشخیص: <b>${esc(h.engine === 'yolo26' ? 'YOLO26 (موتور دوم)' : 'YOLO11 (موتور اصلی)')}</b></div>
      <div>پروفایل سرعت: <b>${esc(h.speed_profile || '—')}</b></div>
      <div>هسته‌های پردازشی موتور: <b>${fa(h.threads ?? '—')}</b></div>
      <div>مدل‌های بارگذاری‌شده: <b>${fa((h.models || []).length)}</b></div>
      ${hist.length ? `<div style="margin-top:10px;border-top:1px solid var(--line);padding-top:10px"><b style="color:var(--txt-2)">تاریخچه نسخه‌ها</b>
        ${hist.map((x) => `<div style="font-size:11.5px;color:var(--muted);margin-top:4px"><b style="color:var(--txt-2)">v${esc(x.version)}</b> — ${esc(x.title || '')}</div>`).join('')}
      </div>` : ''}`;
  } catch (e) { /* silent */ }
}

function updateEngineHint() {
  const hints = {
    yolo11: 'موتور اصلی: سه مرحلهٔ خودرو ← پلاک ← کاراکتر با YOLO11 و رأی‌گیری چندفریمی؛ دقت خوب و سازگار با همهٔ تنظیمات قبلی.',
    yolo26: 'موتور دوم: تشخیص ماشین/پلاک و کاراکترها با YOLO26 بدون NMS؛ سریع‌تر و مقاوم‌تر به تاری و کم‌نوری. اگر مشکلی دیدید، موتور اصلی را برگردانید.',
  };
  const el = $('#engineHint');
  if (el) el.textContent = hints[$('#setEngine') && $('#setEngine').value] || '';
}

function updateSpeedHint() {
  const hints = {
    fast: 'سریع: تشخیص با اندازه‌های کوچک‌تر انجام می‌شود؛ برای دوربین زنده و CPU معمولی بهترین گزینه است (تقریباً ۲ برابر سریع‌تر).',
    balanced: 'متعادل: تعادل خوبی بین سرعت و خواندن پلاک‌های دورتر.',
    accurate: 'دقیق: ابتدا با اندازه کامل و در صورت نیاز یکبار دیگر تلاش می‌کند؛ برای عکس‌های سخت و پلاک‌های دور.',
  };
  $('#speedHint').textContent = hints[$('#setSpeed').value] || '';
}

async function saveSettings() {
  const body = {
    site_name: $('#setSiteName').value.trim(),
    capacity: en($('#setCapacity').value),
    retention_days: en($('#setRetention').value),
    min_agree: en($('#setMinAgree').value),
    min_score: en($('#setMinScore').value),
    camera_min_conf: en($('#setCamMinConf').value),
    dedupe_seconds: en($('#setDedupe').value),
    speed_profile: $('#setSpeed').value,
    engine: $('#setEngine').value,
    hold_seconds: en($('#setHold')?.value ?? '6'),
    vote_window: en($('#setVoteWindow')?.value ?? '12'),
    hold_skip_on_new_plate: $('#setHoldSkip')?.value ?? '1',
    show_owner_photo: $('#setShowOwnerPhoto')?.checked ? '1' : '0',
    show_car_photo: $('#setShowCarPhoto')?.checked ? '1' : '0',
    show_confidence: $('#setShowConfidence')?.checked ? '1' : '0',
    show_plate_card: $('#setShowPlateCard')?.checked ? '1' : '0',
  };
  try {
    await api('/api/settings', { method: 'PUT', body });
    const s = await api('/api/settings');
    $('#siteName').textContent = s.site_name || 'پارکینگ مجتمع';
    toast('تنظیمات ذخیره شد', 'ok');
    loadSettings();
    ez._cfgLoaded = false;
    if (state.simple) refreshEasy();
  } catch (e) { toast(e.message, 'err'); }
}

/* ───────────────────────────── modal ───────────────────────────── */
let _modalSave = null;
function openModal(title, html, onSave, saveLabel = 'ذخیره') {
  _modalSave = onSave;
  const root = $('#modalRoot');
  root.innerHTML = `<div class="modal-back" id="modalBack">
    <div class="modal" role="dialog" aria-modal="true">
      ${onSave ? '' : `<button class="modal-close" id="modalClose">×</button>`}
      <h2>${esc(title)}</h2>
      ${html}
      ${onSave ? `<div class="toolbar"><button class="btn primary" id="modalSave">${esc(saveLabel)}</button>
        <button class="btn" id="modalClose">انصراف</button></div>` : ''}
    </div></div>`;
  const close = () => { root.innerHTML = ''; _modalSave = null; };
  $('#modalClose')?.addEventListener('click', close);
  $('#modalBack')?.addEventListener('click', (e) => { if (e.target.id === 'modalBack') close(); });
  const save = $('#modalSave');
  if (save) save.addEventListener('click', async () => {
    try { const ok = await _modalSave?.(); if (ok !== false) close(); }
    catch (err) { toast(err.message, 'err'); }
  });
  root.querySelector('input,select,textarea')?.focus();
}

/* ───────────────────────────── global events ───────────────────────────── */
function bind() {
  $$('.side-nav button').forEach((b) => b.addEventListener('click', () => switchView(b.dataset.view)));
  $('#hamburger')?.addEventListener('click', openSide);
  $('#sideClose')?.addEventListener('click', closeSide);
  $('#sideBackdrop')?.addEventListener('click', closeSide);
  $$('[data-goto]').forEach((b) => b.addEventListener('click', () => switchView(b.dataset.goto)));

  $('#btnAddCam')?.addEventListener('click', () => openCamModal());
  $('#btnAddCamQuick')?.addEventListener('click', () => openCamModal());
  $('#btnRefreshCams')?.addEventListener('click', () => { loadCameras(); if (state.view === 'cameras') loadCamerasTable(); });

  // اگر آدرس امن نیست (با IP باز شده)، همان اول به اپراتور بگوییم — نه بعد از کلیک
  (function warnIfWebcamCannotWork() {
    const req = camRequirement();
    if (!req.ok || !navigator.mediaDevices?.getUserMedia) {
      const msg = req.secure === false
        ? 'این مرورگر از دوربین پشتیبانی نمی‌کند.'
        : `وب‌کم فقط روی <b dir="ltr">http://localhost:8000</b> کار می‌کند — صفحه با <b dir="ltr">${esc(req.host)}</b> باز شده است. برای دوربین گوشی/دوربین IP به «دوربین‌ها» بروید.`;
      showCamProblem(`<b>وب‌کم روی این آدرس کار نمی‌کند.</b><br>${msg}`);
    }
  })();
  $('#btnCam')?.addEventListener('click', startCamFeed);
  $('#btnStopCam')?.addEventListener('click', () => stopCamFeed());
  $('#btnBigStart')?.addEventListener('click', bigStart);
  $('#btnBigStop')?.addEventListener('click', bigStop);
  $('#cameraSel')?.addEventListener('change', syncBigButtons);
  $('#btnHelp')?.addEventListener('click', simpleHelpModal);
  $('#btnBig')?.addEventListener('click', () => setBig(!state.big));
  $('#simpleChk')?.addEventListener('change', (e) => { setSimple(e.target.checked); toast(state.simple ? 'حالت ساده روشن شد' : 'همهٔ بخش‌ها نمایش داده می‌شود', 'ok'); });
  $('#btnSimpleHelp')?.addEventListener('click', simpleHelpModal);
  $('#btnRefreshErr')?.addEventListener('click', loadErrors);
  $('#btnClearErr')?.addEventListener('click', async () => {
    if (!confirm('فهرست خطاها پاک شود؟')) return;
    try { await api('/api/errors', { method: 'DELETE' }); toast('فهرست خطاها پاک شد', 'ok'); loadErrors(); refreshErrBadge(); }
    catch (e) { toast(humanErr(e), 'err'); }
  });
  $('#btnCamHelp')?.addEventListener('click', camHelpModal);
  // enumerate devices on load so the picker is populated before the first click
  listCamDevices();
  navigator.mediaDevices?.addEventListener?.('devicechange', () => listCamDevices());
  $('#fileImg')?.addEventListener('change', (e) => submitFile(e.target.files[0], false));
  $('#fileVid')?.addEventListener('change', (e) => submitFile(e.target.files[0], true));
  $('#btnSample')?.addEventListener('click', async () => {
    const fd = new FormData();
    fd.append('session', state.session);
    fd.append('mode', $('#modeSel')?.value || 'live');
    try {
      const out = await api('/api/sample', { method: 'POST', body: fd });
      if (out.decision) renderDecision(out); else renderPending(out.read, out.plate);
      if (out.frame) showFrameInBox(frameUrl(out.frame));
    } catch (e) { toast(e.message, 'err'); }
  });
  $('#btnReset')?.addEventListener('click', async () => {
    const fd = new FormData(); fd.append('session', state.session);
    await fetch('/api/stream/reset', { method: 'POST', body: fd });
    state.voteProgress = 0;
    renderIdle('قرائت‌ها پاک شد', 'آماده دریافت تصویر جدید');
  });
  // v1.9.2 — افزودن عکس مالک از کارت نتیجهٔ حالت کامل
  $('#fcCarAdd')?.addEventListener('click', () => $('#fcPhotoFile')?.click());
  $('#fcPhotoFile')?.addEventListener('change', async (e) => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!f) return;
    const plate = state._fcPlate || '';
    if (!plate) { toast('اول پلاک خوانده شود', 'err'); return; }
    const fd = new FormData();
    fd.append('plate', plate);
    fd.append('file', f);
    try {
      const r = await api('/api/owner-photo', { method: 'POST', body: fd });
      toast('عکس ذخیره شد', 'ok');
      if (state.lastDecision) {
        state.lastDecision.owner_photo = r.photo;
        if (state.lastDecision.decision && state.lastDecision.decision.resident) {
          state.lastDecision.decision.resident.photo = r.photo;
        }
        renderFullMedia(state.lastDecision);
      }
    } catch (err) { toast(err.message || 'ذخیرهٔ عکس ممکن نشد', 'err'); }
  });
  $('#btnManualApprove')?.addEventListener('click', () => manualDecision(true));
  $('#btnManualDeny')?.addEventListener('click', () => manualDecision(false));
  $('#btnRefreshLog')?.addEventListener('click', loadLog);
  $('#fPlate')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') loadLog(); });
  ['fStatus', 'fDir', 'fDays'].forEach((id) => $('#' + id)?.addEventListener('change', loadLog));
  $('#btnExportLog')?.addEventListener('click', exportLogCsv);
  $('#btnAddResident')?.addEventListener('click', () => openResidentModal());
  $('#btnAddVehicle')?.addEventListener('click', () => openVehicleModal());
  $('#btnSaveSettings')?.addEventListener('click', saveSettings);
  $('#setSpeed')?.addEventListener('change', updateSpeedHint);
  $('#btnTestSound')?.addEventListener('click', () => {
    playObjectionDemo();
  });
  $('#btnPurge')?.addEventListener('click', async () => {
    if (!confirm('تصاویر قدیمی‌تر از مدت نگهداری پاک شوند؟')) return;
    try { const r = await api('/api/maintenance/purge', { method: 'POST' }); toast('پاک‌سازی انجام شد', 'ok'); } catch (e) { toast(e.message, 'err'); }
  });

  // sounds page interactions
  $('#btnUploadSound')?.addEventListener('click', uploadSound);
  $('#volRange')?.addEventListener('input', async (e) => {
    const v = Number(e.target.value);
    $('#volLabel').textContent = fa(Math.round(v * 100)) + '٪';
    audio.volume = v;
    state.sound.volume = v;
    try {
      await api('/api/settings', { method: 'PUT', body: { sound_volume: String(v) } });
    } catch (err) { /* ignore */ }
  });
}

function playObjectionDemo() {
  const S = state.sound;
  const list = [1, 0, 2];
  let i = 0;
  const next = () => {
    if (i >= list.length) return;
    const st = list[i++];
    if (st === 0 && S.muted?.['0']) { next(); return; }
    audio.src = '/sounds/' + encodeURIComponent(soundFileFor(st)) + '?t=' + Date.now();
    audio.volume = Number(S.volume ?? 0.8);
    audio.play().catch(() => {});
    audio.onended = () => setTimeout(next, 300);
    setTimeout(() => { if (audio.paused) next(); }, 2500);
  };
  next();
}

let manualPlateWired = false;
function ensureManualPlateInput() {
  const host = $('#manualPlateHost');
  if (!host) return;
  if (!manualPlateWired) {
    host.innerHTML = plateInputHtml('pi-manual');
    wirePlateInput('pi-manual');
    manualPlateWired = true;
  }
}

async function manualDecision(approve) {
  ensureManualPlateInput();
  const key = plateInputValue('pi-manual');
  if (!key) return toast('پلاک کامل نیست — هر چهار خانه را کامل کنید', 'err');
  try {
    await api('/api/manual', { method: 'POST', body: { key, approve, operator: 'اپراتور' } });
    toast(approve ? 'ثبت دستی انجام شد' : 'رد دستی ثبت شد', 'ok');
    $('#manualBox').classList.add('hidden');
    loadStats(); loadRecent(); loadLog();
  } catch (e) { toast(e.message, 'err'); }
}

/* ثبت سریع پلاک از پاپ‌آپ «ثبت‌نشده» — همان ورودی بخش‌بندی‌شده */
function openQuickRegister(prefill = '') {
  const html = `
    <div class="lbl" style="margin-bottom:6px">پلاک خودرو</div>
    ${plateInputHtml('pi-quick', prefill)}
    <div class="form-grid" style="margin-top:14px">
      <div><label>نام مالک</label><input id="qrName" type="text" placeholder="مثلاً علی رضایی"></div>
      <div><label>واحد</label><input id="qrUnit" type="text" placeholder="۱۲"></div>
      <div><label>مدل خودرو</label><input id="qrMake" type="text" placeholder="پژو 207"></div>
    </div>
    <div class="hint">خودرو ثبت می‌شود، مالک به آن وصل می‌شود و مجوز «ساکن» صادر می‌گردد.</div>`;
  openModal('ثبت سریع خودرو', html, async () => {
    const key = plateInputValue('pi-quick');
    if (!key) { toast('پلاک کامل نیست', 'err'); return false; }
    let residentId = null;
    const name = $('#qrName').value.trim();
    if (name) {
      const r = await api('/api/residents', { method: 'POST', body: { full_name: name, unit: $('#qrUnit').value.trim() } });
      residentId = r.id;
    }
    await api('/api/vehicles', { method: 'POST', body: { plate: key, resident_id: residentId, make: $('#qrMake').value.trim() } });
    toast('خودرو ثبت شد و مجوز ساکن صادر گردید', 'ok');
    loadVehicles(); loadResidents(); loadUnregistered(); loadStats();
    return true;
  }, 'ثبت و صدور مجوز');
  wirePlateInput('pi-quick');
  setTimeout(() => $('#pi-quick-a')?.focus(), 60);
}


/* ═══════════════ ورودی پلاک بخش‌بندی‌شده (ثبت راحت پلاک) ═══════════════
   چهار خانه: ۲ رقم | حرف | ۳ رقم | کد استان  — با پیشروی خودکار.
   خروجی: canonical انگلیسی مثل "28-ی-689-23"                          */
const PLATE_LETTERS = ['ب', 'ج', 'د', 'س', 'ص', 'ط', 'ق', 'ل', 'م', 'ن', 'و', 'ه', 'ی'];
const MORE_PLATE_LETTERS = ['ت', 'ع', 'الف', 'پ', 'ث', 'ک', 'ژ', 'گ', 'ز', 'ش'];

function plateInputHtml(idPrefix, initial = '') {
  const p = plateParts(initial) || {};
  const cell = (cls, name, label, val, maxlen) => `
    <div class="pi-cell ${cls}" data-cell="${name}">
      <label>${label}</label>
      <input id="${idPrefix}-${name}" data-pi="${name}" type="text" inputmode="numeric" autocomplete="off"
             maxlength="${maxlen}" value="${esc(val || '')}" placeholder="">
    </div>`;
  // visual order (LTR) matches a real Iranian plate: [province] [3 digits] [letter] [2 digits]
  return `<div class="plate-input" id="${idPrefix}">
      ${cell('', 'code', 'کد استان', p.code, 2)}
      ${cell('', 'c', '۳ رقم', p.c, 3)}
      ${cell('pi-letter', 'letter', 'حرف', p.letter, 1)}
      ${cell('', 'a', '۲ رقم', p.a, 2)}
    </div>
    <div class="plate-preview" id="${idPrefix}-preview"></div>
    <div class="plate-keys" id="${idPrefix}-keys">
      ${PLATE_LETTERS.map((l) => `<button type="button" data-pk="${l}">${l}</button>`).join('')}
      ${MORE_PLATE_LETTERS.map((l) => `<button type="button" data-pk="${l}" style="opacity:.55">${l}</button>`).join('')}
    </div>`;
}

function plateInputValue(idPrefix) {
  const g = (n) => ($('#' + idPrefix + '-' + n)?.value || '').trim();
  const digits = (s) => en(s).replace(/\D/g, '');
  const a = digits(g('a')), c = digits(g('c')), code = digits(g('code'));
  const letter = g('letter').slice(0, 2);
  if (a.length !== 2 || !letter || c.length !== 3 || code.length !== 2) return null;
  return `${a}-${letter}-${c}-${code}`;
}

function plateInputText(idPrefix) {
  const v = plateInputValue(idPrefix);
  if (!v) return '';
  const parts = v.split('-');
  return fa(`${parts[0]} ${parts[1]} ${parts[2]} - ${parts[3]}`);
}

/* پیشروی خودکار + پیش‌نمایش زنده + رنگ‌بندی خانه‌ها */
function wirePlateInput(idPrefix) {
  const root = $('#' + idPrefix);
  if (!root) return;
  const inputs = $$('input', root);
  const order = ['a', 'letter', 'c', 'code'];

  const refresh = () => {
    const p = plateParts((() => {
      const v = plateInputValue(idPrefix);
      return v || '';
    })());
    const keys = (() => {
      const g = (n) => ($('#' + idPrefix + '-' + n)?.value || '').trim();
      const digits = (x) => en(x).replace(/\D/g, '');
      return g('a').replace(/\D/g, '').length === 2 && g('letter') && g('c').replace(/\D/g, '').length === 3 && g('code').replace(/\D/g, '').length === 2
        ? 'ok' : 'part';
    })();
    order.forEach((n) => {
      const cell = $(`[data-cell="${n}"]`, root);
      const val = (root.querySelector(`#${idPrefix}-${n}`).value || '').trim();
      const want = n === 'letter' ? val.length >= 1 : val.length === (n === 'a' || n === 'code' ? 2 : n === 'c' ? 3 : 1);
      cell.classList.toggle('good', want);
      cell.classList.toggle('bad', val.length > 0 && !want && keys === 'part');
    });
    const prev = $('#' + idPrefix + '-preview');
    if (prev) {
      const txt = plateInputText(idPrefix);
      prev.innerHTML = txt
        ? `<div class="plate-wrap">${plateWidgetHtml(txt, { size: 'sm', plain: true })}</div>`
        : '<span class="hint">پلاک را در چهار خانه وارد کنید — پیش‌نمایش همان‌جا ساخته می‌شود</span>';
    }
  };

  const next = (name) => {
    const i = order.indexOf(name);
    if (i >= 0 && i < order.length - 1) $('#' + idPrefix + '-' + order[i + 1])?.focus();
  };

  inputs.forEach((inp) => {
    inp.addEventListener('input', (e) => {
      const name = inp.dataset.pi;
      let v = en(e.target.value);
      if (name === 'letter') {
        v = v.replace(/[^\u0600-\u06FFA-Za-z]/g, '').slice(0, 2);
        // common latin look-alikes people type by mistake
        v = v.replace(/B/gi, 'ب').replace(/[Nn]/g, 'ن').replace(/[Ww]/g, 'و').replace(/[Hh]/g, 'ه').replace(/[Yy]/g, 'ی');
      } else {
        v = v.replace(/\D/g, '').slice(0, name === 'c' ? 3 : 2);
      }
      e.target.value = v;
      const max = name === 'c' ? 3 : 2;
      if (name === 'letter' ? v.length >= 1 : v.length === max) next(name);
      refresh();
    });
    inp.addEventListener('keydown', (e) => {
      if (e.key === 'Backspace' && !inp.value) {
        const i = order.indexOf(inp.dataset.pi);
        if (i > 0) { const prev = $('#' + idPrefix + '-' + order[i - 1]); prev?.focus(); prev?.select?.(); }
      }
      if (e.key === 'Enter') ($('#modalSave') || $('#' + idPrefix + '-save'))?.click();
    });
    inp.addEventListener('paste', (e) => {
      const txt = (e.clipboardData || window.clipboardData)?.getData('text') || '';
      const p = plateParts(txt);
      if (p) {
        e.preventDefault();
        $('#' + idPrefix + '-a').value = p.a;
        $('#' + idPrefix + '-letter').value = p.letter;
        $('#' + idPrefix + '-c').value = p.c;
        $('#' + idPrefix + '-code').value = p.code;
        refresh();
        $('#' + idPrefix + '-code').focus();
      }
    });
    inp.addEventListener('focus', (e) => e.target.select());
  });

  // Persian letter keyboard chips
  $$('[data-pk]', $('#' + idPrefix + '-keys') || root.parentElement).forEach((b) => {
    b.addEventListener('click', () => {
      const li = $('#' + idPrefix + '-letter');
      li.value = b.dataset.pk;
      li.dispatchEvent(new Event('input', { bubbles: true }));
      $('#' + idPrefix + '-c').focus();
    });
  });
  refresh();
}

/* ───────────────────────────── modals: camera / resident / vehicle ───────────────────────────── */
function openCamModal(cam = null) {
  const c = cam || {};
  const opts = (v, cur) => ['rtsp', 'http', 'mjpeg', 'file', 'webcam'].map((t) => `<option value="${t}" ${t === (cur || 'rtsp') ? 'selected' : ''}>${CAM_TYPE_LABEL[t]}</option>`).join('');
  const dir = (v, cur) => [['entry', 'ورود'], ['exit', 'خروج'], ['both', 'دوجهته']].map(([k, l]) => `<option value="${k}" ${k === (cur || 'entry') ? 'selected' : ''}>${l}</option>`).join('');
  const html = `
    <div class="form-grid">
      <div><label>نام دوربین</label><input id="camName" type="text" value="${esc(c.name || '')}" placeholder="دوربین ورودی"></div>
      <div><label>نوع</label><select id="camType">${opts('type', c.type)}</select></div>
      <div><label>جهت</label><select id="camDir">${dir('dir', c.direction)}</select></div>
      <div><label>فاصله تحلیل (ثانیه)</label><input id="camInterval" type="number" step="0.1" min="0.2" value="${c.interval_s ?? 1}"></div>
      <div><label>توقف بعد از تصمیم (ثانیه)</label><input id="camCooldown" type="number" step="0.5" min="0" value="${c.cooldown_s ?? 6}"></div>
    </div>
    <div style="margin-top:12px"><label class="lbl">آدرس کامل (RTSP / HTTP / MJPEG / وب‌کم)</label>
      <input id="camUrl" type="text" dir="ltr" value="${esc(c.url || '')}" placeholder="rtsp://admin:PASSWORD@192.168.1.64:554/Streaming/Channels/101"></div>
    <div class="toolbar" style="margin-top:10px">
      ${CAM_PRESETS.map((p) => `<button class="btn sm ghost" data-preset="${p.key}">${p.label}</button>`).join('')}
    </div>
    <details class="cam-rtsp-help" style="margin-top:12px">
      <summary>آدرس RTSP برندهای رایج (راهنمای سریع)</summary>
      <table class="tight" style="margin-top:8px">
        <thead><tr><th>برند</th><th>آدرس اصلی</th><th>آدرس فرعی (سبک‌تر)</th></tr></thead>
        <tbody>
          <tr><td>Hikvision / HiLook</td><td dir="ltr">rtsp://admin:PASS@IP:554/Streaming/Channels/101</td><td dir="ltr">…/Channels/102</td></tr>
          <tr><td>Dahua / Imou</td><td dir="ltr">rtsp://admin:PASS@IP:554/cam/realmonitor?channel=1&amp;subtype=0</td><td dir="ltr">…&amp;subtype=1</td></tr>
          <tr><td>Axis</td><td dir="ltr">rtsp://admin:PASS@IP:554/axis-media/media.amp</td><td dir="ltr">همان + ?resolution=1280x720</td></tr>
          <tr><td>TP-Link Tapo / VIGI</td><td dir="ltr">rtsp://user:pass@IP:554/stream1</td><td dir="ltr">…/stream2</td></tr>
          <tr><td>Reolink</td><td dir="ltr">rtsp://admin:PASS@IP:554/h264Preview_01_main</td><td dir="ltr">…_01_sub</td></tr>
          <tr><td>Uniview</td><td dir="ltr">rtsp://admin:PASS@IP:554/unicast/c1/s0/live</td><td dir="ltr">…/c1/s1/live</td></tr>
          <tr><td>ONVIF عمومی</td><td dir="ltr">rtsp://user:pass@IP:554/onvif1</td><td dir="ltr">…/onvif2</td></tr>
        </tbody>
      </table>
      <div class="hint" style="margin-top:8px">
        IP و PASS را با مال خودتان عوض کنید. اگر رمز کاراکتر خاص دارد، کدگذاری کنید:
        <span dir="ltr">@ → %40</span> · <span dir="ltr">: → %3A</span> · <span dir="ltr">/ → %2F</span> · <span dir="ltr"># → %23</span>.
        آدرس را اول در <b>VLC</b> تست کنید (برای RTSP) یا در مرورگر (برای HTTP/MJPEG).
        راهنمای کامل و قدم‌به‌قدم: فایل <b>راهنمای-دوربین-IP.md</b> کنار برنامه.
      </div>
    </details>
    <div style="margin-top:14px"><label class="lbl">یادداشت (اختیاری)</label><input id="camNote" type="text" value="${esc(c.note || '')}"></div>
    <div class="note" style="margin-top:14px">آدرس را از نرم‌افزار دوربین یا برچسب زیر آن بردارید. اگر رمز گذاشته‌اید،
      آن را در قالب <span dir="ltr">user:pass@</span> در آدرس بنویسید. پس از ذخیره، «اتصال» را بزنید تا تصویر زنده ظاهر شود.</div>
    <div class="phone-hint" style="margin-top:12px">
      <b>دوربین گوشی؟</b> روی گوشی برنامهٔ <b>IP Webcam</b> (اندروید) یا <b>DroidCam</b> (اندروید/iOS) را نصب کنید،
      «Start server» را بزنید و آدرسی که برنامه نشان می‌دهد را همین‌جا بگذارید
      (<span dir="ltr">http://192.168.x.x:8080/video</span> برای IP Webcam،
      <span dir="ltr">http://192.168.x.x:4747/video</span> برای DroidCam).
      گوشی و کامپیوتر باید به <b>یک وای‌فای</b> وصل باشند.
      <div class="toolbar" style="margin-top:10px"><button type="button" class="btn sm ghost" id="btnPhoneHelp">راهنمای کامل دوربین گوشی</button></div>
    </div>`;
  openModal(c.id ? 'ویرایش دوربین' : 'افزودن دوربین IP', html, async () => {
    const body = {
      name: $('#camName').value.trim(),
      type: $('#camType').value,
      url: $('#camUrl').value.trim(),
      direction: $('#camDir').value,
      interval_s: Number($('#camInterval').value) || 1,
      cooldown_s: Number($('#camCooldown').value) || 6,
      note: $('#camNote').value.trim(),
    };
    if (!body.name || !body.url) { toast('نام و آدرس دوربین لازم است', 'err'); return false; }
    if (c.id) await api(`/api/cameras/${c.id}`, { method: 'PUT', body });
    else await api('/api/cameras', { method: 'POST', body });
    toast('دوربین ذخیره شد', 'ok');
    loadCameras(); if (state.view === 'cameras') loadCamerasTable();
    return true;
  }, 'ذخیره');

  $$('[data-preset]').forEach((b) => b.addEventListener('click', () => {
    const p = CAM_PRESETS.find((x) => x.key === b.dataset.preset);
    $('#camUrl').value = p.url;
    $('#camType').value = p.type;
    $('#camUrl').focus();
    if (p.url.includes('PHONE-IP')) toast('PHONE-IP را با آدرس IP گوشی عوض کنید (در برنامهٔ گوشی نوشته شده)', 'ok');
  }));
  $('#btnPhoneHelp')?.addEventListener('click', phoneCamHelp);
}

/* ═══════════ راهنمای دوربین گوشی به‌عنوان دوربین IP ═══════════ */
async function phoneCamHelp() {
  let lan = [];
  try { const h = await api('/api/health'); lan = h.lan_addresses || []; } catch { /* offline */ }
  const ip = lan[0] || '192.168.x.x';
  const ph = 'PHONE-IP';
  const rows = [
    ['Android — IP Webcam (پیشنهادی)', `http://${ph}:8080/video`],
    ['Android / iOS — DroidCam', `http://${ph}:4747/video`],
    ['iOS — Live Reporter / برنامه‌های RTSP', `rtsp://${ph}:8554/live`],
  ].map(([k, v]) => `<tr><td>${k}</td><td style="direction:ltr;text-align:start">${v}</td></tr>`).join('');
  const html = `
    <div class="warn-note" style="margin-bottom:12px">
      <b>IP گوشی</b> را از خودِ برنامهٔ گوشی بردارید (روی صفحهٔ گوشی نوشته، مثل <span dir="ltr">http://192.168.1.45:8080</span>)؛
      همان عدد را جای <span dir="ltr">PHONE-IP</span> بگذارید و <span dir="ltr">/video</span> را آخرش بنویسید.
      <div class="hint" style="margin-top:6px">
        IP خودِ این کامپیوتر (برای باز کردن داشبورد از گوشی/تبلت): <b dir="ltr">${esc(ip)}</b> ← آدرس
        <span dir="ltr">http://${esc(ip)}:8000</span> را در مرورگر گوشی باز کنید.
        گوشی و کامپیوتر باید روی <b>یک وای‌فای</b> باشند.${lan.length > 1 ? ' آدرس‌های دیگر این کامپیوتر: ' + lan.slice(1).map((a) => `<span dir="ltr">${esc(a)}</span>`).join(' ، ') : ''}
      </div>
    </div>
    <div class="table-wrap"><table class="tight"><thead><tr><th>برنامه</th><th>آدرس جریان تصویر</th></tr></thead><tbody>${rows}</tbody></table></div>
    <h3 style="margin-top:16px">مرحله‌به‌مرحله</h3>
    <ol class="help-list">
      <li><b>گوشی:</b> برنامهٔ <b>IP Webcam</b> را نصب کنید (Play Store). در تنظیماتش ویدیو را روی <b>1280×720</b> و کیفیت متوسط بگذارید.</li>
      <li>در پایین برنامه <b>Start server</b> را بزنید. یک آدرس مثل <span dir="ltr">http://192.168.1.45:8080</span> نشان می‌دهد.</li>
      <li><b>گوشی را در حالت شارژ و روی سه‌پایه/پنجره</b> بگذارید، دوربین را مقابل پلاک خودرو (فاصلهٔ ۲ تا ۵ متر، رو‌به‌رو، بدون لرزش).</li>
      <li>در اینجا: «دوربین‌ها» → «افزودن دوربین IP» → نوع <b>MJPEG</b> → آدرس <span dir="ltr">http://&lt;IP گوشی&gt;:8080/video</span> → ذخیره.</li>
      <li>دکمهٔ <b>تست</b> را بزنید؛ اگر «اتصال برقرار است» آمد، <b>اتصال</b> را بزنید تا زنده شود.</li>
      <li>در گوشی: <b>تنظیمات باتری</b> برنامه را روی «بدون محدودیت / Unrestricted» بگذارید تا در پس‌زمینه خواب نرود.</li>
    </ol>
    <h3 style="margin-top:14px">اگر وصل نشد</h3>
    <ol class="help-list">
      <li>گوشی و کامپیوتر باید روی یک وای‌فای باشند (نه یکی روی دادهٔ همراه).</li>
      <li>در برنامهٔ گوشی «Local broadcasting» اگر رمز گذاشته‌اید، آن را در آدرس بنویسید: <span dir="ltr">http://user:pass@IP:8080/video</span>.</li>
      <li>فایروال ویندوز را برای پورت‌های ورودی/خروجی و «شبکهٔ خصوصی» اجازه دهید.</li>
      <li>در مرورگر گوشی یا کامپیوتر <span dir="ltr">http://&lt;IP گوشی&gt;:8080/video</span> را باز کنید؛ اگر آنجا هم باز نشد، مشکل از شبکه/برنامهٔ گوشی است، نه این برنامه.</li>
      <li>در «تنظیمات» این سامانه، «حداقل اطمینان دوربین» را کمی پایین بیاورید اگر پلاک‌ها دیر خوانده می‌شوند.</li>
    </ol>`;
  openModal('دوربین گوشی', html, null);
}

function openResidentModal(res = null) {
  const r = res || {};
  const html = `<div class="form-grid">
      <div><label>نام و نام خانوادگی</label><input id="resName" type="text" value="${esc(r.full_name || '')}"></div>
      <div><label>واحد / طبقه</label><input id="resUnit" type="text" value="${esc(r.unit || '')}" placeholder="واحد ۳ - طبقه اول"></div>
      <div><label>تلفن</label><input id="resPhone" type="text" dir="ltr" value="${esc(r.phone || '')}"></div>
      <div><label>نقش</label><select id="resRole">${Object.entries(ROLE_LABEL).map(([k, l]) => `<option value="${k}" ${k === (r.role || 'resident') ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
    </div>`;
  openModal(r.id ? 'ویرایش ساکن' : 'ساکن جدید', html, async () => {
    const body = { full_name: $('#resName').value.trim(), unit: $('#resUnit').value.trim(), phone: $('#resPhone').value.trim(), role: $('#resRole').value };
    if (!body.full_name) { toast('نام ساکن لازم است', 'err'); return false; }
    if (r.id) await api(`/api/residents/${r.id}`, { method: 'PUT', body });
    else await api('/api/residents', { method: 'POST', body });
    toast('ذخیره شد', 'ok');
    loadResidents(); loadVehicles();
    return true;
  }, 'ذخیره');
}

function openVehicleModal(veh = null) {
  const v = veh || {};
  const html = `
    <div class="lbl" style="margin-bottom:6px">شماره پلاک</div>
    ${plateInputHtml('pi-veh', v.plate_display || '')}
    <div class="form-grid" style="margin-top:14px">
      <div><label>مالک (ساکن)</label><select id="vehResident"></select></div>
      <div><label>مدل خودرو</label><input id="vehMake" type="text" value="${esc(v.make || '')}" placeholder="پژو 207"></div>
      <div><label>رنگ</label><input id="vehColor" type="text" value="${esc(v.color || '')}" placeholder="سفید"></div>
    </div>
    <div class="hint">با ثبت خودرو، مجوز «ساکن» به‌صورت خودکار صادر می‌شود. برای مهمان از بخش «مجوزها» تاریخ انقضا بگذارید.</div>`;
  openModal(v.id ? 'ویرایش خودرو' : 'خودرو جدید', html, async () => {
    const key = plateInputValue('pi-veh');
    if (!key) { toast('پلاک کامل نیست — ۲ رقم، حرف، ۳ رقم و کد استان را کامل کنید', 'err'); return false; }
    const body = {
      plate: key,
      resident_id: Number($('#vehResident').value) || null,
      make: $('#vehMake').value.trim(),
      color: $('#vehColor').value.trim(),
    };
    if (v.id) await api(`/api/vehicles/${v.id}`, { method: 'PUT', body });
    else await api('/api/vehicles', { method: 'POST', body });
    toast('خودرو ذخیره شد', 'ok');
    loadVehicles(); loadResidents(); loadStats();
    return true;
  }, 'ذخیره');

  wirePlateInput('pi-veh');
  api('/api/residents').then((rows) => {
    const sel = $('#vehResident');
    if (!sel) return;
    sel.innerHTML = '<option value="">— بدون مالک (مهمان) —</option>' +
      rows.map((r) => `<option value="${r.id}" ${r.id === v.resident_id ? 'selected' : ''}>${esc(r.full_name)}${r.unit ? ' (' + esc(r.unit) + ')' : ''}</option>`).join('');
  }).catch(() => {});
  setTimeout(() => $('#pi-veh-a')?.focus(), 60);
}

/* ───────────────────────────── مودال مجوزها ───────────────────────────── */
function openPermitModal(veh) {
  const today = new Date().toISOString().slice(0, 10);
  const html = `
    <div class="form-grid">
      <div><label>نوع مجوز</label>
        <select id="pmKind">
          <option value="ساکن">ساکن — دائمی</option>
          <option value="مهمان">مهمان — موقت</option>
          <option value="روزانه">روزانه</option>
        </select></div>
      <div><label>تاریخ انقضا (اختیاری)</label><input id="pmValidTo" type="date" value=""></div>
      <div><label>سقف تعداد تردد (اختیاری)</label><input id="pmMax" type="number" min="1" placeholder="بی‌نهایت"></div>
      <div><label>توضیح</label><input id="pmNote" type="text" placeholder="مثلاً مهمان واحد ۳"></div>
    </div>
    <div class="hint">اگر تاریخ انقضا خالی بماند، مجوز دائمی است. مجوز «مهمان» را می‌توانید با تاریخ یا سقف تردد محدود کنید.</div>`;
  openModal(`مجوز جدید برای ${veh.plate_display || ''}`, html, async () => {
    const validTo = $('#pmValidTo').value || null;
    const max = $('#pmMax').value ? Number($('#pmMax').value) : null;
    await api('/api/permits', { method: 'POST', body: {
      vehicle_id: veh.id, kind: $('#pmKind').value, valid_to: validTo, max_entries: max, note: $('#pmNote').value.trim(),
    } });
    toast('مجوز صادر شد', 'ok');
    loadVehicles();
    return true;
  }, 'صدور مجوز');
}

/* ───────────────────────────── مودال مجوزهای یک خودرو ───────────────────────────── */
async function openPermitsListModal(veh) {
  const rows = await api('/api/permits?vehicle_id=' + veh.id);
  const list = rows.length ? rows.map((p) => {
    const expired = p.valid_to && p.valid_to < new Date().toISOString().slice(0, 10);
    return `<tr>
      <td><span class="chip ${p.allowed ? (expired ? 's2' : 'ok') : 'muted'}">${esc(p.kind || '')}</span></td>
      <td class="small">${p.valid_to ? fmtTime(p.valid_to) : 'دائمی'}</td>
      <td class="num">${p.max_entries ?? '—'}</td>
      <td class="num">${fa(p.entries_used ?? 0)}</td>
      <td class="small wrap">${esc(p.note || '')}</td>
      <td class="acts"><button class="btn sm ghost" data-permit-del="${p.id}" title="حذف">🗑</button></td>
    </tr>`;
  }).join('') : '<tr><td colspan="6" class="empty">مجوزی ثبت نشده است</td></tr>';
  const html = `<div class="table-wrap"><table class="tight">
      <thead><tr><th>نوع</th><th>انقضا</th><th>سقف</th><th>استفاده</th><th>توضیح</th><th></th></tr></thead>
      <tbody>${list}</tbody></table></div>
    <div class="toolbar"><button class="btn primary sm" id="pmAdd">+ مجوز جدید</button></div>`;
  openModal(`مجوزهای ${veh.plate_display || ''}`, html, null);
  $('#pmAdd')?.addEventListener('click', () => { $('#modalRoot').innerHTML = ''; openPermitModal(veh); });
}

/* ───────────────────────────── delegated clicks ───────────────────────────── */
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act],[data-res-edit],[data-res-del],[data-veh-edit],[data-veh-del],[data-veh-toggle],[data-veh-permits],[data-permit-del],[data-unreg-resolve],[data-unreg-add],[data-snd-state],[data-snd-play],[data-play-file],[data-del-file],[data-snd-mute]');
  if (!t) return;
  const d = t.dataset;

  if (d.act) {
    const id = Number(d.id);
    if (d.act === 'start') return startCam(id);
    if (d.act === 'stop') return stopCam(id);
    if (d.act === 'scan') return scanCamNow(id);
    if (d.act === 'test') return testCam(id);
    if (d.act === 'del') {
      if (!confirm('این دوربین حذف شود؟')) return;
      try { await api(`/api/cameras/${id}`, { method: 'DELETE' }); toast('حذف شد', 'ok'); loadCameras(); loadCamerasTable(); }
      catch (err) { toast(err.message, 'err'); }
      return;
    }
    if (d.act === 'edit') {
      const cam = state.cams.find((c) => c.id === id);
      return openCamModal(cam);
    }
  }
  if (d.resEdit) {
    const rows = await api('/api/residents');
    return openResidentModal(rows.find((r) => r.id === Number(d.resEdit)));
  }
  if (d.resDel) {
    if (!confirm('این ساکن حذف شود؟')) return;
    try { await api(`/api/residents/${d.resDel}`, { method: 'DELETE' }); toast('حذف شد', 'ok'); loadResidents(); loadVehicles(); }
    catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (d.vehPermits) {
    const rows = await api('/api/vehicles');
    const v = rows.find((x) => x.id === Number(d.vehPermits));
    if (v) return openPermitsListModal(v);
  }
  if (d.permitDel) {
    if (!confirm('این مجوز حذف شود؟')) return;
    try { await api(`/api/permits/${d.permitDel}`, { method: 'DELETE' }); toast('مجوز حذف شد', 'ok'); $('#modalRoot').innerHTML = ''; loadVehicles(); }
    catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (d.vehEdit) {
    const rows = await api('/api/vehicles');
    return openVehicleModal(rows.find((v) => v.id === Number(d.vehEdit)));
  }
  if (d.vehToggle) {
    const rows = await api('/api/vehicles');
    const v = rows.find((x) => x.id === Number(d.vehToggle));
    if (!v) return;
    try {
      await api(`/api/vehicles/${v.id}`, { method: 'PUT', body: { blocked: v.blocked ? 0 : 1, block_reason: v.blocked ? '' : 'مسدود شده توسط اپراتور' } });
      toast(v.blocked ? 'مسدودی برداشته شد' : 'خودرو مسدود شد', 'ok');
      loadVehicles();
    } catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (d.vehDel) {
    if (!confirm('این خودرو حذف شود؟')) return;
    try { await api(`/api/vehicles/${d.vehDel}`, { method: 'DELETE' }); toast('حذف شد', 'ok'); loadVehicles(); loadStats(); }
    catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (d.unregAdd) {
    $('#modalRoot').innerHTML = '';
    return openQuickRegister(d.plate || '');
  }
  if (d.unregResolve) {
    try { await api(`/api/unregistered/${d.unregResolve}/resolve`, { method: 'POST' }); loadUnregistered(); }
    catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (d.sndPlay) return playFile(soundFileFor(Number(d.sndPlay)));
  if (d.playFile) return playFile(d.playFile);
  if (d.delFile) {
    if (!confirm('این صدای شخصی حذف شود؟')) return;
    try { await api(`/api/sounds/${encodeURIComponent(d.delFile)}`, { method: 'DELETE' }); toast('حذف شد', 'ok'); loadSoundsPage(); }
    catch (err) { toast(err.message, 'err'); }
    return;
  }
});

document.addEventListener('change', async (e) => {
  const t = e.target;
  if (t.dataset?.sndState) {
    await setSoundState(t.dataset.sndState, t.value);
  }
  if (t.dataset?.sndMute) {
    try {
      await api('/api/sounds/mute', { method: 'POST', body: { state: Number(t.dataset.sndMute), muted: t.checked ? '1' : '0' } });
      await loadSounds();
      toast(t.checked ? 'صدای غیرمجاز بی‌صدا شد' : 'صدای غیرمجاز روشن شد', 'ok');
    } catch (e) { toast(e.message, 'err'); t.checked = !t.checked; }
  }
});

/* ───────────────────────────── boot ───────────────────────────── */
function startClock() {
  const tickClock = () => {
    const el = $('#clock');
    if (el) el.textContent = new Intl.DateTimeFormat('fa-IR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(new Date());
  };
  tickClock();
  setInterval(tickClock, 1000);
}

/* ═══════════════════════════════════════════════════════════════════════════
   حالت ساده — بازنویسی v1.15.0

   سه چیز، نه بیشتر: صحنهٔ دوربین‌ها · پنل نتیجه/ثبت پلاک · سابقه.
   منطق تشخیص دست‌نخورده است (همان رأی‌گیری و موتور تصمیم سرور)؛ این‌جا فقط
   نمایش، دو حلقهٔ فریم (وب‌کم) و پولِ رویداد (دوربین IP) است.

   نکته‌های این نسخه:
   • یک دکمهٔ «شروع/توقف» برای کل صحنه (قبلاً چهار دکمهٔ غول‌پیکر بود)
   • هر کاشی مستقل بالا/پایین می‌شود؛ عوض‌کردن دوربینِ یک کاشی بقیه را قطع نمی‌کند
   • دوربین IP: استریم MJPEG با بازگشت خودکار از عکس تکی به استریم + پایش سلامت
     ورکر و تلاش دوبارهٔ اتصال؛ خطاها داخل همان کاشی و با دکمهٔ «تلاش دوباره»
   • برای دوربین IP عکس مالک، عکس خودرو و دقت تشخیص هم نمایش داده می‌شود
   • فرم ثبت با آمدن فریم‌های خالی (ماشین رفت) بسته نمی‌شود؛ تایپ‌ها پاک نمی‌شوند
   • خروج از حالت ساده، دوربین‌های همین صفحه را هم می‌بندد (قبلاً ورکر روشن می‌ماند)
   ═══════════════════════════════════════════════════════════════════════════ */

const ez = {
  running: false,          // آیا صحنه روشن است (دست‌کم یک کاشی)
  starting: false,
  hold: null,              // { until, key, timer, raf }
  holdCfg: { seconds: 6, skipNewPlate: true, showOwnerPhoto: true, showCarPhoto: true,
             showConfidence: true, showPlateCard: true },
  lastOut: null,
  lastKey: '',             // پلاکی که فرم برایش باز است
  lastPhotoKey: '',
  _formPlate: '',          // پلاک قفل‌شدهٔ همین فرم (دو دوربین هم‌زمان)
  _formDismissed: '',      // پلاکی که کاربر فرمش را بست → دوباره باز نشود
  _shown: false,           // آیا نتیجه‌ای روی پنل هست؟
  _owners: null,           // کش خودروها (نام/واحد/عکس مالک)
  _ownersAt: 0,
  _rsig: '', _soundKey: '', _vsig: '', _psig: '',
  _cfgLoaded: false, _autoTried: false,
  _clockTimer: null, _histTimer: null, _sysTimer: null,
  _canvasA: null, _canvasB: null,
};

/* نگاشت شناسه‌های هر کاشی (A = اول، B = دوم) */
const EZ_T = {
  A: { tile: '#ezTileA', box: '#ezVideoBox', video: '#ezVideo', img: '#ezCamImg',
       ph: '#ezVideoPh', live: '#ezLive', liveTx: '#ezLiveTxt', prob: '#ezCamProblem',
       last: '#ezLastA', res: '#ezResA', sel: '#ezCamSel' },
  B: { tile: '#ezTileB', box: '#ezVideoBox2', video: '#ezVideo2', img: '#ezCamImg2',
       ph: '#ezVideoPh2', live: '#ezLive2', liveTx: '#ezLiveTxt2', prob: '#ezCamProblem2',
       last: '#ezLastB', res: '#ezResB', sel: '#ezCamSel2' },
};

function ezNewTile(slot) {
  return {
    slot,
    active: false, busy: false, kind: '', camId: null, devId: '',
    session: 'ez-' + slot.toLowerCase() + '-' + Math.random().toString(36).slice(2, 8),
    timer: null, backoff: { ms: 450, min: 450, max: 1800, errs: 0 },
    lastEventId: 0,
    _wantDev: '', _nulls: 0, _grabbedOnce: false,
    _camImg: null, _imgRetry: null, _imgStall: null, _imgMode: '',
    _health: null, _restartAt: 0, _restarts: 0,
  };
}
const ezTiles = { A: ezNewTile('A'), B: ezNewTile('B') };

/* ───────────────────────── تنظیمات و فهرست دوربین ───────────────────────── */
async function ezLoadHoldCfg() {
  try {
    const s = await api('/api/settings');
    ez.holdCfg = {
      seconds: Number(s.hold_seconds ?? 6),
      skipNewPlate: String(s.hold_skip_on_new_plate ?? '1') === '1',
      showOwnerPhoto: String(s.show_owner_photo ?? '1') === '1',
      showCarPhoto: String(s.show_car_photo ?? '1') === '1',
      showConfidence: String(s.show_confidence ?? '1') === '1',
      showPlateCard: String(s.show_plate_card ?? '1') === '1',
    };
    const site = String(s.site_name || '').trim();
    if (site) {
      const a = $('#ezSiteName'); if (a) a.textContent = site;
      const b = $('#siteName'); if (b) b.textContent = site;
    }
  } catch { /* مقادیر پیش‌فرض می‌مانند */ }
}

async function ezListDevices() {
  try {
    if (!navigator.mediaDevices?.enumerateDevices) return [];
    const all = await Promise.race([
      navigator.mediaDevices.enumerateDevices(),
      new Promise((res) => setTimeout(() => res([]), 2500)),
    ]);
    return (all || []).filter((d) => d.kind === 'videoinput');
  } catch { return []; }
}

function ezPaintCamSelects(cams, devs, curA, curB) {
  const selA = $('#ezCamSel');
  const selB = $('#ezCamSel2');
  const webOpts = devs.length
    ? devs.map((d, i) => `<option value="dev:${esc(d.deviceId)}">وب‌کم ${fa(i + 1)}${d.label ? ' — ' + esc(String(d.label).replace(/\s*\(.*?\)\s*$/, '')) : ''}</option>`).join('')
    : '<option value="webcam">وب‌کم این دستگاه</option>';
  const camOpts = (cams || []).map((c) => `<option value="cam:${c.id}">${esc(c.name || ('دوربین ' + c.id))}</option>`).join('');
  const addOpt = '<option value="__add">＋ افزودن دوربین IP…</option>';
  if (selA) {
    selA.innerHTML = webOpts + camOpts + addOpt;
    const want = curA && [...selA.options].some((o) => o.value === curA) ? curA : (selA.options[0]?.value || 'webcam');
    selA.value = want;
  }
  if (selB) {
    selB.innerHTML = '<option value="none">— دوربین دوم خاموش —</option>' + webOpts + camOpts + addOpt;
    const want = curB && [...selB.options].some((o) => o.value === curB) ? curB : 'none';
    selB.value = want;
  }
}

async function ezLoadCams() {
  const selA = $('#ezCamSel');
  if (!selA) return;
  const ls = (k) => { try { return localStorage.getItem(k) || ''; } catch { return ''; } };
  const curA = selA.value || ls(LS_EZCAM_A) || 'webcam';
  const selB = $('#ezCamSel2');
  const curB = (selB && selB.value && selB.value !== '__add') ? selB.value : (ls(LS_EZCAM_B) || 'none');
  let cams = [];
  try { cams = (await api('/api/cameras')) || []; state.cams = cams; } catch { /* بی‌صدا */ }
  const devs = await ezListDevices();
  ezPaintCamSelects(cams, devs, curA, curB);
  ezSyncDual();
}

/* ───────────────────────────── وضعیت و کنترل‌ها ───────────────────────────── */
function ezSetButtons(mode) {
  const st = $('#ezStart');
  const sp = $('#ezStop');
  if (st) {
    st.disabled = mode !== 'idle';
    st.setAttribute('aria-busy', mode === 'starting' ? 'true' : 'false');
    const tx = st.querySelector('.ez-btn-tx');
    if (tx) tx.textContent = mode === 'starting' ? 'در حال اتصال…' : 'شروع دوربین';
  }
  if (sp) sp.disabled = mode === 'idle';
  const add = $('#ezAddCam2');
  if (add) add.classList.toggle('hidden', !$('#ezTileB')?.classList.contains('hidden'));
}

function ezSyncDual(force) {
  const sel = $('#ezCamSel2');
  const want = force !== undefined ? !!force
    : !!((sel && sel.value && sel.value !== 'none' && sel.value !== '__add')
         || ezTiles.B.active || ezTiles.B.camId);
  $('#ezCams')?.classList.toggle('dual', want);
  $('#ezTileB')?.classList.toggle('hidden', !want);
  $('#ezAddCam2')?.classList.toggle('hidden', want);
  if (!want && (ezTiles.B.active || ezTiles.B.camId)) ezTileStop('B');
}

function ezSetLive(slot, txt, state_) {
  const T = EZ_T[slot];
  const el = $(T.liveTx);
  if (el) el.textContent = txt;
  const badge = $(T.live);
  if (!badge) return;
  badge.classList.remove('on', 'wait', 'err');
  if (state_) badge.classList.add(state_);
}

function ezSetRes(slot, txt) {
  const el = $(EZ_T[slot].res);
  if (!el) return;
  el.textContent = txt || '';
  el.classList.toggle('hidden', !txt);
}

function ezProblem(slot, title, help, action) {
  const box = $(EZ_T[slot].prob);
  if (!box) return;
  const retry = action === 'retry'
    ? '<button type="button" data-ez-retry="1">تلاش دوباره</button>' : '';
  box.innerHTML = `<b>${esc(title)}</b>${help ? esc(help) : ''}${retry}`;
  box.classList.remove('hidden');
}
function ezHideProblem(slot) {
  const box = $(EZ_T[slot].prob);
  if (box) { box.classList.add('hidden'); box.innerHTML = ''; }
}

/* ───────────────────────────── روشن/خاموش ───────────────────────────── */
async function ezStart() {
  if (ez.starting) return;
  if (ez.running) return;
  ez.starting = true;
  ezSetButtons('starting');
  ezResetDisplay();
  const slots = ['A'];
  if (!$('#ezTileB')?.classList.contains('hidden')) slots.push('B');
  let ok = 0;
  for (const slot of slots) {
    if (await ezTileStart(slot)) ok += 1;
  }
  ez.starting = false;
  ez.running = ok > 0;
  ezSetButtons(ez.running ? 'running' : 'idle');
  if (!ok) toast('دوربین روشن نشد — پیام داخل کادر دوربین را بخوانید', 'err');
}

async function ezTileStart(slot) {
  const S = ezTiles[slot];
  const T = EZ_T[slot];
  const sel = $(T.sel);
  if (!sel) return false;
  const val = sel.value || 'webcam';
  if (!val || val === 'none' || val === '__add') return false;
  ezHideProblem(slot);
  ezSetRes(slot, '');
  S.kind = val.startsWith('cam:') ? 'cam' : 'webcam';
  S.camId = S.kind === 'cam' ? Number(val.slice(4)) : null;
  S.devId = val.startsWith('dev:') ? val.slice(4) : '';
  S._wantDev = S.devId;
  S._restarts = 0; S._restartAt = 0; S._nulls = 0; S._grabbedOnce = false;
  ezSetLive(slot, 'در حال اتصال…', 'wait');

  if (S.kind === 'cam') {
    try {
      await api(`/api/cameras/${S.camId}/start`, { method: 'POST' });
    } catch (e) {
      S.active = false;
      ezSetLive(slot, 'وصل نشد', 'err');
      ezProblem(slot, 'دوربین وصل نشد',
        (humanErr(e) || '') + ' — آدرس و شبکهٔ دوربین را در «حالت کامل ← دوربین‌ها» بررسی کنید.', 'retry');
      return false;
    }
    S.active = true;
    S.backoff.ms = S.backoff.min = 600;
    ezShowCamImage(slot, true);
    await ezPrimeTile(slot);
    ezResetVotes('cam-' + S.camId);
    ezStartHealth(slot);
    setTimeout(() => ezCheckHealth(slot), 700);   // نشان «زنده» را سریع نشان بده
    ezTileSchedule(slot);
    return true;
  }

  /* ---- وب‌کم همین دستگاه ---- */
  const req = camRequirement();
  if (!req.ok || !navigator.mediaDevices?.getUserMedia) {
    ezSetLive(slot, 'خاموش', '');
    ezProblem(slot, 'وب‌کم روی این آدرس کار نمی‌کند',
      `مرورگرها روی آدرس IP اجازهٔ دوربین نمی‌دهند. برنامه را از http://localhost:8000 یا https باز کنید (آدرس فعلی: ${req.host}).`, '');
    return false;
  }
  const slow = setTimeout(() => {
    if (!S.active) ezProblem(slot, 'مرورگر منتظر اجازهٔ دوربین است',
      'بالای صفحه روی آیکون دوربین یا 🔒 بزنید و «اجازه دادن» را انتخاب کنید؛ بعد یک بار F5.', '');
  }, 4500);
  try {
    const stream = await ezOpenUserCamera(S.devId);
    clearTimeout(slow);
    const vid = $(T.video);
    if (!vid) return false;
    vid.srcObject = stream;
    vid.classList.remove('hidden');
    vid.muted = true;
    vid.setAttribute('playsinline', '');
    $(T.img)?.classList.add('hidden');
    $(T.ph)?.classList.add('hidden');
    try { await vid.play(); } catch { /* autoplay ممکن است کمی بعد جا بیفتد */ }
    const track = stream.getVideoTracks()[0];
    S.active = true;
    S.backoff.ms = S.backoff.min; S.backoff.errs = 0;
    ezSetLive(slot, 'زنده', 'on');
    ezHideProblem(slot);
    const gs = (track && track.getSettings && track.getSettings()) || {};
    const showRes = () => {
      const w = vid.videoWidth || gs.width || 0;
      const h = vid.videoHeight || gs.height || 0;
      ezSetRes(slot, w && h ? `${w}×${h}` : (track && track.label ? 'وب‌کم' : ''));
    };
    showRes();
    setTimeout(() => { if (S.active) showRes(); }, 1200);   // ابعاد واقعی ویدیو کمی بعد آماده می‌شود
    ezResetVotes(S.session);
    ezTileSchedule(slot);
    ezLoadCams();                        // برچسب دستگاه‌ها بعد از اجازه روشن می‌شود
    return true;
  } catch (e) {
    clearTimeout(slow);
    const [title, help] = camErrText(e);
    ezSetLive(slot, 'خاموش', '');
    ezProblem(slot, title, help, 'retry');
    logError('دوربین', title, (e && (e.name || e.message)) || String(e), 'webcam', help);
    return false;
  }
}

async function ezTileStop(slot) {
  const S = ezTiles[slot];
  const T = EZ_T[slot];
  S.active = false;
  clearTimeout(S.timer); S.timer = null;
  S.busy = false;
  clearInterval(S._health); S._health = null;
  ezCamImgStop(slot);
  const vid = $(T.video);
  if (vid) {
    if (vid.srcObject) {
      try { vid.srcObject.getTracks().forEach((t) => t.stop()); } catch { /* */ }
    }
    vid.srcObject = null;
    vid.classList.add('hidden');
  }
  const img = $(T.img);
  if (img) { img.classList.add('hidden'); img.removeAttribute('src'); img.dataset.mode = ''; }
  $(T.ph)?.classList.remove('hidden');
  ezSetLive(slot, 'خاموش', '');
  ezHideProblem(slot);
  ezSetRes(slot, '');
  if (S.kind === 'cam' && S.camId) {
    try { await api(`/api/cameras/${S.camId}/stop`, { method: 'POST' }); } catch { /* */ }
  }
  S.kind = ''; S.camId = null;
}

async function ezStop(silent = false) {
  await ezTileStop('A');
  await ezTileStop('B');
  ez.running = false;
  ezResetDisplay();
  ezSetButtons('idle');
  if (!silent) toast('دوربین‌ها خاموش شدند');
}

function ez2Stop() { return ezTileStop('B'); }

function ezRetry() {
  const go = async () => { await ezStop(true); await ezStart(); };
  go();
}

/* ───────────────────────────── دوربین IP: تصویر ───────────────────────────── */
function ezCamImgStop(slot) {
  const S = ezTiles[slot];
  clearInterval(S._camImg); S._camImg = null;
  clearTimeout(S._imgRetry); S._imgRetry = null;
  clearTimeout(S._imgStall); S._imgStall = null;
  const img = $(EZ_T[slot].img);
  if (img) img.onerror = null;
}

function ezShowCamImage(slot, on) {
  const S = ezTiles[slot];
  const img = $(EZ_T[slot].img);
  if (!on) {
    ezCamImgStop(slot);
    if (img) { img.classList.add('hidden'); img.removeAttribute('src'); img.dataset.mode = ''; }
    return;
  }
  if (!S.camId || !img) return;
  img.classList.remove('hidden');
  $(EZ_T[slot].ph)?.classList.add('hidden');
  ezCamImgLive(img, S.camId, S, slot);
}

/* استریم MJPEG با بازگشت خودکار: اگر استریم قطع/بی‌حرکت شد، عکس تکی می‌گیریم و
   هر ۱۵ ثانیه استریم را دوباره امتحان می‌کنیم (قبلاً بازگشت یک‌طرفه بود). */
function ezCamImgLive(img, camId, S, slot) {
  ezCamImgStop(slot);
  const streamUrl = () => `/api/cameras/${camId}/stream?t=${Date.now()}`;
  const snapUrl = () => `/api/cameras/${camId}/frame?t=${Date.now()}`;
  const toSnap = () => {
    if (!S.active) return;
    if (S._imgMode === 'snap') return;
    S._imgMode = 'snap';
    img.onerror = null;
    img.src = snapUrl();
    clearInterval(S._camImg);
    S._camImg = setInterval(() => {
      if (!S.active || !img.isConnected) return;
      img.src = snapUrl();
    }, 800);
    clearTimeout(S._imgRetry);
    S._imgRetry = setTimeout(toStream, 15000);
  };
  const toStream = () => {
    if (!S.active) return;
    S._imgMode = 'stream';
    clearInterval(S._camImg); S._camImg = null;
    clearTimeout(S._imgRetry); S._imgRetry = null;
    img.onerror = () => toSnap();
    img.src = streamUrl();
    clearTimeout(S._imgStall);
    S._imgStall = setTimeout(() => { if (!img.naturalWidth) toSnap(); }, 7000);
  };
  toStream();
}

async function ezPrimeTile(slot) {
  // با هر «شروع دوربین» دو کار انجام می‌شود:
  //   ۱) پولینگ از id تازه‌ترین رخداد کل سامانه شروع می‌شود، پس رخدادهای قدیمی
  //      (که شاید مربوط به دوربینی باشد که همین حالا اضافه شده) دوباره روی
  //      کارت نتیجه نمی‌آیند و «ثبت تکراری» دیده نمی‌شود.
  //   ۲) چیپ «آخرین پلاک» همین دوربین از سابقه پر می‌شود (بدون هیچ کارتی).
  const S = ezTiles[slot];
  try {
    const rows = await api('/api/events?limit=20');
    const all = (rows || []).slice().sort((a, b) => Number(b.id) - Number(a.id));
    S.lastEventId = all.length ? Number(all[0].id) || 0 : 0;
    const mine = all.find((e) => Number(e.camera_id) === Number(S.camId));
    if (mine) {
      const plate = mine.plate_display || mine.plate_key || '';
      ezTileLast(slot, { decision: { plate, key: mine.plate_key, status: mine.status }, plate });
    }
  } catch { /* شبکه لرزید؛ پولینگ از صفر شروع می‌کند و فقط رخدادهای بعدی را می‌آورد */ }
}

function ezStartHealth(slot) {
  const S = ezTiles[slot];
  clearInterval(S._health);
  S._health = setInterval(() => ezCheckHealth(slot), 3000);
}

async function ezCheckHealth(slot) {
  const S = ezTiles[slot];
  if (!S.active || S.kind !== 'cam' || !S.camId) return;
  let st = null;
  try { st = await api(`/api/cameras/${S.camId}/status`); } catch { return; }
  if (!S.active) return;
  const state_ = String((st && st.state) || 'stopped');
  if (st && st.resolution) ezSetRes(slot, st.resolution);
  if (state_ === 'live') {
    ezSetLive(slot, 'زنده', 'on');
    ezHideProblem(slot);
    S._restarts = 0;
    return;
  }
  if (state_ === 'connecting' || state_ === 'reconnecting') {
    ezSetLive(slot, 'در حال اتصال…', 'wait');
    return;
  }
  ezSetLive(slot, state_ === 'error' ? 'قطع شد' : 'متوقف', 'err');
  const now = Date.now();
  if (S._restarts < 5 && now - (S._restartAt || 0) > 8000) {
    S._restartAt = now;
    S._restarts += 1;
    try { await api(`/api/cameras/${S.camId}/start`, { method: 'POST' }); } catch { /* */ }
    return;
  }
  if (S._restarts >= 5) {
    ezProblem(slot, 'ارتباط با دوربین برقرار نشد',
      (st && st.last_error) ? String(st.last_error) : 'آدرس، شبکه یا روشن‌بودن دوربین را بررسی کنید.', 'retry');
  }
}

/* ───────────────────────────── حلقهٔ فریم ───────────────────────────── */
function ezTileGrab(slot) {
  const video = $(EZ_T[slot].video);
  if (!video || !video.videoWidth) return null;
  const MAXW = 960;                       // موتور روی ۳۲۰ کار می‌کند؛ بزرگ‌تر سودی ندارد
  const scale = Math.min(1, MAXW / video.videoWidth);
  const w = Math.round(video.videoWidth * scale);
  const h = Math.round(video.videoHeight * scale);
  const key = slot === 'B' ? '_canvasB' : '_canvasA';
  if (!ez[key]) ez[key] = document.createElement('canvas');
  const c = ez[key];
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  try {
    c.getContext('2d').drawImage(video, 0, 0, w, h);
    return c.toDataURL('image/jpeg', 0.85);
  } catch { return null; }
}

function ezTileSchedule(slot) {
  const S = ezTiles[slot];
  clearTimeout(S.timer);
  S.timer = null;
  if (!S.active || !state.simple) return;
  const wait = document.hidden ? 1500 : S.backoff.ms;
  S.timer = setTimeout(async () => { await ezTileTick(slot); ezTileSchedule(slot); }, wait);
}

async function ezTileTick(slot) {
  const S = ezTiles[slot];
  if (!S.active || S.busy || !state.simple || document.hidden) return;

  if (S.kind === 'cam') {
    try { await ezPollIpCamera(slot); } catch { /* شبکه لرزید؛ نوبت بعد */ }
    return;
  }

  S.busy = true;
  const t0 = performance.now();
  try {
    const b64 = ezTileGrab(slot);
    if (!b64) {
      // چند فریم خالی پشت سر هم = ترک وب‌کم مرده؛ خودمان دوباره بازش می‌کنیم
      if (S._grabbedOnce && (S._nulls = (S._nulls || 0) + 1) >= 4) {
        S._nulls = 0;
        await ezReopenWebcam(slot);
      }
      return;
    }
    S._grabbedOnce = true; S._nulls = 0;
    const out = await sendFrame(b64, {
      mode: 'live',
      camera: slot === 'B' ? 'وب‌کم دوم' : 'وب‌کم این دستگاه',
      session: S.session,
      timeoutMs: 15000,
    });
    S.backoff.errs = 0;
    ezRender(out, slot);
  } catch (e) {
    S.backoff.errs += 1;
    if (S.backoff.errs === 4) {
      ezProblem(slot, 'ارتباط با سامانه قطع است',
        'پنجرهٔ برنامه (run.bat) باید باز بماند؛ بعد از وصل‌شدن، صفحه را با F5 تازه کنید.', '');
    }
  } finally {
    S.busy = false;
  }
  const took = Math.max(0, performance.now() - t0);
  const period = Math.max(520, Math.min(2000, took * 1.12));
  S.backoff.ms = Math.max(120, period - took);
}

function ezResetVotes(session) {
  try {
    const fd = new FormData();
    fd.append('session', session);
    fetch('/api/stream/reset', { method: 'POST', body: fd }).catch(() => {});
  } catch { /* بی‌صدا */ }
}

async function ezReopenWebcam(slot) {
  const S = ezTiles[slot];
  const vid = $(EZ_T[slot].video);
  if (!vid || !S.active || S.kind === 'cam') return;
  try {
    if (vid.srcObject) {
      try { vid.srcObject.getTracks().forEach((t) => t.stop()); } catch { /* */ }
      vid.srcObject = null;
    }
    const stream = await ezOpenUserCamera(S._wantDev || '');
    vid.srcObject = stream;
    vid.classList.remove('hidden');
    vid.muted = true;
    vid.setAttribute('playsinline', '');
    try { await vid.play(); } catch { /* */ }
    ezSetLive(slot, 'زنده', 'on');
    ezHideProblem(slot);
  } catch (e) {
    logError(slot === 'B' ? 'دوربین دوم' : 'دوربین', 'باز کردن مجدد وب‌کم ممکن نشد',
      (e && (e.name || e.message)) || String(e), 'webcam_reopen');
    ezSetLive(slot, 'قطع شد', 'err');
  }
}

/* وب‌کم با زنجیرهٔ جایگزین: اگر محدودیت سخت رد شد، ساده‌تر امتحان می‌کنیم. */
async function ezOpenUserCamera(deviceId = '') {
  const md = navigator.mediaDevices;
  const tries = deviceId
    ? [{ video: { deviceId: { exact: deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false },
       { video: { deviceId: deviceId }, audio: false },
       { video: true, audio: false }]
    : [{ video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false },
       { video: { width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false },
       { video: true, audio: false }];
  let lastErr = null;
  for (const c of tries) {
    try { return await md.getUserMedia(c); }
    catch (e) {
      lastErr = e;
      // این خطاها با ساده‌ترکردن محدودیت درست نمی‌شوند
      if (['NotAllowedError', 'PermissionDeniedError', 'SecurityError',
           'NotFoundError', 'DevicesNotFoundError'].includes(e && e.name)) throw e;
    }
  }
  throw lastErr || new Error('وب‌کم باز نشد');
}

/* ───────────────────────── دوربین IP: رویدادها ───────────────────────── */
async function ezOwners() {
  if (ez._owners && (Date.now() - ez._ownersAt) < 20000) return ez._owners;
  try {
    const rows = await api('/api/vehicles');
    const map = {};
    (rows || []).forEach((v) => { map[v.plate_key] = v; });
    ez._owners = map; ez._ownersAt = Date.now();
    return map;
  } catch { return ez._owners || {}; }
}

function ezEventToOut(row, owners) {
  const v = (owners && owners[row.plate_key]) || null;
  const resident = (v && row.status === 1) ? {
    id: v.resident_id, full_name: v.resident_name || '', unit: v.unit || '',
    photo: v.resident_photo || '', phone: v.resident_phone || '',
    role: v.resident_role || 'resident',
  } : null;
  const d = {
    status: row.status, status_text: row.status_text || '', allowed: row.status === 1,
    reason: row.reason || '', direction: row.direction || '', key: row.plate_key || '',
    plate: row.plate_display || row.plate_key || '', duplicate: false,
    duration_minutes: row.duration_minutes, resident,
    event_id: row.id, confidence: row.confidence, camera: row.camera,
  };
  return {
    decision: d, plate: d.plate, canonical: d.key, plate_conf: row.confidence,
    read: { status: 'confirmed', reason: row.reason || '', score: row.confidence },
    car_photo: row.frame || null,
    owner_photo: resident ? resident.photo : null,
  };
}

async function ezPollIpCamera(slot) {
  const S = ezTiles[slot];
  if (!S.active || S.kind !== 'cam' || !S.camId) return;
  const after = Number(S.lastEventId || 0);
  const rows = await api(after ? `/api/events?limit=20&after_id=${after}` : '/api/events?limit=20');
  if (!S.active) return;
  // `after_id` را سرور هم فیلتر می‌کند؛ این شرط برای سرورهای قدیمی‌تر و
  // اطمینان کامل است: رخدادی که قبلاً دیده شده دوباره روی صفحه نمی‌آید.
  const mine = (rows || []).filter((e) => Number(e.camera_id) === Number(S.camId)
                                        && Number(e.id) > after);
  if (!mine.length) return;
  const top = mine[0];                       // تازه‌ترین اول
  S.lastEventId = Math.max(after, Number(top.id) || 0);
  const owners = await ezOwners();
  if (!S.active) return;
  ezRender(ezEventToOut(top, owners), slot);
  loadEasyHistory();
}

/* ───────────────────────────── نمایش نتیجه ───────────────────────────── */
function ezPanel(state_) {
  const card = $('#ezVerdictCard');
  if (card) card.dataset.state = state_ || 'idle';
  $('#ezGuide')?.classList.toggle('hidden', (state_ || 'idle') !== 'idle');
}

function ezVerdict(cls, icon, big, sub) {
  const v = $('#ezVerdict');
  if (!v) return;
  const sig = `${cls}|${icon}|${big}|${sub || ''}`;
  if (ez._vsig === sig) return;
  ez._vsig = sig;
  v.className = 'ez-verdict ' + cls;
  const ic = $('#ezIcon'); if (ic) ic.textContent = icon;
  const bg = $('#ezBig'); if (bg) bg.textContent = big;
  const sb = $('#ezSub'); if (sb) sb.innerHTML = sub || '';
}

function ezShowPlate(plateText) {
  const wrap = $('#ezPlateWrap');
  if (!wrap) return;
  if (!plateText) { wrap.classList.add('hidden'); ez._psig = ''; return; }
  if (ez._psig === plateText) { wrap.classList.remove('hidden'); return; }
  ez._psig = plateText;
  wrap.classList.remove('hidden');
  $('#ezPlate').innerHTML = `<div class="plate-wrap">${plateWidgetHtml(plateText, { size: '' })}
    <div class="plate-caption">پلاک خوانده‌شده</div></div>`;
}

function ezTileLast(slot, out) {
  const el = $(EZ_T[slot].last);
  if (!el || !out) return;
  const d = out.decision || null;
  let txt = '';
  let cls = '';
  if (d) {
    txt = d.plate || out.plate || d.key || '';
    cls = d.status === 1 ? 'ok' : d.status === 0 ? 'bad' : 'warn';
  } else if (out.plate || out.canonical) {
    txt = out.plate || out.canonical;
  }
  if (!txt) { el.className = 'ez-last hidden'; el.textContent = ''; return; }
  el.textContent = txt;
  el.className = 'ez-last' + (cls ? ' ' + cls : '');
}

function ezPlayFor(status_, key) {
  const ev = (ez.lastOut && ez.lastOut.decision && ez.lastOut.decision.event_id) || 0;
  const k = `${status_}|${ev}|${key || ''}`;
  if (ez._soundKey === k) return;
  ez._soundKey = k;
  try { playSoundForState(status_); } catch { /* بی‌صدا */ }
}

function ezRenderWho(out) {
  const d = (out && out.decision) || null;
  const who = $('#ezWho');
  if (!who) return;
  const cfg = ez.holdCfg;
  const key = (d && d.key) || out.canonical || '';
  const r = (d && d.resident) || null;
  const ownerPhoto = out.owner_photo || (r && r.photo) || '';
  const carPhoto = out.car_photo || out.frame || '';
  const showOwner = cfg.showOwnerPhoto !== false;
  const showCar = cfg.showCarPhoto !== false;
  const showConf = cfg.showConfidence !== false;

  if (!d || (!showOwner && !showCar && !showConf)) {
    who.classList.add('hidden');
    return;
  }
  who.classList.remove('hidden');

  const box = document.querySelector('.ez-who-ph');
  const img = $('#ezOwnerPhoto');
  const ph = $('#ezOwnerPh');
  const addBtn = $('#ezPhotoBtn');
  if (box) box.style.display = showOwner ? '' : 'none';
  if (showOwner) {
    if (ownerPhoto) {
      const url = /^\/photos\//.test(ownerPhoto) ? ownerPhoto : photoUrl(ownerPhoto) + '?role=staff';
      if (img && img.dataset.src !== url) { img.dataset.src = url; img.src = url; }
      img?.classList.remove('hidden');
      ph?.classList.add('hidden');
    } else {
      img?.classList.add('hidden');
      ph?.classList.remove('hidden');
    }
    const canUpload = !!key && d && d.status !== 0;
    if (addBtn) addBtn.style.display = canUpload ? '' : 'none';
    ez.lastPhotoKey = key;
  }

  const nameEl = $('#ezWhoName');
  const unitEl = $('#ezWhoUnit');
  if (nameEl) {
    nameEl.textContent = (r && r.full_name) ? r.full_name
      : (d.status === 1 ? 'مالک ثبت نشده' : d.status === 0 ? 'خودرو غیرمجاز' : 'پلاک ثبت‌نشده');
  }
  if (unitEl) {
    const u = (r && r.unit) ? String(r.unit).trim() : '';
    unitEl.textContent = !u ? '' : (/^واحد/.test(u) ? u : `واحد ${u}`);
  }

  const confEl = $('#ezWhoConf');
  if (confEl) {
    if (showConf) {
      const sc = typeof (out.read && out.read.score) === 'number' ? out.read.score : d.confidence;
      if (sc != null && isFinite(Number(sc))) {
        confEl.innerHTML = `دقت تشخیص: <b>${fa(Math.round(Number(sc) * 100))}٪</b>`;
        confEl.classList.remove('hidden');
      } else {
        confEl.innerHTML = '';
        confEl.classList.add('hidden');
      }
    } else {
      confEl.innerHTML = '';
      confEl.classList.add('hidden');
    }
  }

  const carWrap = document.querySelector('.ez-who-car');
  const carImg = $('#ezCarPhoto');
  if (carWrap) carWrap.style.display = showCar ? '' : 'none';
  if (showCar && carPhoto) {
    const url = frameUrl(carPhoto);
    if (carImg.dataset.src !== url) {
      carImg.dataset.src = url;
      carImg.src = url;
      carImg.onclick = () => showFrame(url);
    }
    carImg.classList.remove('hidden');
    $('#ezCarPh')?.classList.add('hidden');
  } else {
    carImg?.classList.add('hidden');
    $('#ezCarPh')?.classList.remove('hidden');
  }
}

function ezRender(out, slot = 'A') {
  if (!out) return;
  ez.lastOut = out;
  ez._lastSlot = slot;
  ezTileLast(slot, out);
  const d = out.decision;
  const read = out.read || {};

  if (!d) {
    if (ezHoldActive()) return;
    // تا وقتی نتیجه‌ای روی صفحه است، با فریم‌های خالی آن را پاک نمی‌کنیم
    if (ez._shown) return;
    if (out.canonical || out.plate) {
      ezVerdict('idle', '◌', 'در حال تأیید…',
        `پلاک: ${esc(out.plate || out.canonical)} — چند فریم دیگر لازم است`);
      ezShowPlate(out.plate || out.canonical);
      ezPanel('idle');
      return;
    }
    const code = read.error || read.reason || '';
    ezVerdict('idle', '◌', 'آماده', esc(FRAME_ERR_TEXT[code] || 'خودرو را مقابل دوربین نگه دارید'));
    ezPanel('idle');
    ezShowPlate('');
    $('#ezWho')?.classList.add('hidden');
    $('#ezOkBox')?.classList.add('hidden');
    return;
  }

  const key = d.key || out.canonical || '';
  const newPlate = !!ez.holdCfg.skipNewPlate && ez.hold && ez.hold.key && key && key !== ez.hold.key;

  // «همان حضور قبلی» (decision.duplicate): همان خودرو هنوز جلوی دوربین است.
  // فقط چیپ «آخرین پلاک» تازه می‌شود؛ کارت نتیجه، نوار انتظار، صدا و فرم دست
  // نمی‌خورند. قبلاً هر پولینگ/هر فریم دوباره این‌ها را از صفر می‌کرد و روی
  // صفحه «پشت سر هم همان پلاک» ثبت می‌شد.
  if (d.duplicate && key && ez._shownKey === key) { ezTileLast(slot, out); return; }

  if (ezHoldActive() && !newPlate) return;      // همان خودرو جلوی دوربین است → صفحه نلرزد
  if (newPlate) ezHoldClear();

  const sig = `${key}|${d.status}|${d.event_id || 0}|${d.duplicate ? 1 : 0}`;
  if (sig === ez._rsig) return;                 // همین نتیجه همین حالا روی صفحه است
  ez._rsig = sig;
  ez._shown = true;
  ez._shownKey = key || '';
  ez.lastKey = key;

  if (ez.holdCfg.showPlateCard === false) $('#ezPlateWrap')?.classList.add('hidden');
  else ezShowPlate(d.plate || out.plate || key);

  ezRenderWho(out);
  ezHoldStart(key);

  if (d.status === 1) {
    ezVerdict('allowed', '✓', 'مجاز', d.duplicate
      ? 'همین حالا ثبت شده بود — خودرو همان‌جا است'
      : 'اجازهٔ ورود بدهید' + (d.direction ? ` — ${dirLabel(d.direction)} ثبت شد` : ''));
    ezPanel('allowed');
    ezCloseForm(true);
    const who = d.resident && d.resident.full_name ? d.resident.full_name : '';
    const ok = $('#ezOkBox');
    if (ok) ok.innerHTML = who ? `این خودرو مال <b>${esc(who)}</b> است.` : '';
    ok?.classList.toggle('hidden', !who);
    autoFillAfterRegister();
    ezPlayFor(d.status, key);
  } else if (d.status === 0) {
    ezVerdict('denied', '✕', 'غیرمجاز', esc(d.reason || 'این خودرو مجوز ندارد'));
    ezPanel('denied');
    ezCloseForm(true);
    $('#ezOkBox')?.classList.add('hidden');
    ezPlayFor(d.status, key);
  } else {
    ezVerdict('unreg', '!', 'ثبت‌نشده',
      'این پلاک در سامانه نیست. همین حالا ثبتش کنید — فقط نام و واحد لازم است.');
    ezPanel('unreg');
    $('#ezOkBox')?.classList.add('hidden');
    ezPlayFor(d.status, key);
    if (ez._formDismissed !== key) ezOpenForm(key, d.plate || out.plate || key);
  }
}

/* ─────────────────────── «چند ثانیه صبر» ─────────────────────── */
function ezHoldActive() {
  return !!(ez.hold && ez.hold.until > Date.now());
}

function ezHoldClear() {
  if (ez.hold) {
    clearTimeout(ez.hold.timer);
    clearInterval(ez.hold.raf);
    ez.hold = null;
  }
  $('#ezHold')?.classList.add('hidden');
}

function ezHoldStart(key) {
  const secs = Number(ez.holdCfg.seconds) || 0;
  if (secs <= 0) { ezHoldClear(); return; }
  ezHoldClear();
  const until = Date.now() + secs * 1000;
  ez.hold = { until, key: key || '', timer: null, raf: null };
  const boxEl = $('#ezHold');
  if (boxEl) boxEl.classList.remove('hidden');
  const fill = $('#ezHoldFill');
  const txt = $('#ezHoldTxt');
  const paint = () => {
    if (!ez.hold) return;
    const left = Math.max(0, ez.hold.until - Date.now());
    const ratio = secs > 0 ? left / (secs * 1000) : 0;
    if (fill) fill.style.transform = `scaleX(${ratio})`;
    if (txt) txt.textContent = left > 0
      ? `نتیجه ${fa(Math.ceil(left / 1000))} ثانیه روی صفحه می‌ماند`
      : 'آمادهٔ خودروی بعدی';
  };
  paint();
  ez.hold.raf = setInterval(paint, 150);
  ez.hold.timer = setTimeout(() => {
    if (ez.hold) { clearInterval(ez.hold.raf); ez.hold.raf = null; ez.hold.until = 0; }
    const t = $('#ezHoldTxt');
    if (t) t.textContent = 'آمادهٔ خودروی بعدی';
  }, secs * 1000);
}

/* ─────────────────────── فرم ثبت پلاک ─────────────────────── */
function ezOpenForm(key, plateText) {
  if (!key) return;
  const form = $('#ezForm');
  if (!form) return;
  const same = ez.lastKey === key && !form.classList.contains('hidden');
  ez._formPlate = plateText || key;
  ez.lastKey = key;
  if (same) return;
  form.classList.remove('hidden');
  $('#ezScrim')?.classList.remove('hidden');
  const btn = $('#ezSave');
  if (btn) {
    btn.disabled = false;
    btn.innerHTML = '<span aria-hidden="true">✓</span><span class="ez-btn-tx">ثبت پلاک</span>';
  }
  const msg = $('#ezFormMsg');
  if (msg) msg.textContent = '';
  if (!$('#ezName')?.value) setTimeout(() => $('#ezName')?.focus(), 80);
}

function ezCloseForm(resetDismiss) {
  const form = $('#ezForm');
  if (form) form.classList.add('hidden');
  $('#ezScrim')?.classList.add('hidden');
  const msg = $('#ezFormMsg');
  if (msg) msg.textContent = '';
  if (resetDismiss) ez._formDismissed = '';
}

async function ezSave() {
  const name = ($('#ezName')?.value || '').trim();
  const unit = ($('#ezUnit')?.value || '').trim();
  const make = ($('#ezMake')?.value || '').trim();
  const msg = $('#ezFormMsg');
  if (!name) { if (msg) msg.textContent = 'نام و نام خانوادگی را بنویسید'; $('#ezName')?.focus(); return; }
  if (!unit) { if (msg) msg.textContent = 'شمارهٔ واحد را بنویسید'; $('#ezUnit')?.focus(); return; }
  const out = ez.lastOut || {};
  const plate = ez._formPlate || (out.decision && out.decision.plate) || out.plate || out.canonical || '';
  if (!plate) { if (msg) msg.textContent = 'پلاک خوانده نشده — چند لحظه صبر کنید'; return; }

  const btn = $('#ezSave');
  if (btn) { btn.disabled = true; btn.innerHTML = '<span aria-hidden="true">⏳</span><span class="ez-btn-tx">در حال ثبت…</span>'; }
  try {
    const r = await api('/api/easy/register', {
      method: 'POST',
      body: {
        plate, name, unit, make,
        camera: (out.decision && out.decision.camera) ? out.decision.camera : 'ثبت سریع',
        confidence: out.plate_conf ?? null,
      },
    });
    if (msg) msg.textContent = '';
    if (btn) { btn.disabled = false; btn.innerHTML = '<span aria-hidden="true">✓</span><span class="ez-btn-tx">ثبت پلاک</span>'; }
    toast(r.message || 'پلاک ثبت شد', 'ok');
    $('#ezName').value = ''; $('#ezUnit').value = ''; $('#ezMake').value = '';
    autoFillAfterRegister({ name, unit, make, key: r.plate_key });
    ezCloseForm(true);
    ez._formDismissed = '';
    ez._owners = null;                       // فهرست مالکان تازه شد
    loadEasyHistory();
    if (r.decision) {
      ezRender({ ...out, decision: r.decision, canonical: r.plate_key, plate: r.plate_display },
               ez._lastSlot || 'A');
    }
    // پیام موفقیت ثبت بعد از نمایش نتیجه نوشته می‌شود (وگرنه کارت «مجاز» آن را بازنویسی می‌کرد)
    const ok = $('#ezOkBox');
    if (ok) ok.innerHTML = `<b>✓ ثبت شد.</b> ${esc(r.message || '')}`;
    ok?.classList.remove('hidden');
  } catch (e) {
    if (msg) msg.textContent = e.message || 'ثبت ممکن نشد — دوباره تلاش کنید';
    if (btn) { btn.disabled = false; btn.innerHTML = '<span aria-hidden="true">✓</span><span class="ez-btn-tx">ثبت پلاک</span>'; }
    logError('ثبت', 'ثبت سریع پلاک ممکن نشد', (e && e.message) || String(e), 'easy_register');
  }
}

/* پر کردن خودکار نام/واحد از ثبت قبلی (تا تایپ دوباره لازم نباشد) */
let _ezLastOwner = { name: '', unit: '', make: '' };
function autoFillAfterRegister(info) {
  if (info && info.name) {
    _ezLastOwner = { name: info.name, unit: info.unit || _ezLastOwner.unit, make: info.make || '' };
  }
  if ($('#ezName') && !$('#ezName').value && _ezLastOwner.name) {
    $('#ezName').value = _ezLastOwner.name;
    $('#ezUnit').value = _ezLastOwner.unit || '';
    $('#ezMake').value = _ezLastOwner.make || '';
  }
}

/* ─────────────────────── سابقهٔ پلاک‌ها ─────────────────────── */
async function loadEasyHistory() {
  const box = $('#ezHist');
  if (!box) return;
  let rows = [];
  try { rows = await api('/api/events?limit=10'); } catch { return; }
  const cnt = $('#ezHistCount');
  if (cnt) cnt.textContent = fa(rows.length);
  if (!rows.length) {
    box.innerHTML = '<div class="ez-empty">فعلاً ترددی ثبت نشده است</div>';
    return;
  }
  box.innerHTML = rows.map((e) => {
    const st = STATUS[e.status] || { label: e.status_text || '—' };
    const tagCls = e.status === 1 ? 'ok' : e.status === 0 ? 'bad' : 'warn';
    const img = e.frame
      ? `<img class="ez-thumb" src="${frameUrl(e.frame)}" loading="lazy" alt=""
              onerror="this.onerror=null;this.classList.add('ez-thumb-empty');this.removeAttribute('src')">`
      : '<div class="ez-thumb ez-thumb-empty">—</div>';
    const dur = (e.duration_minutes != null && e.direction === 'exit')
      ? ` · ${fa(Number(e.duration_minutes).toFixed(0))} دقیقه` : '';
    const seen = (e.seen_count || 1) > 1 ? ` · ${fa(e.seen_count)} بار دیده شد` : '';
    return `<div class="ez-hrow ${tagCls}" data-ezframe="${esc(e.frame || '')}">
      ${img}
      <div class="ez-meta">
        <div class="ez-meta-top">
          ${plateInlineHtml(e.plate_display || e.plate_key || '—', { size: 'xs' })}
          <span class="ez-tag ${tagCls}">${esc(st.label)}</span>
        </div>
        <small>${fmtTime(e.ts)} · ${dirLabel(e.direction)}${dur}${seen}</small>
      </div>
    </div>`;
  }).join('');
}

async function ezArchive() {
  const msg = $('#ezHistMsg');
  const btn = $('#ezArchive');
  if (btn) btn.disabled = true;
  if (msg) msg.textContent = 'در حال ساخت بایگانی…';
  try {
    const r = await api('/api/archive/rebuild', { method: 'POST' });
    if (msg) {
      msg.textContent = r.ok
        ? `بایگانی ساخته شد: ${fa(r.events)} تردد · ${fa(r.plates)} پلاک · ${fa(r.days)} روز — فایل Excel و پوشه‌های عکس آماده است`
        : `ساخت بایگانی مشکل داشت: ${r.error || ''}`;
    }
    toast(r.ok ? 'بایگانی ساخته شد' : 'ساخت بایگانی مشکل داشت', r.ok ? 'ok' : 'err');
  } catch (e) {
    if (msg) msg.textContent = e.message || 'ساخت بایگانی ممکن نشد';
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ─────────────────────── تمام‌صفحه و پیمایش ─────────────────────── */
function ezToggleFullscreen() {
  try {
    if (document.fullscreenElement) { document.exitFullscreen(); return; }
    const p = document.documentElement.requestFullscreen?.();
    if (p && p.catch) p.catch(() => toast('تمام‌صفحه در این مرورگر ممکن نشد', 'err'));
  } catch { /* بی‌صدا */ }
}

function ezSyncFullBtn() {
  const b = $('#ezFull');
  if (!b) return;
  const lbl = b.querySelector('.ez-ico-lbl');
  if (lbl) lbl.textContent = document.fullscreenElement ? 'خروج' : 'تمام‌صفحه';
  b.title = document.fullscreenElement ? 'خروج از تمام‌صفحه' : 'تمام‌صفحه (کلید F)';
}

function ezGotoAddCamera() {
  toast('دوربین تازه را در همین صفحه اضافه کنید', 'ok');
  try {
    setSimple(false);
    switchView('cameras');
    openCamModal();
  } catch { /* بی‌صدا */ }
}

/* ─────────────────────── چرخهٔ صفحهٔ ساده ─────────────────────── */
function ezResetDisplay() {
  ez.lastOut = null; ez.lastKey = ''; ez._formPlate = ''; ez._formDismissed = '';
  ez._shown = false; ez._shownKey = ''; ez._rsig = ''; ez._soundKey = ''; ez._vsig = ''; ez._psig = '';
  ezHoldClear();
  ezVerdict('idle', '◌', 'آماده', 'خودرو را مقابل دوربین نگه دارید');
  ezPanel('idle');
  $('#ezPlateWrap')?.classList.add('hidden');
  $('#ezWho')?.classList.add('hidden');
  $('#ezOkBox')?.classList.add('hidden');
  ezCloseForm(true);
  ['#ezLastA', '#ezLastB'].forEach((s) => {
    const el = $(s);
    if (el) { el.className = 'ez-last hidden'; el.textContent = ''; }
  });
}

function ezTickClock() {
  const t = $('#ezClockT');
  const d = $('#ezClockD');
  if (!t) return;
  const now = new Date();
  try {
    t.textContent = new Intl.DateTimeFormat('fa-IR', {
      hour: '2-digit', minute: '2-digit', second: '2-digit',
    }).format(now);
    if (d) d.textContent = new Intl.DateTimeFormat('fa-IR', {
      day: '2-digit', month: '2-digit',
    }).format(now);
  } catch {
    t.textContent = now.toLocaleTimeString('fa-IR');
    if (d) d.textContent = '';
  }
}

async function ezSyncSys() {
  const boxEl = $('#ezSys');
  const txt = $('#ezSysTxt');
  if (!boxEl || !txt) return;
  try {
    const h = await api('/api/health');
    boxEl.classList.toggle('on', !!h.ok);
    boxEl.classList.toggle('down', !h.ok);
    txt.textContent = h.ok ? 'سامانه فعال' : 'خطای موتور';
    boxEl.title = h.ok ? 'سامانه سالم است' : 'موتور تشخیص خطا دارد — صفحهٔ خطاها را ببینید';
  } catch {
    boxEl.classList.remove('on');
    boxEl.classList.add('down');
    txt.textContent = 'قطع ارتباط';
    boxEl.title = 'ارتباط با سامانه برقرار نیست — پنجرهٔ برنامه (run.bat) را بررسی کنید';
  }
}

function ezAutoStart() {
  if (!state.simple || ez.running || ez.starting) return;
  const a = $('#ezCamSel')?.value || '';
  const bOn = !$('#ezTileB')?.classList.contains('hidden');
  const b = bOn ? ($('#ezCamSel2')?.value || '') : '';
  // خودکار فقط دوربین IP (بدون نیاز به اجازهٔ مرورگر)؛ وب‌کم با کلیک کاربر
  if (a.startsWith('cam:') || b.startsWith('cam:')) ezStart();
}

function refreshEasy() {
  if (!state.simple) return;
  if (!ez._cfgLoaded) { ez._cfgLoaded = true; ezLoadHoldCfg(); }
  ezLoadCams().then(() => {
    if (!ez._autoTried) { ez._autoTried = true; ezAutoStart(); }
  });
  loadEasyHistory();
  ezTickClock();
  clearInterval(ez._clockTimer);
  ez._clockTimer = setInterval(ezTickClock, 1000);
  clearInterval(ez._histTimer);
  ez._histTimer = setInterval(() => { if (state.simple) loadEasyHistory(); }, 6000);
  ezSyncSys();
  clearInterval(ez._sysTimer);
  ez._sysTimer = setInterval(ezSyncSys, 15000);
  ezSyncFullBtn();
  if (ez.lastOut) ezRender(ez.lastOut);
}

function exitSimple() {
  setSimple(false);
  toast('حالت کامل فعال شد', 'ok');
}

function bindEasy() {
  $('#ezStart')?.addEventListener('click', () => ezStart());
  $('#ezStop')?.addEventListener('click', () => ezStop());
  $('#ezSave')?.addEventListener('click', () => ezSave());
  $('#ezFormClose')?.addEventListener('click', () => {
    ez._formDismissed = ez._formPlate || ez.lastKey || '';
    ezCloseForm(false);
  });
  $('#ezScrim')?.addEventListener('click', () => {
    ez._formDismissed = ez._formPlate || ez.lastKey || '';
    ezCloseForm(false);
  });
  $('#ezArchive')?.addEventListener('click', () => ezArchive());
  $('#ezExit')?.addEventListener('click', exitSimple);
  $('#ezFull')?.addEventListener('click', ezToggleFullscreen);

  $('#ezCamSel')?.addEventListener('change', async () => {
    const v = $('#ezCamSel').value || '';
    if (v === '__add') { ezGotoAddCamera(); return; }
    try { localStorage.setItem(LS_EZCAM_A, v); } catch { /* ignore */ }
    if (ezTiles.A.active) { await ezTileStop('A'); await ezTileStart('A'); }
    else if (ez.running) {
      const ok = await ezTileStart('A');
      ez.running = ok || ezTiles.B.active;
      ezSetButtons(ez.running ? 'running' : 'idle');
    }
  });

  $('#ezAddCam2')?.addEventListener('click', async () => {
    ezSyncDual(true);
    const sel = $('#ezCamSel2');
    if (sel) {
      if (!sel.value || sel.value === 'none') {
        // اولین دوربین IP را پیشنهاد بده (ولی خودکار روشن نکن)
        const first = [...sel.options].find((o) => o.value.startsWith('cam:'));
        if (first) sel.value = first.value;
      }
      sel.focus();
    }
    if (ez.running && sel && sel.value && sel.value !== 'none') {
      const ok = await ezTileStart('B');
      ez.running = ez.running || ok;
    }
  });

  $('#ezRemoveB')?.addEventListener('click', async () => {
    const sel = $('#ezCamSel2');
    if (sel) sel.value = 'none';
    try { localStorage.setItem(LS_EZCAM_B, 'none'); } catch { /* ignore */ }
    await ezTileStop('B');
    ezSyncDual(false);
    ez.running = ezTiles.A.active;
    ezSetButtons(ez.running ? 'running' : 'idle');
  });

  $('#ezCamSel2')?.addEventListener('change', async () => {
    const v = $('#ezCamSel2').value || 'none';
    if (v === '__add') { ezGotoAddCamera(); return; }
    try { localStorage.setItem(LS_EZCAM_B, v); } catch { /* ignore */ }
    if (v === 'none') {
      await ezTileStop('B');
      ezSyncDual(false);
      ez.running = ezTiles.A.active;
      ezSetButtons(ez.running ? 'running' : 'idle');
      return;
    }
    ezSyncDual(true);
    if (ezTiles.B.active) { await ezTileStop('B'); await ezTileStart('B'); }
    else if (ez.running) {
      const ok = await ezTileStart('B');
      ez.running = ez.running || ok;
    }
  });

  // «تلاش دوباره» داخل پیام خطای کاشی
  $('#easy')?.addEventListener('click', (e) => {
    if (e.target.closest('[data-ez-retry]')) ezRetry();
  });

  document.addEventListener('fullscreenchange', ezSyncFullBtn);
  document.addEventListener('keydown', (e) => {
    if (!state.simple || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)) return;
    if (e.key === 'f' || e.key === 'F') ezToggleFullscreen();
    if (e.key === 'Escape') ezCloseForm(false);
  });

  $('#ezHist')?.addEventListener('click', (e) => {
    const row = e.target.closest('[data-ezframe]');
    if (!row) return;
    const f = row.dataset.ezframe;
    if (f) showFrame(frameUrl(f));
  });

  $('#ezPhotoBtn')?.addEventListener('click', () => $('#ezPhotoFile')?.click());
  $('#ezPhotoFile')?.addEventListener('change', async (e) => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!f) return;
    const key = ez.lastPhotoKey;
    if (!key) { toast('اول پلاک خوانده شود', 'err'); return; }
    const out = ez.lastOut || {};
    const plate = (out.decision && out.decision.plate) || out.plate || key;
    const fd = new FormData();
    fd.append('plate', plate);
    fd.append('file', f);
    const btn = $('#ezPhotoBtn');
    if (btn) { btn.disabled = true; btn.textContent = 'در حال ارسال…'; }
    try {
      const r = await api('/api/owner-photo', { method: 'POST', body: fd });
      toast('عکس ذخیره شد', 'ok');
      ez._owners = null;
      if (ez.lastOut) {
        ez.lastOut.owner_photo = r.photo;
        if (ez.lastOut.decision && ez.lastOut.decision.resident) {
          ez.lastOut.decision.resident.photo = r.photo;
        }
        ez._rsig = '';
      }
      ezHoldClear();
      if (ez.lastOut) ezRender(ez.lastOut);
    } catch (err) {
      toast(err.message || 'ذخیرهٔ عکس ممکن نشد', 'err');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '＋ عکس'; }
    }
  });

  $('#ezName')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#ezUnit')?.focus(); });
  $('#ezUnit')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#ezMake')?.focus(); });
  $('#ezMake')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') ezSave(); });
}

async function boot() {
  // prefs first, so the page never flashes the complex layout at a senior user
  try {
    const sv = localStorage.getItem(LS_SIMPLE);
    const bv = localStorage.getItem(LS_BIG);
    if (sv !== null) state.simple = sv === '1';
    if (bv !== null) state.big = bv === '1';
  } catch { /* private mode */ }
  applySeniorMode();
  bind();
  bindEasy();
  startClock();
  window.addEventListener('error', (ev) => {
    logError('مرورگر', 'خطای غیرمنتظره در صفحه', (ev && ev.message) || String(ev), 'js');
  });
  window.addEventListener('unhandledrejection', (ev) => {
    const r = ev && ev.reason;
    logError('مرورگر', 'عملیات نیمه‌کاره ماند', (r && (r.message || r)) || String(r), 'js');
  });
  refreshErrBadge();
  await loadSounds();
  await loadCameras();
  $('#soundChk').checked = state.sound.enabled !== false;
  try {
    const h = await api('/api/health');
    const camBit = h.cameras_total ? ` · ${fa(h.cameras_live || 0)} از ${fa(h.cameras_total)} دوربین وصل` : '';
    $('#sideStatus').textContent = h.ok ? `سامانه فعال${camBit}` : 'خطا در موتور';
    if (h.version) $('#verLine').textContent = `نسخه ${fa(h.version)} · موتور پلاک ایران`;
  } catch {
    $('#sideStatus').textContent = 'بدون اتصال به سامانه';
    showCamProblem('<b>ارتباط با سامانه برقرار نشد.</b><br>مطمئن شوید پنجرهٔ برنامه (run.bat) باز است، بعد صفحه را با <b>F5</b> تازه کنید.');
  }

  // live refresh of stats / feed
  state.refreshTimer = setInterval(() => {
    if (state.view === 'scan') { loadStats(); loadRecent(); }
  }, 6000);

  // every 15 s: is the server still there? how many cameras are live? any new errors?
  setInterval(async () => {
    try {
      const h = await api('/api/health');
      const camBit = h.cameras_total ? ` · ${fa(h.cameras_live || 0)} از ${fa(h.cameras_total)} دوربین وصل` : '';
      const el = $('#sideStatus'); if (el) el.textContent = h.ok ? `سامانه فعال${camBit}` : 'خطا در موتور';
      const pill = $('#sysPillTxt'); if (pill) pill.textContent = h.ok ? 'سامانه فعال' : 'خطا در موتور';
      $('#sysPill')?.classList.toggle('down', !h.ok);
      state.errCount = Number(h.errors || 0);
      const b = $('#navErrBadge');
      if (b) { b.textContent = state.errCount ? fa(state.errCount) : ''; b.classList.toggle('on', !!state.errCount); }
    } catch {
      const el = $('#sideStatus'); if (el) el.textContent = 'بدون اتصال به سامانه';
      $('#sysPill')?.classList.add('down');
      const pill = $('#sysPillTxt'); if (pill) pill.textContent = 'قطع ارتباط';
    }
  }, 15000);
  loadHourChart();
  startTileLoop();
  if (state.simple) refreshEasy();     // v1.9: صفحهٔ ساده را از داده‌های واقعی پر کن
}

document.addEventListener('DOMContentLoaded', boot);
