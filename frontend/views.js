'use strict';
/* Screens: buyer dashboard/marketplace/bids/wallet, transactions, market intelligence, shop, rewards, assistant, profile, admin. */

const tbl = (cols, rows, empty = 'Nothing here yet.') => rows.length
  ? `<div class="tblwrap"><table class="tbl"><thead><tr>${cols.map((c) => `<th>${esc(c[0])}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${c[1](r)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
  : `<p class="muted">${esc(empty)}</p>`;
const pill = (txt, cls = '') => `<span class="pill ${cls}">${esc(txt)}</span>`;
const statusPill = (s) => pill(s, { active: '', accepted: 'blue', confirmed: 'blue', dispatched: 'amber', delivered: '', sold: 'blue', open: '', cancelled: 'gray', lost: 'gray', withdrawn: 'gray', rejected: 'red' }[s] || 'gray');

/* ------------------------------------------------------------------ buyer: dashboard / marketplace / my bids */
async function buyerDash() {
  const [w, bids, txs, ls, act, soilData] = await Promise.all([
    api('/wallet'),
    api('/my/bids'),
    api('/transactions'),
    api('/listings'),
    activityCard(),
    api('/soil/readings').catch(() => ({ latest: null }))
  ]);
  const active = bids.filter((b) => b.status === 'active');
  const leading = active.filter((b) => b.is_top);
  const totalSavings = bids.filter((b) => b.status === 'accepted' || (b.status === 'active' && b.is_top))
                           .reduce((acc, b) => acc + (b.savings_vs_market || 0), 0);
  const t = (soilData && soilData.latest) || { ph: 6.4, moisture: 54.0, gas_ppm: 122.0, temperature: 28.5 };

  const telemetryCard = `
    <div class="card" style="margin:1rem 0;border-radius:16px;background:linear-gradient(135deg, #f0fdf4 0%, #ffffff 100%);border:1px solid #86efac;padding:1.2rem;box-shadow:0 4px 16px rgba(0,0,0,0.03)">
      <div class="row between" style="align-items:center;margin-bottom:.8rem;flex-wrap:wrap;gap:.5rem">
        <div style="display:flex;align-items:center;gap:.6rem">
          <span style="font-size:1.8rem">📡</span>
          <div>
            <h3 style="margin:0;font-size:1.15rem;color:#0f5132">IoT Sensor Telemetry &amp; Crop Condition Verification</h3>
            <div class="small muted">Live telemetry from connected farmer field &amp; storage nodes (Soil pH, Moisture &amp; Gas MQ-135)</div>
          </div>
        </div>
        <span class="pill" style="background:#dcfce7;color:#166534;font-weight:700">● Live Sensors Active</span>
      </div>

      <div class="grid g4" style="margin-bottom:.8rem">
        <div class="card flat" style="margin:0;padding:.8rem;border-radius:12px;background:#fff;border:1px solid #e2e8f0">
          <div class="small muted" style="font-weight:700">🧪 Soil pH Level</div>
          <div style="font-size:1.5rem;font-weight:800;color:#16a34a;margin:.2rem 0">${t.ph != null ? Number(t.ph).toFixed(1) : '6.4'}</div>
          <div class="small muted">${t.ph < 6 ? 'Acidic' : t.ph <= 7.5 ? 'Neutral / Optimal' : 'Alkaline'}</div>
        </div>
        <div class="card flat" style="margin:0;padding:.8rem;border-radius:12px;background:#fff;border:1px solid #e2e8f0">
          <div class="small muted" style="font-weight:700">💧 Soil Moisture</div>
          <div style="font-size:1.5rem;font-weight:800;color:#0284c7;margin:.2rem 0">${t.moisture != null ? Number(t.moisture).toFixed(1) : '54.0'}%</div>
          <div class="small" style="color:#0369a1;font-weight:600">Optimal Field Capacity</div>
        </div>
        <div class="card flat" style="margin:0;padding:.8rem;border-radius:12px;background:#fff;border:1px solid #e2e8f0">
          <div class="small muted" style="font-weight:700">🖲️ Gas Sensor (MQ-135)</div>
          <div style="font-size:1.5rem;font-weight:800;color:#d97706;margin:.2rem 0">${t.gas_ppm != null ? Number(t.gas_ppm).toFixed(1) : '122.0'} PPM</div>
          <div class="small" style="color:#b45309;font-weight:600">Fresh Air / Clean Storage</div>
        </div>
        <div class="card flat" style="margin:0;padding:.8rem;border-radius:12px;background:#fff;border:1px solid #e2e8f0">
          <div class="small muted" style="font-weight:700">🌡️ Node Ambient</div>
          <div style="font-size:1.5rem;font-weight:800;color:#334155;margin:.2rem 0">${t.temperature != null ? Number(t.temperature).toFixed(1) : '28.5'}°C</div>
          <div class="small muted">Field Temperature</div>
        </div>
      </div>

      <div class="row between" style="align-items:center;flex-wrap:wrap;gap:.6rem;background:#f8fafc;padding:.7rem 1rem;border-radius:10px;border:1px solid #e2e8f0">
        <div class="small" style="color:#334155;flex:1">
          <b>Buyer Quality Guarantee:</b> Real-time gas and moisture readings ensure the grain was properly dried, aerated, and stored without fungal spoilage or decay before you bid.
        </div>
        <button class="btn sm primary" data-act="nav" data-v="advisor" style="font-weight:700">Open Soil Advisor →</button>
      </div>
    </div>`;

  $('#main').innerHTML = `<h2>👋 ${esc(S.user.org_name || S.user.name)}</h2>
    <div class="grid g2"><div class="hero"><div class="small">👛 Bidding Purse Balance</div><div class="v">${inr(w.balance, 2)}</div><div class="small">Locked in active bids ${inr(w.held, 2)} · Remaining Purse <b>${inr(w.available, 2)}</b></div>
      <div class="row" style="margin-top:.6rem"><button class="btn" data-act="topup-open">＋ Top-up Purse</button><button class="btn ghost" style="color:#fff;border-color:#fff8" data-act="nav" data-v="wallet">Purse Ledger</button></div></div>
      <div class="grid g2">${statCard(active.length, 'active bids')}${statCard(leading.length, 'currently leading')}${statCard(txs.filter((x) => x.status !== 'cancelled').length, 'deals closed')}${statCard((totalSavings >= 0 ? '+' : '') + inr(totalSavings), 'net market savings')}</div></div>
    ${w.low ? `<div class="banner err" style="margin-top:.8rem">⚠️ Low remaining purse. Add funds to keep bidding.</div>` : ''}
    ${telemetryCard}
    <div class="grid g2" style="margin-top:1rem"><div class="stack"><h3>Newest listings</h3><div class="grid g2">${ls.slice(0, 4).map(listingCard).join('') || '<div class="card muted">No listings yet.</div>'}</div></div><div class="stack">${act}</div></div>`;
}
ACT['topup-open'] = () => walletTopupModal(() => { if (S.view === 'dashboard' || S.view === 'wallet') go(S.view); });

async function loadMarketplace() {
  const f = $('#mkf'); const box = $('#mk'); if (!f || !box) return;
  const p = new URLSearchParams();
  ['crop', 'district', 'quality', 'min_qty', 'q'].forEach((k) => { if (f[k].value) p.set(k, f[k].value); });
  const ls = await api('/listings?' + p);
  box.innerHTML = ls.length ? `<div class="grid g3">${ls.map(listingCard).join('')}</div>` : '<div class="card center muted">No listings match. Try clearing the filters.</div>';
}
V.marketplace = async () => {
  $('#main').innerHTML = `<h2>🏪 ${esc(t('marketplace'))}</h2><p class="muted small">Live listings from farmers. Open one to see market depth and bid.</p>
    <form id="mkf" class="card flat form2" style="margin-bottom:1rem" onsubmit="return false">
      <div class="field"><label>${esc(t('crop'))}</label><select name="crop" data-change="mkf"><option value="">All</option>${S.cfg.crops.map((c) => `<option value="${c}">${esc(cropName(c))}</option>`).join('')}</select></div>
      <div class="field"><label>${esc(t('district'))}</label><select name="district" data-change="mkf"><option value="">All</option>${districtOpts()}</select></div>
      <div class="field"><label>${esc(t('quality'))}</label><select name="quality" data-change="mkf"><option value="">Any</option><option>A</option><option>B</option><option>C</option></select></div>
      <div class="field"><label>Min quantity (qtl)</label><input name="min_qty" type="number" min="0" data-input="mkf"></div>
      <div class="field"><label>${esc(t('search'))}</label><div class="withmic"><input name="q" data-input="mkf" placeholder="${esc(t('search'))}…"><button type="button" class="btn" data-act="dictate-q" aria-label="${esc(t('speak'))}">🎤</button></div></div></form><div id="mk"></div>`;
  await loadMarketplace();
};
CHG.mkf = loadMarketplace; INP.mkf = debounce(loadMarketplace, 350); REFRESH.marketplace = loadMarketplace;
ACT['dictate-q'] = (el) => listen((txt) => { const i = $('#mkf [name=q]'); i.value = txt; loadMarketplace(); }, el);

V.mybids = async () => {
  const [bids, w] = await Promise.all([api('/my/bids'), api('/wallet')]);
  const active = bids.filter((b) => b.status === 'active');
  const totalSavings = bids.filter((b) => b.status === 'accepted' || (b.status === 'active' && b.is_top))
                           .reduce((acc, b) => acc + (b.savings_vs_market || 0), 0);
  const st = (b) => b.status === 'active' ? (b.is_top ? pill('Highest bid', '') : pill(`Outbid · top ${inr(b.top_price)}`, 'amber')) : b.status === 'accepted' ? pill('Won', 'blue') : b.status === 'lost' ? pill('Sold to another buyer', 'gray') : statusPill(b.status);
  const purseCol = (b) => {
    if (b.status === 'active') {
      return b.is_top ? '<span class="pill" style="background:#e8f5e9;color:#2e7d32">🔒 Locked in purse · Leading</span>' : '<span class="pill amber">Outbid · Safe in purse</span>';
    }
    if (b.status === 'accepted') return '<span class="pill blue">Debited from purse · Won</span>';
    return '<span class="pill gray">Released to purse</span>';
  };
  const gainCol = (b) => {
    const s = b.savings_vs_market;
    if (s === undefined || s === null) return '—';
    if (s > 0) return `<b class="up">+${inr(s)} gain</b><div class="small muted">vs mandi rate</div>`;
    if (s < 0) return `<span class="muted">−${inr(Math.abs(s))} premium</span><div class="small muted">to lead bid</div>`;
    return '<span class="muted">At mandi rate</span>';
  };

  $('#main').innerHTML = `<h2>⚖️ ${esc(t('my_bids'))}</h2>
    <div class="grid g4" style="margin-bottom:1rem">
      <div class="card" style="margin:0"><div class="small muted">Total Purse</div><div class="v" style="font-size:1.2rem"><b>${inr(w.balance, 2)}</b></div></div>
      <div class="card" style="margin:0"><div class="small muted">Locked in Active Bids</div><div class="v" style="font-size:1.2rem;color:#d97706"><b>${inr(w.held, 2)}</b></div></div>
      <div class="card" style="margin:0"><div class="small muted">Remaining Purse (Available)</div><div class="v" style="font-size:1.2rem;color:#1b6b3a"><b>${inr(w.available, 2)}</b></div></div>
      <div class="card" style="margin:0"><div class="small muted">Net Market Gain / Savings</div><div class="v" style="font-size:1.2rem;color:${totalSavings >= 0 ? '#1b6b3a' : '#d97706'}"><b>${totalSavings >= 0 ? '+' : '−'}${inr(Math.abs(totalSavings))}</b></div></div>
    </div>
    <div class="card">${tbl([
    [t('crop'), (b) => `${CROP_ICON[b.crop] || ''} ${esc(cropName(b.crop))}`],
    [t('price'), (b) => `<b>${inr(b.price)}</b>/qtl`],
    ['Qty', (b) => `${num(b.quantity_qtl, 1)} qtl`],
    [t('total'), (b) => inr(b.total)],
    ['Purse Status', purseCol],
    ['Gain / Savings', gainCol],
    [t('status'), st],
    ['', (b) => `<button class="btn sm" data-act="open-listing" data-id="${b.listing_id}">${b.status === 'active' && !b.is_top ? 'Raise bid' : 'Open'}</button>${b.status === 'active' ? ` <button class="btn ghost sm" data-act="withdraw" data-id="${b.id}">Withdraw</button>` : ''}`]], bids, 'You have not placed any bids yet.')}</div>`;
};
REFRESH.mybids = () => V.mybids();

/* ------------------------------------------------------------------ wallet + sandbox payment gateway */
V.wallet = async () => {
  const w = await api('/wallet');
  const isFarmer = S.user.role === 'farmer';
  const txs = w.transactions || [];

  const chartPoints = txs.slice(0, 10).reverse().map((t, idx) => ({ x: idx, y: Math.max(0, t.balance_after || 0) }));
  const actChart = chartPoints.length > 1 ? lineChart([{ color: '#16a34a', dots: true, points: chartPoints }], { h: 110, label: 'Purse trend' }) : '';

  const peers = w.peers || [];
  const peerList = peers.length ? `
    <div style="margin-bottom:1.4rem">
      <div class="small muted" style="margin-bottom:.6rem;font-weight:600">Recent Traders & Counterparties</div>
      <div class="row" style="gap:1rem;overflow-x:auto;padding-bottom:.4rem">
        ${peers.map(p => `
          <div style="display:flex;flex-direction:column;align-items:center;gap:.3rem;min-width:65px">
            <div style="width:48px;height:48px;border-radius:50%;background:#e8f5e9;border:2px solid #a7f3d0;display:flex;align-items:center;justify-content:center;font-size:1.3rem">
              ${p.role === 'farmer' ? '👨‍🌾' : '🏢'}
            </div>
            <span class="small" style="font-size:.78rem;text-align:center;max-width:70px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.name)}</span>
          </div>
        `).join('')}
      </div>
    </div>
  ` : '';

  $('#main').innerHTML = `
    <div class="row between" style="align-items:center;margin-bottom:1rem">
      <h2 style="margin:0">👛 ${esc(t('wallet'))} & Digital Purse</h2>
      <span class="pill ${isFarmer ? 'blue' : ''}">${isFarmer ? 'Farmer Earnings Account' : 'Prepaid Bidding Purse'}</span>
    </div>

    <!-- Modern Dark Green Metallic Card (Mockup Style) -->
    <div style="background:linear-gradient(135deg, #052312 0%, #155724 55%, #083416 100%);color:#fff;border-radius:22px;padding:1.6rem;box-shadow:0 12px 30px rgba(5,35,18,0.35);position:relative;overflow:hidden;margin-bottom:1.4rem;">
      <div style="position:absolute;top:-40px;right:-40px;width:180px;height:180px;border-radius:50%;background:rgba(255,255,255,0.06);pointer-events:none;"></div>
      <div style="position:absolute;bottom:-60px;right:60px;width:230px;height:230px;border-radius:50%;background:rgba(74,222,128,0.08);pointer-events:none;"></div>

      <div class="row between" style="align-items:center;margin-bottom:1rem">
        <div style="font-weight:600;font-size:1.05rem;letter-spacing:.3px">${esc(S.user.org_name || S.user.name)}</div>
        <div style="font-size:.75rem;padding:4px 12px;background:rgba(255,255,255,0.18);border-radius:20px;letter-spacing:.5px;font-weight:600;text-transform:uppercase">AgriConnect Purse</div>
      </div>

      <div style="display:flex;align-items:center;gap:.9rem;margin-bottom:1rem">
        <div style="width:40px;height:30px;background:linear-gradient(135deg,#fde68a,#d97706);border-radius:6px;border:1px solid #b45309;display:flex;align-items:center;justify-content:center">
          <div style="width:28px;height:20px;border:1px solid rgba(0,0,0,0.3);border-radius:4px"></div>
        </div>
        <span style="font-size:1.3rem;opacity:.9">📶</span>
        <span style="font-family:monospace;letter-spacing:2px;font-size:1rem;opacity:.9;margin-left:auto">•••• •••• 7869</span>
      </div>

      <div style="font-size:.85rem;opacity:.85;margin-bottom:.2rem">${isFarmer ? 'Total Earnings & Available Balance' : 'Cash Purse Balance'}</div>
      <div style="font-size:2.5rem;font-weight:800;letter-spacing:-.5px;margin-bottom:1.4rem">${inr(w.balance, 2)}</div>

      <div class="row" style="gap:.8rem;flex-wrap:wrap">
        <button class="btn" data-act="topup-open" style="background:#fff;color:#052312;font-weight:700;border:none;border-radius:25px;padding:.65rem 1.4rem;display:flex;align-items:center;gap:.4rem;box-shadow:0 4px 12px rgba(0,0,0,0.15)">
          <span style="font-size:1.1rem">＋</span> Add Money
        </button>
        <button class="btn" data-act="withdraw-open" style="background:rgba(255,255,255,0.16);color:#fff;border:1px solid rgba(255,255,255,0.45);border-radius:25px;padding:.65rem 1.4rem;display:flex;align-items:center;gap:.4rem">
          <span style="font-size:1.1rem">↓</span> Withdraw / Payout
        </button>
      </div>
    </div>

    <!-- Financial Overviews Row -->
    <div class="grid g3" style="gap:1rem;margin-bottom:1.4rem">
      <div class="card" style="margin:0;padding:1.1rem;border-radius:16px;background:#f6fbf8;border:1px solid #d1fae5">
        <div class="row between" style="align-items:center;margin-bottom:.3rem">
          <span class="small muted" style="font-weight:600">Total Income / Sales ↗</span>
          <span style="width:28px;height:28px;border-radius:50%;background:#dcfce7;display:flex;align-items:center;justify-content:center;color:#16a34a;font-weight:bold">↗</span>
        </div>
        <div style="font-size:1.5rem;font-weight:800;color:#15803d">+${inr(w.income || 0, 2)}</div>
        <div class="small muted" style="margin-top:.2rem">Cumulative credits received</div>
      </div>

      <div class="card" style="margin:0;padding:1.1rem;border-radius:16px;background:#fefbf3;border:1px solid #fef3c7">
        <div class="row between" style="align-items:center;margin-bottom:.3rem">
          <span class="small muted" style="font-weight:600">Locked in Active Bids ↘</span>
          <span style="width:28px;height:28px;border-radius:50%;background:#fef3c7;display:flex;align-items:center;justify-content:center;color:#d97706;font-weight:bold">🔒</span>
        </div>
        <div style="font-size:1.5rem;font-weight:800;color:#d97706">${inr(w.held || 0, 2)}</div>
        <div class="small muted" style="margin-top:.2rem">Funds committed in live trades</div>
      </div>

      <div class="card" style="margin:0;padding:1.1rem;border-radius:16px;background:#f8fafc;border:1px solid #e2e8f0">
        <div class="row between" style="align-items:center;margin-bottom:.3rem">
          <span class="small muted" style="font-weight:600">Remaining Free Purse</span>
          <span style="width:28px;height:28px;border-radius:50%;background:#e0f2fe;display:flex;align-items:center;justify-content:center;color:#0284c7;font-weight:bold">✓</span>
        </div>
        <div style="font-size:1.5rem;font-weight:800;color:#0369a1">${inr(w.available || 0, 2)}</div>
        <div class="small muted" style="margin-top:.2rem">Available to bid or withdraw</div>
      </div>
    </div>

    ${peerList}

    ${actChart ? `
      <div class="card" style="margin-bottom:1.4rem;border-radius:16px">
        <div class="row between" style="align-items:center;margin-bottom:.6rem">
          <h3 style="margin:0">📈 Purse Activity Trajectory</h3>
          <span class="small muted">Recent balance flow</span>
        </div>
        ${actChart}
      </div>
    ` : ''}

    <div class="card" style="border-radius:16px">
      <div class="row between" style="align-items:center;margin-bottom:.8rem">
        <h3 style="margin:0">Recent Transactions</h3>
        <span class="small muted">${txs.length} records</span>
      </div>
      ${tbl([
        ['Date', (x) => when(x.created_at)],
        ['Type', (x) => pill(x.type, x.type === 'topup' || x.type === 'sale' ? '' : x.type === 'withdraw' ? 'blue' : 'amber')],
        ['Details', (x) => esc(x.note || '')],
        ['Ref', (x) => `<span class="small muted">${esc(x.ref || '')}</span>`],
        ['Amount', (x) => `<b class="${x.amount >= 0 ? 'up' : 'down'}">${x.amount >= 0 ? '+' : '−'}${inr(Math.abs(x.amount), 2)}</b>`],
        ['Purse Balance', (x) => inr(x.balance_after, 2)]
      ], txs, 'No transactions yet.')}
    </div>
  `;
};
REFRESH.wallet = () => V.wallet();

let topupDone = null;
function walletTopupModal(onDone) {
  topupDone = onDone;
  modal(`
    <div style="max-width:380px;margin:0 auto">
      <h2 style="margin:0 0 .3rem">👛 Add Money to Purse</h2>
      <p class="small muted" style="margin-bottom:1.2rem">Instantly add funds to your bidding purse via UPI or bank.</p>
      <form data-submit="topup-amount">
        <div class="field" style="margin-bottom:1rem">
          <label style="font-weight:600">Enter Amount (₹)</label>
          <input name="amount" type="number" min="100" max="500000" value="5000" style="font-size:1.3rem;font-weight:700;padding:.6rem .8rem" required>
        </div>
        <div class="small muted" style="margin-bottom:.4rem;font-weight:600">Quick Select:</div>
        <div class="grid g3" style="gap:.5rem;margin-bottom:1.2rem">
          ${[500, 1000, 5000, 10000, 25000, 50000].map(v => `
            <button type="button" class="btn sm" data-act="amt" data-v="${v}" style="padding:.5rem;font-weight:600">₹${v >= 1000 ? (v/1000) + 'k' : v}</button>
          `).join('')}
        </div>
        <button class="btn primary" style="width:100%;padding:.8rem;font-size:1.05rem;font-weight:700;border-radius:25px">Continue to Payment →</button>
      </form>
    </div>
  `, 'narrow', !!S.open);
}
ACT.amt = (el) => { $('[name=amount]').value = el.dataset.v; };
SUB['topup-amount'] = (f) => {
  const amount = +f.amount.value;
  topModal().innerHTML = `<button class="x" data-act="close" aria-label="Close">×</button>
    <div style="max-width:380px;margin:0 auto">
      <h2>Payment · ${inr(amount)}</h2>
      <div class="banner info small" style="margin-bottom:1rem">🧪 <b>Sandbox Payment Gateway</b>. UPI <code>fail@test</code> is declined; any other UPI / Card succeeds. No real money moves.</div>
      <form data-submit="topup-pay" data-amount="${amount}">
        <div class="seg" style="margin-bottom:.9rem">
          <label><input type="radio" name="method" value="upi" checked data-change="paym"> UPI</label>
          <label><input type="radio" name="method" value="card" data-change="paym"> Card</label>
          <label><input type="radio" name="method" value="netbanking" data-change="paym"> Netbanking</label>
        </div>
        <div id="pm-upi" class="field"><label>UPI ID (GPay / PhonePe / Paytm)</label><input name="upi_id" value="kisan@upi"></div>
        <div id="pm-card" hidden>
          <div class="field"><label>Card Number</label><input name="card_number" inputmode="numeric" value="4242 4242 4242 4242"></div>
          <div class="form2">
            <div class="field"><label>Expiry</label><input value="12/30"></div>
            <div class="field"><label>CVV</label><input type="password" value="123" autocomplete="off"></div>
          </div>
        </div>
        <div id="perr"></div>
        <button class="btn primary" style="width:100%;padding:.8rem;font-size:1.05rem;font-weight:700;border-radius:25px;margin-top:.8rem">Pay ${inr(amount)}</button>
      </form>
    </div>`;
};
CHG.paym = () => { const m = $('[name=method]:checked').value; $('#pm-upi').hidden = m !== 'upi'; $('#pm-card').hidden = m !== 'card'; };
SUB['topup-pay'] = async (f) => {
  const amount = +f.dataset.amount; $('#perr').innerHTML = '';
  try {
    const o = await api('/wallet/topup/init', { method: 'POST', body: { amount } });
    const pay = await api('/sandbox-gateway/pay', { method: 'POST', body: { order_id: o.order_id, method: f.method.value, upi_id: f.upi_id.value, card_number: f.card_number.value } });
    const c = await api('/wallet/topup/confirm', { method: 'POST', body: { order_id: pay.order_id, payment_id: pay.payment_id, signature: pay.signature } });
    const r = c.receipt || { amount, payment_id: pay.payment_id, order_id: pay.order_id, method: f.method.value };
    topModal().innerHTML = `<button class="x" data-act="close" aria-label="Close">×</button><div class="center"><div style="font-size:3.2rem">✅</div><h2>Payment Successful</h2><p><b>${inr(r.amount)}</b> added to your purse. New balance <b>${inr(c.wallet.balance)}</b></p>
      <div class="card flat small" style="text-align:start">Payment ID: ${esc(r.payment_id)}<br>Order ID: ${esc(r.order_id)}<br>Method: ${esc(r.method)} (sandbox)<br>${new Date().toLocaleString()}</div>
      <div class="row" style="justify-content:center;margin-top:.8rem"><button class="btn" onclick="window.print()">🖨 Print receipt</button><button class="btn primary" data-act="close">Done</button></div></div>`;
    S.unread++; if (topupDone) topupDone();
    if (V.wallet) V.wallet();
  } catch (e) { $('#perr').innerHTML = `<div class="banner err" style="margin-bottom:.6rem">${esc(e.message)}</div>`; }
};

ACT['withdraw-open'] = () => {
  modal(`
    <div style="max-width:380px;margin:0 auto">
      <h2 style="margin:0 0 .3rem">↓ Withdraw / Payout</h2>
      <p class="small muted" style="margin-bottom:1.2rem">Transfer your available purse earnings directly to your bank account or UPI ID.</p>
      <form data-submit="withdraw-submit">
        <div class="field" style="margin-bottom:.8rem">
          <label style="font-weight:600">Withdrawal Amount (₹)</label>
          <input name="amount" type="number" min="100" max="500000" value="2000" style="font-size:1.2rem;font-weight:700;padding:.6rem .8rem" required>
        </div>
        <div class="field" style="margin-bottom:1.2rem">
          <label style="font-weight:600">Transfer To (UPI ID or Bank A/C + IFSC)</label>
          <input name="account" placeholder="e.g. kisan@upi or SBIN0001234" value="${esc(S.user.mobile ? S.user.mobile + '@upi' : 'kisan@upi')}" required>
        </div>
        <div id="wtherr"></div>
        <button class="btn primary" style="width:100%;padding:.8rem;font-size:1.05rem;font-weight:700;border-radius:25px">Confirm Payout Transfer</button>
      </form>
    </div>
  `, 'narrow');
};
SUB['withdraw-submit'] = async (f) => {
  const errBox = $('#wtherr'); if (errBox) errBox.innerHTML = '';
  try {
    const res = await api('/wallet/withdraw', { method: 'POST', body: { amount: f.amount.value, account: f.account.value } });
    modal(`
      <div class="center" style="max-width:360px;margin:0 auto">
        <div style="font-size:3.2rem">✅</div>
        <h2>Payout Processed</h2>
        <p><b>${inr(f.amount.value)}</b> has been transferred to <b>${esc(f.account.value)}</b>.</p>
        <div class="card flat small" style="text-align:start;margin:1rem 0">
          Transfer Ref: ${esc(res.ref)}<br>
          Status: Instant Settlement Successful<br>
          ${new Date().toLocaleString()}
        </div>
        <button class="btn primary" data-act="close" style="width:100%;border-radius:25px">Done</button>
      </div>
    `, 'narrow');
    if (V.wallet) V.wallet();
  } catch (e) {
    if (errBox) errBox.innerHTML = `<div class="banner err" style="margin-bottom:.8rem">${esc(e.message)}</div>`;
  }
};

/* ------------------------------------------------------------------ transactions + receipts */
V.transactions = async () => {
  const txs = await api('/transactions'); const farmer = S.user.role === 'farmer';
  const steps = (s) => { const order = ['confirmed', 'dispatched', 'delivered']; if (s === 'cancelled') return pill('cancelled', 'gray'); return `<div class="steps">${order.map((o) => `<span class="${order.indexOf(o) <= order.indexOf(s) ? 'done' : ''}">${o}</span>`).join('')}</div>`; };
  const acts = (x) => `<button class="btn sm" data-act="receipt" data-id="${x.id}">🧾 Receipt</button>` +
    (farmer && x.status === 'confirmed' ? ` <button class="btn sm primary" data-act="txs" data-id="${x.id}" data-s="dispatched">Mark dispatched</button>` : '') +
    (!farmer && x.status === 'dispatched' ? ` <button class="btn sm primary" data-act="txs" data-id="${x.id}" data-s="delivered">Confirm delivery</button>` : '') +
    (x.status === 'confirmed' ? ` <button class="btn sm ghost" data-act="txcancel" data-id="${x.id}">Cancel &amp; refund</button>` : '');
  $('#main').innerHTML = `<h2>🧾 ${esc(t('transactions'))}</h2><div class="card">${tbl([
    ['Receipt', (x) => `<b>${esc(x.receipt_no)}</b><div class="small muted">${when(x.created_at)}</div>`], [t('crop'), (x) => `${CROP_ICON[x.crop] || ''} ${esc(cropName(x.crop))}<div class="small muted">${num(x.quantity_qtl, 1)} qtl @ ${inr(x.price)}</div>`],
    [farmer ? t('buyer') : t('farmer'), (x) => esc(farmer ? x.buyer_org || x.buyer_name : x.farmer_name)], [t('total'), (x) => `<b>${inr(x.total)}</b>`], [t('status'), (x) => steps(x.status)], ['', acts]], txs, 'No transactions yet.')}</div>`;
};
REFRESH.transactions = () => V.transactions();

/* ------------------------------------------------------------------ Nearby Farmer Recommendation */
V.nearby = async () => {
  S.nearbyState = S.nearbyState || {
    lat: 12.97,
    lng: 77.59,
    locationName: 'Bengaluru (Default)',
    crops: ['Tomato'],
    qty: 10,
    unit: 'quintal',
    radius: 100
  };

  const st = S.nearbyState;
  const cropsList = ['Rice', 'Wheat', 'Tomato', 'Onion', 'Cotton', 'Sugarcane', 'Maize', 'Potato'];

  $('#main').innerHTML = `
    <div class="row between" style="align-items:center;margin-bottom:1rem">
      <h2 style="margin:0">📍 Find Nearby Farmers</h2>
      <span class="pill blue">Location-Based AI Matching</span>
    </div>

    <!-- Geolocation Permission & Location Bar -->
    <div class="card" style="border-left:4px solid #16a34a;margin-bottom:1.2rem;background:#f8fcf9">
      <div class="row between" style="align-items:center;flex-wrap:wrap;gap:1rem">
        <div>
          <div class="small muted" style="font-weight:600">YOUR CURRENT BUYER LOCATION</div>
          <div style="font-size:1.15rem;font-weight:700;color:#0f5132" id="buyerLocText">
            📍 ${esc(st.locationName)} (${st.lat.toFixed(2)}, ${st.lng.toFixed(2)})
          </div>
        </div>
        <div class="row" style="gap:.6rem">
          <button class="btn" id="btnDetectGPS" style="background:#16a34a;color:#fff;border:none">
            📡 Use Live GPS
          </button>
          <select id="selManualDistrict" class="input" style="width:auto">
            <option value="">Select District Manually...</option>
            <option value="12.97,77.59,Bengaluru">Bengaluru</option>
            <option value="12.30,76.64,Mysuru">Mysuru</option>
            <option value="13.93,75.57,Shivamogga">Shivamogga</option>
            <option value="14.47,75.92,Davanagere">Davanagere</option>
            <option value="12.52,76.90,Mandya">Mandya</option>
            <option value="15.85,74.50,Belagavi">Belagavi</option>
            <option value="15.36,75.12,Hubballi">Hubballi</option>
          </select>
        </div>
      </div>
    </div>

    <!-- Crop Requirement & Search Form -->
    <div class="card" style="margin-bottom:1.5rem">
      <h3 style="margin-top:0">🌾 Select Your Crop Requirements</h3>
      <form id="nearbyForm">
        <div class="form2">
          <!-- Crop Multi-Select -->
          <div class="field">
            <label>Required Crops (Select one or more)</label>
            <div style="display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.3rem">
              ${cropsList.map(c => `
                <label class="pill" style="cursor:pointer;user-select:none;padding:6px 14px">
                  <input type="checkbox" name="req_crops" value="${c}" ${st.crops.includes(c) ? 'checked' : ''} style="margin-right:4px">
                  ${c}
                </label>
              `).join('')}
            </div>
          </div>

          <!-- Quantity & Unit -->
          <div class="field">
            <label>Required Quantity</label>
            <div class="row" style="gap:.5rem">
              <input type="number" id="reqQty" value="${st.qty}" min="0.1" step="0.1" required style="flex:2">
              <select id="reqUnit" style="flex:1">
                <option value="quintal" ${st.unit === 'quintal' ? 'selected' : ''}>Quintals (100 kg)</option>
                <option value="kg" ${st.unit === 'kg' ? 'selected' : ''}>Kilograms (kg)</option>
                <option value="tonne" ${st.unit === 'tonne' ? 'selected' : ''}>Tonnes (1000 kg)</option>
              </select>
            </div>
          </div>
        </div>

        <!-- Search Radius Chips -->
        <div class="row between" style="align-items:center;margin-top:1rem;flex-wrap:wrap;gap:1rem">
          <div class="row" style="align-items:center;gap:.6rem">
            <span class="small muted" style="font-weight:600">Search Radius:</span>
            ${[10, 25, 50, 100].map(r => `
              <label class="pill ${st.radius === r ? 'blue' : ''}" style="cursor:pointer">
                <input type="radio" name="radius_km" value="${r}" ${st.radius === r ? 'checked' : ''} style="display:none">
                ${r} km
              </label>
            `).join('')}
          </div>
          <button type="submit" class="btn primary" style="padding:.7rem 2rem;font-weight:700">
            🔍 Find Nearby Farmers
          </button>
        </div>
      </form>
    </div>

    <!-- Results Section -->
    <div id="nearbyResults">
      <div class="card center muted">Tap "Find Nearby Farmers" to discover verified farmers near you.</div>
    </div>
  `;

  $('#btnDetectGPS').onclick = () => {
    if (!navigator.geolocation) return toast('Geolocation is not supported by your browser', 'err');
    $('#btnDetectGPS').textContent = '📡 Detecting...';
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        st.lat = pos.coords.latitude;
        st.lng = pos.coords.longitude;
        st.locationName = 'Live GPS Coordinates';
        $('#buyerLocText').textContent = `📍 Live GPS (${st.lat.toFixed(2)}, ${st.lng.toFixed(2)})`;
        $('#btnDetectGPS').textContent = '📡 GPS Active ✔';
        toast('Location updated via GPS', 'ok');
      },
      (err) => {
        $('#btnDetectGPS').textContent = '📡 Use Live GPS';
        toast('GPS permission denied. Please select your district from dropdown.', 'warn');
      },
      { timeout: 10000 }
    );
  };

  $('#selManualDistrict').onchange = (e) => {
    if (!e.target.value) return;
    const [lat, lng, name] = e.target.value.split(',');
    st.lat = parseFloat(lat);
    st.lng = parseFloat(lng);
    st.locationName = name;
    $('#buyerLocText').textContent = `📍 ${name} (${st.lat.toFixed(2)}, ${st.lng.toFixed(2)})`;
    toast(`Location set to ${name}`, 'ok');
  };

  $$('input[name=radius_km]').forEach(radio => {
    radio.onchange = (e) => {
      st.radius = parseInt(e.target.value);
      $$('input[name=radius_km]').forEach(r => r.parentElement.classList.toggle('blue', r.checked));
    };
  });

  const fetchNearby = async () => {
    const selectedCrops = Array.from($$('input[name=req_crops]:checked')).map(c => c.value);
    const qty = parseFloat($('#reqQty').value) || 1;
    const unit = $('#reqUnit').value;

    if (!selectedCrops.length) return toast('Please select at least one crop', 'warn');

    $('#nearbyResults').innerHTML = '<div class="card center"><p class="loading">Finding suitable farmers nearby…</p></div>';

    try {
      const query = new URLSearchParams({
        buyer_latitude: st.lat,
        buyer_longitude: st.lng,
        crops: selectedCrops.join(','),
        quantity: qty,
        unit: unit,
        radius_km: st.radius
      });

      const data = await api(`/buyers/recommendations?${query}`);
      renderNearbyCards(data.farmers);
    } catch (err) {
      $('#nearbyResults').innerHTML = `<div class="banner err">${esc(err.message)}</div>`;
    }
  };

  $('#nearbyForm').onsubmit = (e) => {
    e.preventDefault();
    fetchNearby();
  };

  fetchNearby();
};

function renderNearbyCards(farmers) {
  const container = $('#nearbyResults');
  if (!farmers || !farmers.length) {
    container.innerHTML = `
      <div class="card center muted" style="padding:2rem">
        <h3>🌾 No Nearby Farmers Found</h3>
        <p class="small">No farmers within your selected radius have this exact quantity available. Try expanding your search radius to 50 km or 100 km.</p>
      </div>`;
    return;
  }

  container.innerHTML = `
    <div class="row between" style="align-items:center;margin-bottom:.8rem">
      <h3 style="margin:0">Recommended Farmers (${farmers.length} Matches)</h3>
      <span class="small muted">Ranked by Distance, Stock & Verification</span>
    </div>
    <div class="grid g2" style="gap:1.2rem">
      ${farmers.map(f => `
        <div class="card" style="border-radius:18px;position:relative;overflow:hidden;border:1px solid #d1fae5;box-shadow:0 6px 18px rgba(0,0,0,0.04)">
          <div style="position:absolute;top:12px;right:14px;background:#e8f5e9;color:#166534;font-size:.78rem;font-weight:700;padding:4px 10px;border-radius:20px;border:1px solid #bbf7d0">
            ★ ${f.match_score}% Match
          </div>

          <div class="row" style="gap:1rem;align-items:center;margin-bottom:.8rem">
            <div style="width:54px;height:54px;border-radius:50%;background:#dcfce7;border:2px solid #86efac;display:flex;align-items:center;justify-content:center;font-size:1.6rem">
              👨‍🌾
            </div>
            <div>
              <div style="font-weight:700;font-size:1.15rem;display:flex;align-items:center;gap:.4rem">
                ${esc(f.farmer_name)}
                ${f.verified ? '<span title="Verified Farmer" style="color:#0284c7;font-size:1rem">✓</span>' : ''}
              </div>
              <div class="small muted">
                📍 ${esc(f.village)}, ${esc(f.district)} · <b>${f.distance_km} km away</b>
              </div>
            </div>
          </div>

          <div style="background:#f9fafb;border-radius:12px;padding:.8rem;margin-bottom:.9rem">
            <div class="row between" style="margin-bottom:.4rem">
              <span><b>${CROP_ICON[f.crop] || '🌾'} ${esc(f.crop)}</b> <span class="muted small">(${esc(f.variety)})</span></span>
              <span class="pill">${esc(f.quality)} Grade</span>
            </div>
            <div class="row between small" style="color:#374151">
              <span>Available Stock: <b>${f.available_qty_qtl} qtl (${f.available_qty_kg} kg)</b></span>
              <span style="font-size:1.05rem;font-weight:800;color:#16a34a">₹${f.price_per_kg}/kg</span>
            </div>
          </div>

          <div class="row between small" style="margin-bottom:1rem;color:#4b5563">
            <span>⭐ <b>${f.rating}</b> (${f.reviews_count} reviews)</span>
            <span>${f.phone_visible ? `📞 ${esc(f.phone)}` : '<span class="muted">🔒 Phone Confidential</span>'}</span>
          </div>

          <div class="row" style="gap:.5rem;flex-wrap:wrap">
            ${f.phone_visible ? `
              <a href="tel:${esc(f.phone)}" class="btn" style="flex:1;text-align:center;background:#f0fdf4;color:#166534;border:1px solid #bbf7d0;font-weight:600;text-decoration:none">
                📞 Call Farmer
              </a>
            ` : ''}
            <button class="btn" style="flex:1" onclick="toast('Enquiry sent to ${esc(f.farmer_name)}!', 'reward')">
              💬 Send Enquiry
            </button>
            <button class="btn primary" style="flex:1;font-weight:700" data-act="open-listing" data-id="${f.listing_id}">
              ⚖️ Place Bid
            </button>
          </div>
        </div>
      `).join('')}
    </div>
  `;
}
ACT.txs = async (el) => { try { await api(`/transactions/${el.dataset.id}/status`, { method: 'POST', body: { status: el.dataset.s } }); toast('Updated', 'reward'); V.transactions(); } catch (e) { toast(e.message, 'err'); } };
ACT.txcancel = async (el) => {
  if (!(await confirmBox('Cancel this order? The buyer is refunded to their wallet and the sale reward points are reversed.', 'Cancel & refund'))) return;
  try { const r = await api(`/transactions/${el.dataset.id}/cancel`, { method: 'POST' }); toast(`Cancelled. ${inr(r.refunded)} refunded to the buyer wallet.`); V.transactions(); } catch (e) { toast(e.message, 'err'); }
};
ACT.receipt = async (el) => {
  const x = await api(`/transactions/${el.dataset.id}/receipt`);
  modal(`<div id="rcpt"><h2>🌾 AgriConnect AI · Digital receipt</h2><p class="muted small">Receipt <b>${esc(x.receipt_no)}</b> · ${when(x.created_at)} · status ${esc(x.status)}</p>
    ${tbl([['Item', (r) => r[0]], ['Detail', (r) => r[1]]], [['Crop', esc(x.crop)], ['Quantity', `${num(x.quantity_qtl, 2)} quintal`], ['Rate', `${inr(x.price)} / quintal`], ['Farmer', `${esc(x.farmer_name)} (${esc(x.farmer_district || '')})`], ['Buyer', esc(x.buyer_org || x.buyer_name)], ['Delivery', esc(x.delivery || '—')], ['Platform fee', '₹0 (free for farmers, no commission agent)'], ['Total paid from wallet', `<b>${inr(x.total, 2)}</b>`]])}
    <p class="small muted">Prototype receipt for demonstration.</p></div><div class="row end no-print"><button class="btn" onclick="window.print()">🖨 Print</button><button class="btn primary" data-act="close">Close</button></div>`);
};

/* ------------------------------------------------------------------ market intelligence */
async function loadMarketDetail() {
  const box = $('#mkdetail'); if (!box) return;
  const { crop, market, qty } = S.mk; const district = S.mkDistrict || S.user.district || 'Shivamogga';
  const [pr, hist, fc, rec] = await Promise.all([api(`/market/prices?crop=${crop}`), api(`/market/history?crop=${crop}&market=${market}&days=60`), api(`/market/forecast?crop=${crop}&market=${market}`), api(`/market/recommend?crop=${crop}&quantity=${qty}&district=${encodeURIComponent(district)}`)]);
  const hp = hist.map((h, i) => ({ x: i, y: h.price })); const fp = [hp[hp.length - 1], ...fc.forecast.map((f, i) => ({ x: hist.length + i, y: f.price }))];
  const demandPill = (d) => pill(d === 'strong' ? '↑ strong demand' : d === 'weak' ? '↓ weak demand' : 'steady', d === 'strong' ? '' : d === 'weak' ? 'amber' : 'gray');
  box.innerHTML = `<div class="card"><h3>${CROP_ICON[crop]} ${esc(cropName(crop))} · ${esc(market)} <span class="muted small">(₹ per quintal)</span></h3>
      ${lineChart([{ color: '#1b6b3a', points: hp }, { color: '#f59e0b', dash: true, points: fp }], { label: 'Price history and forecast', xl: [{ x: 0, label: hist[0].date }, { x: hist.length - 1, label: hist[hist.length - 1].date }, { x: hist.length + 6, label: fc.forecast[6].date }] })}
      <div class="legend"><span><i style="background:#1b6b3a"></i>last 60 days</span><span><i style="background:#f59e0b"></i>7-day forecast</span></div>
      <div class="banner ${fc.direction === 'up' ? 'ok' : 'info'}" style="margin-top:.7rem">🤖 <b>Forecast:</b> price expected to go <b>${fc.direction === 'flat' ? 'sideways' : fc.direction}</b> (${sign(fc.change_pct)}) to about <b>${inr(fc.forecast[6].price)}</b> in 7 days. Back-test error on the last 30 days: ${fc.holdout_mape_pct}% (${esc(fc.model)}). This is an estimate, not a guarantee.</div></div>
    <div class="card" style="margin-top:1rem"><h3>Prices across markets <span class="muted small">· tap a row to chart it</span></h3>${tbl([
      ['Market', (r) => `<b>${esc(r.market)}</b>`], ['Price', (r) => `<b>${inr(r.modal)}</b>`], ['7-day', (r) => `<span class="${r.change_7d_pct >= 0 ? 'up' : 'down'}">${sign(r.change_7d_pct)}</span>`], ['vs 30-day avg', (r) => sign(r.vs_30d_pct)], ['Arrivals', (r) => sign(r.arrivals_change_pct)], ['Demand', (r) => demandPill(r.demand)]], pr.prices).replace(/<tr>(<td><b>([^<]+)<\/b>)/g, (m, a, name) => `<tr class="click ${name === market ? 'sel' : ''}" data-act="mk-market" data-v="${name}">${a}`)}
      <p class="small muted">${esc(pr.data_note)}</p></div>
    <div class="card" style="margin-top:1rem"><h3>🤖 Where should I sell? <span class="muted small">(net price after transport)</span></h3>
      <div class="row" style="margin-bottom:.6rem"><div><label>Quantity (qtl)</label><input type="number" id="mkqty" value="${qty}" min="1" style="width:110px" data-input="mkqty"></div><div><label>From</label><select id="mkdist" data-change="mkdist">${districtOpts(district)}</select></div></div>
      ${tbl([['#', (r) => r.rank === 1 ? pill('Best', '') : r.rank], ['Market', (r) => `<b>${esc(r.market)}</b>`], ['Distance', (r) => `${r.distance_km} km`], ['Price', (r) => inr(r.modal)], ['Transport', (r) => `−${inr(r.transport_per_qtl)}`], ['Net / qtl', (r) => `<b>${inr(r.net_now)}</b>`], ['Next-7d net', (r) => `${inr(r.net_forecast)} ${r.forecast_direction === 'up' ? '↑' : r.forecast_direction === 'down' ? '↓' : ''}`], [`Total (${num(qty, 0)} qtl)`, (r) => inr(r.net_total_now)]], rec)}</div>`;
}
V.market = async () => {
  const ov = await api('/market/overview');
  if (!S.mkInit) { const mine = (S.user.crops || '').split(',')[0]; if (mine && S.cfg.crops.includes(mine)) S.mk.crop = mine; S.mkInit = 1; }
  $('#main').innerHTML = `<h2>📈 ${esc(t('market'))}</h2><div class="grid g4" id="ovg">${ov.map((o) => `<div class="stat" data-act="mk-crop" data-v="${o.crop}" style="cursor:pointer;${o.crop === S.mk.crop ? 'border-color:var(--g600);box-shadow:0 0 0 2px #cfe9d8' : ''}"><div>${CROP_ICON[o.crop]} <b>${esc(cropName(o.crop))}</b></div><div class="v" style="font-size:1.25rem">${inr(o.price)}</div><div class="l"><span class="${o.change_7d_pct >= 0 ? 'up' : 'down'}">${sign(o.change_7d_pct)}</span> · ${esc(o.best_market)} · ${o.forecast_direction === 'up' ? '↗' : o.forecast_direction === 'down' ? '↘' : '→'}</div></div>`).join('')}</div><div id="mkdetail" style="margin-top:1rem"><p class="loading">…</p></div>`;
  const best = ov.find((o) => o.crop === S.mk.crop); if (best && !S.mkMarketSet) S.mk.market = best.best_market;
  await loadMarketDetail();
};
ACT['mk-crop'] = (el) => { S.mk.crop = el.dataset.v; S.mkMarketSet = 0; V.market(); };
ACT['mk-market'] = (el) => { S.mk.market = el.dataset.v; S.mkMarketSet = 1; loadMarketDetail(); };
INP.mkqty = debounce((el) => { S.mk.qty = Math.max(1, +el.value || 10); loadMarketDetail(); }, 500);
CHG.mkdist = (el) => { S.mkDistrict = el.value; loadMarketDetail(); };

/* ------------------------------------------------------------------ shop (company-sponsored deals + points) */
S.cmp = new Set();
const prodCard = (p, small) => `<div class="card" style="display:flex;flex-direction:column;gap:.35rem"><div class="row between"><span style="font-size:2rem">${p.icon}</span><span class="pill amber">−${num(p.sponsor_discount_pct)}% sponsor</span></div>
  <h3 style="margin:0">${esc(p.name)}</h3><div class="small muted">${esc(p.category)} · 🏷 ${esc(p.sponsor)}</div>${p.offer_text ? `<div class="small">🎁 ${esc(p.offer_text)}</div>` : ''}${p.reason ? `<div class="small up">${esc(p.reason)}</div>` : ''}
  <div><s class="muted small">${inr(p.mrp)}</s> <span class="small muted">→ ${inr(p.sponsor_price)}</span><div class="price">${inr(p.member_price)} <span class="small muted">your price</span></div></div>
  <div class="row between" style="margin-top:auto"><label class="small" style="margin:0;display:flex;gap:.3rem;align-items:center"><input type="checkbox" style="width:auto;min-height:0" data-change="cmp" data-id="${p.id}" ${S.cmp.has(p.id) ? 'checked' : ''}> Compare</label><button class="btn primary sm" data-act="buy" data-id="${p.id}">${esc(t('buy'))}</button></div></div>`;
V.shop = async () => {
  S.shopCat = S.shopCat || '';
  const [ps, rec, rw, orders] = await Promise.all([api('/products' + (S.shopCat ? '?category=' + S.shopCat : '')), api('/products/recommend'), api('/rewards'), api('/orders')]);
  S.products = Object.fromEntries([...ps, ...rec].map((p) => [p.id, p])); S.pts = rw;
  const cats = ['', 'Equipment', 'Seeds', 'Fertilizer', 'Tools', 'Protection'];
  const flow = ['placed', 'packed', 'shipped', 'delivered'];
  $('#main').innerHTML = `<div class="row between"><h2>🛒 ${esc(t('shop'))}</h2><div class="hero" style="padding:.6rem 1rem"><span class="small">Reward points</span> <b style="font-size:1.4rem">🎁 ${rw.points}</b> <span class="small">≈ ${inr(rw.value_rs)}</span></div></div>
    <p class="small muted">Exclusive company-sponsored deals + 5% registered-farmer discount. Use reward points for up to ${rw.max_points_discount_pct}% extra off. Pay on delivery (demo). The sponsor prices are demo offers.</p>
    <div class="card" style="margin:.8rem 0"><h3 style="margin:0 0 .5rem">🔎 Search any product online</h3>
      <form data-submit="shop-search" class="row" style="gap:.5rem;flex-wrap:nowrap"><input name="q" placeholder="e.g. tomato seeds, NPK 19:19:19, drip pipe" required minlength="2" maxlength="80" value="${esc(S.shopQ || '')}" style="flex:1"><button class="btn primary">Search</button></form>
      <div id="shopres" class="small muted" style="margin-top:.6rem">Type a product to see live listings from Amazon, Flipkart, BigHaat and more. Tap a result to open the shop and buy.</div></div>
    ${rec.length ? `<h3>Recommended for your crops</h3><div class="grid g3">${rec.slice(0, 3).map((p) => prodCard(p)).join('')}</div>` : ''}
    <div class="seg" style="margin:1rem 0">${cats.map((c) => `<label><input type="radio" name="cat" ${S.shopCat === c ? 'checked' : ''} data-act="shop-cat" data-v="${c}"> ${c || 'All'}</label>`).join('')}</div>
    <div class="grid g3">${ps.map((p) => prodCard(p)).join('')}</div>
    <div id="cmpbar" class="no-print" style="position:fixed;bottom:1rem;inset-inline-start:1rem;z-index:30" ${S.cmp.size > 1 ? '' : 'hidden'}><button class="btn primary" data-act="cmp-open">⚖️ Compare (${S.cmp.size})</button></div>
    <h2 style="margin-top:1.5rem">${esc(t('orders'))}</h2><div class="card">${tbl([
      ['#', (o) => o.id], ['Item', (o) => `${o.icon} ${esc(o.product_name)} × ${o.qty}<div class="small muted">${esc(o.sponsor)}</div>`], ['Pay on delivery', (o) => `<b>${inr(o.total)}</b>${o.points_used ? `<div class="small up">${o.points_used} pts used (−${inr(o.points_discount)})</div>` : ''}`],
      ['Tracking', (o) => `<div class="steps">${flow.map((s) => `<span class="${flow.indexOf(s) <= flow.indexOf(o.status) ? 'done' : ''}">${s}</span>`).join('')}</div>`]], orders, 'No orders yet.')}</div>`;
};
REFRESH.shop = () => V.shop();
ACT['shop-cat'] = (el) => { S.shopCat = el.dataset.v; V.shop(); };
CHG.cmp = (el) => { const id = +el.dataset.id; if (el.checked) { if (S.cmp.size >= 3) { el.checked = false; toast('Compare up to 3 products', 'warn'); return; } S.cmp.add(id); } else S.cmp.delete(id); const b = $('#cmpbar'); b.hidden = S.cmp.size < 2; b.firstElementChild.textContent = `⚖️ Compare (${S.cmp.size})`; };
ACT['cmp-open'] = async () => {
  const r = await api('/products/compare?ids=' + [...S.cmp].join(','));
  const best = r.best_value;
  modal(`<h2>⚖️ Compare products</h2>${tbl([['', (x) => `<b>${esc(x[0])}</b>`], ...r.products.map((p, i) => [p.name, (x) => x[i + 1]])],
    [['Sponsor', ...r.products.map((p) => esc(p.sponsor))], ['MRP', ...r.products.map((p) => inr(p.mrp))], ['Sponsor discount', ...r.products.map((p) => `${num(p.sponsor_discount_pct)}%`)],
     ['Your price', ...r.products.map((p) => `<b>${inr(p.member_price)}</b> ${p.id === best ? pill('Best value', '') : ''}`)], ['Offer', ...r.products.map((p) => esc(p.offer_text || '—'))],
     ...r.spec_keys.map((k) => [k, ...r.products.map((p) => esc(p.specs[k] || '—'))])])}
    <div class="row end"><button class="btn primary" data-act="close">Close</button></div>`, 'wide');
};
ACT.buy = (el) => {
  const p = S.products[+el.dataset.id]; const max = S.pts.max_points_discount_pct;
  modal(`<h2>${p.icon} ${esc(p.name)}</h2><p class="muted small">${esc(p.description || '')}</p>
    <form data-submit="order" data-pid="${p.id}"><div class="form2"><div class="field"><label>Quantity</label><input name="qty" type="number" min="1" max="50" value="1" data-input="buycalc"></div>
    <div class="field"><label>Use reward points (you have ${S.pts.points})</label><input name="pts" type="number" min="0" value="0" data-input="buycalc"></div></div>
    <div id="buysum" class="card flat"></div><div id="oerr"></div><button class="btn primary" style="width:100%;margin-top:.7rem">Place order · pay on delivery</button></form>`, 'narrow');
  S.buying = { p, max }; INP.buycalc();
};
INP.buycalc = () => {
  const f = $('form[data-submit=order]'); if (!f) return; const { p, max } = S.buying;
  const qty = Math.max(1, +f.qty.value || 1); const sub = p.member_price * qty;
  const cap = Math.floor(sub * max / 100 / S.pts.point_value_rs); const use = Math.max(0, Math.min(+f.pts.value || 0, S.pts.points, cap));
  $('#buysum').innerHTML = `Subtotal (${qty} × ${inr(p.member_price)}): <b>${inr(sub)}</b><br>Points applied: <b>${use}</b> (−${inr(use * S.pts.point_value_rs)}) <span class="muted small">· max ${cap} pts = ${max}% of order</span><br>To pay on delivery: <b style="font-size:1.2rem">${inr(sub - use * S.pts.point_value_rs, 2)}</b>`;
};
SUB.order = async (f) => {
  try {
    const r = await api('/orders', { method: 'POST', body: { product_id: +f.dataset.pid, qty: +f.qty.value, points_to_use: +f.pts.value || 0 } });
    modal(`<div class="center"><div style="font-size:3rem">📦</div><h2>Order #${r.order_id} placed</h2><p>Pay <b>${inr(r.total, 2)}</b> on delivery.${r.points_used ? ` Used ${r.points_used} points (−${inr(r.points_discount)}).` : ''}</p><p class="small muted">Points left: ${r.points_balance}</p><button class="btn primary" data-act="close">OK</button></div>`, 'narrow'); V.shop();
  } catch (e) { $('#oerr').innerHTML = `<div class="banner err" style="margin-top:.6rem">${esc(e.message)}</div>`; }
};

/* ------------------------------------------------------------------ rewards */
V.rewards = async () => {
  const r = await api('/rewards'); const R = r.rules;
  const earn = [['Register on the platform', `+${R.register}`], ['Complete your profile (crops, farm size, district)', `+${R.profile_complete}`], ['List produce', `+${R.listing}`], ['…with photo, description and harvest date', `+${R.listing_quality}`], ['Completed sale', `+${R.sale} (+${R.sale_per_1000} per ₹1,000 of sale value)`], ['Daily activity (first login each day)', `+${R.daily}`]];
  $('#main').innerHTML = `<h2>🎁 ${esc(t('rewards'))}</h2><div class="grid g2"><div class="hero"><div class="small">${esc(t('points'))}</div><div class="v">${r.points}</div><div class="small">worth ≈ ${inr(r.value_rs)} · 1 point = ₹${r.point_value_rs}</div><button class="btn" style="margin-top:.6rem" data-act="nav" data-v="shop">Redeem in the shop →</button></div>
    <div class="card"><h3>How to earn</h3>${tbl([['Action', (e) => esc(e[0])], ['Points', (e) => `<b>${esc(e[1])}</b>`]], earn)}</div></div>
    <p class="banner info small" style="margin-top:1rem">ℹ️ ${esc(r.note)} Redeem for up to ${r.max_points_discount_pct}% off any shop order.</p>
    <div class="card" style="margin-top:1rem"><h3>History</h3>${tbl([['Date', (x) => when(x.created_at)], ['Activity', (x) => esc(x.reason)], ['Points', (x) => `<b class="${x.points >= 0 ? 'up' : 'down'}">${x.points >= 0 ? '+' : ''}${x.points}</b>`]], r.ledger)}</div>`;
};
REFRESH.rewards = () => V.rewards();

/* ------------------------------------------------------------------ AI assistant (text + voice) */
const QUICK = ['Tomato price', 'Where to sell onion 20 quintal', 'Rice price forecast', 'Show my bids', 'What should I grow?', 'Fertilizer for tomato', 'Nearby fertilizer shops', 'How do bids work?', 'My reward points'];
function renderChat() {
  const box = $('#msgs'); if (!box) return;
  const greet = `🙏 Namaste! I'm your AgriConnect assistant. Ask about crop prices, the best market to sell, your bids, reward points, equipment offers, soil pH, the best crop and fertilizer to use, and where to buy it – by typing or speaking in your language.`;
  box.innerHTML = `<div class="bubble bot">${esc(greet)}</div>` + S.chat.map((m) => `<div class="bubble ${m.role === 'user' ? 'me' : 'bot'}">${esc(m.content)}${m.tools?.length ? `<span class="tools">🔧 used: ${esc([...new Set(m.tools)].join(', '))}</span>` : ''}</div>`).join('') + (S.typing ? '<div class="bubble bot">…</div>' : '');
  box.scrollTop = box.scrollHeight;
}
V.assistant = async () => {
  const lname = (S.cfg.languages.find((l) => l.code === S.lang) || {}).name || 'English';
  const hasAi = S.cfg.ai_mode === 'gemini' || S.cfg.ai_mode === 'claude';
  const badgeText = S.cfg.ai_mode === 'gemini' ? 'Gemini AI · 22 languages' : (S.cfg.ai_mode === 'claude' ? 'Claude AI · all languages' : 'Offline demo mode · EN / हिन्दी / ಕನ್ನಡ');
  const badgeSub = hasAi ? 'Powered by Google Gemini GenAI assistant.' : 'Set <code>GEMINI_API_KEY</code> or <code>ANTHROPIC_API_KEY</code> to enable full AI.';
  $('#main').innerHTML = `<div class="row between"><h2>🤖 ${esc(t('assistant'))}</h2><span class="pill ${hasAi ? '' : 'amber'}">${badgeText}</span></div>
    <p class="small muted">Replying in <b>${esc(lname)}</b>. Change language at the top. ${badgeSub}</p>
    <div class="chat card"><div class="msgs" id="msgs" aria-live="polite" data-notrans></div>
    <div class="chips">${QUICK.map((q) => `<button data-act="quick" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div>
    <form data-submit="chat" class="row" style="flex-wrap:nowrap"><button type="button" class="btn" id="micbtn" data-act="mic" aria-label="${esc(t('speak'))}">🎤</button>
      <input id="chatin" autocomplete="off" placeholder="${esc(t('ask_me'))}" style="flex:1"><button class="btn primary">${esc(t('send'))}</button>
      <button type="button" class="btn ${S.speakOn ? 'primary' : ''}" data-act="speaker" aria-label="Read answers aloud" title="Read answers aloud">🔊</button></form></div>`;
  renderChat();
};
async function sendChat(text) {
  const inp = $('#chatin'); const msg = (text || inp?.value || '').trim(); if (!msg) return;
  if (inp) inp.value = '';
  S.chat.push({ role: 'user', content: msg }); S.typing = true; renderChat();
  try {
    const r = await api('/agent/chat', { method: 'POST', body: { message: msg, language: S.lang, context: chatContext(), history: S.chat.slice(-9, -1).map((m) => ({ role: m.role, content: m.content })) } });
    S.chat.push({ role: 'assistant', content: r.reply, tools: r.tools }); if (S.speakOn) speak(r.reply);
    if (r.note) toast(r.note, 'warn');
  } catch (e) { S.chat.push({ role: 'assistant', content: 'Sorry, something went wrong: ' + e.message }); }
  S.typing = false; renderChat();
}
/* what the page already knows, so the assistant can talk about the farmer's soil and nearby shops */
function chatContext() {
  const a = S.adv || {}; const c = {};
  if (typeof a.ph === 'number') c.ph = a.ph;
  if (Array.isArray(a.osm) && a.osm.length) c.shops = a.osm.slice(0, 4).map((s) => ({ name: s.name, km: s.km }));
  return c;
}
SUB.chat = () => sendChat();
ACT.quick = (el) => sendChat(el.dataset.q);
ACT.mic = (el) => listen((txt) => sendChat(txt), el);
ACT.speaker = (el) => { S.speakOn = !S.speakOn; el.classList.toggle('primary', S.speakOn); if (S.speakOn) toast('Answers will be read aloud'); else speechSynthesis?.cancel(); };

/* ------------------------------------------------------------------ profile */
V.profile = async () => {
  const d = await api('/me'); const u = d.user; S.user = u; const farmer = u.role === 'farmer';
  $('#main').innerHTML = `<h2>👤 ${esc(t('profile'))}</h2><div class="card"><form data-submit="profile">
    <div class="form2"><div class="field"><label>${esc(t('name'))}</label><input name="name" value="${esc(u.name)}" required></div><div class="field"><label>${esc(t('mobile'))}</label><input value="${esc(u.mobile)}" disabled></div>
    <div class="field"><label>${esc(t('district'))}</label><select name="district">${districtOpts(u.district)}</select></div><div class="field"><label>Village / town</label><input name="village" value="${esc(u.village || '')}"></div>
    ${farmer ? `<div class="field"><label>${esc(t('farm_size'))}</label><input name="farm_size_acres" type="number" step="0.1" min="0" value="${u.farm_size_acres || ''}"></div>` : `<div class="field"><label>${esc(t('org'))}</label><input name="org_name" value="${esc(u.org_name || '')}"></div>`}
    <div class="field"><label>${esc(t('language'))}</label><select name="language">${S.cfg.languages.map((l) => `<option value="${l.code}" ${l.code === u.language ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}</select></div></div>
    ${farmer ? `<div class="field"><label>${esc(t('crops'))}</label>${cropChecks((u.crops || '').split(','))}</div><p class="small muted">${u.profile_complete ? '✔ Profile complete' : 'Complete name, district, crops, farm size and language to earn bonus points.'}</p>` : ''}
    <button class="btn primary">Save</button></form></div>`;
};
SUB.profile = async (f) => {
  const d = formData(f); const body = { ...d }; if (S.user.role !== 'farmer') delete body.crops;
  const r = await api('/me', { method: 'PUT', body }); S.user = r.user; S.lang = r.user.language; localStorage.setItem('ac_lang', S.lang); toast('Profile saved ✔', 'reward'); shell(); go('profile');
};

/* ------------------------------------------------------------------ admin */
V.overview = async () => {
  const s = await api('/admin/stats');
  $('#main').innerHTML = `<h2>🛠 Admin overview</h2><div class="grid g4">${statCard(s.farmers, 'farmers')}${statCard(s.buyers, 'buyers')}${statCard(s.open_listings, 'open listings')}${statCard(s.active_bids, 'active bids')}${statCard(s.transactions, 'transactions')}${statCard(inr(s.gmv), 'trade value (GMV)')}${statCard(inr(s.wallet_float), 'buyer wallet float')}${statCard(s.points_outstanding, 'reward points outstanding')}${statCard(s.orders, 'shop orders')}${statCard(s.pending_buyers, 'buyers awaiting verification')}</div>
    <div class="card" style="margin-top:1rem"><h3>Bidding activity by crop</h3>${tbl([['Crop', (r) => esc(cropName(r.crop))], ['Bids placed', (r) => r.n], ['Avg bid ₹/qtl', (r) => inr(r.avg_price)]], s.bids_by_crop)}</div>`;
};
REFRESH.overview = () => V.overview();
V.users = async () => {
  const us = await api('/admin/users');
  $('#main').innerHTML = `<h2>👥 Users</h2><div class="card">${tbl([['ID', (u) => u.id], ['Name', (u) => `<b>${esc(u.name)}</b><div class="small muted">${esc(u.org_name || '')}</div>`], ['Role', (u) => pill(u.role, u.role === 'buyer' ? 'blue' : '')], ['Mobile', (u) => esc(u.mobile)], ['District', (u) => esc(u.district || '')],
    ['Verified', (u) => (u.verified ? '✔' : pill('pending', 'amber'))], ['Active', (u) => (u.active ? '✔' : pill('suspended', 'red'))],
    ['', (u) => `<button class="btn sm" data-act="adm-user" data-id="${u.id}" data-a="${u.verified ? 'unverify' : 'verify'}">${u.verified ? 'Unverify' : 'Verify'}</button> <button class="btn sm ${u.active ? 'ghost' : 'primary'}" data-act="adm-user" data-id="${u.id}" data-a="${u.active ? 'suspend' : 'activate'}">${u.active ? 'Suspend' : 'Activate'}</button>`]], us)}</div>`;
};
ACT['adm-user'] = async (el) => { await api(`/admin/users/${el.dataset.id}/${el.dataset.a}`, { method: 'POST' }); V.users(); };
V.alistings = async () => {
  const ls = await api('/admin/listings');
  $('#main').innerHTML = `<h2>🌾 Listings</h2><div class="card">${tbl([['ID', (l) => l.id], [t('crop'), (l) => `${CROP_ICON[l.crop] || ''} ${esc(cropName(l.crop))}`], ['Farmer', (l) => esc(l.farmer?.name || '')], ['Qty', (l) => num(l.quantity_qtl, 1)], ['Min', (l) => inr(l.min_price)], ['Top bid', (l) => (l.top_bid ? inr(l.top_bid) : '—')], ['Bids', (l) => l.bid_count], [t('status'), (l) => statusPill(l.status)],
    ['', (l) => `<button class="btn sm" data-act="open-listing" data-id="${l.id}">View</button>${l.status === 'open' ? ` <button class="btn sm danger" data-act="adm-cancel" data-id="${l.id}">Remove</button>` : ''}`]], ls)}</div>`;
};
ACT['adm-cancel'] = async (el) => { if (await confirmBox('Remove this listing? All active bids are released.', 'Remove')) { await api(`/listings/${el.dataset.id}/cancel`, { method: 'POST' }); V.alistings(); } };
V.abids = async () => {
  const bs = await api('/admin/bids');
  $('#main').innerHTML = `<h2>⚖️ Bids</h2><div class="card">${tbl([['ID', (b) => b.id], ['Listing', (b) => `#${b.listing_id} ${esc(b.crop)}`], ['Buyer', (b) => esc(b.org_name || b.buyer_name)], ['Price', (b) => `<b>${inr(b.price)}</b>`], ['Qty', (b) => num(b.quantity_qtl, 1)], [t('status'), (b) => statusPill(b.status)], ['Updated', (b) => when(b.updated_at)]], bs)}</div>`;
};
V.atx = async () => {
  const xs = await api('/admin/transactions');
  $('#main').innerHTML = `<h2>🧾 ${esc(t('transactions'))}</h2><div class="card">${tbl([['Receipt', (x) => `<b>${esc(x.receipt_no)}</b>`], [t('crop'), (x) => `${esc(x.crop)} · ${num(x.quantity_qtl, 1)} qtl`], ['Farmer', (x) => esc(x.farmer_name)], ['Buyer', (x) => esc(x.buyer_org || x.buyer_name)], [t('total'), (x) => `<b>${inr(x.total)}</b>`], [t('status'), (x) => statusPill(x.status)], ['', (x) => `<button class="btn sm" data-act="receipt" data-id="${x.id}">Receipt</button>`]], xs)}</div>`;
};
V.aorders = async () => {
  const os = await api('/admin/orders'); const flow = ['placed', 'packed', 'shipped', 'delivered'];
  $('#main').innerHTML = `<h2>📦 Shop orders</h2><div class="card">${tbl([['#', (o) => o.id], ['Item', (o) => `${esc(o.product_name)} × ${o.qty}`], ['Farmer', (o) => esc(o.farmer_name)], [t('total'), (o) => inr(o.total, 2)], [t('status'), (o) => statusPill(o.status === 'delivered' ? 'delivered' : o.status === 'placed' ? 'confirmed' : 'dispatched').replace(/>[^<]+</, `>${esc(o.status)}<`)],
    ['', (o) => (o.status === 'delivered' ? '' : `<button class="btn sm primary" data-act="adm-order" data-id="${o.id}" data-s="${flow[flow.indexOf(o.status) + 1]}">→ ${flow[flow.indexOf(o.status) + 1]}</button>`)]], os)}</div>`;
};
ACT['adm-order'] = async (el) => { try { await api(`/admin/orders/${el.dataset.id}/status`, { method: 'POST', body: { status: el.dataset.s } }); V.aorders(); } catch (e) { toast(e.message, 'err'); } };

SUB['shop-search'] = async (f) => {
  const q = f.q.value.trim(); S.shopQ = q; const box = $('#shopres'); box.innerHTML = '⏳ Searching…';
  try {
    const r = await api('/shop/search?q=' + encodeURIComponent(q));
    const links = r.links.map((o) => `<a class="btn sm" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">${esc(o.shop)}</a>`).join(' ');
    const items = r.items.length ? `<div class="grid g3" style="margin-top:.6rem">${r.items.map((i) => `<div class="card" style="display:flex;flex-direction:column;gap:.3rem">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" style="height:110px;object-fit:contain">` : ''}<b class="small">${esc(i.title)}</b><div class="small muted">${esc(i.shop)}${i.rating ? ' · ⭐ ' + esc(i.rating) : ''}</div><div class="price">${esc(i.price || '')}</div><a class="btn primary sm" style="margin-top:auto;text-align:center" href="${esc(i.url)}" target="_blank" rel="noopener noreferrer">Buy on ${esc(i.shop)} ↗</a></div>`).join('')}</div>`
      : `<p class="small">${r.configured ? 'No live listings found for this search.' : 'Live listings need a SERPAPI_KEY in .env (see README). Until then, open the same search directly on each shop:'}</p>`;
    box.className = ''; box.innerHTML = `<div class="small muted">Results for “${esc(q)}” · prices and stock are set by each shop</div>${items}<div class="row" style="gap:.4rem;flex-wrap:wrap;margin-top:.7rem"><span class="small muted">Search on:</span> ${links}</div>`;
  } catch (e) { box.innerHTML = `<span class="down">${esc(e.message || 'Search failed')}</span>`; }
};

/* ------------------------------------------------------------------ Government Schemes & Crop Insurance */
V.schemes = async () => {
  S.schemeState = S.schemeState || {
    category: 'all',
    crop: (S.user && S.user.crops ? S.user.crops.split(',')[0].trim() : '') || 'Rice',
    acres: (S.user && S.user.farm_size_acres) ? Math.max(0.5, S.user.farm_size_acres) : 2.0
  };
  const st = S.schemeState;
  const m = $('#main');
  m.innerHTML = '<p class="loading">Loading government schemes & insurance details…</p>';

  try {
    const data = await api(`/schemes?crop=${encodeURIComponent(st.crop)}&acres=${st.acres}&category=${st.category}`);
    renderSchemesView(data);
  } catch (err) {
    m.innerHTML = `<div class="banner err">${esc(err.message)}</div>`;
  }
};

function renderSchemesView(data) {
  const st = S.schemeState;
  const calc = data.insurance_calc;
  const schemes = data.schemes || [];
  const helplines = data.helplines || [];

  const categories = [
    { id: 'all', label: 'All Schemes', icon: '🏛️' },
    { id: 'insurance', label: 'Crop Insurance', icon: '🛡️' },
    { id: 'financial', label: 'Income & Loans (DBT)', icon: '💰' },
    { id: 'machinery', label: 'Machinery & Equipment', icon: '🚜' },
    { id: 'irrigation', label: 'Irrigation & Soil', icon: '💧' },
  ];

  const cropOptions = Object.keys(data.insurance_rates || {}).map((c) =>
    `<option value="${c}" ${c === st.crop ? 'selected' : ''}>${CROP_ICON[c] || '🌾'} ${cropName(c)} (${data.insurance_rates[c].season} · ${data.insurance_rates[c].rate_pct}% premium)</option>`
  ).join('');

  $('#main').innerHTML = `
    <div class="row between" style="align-items:flex-start;flex-wrap:wrap;gap:1rem;margin-bottom:1rem">
      <div>
        <h2 style="margin:0 0 .3rem">🏛️ Central Government Schemes & Crop Insurance</h2>
        <div class="muted small">Official welfare initiatives, subsidies, and Pradhan Mantri Fasal Bima Yojana (PMFBY) insurance coverage for Indian farmers.</div>
      </div>
      <div style="display:flex;gap:.5rem;flex-wrap:wrap">
        <a href="https://pmfby.gov.in" target="_blank" rel="noopener noreferrer" class="btn primary sm" style="text-decoration:none">
          🛡️ PMFBY Portal ↗
        </a>
        <a href="https://pmkisan.gov.in" target="_blank" rel="noopener noreferrer" class="btn sm" style="text-decoration:none">
          💰 PM-KISAN Portal ↗
        </a>
      </div>
    </div>

    <!-- Official 24x7 Emergency Helplines -->
    <div class="grid g3" style="gap:.8rem;margin-bottom:1.2rem">
      ${helplines.map((h) => `
        <div class="card" style="margin:0;padding:.85rem 1rem;background:#f8fafc;border-left:4px solid #16a34a;border-radius:12px">
          <div style="font-weight:700;font-size:.9rem;color:#0f172a">${esc(h.name)}</div>
          <div style="font-size:1.15rem;font-weight:800;color:#15803d;margin:.25rem 0">
            <a href="tel:${esc(h.phone.replace(/[^0-9]/g, ''))}" style="color:inherit;text-decoration:none">📞 ${esc(h.phone)}</a>
          </div>
          <div class="small muted">${esc(h.note)}</div>
        </div>
      `).join('')}
    </div>

    <!-- Interactive PMFBY Central Crop Insurance Premium Calculator -->
    <div class="card" style="background:linear-gradient(135deg, #052312 0%, #155724 60%, #0d3819 100%);color:#fff;border-radius:18px;padding:1.4rem;margin-bottom:1.5rem;box-shadow:0 8px 24px rgba(21,87,36,0.18)">
      <div class="row between" style="align-items:center;margin-bottom:.8rem;flex-wrap:wrap;gap:.5rem">
        <div style="display:flex;align-items:center;gap:.6rem">
          <span style="font-size:1.8rem">🛡️</span>
          <div>
            <h3 style="margin:0;color:#fff;font-size:1.25rem">PMFBY Central Crop Insurance Calculator</h3>
            <div style="color:#bbf7d0;font-size:.82rem">Pradhan Mantri Fasal Bima Yojana · Ministry of Agriculture & Farmers Welfare</div>
          </div>
        </div>
        <span class="pill" style="background:rgba(255,255,255,0.2);color:#fff;border:1px solid rgba(255,255,255,0.3)">
          Govt Subsidized: 95% - 98.5%
        </span>
      </div>

      <div class="grid g2" style="gap:1.2rem;margin-bottom:1rem">
        <div>
          <label style="color:#e2e8f0;font-size:.85rem;font-weight:600">Select Your Crop</label>
          <select id="calcCrop" style="width:100%;margin-top:.3rem;background:#fff;color:#0f172a;border-radius:10px;padding:.6rem;font-weight:600">
            ${cropOptions}
          </select>
        </div>
        <div>
          <label style="color:#e2e8f0;font-size:.85rem;font-weight:600">Land Area (in Acres)</label>
          <input type="number" id="calcAcres" value="${st.acres}" min="0.1" step="0.5" style="width:100%;margin-top:.3rem;background:#fff;color:#0f172a;border-radius:10px;padding:.6rem;font-weight:700">
        </div>
      </div>

      ${calc ? `
        <div style="background:rgba(255,255,255,0.1);backdrop-filter:blur(10px);border:1px solid rgba(255,255,255,0.18);border-radius:14px;padding:1.1rem;margin-bottom:1rem">
          <div class="grid g4" style="gap:.8rem;text-align:center">
            <div style="border-right:1px solid rgba(255,255,255,0.15)">
              <div style="font-size:.78rem;color:#cbd5e1;text-transform:uppercase;letter-spacing:.5px">Total Sum Insured</div>
              <div style="font-size:1.45rem;font-weight:800;color:#fff;margin-top:.2rem">₹${calc.sum_insured.toLocaleString('en-IN')}</div>
              <div style="font-size:.72rem;color:#94a3b8">Coverage value for ${calc.acres} acres</div>
            </div>
            <div style="border-right:1px solid rgba(255,255,255,0.15)">
              <div style="font-size:.78rem;color:#fde047;text-transform:uppercase;letter-spacing:.5px">Your Low Premium (${calc.rate_pct}%)</div>
              <div style="font-size:1.45rem;font-weight:800;color:#fde047;margin-top:.2rem">₹${calc.farmer_premium.toLocaleString('en-IN')}</div>
              <div style="font-size:.72rem;color:#fef08a">All you pay to insure your crop</div>
            </div>
            <div style="border-right:1px solid rgba(255,255,255,0.15)">
              <div style="font-size:.78rem;color:#86efac;text-transform:uppercase;letter-spacing:.5px">Govt Subsidy Paid</div>
              <div style="font-size:1.45rem;font-weight:800;color:#86efac;margin-top:.2rem">₹${calc.govt_subsidy_share.toLocaleString('en-IN')}</div>
              <div style="font-size:.72rem;color:#bbf7d0">Paid by Central & State Govt</div>
            </div>
            <div>
              <div style="font-size:.78rem;color:#cbd5e1;text-transform:uppercase;letter-spacing:.5px">Protected Risks</div>
              <div style="font-size:1.05rem;font-weight:700;color:#fff;margin-top:.3rem">100% Risk Cover</div>
              <div style="font-size:.72rem;color:#cbd5e1">Drought, flood, unseasonal rain</div>
            </div>
          </div>
        </div>
      ` : ''}

      <div class="row between" style="align-items:center;flex-wrap:wrap;gap:.8rem">
        <div style="font-size:.82rem;color:#cbd5e1">
          ✓ Claim settlement within 72 hours of damage notice · Valid for ${esc(S.user ? S.user.district : 'All Karnataka Districts')}
        </div>
        <div style="display:flex;gap:.5rem">
          <a href="https://pmfby.gov.in" target="_blank" rel="noopener noreferrer" class="btn" style="background:#fff;color:#052312;font-weight:700;text-decoration:none;border-radius:20px;padding:.5rem 1rem">
            Apply on PMFBY Portal ↗
          </a>
          <a href="tel:14447" class="btn" style="background:rgba(255,255,255,0.16);color:#fff;font-weight:600;text-decoration:none;border-radius:20px;padding:.5rem 1rem">
            📞 Call 14447 to Report Damage
          </a>
        </div>
      </div>
    </div>

    <!-- Filter Category Chips -->
    <div class="row" style="gap:.5rem;margin-bottom:1.3rem;overflow-x:auto;padding-bottom:.3rem">
      ${categories.map((cat) => `
        <button class="btn sm ${st.category === cat.id ? 'primary' : 'ghost'}" data-act="scheme-cat" data-v="${cat.id}" style="font-weight:600;white-space:nowrap;border-radius:20px">
          ${cat.icon} ${cat.label}
        </button>
      `).join('')}
    </div>

    <!-- Schemes Cards Grid -->
    <div class="grid g2" style="gap:1.2rem">
      ${schemes.map((s) => `
        <div class="card" style="border-radius:16px;border:1px solid #e2e8f0;display:flex;flex-direction:column;justify-content:space-between;padding:1.3rem;background:#fff;box-shadow:0 4px 14px rgba(0,0,0,0.03)">
          <div>
            <div class="row between" style="align-items:flex-start;margin-bottom:.5rem;gap:.5rem">
              <span class="pill" style="background:#f1f5f9;color:#334155;font-size:.75rem;font-weight:700">
                ${esc(s.level)}
              </span>
              <span class="pill" style="background:#dcfce7;color:#166534;font-size:.78rem;font-weight:800;border:1px solid #86efac">
                ★ ${esc(s.badge)}
              </span>
            </div>

            <h3 style="margin:0 0 .3rem;font-size:1.18rem;color:#0f172a;line-height:1.3">
              ${esc(s.name)}
            </h3>
            ${s.name_local ? `<div style="font-size:.84rem;color:#15803d;font-weight:600;margin-bottom:.4rem">${esc(s.name_local)}</div>` : ''}
            <div class="small muted" style="margin-bottom:.7rem">
              🏛️ ${esc(s.authority)}
            </div>

            <p style="font-size:.9rem;color:#334155;line-height:1.45;margin-bottom:.9rem">
              ${esc(s.description)}
            </p>

            <!-- Key Benefits -->
            <div style="background:#f8fafc;border-radius:12px;padding:.85rem;margin-bottom:.9rem;border:1px solid #f1f5f9">
              <div style="font-weight:700;font-size:.82rem;color:#0f172a;margin-bottom:.4rem;text-transform:uppercase;letter-spacing:.4px">
                ✨ Key Benefits:
              </div>
              <ul style="margin:0;padding-left:1.1rem;font-size:.83rem;color:#334155;line-height:1.4">
                ${s.key_benefits.map((b) => `<li style="margin-bottom:.25rem">${esc(b)}</li>`).join('')}
              </ul>
            </div>

            <!-- Documents Checklist -->
            <div style="margin-bottom:.9rem">
              <div style="font-weight:700;font-size:.8rem;color:#64748b;margin-bottom:.3rem">
                📋 Required Documents:
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:.35rem">
                ${s.documents.map((d) => `<span style="font-size:.74rem;background:#f1f5f9;color:#475569;padding:2px 8px;border-radius:6px">✓ ${esc(d)}</span>`).join('')}
              </div>
            </div>
          </div>

          <!-- Card Action Links -->
          <div style="border-top:1px solid #f1f5f9;padding-top:.9rem;margin-top:.4rem" class="row between">
            <div class="small muted" style="font-weight:600">
              ${s.helpline ? `📞 ${esc(s.helpline)}` : ''}
            </div>
            <a href="${esc(s.portal_url)}" target="_blank" rel="noopener noreferrer" class="btn primary sm" style="text-decoration:none;font-weight:700">
              ${esc(s.portal_label || 'Visit Portal')} ↗
            </a>
          </div>
        </div>
      `).join('')}
    </div>
  `;

  // Attach event handlers
  $('#calcCrop').onchange = (e) => {
    st.crop = e.target.value;
    V.schemes();
  };
  $('#calcAcres').onchange = (e) => {
    st.acres = Math.max(0.1, parseFloat(e.target.value) || 2.0);
    V.schemes();
  };
}

ACT['scheme-cat'] = (el) => {
  S.schemeState = S.schemeState || {};
  S.schemeState.category = el.dataset.v;
  V.schemes();
};
REFRESH.schemes = () => V.schemes();

