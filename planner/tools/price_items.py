import datetime

from planner import config
from planner.models import Price


def unknown_price(source_url, as_of, note):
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
    )


def list_price(list_cents, is_from_price, source_url, as_of, note):
    return Price(
        list_cents=list_cents,
        applied_discount_cents=0,
        applied_rule=None,
        final_cents=list_cents,
        potential_discount_cents=None,
        potential_final_cents=None,
        potential_rule=None,
        is_from_price=is_from_price,
        note=note,
        source_url=source_url,
        as_of=as_of,
    )


def event_price(connection, event_id):
    row = connection.execute(
        "SELECT list_price_cents, price_max_cents, price_note, price_basis, source_url, fetched_at FROM events WHERE id = ?",
        (event_id,),
    ).fetchone()
    as_of = row["fetched_at"][:10]
    note = row["price_basis"] or row["price_note"]
    if row["list_price_cents"] is None:
        return unknown_price(row["source_url"], as_of, note)
    is_from_price = row["price_max_cents"] is not None and row["price_max_cents"] > row["list_price_cents"]
    return list_price(row["list_price_cents"], is_from_price, row["source_url"], as_of, note)


EVIDENCE_NOTES = {
    "stale": "Last confirmed on the venue's page more than {days} days ago",
    "unconfirmed": "The latest check could not find this price on the venue's page",
}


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


def venue_price(connection, venue_id):
    row = connection.execute(
        "SELECT admission_cents, source_url, verified_at, price_checked_at, price_check_status, price_basis FROM venues WHERE id = ?",
        (venue_id,),
    ).fetchone()
    state, verified_at = venue_price_evidence(row, config.today())
    as_of = verified_at[:10]
    notes = []
    if row["price_basis"]:
        notes.append(row["price_basis"])
    if state in EVIDENCE_NOTES:
        notes.append(EVIDENCE_NOTES[state].format(days=config.PRICE_FRESH_DAYS))
    note = "; ".join(notes) or None
    if row["admission_cents"] is None:
        return unknown_price(row["source_url"], as_of, note)
    return list_price(row["admission_cents"], False, row["source_url"], as_of, note)


def price_items(connection, candidate_ids):
    prices = {}
    for candidate_id in candidate_ids:
        kind, number = candidate_id.split(":", 1)
        if kind == "evt":
            prices[candidate_id] = event_price(connection, int(number))
        else:
            prices[candidate_id] = venue_price(connection, int(number))
    return prices
