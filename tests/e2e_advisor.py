"""Browser test for the automatic Soil & Crop Advisor: consent prompt, live GPS, pH, photo check, shops, online prices.
Uses simulated GPS, mocked OpenStreetMap and tests/fake_anthropic.py (stand-in for Claude vision + SerpAPI prices).

    python tests/fake_anthropic.py 5099 &
    ANTHROPIC_API_KEY=t ANTHROPIC_BASE_URL=http://127.0.0.1:5099 SERPAPI_KEY=k SERPAPI_URL=http://127.0.0.1:5099/serp \
      AGRI_DB=/tmp/adv.db PORT=5057 python backend/app.py &
    BASE=http://127.0.0.1:5057 python tests/e2e_advisor.py
"""
import base64, json, os, urllib.request
from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("BASE", "http://127.0.0.1:5057"); CHROME = os.environ.get("CHROME"); SHOTS = os.environ.get("SHOTS", "/tmp/shots")
open("/tmp/leaf.png", "wb").write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFklEQVR4nGP8z8Dwn4GBgYGJAQoAHhgCAh6X4CYAAAAASUVORK5CYII="))

def call(path, token=None, key=None, data=None):
    h = {"Content-Type": "application/json"}
    if token: h["Authorization"] = "Bearer " + token
    if key: h["X-Device-Key"] = key
    req = urllib.request.Request(BASE + path, data=json.dumps(data).encode() if data is not None else None, headers=h)
    return json.load(urllib.request.urlopen(req))

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"]) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1200, "height": 1000}, geolocation={"latitude": 13.9299, "longitude": 75.5681}, permissions=["geolocation"])
    pg = ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.route("https://overpass-api.de/**", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"elements": [
        {"type": "node", "lat": 13.935, "lon": 75.57, "tags": {"name": "<img src=x onerror=alert(1)>Sri Krishi Stores", "shop": "agrarian", "phone": "+91 99999 00000"}}]})))
    pg.goto(BASE); pg.click("[data-act=demo][data-k=f1]"); pg.wait_for_selector(".hero")
    # 1. at login the app asks for permission first; after "Allow" tracking starts and shows on the dashboard
    expect(pg.locator("#locConsent")).to_contain_text("Use your location", timeout=8000)
    pg.click("#locConsent [data-v='1']")
    expect(pg.locator("#locConsent")).to_have_count(0)
    expect(pg.locator("#soilCard")).to_contain_text("live", timeout=8000)
    expect(pg.locator("#soilCard")).to_contain_text("13.92990", timeout=8000)
    assert pg.locator("[data-act=adv-locate]").count() == 0
    print("  ✔ login asks for location permission; after Allow, live tracking starts")
    # 2. sensor posts an acidic reading -> crops + needed fertilizers + shops + online links appear by themselves
    token = pg.evaluate("localStorage.getItem('ac_token')"); key = call("/api/sensor/latest", token)["device_key"]
    call("/api/sensor/ingest", key=key, data={"ph": 5.0, "moisture": 40})
    expect(pg.locator("#soilCard")).to_contain_text("Best crops", timeout=15000)
    expect(pg.locator("#soilCard")).to_contain_text("Potato")
    expect(pg.locator("#soilCard")).to_contain_text("Agricultural lime", timeout=8000)
    expect(pg.locator("#soilCard")).to_contain_text("Sri Krishi Stores", timeout=10000)
    expect(pg.locator("#soilCard")).to_contain_text("BigHaat")
    assert pg.locator("#soilCard img").count() == 0, "store name must be escaped"
    print("  ✔ pH 5.0 (acidic) -> best crops, lime/dolomite needed, nearby shop + online links, with no clicks")
    # 3. user moves -> position and district follow
    ctx.set_geolocation({"latitude": 12.9141, "longitude": 74.8560})
    expect(pg.locator("#soilCard")).to_contain_text("12.91410", timeout=8000)
    pg.click(".nav [data-v=advisor]")
    expect(pg.locator("#advLoc")).to_contain_text("Mangaluru", timeout=20000)
    print("  ✔ position follows the user as they move; nearest district updated")
    # 4. good pH -> nothing to buy
    call("/api/sensor/ingest", key=key, data={"ph": 6.5})
    expect(pg.locator("#advShop")).to_contain_text("nothing needs to be bought", timeout=15000)
    expect(pg.locator("#advCrops")).to_contain_text("6.5")
    print("  ✔ pH back in range -> advisor says nothing needs to be bought")
    # 5. crop photo -> crop + problem identified -> fertilizer plan -> shops + online prices
    pg.set_input_files("#leafFile", "/tmp/leaf.png")
    expect(pg.locator("#leafOut")).to_contain_text("Tomato", timeout=10000)
    expect(pg.locator("#leafOut")).to_contain_text("Claude vision")
    expect(pg.locator("#leafOut")).to_contain_text("regular feed for Tomato")
    expect(pg.locator("#advShop")).to_contain_text("You need", timeout=8000)
    expect(pg.locator("#advShop")).to_contain_text("Sri Krishi Stores")
    for shop in ("Amazon.in", "Flipkart", "BigHaat", "JioMart", "IndiaMART"):
        expect(pg.locator("#advShop")).to_contain_text(shop)
    expect(pg.locator("#advShop")).to_contain_text("₹189", timeout=10000)          # live price rows (stand-in SerpAPI)
    print("  ✔ photo -> crop identified, fertilizer plan, nearby shop, Amazon/Flipkart/... links with live prices")
    # 6. user can stop tracking; choice is remembered
    pg.click("#advLoc [data-act=adv-stop-geo]")
    expect(pg.locator("#advLoc")).to_contain_text("Location tracking is off")
    print("  ✔ tracking can be switched off")
    pg.screenshot(path=f"{SHOTS}/18_soil_advisor.png", full_page=True)
    pg.click("[data-act=logout]") if pg.locator("[data-act=logout]").count() else None
    # 7. a farmer who answers "Not now" is not tracked and can turn it on later
    c2 = b.new_context(viewport={"width": 1000, "height": 900}, geolocation={"latitude": 13.9, "longitude": 75.5}, permissions=["geolocation"]); p2 = c2.new_page()
    p2.goto(BASE); p2.click("[data-act=demo][data-k=f2]"); p2.wait_for_selector(".hero")
    p2.click("#locConsent [data-v='0']")
    expect(p2.locator("#soilCard")).to_contain_text("Location tracking is off", timeout=5000)
    p2.click("#soilCard [data-act=adv-enable-geo]")
    expect(p2.locator("#soilCard")).to_contain_text("live", timeout=8000)
    print("  ✔ 'Not now' -> no tracking; 'Turn on location' enables it later")
    b.close()
assert not errs, errs
print("\nADVISOR UI CHECKS PASSED")
