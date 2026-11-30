import datetime

import pytest

from planner.memory.session import create_session, load_session
from planner.orchestrator import optimizer
from planner.orchestrator.optimizer import allocate, day_options
from planner.orchestrator.scheduler import DayContext, schedule
from planner.orchestrator.swap import SwapRejected, apply_swap
from planner.orchestrator.turn import run_turn
from planner.tools.get_travel import Travel
from planner.tools.price_items import list_price
from tests.planner_store import PLAN_GUARD, SATURDAY, TODAY, FakeModel, no_embedding, patch, seeded_store, selection
from tests.test_scheduler import WINDOW, FlatTravel, candidate

AS_OF = datetime.date(2026, 11, 24)


def priced(candidate_id, cents, start_min, length=60, kind="fixed", category="music", title=None, neighborhood_id="mn-05"):
    item = candidate(candidate_id, kind, start_min, start_min + length, price=list_price(cents, False, "https://example.org", AS_OF, None), category=category, title=title)
    return item.model_copy(update={"neighborhood_id": neighborhood_id})


def context(fare_cents=300, minutes=20):
    return DayContext(window=WINDOW, start_neighborhood_id="mn-05", travel=FlatTravel(minutes, fare_cents))


def best(options):
    return max(options, key=lambda option: option.value)


def ids(option):
    return [placed.candidate.candidate_id for placed in option.timeline]


def test_a_cheaper_suitable_replacement_is_tried_before_a_stop_is_dropped():
    pricey = priced("evt:a", 4000, 660, category="art")
    cheaper = priced("evt:c", 1000, 660, category="art")
    free = priced("evt:b", 0, 840, category="music")
    # Picks A and B cost $40 + $9 of fares; the cap is $30. Dropping A would leave one stop.
    options = day_options([pricey, free, cheaper], ["evt:a", "evt:b"], {"evt:a": ["evt:c"]}, 2, 3000, context())
    chosen = best(options)
    assert ids(chosen) == ["evt:c", "evt:b"]
    assert chosen.cost_cents == 1000 + 900


def test_when_the_picks_fit_they_are_kept_as_the_model_chose():
    first = priced("evt:1", 1500, 660)
    second = priced("evt:2", 0, 840, category="art")
    other = priced("evt:3", 0, 1000, category="film")
    chosen = best(day_options([first, second, other], ["evt:1", "evt:2"], {}, 2, 10000, context()))
    assert ids(chosen) == ["evt:1", "evt:2"]


def test_spending_more_is_never_preferred_for_its_own_sake():
    expensive = priced("evt:1", 3000, 660, title="Show")
    same_but_free = priced("evt:2", 0, 660, title="Free show")
    chosen = best(day_options([expensive, same_but_free], [], {}, 1, 10000, context()))
    assert ids(chosen) == ["evt:2"]


def test_the_search_adds_a_fitness_class_only_when_the_model_chose_one_of_that_kind():
    gallery = priced("evt:1", 0, 660, category="art")
    yoga = priced("evt:2", 0, 840, category="fitness")
    talk = priced("evt:3", 0, 1000, category="tour_talk")
    spin = priced("evt:4", 0, 1100, category="fitness")
    candidates = [gallery, yoga, talk, spin]
    for option in day_options(candidates, ["evt:1"], {}, 3, None, context()):
        assert "evt:2" not in ids(option)
        assert "evt:4" not in ids(option)
    offered = day_options(candidates, ["evt:1"], {"evt:1": ["evt:2"]}, 3, None, context())
    assert any("evt:2" in ids(option) for option in offered)
    assert all("evt:4" not in ids(option) for option in offered)
    picked = day_options(candidates, ["evt:1", "evt:4"], {}, 3, None, context())
    assert any("evt:2" in ids(option) for option in picked)


def test_a_published_price_wins_a_tie_with_an_unknown_one():
    unknown = candidate("evt:1", "fixed", 660, 720, category="music", title="Unknown show")
    free = priced("evt:2", 0, 660, category="music", title="Free show")
    chosen = best(day_options([unknown, free], [], {}, 1, 6000, context()))
    assert ids(chosen) == ["evt:2"]


def test_with_a_limit_an_unknown_price_can_still_be_planned():
    unknown = candidate("evt:1", "fixed", 660, 720, category="market_food", title="Market")
    options = day_options([unknown], ["evt:1"], {}, 1, 6000, context())
    assert ids(best(options)) == ["evt:1"]


def test_a_favoured_kind_wins_over_an_equal_one():
    music = priced("evt:1", 0, 660, category="music", title="Concert")
    market = priced("evt:2", 0, 660, category="market_food", title="Market")
    assert ids(best(day_options([music, market], [], {}, 1, None, context()))) == ["evt:1"]
    favoured = day_options([music, market], [], {}, 1, None, context(), preferred_categories=["market_food"])
    assert ids(best(favoured)) == ["evt:2"]


def test_a_kept_day_wins_over_a_searched_plan_the_weights_prefer():
    pick = priced("evt:1", 0, 660, category="art")
    swapped_in = priced("evt:2", 0, 660, category="music")
    kept, _unplaced = schedule([swapped_in], context())
    options = day_options([pick, swapped_in], ["evt:1"], {}, 1, None, context(), kept_timeline=kept)
    assert ids(options[0]) == ["evt:2"]
    assert ids(best(options)) == ["evt:2"]


def test_a_kept_day_over_the_cap_gives_way_to_a_plan_that_fits():
    pricey = priced("evt:1", 5000, 660, category="art")
    free = priced("evt:2", 0, 660, category="music")
    kept, _unplaced = schedule([pricey], context())
    options = day_options([pricey, free], ["evt:1"], {}, 1, 2000, context(), kept_timeline=kept)
    assert all("evt:1" not in ids(option) for option in options)
    assert ids(best(options)) == ["evt:2"]


def test_fares_count_toward_the_cap_so_a_cheaper_admission_can_still_be_too_far():
    near_paid = priced("evt:1", 600, 660)
    options = day_options([near_paid], ["evt:1"], {}, 1, 1199, context(fare_cents=300))
    assert all(option.cost_cents <= 1199 for option in options)
    assert best(options).timeline == []


def test_a_zero_budget_plans_free_stops_reached_on_foot():
    neighborhoods = {
        "mn-02": {"lat": 40.7303, "lon": -74.0021},
        "mn-03": {"lat": 40.7243, "lon": -73.9845},
        "mn-05": {"lat": 40.7523, "lon": -73.9841},
    }
    walkable = Travel(EmptyTable(), neighborhoods, max_walk_min=40)
    day = DayContext(window=WINDOW, start_neighborhood_id="mn-02", travel=walkable)
    free_nearby = priced("evt:1", 0, 660, neighborhood_id="mn-03")
    paid_nearby = priced("evt:2", 500, 840, neighborhood_id="mn-03", category="art")
    chosen = best(day_options([free_nearby, paid_nearby], ["evt:1", "evt:2"], {}, 2, 0, day))
    assert ids(chosen) == ["evt:1"]
    assert chosen.cost_cents == 0
    short_walks = DayContext(window=WINDOW, start_neighborhood_id="mn-02", travel=walkable.with_walk_limit(5))
    assert best(day_options([free_nearby], ["evt:1"], {}, 1, 0, short_walks)).timeline == []


class EmptyTable:
    def execute(self, query, values=()):
        return []


def test_two_dates_share_sixty_dollars_instead_of_spending_it_all_on_the_first():
    no_fares = context(fare_cents=0)
    saturday = [priced("evt:s1", 5000, 660, category="art", title="Big Show"), priced("evt:s2", 0, 840, title="Free Walk")]
    sunday = [priced("evt:u1", 2500, 660, category="art", title="Gallery"), priced("evt:u2", 2500, 840, title="Concert")]
    options = {
        "2026-12-05": day_options(saturday, ["evt:s1", "evt:s2"], {}, 2, 6000, no_fares),
        "2026-12-06": day_options(sunday, ["evt:u1", "evt:u2"], {}, 2, 6000, no_fares),
    }
    # Planned one date at a time, Saturday would take the $50 show and leave $10 for Sunday.
    chosen = allocate(options, 6000)
    spent = {date: option.cost_cents for date, option in chosen.items()}
    assert spent == {"2026-12-05": 0, "2026-12-06": 5000}
    assert sum(spent.values()) <= 6000
    assert len(chosen["2026-12-05"].timeline) + len(chosen["2026-12-06"].timeline) == 3


def test_the_same_activity_is_never_planned_on_two_dates():
    # Found in a live run: a free museum open both days was chosen for Saturday and for Sunday.
    no_fares = context(fare_cents=0)
    saturday = [priced("ven:1", 0, 660, kind="open", length=300, title="Free Museum"), priced("evt:s", 0, 900, category="art", title="Saturday Talk")]
    sunday = [priced("ven:1", 0, 660, kind="open", length=300, title="Free Museum"), priced("evt:u", 0, 900, category="art", title="Sunday Talk")]
    options = {
        "2026-12-05": day_options(saturday, ["ven:1", "evt:s"], {}, 2, None, no_fares),
        "2026-12-06": day_options(sunday, ["ven:1", "evt:u"], {}, 2, None, no_fares),
    }
    chosen = allocate(options, 6000)
    museum_days = [date for date, option in chosen.items() if "ven:1" in option.candidate_ids]
    assert len(museum_days) == 1
    assert all(option.timeline for option in chosen.values())


def test_allocation_respects_the_cap_to_the_cent():
    no_fares = context(fare_cents=0)
    one = {"2026-12-05": day_options([priced("evt:1", 3000, 660)], ["evt:1"], {}, 1, None, no_fares),
           "2026-12-06": day_options([priced("evt:2", 3001, 660)], ["evt:2"], {}, 1, None, no_fares)}
    chosen = allocate(one, 6000)
    assert sum(option.cost_cents for option in chosen.values()) <= 6000
    exact = {"2026-12-05": day_options([priced("evt:1", 3000, 660)], ["evt:1"], {}, 1, None, no_fares),
             "2026-12-06": day_options([priced("evt:2", 3000, 660)], ["evt:2"], {}, 1, None, no_fares)}
    assert sum(option.cost_cents for option in allocate(exact, 6000).values()) == 6000


def test_the_search_is_bounded(monkeypatch):
    monkeypatch.setattr(optimizer, "MAX_NODES", 50)
    many = [priced("evt:" + str(index), 0, 600 + 20 * index, length=15, category=["music", "art", "film", "theater", "comedy", "outdoors", "tour_talk"][index % 7]) for index in range(14)]
    search = optimizer.DaySearch(many, {item.candidate_id: 1.0 for item in many}, 6, None, context(fare_cents=0, minutes=0))
    search.run()
    assert search.nodes <= 50


# Whole turns -----------------------------------------------------------------------

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, store_ids = seeded_store(tmp_path / "store.db")
    yield connection, store_ids
    connection.close()


def model_for(store_ids, **overrides):
    replies = {"GuardResult": PLAN_GUARD, "ConstraintsPatch": patch(), "SelectionResult": selection(store_ids), "ReplyText": {"reply": "Here is your Saturday."}}
    replies.update(overrides)
    return FakeModel(replies)


def swap_safe_options(plan):
    found = []
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.swap_safe and option.candidate_id != slot.selected:
                    found.append((day.date, slot.slot_id, option))
    return found


def test_reducing_the_budget_replans_the_trip_and_rechecks_every_alternative(store):
    connection, store_ids = store
    session_id = create_session(connection)
    first = run_turn(connection, session_id, "plan it, $100", model_for(store_ids), no_embedding)
    assert first["plan"].budget.limit_cents == 10000
    lower = model_for(store_ids, ConstraintsPatch=patch(dates=None, window=None, start_location=None, budget_usd=12))
    second = run_turn(connection, session_id, "actually only $12", lower, no_embedding)
    plan = second["plan"]
    assert plan.budget.limit_cents == 1200
    assert plan.budget.total_cents <= 1200
    if plan.budget.unknown_price_items:
        assert plan.budget.status == "unverified"
    else:
        assert plan.budget.status == "verified"
    for plan_date, slot_id, option in swap_safe_options(plan):
        swapped = apply_swap(connection, session_id, plan_date, slot_id, option.candidate_id, load_session(connection, session_id)["plan"].version)
        assert swapped.budget.total_cents <= 1200
        break


def test_an_unaffordable_swap_is_blocked_and_the_limit_is_never_relaxed(store):
    connection, store_ids = store
    session_id = create_session(connection)
    plan = run_turn(connection, session_id, "plan it, $100", model_for(store_ids), no_embedding)["plan"]
    first_slot = plan.days[0].slots[0]
    late_jazz = [option for option in first_slot.options if option.candidate_id == store_ids["late_jazz"]][0]
    assert late_jazz.swap_safe
    # The budget drops to $12 while the browser still shows the old plan. The $10 set plus $9 of fares no longer fits.
    session = load_session(connection, session_id)
    lower = session["constraints"].model_copy(update={"budget_cents": 1200})
    with connection:
        connection.execute("UPDATE sessions SET constraints_json = ? WHERE id = ?", (lower.model_dump_json(), session_id))
    with pytest.raises(SwapRejected) as rejected:
        apply_swap(connection, session_id, plan.days[0].date, first_slot.slot_id, late_jazz.candidate_id, plan.version)
    assert rejected.value.status_code == 422
    saved = load_session(connection, session_id)["plan"]
    assert saved.version == plan.version
    assert saved.days[0].slots[0].selected == first_slot.selected


def test_with_a_limit_an_unpriced_option_can_be_swapped_in_and_marks_the_budget_unverified(store):
    connection, store_ids = store
    session_id = create_session(connection)
    plan = run_turn(connection, session_id, "plan it, $100", model_for(store_ids), no_embedding)["plan"]
    target = None
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == store_ids["poetry"] and option.swap_safe:
                    target = (day.date, slot.slot_id, option)
    assert target is not None
    swapped = apply_swap(connection, session_id, target[0], target[1], target[2].candidate_id, plan.version)
    assert swapped.budget.status == "unverified"
    assert swapped.budget.unknown_price_items == 1
    assert swapped.budget.total_cents <= 10000


def test_a_must_do_activity_is_kept_when_it_fits(store):
    connection, store_ids = store
    session_id = create_session(connection)
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["park tour"]))
    plan = run_turn(connection, session_id, "plan it, and I must do the park tour", model, no_embedding)["plan"]
    titles = [option.title for day in plan.days for slot in day.slots for option in slot.options if option.candidate_id == slot.selected]
    assert "Park Tour" in titles
    assert SATURDAY == plan.days[0].date.isoformat()
