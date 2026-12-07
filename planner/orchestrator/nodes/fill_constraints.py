from langgraph.runtime import Runtime

from planner import config
from planner.budget import budget_terms, set_aside_note
from planner.memory.knowledge import closure_day_name, early_closing_day_name
from planner.memory.session import new_id
from planner.models import Budget, ConstraintsPatch, Plan
from planner.orchestrator import templates
from planner.orchestrator.constraints import (
    dates_to_plan,
    merge_patch,
    missing_fields,
    normalized_names,
    party_size_refused,
    refresh_dates,
    verified_eligibility,
    with_explicit_budget_words,
    with_stated_per_person_amount,
    with_stated_sign,
)
from planner.orchestrator.formatting import date_label, money, plan_summary
from planner.orchestrator.matching import resolve_named_places, store_places
from planner.orchestrator.plan_updates import day_on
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
    if constraints.avoid_categories:
        fields["avoid_categories"] = constraints.avoid_categories
    if constraints.prefer_categories:
        fields["prefer_categories"] = constraints.prefer_categories
    return fields


def dates_keeping_picks(refreshed, changed_dates, plan):
    """Refreshed dates that keep their picks: they already have stops and nothing else in the message replans them."""
    kept = []
    for plan_date in refreshed:
        if plan_date in changed_dates:
            continue
        day = day_on(plan, plan_date)
        if day is not None and day.slots:
            kept.append(plan_date)
    return kept


def in_plan_order(all_dates, chosen):
    ordered = []
    for plan_date in all_dates:
        if plan_date in chosen and plan_date not in ordered:
            ordered.append(plan_date)
    return ordered


def iso_dates(dates):
    texts = []
    for plan_date in dates:
        texts.append(plan_date.isoformat())
    return texts


def date_labels(dates):
    labels = []
    for plan_date in dates:
        labels.append(date_label(plan_date))
    return " and ".join(labels)


def change_places(patch, constraints):
    """Places the user asks to add or swap in with this change, other than ones they already insisted on. They count
    as asked for this turn only, so a later change can drop them again."""
    if patch.change is None:
        return []
    known = set()
    for name in constraints.must_do:
        known.add(name.lower())
    places = []
    for name in normalized_names(patch.change.places):
        if name.lower() not in known:
            places.append(name)
    return places


def named_places(services, phrases):
    if not phrases:
        return {}
    return resolve_named_places(phrases, store_places(services.connection))


def must_do_asked(patch, constraints):
    """The places the user insisted on in this message, as the constraints now spell them."""
    if not patch.must_do:
        return []
    asked = set()
    for name in patch.must_do:
        asked.add(" ".join(name.split())[:40].lower())
    found = []
    for name in constraints.must_do:
        if name.lower() in asked:
            found.append(name)
    return found


DISCOUNT_WORDS = {
    "student": "student prices",
    "senior": "senior prices",
    "idnyc": "IDNYC benefits",
    "library_card": "library card passes",
    "nyc_resident": "New York resident prices",
}


def unclaimed_note(flags):
    """What to tell a user who asked for a discount without saying they hold it."""
    words = []
    for flag in flags:
        words.append(DISCOUNT_WORDS[flag])
    return "I only count a discount when you tell me you qualify, as in \"I'm a student\", so I didn't add " + templates.join_phrases(words) + "."


def holiday_notes(plan_dates):
    """What to say about a holiday among the dates being planned: which places are left out, or to check hours."""
    notes = []
    for plan_date in plan_dates:
        closure = closure_day_name(plan_date)
        early = early_closing_day_name(plan_date)
        if closure is not None:
            notes.append("Many places close on " + closure + ", so on " + date_label(plan_date) + " I left out indoor places whose holiday hours I haven't checked.")
        elif early is not None:
            notes.append("Many places close early on " + early + ", so check each place's hours before you go on " + date_label(plan_date) + ".")
    return notes


def fill_constraints(state, runtime: Runtime):
    services = runtime.context
    prompt = extract_prompt(state["request"], state["message"], state["today"], state["constraints"], plan_summary(state["plan"]))
    patch = call_model_with_retry(services, "fill_constraints", "extract_constraints", "Read the planning details", prompt, ConstraintsPatch, "main")
    if patch is None:
        return {"outcome": "error", "reply": templates.model_error(services.last_model_error)}
    patch, unclaimed = verified_eligibility(patch, state["message"])
    if unclaimed:
        services.log.add("fill_constraints", "guardrail", "ok", "Left out discounts the user asked for without saying they qualify", {"flags": unclaimed})
    model_budget_usd = patch.budget_usd
    patch = with_stated_per_person_amount(patch, state["message"], state["constraints"])
    if patch.budget_usd != model_budget_usd:
        user_cents = round(patch.budget_usd * 100)
        label = "Read the budget as the " + money(user_cents) + " per person the user wrote"
        services.log.add("fill_constraints", "guardrail", "ok", label, {"model_read_usd": model_budget_usd, "user_wrote_usd": patch.budget_usd})
    patch = with_explicit_budget_words(with_stated_sign(patch, state["message"]), state["message"])
    has_plan = state["plan"] is not None
    constraints, notes = merge_patch(state["constraints"], patch, state["today"], services.store_coverage, services.place_names, config.planning_now(), has_plan)
    if unclaimed:
        notes.append(unclaimed_note(unclaimed))
    missing = missing_fields(constraints)
    if party_size_refused(patch):
        missing.append("party_size")
    services.log.add("fill_constraints", "code", "ok", "Resolved the planning details", {"understood": understood_fields(constraints), "missing": missing})
    if "budget_room" in missing:
        notes.append(set_aside_note(budget_terms(constraints)))
    if missing:
        return {
            "constraints": constraints,
            "extracted_patch": patch,
            "missing": missing,
            "notes": notes,
            "outcome": "clarify",
            "reply": templates.clarify(missing, notes),
        }
    if constraints.strict_budget or constraints.budget_cents == 0:
        notes.append("I used stops with a published price or confirmed free entry for your hard cap.")
    changed_dates = dates_to_plan(state["constraints"], constraints, state["plan"], patch.change)
    refreshed = []
    if patch.refresh is not None:
        refreshed = refresh_dates(patch.refresh, constraints)
    rechecked = dates_keeping_picks(refreshed, changed_dates, state["plan"])
    replanned_dates = in_plan_order(constraints.dates, changed_dates + refreshed)
    if refreshed:
        detail = {"dates": iso_dates(refreshed), "keeping_picks": iso_dates(rechecked)}
        services.log.add("fill_constraints", "code", "ok", "Refreshing the listings and prices for " + date_labels(refreshed), detail)
    if not replanned_dates:
        services.log.add("fill_constraints", "code", "skipped", "Kept the current plan because nothing in it changed")
        return {"constraints": constraints, "extracted_patch": patch, "missing": [], "notes": notes, "dates_to_plan": []}
    notes.extend(holiday_notes(replanned_dates))
    instruction = None
    if patch.change is not None:
        instruction = patch.change.instruction
    swapped_in = change_places(patch, constraints)
    return {
        "constraints": constraints,
        "extracted_patch": patch,
        "missing": [],
        "notes": notes,
        "dates_to_plan": replanned_dates,
        "date_index": 0,
        "instruction": instruction,
        "named_places": named_places(services, constraints.must_do + swapped_in),
        "must_do_asked": must_do_asked(patch, constraints) + swapped_in,
        "refresh_dates": refreshed,
        "recheck_dates": rechecked,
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
