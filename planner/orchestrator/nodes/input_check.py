import re

from langgraph.runtime import Runtime

from planner.config import MAX_MESSAGE_CHARS
from planner.models import GuardResult
from planner.orchestrator import templates
from planner.orchestrator.prompts import guard_prompt
from planner.orchestrator.state import call_model

CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def input_check(state, runtime: Runtime):
    services = runtime.context
    message = CONTROL_CHARACTERS.sub("", state["message"]).strip()
    if len(message) > MAX_MESSAGE_CHARS:
        services.log.add("input_check", "guardrail", "ok", "Refused a message over the length limit", {"chars": len(message)})
        too_long = GuardResult(reason="too long", safety="ok", route="out_of_scope")
        return {"message": message, "guard": too_long, "outcome": "refusal", "reply": templates.TOO_LONG}
    prompt = guard_prompt(message, state["history"], state["plan"] is not None)
    guard = call_model(services, "input_check", "guard_route", "Checked the request", prompt, GuardResult, "lite")
    if guard is None:
        return {"message": message, "outcome": "error", "reply": templates.model_error(services.last_model_error)}
    detail = {"safety": guard.safety, "route": guard.route}
    services.log.add("input_check", "guardrail", "ok", "Labeled the request as " + guard.route.replace("_", " "), detail)
    return {"message": message, "guard": guard}


def route(state):
    if state.get("outcome") is not None:
        return "done"
    guard = state["guard"]
    if guard.safety != "ok" or guard.route == "out_of_scope":
        return "refuse"
    if guard.route == "question":
        return "answer_question"
    return "fill_constraints"


def refuse(state, runtime: Runtime):
    guard = state["guard"]
    if guard.safety == "ok":
        reply = templates.OUT_OF_SCOPE
    else:
        reply = templates.UNSAFE
    runtime.context.log.add("refuse", "guardrail", "ok", "Declined the request", {"safety": guard.safety, "route": guard.route})
    return {"outcome": "refusal", "reply": reply}
