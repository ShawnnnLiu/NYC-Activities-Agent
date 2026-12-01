"""Deterministic money rules. Every amount is integer cents in US dollars.

Costs fall into three kinds and are never mixed:
- known: verified admissions and fares
- estimated: sourced but stale prices, and the top of a price range, counted at that conservative amount
- unresolved: no usable amount, which is never counted as zero
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from planner.models import BudgetTerms

CENT = Decimal("0.01")
INCLUDED = ["admissions", "transit fares"]
ALWAYS_EXCLUDED = ["food and drink", "shopping", "taxis and rideshares", "tips"]


class NotAnAmount(ValueError):
    pass


def usd_to_cents(value):
    """Dollars to cents with decimal arithmetic, rounding half a cent up. Floats go through their shortest text form."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise NotAnAmount(str(value)) from error
    if not amount.is_finite() or amount < 0:
        raise NotAnAmount(str(value))
    return int((amount / CENT).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def money(cents):
    if cents % 100 == 0:
        return "$" + str(cents // 100)
    return f"${cents // 100}.{cents % 100:02d}"


def party_text(party_size):
    if party_size == 1:
        return "1 person"
    return str(party_size) + " people"


def date_count_text(count):
    if count == 1:
        return "1 date"
    return str(count) + " dates"


def budget_terms(constraints, date_count=None):
    """The limit as the planner reads it, with what it covers, in plain words."""
    if date_count is None:
        date_count = max(1, len(constraints.dates))
    party = constraints.party_size
    scope = constraints.budget_scope or "group"
    included = list(INCLUDED)
    excluded = list(ALWAYS_EXCLUDED)
    if constraints.meal_allowance_cents is not None:
        included.append("a meal allowance")
        excluded.remove("food and drink")
    if constraints.budget_no_limit or constraints.budget_cents is None:
        return BudgetTerms(
            amount_cents=None, scope=scope, period=constraints.budget_period, party_size=party, dates=date_count,
            limit_cents=None, meal_allowance_cents=constraints.meal_allowance_cents, reserve_cents=constraints.reserve_cents,
            included=included, excluded=excluded, text="No spending limit, for " + party_text(party),
        )
    amount = constraints.budget_cents
    per_day = amount
    if scope == "per_person":
        per_day = amount * party
    day_limit = None
    if constraints.budget_period == "per_day":
        day_limit = per_day
        limit = per_day * date_count
    else:
        limit = per_day
    text = money(amount)
    if scope == "per_person" and party > 1:
        text = text + " per person (" + money(per_day) + " for " + party_text(party) + ")"
    elif party > 1:
        text = text + " shared by " + party_text(party)
    if constraints.budget_period == "per_day":
        text = text + " per date, " + money(limit) + " across " + date_count_text(date_count)
    else:
        text = text + " for the whole plan" + ("" if date_count == 1 else " across " + date_count_text(date_count))
    text = text + ", covering " + ", ".join(included)
    if constraints.reserve_cents:
        text = text + ", with " + money(constraints.reserve_cents) + " held back"
    return BudgetTerms(
        amount_cents=amount, scope=scope, period=constraints.budget_period, party_size=party, dates=date_count,
        limit_cents=limit, day_limit_cents=day_limit, meal_allowance_cents=constraints.meal_allowance_cents,
        reserve_cents=constraints.reserve_cents, included=included, excluded=excluded, text=text,
    )


def meals_cents(terms, planned_dates):
    if terms.meal_allowance_cents is None:
        return 0
    return terms.meal_allowance_cents * terms.party_size * planned_dates


def committed_cents(price):
    """The amount a price commits against the limit: the party total, or the top of a range. None when unresolved."""
    if price is None:
        return None
    return price.planning_cents


def is_unresolved(price):
    return committed_cents(price) is None


def is_estimate(price):
    return price is not None and price.status in ("estimated", "range")


def spending_cap(terms):
    """What activities and travel may use: the limit minus any reserve. None means no limit."""
    if terms.limit_cents is None:
        return None
    return max(0, terms.limit_cents - terms.reserve_cents)


def caps_for(constraints, planned_dates):
    """(trip cap, day cap) that admissions and fares may use, after any reserve and meal allowance. None means no cap."""
    terms = budget_terms(constraints)
    trip_cap = spending_cap(terms)
    if trip_cap is not None:
        trip_cap = max(0, trip_cap - meals_cents(terms, planned_dates))
    day_cap = None
    if terms.day_limit_cents is not None:
        day_cap = max(0, terms.day_limit_cents - meals_cents(terms, 1))
    return trip_cap, day_cap


def set_aside_cents(terms):
    return meals_cents(terms, terms.dates) + terms.reserve_cents


def set_aside_exceeds_limit(terms):
    return terms.limit_cents is not None and set_aside_cents(terms) > terms.limit_cents


def set_aside_note(terms):
    parts = []
    meals = meals_cents(terms, terms.dates)
    if meals:
        parts.append("keeping " + money(meals) + " for food")
    if terms.reserve_cents:
        parts.append("holding back " + money(terms.reserve_cents))
    text = " and ".join(parts)
    if len(parts) > 1:
        text = text + " comes to " + money(set_aside_cents(terms)) + ","
    else:
        text = text + " is"
    return text[0].upper() + text[1:] + " more than your " + money(terms.limit_cents) + " budget."


def budget_status(limit_cents, total_cents, unresolved, estimated):
    if limit_cents is None:
        return "no_limit", "No limit was set."
    if total_cents > limit_cents:
        over = money(total_cents - limit_cents)
        return "over_limit", "The counted costs come to " + money(total_cents) + ", " + over + " over the " + money(limit_cents) + " limit."
    if unresolved:
        noun = "price is" if unresolved == 1 else "prices are"
        return "unverified", str(unresolved) + " " + noun + " not known, so staying within the limit cannot be confirmed."
    if estimated:
        noun = "price is an estimate" if estimated == 1 else "prices are estimates"
        return "estimated", str(estimated) + " " + noun + ", counted at the conservative amount shown."
    return "verified", "Every included cost has a sourced price and the total fits the limit."
