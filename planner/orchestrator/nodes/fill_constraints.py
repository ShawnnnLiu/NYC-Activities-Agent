from langgraph.runtime import Runtime

from planner.budget import budget_terms
from planner.memory.session import new_id
from planner.models import Budget, ConstraintsPatch, Plan
from planner.orchestrator import templates
from planner.orchestrator.constraints import dates_to_plan, merge_patch, missing_fields
from planner.orchestrator.formatting import plan_summary
from planner.orchestrator.prompts import extract_prompt
from planner.orchestrator.state import call_model_with_retry


def empty_budget(constraints):
    terms = budget_terms(constraints)
    return Budget(
        limit_cents=terms.limit_cents,
        admissions_cents=0,
        transport_cents=0,
        total_cents=0,
        remaining_cents=terms.limit_cents,
        potential_savings_cents=0,
        unknown_price_items=0,
        terms=terms,
    )


def working_plan(previous_plan, constraints, replanned_dates):
    kept_days = []
    plan_id = new_id("p")
    version = 1
    if previous_plan is not None:
        plan_id = previous_plan.plan_id
        version = previous_plan.version + 1
        for day in previous_plan.days:
            if day.date in constraints.dates and day.date not in replanned_dates:
                kept_days.append(day)
    return Plan(plan_id=plan_id, version=version, status="valid", budget=empty_budget(constraints), days=kept_days)


def kept_candidates(candidates, constraints):
    kept = {}
    for plan_date in constraints.dates:
        iso = plan_date.isoformat()
        if iso in candidates:
            kept[iso] = candidates[iso]
    return kept


def understood_fields(constraints):
    fields = {}
    if constraints.dates:
        dates = []
        for plan_date in constraints.dates:
            dates.append(plan_date.isoformat())
        fields["dates"] = dates
    if constraints.start is not None:
        fields["start"] = constraints.start.neighborhood_id
    if constraints.budget_no_limit:
        fields["budget"] = "no limit"
    elif constraints.budget_cents is not None:
        fields["budget_cents"] = constraints.budget_cents
        fields["budget"] = budget_terms(constraints).text
    if constraints.party_size > 1:
        fields["party_size"] = constraints.party_size
    if constraints.eligibility:
        fields["eligibility"] = constraints.eligibility
    if constraints.interests:
        fields["interests"] = constraints.interests
    return fields


def fill_constraints(state, runtime: Runtime):
    services = runtime.context
    prompt = extract_prompt(state["message"], state["history"], state["today"], state["constraints"], plan_summary(state["plan"]))
    patch = call_model_with_retry(services, "fill_constraints", "extract_constraints", "Read the planning details", prompt, ConstraintsPatch, "main")
    if patch is None:
        return {"outcome": "error", "reply": templates.model_error(services.last_model_error)}
    constraints, notes = merge_patch(state["constraints"], patch, state["today"], services.store_coverage, services.place_names)
    missing = missing_fields(constraints)
    services.log.add("fill_constraints", "code", "ok", "Resolved the planning details", {"understood": understood_fields(constraints), "missing": missing})
    if missing:
        return {
            "constraints": constraints,
            "missing": missing,
            "notes": notes,
            "outcome": "clarify",
            "reply": templates.clarify(missing, notes),
        }
    replanned_dates = dates_to_plan(state["constraints"], constraints, state["plan"], patch.change)
    refresh = bool(patch.refresh_listings)
    if refresh:
        replanned_dates = list(constraints.dates)
    if not replanned_dates:
        services.log.add("fill_constraints", "code", "skipped", "Kept the current plan because nothing in it changed")
        return {"constraints": constraints, "missing": [], "notes": notes, "dates_to_plan": []}
    instruction = None
    if patch.change is not None:
        instruction = patch.change.instruction
    return {
        "constraints": constraints,
        "missing": [],
        "notes": notes,
        "dates_to_plan": replanned_dates,
        "date_index": 0,
        "instruction": instruction,
        "refresh": refresh,
        "previous_plan": state["plan"],
        "plan": working_plan(state["plan"], constraints, replanned_dates),
        "candidates": kept_candidates(state["candidates"], constraints),
    }


def after_constraints(state):
    if state.get("outcome") is not None:
        return "done"
    if not state["dates_to_plan"]:
        return "explain"
    return "retrieve_and_price"
