-- AgriConnect AI database schema (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  role TEXT NOT NULL CHECK (role IN ('farmer','buyer','admin')),
  name TEXT NOT NULL,
  mobile TEXT NOT NULL UNIQUE,
  email TEXT,
  password_hash TEXT,
  language TEXT DEFAULT 'en',
  district TEXT,
  village TEXT,
  crops TEXT DEFAULT '',            -- comma separated crop names (farmers)
  farm_size_acres REAL DEFAULT 0,
  org_name TEXT,                    -- buyers
  buyer_type TEXT,                  -- retailer / wholesaler / company / consumer
  verified INTEGER DEFAULT 0,       -- buyers must be verified to bid
  active INTEGER DEFAULT 1,
  profile_complete INTEGER DEFAULT 0,
  last_daily_points TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS otps (
  mobile        TEXT PRIMARY KEY,
  code_hash     TEXT NOT NULL,
  expires_at    INTEGER NOT NULL,
  attempts      INTEGER DEFAULT 0,
  sent_count    INTEGER DEFAULT 1,       -- # OTPs sent in current 10-min window
  window_start  INTEGER DEFAULT 0,       -- epoch of the start of the current rate-limit window
  last_sent_at  INTEGER DEFAULT 0        -- epoch of most-recent OTP send (30-sec cooldown)
);

CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  farmer_id INTEGER NOT NULL REFERENCES users(id),
  crop TEXT NOT NULL,
  variety TEXT,
  quantity_qtl REAL NOT NULL,       -- quintals
  quality TEXT NOT NULL,            -- A / B / C
  harvest_date TEXT,
  min_price REAL NOT NULL,          -- Rs per quintal
  expected_price REAL,
  district TEXT,
  description TEXT,
  image TEXT,                       -- filename in /uploads
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','sold','cancelled')),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  closed_at TEXT
);

CREATE TABLE IF NOT EXISTS bids (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing_id INTEGER NOT NULL REFERENCES listings(id),
  buyer_id INTEGER NOT NULL REFERENCES users(id),
  price REAL NOT NULL,              -- Rs per quintal
  quantity_qtl REAL NOT NULL,
  delivery TEXT,
  status TEXT NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','accepted','rejected','withdrawn','lost','cancelled')),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_bids_listing ON bids(listing_id, status);

-- every placement / raise is logged (historical bid data for price analysis)
CREATE TABLE IF NOT EXISTS bid_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing_id INTEGER NOT NULL,
  crop TEXT,
  buyer_id INTEGER NOT NULL,
  price REAL NOT NULL,
  quantity_qtl REAL NOT NULL,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- buyer prepaid wallet. Funds reserved by active bids = SUM(price*qty) of active bids.
CREATE TABLE IF NOT EXISTS wallets (
  user_id INTEGER PRIMARY KEY REFERENCES users(id),
  balance REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS wallet_txns (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  type TEXT NOT NULL,               -- topup / purchase / refund
  amount REAL NOT NULL,             -- +credit / -debit
  balance_after REAL NOT NULL,
  ref TEXT,
  note TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payment_orders (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  amount REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'created',   -- created / paid / failed
  method TEXT,
  payment_id TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing_id INTEGER NOT NULL REFERENCES listings(id),
  bid_id INTEGER NOT NULL REFERENCES bids(id),
  farmer_id INTEGER NOT NULL REFERENCES users(id),
  buyer_id INTEGER NOT NULL REFERENCES users(id),
  crop TEXT NOT NULL,
  quantity_qtl REAL NOT NULL,
  price REAL NOT NULL,
  total REAL NOT NULL,
  delivery TEXT,
  status TEXT NOT NULL DEFAULT 'confirmed'
    CHECK (status IN ('confirmed','dispatched','delivered','cancelled')),
  receipt_no TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reward_ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  points INTEGER NOT NULL,
  reason TEXT NOT NULL,
  ref TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT NOT NULL,           -- Equipment / Seeds / Fertilizer / Tools / Protection
  brand TEXT,
  sponsor TEXT,                     -- company sponsoring the offer
  description TEXT,
  mrp REAL NOT NULL,
  sponsor_discount_pct REAL DEFAULT 0,
  offer_text TEXT,
  crops TEXT DEFAULT '',            -- crops this product suits (for recommendations)
  specs TEXT DEFAULT '{}',          -- JSON
  stock INTEGER DEFAULT 100,
  icon TEXT DEFAULT '🧰'
);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  farmer_id INTEGER NOT NULL REFERENCES users(id),
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty INTEGER NOT NULL,
  mrp REAL NOT NULL,
  discount_rs REAL NOT NULL,
  points_used INTEGER NOT NULL DEFAULT 0,
  points_discount REAL NOT NULL DEFAULT 0,
  total REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'placed'
    CHECK (status IN ('placed','packed','shipped','delivered')),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS order_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  status TEXT NOT NULL,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT,
  message TEXT NOT NULL,
  ref TEXT,
  is_read INTEGER DEFAULT 0,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Agmarknet-style market price rows (sample data is synthetic; see data/README.md)
CREATE TABLE IF NOT EXISTS market_prices (
  date TEXT NOT NULL,
  state TEXT,
  district TEXT,
  market TEXT NOT NULL,
  commodity TEXT NOT NULL,
  min_price REAL,
  max_price REAL,
  modal_price REAL NOT NULL,
  arrivals_qtl REAL
);
CREATE INDEX IF NOT EXISTS idx_prices ON market_prices(commodity, market, date);

CREATE TABLE IF NOT EXISTS translations_cache (
  lang TEXT NOT NULL,
  key TEXT NOT NULL,
  text TEXT NOT NULL,
  PRIMARY KEY (lang, key)
);

-- Soil / pH sensor readings (ESP32 posts with a per-farmer device key, or the farmer types a manual reading)
CREATE TABLE IF NOT EXISTS sensor_devices (
  user_id INTEGER PRIMARY KEY REFERENCES users(id),
  device_key TEXT NOT NULL UNIQUE,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sensor_readings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  ph REAL NOT NULL,
  moisture REAL, temperature REAL,
  source TEXT NOT NULL DEFAULT 'sensor',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sensor_user ON sensor_readings(user_id, id);
