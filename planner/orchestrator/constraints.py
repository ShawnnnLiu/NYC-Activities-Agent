import datetime
import re

from planner.config import MAX_BUDGET_USD_WITHOUT_CONFIRMING, MAX_DATES, MIN_WINDOW_MIN
from planner.models import Constraints, StartPlace, TimeWindow
from planner.orchestrator.formatting import date_label

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")
NOT_A_PLACE_CHARACTER = re.compile(r"[^a-z0-9'\- ]+")
MINUTES_IN_DAY = 1440
MIN_PREFIX_CHARS = 4


def next_weekday_on_or_after(today, weekday_name):
    days_ahead = (WEEKDAYS.index(weekday_name) - today.weekday()) % 7
    return today + datetime.timedelta(days=days_ahead)


def mention_date(mention, today):
    try:
        parsed = datetime.date.fromisoformat(mention.iso)
    except ValueError:
        parsed = None
    if mention.weekday is None:
        return parsed
    if parsed is not None and WEEKDAYS[parsed.weekday()] == mention.weekday:
        return parsed
    return next_weekday_on_or_after(today, mention.weekday)


def resolve_dates(mentions, today, coverage):
    first_date, last_date = coverage
    dates = []
    notes = []
    for mention in mentions:
        plan_date = mention_date(mention, today)
        if plan_date is None:
            notes.append("I couldn't tell which date \"" + mention.phrase + "\" means.")
        elif plan_date < today:
            notes.append(date_label(plan_date) + " has already passed.")
        elif last_date is None:
            notes.append("I have no listings loaded yet, so I can't plan any date.")
        elif plan_date > last_date:
            notes.append("I only have listings through " + date_label(last_date) + ", so I can't plan " + date_label(plan_date) + ".")
        elif plan_date < first_date:
            notes.append("I have no listings for " + date_label(plan_date) + ".")
        elif plan_date not in dates:
            dates.append(plan_date)
    dates.sort()
    if len(dates) > MAX_DATES:
        notes.append("I can plan up to " + str(MAX_DATES) + " dates at a time, so I kept the first " + str(MAX_DATES) + ".")
        dates = dates[:MAX_DATES]
    return dates, notes


def clock_minutes(text):
    match = CLOCK.match(text.strip())
    if match is None:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    if hour > 24 or minute > 59:
        return None
    return hour * 60 + minute


def resolve_window(clock_window):
    start_min = clock_minutes(clock_window.start)
    end_min = clock_minutes(clock_window.end)
    if start_min is None or end_min is None:
        return None, ["I couldn't read those hours."]
    if end_min <= start_min:
        end_min = end_min + MINUTES_IN_DAY
    if end_min - start_min < MIN_WINDOW_MIN:
        return None, ["That free window is under an hour, which is too short to plan."]
    return TimeWindow(start_min=start_min, end_min=end_min), []


def place_text(text):
    cleaned = NOT_A_PLACE_CHARACTER.sub(" ", text.lower())
    return " ".join(cleaned.split())


def load_place_names(connection):
    names = {}
    for row in connection.execute("SELECT alias, neighborhood_id FROM place_aliases"):
        names[place_text(row["alias"])] = row["neighborhood_id"]
    for row in connection.execute("SELECT id, name FROM neighborhoods"):
        names.setdefault(place_text(row["name"]), row["id"])
    return names


def resolve_place(text, place_names):
    wanted = place_text(text)
    padded = " " + wanted + " "
    best_name = None
    for name in place_names:
        is_longer = best_name is None or len(name) > len(best_name)
        if is_longer and " " + name + " " in padded:
            best_name = name
    if best_name is not None:
        return StartPlace(text=text, neighborhood_id=place_names[best_name])
    if len(wanted) < MIN_PREFIX_CHARS:
        return None
    matches = set()
    for name, neighborhood_id in place_names.items():
        if name.startswith(wanted):
            matches.add(neighborhood_id)
    if len(matches) == 1:
        return StartPlace(text=text, neighborhood_id=matches.pop())
    return None


def resolve_budget(patch):
    if patch.budget_no_limit:
        return {"budget_cents": None, "budget_no_limit": True}, []
    if patch.budget_usd is None:
        return {}, []
    if patch.budget_usd < 0:
        return {}, ["A budget can't be negative."]
    if patch.budget_usd > MAX_BUDGET_USD_WITHOUT_CONFIRMING:
        return {"budget_cents": None, "budget_no_limit": False}, [f"A budget of ${patch.budget_usd:,.0f} looks like a typo."]
    return {"budget_cents": round(patch.budget_usd * 100), "budget_no_limit": False}, []


def merged_list(existing, added):
    merged = list(existing)
    for value in added:
        if value not in merged:
            merged.append(value)
    return merged


def normalized_interests(interests):
    cleaned = []
    for interest in interests:
        text = " ".join(interest.lower().split())[:40]
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def default_window(constraints):
    for window in constraints.windows.values():
        return window
    return None


def merge_patch(constraints, patch, today, coverage, place_names):
    updates = {}
    notes = []
    dates = constraints.dates
    if patch.dates is not None:
        dates, date_notes = resolve_dates(patch.dates, today, coverage)
        notes.extend(date_notes)
        updates["dates"] = dates
    window = default_window(constraints)
    if patch.window is not None:
        window, window_notes = resolve_window(patch.window)
        notes.extend(window_notes)
    windows = {}
    if window is not None:
        for plan_date in dates:
            windows[plan_date] = window
    updates["windows"] = windows
    if patch.start_location is not None:
        start = resolve_place(patch.start_location, place_names)
        if start is None:
            notes.append("I couldn't place \"" + patch.start_location + "\" in Manhattan or Brooklyn.")
        updates["start"] = start
    budget_updates, budget_notes = resolve_budget(patch)
    updates.update(budget_updates)
    notes.extend(budget_notes)
    if patch.eligibility is not None:
        updates["eligibility"] = merged_list(constraints.eligibility, patch.eligibility)
    if patch.interests is not None:
        updates["interests"] = merged_list(constraints.interests, normalized_interests(patch.interests))[:10]
    if patch.age_band is not None:
        updates["age_band"] = patch.age_band
    if patch.include_nightlife is not None:
        updates["include_nightlife"] = patch.include_nightlife
    if patch.pace is not None:
        updates["pace"] = patch.pace
    values = constraints.model_dump()
    values.update(updates)
    return Constraints.model_validate(values), notes


def missing_fields(constraints):
    missing = []
    if not constraints.dates:
        missing.append("dates")
    if not constraints.windows:
        missing.append("window")
    if constraints.start is None:
        missing.append("start")
    if constraints.budget_cents is None and not constraints.budget_no_limit:
        missing.append("budget")
    return missing


def planning_settings(constraints):
    settings = constraints.model_dump(mode="json", exclude={"dates", "windows"})
    window_values = []
    for window in constraints.windows.values():
        value = (window.start_min, window.end_min)
        if value not in window_values:
            window_values.append(value)
    settings["window_values"] = window_values
    return settings


def named_dates(change):
    named = set()
    for text in change.dates:
        try:
            named.add(datetime.date.fromisoformat(text))
        except ValueError:
            continue
    return named


def refresh_dates(refresh, constraints):
    """The planned dates a refresh applies to: the ones it names, or every planned date when it names none of them."""
    named = named_dates(refresh)
    chosen = []
    for plan_date in constraints.dates:
        if plan_date in named:
            chosen.append(plan_date)
    if chosen:
        return chosen
    return list(constraints.dates)


def dates_to_plan(previous_constraints, constraints, plan, change):
    all_dates = list(constraints.dates)
    if plan is None:
        return all_dates
    planned = set()
    for day in plan.days:
        planned.add(day.date)
    unplanned = []
    for plan_date in constraints.dates:
        if plan_date not in planned:
            unplanned.append(plan_date)
    if change is not None:
        named = named_dates(change)
        if not named:
            return all_dates
        chosen = []
        for plan_date in constraints.dates:
            if plan_date in named or plan_date in unplanned:
                chosen.append(plan_date)
        if chosen:
            return chosen
        return all_dates
    if planning_settings(previous_constraints) != planning_settings(constraints):
        return all_dates
    return unplanned
