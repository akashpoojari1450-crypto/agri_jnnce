"""Create the database and load SAMPLE data.

    python backend/seed.py            # seed only if the database is empty
    python backend/seed.py --reset    # delete everything and re-seed

Everything here is fictional demo data: prices are synthetic (seasonality + random walk),
sponsors/brands are made up. Replace with real Agmarknet / data.gov.in data via
backend/import_prices.py before any real use.
"""
import csv
import json
import math
import os
import random
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(__file__))
import config  # noqa: E402
import market  # noqa: E402
from db import connect, init_db  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

BASE = {"Rice": 2350, "Wheat": 2650, "Tomato": 2100, "Onion": 1900, "Cotton": 7100,
        "Sugarcane": 360, "Maize": 2250, "Potato": 1850}
VOL = {"Rice": 0.006, "Wheat": 0.006, "Tomato": 0.03, "Onion": 0.02, "Cotton": 0.008,
       "Sugarcane": 0.004, "Maize": 0.01, "Potato": 0.015}
PHASE = {c: i * 0.9 for i, c in enumerate(BASE)}


def gen_prices(days=365, seed=7):
    rnd = random.Random(seed)
    today = date.today()
    rows = []
    for crop, base in BASE.items():
        for m in market.MARKETS:
            bias = 1 + rnd.uniform(-0.06, 0.06)
            walk, arr_base = 0.0, rnd.uniform(300, 1500)
            for i in range(days):
                d = today - timedelta(days=days - 1 - i)
                doy = d.timetuple().tm_yday
                season = 0.10 * math.sin(2 * math.pi * doy / 365 + PHASE[crop])
                walk = 0.93 * walk + rnd.gauss(0, VOL[crop])
                modal = base * bias * (1 + season + walk)
                arrivals = arr_base * (1 - 4 * (season + walk) + rnd.gauss(0, 0.12))
                rows.append((d.isoformat(), "Karnataka", m, m, crop,
                             round(modal * 0.93, 1), round(modal * 1.07, 1), round(modal, 1),
                             round(max(arrivals, 20), 1)))
    return rows


PRODUCTS = [
    ("Knapsack Sprayer 16L", "Tools", "KisanTech", "KisanTech Agro", "Manual sprayer, brass nozzle, 16 litre tank.", 1800, 12, "Festival offer: free spare nozzle", "Tomato,Onion,Potato,Cotton", {"Capacity": "16 L", "Type": "Manual", "Warranty": "1 yr"}, "🧴"),
    ("Battery Sprayer 18L", "Equipment", "KisanTech", "KisanTech Agro", "Rechargeable battery sprayer, 6-8 hr run time.", 4200, 15, "Free extra battery pack", "Tomato,Onion,Cotton,Rice,Maize", {"Capacity": "18 L", "Type": "Battery", "Warranty": "2 yr"}, "🔋"),
    ("Drip Irrigation Kit (1 acre)", "Equipment", "AquaFlow", "AquaFlow Irrigation", "Complete drip kit with filter and 16mm laterals.", 14500, 18, "Free installation guidance", "Tomato,Onion,Cotton,Sugarcane,Potato", {"Coverage": "1 acre", "Saves water": "up to 50%", "Warranty": "3 yr"}, "💧"),
    ("Solar Water Pump 3HP", "Equipment", "SunHarvest", "SunHarvest Solar", "Surface solar pump with controller and panels.", 118000, 10, "Subsidy paperwork support", "Rice,Sugarcane,Maize,Cotton", {"Power": "3 HP", "Head": "70 m", "Warranty": "5 yr"}, "☀️"),
    ("Mini Power Tiller 7HP", "Equipment", "FarmMate", "FarmMate Machines", "Diesel power tiller for small farms.", 62000, 8, "0% processing fee", "Rice,Wheat,Maize,Potato", {"Engine": "7 HP diesel", "Width": "70 cm", "Warranty": "2 yr"}, "🚜"),
    ("Hybrid Tomato Seeds 10g", "Seeds", "AgriShakti", "AgriShakti Seeds", "High-yield hybrid, tolerant to leaf curl.", 650, 20, "Buy 3 get 1 free (sponsor offer)", "Tomato", {"Pack": "10 g", "Duration": "130 days", "Yield": "35-40 t/ha"}, "🍅"),
    ("Certified Paddy Seed 10kg", "Seeds", "AgriShakti", "AgriShakti Seeds", "Certified medium-duration paddy variety.", 480, 10, "Free seed-treatment sachet", "Rice", {"Pack": "10 kg", "Duration": "125 days", "Purity": "98%"}, "🌾"),
    ("Onion Seeds 500g", "Seeds", "AgriShakti", "AgriShakti Seeds", "Red onion, good storage life.", 1450, 15, "Extra 5% on 2+ packs", "Onion", {"Pack": "500 g", "Duration": "110 days", "Storage": "5-6 months"}, "🧅"),
    ("Hybrid Maize Seed 4kg", "Seeds", "AgriShakti", "AgriShakti Seeds", "Hybrid maize for kharif and rabi.", 1250, 12, "", "Maize", {"Pack": "4 kg", "Duration": "105 days", "Yield": "8-9 t/ha"}, "🌽"),
    ("NPK 19:19:19 Water Soluble 25kg", "Fertilizer", "BharatBio", "BharatBio Fertilizers", "Balanced water-soluble fertilizer for drip/foliar use.", 2600, 9, "Free soil-test voucher", "Tomato,Onion,Potato,Cotton,Maize", {"Pack": "25 kg", "N-P-K": "19-19-19", "Form": "Water soluble"}, "🧪"),
    ("Vermicompost 50kg", "Fertilizer", "BharatBio", "BharatBio Fertilizers", "Organic vermicompost, enriched.", 700, 14, "Bulk price on 10+ bags", "Tomato,Onion,Potato,Rice,Wheat,Sugarcane", {"Pack": "50 kg", "Type": "Organic", "Moisture": "<20%"}, "🌱"),
    ("Neem Oil Bio-Pesticide 1L", "Protection", "BharatBio", "BharatBio Fertilizers", "Cold-pressed neem oil, 1500 ppm.", 520, 18, "Combo with sprayer: extra 5%", "Tomato,Onion,Cotton,Potato", {"Pack": "1 L", "Azadirachtin": "1500 ppm", "Type": "Organic"}, "🌿"),
    ("Cotton Hybrid Seeds 450g", "Seeds", "AgriShakti", "AgriShakti Seeds", "Hybrid cotton seed (use as per state regulations).", 860, 6, "", "Cotton", {"Pack": "450 g", "Duration": "160 days", "Spacing": "90x60 cm"}, "☁️"),
    ("Pruning Shears (Pro)", "Tools", "KisanTech", "KisanTech Agro", "Hardened steel blade, ergonomic grip.", 450, 15, "", "Tomato,Potato,Sugarcane", {"Blade": "SK5 steel", "Length": "8 in", "Warranty": "1 yr"}, "✂️"),
    ("Tarpaulin 12x18 ft", "Protection", "SunHarvest", "SunHarvest Solar", "UV-stabilised tarpaulin for drying/covering grain.", 1100, 10, "", "Rice,Wheat,Maize,Onion", {"Size": "12x18 ft", "GSM": "200", "UV": "Stabilised"}, "🛡️"),
    ("Digital Moisture Meter (Grain)", "Tools", "FarmMate", "FarmMate Machines", "Quick grain moisture check before selling.", 2300, 12, "Helps you list accurate quality", "Rice,Wheat,Maize", {"Range": "5-35%", "Accuracy": "+/-0.5%", "Warranty": "1 yr"}, "📏"),
]


def seed(reset=False):
    if reset and os.path.exists(config.DB_PATH):
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(config.DB_PATH + ext):
                os.remove(config.DB_PATH + ext)
    init_db()
    db = connect()
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        print("Database already has data; use --reset to re-seed.")
        return
    db.execute("BEGIN")
    # admin + demo users (DEMO ONLY passwords - see README)
    db.execute("INSERT INTO users(role,name,mobile,password_hash,verified,profile_complete) VALUES('admin','Platform Admin','admin',?,1,1)",
               (generate_password_hash("admin123"),))
    farmers = [("Ramesh Gowda", "9000000001", "Shivamogga", "Rice,Maize", 5.5, "kn"),
               ("Lakshmi Devi", "9000000002", "Davanagere", "Tomato,Onion", 3.0, "kn"),
               ("Suresh Patil", "9000000003", "Belagavi", "Cotton,Sugarcane", 8.0, "hi")]
    for n, m, d, c, a, lang in farmers:
        cur = db.execute("INSERT INTO users(role,name,mobile,language,district,crops,farm_size_acres,verified,profile_complete) VALUES('farmer',?,?,?,?,?,?,1,1)",
                         (n, m, lang, d, c, a))
        db.execute("INSERT INTO reward_ledger(user_id,points,reason) VALUES(?,?,?)", (cur.lastrowid, 100, "Welcome bonus (registration + profile)"))
    buyers = [("Anand Traders", "Anand Kumar", "9100000001", "anand@example.com", "wholesaler", "Bengaluru"),
              ("FreshMart Retail", "Priya Nair", "9100000002", "priya@example.com", "retailer", "Mysuru"),
              ("AgroFoods Pvt Ltd", "Imran Shaikh", "9100000003", "imran@example.com", "company", "Hubballi")]
    for org, n, m, e, bt, d in buyers:
        cur = db.execute("INSERT INTO users(role,name,mobile,email,password_hash,district,org_name,buyer_type,verified,profile_complete) VALUES('buyer',?,?,?,?,?,?,?,1,1)",
                         (n, m, e, generate_password_hash("buyer123"), d, org, bt))
        db.execute("INSERT INTO wallets(user_id,balance) VALUES(?,?)", (cur.lastrowid, 200000))
        db.execute("INSERT INTO wallet_txns(user_id,type,amount,balance_after,note) VALUES(?,?,?,?,?)",
                   (cur.lastrowid, "topup", 200000, 200000, "Demo opening balance (sandbox)"))
    for p in PRODUCTS:
        db.execute("INSERT INTO products(name,category,brand,sponsor,description,mrp,sponsor_discount_pct,offer_text,crops,specs,icon) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (*p[:9], json.dumps(p[9]), p[10]))
    # a few open listings
    today = date.today()
    listings = [(1, "Rice", "Sona Masuri", 40, "A", today - timedelta(days=3), 2300, 2500, "Shivamogga", "Dry, 12% moisture, machine cleaned."),
                (2, "Tomato", "Hybrid", 18, "A", today - timedelta(days=1), 1900, 2200, "Davanagere", "Fresh red, hand-picked, no cracks."),
                (2, "Onion", "Red", 25, "B", today - timedelta(days=5), 1700, 1900, "Davanagere", "Medium size, cured 5 days."),
                (3, "Cotton", "Bt hybrid", 30, "A", today - timedelta(days=2), 6900, 7300, "Belagavi", "Clean kapas, low trash.")]
    for l in listings:
        db.execute("INSERT INTO listings(farmer_id,crop,variety,quantity_qtl,quality,harvest_date,min_price,expected_price,district,description) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (l[0], l[1], l[2], l[3], l[4], l[5].isoformat(), l[6], l[7], l[8], l[9]))
    db.execute("COMMIT")

    # price data
    rows = gen_prices()
    db.execute("BEGIN")
    db.executemany("INSERT INTO market_prices(date,state,district,market,commodity,min_price,max_price,modal_price,arrivals_qtl) VALUES(?,?,?,?,?,?,?,?,?)", rows)
    db.execute("COMMIT")
    csv_path = os.path.join(config.ROOT, "data", "sample_market_prices.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "state", "district", "market", "commodity", "min_price", "max_price", "modal_price", "arrivals_qtl"])
        w.writerows(rows)
    print(f"Seeded: 1 admin, {len(farmers)} farmers, {len(buyers)} buyers, {len(PRODUCTS)} products, {len(listings)} listings, {len(rows)} price rows")
    print("Demo logins -> farmer mobile 9000000001 (OTP shown on screen) | buyer 9100000001 / buyer123 | admin / admin123")


if __name__ == "__main__":
    seed(reset="--reset" in sys.argv)
