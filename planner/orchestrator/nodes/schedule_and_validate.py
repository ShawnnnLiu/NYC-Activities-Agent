from langgraph.runtime import Runtime

from planner.config import MAX_PICKS_PER_CATEGORY, OPTIONS_PER_SLOT
from planner.orchestrator.formatting import (
    MOSTLY_FREE_SHARE,
    activity_key,
    date_label,
    stop_count,
)
from planner.orchestrator.itinerary import (
    PlanContext,
    choose_alternatives,
    draft_day,
    refresh_plan,
)
from planner.orchestrator.plan_updates import day_on, with_day
from planner.orchestrator.scheduler import (
    day_cost_cents,
    day_legs,
    insert,
    known_final_cents,
    schedule,
)
from planner.orchestrator.selection import relax_suggestions

AUDIENCE_SPECIFIC_CATEGORIES = {"fitness", "family"}


def candidates_in_order(candidate_ids, candidates_by_id):
    ordered = []
    for candidate_id in candidate_ids:
        ordered.append(candidates_by_id[candidate_id])
    return ordered


def suits_the_pick(candidate, pick):
    if candidate.category not in AUDIENCE_SPECIFIC_CATEGORIES:
        return True
    return candidate.category == pick.category


def ranked_pool(pick_id, alternatives, candidates):
    pool = []
    seen = set()
    by_id = {}
    for candidate in candidates:
        by_id[candidate.candidate_id] = candidate
    pick = by_id[pick_id]
    for candidate_id in alternatives.get(pick_id, []):
        pool.append(by_id[candidate_id])
        seen.add(candidate_id)
    for candidate in candidates:
        if candidate.candidate_id in seen or candidate.candidate_id == pick_id:
            continue
        if suits_the_pick(candidate, pick):
            pool.append(candidate)
    return pool


def timeline_keys(timeline):
    keys = set()
    for placed in timeline:
        keys.add(activity_key(placed.candidate.title))
    return keys


def category_full(timeline, category):
    count = 0
    for placed in timeline:
        if placed.candidate.category == category:
            count = count + 1
    return count >= MAX_PICKS_PER_CATEGORY


def replace_unplaced(timeline, unplaced, alternatives, candidates, day_context, tried):
    dropped = 0
    for missing in unplaced:
        replaced = None
        for candidate in ranked_pool(missing.candidate_id, alternatives, candidates):
            if candidate.candidate_id in tried or activity_key(candidate.title) in timeline_keys(timeline):
                continue
            if category_full(timeline, candidate.category):
                continue
            replaced = insert(timeline, candidate, day_context)
            if replaced is not None:
                break
        if replaced is None:
            dropped = dropped + 1
        else:
            timeline = replaced
    return timeline, dropped


def most_expensive_index(timeline):
    best_index = len(timeline) - 1
    best_cost = known_final_cents(timeline[best_index].candidate)
    for index, placed in enumerate(timeline):
        cost = known_final_cents(placed.candidate)
        if cost > best_cost:
            best_index = index
            best_cost = cost
    return best_index


def fit_day_cap(timeline, cap, day_context):
    dropped = 0
    while cap is not None and timeline and day_cost_cents(timeline, day_legs(timeline, day_context)) > cap:
        index = most_expensive_index(timeline)
        remaining = []
        for position, placed in enumerate(timeline):
            if position != index:
                remaining.append(placed.candidate)
        timeline, unplaced = schedule(remaining, day_context)
        dropped = dropped + 1 + len(unplaced)
    return timeline, dropped


def mostly_free(timeline, window):
    busy_minutes = 0
    for placed in timeline:
        busy_minutes = busy_minutes + placed.end_min - placed.start_min
    return busy_minutes * MOSTLY_FREE_SHARE < window.end_min - window.start_min


def day_status(timeline, dropped):
    if not timeline:
        return "empty"
    if dropped:
        return "partial"
    return "valid"


def schedule_and_validate(state, runtime: Runtime):
    services = runtime.context
    plan_date = state["dates_to_plan"][state["date_index"]]
    constraints = state["constraints"]
    candidates = state["candidates"][plan_date.isoformat()]
    candidates_by_id = {}
    for candidate in candidates:
        candidates_by_id[candidate.candidate_id] = candidate
    context = PlanContext(constraints=constraints, candidates=state["candidates"], travel=services.travel)
    day_context = context.day_context(plan_date)
    selection = state["selection"]
    picks = candidates_in_order(selection["picks"], candidates_by_id)
    timeline, unplaced = schedule(picks, day_context)
    tried = set(selection["picks"])
    timeline, dropped = replace_unplaced(timeline, unplaced, selection["alternatives"], candidates, day_context, tried)
    if unplaced:
        detail = {"no_fit": len(unplaced), "dropped": dropped}
        services.log.add("schedule_and_validate", "code", "ok", "Replaced picks that did not fit the schedule", detail)
    timeline, over_cap_dropped = fit_day_cap(timeline, state["day_cap"], day_context)
    if over_cap_dropped:
        services.log.add("schedule_and_validate", "code", "ok", "Dropped stops to stay inside the budget", {"dropped": over_cap_dropped})
    dropped = dropped + over_cap_dropped
    status = day_status(timeline, dropped)
    window = constraints.windows[plan_date]
    relax = []
    if status != "valid" or mostly_free(timeline, window):
        relax = relax_suggestions(state["filter_counts"])
    plan = refresh_plan(with_day(state["plan"], draft_day(plan_date, window, timeline, [], status, relax)), context, state["plan"].version)
    pools = []
    for placed in timeline:
        pools.append(ranked_pool(placed.candidate.candidate_id, selection["alternatives"], candidates))
    alternatives_by_slot = choose_alternatives(plan, plan_date, pools, OPTIONS_PER_SLOT - 1, context)
    plan = refresh_plan(with_day(plan, draft_day(plan_date, window, timeline, alternatives_by_slot, status, relax)), context, plan.version)
    day = day_on(plan, plan_date)
    detail = {"date": plan_date.isoformat(), "stops": len(day.slots), "status": status, "picked_by": selection["source"]}
    services.log.add("schedule_and_validate", "code", "ok", "Scheduled " + stop_count(len(day.slots)) + " for " + date_label(plan_date), detail)
    return {"plan": plan, "date_index": state["date_index"] + 1}
