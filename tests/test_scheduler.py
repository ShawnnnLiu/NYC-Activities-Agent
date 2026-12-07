import datetime

from planner.models import (
    Budget,
    Candidate,
    Constraints,
    Plan,
    StartPlace,
    TimedPrice,
    TimeWindow,
)
from planner.orchestrator.itinerary import PlanContext, draft_day, refresh_plan
from planner.orchestrator.nodes.schedule_and_validate import ranked_pool
from planner.orchestrator.scheduler import DayContext, fit_between, schedule
from planner.tools.price_items import list_price, unknown_price

SATURDAY = datetime.date(2026, 12, 5)
WINDOW = TimeWindow(start_min=600, end_min=1260)


class FlatTravel:
    def __init__(self, minutes=20, fare_cents=300):
        self.minutes = minutes
        self.fare_cents = fare_cents

    def trip(self, origin_id, dest_id, depart_min):
        return {"mode": "transit", "minutes": self.minutes, "fare_cents": self.fare_cents, "period": "day", "estimated": True}

    def leg(self, from_id, to_id, from_neighborhood_id, to_neighborhood_id, depart_min):
        return {"from_id": from_id, "to_id": to_id, "depart_min": depart_min, **self.trip(from_neighborhood_id, to_neighborhood_id, depart_min)}


def candidate(candidate_id, kind, start_min, end_min, duration_min=None, price=None, category="music", title=None):
    if title is None:
        title = candidate_id
    if duration_min is None:
        duration_min = end_min - start_min
    if price is None:
        price = unknown_price("https://example.org", datetime.date(2026, 11, 24), None)
    return Candidate(
        candidate_id=candidate_id,
        kind=kind,
        title=title,
        category=category,
        neighborhood_id="mn-05",
        neighborhood="Midtown",
        available=TimeWindow(start_min=start_min, end_min=end_min),
        duration_min=duration_min,
        min_age=None,
        score=0.0,
        closest_interest=None,
        price=price,
        source="nyc_parks",
        source_url="https://example.org",
        as_of=datetime.date(2026, 11, 24),
    )


def day_context(minutes=20):
    return DayContext(window=WINDOW, start_neighborhood_id="mn-05", travel=FlatTravel(minutes))


def placed_ids(timeline):
    ids = []
    for placed in timeline:
        ids.append(placed.candidate.candidate_id)
    return ids


def test_fixed_events_keep_their_times_and_an_overlap_does_not_fit():
    early = candidate("evt:1", "fixed", 660, 750)
    overlapping = candidate("evt:2", "fixed", 700, 760)
    timeline, unplaced = schedule([early, overlapping], day_context())
    assert placed_ids(timeline) == ["evt:1"]
    assert (timeline[0].start_min, timeline[0].end_min) == (660, 750)
    assert unplaced == [overlapping]


def test_a_fixed_event_needs_travel_plus_the_arrival_buffer():
    too_soon = candidate("evt:1", "fixed", 625, 700)
    assert fit_between(too_soon, None, None, day_context(minutes=20)) is None
    just_in_time = candidate("evt:2", "fixed", 630, 700)
    assert fit_between(just_in_time, None, None, day_context(minutes=20)) is not None


def test_the_last_stop_leaves_time_for_the_return_leg():
    after_deadline = candidate("evt:1", "fixed", 1160, 1241)
    exact_deadline = candidate("evt:2", "fixed", 1160, 1240)
    assert fit_between(after_deadline, None, None, day_context(minutes=20)) is None
    assert fit_between(exact_deadline, None, None, day_context(minutes=20)) is not None


def test_open_items_fill_the_gaps_around_fixed_events():
    show = candidate("evt:1", "fixed", 840, 900)
    museum = candidate("ven:1", "open", 600, 1080, duration_min=120)
    market = candidate("evt:2", "open", 600, 1080, duration_min=60)
    timeline, unplaced = schedule([museum, show, market], day_context())
    assert unplaced == []
    assert placed_ids(timeline) == ["ven:1", "evt:1", "evt:2"]
    assert (timeline[0].start_min, timeline[0].end_min) == (620, 740)
    assert (timeline[2].start_min, timeline[2].end_min) == (920, 980)


def venue_with_free_evening(closes_min, free_from_min=1080):
    as_of = datetime.date(2026, 11, 24)
    full = list_price(3000, False, "https://example.org", as_of, None)
    free = list_price(0, False, "https://example.org", as_of, None)
    museum = candidate("ven:1", "open", 600, closes_min, duration_min=120, price=full)
    timed = [
        TimedPrice(start_min=0, end_min=free_from_min, price=full),
        TimedPrice(start_min=free_from_min, end_min=2880, price=free),
    ]
    return museum.model_copy(update={"prices_by_start": timed})


def test_an_open_visit_starts_at_a_free_window_later_in_its_gap_only_when_it_ends_before_closing():
    timeline, _unplaced = schedule([venue_with_free_evening(closes_min=1260)], day_context())
    assert (timeline[0].start_min, timeline[0].end_min) == (1080, 1200)
    assert timeline[0].candidate.price.final_cents == 0
    timeline, _unplaced = schedule([venue_with_free_evening(closes_min=1140)], day_context())
    assert (timeline[0].start_min, timeline[0].end_min) == (620, 740)
    assert timeline[0].candidate.price.final_cents == 3000


def test_an_open_visit_takes_the_gap_where_it_costs_least():
    show = candidate("evt:1", "fixed", 900, 960)
    timeline, _unplaced = schedule([show, venue_with_free_evening(closes_min=1260)], day_context())
    assert placed_ids(timeline) == ["evt:1", "ven:1"]
    assert timeline[1].start_min == 1080


def test_an_open_item_must_end_before_the_window_closes():
    late_opening = candidate("ven:1", "open", 1200, 1260, duration_min=90)
    timeline, unplaced = schedule([late_opening], day_context())
    assert timeline == []
    assert unplaced == [late_opening]


def plan_with(pick, alternatives, budget_cents):
    return plan_from([pick], [alternatives], budget_cents)


def plan_from(picks, alternatives_by_slot, budget_cents):
    constraints = Constraints(
        dates=[SATURDAY],
        windows={SATURDAY: WINDOW},
        start=StartPlace(text="Midtown", neighborhood_id="mn-05"),
        budget_cents=budget_cents,
    )
    all_candidates = list(picks)
    for alternatives in alternatives_by_slot:
        all_candidates.extend(alternatives)
    context = PlanContext(constraints=constraints, candidates={SATURDAY.isoformat(): all_candidates}, travel=FlatTravel())
    timeline, _unplaced = schedule(picks, context.day_context(SATURDAY))
    day = draft_day(SATURDAY, WINDOW, timeline, alternatives_by_slot, "valid", [])
    empty = Budget(limit_cents=budget_cents, admissions_cents=0, transport_cents=0, total_cents=0, remaining_cents=budget_cents, potential_savings_cents=0, unknown_price_items=0)
    plan = Plan(plan_id="p_test", version=1, status="valid", budget=empty, days=[day])
    return refresh_plan(plan, context, 1)


def test_the_budget_blocks_an_alternative_that_would_go_over_and_says_by_how_much():
    as_of = datetime.date(2026, 11, 24)
    free_show = candidate("evt:1", "fixed", 840, 900, price=list_price(0, False, "https://example.org", as_of, None))
    pricey_show = candidate("evt:2", "fixed", 840, 900, price=list_price(2500, False, "https://example.org", as_of, None))
    cheap_show = candidate("evt:3", "fixed", 840, 900, price=list_price(1000, False, "https://example.org", as_of, None))
    plan = plan_with(free_show, [pricey_show, cheap_show], budget_cents=2000)
    assert plan.budget.total_cents == 600
    options = plan.days[0].slots[0].options
    assert options[1].swap_safe is False
    assert options[1].blocked_by == "budget"
    assert options[1].over_budget_cents == 600 + 2500 - 2000
    assert options[2].swap_safe is True
    assert options[2].delta.price_cents == 1000


def test_an_alternative_outside_the_slot_box_is_blocked_by_the_schedule():
    show = candidate("evt:1", "fixed", 840, 900)
    after_window = candidate("evt:2", "fixed", 1250, 1300)
    plan = plan_with(show, [after_window], budget_cents=None)
    option = plan.days[0].slots[0].options[1]
    assert option.blocked_by == "schedule"
    assert option.start_min is None


def test_an_unknown_price_is_never_counted_as_free_or_as_spendable_money():
    show = candidate("evt:1", "fixed", 840, 900)
    plan = plan_with(show, [], budget_cents=5000)
    assert plan.budget.admissions_cents == 0
    assert plan.budget.unknown_price_items == 1
    # The handoff's reproduction showed $44 "remaining" here. With an unknown admission there is no verified balance.
    assert plan.budget.remaining_cents is None
    assert plan.budget.status == "unverified"
    assert plan.status == "valid"


def test_an_alternative_that_repeats_a_picked_show_is_blocked_as_a_duplicate():
    early_show = candidate("evt:1", "fixed", 660, 720, title="Holiday Show")
    talk = candidate("evt:2", "fixed", 900, 960, title="Talk")
    later_show = candidate("evt:3", "fixed", 900, 960, title="Holiday show")
    plan = plan_from([early_show, talk], [[], [later_show]], budget_cents=None)
    option = plan.days[0].slots[1].options[1]
    assert option.candidate_id == "evt:3"
    assert option.swap_safe is False
    assert option.blocked_by == "duplicate"


def test_code_top_ups_skip_fitness_classes_unless_the_pick_is_one():
    gallery = candidate("evt:1", "open", 600, 1020, duration_min=60, category="art")
    yoga = candidate("evt:2", "fixed", 660, 720, category="fitness")
    talk = candidate("evt:3", "fixed", 780, 840, category="tour_talk")
    spin = candidate("evt:4", "fixed", 900, 960, category="fitness")
    candidates = [gallery, yoga, talk, spin]
    assert pool_ids(ranked_pool("evt:1", "art", {}, candidates)) == ["evt:3"]
    assert pool_ids(ranked_pool("evt:1", "art", {"evt:1": ["evt:2"]}, candidates)) == ["evt:2", "evt:3"]
    assert pool_ids(ranked_pool("evt:2", "fitness", {}, candidates)) == ["evt:1", "evt:3", "evt:4"]


def test_a_pick_that_is_no_longer_listed_is_topped_up_by_its_own_category():
    gallery = candidate("evt:1", "open", 600, 1020, duration_min=60, category="art")
    yoga = candidate("evt:2", "fixed", 660, 720, category="fitness")
    candidates = [gallery, yoga]
    assert pool_ids(ranked_pool("evt:9", "fitness", {}, candidates)) == ["evt:1", "evt:2"]
    assert pool_ids(ranked_pool("evt:9", "art", {}, candidates)) == ["evt:1"]


def pool_ids(pool):
    ids = []
    for item in pool:
        ids.append(item.candidate_id)
    return ids
