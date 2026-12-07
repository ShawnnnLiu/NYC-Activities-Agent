import re

MINUTES_IN_DAY = 1440
MOSTLY_FREE_SHARE = 3
WORD = re.compile(r"[a-z0-9]+")


def activity_key(title):
    return " ".join(WORD.findall(title.lower()))


def clock_24(minutes):
    clock_min = minutes % MINUTES_IN_DAY
    text = f"{clock_min // 60:02d}:{clock_min % 60:02d}"
    if minutes >= MINUTES_IN_DAY:
        text = text + " (next day)"
    return text


def clock_label(minutes):
    clock_min = minutes % MINUTES_IN_DAY
    hour = clock_min // 60
    suffix = "AM"
    if hour >= 12:
        suffix = "PM"
    hour_12 = hour % 12
    if hour_12 == 0:
        hour_12 = 12
    text = f"{hour_12}:{clock_min % 60:02d} {suffix}"
    if minutes >= MINUTES_IN_DAY:
        text = text + " (next day)"
    return text


CATEGORY_LABELS = {
    "museum": "museums",
    "art": "art",
    "music": "music",
    "theater": "theater",
    "comedy": "comedy",
    "film": "film",
    "outdoors": "outdoor places",
    "tour_talk": "tours and talks",
    "market_food": "markets and food",
    "family": "family events",
    "fitness": "fitness classes",
    "sports": "sports",
    "festival": "festivals",
    "nightlife": "nightlife",
    "other": "other events",
}


def category_list(categories, capitalized=False):
    labels = []
    for category in categories:
        labels.append(CATEGORY_LABELS[category])
    if len(labels) > 1:
        text = ", ".join(labels[:-1]) + " and " + labels[-1]
    else:
        text = labels[0]
    if capitalized:
        return text[0].upper() + text[1:]
    return text


def preference_lines(constraints):
    """What the planner remembers about the kinds of activity the user wants, in the words the panel shows."""
    lines = []
    if constraints.avoid_categories:
        lines.append("Leaving out " + category_list(constraints.avoid_categories))
    if constraints.prefer_categories:
        lines.append("Favouring " + category_list(constraints.prefer_categories))
    return lines


def money(cents):
    if cents % 100 == 0:
        return "$" + str(cents // 100)
    return f"${cents / 100:.2f}"


def stop_count(count):
    if count == 1:
        return "1 stop"
    return str(count) + " stops"


def date_label(plan_date):
    return plan_date.strftime("%a, %b ") + str(plan_date.day)


def price_text(price):
    """Plain words for a price. A range or an estimate is never written as a confirmed charge."""
    if price is None or price.status == "unknown":
        return "price not published"
    if price.status == "range":
        if price.max_cents is None:
            return "from " + money(price.list_cents) + ", top price not published"
        return money(price.list_cents) + " to " + money(price.max_cents) + " per ticket, counted at " + money(price.planning_cents)
    total = price.planning_cents
    if total == 0:
        text = "free"
    elif price.quantity > 1:
        text = money(total) + " for " + str(price.quantity) + " (" + money(price.final_cents) + " for you)"
    else:
        text = money(total)
    if price.status == "estimated":
        text = text + ", estimated from the price confirmed on " + price.as_of.isoformat()
    return text


def kind_text(category):
    return category.replace("_", " ")


def candidate_row(candidate):
    if candidate.kind == "fixed":
        timing = "fixed " + clock_24(candidate.available.start_min) + "-" + clock_24(candidate.available.end_min)
    else:
        timing = "open " + clock_24(candidate.available.start_min) + "-" + clock_24(candidate.available.end_min)
    parts = [
        candidate.candidate_id,
        candidate.title,
        candidate.category,
        candidate.neighborhood,
        timing,
        str(candidate.duration_min) + " min",
        price_text(candidate.price),
    ]
    return " | ".join(parts)


def selected_options(day):
    options = []
    for slot in day.slots:
        for option in slot.options:
            if option.candidate_id == slot.selected:
                options.append(option)
    return options


def leg_text(leg):
    if leg.from_id == "start":
        place = "leaves the start point at " + clock_label(leg.depart_min) + ", "
    elif leg.to_id == "start":
        place = "heads back at " + clock_label(leg.depart_min) + ", "
    else:
        place = "then "
    text = place + str(leg.minutes) + " min by " + leg.mode
    if leg.fare_cents:
        text = text + " (" + money(leg.fare_cents) + ")"
    return text


def day_detail_lines(day):
    lines = []
    header = date_label(day.date) + " (" + day.status + ")"
    if day.slots:
        header = header + ", day cost " + money(day.subtotal_cents)
    lines.append(header)
    options = selected_options(day)
    for index, option in enumerate(options):
        lines.append("  " + leg_text(day.legs[index]))
        location = option.neighborhood
        if option.address:
            location += " (published location: " + option.address + ")"
        lines.append(
            "  " + clock_label(option.start_min) + " to " + clock_label(option.end_min) + ": "
            + option.title + ", " + location + ", kind " + kind_text(option.category) + ", " + price_text(option.price)
        )
    if day.legs:
        lines.append("  " + leg_text(day.legs[-1]))
    if day.slots and is_mostly_free(day):
        lines.append("  mostly free: activities fill " + hours_number(planned_minutes(day)) + " of " + hours_number(window_minutes(day)) + " free hours")
    if day.note:
        lines.append("  note: " + day.note)
    for suggestion in day.relax:
        lines.append("  to get more options: " + suggestion.detail)
    return lines


def planned_minutes(day):
    total = 0
    for option in selected_options(day):
        total = total + option.end_min - option.start_min
    return total


def window_minutes(day):
    return day.window.end_min - day.window.start_min


def is_mostly_free(day):
    return planned_minutes(day) * MOSTLY_FREE_SHARE < window_minutes(day)


def hours_number(minutes):
    hours = round(minutes / 60, 1)
    if hours == int(hours):
        return str(int(hours))
    return str(hours)


def day_brief_line(day):
    return date_label(day.date) + ": unchanged, " + stop_count(len(day.slots))


def plan_summary(plan, focus_dates=None):
    if plan is None:
        return "No plan yet."
    lines = []
    for day in plan.days:
        if focus_dates is None or day.date in focus_dates:
            lines.extend(day_detail_lines(day))
        else:
            lines.append(day_brief_line(day))
    budget = plan.budget
    total_line = "Planned spending " + money(budget.total_cents) + " (" + money(budget.admissions_cents) + " admissions, " + money(budget.transport_cents) + " fares"
    if budget.meals_cents:
        total_line = total_line + ", " + money(budget.meals_cents) + " meals"
    if budget.reserve_cents:
        total_line = total_line + ", " + money(budget.reserve_cents) + " held back"
    total_line = total_line + ")"
    if budget.limit_cents is not None:
        total_line = total_line + " of a " + money(budget.limit_cents) + " limit"
    if plan.days and plan.budget.terms is not None and plan.budget.terms.party_size > 1:
        total_line = total_line + "; fares are for all " + str(plan.budget.terms.party_size) + " people"
    lines.append(total_line)
    if budget.terms is not None:
        lines.append("Budget read as: " + budget.terms.text + ". Not included: " + ", ".join(budget.terms.excluded) + ".")
    if budget.remaining_cents is not None and budget.remaining_cents >= 0:
        lines.append(money(budget.remaining_cents) + " unallocated")
    lines.append("Budget: " + status_sentence(budget))
    if budget.unknown_price_items and budget.status == "over_limit":
        lines.append(unpublished_sentence(budget.unknown_price_items))
    return "\n".join(lines)


def unpublished_sentence(count):
    if count == 1:
        return "One stop has no published price, so the total leaves it out."
    return str(count) + " stops have no published price, so the total leaves them out."


def status_sentence(budget):
    """The budget's status in plain words, for the reply and the prompts that describe the plan."""
    if budget.status == "no_limit":
        if budget.unknown_price_items:
            return "There is no budget limit. " + unpublished_sentence(budget.unknown_price_items)
        return "There is no budget limit."
    if budget.status == "over_limit":
        return "The plan comes to " + money(budget.total_cents) + ", " + money(budget.total_cents - budget.limit_cents) + " over your budget."
    if budget.status == "unverified":
        if budget.unknown_price_items == 1:
            return "One stop has no published price, so I can't confirm the plan fits your budget."
        return str(budget.unknown_price_items) + " stops have no published price, so I can't confirm the plan fits your budget."
    if budget.status == "estimated":
        return "Some prices are estimates, counted at the higher amount, and the plan fits your budget at those amounts."
    return "Every stop has a published price, and the plan fits your budget."
