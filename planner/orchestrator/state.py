import datetime
import time
from dataclasses import dataclass
from typing import TypedDict

from planner import config
from planner.llm import ModelCallFailed, ModelOutputInvalid
from planner.models import (
    Candidate,
    Constraints,
    ConstraintsPatch,
    GuardResult,
    Plan,
    StepEvent,
)


class TurnState(TypedDict, total=False):
    turn_id: str
    today: datetime.date
    message: str
    request: str
    had_plan: bool
    history: list[dict]
    constraints: Constraints
    extracted_patch: ConstraintsPatch
    plan: Plan | None
    candidates: dict[str, list[Candidate]]
    guard: GuardResult
    missing: list[str]
    notes: list[str]
    dates_to_plan: list[datetime.date]
    date_index: int
    instruction: str | None
    named_places: dict[str, list]
    must_do_asked: list[str]
    money_by_date: dict
    previous_plan: Plan | None
    refresh_dates: list[datetime.date]
    recheck_dates: list[datetime.date]
    day_options: dict
    filter_counts_by_date: dict[str, dict[str, int]]
    day_cap: int | None
    day_target: int | None
    retrieved_count: int
    filter_counts: dict[str, int]
    selection: dict
    outcome: str
    reply: str


class EventLog:
    def __init__(self, turn_id, listener=None):
        self.turn_id = turn_id
        self.events = []
        self.listener = listener

    def add(self, node, kind, status, label, detail=None, tool=None, started=None):
        duration_ms = None
        if started is not None:
            duration_ms = int((time.perf_counter() - started) * 1000)
        if detail is None:
            detail = {}
        event = StepEvent(
            seq=len(self.events) + 1,
            turn_id=self.turn_id,
            ts=config.now().isoformat(timespec="seconds"),
            node=node,
            kind=kind,
            tool=tool,
            status=status,
            label=label,
            detail=detail,
            duration_ms=duration_ms,
        )
        self.events.append(event)
        if self.listener is not None:
            self.listener(event)
        return event


@dataclass
class Services:
    connection: object
    llm: object
    travel: object
    log: EventLog
    embed_queries: object
    place_names: dict
    store_coverage: tuple
    model_calls_left: int = config.MODEL_CALLS_PER_TURN
    last_model_error: str | None = None
    live: object = None
    embed_documents: object = None


def call_model(services, node, call_name, label, prompt, schema, tier):
    if services.model_calls_left <= 0:
        services.log.add(node, "model", "skipped", label + ": skipped, the model-call budget is used up", {"call": call_name})
        return None
    services.model_calls_left = services.model_calls_left - 1
    started = time.perf_counter()
    try:
        result = services.llm.generate(prompt, schema, tier)
    except (ModelCallFailed, ModelOutputInvalid) as error:
        services.last_model_error = getattr(error, "code", None)
        detail = {"call": call_name, "error": type(error).__name__, "code": services.last_model_error}
        services.log.add(node, "model", "failed", label + ": failed", detail, started=started)
        return None
    services.log.add(node, "model", "ok", label, {"call": call_name}, started=started)
    return result


def call_model_with_retry(services, node, call_name, label, prompt, schema, tier):
    result = call_model(services, node, call_name, label, prompt, schema, tier)
    if result is not None:
        return result
    return call_model(services, node, call_name, label + " (retry)", prompt, schema, tier)
