"""AI market intelligence: price comparison, demand trend, 7-day forecast, market recommendation.

Data comes from the `market_prices` table (Agmarknet-style rows). The shipped sample data is
SYNTHETIC; load real data with backend/import_prices.py (see data/README.md).
"""
import math
from datetime import date, timedelta


import config
from db import connect

PLACES = {
    "Bengaluru": (12.97, 77.59), "Mysuru": (12.30, 76.64), "Hubballi": (15.36, 75.12),
    "Davanagere": (14.47, 75.92), "Shivamogga": (13.93, 75.57), "Mangaluru": (12.91, 74.86),
    "Belagavi": (15.85, 74.50), "Raichur": (16.21, 77.36), "Mandya": (12.52, 76.90),
    "Hassan": (13.01, 76.10), "Udupi": (13.34, 74.74), "Chitradurga": (14.23, 76.40),
    "Tumakuru": (13.34, 77.10), "Kalaburagi": (17.33, 76.83), "Ballari": (15.14, 76.92),
    "Chikkamagaluru": (13.32, 75.77), "Kodagu": (12.42, 75.74), "Dharwad": (15.46, 75.01),
    "Haveri": (14.79, 75.40), "Vijayapura": (16.83, 75.72),
}
MARKETS = ["Bengaluru", "Mysuru", "Hubballi", "Davanagere", "Shivamogga",
           "Mangaluru", "Belagavi", "Raichur", "Mandya", "Hassan"]
DISTRICTS = sorted(PLACES)
CROPS = ["Rice", "Wheat", "Tomato", "Onion", "Cotton", "Sugarcane", "Maize", "Potato"]

_cache = {}



# ---- tiny pure-Python numerics (no numpy/scikit-learn: runs on locked-down PCs where compiled DLLs are blocked) ----
class Arr(list):
    """list of floats with slicing that keeps the type, and mean()."""
    def __getitem__(self, i):
        r = list.__getitem__(self, i)
        return Arr(r) if isinstance(i, slice) else r

    def mean(self):
        return sum(self) / len(self) if self else 0.0


def _ridge_fit(X, y, alpha=1.0):
    """Ridge regression with unpenalised intercept, solved by Gaussian elimination. Returns (weights, intercept)."""
    n, k = len(X), len(X[0])
    xm = [sum(r[j] for r in X) / n for j in range(k)]
    ym = sum(y) / n
    A = [[0.0] * k for _ in range(k)]
    b = [0.0] * k
    for r, t in zip(X, y):
        c = [r[j] - xm[j] for j in range(k)]
        for i in range(k):
            b[i] += c[i] * (t - ym)
            for j in range(i, k):
                A[i][j] += c[i] * c[j]
    for i in range(k):
        A[i][i] += alpha
        for j in range(i):
            A[i][j] = A[j][i]
    M = [A[i] + [b[i]] for i in range(k)]
    for col in range(k):
        piv = max(range(col, k), key=lambda r: abs(M[r][col]))
        M[col], M[piv] = M[piv], M[col]
        for r in range(col + 1, k):
            f = M[r][col] / M[col][col]
            for c in range(col, k + 1):
                M[r][c] -= f * M[col][c]
    w = [0.0] * k
    for i in range(k - 1, -1, -1):
        w[i] = (M[i][k] - sum(M[i][j] * w[j] for j in range(i + 1, k))) / M[i][i]
    return w, ym - sum(wi * xi for wi, xi in zip(w, xm))


def _ridge_predict(model, x):
    w, b = model
    return b + sum(wi * xi for wi, xi in zip(w, x))

def haversine_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(d))


def _series(db, crop, market, days=400):
    r = db.execute(
        "SELECT date, modal_price, arrivals_qtl FROM market_prices WHERE commodity=? AND market=? "
        "ORDER BY date DESC LIMIT ?", (crop, market, days)).fetchall()
    r = r[::-1]
    return [x["date"] for x in r], Arr(float(x["modal_price"]) for x in r), \
        Arr(float(x["arrivals_qtl"] or 0) for x in r)


def history(crop, market, days=60):
    db = connect()
    try:
        d, p, a = _series(db, crop, market, days)
    finally:
        db.close()
    return [{"date": x, "price": round(float(y), 1), "arrivals": round(float(z), 1)} for x, y, z in zip(d, p, a)]


def latest_prices(crop):
    """Latest modal price per market with 7-day change and arrivals (demand) trend."""
    db = connect()
    out = []
    try:
        for m in MARKETS:
            dates, p, arr = _series(db, crop, m, 40)
            if len(p) < 15:
                continue
            cur = float(p[-3:].mean())
            wk = float(p[-10:-7].mean())
            avg30 = float(p[-30:].mean())
            arr_now, arr_prev = float(arr[-7:].mean()), float(arr[-14:-7].mean()) or 1.0
            arr_chg = (arr_now - arr_prev) / arr_prev * 100
            pr_chg = (cur - wk) / wk * 100
            if pr_chg > 1.5 and arr_chg < 0:
                demand = "strong"      # rising price + falling supply
            elif pr_chg < -1.5 and arr_chg > 0:
                demand = "weak"
            else:
                demand = "steady"
            out.append({"market": m, "date": dates[-1], "modal": round(cur, 1),
                        "change_7d_pct": round(pr_chg, 1), "avg_30d": round(avg30, 1),
                        "vs_30d_pct": round((cur - avg30) / avg30 * 100, 1),
                        "arrivals_change_pct": round(arr_chg, 1), "demand": demand})
    finally:
        db.close()
    return sorted(out, key=lambda r: -r["modal"])


def _features(window, target_date):
    doy = target_date.timetuple().tm_yday
    m = window.mean()
    return [v / m for v in window] + [math.sin(2 * math.pi * doy / 365), math.cos(2 * math.pi * doy / 365)]


def forecast(crop, market, horizon=7, lags=7):
    """Ridge regression on 7 lagged prices + seasonality, iterated for `horizon` days.
    Reports hold-out MAPE on the last 30 days so the farmer can see how reliable it is."""
    db = connect()
    try:
        dates, p, _ = _series(db, crop, market, 400)
    finally:
        db.close()
    if len(p) < 60:
        return {"error": "not enough history", "forecast": []}
    key = (crop, market, dates[-1])
    if key in _cache:
        return _cache[key]
    d0 = [date.fromisoformat(x) for x in dates]

    def build(lo, hi):
        X, y = [], []
        for i in range(max(lags, lo), hi):
            X.append(_features(p[i - lags:i], d0[i]))
            y.append(p[i] / p[i - lags:i].mean())
        return X, y

    Xa, ya = build(0, len(p) - 30)
    Xb, yb = build(len(p) - 30, len(p))
    holdout = _ridge_fit(Xa, ya)
    pred = [_ridge_predict(holdout, x) for x in Xb]
    base = [p[i - lags:i].mean() for i in range(len(p) - 30, len(p))]
    errs = [abs(pr * bs - yt * bs) / (yt * bs) for pr, yt, bs in zip(pred, yb, base)]
    mape = sum(errs) / len(errs) * 100

    Xf, yf = build(0, len(p))
    model = _ridge_fit(Xf, yf)
    window = list(p[-lags:])
    out, day = [], d0[-1]
    for _ in range(horizon):
        day += timedelta(days=1)
        w = Arr(window[-lags:])
        nxt = float(_ridge_predict(model, _features(w, day)) * w.mean())
        window.append(nxt)
        out.append({"date": day.isoformat(), "price": round(nxt, 1)})
    last = float(p[-3:].mean())
    chg = (out[-1]["price"] - last) / last * 100
    res = {"crop": crop, "market": market, "last_price": round(last, 1), "forecast": out,
           "change_pct": round(chg, 1), "direction": "up" if chg > 1 else "down" if chg < -1 else "flat",
           "holdout_mape_pct": round(mape, 1), "model": "Ridge regression (lag7 + seasonality)"}
    _cache[key] = res
    return res


def recommend_markets(crop, district, quantity_qtl=10):
    """Rank markets by expected net price per quintal after transport."""
    origin = PLACES.get(district) or PLACES["Shivamogga"]
    rows = []
    for r in latest_prices(crop):
        km = haversine_km(origin, PLACES[r["market"]])
        transport = km * config.TRANSPORT_RS_PER_QTL_KM
        fc = forecast(crop, r["market"])
        fc_avg = sum(x["price"] for x in fc["forecast"]) / len(fc["forecast"]) if fc.get("forecast") else r["modal"]
        net_now = r["modal"] - transport
        net_fc = fc_avg - transport
        rows.append({**r, "distance_km": round(km), "transport_per_qtl": round(transport, 1),
                     "net_now": round(net_now, 1), "forecast_avg": round(fc_avg, 1),
                     "net_forecast": round(net_fc, 1), "forecast_direction": fc.get("direction"),
                     "net_total_now": round(net_now * quantity_qtl)})
    rows.sort(key=lambda x: -(x["net_now"] * 0.5 + x["net_forecast"] * 0.5))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows


def reference_price(crop, district=None):
    """Nearest-markets average modal price used to judge a bid."""
    rows = latest_prices(crop)
    if not rows:
        return None
    origin = PLACES.get(district) or PLACES["Shivamogga"]
    rows.sort(key=lambda r: haversine_km(origin, PLACES[r["market"]]))
    near = rows[:3]
    return round(sum(r["modal"] for r in near) / len(near), 1), near[0]["market"]


def bid_advice(crop, district, bid_price):
    """Plain-language accept/wait advice comparing a bid with market price and forecast."""
    ref = reference_price(crop, district)
    if not ref:
        return {"verdict": "unknown", "text": "No market data for this crop."}
    market_price, market = ref
    fc = forecast(crop, market)
    trend = fc.get("change_pct", 0) if fc.get("forecast") else 0
    return judge(bid_price, market_price, market, trend)


def judge(bid_price, market_price, market, trend):
    """Accept / consider / wait verdict from the bid vs nearby market price and forecast trend."""
    vs = (bid_price - market_price) / market_price * 100
    if vs >= 3 and trend <= 3:
        verdict = "accept"
    elif vs >= 0 and trend < -1:
        verdict = "accept"
    elif vs < -3 or (vs < 2 and trend > 3):
        verdict = "wait"
    else:
        verdict = "consider"
    return {"verdict": verdict, "market_price": market_price, "market": market,
            "vs_market_pct": round(vs, 1), "forecast_change_pct": trend}
