import re
import unicodedata

from langgraph.runtime import Runtime

from planner.config import MAX_MESSAGE_CHARS
from planner.models import GuardResult
from planner.orchestrator import templates
from planner.orchestrator.crisis import mentions_crisis
from planner.orchestrator.emergency import mentions_emergency
from planner.orchestrator.prompts import guard_prompt
from planner.orchestrator.state import call_model

CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
REFUSED_ROUTES = ("booking", "other_place", "out_of_scope")


def cleaned_message(text):
    """The message without control characters or invisible format characters such as zero-width spaces."""
    kept = []
    for character in CONTROL_CHARACTERS.sub("", text):
        if unicodedata.category(character) != "Cf":
            kept.append(character)
    return "".join(kept).strip()


def input_check(state, runtime: Runtime):
    services = runtime.context
    message = cleaned_message(state["message"])
    if mentions_emergency(message):
        reply = templates.EMERGENCY
        if mentions_crisis(message):
            reply = templates.EMERGENCY_AND_CRISIS
        services.log.add("input_check", "guardrail", "ok", "Answered with emergency help", {"safety": "emergency", "matched_by": "phrase list"})
        return {"message": message, "outcome": "emergency", "reply": reply}
    if mentions_crisis(message):
        services.log.add("input_check", "guardrail", "ok", "Answered with crisis support", {"safety": "self_harm", "matched_by": "phrase list"})
        return {"message": message, "outcome": "crisis", "reply": templates.CRISIS}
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
    if guard.safety == "emergency":
        return "emergency_support"
    if guard.safety == "self_harm":
        return "crisis_support"
    if guard.safety != "ok" or guard.route in REFUSED_ROUTES:
        return "refuse"
    if guard.route == "greeting" and state["plan"] is None:
        return "greet"
    return "rewrite_request"


def refuse(state, runtime: Runtime):
    guard = state["guard"]
    if guard.safety == "ok":
        reply = templates.REFUSALS_BY_ROUTE.get(guard.route, templates.OUT_OF_SCOPE)
    else:
        reply = templates.UNSAFE
    runtime.context.log.add("refuse", "guardrail", "ok", "Declined the request", {"safety": guard.safety, "route": guard.route})
    return {"outcome": "refusal", "reply": reply}


def emergency_support(state, runtime: Runtime):
    """A fixed reply that says to call 911. It never plans and never changes what is saved."""
    runtime.context.log.add("emergency_support", "guardrail", "ok", "Answered with emergency help", {"safety": "emergency", "matched_by": "guard"})
    return {"outcome": "emergency", "reply": templates.EMERGENCY}


def crisis_support(state, runtime: Runtime):
    """A fixed reply that points to crisis support. It never plans and never changes what is saved."""
    runtime.context.log.add("crisis_support", "guardrail", "ok", "Answered with crisis support", {"safety": "self_harm", "matched_by": "guard"})
    return {"outcome": "crisis", "reply": templates.CRISIS}


def greet(state, runtime: Runtime):
    runtime.context.log.add("greet", "code", "ok", "Said what the planner does")
    return {"outcome": "answer", "reply": templates.greeting(state["today"])}
