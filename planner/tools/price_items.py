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
        "SELECT list_price_cents, price_max_cents, price_note, source_url, fetched_at FROM events WHERE id = ?",
        (event_id,),
    ).fetchone()
    as_of = row["fetched_at"][:10]
    if row["list_price_cents"] is None:
        return unknown_price(row["source_url"], as_of, row["price_note"])
    is_from_price = row["price_max_cents"] is not None and row["price_max_cents"] > row["list_price_cents"]
    return list_price(row["list_price_cents"], is_from_price, row["source_url"], as_of, row["price_note"])


def venue_price(connection, venue_id):
    row = connection.execute(
        "SELECT admission_cents, source_url, verified_at FROM venues WHERE id = ?",
        (venue_id,),
    ).fetchone()
    as_of = row["verified_at"][:10]
    if row["admission_cents"] is None:
        return unknown_price(row["source_url"], as_of, None)
    return list_price(row["admission_cents"], False, row["source_url"], as_of, None)


def price_items(connection, candidate_ids):
    prices = {}
    for candidate_id in candidate_ids:
        kind, number = candidate_id.split(":", 1)
        if kind == "evt":
            prices[candidate_id] = event_price(connection, int(number))
        else:
            prices[candidate_id] = venue_price(connection, int(number))
    return prices
