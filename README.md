# AgriConnect AI – Farmer-to-Market Direct Trading & Bidding Platform

Working prototype for the JNNCE hackathon problem statement (Agriculture). Farmers register free with mobile OTP, list
produce, receive live bids from buyers with prepaid wallets, accept the best bid, and earn reward points that unlock
sponsored-discount farm equipment. An AI agent, price forecasts and a 22-language UI with voice support the farmer.

## Features
Free OTP farmer registration + dashboard | buyer registration + prepaid wallet with sandbox payments | listings & search |
live bidding (SSE) with reserved funds | accept/reject, transactions, receipts | AI assistant (text + voice) |
rewards & points | equipment marketplace (sponsor discounts, compare, buy with points) | AI price forecast & best-market
recommendation | admin dashboard | multilingual UI (22 scheduled languages + English).

## Run
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional; defaults work for a demo
python backend/app.py           # seeds demo data on first run -> http://localhost:5000
```
Demo logins (dev only): farmer mobile `9000000001` (OTP shown on screen), buyer `9100000001` / `buyer123`, admin `admin` / `admin123`.
The login page has one-click demo buttons.

## Demo script (what the evaluators asked to see)
1. Register a new farmer free (mobile + OTP) -> 105 welcome points.  2. List a crop (AI suggests a minimum price).
3. Log in as 2-3 buyers (other browser windows); top up wallet via sandbox; bid -> bids appear live on the farmer screen.
4. Farmer accepts the best bid -> wallet debited, losers' funds released, receipt created, points added.
5. Show market dashboard, assistant, shop (points + sponsor discount), a language switch, and admin.

## Architecture
`backend/` Flask + SQLite (`schema.sql`), JWT auth, SSE hub (`events.py`), market ML (`market.py`: ridge regression on lagged prices +
seasonality, 7-day forecast, net-of-transport market recommendation), agent (`agent.py`). `frontend/` dependency-free vanilla-JS SPA.
Wallet: available = balance - sum of active bids; funds reserved on bid, released on outbid/withdraw/reject; debited on accept.

## Soil & Crop Advisor
* **Consent first:** when a farmer logs in the app asks "Use your location?"; only after *Allow* does the browser's own permission prompt appear.
  Position is then tracked live (browser GPS) and used to find nearby farm-supply shops (OpenStreetMap) as the farmer moves. Not stored in the DB.
* **pH sensor** (ESP32 -> `/api/sensor/ingest`, or typed) is polled every 8 s: best crops for that pH with today's mandi price, soil fixes and fertilizers.
* **Photo check:** upload a photo of a crop, fruit or vegetable. The app identifies the crop and any visible problem and builds a fertilizer plan
  (fix for the problem + the crop's regular feed + soil-pH fixes), then lists **nearby shops** and **online shops** (Amazon.in, Flipkart, BigHaat, JioMart,
  IndiaMART). With `SERPAPI_KEY` set it also shows **live prices** from Google Shopping listings.
* **Which model identifies the photo, in order:** (1) **your trained model** - `ml/train_crop_classifier.py` trains a MobileNetV2 on your dataset and writes
  `backend/models/crop_model.tflite` + `labels.json`; see `ml/README.md`. (2) **Claude vision** (`ANTHROPIC_API_KEY`). (3) a colour heuristic that cannot
  identify the crop (the farmer picks the crop from a list). **This repo ships no trained model or dataset**; training needs your data and TensorFlow.
* ESP32 code: `docs/esp32_ph_sensor.ino`. GPS needs https or `http://localhost`. pH ranges are general guidance, not a soil test.

## AI modes
* **Offline (default):** keyword intents with templates in English/Hindi/Kannada, price tools run locally.
* **Claude (`ANTHROPIC_API_KEY` set):** tool-use agent that replies in the farmer's language, plus automatic translation of the whole UI
  for every language without hand-written strings (cached). Falls back to offline on any API error.

## Tests
```bash
python tests/test_flow.py            # backend end-to-end (5 tests)
python tests/test_claude_mode.py     # Claude path against a local fake API (3 tests)
python tests/test_soil.py            # soil advisor, sensor API, trained-model hook (stub)
# browser tests need: pip install playwright  (and a Chrome/Chromium)
AGRI_DB=/tmp/e2e.db PORT=5055 python backend/app.py &  BASE=http://127.0.0.1:5055 python tests/e2e_ui.py
```

## Honest limitations
* Market data is **synthetic** (see `data/README.md`); import real Agmarknet data for real forecasts. Shown MAPE is optimistic.
* Payment gateway is a **simulation**; no real money moves. OTP is shown on screen in demo mode (no SMS).
* UI strings are hand-written for 8 languages (en, hi, kn, ta, te, ml, mr, bn) and need native-speaker review; other languages need `ANTHROPIC_API_KEY`, else English.
* Claude integration is tested against a fake API only; it has not been run against the live API. Offline agent: en/hi/kn.
* Forecasting uses a small pure-Python ridge regression (no numpy/scikit-learn needed, so it runs on locked-down PCs).
* Live updates use SSE, not Socket.IO. Voice depends on browser Web Speech API support per language.
* Equipment sponsors/products are fictional. Demo passwords are for development only; change `JWT_SECRET` and disable `DEMO_MODE` for any real deployment.
* Screenshots are in `docs/screenshots/`; the demo video for submission still needs to be recorded.

## Update: professional UI, chatbot and shop links

- **Design**: new landing page (hero with sign-in card, features, how it works), refined theme, and a sidebar layout on desktop (top tabs on mobile).
- **Chatbot**: now understands greetings, "how do bids work", soil pH, best crop, fertilizer plans and nearby shops, in English, Hindi and Kannada, with or without an API key.
- **Shop links**: each product has a Google Shopping link (works everywhere) plus Amazon, Flipkart, BigHaat, JioMart and IndiaMART search links. If Amazon is blocked on your network (ERR_CONNECTION_CLOSED), use the Google Shopping link or set `AMAZON_DOMAIN` in `.env`.
- **Running tests**: run each file separately, e.g. `python -m unittest tests/test_flow.py`, because `test_claude_mode.py` sets an API key for its process.

## Shop search and API keys

The Shop page has a **Search any product online** box. With `SERPAPI_KEY` set it shows live listings (Amazon, Flipkart, BigHaat, ...) with the shop's own price and a "Buy" link that opens the shop. Without it, it shows search links for each shop.

Put keys in `.env` (never commit it), then restart the server:

    ANTHROPIC_API_KEY=your-key     # AI assistant in Claude mode
    SERPAPI_KEY=your-key           # live shop listings (serpapi.com, asks for phone verification)
    SERPER_KEY=your-key            # OR serper.dev instead of SerpAPI (Google sign-in, free credits, no phone OTP)
