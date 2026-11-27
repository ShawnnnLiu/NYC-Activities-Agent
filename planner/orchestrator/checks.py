import re

from planner.tools.get_travel import BASE_FARE_CENTS

MAX_REPLY_WORDS = 120
TITLE_PREFIX_WORDS = 3
TITLE_SNIPPET_CHARS = 60
MINUTES_IN_DAY = 1440
DOLLARS = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)")
CLOCK_WITH_MINUTES = re.compile(r"\b(\d{1,2}):(\d{2})(?:\s*([ap])\.?\s?m\b\.?)?", re.IGNORECASE)
CLOCK_HOUR_ONLY = re.compile(r"(?<![:\d])(\d{1,2})\s*([ap])\.?\s?m\b\.?", re.IGNORECASE)
NO_PRICE_CLAIM = re.compile(r"\b(no published price|price (is )?not published|unknown price|no listed price)\b", re.IGNORECASE)
BOOKING_CLAIM = re.compile(
    r"\b(booked|purchased|bought|reserved for you|i reserved|i've reserved|have reserved|tickets are secured)\b",
    re.IGNORECASE,
)


def price_amounts(price, amounts):
    if price is None:
        return
    for value in (
        price.list_cents, price.final_cents, price.potential_final_cents, price.potential_discount_cents,
        price.applied_discount_cents, price.total_cents, price.planning_cents, price.max_cents,
    ):
        if value is not None:
            amounts.add(value)


def plan_amounts(plan, constraints):
    amounts = {BASE_FARE_CENTS}
    if constraints.budget_cents is not None:
        amounts.add(constraints.budget_cents)
    if plan is None:
        return amounts
    budget = plan.budget
    for value in (
        budget.limit_cents, budget.admissions_cents, budget.transport_cents, budget.total_cents, budget.remaining_cents,
        budget.potential_savings_cents, budget.meals_cents, budget.reserve_cents, budget.known_cents, budget.estimated_cents,
    ):
        if value is not None:
            amounts.add(value)
    if budget.terms is not None:
        for value in (budget.terms.amount_cents, budget.terms.day_limit_cents, budget.terms.meal_allowance_cents):
            if value is not None:
                amounts.add(value)
    for day in plan.days:
        amounts.add(day.subtotal_cents)
        if day.limit_cents is not None:
            amounts.add(day.limit_cents)
        day_fares = 0
        for leg in day.legs:
            amounts.add(leg.fare_cents)
            day_fares = day_fares + leg.fare_cents
        amounts.add(day_fares)
        for slot in day.slots:
            for option in slot.options:
                price_amounts(option.price, amounts)
    return amounts


def plan_times(plan, constraints):
    times = set()
    for window in constraints.windows.values():
        times.add(window.start_min % MINUTES_IN_DAY)
        times.add(window.end_min % MINUTES_IN_DAY)
    if plan is None:
        return times
    for day in plan.days:
        for leg in day.legs:
            times.add(leg.depart_min % MINUTES_IN_DAY)
            times.add((leg.depart_min + leg.minutes) % MINUTES_IN_DAY)
        for slot in day.slots:
            for option in slot.options:
                if option.start_min is not None:
                    times.add(option.start_min % MINUTES_IN_DAY)
                    times.add(option.end_min % MINUTES_IN_DAY)
    return times


def dollars_to_cents(text):
    return round(float(text.replace(",", "")) * 100)


def clock_candidates(hour, minute, meridiem):
    if hour > 24 or minute > 59:
        return []
    if meridiem is None:
        values = [(hour * 60 + minute) % MINUTES_IN_DAY]
        if hour < 12:
            values.append((hour + 12) * 60 + minute)
        return values
    hour_24 = hour % 12
    if meridiem.lower() == "p":
        hour_24 = hour_24 + 12
    return [hour_24 * 60 + minute]


def mentioned_times(text):
    mentions = []
    for match in CLOCK_WITH_MINUTES.finditer(text):
        mentions.append((match.group(0).strip(), clock_candidates(int(match.group(1)), int(match.group(2)), match.group(3))))
    for match in CLOCK_HOUR_ONLY.finditer(text):
        mentions.append((match.group(0).strip(), clock_candidates(int(match.group(1)), 0, match.group(2))))
    return mentions


def plan_titles(plan):
    titles = []
    if plan is None:
        return titles
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.title not in titles:
                    titles.append(option.title)
    return titles


def title_prefix(title):
    words = title.split()
    return " ".join(words[:TITLE_PREFIX_WORDS]).lower()


def starts_with_known_title(text_from_here, titles):
    for title in titles:
        if text_from_here.startswith(title.lower()):
            return True
    return False


def altered_title_positions(text, plan):
    titles = plan_titles(plan)
    lowered = text.lower()
    positions = []
    for title in titles:
        prefix = title_prefix(title)
        if len(prefix.split()) < TITLE_PREFIX_WORDS:
            continue
        position = lowered.find(prefix)
        while position != -1:
            if position not in positions and not starts_with_known_title(lowered[position:], titles):
                positions.append(position)
            position = lowered.find(prefix, position + 1)
    positions.sort()
    return positions


def altered_titles(text, plan):
    snippets = []
    for position in altered_title_positions(text, plan):
        snippets.append(text[position:position + TITLE_SNIPPET_CHARS].strip())
    return snippets


def reply_problems(text, plan, constraints):
    problems = []
    amounts = plan_amounts(plan, constraints)
    for match in DOLLARS.finditer(text):
        if dollars_to_cents(match.group(1)) not in amounts:
            problems.append("the amount $" + match.group(1) + " is not in the plan")
    times = plan_times(plan, constraints)
    for mention, candidates in mentioned_times(text):
        if candidates and not set(candidates) & times:
            problems.append("the time " + mention + " is not in the plan")
    for snippet in altered_titles(text, plan):
        problems.append("\"" + snippet + "...\" does not match a title in the plan exactly")
    if plan is not None and plan.budget.unknown_price_items == 0 and NO_PRICE_CLAIM.search(text):
        problems.append("it says a stop has no published price, but every stop in the plan has one")
    if BOOKING_CLAIM.search(text):
        problems.append("it claims something was booked or bought")
    if len(text.split()) > MAX_REPLY_WORDS:
        problems.append("it is longer than " + str(MAX_REPLY_WORDS) + " words")
    if not text.strip():
        problems.append("it is empty")
    return problems
