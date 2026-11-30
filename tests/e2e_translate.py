"""Browser test for the automatic whole-UI translation layer (needs the app running in Claude mode
against tests/fake_anthropic.py).

    python tests/fake_anthropic.py 5099 &
    ANTHROPIC_API_KEY=test ANTHROPIC_BASE_URL=http://127.0.0.1:5099 AGRI_DB=/tmp/t2.db PORT=5056 python backend/app.py &
    BASE=http://127.0.0.1:5056 python tests/e2e_translate.py
"""
import os
import sys

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("BASE", "http://127.0.0.1:5056")
CHROME = os.environ.get("CHROME")
SHOTS = os.environ.get("SHOTS", "/tmp/shots")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"]) if CHROME else p.chromium.launch()
    pg = b.new_context(viewport={"width": 1200, "height": 900}).new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(BASE)
    pg.click("[data-act=demo][data-k=f1]")
    pg.wait_for_selector(".hero")
    pg.click("#locConsent [data-v='0']")
    pg.select_option("header select", "gu")                       # Gujarati has no hand-written strings
    expect(pg.locator(".nav")).to_contain_text("«Gujarati»", timeout=10000)          # label dictionary translated
    expect(pg.locator("main")).to_contain_text("«Gujarati» Your open listings", timeout=10000)   # free text translated by DOM layer
    print("  ✔ labels and free-text UI translated for a language with no hand-written strings")
    # data values must stay intact: district <option> text is also the value sent to the API
    pg.click(".nav [data-v=shop]")
    expect(pg.locator("main")).to_contain_text("«Gujarati» Recommended for your crops", timeout=10000)
    pg.click(".nav [data-v=listings]")
    pg.click("[data-act=new-listing]")
    opts = pg.locator("select[name=district] option").all_inner_texts()
    assert "Shivamogga" in opts and not any("«" in o for o in opts), opts
    pg.fill("input[name=quantity_qtl]", "5")
    pg.fill("input[name=min_price]", "100")
    pg.click("form[data-submit=listing-create] button.primary")
    expect(pg.locator(".lcard").first).to_be_visible(timeout=8000)                    # listing still saved correctly
    print("  ✔ <option> values and form submission unaffected by translation")
    # assistant chat bubbles are never rewritten
    pg.click(".nav [data-v=assistant]")
    pg.fill("#chatin", "tomato price")
    pg.click("form[data-submit=chat] button.primary")
    expect(pg.locator(".bubble.bot").last).to_contain_text("FAKE-CLAUDE", timeout=8000)
    assert "«" not in pg.locator(".bubble.bot").last.inner_text()
    print("  ✔ assistant (Claude mode, tool loop) answered; chat text left untouched")
    pg.screenshot(path=f"{SHOTS}/17_auto_translate_gujarati.png")
    # switch back to English restores original text
    pg.select_option("header select", "en")
    expect(pg.locator(".nav")).not_to_contain_text("«", timeout=5000)
    print("  ✔ switching back to English restores the original UI")
    b.close()
assert not errs, errs
print("\nTRANSLATION UI CHECKS PASSED")
