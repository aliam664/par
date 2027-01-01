/* ═══════════════════════════════════════════════════════════════════════════
   پارکینگ هوشمند — design4.js (فقط حالت ساده /easy.html)
   حالت چهارم طراحی: داشبورد سادهٔ مدرن با هدر کم‌ارتفاع، دو پنل مستقل دوربین
   (اول چپ، دوم راست)، کارت شناسایی اختصاصی زیر هر دوربین، جدول تاریخچه و
   کارت آمار واقعی. همهٔ داده‌ها از همان APIها و پایگاه دادهٔ برنامه می‌آیند.
   فقط وقتی body.ez-design4 فعال است اجرا می‌شود؛ سه طراحی قبلی دست‌نخورده‌اند.
   ═══════════════════════════════════════════════════════════════════════════ */
'use strict';

const EZD4 = (() => {
  const state = {
    inited: false,
    moved: false,
    live: { A: false, B: false },
    shown: { A: null, B: null },
    history: [],
    stats: null,
    health: null,
  };
  let tickTimer = null;

  const SVG_USER = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/></svg>';

  function L(s) { return typeof tr === 'function' ? tr(s) : s; }
  function N(n) { return typeof ezNum === 'function' ? ezNum(n) : String(n ?? ''); }

  /* ─────────────── تشخیص تعلق رویداد به دوربین اول یا دوم ─────────────── */
  function slotOfEvent(e) {
    if (!e) return 'A';
    const cid = e.camera_id;
    try {
      if (typeof ez2 !== 'undefined' && ez2 && ez2.camId && cid != null && Number(cid) === Number(ez2.camId)) return 'B';
      if (typeof ez !== 'undefined' && ez && ez.camId && cid != null && Number(cid) === Number(ez.camId)) return 'A';
    } catch { /* بی‌صدا */ }
    const cam = String(e.camera || '');
    if (cam && /(دوم|۲|second|cam\s*2|camera\s*2)/i.test(cam)) return 'B';
    if (cam) return 'A';
    return e.direction === 'exit' ? 'A' : 'B';
  }

  function normalizeLive(out) {
    const d = out && out.decision;
    if (!d) return null;
    const r = d.resident || {};
    const conf = typeof out.plate_conf === 'number' && out.plate_conf > 0
      ? out.plate_conf
      : (out.read && typeof out.read.score === 'number' ? out.read.score : null);
    return {
      plate: d.plate || out.plate || d.key || '',
      plateKey: d.key || out.canonical || '',
      ptype: out.plate_type || (out.grammar && out.grammar.type) || '',
      conf,
      status: typeof d.status === 'number' ? d.status : null,
      direction: d.direction || '',
      ownerName: String(r.full_name || r.name || out.owner_name || '').trim(),
      unit: String(r.unit || '').trim(),
      phone: String(r.phone || '').trim(),
      photo: String(r.photo || out.owner_photo || '').trim(),
      make: String(r.make || out.make || '').trim(),
      color: String(r.color || out.color || '').trim(),
      pending: false,
    };
  }

  function normalizeEvent(e) {
    if (!e) return null;
    const conf = typeof e.confidence === 'number' && e.confidence > 0 ? e.confidence : null;
    return {
      plate: e.plate_display || e.plate_key || e.display || '',
      plateKey: e.plate_key || '',
      ptype: e.plate_type || '',
      conf,
      status: typeof e.status === 'number' ? e.status : null,
      direction: e.direction || '',
      ownerName: String(e.owner_name || '').trim(),
      unit: String(e.unit || '').trim(),
      phone: String(e.owner_phone || e.resident_phone || '').trim(),
      photo: String(e.resident_photo || '').trim(),
      make: String(e.make || '').trim(),
      color: String(e.color || '').trim(),
      pending: false,
    };
  }

  /* تکمیل اطلاعات ناقص نتیجهٔ زنده از تاریخچهٔ همان پلاک (هرگز از دوربین دیگر) */
  function mergeFromHistory(d) {
    if (!d || d.pending || !d.plate) return d;
    const row = state.history.find((e) =>
      (e.plate_display && e.plate_display === d.plate) ||
      (e.plate_key && d.plateKey && e.plate_key === d.plateKey));
    if (!row) return d;
    if (!d.ownerName && row.owner_name) d.ownerName = String(row.owner_name).trim();
    if (!d.unit && row.unit) d.unit = String(row.unit).trim();
    if (!d.phone && row.owner_phone) d.phone = String(row.owner_phone).trim();
    if (!d.photo && row.resident_photo) d.photo = String(row.resident_photo).trim();
    if (!d.make && row.make) d.make = String(row.make).trim();
    if (!d.color && row.color) d.color = String(row.color).trim();
    if (!d.ptype && row.plate_type) d.ptype = row.plate_type;
    return d;
  }

  /* ─────────────── کارت شناسایی اختصاصی هر دوربین ─────────────── */
  function statusCls(st) {
    return st === 1 ? 'ok' : st === 0 ? 'bad' : st === 2 ? 'warn' : 'idle';
  }
  function statusTxt(st, pending) {
    if (st === 1) return L('مجاز');
    if (st === 0) return L('غیرمجاز');
    if (st === 2) return L('ثبت‌نشده');
    return pending ? L('در حال تشخیص…') : L('در انتظار خودرو');
  }
  function statusIcon(st) {
    return st === 1 ? '✓' : st === 0 ? '✕' : st === 2 ? '!' : '◌';
  }

  function cardHtml(d) {
    const has = !!(d && d.plate);
    const st = has && d.status != null ? d.status : null;
    const cls = statusCls(st);
    const stText = statusTxt(st, d && d.pending);
    const regText = !has ? '—' : (st === 2 ? L('ثبت‌نشده') : L('ثبت‌شده'));
    const raw = d && d.photo ? String(d.photo).trim() : '';
    const url = raw
      ? (/^\/photos\//.test(raw) ? raw : photoUrl(raw) + '?role=staff')
      : '';
    const name = d && d.ownerName ? esc(d.ownerName) : '—';
    const make = d && d.make ? esc(d.make) : '—';
    const color = d && d.color ? esc(d.color) : '—';
    const img = url
      ? `<img src="${esc(url)}" alt="${esc(L('تصویر مالک خودرو'))}" loading="lazy">`
      : SVG_USER;
    let plateHtml;
    if (has) {
      const ty = typeof plateTypeFromLetter === 'function'
        ? plateTypeFromLetter(d.plate, d.ptype)
        : '';
      plateHtml = plateWidgetHtml(d.plate, { type: ty });
    } else {
      plateHtml = `<span class="d4-id-plate-empty">${esc(L('در انتظار تشخیص…'))}</span>`;
    }
    return `<div class="d4-id">
      <div class="d4-id-photo${url ? '' : ' noimg'}">${img}</div>
      <div class="d4-id-main">
        <div class="d4-id-row1">
          <b class="d4-id-name">${name}</b>
          <span class="d4-status ${cls}">${statusIcon(st)} ${esc(stText)}</span>
        </div>
        <div class="d4-id-plate">${plateHtml}</div>
        <div class="d4-id-meta">
          <span><small>${esc(L('مدل خودرو'))}</small><b>${make}</b></span>
          <span><small>${esc(L('رنگ خودرو'))}</small><b>${color}</b></span>
          <span><small>${esc(L('وضعیت ثبت پلاک'))}</small><b>${esc(regText)}</b></span>
        </div>
      </div>
    </div>`;
  }

  function paintSlot(slot) {
    const card = document.getElementById(slot === 'B' ? 'd4CardB' : 'd4CardA');
    const d = state.shown[slot] || null;
    if (card) card.innerHTML = cardHtml(d);
    const panel = document.querySelector(`.ez-design4 .d4-cam[data-d4-panel="${slot}"]`);
    if (panel) {
      const has = d && d.plate && d.status != null;
      if (has) panel.dataset.status = String(d.status);
      else delete panel.dataset.status;
    }
  }

  function renderSlot(slot, out) {
    if (slot !== 'A' && slot !== 'B') return;
    if (out && out.decision) {
      state.live[slot] = true;
      state.shown[slot] = mergeFromHistory(normalizeLive(out));
      paintSlot(slot);
      return;
    }
    if (state.live[slot]) return;
    const plate = out && (out.plate || out.canonical) ? (out.plate || out.canonical) : '';
    if (plate) {
      state.shown[slot] = {
        plate,
        ptype: out.plate_type || (out.grammar && out.grammar.type) || '',
        conf: typeof out.plate_conf === 'number' ? out.plate_conf : null,
        status: null, direction: '', ownerName: '', unit: '', phone: '', photo: '',
        make: '', color: '', pending: true,
      };
      paintSlot(slot);
    }
  }

  function resetSlot(slot) {
    if (slot !== 'A' && slot !== 'B') return;
    state.live[slot] = false;
    state.shown[slot] = null;
    paintSlot(slot);
  }

  function resetAll() {
    resetSlot('A');
    resetSlot('B');
  }

  function updateOwnerPhoto(plate, photo) {
    if (!photo) return;
    for (const slot of ['A', 'B']) {
      const d = state.shown[slot];
      if (!d || d.pending || d.status !== 1) continue;
      if (!plate || d.plate === plate) {
        d.photo = photo;
        paintSlot(slot);
      }
    }
  }

  /* ─────────────── تاریخچهٔ ترددها ─────────────── */
  function renderHistory() {
    const body = document.getElementById('d4HistBody');
    if (!body) return;
    const rows = state.history;
    if (!rows.length) {
      body.innerHTML = `<tr><td colspan="7" class="d4-empty">${esc(L('فعلاً ترددی ثبت نشده است'))}</td></tr>`;
      return;
    }
    body.innerHTML = rows.map((e) => {
      const slot = slotOfEvent(e);
      const camLbl = e.camera ? String(e.camera) : (slot === 'B' ? L('دوربین دوم') : L('دوربین اول'));
      const st = typeof e.status === 'number' ? e.status : null;
      const cls = statusCls(st);
      const dirTxt = e.direction === 'exit' ? L('خروج') : e.direction === 'entry' ? L('ورود') : '—';
      const frame = e.frame ? frameUrl(e.frame) : '';
      const time = typeof ezFmtTime === 'function' ? ezFmtTime(e.ts) : String(e.ts || '—');
      return `<tr class="d4-row" data-d4-slot="${slot}" data-d4-cam-id="${esc(String(e.camera_id ?? ''))}">
        <td class="d4-td-thumb">${frame
          ? `<button type="button" class="d4-thumb" data-d4frame="${esc(frame)}" title="${esc(L('مشاهده تصویر'))}" aria-label="${esc(L('مشاهده تصویر'))}"><img src="${esc(frame)}" alt="" loading="lazy"></button>`
          : '<span class="d4-noimg-cell">—</span>'}</td>
        <td class="d4-td-plate">${esc(e.plate_display || e.plate_key || '—')}</td>
        <td class="d4-td-cam"><span class="d4-camtag ${slot === 'B' ? 'd4-camtag-b' : 'd4-camtag-a'}">${slot === 'B' ? '۲' : '۱'}</span> ${esc(camLbl)}</td>
        <td class="d4-td-owner">${esc(e.owner_name || '—')}</td>
        <td class="d4-td-time">${esc(time)}</td>
        <td class="d4-td-dir"><span class="d4-dir ${e.direction === 'exit' ? 'out' : 'in'}">${esc(dirTxt)}</span></td>
        <td class="d4-td-st"><span class="d4-status ${cls}">${esc(statusTxt(st, false))}</span></td>
      </tr>`;
    }).join('');
  }

  function fillHistory(rows) {
    state.history = Array.isArray(rows) ? rows : [];
    renderHistory();
    paintStats();
    renderNotif();
    for (const slot of ['A', 'B']) {
      if (state.live[slot]) {
        if (state.shown[slot] && !state.shown[slot].pending) {
          state.shown[slot] = mergeFromHistory(state.shown[slot]);
          paintSlot(slot);
        }
        continue;
      }
      const ev = state.history.find((e) => slotOfEvent(e) === slot);
      if (!ev) { paintSlot(slot); continue; }
      if (state.shown[slot] && state.shown[slot].eid === ev.id) continue;
      const n = normalizeEvent(ev);
      n.eid = ev.id;
      state.shown[slot] = n;
      paintSlot(slot);
    }
  }

  /* ─────────────── آمار واقعی ─────────────── */
  function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = N(val);
  }

  function paintStats() {
    const s = state.stats || {};
    setText('d4StatTotal', Number(s.today_total || 0));
    setText('d4StatOk', Number(s.today_allowed || 0));
    setText('d4StatBad', Number(s.today_denied || 0));
    setText('d4StatUnreg', Number(s.today_unregistered || 0));
    let c1 = 0, c2 = 0;
    for (const e of state.history) {
      if (slotOfEvent(e) === 'B') c2 += 1; else c1 += 1;
    }
    setText('d4StatCam1', c1);
    setText('d4StatCam2', c2);
  }

  function setStats(s) {
    if (!s) return;
    state.stats = s;
    paintStats();
  }

  /* ─────────────── اعلان‌ها (از رویدادهای واقعی) ─────────────── */
  function renderNotif() {
    const list = document.getElementById('d4NotifList');
    const badge = document.getElementById('d4NotifCount');
    if (!list || !badge) return;
    const alerts = state.history.filter((e) => e.status === 0 || e.status === 2);
    if (alerts.length) {
      badge.textContent = N(alerts.length);
      badge.classList.remove('hidden');
    } else {
      badge.classList.add('hidden');
    }
    if (!alerts.length) {
      list.innerHTML = `<div class="d4-notif-empty">${esc(L('اعلان تازه‌ای نیست'))}</div>`;
      return;
    }
    list.innerHTML = alerts.slice(0, 6).map((e) => {
      const cls = statusCls(e.status);
      return `<div class="d4-notif-item">
        <span class="d4-status ${cls}">${esc(statusTxt(e.status, false))}</span>
        <b>${esc(e.plate_display || e.plate_key || '—')}</b>
        <small>${esc(typeof fmtClock === 'function' ? fmtClock(e.ts) : '')}</small>
      </div>`;
    }).join('');
  }

  function toggleNotif() {
    const list = document.getElementById('d4NotifList');
    if (!list) return;
    const show = list.classList.contains('hidden');
    list.classList.toggle('hidden', !show);
  }
  function closeNotif() {
    document.getElementById('d4NotifList')?.classList.add('hidden');
  }

  /* ─────────────── هدر: ساعت، وضعیت آنلاین ─────────────── */
  function tickClock(now) {
    const tEl = document.getElementById('d4ClockT');
    const dEl = document.getElementById('d4Date');
    const dt = now instanceof Date ? now : new Date();
    try {
      const en = typeof ezLang === 'function' && ezLang() === 'en';
      if (tEl) tEl.textContent = new Intl.DateTimeFormat(en ? 'en-GB' : 'fa-IR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(dt);
      if (dEl) dEl.textContent = new Intl.DateTimeFormat(en ? 'en-US' : 'fa-IR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(dt);
    } catch { /* بی‌صدا */ }
  }

  function setOnline(id, live) {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.toggle('on', !!live);
    const tx = el.querySelector('span');
    if (tx) tx.textContent = live ? L('آنلاین') : L('آفلاین');
  }

  function updateOnline() {
    const a = document.getElementById('ezLive');
    const at = document.getElementById('ezLiveTxt');
    const b = document.getElementById('ezLive2');
    const bt = document.getElementById('ezLiveTxt2');
    const liveA = !!(a && a.classList.contains('on') && at && at.textContent === L('زنده'));
    const liveB = !!(b && b.classList.contains('on') && bt && bt.textContent === L('زنده'));
    setOnline('d4OnlineA', liveA);
    setOnline('d4OnlineB', liveB);
  }

  function updateCamNames() {
    const a = document.getElementById('d4CamNameA');
    const b = document.getElementById('d4CamNameB');
    const ta = document.getElementById('ezCamTitle')?.textContent?.trim();
    const tb = document.getElementById('ezCamTitle2')?.textContent?.trim();
    if (a) a.textContent = ta || L('دوربین شماره یک');
    if (b) b.textContent = (tb && tb !== ta) ? tb : L('دوربین شماره دوم');
  }

  function updateSysStatus() {
    const box = document.getElementById('d4SysStatus');
    const tx = document.getElementById('d4SysTxt');
    if (!box || !tx) return;
    const h = state.health;
    const ok = !!(h && h.ok && !h.engineBad);
    box.classList.toggle('on', ok);
    box.classList.toggle('off', !ok);
    tx.textContent = ok ? L('آنلاین') : L('آفلاین');
  }

  function setHealth(ok, engineBad) {
    state.health = { ok: !!ok, engineBad: !!engineBad };
    updateSysStatus();
  }

  /* ─────────────── جابه‌جایی المان‌های واقعی دوربین بین دو چیدمان ─────────────── */
  function resumeVideos() {
    ['ezVideo', 'ezVideo2'].forEach((id) => {
      const v = document.getElementById(id);
      if (v && v.srcObject && v.paused) {
        try {
          const p = v.play();
          if (p && p.catch) p.catch(() => {});
        } catch { /* بی‌صدا */ }
      }
    });
  }

  function moveIn() {
    if (state.moved) return;
    const tileA = document.getElementById('ezTileA');
    const tileB = document.getElementById('ezTileB');
    const slotA = document.getElementById('d4SlotA');
    const slotB = document.getElementById('d4SlotB');
    if (slotA && tileA) slotA.appendChild(tileA);
    if (slotB && tileB) slotB.appendChild(tileB);
    const ctlA = document.getElementById('ezCtlA');
    const ctlB = document.getElementById('ezCtlB');
    const dctlA = document.getElementById('d4CtlA');
    const dctlB = document.getElementById('d4CtlB');
    if (dctlA && ctlA) dctlA.appendChild(ctlA);
    if (dctlB && ctlB) dctlB.appendChild(ctlB);
    const bar = document.getElementById('ezBarrier');
    const bslot = document.getElementById('d4BarrierSlot');
    if (bslot && bar) bslot.appendChild(bar);
    state.moved = true;
    resumeVideos();
  }

  function moveOut() {
    if (!state.moved) return;
    const cams = document.getElementById('ezCams');
    const tileA = document.getElementById('ezTileA');
    const tileB = document.getElementById('ezTileB');
    if (cams) {
      if (tileA) cams.appendChild(tileA);
      if (tileB) cams.appendChild(tileB);
    }
    const ctl = document.querySelector('.ez-controls');
    const hist = document.getElementById('ezHistBox');
    const ctlA = document.getElementById('ezCtlA');
    const ctlB = document.getElementById('ezCtlB');
    if (ctl && hist) {
      if (ctlA) ctl.insertBefore(ctlA, hist);
      if (ctlB) ctl.insertBefore(ctlB, hist);
    }
    const main = document.querySelector('.ez-main');
    const bar = document.getElementById('ezBarrier');
    if (main && bar) main.insertBefore(bar, ctl || null);
    state.moved = false;
    resumeVideos();
  }

  /* ─────────────── کلیک‌ها ─────────────── */
  function handleAct(act) {
    if (act === 'notif') { toggleNotif(); return; }
    closeNotif();
    if (act === 'settings') { EZAppearance.open(); return; }
    if (act === 'history') { ezSearchOpen(); return; }
    if (act === 'help') { EZAppearance.help(); return; }
    if (act === 'layout') { ezToggleLayout(); return; }
    if (act === 'full' || act === 'exit') { exitSimple(); return; }
  }

  function onClick(e) {
    const actEl = e.target.closest('[data-d4-act]');
    if (actEl) {
      e.preventDefault();
      handleAct(actEl.dataset.d4Act || '');
      return;
    }
    const frameEl = e.target.closest('[data-d4frame]');
    if (frameEl) {
      const f = frameEl.dataset.d4frame;
      if (f) showFrame(f);
    }
  }

  function onDocClick(e) {
    if (e.target.closest && e.target.closest('#d4Notif')) return;
    closeNotif();
  }

  /* ─────────────── همگام‌سازی با حالت انتخاب‌شده ─────────────── */
  function paintAll() {
    paintSlot('A');
    paintSlot('B');
    renderHistory();
    paintStats();
    renderNotif();
    updateSysStatus();
    updateOnline();
    updateCamNames();
  }

  function sync() {
    const wrap = document.getElementById('d4Wrap');
    if (!wrap) return;
    const on = document.body.classList.contains('ez-design4');
    wrap.classList.toggle('hidden', !on);
    if (on) {
      moveIn();
      paintAll();
      tickClock(new Date());
    } else {
      closeNotif();
      moveOut();
    }
  }

  function init() {
    if (state.inited) return;
    state.inited = true;
    const wrap = document.getElementById('d4Wrap');
    if (!wrap) return;
    wrap.addEventListener('click', onClick);
    document.addEventListener('click', onDocClick);
    paintAll();
    tickClock(new Date());
    clearInterval(tickTimer);
    tickTimer = setInterval(() => {
      if (!document.body.classList.contains('ez-design4')) return;
      tickClock(new Date());
      updateOnline();
      updateCamNames();
    }, 1000);
    sync();
  }

  return {
    init, sync, renderSlot, resetSlot, resetAll, updateOwnerPhoto,
    fillHistory, setStats, tickClock, setHealth, updateSysStatus,
  };
})();

window.EZD4 = EZD4;
