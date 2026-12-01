from planner.budget import caps_for, committed_cents
from planner.config import (
    MAX_PICKS_PER_CATEGORY,
    MAX_STOPS_PER_DAY,
    MINUTES_PER_STOP_BY_PACE,
    PROMPT_CANDIDATES,
    PROMPT_CANDIDATES_PER_CATEGORY,
    SLOTS_BY_PACE,
)
from planner.models import Relaxation
from planner.orchestrator.formatting import activity_key
from planner.orchestrator.scheduler import day_cost_cents, day_legs, insert

RELAX_TEXT = {
    "hours": "{count} more {events} would fit if your free hours were longer",
    "area": "{count} more {events} would fit if you went farther from your starting point",
    "price": "{count} more {events} would fit with a higher budget",
    "age": "{count} more {events} would fit if you told me your age",
    "nightlife": "{count} more {events} would fit if you included nightlife",
}
MAX_RELAX_SUGGESTIONS = 2


def day_budget(constraints, plan, dates_to_plan, date_index):
    """(cap, target) in cents for one date being planned.

    The cap is the most this date could use: the trip's cap minus the dates kept from the previous plan, or the day
    limit. Nothing is set aside per date here, because the allocation step compares every date's options together.
    The target is a fair share, given to the model as guidance only.
    """
    planned_dates = len(constraints.dates) or len(dates_to_plan)
    trip_cap, day_cap = caps_for(constraints, planned_dates)
    if trip_cap is None and day_cap is None:
        return None, None
    cap = None
    target = None
    if trip_cap is not None:
        kept = 0
        for day in plan.days:
            if day.date not in dates_to_plan:
                kept = kept + day.subtotal_cents
        cap = max(0, trip_cap - kept)
        target = cap // max(1, len(dates_to_plan))
    if day_cap is not None:
        cap = day_cap if cap is None else min(cap, day_cap)
        target = day_cap if target is None else min(target, day_cap)
    return cap, target


def stop_limit(pace, window):
    """How many stops a day may hold: the pace's count, or more when the free window is long enough to need them."""
    by_time = (window.end_min - window.start_min) // MINUTES_PER_STOP_BY_PACE[pace]
    return min(MAX_STOPS_PER_DAY, max(SLOTS_BY_PACE[pace], by_time))


def lowest_committed_cents(candidate):
    lowest = committed_cents(candidate.price)
    for timed in candidate.prices_by_start:
        committed = committed_cents(timed.price)
        if committed is not None and (lowest is None or committed < lowest):
            lowest = committed
    return lowest


def within_cap(candidate, cap):
    if cap is None:
        return True
    committed = lowest_committed_cents(candidate)
    if committed is None:
        return True
    return committed <= cap


def named_in(must_do, title):
    """True when a place the user insisted on names this title, in either direction:
    "the 9/11 Memorial Museum" names "9/11 Memorial & Museum", and "ice skating at Wollman Rink" names "Wollman Rink"."""
    title_words = activity_key(title).split()
    if not title_words:
        return False
    for wanted in must_do:
        wanted_words = activity_key(wanted).split()
        if not wanted_words:
            continue
        if " " + " ".join(wanted_words) + " " in " " + " ".join(title_words) + " ":
            return True
        if len(title_words) >= 2 and " " + " ".join(title_words) + " " in " " + " ".join(wanted_words) + " ":
            return True
    return False


def prompt_candidates(candidates, cap, must_do=()):
    """The shortlist the model chooses from: at most PROMPT_CANDIDATES, and PROMPT_CANDIDATES_PER_CATEGORY per category.
    A place the user named is always kept first, so the category cap can never drop it."""
    named = [candidate for candidate in candidates if must_do and named_in(must_do, candidate.title)]
    named_ids = {candidate.candidate_id for candidate in named}
    rest = [candidate for candidate in candidates if candidate.candidate_id not in named_ids]
    kept = []
    per_category = {}
    for candidate in named:
        if within_cap(candidate, cap):
            per_category[candidate.category] = per_category.get(candidate.category, 0) + 1
            kept.append(candidate)
    for candidate in rest:
        if not within_cap(candidate, cap):
            continue
        count = per_category.get(candidate.category, 0)
        if count >= PROMPT_CANDIDATES_PER_CATEGORY:
            continue
        per_category[candidate.category] = count + 1
        kept.append(candidate)
        if len(kept) >= PROMPT_CANDIDATES:
            break
    return kept


def relax_suggestions(filter_counts, skip=()):
    ranked = []
    for name, count in filter_counts.items():
        if name in skip:
            continue
        if name in RELAX_TEXT and count > 0:
            ranked.append((count, name))
    ranked.sort(reverse=True)
    suggestions = []
    for count, name in ranked[:MAX_RELAX_SUGGESTIONS]:
        events = "events"
        if count == 1:
            events = "event"
        suggestions.append(Relaxation(constraint=name, detail=RELAX_TEXT[name].format(count=count, events=events)))
    return suggestions


def category_counts(candidates):
    counts = {}
    for candidate in candidates:
        counts[candidate.category] = counts.get(candidate.category, 0) + 1
    return counts


def check_selection(result, candidates_by_id, slot_limit):
    picks = []
    pick_keys = set()
    counts = {}
    for slot in result.slots:
        candidate = candidates_by_id.get(slot.pick)
        if candidate is None or activity_key(candidate.title) in pick_keys:
            continue
        if counts.get(candidate.category, 0) >= MAX_PICKS_PER_CATEGORY:
            continue
        pick_keys.add(activity_key(candidate.title))
        counts[candidate.category] = counts.get(candidate.category, 0) + 1
        picks.append(slot)
        if len(picks) >= slot_limit:
            break
    pick_ids = []
    alternatives = {}
    for slot in picks:
        pick_ids.append(slot.pick)
    for slot in picks:
        valid = []
        valid_keys = set()
        for candidate_id in slot.alternatives:
            candidate = candidates_by_id.get(candidate_id)
            if candidate is None:
                continue
            key = activity_key(candidate.title)
            if key in pick_keys or key in valid_keys:
                continue
            valid.append(candidate_id)
            valid_keys.add(key)
        alternatives[slot.pick] = valid
    return pick_ids, alternatives


def greedy_selection(candidates, slot_limit, cap, day_context):
    timeline = []
    picks = []
    pick_keys = set()
    for candidate in candidates:
        if len(picks) >= slot_limit:
            break
        if activity_key(candidate.title) in pick_keys:
            continue
        if category_counts(picks).get(candidate.category, 0) >= MAX_PICKS_PER_CATEGORY:
            continue
        placed_timeline = insert(timeline, candidate, day_context)
        if placed_timeline is None:
            continue
        if cap is not None and day_cost_cents(placed_timeline, day_legs(placed_timeline, day_context)) > cap:
            continue
        timeline = placed_timeline
        picks.append(candidate)
        pick_keys.add(activity_key(candidate.title))
    ordered = []
    for placed in timeline:
        ordered.append(placed.candidate.candidate_id)
    return ordered
