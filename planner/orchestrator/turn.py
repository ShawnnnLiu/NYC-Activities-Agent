import datetime
import logging

from planner import config, embeddings
from planner.config import HISTORY_TURNS
from planner.live.lookup import LiveLookup
from planner.memory.knowledge import load_neighborhoods
from planner.memory.profiles import ProfileError, remember_profile_facts
from planner.memory.session import load_session, load_turns, new_id, save_turn
from planner.orchestrator import templates
from planner.orchestrator.constraints import (
    claimed_flags,
    load_place_names,
    normalized_interests,
)
from planner.orchestrator.graph import TURN_GRAPH
from planner.orchestrator.state import EventLog, Services
from planner.tools.get_travel import Travel

STATE_CHANGING_OUTCOMES = {"valid_plan", "partial_plan", "clarify"}
GRAPH_STEP_LIMIT = 60
PROFILE_FIELD_WORDS = {"add_flags": "discount eligibility", "age_band": "age group", "add_interests": "interests"}

logger = logging.getLogger(__name__)


def store_coverage(connection, today=None, live_lookup=False):
    """The dates a plan can cover: the stored events, extended by the planning horizon when venues or live listings can fill a day."""
    row = connection.execute("SELECT MIN(date) AS first, MAX(date) AS last FROM events").fetchone()
    first = None if row["first"] is None else datetime.date.fromisoformat(row["first"])
    last = None if row["last"] is None else datetime.date.fromisoformat(row["last"])
    venues = connection.execute("SELECT COUNT(*) FROM venues WHERE visitable = 1").fetchone()[0]
    if today is not None and (venues or live_lookup):
        horizon = today + datetime.timedelta(days=config.PLAN_HORIZON_DAYS)
        first = today if first is None else min(first, today)
        last = horizon if last is None else max(last, horizon)
    return first, last


def history_for(connection, session_id):
    history = []
    for turn in load_turns(connection, session_id, limit=HISTORY_TURNS):
        history.append({"role": turn["role"], "text": turn["text"]})
    return history


def build_services(connection, llm, log, embed_queries, live=None, embed_documents=None):
    neighborhoods = load_neighborhoods(connection)
    return Services(
        connection=connection,
        llm=llm,
        travel=Travel(connection, neighborhoods),
        log=log,
        embed_queries=embed_queries,
        place_names=load_place_names(connection),
        store_coverage=store_coverage(connection, config.today(), live is not None),
        live=live,
        embed_documents=embed_documents,
    )


def default_live(connection, log):
    if not config.LIVE_LOOKUP:
        return None
    return LiveLookup(connection, log)


def remember_profile(connection, profile_id, patch, constraints, log):
    """Write facts supplied on this turn, including an explicit restatement of a seeded fact."""
    flags = claimed_flags(patch.eligibility or [])
    interests = [interest for interest in normalized_interests(patch.interests or []) if interest in constraints.interests]
    try:
        changed = remember_profile_facts(connection, profile_id, flags, interests, patch.age_band)
    except ProfileError as error:
        log.add("memory", "memory", "failed", "Profile not updated: " + str(error))
        return
    if changed:
        words = [PROFILE_FIELD_WORDS[field] for field in sorted(changed)]
        log.add("memory", "memory", "ok", "Saved to your profile: " + ", ".join(words), {"updates": changed})


def run_turn(connection, session_id, message, llm, embed_queries=embeddings.embed_queries, listener=None, live=default_live, embed_documents=embeddings.embed_documents):
    session = load_session(connection, session_id)
    turn_id = new_id("t")
    log = EventLog(turn_id, listener)
    if callable(live):
        live = live(connection, log)
    services = build_services(connection, llm, log, embed_queries, live, embed_documents)
    start_state = {
        "turn_id": turn_id,
        "today": config.today(),
        "message": message,
        "history": history_for(connection, session_id),
        "constraints": session["constraints"],
        "plan": session["plan"],
        "had_plan": session["plan"] is not None,
        "candidates": session["candidates"],
    }
    try:
        final_state = TURN_GRAPH.invoke(start_state, context=services, config={"recursion_limit": GRAPH_STEP_LIMIT})
    except Exception:
        logger.exception("Turn %s failed", turn_id)
        log.add("turn", "code", "failed", "The turn stopped on an unexpected error")
        final_state = {**start_state, "outcome": "error", "reply": templates.ERROR}
    result = {
        "turn_id": turn_id,
        "message": final_state["message"],
        "outcome": final_state["outcome"],
        "reply": final_state["reply"],
        "constraints": final_state["constraints"],
        "plan": final_state["plan"],
        "candidates": final_state["candidates"],
        "events": log.events,
        "state_changed": final_state["outcome"] in STATE_CHANGING_OUTCOMES,
    }
    patch = final_state.get("extracted_patch")
    if result["state_changed"] and session["profile_id"] is not None and patch is not None:
        remember_profile(connection, session["profile_id"], patch, result["constraints"], log)
    save_turn(connection, session_id, result)
    if not result["state_changed"]:
        result["constraints"] = session["constraints"]
        result["plan"] = session["plan"]
    return result
