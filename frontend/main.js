'use strict';
/* Event delegation + start-up. Handlers live in the ACT / SUB / CHG / INP maps. */
document.addEventListener('click', (e) => {
  const el = e.target.closest('[data-act]'); if (!el) return;
  const fn = ACT[el.dataset.act]; if (!fn) return;
  if (el.tagName === 'A') e.preventDefault();
  Promise.resolve(fn(el, e)).catch((err) => toast(err.message || 'Something went wrong', 'err'));
});
document.addEventListener('submit', (e) => {
  const f = e.target.closest('form[data-submit]'); if (!f) return;
  e.preventDefault();
  const fn = SUB[f.dataset.submit]; if (!fn) return;
  const btn = f.querySelector('button:not([type=button])'); if (btn) btn.disabled = true;
  Promise.resolve(fn(f)).catch((err) => toast(err.message || 'Something went wrong', 'err')).finally(() => { if (btn && btn.isConnected) btn.disabled = false; });
});
document.addEventListener('change', (e) => { const el = e.target.closest('[data-change]'); if (el && CHG[el.dataset.change]) Promise.resolve(CHG[el.dataset.change](el, e)).catch((err) => toast(err.message, 'err')); });
document.addEventListener('input', (e) => { const el = e.target.closest('[data-input]'); if (el && INP[el.dataset.input]) INP[el.dataset.input](el, e); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.matches?.('.lcard')) e.target.click();
  if (e.key === 'Escape') closeTop();
});
boot().catch((e) => { document.getElementById('app').innerHTML = `<p class="loading">Could not start: ${esc(e.message)}</p>`; });
