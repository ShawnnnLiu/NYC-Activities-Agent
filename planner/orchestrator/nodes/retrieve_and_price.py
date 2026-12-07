import logging
import sqlite3
import time

from langgraph.runtime import Runtime

from planner.budget import party_text
from planner.config import SEARCH_LIMIT
from planner.live.lookup import MIN_CANDIDATES, LiveLookup
from planner.models import SearchEventsRequest
from planner.orchestrator.formatting import activity_key, date_label
from planner.orchestrator.itinerary import PlanContext, draft_day, refresh_plan
from planner.orchestrator.matching import named_keys, resolve_named_places, store_places
from planner.orchestrator.plan_updates import chosen_on_other_dates, day_on, with_day
from planner.orchestrator.selection import (
    day_budget,
    lowest_committed_cents,
    prompt_candidates,
    relax_suggestions,
)
from planner.tools.price_items import price_items, prices_by_start
from planner.tools.search_events import search_events

logger = logging.getLogger(__name__)
RECHECK_SEARCH_LIMIT = 200



def titles_picked_elsewhere(chosen):
    keys = set()
    for _candidate_id, title in chosen:
        keys.add(activity_key(title))
    return keys


def not_repeated(candidates, repeated_keys):
    kept = []
    for candidate in candidates:
        if activity_key(candidate.title) not in repeated_keys:
            kept.append(candidate)
    return kept


def picks_on_other_dates(chosen):
    picks = []
    for candidate_id, _title in chosen:
        picks.append(candidate_id)
    return picks


def named_titles(named_places):
    titles = []
    for places in named_places.values():
        for place in places:
            if place.title not in titles:
                titles.append(place.title)
    return titles


def search(services, request):
    started = time.perf_counter()
    try:
        result = search_events(services.connection, request, embed_queries=services.embed_queries, embed_documents=services.embed_documents)
    except (ValueError, sqlite3.Error) as error:
        services.log.add("retrieve_and_price", "tool", "failed", "Search failed for " + date_label(request.date), {"error": type(error).__name__}, tool="search_events", started=started)
        return None
    detail = {"date": request.date.isoformat(), "returned": len(result.candidates), "ranking": result.ranking}
    services.log.add("retrieve_and_price", "tool", "ok", "Searched events for " + date_label(request.date), detail, tool="search_events", started=started)
    return result


def priced(services, candidates, plan_date, constraints):
    started = time.perf_counter()
    candidate_ids = []
    for candidate in candidates:
        candidate_ids.append(candidate.candidate_id)
    prices = price_items(services.connection, candidate_ids, plan_date, constraints.eligibility, constraints.party_size)
    timed = prices_by_start(services.connection, candidate_ids, plan_date, constraints.eligibility, constraints.party_size)
    priced_candidates = []
    counts = {"verified": 0, "estimated": 0, "range": 0, "unknown": 0}
    for candidate in candidates:
        price = prices[candidate.candidate_id]
        counts[price.status] = counts[price.status] + 1
        update = {"price": price, "prices_by_start": timed.get(candidate.candidate_id, [])}
        priced_candidates.append(candidate.model_copy(update=update))
    detail = {"priced": len(candidates), "party_size": constraints.party_size, **counts}
    services.log.add("retrieve_and_price", "tool", "ok", "Priced " + str(len(candidates)) + " candidates for " + party_text(constraints.party_size), detail, tool="price_items", started=started)
    return priced_candidates


def empty_day_plan(state, services, plan_date, candidates, filter_counts):
    constraints = state["constraints"]
    relax = relax_suggestions(filter_counts)
    day = draft_day(plan_date, constraints.windows[plan_date], [], [], "empty", relax)
    context = PlanContext(constraints=constraints, candidates=candidates, travel=services.travel)
    services.log.add("retrieve_and_price", "code", "ok", "Nothing fit on " + date_label(plan_date), {"relax": len(relax)})
    return refresh_plan(with_day(state["plan"], day), context, state["plan"].version)


def candidate_ids(candidates):
    ids = []
    for candidate in candidates:
        ids.append(candidate.candidate_id)
    return ids


def venue_ids(ids):
    venues = []
    for candidate_id in ids:
        kind, number = candidate_id.split(":", 1)
        if kind == "ven":
            venues.append(int(number.split("@")[0]))
    return venues


def day_option_ids(day):
    """Every option on the day, with all the picks first so their prices are checked before the alternatives."""
    ids = []
    for slot in day.slots:
        ids.append(slot.selected)
    for slot in day.slots:
        for option in slot.options:
            if option.candidate_id not in ids:
                ids.append(option.candidate_id)
    return ids


def with_day_options(candidates, priced_candidates, day):
    """The prompt candidates plus every option of the day that is still available, so none of them is lost to ranking."""
    included = set(candidate_ids(candidates))
    wanted = set(day_option_ids(day))
    combined = list(candidates)
    for candidate in priced_candidates:
        if candidate.candidate_id in wanted and candidate.candidate_id not in included:
            combined.append(candidate)
    return combined


def unchanged_day(state, services, plan_date, previous_day):
    context = PlanContext(constraints=state["constraints"], candidates=state["candidates"], travel=services.travel)
    plan = refresh_plan(with_day(state["plan"], previous_day), context, state["plan"].version)
    services.log.add("retrieve_and_price", "code", "fallback", "Kept " + date_label(plan_date) + " as it was because the search failed")
    notes = list(state.get("notes", []))
    notes.append("I could not recheck " + date_label(plan_date) + ", so it is unchanged.")
    return {"plan": plan, "notes": notes, "filter_counts": {}, "retrieved_count": 0, "date_index": state["date_index"] + 1}


LISTINGS_FAILED = "Live listings failed, using the stored ones"
PRICES_FAILED = "Live price checks failed, using the stored prices"


def live_lookup_failed(services, label, error):
    services.log.add("retrieve_and_price", "tool", "failed", label, {"error": type(error).__name__}, tool="live_search")


def live_listings(services, plan_date, refresh=False, too_few=False):
    """The sources that answered, or None when the live lookup itself failed."""
    try:
        return services.live.prepare_listings(plan_date, refresh=refresh, too_few=too_few)
    except Exception as error:
        logger.exception(LISTINGS_FAILED)
        live_lookup_failed(services, LISTINGS_FAILED, error)
        return None


def live_prices(services, ids, refresh):
    try:
        services.live.verify_prices(venue_ids(ids), refresh=refresh)
    except Exception as error:
        logger.exception(PRICES_FAILED)
        live_lookup_failed(services, PRICES_FAILED, error)


def search_with_live_lookup(services, request, refresh, price_check_ids=None):
    """Search the store, fetching live listings first when they are stale or missing, and again when too few match.

    Venue prices are checked for price_check_ids, or for the venues among the results when it is None.
    The live lookup only adds evidence: when any part of it fails, the plan uses the stored data.
    """
    if services.live is None:
        return search(services, request)
    first_answer = live_listings(services, request.date, refresh=refresh)
    result = search(services, request)
    needs_more = first_answer is not None and result is not None and len(result.candidates) < MIN_CANDIDATES
    if needs_more and live_listings(services, request.date, too_few=True):
        result = search(services, request)
    if result is not None:
        if price_check_ids is None:
            price_check_ids = candidate_ids(result.candidates)
        live_prices(services, price_check_ids, refresh)
    return result


def retrieve_and_price(state, runtime: Runtime):
    services = runtime.context
    constraints = state["constraints"]
    plan_date = state["dates_to_plan"][state["date_index"]]
    refresh = plan_date in state.get("refresh_dates", [])
    named = state.get("named_places") or {}
    if isinstance(services.live, LiveLookup):
        services.live.prepare_neighborhood(plan_date, constraints.start.neighborhood_id, refresh=refresh)
        if named:
            named = resolve_named_places(named, store_places(services.connection))
    previous_day = None
    if plan_date in state.get("recheck_dates", []):
        previous_day = day_on(state["previous_plan"], plan_date)
    limit = SEARCH_LIMIT
    price_check_ids = None
    if previous_day is not None:
        limit = RECHECK_SEARCH_LIMIT
        price_check_ids = day_option_ids(previous_day)
    cap, target = day_budget(constraints, state["plan"], state["dates_to_plan"], state["date_index"])
    chosen_elsewhere = chosen_on_other_dates(state, plan_date)
    request = SearchEventsRequest(
        date=plan_date,
        window=constraints.windows[plan_date],
        start_neighborhood_id=constraints.start.neighborhood_id,
        max_price_cents=cap,
        interests=constraints.interests,
        age_band=constraints.age_band,
        include_nightlife=constraints.include_nightlife,
        exclude_ids=picks_on_other_dates(chosen_elsewhere),
        exclude_categories=constraints.avoid_categories,
        named_titles=named_titles(named),
        limit=limit,
    )
    result = search_with_live_lookup(services, request, refresh, price_check_ids)
    if result is None and previous_day is not None:
        return unchanged_day(state, services, plan_date, previous_day)
    candidates = []
    filter_counts = {}
    if result is not None:
        fresh = not_repeated(result.candidates, titles_picked_elsewhere(chosen_elsewhere))
        usable = priced(services, fresh, plan_date, constraints)
        if constraints.strict_budget or constraints.budget_cents == 0:
            usable = [candidate for candidate in usable if lowest_committed_cents(candidate) is not None]
        candidates = prompt_candidates(usable, cap, named_keys(named))
        if previous_day is not None:
            candidates = with_day_options(candidates, usable, previous_day)
        filter_counts = result.filter_counts
    all_candidates = dict(state["candidates"])
    all_candidates[plan_date.isoformat()] = candidates
    update = {
        "candidates": all_candidates,
        "filter_counts": filter_counts,
        "filter_counts_by_date": {**(state.get("filter_counts_by_date") or {}), plan_date.isoformat(): filter_counts},
        "day_cap": cap,
        "day_target": target,
        "retrieved_count": len(candidates),
        "named_places": named,
    }
    if not candidates:
        update["plan"] = empty_day_plan(state, services, plan_date, all_candidates, filter_counts)
        update["date_index"] = state["date_index"] + 1
    return update


def after_retrieve(state):
    if state["retrieved_count"] > 0:
        return "select_into_slots"
    return next_step(state)


def next_step(state):
    if state["date_index"] < len(state["dates_to_plan"]):
        return "retrieve_and_price"
    return "allocate_budget"
