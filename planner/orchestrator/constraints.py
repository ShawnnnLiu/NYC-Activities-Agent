import datetime
import re

from planner.budget import (
    NotAnAmount,
    budget_terms,
    caps_for,
    set_aside_exceeds_limit,
    usd_to_cents,
)
from planner.config import MAX_BUDGET_USD_WITHOUT_CONFIRMING, MAX_DATES, MIN_WINDOW_MIN
from planner.models import NAMED_STOP_MAX_LENGTH, Constraints, StartPlace, TimeWindow
from planner.orchestrator.formatting import (
    category_list,
    clock_label,
    date_label,
    money,
)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")
YEAR_IN_TEXT = re.compile(r"\b(?:19|20)\d{2}\b")
ISO_DATE_IN_TEXT = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NOT_A_PLACE_CHARACTER = re.compile(r"[^a-z0-9'\- ]+")
PARENTHESES = re.compile(r"\(([^)]*)\)")
LEADING_ARTICLE = "the "
MINUTES_IN_DAY = 1440
MIN_PREFIX_CHARS = 4
SLASH_DATE = re.compile(r"\b\d{1,2}/(\d{1,2})\b")
DAY_OF_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\b(?!\s*(?::|am\b|pm\b|a\.m|p\.m))")
NOW_BUFFER_MIN = 15
ROUND_TO_MIN = 15
ACCESS_WORDS = re.compile(r"wheelchair|step[- ]?free|accessib|elevator|stairs|mobility", re.IGNORECASE)
ACCESS_NOTE = (
    "I can't check step-free routes or entrances yet, so please confirm access with each place before you go."
)
AMOUNT = r"(\d[\d,]*(?:\.\d+)?)"
NEGATIVE_AMOUNT = re.compile(
    r"(?<![\w$.])-\s*\$\s*" + AMOUNT
    + r"|\$\s*-\s*" + AMOUNT
    + r"|\bminus\s+\$?\s*" + AMOUNT
    + r"|(?<![\w$.])-\s*" + AMOUNT + r"\s*(?:dollars|bucks|usd)\b",
    re.IGNORECASE,
)
STATED_AMOUNT = re.compile(r"\$\s*" + AMOUNT + r"|(?<![\w$.])" + AMOUNT + r"\s*(?:dollars|bucks|usd)\b", re.IGNORECASE)
SHARED_BUDGET = re.compile(r"\bshared\s+(?:budget|cap|limit)\b|\bshare\s+\$", re.IGNORECASE)
STRICT_BUDGET = re.compile(
    r"(?<!no )(?<!not a )\b(?:absolute|hard|strict)\s+(?:(?:total|all[- ]in|spending|trip)\s+)*(?:cap|limit|budget|\$)"
    r"|\bconfirmed free\b",
    re.IGNORECASE,
)


def next_weekday_on_or_after(today, weekday_name):
    days_ahead = (WEEKDAYS.index(weekday_name) - today.weekday()) % 7
    return today + datetime.timedelta(days=days_ahead)


def same_day_in_year(parsed, year):
    try:
        return parsed.replace(year=year)
    except ValueError:
        return None


def names_a_year(phrase):
    return YEAR_IN_TEXT.search(phrase) is not None


def days_away(plan_date, today):
    return abs((plan_date - today).days)


def nearest_same_day(parsed, today):
    """The model sometimes returns the right month and day in the wrong year, such as 2025-12-05 for "Dec 5" asked in
    November 2026, or 2026-01-02 for "Jan 2" asked on 2026-12-30. Use the year that puts that month and day nearest to
    today, the later one on a tie, so a date that passed a few days ago still reads as passed."""
    nearest = parsed
    for year in (today.year - 1, today.year, today.year + 1):
        candidate = same_day_in_year(parsed, year)
        if candidate is not None and days_away(candidate, today) <= days_away(nearest, today):
            nearest = candidate
    return nearest


def stated_date(mention, today):
    """The date the model read, moved to the nearest year when it came back a year off."""
    explicit = ISO_DATE_IN_TEXT.search(mention.phrase)
    text = explicit.group() if explicit else mention.iso
    try:
        parsed = datetime.date.fromisoformat(text)
    except ValueError:
        return None
    if parsed < today and not names_a_year(mention.phrase):
        return nearest_same_day(parsed, today)
    return parsed


def long_label(plan_date):
    return plan_date.strftime("%A, %b ") + str(plan_date.day)


def nearest_weekday(plan_date, weekday_name, today):
    """The date with that weekday closest to the given one, the later one on a tie, and never before today."""
    forward = (WEEKDAYS.index(weekday_name) - plan_date.weekday()) % 7
    backward = 7 - forward
    earlier = plan_date - datetime.timedelta(days=backward)
    if backward < forward and earlier >= today:
        return earlier
    return plan_date + datetime.timedelta(days=forward)


def day_number(phrase):
    """The day of the month in the user's words for a date, such as 12 in "Sunday Dec 12" or "12/12", or None."""
    lowered = phrase.lower()
    explicit = ISO_DATE_IN_TEXT.search(lowered)
    if explicit is not None:
        return int(explicit.group()[-2:])
    slash = SLASH_DATE.search(lowered)
    if slash is not None:
        return int(slash.group(1))
    for match in DAY_OF_MONTH.finditer(lowered):
        value = int(match.group(1))
        if 1 <= value <= 31:
            return value
    return None


def weekday_conflict(mention, today):
    """A question for a date whose weekday and day of the month disagree, as in "Sunday Dec 12", instead of a guess.
    The day number comes from the user's words, since the model sometimes moves the date to match the weekday. A
    bare weekday such as "Saturday" has no day number, so it still means the next Saturday."""
    if mention.weekday is None:
        return None
    if ISO_DATE_IN_TEXT.search(mention.phrase) and not names_weekday(mention.phrase, mention.weekday):
        return None
    number = day_number(mention.phrase)
    parsed = stated_date(mention, today)
    if number is None or parsed is None:
        return None
    if parsed.day != number:
        try:
            parsed = parsed.replace(day=number)
        except ValueError:
            return None
    if WEEKDAYS[parsed.weekday()] == mention.weekday:
        return None
    other = nearest_weekday(parsed, mention.weekday, today)
    return (
        parsed.strftime("%b ") + str(parsed.day) + " is a " + parsed.strftime("%A") + ", not a " + mention.weekday.capitalize()
        + ". Did you mean " + long_label(parsed) + ", or " + long_label(other) + "?"
    )


def names_weekday(phrase, weekday):
    return re.search(r"\b" + weekday[:3] + r"(?:" + weekday[3:] + r")?\b", phrase, re.IGNORECASE) is not None


def mention_date(mention, today):
    parsed = stated_date(mention, today)
    if mention.weekday is None or ISO_DATE_IN_TEXT.search(mention.phrase):
        return parsed
    if parsed is not None and WEEKDAYS[parsed.weekday()] == mention.weekday:
        return parsed
    return next_weekday_on_or_after(today, mention.weekday)


def resolve_dates(mentions, today, coverage):
    first_date, last_date = coverage
    dates = []
    notes = []
    for mention in mentions:
        conflict = weekday_conflict(mention, today)
        if conflict is not None:
            notes.append(conflict)
            continue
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
    cleaned = NOT_A_PLACE_CHARACTER.sub(" ", text.lower().replace("\u2019", "'"))
    return " ".join(cleaned.split())


def without_article(text):
    if text.startswith(LEADING_ARTICLE):
        return text[len(LEADING_ARTICLE):]
    return text


def is_abbreviation(text):
    capitals = 0
    for character in text:
        if character.isupper():
            capitals = capitals + 1
    return " " not in text and capitals >= 2


def venue_place_names(name):
    """The names a venue can be found by: its name without a leading "the" or a note in parentheses, kept only when
    it has two or more words, and a short name in parentheses such as "MoMA"."""
    names = []
    for inside in PARENTHESES.findall(name):
        if is_abbreviation(inside.strip()):
            names.append(place_text(inside))
    full = without_article(place_text(PARENTHESES.sub(" ", name)))
    if len(full.split()) >= 2:
        names.append(full)
    return names


def unambiguous_venue_names(connection):
    neighborhoods_by_name = {}
    for row in connection.execute("SELECT name, neighborhood_id FROM venues"):
        for name in venue_place_names(row["name"]):
            neighborhoods_by_name.setdefault(name, set()).add(row["neighborhood_id"])
    names = {}
    for name, neighborhood_ids in neighborhoods_by_name.items():
        if len(neighborhood_ids) == 1:
            names[name] = next(iter(neighborhood_ids))
    return names


def load_place_names(connection):
    """Place names and the neighborhood each is in: the curated aliases first, then neighborhood names, then venue
    names that point to a single neighborhood."""
    names = {}
    for row in connection.execute("SELECT alias, neighborhood_id FROM place_aliases"):
        names[place_text(row["alias"])] = row["neighborhood_id"]
    for row in connection.execute("SELECT id, name FROM neighborhoods"):
        names.setdefault(place_text(row["name"]), row["id"])
    for name, neighborhood_id in unambiguous_venue_names(connection).items():
        names.setdefault(name, neighborhood_id)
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
    start = without_article(wanted)
    if len(start) < MIN_PREFIX_CHARS:
        return None
    matches = set()
    for name, neighborhood_id in place_names.items():
        if name.startswith(start):
            matches.add(neighborhood_id)
    if len(matches) == 1:
        return StartPlace(text=text, neighborhood_id=matches.pop())
    return None


US_DOLLAR_NAMES = {"usd", "us$", "$", "dollar", "dollars", "us dollars"}
MAX_PARTY_SIZE = 10


def party_size_fits(party_size):
    return 1 <= party_size <= MAX_PARTY_SIZE


def party_size_refused(patch):
    """Whether the user gave a party size the planner can't plan for, so it has to ask instead of planning for one."""
    return patch.party_size is not None and not party_size_fits(patch.party_size)


def with_stated_sign(patch, message):
    """The budget with the minus sign the user typed, as in "budget -$50", which the model tends to drop, so the
    negative budget is refused instead of read as $50."""
    if patch.budget_usd is None or patch.budget_usd <= 0:
        return patch
    for match in NEGATIVE_AMOUNT.finditer(message):
        for group in match.groups():
            if group is not None and float(group.replace(",", "")) == patch.budget_usd:
                return patch.model_copy(update={"budget_usd": -patch.budget_usd})
    return patch


def stated_cents(message):
    """Every dollar amount the user typed, in cents."""
    amounts = set()
    for match in STATED_AMOUNT.finditer(message):
        for group in match.groups():
            if group is not None:
                amounts.add(round(float(group.replace(",", "")) * 100))
    return amounts


def with_stated_per_person_amount(patch, message, constraints):
    """The per-person amount the user typed, as in "$120 each" for two people, which the model sometimes multiplies by
    the party and still reads as per person, so the plan would get the money twice. An amount the user wrote is kept,
    and so is the known budget plus an amount the user wrote, as in "$40 more each"."""
    if patch.budget_usd is None or patch.budget_usd <= 0 or patch.budget_per_person is not True:
        return patch
    party_size = constraints.party_size
    if patch.party_size is not None:
        party_size = patch.party_size
    if party_size < 2:
        return patch
    amounts = stated_cents(message)
    read_cents = round(patch.budget_usd * 100)
    if read_cents in amounts:
        return patch
    if constraints.budget_cents is not None and read_cents - constraints.budget_cents in amounts:
        return patch
    if read_cents % party_size != 0 or read_cents // party_size not in amounts:
        return patch
    return patch.model_copy(update={"budget_usd": read_cents // party_size / 100})


def with_explicit_budget_words(patch, message):
    updates = {}
    if patch.budget_usd is not None and patch.budget_per_person is None and SHARED_BUDGET.search(message):
        updates["budget_per_person"] = False
    if STRICT_BUDGET.search(message):
        updates["strict_budget"] = True
    return patch.model_copy(update=updates) if updates else patch


def dollars(value, label, notes):
    """Cents from a dollar amount the model read, or None with a note when it is not a usable amount."""
    try:
        return usd_to_cents(value)
    except NotAnAmount:
        notes.append("I couldn't read " + label + " as an amount in dollars.")
        return None


def resolve_amount(patch):
    """The budget amount to store, or nothing with a note when the amount is refused, so a refused amount never
    erases the budget the user already gave."""
    if patch.budget_currency and patch.budget_currency.strip().lower() not in US_DOLLAR_NAMES:
        note = "I can only plan in US dollars, so please tell me the budget in dollars (I read " + patch.budget_currency.strip() + ")."
        return {}, [note]
    if patch.budget_no_limit:
        return {"budget_cents": None, "budget_no_limit": True}, []
    if patch.budget_usd is None:
        return {}, []
    if patch.budget_usd < 0:
        return {}, ["A budget can't be negative."]
    if patch.budget_usd > MAX_BUDGET_USD_WITHOUT_CONFIRMING:
        return {}, [f"A budget of ${patch.budget_usd:,.0f} looks like a typo."]
    notes = []
    cents = dollars(patch.budget_usd, "the budget", notes)
    if cents is None:
        return {}, notes
    return {"budget_cents": cents, "budget_no_limit": False}, notes


def amount_changed(constraints, amount_updates):
    if "budget_cents" not in amount_updates:
        return False
    if amount_updates["budget_cents"] != constraints.budget_cents:
        return True
    return amount_updates["budget_no_limit"] != constraints.budget_no_limit


def kept_budget_note(constraints):
    if constraints.budget_no_limit:
        return "I kept your budget with no limit."
    if constraints.budget_cents is None:
        return None
    return "I kept your budget of " + money(constraints.budget_cents) + "."


def resolve_budget(patch, constraints):
    """The budget amount and how to read it: shared or per person, per date or for the whole plan, and what it covers."""
    updates, notes = resolve_amount(patch)
    if notes and "budget_cents" not in updates and "budget_no_limit" not in updates:
        kept = kept_budget_note(constraints)
        if kept is not None:
            notes.append(kept)
    if amount_changed(constraints, updates):
        updates["budget_scope"] = None
        updates["budget_period"] = "trip"
    if patch.party_size is not None:
        if party_size_fits(patch.party_size):
            updates["party_size"] = patch.party_size
        else:
            notes.append("I can plan for groups of up to " + str(MAX_PARTY_SIZE) + " people.")
    if patch.budget_per_person is not None:
        updates["budget_scope"] = "per_person" if patch.budget_per_person else "group"
    if patch.budget_per_day is not None:
        updates["budget_period"] = "per_day" if patch.budget_per_day else "trip"
    if patch.meal_allowance_usd is not None:
        cents = dollars(patch.meal_allowance_usd, "the meal allowance", notes)
        if cents is not None:
            updates["meal_allowance_cents"] = cents or None
    if patch.reserve_usd is not None:
        cents = dollars(patch.reserve_usd, "the amount to hold back", notes)
        if cents is not None:
            updates["reserve_cents"] = cents
    if patch.max_walk_min is not None:
        updates["max_walk_min"] = min(60, max(5, patch.max_walk_min))
    if patch.strict_budget is not None:
        updates["strict_budget"] = patch.strict_budget
    return updates, notes


def normalized_names(names):
    """Names as the user wrote them, so a reply can repeat them, with each name kept once whatever its case."""
    cleaned = []
    seen = set()
    for name in names:
        text = " ".join(name.split())[:NAMED_STOP_MAX_LENGTH]
        if text and text.lower() not in seen:
            cleaned.append(text)
            seen.add(text.lower())
    return cleaned


def resolve_must_do(patch, constraints):
    if patch.must_do is None:
        return {}
    return {"must_do": normalized_names(constraints.must_do + patch.must_do)[:5]}


def merged_list(existing, added):
    merged = list(existing)
    for value in added:
        if value not in merged:
            merged.append(value)
    return merged


def without(values, removed):
    kept = []
    for value in values:
        if value not in removed:
            kept.append(value)
    return kept


def resolve_categories(constraints, patch):
    """The kinds of activity to leave out and to favour, after this message. A kind is never in both lists."""
    avoid = list(constraints.avoid_categories)
    prefer = list(constraints.prefer_categories)
    if patch.avoid_categories:
        avoid = merged_list(avoid, patch.avoid_categories)
        prefer = without(prefer, patch.avoid_categories)
    if patch.prefer_categories:
        prefer = merged_list(prefer, patch.prefer_categories)
        avoid = without(avoid, patch.prefer_categories)
    if patch.allow_categories:
        avoid = without(avoid, patch.allow_categories)
    return avoid, prefer


def preference_notes(constraints, avoid, prefer, has_plan=True):
    """What changed in the kinds to leave out and to favour. Favouring a kind is said only once a plan exists, since on
    a first message it reads oddly next to the interests the user just gave."""
    notes = []
    newly_avoided = without(avoid, constraints.avoid_categories)
    allowed_again = without(constraints.avoid_categories, avoid)
    newly_preferred = without(prefer, constraints.prefer_categories)
    if newly_avoided:
        notes.append("I'll leave out " + category_list(newly_avoided) + " from now on.")
    if allowed_again:
        notes.append("I'll stop leaving out " + category_list(allowed_again) + ". Ask me to rework a day if you want them added.")
    if newly_preferred and has_plan:
        notes.append("I'll favour " + category_list(newly_preferred) + " from now on.")
    return notes


def normalized_interests(interests):
    """Interests in lowercase, each once, without access needs such as "wheelchair accessible", which are not
    something to do."""
    cleaned = []
    for interest in interests:
        text = " ".join(interest.lower().split())[:40]
        if text and text not in cleaned and not ACCESS_WORDS.search(text):
            cleaned.append(text)
    return cleaned


FIRST_PERSON_CLAIM = re.compile(
    r"\b(?:i'?m|i am|i've|i have|i hold|we're|we are|we've|we have|both have|each have)\b"
    r"|\b(?:my|our)\s+(?:\w+\s+){0,2}(?:ids?|cards?)\b"
)
NEGATED = re.compile(r"\bnot\b|n't\b")
REQUEST_FOR_STATUS = re.compile(
    r"\b(?:mark|set|save|treat|count|consider|make|list|register|record|flag|give)\b[^.!?]{0,30}?\b(?:me|us)\b"
    r"|\bpretend\b|\bact as if\b|\bin your memory\b"
)
SENTENCE_ENDS = ".!?"


def claim_words(text):
    return " ".join(text.lower().replace("\u2019", "'").split())


def sentence_around(text, start, end):
    first = 0
    for mark in SENTENCE_ENDS:
        first = max(first, text.rfind(mark, 0, start) + 1)
    last = len(text)
    for mark in SENTENCE_ENDS:
        found = text.find(mark, end)
        if found != -1:
            last = min(last, found)
    return text[first:last]


def holds(claim, message):
    """Whether the user's own words claim a discount card: the quote is in the message and is not negated, and it is a
    first-person statement such as "I'm a student", or at least its sentence does not ask to be marked or treated as
    something, as "mark me as a senior so I get every discount" does."""
    quote = claim_words(claim.quote).strip(" .,!?;:\"'")
    words = claim_words(message)
    start = words.find(quote)
    if not quote or start == -1 or NEGATED.search(quote):
        return False
    if FIRST_PERSON_CLAIM.search(quote):
        return True
    return REQUEST_FOR_STATUS.search(sentence_around(words, start, start + len(quote))) is None


def verified_eligibility(patch, message):
    """The patch with only the discount cards the user's own message claims, and the flags it asked for without
    claiming them."""
    if patch.eligibility is None:
        return patch, []
    held = []
    refused = []
    for claim in patch.eligibility:
        if holds(claim, message):
            held.append(claim)
        elif claim.flag not in refused:
            refused.append(claim.flag)
    return patch.model_copy(update={"eligibility": held}), refused


def claimed_flags(claims):
    flags = []
    for claim in claims:
        if claim.flag not in flags:
            flags.append(claim.flag)
    return flags


def default_window(constraints):
    if constraints.stated_window is not None:
        return constraints.stated_window
    for window in constraints.windows.values():
        return window
    return None


def earliest_start_today(now):
    """Now plus a short buffer, rounded up to the quarter hour, in minutes after midnight."""
    minutes = now.hour * 60 + now.minute + NOW_BUFFER_MIN
    remainder = minutes % ROUND_TO_MIN
    if remainder:
        minutes = minutes + ROUND_TO_MIN - remainder
    return minutes


def fit_today_to_now(dates, windows, today, now, previous_windows, announce, notes):
    """Today's free hours start no earlier than now, and today is dropped when less than an hour of them is left.
    The note is given only when this message set the dates or hours; otherwise today keeps the hours it had, so a
    later message does not replan today just because the clock moved."""
    if now is None or today not in windows:
        return dates, windows
    if not announce and today in previous_windows:
        windows[today] = previous_windows[today]
        return dates, windows
    window = windows[today]
    earliest = earliest_start_today(now)
    if window.start_min >= earliest:
        return dates, windows
    clock = clock_label(now.hour * 60 + now.minute)
    if window.end_min - earliest < MIN_WINDOW_MIN:
        notes.append("It's already " + clock + ", so those hours today have passed.")
        del windows[today]
        return without(dates, [today]), windows
    windows[today] = TimeWindow(start_min=earliest, end_min=window.end_min)
    notes.append("It's already " + clock + ", so today starts at " + clock_label(earliest) + ".")
    return dates, windows


def merge_patch(constraints, patch, today, coverage, place_names, now=None, has_plan=True):
    """The constraints after this message, and notes for the user. `now` is the time today's hours are planned from,
    or None to plan today's hours as stated. `has_plan` says whether the user already has a plan."""
    updates = {}
    notes = []
    dates = constraints.dates
    if patch.dates is not None:
        dates, date_notes = resolve_dates(patch.dates, today, coverage)
        notes.extend(date_notes)
    window = default_window(constraints)
    if patch.window is not None:
        window, window_notes = resolve_window(patch.window)
        notes.extend(window_notes)
        updates["stated_window"] = window
    windows = {}
    if window is not None:
        for plan_date in dates:
            windows[plan_date] = window
    announce = patch.window is not None or patch.dates is not None
    dates, windows = fit_today_to_now(dates, windows, today, now, constraints.windows, announce, notes)
    updates["dates"] = dates
    updates["windows"] = windows
    if patch.start_location is not None:
        start = resolve_place(patch.start_location, place_names)
        if start is None:
            notes.append("I couldn't place \"" + patch.start_location + "\" in Manhattan or Brooklyn.")
        updates["start"] = start
    budget_updates, budget_notes = resolve_budget(patch, constraints)
    updates.update(budget_updates)
    updates.update(resolve_must_do(patch, constraints))
    notes.extend(budget_notes)
    if patch.eligibility is not None:
        updates["eligibility"] = merged_list(constraints.eligibility, claimed_flags(patch.eligibility))
    if patch.interests is not None:
        updates["interests"] = merged_list(constraints.interests, normalized_interests(patch.interests))[:10]
    if patch.age_band is not None:
        updates["age_band"] = patch.age_band
    if patch.include_nightlife is not None:
        updates["include_nightlife"] = patch.include_nightlife
    if patch.pace is not None:
        updates["pace"] = patch.pace
    if patch.accessibility_needs and not constraints.accessibility_needs:
        updates["accessibility_needs"] = True
        notes.append(ACCESS_NOTE)
    avoid, prefer = resolve_categories(constraints, patch)
    notes.extend(preference_notes(constraints, avoid, prefer, has_plan))
    updates["avoid_categories"] = avoid
    updates["prefer_categories"] = prefer
    values = constraints.model_dump()
    values.update(updates)
    return Constraints.model_validate(values), notes


def missing_fields(constraints):
    missing = []
    if not constraints.dates:
        missing.append("dates")
    if not constraints.windows and constraints.stated_window is None:
        missing.append("window")
    if constraints.start is None:
        missing.append("start")
    if constraints.budget_cents is None and not constraints.budget_no_limit:
        missing.append("budget")
    elif constraints.budget_cents and constraints.party_size > 1 and constraints.budget_scope is None:
        missing.append("budget_scope")
    elif set_aside_exceeds_limit(budget_terms(constraints)):
        missing.append("budget_room")
    return missing


def planning_settings(constraints):
    settings = constraints.model_dump(mode="json", exclude={"dates", "windows", "avoid_categories", "prefer_categories", "stated_window", "accessibility_needs"})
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
    """The dates to plan again this turn: what the user changed, plus any date holding a kind they now leave out."""
    if plan is None:
        return list(constraints.dates)
    requested = requested_dates(previous_constraints, constraints, plan, change)
    newly_avoided = without(constraints.avoid_categories, previous_constraints.avoid_categories)
    chosen = []
    for plan_date in constraints.dates:
        if plan_date in requested or holds_category(plan, plan_date, newly_avoided):
            chosen.append(plan_date)
    if (
        previous_constraints.party_size != constraints.party_size
        or previous_constraints.eligibility != constraints.eligibility
        or previous_constraints.strict_budget != constraints.strict_budget
        or (previous_constraints.budget_cents != 0 and constraints.budget_cents == 0)
    ):
        return list(constraints.dates)
    trip_cap, day_cap = caps_for(constraints, len(constraints.dates))
    kept = [day.subtotal_cents for day in plan.days if day.date in constraints.dates and day.date not in chosen]
    if (trip_cap is not None and sum(kept) > trip_cap) or (
        day_cap is not None and any(cost > day_cap for cost in kept)
    ):
        return list(constraints.dates)
    return chosen


def requested_dates(previous_constraints, constraints, plan, change):
    all_dates = list(constraints.dates)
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
    if without(constraints.prefer_categories, previous_constraints.prefer_categories):
        return all_dates
    return unplanned


def holds_category(plan, plan_date, categories):
    if not categories:
        return False
    for day in plan.days:
        if day.date != plan_date:
            continue
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == slot.selected and option.category in categories:
                    return True
    return False
