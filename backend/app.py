"""AgriConnect AI - Flask API server.

Run:  python backend/app.py        (serves API + frontend on http://localhost:5000)
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import Flask, Response, g, jsonify, request, send_from_directory
from werkzeug.security import check_password_hash, generate_password_hash

import agent
import config
import market
from db import close_db, get_db, init_db, row, rows, tx
from events import hub

app = Flask(__name__, static_folder=config.FRONTEND_DIR, static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
app.teardown_appcontext(close_db)
os.makedirs(config.UPLOAD_DIR, exist_ok=True)

MOBILE_RE = re.compile(r"^[6-9]\d{9}$")


# ------------------------------------------------------------------ errors / helpers
class ApiError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


@app.errorhandler(ApiError)
def _api_error(e):
    return jsonify({"error": e.message, **e.extra}), e.status


@app.errorhandler(404)
def _404(_e):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found"}), 404
    return send_from_directory(config.FRONTEND_DIR, "index.html")


@app.errorhandler(413)
def _413(_e):
    return jsonify({"error": "Upload too large (max 4 MB)"}), 413


@app.errorhandler(Exception)
def _500(e):
    app.logger.exception(e)
    return jsonify({"error": "Server error"}), 500


@app.after_request
def _headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def body():
    return request.get_json(silent=True) or {}


def num(v, name, lo=None, hi=None, required=True):
    if v in (None, ""):
        if required:
            raise ApiError(f"{name} is required")
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ApiError(f"{name} must be a number")
    if x != x or x in (float("inf"), float("-inf")):
        raise ApiError(f"{name} is invalid")
    if lo is not None and x < lo:
        raise ApiError(f"{name} must be at least {lo}")
    if hi is not None and x > hi:
        raise ApiError(f"{name} must be at most {hi}")
    return x


def text(v, name, maxlen=100, required=True):
    v = (v or "").strip() if isinstance(v, str) else ""
    if required and not v:
        raise ApiError(f"{name} is required")
    if len(v) > maxlen:
        raise ApiError(f"{name} is too long")
    return v


def public(u):
    if not u:
        return None
    u = dict(u)
    u.pop("password_hash", None)
    return u


def make_token(u):
    exp = datetime.now(timezone.utc) + timedelta(hours=12)
    return jwt.encode({"sub": str(u["id"]), "role": u["role"], "exp": exp}, config.JWT_SECRET, algorithm="HS256")


def auth(*roles):
    def deco(fn):
        @wraps(fn)
        def w(*a, **k):
            tok = request.headers.get("Authorization", "").replace("Bearer ", "") or request.args.get("token", "")
            try:
                p = jwt.decode(tok, config.JWT_SECRET, algorithms=["HS256"])
                uid = int(p["sub"])
            except Exception:
                raise ApiError("Please log in", 401)
            u = row(get_db(), "SELECT * FROM users WHERE id=?", (uid,))
            if not u or not u["active"]:
                raise ApiError("Account not found or disabled", 401)
            if roles and u["role"] not in roles:
                raise ApiError("Not allowed for your account type", 403)
            g.user = u
            return fn(*a, **k)
        return w
    return deco


def send_sms(mobile, message):
    """Hook for a real SMS gateway (MSG91 / Twilio / Firebase Auth). Prototype just logs."""
    app.logger.info("SMS to %s: %s", mobile, message)


# --- notifications are written inside the DB transaction, published after commit
def notify(db, uid, kind, message, ref=None):
    db.execute("INSERT INTO notifications(user_id,kind,message,ref) VALUES(?,?,?,?)", (uid, kind, message, ref))
    g.setdefault("pending", []).append(([uid], "notification", {"kind": kind, "message": message, "ref": ref}))


def flush():
    for targets, ev, data in g.pop("pending", []):
        hub.publish(targets, ev, data)


def broadcast(event, data):
    g.setdefault("pending", []).append((None, event, data))


def award(db, uid, points, reason, ref=None, once_key=None):
    if once_key and row(db, "SELECT 1 x FROM reward_ledger WHERE user_id=? AND ref=?", (uid, once_key)):
        return 0
    db.execute("INSERT INTO reward_ledger(user_id,points,reason,ref) VALUES(?,?,?,?)", (uid, points, reason, once_key or ref))
    notify(db, uid, "reward", f"+{points} reward points: {reason}" if points > 0 else f"{points} reward points: {reason}")
    return points


def points_balance(db, uid):
    return row(db, "SELECT COALESCE(SUM(points),0) p FROM reward_ledger WHERE user_id=?", (uid,))["p"]


def wallet_balance(db, uid):
    r = row(db, "SELECT balance FROM wallets WHERE user_id=?", (uid,))
    if not r:
        db.execute("INSERT OR IGNORE INTO wallets(user_id,balance) VALUES(?,0)", (uid,))
        return 0.0
    return r["balance"] if r else 0.0


def wallet_held(db, uid, exclude_listing=None):
    sql, a = "SELECT COALESCE(SUM(price*quantity_qtl),0) h FROM bids WHERE buyer_id=? AND status='active'", [uid]
    if exclude_listing:
        sql += " AND listing_id<>?"
        a.append(exclude_listing)
    return row(db, sql, a)["h"]


def wallet_summary(db, uid):
    bal, held = wallet_balance(db, uid), wallet_held(db, uid)
    inc = row(db, "SELECT COALESCE(SUM(amount),0) s FROM wallet_txns WHERE user_id=? AND amount>0", (uid,))["s"]
    exp = row(db, "SELECT COALESCE(SUM(ABS(amount)),0) s FROM wallet_txns WHERE user_id=? AND amount<0", (uid,))["s"]
    peers = rows(db, "SELECT DISTINCT u.id, u.name, u.role FROM transactions t "
                     "JOIN users u ON u.id = CASE WHEN t.farmer_id=? THEN t.buyer_id ELSE t.farmer_id END "
                     "WHERE t.farmer_id=? OR t.buyer_id=? LIMIT 6", (uid, uid, uid))
    return {"balance": round(bal, 2), "held": round(held, 2), "available": round(bal - held, 2),
            "income": round(inc, 2), "expense": round(exp, 2), "peers": peers,
            "low": (bal - held) < config.LOW_WALLET_THRESHOLD}


def check_low_balance(db, uid):
    s = wallet_summary(db, uid)
    if s["low"]:
        notify(db, uid, "wallet", f"Low wallet balance: Rs {s['available']:.0f} available. Add funds to keep bidding.")


def complete_profile(u):
    return bool(u.get("name") and u.get("district") and u.get("crops") and (u.get("farm_size_acres") or 0) > 0 and u.get("language"))


def issue(db, u):
    """Token + daily activity points."""
    today = date.today().isoformat()
    if u["role"] == "farmer" and u.get("last_daily_points") != today:
        with tx(db):
            db.execute("UPDATE users SET last_daily_points=? WHERE id=?", (today, u["id"]))
            award(db, u["id"], config.POINTS["daily"], "Daily activity", once_key=f"daily:{today}")
        flush()
    return {"token": make_token(u), "user": public(row(db, "SELECT * FROM users WHERE id=?", (u["id"],)))}


# ------------------------------------------------------------------ config / static
@app.get("/")
def index():
    return send_from_directory(config.FRONTEND_DIR, "index.html")


@app.get("/uploads/<path:name>")
def uploads(name):
    return send_from_directory(config.UPLOAD_DIR, name)


@app.get("/api/config")
def api_config():
    return jsonify({"languages": [{"code": c, "name": n, "speech": s} for c, n, s in config.LANGUAGES],
                    "crops": market.CROPS, "districts": market.DISTRICTS, "markets": market.MARKETS,
                    "demo_mode": config.DEMO_MODE, "price_api": soil.shop_search_on(), "produce": list(soil.CROP_PH), "ai_mode": "gemini" if config.GEMINI_API_KEY else ("claude" if config.ANTHROPIC_API_KEY else "offline"),
                    "points": config.POINTS, "point_value_rs": config.POINT_VALUE_RS,
                    "max_points_discount_pct": config.MAX_POINTS_DISCOUNT_PCT,
                    "member_discount_pct": config.REGISTERED_FARMER_DISCOUNT_PCT})


# ------------------------------------------------------------------ auth
@app.post("/api/auth/farmer/otp")
def farmer_otp():
    b = body()
    mobile = text(b.get("mobile"), "Mobile", 10)
    if not MOBILE_RE.match(mobile):
        raise ApiError("Enter a valid 10-digit Indian mobile number")
    db = get_db()
    existing = row(db, "SELECT role FROM users WHERE mobile=?", (mobile,))
    if existing and existing["role"] != "farmer":
        raise ApiError("This mobile is registered with a different account type")
    code = f"{secrets.randbelow(10**6):06d}"
    db.execute("INSERT OR REPLACE INTO otps(mobile,code_hash,expires_at,attempts) VALUES(?,?,?,0)",
               (mobile, hashlib.sha256((code + mobile).encode()).hexdigest(), int(datetime.now().timestamp()) + 300))
    send_sms(mobile, f"Your AgriConnect OTP is {code}. Valid for 5 minutes.")
    out = {"sent": True, "is_new": existing is None}
    if config.DEMO_MODE:
        out["demo_otp"] = code   # DEMO ONLY - disable by DEMO_MODE=0 in production
    return jsonify(out)


@app.post("/api/auth/farmer/verify")
def farmer_verify():
    b = body()
    mobile, otp = text(b.get("mobile"), "Mobile", 10), text(b.get("otp"), "OTP", 6)
    db = get_db()
    o = row(db, "SELECT * FROM otps WHERE mobile=?", (mobile,))
    if not o or o["expires_at"] < datetime.now().timestamp():
        raise ApiError("OTP expired. Request a new one.")
    if o["attempts"] >= 5:
        raise ApiError("Too many wrong attempts. Request a new OTP.", 429)
    if not hmac.compare_digest(o["code_hash"], hashlib.sha256((otp + mobile).encode()).hexdigest()):
        db.execute("UPDATE otps SET attempts=attempts+1 WHERE mobile=?", (mobile,))
        raise ApiError("Wrong OTP")
    u = row(db, "SELECT * FROM users WHERE mobile=?", (mobile,))
    if u:
        if u["role"] != "farmer":
            raise ApiError("This mobile is registered with a different account type")
        db.execute("DELETE FROM otps WHERE mobile=?", (mobile,))
        return jsonify(issue(db, u))
    p = b.get("profile") or {}
    if not p.get("name"):
        return jsonify({"needs_profile": True})           # OTP kept; client resubmits with profile
    crops = [c for c in (p.get("crops") or []) if isinstance(c, str)][:10]
    lang = p.get("language") if p.get("language") in dict((c, 1) for c, _, _ in config.LANGUAGES) else "en"
    with tx(db):
        cur = db.execute(
            "INSERT INTO users(role,name,mobile,language,district,village,crops,farm_size_acres,verified) VALUES('farmer',?,?,?,?,?,?,?,1)",
            (text(p.get("name"), "Name", 80), mobile, lang, text(p.get("district"), "District", 60, False),
             text(p.get("village"), "Village", 60, False), ",".join(crops), num(p.get("farm_size_acres"), "Farm size", 0, 10000, False) or 0))
        uid = cur.lastrowid
        db.execute("DELETE FROM otps WHERE mobile=?", (mobile,))
        award(db, uid, config.POINTS["register"], "Registered on AgriConnect", once_key="register")
        u = row(db, "SELECT * FROM users WHERE id=?", (uid,))
        if complete_profile(u):
            db.execute("UPDATE users SET profile_complete=1 WHERE id=?", (uid,))
            award(db, uid, config.POINTS["profile_complete"], "Completed your profile", once_key="profile_complete")
    flush()
    return jsonify(issue(db, row(db, "SELECT * FROM users WHERE id=?", (uid,)))), 201


@app.post("/api/auth/buyer/register")
def buyer_register():
    b = body()
    mobile = text(b.get("mobile"), "Mobile", 10)
    if not MOBILE_RE.match(mobile):
        raise ApiError("Enter a valid 10-digit Indian mobile number")
    pw = text(b.get("password"), "Password", 100)
    if len(pw) < 6:
        raise ApiError("Password must be at least 6 characters")
    email = text(b.get("email"), "Email", 120, False)
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ApiError("Enter a valid email")
    btype = b.get("buyer_type") if b.get("buyer_type") in ("retailer", "wholesaler", "company", "consumer") else "retailer"
    db = get_db()
    if row(db, "SELECT 1 x FROM users WHERE mobile=?", (mobile,)):
        raise ApiError("This mobile is already registered", 409)
    with tx(db):
        cur = db.execute(
            "INSERT INTO users(role,name,mobile,email,password_hash,district,org_name,buyer_type,verified,profile_complete,language) VALUES('buyer',?,?,?,?,?,?,?,?,1,?)",
            (text(b.get("name"), "Name", 80), mobile, email, generate_password_hash(pw), text(b.get("district"), "District", 60, False),
             text(b.get("org_name"), "Organisation", 100, False), btype, 1 if config.AUTO_VERIFY_BUYERS else 0, b.get("language") or "en"))
        db.execute("INSERT INTO wallets(user_id,balance) VALUES(?,0)", (cur.lastrowid,))
    return jsonify(issue(db, row(db, "SELECT * FROM users WHERE id=?", (cur.lastrowid,)))), 201


@app.post("/api/auth/login")
def login():
    b = body()
    ident, pw = text(b.get("login"), "Mobile / username", 30), text(b.get("password"), "Password", 100)
    db = get_db()
    u = row(db, "SELECT * FROM users WHERE mobile=? AND role IN ('buyer','admin')", (ident,))
    if not u or not u["password_hash"] or not check_password_hash(u["password_hash"], pw):
        raise ApiError("Wrong login or password", 401)
    if not u["active"]:
        raise ApiError("Account suspended. Contact support.", 403)
    return jsonify(issue(db, u))


@app.get("/api/me")
@auth()
def me():
    db = get_db()
    out = {"user": public(g.user)}
    if g.user["role"] == "farmer":
        out["points"] = points_balance(db, g.user["id"])
    if g.user["role"] == "buyer":
        out["wallet"] = wallet_summary(db, g.user["id"])
    return jsonify(out)


@app.put("/api/me")
@auth("farmer", "buyer")
def update_me():
    b, db, u = body(), get_db(), g.user
    crops = ",".join([c for c in (b.get("crops") or u["crops"].split(",")) if isinstance(c, str) and c][:10]) if isinstance(b.get("crops", []), list) else u["crops"]
    lang_ok = {c for c, _, _ in config.LANGUAGES}
    with tx(db):
        db.execute("UPDATE users SET name=?,district=?,village=?,crops=?,farm_size_acres=?,language=?,org_name=? WHERE id=?",
                   (text(b.get("name", u["name"]), "Name", 80), text(b.get("district", u["district"]), "District", 60, False),
                    text(b.get("village", u["village"]), "Village", 60, False), crops,
                    num(b.get("farm_size_acres", u["farm_size_acres"]), "Farm size", 0, 10000, False) or 0,
                    b.get("language") if b.get("language") in lang_ok else u["language"],
                    text(b.get("org_name", u["org_name"]), "Organisation", 100, False), u["id"]))
        nu = row(db, "SELECT * FROM users WHERE id=?", (u["id"],))
        if u["role"] == "farmer" and complete_profile(nu):
            db.execute("UPDATE users SET profile_complete=1 WHERE id=?", (u["id"],))
            award(db, u["id"], config.POINTS["profile_complete"], "Completed your profile", once_key="profile_complete")
    flush()
    return jsonify({"user": public(row(db, "SELECT * FROM users WHERE id=?", (u["id"],))), "points": points_balance(db, u["id"])})


# ------------------------------------------------------------------ listings
def save_image(data_url):
    if not data_url:
        return None
    m = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$", data_url, re.S)
    if not m:
        raise ApiError("Photo must be a PNG, JPEG or WebP image")
    raw = base64.b64decode(m.group(2), validate=False)
    if len(raw) > 2 * 1024 * 1024:
        raise ApiError("Photo too large (max 2 MB)")
    sigs = {"png": b"\x89PNG", "jpeg": b"\xff\xd8", "jpg": b"\xff\xd8", "webp": b"RIFF"}
    if not raw.startswith(sigs[m.group(1)]):
        raise ApiError("Photo content does not match its type")
    name = f"{uuid.uuid4().hex}.{'jpg' if m.group(1) == 'jpeg' else m.group(1)}"
    with open(os.path.join(config.UPLOAD_DIR, name), "wb") as f:
        f.write(raw)
    return name


def listing_row(db, l):
    top = row(db, "SELECT MAX(price) p, COUNT(*) n FROM bids WHERE listing_id=? AND status='active'", (l["id"],))
    f = row(db, "SELECT name, district, village FROM users WHERE id=?", (l["farmer_id"],)) or {}
    l = dict(l)
    l["image_url"] = f"/uploads/{l['image']}" if l.get("image") else None
    l["top_bid"], l["bid_count"] = top["p"], top["n"]
    l["farmer"] = f
    return l


@app.post("/api/listings")
@auth("farmer")
def create_listing():
    b, db, u = body(), get_db(), g.user
    crop = text(b.get("crop"), "Crop", 40)
    quality = b.get("quality") if b.get("quality") in ("A", "B", "C") else None
    if not quality:
        raise ApiError("Quality must be A, B or C")
    qty = num(b.get("quantity_qtl"), "Quantity", 0.1, 100000)
    minp = num(b.get("min_price"), "Minimum price", 1, 10_000_000)
    exp = num(b.get("expected_price"), "Expected price", 1, 10_000_000, False)
    if exp and exp < minp:
        raise ApiError("Expected price cannot be below the minimum price")
    hd = text(b.get("harvest_date"), "Harvest date", 10, False)
    if hd:
        try:
            d = date.fromisoformat(hd)
        except ValueError:
            raise ApiError("Harvest date must be YYYY-MM-DD")
        if d > date.today() + timedelta(days=30):
            raise ApiError("Harvest date is too far in the future")
    img = save_image(b.get("image"))
    desc = text(b.get("description"), "Description", 500, False)
    with tx(db):
        cur = db.execute(
            "INSERT INTO listings(farmer_id,crop,variety,quantity_qtl,quality,harvest_date,min_price,expected_price,district,description,image) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (u["id"], crop, text(b.get("variety"), "Variety", 60, False), qty, quality, hd or None, minp, exp,
             text(b.get("district"), "District", 60, False) or u["district"], desc, img))
        pts = config.POINTS["listing"] + (config.POINTS["listing_quality"] if (img and desc and hd) else 0)
        award(db, u["id"], pts, f"Listed {crop}" + (" with complete details" if pts > config.POINTS["listing"] else ""), ref=f"listing:{cur.lastrowid}")
        broadcast("listing_changed", {"listing_id": cur.lastrowid})
    flush()
    return jsonify(listing_row(db, row(db, "SELECT * FROM listings WHERE id=?", (cur.lastrowid,)))), 201


@app.get("/api/listings")
@auth()
def list_listings():
    db, u, a = get_db(), g.user, request.args
    sql, args = "SELECT l.* FROM listings l JOIN users f ON f.id=l.farmer_id WHERE f.active=1", []
    if a.get("mine") and u["role"] == "farmer":
        sql += " AND l.farmer_id=?"
        args.append(u["id"])
        if a.get("status"):
            sql += " AND l.status=?"
            args.append(a["status"])
    else:
        sql += " AND l.status='open'" if u["role"] != "admin" else ""
    if a.get("crop"):
        sql += " AND l.crop=?"
        args.append(a["crop"])
    if a.get("district"):
        sql += " AND l.district=?"
        args.append(a["district"])
    if a.get("quality"):
        sql += " AND l.quality=?"
        args.append(a["quality"])
    if a.get("min_qty"):
        sql += " AND l.quantity_qtl>=?"
        args.append(num(a["min_qty"], "min_qty", 0))
    if a.get("q"):
        sql += " AND (l.crop LIKE ? OR l.variety LIKE ? OR l.description LIKE ?)"
        args += [f"%{a['q'][:40]}%"] * 3
    sql += " ORDER BY l.id DESC LIMIT 100"
    return jsonify([listing_row(db, l) for l in rows(db, sql, args)])


def _board(db, l, viewer):
    """Bid board. Farmer (owner) sees names + AI advice; buyers see anonymised market depth."""
    bids = rows(db, "SELECT b.*, u.name buyer_name, u.org_name, u.buyer_type, u.district buyer_district FROM bids b JOIN users u ON u.id=b.buyer_id "
                    "WHERE b.listing_id=? AND b.status='active' ORDER BY b.price DESC, b.created_at ASC", (l["id"],))
    order = {r["buyer_id"]: i + 1 for i, r in enumerate(rows(db, "SELECT buyer_id FROM bids WHERE listing_id=? GROUP BY buyer_id ORDER BY MIN(id)", (l["id"],)))}
    ref = market.reference_price(l["crop"], l["district"])
    fc = market.forecast(l["crop"], ref[1]) if ref else {}
    trend = fc.get("change_pct", 0) if fc.get("forecast") else 0
    owner = viewer["role"] in ("farmer", "admin") and (viewer["role"] == "admin" or viewer["id"] == l["farmer_id"])
    out = []
    for i, bd in enumerate(bids):
        item = {"id": bd["id"], "rank": i + 1, "price": bd["price"], "quantity_qtl": bd["quantity_qtl"], "total": round(bd["price"] * bd["quantity_qtl"], 2),
                "delivery": bd["delivery"], "updated_at": bd["updated_at"], "mine": bd["buyer_id"] == viewer["id"]}
        if owner:
            item["buyer"] = {"name": bd["buyer_name"], "org": bd["org_name"], "type": bd["buyer_type"], "district": bd["buyer_district"]}
            item["advice"] = market.judge(bd["price"], ref[0], ref[1], trend) if ref else None
        else:
            item["label"] = f"Buyer #{order[bd['buyer_id']]}"
            if not item["mine"]:
                item.pop("delivery")
        out.append(item)
    hist = rows(db, "SELECT price, quantity_qtl, created_at FROM bid_events WHERE listing_id=? ORDER BY id", (l["id"],))
    return {"bids": out, "history": hist, "market_ref": {"price": ref[0], "market": ref[1], "forecast_change_pct": trend} if ref else None}


@app.get("/api/listings/<int:lid>")
@auth()
def listing_detail(lid):
    db = get_db()
    l = row(db, "SELECT * FROM listings WHERE id=?", (lid,))
    if not l:
        raise ApiError("Listing not found", 404)
    out = listing_row(db, l)
    out.update(_board(db, l, g.user))
    return jsonify(out)


@app.post("/api/listings/<int:lid>/cancel")
@auth("farmer", "admin")
def cancel_listing(lid):
    db = get_db()
    with tx(db):
        l = row(db, "SELECT * FROM listings WHERE id=?", (lid,))
        if not l or (g.user["role"] == "farmer" and l["farmer_id"] != g.user["id"]):
            raise ApiError("Listing not found", 404)
        if l["status"] != "open":
            raise ApiError("Only open listings can be cancelled")
        for bd in rows(db, "SELECT * FROM bids WHERE listing_id=? AND status='active'", (lid,)):
            db.execute("UPDATE bids SET status='cancelled', updated_at=CURRENT_TIMESTAMP WHERE id=?", (bd["id"],))
            notify(db, bd["buyer_id"], "bid", f"Listing for {l['crop']} was cancelled. Your reserved funds are released.", f"listing:{lid}")
        db.execute("UPDATE listings SET status='cancelled', closed_at=CURRENT_TIMESTAMP WHERE id=?", (lid,))
        broadcast("listing_changed", {"listing_id": lid})
    flush()
    return jsonify({"ok": True})


# ------------------------------------------------------------------ bidding
@app.post("/api/listings/<int:lid>/bids")
@auth("buyer")
def place_bid(lid):
    b, db, u = body(), get_db(), g.user
    price = num(b.get("price"), "Bid price", 1, 10_000_000)
    qty = num(b.get("quantity_qtl"), "Quantity", 0.1, 100000)
    delivery = text(b.get("delivery"), "Delivery requirements", 200, False)
    if not u["verified"]:
        raise ApiError("Your buyer account is awaiting verification by the admin", 403)
    with tx(db):
        l = row(db, "SELECT * FROM listings WHERE id=?", (lid,))
        if not l or l["status"] != "open":
            raise ApiError("This listing is closed", 409)
        if price < l["min_price"]:
            raise ApiError(f"Bid must be at least the minimum price Rs {l['min_price']:.0f}/qtl", minimum=l["min_price"])
        if qty > l["quantity_qtl"]:
            raise ApiError(f"Only {l['quantity_qtl']:g} quintal available")
        existing = row(db, "SELECT * FROM bids WHERE listing_id=? AND buyer_id=? AND status='active'", (lid, u["id"]))
        if existing and price < existing["price"]:
            raise ApiError(f"You can only raise your bid (current Rs {existing['price']:.0f}). Withdraw it to bid lower.")
        need = price * qty
        available = wallet_balance(db, u["id"]) - wallet_held(db, u["id"], exclude_listing=lid)
        if available < need:
            raise ApiError(f"Insufficient wallet balance. Need Rs {need:.0f}, available Rs {available:.0f}. Add funds to bid.", 402,
                           required=round(need, 2), available=round(available, 2))
        prev_top = row(db, "SELECT buyer_id, price FROM bids WHERE listing_id=? AND status='active' AND buyer_id<>? ORDER BY price DESC LIMIT 1", (lid, u["id"]))
        if existing:
            db.execute("UPDATE bids SET price=?, quantity_qtl=?, delivery=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (price, qty, delivery, existing["id"]))
            bid_id = existing["id"]
        else:
            bid_id = db.execute("INSERT INTO bids(listing_id,buyer_id,price,quantity_qtl,delivery) VALUES(?,?,?,?,?)", (lid, u["id"], price, qty, delivery)).lastrowid
        db.execute("INSERT INTO bid_events(listing_id,crop,buyer_id,price,quantity_qtl) VALUES(?,?,?,?,?)", (lid, l["crop"], u["id"], price, qty))
        who = u["org_name"] or u["name"]
        notify(db, l["farmer_id"], "bid", f"{'Updated' if existing else 'New'} bid on your {l['crop']}: Rs {price:.0f}/qtl for {qty:g} qtl by {who}", f"listing:{lid}")
        if prev_top and price > prev_top["price"]:
            notify(db, prev_top["buyer_id"], "outbid", f"You were outbid on {l['crop']}. Highest bid is now Rs {price:.0f}/qtl.", f"listing:{lid}")
        broadcast("bid_update", {"listing_id": lid})
        check_low_balance(db, u["id"])
    flush()
    return jsonify({"ok": True, "bid_id": bid_id, "wallet": wallet_summary(db, u["id"])}), 201


@app.post("/api/bids/<int:bid_id>/withdraw")
@auth("buyer")
def withdraw_bid(bid_id):
    db = get_db()
    with tx(db):
        bd = row(db, "SELECT * FROM bids WHERE id=? AND buyer_id=?", (bid_id, g.user["id"]))
        if not bd or bd["status"] != "active":
            raise ApiError("Active bid not found", 404)
        db.execute("UPDATE bids SET status='withdrawn', updated_at=CURRENT_TIMESTAMP WHERE id=?", (bid_id,))
        l = row(db, "SELECT * FROM listings WHERE id=?", (bd["listing_id"],))
        notify(db, l["farmer_id"], "bid", f"A bid on your {l['crop']} was withdrawn.", f"listing:{l['id']}")
        broadcast("bid_update", {"listing_id": l["id"]})
    flush()
    return jsonify({"ok": True, "wallet": wallet_summary(db, g.user["id"])})


@app.post("/api/bids/<int:bid_id>/reject")
@auth("farmer")
def reject_bid(bid_id):
    db = get_db()
    with tx(db):
        bd = row(db, "SELECT b.*, l.farmer_id, l.crop FROM bids b JOIN listings l ON l.id=b.listing_id WHERE b.id=?", (bid_id,))
        if not bd or bd["farmer_id"] != g.user["id"] or bd["status"] != "active":
            raise ApiError("Active bid not found", 404)
        db.execute("UPDATE bids SET status='rejected', updated_at=CURRENT_TIMESTAMP WHERE id=?", (bid_id,))
        notify(db, bd["buyer_id"], "bid", f"Your bid of Rs {bd['price']:.0f}/qtl on {bd['crop']} was declined. Funds released.", f"listing:{bd['listing_id']}")
        broadcast("bid_update", {"listing_id": bd["listing_id"]})
    flush()
    return jsonify({"ok": True})


@app.post("/api/bids/<int:bid_id>/accept")
@auth("farmer")
def accept_bid(bid_id):
    db, u = get_db(), g.user
    with tx(db):
        bd = row(db, "SELECT b.*, l.farmer_id, l.crop, l.status lstatus FROM bids b JOIN listings l ON l.id=b.listing_id WHERE b.id=?", (bid_id,))
        if not bd or bd["farmer_id"] != u["id"]:
            raise ApiError("Bid not found", 404)
        if bd["lstatus"] != "open" or bd["status"] != "active":
            raise ApiError("This bid or listing is no longer open", 409)
        total = round(bd["price"] * bd["quantity_qtl"], 2)
        bal = wallet_balance(db, bd["buyer_id"])
        if bal < total:   # cannot happen while funds are reserved, but never settle on a negative balance
            raise ApiError("Buyer wallet cannot cover this bid", 409)
        tid = db.execute("INSERT INTO transactions(listing_id,bid_id,farmer_id,buyer_id,crop,quantity_qtl,price,total,delivery) VALUES(?,?,?,?,?,?,?,?,?)",
                         (bd["listing_id"], bid_id, u["id"], bd["buyer_id"], bd["crop"], bd["quantity_qtl"], bd["price"], total, bd["delivery"])).lastrowid
        receipt = f"AC-{date.today():%Y%m%d}-{tid:05d}"
        db.execute("UPDATE transactions SET receipt_no=? WHERE id=?", (receipt, tid))
        db.execute("UPDATE wallets SET balance=balance-? WHERE user_id=?", (total, bd["buyer_id"]))
        db.execute("INSERT INTO wallet_txns(user_id,type,amount,balance_after,ref,note) VALUES(?,?,?,?,?,?)",
                   (bd["buyer_id"], "purchase", -total, bal - total, receipt, f"{bd['quantity_qtl']:g} qtl {bd['crop']} @ Rs {bd['price']:.0f}"))
        db.execute("INSERT OR IGNORE INTO wallets(user_id,balance) VALUES(?,0)", (u["id"],))
        f_bal = wallet_balance(db, u["id"]) + total
        db.execute("UPDATE wallets SET balance=? WHERE user_id=?", (f_bal, u["id"]))
        db.execute("INSERT INTO wallet_txns(user_id,type,amount,balance_after,ref,note) VALUES(?,?,?,?,?,?)",
                   (u["id"], "sale", total, f_bal, receipt, f"Received for {bd['quantity_qtl']:g} qtl {bd['crop']} @ Rs {bd['price']:.0f}"))
        db.execute("UPDATE bids SET status='accepted', updated_at=CURRENT_TIMESTAMP WHERE id=?", (bid_id,))
        db.execute("UPDATE listings SET status='sold', closed_at=CURRENT_TIMESTAMP WHERE id=?", (bd["listing_id"],))
        for other in rows(db, "SELECT * FROM bids WHERE listing_id=? AND status='active'", (bd["listing_id"],)):
            db.execute("UPDATE bids SET status='lost', updated_at=CURRENT_TIMESTAMP WHERE id=?", (other["id"],))
            notify(db, other["buyer_id"], "bid", f"Listing for {bd['crop']} was sold to another buyer. Your funds are released.", f"listing:{bd['listing_id']}")
        pts = config.POINTS["sale"] + int(total // 1000) * config.POINTS["sale_per_1000"]
        award(db, u["id"], pts, f"Sale completed: {bd['quantity_qtl']:g} qtl {bd['crop']}", once_key=f"sale:{tid}")
        notify(db, bd["buyer_id"], "bid", f"Your bid was accepted! {bd['quantity_qtl']:g} qtl {bd['crop']} for Rs {total:.0f}. Receipt {receipt}.", f"tx:{tid}")
        notify(db, u["id"], "sale", f"Sale recorded: Rs {total:.0f} from {bd['quantity_qtl']:g} qtl {bd['crop']}. Receipt {receipt}.", f"tx:{tid}")
        check_low_balance(db, bd["buyer_id"])
        broadcast("bid_update", {"listing_id": bd["listing_id"]})
        broadcast("listing_changed", {"listing_id": bd["listing_id"]})
    flush()
    t = row(db, "SELECT * FROM transactions WHERE id=?", (tid,))
    return jsonify({"transaction": t, "points_earned": pts, "points_balance": points_balance(db, u["id"])})


@app.get("/api/my/bids")
@auth("buyer")
def my_bids():
    db, u = get_db(), g.user
    out = []
    for bd in rows(db, "SELECT b.*, l.crop, l.status lstatus, l.district, l.min_price, l.quality FROM bids b JOIN listings l ON l.id=b.listing_id WHERE b.buyer_id=? ORDER BY b.id DESC LIMIT 100", (u["id"],)):
        top = row(db, "SELECT MAX(price) p FROM bids WHERE listing_id=? AND status='active'", (bd["listing_id"],))["p"]
        bd["top_price"] = top
        bd["is_top"] = bd["status"] == "active" and top == bd["price"]
        bd["total"] = round(bd["price"] * bd["quantity_qtl"], 2)
        ref = market.reference_price(bd["crop"], bd["district"])
        bd["market_price"] = ref[0] if ref else bd["min_price"]
        bd["market_name"] = ref[1] if ref else "Mandi"
        bd["savings_vs_market"] = round((bd["market_price"] - bd["price"]) * bd["quantity_qtl"], 2)
        out.append(bd)
    return jsonify(out)


# ------------------------------------------------------------------ transactions
def _tx_rows(db, where, args):
    return rows(db, f"SELECT t.*, f.name farmer_name, f.district farmer_district, b.name buyer_name, b.org_name buyer_org FROM transactions t "
                    f"JOIN users f ON f.id=t.farmer_id JOIN users b ON b.id=t.buyer_id WHERE {where} ORDER BY t.id DESC LIMIT 100", args)


@app.get("/api/transactions")
@auth("farmer", "buyer")
def my_transactions():
    col = "t.farmer_id" if g.user["role"] == "farmer" else "t.buyer_id"
    return jsonify(_tx_rows(get_db(), f"{col}=?", (g.user["id"],)))


@app.get("/api/transactions/<int:tid>/receipt")
@auth()
def receipt(tid):
    r = _tx_rows(get_db(), "t.id=?", (tid,))
    if not r or (g.user["role"] != "admin" and g.user["id"] not in (r[0]["farmer_id"], r[0]["buyer_id"])):
        raise ApiError("Receipt not found", 404)
    return jsonify(r[0])


@app.post("/api/transactions/<int:tid>/status")
@auth("farmer", "buyer")
def tx_status(tid):
    new = body().get("status")
    db, u = get_db(), g.user
    with tx(db):
        t = row(db, "SELECT * FROM transactions WHERE id=?", (tid,))
        if not t or u["id"] not in (t["farmer_id"], t["buyer_id"]):
            raise ApiError("Transaction not found", 404)
        if new == "dispatched" and u["role"] == "farmer" and t["status"] == "confirmed":
            other = t["buyer_id"]
        elif new == "delivered" and u["role"] == "buyer" and t["status"] == "dispatched":
            other = t["farmer_id"]
        else:
            raise ApiError("This status change is not allowed")
        db.execute("UPDATE transactions SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (new, tid))
        notify(db, other, "sale", f"Order {t['receipt_no']} marked {new}.", f"tx:{tid}")
    flush()
    return jsonify({"ok": True})


@app.post("/api/transactions/<int:tid>/cancel")
@auth("farmer", "buyer")
def tx_cancel(tid):
    """Cancel before dispatch: refund the buyer's wallet, reverse the farmer's sale points."""
    db, u = get_db(), g.user
    with tx(db):
        t = row(db, "SELECT * FROM transactions WHERE id=?", (tid,))
        if not t or u["id"] not in (t["farmer_id"], t["buyer_id"]):
            raise ApiError("Transaction not found", 404)
        if t["status"] != "confirmed":
            raise ApiError("Only confirmed (not yet dispatched) transactions can be cancelled and refunded")
        bal = wallet_balance(db, t["buyer_id"]) + t["total"]
        db.execute("UPDATE wallets SET balance=? WHERE user_id=?", (bal, t["buyer_id"]))
        db.execute("INSERT INTO wallet_txns(user_id,type,amount,balance_after,ref,note) VALUES(?,?,?,?,?,?)",
                   (t["buyer_id"], "refund", t["total"], bal, t["receipt_no"], f"Refund for cancelled {t['crop']} order"))
        db.execute("UPDATE transactions SET status='cancelled', updated_at=CURRENT_TIMESTAMP WHERE id=?", (tid,))
        db.execute("UPDATE listings SET status='cancelled', closed_at=CURRENT_TIMESTAMP WHERE id=?", (t["listing_id"],))
        earned = row(db, "SELECT points FROM reward_ledger WHERE user_id=? AND ref=?", (t["farmer_id"], f"sale:{tid}"))
        if earned:
            award(db, t["farmer_id"], -earned["points"], f"Sale {t['receipt_no']} cancelled", once_key=f"sale-cancel:{tid}")
        for uid in (t["farmer_id"], t["buyer_id"]):
            notify(db, uid, "sale", f"Order {t['receipt_no']} cancelled. Rs {t['total']:.0f} refunded to the buyer wallet.", f"tx:{tid}")
    flush()
    return jsonify({"ok": True, "refunded": t["total"]})


# ------------------------------------------------------------------ wallet (prepaid purse / farmer earnings + sandbox gateway)
@app.get("/api/wallet")
@auth("buyer", "farmer")
def wallet():
    db, uid = get_db(), g.user["id"]
    return jsonify({**wallet_summary(db, uid), "transactions": rows(db, "SELECT * FROM wallet_txns WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,))})


def _sign(order_id, payment_id):
    return hmac.new(config.PAYMENT_SANDBOX_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


@app.post("/api/wallet/topup/init")
@auth("buyer", "farmer")
def topup_init():
    amount = num(body().get("amount"), "Amount", 100, 500000)
    oid = "order_" + secrets.token_hex(8)
    get_db().execute("INSERT INTO payment_orders(id,user_id,amount) VALUES(?,?,?)", (oid, g.user["id"], amount))
    return jsonify({"order_id": oid, "amount": amount, "currency": "INR", "gateway": "sandbox"})


@app.post("/api/sandbox-gateway/pay")
@auth("buyer", "farmer")
def sandbox_pay():
    """Stands in for the payment gateway's hosted checkout (Razorpay/Stripe test mode).
    Test values: card 4000000000000002 or UPI fail@test are declined; anything else succeeds."""
    b, db = body(), get_db()
    o = row(db, "SELECT * FROM payment_orders WHERE id=? AND user_id=?", (b.get("order_id"), g.user["id"]))
    if not o or o["status"] != "created":
        raise ApiError("Payment order not found or already used", 404)
    method = b.get("method") if b.get("method") in ("upi", "card", "netbanking") else "upi"
    declined = str(b.get("card_number", "")).replace(" ", "") == "4000000000000002" or str(b.get("upi_id", "")).lower() == "fail@test"
    if declined:
        db.execute("UPDATE payment_orders SET status='failed', method=? WHERE id=?", (method, o["id"]))
        return jsonify({"success": False, "error": "Payment declined by the (sandbox) bank"}), 402
    pid = "pay_" + secrets.token_hex(8)
    db.execute("UPDATE payment_orders SET method=?, payment_id=? WHERE id=?", (method, pid, o["id"]))
    return jsonify({"success": True, "order_id": o["id"], "payment_id": pid, "signature": _sign(o["id"], pid)})


@app.post("/api/wallet/topup/confirm")
@auth("buyer", "farmer")
def topup_confirm():
    b, db, uid = body(), get_db(), g.user["id"]
    with tx(db):
        o = row(db, "SELECT * FROM payment_orders WHERE id=? AND user_id=?", (b.get("order_id"), uid))
        if not o:
            raise ApiError("Payment order not found", 404)
        if o["status"] == "paid":
            raise ApiError("This payment was already credited", 409)
        if not o["payment_id"] or o["payment_id"] != b.get("payment_id") or not hmac.compare_digest(_sign(o["id"], o["payment_id"]), str(b.get("signature", ""))):
            raise ApiError("Payment verification failed", 400)
        bal = wallet_balance(db, uid) + o["amount"]
        db.execute("UPDATE payment_orders SET status='paid' WHERE id=?", (o["id"],))
        db.execute("UPDATE wallets SET balance=? WHERE user_id=?", (bal, uid))
        db.execute("INSERT INTO wallet_txns(user_id,type,amount,balance_after,ref,note) VALUES(?,?,?,?,?,?)",
                   (uid, "topup", o["amount"], bal, o["payment_id"], f"Added via {o['method']} (sandbox)"))
        notify(db, uid, "wallet", f"Purse funded with Rs {o['amount']:.0f}. New balance: Rs {bal:.0f}.")
    flush()
    return jsonify({"ok": True, "wallet": wallet_summary(db, uid), "receipt": {"amount": o["amount"], "payment_id": o["payment_id"], "order_id": o["id"], "method": o["method"]}})


@app.post("/api/wallet/withdraw")
@auth("buyer", "farmer")
def wallet_withdraw():
    b, db, uid = body(), get_db(), g.user["id"]
    amount = num(b.get("amount"), "Withdrawal amount", 100, 500000)
    dest = text(b.get("account") or b.get("upi_id"), "UPI ID or Bank Account", 60)
    with tx(db):
        s = wallet_summary(db, uid)
        if s["available"] < amount:
            raise ApiError(f"Insufficient available balance. You have Rs {s['available']:.2f} available to withdraw.")
        bal = s["balance"] - amount
        ref = "payout_" + secrets.token_hex(6)
        db.execute("UPDATE wallets SET balance=? WHERE user_id=?", (bal, uid))
        db.execute("INSERT INTO wallet_txns(user_id,type,amount,balance_after,ref,note) VALUES(?,?,?,?,?,?)",
                   (uid, "withdraw", -amount, bal, ref, f"Payout transfer to {dest}"))
        notify(db, uid, "wallet", f"Payout of Rs {amount:.2f} transferred to {dest}. Ref: {ref}.")
    flush()
    return jsonify({"ok": True, "ref": ref, "wallet": wallet_summary(db, uid)})


# ------------------------------------------------------------------ rewards + shop
@app.get("/api/rewards")
@auth("farmer")
def rewards():
    db, uid = get_db(), g.user["id"]
    pts = points_balance(db, uid)
    return jsonify({"points": pts, "value_rs": pts * config.POINT_VALUE_RS, "rules": config.POINTS, "point_value_rs": config.POINT_VALUE_RS,
                    "max_points_discount_pct": config.MAX_POINTS_DISCOUNT_PCT,
                    "ledger": rows(db, "SELECT points, reason, created_at FROM reward_ledger WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,)),
                    "note": "Reward points are platform loyalty credits - not cash or a loan."})


def _product(p):
    p = dict(p)
    p["specs"] = json.loads(p.get("specs") or "{}")
    p["sponsor_price"] = round(p["mrp"] * (1 - p["sponsor_discount_pct"] / 100), 2)
    p["member_price"] = round(p["sponsor_price"] * (1 - config.REGISTERED_FARMER_DISCOUNT_PCT / 100), 2)
    p["online"] = soil.shop_links(p["name"])
    return p


@app.get("/api/products")
@auth()
def products():
    db, a = get_db(), request.args
    sql, args = "SELECT * FROM products WHERE 1=1", []
    for col, key in (("category", "category"),):
        if a.get(key):
            sql += f" AND {col}=?"
            args.append(a[key])
    if a.get("crop"):
        sql += " AND crops LIKE ?"
        args.append(f"%{a['crop']}%")
    if a.get("q"):
        sql += " AND (name LIKE ? OR description LIKE ?)"
        args += [f"%{a['q'][:40]}%"] * 2
    return jsonify([_product(p) for p in rows(db, sql + " ORDER BY sponsor_discount_pct DESC", args)])


@app.get("/api/products/compare")
@auth()
def compare_products():
    ids = [int(x) for x in re.findall(r"\d+", request.args.get("ids", ""))][:3]
    if len(ids) < 2:
        raise ApiError("Pick 2 or 3 products to compare")
    ps = [_product(p) for p in rows(get_db(), f"SELECT * FROM products WHERE id IN ({','.join('?' * len(ids))})", ids)]
    return jsonify({"products": ps, "best_value": min(ps, key=lambda p: p["member_price"])["id"] if ps else None,
                    "spec_keys": sorted({k for p in ps for k in p["specs"]})})


@app.get("/api/products/recommend")
@auth("farmer")
def recommend_products():
    db = get_db()
    mine = {c.strip() for c in (g.user["crops"] or "").split(",") if c.strip()}
    ps = [_product(p) for p in rows(db, "SELECT * FROM products ORDER BY sponsor_discount_pct DESC")]
    scored = [(len(mine & set(p["crops"].split(","))), p) for p in ps]
    return jsonify([dict(p, reason="Suits your crops: " + ", ".join(sorted(mine & set(p["crops"].split(","))))) for s, p in sorted(scored, key=lambda x: -x[0]) if s > 0][:6])


@app.post("/api/orders")
@auth("farmer")
def create_order():
    b, db, u = body(), get_db(), g.user
    qty = int(num(b.get("qty", 1), "Quantity", 1, 100))
    want_pts = int(num(b.get("points_to_use", 0), "Points", 0, 10_000_000, False) or 0)
    with tx(db):
        p = row(db, "SELECT * FROM products WHERE id=?", (b.get("product_id"),))
        if not p:
            raise ApiError("Product not found", 404)
        if p["stock"] < qty:
            raise ApiError("Not enough stock")
        p = _product(p)
        subtotal = round(p["member_price"] * qty, 2)
        avail = points_balance(db, u["id"])
        cap = int(subtotal * config.MAX_POINTS_DISCOUNT_PCT / 100 / config.POINT_VALUE_RS)
        pts = max(0, min(want_pts, avail, cap))
        pdisc = pts * config.POINT_VALUE_RS
        total = round(subtotal - pdisc, 2)
        oid = db.execute("INSERT INTO orders(farmer_id,product_id,qty,mrp,discount_rs,points_used,points_discount,total) VALUES(?,?,?,?,?,?,?,?)",
                         (u["id"], p["id"], qty, p["mrp"] * qty, round(p["mrp"] * qty - subtotal, 2), pts, pdisc, total)).lastrowid
        db.execute("INSERT INTO order_events(order_id,status) VALUES(?,'placed')", (oid,))
        db.execute("UPDATE products SET stock=stock-? WHERE id=?", (qty, p["id"]))
        if pts:
            award(db, u["id"], -pts, f"Redeemed on order #{oid} ({p['name']})", once_key=f"redeem:{oid}")
        notify(db, u["id"], "order", f"Order #{oid} placed: {qty} x {p['name']}, pay Rs {total:.0f} on delivery.", f"order:{oid}")
    flush()
    return jsonify({"order_id": oid, "total": total, "points_used": pts, "points_discount": pdisc, "points_balance": points_balance(db, u["id"])}), 201


@app.get("/api/orders")
@auth("farmer")
def my_orders():
    db = get_db()
    out = rows(db, "SELECT o.*, p.name product_name, p.icon, p.sponsor FROM orders o JOIN products p ON p.id=o.product_id WHERE o.farmer_id=? ORDER BY o.id DESC LIMIT 50", (g.user["id"],))
    for o in out:
        o["timeline"] = rows(db, "SELECT status, created_at FROM order_events WHERE order_id=? ORDER BY id", (o["id"],))
    return jsonify(out)


# ------------------------------------------------------------------ market intelligence
def _crop_arg():
    c = request.args.get("crop", "Rice")
    if c not in market.CROPS:
        raise ApiError("No market data for this crop", 404)
    return c


def _market_arg():
    m = request.args.get("market", "Shivamogga")
    if m not in market.MARKETS:
        raise ApiError("Unknown market", 404)
    return m


@app.get("/api/market/prices")
@auth()
def market_prices():
    return jsonify({"crop": _crop_arg(), "prices": market.latest_prices(_crop_arg()), "unit": "Rs per quintal",
                    "data_note": "Sample dataset is synthetic. Load real Agmarknet data with backend/import_prices.py."})


@app.get("/api/market/history")
@auth()
def market_history():
    return jsonify(market.history(_crop_arg(), _market_arg(), int(num(request.args.get("days", 60), "days", 7, 365))))


@app.get("/api/market/forecast")
@auth()
def market_forecast():
    return jsonify(market.forecast(_crop_arg(), _market_arg()))


@app.get("/api/market/recommend")
@auth()
def market_recommend():
    d = request.args.get("district") or g.user.get("district") or "Shivamogga"
    return jsonify(market.recommend_markets(_crop_arg(), d, num(request.args.get("quantity", 10), "quantity", 0.1, 100000)))


@app.get("/api/market/overview")
@auth()
def market_overview():
    """All crops at a glance: best market, price, 7-day change, demand, forecast direction."""
    out = []
    for c in market.CROPS:
        p = market.latest_prices(c)
        if not p:
            continue
        top = p[0]
        f = market.forecast(c, top["market"])
        out.append({"crop": c, "best_market": top["market"], "price": top["modal"], "change_7d_pct": top["change_7d_pct"], "demand": top["demand"],
                    "forecast_direction": f.get("direction"), "forecast_change_pct": f.get("change_pct")})
    return jsonify(out)


# ------------------------------------------------------------------ soil sensor, crop advisor, nearby stores
import secrets  # noqa: E402
import soil  # noqa: E402


def _device_key(uid):
    d = get_db()
    r = row(d, "SELECT device_key FROM sensor_devices WHERE user_id=?", (uid,))
    if r:
        return r["device_key"]
    k = "dev_" + secrets.token_urlsafe(18)
    d.execute("INSERT INTO sensor_devices(user_id, device_key) VALUES(?,?)", (uid, k))
    return k


def _save_reading(uid, ph, moisture, temp, source):
    d = get_db()
    d.execute("INSERT INTO sensor_readings(user_id,ph,moisture,temperature,source) VALUES(?,?,?,?,?)", (uid, ph, moisture, temp, source))
    d.execute("DELETE FROM sensor_readings WHERE user_id=? AND id NOT IN (SELECT id FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 500)", (uid, uid))


@app.post("/api/sensor/ingest")
def sensor_ingest():
    """Called by the ESP32: header X-Device-Key, JSON {ph, moisture?, temperature?}. No login token needed."""
    key = request.headers.get("X-Device-Key", "")
    dev = row(get_db(), "SELECT user_id FROM sensor_devices WHERE device_key=?", (key,)) if key else None
    if not dev:
        raise ApiError("Unknown device key", 401)
    b = body()
    ph = num(b.get("ph"), "ph", 0, 14)
    _save_reading(dev["user_id"], ph, num(b.get("moisture"), "moisture", 0, 100, False), num(b.get("temperature"), "temperature", -20, 80, False), "sensor")
    return jsonify({"ok": True})


@app.post("/api/sensor/manual")
@auth("farmer")
def sensor_manual():
    b = body()
    _save_reading(g.user["id"], num(b.get("ph"), "ph", 0, 14), num(b.get("moisture"), "moisture", 0, 100, False), None, "manual")
    return jsonify({"ok": True})


@app.get("/api/sensor/latest")
@auth("farmer")
def sensor_latest():
    d = get_db()
    r = row(d, "SELECT ph, moisture, temperature, source, created_at FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 1", (g.user["id"],))
    hist = rows(d, "SELECT ph, created_at FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 30", (g.user["id"],))[::-1]
    return jsonify({"latest": r, "history": hist, "device_key": _device_key(g.user["id"])})


@app.get("/api/advisor/crops")
@auth("farmer")
def advisor_crops():
    ph = num(request.args.get("ph"), "ph", 0, 14)
    crops = soil.crop_scores(ph)
    am = soil.amendment(ph)
    best = [c for c in crops if c["fit"] >= 60][:6] or crops[:3]
    prices = {}
    for c in best:
        if c["crop"] in market.CROPS:
            p = market.latest_prices(c["crop"])
            if p:
                prices[c["crop"]] = {"price": p[0]["modal"], "market": p[0]["market"]}
    for c in crops:
        c["market"] = prices.get(c["crop"])
    names = list(am["products"])
    for c in best[:3]:
        names += c["basal"]
    return jsonify({"ph": ph, "crops": crops, "best": best, "amendment": am, "amendment_products": soil.fert_cards(am["products"]),
                    "basal_products": soil.fert_cards([n for c in best[:3] for n in c["basal"]])})


@app.get("/api/stores/nearby")
@auth("farmer")
def stores_nearby():
    lat, lng = num(request.args.get("lat"), "lat", -90, 90), num(request.args.get("lng"), "lng", -180, 180)
    return jsonify({"place": soil.nearest_place(lat, lng), "stores": soil.demo_stores(lat, lng, num(request.args.get("radius_km"), "radius_km", 1, 300, False) or 60)})


@app.post("/api/advisor/leaf")
@auth("farmer")
def advisor_leaf():
    b = body()
    img = (b.get("image") or "").split(",")[-1]
    if len(img) > 3_000_000:
        raise ApiError("Image too large")
    ph = num(b.get("ph"), "ph", 0, 14, False)
    px = b.get("pixels") or None
    if px and len(px) > 300_000:
        raise ApiError("Image data too large")
    return jsonify(soil.diagnose(b.get("ratios") or {}, img or None, str(b.get("crop") or "")[:40], ph, px))


@app.get("/api/shop/search")
@auth()
def shop_search():
    """Search any product online. items = live listings with buy links (needs SERPAPI_KEY or SERPER_KEY); links = shop search pages (always)."""
    q = text(request.args.get("q"), "q", 80)
    if len(q) < 2:
        raise ApiError("Type at least 2 characters")
    return jsonify({"configured": soil.shop_search_on(), "q": q, "items": soil.search_products(q), "links": soil.shop_links(q)})


@app.get("/api/prices/online")
@auth("farmer")
def prices_online():
    """Live online prices for a fertiliser (Amazon, Flipkart, ... via SerpAPI). configured=false when no key is set."""
    q = text(request.args.get("product"), "product", 60)
    if q not in soil.FERT:
        raise ApiError("Unknown product")
    return jsonify({"configured": soil.shop_search_on(), "items": soil.online_prices(q)})


# ------------------------------------------------------------------ agent, i18n, notifications, stream
@app.post("/api/agent/chat")
@auth()
def agent_chat():
    b = body()
    msg = text(b.get("message"), "Message", 1500)
    lang = b.get("language") or g.user.get("language") or "en"
    return jsonify(agent.chat(g.user, msg, lang, b.get("history"), get_db(), b.get("context")))


@app.post("/api/i18n/translate")
@auth()
def i18n_translate():
    b = body()
    strings = {k: v for k, v in (b.get("strings") or {}).items() if isinstance(k, str) and isinstance(v, str)}
    return jsonify({"lang": b.get("lang"), "strings": agent.translate_strings(b.get("lang"), dict(list(strings.items())[:120]), get_db()),
                    "ai_mode": "gemini" if config.GEMINI_API_KEY else ("claude" if config.ANTHROPIC_API_KEY else "offline")})


@app.get("/api/notifications")
@auth()
def notifications():
    db, uid = get_db(), g.user["id"]
    return jsonify({"items": rows(db, "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 40", (uid,)),
                    "unread": row(db, "SELECT COUNT(*) n FROM notifications WHERE user_id=? AND is_read=0", (uid,))["n"]})


@app.post("/api/notifications/read")
@auth()
def notifications_read():
    get_db().execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (g.user["id"],))
    return jsonify({"ok": True})


@app.get("/api/stream")
@auth()
def stream():
    uid = g.user["id"]
    q = hub.subscribe(uid)

    def gen():
        try:
            yield "event: hello\ndata: {}\n\n"
            while True:
                try:
                    ev, data = q.get(timeout=15)
                    yield f"event: {ev}\ndata: {data}\n\n"
                except Exception:
                    yield ": ping\n\n"
        finally:
            hub.unsubscribe(uid, q)

    return Response(gen(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ admin
@app.get("/api/admin/stats")
@auth("admin")
def admin_stats():
    db = get_db()
    one = lambda s: row(db, s)["n"]
    return jsonify({
        "farmers": one("SELECT COUNT(*) n FROM users WHERE role='farmer'"), "buyers": one("SELECT COUNT(*) n FROM users WHERE role='buyer'"),
        "open_listings": one("SELECT COUNT(*) n FROM listings WHERE status='open'"), "sold_listings": one("SELECT COUNT(*) n FROM listings WHERE status='sold'"),
        "active_bids": one("SELECT COUNT(*) n FROM bids WHERE status='active'"), "transactions": one("SELECT COUNT(*) n FROM transactions WHERE status<>'cancelled'"),
        "gmv": row(db, "SELECT COALESCE(SUM(total),0) n FROM transactions WHERE status<>'cancelled'")["n"],
        "wallet_float": row(db, "SELECT COALESCE(SUM(balance),0) n FROM wallets")["n"],
        "orders": one("SELECT COUNT(*) n FROM orders"), "points_outstanding": row(db, "SELECT COALESCE(SUM(points),0) n FROM reward_ledger")["n"],
        "pending_buyers": one("SELECT COUNT(*) n FROM users WHERE role='buyer' AND verified=0"),
        "bids_by_crop": rows(db, "SELECT crop, COUNT(*) n, ROUND(AVG(price),0) avg_price FROM bid_events GROUP BY crop ORDER BY n DESC")})


@app.get("/api/admin/users")
@auth("admin")
def admin_users():
    return jsonify([public(u) for u in rows(get_db(), "SELECT * FROM users WHERE role<>'admin' ORDER BY id DESC LIMIT 200")])


@app.post("/api/admin/users/<int:uid>/<action>")
@auth("admin")
def admin_user_action(uid, action):
    cols = {"verify": ("verified", 1), "unverify": ("verified", 0), "suspend": ("active", 0), "activate": ("active", 1)}
    if action not in cols:
        raise ApiError("Unknown action", 404)
    db = get_db()
    if not row(db, "SELECT 1 x FROM users WHERE id=? AND role<>'admin'", (uid,)):
        raise ApiError("User not found", 404)
    db.execute(f"UPDATE users SET {cols[action][0]}=? WHERE id=?", (cols[action][1], uid))
    return jsonify({"ok": True})


@app.get("/api/admin/listings")
@auth("admin")
def admin_listings():
    db = get_db()
    return jsonify([listing_row(db, l) for l in rows(db, "SELECT * FROM listings ORDER BY id DESC LIMIT 200")])


@app.get("/api/admin/bids")
@auth("admin")
def admin_bids():
    return jsonify(rows(get_db(), "SELECT b.*, l.crop, u.name buyer_name, u.org_name FROM bids b JOIN listings l ON l.id=b.listing_id JOIN users u ON u.id=b.buyer_id ORDER BY b.id DESC LIMIT 200"))


@app.get("/api/admin/transactions")
@auth("admin")
def admin_transactions():
    return jsonify(_tx_rows(get_db(), "1=1", ()))


@app.get("/api/admin/orders")
@auth("admin")
def admin_orders():
    return jsonify(rows(get_db(), "SELECT o.*, p.name product_name, u.name farmer_name FROM orders o JOIN products p ON p.id=o.product_id JOIN users u ON u.id=o.farmer_id ORDER BY o.id DESC LIMIT 200"))


@app.post("/api/admin/orders/<int:oid>/status")
@auth("admin")
def admin_order_status(oid):
    new, db = body().get("status"), get_db()
    flow = ["placed", "packed", "shipped", "delivered"]
    with tx(db):
        o = row(db, "SELECT * FROM orders WHERE id=?", (oid,))
        if not o or new not in flow or flow.index(new) != flow.index(o["status"]) + 1:
            raise ApiError("Orders move placed > packed > shipped > delivered, one step at a time")
        db.execute("UPDATE orders SET status=? WHERE id=?", (new, oid))
        db.execute("INSERT INTO order_events(order_id,status) VALUES(?,?)", (oid, new))
        notify(db, o["farmer_id"], "order", f"Order #{oid} is now {new}.", f"order:{oid}")
    flush()
    return jsonify({"ok": True})


init_db()
if __name__ == "__main__":
    from seed import seed
    seed()
    port = int(os.environ.get("PORT", 5000))
    print(f"AgriConnect AI running at http://localhost:{port}  (AI mode: {'Claude' if config.ANTHROPIC_API_KEY else 'offline'})")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, threaded=True, debug=os.environ.get("FLASK_DEBUG") == "1")
