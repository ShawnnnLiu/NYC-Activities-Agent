from langgraph.runtime import Runtime

from planner.models import ReplyText
from planner.orchestrator.checks import reply_problems
from planner.orchestrator.formatting import (
    clock_label,
    date_label,
    plan_summary,
    selected_options,
    stop_count,
)
from planner.orchestrator.prompts import explain_prompt
from planner.orchestrator.state import call_model


def day_sentence(day):
    if not day.slots:
        sentence = "Nothing fit on " + date_label(day.date)
        if day.relax:
            sentence = sentence + "; there are " + day.relax[0].detail
        return sentence + "."
    first = selected_options(day)[0]
    return (
        date_label(day.date) + " has " + stop_count(len(day.slots)) + ", starting with " + first.title
        + " at " + clock_label(first.start_min) + "."
    )


def template_reply(plan, notes):
    sentences = list(notes)
    for day in plan.days:
        sentences.append(day_sentence(day))
    budget = plan.budget
    if budget.terms is not None and budget.limit_cents is not None:
        sentences.append("I read your budget as " + budget.terms.text + ".")
    if budget.unknown_price_items:
        sentences.append(str(budget.unknown_price_items) + " stops have no published price, so I can't confirm the plan fits your budget.")
    elif budget.status == "estimated":
        sentences.append("Some prices are estimates, counted at the higher amount.")
    if any(day.needs_verification for day in plan.days):
        sentences.append("A few more activities fit your day but have no published price; they are listed for you to check.")
    sentences.append("Each stop has alternatives in the panel that you can switch between.")
    return " ".join(sentences)


def explain(state, runtime: Runtime):
    services = runtime.context
    plan = state["plan"]
    outcome = "valid_plan"
    if plan.status != "valid":
        outcome = "partial_plan"
    plan_text = plan_summary(plan)
    notes = state.get("notes", [])
    if notes:
        plan_text = plan_text + "\nNotes to pass on: " + " ".join(notes)
    problems = []
    for attempt in range(2):
        prompt = explain_prompt(plan_text, outcome, state["constraints"].interests, problems)
        result = call_model(services, "explain", "explain_plan", "Wrote the summary", prompt, ReplyText, "lite")
        if result is None:
            continue
        problems = reply_problems(result.reply, plan, state["constraints"])
        if not problems:
            return {"outcome": outcome, "reply": result.reply.strip()}
        services.log.add("explain", "guardrail", "retry", "Rejected a summary that did not match the plan", {"problems": problems})
    services.log.add("explain", "code", "fallback", "Wrote the summary from a template")
    return {"outcome": outcome, "reply": template_reply(plan, notes)}
