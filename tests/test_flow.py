"""End-to-end test of the required demo flow, using Flask's test client and a throw-away DB.

    python tests/test_flow.py
"""
import os
import sys
import tempfile
import unittest

tmp = tempfile.mkdtemp()
os.environ["AGRI_DB"] = os.path.join(tmp, "test.db")
os.environ["UPLOAD_DIR"] = os.path.join(tmp, "uploads")
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["DEMO_MODE"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import seed  # noqa: E402
seed.seed(reset=True)
import app as appmod  # noqa: E402

client = appmod.app.test_client()


def call(method, path, token=None, **kw):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = getattr(client, method)(path, headers=h, json=kw.get("json"))
    return r.status_code, r.get_json()


def farmer_login(mobile, profile=None):
    _, o = call("post", "/api/auth/farmer/otp", json={"mobile": mobile})
    s, d = call("post", "/api/auth/farmer/verify", json={"mobile": mobile, "otp": o["demo_otp"], "profile": profile})
    return s, d


def buyer_login(mobile, pw="buyer123"):
    return call("post", "/api/auth/login", json={"login": mobile, "password": pw})[1]


def pay(token, amount):
    _, o = call("post", "/api/wallet/topup/init", token, json={"amount": amount})
    _, p = call("post", "/api/sandbox-gateway/pay", token, json={"order_id": o["order_id"], "method": "upi", "upi_id": "test@upi"})
    return call("post", "/api/wallet/topup/confirm", token, json=p), o, p


class DemoFlow(unittest.TestCase):
    def test_full_flow(self):
        # 1. free farmer registration (new mobile) -> needs profile, then registers
        s, d = farmer_login("9876543210")
        self.assertTrue(d.get("needs_profile"))
        s, d = farmer_login("9876543210", {"name": "Test Farmer", "district": "Shivamogga", "crops": ["Tomato"], "language": "kn", "farm_size_acres": 2})
        self.assertEqual(s, 201)
        ft = d["token"]
        _, me = call("get", "/api/me", ft)
        self.assertGreaterEqual(me["points"], 100 + 5)          # register 50 + profile 50 + daily 5
        start_pts = me["points"]

        # 2. list a crop
        s, l = call("post", "/api/listings", ft, json={"crop": "Tomato", "quantity_qtl": 20, "quality": "A", "harvest_date": "2026-11-28",
                                                         "min_price": 1800, "expected_price": 2100, "description": "Fresh"})
        self.assertEqual(s, 201)
        lid = l["id"]
        # validation
        self.assertEqual(call("post", "/api/listings", ft, json={"crop": "Tomato", "quantity_qtl": -1, "quality": "A", "min_price": 10})[0], 400)

        # 3. three buyers bid (2 existing + 1 new self-registered)
        b1, b2 = buyer_login("9100000001")["token"], buyer_login("9100000002")["token"]
        s, nb = call("post", "/api/auth/buyer/register", json={"name": "New Buyer", "mobile": "9123456789", "password": "secret1", "org_name": "NB Foods"})
        self.assertEqual(s, 201)
        b3 = nb["token"]
        # bid below min price rejected
        self.assertEqual(call("post", f"/api/listings/{lid}/bids", b1, json={"price": 1000, "quantity_qtl": 20})[0], 400)
        # new buyer has empty wallet -> 402 until topped up (wallet optional until bid)
        s, e = call("post", f"/api/listings/{lid}/bids", b3, json={"price": 1900, "quantity_qtl": 20})
        self.assertEqual(s, 402)
        (s, conf), o, p = pay(b3, 50000)
        self.assertEqual(s, 200)
        self.assertEqual(conf["wallet"]["balance"], 50000)
        # replaying the same payment must not credit twice
        self.assertEqual(call("post", "/api/wallet/topup/confirm", b3, json=p)[0], 409)
        # tampered signature rejected
        _, o2 = call("post", "/api/wallet/topup/init", b3, json={"amount": 500})
        _, p2 = call("post", "/api/sandbox-gateway/pay", b3, json={"order_id": o2["order_id"], "method": "card", "card_number": "4242424242424242"})
        p2["signature"] = "0" * 64
        self.assertEqual(call("post", "/api/wallet/topup/confirm", b3, json=p2)[0], 400)

        self.assertEqual(call("post", f"/api/listings/{lid}/bids", b1, json={"price": 1900, "quantity_qtl": 20, "delivery": "Bengaluru"})[0], 201)
        self.assertEqual(call("post", f"/api/listings/{lid}/bids", b2, json={"price": 2000, "quantity_qtl": 20})[0], 201)
        self.assertEqual(call("post", f"/api/listings/{lid}/bids", b3, json={"price": 1950, "quantity_qtl": 20})[0], 201)
        # raise-only rule, then raise
        self.assertEqual(call("post", f"/api/listings/{lid}/bids", b1, json={"price": 1800, "quantity_qtl": 20})[0], 400)
        self.assertEqual(call("post", f"/api/listings/{lid}/bids", b1, json={"price": 2100, "quantity_qtl": 20})[0], 201)

        # reserved funds
        _, w1 = call("get", "/api/wallet", b1)
        self.assertEqual(w1["held"], 2100 * 20)
        self.assertEqual(w1["balance"] - w1["held"], w1["available"])

        # farmer sees bid board with names + advice; buyers see anonymised depth
        _, board = call("get", f"/api/listings/{lid}", ft)
        self.assertEqual([b["price"] for b in board["bids"]], [2100, 2000, 1950])
        self.assertIn("buyer", board["bids"][0])
        self.assertIn(board["bids"][0]["advice"]["verdict"], ("accept", "consider", "wait"))
        _, depth = call("get", f"/api/listings/{lid}", b2)
        self.assertNotIn("buyer", depth["bids"][0])
        self.assertTrue(any(x["mine"] for x in depth["bids"]))

        # a buyer cannot accept; a different farmer cannot accept
        top = board["bids"][0]["id"]
        self.assertEqual(call("post", f"/api/bids/{top}/accept", b1)[0], 403)
        other = farmer_login("9000000002")[1]["token"]
        self.assertEqual(call("post", f"/api/bids/{top}/accept", other)[0], 404)

        # 4. farmer accepts the best bid
        s, acc = call("post", f"/api/bids/{top}/accept", ft)
        self.assertEqual(s, 200, acc)
        t = acc["transaction"]
        self.assertEqual(t["total"], 2100 * 20)
        self.assertEqual(acc["points_earned"], 100 + 42)
        self.assertEqual(acc["points_balance"], start_pts + 20 + 142)  # listing 20 (+10 only with photo)
        # listing closed, can't accept twice or bid
        self.assertEqual(call("post", f"/api/bids/{top}/accept", ft)[0], 409)
        self.assertEqual(call("post", f"/api/listings/{lid}/bids", b2, json={"price": 2200, "quantity_qtl": 20})[0], 409)
        # winning buyer debited, losers' reserved funds released
        _, w1 = call("get", "/api/wallet", b1)
        self.assertEqual(w1["balance"], 200000 - 42000)
        self.assertEqual(w1["transactions"][0]["type"], "purchase")
        _, w2 = call("get", "/api/wallet", b2)
        self.assertEqual((w2["balance"], w2["held"]), (200000, 0))
        # receipt + notifications
        s, rc = call("get", f"/api/transactions/{t['id']}/receipt", b1)
        self.assertEqual(s, 200)
        self.assertTrue(rc["receipt_no"].startswith("AC-"))
        self.assertGreater(call("get", "/api/notifications", ft)[1]["unread"], 0)

        # 5. cancel before dispatch -> refund + points reversed
        s, c = call("post", f"/api/transactions/{t['id']}/cancel", b1)
        self.assertEqual(s, 200)
        _, w1 = call("get", "/api/wallet", b1)
        self.assertEqual(w1["balance"], 200000)
        self.assertEqual(w1["transactions"][0]["type"], "refund")
        self.assertEqual(call("get", "/api/rewards", ft)[1]["points"], start_pts + 20)

    def test_dispatch_flow(self):
        ft = farmer_login("9000000003")[1]["token"]
        l = call("post", "/api/listings", ft, json={"crop": "Cotton", "quantity_qtl": 5, "quality": "B", "min_price": 6000})[1]
        b1 = buyer_login("9100000003")["token"]
        call("post", f"/api/listings/{l['id']}/bids", b1, json={"price": 6500, "quantity_qtl": 5})
        bid = call("get", f"/api/listings/{l['id']}", ft)[1]["bids"][0]["id"]
        t = call("post", f"/api/bids/{bid}/accept", ft)[1]["transaction"]
        self.assertEqual(call("post", f"/api/transactions/{t['id']}/status", b1, json={"status": "delivered"})[0], 400)
        self.assertEqual(call("post", f"/api/transactions/{t['id']}/status", ft, json={"status": "dispatched"})[0], 200)
        self.assertEqual(call("post", f"/api/transactions/{t['id']}/cancel", ft)[0], 400)   # too late to cancel
        self.assertEqual(call("post", f"/api/transactions/{t['id']}/status", b1, json={"status": "delivered"})[0], 200)

    def test_reject_and_insufficient_funds(self):
        ft = farmer_login("9000000001")[1]["token"]
        l = call("post", "/api/listings", ft, json={"crop": "Rice", "quantity_qtl": 5000, "quality": "A", "min_price": 2000})[1]
        b1 = buyer_login("9100000001")["token"]
        s, e = call("post", f"/api/listings/{l['id']}/bids", b1, json={"price": 2100, "quantity_qtl": 5000})   # needs 10.5 lakh
        self.assertEqual(s, 402)
        self.assertIn("required", e)
        call("post", f"/api/listings/{l['id']}/bids", b1, json={"price": 2100, "quantity_qtl": 10})
        bid = call("get", f"/api/listings/{l['id']}", ft)[1]["bids"][0]["id"]
        self.assertEqual(call("post", f"/api/bids/{bid}/reject", ft)[0], 200)
        self.assertEqual(call("get", "/api/wallet", b1)[1]["held"], 0)

    def test_rewards_shop(self):
        ft = farmer_login("9000000002")[1]["token"]
        pts = call("get", "/api/rewards", ft)[1]["points"]
        prods = call("get", "/api/products", ft)[1]
        self.assertGreater(len(prods), 10)
        self.assertLess(prods[0]["member_price"], prods[0]["mrp"])
        cmp_ = call("get", f"/api/products/compare?ids={prods[0]['id']},{prods[1]['id']}", ft)[1]
        self.assertEqual(len(cmp_["products"]), 2)
        self.assertGreater(len(call("get", "/api/products/recommend", ft)[1]), 0)
        s, o = call("post", "/api/orders", ft, json={"product_id": prods[0]["id"], "qty": 1, "points_to_use": 10**6})
        self.assertEqual(s, 201)
        self.assertLessEqual(o["points_used"], pts)                                   # cannot overspend points
        self.assertLessEqual(o["points_discount"], prods[0]["member_price"] * 0.30 + 0.01)  # 30% cap
        self.assertEqual(call("get", "/api/rewards", ft)[1]["points"], pts - o["points_used"])
        admin = call("post", "/api/auth/login", json={"login": "admin", "password": "admin123"})[1]["token"]
        self.assertEqual(call("post", f"/api/admin/orders/{o['order_id']}/status", admin, json={"status": "shipped"})[0], 400)  # no skipping
        self.assertEqual(call("post", f"/api/admin/orders/{o['order_id']}/status", admin, json={"status": "packed"})[0], 200)

    def test_market_agent_admin_security(self):
        ft = farmer_login("9000000001")[1]["token"]
        for path in ("/api/market/prices?crop=Tomato", "/api/market/forecast?crop=Onion&market=Mysuru",
                     "/api/market/recommend?crop=Rice&quantity=20", "/api/market/history?crop=Rice&market=Hassan", "/api/market/overview"):
            s, d = call("get", path, ft)
            self.assertEqual(s, 200, path)
        self.assertEqual(len(call("get", "/api/market/forecast?crop=Onion&market=Mysuru", ft)[1]["forecast"]), 7)
        for q in ("tomato price", "ಟೊಮೆಟೊ ಬೆಲೆ ಎಷ್ಟು", "where to sell onion 30 quintal", "my reward points", "टमाटर का भाव"):
            s, r = call("post", "/api/agent/chat", ft, json={"message": q, "language": "kn" if "ಟೊ" in q else "hi" if "टम" in q else "en"})
            self.assertEqual(s, 200)
            self.assertTrue(r["reply"], q)
        # security
        self.assertEqual(call("get", "/api/listings")[0], 401)
        self.assertEqual(call("get", "/api/admin/stats", ft)[0], 403)
        self.assertEqual(call("post", "/api/auth/login", json={"login": "admin", "password": "wrong"})[0], 401)
        self.assertEqual(call("post", "/api/auth/farmer/verify", json={"mobile": "9000000001", "otp": "000000"})[0], 400)
        admin = call("post", "/api/auth/login", json={"login": "admin", "password": "admin123"})[1]["token"]
        st = call("get", "/api/admin/stats", admin)[1]
        self.assertGreaterEqual(st["farmers"], 3)
        self.assertEqual(call("get", "/api/admin/users", admin)[0], 200)
        # unverified buyer cannot bid; suspended user cannot log in
        _, nb = call("post", "/api/auth/buyer/register", json={"name": "X", "mobile": "9234567890", "password": "abcdef"})
        uid = nb["user"]["id"]
        call("post", f"/api/admin/users/{uid}/unverify", admin)
        lid = call("get", "/api/listings", nb["token"])[1][0]["id"]
        self.assertEqual(call("post", f"/api/listings/{lid}/bids", nb["token"], json={"price": 99999, "quantity_qtl": 1})[0], 403)
        call("post", f"/api/admin/users/{uid}/suspend", admin)
        self.assertEqual(call("post", "/api/auth/login", json={"login": "9234567890", "password": "abcdef"})[0], 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
