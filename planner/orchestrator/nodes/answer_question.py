from langgraph.runtime import Runtime

from planner.models import ReplyText
from planner.orchestrator import templates
from planner.orchestrator.checks import previous_reply, reply_problems
from planner.orchestrator.formatting import plan_summary
from planner.orchestrator.prompts import answer_prompt
from planner.orchestrator.state import call_model


def answer_question(state, runtime: Runtime):
    services = runtime.context
    plan_text = plan_summary(state["plan"])
    problems = []
    for attempt in range(2):
        prompt = answer_prompt(state["request"], state["history"], plan_text, state["constraints"], problems)
        result = call_model(services, "answer_question", "answer_question", "Answered from the current plan", prompt, ReplyText, "main")
        if result is None:
            continue
        problems = reply_problems(result.reply, state["plan"], state["constraints"], previous_reply(state["history"]))
        if not problems:
            return {"outcome": "answer", "reply": result.reply.strip()}
        services.log.add("answer_question", "guardrail", "retry", "Rejected an answer that did not match the plan", {"problems": problems})
    services.log.add("answer_question", "code", "fallback", "Could not confirm an answer")
    return {"outcome": "answer", "reply": templates.NO_ANSWER}
