"""Why a listing the user asked for is not in the plan, worked out in code so the reply can give the real reason.

Each listing is followed as far as it got: not listed on the date, ruled out by a search filter such as the free
hours, too expensive for the party, too expensive once the fares there and back are added, or affordable but left
out for the rest of the day. When several listings or dates are possible, the one that came closest is the reason.
"""

from dataclasses import dataclass

from planner.budget import party_text
from planner.models import SearchEventsRequest
from planner.orchestrator.formatting import activity_key, date_label, kind_text, money
from planner.orchestrator.matching import names_any_word, names_every_word
from planner.orchestrator.scheduler import day_cost_cents, day_legs, schedule
from planner.orchestrator.selection import lowest_committed_cents
from planner.tools.price_items import price_items, prices_by_start
from planner.tools.search_events import listings_on

REASON_ORDER = ["closed", "sold_out", "excluded", "category", "nightlife", "age", "area", "hours", "unpriced", "price", "fares", "rest_of_day"]
FILTER_REASONS = ["sold_out", "hours", "area", "age", "nightlife", "category", "excluded"]


@dataclass
class Absence:
    reason: str
    title: str
    plan_dates: list
    venue: bool = True
    category: str | None = None
    price_cents: int | None = None
    cost_cents: int | None = None
    money_cents: int | None = None


def listings_by_date(services, constraints, plan_dates):
    found = {}
    for plan_date in plan_dates:
        request = SearchEventsRequest(
            date=plan_date,
            window=constraints.windows[plan_date],
            start_neighborhood_id=constraints.start.neighborhood_id,
            age_band=constraints.age_band,
            include_nightlife=constraints.include_nightlife,
            exclude_categories=constraints.avoid_categories,
        )
        found[plan_date] = listings_on(services.connection, request)
    return found


def priced_candidate(connection, candidate, plan_date, constraints):
    ids = [candidate.candidate_id]
    prices = price_items(connection, ids, plan_date, constraints.eligibility, constraints.party_size)
    timed = prices_by_start(connection, ids, plan_date, constraints.eligibility, constraints.party_size)
    return candidate.model_copy(update={"price": prices[candidate.candidate_id], "prices_by_start": timed.get(candidate.candidate_id, [])})


@dataclass
class DateMoney:
    """The most a date could spend, the shared cap or its day limit, and what is left for it after the other dates."""
    most_cents: int | None
    left_cents: int | None


def over(cents, money_cents):
    return money_cents is not None and cents is not None and cents > money_cents


def cost_absence(candidate, plan_date, day_context, money):
    """Why a priced candidate cannot be planned even on its own: its price, or its price with the fares there and back,
    is more than the money for the date, or it cannot be scheduled in the free hours. None when it fits by itself.
    The whole cap is tried before what the other dates leave, so a stop that no budget split could pay for says so."""
    absence = Absence("price", candidate.title, [plan_date], candidate.candidate_id.startswith("ven:"), candidate.category)
    absence.price_cents = lowest_committed_cents(candidate)
    if day_context.require_price and absence.price_cents is None:
        absence.reason = "unpriced"
        return absence
    if over(absence.price_cents, money.most_cents):
        absence.money_cents = money.most_cents
        return absence
    timeline, _unplaced = schedule([candidate], day_context)
    if not timeline:
        absence.reason = "hours"
        return absence
    absence.cost_cents = day_cost_cents(timeline, day_legs(timeline, day_context))
    for money_cents in (money.most_cents, money.left_cents):
        if over(absence.price_cents, money_cents):
            absence.money_cents = money_cents
            return absence
        if over(absence.cost_cents, money_cents):
            absence.reason = "fares"
            absence.money_cents = money_cents
            return absence
    return None


def listing_absence(listing, plan_date, connection, constraints, day_context, money):
    """How far one listing got on one date before it fell out of the plan."""
    for name in FILTER_REASONS:
        if name in listing.failed:
            return Absence(name, listing.title, [plan_date], listing.venue, listing.category)
    candidate = priced_candidate(connection, listing.candidate, plan_date, constraints)
    absence = cost_absence(candidate, plan_date, day_context, money)
    if absence is None:
        return Absence("rest_of_day", listing.title, [plan_date], listing.venue, listing.category)
    return absence


def spent_cents(absence):
    if absence.cost_cents is not None:
        return absence.cost_cents
    if absence.price_cents is not None:
        return absence.price_cents
    return 0


def closer(best, absence):
    """The absence that got further toward the plan, so the reason given is the one that finally kept it out.
    Between two kept out for the same reason, the cheaper one came closer."""
    if best is None or REASON_ORDER.index(absence.reason) > REASON_ORDER.index(best.reason):
        return absence
    if absence.reason != best.reason:
        return best
    if absence.reason == "closed":
        best.plan_dates = best.plan_dates + absence.plan_dates
        return best
    if spent_cents(absence) < spent_cents(best):
        return absence
    return best


def dates_text(plan_dates):
    labels = []
    for plan_date in plan_dates:
        labels.append(date_label(plan_date))
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + " or " + labels[-1]


def limit_text(absence, limit_cents):
    if absence.money_cents == limit_cents:
        return "your " + money(limit_cents) + " budget"
    return "the " + money(absence.money_cents) + " your budget leaves for " + date_label(absence.plan_dates[0])


def cost_text(absence, party_size):
    text = absence.title + " costs " + money(absence.price_cents)
    if party_size > 1:
        text = text + " for " + party_text(party_size)
    return text


def absence_sentence(absence, party_size, limit_cents):
    """The reason in one sentence, with amounts and dates only, never clock times, so the reply checks can verify it."""
    title = absence.title
    if absence.reason == "closed" and absence.venue:
        return title + " is closed on " + dates_text(absence.plan_dates) + "."
    if absence.reason == "closed":
        return title + " isn't scheduled on " + dates_text(absence.plan_dates) + "."
    if absence.reason == "sold_out":
        return "The organizer lists " + title + " as sold out for " + dates_text(absence.plan_dates) + "."
    if absence.reason == "hours":
        return title + " doesn't fit your free hours on " + dates_text(absence.plan_dates) + "."
    if absence.reason == "area":
        return title + " is more than an hour from your starting point."
    if absence.reason == "age":
        return title + " has an age limit, so I need to know your age to plan it."
    if absence.reason == "nightlife":
        return title + " is nightlife, which you haven't asked for."
    if absence.reason == "category":
        return title + " is a " + kind_text(absence.category) + " stop, and you asked me to leave those out."
    if absence.reason == "unpriced":
        return "I couldn't confirm the price for " + title + ", so I left it out to keep your hard cap."
    if absence.reason == "price":
        return cost_text(absence, party_size) + ", more than " + limit_text(absence, limit_cents) + "."
    if absence.reason == "fares" and absence.price_cents is None:
        return title + " has no published price, and the " + money(absence.cost_cents) + " of fares there and back alone are more than " + limit_text(absence, limit_cents) + "."
    if absence.reason == "fares" and absence.price_cents == 0:
        return title + " is free, but the " + money(absence.cost_cents) + " of fares there and back are more than " + limit_text(absence, limit_cents) + "."
    if absence.reason == "fares":
        fares = money(absence.cost_cents - absence.price_cents)
        return cost_text(absence, party_size) + ", and with " + fares + " of fares there and back that comes to " + money(absence.cost_cents) + ", more than " + limit_text(absence, limit_cents) + "."
    return title + " did not fit with the rest of " + dates_text(absence.plan_dates) + "."


def closest_absence(places, listings, context, money_by_date, connection, constraints):
    """Across the dates and the listings of these places, the one that came closest to being planned."""
    keys = set()
    for place in places:
        keys.add(activity_key(place.title))
    best = None
    for plan_date, listed in listings.items():
        found = False
        for listing in listed:
            if activity_key(listing.title) in keys:
                found = True
                money = money_by_date[plan_date.isoformat()]
                best = closer(best, listing_absence(listing, plan_date, connection, constraints, context.day_context(plan_date), money))
        if not found:
            best = closer(best, Absence("closed", places[0].title, [plan_date], places[0].venue))
    return best


def describes(listing, interest):
    return names_every_word(interest, listing.words + " " + kind_text(listing.category))


def interest_reason(absences):
    """The reason no stop serves an interest, only when every listing for it was kept out: the one that came closest.
    When one of them could have fit on its own, it was simply not chosen, which is no reason to give the user."""
    best = None
    for absence in absences:
        if absence.reason == "rest_of_day":
            return None
        best = closer(best, absence)
    return best


def interest_absence(interest, listings, planned, context, money_by_date, connection, constraints):
    """Why the listings on the dates that match an interest are not in the plan, or None."""
    absences = []
    for plan_date, listed in listings.items():
        for listing in listed:
            if activity_key(listing.title) in planned or not describes(listing, interest):
                continue
            money = money_by_date[plan_date.isoformat()]
            absences.append(listing_absence(listing, plan_date, connection, constraints, context.day_context(plan_date), money))
    return interest_reason(absences)


@dataclass
class InterestFinding:
    stops: list
    reason: str | None


def stop_listings(plan, changed_dates, listings):
    by_id = {}
    for listed in listings.values():
        for listing in listed:
            by_id[listing.candidate_id] = listing
    found = []
    for day in plan.days:
        if day.date not in changed_dates:
            continue
        for slot in day.slots:
            listing = by_id.get(slot.selected)
            if listing is not None:
                found.append(listing)
    return found


def stops_described(stops, interest):
    """Stops whose listing description serves the interest, such as a rink for "ice skating"."""
    titles = []
    for listing in stops:
        if describes(listing, interest) and listing.title not in titles:
            titles.append(listing.title)
    return titles


def may_serve(stops, interest):
    """Whether any word of the interest is in a stop's description, so a reason why nothing serves it could be wrong."""
    for listing in stops:
        if names_any_word(interest, listing.words + " " + kind_text(listing.category)):
            return True
    return False


INTEREST_KINDS = {
    "nightlife": {"nightlife", "bar", "bars", "club", "clubs", "nightclub", "nightclubs", "dancing", "cocktails"},
    "music": {"music", "concert", "concerts", "jazz", "gig", "gigs", "band", "bands"},
    "comedy": {"comedy", "standup"},
    "theater": {"theater", "theatre", "broadway", "musical", "musicals"},
    "film": {"film", "films", "movie", "movies", "cinema"},
    "sports": {"sports"},
}


def kinds_named(interest):
    words = set(interest.lower().replace("-", "").split())
    kinds = []
    for category, names in INTEREST_KINDS.items():
        if words & names:
            kinds.append(category)
    return kinds


def unlisted_kind(interest, listings):
    """A kind of activity the interest names, such as nightlife for "bars", that no listing on the dates is, so the
    reply can say there are none instead of guessing why none was planned. An interest that names no kind, such as
    "fun for the kids", gets no such reason."""
    for category in kinds_named(interest):
        found = False
        for listed in listings.values():
            for listing in listed:
                if listing.category == category:
                    found = True
        if not found:
            return category
    return None


def interest_findings(services, state, plan, changed_dates, interests, context):
    """For interests no stop names by title or kind: the stops whose description serves them, or else why the
    closest listing for them is not in the plan."""
    constraints = state["constraints"]
    money_by_date = state.get("money_by_date") or {}
    listings = listings_by_date(services, constraints, changed_dates)
    stops = stop_listings(plan, changed_dates, listings)
    planned = selected_keys(plan)
    findings = {}
    for interest in interests:
        titles = stops_described(stops, interest)
        reason = None
        missing_kind = None
        if not titles:
            missing_kind = unlisted_kind(interest, listings)
        if missing_kind is not None:
            reason = "I don't have any " + kind_text(missing_kind) + " listings on " + dates_text(changed_dates)
        elif not titles and not may_serve(stops, interest):
            absence = interest_absence(interest, listings, planned, context, money_by_date, services.connection, constraints)
            if absence is not None:
                reason = absence_sentence(absence, constraints.party_size, plan.budget.limit_cents)
        findings[interest] = InterestFinding(titles, reason)
    return findings


def selected_keys(plan):
    keys = set()
    if plan is None:
        return keys
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == slot.selected:
                    keys.add(activity_key(option.title))
    return keys


def noted(places, notes):
    for place in places:
        for note in notes:
            if place.title in note:
                return True
    return False


def must_do_notes(services, state, plan, context, money_by_date, notes_so_far):
    """A note for each place the user insisted on, or asked to swap in with this change, that the plan does not hold,
    with the reason it is missing.
    Only a place the user named in this message, or one that was in the plan they saw, is mentioned, and never one
    another note already explains."""
    constraints = state["constraints"]
    named_places = state.get("named_places") or {}
    asked = state.get("must_do_asked") or []
    planned = selected_keys(plan)
    shown = selected_keys(state.get("previous_plan"))
    plan_dates = list(state["dates_to_plan"])
    listings = None
    notes = []
    for phrase in named_places:
        places = named_places[phrase]
        keys = set()
        for place in places:
            keys.add(activity_key(place.title))
        if keys & planned or noted(places, notes_so_far):
            continue
        if phrase not in asked and not keys & shown:
            continue
        if not places:
            notes.append("I couldn't find " + phrase + " in the listings I have, so it isn't in the plan.")
            continue
        if listings is None:
            listings = listings_by_date(services, constraints, plan_dates)
        absence = closest_absence(places, listings, context, money_by_date, services.connection, constraints)
        notes.append(absence_sentence(absence, constraints.party_size, plan.budget.limit_cents))
    return notes
