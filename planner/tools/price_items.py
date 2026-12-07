"""Prices for a party on a date, with the evidence behind each amount.

The applied price is one the user can use as is: the date and weekday match, the user said they hold any card the rule
needs, and no reservation or sign-up is required. Anything that depends on more stays a condition or a potential saving,
outside the committed total.
"""

import datetime
import json

from planner import config
from planner.budget import money
from planner.models import (
    MINUTES_IN_TWO_DAYS,
    AppliedRule,
    PotentialRule,
    Price,
    TimedPrice,
)

WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
EVIDENCE_NOTES = {
    "stale": "Last confirmed on the venue's page more than {days} days ago",
    "unconfirmed": "The latest check could not find this price on the venue's page",
}


def unknown_price(source_url, as_of, note, found_at=None, quantity=1):
    return Price(
        list_cents=None,
        applied_discount_cents=None,
        applied_rule=None,
        final_cents=None,
        potential_discount_cents=None,
        potential_final_cents=None,
        potential_rule=None,
        is_from_price=False,
        note=note,
        source_url=source_url,
        as_of=as_of,
        status="unknown",
        quantity=quantity,
        found_at=found_at,
    )


def list_price(list_cents, is_from_price, source_url, as_of, note, status="verified", quantity=1, verified_at=None, basis=None):
    """A fixed price with no discount. A 'from' price is a range unless a ticket says otherwise."""
    if is_from_price:
        return range_price(list_cents, None, source_url, as_of, note, quantity)
    total = list_cents * quantity
    return Price(
        list_cents=list_cents,
        applied_discount_cents=0,
        applied_rule=None,
        final_cents=list_cents,
        potential_discount_cents=None,
        potential_final_cents=None,
        potential_rule=None,
        is_from_price=False,
        note=note,
        source_url=source_url,
        as_of=as_of,
        status=status,
        quantity=quantity,
        total_cents=total,
        planning_cents=total,
        basis=basis,
        verified_at=verified_at,
    )


def range_price(low_cents, high_cents, source_url, as_of, note, quantity=1):
    """Only a low and a high price: the low end is not a payable price, and the high end is the conservative estimate."""
    planning = None
    if high_cents is not None:
        planning = high_cents * quantity
    return Price(
        list_cents=low_cents,
        applied_discount_cents=None,
        applied_rule=None,
        final_cents=None,
        potential_discount_cents=None,
        potential_final_cents=None,
        potential_rule=None,
        is_from_price=True,
        note=note,
        source_url=source_url,
        as_of=as_of,
        status="range",
        quantity=quantity,
        max_cents=high_cents,
        planning_cents=planning,
    )


def evidence_age_status(checked_on, today):
    if (today - checked_on).days > config.PRICE_FRESH_DAYS:
        return "estimated"
    return "verified"


def event_price(connection, event_id, quantity, today):
    row = connection.execute(
        "SELECT list_price_cents, price_max_cents, price_note, price_basis, source_url, fetched_at FROM events WHERE id = ?",
        (event_id,),
    ).fetchone()
    as_of = datetime.date.fromisoformat(row["fetched_at"][:10])
    note = row["price_note"]
    if row["list_price_cents"] is None:
        return unknown_price(row["source_url"], as_of, note or "The listing gives no price", row["fetched_at"], quantity)
    if row["price_max_cents"] is not None and row["price_max_cents"] > row["list_price_cents"]:
        return range_price(row["list_price_cents"], row["price_max_cents"], row["source_url"], as_of, note, quantity)
    status = evidence_age_status(as_of, today)
    price = list_price(row["list_price_cents"], False, row["source_url"], as_of, note, status, quantity, row["fetched_at"], row["price_basis"])
    return price.model_copy(update={"found_at": row["fetched_at"], "ticket_type": "general"})


def venue_price_evidence(row, today):
    """('verified' | 'stale' | 'unconfirmed', when the price was last confirmed) for a venue row."""
    verified_at = row["verified_at"]
    checked_at = row["price_checked_at"]
    status = row["price_check_status"]
    if checked_at and status == "verified" and checked_at > verified_at:
        verified_at = checked_at
    if checked_at and status == "mismatch" and checked_at > verified_at:
        return "unconfirmed", verified_at
    age_days = (today - datetime.date.fromisoformat(verified_at[:10])).days
    if age_days > config.PRICE_FRESH_DAYS:
        return "stale", verified_at
    return "verified", verified_at


def rule_applies_on(rule, plan_date):
    day = plan_date.isoformat()
    if rule["valid_from"] and day < rule["valid_from"]:
        return False
    if rule["valid_to"] and day > rule["valid_to"]:
        return False
    if rule["weekdays"]:
        return plan_date.weekday() in json.loads(rule["weekdays"])
    return True


def rule_amount(rule, list_cents):
    """One ticket's price under the rule, or None when the rule names no amount (pay what you wish with no minimum)."""
    kind = rule["price_type"]
    value = rule["value"]
    if kind == "free":
        return 0
    if kind == "fixed":
        return value
    if kind == "percent_off":
        return list_cents - (list_cents * value + 50) // 100
    if kind == "amount_off":
        return max(0, list_cents - value)
    if kind == "pay_what_you_wish":
        return value
    return None


def clock(minutes):
    return f"{minutes // 60}:{minutes % 60:02d}"


def rule_when(rule):
    parts = []
    if rule["weekdays"]:
        names = []
        for number in json.loads(rule["weekdays"]):
            names.append(WEEKDAY_NAMES[number])
        parts.append("/".join(names))
    if rule["start_min"] is not None:
        parts.append(clock(rule["start_min"]) + "-" + clock(rule["end_min"]))
    return " ".join(parts)


def condition_text(rule, amount):
    text = rule["label"]
    when = rule_when(rule)
    if when:
        text = text + " (" + when + ")"
    if amount is None:
        text = text + ": you choose the amount, but the plan budgets the full price"
    else:
        text = text + ": " + ("free" if amount == 0 else money(amount))
    if rule["needs_advance_step"] and rule["advance_step"]:
        text = text + ". " + rule["advance_step"]
    if rule["notes"]:
        text = text + ". " + rule["notes"]
    return text


def in_window(rule, start_min):
    if rule["start_min"] is None:
        return True
    return start_min is not None and rule["start_min"] <= start_min < rule["end_min"]


def sort_by_amount(entry):
    return entry[0]


def discount_options(connection, venue_id, list_cents, plan_date, eligibility, start_min):
    applied = []
    potential = []
    conditions = []
    rows = connection.execute("SELECT * FROM discount_rules WHERE venue_id = ? ORDER BY id", (venue_id,)).fetchall()
    for rule in rows:
        if plan_date is None or not rule_applies_on(rule, plan_date):
            continue
        amount = rule_amount(rule, list_cents)
        holds_flag = rule["requires_flag"] is None or rule["requires_flag"] in eligibility
        usable = holds_flag and in_window(rule, start_min) and amount is not None and amount < list_cents
        if usable and not rule["needs_advance_step"]:
            applied.append((amount, rule))
        elif usable and rule["needs_advance_step"]:
            potential.append((amount, rule))
        else:
            conditions.append(condition_text(rule, amount))
    applied.sort(key=sort_by_amount)
    potential.sort(key=sort_by_amount)
    return applied, potential, conditions


def venue_price(connection, venue_id, plan_date, eligibility, quantity, start_min, today):
    row = connection.execute(
        "SELECT source_id, admission_cents, fees_cents, source_url, verified_at, price_checked_at, price_check_status, price_basis "
        "FROM venues WHERE id = ?",
        (venue_id,),
    ).fetchone()
    state, verified_at = venue_price_evidence(row, today)
    cafe = row["source_id"].startswith("cafe-")
    as_of = datetime.date.fromisoformat(verified_at[:10])
    note = None
    if state in EVIDENCE_NOTES:
        note = EVIDENCE_NOTES[state].format(days=config.PRICE_FRESH_DAYS)
    if row["admission_cents"] is None:
        price = unknown_price(row["source_url"], as_of, note, quantity=quantity)
        if cafe:
            return price.model_copy(update={"basis": row["price_basis"], "ticket_type": "cafe purchase"})
        return price
    list_cents = row["admission_cents"]
    fees = row["fees_cents"] or 0
    applied, potential, conditions = discount_options(connection, venue_id, list_cents, plan_date, eligibility, start_min)
    final = list_cents
    applied_rule = None
    discounted_tickets = 0
    counted_notes = []
    if applied:
        amount, rule = applied[0]
        final = amount
        applied_rule = AppliedRule(id=rule["id"], label=rule["label"])
        # A card the user holds covers the user's own ticket. A rule open to everyone covers the whole party.
        discounted_tickets = 1 if rule["requires_flag"] else quantity
        if rule["notes"]:
            counted_notes.append(rule["label"] + ": " + rule["notes"])
    if applied_rule is not None and discounted_tickets < quantity:
        counted_notes.append("The " + applied_rule.label.lower() + " price is counted for your ticket only; the others pay " + money(list_cents))
    total = final * discounted_tickets + list_cents * (quantity - discounted_tickets) + fees * quantity
    potential_rule = None
    potential_final = None
    potential_discount = None
    if potential:
        amount, rule = potential[0]
        if amount < final:
            potential_rule = PotentialRule(id=rule["id"], label=rule["label"], advance_step=rule["advance_step"] or "")
            potential_final = amount
            potential_discount = list_cents - amount
    return Price(
        list_cents=list_cents,
        applied_discount_cents=list_cents - final,
        applied_rule=applied_rule,
        final_cents=final + fees,
        potential_discount_cents=potential_discount,
        potential_final_cents=potential_final,
        potential_rule=potential_rule,
        is_from_price=False,
        note=note,
        source_url=row["source_url"],
        as_of=as_of,
        status="verified" if state == "verified" and not cafe else "estimated",
        quantity=quantity,
        fees_cents=fees,
        total_cents=total,
        planning_cents=total,
        basis=row["price_basis"],
        ticket_type="cafe purchase" if cafe else applied_rule.label if applied_rule else "general admission",
        verified_at=None if cafe else verified_at,
        counted_notes=counted_notes,
        conditions=conditions,
    )


def lowest_venue_price(connection, venue_id, list_cents, plan_date):
    if list_cents is None:
        return None
    lowest = list_cents
    rows = connection.execute("SELECT * FROM discount_rules WHERE venue_id = ?", (venue_id,)).fetchall()
    for rule in rows:
        if not rule_applies_on(rule, plan_date):
            continue
        amount = rule_amount(rule, list_cents)
        if amount is not None and amount < lowest:
            lowest = amount
    return lowest


def deal_time_edges(connection, venue_id, plan_date):
    edges = {0, MINUTES_IN_TWO_DAYS}
    rows = connection.execute("SELECT * FROM discount_rules WHERE venue_id = ? AND start_min IS NOT NULL", (venue_id,)).fetchall()
    for rule in rows:
        if rule_applies_on(rule, plan_date) and rule["start_min"] < rule["end_min"]:
            edges.add(rule["start_min"])
            edges.add(rule["end_min"])
    return sorted(edges)


def venue_prices_by_start(connection, venue_id, plan_date, eligibility, quantity, today):
    edges = deal_time_edges(connection, venue_id, plan_date)
    if len(edges) == 2:
        return []
    timed = []
    for index in range(len(edges) - 1):
        start_min = edges[index]
        price = venue_price(connection, venue_id, plan_date, eligibility, quantity, start_min, today)
        timed.append(TimedPrice(start_min=start_min, end_min=edges[index + 1], price=price))
    return timed


def prices_by_start(connection, candidate_ids, plan_date, eligibility=(), party_size=1):
    today = config.today()
    timed = {}
    for candidate_id in candidate_ids:
        kind, number = candidate_id.split(":", 1)
        if kind == "ven":
            ranges = venue_prices_by_start(connection, int(number), plan_date, eligibility, party_size, today)
            if ranges:
                timed[candidate_id] = ranges
    return timed


def price_items(connection, candidate_ids, plan_date=None, eligibility=(), party_size=1, start_mins=None):
    """Price each candidate for the party on the date. start_mins, when known, decides time-bound deals."""
    if start_mins is None:
        start_mins = {}
    today = config.today()
    prices = {}
    for candidate_id in candidate_ids:
        kind, number = candidate_id.split(":", 1)
        if kind == "evt":
            prices[candidate_id] = event_price(connection, int(number), party_size, today)
        else:
            prices[candidate_id] = venue_price(connection, int(number), plan_date, eligibility, party_size, start_mins.get(candidate_id), today)
    return prices
