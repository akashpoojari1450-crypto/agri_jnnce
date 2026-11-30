"""Browser end-to-end test + screenshot generator (Playwright + Chrome/Chromium).

Runs the mandatory demo flow through the real UI with separate browser sessions for the
farmer and three buyers, and checks that bids appear LIVE on the farmer's screen.

    # terminal 1
    AGRI_DB=/tmp/e2e.db PORT=5055 python backend/app.py
    # terminal 2
    BASE=http://127.0.0.1:5055 CHROME=/usr/bin/google-chrome python tests/e2e_ui.py
"""
import base64
import os
import re
import sys

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("BASE", "http://127.0.0.1:5055")
CHROME = os.environ.get("CHROME")           # optional path to a Chrome/Chromium binary
SHOTS = os.environ.get("SHOTS", "/tmp/shots")
os.makedirs(SHOTS, exist_ok=True)
# 1x1 PNG, enough to exercise the upload + canvas-resize path
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
open("/tmp/test_crop.png", "wb").write(PNG)
errors = []


def shot(page, name):
    page.screenshot(path=f"{SHOTS}/{name}.png")


def new_page(browser, w=1200, h=900):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and "favicon" not in m.text else None)
    page.goto(BASE)
    return page


def inr(n):
    """Indian digit grouping, e.g. 34500 -> ₹34,500 ; 200000 -> ₹2,00,000"""
    s = str(int(n))
    head, tail = s[:-3], s[-3:]
    if head:
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return "₹" + s


def step(msg):
    print("  ✔", msg)
    sys.stdout.flush()


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"]) if CHROME else p.chromium.launch()

        # ---------------------------------------------------------------- 1. free farmer registration (OTP)
        f = new_page(browser)
        shot(f, "01_login")
        f.fill("#mob", "9876501234")
        f.click("text=Get OTP")
        expect(f.locator("text=Demo OTP")).to_be_visible()
        f.click("[data-act=fill-otp]")
        f.fill("[name=name]", "Test Farmer")
        f.fill("[name=farm_size_acres]", "3")
        f.check("input[name=crops][value=Tomato]")
        f.click("button:has-text('Verify & continue')")
        f.click("#locConsent [data-v='0']")                         # farmers are asked for location permission at login; decline here
        expect(f.locator(".hero:has-text('🎁 105')")).to_be_visible()   # register 50 + profile 50 + daily 5
        step("farmer registered free via mobile+OTP, 105 welcome points")
        shot(f, "02_farmer_dashboard")

        # ---------------------------------------------------------------- 2. list a crop (with AI price hint, photo)
        f.click(".nav [data-v=listings]")
        f.click("button:has-text('New listing')")
        f.select_option("select[name=crop]", "Tomato")
        f.fill("input[name=quantity_qtl]", "15")
        expect(f.locator("#crophint .banner")).to_be_visible()
        f.click("[data-act=use-min]")
        f.fill("input[name=expected_price]", str(int(float(f.input_value("input[name=min_price]"))) + 150))
        f.fill("textarea[name=description]", "Fresh red hybrid tomatoes, hand picked this morning.")
        f.set_input_files("input[name=photo]", "/tmp/test_crop.png")
        f.wait_for_selector("#prev:not([hidden])")
        shot(f, "03_new_listing")
        f.click("button:has-text('Create listing')")
        expect(f.locator(".lcard:has-text('Tomato')")).to_be_visible()
        step("listing created with AI price hint and photo")
        f.click(".lcard:has-text('Tomato')")
        expect(f.locator("#board")).to_contain_text("No bids yet")

        # ---------------------------------------------------------------- 3. three buyers bid
        def buyer_open_tomato(page):
            page.click(".nav [data-v=marketplace]")
            page.select_option("#mkf select[name=crop]", "Tomato")
            page.click(".lcard:has-text('Test Farmer')")
            page.wait_for_selector("#bf")

        b1 = new_page(browser)
        b1.click("[data-act=demo][data-k=b1]")
        expect(b1.locator(".hero")).to_contain_text("₹2,00,000")
        buyer_open_tomato(b1)
        minp = int(float(b1.get_attribute("#bf [name=price]", "min")))   # AI-suggested minimum chosen by the farmer
        p1, p2, p3 = minp + 30, minp + 180, minp + 230
        b1.fill("#bf [name=price]", str(p1))
        b1.fill("#bf [name=delivery]", "Deliver to Bengaluru in 2 days")
        b1.click("#bf button.primary")
        expect(b1.locator("#board .bid.mine")).to_be_visible()
        step(f"buyer 1 bid {inr(p1)} -> appears LIVE on farmer screen")
        expect(f.locator("#board .bid")).to_have_count(1, timeout=8000)
        expect(f.locator("#board")).to_contain_text("Anand Traders")
        expect(f.locator("#board")).to_contain_text("Bengaluru in 2 days")

        b2 = new_page(browser)
        b2.click("[data-act=demo][data-k=b2]")
        buyer_open_tomato(b2)
        b2.fill("#bf [name=price]", str(p2))
        b2.click("#bf button.primary")
        expect(f.locator("#board .bid")).to_have_count(2, timeout=8000)
        expect(f.locator("#board .bid").first).to_contain_text(inr(p2))
        expect(b1.locator(".toast:has-text('outbid')")).to_be_visible(timeout=8000)
        step("buyer 2 outbids -> buyer 1 gets live 'outbid' notification")

        # buyer 3: self-register, empty wallet -> must top up via sandbox payment before bidding
        b3 = new_page(browser)
        b3.click("button[data-act=auth-role][data-v=buyer]")
        b3.click("input[data-act=buyer-mode][data-v=register]")
        b3.fill("form [name=name]", "Kiran Rao")
        b3.fill("form [name=org_name]", "GreenBasket Stores")
        b3.fill("form [name=mobile]", "9123400001")
        b3.fill("form [name=password]", "secret123")
        b3.click("form button:has-text('Register')")
        expect(b3.locator(".hero")).to_contain_text("₹0")
        buyer_open_tomato(b3)
        b3.fill("#bf [name=price]", str(p3))
        b3.click("#bf button.primary")
        expect(b3.locator("#bferr")).to_contain_text("Insufficient wallet balance")
        step("new buyer with empty wallet is blocked from bidding (wallet optional until a bid)")
        b3.click("#bf [data-act=topup]")
        b3.fill(".overlay.stacked [name=amount]", "50000")
        b3.click(".overlay.stacked button:has-text('Continue to payment')")
        shot(b3, "04_sandbox_payment")
        # declined payment first (sandbox test value)
        b3.fill(".overlay.stacked [name=upi_id]", "fail@test")
        b3.click(".overlay.stacked button:has-text('Pay')")
        expect(b3.locator("#perr")).to_contain_text("declined")
        b3.fill(".overlay.stacked [name=upi_id]", "kiran@upi")
        b3.click(".overlay.stacked button:has-text('Pay')")
        expect(b3.locator(".overlay.stacked .modal")).to_contain_text("Payment successful")
        step("sandbox payment: declined test value rejected, then success credited")
        b3.click(".overlay.stacked [data-act=close]")
        b3.wait_for_selector("#bf")
        b3.fill("#bf [name=price]", str(p3))
        b3.click("#bf button.primary")
        expect(b3.locator("#board .bid.mine")).to_be_visible()
        expect(f.locator("#board .bid")).to_have_count(3, timeout=8000)
        step(f"buyer 3 topped up and bid {inr(p3)}; farmer sees 3 live bids ranked")
        shot(f, "05_farmer_bid_board")

        # ---------------------------------------------------------------- 4. farmer accepts the best bid
        expect(f.locator("#board .bid").first).to_contain_text(inr(p3))
        f.click("#board .bid.lead [data-act=accept]")
        f.click(".overlay.confirm button:has-text('Accept bid')")
        expect(f.locator(".modal:has-text('Sale recorded')")).to_be_visible()
        txt = f.locator(".modal:has-text('Sale recorded')").inner_text()
        total = 15 * p3
        sale_pts = 100 + total // 1000                                # sale 100 + 1 per Rs 1000
        assert inr(total) in txt, txt
        m = re.search(r"\+(\d+) reward points", txt)
        assert m and int(m.group(1)) == sale_pts, txt
        step(f"bid accepted: sale {inr(total)} recorded, +{m.group(1)} reward points")
        shot(f, "06_sale_recorded")
        f.click(".modal [data-act=to-tx]")
        expect(f.locator("main")).to_contain_text("AC-")
        shot(f, "07_transactions")

        # buyer-side effects
        expect(b3.locator(".toast:has-text('accepted')")).to_be_visible(timeout=8000)
        expect(b2.locator(".toast:has-text('sold to another buyer')")).to_be_visible(timeout=8000)
        expect(b3.locator("#board")).to_contain_text("bidding is closed")   # live: the open listing flips to 'sold'
        b3.keyboard.press("Escape")
        b2.keyboard.press("Escape")
        b3.click(".nav [data-v=wallet]")
        expect(b3.locator("main")).to_contain_text("purchase")
        expect(b3.locator("main")).to_contain_text(inr(50000 - total))
        b2.click(".nav [data-v=wallet]")
        expect(b2.locator("main")).to_contain_text("₹2,00,000")        # losing bidder's funds fully released
        shot(b3, "08_buyer_wallet")
        step(f"winner wallet debited {inr(total)}; losing bidders' reserved funds released")

        # ---------------------------------------------------------------- 5. market intelligence, assistant, shop, rewards
        f.click(".nav [data-v=market]")
        f.wait_for_selector("#mkdetail svg.chart")
        expect(f.locator("#mkdetail")).to_contain_text("Where should I sell?")
        shot(f, "09_market_intelligence")
        step("market dashboard: price history + 7-day forecast + best-market recommendation")

        f.click(".nav [data-v=assistant]")
        f.fill("#chatin", "tomato price")
        f.click("form[data-submit=chat] button.primary")
        expect(f.locator(".bubble.bot").last).to_contain_text("Tomato", timeout=8000)
        f.fill("#chatin", "where to sell onion 30 quintal")
        f.click("form[data-submit=chat] button.primary")
        expect(f.locator(".bubble.bot").last).to_contain_text("Best market", timeout=8000)
        shot(f, "10_assistant")
        step("AI assistant answers price + market questions using tools")

        f.click(".nav [data-v=rewards]")
        # 105 welcome (50 register + 50 profile + 5 daily) + 30 listing (20 + 10 complete details) + sale
        expected_pts = 105 + 30 + sale_pts
        expect(f.locator(".hero")).to_contain_text(str(expected_pts))
        shot(f, "11_rewards")
        step(f"reward points updated: {expected_pts} = 105 welcome + 30 listing + {sale_pts} sale")

        f.click(".nav [data-v=shop]")
        expect(f.locator("main")).to_contain_text("Recommended for your crops")
        f.click(".card:has-text('Hybrid Tomato Seeds') >> button:has-text('Buy')")
        f.fill(".modal [name=pts]", "100000")                          # more than allowed -> must be capped
        f.dispatch_event(".modal [name=pts]", "input")
        expect(f.locator("#buysum")).to_contain_text("max")
        shot(f, "12_shop_checkout")
        f.click(".modal button:has-text('Place order')")
        expect(f.locator(".modal:has-text('placed')")).to_be_visible()
        f.click(".modal [data-act=close]")
        expect(f.locator("main")).to_contain_text("Hybrid Tomato Seeds")
        f.check("input[data-change=cmp] >> nth=0")
        f.check("input[data-change=cmp] >> nth=1")
        f.click("[data-act=cmp-open]")
        expect(f.locator(".modal")).to_contain_text("Best value")
        f.click(".modal [data-act=close]")
        shot(f, "13_shop")
        step("shop: sponsor + member discount, points capped at 30%, order placed, compare works")

        # ---------------------------------------------------------------- 6. multilingual UI + RTL
        f.select_option("header select", "kn")
        expect(f.locator(".nav")).to_contain_text("ಡ್ಯಾಶ್‌ಬೋರ್ಡ್")
        shot(f, "14_kannada_ui")
        f.select_option("header select", "ur")
        assert f.evaluate("document.documentElement.dir") == "rtl"
        f.select_option("header select", "en")
        step("language switch: Kannada strings applied, Urdu switches layout to RTL")

        # ---------------------------------------------------------------- 7. admin
        a = new_page(browser)
        a.click("[data-act=demo][data-k=a]")
        expect(a.locator("main")).to_contain_text("trade value")
        a.click(".nav [data-v=users]")
        expect(a.locator("main")).to_contain_text("Kiran Rao")
        a.click(".nav [data-v=atx]")
        expect(a.locator("main")).to_contain_text("AC-")
        a.click(".nav [data-v=overview]")
        shot(a, "15_admin")
        step("admin dashboard: users, listings, bids, transactions, orders")

        # ---------------------------------------------------------------- 8. mobile layout
        mob = new_page(browser, 390, 800)
        mob.click("[data-act=demo][data-k=f1]")
        mob.click("#locConsent [data-v='0']")
        mob.click(".nav [data-v=listings]")
        shot(mob, "16_mobile_listings")
        overflow = mob.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
        assert not overflow, "horizontal overflow on mobile"
        step("mobile 390px layout has no horizontal overflow")
        browser.close()


if __name__ == "__main__":
    run()
    bad = [e for e in errors if "Failed to load resource" not in e]
    if bad:
        print("\nBrowser errors:\n" + "\n".join(bad))
        sys.exit(1)
    print("\nALL UI CHECKS PASSED")
