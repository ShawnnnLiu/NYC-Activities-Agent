"""Health checks. `basic_health` reads local state only and is cheap. `connectivity_check` makes real API calls."""

import datetime
import os
import sqlite3
import sys
import time

from pydantic import BaseModel

from planner import config, db, embeddings, env, llm

MIN_PYTHON = (3, 11)


class Ping(BaseModel):
    ok: bool


def python_status():
    version = sys.version_info
    supported = (version.major, version.minor) >= MIN_PYTHON
    return {"version": f"{version.major}.{version.minor}.{version.micro}", "supported": supported, "minimum": "3.11"}


def table_count(connection, query):
    return connection.execute(query).fetchone()[0]


def database_status(path=None):
    if path is None:
        path = config.DATABASE_PATH
    status = {"path": str(path), "ready": False}
    if not os.path.exists(path):
        status["problem"] = "The store does not exist yet. Run: python -m planner.ingest.load"
        return status
    try:
        connection = db.connect(path)
        try:
            events = table_count(connection, "SELECT COUNT(*) FROM events")
            venues = table_count(connection, "SELECT COUNT(*) FROM venues WHERE visitable = 1")
            neighborhoods = table_count(connection, "SELECT COUNT(*) FROM neighborhoods")
            coverage = connection.execute("SELECT MIN(date), MAX(date), MAX(fetched_at) FROM events").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        status["problem"] = "The store could not be read (" + type(error).__name__ + "). Rebuild it with: python -m planner.ingest.load"
        return status
    status.update({
        "events": events,
        "visitable_venues": venues,
        "neighborhoods": neighborhoods,
        "first_date": coverage[0],
        "last_date": coverage[1],
        "newest_fetch": coverage[2],
    })
    if neighborhoods == 0 or events + venues == 0:
        status["problem"] = "The store is empty. Run: python -m planner.ingest.load"
        return status
    status["ready"] = True
    today = config.today()
    if coverage[2] is not None:
        fetched = datetime.date.fromisoformat(coverage[2][:10])
        age_days = (today - fetched).days
        status["listings_age_days"] = age_days
        status["listings_stale"] = age_days > config.STALE_LISTINGS_DAYS
    if coverage[1] is not None and datetime.date.fromisoformat(coverage[1]) < today:
        status["warning"] = "Every event in the store is in the past. Refresh with: python -m planner.ingest.run --source all, then python -m planner.ingest.load"
    return status


def gemini_status():
    key_name = llm.configured_key_name()
    status = {
        "key_configured": key_name is not None,
        "key_variable": key_name,
        "key_source": env.source_of(key_name) if key_name else None,
        "models": {"main": config.MODEL_MAIN, "lite": config.MODEL_LITE, "embed": config.MODEL_EMBED},
        "embed_dimensions": config.EMBED_DIMENSIONS,
    }
    if key_name is None:
        status["problem"] = llm.ADVICE[llm.MISSING_KEY]
    elif all(os.environ.get(name) for name in config.API_KEY_NAMES):
        status["warning"] = "Both GOOGLE_API_KEY and GEMINI_API_KEY are set. The SDK uses GOOGLE_API_KEY."
    return status


def live_lookup_status():
    return {"configured": False, "detail": "Live lookup is not built in this version."}


def basic_health():
    return {
        "today": config.today().isoformat(),
        "python": python_status(),
        "database": database_status(),
        "gemini": gemini_status(),
        "live_lookup": live_lookup_status(),
    }


def timed(name, action):
    started = time.perf_counter()
    result = {"check": name}
    try:
        result.update(action())
        result["ok"] = True
    except Exception as error:  # noqa: BLE001 - every failure is reported, none is raised
        code = llm.classify(error)
        result.update({"ok": False, "code": code, "advice": llm.ADVICE.get(code, "Unexpected error: " + type(error).__name__)})
    result["ms"] = int((time.perf_counter() - started) * 1000)
    return result


def generation_check(client, model):
    def action():
        settings = llm.generation_config(Ping)
        response = client.models.generate_content(model=model, contents='Reply with {"ok": true}.', config=settings)
        Ping.model_validate_json(response.text or "")
        return {"model": model}
    return action


def embedding_check(client):
    def action():
        vectors = embeddings.embed_texts(client, [embeddings.query_text("jazz")], retry_wait_seconds=[])
        if vectors.shape != (1, config.EMBED_DIMENSIONS):
            raise RuntimeError("unexpected embedding shape " + str(vectors.shape))
        return {"model": config.MODEL_EMBED, "dimensions": int(vectors.shape[1])}
    return action


def connectivity_check(client=None):
    """Make one tiny generation call per model tier and one embedding call."""
    try:
        if client is None:
            client = llm.new_client()
    except llm.ModelCallFailed as error:
        return {"ok": False, "checks": [{"check": "gemini_key", "ok": False, "code": error.code, "advice": llm.ADVICE[error.code]}]}
    checks = [
        timed("generate_main", generation_check(client, config.MODEL_MAIN)),
        timed("generate_lite", generation_check(client, config.MODEL_LITE)),
        timed("embed", embedding_check(client)),
    ]
    return {"ok": all(check["ok"] for check in checks), "checks": checks}
