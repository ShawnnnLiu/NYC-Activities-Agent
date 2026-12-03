import datetime
from dataclasses import dataclass, field

from langgraph.runtime import Runtime

from planner.config import FREE_STRETCH_MIN, MAX_PICKS_PER_CATEGORY, OPTIONS_PER_SLOT
from planner.orchestrator.absences import (
    DateMoney,
    absence_sentence,
    cost_absence,
    must_do_notes,
)
from planner.orchestrator.formatting import (
    MOSTLY_FREE_SHARE,
    activity_key,
    category_list,
    date_label,
    money,
    stop_count,
)
from planner.orchestrator.itinerary import (
    PlanContext,
    choose_alternatives,
    draft_day,
    refresh_plan,
)
from planner.orchestrator.matching import must_do_groups, must_do_ids
from planner.orchestrator.optimizer import (
    AUDIENCE_SPECIFIC_CATEGORIES,
    allocate,
    best_of,
    day_options,
    substitutions,
    suitable_candidates,
    topped_up_options,
)
from planner.orchestrator.plan_updates import day_on, with_day
from planner.orchestrator.scheduler import (
    day_cost_cents,
    day_legs,
    insert,
    placed_at,
    schedule,
    timeline_still_fits,
)
from planner.orchestrator.selection import relax_suggestions, stop_limit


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
        if candidate_id in by_id:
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
        timeline.append(placed_at(candidate, start_min, end_min))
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


def mostly_free(timeline, window):
    busy_minutes = 0
    for placed in timeline:
        busy_minutes = busy_minutes + placed.end_min - placed.start_min
    return busy_minutes * MOSTLY_FREE_SHARE < window.end_min - window.start_min


def longest_free_stretch(timeline, window):
    ordered = sorted(timeline, key=lambda placed: placed.start_min)
    longest = 0
    free_from = window.start_min
    for placed in ordered:
        longest = max(longest, placed.start_min - free_from)
        free_from = max(free_from, placed.end_min)
    return max(longest, window.end_min - free_from)


def leaves_time_free(timeline, window):
    """Whether the day is mostly free or has a long stretch with nothing planned, such as an empty evening."""
    return mostly_free(timeline, window) or longest_free_stretch(timeline, window) >= FREE_STRETCH_MIN


def kept_day(services, selection, candidates, day_context):
    """The day as the user left it: kept picks at their times when they still fit, and a replacement for each pick that is gone or no longer fits."""
    candidates_by_id = {}
    for candidate in candidates:
        candidates_by_id[candidate.candidate_id] = candidate
    picks = candidates_in_order(selection["picks"], candidates_by_id)
    timeline, unplaced = first_schedule(selection, picks, day_context)
    unplaced_ids = []
    for candidate in unplaced:
        unplaced_ids.append(candidate.candidate_id)
    gone = selection["gone"]
    tried = set(selection["picks"])
    categories = pick_categories(selection, candidates)
    timeline, dropped_ids = replace_missing(timeline, unplaced_ids + gone, categories, selection["alternatives"], candidates, day_context, tried)
    if unplaced_ids:
        detail = {"no_fit": len(unplaced_ids), "dropped": count_in(unplaced_ids, dropped_ids)}
        services.log.add("schedule_and_validate", "code", "ok", "Replaced picks that did not fit the schedule", detail)
    if gone:
        detail = {"gone": len(gone), "dropped": count_in(gone, dropped_ids)}
        services.log.add("schedule_and_validate", "code", "ok", "Replaced picks that are no longer available", detail)
    return timeline


def cheapest_cents(options):
    cheapest = options[0].cost_cents
    for option in options:
        cheapest = min(cheapest, option.cost_cents)
    return cheapest


def schedule_and_validate(state, runtime: Runtime):
    """Search the feasible day plans for this date. The plan itself is assembled once every date has its options."""
    services = runtime.context
    plan_date = state["dates_to_plan"][state["date_index"]]
    constraints = state["constraints"]
    candidates = state["candidates"][plan_date.isoformat()]
    context = PlanContext(constraints=constraints, candidates=state["candidates"], travel=services.travel)
    day_context = context.day_context(plan_date)
    selection = state["selection"]
    gone = selection.get("gone", [])
    window = constraints.windows[plan_date]
    pace_limit = stop_limit(constraints.pace, window)
    slot_limit = min(pace_limit, max(1, len(selection["picks"]) + len(gone)))
    must_do = must_do_groups(state.get("named_places") or {}, candidates)
    kept = None
    if selection["source"] == "kept":
        kept = kept_day(services, selection, candidates, day_context)
    preferred = constraints.prefer_categories
    options = day_options(candidates, selection["picks"], selection["alternatives"], slot_limit, state["day_cap"], day_context, must_do, kept, preferred)
    if kept is None and slot_limit < pace_limit and leaves_time_free(best_of(options).timeline, window):
        options = topped_up_options(options, candidates, selection["picks"], selection["alternatives"], pace_limit, state["day_cap"], day_context, must_do, preferred)
        detail = {"date": plan_date.isoformat(), "picked": len(selection["picks"]), "slot_limit": pace_limit}
        services.log.add("schedule_and_validate", "code", "ok", "Looked for more stops because the picks left hours of " + date_label(plan_date) + " free", detail)
    detail = {
        "date": plan_date.isoformat(),
        "feasible_plans": len(options),
        "cheapest_cents": cheapest_cents(options),
        "fullest_stops": max(len(option.timeline) for option in options),
        "cap_cents": state["day_cap"],
    }
    services.log.add("schedule_and_validate", "code", "ok", "Compared feasible plans for " + date_label(plan_date), detail)
    all_options = dict(state.get("day_options") or {})
    all_options[plan_date.isoformat()] = {
        "options": options,
        "picks": selection["picks"],
        "gone": gone,
        "alternatives": selection["alternatives"],
        "source": selection["source"],
    }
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


@dataclass
class DayChoice:
    iso: str
    option: object
    picks: list
    candidates: list
    day_context: object
    money_left: int | None
    alternatives: dict = field(default_factory=dict)
    known_ids: frozenset = frozenset()
    shown_ids: frozenset | None = None
    limit_cents: int | None = None
    money_most: int | None = None


def date_with_activity(candidate, iso, chosen):
    key = activity_key(candidate.title)
    for other_iso, option in chosen.items():
        if other_iso != iso and key in option.keys:
            return option_date(other_iso)
    return None


def scheduled_cost(candidates, day_context):
    timeline, _unplaced = schedule(candidates, day_context)
    return day_cost_cents(timeline, day_legs(timeline, day_context)), timeline


def placed_ids(timeline):
    ids = set()
    for placed in timeline:
        ids.add(placed.candidate.candidate_id)
    return ids


def drop_reason(pick, day, by_id):
    kept_picks = []
    for placed in day.option.timeline:
        if placed.candidate.candidate_id in day.picks:
            kept_picks.append(placed.candidate)
    cost, timeline = scheduled_cost(kept_picks + [pick], day.day_context)
    if pick.candidate_id not in placed_ids(timeline):
        return "schedule"
    if day.money_left is None:
        return "fit"
    all_picks = []
    for candidate_id in day.picks:
        if candidate_id in by_id:
            all_picks.append(by_id[candidate_id])
    all_picks_cost, _timeline = scheduled_cost(all_picks, day.day_context)
    if cost > day.money_left or all_picks_cost > day.money_left:
        return "budget"
    return "fit"


SWAP_REASONS = {
    "schedule": "I chose {new} instead of {old}, which did not fit the schedule with your other stops.",
    "budget": "I chose {new} instead of {old} to stay inside the budget.",
    "fit": "I chose {new} instead of {old}, which fits better with the rest of the day.",
}
DROP_REASONS = {
    "schedule": "{old} did not fit the schedule with your other stops.",
    "budget": "{old} did not fit the budget with the rest of the day.",
    "fit": "I left out {old} because the day works better without it.",
}


def substitution_note(old, new, day, chosen, by_id):
    other_date = date_with_activity(old, day.iso, chosen)
    if other_date is not None and new is not None:
        return "I chose " + new.title + " instead of " + old.title + ", which is already planned on " + date_label(other_date) + "."
    if other_date is not None:
        return old.title + " is already planned on " + date_label(other_date) + ", so I left it out here."
    too_costly = cost_absence(old, option_date(day.iso), day.day_context, DateMoney(day.money_most, day.money_left))
    if too_costly is not None and too_costly.reason in ("price", "fares"):
        sentence = absence_sentence(too_costly, day.day_context.party_size, day.limit_cents)
        if new is None:
            return sentence
        if day.shown_ids is not None and new.candidate_id in day.shown_ids:
            return sentence[:-1] + ", so I kept " + new.title + "."
        return sentence[:-1] + ", so I chose " + new.title + " instead."
    reason = drop_reason(old, day, by_id)
    if new is None:
        return DROP_REASONS[reason].format(old=old.title)
    return SWAP_REASONS[reason].format(old=old.title, new=new.title)


def substitution_notes(day, chosen):
    by_id = {}
    for candidate in day.candidates:
        by_id[candidate.candidate_id] = candidate
    swapped, dropped, added = substitutions(day.picks, day.option.candidate_ids, by_id, day.alternatives)
    notes = []
    for old, new in swapped:
        if old.candidate_id in day.known_ids:
            notes.append(substitution_note(old, new, day, chosen, by_id))
    for old_id in dropped:
        if old_id in day.known_ids:
            notes.append(substitution_note(by_id[old_id], None, day, chosen, by_id))
    new_titles = []
    if day.shown_ids is not None:
        for candidate_id in added:
            if candidate_id not in day.shown_ids:
                new_titles.append(by_id[candidate_id].title)
    if new_titles:
        notes.append("I added " + ", ".join(new_titles) + " to fill more of your free time on " + date_label(option_date(day.iso)) + ".")
    return notes


def shown_stop_ids(previous_day):
    if previous_day is None:
        return None
    return frozenset(selected_options_by_id(previous_day))


def stops_the_user_knows(shown_ids, named_places, candidates):
    known = set(must_do_ids(named_places, candidates))
    if shown_ids is not None:
        known.update(shown_ids)
    return frozenset(known)


def same_stops(previous_day, timeline):
    """Whether a day came back with the stops and times it had, so notes about how it was built would only repeat."""
    if previous_day is None:
        return False
    before = []
    for slot in previous_day.slots:
        for option in slot.options:
            if option.candidate_id == slot.selected:
                before.append((option.candidate_id, option.start_min, option.end_min))
    after = []
    for placed in timeline:
        after.append((placed.candidate.candidate_id, placed.start_min, placed.end_min))
    return before == after


def budget_note(money_left_cents):
    if money_left_cents <= 0:
        return "The budget for this day is used up, so other listings that fit the free time were left out."
    return "Other listings fit the free time, but each would cost more than the " + money(money_left_cents) + " left in the budget for this day, travel included."


def few_listings_note(filter_counts, constraints):
    note = "Few listings fit this day"
    if filter_counts.get("category", 0) > 0 and constraints.avoid_categories:
        note = note + " after leaving out " + category_list(constraints.avoid_categories)
    return note + "."


def day_hints(status, idle, filter_counts, constraints, money_left_cents=None, listings_over_budget=0, listings_within_budget=0):
    """Suggestions that would add options, and a note on why the day is thin: the budget when listings fit the free
    time but none fits the money left, otherwise few listings. Longer hours cannot fill a day that already has hours
    free, and a kind the user left out is never suggested back."""
    if status == "valid" and not idle:
        return [], None
    skip = set()
    if idle:
        skip.add("hours")
    counts = dict(filter_counts)
    counts["price"] = counts.get("price", 0) + listings_over_budget
    relax = relax_suggestions(counts, skip)
    note = None
    if idle and listings_over_budget > 0 and listings_within_budget == 0:
        note = budget_note(money_left_cents)
    elif idle:
        note = few_listings_note(filter_counts, constraints)
    return relax, note


def keys_on_other_dates(iso, chosen):
    keys = set()
    for other_iso, option in chosen.items():
        if other_iso != iso:
            keys.update(option.keys)
    return keys


def listings_left_out(timeline, entry, candidates, taken_keys, room_for_more, day_context, money_left, named_places):
    """Listings that would still fit the day's free time, counted as within the money left for the day or past it."""
    within = 0
    over = 0
    if money_left is None or not room_for_more:
        return within, over
    must_do = must_do_ids(named_places, candidates)
    for candidate in suitable_candidates(candidates, set(entry["picks"]), entry["alternatives"], must_do):
        if activity_key(candidate.title) in taken_keys or category_full(timeline, candidate.category):
            continue
        longer = insert(timeline, candidate, day_context)
        if longer is None:
            continue
        if day_cost_cents(longer, day_legs(longer, day_context)) > money_left:
            over = over + 1
        else:
            within = within + 1
    return within, over


def money_left_for(iso, chosen, trip_cap, day_cap):
    if trip_cap is None:
        return day_cap
    spent_elsewhere = 0
    for other_iso, option in chosen.items():
        if other_iso != iso:
            spent_elsewhere = spent_elsewhere + option.cost_cents
    left = max(0, trip_cap - spent_elsewhere)
    if day_cap is None:
        return left
    return min(left, day_cap)


def allocate_budget(state, runtime: Runtime):
    """Choose one plan per date so the dates together fit the shared limit, then build and check the itinerary."""
    services = runtime.context
    constraints = state["constraints"]
    context = PlanContext(constraints=constraints, candidates=state["candidates"], travel=services.travel)
    entries = state.get("day_options") or {}
    named_places = state.get("named_places") or {}
    replanned = set()
    for iso in entries:
        replanned.add(option_date(iso))
    trip_cap, day_cap = context.caps(len(constraints.dates))
    cap = None if trip_cap is None else max(0, trip_cap - kept_spending(state["plan"], replanned))
    options_by_date = {}
    for iso, entry in entries.items():
        options_by_date[iso] = entry["options"]
    chosen = allocate(options_by_date, cap)
    plan = state["plan"]
    notes = list(state.get("notes", []))
    earlier_notes = len(notes)
    spent = {}
    for iso, option in chosen.items():
        entry = entries[iso]
        plan_date = option_date(iso)
        candidates = state["candidates"][iso]
        window = constraints.windows[plan_date]
        status = day_status(option.timeline, entry["picks"] + entry["gone"])
        counts = state.get("filter_counts_by_date", {}).get(iso, {})
        idle = leaves_time_free(option.timeline, window)
        money_left = money_left_for(iso, chosen, cap, day_cap)
        within, over = 0, 0
        if status != "valid" or idle:
            taken_keys = timeline_keys(option.timeline) | keys_on_other_dates(iso, chosen)
            room_for_more = len(option.timeline) < stop_limit(constraints.pace, window)
            within, over = listings_left_out(option.timeline, entry, candidates, taken_keys, room_for_more, context.day_context(plan_date), money_left, named_places)
        unspent = None if money_left is None else money_left - option.cost_cents
        relax, note = day_hints(status, idle, counts, constraints, unspent, over, within)
        plan = refresh_plan(with_day(plan, draft_day(plan_date, window, option.timeline, [], status, relax, note)), context, plan.version)
        previous_day = day_on(state.get("previous_plan"), plan_date)
        change_requested = bool(state.get("instruction"))
        if entry["source"] == "model" and (change_requested or not same_stops(previous_day, option.timeline)):
            shown_ids = shown_stop_ids(previous_day)
            known_ids = stops_the_user_knows(shown_ids, named_places, candidates)
            if change_requested:
                known_ids = known_ids | frozenset(entry["picks"])
            day = DayChoice(iso, option, entry["picks"], candidates, context.day_context(plan_date), money_left, entry["alternatives"], known_ids, shown_ids, plan.budget.limit_cents, most_for_date(cap, day_cap))
            notes.extend(substitution_notes(day, chosen))
        elif entry["source"] == "kept":
            notes.extend(recheck_notes(day_on(state["previous_plan"], plan_date), option.timeline, entry["gone"], plan_date))
        spent[iso] = option.cost_cents
    for iso, option in chosen.items():
        entry = entries[iso]
        plan_date = option_date(iso)
        candidates = state["candidates"][iso]
        day = day_on(plan, plan_date)
        pools = []
        for placed in option.timeline:
            pools.append(ranked_pool(placed.candidate.candidate_id, placed.candidate.category, entry["alternatives"], candidates))
        alternatives_by_slot = choose_alternatives(plan, plan_date, pools, OPTIONS_PER_SLOT - 1, context)
        rebuilt = draft_day(plan_date, day.window, option.timeline, alternatives_by_slot, day.status, day.relax, day.note)
        plan = refresh_plan(with_day(plan, rebuilt), context, plan.version)
    money_by_date = {}
    for plan_date in state["dates_to_plan"]:
        iso = plan_date.isoformat()
        money_by_date[iso] = DateMoney(most_for_date(cap, day_cap), money_left_for(iso, chosen, cap, day_cap))
    notes[earlier_notes:earlier_notes] = must_do_notes(services, state, plan, context, money_by_date, notes[earlier_notes:])
    detail = {"cap_cents": cap, "spent_by_date": spent}
    label = "Split the budget across " + str(len(chosen)) + (" date" if len(chosen) == 1 else " dates")
    if cap is not None:
        label = label + " within " + money(cap)
    services.log.add("allocate_budget", "code", "ok", label, detail)
    for day in plan.days:
        if day.date.isoformat() in chosen:
            services.log.add("allocate_budget", "code", "ok", "Scheduled " + stop_count(len(day.slots)) + " for " + date_label(day.date), {"date": day.date.isoformat(), "stops": len(day.slots), "status": day.status, "subtotal_cents": day.subtotal_cents})
    return {"plan": plan, "notes": notes, "money_by_date": money_by_date}


def most_for_date(cap, day_cap):
    """The most one date could spend: the shared cap for the dates being planned, or the day limit when it is lower."""
    if cap is None:
        return day_cap
    if day_cap is None:
        return cap
    return min(cap, day_cap)


def option_date(iso):
    return datetime.date.fromisoformat(iso)
