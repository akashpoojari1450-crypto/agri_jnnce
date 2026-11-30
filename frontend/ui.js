'use strict';
/* Shared helpers: state, API client, formatting, modal/toast, SVG charts, voice. No dependencies. */
const S = { cfg: null, token: localStorage.getItem('ac_token'), user: null, lang: localStorage.getItem('ac_lang') || 'en',
            view: null, es: null, unread: 0, chat: [], speakOn: false, open: null, mk: { crop: 'Tomato', market: 'Shivamogga', qty: 10 } };
const V = {}, ACT = {}, SUB = {}, CHG = {}, INP = {}, REFRESH = {};
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (n, d = 0) => Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: d });
const inr = (n, d = 0) => '₹' + num(n, d);
const when = (s) => { if (!s) return ''; const d = new Date(String(s).replace(' ', 'T') + 'Z'); return isNaN(d) ? s : d.toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }); };
const CROP_ICON = { Rice: '🌾', Wheat: '🌾', Tomato: '🍅', Onion: '🧅', Cotton: '☁️', Sugarcane: '🎋', Maize: '🌽', Potato: '🥔' };
const cropName = (c) => (EN['crop_' + c] ? t('crop_' + c) : c);
const sign = (n) => (n > 0 ? '+' : '') + num(n, 1) + '%';
const debounce = (fn, ms = 400) => { let h; return (...a) => { clearTimeout(h); h = setTimeout(() => fn(...a), ms); }; };

async function api(path, { method = 'GET', body } = {}) {
  const r = await fetch('/api' + path, { method, headers: { 'Content-Type': 'application/json', ...(S.token ? { Authorization: 'Bearer ' + S.token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  let d = {};
  try { d = await r.json(); } catch (_) { /* empty body */ }
  if (r.status === 401 && S.token) { logout(); throw new Error(d.error || 'Session expired'); }
  if (!r.ok) { const e = new Error(d.error || 'Request failed'); e.data = d; e.status = r.status; throw e; }
  return d;
}

function toast(msg, kind = '') {
  let box = $('#toasts');
  if (!box) { box = document.createElement('div'); box.id = 'toasts'; box.setAttribute('aria-live', 'polite'); document.body.appendChild(box); }
  const el = document.createElement('div');
  el.className = 'toast k-' + kind; el.textContent = msg; box.appendChild(el);
  while (box.children.length > 3) box.firstElementChild.remove();   // never bury the screen in toasts
  setTimeout(() => el.remove(), 4500);
}

function modal(html, cls = '', stack = false) {
  if (!stack) closeModal();
  const o = document.createElement('div');
  o.className = 'overlay' + (stack ? ' stacked' : '');
  o.innerHTML = `<div class="modal ${cls}" role="dialog" aria-modal="true"><button class="x" data-act="close" aria-label="Close">×</button>${html}</div>`;
  o.addEventListener('mousedown', (e) => { if (e.target === o) closeTop(); });
  document.body.appendChild(o);
  return o.firstElementChild;
}
/* close only the top-most dialog (a payment dialog stacked over a listing leaves the listing open) */
function closeTop() {
  const all = $$('.overlay:not(.confirm)'); const last = all[all.length - 1];
  if (!last) return;
  if (last.querySelector('#lhead')) S.open = null;
  last.remove();
}
const topModal = () => $$('.overlay:not(.confirm) .modal').pop();
function closeModal() { $$('.overlay:not(.confirm)').forEach((o) => o.remove()); S.open = null; }
function confirmBox(msg, okLabel = 'Confirm') {
  return new Promise((res) => {
    const o = document.createElement('div');
    o.className = 'overlay confirm';
    o.innerHTML = `<div class="modal narrow" role="alertdialog"><p>${esc(msg)}</p><div class="row end"><button class="btn ghost" data-v="0">Cancel</button><button class="btn primary" data-v="1">${esc(okLabel)}</button></div></div>`;
    o.addEventListener('click', (e) => { const b = e.target.closest('[data-v]'); if (b) { o.remove(); res(b.dataset.v === '1'); } });
    document.body.appendChild(o);
    $('[data-v="1"]', o).focus();
  });
}

/* ---- tiny SVG line chart: series = [{color, dash, points:[{x,y}]}] */
function lineChart(series, { w = 640, h = 220, xl = [], label = 'chart' } = {}) {
  const pts = series.flatMap((s) => s.points);
  if (!pts.length) return '<p class="muted">No data</p>';
  let x0 = Math.min(...pts.map((p) => p.x)), x1 = Math.max(...pts.map((p) => p.x));
  let y0 = Math.min(...pts.map((p) => p.y)), y1 = Math.max(...pts.map((p) => p.y));
  const pad = (y1 - y0) * 0.12 || 1; y0 -= pad; y1 += pad;
  const L = 54, R = 10, T = 10, B = 24;
  const X = (x) => L + (x - x0) / (x1 - x0 || 1) * (w - L - R);
  const Y = (y) => T + (1 - (y - y0) / (y1 - y0)) * (h - T - B);
  let g = '';
  for (let i = 0; i <= 3; i++) {
    const v = y0 + (y1 - y0) * i / 3, y = Y(v);
    g += `<line x1="${L}" x2="${w - R}" y1="${y}" y2="${y}" class="gl"/><text x="${L - 6}" y="${y + 4}" text-anchor="end" class="ax">${num(v)}</text>`;
  }
  const paths = series.map((s) => `<path d="${s.points.map((p, i) => (i ? 'L' : 'M') + X(p.x).toFixed(1) + ' ' + Y(p.y).toFixed(1)).join(' ')}" fill="none" stroke="${s.color}" stroke-width="2.2" ${s.dash ? 'stroke-dasharray="6 4"' : ''} stroke-linejoin="round"/>`).join('');
  const dots = series.map((s) => (s.dots ? s.points.map((p) => `<circle cx="${X(p.x)}" cy="${Y(p.y)}" r="3.5" fill="${s.color}"/>`).join('') : '')).join('');
  const xs = xl.map((l, i) => `<text x="${X(l.x)}" y="${h - 6}" text-anchor="${i === 0 ? 'start' : i === xl.length - 1 ? 'end' : 'middle'}" class="ax">${esc(l.label)}</text>`).join('');
  return `<svg viewBox="0 0 ${w} ${h}" class="chart" role="img" aria-label="${esc(label)}">${g}${paths}${dots}${xs}</svg>`;
}

/* ---- voice (browser Web Speech API; quality for Indian languages depends on browser/OS) */
const speechLang = () => ((S.cfg?.languages || []).find((l) => l.code === S.lang) || {}).speech || 'en-IN';
function listen(onText, btn) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { toast('Voice input is not supported in this browser. Try Chrome or Edge.', 'warn'); return; }
  const r = new SR();
  r.lang = speechLang(); r.interimResults = false; r.maxAlternatives = 1;
  btn?.classList.add('rec');
  r.onresult = (e) => onText(e.results[0][0].transcript);
  r.onerror = (e) => toast(e.error === 'not-allowed' ? 'Microphone permission is blocked.' : 'Could not hear you. Please try again.', 'warn');
  r.onend = () => btn?.classList.remove('rec');
  r.start();
}
function speak(text) {
  if (!('speechSynthesis' in window) || !text) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = speechLang();
  speechSynthesis.cancel(); speechSynthesis.speak(u);
}

/* ---- image -> resized JPEG data URL (keeps uploads small) */
function fileToDataURL(file, max = 1024) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onerror = rej;
    fr.onload = () => {
      const img = new Image();
      img.onerror = rej;
      img.onload = () => {
        const k = Math.min(1, max / Math.max(img.width, img.height));
        const c = document.createElement('canvas'); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        res(c.toDataURL('image/jpeg', 0.8));
      };
      img.src = fr.result;
    };
    fr.readAsDataURL(file);
  });
}
