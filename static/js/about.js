/* ═══════════════════════════════════════════════════════════════════════════
   About Us — shared editorial contact experience
   The full dashboard keeps its semantic markup in index.html; simple mode
   mounts the same template into its dialog. One delegated listener per root
   is removed whenever the view is rerendered or closed.
   ═══════════════════════════════════════════════════════════════════════════ */
'use strict';

const ABOUT_CHANNELS = Object.freeze([
  {
    key: 'email', label: 'ایمیل', value: 'iliamoj069@gmail.com',
    href: 'mailto:iliamoj069@gmail.com', action: 'ارسال ایمیل', icon: 'mail',
  },
  {
    key: 'phone', label: 'شماره تماس', value: '09197288155',
    href: 'tel:09197288155', action: 'تماس تلفنی', icon: 'phone',
  },
  {
    key: 'telegram', label: 'تلگرام', value: '@uhm_009',
    href: 'https://t.me/uhm_009', action: 'باز کردن تلگرام', icon: 'telegram', external: true,
  },
]);

const aboutBindings = new Map();

function aboutText(value) {
  return typeof tr === 'function' ? tr(value) : value;
}

function aboutIcon(name) {
  const icons = {
    mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    phone: '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.79 19.79 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/>',
    telegram: '<path d="m22 2-7 20-4-9-9-4 20-7Z"/><path d="M22 2 11 13"/>',
    copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    arrow: '<path d="M19 12H5m6-6-6 6 6 6"/>',
  };
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] || icons.copy}</svg>`;
}

function aboutArt() {
  return `<div class="about-hero-art" aria-hidden="true">
    <svg viewBox="0 0 360 300" fill="none">
      <circle class="about-orbit about-orbit-a" cx="180" cy="150" r="108"/>
      <circle class="about-orbit about-orbit-b" cx="180" cy="150" r="88"/>
      <circle class="about-orbit about-orbit-c" cx="180" cy="150" r="70"/>
      <path class="about-orbit-line" d="M38 150h284M180 18v264"/>
      <path class="about-orbit-path" d="m68 238 224-176M68 62l224 176"/>
      <circle class="about-art-node" cx="180" cy="42" r="5"/>
      <circle class="about-art-node" cx="288" cy="150" r="5"/>
      <circle class="about-art-node" cx="180" cy="258" r="5"/>
      <circle class="about-art-node" cx="72" cy="150" r="5"/>
    </svg>
    <span class="about-art-center"></span>
    <span class="about-art-spark about-art-spark-a"></span>
    <span class="about-art-spark about-art-spark-b"></span>
  </div>`;
}

function aboutCard(channel, index) {
  const label = esc(aboutText(channel.label));
  const action = esc(aboutText(channel.action));
  const external = channel.external ? ' target="_blank" rel="noopener noreferrer"' : '';
  const copyLabel = esc(aboutText('کپی') + ' ' + aboutText(channel.label));
  return `<article class="about-contact-card about-contact-${channel.key}" data-channel="${channel.key}">
    <div class="about-card-head">
      <span class="about-channel-icon about-channel-${channel.key}" aria-hidden="true">${aboutIcon(channel.icon)}</span>
      <span class="about-channel-label">${label}</span>
      <span class="about-card-number" dir="ltr" aria-hidden="true">0${index + 1}</span>
    </div>
    <a class="about-contact-link" href="${channel.href}"${external}>
      <span class="about-contact-value" dir="ltr">${esc(channel.value)}</span>
      <span class="about-contact-open">${action}${aboutIcon('arrow')}</span>
    </a>
    <div class="about-card-footer">
      <span class="about-card-rule" aria-hidden="true"></span>
      <button class="about-copy-button" type="button" data-about-copy data-copy-value="${esc(channel.value)}" aria-label="${copyLabel}">
        <span class="about-copy-icon" aria-hidden="true">${aboutIcon('copy')}</span>
        <span class="about-copy-label">${esc(aboutText('کپی'))}</span>
      </button>
    </div>
    <span class="about-copy-status" role="status" aria-live="polite"></span>
  </article>`;
}

function aboutTemplate(dialog = false) {
  const titleId = dialog ? 'apAboutTitle' : 'aboutTitle';
  const content = `<header class="about-hero">
    <div class="about-hero-glow" aria-hidden="true"></div>
    <div class="about-hero-copy">
      <div class="about-eyebrow"><span aria-hidden="true"></span>${esc(aboutText('درباره ما'))}</div>
      <h2 class="about-title" id="${titleId}">${esc(aboutText('با ما در ارتباط باشید'))}</h2>
      <p class="about-description">${esc(aboutText('برای هماهنگی، پرسش یا راهنمایی، از یکی از راه‌های ارتباطی زیر با ما در تماس باشید.'))}</p>
      <div class="about-hero-channels" aria-label="${esc(aboutText('راه‌های ارتباطی'))}">
        <span>${esc(aboutText('ایمیل'))}</span><i aria-hidden="true"></i>
        <span>${esc(aboutText('شماره تماس'))}</span><i aria-hidden="true"></i>
        <span>${esc(aboutText('تلگرام'))}</span>
      </div>
    </div>
    ${aboutArt()}
  </header>
  <section class="about-contact-section" aria-labelledby="${dialog ? 'apAboutTitle' : 'aboutTitle'}">
    <div class="about-contact-head"><h3>${esc(aboutText('راه‌های ارتباطی'))}</h3><span aria-hidden="true"></span></div>
    <div class="about-contact-grid">${ABOUT_CHANNELS.map(aboutCard).join('')}</div>
  </section>`;
  if (!dialog) return content;
  return `<button class="ap-close about-dialog-close" id="apAboutClose" type="button" data-about-close aria-label="${esc(aboutText('بستن'))}">✕</button>
    <div class="about-dialog-body" id="apAboutBody">${content}</div>`;
}

function aboutResetButton(button) {
  if (!button || !button.isConnected) return;
  const card = button.closest('.about-contact-card');
  const channel = ABOUT_CHANNELS.find((item) => item.key === card?.dataset.channel);
  const label = button.querySelector('.about-copy-label');
  const icon = button.querySelector('.about-copy-icon');
  if (label) label.textContent = aboutText('کپی');
  if (icon) icon.innerHTML = aboutIcon('copy');
  button.classList.remove('is-copied', 'is-error');
  button.removeAttribute('aria-busy');
  button.setAttribute('aria-label', aboutText('کپی') + (channel ? ' ' + aboutText(channel.label) : ''));
}

function aboutResetFeedback(state) {
  if (state.timer) {
    clearTimeout(state.timer);
    state.timer = null;
  }
  aboutResetButton(state.button);
  state.button = null;
  state.root.querySelectorAll('.about-copy-status').forEach((status) => { status.textContent = ''; });
}

async function aboutWriteClipboard(value) {
  let area = null;
  const previous = document.activeElement;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(value);
        return true;
      } catch { /* use the selection fallback below */ }
    }
    area = document.createElement('textarea');
    area.value = value;
    area.setAttribute('readonly', '');
    area.style.cssText = 'position:fixed;top:0;left:-9999px;width:1px;height:1px;opacity:0;';
    document.body.appendChild(area);
    area.focus();
    area.select();
    return !!(document.execCommand && document.execCommand('copy'));
  } catch {
    return false;
  } finally {
    if (area) {
      try { area.remove(); } catch { /* the node may already be gone */ }
    }
    if (previous && typeof previous.focus === 'function') {
      try { previous.focus({ preventScroll: true }); } catch {
        try { previous.focus(); } catch { /* focus restoration is best-effort */ }
      }
    }
  }
}

async function aboutCopy(button, state) {
  if (state.busyButton) return;
  aboutResetFeedback(state);
  const card = button.closest('.about-contact-card');
  const channel = ABOUT_CHANNELS.find((item) => item.key === card?.dataset.channel);
  const value = button.dataset.copyValue || card?.querySelector('.about-contact-value')?.textContent.trim() || '';
  const status = card?.querySelector('.about-copy-status');
  state.busyButton = button;
  button.setAttribute('aria-busy', 'true');
  const copied = await aboutWriteClipboard(value);
  if (aboutBindings.get(state.root) !== state || !button.isConnected) return;
  state.busyButton = null;
  button.removeAttribute('aria-busy');
  state.button = button;
  const label = button.querySelector('.about-copy-label');
  const icon = button.querySelector('.about-copy-icon');
  if (label) label.textContent = aboutText(copied ? 'کپی شد' : 'کپی نشد');
  if (icon) icon.innerHTML = aboutIcon(copied ? 'check' : 'copy');
  button.classList.toggle('is-copied', copied);
  button.classList.toggle('is-error', !copied);
  const channelLabel = channel ? aboutText(channel.label) : '';
  button.setAttribute('aria-label', channelLabel + ' — ' + aboutText(copied ? 'کپی شد' : 'کپی نشد'));
  if (status) status.textContent = (channelLabel ? channelLabel + ' — ' : '') + aboutText(copied ? 'کپی شد' : 'کپی نشد');
  if (typeof toast === 'function') {
    try { toast(aboutText(copied ? 'کپی شد' : 'کپی نشد — دستی انتخاب کنید'), copied ? 'ok' : 'err'); } catch { /* inline feedback is sufficient */ }
  }
  state.timer = setTimeout(() => aboutResetFeedback(state), 1900);
}

function aboutOnClick(event, state) {
  const target = event.target;
  if (!target || typeof target.closest !== 'function') return;
  const close = target.closest('[data-about-close]');
  if (close && state.root.contains(close)) {
    event.preventDefault();
    if (typeof state.options.onClose === 'function') state.options.onClose();
    return;
  }
  const button = target.closest('[data-about-copy]');
  if (!button || !state.root.contains(button)) return;
  event.preventDefault();
  aboutCopy(button, state);
}

function aboutOnKeydown(event, state) {
  if (!state.options.dialog) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    if (typeof state.options.onClose === 'function') state.options.onClose();
    return;
  }
  if (event.key !== 'Tab') return;
  const items = [...state.root.querySelectorAll('a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])')]
    .filter((item) => item.getClientRects().length > 0);
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement;
  if (event.shiftKey && (active === first || !state.root.contains(active))) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && (active === last || !state.root.contains(active))) {
    event.preventDefault(); first.focus();
  }
}

function aboutCleanup(root) {
  const state = aboutBindings.get(root);
  if (!state) return;
  state.listeners.forEach(([type, listener]) => root.removeEventListener(type, listener));
  if (state.timer) clearTimeout(state.timer);
  aboutBindings.delete(root);
}

function aboutBind(root, options = {}) {
  if (!root) return;
  aboutCleanup(root);
  const state = { root, options, listeners: [], timer: null, button: null, busyButton: null };
  aboutBindings.set(root, state);
  const click = (event) => aboutOnClick(event, state);
  const keydown = (event) => aboutOnKeydown(event, state);
  root.addEventListener('click', click);
  root.addEventListener('keydown', keydown);
  state.listeners.push(['click', click], ['keydown', keydown]);
}

function aboutMount(root, options = {}) {
  if (!root) return;
  aboutCleanup(root);
  root.innerHTML = aboutTemplate(options.dialog === true);
  aboutBind(root, options);
}

function aboutDestroy() {
  [...aboutBindings.keys()].forEach(aboutCleanup);
}

function aboutPageHide(event) {
  if (!event.persisted) aboutDestroy();
}

function aboutMountFull() {
  const root = document.querySelector('#aboutExperience');
  if (root) aboutBind(root, { dialog: false });
}

const AboutContacts = Object.freeze({
  mount: aboutMount,
  bind: aboutBind,
  cleanup: aboutCleanup,
  destroy: aboutDestroy,
  template: aboutTemplate,
});
window.AboutContacts = AboutContacts;

document.addEventListener('DOMContentLoaded', aboutMountFull);
window.addEventListener('pagehide', aboutPageHide);
