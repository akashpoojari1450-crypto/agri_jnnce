"""Configuration: reads environment variables (and an optional .env file)."""
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _load_dotenv():
    path = os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

DB_PATH = os.environ.get("AGRI_DB", os.path.join(ROOT, "data", "agriconnect.db"))
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(ROOT, "uploads"))
FRONTEND_DIR = os.path.join(ROOT, "frontend")

JWT_SECRET = os.environ.get("JWT_SECRET", "dev-secret-change-me-0123456789abcdef-xyz")
DEMO_MODE = os.environ.get("DEMO_MODE", "0") == "1"            # True → show OTP in API response & enable demo logins
FAST2SMS_KEY = os.environ.get("FAST2SMS_KEY", "")              # Fast2SMS bulk-API key (required when DEMO_MODE=0 and SMS_PROVIDER=fast2sms)
SMS_PROVIDER = os.environ.get("SMS_PROVIDER", "twilio")         # "twilio" | "fast2sms"  — swap without changing any other code
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")  # ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN  = os.environ.get("TWILIO_AUTH_TOKEN", "")   # from Twilio Console → Account Info
TWILIO_FROM        = os.environ.get("TWILIO_FROM", "")         # +1XXXXXXXXXX or Messaging Service SID
AUTO_VERIFY_BUYERS = os.environ.get("AUTO_VERIFY_BUYERS", "1") == "1"
PAYMENT_SANDBOX_SECRET = os.environ.get("PAYMENT_SANDBOX_SECRET", "sandbox-secret-change-me")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
ANTHROPIC_BASE_URL = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
AMAZON_DOMAIN = os.environ.get("AMAZON_DOMAIN", "www.amazon.in")       # e.g. www.amazon.com if amazon.in is blocked on your network
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "")                 # optional: live shopping prices (Amazon, Flipkart, ...)
SERPER_KEY = os.environ.get("SERPER_KEY", "")                   # optional alternative to SerpAPI: serper.dev (no phone verification)
SERPER_URL = os.environ.get("SERPER_URL", "https://google.serper.dev/shopping")
SERPAPI_URL = os.environ.get("SERPAPI_URL", "https://serpapi.com/search.json")

# Reward rules (points)
POINTS = {
    "register": 50,
    "profile_complete": 50,
    "listing": 20,
    "listing_quality": 10,   # photo + description present
    "sale": 100,
    "sale_per_1000": 1,      # extra point per Rs 1000 of sale value
    "daily": 5,
}
POINT_VALUE_RS = 0.5          # 1 point = Rs 0.5 of discount
MAX_POINTS_DISCOUNT_PCT = 30  # points can cover at most 30% of an order
REGISTERED_FARMER_DISCOUNT_PCT = 5
LOW_WALLET_THRESHOLD = 500
TRANSPORT_RS_PER_QTL_KM = 0.30

LANGUAGES = [
    ("en", "English", "en-IN"), ("as", "Assamese · অসমীয়া", "as-IN"),
    ("bn", "Bengali · বাংলা", "bn-IN"), ("brx", "Bodo · बड़ो", "hi-IN"),
    ("doi", "Dogri · डोगरी", "hi-IN"), ("gu", "Gujarati · ગુજરાતી", "gu-IN"),
    ("hi", "Hindi · हिन्दी", "hi-IN"), ("kn", "Kannada · ಕನ್ನಡ", "kn-IN"),
    ("ks", "Kashmiri · کٲشُر", "ur-IN"), ("kok", "Konkani · कोंकणी", "hi-IN"),
    ("mai", "Maithili · मैथिली", "hi-IN"), ("ml", "Malayalam · മലയാളം", "ml-IN"),
    ("mni", "Manipuri · মৈতৈলোন্", "bn-IN"), ("mr", "Marathi · मराठी", "mr-IN"),
    ("ne", "Nepali · नेपाली", "ne-NP"), ("or", "Odia · ଓଡ଼ିଆ", "or-IN"),
    ("pa", "Punjabi · ਪੰਜਾਬੀ", "pa-IN"), ("sa", "Sanskrit · संस्कृतम्", "hi-IN"),
    ("sat", "Santali · ᱥᱟᱱᱛᱟᱲᱤ", "hi-IN"), ("sd", "Sindhi · سنڌي", "ur-IN"),
    ("ta", "Tamil · தமிழ்", "ta-IN"), ("te", "Telugu · తెలుగు", "te-IN"),
    ("ur", "Urdu · اردو", "ur-IN"),
]
LANGUAGE_NAMES = {c: n.split(" · ")[0] for c, n, _ in LANGUAGES}
