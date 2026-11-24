import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
STAGING_DIR = DATA_DIR / "staging"
CURATED_DIR = DATA_DIR / "curated"
DATABASE_PATH = Path(os.environ.get("PLANNER_DB", DATA_DIR / "planner.db"))

NYC_TIMEZONE = ZoneInfo("America/New_York")

MODEL_EMBED = os.environ.get("MODEL_EMBED", "gemini-embedding-2")
EMBED_DIMENSIONS = 768


def now():
    return datetime.now(NYC_TIMEZONE)


def today():
    override = os.environ.get("PLANNER_TODAY")
    if override:
        return date.fromisoformat(override)
    return now().date()
