"""
Browsewright — Configuration
Constants, behavioral archetypes, vendor budgets, detection signatures.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the current working dir / parents (covers `bw` run anywhere),
# then from the repo root (the standard location, one level above this package),
# then from inside the package (legacy fallback). First value wins; later calls
# do not override already-set vars.
load_dotenv()
load_dotenv(Path(__file__).parent.parent / ".env")
load_dotenv(Path(__file__).parent / ".env")

# ── LLM ──────────────────────────────────────────────────────────────────────
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
FAST_MODEL  = "claude-haiku-4-5-20251001"   # System 2 routine decisions
SMART_MODEL = "claude-sonnet-4-6"            # Complex navigation / form fill

# ── Runtime defaults (overridable per-call via search() kwargs) ───────────────
DEFAULT_HEADLESS      = True   # run Chrome without a visible window (server-safe)
DEFAULT_POLITE        = True   # respect robots.txt + rate-limit + no CDN bypass
DEFAULT_USE_COMMON_CRAWL = False  # CC stage adds latency and rarely hits; opt-in

# ── Polite mode ───────────────────────────────────────────────────────────────
POLITE_MIN_INTERVAL_S = 2.0   # min seconds between requests to the same host
POLITE_USER_AGENT     = "Browsewright-bot"  # identity used for robots.txt checks

# ── Persona defaults ──────────────────────────────────────────────────────────
DEFAULT_READING_WPM = 238   # average adult silent reading speed
DEFAULT_TYPING_WPM  = 45    # average non-touch typist
ERROR_RATE          = 0.04  # 4 % of keystrokes are mis-typed then corrected

# ── Behavioral archetypes ─────────────────────────────────────────────────────
# Each value is (mean, std) — sampled with random.gauss() at runtime
ARCHETYPES: dict[str, dict] = {
    "ecommerce": {
        "scroll_velocity_px_s": (300, 80),
        "dwell_multiplier":      (1.0, 0.2),
        "click_precision_px":    (3.0, 1.5),
        "typing_wpm":            (45,  10),
        "image_dwell_s":         (1.2, 0.4),
    },
    "social": {
        "scroll_velocity_px_s": (600, 150),
        "dwell_multiplier":      (0.4, 0.1),
        "click_precision_px":    (5.0, 2.0),
        "typing_wpm":            (62,  12),
        "image_dwell_s":         (0.8, 0.3),
    },
    "finance": {
        "scroll_velocity_px_s": (150,  40),
        "dwell_multiplier":      (2.5, 0.5),
        "click_precision_px":    (2.0, 0.8),
        "typing_wpm":            (38,   8),
        "image_dwell_s":         (3.0, 1.0),
    },
    "research": {
        "scroll_velocity_px_s": (200,  60),
        "dwell_multiplier":      (2.0, 0.4),
        "click_precision_px":    (3.0, 1.2),
        "typing_wpm":            (55,  10),
        "image_dwell_s":         (2.0, 0.8),
    },
    "saas": {
        "scroll_velocity_px_s": (250,  70),
        "dwell_multiplier":      (1.2, 0.3),
        "click_precision_px":    (2.0, 0.8),
        "typing_wpm":            (58,  10),
        "image_dwell_s":         (1.5, 0.5),
    },
    "news": {
        "scroll_velocity_px_s": (400, 100),
        "dwell_multiplier":      (0.8, 0.2),
        "click_precision_px":    (4.0, 1.5),
        "typing_wpm":            (50,  10),
        "image_dwell_s":         (1.0, 0.4),
    },
}

# domain-keyword → archetype mapping (used by classifier)
DOMAIN_ARCHETYPE_HINTS: dict[str, str] = {
    "shop": "ecommerce", "store": "ecommerce", "amazon": "ecommerce",
    "ebay": "ecommerce", "etsy": "ecommerce", "buy": "ecommerce",
    "twitter": "social", "reddit": "social", "instagram": "social",
    "facebook": "social", "tiktok": "social", "linkedin": "social",
    "bank": "finance", "trading": "finance", "invest": "finance",
    "stock": "finance", "crypto": "finance", "finance": "finance",
    "arxiv": "research", "scholar": "research", "docs": "research",
    "wikipedia": "research", "pubmed": "research", "github": "saas",
    "notion": "saas", "slack": "saas", "jira": "saas",
    "news": "news", "cnn": "news", "bbc": "news", "techcrunch": "news",
}

# ── Per-vendor session budgets ────────────────────────────────────────────────
VENDOR_BUDGETS: dict[str, dict] = {
    "cloudflare_free":       {"max_pages": 30, "max_actions_per_hour": 200},
    "cloudflare_enterprise": {"max_pages": 15, "max_actions_per_hour":  80},
    "datadome":              {"max_pages": 10, "max_actions_per_hour":  60},
    "akamai":                {"max_pages": 12, "max_actions_per_hour":  70},
    "human":                 {"max_pages": 20, "max_actions_per_hour": 120},
    "kasada":                {"max_pages":  0, "max_actions_per_hour":   0},
    "none":                  {"max_pages": 50, "max_actions_per_hour": 400},
}

# ── Cloudflare IP ranges (for origin-exposure check) ─────────────────────────
CF_IP_PREFIXES: list[str] = [
    "104.16.", "104.17.", "104.18.", "104.19.", "104.20.", "104.21.",
    "172.64.", "172.65.", "172.66.", "172.67.", "172.68.", "172.69.",
    "198.41.", "162.158.", "141.101.", "108.162.", "190.93.", "188.114.",
]

# ── Common Crawl ──────────────────────────────────────────────────────────────
CC_INDEX_URL   = "https://index.commoncrawl.org/CC-MAIN-2025-18-index"
CC_DATA_BASE   = "https://data.commoncrawl.org"
CC_MAX_AGE_DAYS = 45   # skip cache older than this

# ── API discovery probe paths ─────────────────────────────────────────────────
API_PROBE_PATHS: list[str] = [
    "/api/v1", "/api/v2", "/api/v3", "/api",
    "/graphql", "/query", "/search.json",
    "/_next/data", "/wp-json/wp/v2/posts",
    "/feed", "/rss", "/rss.xml", "/atom.xml",
    "/openapi.json", "/swagger.json",
    "/.well-known/api", "/api/search", "/api/items",
]

# ── Vendor header signatures ──────────────────────────────────────────────────
VENDOR_HEADER_SIGS: dict[str, str] = {
    "cf-ray":              "cloudflare",
    "cf-cache-status":     "cloudflare",
    "cf-mitigated":        "cloudflare_enterprise",
    "x-datadome-cid":      "datadome",
    "x-datadome":          "datadome",
    "x-kpsdk-ct":          "kasada",
    "x-kpsdk-sc":          "kasada",
    "x-akamai-transformed":"akamai",
    "akamai-cache-status": "akamai",
    "x-px-":               "human",
    "_pxhd":               "human",
}

VENDOR_BODY_SIGS: dict[str, str] = {
    "datadome":   "datadome",
    "kpsdk":      "kasada",
    "_abck":      "akamai",
    "px-captcha": "human",
    "_pxvid":     "human",
}

# ── Immune system — detection signals ────────────────────────────────────────
DETECTION_STATUS_CODES = {403, 429, 503, 999}
DETECTION_REDIRECT_KEYWORDS = ["/blocked", "/captcha", "/verify", "/challenge", "/denied"]
DETECTION_BODY_KEYWORDS = [
    "access denied", "bot detected", "unusual traffic",
    "human verification", "are you a robot", "ddos protection",
    "cloudflare ray id", "blocked by", "security check",
]
