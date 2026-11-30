'use strict';
/* Soil & Crop Advisor.
   Starts automatically at farmer login: follows the live GPS position, polls the pH sensor, and keeps
   crop + fertilizer + nearby-shop recommendations up to date (shown on the dashboard and on the Soil advisor page). */
S.adv = S.adv || {};
const hav = (a, b, c, d) => { const r = (x) => x * Math.PI / 180, h = Math.sin(r(c - a) / 2) ** 2 + Math.cos(r(a)) * Math.cos(r(c)) * Math.sin(r(d - b) / 2) ** 2; return 12742 * Math.asin(Math.sqrt(h)); };
const phColor = (p) => (p < 5.5 ? '#d97706' : p > 7.8 ? '#7c3aed' : p >= 6 && p <= 7.5 ? '#15803d' : '#65a30d');
const phStatus = (p) => (p < 5.5 ? 'acidic' : p > 7.8 ? 'alkaline' : 'ok');

/* ------------------------------------------------------------------ automatic start / stop */
function startAutoAdvisor() {
  stopAutoAdvisor();
  S.adv = { loc: null, osm: null, stores: null, leaf: null, geo: 'pending', ph: null, latest: null, rec: null, prices: {} };
  syncSensor(); S.adv.timer = setInterval(syncSensor, 8000);
  const key = 'ac_loc_' + S.user.id, saved = localStorage.getItem(key);
  if (saved === 'yes') startWatch();
  else if (saved === 'no') { S.adv.geo = 'declined'; paintAdvisor(); }
  else askLocationConsent();
}
/* Ask the farmer first, in our own words; only after "Allow" does the browser show its own permission prompt. */
function askLocationConsent() {
  S.adv.geo = 'asking';
  const o = document.createElement('div'); o.className = 'overlay confirm'; o.id = 'locConsent';
  o.innerHTML = `<div class="modal narrow" role="alertdialog" aria-labelledby="lcT"><h3 id="lcT">📍 Use your location?</h3>
    <p class="small">AgriConnect would like to track your <b>live location</b> while you are logged in, to:</p>
    <ul class="small"><li>show fertilizer &amp; farm-supply shops near you,</li><li>pick the nearest market and district for prices.</li></ul>
    <p class="muted small">Your position is used only to look up shops and is never stored in the database. You can switch it off any time.</p>
    <div class="row end"><button class="btn ghost" data-v="0">Not now</button><button class="btn primary" data-v="1">Allow location</button></div></div>`;
  o.addEventListener('click', (e) => {
    const b = e.target.closest('[data-v]'); if (!b) return; o.remove();
    if (!S.user) return;
    if (b.dataset.v === '1') { localStorage.setItem('ac_loc_' + S.user.id, 'yes'); startWatch(); }
    else { localStorage.setItem('ac_loc_' + S.user.id, 'no'); S.adv.geo = 'declined'; paintAdvisor(); }
  });
  document.body.appendChild(o); $('[data-v="1"]', o).focus();
  paintAdvisor();
}
ACT['adv-enable-geo'] = () => { localStorage.setItem('ac_loc_' + S.user.id, 'yes'); startWatch(); };
ACT['adv-stop-geo'] = () => {
  localStorage.setItem('ac_loc_' + S.user.id, 'no');
  if (S.adv.watch != null) navigator.geolocation.clearWatch(S.adv.watch);
  S.adv.watch = null; S.adv.loc = null; S.adv.osm = null; S.adv.lastQ = null; S.adv.geo = 'declined'; paintAdvisor();
};
function stopAutoAdvisor() {
  clearInterval(S.adv.timer); clearTimeout(S.adv.qt);
  if (S.adv.watch != null && navigator.geolocation) navigator.geolocation.clearWatch(S.adv.watch);
  S.adv.watch = null;
}
function startWatch() {
  if (!navigator.geolocation) { S.adv.geo = 'unsupported'; return paintAdvisor(); }
  if (!window.isSecureContext) { S.adv.geo = 'insecure'; return paintAdvisor(); }
  S.adv.geo = 'pending'; paintAdvisor();
  S.adv.watch = navigator.geolocation.watchPosition((pos) => {
    S.adv.geo = 'on';
    S.adv.loc = { lat: pos.coords.latitude, lng: pos.coords.longitude, acc: pos.coords.accuracy, speed: pos.coords.speed, t: pos.timestamp || Date.now() };
    paintAdvisor(); refreshNearby();
  }, (err) => {
    if (err.code === 1) { S.adv.geo = 'denied'; navigator.geolocation.clearWatch(S.adv.watch); S.adv.watch = null; paintAdvisor(); }
  }, { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 });
}
ACT['adv-retry-geo'] = () => startWatch();

/* ------------------------------------------------------------------ sensor + recommendations (run in the background) */
async function syncSensor() {
  if (!S.user || S.user.role !== 'farmer') return;
  try {
    const d = await api('/sensor/latest'); S.adv.device = d.device_key; S.adv.history = d.history;
    const L = d.latest, prev = S.adv.ph;
    S.adv.latest = L; S.adv.ph = L ? L.ph : null;
    if (L && L.ph !== S.adv.recPh) {
      const r = await api('/advisor/crops?ph=' + encodeURIComponent(L.ph));
      S.adv.rec = r; S.adv.recPh = L.ph;
      if (phStatus(L.ph) !== 'ok' && (prev == null || phStatus(prev) !== phStatus(L.ph))) toast(`Soil pH ${L.ph.toFixed(1)} is ${phStatus(L.ph)}. See crop and fertilizer advice on the dashboard.`, 'warn');
    }
  } catch (_) { /* offline or logged out */ }
  paintAdvisor();
}

/* products the farmer should BUY: soil fixes when pH is off + fixes for a leaf problem */
function neededProducts() {
  const m = new Map(); const r = S.adv.rec;
  if (r && r.amendment.status !== 'good') r.amendment_products.forEach((p) => m.set(p.name, p));
  if (S.adv.leaf) S.adv.leaf.fertilizers.forEach((p) => m.set(p.name, p));
  return [...m.values()];
}

/* live prices (Amazon, Flipkart, ...) when the server has a SerpAPI key */
function ensurePrices(need) {
  if (!S.cfg.price_api) return;
  S.adv.prices = S.adv.prices || {};
  need.slice(0, 6).forEach((p) => {
    if (S.adv.prices[p.name]) return; S.adv.prices[p.name] = 'loading';
    api('/prices/online?product=' + encodeURIComponent(p.name)).then((r) => { S.adv.prices[p.name] = r.items; }).catch(() => { S.adv.prices[p.name] = []; }).finally(paintAdvisor);
  });
}
function priceRows(p) {
  const x = S.adv.prices[p.name];
  if (x === 'loading') return '<div class="muted small">Loading live prices…</div>';
  if (!Array.isArray(x) || !x.length) return '';
  return `<div class="small">${x.slice(0, 4).map((i) => `<div>💰 <b>${esc(i.price || '')}</b> · ${esc(i.shop)} · <a href="${esc(i.url)}" target="_blank" rel="noopener noreferrer">${esc(i.title)}</a></div>`).join('')}</div>`;
}

function paintAdvisor() { renderSensor(); renderCrops(); renderLoc(); renderLeaf(); renderShop(); renderSoilCard(); }

/* ------------------------------------------------------------------ nearby shops (real: OpenStreetMap) */
async function refreshNearby() {
  const l = S.adv.loc, last = S.adv.lastQ;
  if (!l || (last && hav(last.lat, last.lng, l.lat, l.lng) < 0.3)) return;
  if (S.adv.querying) { S.adv.pending = true; return; }
  const wait = last ? 8000 - (Date.now() - last.t) : 0;
  if (wait > 0) { clearTimeout(S.adv.qt); S.adv.qt = setTimeout(refreshNearby, wait); return; }
  S.adv.querying = true; S.adv.lastQ = { lat: l.lat, lng: l.lng, t: Date.now() };
  try {
    const r = await api(`/stores/nearby?lat=${l.lat}&lng=${l.lng}`); S.adv.place = r.place; S.adv.stores = r.stores; paintAdvisor();
    await fetchOsm();
  } catch (_) { /* ignore */ } finally { S.adv.querying = false; if (S.adv.pending) { S.adv.pending = false; refreshNearby(); } }
}
async function fetchOsm() {
  const { lat, lng } = S.adv.loc; S.adv.osmErr = 0;
  const q = `[out:json][timeout:20];nwr["shop"~"agrarian|garden_centre|farm|fertilizer"](around:25000,${lat},${lng});out center 25;`;
  try {
    const r = await fetch('https://overpass-api.de/api/interpreter', { method: 'POST', body: 'data=' + encodeURIComponent(q), headers: { 'Content-Type': 'application/x-www-form-urlencoded' } });
    if (!r.ok) throw new Error('overpass ' + r.status);
    const j = await r.json();
    S.adv.osm = j.elements.map((e) => ({ name: (e.tags && (e.tags.name || e.tags['name:en'])) || 'Farm / garden shop', lat: e.lat ?? e.center?.lat, lng: e.lon ?? e.center?.lon, phone: e.tags && (e.tags.phone || e.tags['contact:phone']), kind: 'osm' }))
      .filter((e) => e.lat != null).map((e) => ({ ...e, km: +hav(lat, lng, e.lat, e.lng).toFixed(1) })).sort((a, b) => a.km - b.km).slice(0, 12);
  } catch (_) { S.adv.osm = []; S.adv.osmErr = 1; }
  paintAdvisor();
}

/* ------------------------------------------------------------------ renderers (all no-ops if their element is not on screen) */
const GEO_MSG = {
  pending: '⏳ Waiting for location permission… tap <b>Allow</b> in the browser prompt.',
  denied: '🚫 Location permission is blocked in the browser. Allow it from the lock icon in the address bar, then retry.',
  asking: '⏳ Waiting for your answer…',
  declined: 'Location tracking is off, so nearby shops cannot be shown.',
  unsupported: 'This browser has no location support.',
  insecure: 'Live location needs https or http://localhost. Open the app that way.',
};
function locHtml() {
  const l = S.adv.loc;
  if (l) return `<span class="tag">● live</span> 📍 <b>${l.lat.toFixed(5)}, ${l.lng.toFixed(5)}</b> <span class="muted small">(±${Math.round(l.acc)} m${l.speed ? `, ${(l.speed * 3.6).toFixed(0)} km/h` : ''}) · ${esc(S.adv.place || '…')} · ${new Date(l.t).toLocaleTimeString()}</span> <button class="btn sm" data-act="adv-stop-geo">Stop</button>`;
  return `<span class="small">${GEO_MSG[S.adv.geo] || ''}</span> ${S.adv.geo === 'denied' || S.adv.geo === 'pending' ? '<button class="btn sm" data-act="adv-retry-geo">Retry</button>' : ''}${S.adv.geo === 'declined' ? '<button class="btn sm primary" data-act="adv-enable-geo">Turn on location</button>' : ''}`;
}
function renderLoc() { const el = $('#advLoc'); if (el) el.innerHTML = `<h3>Your location (tracked live)</h3><p>${locHtml()}</p>${S.adv.loc ? `<p class="small"><a href="https://www.openstreetmap.org/?mlat=${S.adv.loc.lat}&mlon=${S.adv.loc.lng}#map=16/${S.adv.loc.lat}/${S.adv.loc.lng}" target="_blank" rel="noopener noreferrer">View on map</a></p>` : ''}`; }

function renderSensor() {
  const el = $('#advSensor'); if (!el || !S.adv.device) return;
  const L = S.adv.latest; const pts = (S.adv.history || []).map((h, i) => ({ x: i, y: h.ph }));
  el.innerHTML = `<h3>Soil pH (live)</h3>${L ? `<div style="display:flex;align-items:baseline;gap:.6rem"><span style="font-size:2.6rem;font-weight:700;color:${phColor(L.ph)}">${L.ph.toFixed(1)}</span>
      <span class="muted small">${L.source === 'sensor' ? '📡 sensor' : '✍️ manual'} · ${when(L.created_at)}${L.moisture != null ? ` · moisture ${L.moisture}%` : ''}</span></div>
      <div aria-hidden="true" style="position:relative;height:10px;border-radius:6px;background:linear-gradient(90deg,#f59e0b,#84cc16 45%,#22c55e 55%,#8b5cf6);margin:.5rem 0 .2rem"><i style="position:absolute;top:-4px;left:${Math.min(100, Math.max(0, L.ph / 14 * 100))}%;width:4px;height:18px;background:#111;border-radius:2px"></i></div>
      <div class="muted small" style="display:flex;justify-content:space-between"><span>0 acidic</span><span>7 neutral</span><span>14 alkaline</span></div>
      ${pts.length > 2 ? lineChart([{ color: '#1b6b3a', points: pts }], { h: 150, label: 'pH history' }) : ''}`
    : '<p class="banner info small">Waiting for the sensor. Connect the ESP32 below, or type a reading.</p>'}
    <form data-submit="adv-manual" class="form2" style="margin-top:.6rem"><div class="field"><label>Type a reading</label><input name="ph" type="number" step="0.1" min="0" max="14" placeholder="e.g. 6.4" required></div><div class="field"><label>&nbsp;</label><button class="btn">Use this pH</button></div></form>
    <details style="margin-top:.6rem"><summary class="small">📡 Connect the ESP32 pH sensor</summary>
      <p class="small">Your device key (keep it private):</p><code style="word-break:break-all">${esc(S.adv.device)}</code>
      <p class="small">Post readings to <code>${esc(location.origin)}/api/sensor/ingest</code> with header <code>X-Device-Key</code> and JSON <code>{"ph": 6.4}</code>. Sample Arduino code: <code>docs/esp32_ph_sensor.ino</code>. The ESP32 must reach this PC on the same Wi-Fi (use the PC's IP address, not localhost).</p></details>`;
}
SUB['adv-manual'] = async (f) => { await api('/sensor/manual', { method: 'POST', body: { ph: f.ph.value } }); toast('Reading saved', 'ok'); syncSensor(); };

function fertList(items) {
  return `<div class="fert">${items.map((p) => `<div class="card flat" style="margin:.35rem 0"><b>${esc(p.name)}</b> <span class="muted small">· ${esc(p.nutrient)}</span>${p.why ? ` <span class="tag">${esc(p.why)}</span>` : ''}<div class="small">${esc(p.use)}</div>
    <div class="small">Buy online: ${p.online.map((o) => `<a href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">${esc(o.shop)}</a>`).join(' · ')}</div></div>`).join('')}</div>`;
}
function cropCards(r) {
  return `<div class="grid g3">${r.best.map((c) => `<div class="stat"><div><b>${esc(c.crop)}</b></div><div class="v" style="font-size:1.3rem">${c.fit}% fit</div>
      <div class="l">${esc(c.note)} · ideal pH ${c.optimal_ph[0]}-${c.optimal_ph[1]}</div>${c.market ? `<div class="l">Today ₹${Math.round(c.market.price)}/qtl at ${esc(c.market.market)}</div>` : ''}
      <div class="l">Basal: ${c.basal.map(esc).join(', ')}</div></div>`).join('')}</div>`;
}
function renderCrops() {
  const el = $('#advCrops'); if (!el) return; const r = S.adv.rec;
  if (!r) { el.innerHTML = '<h3>Best crops for your soil</h3><p class="muted small">Waiting for a pH reading…</p>'; return; }
  const am = r.amendment; const col = { acidic: 'warn', alkaline: 'warn', 'slightly off': 'info', good: 'ok' }[am.status] || 'info';
  const have = new Set(r.amendment_products.map((p) => p.name));
  el.innerHTML = `<h3>Best crops for pH ${r.ph.toFixed(1)}</h3><div class="banner ${col} small">${esc(am.message)}</div>${cropCards(r)}
    ${r.amendment_products.length ? `<h4>To fix the soil</h4>${fertList(r.amendment_products)}` : ''}
    <h4>Fertilizers for these crops</h4>${fertList(r.basal_products.filter((p) => !have.has(p.name)))}
    <p class="muted small">Quantities depend on soil test, crop stage and area. Ask your KVK / agri officer for the dose.</p>`;
}

function storeRow(s) {
  const dir = `https://www.google.com/maps/dir/?api=1&destination=${Number(s.lat)},${Number(s.lng)}`;
  return `<div class="card flat" style="margin:.35rem 0"><b>${esc(s.name)}</b> <span class="muted small">· ${Number(s.km)} km</span> ${s.kind === 'demo' ? '<span class="tag">sample</span>' : '<span class="tag">OpenStreetMap</span>'}
    <div class="small">${s.phone ? `📞 ${esc(s.phone)} · ` : ''}<a href="${esc(dir)}" target="_blank" rel="noopener noreferrer">Directions</a>${s.kind === 'osm' ? ' · call to confirm stock' : ''}</div></div>`;
}
function shopHtml(max) {
  const need = neededProducts(); const r = S.adv.rec; ensurePrices(need);
  if (!r && !S.adv.leaf) return '<p class="muted small">Recommendations appear here as soon as a pH reading arrives.</p>';
  if (!need.length) return `<div class="banner ok small">Soil pH${r ? ' ' + r.ph.toFixed(1) : ''} is in a good range and no photo has been checked, so nothing needs to be bought right now.</div>`;
  const shops = !S.adv.loc ? `<p class="muted small">${GEO_MSG[S.adv.geo] || ''}</p>`
    : S.adv.osm == null ? '<p class="loading">Searching shops near you…</p>'
      : S.adv.osm.length ? S.adv.osm.slice(0, max).map(storeRow).join('')
        : `<p class="muted small">${S.adv.osmErr ? 'Could not reach the OpenStreetMap shop service. Sample shops are shown instead.' : 'No farm-supply shops are tagged on OpenStreetMap within 25 km of you. Use the online shops below or ask your local agri-input dealer / KVK.'}</p>`;
  const sample = S.adv.osmErr && S.adv.stores && S.adv.stores.length ? `<p class="muted small">Sample data (not real businesses):</p>${S.adv.stores.slice(0, 3).map(storeRow).join('')}` : '';
  return `<p class="small">You need: <b>${need.map((p) => esc(p.name)).join(', ')}</b></p>
    <h4>🏬 Shops near you <span class="tag">updates as you move</span></h4>${shops}${sample}
    <h4>🌐 Buy online</h4><div class="small">${need.map((p) => `<div style="margin:.35rem 0"><b>${esc(p.name)}</b>: ${p.online.map((o) => `<a href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">${esc(o.shop)}</a>`).join(' · ')}${priceRows(p)}</div>`).join('')}</div>
    <p class="muted small" style="margin-top:.4rem">${S.cfg.price_api ? 'Prices come from Google Shopping listings and change often - confirm on the shop page.' : 'Links open each shop\'s own search page (if one does not open, your network may block that site - try Google Shopping). Live prices appear here when the server has a SERPAPI_KEY.'} Local shop stock/prices: call the shop.</p>`;
}
function renderShop() { const el = $('#advShop'); if (el) el.innerHTML = `<h3>Where to buy</h3>${shopHtml(12)}`; }

/* compact card on the farmer dashboard */
function renderSoilCard() {
  const el = $('#soilCard'); if (!el) return; const r = S.adv.rec, L = S.adv.latest;
  el.innerHTML = `<div class="card"><div class="row between"><h3 style="margin:0">🧪 Soil & crop advice</h3><button class="btn sm" data-act="nav" data-v="advisor">Open</button></div>
    <p class="small" style="margin:.3rem 0">${locHtml()}</p>
    ${L && r ? `<p><b style="font-size:1.4rem;color:${phColor(L.ph)}">pH ${L.ph.toFixed(1)}</b> <span class="muted small">${L.source === 'sensor' ? '📡 sensor' : '✍️ manual'} · ${esc(r.amendment.message)}</span></p>
      <h4 style="margin:.4rem 0">Best crops for this soil</h4>${cropCards(r)}<div style="margin-top:.6rem">${shopHtml(3)}</div>`
      : '<p class="muted small">Waiting for the pH sensor reading…</p>'}</div>`;
}

/* ------------------------------------------------------------------ page */
V.advisor = async () => {
  $('#main').innerHTML = `<h2>🧪 ${esc(t('soil_advisor'))}</h2>
  <p class="muted small">Tracks your live location and reads your pH sensor automatically. Guidance only - confirm with a soil test or your local KVK.</p>
  <div class="grid g2"><div class="card" id="advSensor"><p class="loading">…</p></div><div class="card" id="advLoc"></div></div>
  <div class="card" id="advCrops" style="margin-top:1rem"></div>
  <div class="card" id="advLeaf" style="margin-top:1rem"></div>
  <div class="card" id="advShop" style="margin-top:1rem"></div>`;
  paintAdvisor(); syncSensor();
};
REFRESH.advisor = () => syncSensor();

/* ------------------------------------------------------------------ crop / fruit / vegetable photo */
function renderLeaf() {
  const el = $('#advLeaf'); if (!el || el.dataset.ready) return; el.dataset.ready = 1; const r = S.adv.leaf;
  el.innerHTML = `<h3>📷 Photo check: crop, fruit or vegetable</h3>
  <p class="muted small">Upload a clear photo. The app identifies the crop and any visible problem, recommends fertilizer, then shows nearby and online shops.</p>
  <div class="form2"><div class="field"><label>Which crop? (optional - helps when the model is unsure)</label><select id="leafCrop"><option value="">Not sure</option>${(S.cfg.produce || S.cfg.crops).map((c) => `<option>${esc(c)}</option>`).join('')}</select></div>
  <div class="field"><label>Photo</label><input id="leafFile" type="file" accept="image/*" capture="environment" data-change="adv-leaf"></div></div>
  <img id="leafPrev" alt="" hidden style="max-width:220px;border-radius:10px;margin:.4rem 0"><div id="leafOut">${r ? leafHtml(r) : ''}</div>`;
}
function leafHtml(r) {
  return `<div class="banner ${r.label === 'healthy' ? 'ok' : 'warn'}"><b>${r.crop ? esc(r.crop) + ': ' : ''}${esc(r.title)}</b><div class="small">${esc(r.advice)}</div>
    <div class="muted small">Confidence ${Math.round(r.confidence * 100)}% · analysed by ${esc(r.engine)}${r.reason ? ' · ' + esc(r.reason) : ''}</div></div>
    ${r.fertilizers.length ? `<h4>Recommended fertilizers</h4>${fertList(r.fertilizers)}<p class="muted small">Shops and online prices are listed under "Where to buy".</p>` : '<p class="muted small">Choose the crop above to get its regular fertilizer plan.</p>'}`;
}
const b64 = (u8) => { let s = ''; for (let i = 0; i < u8.length; i += 8192) s += String.fromCharCode.apply(null, u8.subarray(i, i + 8192)); return btoa(s); };
CHG['adv-leaf'] = async (el) => {
  const f = el.files[0]; if (!f) return;
  const img = new Image(); const url = URL.createObjectURL(f);
  const ok = await new Promise((res) => { img.onload = () => res(true); img.onerror = () => res(false); img.src = url; });
  if (!ok) { URL.revokeObjectURL(url); return toast('Could not read that image', 'err'); }
  const sc = Math.min(1, 512 / Math.max(img.width, img.height)); const cv = document.createElement('canvas');
  cv.width = Math.max(1, Math.round(img.width * sc)); cv.height = Math.max(1, Math.round(img.height * sc));
  const cx = cv.getContext('2d', { willReadFrequently: true }); cx.drawImage(img, 0, 0, cv.width, cv.height);
  // 224x224 centre-crop, raw RGB: the exact input a MobileNet-style trained model expects
  const sq = document.createElement('canvas'); sq.width = sq.height = 224; const sx = sq.getContext('2d', { willReadFrequently: true });
  const m = Math.min(img.width, img.height); sx.drawImage(img, (img.width - m) / 2, (img.height - m) / 2, m, m, 0, 0, 224, 224); URL.revokeObjectURL(url);
  const rgba = sx.getImageData(0, 0, 224, 224).data; const rgb = new Uint8Array(224 * 224 * 3);
  for (let i = 0, j = 0; i < rgba.length; i += 4) { rgb[j++] = rgba[i]; rgb[j++] = rgba[i + 1]; rgb[j++] = rgba[i + 2]; }
  const prev = $('#leafPrev'); prev.src = cv.toDataURL('image/jpeg', 0.8); prev.hidden = false;
  const d = cx.getImageData(0, 0, cv.width, cv.height).data; const c = { green: 0, yellow: 0, brown: 0, purple: 0 }; let n = 0;
  for (let i = 0; i < d.length; i += 16) {
    const r = d[i] / 255, g = d[i + 1] / 255, b = d[i + 2] / 255, mx = Math.max(r, g, b), mn = Math.min(r, g, b), v = mx, s = mx ? (mx - mn) / mx : 0;
    if (s < 0.25 || v < 0.2) continue;
    let h = 0; const dl = mx - mn;
    if (dl) h = mx === r ? ((g - b) / dl) % 6 : mx === g ? (b - r) / dl + 2 : (r - g) / dl + 4; h = (h * 60 + 360) % 360;
    n++;
    if (h >= 75 && h <= 170) c.green++; else if (h >= 42 && h < 75) c.yellow++; else if (h >= 8 && h < 42) c.brown++; else if (h >= 270 || h < 8) c.purple++;
  }
  const ratios = n ? Object.fromEntries(Object.entries(c).map(([k, v]) => [k, +(v / n).toFixed(3)])) : {};
  $('#leafOut').innerHTML = '<p class="loading">Analysing…</p>';
  try {
    S.adv.leaf = await api('/advisor/leaf', { method: 'POST', body: { image: prev.src, pixels: b64(rgb), ratios, crop: $('#leafCrop').value, ph: S.adv.ph } });
    $('#leafOut').innerHTML = leafHtml(S.adv.leaf); paintAdvisor();
  } catch (e) { $('#leafOut').innerHTML = `<div class="banner err">${esc(e.message)}</div>`; }
};
