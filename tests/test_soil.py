import os, sys, tempfile, unittest
tmp = tempfile.mkdtemp()
os.environ.update(AGRI_DB=os.path.join(tmp, "t.db"), UPLOAD_DIR=os.path.join(tmp, "u"), DEMO_MODE="1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import seed; seed.seed(reset=True)
import app as A, soil

class Soil(unittest.TestCase):
    def test_scores_and_amendments(self):
        top = {c["crop"]: c["fit"] for c in soil.crop_scores(5.2)}
        self.assertEqual(top["Potato"], 100); self.assertEqual(top["Wheat"], 0 if 5.2 <= 5.5 else 1)
        self.assertEqual(soil.amendment(5.0)["status"], "acidic"); self.assertEqual(soil.amendment(8.4)["status"], "alkaline"); self.assertEqual(soil.amendment(6.5)["status"], "good")
        self.assertIn("Agricultural lime", soil.amendment(5.0)["products"])
    def test_leaf_heuristic_and_ph_context(self):
        r = soil.diagnose({"green": .3, "yellow": .55, "brown": .05, "purple": 0}, None, "Tomato", 8.4)
        self.assertEqual(r["label"], "nitrogen_deficiency"); self.assertIn("pH", r["advice"]); self.assertEqual(r["fertilizers"][0]["name"], "Urea")
        self.assertEqual(soil.diagnose({"green": .9, "yellow": .02, "brown": 0, "purple": 0}, None, "", None)["label"], "healthy")
    def test_sensor_api_security(self):
        c = A.app.test_client()
        o = c.post("/api/auth/farmer/otp", json={"mobile": "9000000001"}).get_json()
        t = c.post("/api/auth/farmer/verify", json={"mobile": "9000000001", "otp": o["demo_otp"]}).get_json()["token"]
        h = {"Authorization": "Bearer " + t}; k = c.get("/api/sensor/latest", headers=h).get_json()["device_key"]
        self.assertEqual(c.post("/api/sensor/ingest", json={"ph": 6}, headers={"X-Device-Key": "nope"}).status_code, 401)
        self.assertEqual(c.post("/api/sensor/ingest", json={"ph": 99}, headers={"X-Device-Key": k}).status_code, 400)
        self.assertEqual(c.post("/api/sensor/ingest", json={"ph": 6.3}, headers={"X-Device-Key": k}).status_code, 200)
        self.assertEqual(c.get("/api/sensor/latest", headers=h).get_json()["latest"]["ph"], 6.3)
        b = c.post("/api/auth/login", json={"login": "9100000001", "password": "buyer123"}).get_json()["token"]
        self.assertEqual(c.get("/api/sensor/latest", headers={"Authorization": "Bearer " + b}).status_code, 403)

class Chatbot(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()
        o = self.c.post("/api/auth/farmer/otp", json={"mobile": "9000000002"}).get_json()
        self.h = {"Authorization": "Bearer " + self.c.post("/api/auth/farmer/verify", json={"mobile": "9000000002", "otp": o["demo_otp"]}).get_json()["token"]}
    def ask(self, q, lang="en", ctx=None):
        r = self.c.post("/api/agent/chat", headers=self.h, json={"message": q, "language": lang, "context": ctx})
        self.assertEqual(r.status_code, 200); return r.get_json()
    def test_soil_fertilizer_shops_greeting_help(self):
        self.assertIn("Hello", self.ask("hello")["reply"])
        self.assertIn("How bidding works", self.ask("how do bids work")["reply"])
        r = self.ask("my soil pH is 5.2 what crop"); self.assertIn("acidic", r["reply"]); self.assertIn("Potato", r["reply"]); self.assertEqual(r["tools"], ["get_soil_advice"])
        self.assertIn("pH reading", self.ask("what should I grow")["reply"])               # no sensor reading yet -> asks
        ctx = {"ph": 8.4, "shops": [{"name": "Sri Krishi <b>Stores</b>", "km": 1.2}, {"name": "x", "km": "bad"}]}
        r = self.ask("fertilizer for banana", "en", ctx)["reply"]
        self.assertIn("Banana", r); self.assertIn("Urea", r); self.assertIn("lower the pH", r); self.assertIn("Sri Krishi Stores (1.2 km)", r); self.assertIn("Flipkart", r)
        r = self.ask("nearby fertilizer shops", "en", ctx)["reply"]; self.assertIn("Sri Krishi Stores", r); self.assertNotIn("For Rice", r)
        self.assertIn("poor fit" if False else "no crop fits well", self.ask("what should I grow", "en", {"ph": 8.4})["reply"])
        self.assertIn("खाद", self.ask("खाद टमाटर", "hi")["reply"]); self.assertIn("ಗೊಬ್ಬರ", self.ask("ಟೊಮೆಟೊ ಗೊಬ್ಬರ", "kn")["reply"])
        self.assertIn("did not understand", self.ask("blah blah zzz")["reply"])
        self.assertIn("Tomato", self.ask("tomato price")["reply"])                          # old features still work


class TrainedModelHook(unittest.TestCase):
    """Checks the plumbing of backend/custom_classifier.py with a stub runtime (no real trained model exists in this repo)."""
    def test_predict_maps_classes_and_drives_diagnosis(self):
        try:
            import numpy as np
        except Exception:
            self.skipTest("numpy not available")
        import custom_classifier as cc
        class Sess:
            def get_inputs(self): return [type("I", (), {"name": "x"})()]
            def run(self, _o, feed):
                assert feed["x"].shape == (1, 224, 224, 3)
                return [np.array([[0.05, 0.9, 0.05]], dtype=np.float32)]
        cc._model = ("onnx", Sess(), ["Banana___healthy", "Banana___Nitrogen_deficiency", "Tomato___Early_blight"])
        try:
            import base64
            px = base64.b64encode(bytes(224 * 224 * 3)).decode()
            self.assertIsNone(cc.predict(b"", b"short"))
            r = cc.predict(b"", base64.b64decode(px))
            self.assertEqual((r["crop"], r["label"]), ("Banana", "nitrogen_deficiency"))
            d = soil.diagnose({}, None, "", None, px)
            self.assertEqual((d["engine"], d["crop"], d["label"]), ("your trained model", "Banana", "nitrogen_deficiency"))
            self.assertIn("Urea", [f["name"] for f in d["fertilizers"]])
        finally:
            cc._model = None


unittest.main(verbosity=1) if __name__ == "__main__" else None
