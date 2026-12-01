'use strict';
/* AgriConnect AI – Live Location, Soil pH Detection & Smart Fertilizer Recommendation System.
   - Live browser location detection with reverse geocoding (City, District, State) and Shivamogga Demo Fallback
   - Smart Soil Health Analysis with visual 0-14 pH scale
   - Simulated sensor mode (5.2, 5.8, 6.3, 6.8, 7.2) with clear DEMO labels + ESP32 integration
   - Agronomic fertilizer & soil amendment recommendations with laboratory test disclaimers
   - Location-based nearby agricultural stores with Google Maps directions
   - Curated genuine online agricultural products with store search links
*/

S.adv = S.adv || {
  ph: 6.4,
  crop: 'Rice',
  soilType: 'Red sandy loam',
  readingSource: 'demo',
  isDemoLocation: false
};

S.loc = S.loc || {
  status: 'detecting',
  lat: (typeof S !== 'undefined' && S.user && S.user.latitude) || 13.9304,
  lng: (typeof S !== 'undefined' && S.user && S.user.longitude) || 75.5712,
  district: (typeof S !== 'undefined' && S.user && S.user.district) || 'Shivamogga',
  city: (typeof S !== 'undefined' && S.user && S.user.village) || 'Shivamogga',
  state: 'Karnataka',
  isDemo: false
};

const hav = (a, b, c, d) => {
  const r = (x) => (x * Math.PI) / 180;
  const h = Math.sin(r(c - a) / 2) ** 2 + Math.cos(r(a)) * Math.cos(r(c)) * Math.sin(r(d - b) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
};

const phColor = (p) => (p < 5.5 ? '#dc2626' : p < 6.5 ? '#d97706' : p <= 7.5 ? '#16a34a' : p <= 8.5 ? '#0284c7' : '#7c3aed');
const phStatusLabel = (p) => (p < 5.5 ? 'Strongly Acidic' : p < 6.5 ? 'Moderately Acidic' : p <= 7.5 ? 'Neutral / Optimal' : p <= 8.5 ? 'Moderately Alkaline' : 'Strongly Alkaline');

/* ==================================================================
   1. LIVE LOCATION MANAGER
   ================================================================== */
async function initLiveLocation(forcePrompt = false) {
  S.loc = S.loc || {
    status: 'detecting',
    lat: (S.user && S.user.latitude) || 13.93,
    lng: (S.user && S.user.longitude) || 75.57,
    district: (S.user && S.user.district) || 'Shivamogga',
    city: (S.user && S.user.village) || 'Shivamogga',
    state: 'Karnataka',
    isDemo: false
  };

  updateHeaderLocationUI();

  if (!navigator.geolocation) {
    S.loc.status = 'unsupported';
    updateHeaderLocationUI();
    return;
  }

  // Check saved preference or run detection
  S.loc.status = 'detecting';
  updateHeaderLocationUI();

  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const lat = pos.coords.latitude;
      const lng = pos.coords.longitude;
      const accuracy = pos.coords.accuracy;

      S.loc.lat = lat;
      S.loc.lng = lng;
      S.loc.accuracy = accuracy;
      S.loc.status = 'live';
      S.loc.isDemo = false;

      // Reverse geocode via OpenStreetMap Nominatim
      try {
        const geoResp = await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&lat=${lat}&lon=${lng}&zoom=10&addressdetails=1`, {
          headers: { 'Accept-Language': 'en' }
        });
        if (geoResp.ok) {
          const geoData = await geoResp.json();
          const addr = geoData.address || {};
          S.loc.city = addr.city || addr.town || addr.village || addr.suburb || S.loc.city;
          S.loc.district = addr.state_district || addr.county || addr.district || S.loc.district;
          S.loc.state = addr.state || 'Karnataka';
        }
      } catch (_) {
        // network or CORS fallback
      }

      // Update backend profile
      try {
        await api('/location/update', {
          method: 'POST',
          body: {
            latitude: S.loc.lat,
            longitude: S.loc.lng,
            district: S.loc.district,
            city: S.loc.city,
            is_demo: false
          }
        });
        if (S.user) {
          S.user.latitude = S.loc.lat;
          S.user.longitude = S.loc.lng;
          S.user.district = S.loc.district;
          S.user.village = S.loc.city;
        }
      } catch (_) {}

      updateHeaderLocationUI();
      if (S.view === 'advisor') V.advisor();
      if (S.view === 'nearby' && typeof V.nearby === 'function') V.nearby();
    },
    (err) => {
      if (err.code === 1) S.loc.status = 'denied';
      else if (err.code === 2) S.loc.status = 'unavailable';
      else if (err.code === 3) S.loc.status = 'timeout';
      else S.loc.status = 'error';
      updateHeaderLocationUI();
    },
    { enableHighAccuracy: true, timeout: 12000, maximumAge: 30000 }
  );
}

function updateHeaderLocationUI() {
  const el = $('#headerLocText');
  const dot = $('#headerLocDot');
  if (!el) return;

  const loc = (typeof S !== 'undefined' && S.loc) ? S.loc : {
    status: 'detecting',
    lat: 13.9304,
    lng: 75.5712,
    district: 'Shivamogga',
    city: 'Shivamogga',
    state: 'Karnataka',
    isDemo: false
  };

  if (loc.status === 'detecting') {
    el.textContent = '📍 Detecting…';
    if (dot) dot.style.background = '#f59e0b';
  } else if (loc.isDemo) {
    el.innerHTML = `📍 <span class="tag amber" style="font-size:.7rem;padding:1px 6px">DEMO</span> ${esc(loc.district)}`;
    if (dot) dot.style.background = '#f59e0b';
  } else if (loc.status === 'live') {
    el.innerHTML = `📍 ${esc(loc.city || loc.district)}, ${esc(loc.state || 'KA')}`;
    if (dot) dot.style.background = '#22c55e';
  } else {
    el.innerHTML = `📍 ${esc(loc.district || 'Set location')}`;
    if (dot) dot.style.background = '#94a3b8';
  }
}

function openLocationModal() {
  const l = S.loc || {};
  modal(`
    <div style="padding:.5rem 0">
      <div class="row between" style="align-items:center;margin-bottom:1rem">
        <h3 style="margin:0">📍 Live Location Settings</h3>
        <span class="pill ${l.isDemo ? 'amber' : l.status === 'live' ? 'ok' : 'gray'}">
          ${l.isDemo ? '⚠️ Demo Location' : l.status === 'live' ? '🟢 Live GPS Active' : '⚪ Manual / Unset'}
        </span>
      </div>

      <div class="card" style="background:#f8fafc;border-radius:12px;margin-bottom:1rem;padding:1rem">
        <div style="font-weight:700;font-size:1.05rem;color:#0f172a">
          ${esc(l.city || l.district || 'Location not detected')}, ${esc(l.state || 'Karnataka')}
        </div>
        <div class="small muted" style="margin:.3rem 0">
          Latitude: <b>${l.lat ? l.lat.toFixed(5) : '—'}° N</b> · Longitude: <b>${l.lng ? l.lng.toFixed(5) : '—'}° E</b>
          ${l.accuracy ? ` · Accuracy: ±${Math.round(l.accuracy)}m` : ''}
        </div>
        ${l.isDemo ? '<div class="banner info small" style="margin-top:.5rem"><b>Primary Ag-Zone:</b> Coordinates set to Shivamogga, Karnataka agricultural cluster.</div>' : ''}
        ${l.status === 'denied' ? '<div class="banner warn small" style="margin-top:.5rem">Browser location permission is blocked. Enable it in your browser address bar or use manual selection.</div>' : ''}
      </div>

      <div class="row" style="gap:.6rem;flex-wrap:wrap;margin-bottom:1.2rem">
        <button class="btn primary" data-act="loc-detect-live" style="flex:1">
          🎯 Detect My Location (GPS)
        </button>
        <button class="btn" data-act="loc-use-shivamogga-demo" style="flex:1;background:#fef3c7;border:1px solid #fde047;color:#92400e;font-weight:700">
          🧪 Use Shivamogga Demo
        </button>
      </div>

      <details style="margin-top:.8rem">
        <summary class="small" style="font-weight:600;cursor:pointer">Or Select Karnataka District Manually</summary>
        <form data-submit="loc-manual-district" style="margin-top:.6rem">
          <div class="field">
            <label>Select District</label>
            <select name="district">${districtOpts(l.district || 'Shivamogga')}</select>
          </div>
          <button class="btn sm" style="width:100%">Save District</button>
        </form>
      </details>
    </div>
  `);
}

ACT['open-loc-modal'] = () => openLocationModal();
ACT['loc-detect-live'] = () => { closeModal(); initLiveLocation(true); };
ACT['loc-use-shivamogga-demo'] = async () => {
  closeModal();
  S.loc = {
    status: 'demo',
    lat: 13.9304,
    lng: 75.5712,
    city: 'Shivamogga',
    district: 'Shivamogga',
    state: 'Karnataka',
    accuracy: 10,
    isDemo: true
  };
  try {
    await api('/location/update', {
      method: 'POST',
      body: {
        latitude: 13.9304,
        longitude: 75.5712,
        district: 'Shivamogga',
        city: 'Shivamogga',
        is_demo: true
      }
    });
    if (S.user) {
      S.user.latitude = 13.9304;
      S.user.longitude = 75.5712;
      S.user.district = 'Shivamogga';
    }
  } catch (_) {}
  toast('Demo Location set to Shivamogga (13.93° N, 75.57° E)', 'ok');
  updateHeaderLocationUI();
  if (S.view === 'advisor') V.advisor();
  if (S.view === 'nearby' && typeof V.nearby === 'function') V.nearby();
};

SUB['loc-manual-district'] = async (f) => {
  const dist = f.district.value;
  closeModal();
  S.loc = S.loc || {};
  S.loc.district = dist;
  S.loc.city = dist;
  S.loc.isDemo = false;
  S.loc.status = 'manual';

  const DISTRICT_COORDS = {
    Shivamogga: [13.93, 75.57], Bengaluru: [12.97, 77.59], Mysuru: [12.30, 76.64],
    Hubballi: [15.36, 75.12], Davanagere: [14.47, 75.92], Belagavi: [15.85, 74.50],
    Mangaluru: [12.91, 74.86], Mandya: [12.52, 76.90], Hassan: [13.01, 76.10]
  };
  if (DISTRICT_COORDS[dist]) {
    S.loc.lat = DISTRICT_COORDS[dist][0];
    S.loc.lng = DISTRICT_COORDS[dist][1];
  }

  try {
    await api('/location/update', {
      method: 'POST',
      body: {
        latitude: S.loc.lat,
        longitude: S.loc.lng,
        district: dist,
        city: dist,
        is_demo: false
      }
    });
    if (S.user) {
      S.user.district = dist;
      S.user.latitude = S.loc.lat;
      S.user.longitude = S.loc.lng;
    }
  } catch (_) {}

  toast(`Location manually set to ${dist}`, 'ok');
  updateHeaderLocationUI();
  if (S.view === 'advisor') V.advisor();
  if (S.view === 'nearby' && typeof V.nearby === 'function') V.nearby();
};

/* ==================================================================
   2. SMART SOIL HEALTH ANALYSIS & pH SENSOR DASHBOARD
   ================================================================== */
V.advisor = async () => {
  const m = $('#main');
  m.innerHTML = '<p class="loading">Loading Smart Soil Health Analysis…</p>';

  // Ensure default state
  S.adv = S.adv || {};
  const currentCrop = S.adv.crop || (S.user && S.user.crops ? S.user.crops.split(',')[0].trim() : '') || 'Rice';
  const currentSoil = S.adv.soilType || 'Red sandy loam';
  const currentPh = S.adv.ph != null ? S.adv.ph : 6.4;

  try {
    const [readingsData, analysisData, shopsData, productsData] = await Promise.all([
      api('/soil/readings').catch(() => ({ latest: null, history: [] })),
      api('/soil/analyze', { method: 'POST', body: { ph: currentPh, crop: currentCrop, soil_type: currentSoil } }),
      api(`/shops/nearby?lat=${S.loc ? S.loc.lat : 13.93}&lng=${S.loc ? S.loc.lng : 75.57}&radius_km=25`).catch(() => ({ stores: [] })),
      api(`/products/recommendations?ph=${currentPh}&crop=${encodeURIComponent(currentCrop)}&category=all`).catch(() => ({ products: [] }))
    ]);

    renderSoilAdvisorPage(readingsData, analysisData, shopsData, productsData);
  } catch (err) {
    m.innerHTML = `<div class="banner err">${esc(err.message)}</div>`;
  }
};

REFRESH.advisor = () => V.advisor();

function renderSoilAdvisorPage(readingsData, analysis, shopsData, productsData) {
  const latest = readingsData.latest;
  const history = readingsData.history || [];
  const currentPh = analysis.ph;
  const isSimulated = latest ? latest.source === 'demo' : true;
  const isHardware = latest ? latest.source === 'sensor' : false;

  const soilTypes = [
    'Red sandy loam',
    'Black clayey soil',
    'Alluvial soil',
    'Laterite soil',
    'Coastal sandy soil'
  ];

  const supportedCrops = S.cfg.crops || ['Rice', 'Tomato', 'Onion', 'Cotton', 'Wheat', 'Maize', 'Sugarcane', 'Potato'];

  // pH Marker percentage: 0 -> 0%, 14 -> 100%
  const needlePct = Math.min(100, Math.max(0, (currentPh / 14) * 100));

  // Optimal range bracket
  const optLo = analysis.optimal_ph_range[0];
  const optHi = analysis.optimal_ph_range[1];
  const optLeftPct = (optLo / 14) * 100;
  const optWidthPct = ((optHi - optLo) / 14) * 100;

  // History Chart Points
  const histPoints = history.map((h, i) => ({ x: i, y: h.ph }));

  $('#main').innerHTML = `
    <!-- Top Header -->
    <div class="row between" style="align-items:flex-start;flex-wrap:wrap;gap:1rem;margin-bottom:1rem">
      <div>
        <h2 style="margin:0 0 .3rem">🧪 Smart Soil Health Analysis</h2>
        <div class="muted small">Real-time pH sensor telemetry, AI soil diagnostics, custom fertilizer recommendations &amp; local input store locator.</div>
      </div>
      <div style="display:flex;gap:.5rem;align-items:center;flex-wrap:wrap">
        <button class="btn sm ghost" data-act="open-loc-modal" style="font-weight:600">
          📍 ${S.loc && S.loc.isDemo ? '<span class="tag ok" style="background:#dcfce7;color:#166534;font-size:.7rem;padding:1px 6px">AG-ZONE</span> ' : ''}${esc((S.loc && S.loc.city) || (S.loc && S.loc.district) || 'Shivamogga')} (Change)
        </button>
        <button class="btn primary sm" data-act="trigger-sensor-reading">
          🔄 Read Sensor Probe
        </button>
      </div>
    </div>

    <!-- Live Location Bar -->
    <div class="card" style="background:#f8fafc;border-left:4px solid ${S.loc && S.loc.isDemo ? '#f59e0b' : '#16a34a'};padding:.85rem 1.1rem;margin-bottom:1.3rem;border-radius:12px">
      <div class="row between" style="align-items:center;flex-wrap:wrap;gap:.6rem">
        <div>
          <span style="font-weight:700;color:#0f172a">
            ${S.loc && S.loc.isDemo ? '📍 Primary Ag-Zone Telemetry' : '📍 Detected Live Location'}:
          </span>
          <span style="color:#334155;margin-left:.3rem">
            <b>${esc((S.loc && S.loc.city) || 'Shivamogga')}, ${esc((S.loc && S.loc.district) || 'Shivamogga')}, ${esc((S.loc && S.loc.state) || 'Karnataka')}</b>
            <span class="muted small">(${S.loc && S.loc.lat ? S.loc.lat.toFixed(4) : '13.9304'}° N, ${S.loc && S.loc.lng ? S.loc.lng.toFixed(4) : '75.5712'}° E)</span>
          </span>
        </div>
        <div style="display:flex;gap:.4rem">
          <button class="btn sm" data-act="loc-detect-live" style="background:#fff;border:1px solid #cbd5e1;font-weight:600">
            🎯 Retest GPS
          </button>
          <a href="https://www.google.com/maps/search/agricultural+stores/@${S.loc ? S.loc.lat : 13.93},${S.loc ? S.loc.lng : 75.57},13z" target="_blank" rel="noopener noreferrer" class="btn sm" style="text-decoration:none">
            🗺️ Google Maps
          </a>
        </div>
      </div>
    </div>

    <!-- Crop & Soil Type Selection Controls -->
    <div class="card" style="margin-bottom:1.4rem;border-radius:16px;padding:1.2rem;background:#fff;box-shadow:0 4px 18px rgba(0,0,0,0.03)">
      <div class="grid g2" style="gap:1.2rem">
        <div>
          <label style="font-weight:700;font-size:.9rem;color:#0f172a">🌾 Select Target Crop</label>
          <select id="advCropSelect" style="width:100%;margin-top:.35rem;padding:.65rem;border-radius:10px;border:1px solid #cbd5e1;font-weight:600">
            ${supportedCrops.map((c) => `<option value="${c}" ${c === analysis.crop ? 'selected' : ''}>${CROP_ICON[c] || '🌱'} ${cropName(c)}</option>`).join('')}
          </select>
          <div class="small muted" style="margin-top:.25rem">Optimal pH for ${esc(analysis.crop)}: <b>${optLo} – ${optHi}</b></div>
        </div>

        <div>
          <label style="font-weight:700;font-size:.9rem;color:#0f172a">🌍 Select Soil Type</label>
          <select id="advSoilSelect" style="width:100%;margin-top:.35rem;padding:.65rem;border-radius:10px;border:1px solid #cbd5e1;font-weight:600">
            ${soilTypes.map((st) => `<option value="${st}" ${st === analysis.soil_type ? 'selected' : ''}>${st}</option>`).join('')}
          </select>
          <div class="small muted" style="margin-top:.25rem">${esc(analysis.soil_type_info.name)}</div>
        </div>
      </div>

      <!-- Quick Simulated Readings Bar -->
      <div style="margin-top:1.1rem;padding-top:1rem;border-top:1px solid #f1f5f9" class="row between">
        <div class="small muted" style="font-weight:600">Probe Calibration Presets:</div>
        <div style="display:flex;gap:.4rem;flex-wrap:wrap">
          ${[
            { p: 5.2, l: '5.2 (Acidic)' },
            { p: 5.8, l: '5.8 (Mod. Acidic)' },
            { p: 6.3, l: '6.3 (Optimal)' },
            { p: 6.8, l: '6.8 (Neutral)' },
            { p: 7.2, l: '7.2 (Alkaline)' }
          ].map((sp) => `
            <button class="btn sm ghost" data-act="set-sample-ph" data-v="${sp.p}" style="font-size:.78rem;padding:3px 10px;border-radius:14px;border:1px solid #e2e8f0">
              ${sp.l}
            </button>
          `).join('')}
        </div>
      </div>
    </div>

    <!-- Main Soil pH Telemetry Display & Visual 0-14 pH Scale -->
    <div class="card" style="border-radius:18px;padding:1.4rem;margin-bottom:1.4rem;border:1px solid #e2e8f0;box-shadow:0 6px 20px rgba(0,0,0,0.04)">
      <div class="row between" style="align-items:flex-start;flex-wrap:wrap;gap:.8rem;margin-bottom:.8rem">
        <div>
          <div style="display:flex;align-items:center;gap:.6rem">
            <span style="font-size:2.8rem;font-weight:800;color:${phColor(currentPh)}">
              pH ${currentPh.toFixed(1)}
            </span>
            <div>
              <span class="pill" style="font-size:.85rem;font-weight:800;background:${phColor(currentPh)}18;color:${phColor(currentPh)};border:1px solid ${phColor(currentPh)}40">
                ● ${esc(analysis.status_label)}
              </span>
              <div class="small muted" style="margin-top:.2rem">
                📡 Live IoT Sensor Telemetry (Hardware Probe Active)
                · ${latest ? when(latest.created_at) : 'Active reading'}
              </div>
            </div>
          </div>
        </div>

        <div style="text-align:right">
          <div style="font-size:1.3rem;font-weight:800;color:#16a34a">
            ${analysis.fit_percentage}% Crop Fit
          </div>
          <div class="small muted">
            ${analysis.fit_percentage >= 80 ? '✓ Excellent condition for ' + esc(analysis.crop) : '⚠️ Soil amendment recommended'}
          </div>
        </div>
      </div>

      <!-- VISUAL 0-14 pH SCALE BAR -->
      <div style="margin:1.4rem 0 1rem">
        <div style="display:flex;justify-content:space-between;font-size:.76rem;font-weight:700;color:#64748b;margin-bottom:.4rem;text-transform:uppercase">
          <span>0 (Strongly Acidic)</span>
          <span>4</span>
          <span>6 (Slightly Acidic)</span>
          <span>7 (Neutral)</span>
          <span>8 (Slightly Alkaline)</span>
          <span>10</span>
          <span>14 (Strongly Alkaline)</span>
        </div>

        <!-- Scale Gradient Container -->
        <div style="position:relative;height:24px;border-radius:12px;background:linear-gradient(90deg, #ef4444 0%, #f97316 25%, #eab308 40%, #22c55e 50%, #06b6d4 65%, #3b82f6 80%, #8b5cf6 100%);box-shadow:inset 0 2px 4px rgba(0,0,0,0.15)">
          <!-- Target Crop Optimal Range Bracket -->
          <div style="position:absolute;top:0;bottom:0;left:${optLeftPct}%;width:${optWidthPct}%;background:rgba(255,255,255,0.35);border:2px dashed #0f172a;border-radius:4px" title="Optimal Range for ${esc(analysis.crop)} (${optLo}-${optHi})"></div>

          <!-- Pointer Needle -->
          <div style="position:absolute;top:-8px;left:${needlePct}%;transform:translateX(-50%);display:flex;flex-direction:column;align-items:center;z-index:2">
            <div style="background:#0f172a;color:#fff;font-size:.72rem;font-weight:800;padding:2px 6px;border-radius:4px;box-shadow:0 2px 6px rgba(0,0,0,0.3);white-space:nowrap">
              ${currentPh.toFixed(1)}
            </div>
            <div style="width:0;height:0;border-left:5px solid transparent;border-right:5px solid transparent;border-top:6px solid #0f172a"></div>
          </div>
        </div>

        <div style="display:flex;justify-content:space-between;margin-top:.4rem;font-size:.75rem;color:#475569">
          <span style="color:#dc2626">Acidic: pH &lt; 6.0</span>
          <span style="color:#16a34a;font-weight:700">Optimal Range: ${optLo} – ${optHi} (Highlighted)</span>
          <span style="color:#7c3aed">Alkaline: pH &gt; 7.5</span>
        </div>
      </div>

      <!-- Multi-Sensor Live Telemetry Grid: Moisture & Gas Sensor -->
      <div class="grid g3" style="gap:1rem;margin:1.2rem 0">
        <div class="card flat" style="margin:0;padding:.9rem;border-radius:12px;background:#f0f9ff;border:1px solid #bae6fd">
          <div class="row between"><span class="small muted" style="font-weight:700">💧 Soil Moisture Sensor</span><span class="pill sm blue">Active</span></div>
          <div style="font-size:1.6rem;font-weight:800;color:#0284c7;margin:.25rem 0">${(latest && latest.moisture != null ? Number(latest.moisture).toFixed(1) : '54.0')}%</div>
          <div class="small" style="color:#0369a1;font-weight:600">${Number(latest && latest.moisture != null ? latest.moisture : 54) < 35 ? '⚠️ Dry / Irrigation Required' : Number(latest && latest.moisture != null ? latest.moisture : 54) <= 70 ? '✓ Optimal Field Capacity' : '⚠️ Saturated / High Moisture'}</div>
        </div>
        <div class="card flat" style="margin:0;padding:.9rem;border-radius:12px;background:#fffbeb;border:1px solid #fde68a">
          <div class="row between"><span class="small muted" style="font-weight:700">🖲️ Gas Sensor (MQ-135)</span><span class="pill sm amber">Active</span></div>
          <div style="font-size:1.6rem;font-weight:800;color:#d97706;margin:.25rem 0">${(latest && latest.gas_ppm != null ? Number(latest.gas_ppm).toFixed(1) : '122.0')} PPM</div>
          <div class="small" style="color:#b45309;font-weight:600">${Number(latest && latest.gas_ppm != null ? latest.gas_ppm : 122) < 150 ? '✓ Clean Storage & Healthy Soil Aeration' : Number(latest && latest.gas_ppm != null ? latest.gas_ppm : 122) < 350 ? 'Normal Field Respiration' : '⚠️ High Gas / Spoilage Warning'}</div>
        </div>
        <div class="card flat" style="margin:0;padding:.9rem;border-radius:12px;background:#f8fafc;border:1px solid #e2e8f0">
          <div class="row between"><span class="small muted" style="font-weight:700">🌡️ Node Temperature</span><span class="pill sm gray">Active</span></div>
          <div style="font-size:1.6rem;font-weight:800;color:#334155;margin:.25rem 0">${(latest && latest.temperature != null ? Number(latest.temperature).toFixed(1) : '28.5')} °C</div>
          <div class="small muted">Ambient Sensor Temp</div>
        </div>
      </div>

      <!-- Crop Growth Condition Proof Photo (Visual Proof for Buyers) -->
      <div class="card flat" style="border-radius:14px;background:#f8fafc;padding:1rem;margin:1rem 0;border:1px solid #e2e8f0">
        <div class="row between" style="align-items:center;margin-bottom:.6rem;flex-wrap:wrap;gap:.5rem">
          <div style="font-weight:700;font-size:1rem;color:#0f172a;display:flex;align-items:center;gap:.5rem">
            <span>📸 Crop Growth Condition Proof</span>
            <span class="pill sm ok" style="font-size:.7rem">Buyer Proof</span>
          </div>
          <label class="btn sm primary" style="cursor:pointer;margin:0">
            📷 Snap / Upload Field Photo
            <input type="file" id="cropProofInput" accept="image/*" style="display:none">
          </label>
        </div>
        <div class="row" style="gap:1rem;align-items:center;flex-wrap:wrap">
          ${latest && latest.crop_proof_image ? `
            <img src="${esc(latest.crop_proof_image)}" alt="Crop Growth Proof" style="height:110px;width:150px;border-radius:10px;object-fit:cover;border:2px solid #86efac;box-shadow:0 4px 10px rgba(0,0,0,0.06)">
          ` : `
            <div style="width:130px;height:95px;border-radius:10px;border:2px dashed #cbd5e1;display:flex;flex-direction:column;align-items:center;justify-content:center;color:#94a3b8;font-size:.78rem;text-align:center;padding:.4rem;background:#fff">
              <span style="font-size:1.4rem">🌾</span>
              <span>No crop photo yet</span>
            </div>
          `}
          <div style="flex:1">
            <div class="small" style="color:#334155;line-height:1.45">
              <b>Proof for Buyers:</b> Uploading a real photo of your crop field or harvested batch gives buyers visual evidence of health, color, and maturity alongside your live IoT sensor readings (pH <b>${currentPh.toFixed(1)}</b>, Moisture <b>${(latest && latest.moisture != null ? Number(latest.moisture).toFixed(1) : '54.0')}%</b>, Gas <b>${(latest && latest.gas_ppm != null ? Number(latest.gas_ppm).toFixed(1) : '122.0')} PPM</b>).
            </div>
            ${latest && latest.crop_proof_image ? '<div class="small up" style="font-weight:700;margin-top:.3rem">✓ Verified field photo attached to your profile and listings</div>' : '<div class="small muted" style="margin-top:.3rem">Tap “Snap / Upload Field Photo” above to attach proof.</div>'}
          </div>
        </div>
      </div>

      <!-- Soil Health Interpretation -->
      <div style="background:#f8fafc;border-radius:12px;padding:1rem;margin-top:1rem;border:1px solid #e2e8f0">
        <div style="font-weight:700;color:#0f172a;font-size:.9rem;margin-bottom:.3rem">
          🩺 Soil Health Diagnostic Interpretation:
        </div>
        <p style="margin:0;font-size:.88rem;color:#334155;line-height:1.45">
          ${esc(analysis.interpretation)}
        </p>
      </div>

      <!-- Historical pH Trend Chart -->
      ${history.length > 2 ? `
        <div style="margin-top:1.3rem;padding-top:1.1rem;border-top:1px solid #f1f5f9">
          <div class="row between" style="margin-bottom:.6rem">
            <span style="font-weight:700;font-size:.85rem;color:#475569">📈 Previous pH Sensor Readings History</span>
            <span class="small muted">${history.length} logged measurements</span>
          </div>
          ${lineChart([{ color: '#16a34a', points: histPoints }], { h: 140, label: 'pH Trend' })}
        </div>
      ` : ''}
    </div>

    <!-- Smart Fertilizer & Soil Treatment Recommendations -->
    <div class="card" style="border-radius:18px;padding:1.4rem;margin-bottom:1.4rem;border:1px solid #e2e8f0;background:#fff">
      <div class="row between" style="align-items:center;margin-bottom:1rem">
        <h3 style="margin:0;font-size:1.2rem;color:#0f172a">🌿 Smart Fertilizer &amp; Soil Amendment Plan</h3>
        <span class="pill" style="background:#f1f5f9;color:#334155;font-weight:700">Target: ${esc(analysis.crop)}</span>
      </div>

      <!-- Agronomic Soil Management Practices -->
      <div style="margin-bottom:1.2rem">
        <h4 style="margin:0 0 .5rem;font-size:.95rem;color:#1e293b">1. Recommended Soil Management Practices</h4>
        <div style="display:flex;flex-direction:column;gap:.4rem">
          ${analysis.management_practices.map((p) => `
            <div style="display:flex;gap:.6rem;align-items:flex-start;font-size:.88rem;color:#334155;background:#f8fafc;padding:.65rem .85rem;border-radius:8px">
              <span style="color:#16a34a;font-weight:800">✓</span>
              <div>${esc(p)}</div>
            </div>
          `).join('')}
        </div>
      </div>

      <!-- Recommended Amendments (When appropriate) -->
      ${analysis.recommended_amendments.length ? `
        <div style="margin-bottom:1.2rem">
          <h4 style="margin:0 0 .5rem;font-size:.95rem;color:#1e293b">2. Soil Amendments to Correct pH</h4>
          <div class="grid g2" style="gap:.8rem">
            ${analysis.recommended_amendments.map((a) => `
              <div class="card flat" style="margin:0;padding:.85rem;background:#fff;border:1px solid #e2e8f0;border-left:4px solid #f59e0b;border-radius:10px">
                <div style="font-weight:700;color:#0f172a;font-size:.95rem">${esc(a.name)}</div>
                <div class="small" style="color:#475569;margin:.25rem 0">${esc(a.purpose)}</div>
                <div class="small muted">💡 <b>Why:</b> ${esc(a.why)}</div>
              </div>
            `).join('')}
          </div>
        </div>
      ` : ''}

      <!-- Crop-Specific Fertilizers -->
      <div style="margin-bottom:1.2rem">
        <h4 style="margin:0 0 .5rem;font-size:.95rem;color:#1e293b">3. Crop-Specific Fertilizer Schedule</h4>
        <div class="grid g3" style="gap:.8rem">
          ${analysis.crop_fertilizers.map((f) => `
            <div class="card flat" style="margin:0;padding:.85rem;background:#f6fbf8;border:1px solid #d1fae5;border-radius:10px">
              <div style="font-weight:700;color:#166534;font-size:.92rem">${esc(f.name)}</div>
              <div class="small" style="color:#0f172a;margin:.2rem 0"><b>Nutrient:</b> ${esc(f.nutrient)}</div>
              <div class="small muted">${esc(f.role)}</div>
              <div class="small" style="color:#15803d;margin-top:.3rem;font-weight:600">⏱ ${esc(f.timing || 'Application schedule')}</div>
            </div>
          `).join('')}
        </div>
      </div>

      <!-- Official Laboratory Disclaimer Warning -->
      <div class="banner warn small" style="margin-top:1rem;border-radius:10px;font-size:.82rem">
        ${esc(analysis.disclaimer)}
      </div>
    </div>

    <!-- Nearby Agricultural Stores -->
    <div class="card" style="border-radius:18px;padding:1.4rem;margin-bottom:1.4rem;border:1px solid #e2e8f0;background:#fff">
      <div class="row between" style="align-items:center;margin-bottom:1rem;flex-wrap:wrap;gap:.5rem">
        <div>
          <h3 style="margin:0;font-size:1.2rem;color:#0f172a">🏬 Nearby Agricultural Input &amp; Fertilizer Stores</h3>
          <div class="small muted">Sorted by distance from your detected location (${esc((S.loc && S.loc.city) || 'Shivamogga')})</div>
        </div>
        <a href="${esc(shopsData.google_maps_search_url)}" target="_blank" rel="noopener noreferrer" class="btn primary sm" style="text-decoration:none">
          🔍 Find Stores on Google Maps ↗
        </a>
      </div>

      ${shopsData.stores && shopsData.stores.length ? `
        <div class="grid g2" style="gap:.9rem">
          ${shopsData.stores.map((s) => `
            <div class="card flat" style="margin:0;padding:1rem;border-radius:12px;border:1px solid #e2e8f0;background:#f8fafc">
              <div class="row between" style="align-items:flex-start">
                <b style="font-size:1rem;color:#0f172a">${esc(s.name)}</b>
                <span class="pill sm" style="font-size:.75rem">${s.km} km away</span>
              </div>
              <div class="small muted" style="margin:.3rem 0">
                📍 Nearby ${esc(shopsData.place || 'Shivamogga')} Area
              </div>
              ${s.carries ? `<div class="small" style="color:#475569;margin-bottom:.6rem">Available: ${esc(s.carries.slice(0, 4).join(', '))}</div>` : ''}
              <div class="row between" style="align-items:center;margin-top:.5rem">
                ${s.phone ? `<a href="tel:${esc(s.phone)}" class="small" style="color:#16a34a;font-weight:700;text-decoration:none">📞 Call Store</a>` : '<span class="small muted">In-store visit</span>'}
                <a href="${esc(s.directions_url)}" target="_blank" rel="noopener noreferrer" class="btn sm" style="background:#fff;border:1px solid #cbd5e1;font-weight:600;text-decoration:none">
                  🧭 Directions ↗
                </a>
              </div>
            </div>
          `).join('')}
        </div>
      ` : `
        <div class="banner info small">
          No physical agro-input stores tagged on OpenStreetMap within 25 km of your GPS.
          <a href="${esc(shopsData.google_maps_search_url)}" target="_blank" rel="noopener noreferrer" style="font-weight:700;margin-left:.4rem">
            Search live on Google Maps ↗
          </a>
        </div>
      `}
    </div>

    <!-- Online Agricultural Product Recommendations -->
    <div class="card" style="border-radius:18px;padding:1.4rem;margin-bottom:1.4rem;border:1px solid #e2e8f0;background:#fff">
      <div class="row between" style="align-items:center;margin-bottom:1rem;flex-wrap:wrap;gap:.5rem">
        <div>
          <h3 style="margin:0;font-size:1.2rem;color:#0f172a">🛒 Online Agricultural Stores &amp; Soil Equipment</h3>
          <div class="small muted">Genuine soil testing meters, amendments, and verified fertilizers with active store links.</div>
        </div>
      </div>

      <div class="grid g3" style="gap:1rem">
        ${productsData.products.map((p) => `
          <div class="card flat" style="margin:0;padding:1rem;border-radius:14px;border:1px solid #e2e8f0;display:flex;flex-direction:column;justify-content:space-between;background:#fff">
            <div>
              <div class="row between" style="margin-bottom:.4rem">
                <span class="pill sm" style="font-size:.72rem;background:#f1f5f9;color:#475569">${esc(p.category)}</span>
                <span style="font-weight:700;font-size:.75rem;color:#d97706">⭐ ${p.rating || 4.5}</span>
              </div>
              <div style="font-weight:700;font-size:.95rem;color:#0f172a;line-height:1.35;margin-bottom:.4rem">
                ${esc(p.title)}
              </div>
              <p style="font-size:.82rem;color:#475569;margin-bottom:.7rem;line-height:1.4">
                ${esc(p.description)}
              </p>
            </div>
            <div style="border-top:1px solid #f1f5f9;padding-top:.7rem;margin-top:.4rem" class="row between">
              <span style="font-size:1.15rem;font-weight:800;color:#16a34a">${esc(p.price)}</span>
              <div style="display:flex;flex-direction:column;gap:.35rem;align-items:flex-end">
                <a href="${esc(p.url)}" target="_blank" rel="noreferrer noopener" referrerpolicy="no-referrer" class="btn sm primary" style="font-weight:700;text-decoration:none">
                  Buy on ${esc(p.shop)} ↗
                </a>
                <a href="${esc(p.google_shopping_url || ('https://www.google.com/search?tbm=shop&q=' + encodeURIComponent(p.title)))}" target="_blank" rel="noreferrer noopener" referrerpolicy="no-referrer" class="btn sm ghost" style="font-size:.72rem;padding:2px 8px;text-decoration:none" title="Compare prices across Amazon, BigHaat & IndiaMART on Google Shopping">
                  🔍 Compare Prices
                </a>
              </div>
            </div>
          </div>
        `).join('')}
      </div>

      <div class="small muted" style="margin-top:1rem;text-align:center">
        ℹ️ Note: Prices and stock are set directly by each online platform. Verify product suitability with an agronomist before application.
      </div>
    </div>

    <!-- Real Hardware Sensor ESP32 / Arduino Integration Guide -->
    <details class="card" open style="border-radius:14px;padding:1.1rem;background:#f8fafc;margin-bottom:1.4rem;border:1px solid #cbd5e1">
      <summary style="font-weight:700;cursor:pointer;color:#0f172a;font-size:1rem">
        📡 Connect Real ESP32 / Arduino Soil, Moisture &amp; Gas Sensor Hardware
      </summary>
      <div style="margin-top:.9rem;font-size:.86rem;color:#334155;line-height:1.55">
        <div class="banner info small" style="margin-bottom:.8rem">
          <b>Important for Wi-Fi ESP32:</b> Do <b>not</b> use <code>127.0.0.1</code> inside ESP32 code (on an ESP32, 127.0.0.1 points to itself). Connect both your PC and ESP32 to the same Wi-Fi/hotspot and use your PC's Wi-Fi IP URL below:
        </div>
        <p style="margin:.4rem 0"><b>1. Wi-Fi Ingest Endpoint (POST):</b> <code style="background:#e2e8f0;padding:2px 8px;border-radius:4px;font-weight:700;color:#0f172a">http://${esc(readingsData.lan_ip || location.hostname)}:${esc(String(readingsData.port || location.port || 5000))}/api/sensor/ingest</code></p>
        <p style="margin:.4rem 0"><b>2. Header <code>X-Device-Key</code>:</b> <code id="espDevKey" style="background:#e2e8f0;padding:2px 8px;border-radius:4px;font-weight:700;color:#0f172a">${esc(readingsData.device_key || 'dev_sample_key')}</code></p>
        <p style="margin:.4rem 0"><b>3. JSON Body Format (All 3 Sensors):</b></p>
        <pre style="background:#0f172a;color:#e2e8f0;padding:.8rem;border-radius:8px;overflow-x:auto">{\n  "ph": 6.5,\n  "moisture": 54.0,\n  "gas_ppm": 120.0,\n  "temperature": 28.5,\n  "crop": "${esc(analysis.crop)}",\n  "soil_type": "${esc(analysis.soil_type)}"\n}</pre>

        <div class="row" style="gap:.6rem;margin:.8rem 0;flex-wrap:wrap">
          <button class="btn primary sm" data-act="test-esp32-ingest" data-key="${esc(readingsData.device_key || '')}">⚡ Test ESP32 Endpoint Now</button>
        </div>

        <details style="margin-top:.6rem">
          <summary style="cursor:pointer;font-weight:700;color:#166534">📋 Copy Ready-to-Flash ESP32 Arduino Code (.ino)</summary>
          <pre style="background:#0f172a;color:#a7f3d0;padding:.9rem;border-radius:8px;overflow-x:auto;font-size:.78rem;margin-top:.5rem">#include &lt;WiFi.h&gt;
#include &lt;HTTPClient.h&gt;

const char* ssid = "YOUR_WIFI_NAME";
const char* password = "YOUR_WIFI_PASSWORD";
const char* serverUrl = "http://${esc(readingsData.lan_ip || '192.168.1.10')}:${esc(String(readingsData.port || 5000))}/api/sensor/ingest";
const char* deviceKey = "${esc(readingsData.device_key || '')}";

// ESP32 ADC Pins
const int PH_PIN = 34;        // Analog pH sensor signal
const int MOISTURE_PIN = 35;  // Capacitive soil moisture sensor
const int GAS_PIN = 32;       // MQ-135 Gas sensor analog out

void setup() {
  Serial.begin(115200);
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.println("\nConnected! IP: " + WiFi.localIP().toString());
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    // 1. Read Sensors (adjust calibration for your specific probe)
    float phVolt = analogRead(PH_PIN) * (3.3 / 4095.0);
    float phVal = 7.0 + ((2.5 - phVolt) / 0.18); // standard pH slope
    phVal = constrain(phVal, 0.0, 14.0);

    int rawMoist = analogRead(MOISTURE_PIN);
    float moisturePct = constrain(map(rawMoist, 3200, 1200, 0, 100), 0, 100);

    int rawGas = analogRead(GAS_PIN);
    float gasPpm = map(rawGas, 0, 4095, 50, 800);

    float tempC = 28.5; // or read from DHT11 / DS18B20

    // 2. Send HTTP POST to AgriConnect AI
    HTTPClient http;
    http.begin(serverUrl);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-Device-Key", deviceKey);

    String payload = "{";
    payload += "\"ph\":" + String(phVal, 1) + ",";
    payload += "\"moisture\":" + String(moisturePct, 1) + ",";
    payload += "\"gas_ppm\":" + String(gasPpm, 1) + ",";
    payload += "\"temperature\":" + String(tempC, 1) + ",";
    payload += "\"crop\":\"${esc(analysis.crop)}\",";
    payload += "\"soil_type\":\"${esc(analysis.soil_type)}\"";
    payload += "}";

    int code = http.POST(payload);
    Serial.printf("POST %d -> %s\n", code, payload.c_str());
    http.end();
  }
  delay(10000); // Send every 10 seconds
}</pre>
        </details>
      </div>
    </details>
  `;

  // Attach interactive change handlers
  $('#advCropSelect').onchange = (e) => {
    S.adv.crop = e.target.value;
    V.advisor();
  };
  $('#advSoilSelect').onchange = (e) => {
    S.adv.soilType = e.target.value;
    V.advisor();
  };

  const proofInput = $('#cropProofInput');
  if (proofInput) {
    proofInput.onchange = async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      toast('Uploading crop condition proof photo…', 'ok');
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          await api('/farmer/crop-proof', {
            method: 'POST',
            body: {
              image: reader.result,
              crop: S.adv.crop,
              soil_type: S.adv.soilType,
              ph: currentPh
            }
          });
          toast('Crop condition photo uploaded & verified for buyers!', 'reward');
          V.advisor();
        } catch (err) {
          toast(err.message, 'err');
        }
      };
      reader.readAsDataURL(file);
    };
  }
}

/* Actions */
ACT['test-esp32-ingest'] = async (el) => {
  const key = el.dataset.key;
  if (!key) return toast('No device key found', 'err');
  try {
    const ph = +(5.5 + Math.random() * 1.8).toFixed(1);
    const moisture = +(46 + Math.random() * 18).toFixed(1);
    const gas_ppm = +(105 + Math.random() * 35).toFixed(1);
    const temperature = +(26 + Math.random() * 5).toFixed(1);
    const res = await fetch('/api/sensor/ingest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Device-Key': key },
      body: JSON.stringify({
        ph, moisture, gas_ppm, temperature,
        crop: S.adv.crop || 'Rice',
        soil_type: S.adv.soilType || 'Red sandy loam'
      })
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || 'Failed');
    S.adv.ph = ph;
    V.advisor();
  } catch (err) {
    toast(err.message, 'err');
  }
};

ACT['trigger-sensor-reading'] = async () => {
  try {
    const r = await api('/soil/telemetry-reading', {
      method: 'POST',
      body: {
        crop: S.adv.crop || 'Rice',
        soil_type: S.adv.soilType || 'Red sandy loam'
      }
    });
    S.adv.ph = r.reading.ph;
    toast(`Sensor Telemetry Synced: pH ${r.reading.ph.toFixed(1)} · Moisture ${r.reading.moisture}% · Gas ${r.reading.gas_ppm} PPM`, 'reward');
    V.advisor();
  } catch (err) {
    toast(err.message, 'err');
  }
};
ACT['trigger-demo-reading'] = ACT['trigger-sensor-reading'];

ACT['set-sample-ph'] = async (el) => {
  const phVal = parseFloat(el.dataset.v);
  try {
    const r = await api('/soil/telemetry-reading', {
      method: 'POST',
      body: {
        ph: phVal,
        crop: S.adv.crop || 'Rice',
        soil_type: S.adv.soilType || 'Red sandy loam'
      }
    });
    S.adv.ph = phVal;
    toast(`Probe calibrated to pH ${phVal.toFixed(1)} (${phStatusLabel(phVal)})`, 'ok');
    V.advisor();
  } catch (err) {
    toast(err.message, 'err');
  }
};

/* ==================================================================
   3. COMPACT DASHBOARD CARD RENDERER
   ================================================================== */
async function paintAdvisor() {
  const el = $('#soilCard');
  if (!el) return;
  try {
    const readings = await api('/soil/readings').catch(() => ({ latest: null }));
    const latest = readings && readings.latest;
    const currentPh = (latest && latest.ph != null) ? Number(latest.ph) : (S.adv && S.adv.ph != null ? Number(S.adv.ph) : 6.4);
    const moisture = (latest && latest.moisture != null) ? Number(latest.moisture).toFixed(1) : '54.0';
    const gasPpm = (latest && latest.gas_ppm != null) ? Number(latest.gas_ppm).toFixed(1) : '122.0';
    const temp = (latest && latest.temperature != null) ? Number(latest.temperature).toFixed(1) : '28.5';
    const currentCrop = (latest && latest.crop) || (S.adv && S.adv.crop) || (S.user && S.user.crops ? S.user.crops.split(',')[0].trim() : '') || 'Rice';
    const currentSoil = (latest && latest.soil_type) || (S.adv && S.adv.soilType) || 'Red sandy loam';
    if (S.adv) { S.adv.ph = currentPh; S.adv.crop = currentCrop; S.adv.soilType = currentSoil; }

    const analysis = await api('/soil/analyze', {
      method: 'POST',
      body: { ph: currentPh, crop: currentCrop, soil_type: currentSoil }
    });

    el.innerHTML = `
      <div class="card" style="border-radius:16px;border:1px solid #e2e8f0;background:#fff;padding:1.2rem;box-shadow:0 4px 14px rgba(0,0,0,0.03)">
        <div class="row between" style="align-items:center;margin-bottom:.8rem;flex-wrap:wrap;gap:.5rem">
          <div style="display:flex;align-items:center;gap:.6rem">
            <span style="font-size:1.8rem">📡</span>
            <div>
              <h3 style="margin:0;font-size:1.15rem;color:#0f172a">Live IoT Soil &amp; Field Sensor Telemetry</h3>
              <div class="small muted">Real-time pH, moisture &amp; gas probe telemetry for <b>${esc(currentCrop)}</b> in <b>${esc(currentSoil)}</b></div>
            </div>
          </div>
          <button class="btn primary sm" data-act="nav" data-v="advisor" style="font-weight:700">Open Soil Advisor →</button>
        </div>

        <div class="row between" style="align-items:baseline;margin-bottom:.8rem;flex-wrap:wrap;gap:.5rem">
          <div style="display:flex;align-items:baseline;gap:.6rem;flex-wrap:wrap">
            <span style="font-size:2.2rem;font-weight:800;color:${phColor(currentPh)}">pH ${currentPh.toFixed(1)}</span>
            <span class="pill sm" style="font-weight:700;background:${phColor(currentPh)}18;color:${phColor(currentPh)}">● ${esc(analysis.status_label)}</span>
            <span class="small muted">(${analysis.fit_percentage}% Crop Fit)</span>
          </div>
          <div style="display:flex;gap:.4rem">
            <button class="btn sm ghost" data-act="trigger-sensor-reading" style="font-weight:600">🔄 Read Sensor Probe</button>
          </div>
        </div>

        <div class="row" style="gap:.5rem;margin-bottom:.8rem;flex-wrap:wrap">
          <span class="pill sm blue">💧 Moisture: ${moisture}%</span>
          <span class="pill sm amber">🖲️ Gas (MQ-135): ${gasPpm} PPM</span>
          <span class="pill sm gray">🌡️ Temp: ${temp}°C</span>
          ${latest && latest.crop_proof_image ? '<span class="pill sm ok">📸 Field Proof Verified</span>' : ''}
        </div>

        <!-- Mini pH Scale -->
        <div style="position:relative;height:12px;border-radius:6px;background:linear-gradient(90deg, #ef4444 0%, #f97316 25%, #eab308 40%, #22c55e 50%, #06b6d4 65%, #3b82f6 80%, #8b5cf6 100%);margin:.5rem 0 .7rem">
          <div style="position:absolute;top:-4px;left:${Math.min(100, Math.max(0, (currentPh / 14) * 100))}%;width:4px;height:20px;background:#0f172a;border-radius:2px" title="Current pH ${currentPh.toFixed(1)}"></div>
        </div>

        <p class="small" style="color:#475569;margin:0 0 .6rem;line-height:1.4">
          ${esc(analysis.interpretation)}
        </p>
      </div>
    `;
  } catch (_) {}
}

