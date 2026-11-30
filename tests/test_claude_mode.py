"""Tests the Claude integration paths against tests/fake_anthropic.py (not the real API).

    python tests/test_claude_mode.py
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import HTTPServer

sys.path.insert(0, os.path.dirname(__file__))
import fake_anthropic  # noqa: E402

srv = HTTPServer(("127.0.0.1", 0), fake_anthropic.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]

tmp = tempfile.mkdtemp()
os.environ.update(AGRI_DB=os.path.join(tmp, "t.db"), UPLOAD_DIR=os.path.join(tmp, "u"), ANTHROPIC_API_KEY="test-key",
                  ANTHROPIC_BASE_URL=f"http://127.0.0.1:{port}", SERPAPI_KEY="serp-test", SERPAPI_URL=f"http://127.0.0.1:{port}/serp", DEMO_MODE="1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import seed  # noqa: E402
seed.seed(reset=True)
import app as appmod  # noqa: E402

c = appmod.app.test_client()


def token():
    o = c.post("/api/auth/farmer/otp", json={"mobile": "9000000001"}).get_json()
    return c.post("/api/auth/farmer/verify", json={"mobile": "9000000001", "otp": o["demo_otp"]}).get_json()["token"]


class ClaudeMode(unittest.TestCase):
    def test_agent_tool_loop_and_language_prompt(self):
        t = token()
        r = c.post("/api/agent/chat", headers={"Authorization": f"Bearer {t}"}, json={"message": "ಟೊಮೆಟೊ ಬೆಲೆ?", "language": "gu"}).get_json()
        self.assertEqual(r["mode"], "claude")
        self.assertTrue(r["reply"].startswith("FAKE-CLAUDE: best "), r)
        self.assertEqual(r["tools"], ["get_market_prices"])
        calls = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/"))
        first, second = calls[-2], calls[-1]
        self.assertIn("Reply ONLY in Gujarati", first["system"])
        self.assertIn("get_market_prices", first["tools"])
        self.assertTrue(second["last_is_tool_result"])                     # tool result was sent back to the model
        self.assertEqual(first["model"], "claude-haiku-5-5")

    def test_soil_tools_and_context_reach_claude(self):
        t = token(); h = {"Authorization": f"Bearer {t}"}
        with appmod.app.app_context():
            db = appmod.get_db()
            user = dict(appmod.row(db, "SELECT * FROM users WHERE mobile='9000000001'"), _ctx={"ph": 5.0, "shops": [{"name": "Raitha Seva", "km": 2.0}]})
            r = appmod.agent.run_tool("get_fertilizer_plan", {"crop": "tomato"}, user, db)
            self.assertEqual(r["crop"], "Tomato"); self.assertEqual(r["nearby_shops"][0]["name"], "Raitha Seva"); self.assertEqual(r["soil_fix"]["status"], "acidic")
            self.assertIn("Agricultural lime", r["soil_fix"]["products"])
            self.assertEqual(appmod.agent.run_tool("get_soil_advice", {}, user, db)["ph"], 5.0)
        c.post("/api/agent/chat", headers=h, json={"message": "hello", "language": "en", "context": {"ph": 5.5, "shops": [{"name": "Raitha Seva", "km": 2}]}})
        calls = [x for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/")) if "system" in x]
        self.assertIn("Latest soil pH reading: 5.5", calls[-1]["system_tail"]); self.assertIn("Raitha Seva (2.0 km)", calls[-1]["system_tail"])
        self.assertIn("get_soil_advice", calls[-1]["tools"]); self.assertIn("get_fertilizer_plan", calls[-1]["tools"])

    def test_api_failure_falls_back_to_offline(self):
        t = token()
        old = appmod.config.ANTHROPIC_BASE_URL
        appmod.config.ANTHROPIC_BASE_URL = "http://127.0.0.1:1"          # nothing listens here
        try:
            r = c.post("/api/agent/chat", headers={"Authorization": f"Bearer {t}"}, json={"message": "tomato price", "language": "en"}).get_json()
        finally:
            appmod.config.ANTHROPIC_BASE_URL = old
        self.assertEqual(r["mode"], "offline")
        self.assertIn("Tomato", r["reply"])
        self.assertIn("note", r)

    def test_translation_and_cache(self):
        t = token()
        h = {"Authorization": f"Bearer {t}"}
        body = {"lang": "gu", "strings": {"Recommended for your crops": "Recommended for your crops", "dashboard": "Dashboard"}}
        a = c.post("/api/i18n/translate", headers=h, json=body).get_json()
        self.assertEqual(a["strings"]["dashboard"], "«Gujarati» Dashboard")
        n_before = len(json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/")))
        b = c.post("/api/i18n/translate", headers=h, json=body).get_json()
        n_after = len(json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/")))
        self.assertEqual(a["strings"], b["strings"])
        self.assertEqual(n_before, n_after, "second request must be served from the SQLite cache")


    def test_photo_claude_vision_identifies_crop_and_plans_fertilizer(self):
        t = token()
        r = c.post("/api/advisor/leaf", headers={"Authorization": f"Bearer {t}"}, json={"image": "data:image/jpeg;base64,/9j/AAAA", "ratios": {}, "ph": 5.0}).get_json()
        self.assertEqual(r["engine"], "Claude vision")
        self.assertEqual(r["crop"], "Tomato")
        self.assertEqual(r["label"], "potassium_deficiency")
        names = {f["name"]: f["why"] for f in r["fertilizers"]}
        self.assertIn("MOP", names)                                    # fix for the problem
        self.assertIn("Calcium nitrate", names)                        # Tomato regular feed
        self.assertIn("Agricultural lime", names)                      # soil pH 5.0 is acidic
        self.assertEqual({o["shop"] for o in r["fertilizers"][0]["online"]} >= {"Amazon.in", "Flipkart"}, True)

    def test_live_prices_via_serpapi_stand_in(self):
        t = token()
        r = c.get("/api/prices/online?product=Urea", headers={"Authorization": f"Bearer {t}"}).get_json()
        self.assertTrue(r["configured"])
        self.assertEqual([i["shop"] for i in r["items"]], ["Flipkart", "Amazon.in"])      # cheapest first, item without link dropped
        self.assertEqual(c.get("/api/prices/online?product=Bitcoin", headers={"Authorization": f"Bearer {t}"}).status_code, 400)

    def test_prices_not_configured_without_key(self):
        t = token(); old = appmod.config.SERPAPI_KEY; appmod.config.SERPAPI_KEY = ""
        try:
            self.assertEqual(c.get("/api/prices/online?product=Urea", headers={"Authorization": f"Bearer {t}"}).get_json(), {"configured": False, "items": []})
        finally:
            appmod.config.SERPAPI_KEY = old

    def test_shop_search_any_product(self):
        t = token(); h = {"Authorization": f"Bearer {t}"}
        r = c.get("/api/shop/search?q=tomato seeds", headers=h).get_json()
        self.assertTrue(r["configured"]); self.assertTrue(r["items"])
        self.assertTrue(all(i["url"].startswith("http") for i in r["items"]))
        self.assertIn("Flipkart", [o["shop"] for o in r["links"]])
        self.assertEqual(c.get("/api/shop/search?q=a", headers=h).status_code, 400)

    def test_shop_search_with_serper(self):
        t = token(); h = {"Authorization": f"Bearer {t}"}
        old = (appmod.config.SERPER_KEY, appmod.config.SERPER_URL)
        appmod.config.SERPER_KEY, appmod.config.SERPER_URL = "serper-test", f"http://127.0.0.1:{port}/serper"
        try:
            r = c.get("/api/shop/search?q=maize seeds", headers=h).get_json()
            self.assertEqual((r["items"][0]["shop"], r["items"][0]["price_num"], r["items"][0]["url"]), ("BigHaat", 1249.0, "https://example.test/s"))
        finally:
            appmod.config.SERPER_KEY, appmod.config.SERPER_URL = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
