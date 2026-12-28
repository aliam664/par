/* ═══════════════════════════════════════════════════════════════════════════
   پارکینگ هوشمند — core.js (مشترک داشبورد و حالت ساده)
   ابزارها · api · state · صدا · متن خطای فریم · ویجت پلاک · کمکی‌های وب‌کم
   ترتیب لود: اول این فایل، بعد dashboard.js یا easy.js.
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
    }).then(() => { if (typeof refreshErrBadge === 'function') refreshErrBadge(); }).catch(() => {});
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


const LS_SIMPLE = 'parking.simple';
const LS_BIG = 'parking.big';
const LS_EZCAM_A = 'parking.ezCamA';   // v1.10.0: دوربین انتخاب‌شدهٔ کاشی اول در حالت ساده
const LS_EZCAM_B = 'parking.ezCamB';   // v1.10.0: دوربین انتخاب‌شدهٔ کاشی دوم

/* ───────────────────────────── audio ───────────────────────────── */
const audio = new Audio();
audio.preload = 'auto';

function soundFileFor(state_) {
  const s = state.sound;
  return s.selected[String(state_)] || (state_ === 1 ? 'confirm_chime.wav' : state_ === 0 ? 'denied_low.wav' : 'warn_triple.wav');
}
function playSoundForState(st) {
  if (st === 0 && state.sound.muted?.['0']) return;
  if (state.sound.enabled === false) return;
  if ($('#soundChk')?.checked === false) return;   // داشبورد: سوییچ تنظیمات صدا (در حالت ساده نیست)
  try { if (localStorage.getItem('parking.easyMute') === '1') return; } catch { /* حالت ساده: بی‌صدا */ }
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


const FRAME_ERR_TEXT = {
  plate_not_found: 'در این فریم پلاکی دیده نشد — دوربین را کمی نزدیک‌تر یا مقابل خودرو بگیرید',
  low_plate_confidence: 'پلاک دیده شد ولی هنوز واضح نیست — چند لحظه صبر کنید',
  empty_plate_crop: 'کادر پلاک خالی بود — دوباره تلاش می‌کنیم',
  no_characters: 'پلاک پیدا شد ولی کاراکترها خوانده نشد',
  plate_incomplete: 'پلاک ناقص خوانده شد — چند فریم دیگر لازم است',
  blurry: 'تصویر تار است — دوربین را ثابت نگه دارید',
};


/* ---- پلاک ایران: تبدیل متن به قطعه‌های ویجت --------------------------------
   ورودی می‌تواند «۲۸ ی ۶۸۹ - ۲۳» یا «28-ی-689-23» باشد.                     */
function plateParts(plateText) {
  const raw = String(plateText || '');
  const t = raw.replace(/[۰-۹]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d));
  const digits = (t.match(/\d/g) || []);
  const alef = /الفـ?|الف/.test(t);
  const letters = (t.match(/[\u0600-\u06FFA-Za-z]/g) || []).filter((c) => c.trim());
  if (digits.length < 7 || (!letters.length && !alef)) return null;
  let letter = letters[0] || '';
  if (alef) letter = 'الف';
  if (letter === 'ا') letter = 'الف';
  return { a: digits.slice(0, 2).join(''), letter, c: digits.slice(2, 5).join(''), code: digits.slice(5, 7).join('') };
}

const PLATE_TYPE_CLASS = {
  'شخصی': '', 'تاکسی': 'type-taxi', 'دولتی': 'type-red', 'دیپلماتیک': 'type-diplomatic',
  'معلولین و جانبازان': 'type-green', 'عمومی': 'type-yellow', 'عمومی / حمل بار و مسافر': 'type-yellow',
  'کشاورزی': 'type-yellow', 'پلیس': 'type-green', 'پلیس (فراجا)': 'type-green', 'نظامی': 'type-green',
  'سپاه': 'type-green', 'سازمانی': 'type-green', 'ارتش': 'type-blue', 'گذر موقت': '',
};

/* v1.22.0: نوع پلاک به‌صورت خودکار از روی حرف پلاک تعیین می‌شود
   «ت» → تاکسی (زرد)   «پ» → پلیس (سبز)   «الف/ا» → دولتی (قرمز) */
function plateTypeFromLetter(plateText, fallback) {
  const p = plateParts(plateText);
  const L = p ? String(p.letter || '') : '';
  if (L === 'ت') return 'تاکسی';
  if (L === 'پ') return 'پلیس (فراجا)';
  if (L === 'الف' || L === 'ا') return 'دولتی';
  return fallback || '';
}

function plateWidgetHtml(plateText, opts = {}) {
  const p = plateParts(plateText);
  const ptype = plateTypeFromLetter(plateText, opts.type);
  const cls = ['plate-widget', opts.size || '', PLATE_TYPE_CLASS[ptype] || '', opts.plain ? 'plain' : ''].filter(Boolean).join(' ');
  if (!p) return `<div class="${cls}"><div class="digits">${esc(plateText || '—')}</div></div>`;
  const d = (x) => fa(x);
  const taxi = ptype === 'تاکسی' ? '<span class="pw-taxi">TAXI</span>' : '';
  return `<div class="${cls}" title="${esc(plateText)}" dir="ltr">${taxi}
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

/* ───────────────────────────── وب‌کم: کمکی‌های مشترک ───────────────────────────── */
function camRequirement() {
  // getUserMedia only exists in a secure context (https, or http on localhost/127.0.0.1)
  const host = location.hostname;
  const local = ['localhost', '127.0.0.1', '::1', '[::1]'].includes(host) || location.protocol === 'https:';
  return { ok: local, host, secure: window.isSecureContext !== false };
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

/* ───────────────────────────── بازکردن وب‌کم (مشترک داشبورد و حالت ساده) ───────────────────────────── */
/* باز کردن وب‌کم با زنجیرهٔ جایگزین: اگر محدودیت سخت‌گیرانه رد شد، ساده‌تر امتحان می‌کنیم
   تا کاربر هیچ‌وقت با «وب‌کم باز نشد» تنها نماند. */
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
    catch (e) { lastErr = e;
      // این دو خطا با ساده‌تر کردن محدودیت درست نمی‌شوند: اجازه یا نبودِ دستگاه
      if (['NotAllowedError', 'PermissionDeniedError', 'SecurityError', 'NotFoundError', 'DevicesNotFoundError'].includes(e && e.name)) throw e;
    }
  }
  throw lastErr || new Error('وب‌کم باز نشد');
}

/* ───────────────────────────── ارسال فریم برای تشخیص (وب‌کم هر دو صفحه) ───────────────────────────── */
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

/* ───────────────────────────── نمایش بزرگ عکس رخداد ─────────────────────────────
   نسخهٔ سبک مشترک: روی هر دو صفحه کار می‌کند (قبلاً فقط مودال داشبورد). */
function showFrame(src) {
  if (!src) return;
  closeFrameLightbox();
  const box = document.createElement('div');
  box.id = 'frameLightbox';
  box.className = 'frame-lightbox';
  box.innerHTML = `<img src="${esc(src)}" alt="">`;
  box.addEventListener('click', closeFrameLightbox);
  document.addEventListener('keydown', _frameLightboxKey);
  document.body.appendChild(box);
}
function _frameLightboxKey(e) { if (e.key === 'Escape') closeFrameLightbox(); }
function closeFrameLightbox() {
  const b = document.getElementById('frameLightbox');
  if (b) b.remove();
  document.removeEventListener('keydown', _frameLightboxKey);
}

/* ───────────────── v1.22.0: کادر هوشمند دور پلاک روی تصویر زنده ─────────────────
   قرمز = پلاک دیده شد ولی هنوز کامل خوانده/تأیید نشده، سبز = پلاک خوانده شد.
   مختصات جعبه‌ها از سرور در مقیاس تصویر پردازش‌شده برمی‌گردد و اینجا با
   object-fit: contain روی همان تصویر نمایش‌داده‌شده منطبق می‌شود. */
function plateBoxesDraw(canvas, media, out) {
  if (!canvas || !media) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const cr = canvas.getBoundingClientRect();
  const cw = Math.max(1, Math.round(cr.width)), ch = Math.max(1, Math.round(cr.height));
  if (canvas.width !== cw || canvas.height !== ch) { canvas.width = cw; canvas.height = ch; }
  ctx.clearRect(0, 0, cw, ch);
  const dets = (out && out.detections) || [];
  if (!dets.length) return;
  const mw = media.videoWidth || media.naturalWidth || 0;
  const mh = media.videoHeight || media.naturalHeight || 0;
  const isz = (out && out.image_size) || [];
  const iw = Number(isz[0]) || mw, ih = Number(isz[1]) || mh;
  if (!mw || !mh || !iw || !ih) return;
  const scale = Math.min(cw / mw, ch / mh);
  const dw = mw * scale, dh = mh * scale;
  const ox = (cw - dw) / 2, oy = (ch - dh) / 2;
  for (const d of dets) {
    const b = d.box;
    if (!b || b.length < 4) continue;
    const x = ox + (b[0] / iw) * dw, y = oy + (b[1] / ih) * dh;
    const w = ((b[2] - b[0]) / iw) * dw, h = ((b[3] - b[1]) / ih) * dh;
    const ok = !!d.confirmed;
    ctx.lineWidth = Math.max(2, Math.round(cw / 220));
    ctx.strokeStyle = ok ? '#22c55e' : '#ef4444';
    ctx.shadowColor = 'rgba(0, 0, 0, .55)';
    ctx.shadowBlur = 4;
    ctx.strokeRect(x, y, w, h);
    ctx.shadowBlur = 0;
    if (d.plate) {
      const label = String(d.plate);
      ctx.font = `600 ${Math.max(11, Math.round(cw / 46))}px Vazirmatn, "Segoe UI", sans-serif`;
      const tw = ctx.measureText(label).width + 10;
      const ty = Math.max(0, y - 22);
      ctx.fillStyle = ok ? 'rgba(21, 128, 61, .92)' : 'rgba(185, 28, 28, .92)';
      ctx.fillRect(x, ty, tw, 21);
      ctx.fillStyle = '#fff';
      ctx.textBaseline = 'middle';
      ctx.fillText(label, x + 5, ty + 11);
    }
  }
}
