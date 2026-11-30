import logging
import sqlite3
import time

from langgraph.runtime import Runtime

from planner.config import SEARCH_LIMIT
from planner.live.lookup import MIN_CANDIDATES
from planner.models import SearchEventsRequest
from planner.orchestrator.formatting import activity_key, date_label
from planner.orchestrator.itinerary import PlanContext, draft_day, refresh_plan
from planner.orchestrator.plan_updates import selected_titles, with_day
from planner.orchestrator.selection import (
    day_budget,
    prompt_candidates,
    relax_suggestions,
)
from planner.tools.price_items import price_items
from planner.tools.search_events import search_events

logger = logging.getLogger(__name__)


def titles_picked_elsewhere(plan, plan_date):
    keys = set()
    for day in plan.days:
        if day.date == plan_date:
            continue
        for title in selected_titles(day):
            keys.add(activity_key(title))
    return keys


def not_repeated(candidates, repeated_keys):
    kept = []
    for candidate in candidates:
        if activity_key(candidate.title) not in repeated_keys:
            kept.append(candidate)
    return kept


def picks_on_other_dates(plan, plan_date):
    picks = []
    for day in plan.days:
        if day.date == plan_date:
            continue
        for slot in day.slots:
            picks.append(slot.selected)
    return picks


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


def priced(services, candidates):
    started = time.perf_counter()
    candidate_ids = []
    for candidate in candidates:
        candidate_ids.append(candidate.candidate_id)
    prices = price_items(services.connection, candidate_ids)
    priced_candidates = []
    unknown = 0
    for candidate in candidates:
        price = prices[candidate.candidate_id]
        if price.final_cents is None:
            unknown = unknown + 1
        priced_candidates.append(candidate.model_copy(update={"price": price}))
    detail = {"priced": len(candidates), "unknown_price": unknown}
    services.log.add("retrieve_and_price", "tool", "ok", "Priced " + str(len(candidates)) + " candidates", detail, tool="price_items", started=started)
    return priced_candidates


def empty_day_plan(state, services, plan_date, candidates, filter_counts):
    constraints = state["constraints"]
    relax = relax_suggestions(filter_counts)
    day = draft_day(plan_date, constraints.windows[plan_date], [], [], "empty", relax)
    context = PlanContext(constraints=constraints, candidates=candidates, travel=services.travel)
    services.log.add("retrieve_and_price", "code", "ok", "Nothing fit on " + date_label(plan_date), {"relax": len(relax)})
    return refresh_plan(with_day(state["plan"], day), context, state["plan"].version)


def venue_ids(candidates):
    ids = []
    for candidate in candidates:
        kind, number = candidate.candidate_id.split(":", 1)
        if kind == "ven":
            ids.append(int(number.split("@")[0]))
    return ids


def live_lookup_failed(services, label, error):
    logger.exception(label)
    services.log.add("retrieve_and_price", "tool", "failed", label, {"error": type(error).__name__}, tool="live_search")


def live_listings(services, plan_date, refresh=False, too_few=False):
    """The sources that answered, or None when the live lookup itself failed."""
    try:
        return services.live.prepare_listings(plan_date, refresh=refresh, too_few=too_few)
    except Exception as error:
        live_lookup_failed(services, "Live listings failed, using the stored ones", error)
        return None


def live_prices(services, candidates, refresh):
    try:
        services.live.verify_prices(venue_ids(candidates), refresh=refresh)
    except Exception as error:
        live_lookup_failed(services, "Live price checks failed, using the stored prices", error)


def search_with_live_lookup(services, request, refresh):
    """Search the store, fetching live listings first when they are stale or missing, and again when too few match.

    The live lookup only adds evidence: when any part of it fails, the plan uses the stored data.
    """
    if services.live is None:
        return search(services, request)
    first_answer = live_listings(services, request.date, refresh=refresh)
    result = search(services, request)
    if first_answer is not None and result is not None and len(result.candidates) < MIN_CANDIDATES:
        if live_listings(services, request.date, too_few=True):
            result = search(services, request)
    if result is not None:
        live_prices(services, result.candidates, refresh)
    return result


def retrieve_and_price(state, runtime: Runtime):
    services = runtime.context
    constraints = state["constraints"]
    plan_date = state["dates_to_plan"][state["date_index"]]
    cap, target = day_budget(constraints, state["plan"], state["dates_to_plan"], state["date_index"])
    request = SearchEventsRequest(
        date=plan_date,
        window=constraints.windows[plan_date],
        start_neighborhood_id=constraints.start.neighborhood_id,
        max_price_cents=cap,
        interests=constraints.interests,
        age_band=constraints.age_band,
        include_nightlife=constraints.include_nightlife,
        exclude_ids=picks_on_other_dates(state["plan"], plan_date),
        limit=SEARCH_LIMIT,
    )
    result = search_with_live_lookup(services, request, state.get("refresh", False))
    candidates = []
    filter_counts = {}
    if result is not None:
        fresh = not_repeated(result.candidates, titles_picked_elsewhere(state["plan"], plan_date))
        candidates = prompt_candidates(priced(services, fresh), cap)
        filter_counts = result.filter_counts
    all_candidates = dict(state["candidates"])
    all_candidates[plan_date.isoformat()] = candidates
    update = {
        "candidates": all_candidates,
        "filter_counts": filter_counts,
        "day_cap": cap,
        "day_target": target,
        "retrieved_count": len(candidates),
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
    return "explain"
