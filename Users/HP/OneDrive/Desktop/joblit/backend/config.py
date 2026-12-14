"""Configuration. Everything is env-driven; sane defaults so it runs with zero setup."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = os.getenv("JOBPILOT_DB", str(DATA_DIR / "jobpilot.db"))

# --- Claude -----------------------------------------------------------------
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
MODEL_SMART = os.getenv("JOBPILOT_MODEL_SMART", "claude-sonnet-4-5-20250929")
MODEL_FAST = os.getenv("JOBPILOT_MODEL_FAST", "claude-haiku-4-5-20251001")

# With no API key the app runs in MOCK mode: deterministic stub responses so you
# can click through the entire product with zero cost and zero setup.
MOCK_MODE = not bool(ANTHROPIC_API_KEY)

# --- Job sources ------------------------------------------------------------
ADZUNA_APP_ID = os.getenv("ADZUNA_APP_ID", "").strip()
ADZUNA_APP_KEY = os.getenv("ADZUNA_APP_KEY", "").strip()
ADZUNA_COUNTRY = os.getenv("ADZUNA_COUNTRY", "in")  # in | us | gb | ...

# Public Greenhouse boards. Free, no key, highest-quality listings.
GREENHOUSE_BOARDS = [
    b.strip() for b in os.getenv(
        "GREENHOUSE_BOARDS", "stripe,databricks,figma,ramp,vercel"
    ).split(",") if b.strip()
]

USE_MOCK_JOBS = os.getenv("JOBPILOT_MOCK_JOBS", "1") == "1"

# --- Agent tuning -----------------------------------------------------------
MAX_INTAKE_QUESTIONS = 8      # hard cap, enforced in code not in the prompt
PREFILTER_KEEP = 40           # how many jobs survive to LLM rubric scoring
RUBRIC_BATCH_SIZE = 8         # jobs per Claude call
INSTANT_ALERT_THRESHOLD = 85
DIGEST_THRESHOLD = 70
MAX_INSTANT_ALERTS_PER_DAY = 3

# Rates in USD per million tokens (Aug 2026). Used for the cost ledger.
PRICES = {
    "claude-sonnet-4-5-20250929": (3.0, 15.0),
    "claude-sonnet-5": (3.0, 15.0),
    "claude-haiku-4-5-20251001": (1.0, 5.0),
}

DEMO_USER = "demo"            # prototype is single-user; no auth
