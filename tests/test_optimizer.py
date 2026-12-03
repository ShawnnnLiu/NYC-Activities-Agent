import datetime
from types import SimpleNamespace

import pytest

from planner.memory.session import create_session, load_session
from planner.orchestrator import optimizer
from planner.orchestrator.matching import (
    ListedPlace,
    must_do_ids,
    resolve_named_places,
)
from planner.orchestrator.nodes.schedule_and_validate import (
    DayChoice,
    stops_the_user_knows,
    substitution_notes,
)
from planner.orchestrator.optimizer import allocate, day_options
from planner.orchestrator.scheduler import DayContext, schedule
from planner.orchestrator.swap import SwapRejected, apply_swap
from planner.orchestrator.turn import run_turn
from planner.tools.get_travel import Travel
from planner.tools.price_items import list_price
from tests.planner_store import (
    PLAN_GUARD,
    SATURDAY,
    SUNDAY,
    TODAY,
    FakeModel,
    add_event,
    no_embedding,
    patch,
    seeded_store,
    selection,
)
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
    walkable = Travel(EmptyTable(), neighborhoods, max_walk_min=40, walk_to_save_fares=True)
    day = DayContext(window=WINDOW, start_neighborhood_id="mn-02", travel=walkable)
    free_nearby = priced("evt:1", 0, 660, neighborhood_id="mn-03")
    paid_nearby = priced("evt:2", 500, 840, neighborhood_id="mn-03", category="art")
    chosen = best(day_options([free_nearby, paid_nearby], ["evt:1", "evt:2"], {}, 2, 0, day))
    assert ids(chosen) == ["evt:1"]
    assert chosen.cost_cents == 0
    short_walks = DayContext(window=WINDOW, start_neighborhood_id="mn-02", travel=walkable.with_walk_limit(5, walk_to_save_fares=True))
    assert best(day_options([free_nearby], ["evt:1"], {}, 1, 0, short_walks)).timeline == []


class EmptyTable:
    def execute(self, query, values=()):
        return []


def test_topping_up_a_day_on_a_tight_budget_looks_first_at_stops_it_can_still_afford():
    neighborhoods = {
        "mn-05": {"lat": 40.7523, "lon": -73.9841},
        "mn-12": {"lat": 40.8677, "lon": -73.9212},
    }
    day = DayContext(window=WINDOW, start_neighborhood_id="mn-05", travel=Travel(EmptyTable(), neighborhoods))
    pick = priced("evt:pick", 0, 660, category="art", title="Morning Sketching")
    far_away = []
    for number in range(15):
        far_away.append(priced("evt:far" + str(number).rjust(2, "0"), 0, 780 + number * 10, title="Uptown Talk " + str(number), category="tour_talk", neighborhood_id="mn-12"))
    nearby = priced("ven:near", 0, 600, length=600, kind="open", title="Nearby Garden", category="outdoors").model_copy(update={"duration_min": 60})
    candidates = [pick] + far_away + [nearby]
    options = day_options(candidates, ["evt:pick"], {}, 1, 0, day)
    topped_up = optimizer.topped_up_options(options, candidates, ["evt:pick"], {}, 6, 0, day)
    chosen = best(topped_up)
    assert "ven:near" in ids(chosen)
    assert chosen.cost_cents == 0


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


def option_in_slot(slot, candidate_id):
    for option in slot.options:
        if option.candidate_id == candidate_id:
            return option
    return None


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
    late_jazz = option_in_slot(first_slot, store_ids["late_jazz"])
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


SHARED_DAY_TALKS = [("A1", 900), ("B1", 970), ("C1", 1040), ("A2", 900), ("A3", 900), ("B2", 970), ("C2", 1040), ("D1", 1110), ("D2", 1110), ("E1", 1180)]
TALK_CATEGORIES = ["art", "music", "theater", "comedy", "film", "outdoors", "tour_talk", "market_food", "festival", "other"]


def add_museum_and_talks(connection, plan_date):
    museum = add_event(connection, "Free Museum", "museum", "mn-05", 600, 900, drop_in=True, date=plan_date)
    connection.execute("UPDATE events SET visit_min = 240 WHERE id = ?", (int(museum.split(":")[1]),))
    for index, (name, start_min) in enumerate(SHARED_DAY_TALKS):
        add_event(connection, "Talk " + plan_date[-2:] + " " + name, TALK_CATEGORIES[index], "mn-05", start_min, start_min + 60, date=plan_date)


def museum_then_talks(prompt):
    by_name = {}
    for line in prompt.splitlines():
        parts = line.split(" | ")
        if len(parts) > 2 and parts[0].startswith("evt:"):
            by_name[parts[1].split(" ")[-1]] = parts[0]
    alternatives = []
    for name in ["A2", "A3", "B2", "C2", "D1", "D2", "E1"]:
        if name in by_name:
            alternatives.append(by_name[name])
    slots = []
    if "Museum" in by_name:
        slots.append({"pick": by_name["Museum"], "alternatives": []})
    slots.append({"pick": by_name["A1"], "alternatives": alternatives[0:2]})
    slots.append({"pick": by_name["B1"], "alternatives": alternatives[2:3] + alternatives[4:5]})
    slots.append({"pick": by_name["C1"], "alternatives": alternatives[3:4] + alternatives[5:7]})
    return {"reason": "A museum morning and talks after.", "slots": slots}


def selected_titles_on(day):
    titles = []
    for slot in day.slots:
        for option in slot.options:
            if option.candidate_id == slot.selected:
                titles.append(option.title)
    return titles


def test_a_favourite_offered_on_both_dates_never_leaves_the_plan_without_days(store):
    connection, store_ids = store
    add_museum_and_talks(connection, SATURDAY)
    add_museum_and_talks(connection, SUNDAY)
    connection.commit()
    dates = [{"iso": SATURDAY, "weekday": "saturday", "phrase": "Saturday"}, {"iso": SUNDAY, "weekday": "sunday", "phrase": "Sunday"}]
    model = model_for(store_ids, ConstraintsPatch=patch(dates=dates, budget_usd=None, budget_no_limit=True), SelectionResult=museum_then_talks)
    result = run_turn(connection, create_session(connection), "Saturday and Sunday, no limit", model, no_embedding, live=None)
    plan = result["plan"]
    assert [day.date.isoformat() for day in plan.days] == [SATURDAY, SUNDAY]
    museum_days = 0
    for day in plan.days:
        assert day.slots
        if "Free Museum" in selected_titles_on(day):
            museum_days = museum_days + 1
    assert museum_days == 1


def shared_museum_candidates(prefix):
    free = list_price(0, False, "https://example.org", AS_OF, None)
    candidates = [candidate("ven:1", "open", 600, 900, duration_min=240, price=free, category="museum", title="Free Museum")]
    by_name = {}
    for index, (name, start_min) in enumerate(SHARED_DAY_TALKS):
        talk = priced("evt:" + prefix + name, 0, start_min, category=TALK_CATEGORIES[index], title="Talk " + prefix + name)
        candidates.append(talk)
        by_name[name] = talk.candidate_id
    picks = ["ven:1", by_name["A1"], by_name["B1"], by_name["C1"]]
    alternatives = {
        by_name["A1"]: [by_name["A2"], by_name["A3"]],
        by_name["B1"]: [by_name["B2"], by_name["D1"]],
        by_name["C1"]: [by_name["C2"], by_name["D2"], by_name["E1"]],
    }
    return candidates, picks, alternatives


def shared_museum_day(prefix):
    candidates, picks, alternatives = shared_museum_candidates(prefix)
    return day_options(candidates, picks, alternatives, 4, None, context(fare_cents=0, minutes=0))


def test_every_date_is_planned_even_when_every_option_shares_one_activity():
    options = {"2026-12-05": shared_museum_day("s"), "2026-12-06": shared_museum_day("u")}
    chosen = allocate(options, None)
    assert sorted(chosen) == ["2026-12-05", "2026-12-06"]
    museum_days = 0
    for option in chosen.values():
        assert option.timeline
        if "ven:1" in option.candidate_ids:
            museum_days = museum_days + 1
    assert museum_days == 1


def test_allocation_falls_back_to_empty_days_rather_than_no_days():
    clash = optimizer.DayOption([], 500, 1.0, 0, ["evt:1"], frozenset({"same show"}))
    chosen = allocate({"2026-12-05": [clash], "2026-12-06": [clash]}, None)
    assert sorted(chosen) == ["2026-12-05", "2026-12-06"]
    assert chosen["2026-12-05"].keys.isdisjoint(chosen["2026-12-06"].keys)


def test_thinning_the_options_keeps_the_best_plan_and_the_empty_one():
    options = [optimizer.DayOption([], 0, 0.0, 0, [], frozenset())]
    for index in range(1, 30):
        options.append(optimizer.DayOption([], 100 * index, float(index), 0, ["evt:" + str(index)], frozenset({"step " + str(index)})))
    for index in range(5):
        options.append(optimizer.DayOption([], 10000 + index, 1.0, 0, ["evt:x" + str(index)], frozenset({"pricey " + str(index)})))
    kept = optimizer.pareto(options)
    values = []
    kept_keys = []
    for option in kept:
        values.append(option.value)
        kept_keys.append(option.keys)
    assert max(values) == 29.0
    assert frozenset() in kept_keys


MANY_OPTIONS_DAY = [
    ("Show 0", "art", "mn-02", 720, 780, False, 1500), ("Place 1", "music", "mn-07", 600, 1080, True, 1500),
    ("Show 2", "theater", "mn-04", 990, 1050, False, 6000), ("Place 3", "comedy", "mn-07", 600, 1080, True, 1000),
    ("Show 4", "film", "mn-07", 870, 930, False, 0), ("Place 5", "outdoors", "mn-02", 600, 1080, True, 0),
    ("Show 6", "tour_talk", "mn-02", 1050, 1110, False, 4500), ("Place 7", "market_food", "mn-05", 600, 1080, True, 6000),
    ("Show 8", "festival", "mn-02", 840, 900, False, 0), ("Place 9", "other", "mn-04", 600, 1080, True, 2500),
    ("Show 10", "art", "mn-05", 990, 1050, False, 2500), ("Place 11", "music", "mn-07", 600, 1080, True, 2500),
    ("Show 12", "theater", "mn-07", 1110, 1170, False, 500), ("Place 13", "comedy", "mn-04", 600, 1080, True, 500),
    ("Show 14", "film", "mn-04", 960, 1020, False, 6000), ("Place 15", "outdoors", "mn-02", 600, 1080, True, 0),
    ("Show 16", "tour_talk", "mn-05", 690, 750, False, 3000), ("Place 17", "market_food", "mn-02", 600, 1080, True, 1500),
    ("Show 18", "festival", "mn-05", 930, 990, False, 2500), ("Place 19", "other", "mn-04", 600, 1080, True, 4500),
    ("Show 20", "art", "mn-02", 780, 840, False, 1500), ("Place 21", "music", "mn-04", 600, 1080, True, 0),
    ("Show 22", "theater", "mn-04", 1170, 1230, False, 2500), ("Place 23", "comedy", "mn-04", 600, 1080, True, 0),
    ("Show 24", "film", "mn-02", 690, 750, False, 4500), ("Place 25", "outdoors", "mn-02", 600, 1080, True, 3000),
    ("Show 26", "tour_talk", "mn-02", 870, 930, False, 500), ("Place 27", "market_food", "mn-07", 600, 1080, True, 1000),
    ("Show 28", "festival", "mn-02", 990, 1050, False, 0), ("Place 29", "other", "mn-04", 600, 1080, True, 3000),
]


def test_when_the_picks_fit_together_a_day_with_many_options_keeps_them(store):
    connection, store_ids = store
    connection.execute("DELETE FROM events")
    made = []
    for title, category, neighborhood_id, start_min, end_min, drop_in, cents in MANY_OPTIONS_DAY:
        made.append(add_event(connection, title, category, neighborhood_id, start_min, end_min, drop_in=drop_in, price_cents=cents))
    connection.commit()
    picks = made[:4]
    slots = []
    for candidate_id in picks:
        slots.append({"pick": candidate_id, "alternatives": []})
    extracted = patch(pace="relaxed", budget_usd=None, budget_no_limit=True)
    model = model_for(store_ids, ConstraintsPatch=extracted, SelectionResult={"reason": "These four.", "slots": slots})
    plan = run_turn(connection, create_session(connection), "plan Saturday, no limit", model, no_embedding, live=None)["plan"]
    chosen = []
    for slot in plan.days[0].slots:
        chosen.append(slot.selected)
    assert sorted(chosen) == sorted(picks)


def broadway_night(connection, store_ids, budget_values, ticket_cents=30000, reply="fail"):
    show = add_event(connection, "Broadway Musical", "theater", "mn-05", 1140, 1290, price_cents=ticket_cents)
    improv = add_event(connection, "Free Improv Night", "theater", "mn-05", 1140, 1230)
    connection.commit()
    slots = [{"pick": store_ids["late_jazz"], "alternatives": []}, {"pick": store_ids["gallery_talk"], "alternatives": []}]
    slots.append({"pick": show, "alternatives": [improv]})
    picks = {"reason": "A big night out.", "slots": slots}
    extracted = patch(window={"start": "10:00", "end": "23:00"}, party_size=2, **budget_values)
    model = model_for(store_ids, ConstraintsPatch=extracted, SelectionResult=picks, ReplyText=reply)
    result = run_turn(connection, create_session(connection), "Saturday for two, we want a Broadway musical", model, no_embedding, live=None)
    return result, show, model


def test_with_no_limit_an_expensive_pick_is_never_swapped_for_a_free_one(store):
    connection, store_ids = store
    result, show, _model = broadway_night(connection, store_ids, {"budget_usd": None, "budget_no_limit": True})
    chosen = []
    for slot in result["plan"].days[0].slots:
        chosen.append(slot.selected)
    assert show in chosen
    assert "instead of" not in result["reply"]
    assert "budget" not in result["reply"]


def test_a_stop_the_user_saw_and_lost_to_a_new_limit_says_it_was_the_budget(store):
    connection, store_ids = store
    result, show, _model = broadway_night(connection, store_ids, {"budget_usd": None, "budget_no_limit": True}, ticket_cents=4850)
    session_id = result_session(connection)
    assert show in selected_ids(result["plan"])
    slots = [{"pick": store_ids["late_jazz"], "alternatives": []}, {"pick": store_ids["gallery_talk"], "alternatives": []}]
    slots.append({"pick": show, "alternatives": [improv_id(connection)]})
    lowered = patch(window={"start": "10:00", "end": "23:00"}, party_size=2, budget_usd=100, budget_per_person=False, change={"dates": [], "instruction": "keep it under $100"})
    model = model_for(store_ids, ConstraintsPatch=lowered, SelectionResult={"reason": "A big night out.", "slots": slots}, ReplyText="fail")
    second = run_turn(connection, session_id, "actually keep it under $100 for both of us", model, no_embedding, live=None)
    assert show not in selected_ids(second["plan"])
    assert "I chose Free Improv Night instead of Broadway Musical to stay inside the budget." in second["reply"]


def selected_ids(plan):
    found = []
    for day in plan.days:
        for slot in day.slots:
            found.append(slot.selected)
    return found


def result_session(connection):
    return connection.execute("SELECT id FROM sessions ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()["id"]


def improv_id(connection):
    row = connection.execute("SELECT id FROM events WHERE title = 'Free Improv Night'").fetchone()
    return "evt:" + str(row["id"])


def named_among(phrases, candidates):
    listed = []
    for item in candidates:
        listed.append(ListedPlace(title=item.title, words="", venue=False))
    return resolve_named_places(phrases, listed)


def test_a_must_do_met_by_several_listings_is_planned_once():
    wollman = priced("evt:w", 1000, 660, category="outdoors", title="Wollman Rink")
    bryant = priced("evt:b", 1000, 780, category="outdoors", title="The Rink at Bryant Park")
    talk = priced("evt:t", 1000, 900, category="art", title="Gallery Talk")
    ice_skating = frozenset(["evt:w", "evt:b"])
    chosen = set(ids(best(day_options([wollman, bryant, talk], ["evt:t"], {}, 2, 10000, context(), [ice_skating]))))
    assert "evt:t" in chosen
    assert len(chosen & ice_skating) == 1
    both_named = [ice_skating, frozenset(["evt:b"])]
    chosen = set(ids(best(day_options([wollman, bryant, talk], ["evt:t"], {}, 2, 10000, context(), both_named))))
    assert "evt:b" in chosen


def test_the_user_knows_the_stops_they_named_and_the_stops_they_saw():
    candidates = [priced("evt:jazz", 0, 660, title="Late Jazz Set"), priced("evt:talk", 0, 780, title="Gallery Talk")]
    named = named_among(["late jazz"], candidates)
    assert stops_the_user_knows(None, named, candidates) == frozenset(["evt:jazz"])
    assert stops_the_user_knows(frozenset(["evt:talk"]), named, candidates) == frozenset(["evt:jazz", "evt:talk"])
    assert stops_the_user_knows(None, {}, candidates) == frozenset()


def test_a_first_plan_never_mentions_a_pick_the_user_did_not_see(store):
    connection, store_ids = store
    budget = {"budget_usd": 100, "budget_per_person": False}
    result, show, model = broadway_night(connection, store_ids, budget, ticket_cents=4500)
    chosen = []
    for slot in result["plan"].days[0].slots:
        chosen.append(slot.selected)
    assert show not in chosen
    assert "Broadway Musical" not in model.last_prompt("ReplyText")
    assert "Broadway Musical" not in result["reply"]
    assert "instead of" not in result["reply"]


def test_a_reply_that_names_a_pick_the_user_did_not_see_is_rejected(store):
    connection, store_ids = store
    budget = {"budget_usd": 100, "budget_per_person": False}
    invented = {"reply": "I chose Free Improv Night over Broadway Musical to stay inside the budget."}
    result, _show, model = broadway_night(connection, store_ids, budget, ticket_cents=4500, reply=invented)
    assert model.count("ReplyText") == 2
    assert "Broadway Musical" not in result["reply"]
    labels = []
    for event in result["events"]:
        labels.append(event.label)
    assert "Rejected a reply that did not match the plan" in labels
    assert "Wrote the reply from a template" in labels


def titles_of(pairs):
    found = []
    for old, new in pairs:
        found.append((old.title, new.title))
    return found


def test_a_dropped_pick_is_paired_with_its_own_stand_in_not_a_stop_added_for_free_time():
    by_id = {}
    for candidate_id, category in (("show", "theater"), ("jazz", "music"), ("market", "market_food"), ("tour", "tour_talk"), ("improv", "theater")):
        by_id[candidate_id] = candidate(candidate_id, "fixed", 600, 660, category=category, title=candidate_id.title())
    chosen = ["jazz", "market", "tour", "improv"]
    pairs, dropped, added = optimizer.substitutions(["jazz", "show"], chosen, by_id, {"show": ["improv"]})
    assert (titles_of(pairs), dropped, added) == ([("Show", "Improv")], [], ["market", "tour"])
    pairs, dropped, added = optimizer.substitutions(["jazz", "show"], chosen, by_id)
    assert (titles_of(pairs), dropped, added) == ([("Show", "Improv")], [], ["market", "tour"])
    pairs, dropped, added = optimizer.substitutions(["jazz", "show"], ["jazz", "market", "tour"], by_id)
    assert (titles_of(pairs), dropped, added) == ([], ["show"], ["market", "tour"])
    pairs, dropped, added = optimizer.substitutions(["jazz", "show"], ["jazz", "market"], by_id)
    assert (titles_of(pairs), dropped, added) == ([("Show", "Market")], [], [])


def test_a_pick_moved_to_another_date_says_so_and_not_the_budget():
    options = {"2026-12-05": shared_museum_day("s"), "2026-12-06": shared_museum_day("u")}
    chosen = allocate(options, None)
    checked = 0
    for iso, prefix in (("2026-12-05", "s"), ("2026-12-06", "u")):
        if "ven:1" in chosen[iso].candidate_ids:
            continue
        candidates, picks, _alternatives = shared_museum_candidates(prefix)
        day = DayChoice(iso, chosen[iso], picks, candidates, context(fare_cents=0, minutes=0), None, known_ids=frozenset(picks))
        notes = " ".join(substitution_notes(day, chosen))
        assert "instead of Free Museum, which is already planned on" in notes
        assert "budget" not in notes
        checked = checked + 1
    assert checked == 1


def test_a_known_pick_that_clashes_with_another_says_it_was_the_schedule():
    morning = priced("evt:morning", 0, 660, title="Morning Jazz")
    clash = priced("evt:clash", 0, 690, title="Late Jazz Set")
    sketching = priced("evt:sketch", 0, 900, title="Open Sketching")
    candidates = [morning, clash, sketching]
    picks = ["evt:morning", "evt:clash"]
    options = day_options(candidates, picks, {"evt:clash": ["evt:sketch"]}, 2, None, context())
    chosen_option = best(options)
    assert ids(chosen_option) == ["evt:morning", "evt:sketch"]
    day = DayChoice("2026-12-05", chosen_option, picks, candidates, context(), None, {"evt:clash": ["evt:sketch"]}, frozenset(["evt:clash"]))
    assert substitution_notes(day, {}) == ["I chose Open Sketching instead of Late Jazz Set, which did not fit the schedule with your other stops."]
    unseen = DayChoice("2026-12-05", chosen_option, picks, candidates, context(), None, {"evt:clash": ["evt:sketch"]})
    assert substitution_notes(unseen, {}) == []


def test_a_first_plan_does_not_explain_a_draft_pick_that_clashed(store):
    connection, store_ids = store
    slots = [
        {"pick": store_ids["jazz_brunch"], "alternatives": []},
        {"pick": store_ids["late_jazz"], "alternatives": [store_ids["sketching"]]},
    ]
    model = model_for(store_ids, ConstraintsPatch=patch(budget_usd=None, budget_no_limit=True), SelectionResult={"reason": "Music.", "slots": slots}, ReplyText="fail")
    reply = run_turn(connection, create_session(connection), "music on Saturday, no limit", model, no_embedding, live=None)["reply"]
    assert "Late Jazz Set" not in model.last_prompt("ReplyText")
    assert "instead of" not in reply


def placed_stops(candidate_ids):
    return SimpleNamespace(candidate_ids=candidate_ids, timeline=[])


def test_stops_added_to_fill_free_time_are_noted_only_against_a_plan_the_user_saw():
    candidates = [priced("evt:pick", 0, 660, title="Picked Talk"), priced("evt:old", 0, 780, title="Old Stop"), priced("evt:new", 0, 900, title="New Stop")]
    chosen_ids = ["evt:pick", "evt:old", "evt:new"]
    first_plan = DayChoice("2026-12-05", placed_stops(chosen_ids), ["evt:pick"], candidates, context(), None)
    assert substitution_notes(first_plan, {}) == []
    follow_up = DayChoice("2026-12-05", placed_stops(chosen_ids), ["evt:pick"], candidates, context(), None, shown_ids=frozenset(["evt:pick", "evt:old"]))
    assert substitution_notes(follow_up, {}) == ["I added New Stop to fill more of your free time on Sat, Dec 5."]


def test_a_later_date_sees_and_skips_what_an_earlier_date_picked_in_the_same_turn(store):
    connection, store_ids = store
    add_museum_and_talks(connection, SATURDAY)
    add_museum_and_talks(connection, SUNDAY)
    connection.commit()
    dates = [{"iso": SATURDAY, "weekday": "saturday", "phrase": "Saturday"}, {"iso": SUNDAY, "weekday": "sunday", "phrase": "Sunday"}]
    model = model_for(store_ids, ConstraintsPatch=patch(dates=dates, budget_usd=None, budget_no_limit=True), SelectionResult=museum_then_talks, ReplyText="fail")
    result = run_turn(connection, create_session(connection), "Saturday and Sunday, no limit", model, no_embedding, live=None)
    sunday_prompt = model.last_prompt("SelectionResult")
    assert "Already planned on other dates, so do not repeat them: Free Museum; Talk 05 A1; Talk 05 B1; Talk 05 C1" in sunday_prompt
    for sunday_candidate in result["candidates"][SUNDAY]:
        assert sunday_candidate.title != "Free Museum"
    assert "Free Museum" in selected_titles_on(result["plan"].days[0])
    assert "instead of Free Museum" not in result["reply"]


def first_leg(store, extracted, pick_name):
    connection, store_ids = store
    slots = [{"pick": store_ids[pick_name], "alternatives": []}]
    model = model_for(store_ids, ConstraintsPatch=extracted, SelectionResult={"reason": "One stop.", "slots": slots}, ReplyText="fail")
    plan = run_turn(connection, create_session(connection), "plan it", model, no_embedding, live=None)["plan"]
    return plan.days[0].legs[0]


def test_a_higher_walking_limit_does_not_turn_a_short_subway_ride_into_a_long_walk(store):
    leg = first_leg(store, patch(budget_usd=None, budget_no_limit=True, max_walk_min=60), "jazz_brunch")
    assert leg.mode == "transit"
    assert leg.minutes < 30


def test_with_no_money_for_fares_the_walking_limit_is_used_to_walk(store):
    leg = first_leg(store, patch(budget_usd=0, max_walk_min=60), "jazz_brunch")
    assert leg.mode == "walk"
    assert leg.fare_cents == 0


def test_a_must_do_matches_whole_words_at_their_start(store):
    connection, store_ids = store
    party = add_event(connection, "Rooftop Party", "other", "mn-05", 960, 1080)
    connection.commit()
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["art"]))
    plan = run_turn(connection, create_session(connection), "plan it, and I must see some art", model, no_embedding)["plan"]
    for day in plan.days:
        for slot in day.slots:
            assert slot.selected != party
    candidates = [
        priced("evt:1", 0, 660, title="The Metropolitan Museum of Art"),
        priced("evt:2", 0, 660, title="Start-Up Meetup"),
        priced("evt:3", 0, 660, title="Art Walk"),
    ]
    assert must_do_ids(named_among(["art", "the met"], candidates), candidates) == {"evt:1", "evt:3"}
