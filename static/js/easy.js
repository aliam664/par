/* ═══════════════════════════════════════════════════════════════════════════
   پارکینگ هوشمند — easy.js (حالت سادهٔ مستقل، صفحهٔ /easy.html)
   منطق تشخیص، رأی‌گیری، hold و ثبت از نسخهٔ تک‌فایلی آمده؛ ابزارهای مشترک
   در core.js. این‌جا فقط نمایش و کنترل دوربینِ نگهبان گیت است.
   ═══════════════════════════════════════════════════════════════════════════ */
'use strict';

/* ═══════════════════════════════════════════════════════════════════════════
   حالت ساده (v1.9.0) — یک صفحهٔ مستقل و مینیمال
   سه چیز: دوربین · نتیجه و ثبت پلاک · سابقهٔ پلاک‌ها. هیچ چیز اضافه‌ای نیست.
   منطق: همان مسیر رأی‌گیری و تصمیم سرور استفاده می‌شود؛ این‌جا فقط نمایش و
   یک دکمهٔ «تأیید و ثبت» که با یک درخواست، ساکن + خودرو + مجوز + تردد را می‌سازد.
   ═══════════════════════════════════════════════════════════════════════════ */
const ez = {
  active: false,          // آیا وب‌کم ساده روشن است
  camId: null,            // دوربین IP انتخاب‌شده (یا null = وب‌کم همین دستگاه)
  busy: false,
  timer: null,
  backoff: { ms: 400, min: 400, max: 1400, errs: 0 },
  session: 'ez-' + Math.random().toString(36).slice(2, 9),
  lastOut: null,
  lastEventId: 0,         // برای دوربین IP: آخرین رویدادی که نشان داده شد
  // v1.9.2 — «چند ثانیه صبر»: بعد از تصمیم، نتیجه به‌اندازهٔ hold_seconds روی صفحه
  // می‌ماند تا کاربر نام، عکس و دقت را ببیند. در این مدت فریم‌ها خوانده و رأی‌گیری
  // می‌شوند ولی نتیجهٔ تازه‌ای ثبت/نمایش داده نمی‌شود.
  hold: null,             // {until, key, timer, raf}
  holdCfg: { seconds: 6, skipNewPlate: true, showOwnerPhoto: true, showCarPhoto: true,
             showConfidence: true, showPlateCard: true },
  lastPhotoKey: '',
  lastEvent: null,        // v1.20.0: آخرین رکورد واقعی از /api/events
  lastPlateText: '',
  clearedEventId: 0,      // پاک‌سازی نمایش: فقط رکوردهای قدیمی‌تر از این شناسه پنهان می‌شوند
};

/* ————————————————————— v1.9.2: خواندن تنظیمات «صبر» از سرور ————————————————————— */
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
    if (ez.holdCfg.showPlateCard === false) $('#ezPlateWrap')?.classList.add('hidden');
    const sn = $('#ezSiteName'); if (sn) sn.textContent = s.site_name || tr('حالت ساده');
  } catch { /* بی‌صدا: مقادیر پیش‌فرض می‌مانند */ }
}

function ezShow() {
  // فقط وقتی body.simple باشد دیده می‌شود؛ CSS کار نمایش را انجام می‌دهد
  if (state.simple) refreshEasy();
}

/* ————————————————————— انتخاب دوربین ————————————————————— */
async function ezLoadCams() {
  const sel = $('#ezCamSel');
  const sel2 = $('#ezCamSel2');
  if (!sel) return;
  const stored = (k) => { try { return localStorage.getItem(k) || ''; } catch { return ''; } };
  const cur = sel.value || stored(LS_EZCAM_A) || (ez.camId ? 'cam:' + ez.camId : 'webcam');
  const cur2 = (sel2 && sel2.value) || stored(LS_EZCAM_B) || (ez2.camId ? 'cam:' + ez2.camId : '');
  const paint = (devs, cams) => {
    const webOpts = devs.length
      ? devs.map((d, i) => `<option value="dev:${esc(d.deviceId)}">${esc(tr('وب‌کم'))} ${ezNum(i + 1)}${d.label ? ' — ' + esc(d.label.replace(/\s*\(.*?\)\s*$/, '')) : ''}</option>`).join('')
      : `<option value="webcam">${esc(tr('وب‌کم این دستگاه'))}</option>`;
    const camOpts = (cams || []).map((c) => `<option value="cam:${c.id}">${esc(c.name)}</option>`).join('');
    sel.innerHTML = webOpts + camOpts;
    if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
    else if (sel.options.length) sel.value = sel.options[0].value;
    if (sel2) {
      sel2.innerHTML = `<option value="none">${esc(tr('— دوربین دوم خاموش —'))}</option>` + webOpts + camOpts;
      if ([...sel2.options].some((o) => o.value === cur2)) sel2.value = cur2;
      else {
        const first = [...sel2.options].find((o) => o.value !== 'none');
        sel2.value = first ? first.value : 'none';
      }
    }
  };
  // 1) دوربین‌های IP را بی‌درنگ پر کن (تا منو هیچ‌وقت خالی نماند)
  let cams = [];
  try { cams = await api('/api/cameras'); state.cams = cams; } catch { /* بی‌صدا */ }
  paint([], cams);
  // 2) وب‌کم‌های این دستگاه: ممکن است مرورگر تا اجازهٔ دوربین معطل بماند، پس
  //    با سقف زمانی کوتاه صبر می‌کنیم و منو را دوباره با فهرست واقعی می‌سازیم
  let devs = [];
  try {
    if (navigator.mediaDevices?.enumerateDevices) {
      const all = await Promise.race([
        navigator.mediaDevices.enumerateDevices(),
        new Promise((res) => setTimeout(() => res([]), 2500)),
      ]);
      devs = (all || []).filter((d) => d.kind === 'videoinput');
    }
  } catch { /* بدون فهرست دستگاه هم ادامه می‌دهیم */ }
  if (devs.length) paint(devs, cams);
  ezSyncDual();
}
async function ezStart() {
  const val = $('#ezCamSel')?.value || 'webcam';
  ezHideProblem();
  ezHoldClear(); ez._rsig = ''; ez._soundKey = '';   // v1.10.1: slate clean on every (re)start
  $('#ezStart').disabled = true;
  if (val.startsWith('cam:')) {
    const id = Number(val.slice(4));
    ez.camId = id;
    try {
      await api(`/api/cameras/${id}/start`, { method: 'POST' });
      ez.active = true;
      ezSetLive(tr('در حال اتصال…'), true);
      $('#ezStop').disabled = false;
      ezShowCamImage(true);
      ez.lastEventId = await ezLatestEventId();
      ezResetVotes('cam-' + id);
      ezSchedule();
    } catch (e) {
      ez.active = false;
      ezProblem(tr('دوربین وصل نشد'), humanErr(e));
      $('#ezStart').disabled = false;
      logError('دوربین', 'روشن کردن دوربین ممکن نشد', (e && e.message) || String(e), 'cam_connect');
    }
    return;
  }
  // ---- وب‌کم همین دستگاه ----
  ez.camId = null;
  const req = camRequirement();
  if (!req.ok || !navigator.mediaDevices?.getUserMedia) {
    ezProblem(tr('وب‌کم روی این آدرس کار نمی‌کند'),
      trFill('برنامه را از http://localhost:8000 یا https باز کنید (نه از {host}). مرورگرها روی آدرس IP اجازهٔ دوربین نمی‌دهند.', { host: req.host }));
    $('#ezStart').disabled = false;
    return;
  }
  // اگر کاربر یک وب‌کم مشخص (از میان چند وب‌کم) انتخاب کرده باشد
  const wantDev = val.startsWith('dev:') ? val.slice(4) : '';
  ez._wantDev = wantDev;
  ezSetLive(tr('در حال باز کردن دوربین…'), true);
  const slow = setTimeout(() => {
    // مرورگر منتظر اجازهٔ کاربر است — به او بگوییم کجا را نگاه کند
    ezProblem(tr('مرورگر منتظر اجازهٔ دوربین است'),
      tr('بالای صفحه (نوار آدرس) روی آیکون دوربین یا 🔒 بزنید و «اجازه دادن» را انتخاب کنید. اگر پنجره‌ای باز نشد، یک بار F5 بزنید.'));
  }, 4000);
  try {
    const stream = await ezOpenUserCamera(wantDev);
    clearTimeout(slow);
    ezHideProblem();
    const video = $('#ezVideo');
    video.srcObject = stream;
    video.srcObject.__ezOwned = true;
    video.classList.remove('hidden');
    video.muted = true;
    video.setAttribute('playsinline', '');
    $('#ezVideoPh')?.classList.add('hidden');
    try { await video.play(); } catch { /* autoplay may settle */ }
    const track = stream.getVideoTracks()[0];
    ez.active = true;
    ezSetLive(tr('زنده'), true);
    $('#ezStop').disabled = false;
    ez.backoff.ms = ez.backoff.min; ez.backoff.errs = 0;
    ezResetVotes(state.session);
    ezSchedule();
    const lbl = (track?.label || '').replace(/\s*\(.*?\)\s*$/, '');
    toast(lbl ? `${tr('وب‌کم فعال شد')} (${lbl})` : tr('وب‌کم فعال شد — خودرو را مقابل آن نگه دارید'), 'ok');
    ezLoadCams();            // برچسب دستگاه‌ها بعد از اجازه مشخص می‌شود
  } catch (e) {
    clearTimeout(slow);
    const [title, help] = camErrText(e);
    ezProblem(tr(title), tr(help));
    ezSetLive(tr('خاموش'), false);
    $('#ezStart').disabled = false;
    logError('دوربین', title, (e && (e.name || e.message)) || String(e), 'webcam', help);
  }
}

/* برای دوربین IP: تصویر زنده از فریم ورکر (هر ~۷۰۰ms تازه می‌شود) */
/* تصویر زندهٔ دوربین IP در حالت ساده: استریم MJPEG؛ اگر استریم قطع شد خودکار
   به عکس تکی برمی‌گردد تا تصویر هیچ‌وقت یخ نزند. S شیء ez یا ez2 است. */
function ezCamImgLive(img, camId, S) {
  if (!img || !camId) return;
  clearInterval(S._camImg);
  img.dataset.fb = '';
  if (!img.src || !img.src.endsWith('/stream')) img.src = `/api/cameras/${camId}/stream`;
  img.onerror = () => {
    if (img.dataset.fb === '1' || !img.isConnected) return;
    img.dataset.fb = '1';
    const snap = () => { if (img.isConnected) img.src = `/api/cameras/${camId}/frame?t=${Date.now()}`; };
    snap();
    S._camImg = setInterval(snap, 700);
  };
}

/* v1.22.0: بوم کادرهای هوشمند روی تصویر زندهٔ وب‌کم (برای دوربین IP سرور خودش کادر می‌کشد) */
function ezBoxesShow(slot, out, S) {
  const box = $(slot === 'B' ? '#ezVideoBox2' : '#ezVideoBox');
  if (!box) return;
  let cv = box.querySelector('.ez-boxes');
  const clear = () => { if (cv) cv.getContext('2d').clearRect(0, 0, cv.width, cv.height); };
  if (S && S.camId) { clear(); return; }
  const media = $(slot === 'B' ? '#ezVideo2' : '#ezVideo');
  if (!media || media.classList.contains('hidden')) { clear(); return; }
  if (!cv) { cv = document.createElement('canvas'); cv.className = 'ez-boxes'; box.appendChild(cv); }
  plateBoxesDraw(cv, media, out || {});
}

function ezShowCamImage(on) {
  if (!ez.camId) return;
  const box = $('#ezVideoBox');
  if (!box) return;
  let img = $('#ezCamImg');
  if (on) {
    if (!img) {
      img = document.createElement('img');
      img.id = 'ezCamImg'; img.alt = '';
      box.appendChild(img);
    }
    img.classList.remove('hidden');
    $('#ezVideoPh')?.classList.add('hidden');
    ezCamImgLive(img, ez.camId, ez);
    api('/api/cameras').then((cams) => {
      const c = (cams || []).find((x) => Number(x.id) === Number(ez.camId));
      if (c) {
        ezSetCamTitle('#ezCamTitle', c.name || tr('دوربین اول'));
        const st = (c.status || {}).state;
        ezSetRes('#ezResA', (c.status || {}).resolution);
        ezSetLive(st === 'live' ? tr('زنده') : st === 'error' ? tr('وصل نشد') : tr('در حال اتصال…'), st === 'live');
        if (st === 'error') ezProblem(tr('دوربین وصل نشد'), tr('آدرس دوربین و شبکه را بررسی کنید (از «حالت کامل» ← بخش دوربین‌ها).'));
      }
    }).catch(() => {});
  } else {
    clearInterval(ez._camImg);
    if (img) { img.classList.add('hidden'); img.removeAttribute('src'); img.dataset.fb = ''; }
  }
}

async function ezLatestEventId() {
  try {
    const rows = await api('/api/events?limit=1');
    return rows.length ? Number(rows[0].id) : 0;
  } catch { return 0; }
}

/* دوربین IP: تصمیم‌ها را ورکر می‌سازد؛ ما فقط آخرین رویداد تازه را نشان می‌دهیم */
async function ezPollIpCamera() {
  if (!ez.active || !ez.camId) return;
  try {
    // v1.15.2 (ادغام از ۱.۱۵.۱ آن‌ها): فقط رخدادهای تازه‌تر — سرور فیلتر می‌کند،
    // و شرط کلاینت هم هست تا رخداد دیده‌شده دوباره رندر نشود.
    const after = Number(ez.lastEventId || 0);
    const rows = await api(after ? `/api/events?limit=20&after_id=${after}` : '/api/events?limit=20');
    if (!ez.active || !ez.camId) return;
    const mine = (rows || []).filter((e) => Number(e.camera_id) === Number(ez.camId) && Number(e.id) > after);
    if (!mine.length) return;
    const top = mine[0];
    ez.lastEventId = Number(top.id);
    let owner = null;
    if (top.status === 1) {
      try {
        const vs = await api('/api/vehicles');
        if (!ez.active) return;
        const v = vs.find((x) => x.plate_key === top.plate_key);
        if (v && v.resident_name) owner = { full_name: v.resident_name, unit: v.unit || '', photo: v.resident_photo || '' };
      } catch { /* */ }
    }
    ezRender({
      decision: {
        status: top.status, status_text: top.status_text, allowed: top.status === 1,
        reason: top.reason || '', direction: top.direction, key: top.plate_key,
        plate: top.plate_display || top.plate_key, duplicate: false,
        duration_minutes: top.duration_minutes, resident: owner,
      },
      plate: top.plate_display || top.plate_key,
      canonical: top.plate_key,
      read: { status: 'confirmed', reason: top.reason || '' },
    });
    loadEasyHistory();
  } catch { /* بی‌صدا */ }
}

async function ezStop(silent = false) {
  ez.active = false;
  clearTimeout(ez.timer); ez.timer = null; ez.busy = false;
  ezHoldClear(); ez._rsig = ''; ez._soundKey = ''; ez._grabbedOnce = false; ez._nulls = 0;
  ez.lastOut = null; ez._psig = ''; ez._vsig = '';   // v1.15.0 (B1): هیچ ردّی از تصمیم قبلی نماند
  const val = $('#ezCamSel')?.value || 'webcam';
  if (ez.camId) {
    try { await api(`/api/cameras/${ez.camId}/stop`, { method: 'POST' }); } catch { /* */ }
  }
  clearInterval(ez._camImg);
  ezBoxesShow('A', null, {});
  ezShowCamImage(false);
  const eV = $('#ezVideo');
  if (eV) { if (eV.srcObject) { try { eV.srcObject.getTracks().forEach((t) => t.stop()); } catch { /* */ } } eV.srcObject = null; eV.classList.add('hidden'); }
  $('#ezVideoPh')?.classList.remove('hidden');
  $('#ezVideoPh')?.classList.remove('hidden');
  ezSetLive(tr('خاموش'), false);
  ezVerdict('idle', '◌', tr('در انتظار خودرو'), tr('خودرو را مقابل دوربین نگه دارید'));
  $('#ezPlateWrap')?.classList.add('hidden');
  $('#ezOwnerBox')?.classList.add('hidden');
  window.EZD3?.resetSlot('A');
  window.EZD4?.resetSlot('A');
  if ($('#ezStart')) $('#ezStart').disabled = false;
  if ($('#ezStop')) $('#ezStop').disabled = true;
  if (!silent) toast(tr('دوربین خاموش شد'));
}

function ezSetLive(txt, on) {
  const el = $('#ezLiveTxt'); if (el) el.textContent = txt;
  $('#ezLive')?.classList.toggle('on', !!on);
}

function ezProblem(title, help) {
  const box = $('#ezCamProblem');
  if (!box) return;
  box.innerHTML = `<b>${esc(title)}</b><br>${esc(help || '')}`;
  box.classList.remove('hidden');
}
function ezHideProblem() { $('#ezCamProblem')?.classList.add('hidden'); }

/* ————————————————————— حلقهٔ گرفتن فریم ————————————————————— */
function ezGrab() {
  // اگر دوربین IP زنده در حالت کامل گرفته می‌شود، تصویر همان دوربین است
  if (ez.camId) return null;
  if (document.hidden) return null;            // تب پشت‌زمینه است → بی‌خودی CPU نسوزان
  const video = $('#ezVideo');
  if (!video || !video.videoWidth) return null;
  // کوچک‌سازی به حداکثر ۹۶۰ پیکسل عرض: موتور تشخیص روی ۳۲۰ کار می‌کند، پس
  // تصویر بزرگ‌تر هیچ سودی ندارد و فقط مرورگر را کند می‌کند (v1.9.1).
  const MAXW = 960;
  const scale = Math.min(1, MAXW / video.videoWidth);
  const w = Math.round(video.videoWidth * scale);
  const h = Math.round(video.videoHeight * scale);
  if (!ez._canvas) ez._canvas = document.createElement('canvas');
  const c = ez._canvas;
  if (c.width !== w) { c.width = w; c.height = h; }
  c.getContext('2d').drawImage(video, 0, 0, w, h);
  return c.toDataURL('image/jpeg', 0.85);
}

function ezSchedule() {
  clearTimeout(ez.timer);
  ez.timer = null;
  if (!ez.active || !state.simple) return;
  if (document.hidden) { ez.timer = setTimeout(ezSchedule, 1500); return; }
  ez.timer = setTimeout(async () => { await ezTick(); ezSchedule(); }, ez.backoff.ms);
}

/* ————————————————————— v1.10.1: بازیابی خودکار حلقه و وب‌کم ————————————————————— */
/* پاک‌کردن بافر رأی‌گیری سرور برای یک session (شروع تازه هنگام روشن‌شدن دوربین) */
function ezResetVotes(session) {
  try {
    const fd = new FormData(); fd.append('session', session);
    fetch('/api/stream/reset', { method: 'POST', body: fd }).catch(() => {});
  } catch { /* بی‌صدا */ }
}

/* اگر ترک وب‌کم بمیرد (خواب/قطع USB)، گرفتن فریم برای همیشه null می‌شود و
   تشخیص تا ری‌استارت دستی گیر می‌کرد؛ اینجا استریم را خودمان دوباره باز می‌کنیم. */
async function ezReopenWebcam(slot) {
  const isB = slot === 'B';
  const S = isB ? ez2 : ez;
  const vid = $(isB ? '#ezVideo2' : '#ezVideo');
  if (!vid || !S.active) return;
  try {
    if (vid.srcObject) { try { vid.srcObject.getTracks().forEach((t) => t.stop()); } catch { /* */ } vid.srcObject = null; }
    const stream = await ezOpenUserCamera(S._wantDev || '');
    vid.srcObject = stream;
    vid.srcObject.__ezOwned = true;
    vid.classList.remove('hidden');
    vid.muted = true;
    vid.setAttribute('playsinline', '');
    try { await vid.play(); } catch { /* autoplay may settle */ }
    if (isB) ez2SetLive(tr('زنده'), true); else ezSetLive(tr('زنده'), true);
  } catch (e) {
    try { logError(isB ? 'دوربین دوم' : 'دوربین', 'باز کردن مجدد وب‌کم ممکن نشد', (e && (e.name || e.message)) || String(e), 'webcam_reopen'); } catch { /* */ }
  }
}

async function ezTick() {
  if (!ez.active || ez.busy || !state.simple) return;
  ez.busy = true;
  const t0 = performance.now();
  try {
    if (ez.camId) {
      // دوربین IP: ورکر خودش تشخیص می‌دهد؛ ما فقط نتیجهٔ تازه را نشان می‌دهیم
      ez.backoff.errs = 0;
      await ezPollIpCamera();
      return;
    }
    const b64 = ezGrab();
    if (!b64) {
      // v1.10.1 — چند فریم خالی پشت سر هم یعنی ترک وب‌کم مرده است؛ خودکار
      // دوباره بازش کن به‌جای این‌که تشخیص تا ری‌استارت دستی گیر کند
      if (ez._grabbedOnce && (ez._nulls = (ez._nulls || 0) + 1) >= 4) { ez._nulls = 0; await ezReopenWebcam('A'); }
      ez.busy = false; return;
    }
    ez._grabbedOnce = true; ez._nulls = 0;
    // در حالت ساده همیشه وب‌کمِ همین دستگاه است؛ نامش را صریح می‌فرستیم تا اگر
    // منوی حالت کامل روی یک دوربین IP مانده بود، رخداد به نام اشتباه ثبت نشود.
    const out = await sendFrame(b64, { mode: 'live', camera: 'وب‌کم این دستگاه', timeoutMs: 12000 });
    ez.backoff.errs = 0;
    ezBoxesShow('A', out, ez);
    ezRender(out);
  } catch (e) {
    ez.backoff.errs += 1;
    if (ez.backoff.errs === 4) ezProblem(tr('ارتباط با سامانه قطع است'), tr('برنامه را باز نگه دارید و صفحه را تازه کنید (F5).'));
  } finally {
    ez.busy = false;
  }
  const took = performance.now() - t0;
  // v1.2.0 — ددلاین مثل حلقهٔ اصلی: فاصله = دورهٔ هدف منهای زمان پردازش (نه جمع آن‌ها)
  const period = Math.min(ez.backoff.max, Math.max(ez.backoff.min, took * 1.1));
  ez.backoff.ms = Math.max(0, period - took);
}

/* ————————————————————— نمایش نتیجه ————————————————————— */
/* ————————————————————— دوربین دوم (v1.10.0) —————————————————————
   حالت ساده حالا با دو دوربین هم‌زمان کار می‌کند: کاشی دوم کنار اولی، هر کدام
   حلقهٔ خودش را دارد (وب‌کم دوم با session جدا برای رأی‌گیری مستقل، یا دوربین
   IP با پولِ رویدادهای خودش)؛ نتیجه مثل قبل در کارت نتیجهٔ مشترک نشان داده
   می‌شود و روی هر کاشی آخرین پلاک خودش هم نوشته می‌شود. */
const ez2 = {
  active: false,
  camId: null,            // دوربین IP انتخاب‌شده برای کاشی دوم (null = وب‌کم)
  busy: false,
  timer: null,
  backoff: { ms: 400, min: 400, max: 1400, errs: 0 },
  session: 'ez2-' + Math.random().toString(36).slice(2, 9),
  lastEventId: 0,
};

function ezSyncDual(on) {
  const wrap = $('#ezCams'); if (!wrap) return;
  const sel2 = $('#ezCamSel2');
  const want = on !== undefined ? !!on
    : (sel2 ? (sel2.value ? sel2.value !== 'none' : true) : true);
  wrap.classList.toggle('dual', want);
  $('#ezTileB')?.classList.toggle('hidden', !want);
  $('#ezCtlB')?.classList.toggle('hidden', !want);   // v1.15.0: ردیف کنترل دوربین دوم
  $('#ezAddCam2')?.classList.toggle('hidden', want);
}

function ezTileLast(slot, out) {
  const el = $(slot === 'B' ? '#ezLastB' : '#ezLastA');
  if (!el || !out) return;
  const d = out.decision || null;
  let txt = '', cls = 'idle';
  if (d) {
    txt = d.plate || out.plate || d.key || '';
    cls = d.status === 1 ? 'ok' : d.status === 0 ? 'bad' : 'warn';
  } else if (out.plate || out.canonical) {
    txt = out.plate || out.canonical;
  }
  if (!txt) { el.classList.add('hidden'); return; }
  el.textContent = txt;
  el.className = 'ez-tile-last ' + cls;
}

function ez2SetLive(txt, on) {
  const el = $('#ezLiveTxt2'); if (el) el.textContent = txt;
  $('#ezLive2')?.classList.toggle('on', !!on);
}

function ez2Problem(title, help) {
  const box = $('#ezCamProblem2'); if (!box) return;
  box.innerHTML = `<b>${esc(title)}</b><br>${esc(help || '')}`;
  box.classList.remove('hidden');
}
function ez2HideProblem() { $('#ezCamProblem2')?.classList.add('hidden'); }

async function ez2LatestEventIdFor(camId) {
  try {
    const rows = await api('/api/events?limit=10');
    const row = (rows || []).find((e) => Number(e.camera_id) === Number(camId));
    return row ? Number(row.id) : 0;
  } catch { return 0; }
}

async function ez2Start() {
  const val = $('#ezCamSel2')?.value || 'none';
  ez2HideProblem();
  ezHoldClear(); ez._rsig = ''; ez._soundKey = '';   // v1.10.1: slate clean on every (re)start
  if (!val || val === 'none') {
    ez2Problem(tr('دوربین دوم انتخاب نشده'), tr('از منوی بالای کاشی دوم یک دوربین انتخاب کنید.'));
    return;
  }
  ezSyncDual(true);
  $('#ezStart2').disabled = true;
  if (val.startsWith('cam:')) {
    const id = Number(val.slice(4));
    ez2.camId = id;
    try {
      await api(`/api/cameras/${id}/start`, { method: 'POST' });
      ez2.active = true;
      ez2SetLive('در حال اتصال…', true);
      $('#ezStop2').disabled = false;
      ez2ShowCamImage(true);
      ez2.lastEventId = await ez2LatestEventIdFor(id);
      ezResetVotes('cam-' + id);
      ez2Schedule();
    } catch (e) {
      ez2.active = false;
      ez2Problem(tr('دوربین دوم وصل نشد'), humanErr(e));
      $('#ezStart2').disabled = false;
      logError('دوربین دوم', 'روشن کردن دوربین دوم ممکن نشد', (e && e.message) || String(e), 'cam2_connect');
    }
    return;
  }
  // ---- وب‌کم دوم همین دستگاه ----
  ez2.camId = null;
  const req = camRequirement();
  if (!req.ok || !navigator.mediaDevices?.getUserMedia) {
    ez2Problem(tr('وب‌کم دوم روی این آدرس کار نمی‌کند'),
      trFill('برنامه را از http://localhost:8000 یا https باز کنید (نه از {host}).', { host: req.host }));
    $('#ezStart2').disabled = false;
    return;
  }
  const wantDev = val.startsWith('dev:') ? val.slice(4) : '';
  ez2._wantDev = wantDev;
  ez2SetLive('در حال باز کردن دوربین…', true);
  try {
    const stream = await ezOpenUserCamera(wantDev);
    ez2HideProblem();
    const video = $('#ezVideo2');
    video.srcObject = stream;
    video.srcObject.__ezOwned = true;
    video.classList.remove('hidden');
    video.muted = true;
    video.setAttribute('playsinline', '');
    $('#ezVideoPh2')?.classList.add('hidden');
    try { await video.play(); } catch { /* autoplay may settle */ }
    ez2.active = true;
    ez2SetLive(tr('زنده'), true);
    $('#ezStop2').disabled = false;
    ez2.backoff.ms = ez2.backoff.min; ez2.backoff.errs = 0;
    ezResetVotes(ez2.session);
    ez2Schedule();
    toast(tr('دوربین دوم فعال شد'), 'ok');
  } catch (e) {
    const [title, help] = camErrText(e);
    ez2Problem(tr(title), tr(help));
    ez2SetLive(tr('خاموش'), false);
    $('#ezStart2').disabled = false;
    logError('دوربین دوم', title, (e && (e.name || e.message)) || String(e), 'webcam2', help);
  }
}

/* تصویر زندهٔ دوربین IP دوم (کاشی B) — مثل کاشی اول، از فریم ورکر سرور */
function ez2ShowCamImage(on) {
  if (!ez2.camId) return;
  const box = $('#ezVideoBox2'); if (!box) return;
  let img = $('#ezCamImg2');
  if (on) {
    if (!img) {
      img = document.createElement('img');
      img.id = 'ezCamImg2'; img.alt = '';
      box.appendChild(img);
    }
    img.classList.remove('hidden');
    $('#ezVideoPh2')?.classList.add('hidden');
    ezCamImgLive(img, ez2.camId, ez2);
    api('/api/cameras').then((cams) => {
      const c = (cams || []).find((x) => Number(x.id) === Number(ez2.camId));
      if (c) {
        ezSetCamTitle('#ezCamTitle2', c.name || tr('دوربین دوم'));
        const st = (c.status || {}).state;
        ezSetRes('#ezResB', (c.status || {}).resolution);
        ez2SetLive(st === 'live' ? tr('زنده') : st === 'error' ? tr('وصل نشد') : tr('در حال اتصال…'), st === 'live');
        if (st === 'error') ez2Problem(tr('دوربین دوم وصل نشد'), tr('آدرس دوربین و شبکه را بررسی کنید (از «حالت کامل» ← بخش دوربین‌ها).'));
      }
    }).catch(() => {});
  } else {
    clearInterval(ez2._camImg);
    if (img) { img.classList.add('hidden'); img.removeAttribute('src'); img.dataset.fb = ''; }
  }
}

/* دوربین IP دوم: فقط رویدادهای همین دوربین به کارت نتیجه می‌رسد */
async function ez2PollIpCamera() {
  if (!ez2.active || !ez2.camId) return;
  try {
    const after = Number(ez2.lastEventId || 0);
    const rows = await api(after ? `/api/events?limit=20&after_id=${after}` : '/api/events?limit=20');
    if (!ez2.active || !ez2.camId) return;
    const mine = (rows || []).filter((e) => Number(e.camera_id) === Number(ez2.camId) && Number(e.id) > after);
    if (!mine.length) return;
    const top = mine[0];
    ez2.lastEventId = Number(top.id);
    let owner = null;
    if (top.status === 1) {
      try {
        const vs = await api('/api/vehicles');
        if (!ez2.active) return;
        const v = vs.find((x) => x.plate_key === top.plate_key);
        if (v && v.resident_name) owner = { full_name: v.resident_name, unit: v.unit || '', photo: v.resident_photo || '' };
      } catch { /* */ }
    }
    ezRender({
      decision: {
        status: top.status, status_text: top.status_text, allowed: top.status === 1,
        reason: top.reason || '', direction: top.direction, key: top.plate_key,
        plate: top.plate_display || top.plate_key, duplicate: false,
        duration_minutes: top.duration_minutes, resident: owner,
      },
      plate: top.plate_display || top.plate_key,
      canonical: top.plate_key,
      read: { status: 'confirmed', reason: top.reason || '' },
    }, 'B');
    loadEasyHistory();
  } catch { /* بی‌صدا */ }
}

async function ez2Stop(silent = false) {
  ez2.active = false;
  clearTimeout(ez2.timer); ez2.timer = null; ez2.busy = false;
  ezHoldClear(); ez._rsig = ''; ez._soundKey = ''; ez2._grabbedOnce = false; ez2._nulls = 0;
  if (ez2.camId) {
    try { await api(`/api/cameras/${ez2.camId}/stop`, { method: 'POST' }); } catch { /* */ }
  }
  clearInterval(ez2._camImg);
  ez2ShowCamImage(false);
  const eV = $('#ezVideo2');
  if (eV) { if (eV.srcObject) { try { eV.srcObject.getTracks().forEach((t) => t.stop()); } catch { /* */ } } eV.srcObject = null; eV.classList.add('hidden'); }
  $('#ezVideoPh2')?.classList.remove('hidden');
  ez2SetLive(tr('خاموش'), false);
  if ($('#ezStart2')) $('#ezStart2').disabled = false;
  if ($('#ezStop2')) $('#ezStop2').disabled = true;
  window.EZD3?.resetSlot('B');
  window.EZD4?.resetSlot('B');
  if (!silent) toast(tr('دوربین دوم خاموش شد'));
}

function ez2Grab() {
  if (ez2.camId) return null;
  if (document.hidden) return null;
  const video = $('#ezVideo2');
  if (!video || !video.videoWidth) return null;
  const MAXW = 960;
  const scale = Math.min(1, MAXW / video.videoWidth);
  const w = Math.round(video.videoWidth * scale);
  const h = Math.round(video.videoHeight * scale);
  if (!ez2._canvas) ez2._canvas = document.createElement('canvas');
  const c = ez2._canvas;
  if (c.width !== w) { c.width = w; c.height = h; }
  c.getContext('2d').drawImage(video, 0, 0, w, h);
  return c.toDataURL('image/jpeg', 0.85);
}

function ez2Schedule() {
  clearTimeout(ez2.timer);
  ez2.timer = null;
  if (!ez2.active || !state.simple) return;
  if (document.hidden) { ez2.timer = setTimeout(ez2Schedule, 1500); return; }
  ez2.timer = setTimeout(async () => { await ez2Tick(); ez2Schedule(); }, ez2.backoff.ms);
}

async function ez2Tick() {
  if (!ez2.active || ez2.busy || !state.simple) return;
  ez2.busy = true;
  const t0 = performance.now();
  try {
    if (ez2.camId) {
      ez2.backoff.errs = 0;
      await ez2PollIpCamera();
      return;
    }
    const b64 = ez2Grab();
    if (!b64) {
      if (ez2._grabbedOnce && (ez2._nulls = (ez2._nulls || 0) + 1) >= 4) { ez2._nulls = 0; await ezReopenWebcam('B'); }
      ez2.busy = false; return;
    }
    ez2._grabbedOnce = true; ez2._nulls = 0;
    const out = await sendFrame(b64, { mode: 'live', camera: 'وب‌کم دوم', session: ez2.session, timeoutMs: 12000 });
    ez2.backoff.errs = 0;
    ezBoxesShow('B', out, ez2);
    ezRender(out, 'B');
  } catch (e) {
    ez2.backoff.errs += 1;
    if (ez2.backoff.errs === 4) ez2Problem(tr('ارتباط با سامانه قطع است'), tr('برنامه را باز نگه دارید و صفحه را تازه کنید (F5).'));
  } finally {
    ez2.busy = false;
  }
  const took = performance.now() - t0;
  const period = Math.min(ez2.backoff.max, Math.max(ez2.backoff.min, took * 1.1));
  ez2.backoff.ms = Math.max(0, period - took);
}

/* ————————————————————— تمام‌صفحهٔ حالت ساده (v1.10.0) ————————————————————— */
function ezToggleFullscreen() {
  try {
    if (document.fullscreenElement) { document.exitFullscreen(); return; }
    const p = document.documentElement.requestFullscreen?.();
    if (p && p.catch) p.catch(() => toast(tr('تمام‌صفحه در این مرورگر ممکن نشد'), 'err'));
  } catch { /* بی‌صدا */ }
}

function ezSyncFullBtn() {
  const b = $('#ezFull'); if (!b) return;
  const lbl = b.querySelector('.ez-btn-lbl') || b;
  lbl.textContent = document.fullscreenElement ? tr('خروج از تمام‌صفحه') : tr('تمام‌صفحه');
}

function ezVerdict(cls, icon, big, sub) {
  const v = $('#ezVerdict'); if (!v) return;
  const sig = `${cls}|${icon}|${big}|${sub || ''}`;
  if (ez._vsig === sig) return;                 // هیچ تغییری نیست → دست به DOM نزن
  ez._vsig = sig;
  $('#ezGuide')?.classList.toggle('hidden', cls !== 'idle');   // راهنما فقط در بیکاری (ایدهٔ آن‌ها)
  v.className = 'ez-verdict ' + cls;
  const ic = $('#ezIcon'); if (ic) ic.textContent = icon;
  const bg = $('#ezBig'); if (bg) bg.textContent = big;
  const sb = $('#ezSub'); if (sb) sb.textContent = sub || '';   // v1.15.2: متن خالص، هرگز HTML
}

/* ————————————————————— v1.9.2: «چند ثانیه صبر» —————————————————————
   وقتی پلاک تأیید شد، تصمیم روی صفحه می‌ماند تا کاربر فرصت کند نام مالک، عکس،
   دقت تشخیص و وضعیت را ببیند. در این مدت دوربین خاموش نمی‌شود و فریم‌ها رأی‌گیری
   می‌شوند، ولی تصمیم تازه‌ای نمایش داده نمی‌شود؛ اگر پلاکِ *متفاوت* بیاید،
   انتظار کوتاه می‌شود (hold_skip_on_new_plate).                          */
function ezHoldActive() {
  return !!(ez.hold && ez.hold.until > Date.now());
}

function ezHoldClear() {
  if (ez.hold) {
    clearTimeout(ez.hold.timer);
    cancelAnimationFrame(ez.hold.raf);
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
  const box = $('#ezHold');
  if (box) box.classList.remove('hidden');
  const fill = $('#ezHoldFill');
  const txt = $('#ezHoldTxt');
  const paint = () => {
    if (!ez.hold) return;
    const left = Math.max(0, ez.hold.until - Date.now());
    const ratio = secs > 0 ? left / (secs * 1000) : 0;
    if (fill) fill.style.transform = `scaleX(${ratio})`;
    if (txt) txt.textContent = left > 0
      ? trFill('نتیجه {n} ثانیه روی صفحه می‌ماند', { n: ezNum(Math.ceil(left / 1000)) })
      : tr('آمادهٔ خودروی بعدی');
  };
  paint();
  const _loop = () => { if (!ez.hold) return; paint(); ez.hold.raf = requestAnimationFrame(_loop); };
  ez.hold.raf = requestAnimationFrame(_loop);
  ez.hold.timer = setTimeout(() => { ezHoldClear(); ezReadyForNext(); }, secs * 1000);
}

/* بعد از پایان صبر: اگر خودرو رفته، صفحه به حالت انتظار برمی‌گردد ولی اگر همان
   خودرو هنوز جلوی دوربین است، نتیجه پاک نمی‌شود (نوار زمان تمام می‌شود). */
function ezReadyForNext() {
  const txt = $('#ezHoldTxt');
  if (txt) txt.textContent = tr('آمادهٔ خودروی بعدی');
  // بعد از پایان صبر، اگر تصمیمی روی صفحه نمانده، به حالت انتظار برگرد
  if (!ez.lastOut) {
    ezVerdict('idle', '◌', tr('در انتظار خودرو'), tr('خودرو را مقابل دوربین نگه دارید'));
    $('#ezOwnerBox')?.classList.add('hidden');
  }
}

/* تصویر مالک خودرو: فقط برای پلاک مجاز و در زیر پلاک؛ نام مالک داخل کادر عکس */
function ezRenderWho(out) {
  const d = out && out.decision ? out.decision : null;
  const box = $('#ezOwnerBox');
  if (!box) return;
  // برای پلاک غیرمجاز یا ثبت‌نشده تصویر مالک نمایش داده نمی‌شود
  if (!d || d.status !== 1) { box.classList.add('hidden'); return; }
  const key = d.key || out.canonical || '';
  const r = d.resident || null;
  const ownerPhoto = out.owner_photo || (r && r.photo) || '';
  const img = $('#ezOwnerPhoto');
  const ph = $('#ezOwnerPh');
  const addBtn = $('#ezPhotoBtn');
  const nameEl = $('#ezOwnerName');
  box.classList.remove('hidden');
  if (ownerPhoto) {
    const url = /^\/photos\//.test(ownerPhoto) ? ownerPhoto : photoUrl(ownerPhoto) + '?role=staff';
    if (img && img.dataset.src !== url) { img.dataset.src = url; img.src = url; }
    img?.classList.remove('hidden');
    ph?.classList.add('hidden');
  } else {
    img?.classList.add('hidden');
    ph?.classList.remove('hidden');
  }
  // نام و واحد مالک، داخل کادر عکس و پایین آن
  if (nameEl) {
    const ownerName = (r && (r.full_name || r.name)) || out.owner_name || '';
    const ownerUnit = (r && r.unit) || '';
    nameEl.innerHTML = ownerName
      ? `${esc(ownerName)}${ownerUnit ? `<small>${esc(ownerUnit)}</small>` : ''}`
      : '';
  }
  if (addBtn) addBtn.style.display = key ? '' : 'none';
  ez.lastPhotoKey = key;
}

function ezRender(out, slot = 'A') {
  if (!out) return;
  ez.lastOut = out;
  const slotLbl = $('#ezVerdictSlot');   // v1.15.0 (B4): منبع تصمیم همیشه معلوم است
  if (slotLbl) { const t = slot === 'B' ? tr('دوربین دوم') : tr('دوربین اول'); if (slotLbl.textContent !== t) slotLbl.textContent = t; }
  ezTileLast(slot, out);   // v1.10.0: آخرین پلاک روی خودِ کاشی دوربین هم نوشته شود
  const d = out.decision;
  const read = out.read || {};

  if (!d) {
    // v1.9.2 — تا وقتی صبر تمام نشده، نتیجهٔ فعلی روی صفحه می‌ماند (پرش نمی‌کند)
    if (ezHoldActive()) return;
    window.EZD3?.renderSlot(slot, out);
    window.EZD4?.renderSlot(slot, out);
    // هنوز تصمیمی صادر نشده: یا در حال رأی‌گیری است یا پلاکی دیده نشده
    if (out.canonical || out.plate) {
      ezVerdict('idle', '◌', tr('در حال تأیید…'),
        trFill('پلاک: {p} — چند فریم دیگر لازم است', { p: out.plate || out.canonical }));
      ezShowPlate(out.plate || out.canonical, out.plate_type || (out.grammar && out.grammar.type));
    } else {
      // کدهای داخلی سرور (مثل plate_not_found) هرگز به کاربر نشان داده نمی‌شوند
      const code = (read && (read.error || read.reason)) || '';
      const faMsg = tr(FRAME_ERR_TEXT[code] || 'خودرو را مقابل دوربین نگه دارید');
      ezVerdict('idle', '◌', tr('در انتظار خودرو'), faMsg);
    }
    // v1.15.0 (B1): مالک قبلی و (اگر پلاکی نیست) پلاک قبلی کنار «در انتظار» نمی‌مانند
    $('#ezOwnerBox')?.classList.add('hidden');
    if (!(out.canonical || out.plate)) $('#ezPlateWrap')?.classList.add('hidden');
    return;
  }

  const key = d.key || out.canonical || '';
  // v1.9.2 — «چند ثانیه صبر»: اگر نتیجهٔ تازه‌ای برای پلاکی *متفاوت* آمده و صبر
  // تمام نشده، فقط وقتی اجازه داریم آن را نشان دهیم که hold_skip_on_new_plate روشن باشد
  // (یعنی خودروی بعدی آمده). در غیر این‌صورت نتیجهٔ فعلی روی صفحه می‌ماند.
  const newPlate = !!ez.holdCfg.skipNewPlate && ez.hold && ez.hold.key && key && key !== ez.hold.key;
  if (ezHoldActive() && !newPlate) {
    // همان خودرو هنوز جلوی دوربین است → دست به صفحه نزن (بدون پرش/تکرار صدا)
    return;
  }
  if (newPlate) ezHoldClear();

  // همان نتیجهٔ قبلی (خودرو هنوز جلوی دوربین است) → نه صدا، نه بازنویسی، نه صبر تازه
  const sig = `${key}|${d.status}|${d.event_id || 0}|${d.duplicate ? 1 : 0}`;
  if (sig === ez._rsig && ezHoldActive()) return;
  ez._rsig = sig;

  const plate = d.plate || out.plate || key;
  if (ez.holdCfg.showPlateCard === false) {
    $('#ezPlateWrap')?.classList.add('hidden');
  } else {
    ezShowPlate(plate, out.plate_type || (out.grammar && out.grammar.type));
  }
  ezRenderWho(out);
  window.EZD3?.renderSlot(slot, out);
  window.EZD4?.renderSlot(slot, out);
  ezHoldStart(key);
  // کلید صدا: هر رویداد تازه یک بار؛ اگر سرور شناسه نداد، پلاک+وضعیت+جهت
  ez.lastEventId = d.event_id || ez.lastEventId || 0;
  ez._soundKey = '';
  if (d.event_id) setTimeout(loadEasyHistory, 600);

  if (d.status === 1) {
    ezVerdict('allowed', '✓', tr('پلاک مجاز'), '');
    ezPlayFor(d.status);
  } else if (d.status === 0) {
    ezVerdict('denied', '✕', tr('پلاک غیرمجاز'), '');
    ezPlayFor(d.status);
  } else {
    // ثبت‌نشده → فقط نمایش وضعیت؛ فرم ثبت خودکار دیگر باز نمی‌شود (v1.18.0)
    ezVerdict('unreg', '!', tr('پلاک ثبت‌نشده'), tr('این پلاک در سامانه نیست.'));
    ezPlayFor(d.status);
  }
}

function ezShowPlate(plateText, ptype) {
  const wrap = $('#ezPlateWrap'); if (!wrap) return;
  $('#ezGuide')?.classList.add('hidden');
  if (!plateText) { wrap.classList.add('hidden'); ez._psig = ''; return; }
  const sig = plateText + '|' + (ptype || '');
  if (ez._psig === sig) { wrap.classList.remove('hidden'); return; }   // همان پلاک است
  ez._psig = sig;
  wrap.classList.remove('hidden');
  const ty = plateTypeFromLetter(plateText, ptype);
  $('#ezPlate').innerHTML = `<div class="plate-wrap">${plateWidgetHtml(plateText, { size: '', type: ty })}
    <div class="plate-caption">${esc(ty ? tr(ty) : tr('پلاک خوانده‌شده'))}</div></div>`;
}

function ezPlayFor(status_) {
  // هر تصمیم تازه فقط یک بار صدا می‌دهد (قبلاً هر فریمِ تکراری هم صدا می‌داد)
  const k = `${status_}|${ez.lastEventId || 0}`;
  if (ez._soundKey === k) return;
  ez._soundKey = k;
  try { playSoundForState(status_); } catch { /* بی‌صدا */ }
}

/* ————————————————————— سابقهٔ پلاک‌ها ————————————————————— */
async function loadEasyHistory() {
  const box = $('#ezHist'); if (!box) return;
  try {
    const rows = await api('/api/events?limit=50');
    const cnt = $('#ezHistCount'); if (cnt) cnt.textContent = ezNum(rows.length);
    ezUpdateLastCard(rows[0] || null);
    window.EZD3?.fillHistory(rows);
    window.EZD4?.fillHistory(rows);
    if (!rows.length) { box.innerHTML = `<div class="ez-empty">${esc(tr('فعلاً ترددی ثبت نشده است'))}</div>`; return; }
    box.innerHTML = rows.slice(0, 10).map((e) => {
      const tagCls = e.status === 1 ? 'ok' : e.status === 0 ? 'bad' : 'warn';
      const icon = e.status === 1 ? '✓' : e.status === 0 ? '✕' : '!';
      return `<div class="ez-hrow ez-hmini" data-ezframe="${esc(e.frame || '')}">
        <div class="ez-hmini-main">
          <b class="ez-hmini-plate">${esc(e.plate_display || e.plate_key || '—')}</b>
          <small>${ezFmtTime(e.ts)}</small>
        </div>
        <span class="ez-tag ${tagCls}">${icon} ${esc(ezStatusLabel(e.status))}</span>
      </div>`;
    }).join('');
  } catch { /* بی‌صدا */ }
}

async function ezArchive() {
  const msg = $('#ezHistMsg');
  const btn = $('#ezArchive');
  if (btn) btn.disabled = true;
  if (msg) msg.textContent = tr('در حال ساخت بایگانی…');
  try {
    const r = await api('/api/archive/rebuild', { method: 'POST' });
    const s = r.summary || {};
    if (msg) msg.textContent = r.ok
      ? trFill('بایگانی ساخته شد: {ev} تردد · {pl} پلاک · {dy} روز · فایل Excel و پوشه‌های عکس آماده است', { ev: ezNum(r.events), pl: ezNum(r.plates), dy: ezNum(r.days) })
      : trFill('ساخت بایگانی مشکل داشت: {e}', { e: r.error || '' });
    toast(r.ok ? tr('بایگانی ساخته شد') : tr('ساخت بایگانی مشکل داشت'), r.ok ? 'ok' : 'err');
  } catch (e) {
    if (msg) msg.textContent = e.message || tr('ساخت بایگانی ممکن نشد');
  } finally { if (btn) btn.disabled = false; }
}

/* ————————————————————— چرخهٔ صفحهٔ ساده ————————————————————— */
function refreshEasy() {
  if (!state.simple) return;
  if (!ez._cfgLoaded) { ez._cfgLoaded = true; ezLoadHoldCfg(); }
  ezLoadCams();
  loadEasyHistory();
  // زمان به‌صورت شمسی/ساعت
  const tickEzClock = () => {
    const now = new Date();
    const tEl = $('#ezClockT'), dEl = $('#ezClockD');
    try {
      const c = ezFmtClock(now);
      if (tEl) tEl.textContent = c.t;
      if (dEl) dEl.textContent = c.d;
      if (!tEl) { const el = $('#ezClock'); if (el) el.textContent = c.t; }
    } catch { /* بی‌صدا */ }
    window.EZD3?.tickClock(now);
    window.EZD4?.tickClock(now);
  };
  ez._tickClock = tickEzClock;
  tickEzClock();
  clearInterval(ez._clock);
  ez._clock = setInterval(tickEzClock, 1000);
  clearInterval(ez._hist);
  ez._hist = setInterval(() => { if (state.simple) loadEasyHistory(); }, 5000);
  if (ez.lastOut) ezRender(ez.lastOut);
}

function exitSimple() {
  location.href = '/?full=1';   // v1.15.0: خروج = برگشت به داشبورد کامل
}

function bindEasy() {
  $('#ezStart')?.addEventListener('click', ezStart);
  $('#ezStop')?.addEventListener('click', () => ezStop());
  $('#ezArchive')?.addEventListener('click', ezArchive);
  $('#ezExit')?.addEventListener('click', exitSimple);
  $('#ezCamSel')?.addEventListener('change', async () => {
    try { localStorage.setItem(LS_EZCAM_A, $('#ezCamSel').value || ''); } catch { /* ignore */ }
    if (ez.active) { await ezStop(true); await ezStart(); }
  });
  // v1.10.0 — دوربین دوم: انتخاب از منو کافی است؛ کاشی ظاهر و خودش روشن می‌شود
  $('#ezAddCam2')?.addEventListener('click', () => {
    ezSyncDual(true);
    $('#ezCamSel2')?.focus();
  });
  $('#ezStart2')?.addEventListener('click', ez2Start);
  $('#ezStop2')?.addEventListener('click', () => ez2Stop());
  $('#ezCamSel2')?.addEventListener('change', async () => {
    const v = $('#ezCamSel2').value || 'none';
    try { localStorage.setItem(LS_EZCAM_B, v); } catch { /* ignore */ }
    if (v === 'none') {
      if (ez2.active) await ez2Stop(true);
      ez2.camId = null;
      ezSyncDual(false);
      return;
    }
    ezSyncDual(true);
    if (ez2.active) { await ez2Stop(true); await ez2Start(); }
    else await ez2Start();
  });
  // v1.10.0 — تمام‌صفحه با دکمه یا کلید F (وقتی در حال تایپ نیستیم)
  $('#ezFull')?.addEventListener('click', ezToggleFullscreen);
  const ezHistHeadEl = $('#ezHistHead');
  if (ezHistHeadEl && !ezHistHeadEl.dataset.bound) {
    ezHistHeadEl.dataset.bound = '1';
    ezHistHeadEl.style.cursor = 'pointer';
    ezHistHeadEl.addEventListener('click', (e) => {
      if (e.target.closest('#ezArchive')) return;
      document.querySelector('.ez-hist')?.classList.toggle('open');
    });
    ezHistHeadEl.addEventListener('keydown', (e) => {
      if (e.target.closest && e.target.closest('#ezArchive')) return;   // v1.15.0 (B8)
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        document.querySelector('.ez-hist')?.classList.toggle('open');
      }
    });
  }
  document.addEventListener('fullscreenchange', ezSyncFullBtn);
  document.addEventListener('keydown', (e) => {
    if (!state.simple || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)) return;
    const k = String(e.key || '').toLowerCase();
    if (k === 'f') { ezToggleFullscreen(); return; }
    if (k === 'h' || e.key === 'F1') { e.preventDefault(); EZAppearance.help(); return; }
    if (k === 'a') { EZAppearance.open(); return; }
    if (k === 'l') { EZAppearance.toggleLang(); return; }
    if (k === 't') { EZAppearance.cycleTheme(); return; }
    if (k === 'm') { ezToggleLayout(); return; }
    if (k === 'c') { ezCopyLastPlate(); return; }
  });
  $('#ezHist')?.addEventListener('click', (e) => {
    const row = e.target.closest('[data-ezframe]');
    if (!row) return;
    const f = row.dataset.ezframe;
    if (f) showFrame(frameUrl(f));
  });
  // v1.24.0 — جست‌وجوی سریع پلاک در تاریخچه + جابه‌جایی بین حالت اول و دوم
  $('#ezLayoutBtn')?.addEventListener('click', ezToggleLayout);
  $('#ezHistSearchBtn')?.addEventListener('click', ezSearchOpen);
  $('#ezSearchClose')?.addEventListener('click', ezSearchClose);
  $('#ezSearchScrim')?.addEventListener('click', ezSearchClose);
  $('#ezSearchGo')?.addEventListener('click', ezSearchRun);
  $('#ezSearchInput')?.addEventListener('input', () => {
    clearTimeout(ezSearchTimer);
    ezSearchTimer = setTimeout(ezSearchRun, 350);
  });
  $('#ezSearchInput')?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { clearTimeout(ezSearchTimer); ezSearchRun(); }
  });
  $('#ezSearchResults')?.addEventListener('click', (e) => {
    const row = e.target.closest('[data-ezframe]');
    if (!row) return;
    const f = row.dataset.ezframe;
    if (f) showFrame(frameUrl(f));
  });
  // v1.9.2 — افزودن/تغییر عکس صاحب خودرو از همان کارت نتیجه
  $('#ezPhotoBtn')?.addEventListener('click', () => $('#ezPhotoFile')?.click());
  $('#ezPhotoFile')?.addEventListener('change', async (e) => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!f) return;
    const key = ez.lastPhotoKey;
    if (!key) { toast(tr('اول پلاک خوانده شود'), 'err'); return; }
    const out = ez.lastOut || {};
    const plate = (out.decision && out.decision.plate) || out.plate || key;
    const fd = new FormData();
    fd.append('plate', plate);
    fd.append('file', f);
    const btn = $('#ezPhotoBtn');
    if (btn) { btn.disabled = true; btn.textContent = tr('در حال ارسال…'); }
    try {
      const r = await api('/api/owner-photo', { method: 'POST', body: fd });
      toast(tr('عکس ذخیره شد'), 'ok');
      if (ez.lastOut) {
        ez.lastOut.owner_photo = r.photo;
        if (ez.lastOut.decision && ez.lastOut.decision.resident) {
          ez.lastOut.decision.resident.photo = r.photo;
        }
        ez._rsig = '';
      }
      window.EZD3?.updateOwnerPhoto(plate, r.photo);
      window.EZD4?.updateOwnerPhoto(plate, r.photo);
      ezHoldClear();
      if (ez.lastOut) ezRender(ez.lastOut); else ezRenderWho(ez.lastOut || {});
    } catch (err) {
      toast(err.message || tr('ذخیرهٔ عکس ممکن نشد'), 'err');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = tr('＋ عکس'); }
    }
  });
}

/* ───────────────────────── v1.15.0: لایه‌های صفحهٔ مستقل ───────────────────────── */

function ezSetCamTitle(sel, txt) {
  const el = $(sel);
  if (el) el.textContent = txt;
}

/* نشان رزولوشن استریم روی کاشی (ایدهٔ آن‌ها — برای عیب‌یابی ساب‌استریم حیاتی است) */
function ezSetRes(sel, txt) {
  const el = $(sel); if (!el) return;
  el.textContent = txt || '';
  el.classList.toggle('hidden', !txt);
}

/* بی‌صدا: فقط همین صفحه (localStorage)؛ تنظیمات صدای داشبورد دست‌نخورده */
function ezMuteOn() { try { return localStorage.getItem('parking.easyMute') === '1'; } catch { return false; } }
function ezSyncMute() {
  const b = $('#ezMute'); if (!b) return;
  b.textContent = ezMuteOn() ? tr('صدا: بی‌صدا') : tr('صدا: روشن');
  b.classList.toggle('off', ezMuteOn());
}
function ezToggleMute() {
  try { localStorage.setItem('parking.easyMute', ezMuteOn() ? '0' : '1'); } catch { /* ignore */ }
  ezSyncMute();
}

/* وضعیت اتصال سامانه: نگهبان گیت باید بفهمد وقتی سرور قطع است (B3) */
async function ezHealthTick() {
  const bar = $('#ezConnBar');
  const txt = $('#ezConnTxt');
  try {
    const h = await api('/api/health');
    if (h && h.engine_ok === false) {
      // سرور بالا است ولی موتور تشخیص خراب است (مدل خراب/حذف‌شده) — تصویر هست، تشخیص نه (v1.15.2)
      if (bar) bar.classList.remove('hidden');
      if (txt) txt.textContent = tr('خطای موتور تشخیص');
      $('#ezConnDot')?.classList.remove('on');
      window.EZD3?.setHealth(true, true);
      window.EZD4?.setHealth(true, true);
      return;
    }
    if (bar) bar.classList.add('hidden');
    if (txt) txt.textContent = tr('سامانه وصل');
    $('#ezConnDot')?.classList.add('on');
    window.EZD3?.setHealth(true, false);
    window.EZD4?.setHealth(true, false);
  } catch {
    if (bar) bar.classList.remove('hidden');
    if (txt) txt.textContent = tr('سامانه قطع');
    $('#ezConnDot')?.classList.remove('on');
    window.EZD3?.setHealth(false, false);
    window.EZD4?.setHealth(false, false);
  }
}

/* ───────────────── v1.18.0: انتخاب صدا برای هر وضعیت (فقط حالت ساده) ───────────────── */
const EZ_SND_STATES = [
  { st: 1, label: 'پلاک مجاز', icon: '✓', prefix: 'confirm_' },
  { st: 0, label: 'پلاک غیرمجاز', icon: '✕', prefix: 'denied_' },
  { st: 2, label: 'پلاک ثبت‌نشده', icon: '!', prefix: 'warn_' },
];
const EZ_SND_NAMES = {
  confirm_beep: 'بیپ کوتاه', confirm_chime: 'زنگ ملایم', confirm_ding: 'دینگ',
  confirm_bell: 'بل', confirm_notes: 'چند نت شاد', confirm_rise: 'صعودی',
  confirm_soft: 'ملایم', confirm_bright: 'روشن و شاد', confirm_double: 'دو دینگ',
  denied_buzz: 'وزوز', denied_low: 'بم', denied_double: 'دو وزوز',
  denied_buzz2: 'وزوز کشیده', denied_descend: 'نزولی', denied_alarm: 'آژیر دوگانه',
  denied_flat: 'وزوز یکنواخت', denied_short: 'کوتاه و تند',
  warn_siren: 'آژیر', warn_triple: 'سه‌تایی', warn_beeps: 'سه بیپ',
  warn_pulse: 'تپش', warn_alert: 'هشدار دوگانه', warn_chime: 'زنگ هشدار',
  warn_whoop: 'ووپ', warn_knock: 'تق‌تق',
};
function ezSndLabel(file, label) {
  if (label) return label;
  const base = String(file || '').replace(/\.[a-z0-9]+$/i, '');
  return tr(EZ_SND_NAMES[base] || file);
}
function ezSndOpen() {
  const dlg = $('#ezSndDlg'), scrim = $('#ezSndScrim'), rows = $('#ezSndRows');
  if (!dlg || !rows) return;
  const S = state.sound || {};
  const custom = (S.custom || []).map((c) => ({ file: c.file, label: c.label || c.file }));
  const selected = S.selected || {};
  const msg = $('#ezSndMsg'); if (msg) msg.textContent = '';
  rows.innerHTML = EZ_SND_STATES.map(({ st, label, icon, prefix }) => {
    const builtin = (S.builtin || []).filter((f) => f.startsWith(prefix)).map((f) => ({ file: f, label: '' }));
    const others = (S.builtin || []).filter((f) => !f.startsWith(prefix)).map((f) => ({ file: f, label: '' }));
    const cur = selected[String(st)] || '';
    const seen = new Set();
    const all = [...builtin, ...custom, ...(cur && !builtin.some((b) => b.file === cur) && !custom.some((c) => c.file === cur) ? [{ file: cur, label: '' }] : []), ...others]
      .filter((o) => (seen.has(o.file) ? false : (seen.add(o.file), true)));
    const opts = all.map((o) => `<option value="${esc(o.file)}"${o.file === cur ? ' selected' : ''}>${esc(ezSndLabel(o.file, o.label))}</option>`).join('');
    return `<div class="ez-snd-row" data-snd-st="${st}">
      <div class="ez-snd-lbl"><span class="ez-snd-ic ez-snd-${st === 1 ? 'ok' : st === 0 ? 'bad' : 'warn'}">${icon}</span>${esc(tr(label))}</div>
      <div class="ez-snd-ctl">
        <select class="ez-select" data-snd-sel="${st}" aria-label="${esc(trFill('صدای {label}', { label: tr(label) }))}">${opts}</select>
        <button class="ez-bbtn ez-snd-play" type="button" data-snd-try="${st}" title="${esc(tr('▶ پخش'))}">${esc(tr('▶ پخش'))}</button>
      </div>
    </div>`;
  }).join('');
  dlg.classList.remove('hidden'); scrim?.classList.remove('hidden');
}
function ezSndClose() {
  $('#ezSndDlg')?.classList.add('hidden');
  $('#ezSndScrim')?.classList.add('hidden');
}
async function ezSndSelect(sel) {
  if (!sel) return;
  const st = Number(sel.dataset.sndSel);
  const file = sel.value;
  const msg = $('#ezSndMsg');
  try {
    await api('/api/sounds/select', { method: 'POST', body: { state: st, file } });
    if (msg) msg.textContent = tr('صدا ذخیره شد.');
    // اگر صدا بی‌صدا بود، روشنش کن تا انتخاب تازه شنیده شود
    if (ezMuteOn()) { try { localStorage.setItem('parking.easyMute', '0'); } catch { /* ignore */ } ezSyncMute(); }
    await loadSounds();
    playFile(file);
  } catch (e) {
    if (msg) msg.textContent = e.message || tr('ذخیرهٔ صدا ممکن نشد');
  }
}

/* شروع خودکار با آخرین انتخاب ذخیره‌شده — کیوسک گیت نباید هر بار شروع دستی بخواهد */
async function ezAutostart() {
  // v1.15.2 (قاعدهٔ آن‌ها): خودکار فقط دوربین IP — وب‌کم با کلیک کاربر شروع می‌شود
  // (اجازهٔ مرورگر بدون تعامل کاربر در بعضی مرورگرها بی‌صدا رد می‌شود).
  let a = null, b = null;
  try { a = localStorage.getItem(LS_EZCAM_A); b = localStorage.getItem(LS_EZCAM_B); } catch { /* ignore */ }
  if (a && a.startsWith('cam:')) await ezStart();
  if (b && b !== 'none' && b.startsWith('cam:')) { ezSyncDual(true); await ez2Start(); }
}

/* ───────────────────────────── راهبند (v1.16.0) ───────────────────────────── */
const EZ_BARRIER_LABEL = { open: 'باز', closed: 'بسته', opening: 'در حال بازشدن',
  closing: 'در حال بسته‌شدن', unknown: 'نامشخص', fault: 'خطا' };
function ezBarrierLabel(st) { return tr(EZ_BARRIER_LABEL[st] || '—'); }

async function ezBarrierTick() {
  const box = $('#ezBarrier'); if (!box) return;
  try {
    const r = await api('/api/barrier/status');
    const list = (r && r.barriers) || [];
    if (!r || !r.enabled || !list.length) { box.classList.add('hidden'); box.innerHTML = ''; return; }
    box.classList.remove('hidden');
    box.innerHTML = list.map((b) => `<div class="ez-brow" data-state="${esc(b.state)}">
      <span class="ez-bdot"></span>
      <b>${esc(b.name)}</b>
      <span class="ez-bstate">${esc(ezBarrierLabel(b.state))}</span>
      ${b.state === 'fault' && b.fault ? `<span class="ez-bfault">${esc(b.fault)}</span>` : ''}
      ${!b.connected ? `<span class="ez-bfault">${esc(tr(b.error || 'بدون ارتباط با رابط راهبند'))}</span>` : ''}
      <span class="ez-bbtns">
        <button type="button" class="ez-bbtn" data-bid="${esc(b.id)}" data-act="open">${esc(tr('باز کردن'))}</button>
        <button type="button" class="ez-bbtn" data-bid="${esc(b.id)}" data-act="close">${esc(tr('بستن'))}</button>
        <button type="button" class="ez-bbtn ez-bbtn-stop" data-bid="${esc(b.id)}" data-act="stop">${esc(tr('توقف'))}</button>
      </span>
    </div>`).join('');
  } catch { /* بی‌صدا — نوار راهبند نباید تجربهٔ نگهبان را خراب کند */ }
}

async function ezBarrierCommand(bid, act) {
  try {
    await api(`/api/barrier/${encodeURIComponent(bid)}/${act}`, { method: 'POST' });
    toast(act === 'open' ? tr('فرمان بازشدن راهبند ارسال شد')
          : act === 'close' ? tr('فرمان بستن راهبند ارسال شد') : tr('فرمان توقف راهبند ارسال شد'), 'ok');
  } catch (e) { toast(e.message || tr('فرمان راهبند ارسال نشد'), 'err'); }
  setTimeout(ezBarrierTick, 500);
}

async function ezBoot() {
  state.simple = true;
  document.body.classList.add('simple');
  EZAppearance.init();
  EZAppearance.onChange(ezRelang);
  bindEasy();
  window.EZD3?.init();
  window.EZD4?.init();
  ezSyncMute();
  EZAppearance.syncLangBtn();
  ezSyncLayoutBtn();
  $('#ezAppearanceBtn')?.addEventListener('click', () => EZAppearance.open());
  $('#ezHelpBtn')?.addEventListener('click', () => EZAppearance.help());
  $('#ezAboutBtn')?.addEventListener('click', ezAboutOpen);
  $('#ezLangBtn')?.addEventListener('click', () => EZAppearance.toggleLang());
  $('#ezCopyPlate')?.addEventListener('click', ezCopyLastPlate);
  $('#ezViewCapture')?.addEventListener('click', ezViewLastCapture);
  $('#ezClearDisplay')?.addEventListener('click', ezClearDisplay);
  $('#ezMute')?.addEventListener('click', ezToggleMute);
  $('#ezSoundsBtn')?.addEventListener('click', ezSndOpen);
  $('#ezSndClose')?.addEventListener('click', ezSndClose);
  $('#ezSndScrim')?.addEventListener('click', ezSndClose);
  $('#ezSndRows')?.addEventListener('change', (e) => {
    const sel = e.target.closest('[data-snd-sel]');
    if (sel) ezSndSelect(sel);
  });
  $('#ezSndRows')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-snd-try]');
    if (!btn) return;
    const sel = $('#ezSndRows select[data-snd-sel="' + btn.dataset.sndTry + '"]');
    if (sel && sel.value) { try { playFile(sel.value); } catch { /* بی‌صدا */ } }
  });
  $('#ezRemoveB')?.addEventListener('click', () => {
    const s2 = $('#ezCamSel2');
    if (s2) { s2.value = 'none'; s2.dispatchEvent(new Event('change')); }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (!$('#ezSndDlg')?.classList.contains('hidden')) ezSndClose();
    ezSearchClose();
    ezAboutClose();
    EZAppearance.close();
    EZAppearance.helpClose();
  });
  await loadSounds();
  await ezLoadCams();
  refreshEasy();
  ezHealthTick();
  setInterval(ezHealthTick, 10000);
  ezLoadVersion();
  ezStatsTick();
  setInterval(ezStatsTick, 5000);
  ezBarrierTick();
  clearInterval(ez._barrierTimer);
  ez._barrierTimer = setInterval(ezBarrierTick, 2500);
  $('#ezBarrier')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-bid]');
    if (btn) ezBarrierCommand(btn.dataset.bid, btn.dataset.act);
  });
  await ezAutostart();
}


/* ───────────────── v1.20.0: کارت‌های آماری، آخرین پلاک، کپی و پاک‌سازی نمایش ───────────────── */
function ezLoadVersion() {
  const show = (v) => {
    if (v) {
      const el = $('#ezVersion'); if (el) el.textContent = 'v' + String(v);
      const d3v = $('#d3Version'); if (d3v) d3v.textContent = 'v' + String(v);
    }
  };
  api('/api/version').then((v) => show(v && v.version)).catch(() => {
    api('/api/health').then((h) => show(h && h.version)).catch(() => {});
  });
}

function ezCardSet(sel, text, cls) {
  const el = $(sel); if (!el) return;
  el.textContent = text;
  el.className = cls || '';
}

/* داده‌های واقعی سرور: /api/health (وضعیت موتور و دوربین‌ها) و /api/stats (شمارش امروز) */
async function ezStatsTick() {
  if (!state.simple) return;
  let h = null, s = null;
  try { h = await api('/api/health'); } catch { /* قطع */ }
  try { s = await api('/api/stats'); } catch { /* قطع */ }
  if (h) {
    const active = !!(ez.active || ez2.active || Number(h.cameras_live || 0) > 0);
    const engineBad = h.engine_ok === false;
    const sysOk = !engineBad && active;
    ezCardSet('#ezSysVal', sysOk ? tr('فعال') : (engineBad ? tr('خطای موتور') : tr('غیرفعال')),
      sysOk ? 'ok' : (engineBad ? 'bad' : 'muted'));
    const live = Number(h.cameras_live || 0), tot = Number(h.cameras_total || 0);
    ezCardSet('#ezCamsVal', tot ? `${ezNum(live)} / ${ezNum(tot)}` : '—', live > 0 ? 'ok' : 'muted');
    ezCardSet('#ezEngineVal', engineBad ? tr('خطا') : tr('فعال'), engineBad ? 'bad' : 'ok');
  } else {
    ezCardSet('#ezSysVal', tr('قطع'), 'bad');
    ezCardSet('#ezCamsVal', '—', 'muted');
    ezCardSet('#ezEngineVal', '—', 'muted');
  }
  if (s) { ezCardSet('#ezCountVal', ezNum(s.today_total), ''); window.EZD3?.setStats(s); }
}

/* آخرین پلاک ثبت‌شده از /api/events?limit=1 (رکورد واقعی دیتابیس) */
function ezUpdateLastCard(e) {
  const card = $('#ezLastCard'); if (!card) return;
  if (!e || (ez.clearedEventId && Number(e.id) <= Number(ez.clearedEventId))) {
    card.classList.add('hidden');
    return;
  }
  const plate = e.plate_display || e.plate_key || e.display || '';
  if (!plate) { card.classList.add('hidden'); return; }
  ez.lastEvent = e;
  ez.lastPlateText = plate;
  const pEl = $('#ezLastPlate'); if (pEl) pEl.textContent = plate;
  const tEl = $('#ezLastTime'); if (tEl) tEl.textContent = ezFmtTime(e.ts);
  const tag = $('#ezLastTag');
  if (tag) {
    const cls = e.status === 1 ? 'ok' : e.status === 0 ? 'bad' : 'warn';
    const icon = e.status === 1 ? '✓' : e.status === 0 ? '✕' : '!';
    tag.className = 'ez-lasttag ' + cls;
    tag.textContent = `${icon} ${ezStatusLabel(e.status)}`;
  }
  const vBtn = $('#ezViewCapture');
  if (vBtn) vBtn.disabled = !e.frame;
  card.classList.remove('hidden');
}

async function ezCopyLastPlate() {
  const txt = ez.lastPlateText || '';
  if (!txt) { toast(tr('اول پلاک خوانده شود'), 'err'); return; }
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(txt);
    else throw new Error('no clipboard');
    toast(tr('پلاک کپی شد'), 'ok');
  } catch {
    try {
      const ta = document.createElement('textarea');
      ta.value = txt; ta.setAttribute('readonly', '');
      ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      const ok = document.execCommand && document.execCommand('copy');
      ta.remove();
      toast(ok ? tr('پلاک کپی شد') : tr('کپی نشد — دستی انتخاب کنید'), ok ? 'ok' : 'err');
    } catch { toast(tr('کپی نشد — دستی انتخاب کنید'), 'err'); }
  }
}

function ezViewLastCapture() {
  const f = ez.lastEvent && ez.lastEvent.frame;
  if (!f) { toast(tr('تصویری برای این پلاک ذخیره نشده است'), 'err'); return; }
  showFrame(frameUrl(f));
}

/* فقط نمایش پاک می‌شود — هیچ درخواست حذفی به سرور/دیتابیس فرستاده نمی‌شود */
function ezClearDisplay() {
  ez.clearedEventId = ez.lastEvent ? Number(ez.lastEvent.id) : 0;
  ez.lastOut = null; ez._rsig = ''; ez._psig = ''; ez._vsig = '';
  ezHoldClear();
  $('#ezLastCard')?.classList.add('hidden');
  $('#ezPlateWrap')?.classList.add('hidden');
  $('#ezOwnerBox')?.classList.add('hidden');
  window.EZD3?.resetAll();
  window.EZD4?.resetAll();
  ezVerdict('idle', '◌', tr('در انتظار خودرو'), tr('خودرو را مقابل دوربین نگه دارید'));
  toast(tr('نمایش پاک شد — اطلاعات دیتابیس دست‌نخورده است'));
}

/* بعد از تغییر زبان/ظاهر: همهٔ متن‌های پویای حالت ساده دوباره رسم می‌شوند */
function ezRelang() {
  EZAppearance.i18n();
  EZAppearance.syncLangBtn();
  ezSyncMute();
  ezSyncFullBtn();
  ezLoadCams();
  loadEasyHistory();
  ezBarrierTick();
  ezHealthTick();
  ezStatsTick();
  if (ez._tickClock) ez._tickClock();
  ezSyncLayoutBtn();
  window.EZD3?.sync();
  window.EZD4?.sync();
  if (!$('#ezSndDlg')?.classList.contains('hidden')) ezSndOpen();
  if (!$('#apAboutDlg')?.classList.contains('hidden')) ezAboutRender();
  if (!$('#ezSearchDlg')?.classList.contains('hidden')) ezSearchRun();
  if (ez.lastOut) {
    ezHoldClear();
    ez._vsig = ''; ez._rsig = ''; ez._psig = '';
    ezRender(ez.lastOut);
  } else {
    ezVerdict('idle', '◌', tr('در انتظار خودرو'), tr('خودرو را مقابل دوربین نگه دارید'));
  }
}

/* ───────────────── درباره ما: shared editorial renderer (simple mode) ───────────────── */
function ezAboutEnsure() {
  if ($('#apAboutDlg')) return;
  const wrap = document.createElement('div');
  wrap.innerHTML = `<div class="ap-scrim hidden" id="apAboutScrim"></div>
    <section class="ap-dlg hidden" id="apAboutDlg" role="dialog" aria-modal="true" aria-labelledby="apAboutTitle"></section>`;
  document.body.appendChild(wrap);
  $('#apAboutScrim').addEventListener('click', ezAboutClose);
}
function ezAboutRender() {
  const dialog = $('#apAboutDlg');
  if (!dialog) return;
  AboutContacts.mount(dialog, { dialog: true, onClose: ezAboutClose });
}
function ezAboutOpen() {
  ezAboutEnsure();
  ezAboutRender();
  const dialog = $('#apAboutDlg');
  dialog?.classList.remove('hidden');
  $('#apAboutScrim')?.classList.remove('hidden');
  dialog?.querySelector('[data-about-close]')?.focus();
}
function ezAboutClose() {
  const dialog = $('#apAboutDlg');
  const wasOpen = dialog && !dialog.classList.contains('hidden');
  dialog?.classList.add('hidden');
  $('#apAboutScrim')?.classList.add('hidden');
  AboutContacts.cleanup(dialog);
  if (wasOpen) $('#ezAboutBtn')?.focus();
}

/* ───────────────── v1.24.0: جست‌وجوی سریع پلاک در تاریخچه (کامل و جزئی) ───────────────── */
let ezSearchTimer = null;

function ezSearchOpen() {
  $('#ezSearchDlg')?.classList.remove('hidden');
  $('#ezSearchScrim')?.classList.remove('hidden');
  setTimeout(() => $('#ezSearchInput')?.focus(), 60);
}
function ezSearchClose() {
  $('#ezSearchDlg')?.classList.add('hidden');
  $('#ezSearchScrim')?.classList.add('hidden');
}
function ezSearchPermit(e) {
  const ps = e.permit_status || '';
  const kind = e.permit_kind || '';
  if (!ps) return '—';
  return kind ? `${tr(ps)} (${tr(kind)})` : tr(ps);
}
function ezSearchRowHtml(e) {
  const tagCls = e.status === 1 ? 'ok' : e.status === 0 ? 'bad' : 'warn';
  const icon = e.status === 1 ? '✓' : e.status === 0 ? '✕' : '!';
  const dir = e.direction === 'exit' ? tr('خروج') : e.direction === 'entry' ? tr('ورود') : '—';
  const when = String(ezFmtTime(e.ts));
  const parts = when.split('·');
  const date = (parts[0] || '').trim();
  const time = (parts[1] || '').trim();
  const frame = e.frame || '';
  const plate = e.plate_display || e.plate_key || '—';
  const owner = e.owner_name || '—';
  const unit = e.unit || '—';
  const permit = ezSearchPermit(e);
  return `<div class="ez-sres" data-ezframe="${esc(frame)}">
    ${frame ? `<img class="ez-sres-thumb" src="${esc(frameUrl(frame))}" alt="" loading="lazy">` : '<div class="ez-sres-thumb ez-sres-noimg">—</div>'}
    <div class="ez-sres-main">
      <div class="ez-sres-top">
        <b class="ez-sres-plate">${esc(plate)}</b>
        <span class="ez-tag ${tagCls}">${icon} ${esc(ezStatusLabel(e.status))}</span>
        <span class="ez-sres-dir ${e.direction === 'exit' ? 'out' : 'in'}">${esc(dir)}</span>
      </div>
      <div class="ez-sres-meta"><span>${esc(date)}</span><span>${esc(time)}</span></div>
      <div class="ez-sres-info"><span>${esc(tr('نام مالک'))}: <b>${esc(owner)}</b></span><span>${esc(tr('شماره واحد'))}: <b>${esc(unit)}</b></span></div>
      <div class="ez-sres-info"><span>${esc(tr('وضعیت مجوز'))}: <b>${esc(permit)}</b></span></div>
    </div>
  </div>`;
}
async function ezSearchRun() {
  const q = ($('#ezSearchInput')?.value || '').trim();
  const hint = $('#ezSearchHint');
  const box = $('#ezSearchResults');
  if (!hint || !box) return;
  if (q.length < 2) {
    box.innerHTML = '';
    hint.textContent = tr('حداقل ۲ رقم یا حرف از پلاک را وارد کنید');
    return;
  }
  hint.textContent = tr('در حال جست‌وجو…');
  try {
    const rows = await api('/api/events?limit=100&plate=' + encodeURIComponent(en(q)));
    hint.textContent = rows.length
      ? trFill('{n} سابقه پیدا شد', { n: ezNum(rows.length) })
      : tr('سابقه‌ای پیدا نشد');
    box.innerHTML = rows.length ? rows.map((e) => ezSearchRowHtml(e)).join('') : '';
  } catch {
    hint.textContent = tr('جست‌وجو ممکن نشد');
  }
}

/* ───────────────── v1.24.0: جابه‌جایی بین حالت اول (کلاسیک) و حالت دوم (مدرن) ───────────────── */
const EZ_LAYOUTS = ['classic', 'modern', 'design3', 'design4'];
function ezSyncLayoutBtn() {
  const b = $('#ezLayoutBtn');
  if (!b) return;
  const cur = (window.EZAppearance && window.EZAppearance.state.layout) || 'classic';
  const next = EZ_LAYOUTS[(EZ_LAYOUTS.indexOf(cur) + 1) % EZ_LAYOUTS.length];
  b.textContent = next === 'modern' ? tr('حالت دوم') : next === 'design3' ? tr('حالت سوم') : next === 'design4' ? tr('حالت چهارم') : tr('حالت اول');
  b.title = next === 'modern' ? tr('نمای مدرن و حرفه‌ای') : next === 'design3' ? tr('نمای جدید داشبورد') : next === 'design4' ? tr('نمای سادهٔ مدرن') : tr('بازگشت به نمای کلاسیک');
}
function ezToggleLayout() {
  const u = window.EZAppearance;
  if (!u) return;
  const cur = u.state.layout || 'classic';
  const next = EZ_LAYOUTS[(EZ_LAYOUTS.indexOf(cur) + 1) % EZ_LAYOUTS.length];
  u.state.layout = next;
  u.save();
  u.apply();
  ezSyncLayoutBtn();
  window.EZD3?.sync();
  window.EZD4?.sync();
  if (u.renderPanel && !$('#apDlg')?.classList.contains('hidden')) u.renderPanel();
  toast(next === 'modern' ? tr('حالت دوم فعال شد') : next === 'design3' ? tr('حالت سوم فعال شد') : next === 'design4' ? tr('حالت چهارم فعال شد') : tr('حالت اول فعال شد'), 'ok');
}

document.addEventListener('DOMContentLoaded', ezBoot);
