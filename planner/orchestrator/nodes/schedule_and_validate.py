import datetime

from langgraph.runtime import Runtime

from planner.budget import money
from planner.config import OPTIONS_PER_SLOT, SLOTS_BY_PACE
from planner.orchestrator.formatting import activity_key, date_label, stop_count
from planner.orchestrator.itinerary import (
    PlanContext,
    choose_alternatives,
    draft_day,
    refresh_plan,
    unverified_options,
)
from planner.orchestrator.optimizer import allocate, day_options, substitutions
from planner.orchestrator.plan_updates import day_on, with_day
from planner.orchestrator.selection import relax_suggestions


def ranked_pool(pick_id, alternatives, candidates):
    pool = []
    seen = set()
    by_id = {}
    for candidate in candidates:
        by_id[candidate.candidate_id] = candidate
    for candidate_id in alternatives.get(pick_id, []):
        if candidate_id in by_id:
            pool.append(by_id[candidate_id])
            seen.add(candidate_id)
    for candidate in candidates:
        if candidate.candidate_id not in seen and candidate.candidate_id != pick_id:
            pool.append(candidate)
    return pool


def must_do_ids(constraints, candidates):
    """Candidates whose title holds an activity the user insisted on."""
    wanted = []
    for title in constraints.must_do:
        key = activity_key(title)
        if key:
            wanted.append(key)
    ids = set()
    for candidate in candidates:
        candidate_key = activity_key(candidate.title)
        for key in wanted:
            if key in candidate_key:
                ids.add(candidate.candidate_id)
    return ids


def schedule_and_validate(state, runtime: Runtime):
    """Search the feasible day plans for this date. The plan itself is assembled once every date has its options."""
    services = runtime.context
    plan_date = state["dates_to_plan"][state["date_index"]]
    constraints = state["constraints"]
    candidates = state["candidates"][plan_date.isoformat()]
    context = PlanContext(constraints=constraints, candidates=state["candidates"], travel=services.travel)
    selection = state["selection"]
    # The model decides how full the day should be; the search may substitute stops but never adds more.
    slot_limit = min(SLOTS_BY_PACE[constraints.pace], max(1, len(selection["picks"])))
    must_do = must_do_ids(constraints, candidates)
    options = day_options(candidates, selection["picks"], selection["alternatives"], slot_limit, state["day_cap"], context.day_context(plan_date), must_do)
    detail = {
        "date": plan_date.isoformat(),
        "feasible_plans": len(options),
        "cheapest_cents": options[0].cost_cents,
        "fullest_stops": max(len(option.timeline) for option in options),
        "cap_cents": state["day_cap"],
    }
    services.log.add("schedule_and_validate", "code", "ok", "Compared feasible plans for " + date_label(plan_date), detail)
    all_options = dict(state.get("day_options") or {})
    all_options[plan_date.isoformat()] = {"options": options, "picks": selection["picks"], "alternatives": selection["alternatives"], "source": selection["source"]}
    return {"day_options": all_options, "date_index": state["date_index"] + 1}


def day_status(timeline, picks):
    """Empty with no stop, partial when the day holds fewer stops than were picked for it, valid otherwise."""
    if not timeline:
        return "empty"
    if len(timeline) < len(picks):
        return "partial"
    return "valid"


def kept_spending(plan, replanned):
    total = 0
    for day in plan.days:
        if day.date not in replanned:
            total = total + day.subtotal_cents
    return total


def substitution_notes(picks, chosen_ids, candidates):
    by_id = {}
    for candidate in candidates:
        by_id[candidate.candidate_id] = candidate
    swapped, dropped, _added = substitutions(picks, chosen_ids, by_id)
    notes = []
    for old, new in swapped:
        notes.append("I chose " + new.title + " instead of " + old.title + " to stay inside the budget and the schedule.")
    for old_id in dropped:
        notes.append(by_id[old_id].title + " did not fit the budget or the schedule with the rest of the day.")
    return notes


def allocate_budget(state, runtime: Runtime):
    """Choose one plan per date so the dates together fit the shared limit, then build and check the itinerary."""
    services = runtime.context
    constraints = state["constraints"]
    context = PlanContext(constraints=constraints, candidates=state["candidates"], travel=services.travel)
    entries = state.get("day_options") or {}
    replanned = set(state["dates_to_plan"])
    trip_cap, _day_cap = context.caps(len(constraints.dates))
    cap = None if trip_cap is None else max(0, trip_cap - kept_spending(state["plan"], replanned))
    options_by_date = {}
    for iso, entry in entries.items():
        options_by_date[iso] = entry["options"]
    chosen = allocate(options_by_date, cap)
    plan = state["plan"]
    notes = list(state.get("notes", []))
    spent = {}
    for iso, option in chosen.items():
        entry = entries[iso]
        plan_date = option_date(iso)
        candidates = state["candidates"][iso]
        status = day_status(option.timeline, entry["picks"])
        relax = []
        if status != "valid":
            relax = relax_suggestions(state.get("filter_counts_by_date", {}).get(iso, {}))
        unverified = unverified_options((state.get("needs_verification") or {}).get(iso, []))
        window = constraints.windows[plan_date]
        plan = refresh_plan(with_day(plan, draft_day(plan_date, window, option.timeline, [], status, relax, unverified)), context, plan.version)
        if entry["source"] == "model":
            notes.extend(substitution_notes(entry["picks"], option.candidate_ids, candidates))
        spent[iso] = option.cost_cents
    for iso, option in chosen.items():
        entry = entries[iso]
        plan_date = option_date(iso)
        candidates = state["candidates"][iso]
        day = day_on(plan, plan_date)
        pools = []
        for placed in option.timeline:
            pools.append(ranked_pool(placed.candidate.candidate_id, entry["alternatives"], candidates))
        alternatives_by_slot = choose_alternatives(plan, plan_date, pools, OPTIONS_PER_SLOT - 1, context)
        rebuilt = draft_day(plan_date, day.window, option.timeline, alternatives_by_slot, day.status, day.relax, day.needs_verification)
        plan = refresh_plan(with_day(plan, rebuilt), context, plan.version)
    detail = {"cap_cents": cap, "spent_by_date": spent}
    label = "Split the budget across " + str(len(chosen)) + (" date" if len(chosen) == 1 else " dates")
    if cap is not None:
        label = label + " within " + money(cap)
    services.log.add("allocate_budget", "code", "ok", label, detail)
    for day in plan.days:
        if day.date.isoformat() in chosen:
            services.log.add("allocate_budget", "code", "ok", "Scheduled " + stop_count(len(day.slots)) + " for " + date_label(day.date), {"date": day.date.isoformat(), "stops": len(day.slots), "status": day.status, "subtotal_cents": day.subtotal_cents})
    return {"plan": plan, "notes": notes}


def option_date(iso):
    return datetime.date.fromisoformat(iso)
