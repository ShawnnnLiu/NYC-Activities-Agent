import datetime
import logging

from planner import config, embeddings
from planner.config import HISTORY_TURNS
from planner.memory.knowledge import load_neighborhoods
from planner.memory.session import load_session, load_turns, new_id, save_turn
from planner.orchestrator import templates
from planner.orchestrator.constraints import load_place_names
from planner.orchestrator.graph import TURN_GRAPH
from planner.orchestrator.state import EventLog, Services
from planner.tools.get_travel import Travel

STATE_CHANGING_OUTCOMES = {"valid_plan", "partial_plan", "clarify"}
GRAPH_STEP_LIMIT = 60

logger = logging.getLogger(__name__)


def store_coverage(connection):
    row = connection.execute("SELECT MIN(date) AS first, MAX(date) AS last FROM events").fetchone()
    if row["first"] is None:
        return None, None
    return datetime.date.fromisoformat(row["first"]), datetime.date.fromisoformat(row["last"])


def history_for(connection, session_id):
    history = []
    for turn in load_turns(connection, session_id, limit=HISTORY_TURNS):
        history.append({"role": turn["role"], "text": turn["text"]})
    return history


def build_services(connection, llm, log, embed_queries):
    neighborhoods = load_neighborhoods(connection)
    return Services(
        connection=connection,
        llm=llm,
        travel=Travel(connection, neighborhoods),
        log=log,
        embed_queries=embed_queries,
        place_names=load_place_names(connection),
        store_coverage=store_coverage(connection),
    )


def run_turn(connection, session_id, message, llm, embed_queries=embeddings.embed_queries, listener=None):
    session = load_session(connection, session_id)
    turn_id = new_id("t")
    log = EventLog(turn_id, listener)
    services = build_services(connection, llm, log, embed_queries)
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
    save_turn(connection, session_id, result)
    if not result["state_changed"]:
        result["constraints"] = session["constraints"]
        result["plan"] = session["plan"]
    return result
