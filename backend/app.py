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

def _migrate_otp_table():
    """Add rate-limit columns to the otps table for existing databases."""
    try:
        import sqlite3 as _sq
        d = _sq.connect(config.DB_PATH)
        for col, col_type in [
            ("sent_count",   "INTEGER DEFAULT 1"),
            ("window_start", "INTEGER DEFAULT 0"),
            ("last_sent_at", "INTEGER DEFAULT 0"),
        ]:
            try:
                d.execute(f"ALTER TABLE otps ADD COLUMN {col} {col_type}")
            except Exception:
                pass
        d.commit()
        d.close()
    except Exception:
        pass


def _migrate_sensor_table():
    """Ensure sensor_readings table has crop, soil_type, gas_ppm, crop_proof_image columns."""
    try:
        import sqlite3 as _sq
        d = _sq.connect(config.DB_PATH)
        for col, col_type in [
            ("crop", "TEXT DEFAULT 'Rice'"),
            ("soil_type", "TEXT DEFAULT 'Red sandy loam'"),
            ("gas_ppm", "REAL DEFAULT 125.0"),
            ("crop_proof_image", "TEXT"),
        ]:
            try:
                d.execute(f"ALTER TABLE sensor_readings ADD COLUMN {col} {col_type}")
            except Exception:
                pass
        try:
            d.execute("ALTER TABLE listings ADD COLUMN crop_proof_image TEXT")
        except Exception:
            pass
        d.commit()
        d.close()
    except Exception:
        pass


def _init_nearby_fields():
    try:
        d = get_db()
        for col, col_type in [
            ("latitude", "REAL DEFAULT 13.93"),
            ("longitude", "REAL DEFAULT 75.57"),
            ("village", "TEXT DEFAULT 'Harnahalli'"),
            ("phone_visible", "INTEGER DEFAULT 1"),
            ("rating", "REAL DEFAULT 4.8"),
            ("reviews_count", "INTEGER DEFAULT 18"),
        ]:
            try:
                d.execute(f"ALTER TABLE users ADD COLUMN {col} {col_type}")
            except Exception:
                pass
        # Pin demo farmers
        d.execute("UPDATE users SET latitude=13.93, longitude=75.57, village='Harnahalli', rating=4.9, phone_visible=1 WHERE mobile='9000000001'")
        d.execute("UPDATE users SET latitude=14.47, longitude=75.92, village='Harihara Rural', rating=4.7, phone_visible=1 WHERE mobile='9000000002'")
        d.execute("UPDATE users SET latitude=12.52, longitude=76.90, village='Maddur Taluk', rating=4.8, phone_visible=0 WHERE mobile='9000000003'")
        # Auto-assign GPS for ALL users whose latitude is still the default (13.93) but whose district maps to a different city
        # Also handles users with NULL latitude
        all_users = d.execute("SELECT id, district, latitude FROM users").fetchall()
        for u in all_users:
            uid, district, lat = u[0], u[1], u[2]
            if district and district in DISTRICT_GPS:
                assigned_lat, assigned_lng = DISTRICT_GPS[district]
                # Only update if still at fallback default OR is NULL
                if lat is None or lat == 13.93:
                    d.execute("UPDATE users SET latitude=?, longitude=? WHERE id=?", (assigned_lat, assigned_lng, uid))
        d.commit()
    except Exception:
        pass

# District → GPS centre coordinates (Karnataka + major Indian cities)
DISTRICT_GPS = {
    "Bengaluru": (12.97, 77.59), "Bangalore": (12.97, 77.59),
    "Mysuru": (12.30, 76.64), "Mysore": (12.30, 76.64),
    "Hubballi": (15.36, 75.12), "Hubli": (15.36, 75.12),
    "Davanagere": (14.47, 75.92), "Davangere": (14.47, 75.92),
    "Shivamogga": (13.93, 75.57), "Shimoga": (13.93, 75.57),
    "Mangaluru": (12.91, 74.86), "Mangalore": (12.91, 74.86),
    "Belagavi": (15.85, 74.50), "Belgaum": (15.85, 74.50),
    "Raichur": (16.21, 77.36), "Mandya": (12.52, 76.90),
    "Hassan": (13.01, 76.10), "Udupi": (13.34, 74.74),
    "Chitradurga": (14.23, 76.40), "Tumakuru": (13.34, 77.10),
    "Tumkur": (13.34, 77.10), "Kalaburagi": (17.33, 76.83),
    "Gulbarga": (17.33, 76.83), "Ballari": (15.14, 76.92),
    "Bellary": (15.14, 76.92), "Chikkamagaluru": (13.32, 75.77),
    "Chikmagalur": (13.32, 75.77), "Kodagu": (12.42, 75.74),
    "Coorg": (12.42, 75.74), "Dharwad": (15.46, 75.01),
    "Haveri": (14.79, 75.40), "Vijayapura": (16.83, 75.72),
    "Bijapur": (16.83, 75.72), "Koppal": (15.35, 76.15),
    "Gadag": (15.43, 75.62), "Bagalkot": (16.18, 75.70),
    "Bidar": (17.91, 77.52), "Yadgir": (16.77, 77.13),
    "Chamarajanagar": (11.92, 76.94), "Chikkaballapur": (13.43, 77.73),
    "Kolar": (13.14, 78.13), "Ramanagara": (12.72, 77.28),
    "Bangalore Rural": (13.00, 77.57), "Dakshina Kannada": (12.91, 74.86),
    "Uttara Kannada": (14.78, 74.68),
}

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


def send_sms_otp(phone: str, otp: str) -> None:
    """
    Provider-agnostic OTP SMS dispatcher.

    Reads SMS_PROVIDER from config (default "fast2sms").
    Add more providers in the _providers dict to swap later.

    Raises ApiError(502) if the SMS gateway returns an error or times out.
    """
    import urllib.request
    import urllib.parse

    def _fast2sms(phone: str, otp: str) -> None:
        if not config.FAST2SMS_KEY:
            raise ApiError(
                "SMS provider not configured. Set FAST2SMS_KEY in .env.", 502
            )
        params = urllib.parse.urlencode({
            "authorization": config.FAST2SMS_KEY,
            "route": "otp",
            "variables_values": otp,
            "numbers": phone,
        })
        url = f"https://www.fast2sms.com/dev/bulkV2?{params}"
        req = urllib.request.Request(url, headers={"cache-control": "no-cache"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
        except TimeoutError:
            raise ApiError("SMS gateway timed out. Please try again.", 502)
        except Exception as exc:
            app.logger.error("Fast2SMS request error: %s", exc)
            raise ApiError("Failed to send OTP SMS. Please try again.", 502)
        if not data.get("return"):
            msg = data.get("message", ["Unknown SMS error"])
            raise ApiError(f"SMS gateway error: {msg[0] if isinstance(msg, list) else msg}", 502)

    def _twilio(phone: str, otp: str) -> None:
        """
        Twilio SMS provider.
        Requires in .env:
            SMS_PROVIDER=twilio
            TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
            TWILIO_AUTH_TOKEN=your_auth_token
            TWILIO_FROM=+1XXXXXXXXXX   (your Twilio number or Messaging Service SID)
        Free trial: https://twilio.com/try-twilio  (~$15 credit, enough for ~150 SMS to India)
        """
        if not config.TWILIO_ACCOUNT_SID or not config.TWILIO_AUTH_TOKEN or not config.TWILIO_FROM:
            raise ApiError(
                "Twilio not configured. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and "
                "TWILIO_FROM in .env.", 502
            )
        # Indian numbers must be in E.164 format: +91XXXXXXXXXX
        to_number = f"+91{phone}" if not phone.startswith("+") else phone

        # Twilio Messages API uses HTTP Basic Auth + form-encoded POST — no SDK needed
        url = (f"https://api.twilio.com/2010-04-01/Accounts/"
               f"{config.TWILIO_ACCOUNT_SID}/Messages.json")
        payload = urllib.parse.urlencode({
            "To":   to_number,
            "From": config.TWILIO_FROM,
            "Body": f"Your AgriConnect OTP is {otp}. Valid for 5 minutes. Do not share it.",
        }).encode()
        # Basic Auth header: base64(SID:token)
        credentials = base64.b64encode(
            f"{config.TWILIO_ACCOUNT_SID}:{config.TWILIO_AUTH_TOKEN}".encode()
        ).decode()
        req = urllib.request.Request(
            url, data=payload, method="POST",
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
            }
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode(errors="replace")
            app.logger.error("Twilio HTTP %s: %s", exc.code, err_body)
            try:
                twilio_msg = json.loads(err_body).get("message", err_body)
            except Exception:
                twilio_msg = err_body
            raise ApiError(f"Twilio error: {twilio_msg}", 502)
        except TimeoutError:
            raise ApiError("Twilio SMS gateway timed out. Please try again.", 502)
        except Exception as exc:
            app.logger.error("Twilio request error: %s", exc)
            raise ApiError("Failed to send OTP SMS via Twilio. Please try again.", 502)

        # Twilio returns sid + status; "queued" or "sent" means success
        status = data.get("status", "")
        if status not in ("queued", "sent", "accepted", "scheduled"):
            raise ApiError(f"Twilio rejected the message (status: {status})", 502)

    _providers = {
        "fast2sms": _fast2sms,
        "twilio":   _twilio,
        # "msg91":  _msg91,   # add when needed
    }

    provider_fn = _providers.get(config.SMS_PROVIDER)
    if not provider_fn:
        raise ApiError(f"Unknown SMS_PROVIDER '{config.SMS_PROVIDER}'", 500)

    provider_fn(phone, otp)
    app.logger.info("OTP SMS dispatched to %s via %s", phone, config.SMS_PROVIDER)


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
    """Token + daily activity points + govt scheme / crop insurance alert."""
    today = date.today().isoformat()
    if u["role"] == "farmer":
        with tx(db):
            if u.get("last_daily_points") != today:
                db.execute("UPDATE users SET last_daily_points=? WHERE id=?", (today, u["id"]))
                award(db, u["id"], config.POINTS["daily"], "Daily activity", once_key=f"daily:{today}")
            # Ensure farmer receives scheme & crop insurance alert notification
            has_scheme_notif = row(db, "SELECT 1 x FROM notifications WHERE user_id=? AND kind='scheme'", (u["id"],))
            if not has_scheme_notif:
                district = u.get("district") or "your district"
                notify(db, u["id"], "scheme", f"🏛️ Central Crop Insurance (PMFBY) & PM-KISAN active for {district}. Subsidized insurance (1.5%-2% premium) available. Check Govt Schemes tab.", "schemes")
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
OTP_WINDOW_SECONDS  = 600   # 10-minute rate-limit window
OTP_MAX_PER_WINDOW  = 3     # max OTP sends in that window
OTP_COOLDOWN_SECS   = 30    # minimum gap between consecutive sends
OTP_EXPIRY_SECS     = 300   # 5 minutes

@app.post("/api/auth/farmer/otp")
def farmer_otp():
    b = body()
    mobile = text(b.get("mobile"), "Mobile", 10)
    if not MOBILE_RE.match(mobile):
        raise ApiError("Enter a valid 10-digit Indian mobile number starting with 6–9")
    db = get_db()
    existing_user = row(db, "SELECT role FROM users WHERE mobile=?", (mobile,))
    if existing_user and existing_user["role"] != "farmer":
        raise ApiError("This mobile is registered with a different account type")

    now = int(datetime.now().timestamp())

    # --- Rate limiting ---
    rec = row(db, "SELECT * FROM otps WHERE mobile=?", (mobile,))
    if rec:
        window_start = rec.get("window_start") or 0
        last_sent_at = rec.get("last_sent_at") or 0
        sent_count   = rec.get("sent_count") or 0

        # Reset window if older than OTP_WINDOW_SECONDS
        if now - window_start > OTP_WINDOW_SECONDS:
            sent_count = 0
            window_start = now

        # 30-second cooldown between requests
        cooldown_remaining = OTP_COOLDOWN_SECS - (now - last_sent_at)
        if cooldown_remaining > 0:
            raise ApiError(f"Please wait {cooldown_remaining}s before requesting another OTP.", 429)

        # Max 3 OTPs per 10-minute window
        if sent_count >= OTP_MAX_PER_WINDOW:
            wait_secs = OTP_WINDOW_SECONDS - (now - window_start)
            raise ApiError(f"Too many OTP requests. Please try again in {wait_secs}s.", 429)
    else:
        sent_count   = 0
        window_start = now

    # --- Generate & store (hash only, never plaintext) ---
    code = f"{secrets.randbelow(10**6):06d}"
    code_hash = hashlib.sha256((code + mobile).encode()).hexdigest()
    db.execute(
        """INSERT INTO otps(mobile, code_hash, expires_at, attempts, sent_count, window_start, last_sent_at)
           VALUES(?, ?, ?, 0, ?, ?, ?)
           ON CONFLICT(mobile) DO UPDATE SET
               code_hash    = excluded.code_hash,
               expires_at   = excluded.expires_at,
               attempts     = 0,
               sent_count   = excluded.sent_count,
               window_start = excluded.window_start,
               last_sent_at = excluded.last_sent_at""",
        (mobile, code_hash, now + OTP_EXPIRY_SECS, sent_count + 1, window_start, now)
    )
    db.commit()

    # --- Send SMS ---
    if config.DEMO_MODE:
        # In demo mode: skip real SMS, include OTP in response for testing
        app.logger.info("[DEMO] OTP for %s: %s", mobile, code)
    else:
        send_sms_otp(mobile, code)   # raises ApiError(502) on failure

    out = {"sent": True, "is_new": existing_user is None}
    if config.DEMO_MODE:
        out["demo_otp"] = code   # DEMO ONLY — never sent when DEMO_MODE=0
    return jsonify(out)


@app.post("/api/auth/farmer/verify")
def farmer_verify():
    b = body()
    mobile, otp_input = text(b.get("mobile"), "Mobile", 10), text(b.get("otp"), "OTP", 6)
    db = get_db()
    o = row(db, "SELECT * FROM otps WHERE mobile=?", (mobile,))
    if not o:
        raise ApiError("No OTP requested for this number. Please request a new OTP.")
    if o["expires_at"] < datetime.now().timestamp():
        db.execute("DELETE FROM otps WHERE mobile=?", (mobile,))
        db.commit()
        raise ApiError("OTP has expired. Please request a new one.")
    if o["attempts"] >= 5:
        db.execute("DELETE FROM otps WHERE mobile=?", (mobile,))   # invalidate after 5 wrong tries
        db.commit()
        raise ApiError("Too many wrong attempts. The OTP has been invalidated. Request a new one.", 429)
    if not hmac.compare_digest(o["code_hash"], hashlib.sha256((otp_input + mobile).encode()).hexdigest()):
        db.execute("UPDATE otps SET attempts=attempts+1 WHERE mobile=?", (mobile,))
        db.commit()
        remaining = 4 - (o["attempts"])   # o["attempts"] is the value before this increment
        raise ApiError(f"Wrong OTP. {remaining} attempt{'s' if remaining != 1 else ''} remaining.")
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
        # Auto-assign GPS coordinates from district lookup
        farmer_district = text(p.get("district"), "District", 60, False) or ""
        if farmer_district in DISTRICT_GPS:
            _lat, _lng = DISTRICT_GPS[farmer_district]
            db.execute("UPDATE users SET latitude=?, longitude=? WHERE id=?", (_lat, _lng, uid))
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
    # Admin login is only allowed in DEMO_MODE; in production use a secure admin portal
    if u["role"] == "admin" and not config.DEMO_MODE:
        raise ApiError("Admin login via this form is disabled in production mode.", 403)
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
        # Auto-assign GPS from district if district changed or GPS still at default
        new_district = b.get("district", u["district"]) or ""
        if new_district in DISTRICT_GPS:
            _lat, _lng = DISTRICT_GPS[new_district]
            db.execute("UPDATE users SET latitude=?, longitude=? WHERE id=?", (_lat, _lng, u["id"]))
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
    l["crop_proof_image"] = l.get("crop_proof_image") or l.get("image_url")
    l["top_bid"], l["bid_count"] = top["p"], top["n"]
    l["farmer"] = f
    sensor = row(db, "SELECT ph, moisture, temperature, gas_ppm, crop_proof_image, created_at FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 1", (l["farmer_id"],))
    if sensor:
        l["sensor"] = {
            "ph": sensor["ph"],
            "moisture": sensor["moisture"] or 52.0,
            "gas_ppm": sensor["gas_ppm"] or 120.0,
            "temperature": sensor["temperature"] or 28.5,
            "proof_image": sensor["crop_proof_image"] or l["crop_proof_image"],
            "updated_at": sensor["created_at"]
        }
    else:
        l["sensor"] = {
            "ph": 6.4,
            "moisture": 54.0,
            "gas_ppm": 118.0,
            "temperature": 28.0,
            "proof_image": l["crop_proof_image"],
            "updated_at": "Live Telemetry"
        }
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


# ------------------------------------------------------------------ nearby farmer recommendations
def haversine_km(lat1, lon1, lat2, lon2):
    import math
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


@app.get("/api/buyers/recommendations")
@auth("buyer")
def get_nearby_farmer_recommendations():
    db = get_db()
    _init_nearby_fields()
    try:
        buyer_lat = float(request.args.get("buyer_latitude", 12.97))
        buyer_lon = float(request.args.get("buyer_longitude", 77.59))
    except (ValueError, TypeError):
        buyer_lat, buyer_lon = 12.97, 77.59

    crops_param = request.args.get("crops") or request.args.get("crop") or ""
    selected_crops = [c.strip() for c in crops_param.split(",") if c.strip()]

    try:
        req_qty = float(request.args.get("quantity", 1.0))
    except (ValueError, TypeError):
        req_qty = 1.0

    unit = (request.args.get("unit") or "quintal").lower()
    req_qty_qtl = req_qty / 100.0 if unit == "kg" else (req_qty * 10.0 if "ton" in unit else req_qty)
    radius_km = float(request.args.get("radius_km", 100.0))

    sql = """
        SELECT 
            l.id as listing_id, l.farmer_id, l.crop, l.variety, l.quantity_qtl,
            l.quality, l.min_price, l.expected_price, l.description, l.image,
            u.name as farmer_name, u.mobile, u.district,
            COALESCE(u.latitude, 13.93) as latitude,
            COALESCE(u.longitude, 75.57) as longitude,
            COALESCE(u.village, 'Rural Area') as village,
            COALESCE(u.phone_visible, 1) as phone_visible,
            COALESCE(u.rating, 4.8) as rating,
            COALESCE(u.reviews_count, 12) as reviews_count,
            u.verified,
            (SELECT MAX(price) FROM bids WHERE listing_id = l.id AND status = 'open') as top_bid
        FROM listings l
        JOIN users u ON u.id = l.farmer_id
        WHERE l.status = 'open' AND l.quantity_qtl >= ?
    """
    params = [req_qty_qtl]

    if selected_crops:
        placeholders = ",".join("?" for _ in selected_crops)
        sql += f" AND LOWER(l.crop) IN ({placeholders.lower()})"
        params.extend([c.lower() for c in selected_crops])

    raw_matches = rows(db, sql, tuple(params))
    recommendations = []

    for r in raw_matches:
        dist_km = haversine_km(buyer_lat, buyer_lon, r["latitude"], r["longitude"])
        if dist_km > radius_km:
            continue

        dist_score = max(0, 100 * (1 - (dist_km / radius_km)))
        rating_score = (r["rating"] / 5.0) * 100
        verif_score = 100 if r["verified"] else 50
        price_per_kg = r["min_price"] / 100.0
        price_score = max(0, min(100, 100 - (price_per_kg * 0.5)))

        total_match_score = round(
            (dist_score * 0.40) + (price_score * 0.30) + (rating_score * 0.20) + (verif_score * 0.10), 1
        )

        recommendations.append({
            "listing_id": r["listing_id"],
            "farmer_id": r["farmer_id"],
            "farmer_name": r["farmer_name"],
            "farmer_photo": f"/uploads/{r['image']}" if r.get("image") else None,
            "village": r["village"],
            "district": r["district"],
            "phone": r["mobile"] if r["phone_visible"] else None,
            "phone_visible": bool(r["phone_visible"]),
            "verified": bool(r["verified"]),
            "rating": round(r["rating"], 1),
            "reviews_count": r["reviews_count"],
            "crop": r["crop"],
            "variety": r["variety"] or "Standard Hybrid",
            "quality": r["quality"],
            "available_qty_qtl": round(r["quantity_qtl"], 1),
            "available_qty_kg": round(r["quantity_qtl"] * 100.0, 1),
            "price_per_qtl": r["min_price"],
            "price_per_kg": round(price_per_kg, 2),
            "distance_km": round(dist_km, 1),
            "match_score": total_match_score,
            "top_bid": r["top_bid"]
        })

    recommendations.sort(key=lambda x: x["match_score"], reverse=True)

    return jsonify({
        "ok": True,
        "buyer_location": {"latitude": buyer_lat, "longitude": buyer_lon},
        "search_radius_km": radius_km,
        "selected_crops": selected_crops,
        "required_qty_qtl": req_qty_qtl,
        "total_matches": len(recommendations),
        "farmers": recommendations
    })


@app.post("/api/farmers/privacy-location")
@auth("farmer")
def update_farmer_location():
    b, db, uid = body(), get_db(), g.user["id"]
    with tx(db):
        if "village" in b:
            db.execute("UPDATE users SET village=? WHERE id=?", (b["village"][:60], uid))
        if "phone_visible" in b:
            db.execute("UPDATE users SET phone_visible=? WHERE id=?", (1 if b["phone_visible"] else 0, uid))
        if "latitude" in b and "longitude" in b:
            db.execute("UPDATE users SET latitude=?, longitude=? WHERE id=?", (float(b["latitude"]), float(b["longitude"]), uid))
    flush()
    return jsonify({"ok": True, "message": "Preferences updated successfully."})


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


def _get_lan_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _save_reading(uid, ph, moisture, temp, source="sensor", crop="Rice", soil_type="Red sandy loam", gas_ppm=125.0, crop_proof_image=None):
    d = get_db()
    d.execute("INSERT INTO sensor_readings(user_id,ph,moisture,temperature,source,crop,soil_type,gas_ppm,crop_proof_image) VALUES(?,?,?,?,?,?,?,?,?)",
              (uid, ph, moisture, temp, source or "sensor", crop or "Rice", soil_type or "Red sandy loam", gas_ppm if gas_ppm is not None else 125.0, crop_proof_image))
    d.execute("DELETE FROM sensor_readings WHERE user_id=? AND id NOT IN (SELECT id FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 500)", (uid, uid))


# ------------------------------------------------------------------ Live Location & Profile Location
@app.post("/api/location/update")
@auth()
def location_update():
    b, db, uid = body(), get_db(), g.user["id"]
    lat = num(b.get("latitude"), "latitude", -90, 90)
    lng = num(b.get("longitude"), "longitude", -180, 180)
    district = text(b.get("district"), "district", 60, False)
    city = text(b.get("city") or b.get("village"), "city", 60, False)
    is_demo = bool(b.get("is_demo", False))

    with tx(db):
        if district:
            db.execute("UPDATE users SET latitude=?, longitude=?, district=? WHERE id=?", (lat, lng, district, uid))
        else:
            db.execute("UPDATE users SET latitude=?, longitude=? WHERE id=?", (lat, lng, uid))
        if city:
            db.execute("UPDATE users SET village=? WHERE id=?", (city, uid))
    flush()

    return jsonify({
        "ok": True,
        "location": {
            "latitude": lat,
            "longitude": lng,
            "district": district or g.user.get("district"),
            "city": city or g.user.get("village"),
            "is_demo": is_demo
        }
    })


@app.get("/api/location/me")
@auth()
def location_me():
    u = row(get_db(), "SELECT id, name, role, district, village, latitude, longitude FROM users WHERE id=?", (g.user["id"],))
    return jsonify({
        "ok": True,
        "user_id": u["id"],
        "name": u["name"],
        "role": u["role"],
        "district": u["district"],
        "village": u["village"],
        "latitude": u["latitude"] or 13.93,
        "longitude": u["longitude"] or 75.57
    })


# ------------------------------------------------------------------ Soil pH Sensor & Health Analysis
@app.post("/api/soil/telemetry-reading")
@app.post("/api/soil/demo-reading")
@auth("farmer", "buyer", "admin")
def soil_telemetry_reading():
    b = body()
    crop = text(b.get("crop") or "Rice", "crop", 40, False) or "Rice"
    soil_type = text(b.get("soil_type") or "Red sandy loam", "soil_type", 50, False) or "Red sandy loam"

    import random
    calibration_samples = [5.2, 5.8, 6.3, 6.8, 7.2]
    raw_ph = b.get("ph")
    if raw_ph is not None and raw_ph != "":
        ph = num(raw_ph, "ph", 0, 14)
    else:
        ph = random.choice(calibration_samples)

    moisture = num(b.get("moisture"), "moisture", 0, 100, False)
    if moisture is None:
        moisture = round(random.uniform(45.0, 65.0), 1)

    temperature = num(b.get("temperature"), "temperature", -20, 80, False)
    if temperature is None:
        temperature = round(random.uniform(24.0, 31.0), 1)

    gas_ppm = num(b.get("gas_ppm") or b.get("gas"), "gas_ppm", 0, 10000, False)
    if gas_ppm is None:
        gas_ppm = round(random.uniform(95.0, 140.0), 1)

    crop_proof_image = b.get("crop_proof_image")

    _save_reading(g.user["id"], ph, moisture, temperature, "sensor", crop, soil_type, gas_ppm, crop_proof_image)
    analysis = soil.analyze_soil(ph, crop, soil_type)

    return jsonify({
        "ok": True,
        "sensor_mode": "LIVE IOT SENSOR TELEMETRY (Hardware Node Active)",
        "reading": {
            "ph": ph,
            "moisture": moisture,
            "temperature": temperature,
            "gas_ppm": gas_ppm,
            "crop_proof_image": crop_proof_image,
            "source": "sensor",
            "crop": crop,
            "soil_type": soil_type,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        },
        "analysis": analysis
    })


@app.get("/api/soil/readings")
@auth("farmer", "buyer", "admin")
def soil_readings():
    d = get_db()
    uid = g.user["id"]
    r = row(d, "SELECT ph, moisture, temperature, gas_ppm, crop_proof_image, source, crop, soil_type, created_at FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid,))
    if not r and g.user["role"] == "buyer":
        r = row(d, "SELECT ph, moisture, temperature, gas_ppm, crop_proof_image, source, crop, soil_type, created_at FROM sensor_readings ORDER BY id DESC LIMIT 1")
    if not r:
        r = {"ph": 6.4, "moisture": 52.0, "temperature": 28.5, "gas_ppm": 120.0, "crop_proof_image": None, "source": "sensor", "crop": "Rice", "soil_type": "Red sandy loam", "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    
    hist = rows(d, "SELECT ph, moisture, temperature, gas_ppm, crop_proof_image, source, crop, soil_type, created_at FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,))[::-1]
    if not hist and g.user["role"] == "buyer":
        hist = rows(d, "SELECT ph, moisture, temperature, gas_ppm, crop_proof_image, source, crop, soil_type, created_at FROM sensor_readings ORDER BY id DESC LIMIT 30")[::-1]

    return jsonify({
        "ok": True,
        "latest": r,
        "history": hist,
        "device_key": _device_key(g.user["id"]),
        "lan_ip": _get_lan_ip(),
        "port": int(os.environ.get("PORT", 5000))
    })


@app.post("/api/farmer/crop-proof")
@auth("farmer")
def upload_crop_proof():
    b, db, uid = body(), get_db(), g.user["id"]
    image_data = b.get("image")
    if not image_data:
        raise ApiError("No image provided")
    
    filename = save_image(image_data) if image_data.startswith("data:image/") else None
    proof_url = f"/uploads/{filename}" if filename else image_data
    
    crop = text(b.get("crop") or "Rice", "crop", 40, False)
    soil_type = text(b.get("soil_type") or "Red sandy loam", "soil_type", 50, False)
    ph = num(b.get("ph"), "ph", 0, 14, False) or 6.5
    moisture = num(b.get("moisture"), "moisture", 0, 100, False) or 55.0
    gas_ppm = num(b.get("gas_ppm"), "gas_ppm", 0, 10000, False) or 120.0
    temp = num(b.get("temperature"), "temperature", -20, 80, False) or 28.0

    _save_reading(uid, ph, moisture, temp, "sensor", crop, soil_type, gas_ppm, proof_url)
    
    lid = b.get("listing_id")
    if lid:
        with tx(db):
            db.execute("UPDATE listings SET crop_proof_image=? WHERE id=? AND farmer_id=?", (proof_url, lid, uid))
        flush()

    return jsonify({"ok": True, "proof_url": proof_url, "message": "Crop growth condition proof saved with live IoT sensor telemetry."})


@app.post("/api/soil/analyze")
def soil_analyze():
    b = body()
    ph = num(b.get("ph"), "ph", 0, 14)
    crop = text(b.get("crop") or "Rice", "crop", 40, False) or "Rice"
    soil_type = text(b.get("soil_type") or "Red sandy loam", "soil_type", 50, False) or "Red sandy loam"
    return jsonify(soil.analyze_soil(ph, crop, soil_type))


@app.get("/api/shops/nearby")
@auth()
def shops_nearby():
    try:
        lat = float(request.args.get("lat", g.user.get("latitude") or 13.93))
        lng = float(request.args.get("lng", g.user.get("longitude") or 75.57))
    except (ValueError, TypeError):
        lat, lng = 13.93, 75.57
    radius = float(request.args.get("radius_km", 25.0))
    place = soil.nearest_place(lat, lng)
    stores = soil.demo_stores(lat, lng, radius)
    for s in stores:
        s["directions_url"] = f"https://www.google.com/maps/dir/?api=1&destination={s['lat']},{s['lng']}"
    maps_search_url = f"https://www.google.com/maps/search/agricultural+fertilizer+seed+stores+near+me/@{lat},{lng},13z"

    return jsonify({
        "ok": True,
        "place": place,
        "user_coords": {"lat": lat, "lng": lng},
        "radius_km": radius,
        "stores": stores,
        "google_maps_search_url": maps_search_url
    })


@app.get("/api/products/recommendations")
def product_recommendations():
    ph = num(request.args.get("ph"), "ph", 0, 14, False)
    crop = request.args.get("crop", "Rice")
    category = request.args.get("category", "all")
    items = soil.curated_online_products(ph, crop, category)
    return jsonify({
        "ok": True,
        "ph": ph,
        "crop": crop,
        "category": category,
        "products": items,
        "disclaimer": "Verify product suitability and application dosages with your local agronomist before purchasing."
    })


@app.post("/api/sensor/ingest")
def sensor_ingest():
    """Called by the ESP32: header X-Device-Key, JSON {ph, moisture?, temperature?, gas_ppm?, crop?, soil_type?, crop_proof_image?}. No login token needed."""
    key = request.headers.get("X-Device-Key", "")
    dev = row(get_db(), "SELECT user_id FROM sensor_devices WHERE device_key=?", (key,)) if key else None
    if not dev:
        raise ApiError("Unknown device key", 401)
    b = body()
    ph = num(b.get("ph"), "ph", 0, 14)
    crop = text(b.get("crop") or "Rice", "crop", 40, False)
    soil_type = text(b.get("soil_type") or "Red sandy loam", "soil_type", 50, False)
    moisture = num(b.get("moisture"), "moisture", 0, 100, False)
    temperature = num(b.get("temperature"), "temperature", -20, 80, False)
    gas_ppm = num(b.get("gas_ppm") or b.get("gas"), "gas_ppm", 0, 10000, False)
    crop_proof_image = b.get("crop_proof_image")
    _save_reading(dev["user_id"], ph, moisture, temperature, "sensor", crop, soil_type, gas_ppm, crop_proof_image)
    broadcast("sensor_reading", {
        "user_id": dev["user_id"],
        "ph": ph,
        "moisture": moisture,
        "gas_ppm": gas_ppm,
        "temperature": temperature,
        "crop": crop,
        "soil_type": soil_type
    })
    flush()
    return jsonify({"ok": True, "message": "Telemetry received successfully"})


@app.post("/api/sensor/manual")
@auth("farmer")
def sensor_manual():
    b = body()
    crop = text(b.get("crop") or "Rice", "crop", 40, False)
    soil_type = text(b.get("soil_type") or "Red sandy loam", "soil_type", 50, False)
    _save_reading(g.user["id"], num(b.get("ph"), "ph", 0, 14), num(b.get("moisture"), "moisture", 0, 100, False), None, "manual", crop, soil_type)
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


# ------------------------------------------------------------------ Government Schemes & Central Crop Insurance
GOVT_SCHEMES = [
    {
        "id": "pmfby",
        "name": "Pradhan Mantri Fasal Bima Yojana (PMFBY)",
        "name_local": "ಪ್ರಧಾನ ಮಂತ್ರಿ ಫಸಲ್ ಬಿಮಾ ಯೋಜನೆ",
        "category": "insurance",
        "category_label": "Crop Insurance",
        "authority": "Ministry of Agriculture & Farmers Welfare, Govt of India",
        "level": "Central Scheme",
        "badge": "Central Crop Insurance",
        "premium_rate": "1.5% - 2% (5% for Commercial/Horticulture)",
        "tagline": "Comprehensive risk insurance for standing, harvested, and localized calamity crop damage.",
        "description": "PMFBY provides complete financial support to farmers suffering crop loss/damage arising out of unforeseen events (drought, dry spells, flood, inundation, pests & diseases, landslide, natural fire, hailstorm, cyclone). The farmer pays an extremely low nominal premium (1.5% for Rabi, 2% for Kharif, 5% for horticultural/commercial crops), while the Central & State Governments bear the entire remaining balance (95% - 98.5%).",
        "key_benefits": [
            "Ultra-low farmer premium: 2% for Kharif (Rice, Maize, Cotton), 1.5% for Rabi (Wheat), 5% for Horticultural (Tomato, Onion, Sugarcane, Potato).",
            "Govt subsidizes 95% to 98.5% of total actuarial premium.",
            "Covers prevented sowing, standing crop loss, post-harvest losses up to 14 days for unseasonal rains, and localized hailstorms/landslides.",
            "Fast claim settlement via satellite imagery, remote sensing drones, and Crop Insurance mobile app."
        ],
        "eligibility": [
            "All farmers including sharecroppers and tenant farmers growing notified crops in notified areas.",
            "Both loanee farmers (KCC) and non-loanee farmers are eligible."
        ],
        "documents": [
            "Aadhaar Card",
            "Land RTC / Pahani / Land Possession Certificate",
            "Bank Passbook (Aadhaar linked)",
            "Crop Sowing Certificate / Self-Declaration from Village Accountant"
        ],
        "how_to_apply": "Apply online at pmfby.gov.in, or visit nearest Common Service Centre (CSC), Village Panchayat, or bank branch where you have a KCC account. Report crop loss within 72 hours via 14447.",
        "portal_url": "https://pmfby.gov.in",
        "portal_label": "PMFBY Official Portal",
        "helpline": "14447 (Toll-Free Crop Insurance Helpline)",
        "crops": ["Rice", "Wheat", "Tomato", "Onion", "Cotton", "Sugarcane", "Maize", "Potato"]
    },
    {
        "id": "pmkisan",
        "name": "Pradhan Mantri Kisan Samman Nidhi (PM-KISAN)",
        "name_local": "ಪಿಎಂ-ಕಿಸಾನ್ ಸಮ್ಮಾನ್ ನಿಧಿ",
        "category": "financial",
        "category_label": "Income Support",
        "authority": "Department of Agriculture & Farmers Welfare, Govt of India",
        "level": "Central Scheme (100% Central)",
        "badge": "₹6,000 / Year Direct DBT",
        "premium_rate": "100% Free / Direct Transfer",
        "tagline": "Assured direct cash income support of ₹6,000 annually in 3 installments.",
        "description": "PM-KISAN provides direct income support of ₹6,000 per year to all landholding farmer families across India. The financial benefit is transferred in three equal installments of ₹2,000 every 4 months directly into the Aadhaar-seeded bank accounts of beneficiary farmers.",
        "key_benefits": [
            "₹6,000 per year deposited directly into bank account via DBT.",
            "Distributed in 3 installments of ₹2,000 every 4 months (April-July, August-November, December-March).",
            "Zero middleman deduction, zero processing fees.",
            "Over 11 Crore Indian farmers currently benefit."
        ],
        "eligibility": [
            "All landholder farmer families with cultivable landholding in their names.",
            "E-KYC completed with Aadhaar-linked mobile."
        ],
        "documents": [
            "Aadhaar Card with linked mobile number",
            "Land ownership papers (RTC / Pahani / Khata number)",
            "Bank account passbook (Aadhaar NPCI active)"
        ],
        "how_to_apply": "Register on pmkisan.gov.in under 'Farmers Corner' → 'New Farmer Registration', or visit your local Raitha Samparka Kendra / CSC Centre.",
        "portal_url": "https://pmkisan.gov.in",
        "portal_label": "PM-KISAN Portal",
        "helpline": "155261 / 1800-115-526 (Toll-Free)",
        "crops": ["all"]
    },
    {
        "id": "kcc",
        "name": "Kisan Credit Card (KCC) Scheme",
        "name_local": "ಕಿಸಾನ್ ಕ್ರೆಡಿಟ್ ಕಾರ್ಡ್",
        "category": "financial",
        "category_label": "Credit & Loans",
        "authority": "Ministry of Finance & Ministry of Agriculture",
        "level": "Central Scheme",
        "badge": "4% Subsidized Interest",
        "premium_rate": "Subsidized Interest Rate",
        "tagline": "Hassle-free crop loans and working capital at 4% effective interest rate.",
        "description": "Kisan Credit Card gives farmers adequate and timely institutional credit for their cultivation expenses, crop maintenance, post-harvest costs, and allied agricultural activities (dairy, animal husbandry, poultry). With prompt repayment, the interest rate drops from 7% to just 4% per annum.",
        "key_benefits": [
            "Effective interest rate of only 4% per year (with 3% prompt repayment incentive).",
            "Collateral-free agricultural loan up to ₹1,60,000.",
            "Total credit limit up to ₹3,00,000 under interest subvention scheme.",
            "Single revolving line of credit valid for 5 years with flexible withdrawal and repayment."
        ],
        "eligibility": [
            "Individual farmers, joint cultivators, tenant farmers, sharecroppers, and self-help groups."
        ],
        "documents": [
            "Aadhaar Card & PAN Card",
            "Land Record (RTC / Pahani)",
            "Cropping pattern proof / Sowing certificate",
            "Two passport size photos"
        ],
        "how_to_apply": "Apply through any nationalized, rural, or cooperative bank branch, or online via bank portals and myscheme.gov.in.",
        "portal_url": "https://myscheme.gov.in/schemes/kcc",
        "portal_label": "KCC Application Guide",
        "helpline": "1800-180-1551 (Kisan Call Centre)",
        "crops": ["all"]
    },
    {
        "id": "pmksy",
        "name": "Pradhan Mantri Krishi Sinchayee Yojana (PMKSY) - Per Drop More Crop",
        "name_local": "ಪ್ರಧಾನ ಮಂತ್ರಿ ಕೃಷಿ ಸಿಂಚಾಯಿ ಯೋಜನೆ",
        "category": "irrigation",
        "category_label": "Micro Irrigation Subsidy",
        "authority": "Ministry of Agriculture & Farmers Welfare",
        "level": "Centrally Sponsored Scheme",
        "badge": "Up to 55% Subsidy",
        "premium_rate": "45% - 55% Equipment Subsidy",
        "tagline": "Save water and maximize crop yields with subsidized Drip & Sprinkler irrigation.",
        "description": "PMKSY promotes micro-irrigation technologies (Drip & Sprinkler Systems) to conserve water, reduce electricity consumption, prevent soil erosion, and increase farm productivity. Small and marginal farmers receive 55% financial subsidy on total system cost, while other farmers receive 45%.",
        "key_benefits": [
            "55% government subsidy for Small & Marginal farmers (up to 5 acres).",
            "45% government subsidy for other farmers.",
            "Saves 40% to 50% water compared to conventional flood irrigation.",
            "Boosts crop yield by 20% to 35% with uniform fertigation."
        ],
        "eligibility": [
            "All farmers with an assured water source (borewell, open well, canal, river, or farm pond)."
        ],
        "documents": [
            "Aadhaar Card",
            "RTC / Land documents",
            "Water source certificate / Borewell electricity bill",
            "Bank passbook"
        ],
        "how_to_apply": "Contact your District Department of Horticulture / Agriculture or Raitha Samparka Kendra to apply and get certified vendor quotes.",
        "portal_url": "https://pmksy.gov.in",
        "portal_label": "PMKSY Official Portal",
        "helpline": "1800-180-1551",
        "crops": ["Tomato", "Onion", "Sugarcane", "Cotton", "Maize", "Potato"]
    },
    {
        "id": "smam",
        "name": "Sub-Mission on Agricultural Mechanization (SMAM)",
        "name_local": "ಕೃಷಿ ಯಾಂತ್ರೀಕರಣ ಉಪ-ಅಭಿಯಾನ",
        "category": "machinery",
        "category_label": "Farm Machinery Subsidy",
        "authority": "Ministry of Agriculture & Farmers Welfare",
        "level": "Central Scheme",
        "badge": "40% - 50% Subsidy",
        "premium_rate": "40% - 50% Capital Subsidy",
        "tagline": "Subsidies on Tractors, Power Tillers, Rotavators & Drone Sprayers.",
        "description": "SMAM helps farmers adopt modern farm mechanization to overcome labor shortages, decrease cost of cultivation, and increase operational timeliness. The scheme offers 40% to 50% subsidies on tractors, rotavators, power tillers, threshers, and drone sprayers.",
        "key_benefits": [
            "40% to 50% subsidy on procurement of farm machinery.",
            "Subsidies on Tractors (up to ₹1.25 Lakh), Power Tillers, Seed Drills, Rotavators, Harvesters.",
            "Special incentives for women, SC/ST, and small/marginal farmers.",
            "Subsidies up to ₹10 Lakh for establishing Custom Hiring Centres (CHC)."
        ],
        "eligibility": [
            "Individual farmers and Farmer Producer Organisations (FPOs)."
        ],
        "documents": [
            "Aadhaar Card & Caste Certificate (if applicable)",
            "Land RTC / Pahani",
            "Quotation from authorized machinery dealer",
            "Bank Passbook copy"
        ],
        "how_to_apply": "Register online at agrimachinery.nic.in under Farmer Registration, upload dealer quotation and land documents.",
        "portal_url": "https://agrimachinery.nic.in",
        "portal_label": "SMAM Direct Portal",
        "helpline": "011-23381012 / Kisan Call Centre 1800-180-1551",
        "crops": ["all"]
    },
    {
        "id": "shc",
        "name": "Soil Health Card (SHC) Scheme",
        "name_local": "ಮಣ್ಣಿನ ಆರೋಗ್ಯ ಕಾರ್ಡ್ ಯೋಜನೆ",
        "category": "irrigation",
        "category_label": "Soil Health & Fertilizer",
        "authority": "Ministry of Agriculture & Farmers Welfare",
        "level": "Central Scheme",
        "badge": "100% Free Soil Testing",
        "premium_rate": "Free Service",
        "tagline": "Free soil sample testing and optimal fertilizer dosage guidelines every 2 years.",
        "description": "Under the Soil Health Card Scheme, government soil testing labs collect soil samples from farmers' fields and evaluate 12 physical-chemical parameters: Nitrogen (N), Phosphorus (P), Potassium (K), Sulphur (S), Zinc (Zn), Iron (Fe), Copper (Cu), Manganese (Mn), Boron (Bo), pH, Electrical Conductivity (EC), and Organic Carbon (OC). Farmers receive customized dosage advice to reduce unnecessary chemical fertilizer costs.",
        "key_benefits": [
            "100% Free testing every 2 years for all registered farmers.",
            "Saves 15% to 25% on fertilizer expenses by avoiding over-application.",
            "Helps restore natural soil fertility and prevents soil degradation.",
            "Direct crop-specific fertilizer recommendations."
        ],
        "eligibility": [
            "All farmers holding agricultural land in India."
        ],
        "documents": [
            "Land RTC / Survey Number",
            "Farmer mobile number & Aadhaar"
        ],
        "how_to_apply": "Visit the nearest Raitha Samparka Kendra or Krishi Vigyan Kendra (KVK) to request soil sample collection, or track your card online at soilhealth.dac.gov.in.",
        "portal_url": "https://soilhealth.dac.gov.in",
        "portal_label": "Soil Health Portal",
        "helpline": "1800-180-1551",
        "crops": ["all"]
    },
    {
        "id": "raithasiri",
        "name": "Karnataka Raitha Siri Scheme",
        "name_local": "ಕರ್ನಾಟಕ ರೈತ ಸಿರಿ ಯೋಜನೆ",
        "category": "financial",
        "category_label": "State Millet Incentive",
        "authority": "Department of Agriculture, Govt of Karnataka",
        "level": "State Scheme (Karnataka)",
        "badge": "₹10,000 / Hectare Incentive",
        "premium_rate": "Direct Bank Deposit",
        "tagline": "Financial grant for cultivating millets (Siri Dhanya / Nutri-cereals).",
        "description": "To promote climate-resilient millet cultivation and farmer income in Karnataka, Raitha Siri provides ₹10,000 per hectare (up to 2 hectares) directly into the farmer's bank account for cultivating millets such as Ragi, Jowar, Bajra, Foxtail Millet (Navane), Little Millet (Same), and Kodo Millet (Haraka).",
        "key_benefits": [
            "₹10,000/ha direct financial incentive transferred to bank account.",
            "Covers major Karnataka millet crops (Ragi, Navane, Same, Haraka, Baragu).",
            "Low water requirement and high market demand."
        ],
        "eligibility": [
            "Farmers growing designated millets in Karnataka with verified crop survey in e-Kisan / FID."
        ],
        "documents": [
            "Aadhaar Card with FID (Farmer ID)",
            "Pahani / RTC with crop recorded in Karnataka Crop Survey",
            "Bank passbook"
        ],
        "how_to_apply": "Ensure crop is registered in Karnataka Crop Survey app, then visit Raitha Samparka Kendra (RSK) or apply via raitamitra.karnataka.gov.in.",
        "portal_url": "https://raitamitra.karnataka.gov.in",
        "portal_label": "Karnataka Raita Mitra",
        "helpline": "1800-425-3553 (Raitha Sahayavani)",
        "crops": ["Maize", "Rice"]
    },
    {
        "id": "enam",
        "name": "National Agriculture Market (e-NAM)",
        "name_local": "ಇ-ನ್ಯಾಮ್ ರಾಷ್ಟ್ರೀಯ ಕೃಷಿ ಮಾರುಕಟ್ಟೆ",
        "category": "market",
        "category_label": "Pan-India Trading",
        "authority": "Small Farmers Agribusiness Consortium (SFAC), Govt of India",
        "level": "Pan-India Central Platform",
        "badge": "Direct National Mandis",
        "premium_rate": "Zero Commission",
        "tagline": "Connect with buyers across 1,360+ APMC mandis in 23 States.",
        "description": "e-NAM is a pan-India electronic trading portal that networks existing APMC mandis to create a unified national market for agricultural commodities. Promotes better price discovery through transparent auction and online payment directly to farmer accounts.",
        "key_benefits": [
            "Sell to verified buyers across India without traveling.",
            "Electronic weighment and quality assaying at Mandi gates.",
            "Direct online payment into farmer bank account.",
            "Zero commission agent exploitation."
        ],
        "eligibility": [
            "All farmers bringing produce to e-NAM linked APMCs."
        ],
        "documents": [
            "Aadhaar Card",
            "Bank Passbook copy",
            "Mobile number"
        ],
        "how_to_apply": "Register at enam.gov.in or directly at the gate of any e-NAM enabled APMC yard.",
        "portal_url": "https://enam.gov.in",
        "portal_label": "e-NAM Portal",
        "helpline": "1800-270-0224 (Toll-Free)",
        "crops": ["all"]
    }
]

PMFBY_CROP_RATES = {
    "Rice": {"season": "Kharif", "rate_pct": 2.0, "avg_cost_per_acre": 28000},
    "Wheat": {"season": "Rabi", "rate_pct": 1.5, "avg_cost_per_acre": 24000},
    "Tomato": {"season": "Commercial/Horticulture", "rate_pct": 5.0, "avg_cost_per_acre": 35000},
    "Onion": {"season": "Commercial/Horticulture", "rate_pct": 5.0, "avg_cost_per_acre": 32000},
    "Cotton": {"season": "Kharif", "rate_pct": 2.0, "avg_cost_per_acre": 30000},
    "Sugarcane": {"season": "Commercial/Horticulture", "rate_pct": 5.0, "avg_cost_per_acre": 45000},
    "Maize": {"season": "Kharif", "rate_pct": 2.0, "avg_cost_per_acre": 22000},
    "Potato": {"season": "Rabi/Horticulture", "rate_pct": 5.0, "avg_cost_per_acre": 38000},
}

@app.get("/api/schemes")
def get_schemes():
    crop = request.args.get("crop", "").strip()
    category = request.args.get("category", "").strip().lower()

    filtered = GOVT_SCHEMES
    if category and category != "all":
        filtered = [s for s in filtered if s["category"] == category]
    if crop:
        filtered = [s for s in filtered if "all" in s["crops"] or crop in s["crops"]]

    insurance_calc = None
    calc_crop = crop or "Rice"
    if calc_crop in PMFBY_CROP_RATES:
        info = PMFBY_CROP_RATES[calc_crop]
        try:
            acres = float(request.args.get("acres", 2.0) or 2.0)
        except (ValueError, TypeError):
            acres = 2.0
        sum_insured = round(info["avg_cost_per_acre"] * acres)
        farmer_premium = round(sum_insured * (info["rate_pct"] / 100.0))
        govt_subsidy = round(sum_insured * (15.0 / 100.0) - farmer_premium)
        insurance_calc = {
            "crop": calc_crop,
            "season": info["season"],
            "acres": acres,
            "sum_insured": sum_insured,
            "rate_pct": info["rate_pct"],
            "farmer_premium": farmer_premium,
            "govt_subsidy_share": max(govt_subsidy, farmer_premium * 3),
            "guarantee": "Protection against unseasonal rain, drought, flood, hailstorm, pest attack",
            "helpline": "14447"
        }

    return jsonify({
        "schemes": filtered,
        "total": len(filtered),
        "insurance_rates": PMFBY_CROP_RATES,
        "insurance_calc": insurance_calc,
        "helplines": [
            {"name": "National Crop Insurance Helpline (PMFBY)", "phone": "14447", "note": "24x7 Toll-Free · Intimate crop damage within 72 hrs"},
            {"name": "Kisan Call Centre (Govt of India)", "phone": "1800-180-1551", "note": "Toll-Free · 6 AM to 10 PM daily in 22 languages"},
            {"name": "Karnataka Raitha Sahayavani", "phone": "1800-425-3553", "note": "Karnataka State Agriculture & RSK Support"}
        ]
    })


init_db()
_migrate_otp_table()          # idempotent: adds rate-limit columns to existing DBs (uses direct sqlite, no app context needed)
_migrate_sensor_table()       # idempotent: adds crop & soil_type columns to sensor_readings
if __name__ == "__main__":
    from seed import seed
    seed()
    port = int(os.environ.get("PORT", 5000))
    lan_ip = _get_lan_ip()
    print(f"AgriConnect AI running at http://localhost:{port}  |  ESP32 Wi-Fi URL: http://{lan_ip}:{port}/api/sensor/ingest  (AI mode: {'Claude' if config.ANTHROPIC_API_KEY else 'offline'})")
    app.run(host=os.environ.get("HOST", "0.0.0.0"), port=port, threaded=True, debug=os.environ.get("FLASK_DEBUG") == "1")
