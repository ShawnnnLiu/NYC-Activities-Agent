import json
import uuid

from pydantic import TypeAdapter

from planner import config
from planner.memory.profiles import constraints_from_profile, get_profile
from planner.models import Candidate, Constraints, Plan

CANDIDATES_BY_DATE = TypeAdapter(dict[str, list[Candidate]])


class SessionNotFound(LookupError):
    pass


class ProfileNotFound(LookupError):
    pass


def new_id(prefix):
    return prefix + "_" + uuid.uuid4().hex[:12]


def timestamp():
    return config.now().isoformat(timespec="seconds")


def create_session(connection, profile_id=None):
    """Start a session. With a stored profile, its standing facts become the starting constraints."""
    session_id = new_id("s")
    created_at = timestamp()
    constraints = Constraints()
    if profile_id is not None:
        profile = get_profile(connection, profile_id)
        if profile is None:
            raise ProfileNotFound(profile_id)
        constraints = constraints_from_profile(profile)
    with connection:
        connection.execute(
            "INSERT INTO sessions (id, today, constraints_json, profile_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, config.today().isoformat(), constraints.model_dump_json(), profile_id, created_at, created_at),
        )
    return session_id


def load_session(connection, session_id):
    row = connection.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise SessionNotFound(session_id)
    plan = None
    if row["plan_json"] is not None:
        plan = Plan.model_validate_json(row["plan_json"])
    return {
        "id": row["id"],
        "profile_id": row["profile_id"],
        "constraints": Constraints.model_validate_json(row["constraints_json"]),
        "plan": plan,
        "candidates": CANDIDATES_BY_DATE.validate_json(row["candidates_json"]),
    }


def load_turns(connection, session_id, limit=None):
    rows = connection.execute(
        "SELECT id, role, text, outcome FROM turns WHERE session_id = ? ORDER BY seq",
        (session_id,),
    ).fetchall()
    turns = []
    for row in rows:
        turns.append(dict(row))
    if limit is not None:
        return turns[-limit:]
    return turns


def load_events_by_turn(connection, session_id):
    rows = connection.execute(
        "SELECT turn_id, event_json FROM step_events WHERE session_id = ? ORDER BY turn_id, seq",
        (session_id,),
    )
    events_by_turn = {}
    for row in rows:
        events_by_turn.setdefault(row["turn_id"], []).append(json.loads(row["event_json"]))
    return events_by_turn


def next_turn_seq(connection, session_id):
    row = connection.execute("SELECT MAX(seq) AS seq FROM turns WHERE session_id = ?", (session_id,)).fetchone()
    if row["seq"] is None:
        return 1
    return row["seq"] + 1


def insert_turn(connection, session_id, turn_id, role, text, outcome):
    connection.execute(
        "INSERT INTO turns (id, session_id, seq, role, text, outcome, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (turn_id, session_id, next_turn_seq(connection, session_id), role, text, outcome, timestamp()),
    )


def insert_events(connection, session_id, events):
    for event in events:
        connection.execute(
            "INSERT INTO step_events (session_id, turn_id, seq, event_json) VALUES (?, ?, ?, ?)",
            (session_id, event.turn_id, event.seq, event.model_dump_json()),
        )


def plan_json(plan):
    if plan is None:
        return None
    return plan.model_dump_json()


def candidates_json(candidates):
    return CANDIDATES_BY_DATE.dump_json(candidates).decode("utf-8")


def save_turn(connection, session_id, result):
    with connection:
        insert_turn(connection, session_id, new_id("t"), "user", result["message"], None)
        insert_turn(connection, session_id, result["turn_id"], "agent", result["reply"], result["outcome"])
        insert_events(connection, session_id, result["events"])
        if result["state_changed"]:
            connection.execute(
                "UPDATE sessions SET constraints_json = ?, plan_json = ?, plan_version = ?, candidates_json = ?, "
                "updated_at = ? WHERE id = ?",
                (
                    result["constraints"].model_dump_json(),
                    plan_json(result["plan"]),
                    plan_version(result["plan"]),
                    candidates_json(result["candidates"]),
                    timestamp(),
                    session_id,
                ),
            )


def plan_version(plan):
    if plan is None:
        return 0
    return plan.version


def save_swap(connection, session_id, plan, event, swap):
    with connection:
        connection.execute(
            "UPDATE sessions SET plan_json = ?, plan_version = ?, updated_at = ? WHERE id = ?",
            (plan.model_dump_json(), plan.version, timestamp(), session_id),
        )
        insert_events(connection, session_id, [event])
        connection.execute(
            "INSERT INTO swap_log (session_id, date, slot_id, from_candidate, to_candidate, ts) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, swap["date"], swap["slot_id"], swap["from_candidate"], swap["to_candidate"], timestamp()),
        )

