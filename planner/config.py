import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from planner.env import load_env_file

# Load .env before any setting below is read. Variables already in the environment take precedence.
if not os.environ.get("PLANNER_SKIP_DOTENV"):
    load_env_file()

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
STAGING_DIR = DATA_DIR / "staging"
CURATED_DIR = DATA_DIR / "curated"
DATABASE_PATH = Path(os.environ.get("PLANNER_DB", DATA_DIR / "planner.db"))

NYC_TIMEZONE = ZoneInfo("America/New_York")

MODEL_EMBED = os.environ.get("MODEL_EMBED", "gemini-embedding-2")
EMBED_DIMENSIONS = 768
# Both defaults are stable models that accept thinking_level "minimal": https://ai.google.dev/gemini-api/docs/thinking
MODEL_LITE = os.environ.get("MODEL_LITE", "gemini-3.5-flash-lite")
MODEL_MAIN = os.environ.get("MODEL_MAIN", "gemini-3.6-flash")
API_KEY_NAMES = ("GOOGLE_API_KEY", "GEMINI_API_KEY")
# The listings in the store are considered stale after this many days.
STALE_LISTINGS_DAYS = 7
# Live listing and price lookups during planning. Set PLANNER_LIVE_LOOKUP=0 to plan from the store only.
LIVE_LOOKUP = os.environ.get("PLANNER_LIVE_LOOKUP", "1") != "0"
# A sourced price counts as verified for this many days after it was last confirmed on the source's page.
PRICE_FRESH_DAYS = 14
# How far ahead a date can be planned when venues or live listings can fill it.
PLAN_HORIZON_DAYS = 60

MAX_DATES = 3
MAX_MESSAGE_CHARS = 2000
# Longer request bodies are rejected at the API, so a refused message stays small enough to keep in the turn log.
MAX_REQUEST_CHARS = 20000
HISTORY_TURNS = 6
SEARCH_LIMIT = 60
PROMPT_CANDIDATES = 30
PROMPT_CANDIDATES_PER_CATEGORY = 8
SLOTS_BY_PACE = {"relaxed": 3, "normal": 4, "packed": 6}
MINUTES_PER_STOP_BY_PACE = {"relaxed": 150, "normal": 100, "packed": 75}
MAX_STOPS_PER_DAY = 8
FREE_STRETCH_MIN = 120
OPTIONS_PER_SLOT = 3
MAX_PICKS_PER_CATEGORY = 2
MODEL_CALLS_PER_TURN = 10
MODEL_TIMEOUT_SECONDS = 20
MIN_WINDOW_MIN = 60
ARRIVAL_BUFFER_MIN = 10
MAX_BUDGET_USD_WITHOUT_CONFIRMING = 10000


def now():
    return datetime.now(NYC_TIMEZONE)


def today():
    override = os.environ.get("PLANNER_TODAY")
    if override:
        return date.fromisoformat(override)
    clock = os.environ.get("PLANNER_NOW")
    if clock:
        return datetime.fromisoformat(clock).date()
    return now().date()


def planning_now():
    """The time today's free hours are planned from: PLANNER_NOW when set, none when PLANNER_TODAY pretends it is
    another day, so a demo on saved listings plans the whole day, and otherwise the current time in New York."""
    clock = os.environ.get("PLANNER_NOW")
    if clock:
        return datetime.fromisoformat(clock)
    if os.environ.get("PLANNER_TODAY"):
        return None
    return now()
