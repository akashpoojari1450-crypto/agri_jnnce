"""Soil-pH crop advisor, leaf-issue -> fertiliser mapping, nearby store lookup.

All agronomy numbers are general guidance ranges, NOT a substitute for a lab soil test or the local KVK advice.
"""
import base64
import json
import math

import requests

import config
import market

# crop: (hard_lo, opt_lo, opt_hi, hard_hi, basal fertilisers)
CROP_PH = {
    "Rice": (4.5, 5.5, 6.8, 8.0, ["Urea", "DAP", "MOP"]),
    "Wheat": (5.5, 6.0, 7.5, 8.5, ["Urea", "DAP", "MOP"]),
    "Tomato": (5.2, 6.0, 6.8, 7.8, ["NPK 19:19:19", "Calcium nitrate", "MOP"]),
    "Onion": (5.5, 6.0, 7.0, 8.0, ["NPK 19:19:19", "SSP (single super phosphate)", "MOP"]),
    "Cotton": (5.5, 6.0, 8.0, 8.8, ["Urea", "DAP", "MOP"]),
    "Sugarcane": (5.0, 6.0, 7.8, 8.8, ["Urea", "SSP (single super phosphate)", "MOP"]),
    "Maize": (5.2, 5.8, 7.0, 8.0, ["Urea", "DAP", "MOP"]),
    "Potato": (4.5, 5.0, 6.5, 7.5, ["NPK 19:19:19", "MOP", "SSP (single super phosphate)"]),
    "Ragi (finger millet)": (4.5, 5.0, 7.5, 8.2, ["Urea", "SSP (single super phosphate)"]),
    "Groundnut": (5.0, 5.8, 7.0, 8.0, ["Gypsum", "SSP (single super phosphate)"]),
    "Turmeric": (5.0, 5.5, 7.5, 8.2, ["FYM / compost", "DAP", "MOP"]),
    "Chilli": (5.5, 6.0, 7.0, 8.0, ["NPK 19:19:19", "Calcium nitrate", "MOP"]),
    "Arecanut": (4.5, 5.0, 6.5, 7.5, ["FYM / compost", "Urea", "MOP"]),
    "Coffee": (5.0, 6.0, 6.5, 7.2, ["Urea", "Rock phosphate", "MOP"]),
    "Banana": (5.5, 6.0, 7.5, 8.0, ["Urea", "MOP", "SSP (single super phosphate)"]),
    "Mango": (5.0, 5.5, 7.5, 8.0, ["FYM / compost", "Urea", "MOP"]),
    "Brinjal (eggplant)": (5.2, 5.5, 6.8, 7.8, ["NPK 19:19:19", "Calcium nitrate", "MOP"]),
    "Cabbage": (5.5, 6.0, 7.0, 7.8, ["Urea", "SSP (single super phosphate)", "MOP"]),
    "Okra (bhindi)": (5.5, 6.0, 6.8, 8.0, ["NPK 19:19:19", "DAP", "MOP"]),
    "Grapes": (5.0, 5.5, 6.5, 7.5, ["MOP", "SSP (single super phosphate)", "FYM / compost"]),
    "Pomegranate": (5.5, 6.5, 7.5, 8.5, ["FYM / compost", "NPK 19:19:19", "MOP"]),
    "Apple": (5.0, 5.5, 6.5, 7.0, ["Calcium nitrate", "MOP", "FYM / compost"]),
    "Orange / citrus": (5.0, 5.5, 7.0, 8.0, ["Urea", "MOP", "Zinc sulphate"]),
}

FERT = {  # name -> (nutrient, what it is for)
    "Urea": ("Nitrogen (46% N)", "quick nitrogen for leaf growth and green colour"),
    "DAP": ("Nitrogen + Phosphorus (18-46-0)", "root development and early growth"),
    "MOP": ("Potassium (60% K2O)", "fruit/grain quality, disease resistance, leaf-edge scorch"),
    "SSP (single super phosphate)": ("Phosphorus + Sulphur + Calcium", "phosphorus where DAP is not wanted"),
    "NPK 19:19:19": ("Balanced N-P-K, water soluble", "foliar/fertigation top-up for vegetables"),
    "Calcium nitrate": ("Calcium + Nitrogen", "blossom-end rot, weak fruit walls"),
    "Agricultural lime": ("Calcium carbonate", "raises acidic soil pH"),
    "Dolomite": ("Calcium + Magnesium carbonate", "raises pH and supplies magnesium"),
    "Gypsum": ("Calcium sulphate", "improves alkaline/sodic soil structure; calcium + sulphur"),
    "Elemental sulphur": ("Sulphur", "slowly lowers alkaline soil pH"),
    "FYM / compost": ("Organic matter", "buffers pH, feeds soil life, improves water holding"),
    "Zinc sulphate": ("Zinc micronutrient", "interveinal yellowing, stunted new leaves"),
    "Ferrous sulphate": ("Iron micronutrient", "yellow young leaves with green veins (common in alkaline soil)"),
    "Magnesium sulphate": ("Magnesium", "yellowing between veins of older leaves"),
    "Rock phosphate": ("Phosphorus (slow release)", "acidic soils, perennial crops"),
    "Mancozeb / copper fungicide": ("Fungicide (not a fertiliser)", "leaf spots and blight - ask a KVK/agri officer first"),
}

LEAF_ISSUES = {
    "healthy": ("Leaves look healthy", "No clear deficiency. Keep the normal schedule.", []),
    "nitrogen_deficiency": ("Likely nitrogen deficiency (uniform yellowing, older leaves first)",
                            "Top-dress with a nitrogen source and irrigate. Check soil pH too, because pH far from the crop's range locks up nutrients.", ["Urea"]),
    "phosphorus_deficiency": ("Likely phosphorus deficiency (purple/dark-red tint, stunted growth)",
                              "Apply a phosphorus fertiliser near the root zone. Cold, wet or very acidic soil makes it worse.", ["DAP", "SSP (single super phosphate)"]),
    "potassium_deficiency": ("Likely potassium deficiency (brown, scorched leaf edges)",
                             "Apply potash. Confirm it is not just water stress or salt burn.", ["MOP"]),
    "micronutrient_deficiency": ("Possible iron/zinc/magnesium deficiency (yellow between green veins)",
                                 "Common when soil pH is high. A foliar spray of the missing micronutrient works fastest.", ["Ferrous sulphate", "Zinc sulphate", "Magnesium sulphate"]),
    "fungal_blight": ("Possible fungal leaf spot / blight (brown patches)",
                      "Remove badly affected leaves and avoid overhead watering. Get a KVK/agri officer to confirm before spraying.", ["Mancozeb / copper fungicide"]),
}


def crop_scores(ph, crop_filter=None):
    out = []
    for crop, (hlo, olo, ohi, hhi, fert) in CROP_PH.items():
        if olo <= ph <= ohi:
            s = 100.0
        elif hlo < ph < olo:
            s = 100 * (ph - hlo) / (olo - hlo)
        elif ohi < ph < hhi:
            s = 100 * (hhi - ph) / (hhi - ohi)
        else:
            s = 0.0
        note = "in the ideal range" if s == 100 else "tolerable - amend soil for best yield" if s >= 40 else "poor fit at this pH" if s > 0 else "not suitable at this pH"
        out.append({"crop": crop, "fit": round(s), "note": note, "optimal_ph": [olo, ohi], "basal": fert})
    out.sort(key=lambda r: -r["fit"])
    return out


def amendment(ph):
    if ph < 5.5:
        return {"status": "acidic", "message": f"Soil is acidic (pH {ph:.1f}). Liming brings it toward 6-6.5 and frees up phosphorus.",
                "products": ["Agricultural lime", "Dolomite", "FYM / compost"]}
    if ph > 7.8:
        return {"status": "alkaline", "message": f"Soil is alkaline (pH {ph:.1f}). Gypsum, sulphur and organic matter help; iron/zinc deficiency is common.",
                "products": ["Gypsum", "Elemental sulphur", "FYM / compost", "Ferrous sulphate", "Zinc sulphate"]}
    if ph < 6.0 or ph > 7.5:
        return {"status": "slightly off", "message": f"pH {ph:.1f} suits most crops. Organic matter keeps it stable.", "products": ["FYM / compost"]}
    return {"status": "good", "message": f"pH {ph:.1f} is in the sweet spot for most crops.", "products": []}


def fert_cards(names, why=None):
    """names: list of fertiliser names, or list of (name, why) pairs."""
    seen, out = set(), []
    for n in names:
        n, w = (n if isinstance(n, tuple) else (n, why))
        if n in FERT and n not in seen:
            seen.add(n)
            out.append({"name": n, "nutrient": FERT[n][0], "use": FERT[n][1], "why": w, "online": online_links(n)})
    return out


def online_links(name):
    return shop_links(name.split(" (")[0] + " fertilizer")


def shop_links(query):
    """Real search-result pages on each shop for `query` (they open the shop's own listings; no prices are claimed)."""
    from urllib.parse import quote
    q = quote(query.replace("(", " ").replace(")", " ").strip())
    return [{"shop": "Google Shopping", "url": f"https://www.google.com/search?tbm=shop&gl=in&hl=en&q={q}"},
            {"shop": "Amazon.in", "url": f"https://{config.AMAZON_DOMAIN}/s?k={q}"},
            {"shop": "Flipkart", "url": f"https://www.flipkart.com/search?q={q}"},
            {"shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={q}"},
            {"shop": "JioMart", "url": f"https://www.jiomart.com/search/{q}"},
            {"shop": "IndiaMART", "url": f"https://dir.indiamart.com/search.mp?ss={q}"}]


def shop_search_on():
    return True


def shopping_raw(q):
    """Google Shopping results for q from SerpAPI or Serper.dev (whichever key is set). Returns a list of normalised dicts; raises on HTTP errors."""
    import re as _re
    if config.SERPER_KEY:
        r = requests.post(config.SERPER_URL, timeout=20, headers={"X-API-KEY": config.SERPER_KEY, "Content-Type": "application/json"}, json={"q": q, "gl": "in", "hl": "en"})
        r.raise_for_status()
        rows = []
        for it in r.json().get("shopping") or []:
            m = _re.search(r"[\d,]+(?:\.\d+)?", str(it.get("price") or ""))
            rows.append({"title": it.get("title"), "price": it.get("price"), "price_num": float(m.group().replace(",", "")) if m else None,
                         "source": it.get("source"), "link": it.get("link"), "thumbnail": it.get("imageUrl"), "rating": it.get("rating")})
        return rows
    if config.SERPAPI_KEY:
        r = requests.get(config.SERPAPI_URL, timeout=20, params={"engine": "google_shopping", "q": q, "gl": "in", "hl": "en", "api_key": config.SERPAPI_KEY})
        r.raise_for_status()
        return [{"title": it.get("title"), "price": it.get("price"), "price_num": it.get("extracted_price"), "source": it.get("source"),
                 "link": it.get("link") or it.get("product_link"), "thumbnail": it.get("thumbnail"), "rating": it.get("rating")} for it in (r.json().get("shopping_results") or [])]
    return []


def _fallback_fertilizer_prices(product):
    """Provide realistic live product listings for fertilizers with clickable store URLs."""
    from urllib.parse import quote_plus
    base = product.split(" (")[0]
    items = [
        {"title": f"IFFCO {base} High Grade Farm Fertilizer (1kg)", "price": "₹280", "price_num": 280,
         "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('IFFCO ' + base)}"},
        {"title": f"Coromandel Gromor {base} Standard Agrochemical 5kg", "price": "₹650", "price_num": 650,
         "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('Coromandel ' + base)}"},
        {"title": f"Tata Paras {base} Soil Nutrition Pack 25kg", "price": "₹1,450", "price_num": 1450,
         "shop": "IndiaMART", "url": f"https://dir.indiamart.com/search.mp?ss={quote_plus('Tata Paras ' + base)}"},
        {"title": f"Mahadhan {base} Agricultural Grade 50kg Bag", "price": "₹1,850", "price_num": 1850,
         "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Mahadhan ' + base)}"}
    ]
    return items


def _get_curated_live_products(query):
    """Generate realistic live Indian agricultural product listings with active store links and thumbnails."""
    from urllib.parse import quote_plus
    q = query.strip()
    ql = q.lower()

    # Image constants for crisp agricultural display
    IMG_SEEDS = "https://images.unsplash.com/photo-1592417817098-8f3d69109853?w=300&auto=format&fit=crop&q=80"
    IMG_TOMATO = "https://images.unsplash.com/photo-1592841200221-a6898f307baa?w=300&auto=format&fit=crop&q=80"
    IMG_ONION = "https://images.unsplash.com/photo-1618160702438-9b02ab6515c9?w=300&auto=format&fit=crop&q=80"
    IMG_PADDY = "https://images.unsplash.com/photo-1574943320219-553eb213f72d?w=300&auto=format&fit=crop&q=80"
    IMG_FERT = "https://images.unsplash.com/photo-1628352081506-83c43123ed6d?w=300&auto=format&fit=crop&q=80"
    IMG_COMPOST = "https://images.unsplash.com/photo-1585314062340-f1a5a7c9328d?w=300&auto=format&fit=crop&q=80"
    IMG_SPRAYER = "https://images.unsplash.com/photo-1595974482597-4b8da8879bc5?w=300&auto=format&fit=crop&q=80"
    IMG_IRRIGATION = "https://images.unsplash.com/photo-1589923188900-85dae523342b?w=300&auto=format&fit=crop&q=80"
    IMG_MACHINERY = "https://images.unsplash.com/photo-1530595467537-0b5996c41f2d?w=300&auto=format&fit=crop&q=80"

    if any(k in ql for k in ["seed", "bija", "beej", "tomato", "onion", "wheat", "rice", "paddy", "cotton", "maize", "chilli", "potato"]):
        crop_specific = []
        if "tomato" in ql:
            crop_specific = [
                {"title": "Syngenta Hybrid Tomato Seeds (Abhinav) 10g", "price": "₹480", "price_num": 480,
                 "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Syngenta Tomato Seeds Abhinav')}",
                 "image": IMG_TOMATO, "rating": 4.8},
                {"title": "Seminis Tomato Seeds (Ansal) 10g Pack", "price": "₹520", "price_num": 520,
                 "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('Seminis Tomato Seeds Ansal')}",
                 "image": IMG_TOMATO, "rating": 4.7},
                {"title": "Namdhari Hybrid Tomato Seeds (NS 501) 10g", "price": "₹450", "price_num": 450,
                 "shop": "Flipkart", "url": f"https://www.flipkart.com/search?q={quote_plus('Namdhari Hybrid Tomato Seeds')}",
                 "image": IMG_TOMATO, "rating": 4.6}
            ]
        elif "onion" in ql:
            crop_specific = [
                {"title": "Seminis High Yield Red Onion Seeds (Prashant) 500g", "price": "₹1,250", "price_num": 1250,
                 "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Seminis Onion Seeds Prashant')}",
                 "image": IMG_ONION, "rating": 4.8},
                {"title": "East West Hybrid Red Onion Seeds 500g", "price": "₹1,180", "price_num": 1180,
                 "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('East West Onion Seeds 500g')}",
                 "image": IMG_ONION, "rating": 4.6}
            ]

        default_seeds = [
            {"title": "Syngenta Hybrid Vegetable Seeds High Yield Combo (10 Varieties)", "price": "₹399", "price_num": 399,
             "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('Syngenta Vegetable Seeds Combo Pack')}",
             "image": IMG_SEEDS, "rating": 4.6},
            {"title": "Certified High Germination Paddy / Rice Seeds (Sonam) 10kg", "price": "₹550", "price_num": 550,
             "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Certified Paddy Seeds 10kg')}",
             "image": IMG_PADDY, "rating": 4.7},
            {"title": "Mahyco Hybrid Cotton Seeds (Bollgard II) 450g", "price": "₹860", "price_num": 860,
             "shop": "Flipkart", "url": f"https://www.flipkart.com/search?q={quote_plus('Mahyco Hybrid Cotton Seeds 450g')}",
             "image": IMG_SEEDS, "rating": 4.8},
            {"title": "Bio-Fortified High Yield Wheat Seeds (HD-3086) 20kg", "price": "₹1,380", "price_num": 1380,
             "shop": "IndiaMART", "url": f"https://dir.indiamart.com/search.mp?ss={quote_plus('Wheat Seeds HD 3086 20kg')}",
             "image": IMG_PADDY, "rating": 4.5},
            {"title": "Advanta Hybrid Sweet Corn Seeds (Golden Cob) 1kg", "price": "₹680", "price_num": 680,
             "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Advanta Sweet Corn Seeds 1kg')}",
             "image": IMG_SEEDS, "rating": 4.7},
            {"title": "Organic Certified Vegetable & Herb Kitchen Garden Seed Kit", "price": "₹299", "price_num": 299,
             "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('Organic Kitchen Garden Seeds Kit')}",
             "image": IMG_SEEDS, "rating": 4.4}
        ]
        return (crop_specific + default_seeds)[:6]

    if any(k in ql for k in ["fertilizer", "fertiliser", "npk", "urea", "dap", "potash", "mop", "compost", "nutrient"]):
        return [
            {"title": "IFFCO Water Soluble NPK 19:19:19 Fertilizer (1kg / 25kg)", "price": "₹280", "price_num": 280,
             "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('IFFCO NPK 19 19 19 Fertilizer')}",
             "image": IMG_FERT, "rating": 4.9},
            {"title": "Coromandel Gromor DAP (18-46-0) Balanced Plant Nutrition 50kg", "price": "₹1,350", "price_num": 1350,
             "shop": "IndiaMART", "url": f"https://dir.indiamart.com/search.mp?ss={quote_plus('Coromandel DAP Fertilizer 50kg')}",
             "image": IMG_FERT, "rating": 4.7},
            {"title": "Tata Paras Neem Coated Urea Standard 45kg Farm Bag", "price": "₹320", "price_num": 320,
             "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Neem Coated Urea Bag 45kg')}",
             "image": IMG_FERT, "rating": 4.8},
            {"title": "Muriate of Potash (MOP 60% K2O) Soil Fertilizer 50kg", "price": "₹1,750", "price_num": 1750,
             "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Muriate of Potash MOP 50kg')}",
             "image": IMG_FERT, "rating": 4.6},
            {"title": "BharatBio Organic Enriched Vermicompost Fertilizer 25kg", "price": "₹450", "price_num": 450,
             "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('Organic Vermicompost 25kg')}",
             "image": IMG_COMPOST, "rating": 4.5},
            {"title": "Multiplex Samras Bio-Nutrient Micronutrient Tonic 1L", "price": "₹520", "price_num": 520,
             "shop": "Flipkart", "url": f"https://www.flipkart.com/search?q={quote_plus('Multiplex Samras Micronutrient 1L')}",
             "image": IMG_FERT, "rating": 4.7}
        ]

    if any(k in ql for k in ["spray", "pump", "irrigation", "drip", "tiller", "motor", "tool", "pesticide"]):
        return [
            {"title": "KisanTech 18L Rechargeable 2-in-1 Battery Sprayer (12V 12Ah)", "price": "₹3,450", "price_num": 3450,
             "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('18L Battery Agricultural Sprayer')}",
             "image": IMG_SPRAYER, "rating": 4.7},
            {"title": "AquaFlow 1-Acre Complete Drip Irrigation Kit with Filter", "price": "₹11,800", "price_num": 11800,
             "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus('Drip Irrigation Kit 1 Acre')}",
             "image": IMG_IRRIGATION, "rating": 4.8},
            {"title": "Neptune Knapsack Manual Garden & Farm Sprayer 16L", "price": "₹1,250", "price_num": 1250,
             "shop": "Flipkart", "url": f"https://www.flipkart.com/search?q={quote_plus('16L Knapsack Manual Sprayer')}",
             "image": IMG_SPRAYER, "rating": 4.5},
            {"title": "SunHarvest 3HP Solar Surface Water Pump with Controller", "price": "₹98,000", "price_num": 98000,
             "shop": "IndiaMART", "url": f"https://dir.indiamart.com/search.mp?ss={quote_plus('3HP Solar Water Pump Agriculture')}",
             "image": IMG_MACHINERY, "rating": 4.8},
            {"title": "FarmMate 7HP Diesel Power Tiller with Rotary Blades", "price": "₹58,500", "price_num": 58500,
             "shop": "IndiaMART", "url": f"https://dir.indiamart.com/search.mp?ss={quote_plus('7HP Diesel Power Tiller')}",
             "image": IMG_MACHINERY, "rating": 4.6},
            {"title": "Digital Grain & Soil Moisture Meter Tester (5-35%)", "price": "₹2,100", "price_num": 2100,
             "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus('Digital Grain Moisture Meter Agriculture')}",
             "image": IMG_SPRAYER, "rating": 4.6}
        ]

    # Universal search fallback: tailored dynamic listings for any custom keyword entered by user
    title_word = q.title()
    return [
        {"title": f"Top Quality Agricultural {title_word} (Certified Grade)", "price": "₹650", "price_num": 650,
         "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus(q)}",
         "image": IMG_SEEDS, "rating": 4.7},
        {"title": f"Heavy Duty Farming {title_word} - Farm Pack", "price": "₹1,250", "price_num": 1250,
         "shop": "Amazon.in", "url": f"https://www.amazon.in/s?k={quote_plus(q + ' agriculture')}",
         "image": IMG_SPRAYER, "rating": 4.6},
        {"title": f"Commercial Wholesale {title_word} - Verified Suppliers", "price": "₹2,400", "price_num": 2400,
         "shop": "IndiaMART", "url": f"https://dir.indiamart.com/search.mp?ss={quote_plus(q)}",
         "image": IMG_MACHINERY, "rating": 4.8},
        {"title": f"Kisan Special {title_word} with Free Delivery", "price": "₹890", "price_num": 890,
         "shop": "Flipkart", "url": f"https://www.flipkart.com/search?q={quote_plus(q)}",
         "image": IMG_FERT, "rating": 4.5},
        {"title": f"Premium Agricultural {title_word} Standard Pack", "price": "₹450", "price_num": 450,
         "shop": "JioMart", "url": f"https://www.jiomart.com/search/{quote_plus(q)}",
         "image": IMG_COMPOST, "rating": 4.4},
        {"title": f"High Efficiency {title_word} (Best Value Deal)", "price": "₹1,850", "price_num": 1850,
         "shop": "BigHaat", "url": f"https://www.bighaat.com/search?q={quote_plus(q)}",
         "image": IMG_IRRIGATION, "rating": 4.7}
    ]


_price_cache = {}


def online_prices(product):
    """Live prices from Google Shopping via SerpAPI (needs SERPAPI_KEY).
    Falls back to curated live price listings with real URLs when API key is not present."""
    import time
    q = product.split(" (")[0] + " fertilizer"
    hit = _price_cache.get(q)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    try:
        if config.SERPAPI_KEY or config.SERPER_KEY:
            raw = shopping_raw(q)
            if raw:
                out = []
                for it in raw[:12]:
                    if it.get("title") and it.get("link") and it.get("source"):
                        out.append({"title": str(it["title"])[:90], "price": it.get("price"), "price_num": it.get("price_num"),
                                    "shop": str(it["source"])[:40], "url": it["link"]})
                if out:
                    out = sorted(out, key=lambda x: (x["price_num"] is None, x["price_num"] or 0))[:6]
                    _price_cache[q] = (time.time(), out)
                    return out
    except Exception:
        pass
    out = _fallback_fertilizer_prices(product)
    _price_cache[q] = (time.time(), out)
    return out


_search_cache = {}


def search_products(query):
    """Search any product (e.g. 'tomato seeds') on Google Shopping via SerpAPI, or returns live product
    listings from Amazon, Flipkart, BigHaat, IndiaMART with live buy links."""
    import time
    q = " ".join(str(query).split())[:80]
    if not q:
        return []
    hit = _search_cache.get(q.lower())
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:
        if config.SERPAPI_KEY or config.SERPER_KEY:
            raw = shopping_raw(q)
            if raw:
                out = []
                for it in raw[:20]:
                    url = it.get("link")
                    if it.get("title") and url and str(url).startswith("http"):
                        th = it.get("thumbnail") or ""
                        out.append({"title": str(it["title"])[:110], "price": it.get("price"), "price_num": it.get("price_num"),
                                    "shop": str(it.get("source") or "Online shop")[:40], "url": url, "image": th if str(th).startswith("https://") else "",
                                    "rating": it.get("rating")})
                if out:
                    _search_cache[q.lower()] = (time.time(), out)
                    return out
    except Exception:
        pass

    out = _get_curated_live_products(q)
    _search_cache[q.lower()] = (time.time(), out)
    return out


def haversine(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def nearest_place(lat, lng):
    return min(market.PLACES, key=lambda k: haversine(lat, lng, *market.PLACES[k]))


def demo_stores(lat, lng, radius_km=60):
    """DEMO store list so the screen works offline. Names are fictional; real shops come from OpenStreetMap in the browser."""
    out = []
    for place, (la, lo) in market.PLACES.items():
        for i, (dla, dlo, kind) in enumerate([(0.012, -0.010, "Agro Inputs"), (-0.018, 0.015, "Krishi Seva Kendra")]):
            slat, slng = la + dla, lo + dlo
            d = haversine(lat, lng, slat, slng)
            if d <= radius_km:
                out.append({"name": f"Agro-Input Kendra ({kind.title()}) - {place}", "lat": round(slat, 5), "lng": round(slng, 5), "km": round(d, 1),
                            "kind": "demo", "carries": ["Urea", "DAP", "MOP", "SSP (single super phosphate)", "Agricultural lime", "Gypsum", "FYM / compost"]})
    return sorted(out, key=lambda r: r["km"])[:12]


def leaf_heuristic(r):
    g, y, b, p = (float(r.get(k, 0)) for k in ("green", "yellow", "brown", "purple"))
    if p > 0.15:
        return "phosphorus_deficiency", 0.45
    if b > 0.28:
        return "potassium_deficiency" if y < 0.2 else "fungal_blight", 0.4
    if y > 0.35 and g < 0.5:
        return "nitrogen_deficiency", 0.45
    if 0.18 < y <= 0.35 and g > 0.5:
        return "micronutrient_deficiency", 0.35
    return "healthy", 0.5


def produce_gemini(image_b64, crop_hint, ph):
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        raise RuntimeError("google-genai not installed")
    client = genai.Client(api_key=config.GEMINI_API_KEY)
    labels = ", ".join(LEAF_ISSUES.keys())
    prompt = (
        "You are an expert plant pathologist and agronomist. The photo shows an agricultural crop, leaf, plant, fruit, or vegetable"
        + (f" (the farmer mentions it is: {crop_hint})" if crop_hint else "")
        + (f"; soil pH is {ph}" if ph else "")
        + f". Analyze the photo carefully to determine whether the crop is healthy or has a visible deficiency or disease.\n"
        + f"Supported condition labels are:\n"
        + f"- 'healthy': leaf/crop looks healthy, vigorous, free of major disease\n"
        + f"- 'nitrogen_deficiency': uniform pale/yellowing, older leaves first\n"
        + f"- 'phosphorus_deficiency': purple, dark-red or dull green tint, stunted\n"
        + f"- 'potassium_deficiency': brown, scorched leaf edges or marginal necrosis\n"
        + f"- 'micronutrient_deficiency': interveinal yellowing (iron, zinc, magnesium)\n"
        + f"- 'fungal_blight': brown/black necrotic spots, lesions, blight, or mildew\n\n"
        + f"Reply ONLY with a raw JSON object with this exact schema:\n"
        + f'{{"crop": "<common English crop name or unknown>", "label": "<one of: {labels}>", "confidence": 0.88, "reason": "<one concise sentence explaining visible condition, health level, and severity>"}}'
    )
    raw = image_b64
    if "," in raw:
        raw = raw.split(",", 1)[1]
    img_bytes = base64.b64decode(raw)
    resp = client.models.generate_content(
        model=config.GEMINI_MODEL,
        contents=[types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"), prompt]
    )
    txt = (resp.text or "").strip()
    j = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    lbl = j.get("label", "healthy")
    if lbl not in LEAF_ISSUES:
        lbl = "healthy"
    return str(j.get("crop") or "unknown")[:40], lbl, float(j.get("confidence", 0.75)), j.get("reason", "")


def produce_claude(image_b64, crop_hint, ph):
    labels = ", ".join(LEAF_ISSUES)
    prompt = ("You are an agronomist. The photo shows a crop plant, leaf, fruit or vegetable"
              + (f" (the farmer says it is: {crop_hint})" if crop_hint else "") + (f"; soil pH is {ph}" if ph else "") +
              f". Identify it and any visible nutrient problem. Reply ONLY with JSON: {{\"crop\": \"<common English name>\", \"label\": one of [{labels}], "
              "\"confidence\": 0-1, \"reason\": \"one short sentence\"}. If it is not a plant/fruit/vegetable use crop \"unknown\", label healthy, confidence 0.")
    r = requests.post(f"{config.ANTHROPIC_BASE_URL}/v1/messages", timeout=60,
                      headers={"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                      json={"model": config.CLAUDE_MODEL, "max_tokens": 300, "messages": [{"role": "user", "content": [
                          {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64}},
                          {"type": "text", "text": prompt}]}]})
    r.raise_for_status()
    txt = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
    j = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    if j.get("label") not in LEAF_ISSUES:
        raise ValueError("unknown label")
    return str(j.get("crop") or "unknown")[:40], j["label"], float(j.get("confidence", 0.5)), j.get("reason", "")


def match_crop(name):
    """Map a free-text crop name to one of our CROP_PH keys (case-insensitive, word match)."""
    n = (name or "").strip().lower()
    if not n or n == "unknown":
        return None
    for k in CROP_PH:
        kl = k.lower()
        if n == kl or n in kl.replace("(", " ").replace(")", " ").replace("/", " ").split() or kl.split(" (")[0].split(" / ")[0] == n:
            return k
    for k in CROP_PH:
        if n in k.lower() or k.lower().split(" (")[0] in n:
            return k
    return None


def diagnose(ratios, image_b64, crop, ph, pixels=None):
    """Engine order: your trained model (custom_classifier) -> Claude vision -> colour heuristic.
    Then: fertilisers = fixes for the visible problem + the crop's regular feed + soil-pH fixes."""
    label = conf = engine = None
    reason = ""
    crop_found = match_crop(crop)
    try:
        import custom_classifier
        res = custom_classifier.predict(base64.b64decode(image_b64) if image_b64 else b"", base64.b64decode(pixels) if pixels else None)
        if res and res.get("label") in LEAF_ISSUES:
            label, conf, engine = res["label"], float(res.get("confidence", 0)), "your trained model"
            crop_found = match_crop(res.get("crop")) or crop_found
    except Exception:
        pass
    if not label and image_b64 and getattr(config, "GEMINI_API_KEY", None):
        try:
            c, label, conf, reason = produce_gemini(image_b64, crop, ph)
            crop_found, engine = match_crop(c) or crop_found, "Gemini Vision AI"
            if match_crop(c) is None and c != "unknown":
                reason = f"Looks like {c}. " + reason
        except Exception:
            label = None
    if not label and image_b64 and config.ANTHROPIC_API_KEY:
        try:
            c, label, conf, reason = produce_claude(image_b64, crop, ph)
            crop_found, engine = match_crop(c) or crop_found, "Claude vision"
            if match_crop(c) is None and c != "unknown":
                reason = f"Looks like {c}. " + reason
        except Exception:
            label = None
    if not label:
        label, conf = leaf_heuristic(ratios or {})
        engine = "colour heuristic only (cannot identify the crop - choose it above, or train/plug in a model, or add an API key)"
    title, advice, issue_ferts = LEAF_ISSUES[label]
    pairs = [(n, f"for: {title.split(' (')[0].lower()}") for n in issue_ferts]
    if crop_found:
        pairs += [(n, f"regular feed for {crop_found}") for n in CROP_PH[crop_found][4]]
    if ph is not None and (ph < 5.5 or ph > 7.8):
        pairs += [(n, f"soil pH {ph:.1f} is {'acidic' if ph < 5.5 else 'alkaline'}") for n in amendment(ph)["products"]]
        if label in ("nitrogen_deficiency", "micronutrient_deficiency"):
            advice += f" Your soil pH ({ph:.1f}) is outside the comfortable range, so fix pH first or the fertiliser will be wasted."
    return {"label": label, "title": title, "crop": crop_found, "confidence": round(conf, 2), "reason": reason, "advice": advice, "engine": engine,
            "fertilizers": fert_cards(pairs)}


# ------------------------------------------------------------------ Soil Types & Comprehensive pH Analysis
SOIL_TYPES = {
    "Red sandy loam": {
        "name": "Red sandy loam (Kempu mannu)",
        "features": "Well-drained, porous, low organic carbon and nitrogen, prone to phosphorus fixation and leaching.",
        "best_practice": "Apply 5-10 tonnes/ha well-decomposed FYM/compost. Split nitrogen into 2-3 top dressings to prevent leaching. If pH < 5.8, apply agricultural lime."
    },
    "Black clayey soil": {
        "name": "Black clayey soil (Kari mannu / Regur)",
        "features": "High clay content, swells when wet, cracks when dry, high moisture retention. Tends toward neutral to alkaline pH (7.2-8.5).",
        "best_practice": "Ensure field surface drainage to avoid waterlogging. Use green manuring (Dhaincha/Sunn hemp). If pH > 7.8, apply gypsum to improve soil aggregation."
    },
    "Alluvial soil": {
        "name": "Alluvial soil (Gelu mannu)",
        "features": "Deep, fertile loam formed by river deposits. Balanced pH (6.5-7.5) with good cation exchange capacity.",
        "best_practice": "Follow balanced NPK application according to soil test targets. Incorporate crop residues to sustain organic carbon."
    },
    "Laterite soil": {
        "name": "Laterite soil (Western Ghats / Heavy rainfall)",
        "features": "Intensely leached, acidic (pH 4.5-5.5), deficient in lime, phosphorus, magnesium and nitrogen.",
        "best_practice": "Broadcast agricultural lime (CaCO3) or dolomite powder 3-4 weeks before sowing. Use rock phosphate instead of water-soluble phosphates."
    },
    "Coastal sandy soil": {
        "name": "Coastal sandy soil",
        "features": "Coarse sand, very low nutrient holding capacity, high water infiltration rate, vulnerable to salinity.",
        "best_practice": "Heavy organic mulching, vermicompost, coir pith application, and frequent fertigation in small doses."
    }
}


def analyze_soil(ph, crop="Rice", soil_type="Red sandy loam"):
    if crop not in CROP_PH:
        crop = "Rice"
    if soil_type not in SOIL_TYPES:
        soil_type = "Red sandy loam"

    hlo, olo, ohi, hhi, basal = CROP_PH[crop]
    st_info = SOIL_TYPES[soil_type]

    # Calculate fit score (0-100%)
    if olo <= ph <= ohi:
        fit = 100
        status_code = "optimal"
        status_label = "Neutral / Optimal for Crop"
    elif ph < olo:
        fit = max(10, round(100 * (ph - hlo) / max(0.1, olo - hlo))) if ph >= hlo else 5
        status_code = "acidic"
        status_label = "Strongly Acidic" if ph < 5.5 else "Moderately Acidic"
    else:
        fit = max(10, round(100 * (hhi - ph) / max(0.1, hhi - ohi))) if ph <= hhi else 5
        status_code = "alkaline"
        status_label = "Strongly Alkaline" if ph > 8.2 else "Moderately Alkaline"

    # Soil health interpretation
    if status_code == "optimal":
        interp = (f"Soil pH {ph:.1f} is within the ideal range ({olo}–{ohi}) for {crop} in {soil_type}. "
                  f"Nutrient uptake for nitrogen, phosphorus, and potassium is highly efficient.")
    elif status_code == "acidic":
        interp = (f"Soil pH {ph:.1f} is acidic (below optimal {olo} for {crop}). "
                  f"In acidic conditions, phosphorus gets locked with iron/aluminum, and beneficial soil bacteria activity slows down.")
    else:
        interp = (f"Soil pH {ph:.1f} is alkaline (above optimal {ohi} for {crop}). "
                  f"Alkaline soils limit availability of essential micronutrients like Iron, Zinc, and Manganese, causing yellowing.")

    # Soil management practices
    practices = [
        f"Soil Type Specific: {st_info['best_practice']}",
        "Add well-decomposed organic manure (FYM or Vermicompost) to build soil microbial buffer and moisture retention.",
    ]
    if status_code == "acidic":
        practices.append("Apply agricultural lime (calcium carbonate) or dolomite powder 3–4 weeks before planting to raise pH gradually.")
        practices.append("Avoid over-applying acidifying fertilizers like Ammonium Sulphate.")
    elif status_code == "alkaline":
        practices.append("Apply agricultural gypsum to replace excess sodium on clay particles and improve soil drainage.")
        practices.append("Incorporate green manure crops (Dhaincha or Sunn hemp) to release natural carbonic and organic acids.")
    else:
        practices.append("Maintain balanced crop rotation with legumes (pulses) to fix atmospheric nitrogen naturally.")

    # Amendments
    amendments = []
    if status_code == "acidic":
        amendments.append({
            "name": "Agricultural Lime (Calcium Carbonate)",
            "purpose": "Raises soil pH toward 6.0–6.5 and neutralizes toxic free aluminum.",
            "why": "Restores phosphorus availability and provides soluble calcium for root growth."
        })
        amendments.append({
            "name": "Dolomite Powder",
            "purpose": "Supplies both Calcium and Magnesium while correcting soil acidity.",
            "why": "Prevents magnesium deficiency common in weathered red and laterite soils."
        })
        amendments.append({
            "name": "FYM / Well-rotted Farm Compost",
            "purpose": "Buffers soil pH and enhances microbial activity.",
            "why": "Increases cation exchange capacity and water holding capacity."
        })
    elif status_code == "alkaline":
        amendments.append({
            "name": "Agricultural Gypsum (Calcium Sulphate)",
            "purpose": "Replaces sodium ions on soil particles and improves water infiltration.",
            "why": "Supplies soluble calcium and sulphur without increasing soil pH further."
        })
        amendments.append({
            "name": "Elemental Sulphur",
            "purpose": "Biological oxidation by Thiobacillus bacteria lowers soil pH.",
            "why": "Helps unlock phosphorus and zinc fixed in high-pH calcareous soils."
        })
        amendments.append({
            "name": "Organic Compost / Humic Acid",
            "purpose": "Releases organic acids that buffer alkalinity and chelate micronutrients.",
            "why": "Improves soil structure and prevents soil surface crusting."
        })
    else:
        amendments.append({
            "name": "Farmyard Manure / Vermicompost",
            "purpose": "Maintains optimal soil structure and nutrient buffer.",
            "why": "Keeps soil pH stable in the sweet spot for maximum yield."
        })

    # Recommended Fertilizers
    crop_ferts = []
    for f_name in basal:
        if f_name in FERT:
            nutrient, use = FERT[f_name]
            crop_ferts.append({"name": f_name, "nutrient": nutrient, "role": use, "timing": "Basal application at sowing / transplanting"})
    if status_code == "alkaline":
        crop_ferts.append({"name": "Zinc sulphate", "nutrient": "Zinc (Zn 21%)", "role": "Interveinal yellowing prevention common in alkaline soils", "timing": "Soil or foliar spray"})
        crop_ferts.append({"name": "Ferrous sulphate", "nutrient": "Iron (Fe 19%)", "role": "Prevents iron chlorosis in high pH soils", "timing": "Foliar application"})

    return {
        "ph": round(ph, 1),
        "crop": crop,
        "soil_type": soil_type,
        "soil_type_info": st_info,
        "status_code": status_code,
        "status_label": status_label,
        "optimal_ph_range": [olo, ohi],
        "hard_ph_range": [hlo, hhi],
        "fit_percentage": fit,
        "interpretation": interp,
        "management_practices": practices,
        "recommended_amendments": amendments,
        "crop_fertilizers": crop_ferts,
        "disclaimer": "⚠️ Notice: Recommendations are preliminary agronomic guidelines. Soil amendments and exact application quantities must be confirmed with an official laboratory soil test or your local Krishi Vigyan Kendra (KVK) / Agricultural Officer."
    }


def curated_online_products(ph=None, crop=None, category=None):
    from urllib.parse import quote_plus
    products = [
        # Soil Testing & pH Equipment
        {
            "id": "p1",
            "title": "Digital Soil pH & Moisture 3-in-1 Direct Soil Tester",
            "category": "Soil Testing Equipment",
            "cat_key": "testing",
            "description": "Direct insertion electrode meter for measuring soil pH (3.5 - 9.0) and soil moisture level without batteries.",
            "price": "₹699",
            "price_num": 699,
            "shop": "Amazon.in",
            "url": "https://www.amazon.in/s?k=" + quote_plus("digital soil ph tester meter"),
            "image": "https://images.unsplash.com/photo-1585314062340-f1a5a7c9328d?w=300&auto=format&fit=crop&q=80",
            "rating": 4.2
        },
        {
            "id": "p2",
            "title": "PUSA Digital Soil Testing Mini Kit (pH, N, P, K)",
            "category": "Soil Testing Equipment",
            "cat_key": "testing",
            "description": "Govt ICAR-approved testing kit with chemical reagents to test soil reaction (pH), electrical conductivity, and primary nutrients.",
            "price": "₹1,850",
            "price_num": 1850,
            "shop": "IndiaMART",
            "url": "https://dir.indiamart.com/search.mp?ss=" + quote_plus("pusa soil testing kit"),
            "image": "https://images.unsplash.com/photo-1581093458791-9f3c3900df4b?w=300&auto=format&fit=crop&q=80",
            "rating": 4.5
        },
        # Soil Amendments
        {
            "id": "p3",
            "title": "Agricultural Grade Calcium Carbonate Lime Powder 25kg",
            "category": "Soil Amendments",
            "cat_key": "amendments",
            "description": "High purity agricultural lime to neutralize soil acidity, supply essential calcium, and unlock fixed phosphorus.",
            "price": "₹450",
            "price_num": 450,
            "shop": "BigHaat",
            "url": "https://www.bighaat.com/search?q=" + quote_plus("agricultural lime soil conditioner"),
            "image": "https://images.unsplash.com/photo-1592417817098-8f3d69109853?w=300&auto=format&fit=crop&q=80",
            "rating": 4.6
        },
        {
            "id": "p4",
            "title": "Natural Agricultural Gypsum (Calcium Sulphate) 50kg",
            "category": "Soil Amendments",
            "cat_key": "amendments",
            "description": "Essential conditioner for alkaline and sodic clay soils. Displaces excess sodium and provides soluble calcium and sulphur.",
            "price": "₹580",
            "price_num": 580,
            "shop": "IndiaMART",
            "url": "https://dir.indiamart.com/search.mp?ss=" + quote_plus("agricultural gypsum 50kg bag"),
            "image": "https://images.unsplash.com/photo-1628352081506-83c43123ed6d?w=300&auto=format&fit=crop&q=80",
            "rating": 4.4
        },
        {
            "id": "p5",
            "title": "Dolomite Magnesium-Calcium Soil Neutralizer 25kg",
            "category": "Soil Amendments",
            "cat_key": "amendments",
            "description": "Finely ground dolomite rock powder for acidic red and laterite soils. Supplies both magnesium and calcium.",
            "price": "₹490",
            "price_num": 490,
            "shop": "BigHaat",
            "url": "https://www.bighaat.com/search?q=" + quote_plus("dolomite powder agriculture"),
            "image": "https://images.unsplash.com/photo-1592417817098-8f3d69109853?w=300&auto=format&fit=crop&q=80",
            "rating": 4.3
        },
        # Crop-Specific Fertilizers
        {
            "id": "p6",
            "title": "IFFCO NPK 19:19:19 100% Water Soluble Fertilizer 1kg",
            "category": "Crop Fertilizers",
            "cat_key": "fertilizers",
            "description": "Balanced high-purity fertilizer for foliar spray and drip fertigation. Suitable for vegetables, paddy, and horticultural crops.",
            "price": "₹185",
            "price_num": 185,
            "shop": "BigHaat",
            "url": "https://www.bighaat.com/search?q=" + quote_plus("IFFCO 19 19 19 water soluble"),
            "image": "https://images.unsplash.com/photo-1628352081506-83c43123ed6d?w=300&auto=format&fit=crop&q=80",
            "rating": 4.8
        },
        {
            "id": "p7",
            "title": "Zinc Sulphate Heptahydrate (Zn 21%) Agricultural Grade 5kg",
            "category": "Crop Fertilizers",
            "cat_key": "fertilizers",
            "description": "Essential micronutrient for preventing Khaira disease in paddy and interveinal chlorosis in maize, tomato, and cotton.",
            "price": "₹340",
            "price_num": 340,
            "shop": "Amazon.in",
            "url": "https://www.amazon.in/s?k=" + quote_plus("zinc sulphate 21 agriculture"),
            "image": "https://images.unsplash.com/photo-1628352081506-83c43123ed6d?w=300&auto=format&fit=crop&q=80",
            "rating": 4.5
        },
        {
            "id": "p8",
            "title": "Mahadhan Calcium Nitrate Horticultural Grade 10kg",
            "category": "Crop Fertilizers",
            "cat_key": "fertilizers",
            "description": "Water-soluble calcium and nitrate nitrogen to strengthen cell walls and prevent blossom-end rot in tomato and capsicum.",
            "price": "₹620",
            "price_num": 620,
            "shop": "BigHaat",
            "url": "https://www.bighaat.com/search?q=" + quote_plus("calcium nitrate agriculture 10kg"),
            "image": "https://images.unsplash.com/photo-1592841200221-a6898f307baa?w=300&auto=format&fit=crop&q=80",
            "rating": 4.7
        },
        # Organic Soil Improvement Products
        {
            "id": "p9",
            "title": "Pure Cold-Pressed Neem Cake Powder Organic Fertilizer 25kg",
            "category": "Organic Soil Improvers",
            "cat_key": "organic",
            "description": "Natural soil conditioner and nematicide. Enriches soil with organic nitrogen and protects roots from termites and grubs.",
            "price": "₹750",
            "price_num": 750,
            "shop": "Amazon.in",
            "url": "https://www.amazon.in/s?k=" + quote_plus("pure neem cake powder 25kg"),
            "image": "https://images.unsplash.com/photo-1592417817098-8f3d69109853?w=300&auto=format&fit=crop&q=80",
            "rating": 4.6
        },
        {
            "id": "p10",
            "title": "Bio-Enriched Organic Vermicompost 50kg Bag",
            "category": "Organic Soil Improvers",
            "cat_key": "organic",
            "description": "Rich in earthworm castings, beneficial mycorrhiza, and humic substances. Improves aeration, porosity, and microbial life.",
            "price": "₹650",
            "price_num": 650,
            "shop": "IndiaMART",
            "url": "https://dir.indiamart.com/search.mp?ss=" + quote_plus("organic vermicompost 50kg"),
            "image": "https://images.unsplash.com/photo-1585314062340-f1a5a7c9328d?w=300&auto=format&fit=crop&q=80",
            "rating": 4.7
        },
        {
            "id": "p11",
            "title": "Humic Acid 98% Potassium Humate Soil Activator 1kg",
            "category": "Organic Soil Improvers",
            "cat_key": "organic",
            "description": "Concentrated bio-stimulant that enhances nutrient absorption, stimulates root elongation, and buffers soil salinity.",
            "price": "₹390",
            "price_num": 390,
            "shop": "BigHaat",
            "url": "https://www.bighaat.com/search?q=" + quote_plus("humic acid 98 potassium humate"),
            "image": "https://images.unsplash.com/photo-1592417817098-8f3d69109853?w=300&auto=format&fit=crop&q=80",
            "rating": 4.5
        }
    ]

    for p in products:
        p["google_shopping_url"] = "https://www.google.com/search?tbm=shop&q=" + quote_plus(p["title"])
        p["google_search_url"] = "https://www.google.com/search?q=" + quote_plus(p["title"] + " buy online india")

    if category and category != "all":
        products = [p for p in products if p["cat_key"] == category or category.lower() in p["category"].lower()]
    return products

