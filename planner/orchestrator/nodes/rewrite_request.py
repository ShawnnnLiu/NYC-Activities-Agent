from langgraph.runtime import Runtime

from planner.models import RewrittenRequest
from planner.orchestrator.formatting import plan_summary
from planner.orchestrator.prompts import rewrite_prompt
from planner.orchestrator.state import call_model

MAX_REQUEST_CHARS = 600
LABEL_CHARS = 140


def shortened(text):
    if len(text) <= LABEL_CHARS:
        return text
    return text[:LABEL_CHARS].rstrip() + "..."


def rewrite_request(state, runtime: Runtime):
    services = runtime.context
    message = state["message"]
    if not state["history"]:
        services.log.add("rewrite_request", "code", "skipped", "Used the message as written, since nothing came before it")
        return {"request": message}
    prompt = rewrite_prompt(message, state["history"], state["today"], state["constraints"], plan_summary(state["plan"]))
    result = call_model(services, "rewrite_request", "rewrite_request", "Rewrote the message with the conversation", prompt, RewrittenRequest, "lite")
    if result is None or not result.request.strip() or len(result.request) > MAX_REQUEST_CHARS:
        services.log.add("rewrite_request", "code", "fallback", "Used the message as written")
        return {"request": message}
    request = result.request.strip()
    services.log.add("rewrite_request", "code", "ok", "Read it as: " + shortened(request), {"request": shortened(request)})
    return {"request": request}


def after_rewrite(state):
    if state["guard"].route in ("question", "greeting"):
        return "answer_question"
    return "fill_constraints"
