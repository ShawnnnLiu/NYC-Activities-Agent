from langgraph.runtime import Runtime

from planner.config import MAX_PICKS_PER_CATEGORY, OPTIONS_PER_SLOT
from planner.orchestrator.formatting import (
    MOSTLY_FREE_SHARE,
    activity_key,
    date_label,
    money,
    stop_count,
)
from planner.orchestrator.itinerary import (
    PlanContext,
    choose_alternatives,
    draft_day,
    refresh_plan,
    unverified_options,
)
from planner.orchestrator.plan_updates import day_on, with_day
from planner.orchestrator.scheduler import (
    Placed,
    day_cost_cents,
    day_legs,
    insert,
    admission_cents,
    schedule,
    timeline_still_fits,
)
from planner.orchestrator.selection import relax_suggestions

AUDIENCE_SPECIFIC_CATEGORIES = {"fitness", "family"}


def candidates_in_order(candidate_ids, candidates_by_id):
    ordered = []
    for candidate_id in candidate_ids:
        ordered.append(candidates_by_id[candidate_id])
    return ordered


def suits_the_pick(candidate, pick_category):
    if candidate.category not in AUDIENCE_SPECIFIC_CATEGORIES:
        return True
    return candidate.category == pick_category


def ranked_pool(pick_id, pick_category, alternatives, candidates):
    pool = []
    seen = set()
    by_id = {}
    for candidate in candidates:
        by_id[candidate.candidate_id] = candidate
    for candidate_id in alternatives.get(pick_id, []):
        pool.append(by_id[candidate_id])
        seen.add(candidate_id)
    for candidate in candidates:
        if candidate.candidate_id in seen or candidate.candidate_id == pick_id:
            continue
        if suits_the_pick(candidate, pick_category):
            pool.append(candidate)
    return pool


def pick_categories(selection, candidates):
    """The category of every pick, including kept picks that are no longer listed."""
    categories = dict(selection.get("categories", {}))
    for candidate in candidates:
        categories[candidate.candidate_id] = candidate.category
    return categories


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


def replace_missing(timeline, missing_ids, categories, alternatives, candidates, day_context, tried):
    """Put a replacement in for each missing pick, its own alternatives first. Returns the timeline and the picks left out."""
    dropped_ids = []
    for missing_id in missing_ids:
        replaced = None
        for candidate in ranked_pool(missing_id, categories[missing_id], alternatives, candidates):
            if candidate.candidate_id in tried or activity_key(candidate.title) in timeline_keys(timeline):
                continue
            if category_full(timeline, candidate.category):
                continue
            replaced = insert(timeline, candidate, day_context)
            if replaced is not None:
                break
        if replaced is None:
            dropped_ids.append(missing_id)
        else:
            timeline = replaced
    return timeline, dropped_ids


def count_in(ids, chosen):
    count = 0
    for candidate_id in ids:
        if candidate_id in chosen:
            count = count + 1
    return count


def kept_timeline(picks, times, day_context):
    """The picks at their current times, or None when any of them no longer fits there."""
    timeline = []
    for candidate in picks:
        start_min, end_min = times[candidate.candidate_id]
        timeline.append(Placed(candidate, start_min, end_min))
    if timeline_still_fits(timeline, day_context):
        return timeline
    return None


def first_schedule(selection, picks, day_context):
    """The day before replacements: kept picks stay at their times when they all still fit, otherwise a fresh schedule."""
    if selection["source"] == "kept":
        timeline = kept_timeline(picks, selection["times"], day_context)
        if timeline is not None:
            return timeline, []
    return schedule(picks, day_context)


def price_change_note(title, label, price):
    if price is None or price.final_cents is None:
        return title + " on " + label + " no longer has a published price."
    if price.final_cents == 0:
        return title + " on " + label + " is now free."
    return title + " on " + label + " now costs " + money(price.final_cents) + "."


def selected_options_by_id(day):
    options = {}
    for slot in day.slots:
        for option in slot.options:
            if option.candidate_id == slot.selected:
                options[slot.selected] = option
    return options


def recheck_notes(previous_day, timeline, gone, plan_date):
    """What a refresh changed on a day whose picks were kept, in words for the reply."""
    label = date_label(plan_date)
    previous = selected_options_by_id(previous_day)
    now = set()
    notes = []
    times_moved = False
    added = []
    for placed in timeline:
        candidate = placed.candidate
        now.add(candidate.candidate_id)
        old = previous.get(candidate.candidate_id)
        if old is None:
            added.append(candidate.title)
            continue
        if old.price.final_cents != candidate.price.final_cents:
            notes.append(price_change_note(candidate.title, label, candidate.price))
        if old.start_min != placed.start_min:
            times_moved = True
    for candidate_id, option in previous.items():
        if candidate_id in gone:
            notes.append(option.title + " is no longer available on " + label + ".")
        elif candidate_id not in now:
            notes.append(option.title + " no longer fits on " + label + ".")
    if added:
        notes.append("New on " + label + ": " + ", ".join(added) + ".")
    if times_moved:
        notes.append("Some times on " + label + " changed to fit the updated listings.")
    if not notes:
        notes.append("I rechecked the listings and prices for " + label + " and your " + stop_count(len(timeline)) + " are unchanged.")
    return notes


def most_expensive_index(timeline):
    best_index = len(timeline) - 1
    best_cost = admission_cents(timeline[best_index].candidate)
    for index, placed in enumerate(timeline):
        cost = admission_cents(placed.candidate)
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
    timeline, unplaced = first_schedule(selection, picks, day_context)
    unplaced_ids = []
    for candidate in unplaced:
        unplaced_ids.append(candidate.candidate_id)
    gone = selection.get("gone", [])
    tried = set(selection["picks"])
    categories = pick_categories(selection, candidates)
    timeline, dropped_ids = replace_missing(timeline, unplaced_ids + gone, categories, selection["alternatives"], candidates, day_context, tried)
    if unplaced_ids:
        detail = {"no_fit": len(unplaced_ids), "dropped": count_in(unplaced_ids, dropped_ids)}
        services.log.add("schedule_and_validate", "code", "ok", "Replaced picks that did not fit the schedule", detail)
    if gone:
        detail = {"gone": len(gone), "dropped": count_in(gone, dropped_ids)}
        services.log.add("schedule_and_validate", "code", "ok", "Replaced picks that are no longer available", detail)
    timeline, over_cap_dropped = fit_day_cap(timeline, state["day_cap"], day_context)
    if over_cap_dropped:
        services.log.add("schedule_and_validate", "code", "ok", "Dropped stops to stay inside the budget", {"dropped": over_cap_dropped})
    dropped = len(dropped_ids) + over_cap_dropped
    status = day_status(timeline, dropped)
    window = constraints.windows[plan_date]
    relax = []
    if status != "valid" or mostly_free(timeline, window):
        relax = relax_suggestions(state["filter_counts"])
    unverified = unverified_options((state.get("needs_verification") or {}).get(plan_date.isoformat(), []))
    plan = refresh_plan(with_day(state["plan"], draft_day(plan_date, window, timeline, [], status, relax, unverified)), context, state["plan"].version)
    pools = []
    for placed in timeline:
        pools.append(ranked_pool(placed.candidate.candidate_id, placed.candidate.category, selection["alternatives"], candidates))
    alternatives_by_slot = choose_alternatives(plan, plan_date, pools, OPTIONS_PER_SLOT - 1, context)
    plan = refresh_plan(with_day(plan, draft_day(plan_date, window, timeline, alternatives_by_slot, status, relax, unverified)), context, plan.version)
    day = day_on(plan, plan_date)
    detail = {"date": plan_date.isoformat(), "stops": len(day.slots), "status": status, "picked_by": selection["source"]}
    services.log.add("schedule_and_validate", "code", "ok", "Scheduled " + stop_count(len(day.slots)) + " for " + date_label(plan_date), detail)
    update = {"plan": plan, "date_index": state["date_index"] + 1}
    if selection["source"] == "kept":
        notes = list(state.get("notes", []))
        notes.extend(recheck_notes(day_on(state["previous_plan"], plan_date), timeline, gone, plan_date))
        update["notes"] = notes
    return update
