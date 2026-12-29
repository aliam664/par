/* ═══════════════════════════════════════════════════════════════════════════
   پارکینگ هوشمند — design3.js (فقط حالت ساده /easy.html)
   حالت سوم طراحی: داشبورد تیرهٔ شیشه‌ای (Glassmorphism) با نوار بالا، نوار کناری،
   دو پنل دوربین با پلاک/مالک/وضعیت، سه کارت آمار و جدول تاریخچهٔ تردد.
   همهٔ داده‌ها از همان APIها و پایگاه دادهٔ برنامه می‌آیند؛ هیچ دادهٔ نمایشی نیست.
   برای حالت‌های اول و دوم هیچ تغییری ایجاد نمی‌کند (فقط وقتی body.ez-design3 فعال است).
   ═══════════════════════════════════════════════════════════════════════════ */
'use strict';

const EZD3 = (() => {
  const state = {
    inited: false,
    moved: false,
    live: { A: false, B: false },
    shown: { A: null, B: null },
    history: [],
    stats: null,
    sort: { key: 'time', dir: 'desc' },
    health: null,
  };
  let tickTimer = null;

  const SVG_USER = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/></svg>';
  const SVG_PHONE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/></svg>';
  const SVG_CLOCK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>';
  const SVG_CAR = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 17h14M4 17l1.6-5.2A2 2 0 0 1 7.5 10h9a2 2 0 0 1 1.9 1.8L20 17"/><path d="M3 17h18v2a1 1 0 0 1-1 1h-1a1 1 0 0 1-1-1v-1H6v1a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-2z"/></svg>';

  function d3Lang() { return typeof ezLang === 'function' ? ezLang() : 'fa'; }

  function normalizeLive(out) {
    const d = out && out.decision;
    if (!d) return null;
    const r = d.resident || {};
    const conf = typeof out.plate_conf === 'number' && out.plate_conf > 0
      ? out.plate_conf
      : (out.read && typeof out.read.score === 'number' ? out.read.score : null);
    return {
      plate: d.plate || out.plate || d.key || '',
      ptype: out.plate_type || (out.grammar && out.grammar.type) || '',
      conf,
      status: typeof d.status === 'number' ? d.status : null,
      direction: d.direction || '',
      ownerName: String(r.full_name || r.name || out.owner_name || '').trim(),
      unit: String(r.unit || '').trim(),
      phone: String(r.phone || '').trim(),
      photo: String(r.photo || out.owner_photo || '').trim(),
      permitStatus: '',
      permitKind: '',
      pending: false,
    };
  }

  function normalizeEvent(e) {
    if (!e) return null;
    const conf = typeof e.confidence === 'number' && e.confidence > 0 ? e.confidence : null;
    return {
      plate: e.plate_display || e.plate_key || e.display || '',
      ptype: e.plate_type || '',
      conf,
      status: typeof e.status === 'number' ? e.status : null,
      direction: e.direction || '',
      ownerName: String(e.owner_name || '').trim(),
      unit: String(e.unit || '').trim(),
      phone: String(e.owner_phone || e.resident_phone || '').trim(),
      photo: String(e.resident_photo || '').trim(),
      permitStatus: e.permit_status || '',
      permitKind: e.permit_kind || '',
      pending: false,
    };
  }

  /* ─────────────── رندر کارت نتیجهٔ هر دوربین ─────────────── */
  function plateCardHtml(d) {
    if (!d || !d.plate) {
      return `<div class="d3-plate d3-plate-empty"><span>${esc(tr('در انتظار پلاک…'))}</span></div>`;
    }
    const ty = plateTypeFromLetter(d.plate, d.ptype);
    return `<div class="d3-plate">${plateWidgetHtml(d.plate, { type: ty })}</div>`;
  }

  function confHtml(d) {
    if (d && d.pending) return `<div class="d3-conf d3-conf-wait">${esc(tr('در حال تشخیص…'))}</div>`;
    if (!d || d.conf == null || !isFinite(d.conf)) return `<div class="d3-conf d3-conf-wait">${esc(tr('در حال تشخیص…'))}</div>`;
    const pct = Math.max(0, Math.min(100, Math.round(Number(d.conf) * 100)));
    return `<div class="d3-conf"><span class="d3-conf-ok" aria-hidden="true">✓</span><span>${esc(tr('تأیید تشخیص'))} · ${esc(tr('اطمینان'))} ${ezNum(pct)}٪</span></div>`;
  }

  function verdictHtml(d) {
    if (!d || d.pending || d.status == null) {
      const waiting = d && d.pending;
      return `<div class="d3-verdict idle">
        <span class="d3-vic" aria-hidden="true">${waiting ? '◌' : SVG_CLOCK}</span>
        <span class="d3-vtx"><b>${esc(waiting ? tr('در حال تأیید…') : tr('در انتظار خودرو'))}</b><small>${esc(waiting ? '' : tr('دوربین آماده است'))}</small></span>
      </div>`;
    }
    const st = d.status;
    const allowed = st === 1;
    const denied = st === 0;
    const cls = allowed ? 'ok' : denied ? 'bad' : 'warn';
    const icon = allowed ? '✓' : denied ? '✕' : '!';
    const title = allowed ? tr('مجاز') : denied ? tr('غیرمجاز') : tr('ثبت‌نشده');
    let sub = '';
    if (allowed) {
      sub = d.direction === 'exit' ? tr('خروج موفق') : d.direction === 'entry' ? tr('ورود موفق') : '';
    } else if (denied) {
      sub = d.direction === 'exit' ? tr('خروج ناموفق') : d.direction === 'entry' ? tr('ورود ناموفق') : tr('تردد غیرمجاز');
    } else {
      sub = tr('ثبت‌نشده در سامانه');
    }
    return `<div class="d3-verdict ${cls}">
      <span class="d3-vic" aria-hidden="true">${icon}</span>
      <span class="d3-vtx"><b>${esc(title)}</b><small>${esc(sub)}</small></span>
    </div>`;
  }

  function ownerHtml(d) {
    const photoRaw = d && d.photo ? String(d.photo).trim() : '';
    const url = photoRaw
      ? (/^\/photos\//.test(photoRaw) ? photoRaw : photoUrl(photoRaw) + '?role=staff')
      : '';
    const name = d && d.ownerName ? esc(d.ownerName) : '—';
    const unit = d && d.unit ? esc(d.unit) : '';
    const phone = d && d.phone ? esc(ezNum(d.phone)) : '—';
    const img = url
      ? `<img src="${esc(url)}" alt="${esc(tr('تصویر مالک خودرو'))}" loading="lazy">`
      : `<span class="d3-ph-ic" aria-hidden="true">${SVG_USER}</span><small>${esc(tr('بدون عکس'))}</small>`;
    return `<div class="d3-owner-block">
      <div class="d3-owner-tx">
        <small>${esc(tr('مالک خودرو'))}</small>
        <b class="d3-owner-name">${name}</b>
        ${unit ? `<span class="d3-owner-unit">${unit}</span>` : ''}
        <span class="d3-owner-phone"><i aria-hidden="true">${SVG_PHONE}</i><span class="num">${phone}</span></span>
      </div>
      <div class="d3-owner-photo${url ? '' : ' noimg'}">${img}</div>
    </div>`;
  }

  function resultHtml(d) {
    return `<div class="d3-status-col">
        ${plateCardHtml(d)}
        ${confHtml(d)}
        ${verdictHtml(d)}
      </div>
      ${ownerHtml(d)}`;
  }

  function paintSlot(slot) {
    const el = document.getElementById(slot === 'B' ? 'd3ResB' : 'd3ResA');
    if (!el) return;
    el.innerHTML = resultHtml(state.shown[slot] || null);
  }

  function renderSlot(slot, out) {
    if (slot !== 'A' && slot !== 'B') return;
    if (out && out.decision) {
      state.live[slot] = true;
      state.shown[slot] = normalizeLive(out);
      paintSlot(slot);
      return;
    }
    if (state.live[slot]) return;
    const plate = out && (out.plate || out.canonical) ? (out.plate || out.canonical) : '';
    if (plate) {
      state.shown[slot] = {
        plate, ptype: out.plate_type || (out.grammar && out.grammar.type) || '',
        conf: typeof out.plate_conf === 'number' ? out.plate_conf : null,
        status: null, direction: '', ownerName: '', unit: '', phone: '', photo: '',
        permitStatus: '', permitKind: '', pending: true,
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
      if (!plate || d.plate === plate || !d.photo) {
        d.photo = photo;
        paintSlot(slot);
      }
    }
  }

  /* ─────────────── تاریخچهٔ تردد ─────────────── */
  function permitLabel(e) {
    const ps = (e && e.permit_status) || '';
    if (!ps) return '—';
    const kind = (e && e.permit_kind) || '';
    return kind ? `${tr(ps)} (${tr(kind)})` : tr(ps);
  }

  function permitCls(ps) {
    if (ps === 'فعال') return 'ok';
    if (ps === 'مسدود' || ps === 'غیرفعال') return 'bad';
    if (ps === 'منقضی') return 'warn';
    return 'muted';
  }

  function sortRows() {
    const key = state.sort.key;
    const dir = state.sort.dir === 'asc' ? 1 : -1;
    const val = (e) => {
      switch (key) {
        case 'idx': return Number(e.id || 0);
        case 'time': return String(e.ts || '');
        case 'dir': return String(e.direction || '');
        case 'plate': return String(e.plate_display || e.plate_key || '');
        case 'owner': return String(e.owner_name || '');
        case 'permit': return String(e.permit_status || '');
        default: return String(e.ts || '');
      }
    };
    return state.history.slice().sort((a, b) => {
      const va = val(a);
      const vb = val(b);
      if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * dir;
      return String(va).localeCompare(String(vb), 'fa') * dir;
    });
  }

  function renderHistory() {
    const body = document.getElementById('d3HistBody');
    if (!body) return;
    const table = body.closest('.d3-table');
    if (table) {
      table.querySelectorAll('th[data-d3-sort]').forEach((th) => {
        const on = th.dataset.d3Sort === state.sort.key;
        th.classList.toggle('sorted', on);
        th.dataset.dir = on ? state.sort.dir : '';
      });
    }
    const rows = sortRows();
    if (!rows.length) {
      body.innerHTML = `<tr><td colspan="7" class="d3-empty">${esc(tr('فعلاً ترددی ثبت نشده است'))}</td></tr>`;
      return;
    }
    body.innerHTML = rows.map((e, i) => {
      const time = fmtClock(e.ts);
      const title = ezFmtTime(e.ts);
      const dirTxt = e.direction === 'exit' ? tr('خروجی') : e.direction === 'entry' ? tr('ورودی') : '—';
      const dirCls = e.direction === 'exit' ? 'out' : 'in';
      const ps = e.permit_status || '';
      const frame = e.frame ? frameUrl(e.frame) : '';
      return `<tr class="d3-row">
        <td class="d3-c-idx num">${ezNum(i + 1)}</td>
        <td class="d3-c-time num" title="${esc(title)}">${esc(time)}</td>
        <td><span class="d3-dir ${dirCls}">${esc(dirTxt)}</span></td>
        <td class="d3-c-plate num">${esc(e.plate_display || e.plate_key || '—')}</td>
        <td class="d3-c-owner">${esc(e.owner_name || '—')}</td>
        <td><span class="d3-permit ${permitCls(ps)}">${esc(permitLabel(e))}</span></td>
        <td>${frame
          ? `<button type="button" class="d3-thumb" data-d3frame="${esc(frame)}" title="${esc(tr('مشاهده تصویر'))}" aria-label="${esc(tr('مشاهده تصویر'))}"><img src="${esc(frame)}" alt="" loading="lazy"></button>`
          : '<span class="d3-noimg-cell">—</span>'}</td>
      </tr>`;
    }).join('');
  }

  function fillHistory(rows) {
    state.history = Array.isArray(rows) ? rows : [];
    renderHistory();
    paintStats();
    const byTime = state.history.slice().sort((a, b) => String(b.ts || '').localeCompare(String(a.ts || '')));
    for (const slot of ['A', 'B']) {
      if (state.live[slot]) continue;
      const want = slot === 'A' ? 'exit' : 'entry';
      const ev = byTime.find((e) => e.direction === want);
      if (!ev) continue;
      if (state.shown[slot] && state.shown[slot].eid === ev.id) continue;
      const n = normalizeEvent(ev);
      n.eid = ev.id;
      state.shown[slot] = n;
      paintSlot(slot);
    }
  }

  /* ─────────────── آمار پایین صفحه ─────────────── */
  function hmTime(ts) {
    const d = new Date(String(ts || '').replace(' ', 'T'));
    if (isNaN(d)) return '—';
    const p = (n) => ezNum(String(n).padStart(2, '0'));
    return `${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function paintStats() {
    const tot = document.getElementById('d3StatTotal');
    const ok = document.getElementById('d3StatAllowed');
    const last = document.getElementById('d3StatLast');
    if (tot && state.stats) tot.textContent = ezNum(Number(state.stats.today_total || 0));
    if (ok && state.stats) ok.textContent = ezNum(Number(state.stats.today_allowed || 0));
    if (last) last.textContent = state.history.length ? hmTime(state.history[0].ts) : '—';
  }

  function setStats(s) {
    if (!s) return;
    state.stats = s;
    paintStats();
  }

  /* ─────────────── نوار بالا: ساعت، تاریخ، وضعیت، آنلاین ─────────────── */
  function tickClock(now) {
    const tEl = document.getElementById('d3ClockT');
    const dEl = document.getElementById('d3Date');
    const dt = now instanceof Date ? now : new Date();
    try {
      const en = d3Lang() === 'en';
      if (tEl) tEl.textContent = new Intl.DateTimeFormat(en ? 'en-GB' : 'fa-IR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(dt);
      if (dEl) dEl.textContent = new Intl.DateTimeFormat(en ? 'en-US' : 'fa-IR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(dt);
    } catch { /* بی‌صدا */ }
  }

  function setOnline(id, live) {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.toggle('on', !!live);
    const tx = el.querySelector('span');
    if (tx) tx.textContent = live ? tr('آنلاین') : tr('آفلاین');
  }

  function updateOnline() {
    const a = document.getElementById('ezLive');
    const at = document.getElementById('ezLiveTxt');
    const b = document.getElementById('ezLive2');
    const bt = document.getElementById('ezLiveTxt2');
    const liveA = !!(a && a.classList.contains('on') && at && at.textContent === tr('زنده'));
    const liveB = !!(b && b.classList.contains('on') && bt && bt.textContent === tr('زنده'));
    setOnline('d3OnlineA', liveA);
    setOnline('d3OnlineB', liveB);
  }

  function updateSysStatus() {
    const box = document.getElementById('d3SysStatus');
    const tx = document.getElementById('d3SysTxt');
    if (!box || !tx) return;
    const h = state.health;
    const ok = !!(h && h.ok && !h.engineBad);
    box.classList.toggle('on', ok);
    box.classList.toggle('off', !ok);
    tx.textContent = ok ? tr('سامانه فعال') : tr('سامانه غیرفعال');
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
    const slotA = document.getElementById('d3SlotA');
    const slotB = document.getElementById('d3SlotB');
    if (slotA && tileA) slotA.appendChild(tileA);
    if (slotB && tileB) slotB.appendChild(tileB);
    const ctlA = document.getElementById('ezCtlA');
    const ctlB = document.getElementById('ezCtlB');
    const dctlA = document.getElementById('d3CtlA');
    const dctlB = document.getElementById('d3CtlB');
    if (dctlA && ctlA) dctlA.appendChild(ctlA);
    if (dctlB && ctlB) dctlB.appendChild(ctlB);
    const bar = document.getElementById('ezBarrier');
    const bslot = document.getElementById('d3BarrierSlot');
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

  /* ─────────────── منو و دکمه‌ها ─────────────── */
  function closeMenu() {
    const m = document.getElementById('d3UserMenu');
    if (m) m.classList.add('hidden');
    document.getElementById('d3UserBtn')?.classList.remove('open');
  }

  function handleAct(act) {
    if (act === 'usermenu') {
      const m = document.getElementById('d3UserMenu');
      if (!m) return;
      const show = m.classList.contains('hidden');
      m.classList.toggle('hidden', !show);
      document.getElementById('d3UserBtn')?.classList.toggle('open', show);
      return;
    }
    closeMenu();
    if (act === 'settings') { EZAppearance.open(); return; }
    if (act === 'history') { ezSearchOpen(); return; }
    if (act === 'help') { EZAppearance.help(); return; }
    if (act === 'layout') { ezToggleLayout(); return; }
    if (act === 'full' || act === 'exit') { exitSimple(); return; }
    if (act === 'dash') {
      EZAppearance.close();
      EZAppearance.helpClose();
      ezSearchClose();
      ezAboutClose();
      document.querySelector('.d3-main')?.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
  }

  function sortBy(key) {
    if (!key) return;
    if (state.sort.key === key) {
      state.sort.dir = state.sort.dir === 'asc' ? 'desc' : 'asc';
    } else {
      state.sort.key = key;
      state.sort.dir = key === 'time' ? 'desc' : 'asc';
    }
    renderHistory();
  }

  function onClick(e) {
    const actEl = e.target.closest('[data-d3-act]');
    if (actEl) {
      e.preventDefault();
      handleAct(actEl.dataset.d3Act || '');
      return;
    }
    const frameEl = e.target.closest('[data-d3frame]');
    if (frameEl) {
      const f = frameEl.dataset.d3frame;
      if (f) showFrame(f);
      return;
    }
    const th = e.target.closest('th[data-d3-sort]');
    if (th) sortBy(th.dataset.d3Sort || '');
  }

  function onDocClick(e) {
    if (e.target.closest && e.target.closest('#d3User')) return;
    closeMenu();
  }

  /* ─────────────── همگام‌سازی با حالت انتخاب‌شده ─────────────── */
  function paintAll() {
    paintSlot('A');
    paintSlot('B');
    renderHistory();
    paintStats();
    updateSysStatus();
    updateOnline();
  }

  function sync() {
    const wrap = document.getElementById('d3Wrap');
    if (!wrap) return;
    const on = document.body.classList.contains('ez-design3');
    wrap.classList.toggle('hidden', !on);
    if (on) {
      moveIn();
      paintAll();
      tickClock(new Date());
    } else {
      closeMenu();
      moveOut();
    }
  }

  function init() {
    if (state.inited) return;
    state.inited = true;
    const wrap = document.getElementById('d3Wrap');
    if (!wrap) return;
    wrap.addEventListener('click', onClick);
    document.addEventListener('click', onDocClick);
    paintSlot('A');
    paintSlot('B');
    renderHistory();
    paintStats();
    tickClock(new Date());
    updateSysStatus();
    updateOnline();
    clearInterval(tickTimer);
    tickTimer = setInterval(() => {
      if (!document.body.classList.contains('ez-design3')) return;
      tickClock(new Date());
      updateOnline();
    }, 1000);
    sync();
  }

  return {
    init, sync, renderSlot, resetSlot, resetAll, updateOwnerPhoto,
    fillHistory, setStats, tickClock, setHealth, updateSysStatus,
  };
})();

window.EZD3 = EZD3;
