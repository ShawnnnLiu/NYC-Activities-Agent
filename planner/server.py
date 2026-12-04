import argparse
import logging
import threading
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from planner import config, db, diagnostics
from planner.llm import GeminiClient
from planner.memory.profiles import (
    ProfileError,
    clear_profile,
    get_profile,
    list_profiles,
    save_profile,
)
from planner.memory.session import (
    ProfileNotFound,
    SessionNotFound,
    create_session,
    load_events_by_turn,
    load_session,
    load_turns,
)
from planner.orchestrator.formatting import preference_lines
from planner.orchestrator.nodes.input_check import cleaned_message
from planner.orchestrator.swap import SwapRejected, apply_swap, parse_date
from planner.orchestrator.turn import run_turn

FRONTEND_DIR = config.REPO_ROOT / "frontend"
LEGACY_FRONTEND_DIR = FRONTEND_DIR / "legacy"
FRONTEND_BUILD_DIR = FRONTEND_DIR / "dist"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000

logger = logging.getLogger("planner.server")

state = {"llm": None}
session_locks = {}
locks_guard = threading.Lock()


class MessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=config.MAX_REQUEST_CHARS)


class SessionRequest(BaseModel):
    profile_id: str | None = None


class ProfileRequest(BaseModel):
    # A partial update, checked field by field in planner/memory/profiles.py.
    updates: dict = Field(default_factory=dict)
    display_name: str | None = None


class SwapRequest(BaseModel):
    date: str
    slot_id: str
    candidate_id: str
    plan_version: int


def lock_for(session_id):
    with locks_guard:
        if session_id not in session_locks:
            session_locks[session_id] = threading.Lock()
        return session_locks[session_id]


def open_store():
    return db.connect()


def dump(value):
    if value is None:
        return None
    return value.model_dump(mode="json")


def event_dumps(events):
    dumped = []
    for event in events:
        dumped.append(event.model_dump(mode="json"))
    return dumped


@asynccontextmanager
async def lifespan(app):
    connection = db.connect()
    db.create_schema(connection)
    connection.close()
    state["llm"] = GeminiClient()
    health = diagnostics.basic_health()
    for section in ("database", "gemini"):
        for key in ("problem", "warning"):
            if health[section].get(key):
                logger.warning("%s: %s", section, health[section][key])
    yield


app = FastAPI(title="NYC Activities Planner", lifespan=lifespan)


@app.get("/api/health")
def health():
    """Cheap checks of local state. Makes no external calls."""
    report = diagnostics.basic_health()
    report["ok"] = report["database"]["ready"] and report["gemini"]["key_configured"]
    return report


@app.post("/api/sessions")
def start_session(request: SessionRequest | None = None):
    profile_id = None if request is None else request.profile_id
    connection = open_store()
    try:
        return {"session_id": create_session(connection, profile_id), "profile_id": profile_id}
    except ProfileNotFound as error:
        raise HTTPException(status_code=404, detail="That profile does not exist.") from error
    finally:
        connection.close()


@app.get("/api/profiles")
def profiles():
    connection = open_store()
    try:
        return {"profiles": list_profiles(connection)}
    finally:
        connection.close()


@app.get("/api/profiles/{profile_id}")
def read_profile(profile_id: str):
    connection = open_store()
    try:
        profile = get_profile(connection, profile_id)
    finally:
        connection.close()
    if profile is None:
        raise HTTPException(status_code=404, detail="That profile does not exist.")
    return profile


@app.put("/api/profiles/{profile_id}")
def write_profile(profile_id: str, request: ProfileRequest):
    connection = open_store()
    try:
        return save_profile(connection, profile_id, request.updates, request.display_name)
    except ProfileError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    finally:
        connection.close()


@app.delete("/api/profiles/{profile_id}")
def delete_profile(profile_id: str):
    connection = open_store()
    try:
        if not clear_profile(connection, profile_id):
            raise HTTPException(status_code=404, detail="That profile does not exist.")
        return {"deleted": profile_id}
    finally:
        connection.close()


@app.get("/api/sessions/{session_id}")
def read_session(session_id: str):
    connection = open_store()
    try:
        session = load_session(connection, session_id)
        events_by_turn = load_events_by_turn(connection, session_id)
        turns = []
        for turn in load_turns(connection, session_id):
            turn["events"] = events_by_turn.get(turn["id"], [])
            turns.append(turn)
        return {
            "session_id": session_id,
            "profile_id": session["profile_id"],
            "constraints": dump(session["constraints"]),
            "preferences": preference_lines(session["constraints"]),
            "plan": dump(session["plan"]),
            "turns": turns,
        }
    except SessionNotFound as error:
        raise HTTPException(status_code=404, detail="That session does not exist.") from error
    finally:
        connection.close()


@app.post("/api/sessions/{session_id}/messages")
def send_message(session_id: str, request: MessageRequest):
    if not cleaned_message(request.text):
        raise HTTPException(status_code=400, detail="The message is empty.")
    lock = lock_for(session_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A turn is already running for this session.")
    connection = open_store()
    try:
        result = run_turn(connection, session_id, request.text, state["llm"])
    except SessionNotFound as error:
        raise HTTPException(status_code=404, detail="That session does not exist.") from error
    finally:
        connection.close()
        lock.release()
    return {
        "turn_id": result["turn_id"],
        "outcome": result["outcome"],
        "text": result["reply"],
        "plan": dump(result["plan"]),
        "constraints": dump(result["constraints"]),
        "preferences": preference_lines(result["constraints"]),
        "events": event_dumps(result["events"]),
    }


@app.post("/api/sessions/{session_id}/swap")
def swap(session_id: str, request: SwapRequest):
    lock = lock_for(session_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A turn is running for this session.")
    connection = open_store()
    try:
        plan = apply_swap(connection, session_id, parse_date(request.date), request.slot_id, request.candidate_id, request.plan_version)
    except SessionNotFound as error:
        raise HTTPException(status_code=404, detail="That session does not exist.") from error
    except SwapRejected as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    finally:
        connection.close()
        lock.release()
    return {"plan": dump(plan), "warnings": []}


legacy_frontend = StaticFiles(directory=LEGACY_FRONTEND_DIR, html=True)
app.mount("/legacy", legacy_frontend, name="legacy_frontend")
frontend = StaticFiles(directory=FRONTEND_BUILD_DIR, html=True) if (FRONTEND_BUILD_DIR / "index.html").is_file() else legacy_frontend
app.mount("/", frontend, name="frontend")


def parse_arguments():
    parser = argparse.ArgumentParser(description="Serve the planner API and the front end.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    print(f"Serving the planner at http://{arguments.host}:{arguments.port} (Ctrl+C to stop)")
    uvicorn.run(app, host=arguments.host, port=arguments.port)


if __name__ == "__main__":
    main()
