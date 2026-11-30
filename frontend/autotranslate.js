'use strict';
/* Auto-translation layer: when the server runs in Claude mode and the UI language is not English,
   any remaining English text on screen is translated by the server (cached in SQLite on the server and
   in localStorage here). Hand-written strings in i18n.js always win. Proper nouns are left alone by the prompt. */
const AUTO = { cache: {}, queue: new Set(), busy: false, inflight: false };
const AUTO_SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'OPTION', 'CODE', 'INPUT']);
const autoLang = () => (S.cfg && S.cfg.ai_mode === 'claude' && S.token && S.lang !== 'en' ? S.lang : null);
function autoCache(lang) {
  if (!AUTO.cache[lang]) { try { AUTO.cache[lang] = JSON.parse(localStorage.getItem('ac_auto_' + lang) || '{}'); } catch (_) { AUTO.cache[lang] = {}; } }
  return AUTO.cache[lang];
}
function autoScan() {
  const lang = autoLang(); if (!lang) return;
  const cache = autoCache(lang);
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => { const p = n.parentElement; return !p || AUTO_SKIP.has(p.tagName) || p.closest('[data-notrans]') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT; },
  });
  const nodes = []; while (w.nextNode()) nodes.push(w.currentNode);
  AUTO.busy = true;
  for (const n of nodes) {
    const raw = n.nodeValue; const s = raw.trim();
    if (n.__tr === raw) continue;
    if (s.length < 3 || s.length > 240 || !/[A-Za-z]{3,}/.test(s)) continue;
    if (cache[s]) { const out = raw.replace(s, cache[s]); n.__tr = out; n.nodeValue = out; } else AUTO.queue.add(s);
  }
  AUTO.busy = false;
  if (AUTO.queue.size) autoFlush();
}
async function autoFlush() {
  if (AUTO.inflight) return; AUTO.inflight = true;
  const lang = autoLang();
  try {
    while (AUTO.queue.size && lang && lang === autoLang()) {
      const batch = [...AUTO.queue].slice(0, 40); batch.forEach((s) => AUTO.queue.delete(s));
      const r = await api('/i18n/translate', { method: 'POST', body: { lang, strings: Object.fromEntries(batch.map((s) => [s, s])) } });
      const cache = autoCache(lang);
      batch.forEach((s) => { cache[s] = (r.strings && r.strings[s]) || s; });   // untranslated stays English (no retry loop)
      try { localStorage.setItem('ac_auto_' + lang, JSON.stringify(cache)); } catch (_) { /* storage full */ }
      autoScan();
    }
  } catch (_) { /* keep English */ } finally { AUTO.inflight = false; }
}
const autoSoon = debounce(autoScan, 200);
new MutationObserver(() => { if (!AUTO.busy) autoSoon(); }).observe(document.body, { childList: true, subtree: true, characterData: true });
