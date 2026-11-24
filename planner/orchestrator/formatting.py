import re

MINUTES_IN_DAY = 1440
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
    if price is None or price.final_cents is None:
        return "price not published"
    text = money(price.final_cents)
    if price.is_from_price:
        text = "from " + text
    if price.final_cents == 0:
        text = "free"
    return text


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


def plan_summary(plan):
    if plan is None:
        return "No plan yet."
    lines = []
    for day in plan.days:
        header = date_label(day.date) + " (" + day.status + ")"
        if day.slots:
            header = header + ", day cost " + money(day.subtotal_cents)
        lines.append(header)
        for option in selected_options(day):
            lines.append(
                "  " + clock_label(option.start_min) + " to " + clock_label(option.end_min) + ": "
                + option.title + ", " + option.neighborhood + ", " + price_text(option.price)
            )
        for leg in day.legs:
            if leg.from_id == "start":
                lines.append("  leaves the start point at " + clock_label(leg.depart_min))
        for suggestion in day.relax:
            lines.append("  to get more options: " + suggestion.detail)
    budget = plan.budget
    total_line = "Total " + money(budget.total_cents) + " (" + money(budget.transport_cents) + " in fares)"
    if budget.limit_cents is not None:
        total_line = total_line + " of a " + money(budget.limit_cents) + " budget"
    lines.append(total_line)
    if budget.unknown_price_items:
        lines.append(str(budget.unknown_price_items) + " stops have no published price and are not counted")
    return "\n".join(lines)
