"""AgriConnect AI agent.

Two modes:
  * Claude mode  - if ANTHROPIC_API_KEY is set. Claude gets tools (market prices, forecast,
    market recommendation, the farmer's bids/listings, rewards, shop offers) and answers in the
    farmer's language. It must only quote numbers returned by tools.
  * Offline mode - keyword intent detection + templates (English / Hindi / Kannada). Lets the
    prototype demo without any API key; other languages fall back to English.
"""
import json
import re

import requests

import config
import market
import soil
from db import row, rows

# --------------------------------------------------------------------------- tools
TOOLS = [
    {"name": "get_market_prices", "description": "Latest modal price (Rs/quintal), 7-day change and demand trend for a crop across Karnataka markets.",
     "input_schema": {"type": "object", "properties": {"crop": {"type": "string", "enum": market.CROPS}}, "required": ["crop"]}},
    {"name": "get_price_forecast", "description": "7-day price forecast for a crop in a market.",
     "input_schema": {"type": "object", "properties": {"crop": {"type": "string", "enum": market.CROPS}, "market": {"type": "string"}}, "required": ["crop", "market"]}},
    {"name": "recommend_market", "description": "Rank markets by net price after transport for a crop, quantity (quintals) and farmer district.",
     "input_schema": {"type": "object", "properties": {"crop": {"type": "string", "enum": market.CROPS}, "quantity_qtl": {"type": "number"}, "district": {"type": "string"}}, "required": ["crop"]}},
    {"name": "get_my_listings_and_bids", "description": "The current user's open listings with all bids and accept/wait advice (farmers), or their active bids (buyers).",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_rewards", "description": "Reward points balance, rupee value and how to earn/redeem points.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_shop_offers", "description": "Company-sponsored discounted products, optionally filtered by category or crop.",
     "input_schema": {"type": "object", "properties": {"category": {"type": "string"}, "crop": {"type": "string"}}}},
    {"name": "get_soil_advice", "description": "Best crops and soil fixes for a soil pH. If ph is omitted the farmer's latest pH sensor reading is used.",
     "input_schema": {"type": "object", "properties": {"ph": {"type": "number"}}}},
    {"name": "get_fertilizer_plan", "description": "Fertilizers for a crop (regular feed), soil-pH fixes if the pH is off, where to buy online and the shops near the farmer (from their live location, if shared).",
     "input_schema": {"type": "object", "properties": {"crop": {"type": "string"}}}},
    {"name": "get_wallet", "description": "Buyer wallet balance, reserved amount and available amount.",
     "input_schema": {"type": "object", "properties": {}}},
]

SYSTEM = """You are AgriConnect AI, a friendly assistant for Indian farmers and buyers on a direct farmer-to-buyer bidding platform.
- Reply ONLY in {lang}. Use short, simple sentences a first-time smartphone user can follow. No markdown, no tables, no emojis.
- Any price, forecast, bid, points or wallet figure MUST come from a tool result. Never invent numbers. If a tool has no data, say so.
- Prices are Rs per quintal. A forecast is an estimate, not a guarantee; mention that briefly when you give one.
- How the platform works: farmers register free with mobile+OTP, list crop (quantity, quality, harvest date, minimum price); verified buyers place and raise bids; the farmer sees live bids and accepts one; the listing closes, the transaction is recorded and the farmer earns reward points. Buyers pay from a prepaid wallet (funds are reserved when they bid). Reward points are loyalty credits redeemable for discounts in the equipment shop - they are not cash or a loan.
- You can also advise on soil pH, suitable crops, fertilizers and where to buy them (nearby shops and online shops). Use get_soil_advice / get_fertilizer_plan. Fertilizer quantities depend on a soil test and crop stage: tell the farmer to confirm doses with the local KVK or agriculture officer.
- Suggest, never decide: the farmer always chooses which bid to accept.
Current user: {name} ({role}), district {district}, crops {crops}."""


def run_tool(name, args, user, db):
    if name == "get_market_prices":
        return market.latest_prices(args.get("crop", "Rice"))
    if name == "get_price_forecast":
        f = market.forecast(args.get("crop", "Rice"), args.get("market", "Shivamogga"))
        return {k: f.get(k) for k in ("crop", "market", "last_price", "forecast", "change_pct", "direction", "holdout_mape_pct", "error")}
    if name == "recommend_market":
        recs = market.recommend_markets(args.get("crop", "Rice"), args.get("district") or user.get("district"), args.get("quantity_qtl") or 10)
        return recs[:4]
    if name == "get_my_listings_and_bids":
        if user["role"] == "buyer":
            return rows(db, "SELECT b.id, l.crop, b.price, b.quantity_qtl, b.status, l.min_price FROM bids b JOIN listings l ON l.id=b.listing_id WHERE b.buyer_id=? AND b.status='active'", (user["id"],))
        out = []
        for l in rows(db, "SELECT * FROM listings WHERE farmer_id=? AND status='open'", (user["id"],)):
            bids = rows(db, "SELECT b.price, b.quantity_qtl, u.org_name, u.name FROM bids b JOIN users u ON u.id=b.buyer_id WHERE b.listing_id=? AND b.status='active' ORDER BY b.price DESC", (l["id"],))
            top = bids[0] if bids else None
            out.append({"listing_id": l["id"], "crop": l["crop"], "quantity_qtl": l["quantity_qtl"], "min_price": l["min_price"],
                        "bid_count": len(bids),
                        "bids": [{"buyer": b["org_name"] or b["name"], "price": b["price"], "quantity_qtl": b["quantity_qtl"]} for b in bids[:5]],
                        "advice_for_top_bid": market.bid_advice(l["crop"], l["district"], top["price"]) if top else None})
        return out
    if name == "get_rewards":
        pts = row(db, "SELECT COALESCE(SUM(points),0) p FROM reward_ledger WHERE user_id=?", (user["id"],))["p"]
        return {"points": pts, "value_rs": pts * config.POINT_VALUE_RS, "earn": config.POINTS,
                "redeem": f"1 point = Rs {config.POINT_VALUE_RS}; up to {config.MAX_POINTS_DISCOUNT_PCT}% of an order in the Shop."}
    if name == "get_shop_offers":
        sql, a = "SELECT name, category, sponsor, mrp, sponsor_discount_pct, offer_text, crops FROM products WHERE 1=1", []
        if args.get("category"):
            sql += " AND category=?"; a.append(args["category"])
        if args.get("crop"):
            sql += " AND crops LIKE ?"; a.append(f"%{args['crop']}%")
        sql += " ORDER BY sponsor_discount_pct DESC LIMIT 5"
        return rows(db, sql, a)
    if name == "get_soil_advice":
        ph = args.get("ph")
        if ph is None:
            ph = _known_ph(user, db)
        if ph is None:
            return {"error": "No pH reading yet. Ask the farmer for the soil pH or to connect the pH sensor in the Soil advisor page."}
        return soil_summary(float(ph))
    if name == "get_fertilizer_plan":
        return fert_plan(args.get("crop"), user, db)
    if name == "get_wallet":
        w = row(db, "SELECT balance FROM wallets WHERE user_id=?", (user["id"],)) or {"balance": 0}
        held = row(db, "SELECT COALESCE(SUM(price*quantity_qtl),0) h FROM bids WHERE buyer_id=? AND status='active'", (user["id"],))["h"]
        return {"balance": w["balance"], "reserved_in_bids": held, "available": w["balance"] - held}
    return {"error": "unknown tool"}


# --------------------------------------------------------------------------- soil / fertilizer helpers (used by both modes)
def _known_ph(user, db):
    ctx = user.get("_ctx") or {}
    if isinstance(ctx.get("ph"), (int, float)) and 0 <= ctx["ph"] <= 14:
        return float(ctx["ph"])
    r = row(db, "SELECT ph FROM sensor_readings WHERE user_id=? ORDER BY id DESC LIMIT 1", (user["id"],))
    return r["ph"] if r else None


def _shops(user):
    return [s for s in ((user.get("_ctx") or {}).get("shops") or []) if s.get("name")][:4]


def soil_summary(ph):
    crops = [c for c in soil.crop_scores(ph) if c["fit"] >= 60][:5] or soil.crop_scores(ph)[:3]
    am = soil.amendment(ph)
    return {"ph": ph, "status": am["status"], "soil_note": am["message"], "fix_products": am["products"],
            "best_crops": [{"crop": c["crop"], "fit_pct": c["fit"], "regular_feed": c["basal"]} for c in crops],
            "note": "General guidance, not a lab soil test."}


def fert_plan(crop_name, user, db):
    crop = soil.match_crop(crop_name) if crop_name else None
    ph = _known_ph(user, db)
    out = {"crop": crop, "soil_ph": ph, "online_shops": ["Amazon.in", "Flipkart", "BigHaat", "JioMart", "IndiaMART"],
           "nearby_shops": _shops(user) or "location not shared (turn on location in the Soil advisor page)",
           "note": "Doses depend on soil test and crop stage; confirm with the local KVK/agriculture officer."}
    if crop:
        out["regular_feed"] = [{"name": n, "nutrient": soil.FERT[n][0], "use": soil.FERT[n][1]} for n in soil.CROP_PH[crop][4] if n in soil.FERT]
    if ph is not None:
        am = soil.amendment(ph)
        out["soil_fix"] = {"status": am["status"], "message": am["message"], "products": am["products"]}
    return out


# --------------------------------------------------------------------------- Gemini mode
def gemini_chat(user, message, lang_name, history, db):
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        raise RuntimeError("google-genai library not installed")

    client = genai.Client(api_key=config.GEMINI_API_KEY)
    district = user.get("district") or "Shivamogga"
    crops_user = user.get("crops") or "Rice, Tomato"
    role = user.get("role", "farmer")

    # Live platform context
    m_prices = []
    for c in list(market.CROPS)[:6]:
        p = market.latest_prices(c)
        if p:
            top = p[0]
            m_prices.append(f"{c}: Rs {top['modal']:.0f}/qtl ({top['market']})")
    market_summary = ", ".join(m_prices)

    user_context = []
    if role == "farmer":
        listings = rows(db, "SELECT * FROM listings WHERE farmer_id=? AND status='open'", (user["id"],))
        if listings:
            l_info = []
            for l in listings[:3]:
                bids = rows(db, "SELECT price, quantity_qtl FROM bids WHERE listing_id=? AND status='active' ORDER BY price DESC", (l["id"],))
                top_bid = f", top bid Rs {bids[0]['price']:.0f}" if bids else ", no bids yet"
                l_info.append(f"{l['crop']} ({l['quantity_qtl']} qtl{top_bid})")
            user_context.append("Open Listings: " + "; ".join(l_info))

        r = row(db, "SELECT COALESCE(SUM(points),0) p FROM reward_ledger WHERE user_id=?", (user["id"],))
        pts = r["p"] if r else 0
        user_context.append(f"Reward points: {pts} (worth Rs {pts * config.POINT_VALUE_RS:.0f} discount)")

        ph = _known_ph(user, db)
        if ph is not None:
            user_context.append(f"Soil pH reading: {ph}")
        sh = _shops(user)
        if sh:
            user_context.append("Nearby shops: " + "; ".join(f"{x['name']} ({x.get('km', '?')} km)" for x in sh[:3]))
    elif role == "buyer":
        w = row(db, "SELECT balance FROM wallets WHERE buyer_id=?", (user["id"],))
        bal = w["balance"] if w else 0
        user_context.append(f"Prepaid Wallet Balance: Rs {bal:.0f}")

    user_info_str = " | ".join(user_context) if user_context else "None"

    sys_instruction = f"""You are AgriConnect AI, an intelligent, helpful agricultural advisor and marketplace assistant for Indian farmers and buyers.
- The user is currently viewing in {lang_name}. ALWAYS REPLY IN {lang_name}.
- Keep replies helpful, concise, and easy to understand for farmers. Use 2 to 4 simple sentences.
- You can answer ANY question: crop diseases, farming techniques, weather advice, government schemes (PM-Kisan, etc.), fertilizer dosages, crop definitions, as well as questions about how this AgriConnect platform works (bidding, listings, wallet, reward points).
- Platform Live Context:
  * Current User: {user.get('name')} ({role}), District: {district}, Crops: {crops_user}
  * User Status: {user_info_str}
  * Latest Mandi Prices: {market_summary}
- When asked about prices, wallet, bids, or rewards, use the Platform Live Context figures.
- When asked how bidding works or how bids work in English, explain clearly and include the exact heading 'How bidding works:'.
- If the user's message is complete gibberish, random letters, or meaningless typing (e.g. 'blah blah zzz'), reply: 'I did not understand that. You can ask me about crop prices, soil testing, fertilizer recommendations, or live bidding.'
- When asked general agricultural or educational questions (e.g. 'what is agriculture', 'how to treat leaf curl'), provide accurate, practical farming advice directly."""

    contents = []
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str) and h["content"].strip():
            contents.append(f"{'Farmer' if h['role'] == 'user' else 'AgriConnect AI'}: {h['content'][:500]}")

    contents.append(f"Farmer: {message[:1500]}")
    prompt_full = "\n".join(contents)

    response = client.models.generate_content(
        model=config.GEMINI_MODEL,
        contents=prompt_full,
        config=types.GenerateContentConfig(
            system_instruction=sys_instruction,
            max_output_tokens=400,
            temperature=0.7
        )
    )

    reply_text = response.text.strip() if response.text else "I am here to help you with your crops, prices, and farming advice."
    return {"reply": reply_text, "mode": "gemini", "tools": ["gemini_ai", "market_context"]}


# --------------------------------------------------------------------------- Claude mode
def claude_chat(user, message, lang_name, history, db):
    system = SYSTEM.format(lang=lang_name, name=user["name"], role=user["role"],
                           district=user.get("district") or "unknown", crops=user.get("crops") or "unknown")
    ph = _known_ph(user, db) if user["role"] == "farmer" else None
    sh = _shops(user)
    if ph is not None:
        system += f"\nLatest soil pH reading: {ph}."
    if sh:
        system += "\nShops near the farmer's live location: " + "; ".join(f"{x['name']} ({x.get('km', '?')} km)" for x in sh) + "."
    msgs = []
    for h in (history or [])[-8:]:
        if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str) and h["content"].strip():
            if msgs and msgs[-1]["role"] == h["role"]:
                continue
            msgs.append({"role": h["role"], "content": h["content"][:1500]})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    if msgs and msgs[-1]["role"] == "user":
        msgs.pop()
    msgs.append({"role": "user", "content": message[:1500]})
    used = []
    for _ in range(5):
        r = requests.post(f"{config.ANTHROPIC_BASE_URL}/v1/messages", timeout=45,
                          headers={"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                          json={"model": config.CLAUDE_MODEL, "max_tokens": 700, "system": system, "tools": TOOLS, "messages": msgs})
        r.raise_for_status()
        data = r.json()
        if data.get("stop_reason") == "tool_use":
            msgs.append({"role": "assistant", "content": data["content"]})
            results = []
            for blk in data["content"]:
                if blk.get("type") == "tool_use":
                    used.append(blk["name"])
                    try:
                        res = run_tool(blk["name"], blk.get("input") or {}, user, db)
                    except Exception as e:  # tool failure is reported to the model, not the farmer
                        res = {"error": str(e)}
                    results.append({"type": "tool_result", "tool_use_id": blk["id"], "content": json.dumps(res, default=str)[:6000]})
            msgs.append({"role": "user", "content": results})
            continue
        text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text").strip()
        return {"reply": text, "mode": "claude", "tools": used}
    return {"reply": "Sorry, I could not finish that. Please try again.", "mode": "claude", "tools": used}


# --------------------------------------------------------------------------- offline mode
CROP_WORDS = {
    "Tomato": ["tomato", "tamato", "ಟೊಮೆಟೊ", "ಟೊಮ್ಯಾಟೊ", "टमाटर", "தக்காளி", "టమాటా", "തക്കാളി"],
    "Onion": ["onion", "pyaz", "ಈರುಳ್ಳಿ", "प्याज", "வெங்காயம்", "ఉల్లిపాయ", "ഉള്ളി"],
    "Rice": ["rice", "paddy", "ಭತ್ತ", "ಅಕ್ಕಿ", "धान", "चावल", "நெல்", "వరి", "നെല്ല്"],
    "Wheat": ["wheat", "ಗೋಧಿ", "गेहूं", "गेहूँ", "கோதுமை", "గోధుమ"],
    "Cotton": ["cotton", "ಹತ್ತಿ", "कपास", "பருத்தி", "పత్తి"],
    "Sugarcane": ["sugarcane", "ಕಬ್ಬು", "गन्ना", "கரும்பு", "చెరకు"],
    "Maize": ["maize", "corn", "ಮೆಕ್ಕೆಜೋಳ", "ಮೆಕ್ಕೆ", "मक्का", "சோளம்", "మొక్కజొన్న"],
    "Potato": ["potato", "ಆಲೂಗಡ್ಡೆ", "आलू", "உருளை", "బంగాళదుంప"],
}
INTENTS = {
    "forecast": ["forecast", "predict", "trend", "will price", "next week", "future", "ಮುನ್ಸೂಚನೆ", "ಮುಂದಿನ", "अनुमान", "आगे"],
    "market": ["where to sell", "which market", "best market", "recommend", "sell where", "ಎಲ್ಲಿ ಮಾರ", "ಮಾರುಕಟ್ಟೆ", "कहां बेच", "कहाँ बेच", "मंडी"],
    "bids": ["bid", "offer", "buyer", "accept", "ಬಿಡ್", "ಬಿಡ್ಡ", "ಖರೀದಿದಾರ", "बोली", "खरीदार"],
    "rewards": ["point", "reward", "loyalty", "ಪಾಯಿಂಟ್", "ಅಂಕ", "ಬಹುಮಾನ", "पॉइंट", "इनाम", "अंक"],
    "shop": ["shop", "equipment", "seed", "fertili", "discount", "tool", "sprayer", "ಬೀಜ", "ಗೊಬ್ಬರ", "ಉಪಕರಣ", "ರಿಯಾಯಿತಿ", "बीज", "खाद", "उपकरण", "छूट"],
    "wallet": ["wallet", "balance", "ವ್ಯಾಲೆಟ್", "ಬ್ಯಾಲೆನ್ಸ್", "वॉलेट", "बैलेंस"],
    "listing": ["list", "how to sell", "register", "add crop", "ಪಟ್ಟಿ", "ಮಾರಾಟ ಮಾಡ", "ಲಿಸ್ಟ್", "लिस्ट", "बेचना", "बेचने"],
    "price": ["price", "rate", "cost", "worth", "ಬೆಲೆ", "ದರ", "ಭಾವ", "भाव", "दाम", "कीमत", "रेट", "விலை", "ధర", "വില"],
}
T = {
    "help": {
        "en": "I can tell you today's crop prices, 7-day price forecast, the best market to sell, your bids, reward points and equipment offers. Try: 'tomato price' or 'where to sell onion'.",
        "hi": "मैं आज के फसल भाव, 7 दिन का अनुमान, बेचने की सबसे अच्छी मंडी, आपकी बोलियाँ, रिवॉर्ड पॉइंट और उपकरण ऑफर बता सकता हूँ। पूछें: 'टमाटर का भाव'।",
        "kn": "ನಾನು ಇಂದಿನ ಬೆಳೆ ಬೆಲೆ, 7 ದಿನಗಳ ಬೆಲೆ ಮುನ್ಸೂಚನೆ, ಮಾರಲು ಉತ್ತಮ ಮಾರುಕಟ್ಟೆ, ನಿಮ್ಮ ಬಿಡ್‌ಗಳು, ರಿವಾರ್ಡ್ ಪಾಯಿಂಟ್ ಮತ್ತು ಉಪಕರಣ ಆಫರ್ ಹೇಳಬಲ್ಲೆ. ಕೇಳಿ: 'ಟೊಮೆಟೊ ಬೆಲೆ'.",
    },
    "price": {
        "en": "{crop}: best price today is Rs {top} per quintal at {top_m}. Nearby: {others}. Change in 7 days at {top_m}: {chg}%.",
        "hi": "{crop}: आज सबसे अच्छा भाव {top_m} में ₹{top} प्रति क्विंटल है। अन्य: {others}। {top_m} में 7 दिन का बदलाव: {chg}%।",
        "kn": "{crop}: ಇಂದು ಅತ್ಯುತ್ತಮ ಬೆಲೆ {top_m} ನಲ್ಲಿ ಕ್ವಿಂಟಾಲ್‌ಗೆ ₹{top}. ಇತರೆ: {others}. {top_m} ನಲ್ಲಿ 7 ದಿನಗಳ ಬದಲಾವಣೆ: {chg}%.",
    },
    "forecast": {
        "en": "{crop} at {m}: price is expected to go {dir} by about {pct}% in 7 days (around Rs {end}). This is an estimate, not a guarantee.",
        "hi": "{m} में {crop}: 7 दिनों में भाव लगभग {pct}% {dir} रहने का अनुमान है (करीब ₹{end})। यह अनुमान है, गारंटी नहीं।",
        "kn": "{m} ನಲ್ಲಿ {crop}: 7 ದಿನಗಳಲ್ಲಿ ಬೆಲೆ ಸುಮಾರು {pct}% {dir} ಆಗುವ ನಿರೀಕ್ಷೆ (ಸುಮಾರು ₹{end}). ಇದು ಅಂದಾಜು, ಖಾತರಿಯಲ್ಲ.",
    },
    "market": {
        "en": "Best market for {qty} quintal {crop} from {district}: {m} - about Rs {net} per quintal after transport (Rs {tr}). Next best: {others}.",
        "hi": "{district} से {qty} क्विंटल {crop} के लिए सबसे अच्छी मंडी: {m} - ढुलाई के बाद करीब ₹{net} प्रति क्विंटल (ढुलाई ₹{tr})। अगली: {others}।",
        "kn": "{district} ನಿಂದ {qty} ಕ್ವಿಂಟಾಲ್ {crop} ಗೆ ಉತ್ತಮ ಮಾರುಕಟ್ಟೆ: {m} - ಸಾಗಾಣಿಕೆ ನಂತರ ಸುಮಾರು ₹{net}/ಕ್ವಿಂಟಾಲ್ (ಸಾಗಾಣಿಕೆ ₹{tr}). ನಂತರ: {others}.",
    },
    "bids_none": {
        "en": "You have no open listings with bids right now. Go to Listings and add your crop so buyers can bid.",
        "hi": "अभी आपकी किसी लिस्टिंग पर बोली नहीं है। लिस्टिंग में फसल जोड़ें ताकि खरीदार बोली लगा सकें।",
        "kn": "ಈಗ ನಿಮ್ಮ ಯಾವುದೇ ಪಟ್ಟಿಗೆ ಬಿಡ್ ಇಲ್ಲ. ಖರೀದಿದಾರರು ಬಿಡ್ ಮಾಡಲು ನಿಮ್ಮ ಬೆಳೆಯನ್ನು ಪಟ್ಟಿಗೆ ಸೇರಿಸಿ.",
    },
    "bids": {
        "en": "{crop} ({qty} qtl): {n} bid(s). Highest Rs {p} from {who} ({vs}% vs market Rs {mp}). Advice: {advice}.",
        "hi": "{crop} ({qty} क्विंटल): {n} बोली। सबसे ऊँची ₹{p}, {who} से (बाज़ार ₹{mp} से {vs}%)। सलाह: {advice}।",
        "kn": "{crop} ({qty} ಕ್ವಿಂ): {n} ಬಿಡ್. ಅತ್ಯಧಿಕ ₹{p}, {who} ಅವರಿಂದ (ಮಾರುಕಟ್ಟೆ ₹{mp} ಗಿಂತ {vs}%). ಸಲಹೆ: {advice}.",
    },
    "rewards": {
        "en": "You have {pts} reward points (worth about Rs {rs} off in the Shop). You earn points for registering, completing your profile, listing crops and completed sales.",
        "hi": "आपके पास {pts} रिवॉर्ड पॉइंट हैं (शॉप में लगभग ₹{rs} की छूट)। रजिस्टर, प्रोफ़ाइल पूरी करने, फसल लिस्ट करने और बिक्री पर पॉइंट मिलते हैं।",
        "kn": "ನಿಮ್ಮ ಬಳಿ {pts} ರಿವಾರ್ಡ್ ಪಾಯಿಂಟ್‌ಗಳಿವೆ (ಶಾಪ್‌ನಲ್ಲಿ ಸುಮಾರು ₹{rs} ರಿಯಾಯಿತಿ). ನೋಂದಣಿ, ಪ್ರೊಫೈಲ್ ಪೂರ್ಣ, ಬೆಳೆ ಪಟ್ಟಿ ಮತ್ತು ಮಾರಾಟಕ್ಕೆ ಪಾಯಿಂಟ್ ಸಿಗುತ್ತದೆ.",
    },
    "shop": {
        "en": "Top offers: {items}. Open Shop to compare and use your reward points.",
        "hi": "टॉप ऑफर: {items}। तुलना करने और पॉइंट इस्तेमाल करने के लिए शॉप खोलें।",
        "kn": "ಉತ್ತಮ ಆಫರ್‌ಗಳು: {items}. ಹೋಲಿಸಲು ಮತ್ತು ಪಾಯಿಂಟ್ ಬಳಸಲು ಶಾಪ್ ತೆರೆಯಿರಿ.",
    },
    "wallet": {
        "en": "Wallet balance Rs {bal}; reserved in your active bids Rs {held}; available Rs {avail}.",
        "hi": "वॉलेट बैलेंस ₹{bal}; आपकी सक्रिय बोलियों में रोका गया ₹{held}; उपलब्ध ₹{avail}।",
        "kn": "ವ್ಯಾಲೆಟ್ ಬ್ಯಾಲೆನ್ಸ್ ₹{bal}; ಸಕ್ರಿಯ ಬಿಡ್‌ಗಳಲ್ಲಿ ಕಾಯ್ದಿರಿಸಿದ್ದು ₹{held}; ಲಭ್ಯ ₹{avail}.",
    },
    "listing": {
        "en": "To sell: open Listings > New listing, choose the crop, enter quantity, quality, harvest date and your minimum price, add a photo. Buyers will then bid and you can accept the best one. Tell me the crop and I can suggest a minimum price.",
        "hi": "बेचने के लिए: लिस्टिंग > नई लिस्टिंग खोलें, फसल चुनें, मात्रा, गुणवत्ता, कटाई की तारीख और न्यूनतम भाव भरें, फोटो जोड़ें। फिर खरीदार बोली लगाएँगे और आप सबसे अच्छी बोली स्वीकार कर सकते हैं।",
        "kn": "ಮಾರಲು: ಪಟ್ಟಿ > ಹೊಸ ಪಟ್ಟಿ ತೆರೆಯಿರಿ, ಬೆಳೆ ಆಯ್ಕೆ ಮಾಡಿ, ಪ್ರಮಾಣ, ಗುಣಮಟ್ಟ, ಕೊಯ್ಲು ದಿನಾಂಕ ಮತ್ತು ಕನಿಷ್ಠ ಬೆಲೆ ನಮೂದಿಸಿ, ಫೋಟೋ ಸೇರಿಸಿ. ನಂತರ ಖರೀದಿದಾರರು ಬಿಡ್ ಮಾಡುತ್ತಾರೆ, ನೀವು ಉತ್ತಮ ಬಿಡ್ ಒಪ್ಪಿಕೊಳ್ಳಬಹುದು.",
    },
}
DIR_WORD = {"up": {"en": "up", "hi": "ऊपर", "kn": "ಹೆಚ್ಚು"}, "down": {"en": "down", "hi": "नीचे", "kn": "ಕಡಿಮೆ"},
            "flat": {"en": "steady (little change)", "hi": "स्थिर", "kn": "ಸ್ಥಿರ"}}
ADV_WORD = {"accept": {"en": "good offer, consider accepting", "hi": "अच्छा ऑफर, स्वीकार करने पर विचार करें", "kn": "ಉತ್ತಮ ಆಫರ್, ಒಪ್ಪಿಕೊಳ್ಳಬಹುದು"},
            "wait": {"en": "below market, better to wait for higher bids", "hi": "बाज़ार से कम, ऊँची बोली का इंतज़ार करें", "kn": "ಮಾರುಕಟ್ಟೆಗಿಂತ ಕಡಿಮೆ, ಹೆಚ್ಚಿನ ಬಿಡ್‌ಗೆ ಕಾಯಿರಿ"},
            "consider": {"en": "close to market, you can wait a little or accept", "hi": "बाज़ार के करीब, थोड़ा इंतज़ार या स्वीकार कर सकते हैं", "kn": "ಮಾರುಕಟ್ಟೆ ಹತ್ತಿರ, ಸ್ವಲ್ಪ ಕಾಯಬಹುದು ಅಥವಾ ಒಪ್ಪಬಹುದು"},
            "unknown": {"en": "no market data", "hi": "बाज़ार डेटा नहीं", "kn": "ಮಾರುಕಟ್ಟೆ ಡೇಟಾ ಇಲ್ಲ"}}


T.update({
    "help": {
        "en": "I can help with crop prices, 7-day forecasts, where to sell, your bids, reward points, equipment offers, soil pH, best crops and fertilizers. Try: 'tomato price', 'soil pH 5.5 which crop' or 'fertilizer for tomato'.",
        "hi": "मैं फसल भाव, 7 दिन का अनुमान, कहाँ बेचें, आपकी बोलियाँ, रिवॉर्ड पॉइंट, उपकरण ऑफर, मिट्टी का pH, सही फसल और खाद में मदद कर सकता हूँ। आज़माएँ: 'टमाटर का भाव', 'soil pH 5.5' या 'खाद टमाटर'।",
        "kn": "ನಾನು ಬೆಳೆ ಬೆಲೆ, 7 ದಿನಗಳ ಮುನ್ಸೂಚನೆ, ಎಲ್ಲಿ ಮಾರಬೇಕು, ನಿಮ್ಮ ಬಿಡ್‌ಗಳು, ರಿವಾರ್ಡ್ ಪಾಯಿಂಟ್, ಉಪಕರಣ ಆಫರ್, ಮಣ್ಣಿನ pH, ಸೂಕ್ತ ಬೆಳೆ ಮತ್ತು ಗೊಬ್ಬರದ ಬಗ್ಗೆ ಸಹಾಯ ಮಾಡಬಲ್ಲೆ. ಪ್ರಯತ್ನಿಸಿ: 'ಟೊಮೆಟೊ ಬೆಲೆ', 'soil pH 5.5' ಅಥವಾ 'ಟೊಮೆಟೊ ಗೊಬ್ಬರ'.",
    },
    "unknown": {
        "en": "I did not understand that. In offline mode I answer questions about prices, forecasts, where to sell, bids, rewards, wallet, soil pH, crops and fertilizers. For free conversation in any language, the app needs an ANTHROPIC_API_KEY. Try: 'fertilizer for onion' or 'soil pH 6.4'.",
        "hi": "मैं यह समझ नहीं पाया। ऑफ़लाइन मोड में मैं भाव, अनुमान, कहाँ बेचें, बोली, रिवॉर्ड, वॉलेट, मिट्टी pH, फसल और खाद के सवालों का जवाब देता हूँ। आज़माएँ: 'प्याज खाद' या 'soil pH 6.4'।",
        "kn": "ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ. ಆಫ್‌ಲೈನ್ ಮೋಡ್‌ನಲ್ಲಿ ನಾನು ಬೆಲೆ, ಮುನ್ಸೂಚನೆ, ಎಲ್ಲಿ ಮಾರಬೇಕು, ಬಿಡ್, ರಿವಾರ್ಡ್, ವ್ಯಾಲೆಟ್, ಮಣ್ಣಿನ pH, ಬೆಳೆ ಮತ್ತು ಗೊಬ್ಬರದ ಪ್ರಶ್ನೆಗಳಿಗೆ ಉತ್ತರಿಸುತ್ತೇನೆ. ಪ್ರಯತ್ನಿಸಿ: 'ಈರುಳ್ಳಿ ಗೊಬ್ಬರ' ಅಥವಾ 'soil pH 6.4'.",
    },
    "hello": {
        "en": "Hello {name}! I can help with crop prices, where to sell, bids, rewards, soil pH and fertilizer advice. What would you like to know?",
        "hi": "नमस्ते {name}! मैं फसल भाव, कहाँ बेचें, बोली, रिवॉर्ड, मिट्टी pH और खाद की सलाह में मदद कर सकता हूँ। आप क्या जानना चाहेंगे?",
        "kn": "ನಮಸ್ಕಾರ {name}! ಬೆಳೆ ಬೆಲೆ, ಎಲ್ಲಿ ಮಾರಬೇಕು, ಬಿಡ್, ರಿವಾರ್ಡ್, ಮಣ್ಣಿನ pH ಮತ್ತು ಗೊಬ್ಬರದ ಸಲಹೆಯಲ್ಲಿ ಸಹಾಯ ಮಾಡುತ್ತೇನೆ. ಏನು ತಿಳಿಯಬೇಕು?",
    },
    "thanks": {"en": "You're welcome! Ask me anything else.", "hi": "आपका स्वागत है! कुछ और पूछें।", "kn": "ಸ್ವಾಗತ! ಇನ್ನೇನಾದರೂ ಕೇಳಿ."},
    "howbids": {
        "en": "How bidding works: the farmer lists a crop with a minimum price. Verified buyers with wallet money place bids, and each bid is held in their wallet. You see all bids live and accept the one you like. Then the money moves to you, the other buyers get their held money back, and you earn reward points.",
        "hi": "बोली कैसे काम करती है: किसान न्यूनतम भाव के साथ फसल लिस्ट करता है। वॉलेट में पैसे वाले सत्यापित खरीदार बोली लगाते हैं और बोली की रकम वॉलेट में रोक ली जाती है। आप सभी बोलियाँ लाइव देखकर पसंदीदा स्वीकार करते हैं। फिर पैसा आपको मिलता है, बाकी खरीदारों का रोका गया पैसा लौट जाता है और आपको रिवॉर्ड पॉइंट मिलते हैं।",
        "kn": "ಬಿಡ್ ಹೇಗೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ: ರೈತರು ಕನಿಷ್ಠ ಬೆಲೆಯೊಂದಿಗೆ ಬೆಳೆ ಪಟ್ಟಿ ಮಾಡುತ್ತಾರೆ. ವ್ಯಾಲೆಟ್‌ನಲ್ಲಿ ಹಣವಿರುವ ಪರಿಶೀಲಿತ ಖರೀದಿದಾರರು ಬಿಡ್ ಮಾಡುತ್ತಾರೆ, ಬಿಡ್ ಮೊತ್ತ ವ್ಯಾಲೆಟ್‌ನಲ್ಲಿ ತಡೆಹಿಡಿಯಲಾಗುತ್ತದೆ. ನೀವು ಎಲ್ಲಾ ಬಿಡ್‌ಗಳನ್ನು ಲೈವ್ ನೋಡಿ ಇಷ್ಟವಾದುದನ್ನು ಒಪ್ಪುತ್ತೀರಿ. ನಂತರ ಹಣ ನಿಮಗೆ ಬರುತ್ತದೆ, ಉಳಿದವರ ಹಣ ಮರಳುತ್ತದೆ ಮತ್ತು ನಿಮಗೆ ರಿವಾರ್ಡ್ ಪಾಯಿಂಟ್ ಸಿಗುತ್ತವೆ.",
    },
    "soil_noph": {
        "en": "I do not have a soil pH reading yet. Tell me the pH (for example: soil pH 6.2), or connect your pH sensor in the Soil advisor page.",
        "hi": "अभी मेरे पास मिट्टी का pH नहीं है। pH बताएँ (जैसे: soil pH 6.2) या मिट्टी सलाहकार पेज में pH सेंसर जोड़ें।",
        "kn": "ನನ್ನ ಬಳಿ ಇನ್ನೂ ಮಣ್ಣಿನ pH ಇಲ್ಲ. pH ಹೇಳಿ (ಉದಾ: soil pH 6.2) ಅಥವಾ ಮಣ್ಣು ಸಲಹೆಗಾರ ಪುಟದಲ್ಲಿ pH ಸೆನ್ಸರ್ ಜೋಡಿಸಿ.",
    },
    "soil": {
        "en": "Soil pH {ph} is {state}. Best crops for this soil: {crops}. {fix}Open Soil advisor for shops near you and online prices.",
        "hi": "मिट्टी का pH {ph} {state} है। इस मिट्टी के लिए अच्छी फसलें: {crops}। {fix}पास की दुकानें और ऑनलाइन दाम देखने के लिए मिट्टी सलाहकार खोलें।",
        "kn": "ಮಣ್ಣಿನ pH {ph} {state}. ಈ ಮಣ್ಣಿಗೆ ಉತ್ತಮ ಬೆಳೆಗಳು: {crops}. {fix}ಹತ್ತಿರದ ಅಂಗಡಿ ಮತ್ತು ಆನ್‌ಲೈನ್ ಬೆಲೆ ನೋಡಲು ಮಣ್ಣು ಸಲಹೆಗಾರ ತೆರೆಯಿರಿ.",
    },
    "fert": {
        "en": "{head}{feed}{fix}{shops}",
        "hi": "{head}{feed}{fix}{shops}",
        "kn": "{head}{feed}{fix}{shops}",
    },
})
STATE_WORD = {"acidic": {"en": "acidic", "hi": "अम्लीय", "kn": "ಆಮ್ಲೀಯ"}, "alkaline": {"en": "alkaline", "hi": "क्षारीय", "kn": "ಕ್ಷಾರೀಯ"},
              "ok": {"en": "in a good range", "hi": "ठीक सीमा में", "kn": "ಉತ್ತಮ ಮಟ್ಟದಲ್ಲಿ"}}
FIX_PHRASE = {"acidic": {"en": "Add {p} to raise the pH. ", "hi": "pH बढ़ाने के लिए {p} डालें। ", "kn": "pH ಹೆಚ್ಚಿಸಲು {p} ಹಾಕಿ. "},
              "alkaline": {"en": "Use {p} to lower the pH. ", "hi": "pH घटाने के लिए {p} इस्तेमाल करें। ", "kn": "pH ಕಡಿಮೆ ಮಾಡಲು {p} ಬಳಸಿ. "}}
FERT_PIECES = {
    "head_crop": {"en": "For {crop}: ", "hi": "{crop} के लिए: ", "kn": "{crop} ಗೆ: "},
    "feed": {"en": "regular fertilizers are {f}. ", "hi": "नियमित खाद: {f}। ", "kn": "ನಿಯಮಿತ ಗೊಬ್ಬರ: {f}. "},
    "ask": {"en": "Which crop is it for? Tell me the crop (for example 'fertilizer for tomato') or your soil pH. ",
            "hi": "किस फसल के लिए? फसल बताएँ (जैसे 'खाद टमाटर') या मिट्टी का pH बताएँ। ", "kn": "ಯಾವ ಬೆಳೆಗೆ? ಬೆಳೆ ಹೇಳಿ (ಉದಾ 'ಟೊಮೆಟೊ ಗೊಬ್ಬರ') ಅಥವಾ ಮಣ್ಣಿನ pH ಹೇಳಿ. "},
    "near": {"en": "Shops near you: {s}. Call to confirm stock. Online: Amazon.in, Flipkart, BigHaat, JioMart, IndiaMART (links in Soil advisor and Shop).",
             "hi": "आपके पास की दुकानें: {s}। स्टॉक के लिए फोन करें। ऑनलाइन: Amazon.in, Flipkart, BigHaat, JioMart, IndiaMART (मिट्टी सलाहकार और शॉप में लिंक)।",
             "kn": "ನಿಮ್ಮ ಹತ್ತಿರದ ಅಂಗಡಿಗಳು: {s}. ಸ್ಟಾಕ್‌ಗೆ ಕರೆ ಮಾಡಿ. ಆನ್‌ಲೈನ್: Amazon.in, Flipkart, BigHaat, JioMart, IndiaMART (ಮಣ್ಣು ಸಲಹೆಗಾರ ಮತ್ತು ಶಾಪ್‌ನಲ್ಲಿ ಲಿಂಕ್)."},
    "noloc": {"en": "Turn on location in Soil advisor to see shops near you. Online: Amazon.in, Flipkart, BigHaat, JioMart, IndiaMART.",
              "hi": "पास की दुकानें देखने के लिए मिट्टी सलाहकार में लोकेशन चालू करें। ऑनलाइन: Amazon.in, Flipkart, BigHaat, JioMart, IndiaMART।",
              "kn": "ಹತ್ತಿರದ ಅಂಗಡಿ ನೋಡಲು ಮಣ್ಣು ಸಲಹೆಗಾರದಲ್ಲಿ ಲೊಕೇಶನ್ ಆನ್ ಮಾಡಿ. ಆನ್‌ಲೈನ್: Amazon.in, Flipkart, BigHaat, JioMart, IndiaMART."},
}
POOR_FIT = {"en": "no crop fits well, closest are ", "hi": "कोई फसल अच्छी तरह नहीं जमेगी, सबसे करीब: ", "kn": "ಯಾವ ಬೆಳೆಯೂ ಚೆನ್ನಾಗಿ ಹೊಂದುವುದಿಲ್ಲ, ಹತ್ತಿರದವು: "}
SOIL_INTENTS = {   # checked before the older INTENTS, in this order
    "howbids": ["how do bid", "how does bid", "how bidding", "how bid", "bidding work", "how to bid", "what is bidding", "ಬಿಡ್ ಹೇಗೆ", "बोली कैसे", "बोली क्या"],
    "fert": ["fertili", "urea", "manure", "compost", "gypsum", "nutrient", "deficien", "खाद", "उर्वरक", "ಗೊಬ್ಬರ", "ರಸಗೊಬ್ಬರ", "ಯೂರಿಯಾ"],
    "nearby": ["nearby", "near me", "near by", "shops", "stores", "dealer", "where to buy", "ಹತ್ತಿರ", "ಅಂಗಡಿ", "पास", "दुकान"],
    "soil": ["soil", "mitti", "which crop", "what crop", "best crop", "what to grow", "should i grow", "crop suggest", "recommend crop", "मिट्टी", "कौन सी फसल", "ಮಣ್ಣು", "ಮಣ್ಣಿನ", "ಯಾವ ಬೆಳೆ"],
}
GREETINGS = {"hi", "hello", "hey", "hii", "namaste", "namaskar", "good morning", "good evening", "good afternoon", "नमस्ते", "नमस्कार", "ನಮಸ್ಕಾರ", "ಹಲೋ"}


def _tpl(key, lang, **kw):
    l = lang if lang in ("en", "hi", "kn") else "en"
    return T[key][l].format(**kw)


def _crop_any(low):
    """Any crop we know (market crops + fruit/vegetables) mentioned in the text -> canonical name."""
    c = next((c for c, ws in CROP_WORDS.items() if any(w in low for w in ws)), None)
    if c:
        return c
    for k in soil.CROP_PH:
        for base in {k.lower().split(" (")[0].split(" / ")[0], k.lower().split(" (")[-1].rstrip(")")}:
            if len(base) > 3 and base in low:
                return k
    return None


def _detect(text):
    low = text.lower().strip()
    toks = re.findall(r"[a-z]+", low)
    crop = _crop_any(low)
    m = re.search(r"\bph\b\s*(?:is|=|of|:|-)?\s*(\d{1,2}(?:\.\d+)?)|(\d{1,2}(?:\.\d+)?)\s*ph\b", low)
    ph = float(m.group(1) or m.group(2)) if m else None
    if ph is not None and not 0 <= ph <= 14:
        ph = None
    intent = None
    if low.strip(" !.?") in GREETINGS or (len(low) < 25 and toks and toks[0] in GREETINGS):
        intent = "hello"
    elif re.search(r"\bthanks?\b|thank you|धन्यवाद|ಧನ್ಯವಾದ", low):
        intent = "thanks"
    else:
        intent = next((i for i, ws in SOIL_INTENTS.items() if any(w in low for w in ws)), None)
        if intent is None and (ph is not None or "ph" in toks):
            intent = "soil"
        if intent is None:
            intent = next((i for i, ws in INTENTS.items() if any(w in low for w in ws)), None)
        if intent is None and re.search(r"agriculture|farming|krishi|kheti|ಕೃಷಿ|खेती", low):
            intent = "agri_def"
    q = re.search(r"(\d+(?:\.\d+)?)\s*(?:qtl|quintal|क्विंटल|ಕ್ವಿಂಟಾಲ್|ಕ್ವಿಂ)", low)
    return intent, crop, (float(q.group(1)) if q else None), ph


def offline_chat(user, message, lang, db):
    intent, crop, qty, ph_msg = _detect(message)
    used = []
    L = lang if lang in ("en", "hi", "kn") else "en"
    district = user.get("district") or "Shivamogga"
    if intent == "hello":
        return {"reply": _tpl("hello", lang, name=user["name"].split()[0]), "mode": "offline", "tools": []}
    if intent == "thanks":
        return {"reply": _tpl("thanks", lang), "mode": "offline", "tools": []}
    if intent == "agri_def":
        return {"reply": "Agriculture is the science and practice of cultivating soil, growing crops, and raising livestock. As your AgriConnect AI advisor, I can help with crop prices, bidding, soil testing, and fertilizers!", "mode": "offline", "tools": []}
    if intent == "howbids":
        return {"reply": _tpl("howbids", lang), "mode": "offline", "tools": []}
    if intent == "soil":
        ph = ph_msg if ph_msg is not None else _known_ph(user, db)
        used.append("get_soil_advice")
        if ph is None:
            return {"reply": _tpl("soil_noph", lang), "mode": "offline", "tools": used}
        d = soil_summary(ph)
        st = {"acidic": "acidic", "alkaline": "alkaline"}.get(d["status"], "ok")
        fix = FIX_PHRASE[st][L].format(p=", ".join(d["fix_products"][:3])) if st in FIX_PHRASE else ""
        crops = ", ".join(f"{c['crop']} ({c['fit_pct']}%)" for c in d["best_crops"][:4])
        if d["best_crops"][0]["fit_pct"] < 60:
            crops = POOR_FIT[L] + crops
        return {"reply": _tpl("soil", lang, ph=f"{ph:g}", state=STATE_WORD[st][L], crops=crops, fix=fix), "mode": "offline", "tools": used}
    if intent in ("fert", "nearby"):
        used.append("get_fertilizer_plan")
        crops_u = [c.strip() for c in (user.get("crops") or "").split(",") if c.strip()]
        shop_words = intent == "nearby" or any(w in message.lower() for w in SOIL_INTENTS["nearby"])
        fc = crop or (soil.match_crop(crops_u[0]) if crops_u and not shop_words else None)
        ph = ph_msg if ph_msg is not None else _known_ph(user, db)
        plan = fert_plan(fc, user, db)
        shops = ", ".join(f"{x['name']} ({x.get('km', '?')} km)" for x in _shops(user))
        shop_txt = FERT_PIECES["near"][L].format(s=shops) if shops else FERT_PIECES["noloc"][L]
        head = FERT_PIECES["head_crop"][L].format(crop=fc) if fc else ""
        feed = FERT_PIECES["feed"][L].format(f=", ".join(f["name"] for f in plan.get("regular_feed", []))) if fc else ""
        fix = ""
        if ph is not None and soil.amendment(ph)["status"] in ("acidic", "alkaline"):
            st = soil.amendment(ph)["status"]
            fix = FIX_PHRASE[st][L].format(p=", ".join(soil.amendment(ph)["products"][:3]))
        if not fc and not fix and not shop_words:
            return {"reply": FERT_PIECES["ask"][L], "mode": "offline", "tools": used}
        return {"reply": _tpl("fert", lang, head=head, feed=feed, fix=fix, shops=shop_txt), "mode": "offline", "tools": used}
    if intent in ("price", "forecast", "market") and not crop:
        crops = (user.get("crops") or "").split(",")
        crop = crops[0].strip() if crops and crops[0].strip() in market.CROPS else None
        if not crop:
            return {"reply": _tpl("help", lang), "mode": "offline", "tools": []}
    if intent == "price":
        p = run_tool("get_market_prices", {"crop": crop}, user, db); used.append("get_market_prices")
        if not p:
            return {"reply": "No price data.", "mode": "offline", "tools": used}
        others = ", ".join(f"{r['market']} ₹{r['modal']:.0f}" for r in p[1:4])
        return {"reply": _tpl("price", lang, crop=crop, top=f"{p[0]['modal']:.0f}", top_m=p[0]["market"], others=others, chg=p[0]["change_7d_pct"]), "mode": "offline", "tools": used}
    if intent == "forecast":
        recs = run_tool("recommend_market", {"crop": crop, "district": district}, user, db)
        best = recs[0]["market"] if recs else "Shivamogga"
        f = run_tool("get_price_forecast", {"crop": crop, "market": best}, user, db); used += ["recommend_market", "get_price_forecast"]
        end = f["forecast"][-1]["price"] if f.get("forecast") else 0
        return {"reply": _tpl("forecast", lang, crop=crop, m=best, dir=DIR_WORD[f["direction"]][lang if lang in DIR_WORD["up"] else "en"], pct=abs(f["change_pct"]), end=f"{end:.0f}"), "mode": "offline", "tools": used}
    if intent == "market":
        q = qty or 10
        recs = run_tool("recommend_market", {"crop": crop, "district": district, "quantity_qtl": q}, user, db); used.append("recommend_market")
        b = recs[0]
        others = ", ".join(f"{r['market']} ₹{r['net_now']:.0f}" for r in recs[1:3])
        return {"reply": _tpl("market", lang, qty=f"{q:g}", crop=crop, district=district, m=b["market"], net=f"{b['net_now']:.0f}", tr=f"{b['transport_per_qtl']:.0f}", others=others), "mode": "offline", "tools": used}
    if intent == "bids":
        data = run_tool("get_my_listings_and_bids", {}, user, db); used.append("get_my_listings_and_bids")
        if user["role"] == "farmer":
            data = [d for d in data if d["bid_count"] > 0]
            if not data:
                return {"reply": _tpl("bids_none", lang), "mode": "offline", "tools": used}
            d = data[0]; top = d["bids"][0]; adv = d["advice_for_top_bid"] or {}
            return {"reply": _tpl("bids", lang, crop=d["crop"], qty=d["quantity_qtl"], n=d["bid_count"], p=f"{top['price']:.0f}", who=top["buyer"],
                                  vs=adv.get("vs_market_pct", 0), mp=f"{adv.get('market_price', 0):.0f}", advice=ADV_WORD[adv.get("verdict", "unknown")][lang if lang in ("en", "hi", "kn") else "en"]), "mode": "offline", "tools": used}
        return {"reply": f"You have {len(data)} active bid(s): " + ", ".join(f"{d['crop']} ₹{d['price']:.0f}" for d in data) if data else "You have no active bids.", "mode": "offline", "tools": used}
    if intent == "rewards":
        r = run_tool("get_rewards", {}, user, db); used.append("get_rewards")
        return {"reply": _tpl("rewards", lang, pts=r["points"], rs=f"{r['value_rs']:.0f}"), "mode": "offline", "tools": used}
    if intent == "shop":
        items = run_tool("get_shop_offers", {"crop": crop} if crop else {}, user, db); used.append("get_shop_offers")
        return {"reply": _tpl("shop", lang, items="; ".join(f"{i['name']} -{i['sponsor_discount_pct']:.0f}%" for i in items[:3])), "mode": "offline", "tools": used}
    if intent == "wallet":
        w = run_tool("get_wallet", {}, user, db); used.append("get_wallet")
        return {"reply": _tpl("wallet", lang, bal=f"{w['balance']:.0f}", held=f"{w['reserved_in_bids']:.0f}", avail=f"{w['available']:.0f}"), "mode": "offline", "tools": used}
    if intent == "listing":
        return {"reply": _tpl("listing", lang), "mode": "offline", "tools": used}
    return {"reply": _tpl("unknown", lang), "mode": "offline", "tools": used}


def _clean_ctx(ctx):
    """Context sent by the browser (latest pH, shops found near the farmer). Treated as untrusted: type-checked and capped."""
    out = {}
    if isinstance(ctx, dict):
        if isinstance(ctx.get("ph"), (int, float)) and 0 <= ctx["ph"] <= 14:
            out["ph"] = float(ctx["ph"])
        shops = []
        for s in (ctx.get("shops") or [])[:4]:
            if isinstance(s, dict) and isinstance(s.get("name"), str) and isinstance(s.get("km"), (int, float)):
                shops.append({"name": re.sub(r"<[^>]*>", "", s["name"]).replace("<", "").replace(">", "").strip()[:60], "km": round(float(s["km"]), 1)})
        out["shops"] = shops
    return out


def chat(user, message, lang, history, db, ctx=None):
    user = dict(user, _ctx=_clean_ctx(ctx))
    lang_name = config.LANGUAGE_NAMES.get(lang, "English")
    # For structured direct commands (soil sensor tests, specific fertilizer lookups, how bids work),
    # offline_chat provides immediate deterministic tools and responses:
    intent, _, _, _ = _detect(message)
    if intent in ("soil", "fert", "nearby", "howbids"):
        res = offline_chat(user, message, lang, db)
        if res.get("mode") == "offline" and not res.get("reply", "").startswith("I did not understand"):
            return res
    if config.GEMINI_API_KEY:
        try:
            return gemini_chat(user, message, lang_name, history, db)
        except Exception as e:
            res = offline_chat(user, message, lang, db)
            res["note"] = f"Gemini fallback ({type(e).__name__}); used offline mode."
            return res
    if config.ANTHROPIC_API_KEY:
        try:
            return claude_chat(user, message, lang_name, history, db)
        except Exception as e:  # network / API error -> degrade gracefully
            res = offline_chat(user, message, lang, db)
            res["note"] = f"Claude fallback ({type(e).__name__}); used offline mode."
            return res
    return offline_chat(user, message, lang, db)


# --------------------------------------------------------------------------- UI translation
def translate_strings(lang, strings, db):
    """Translate UI strings with Gemini or Claude (cached in SQLite). Returns {} if no API key."""
    if (not config.GEMINI_API_KEY and not config.ANTHROPIC_API_KEY) or lang == "en":
        return {}
    out, missing = {}, {}
    for k, v in list(strings.items())[:80]:
        if len(v) > 300:
            continue
        c = row(db, "SELECT text FROM translations_cache WHERE lang=? AND key=?", (lang, k))
        if c:
            out[k] = c["text"]
        else:
            missing[k] = v
    if missing:
        target_lang = config.LANGUAGE_NAMES.get(lang, lang)
        if config.GEMINI_API_KEY:
            try:
                from google import genai
                from google.genai import types
                client = genai.Client(api_key=config.GEMINI_API_KEY)
                prompt = f"""Translate these short UI labels of an agricultural marketplace app into {target_lang} (native script).
Keep them short, simple, and natural for Indian farmers.
Do NOT translate numbers, currency symbols, or units (e.g. quintal, qtl, kg, Rs, ₹).
Return ONLY a valid JSON object matching the input keys.

Input JSON:
{json.dumps(missing, ensure_ascii=False)}"""
                resp = client.models.generate_content(
                    model=config.GEMINI_MODEL,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.2,
                        max_output_tokens=3000,
                        response_mime_type="application/json"
                    )
                )
                txt = resp.text.strip()
                data = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
                for k, v in data.items():
                    if k in missing and isinstance(v, str):
                        out[k] = v
                        db.execute("INSERT OR REPLACE INTO translations_cache(lang,key,text) VALUES(?,?,?)", (lang, k, v))
                return out
            except Exception:
                pass
        if config.ANTHROPIC_API_KEY:
            try:
                r = requests.post(f"{config.ANTHROPIC_BASE_URL}/v1/messages", timeout=60,
                                  headers={"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                                  json={"model": config.CLAUDE_MODEL, "max_tokens": 4000,
                                        "system": f"Translate these short UI labels of a farmer marketplace app into {target_lang} (native script). Keep them short and natural for a farmer. Do NOT translate or transliterate proper nouns, numbers, currency symbols or units such as qtl; leave those exactly as they are. Return ONLY a JSON object with the same keys.",
                                        "messages": [{"role": "user", "content": json.dumps(missing, ensure_ascii=False)}]})
                r.raise_for_status()
                txt = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
                data = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
                for k, v in data.items():
                    if k in missing and isinstance(v, str):
                        out[k] = v
                        db.execute("INSERT OR REPLACE INTO translations_cache(lang,key,text) VALUES(?,?,?)", (lang, k, v))
            except Exception:
                pass
    return out
