import csv
import datetime
import shutil

import pytest

from planner import config, db
from planner.budget import NotAnAmount, budget_terms, caps_for, usd_to_cents
from planner.ingest import load
from planner.memory.session import create_session
from planner.models import Constraints, ConstraintsPatch, StartPlace
from planner.orchestrator.constraints import merge_patch, missing_fields
from planner.orchestrator.turn import run_turn
from planner.tools.price_items import list_price, price_items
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
from tests.test_scheduler import candidate, plan_with

SATURDAY_DATE = datetime.date.fromisoformat(SATURDAY)
AS_OF = datetime.date(2026, 11, 24)


# Money -----------------------------------------------------------------------

@pytest.mark.parametrize(
    ("dollars", "cents"),
    [(60, 6000), (59.99, 5999), ("0.005", 1), ("0.004", 0), (10.125, 1013), (0, 0), ("1e2", 10000), (0.1 + 0.2, 30)],
)
def test_dollars_convert_to_cents_with_decimal_rounding(dollars, cents):
    assert usd_to_cents(dollars) == cents


@pytest.mark.parametrize("bad", [-1, "nan", "inf", "abc", None])
def test_impossible_amounts_are_rejected(bad):
    with pytest.raises(NotAnAmount):
        usd_to_cents(bad)


def constraints(**values):
    base = {"dates": [SATURDAY_DATE], "start": StartPlace(text="Midtown", neighborhood_id="mn-05"), "budget_cents": 10000}
    base.update(values)
    return Constraints(**base)


def test_a_shared_group_budget_is_the_limit_and_says_so():
    terms = budget_terms(constraints(party_size=2, budget_scope="group"))
    assert terms.limit_cents == 10000
    assert "shared by 2 people" in terms.text
    assert "food and drink" in terms.excluded
    assert terms.included == ["admissions", "transit fares"]


def test_a_per_person_per_day_budget_multiplies_out():
    two_days = [SATURDAY_DATE, SATURDAY_DATE + datetime.timedelta(days=1)]
    terms = budget_terms(constraints(dates=two_days, budget_cents=3000, party_size=2, budget_scope="per_person", budget_period="per_day"))
    assert terms.day_limit_cents == 6000
    assert terms.limit_cents == 12000
    assert "$30 per person ($60 for 2 people) per date, $120 across 2 dates" in terms.text


def test_a_reserve_and_a_meal_allowance_come_out_of_the_cap():
    values = constraints(budget_cents=6000, reserve_cents=500, meal_allowance_cents=1000)
    trip_cap, day_cap = caps_for(values, 1)
    assert trip_cap == 6000 - 500 - 1000
    assert day_cap is None
    terms = budget_terms(values)
    assert "a meal allowance" in terms.included
    assert "food and drink" not in terms.excluded


def test_a_solo_per_person_budget_reads_as_a_plain_total():
    # Seen with a real model: "$60 budget for just me" came back as per person, and read "$60 per person ($60 for 1 person)".
    terms = budget_terms(constraints(budget_cents=6000, budget_scope="per_person"))
    assert terms.limit_cents == 6000
    assert terms.text.startswith("$60 for the whole plan")


def test_zero_is_a_budget_and_no_limit_is_not():
    assert budget_terms(constraints(budget_cents=0)).limit_cents == 0
    assert budget_terms(constraints(budget_cents=None, budget_no_limit=True)).limit_cents is None


def patch_with(**values):
    return ConstraintsPatch.model_validate(patch(**values))


def merged(values, base=None):
    coverage = (SATURDAY_DATE, SATURDAY_DATE + datetime.timedelta(days=10))
    names = {"times square": "mn-05"}
    return merge_patch(base or Constraints(), patch_with(**values), datetime.date.fromisoformat(TODAY), coverage, names)


def test_a_group_budget_without_its_scope_asks_one_short_question():
    result, _notes = merged({"party_size": 2, "budget_usd": 100})
    assert missing_fields(result) == ["budget_scope"]
    answered, _notes = merged({"dates": None, "budget_usd": None, "budget_per_person": False}, result)
    assert missing_fields(answered) == []
    assert budget_terms(answered).limit_cents == 10000


def test_another_currency_is_not_silently_read_as_dollars():
    result, notes = merged({"budget_usd": 50, "budget_currency": "EUR"})
    assert result.budget_cents is None
    assert "US dollars" in notes[0]
    assert "budget" in missing_fields(result)


def test_a_solo_budget_needs_no_scope_question():
    result, _notes = merged({"budget_usd": 59.99})
    assert result.budget_cents == 5999
    assert missing_fields(result) == []


# Prices ------------------------------------------------------------------------

# The price tests pick these venues by name. Loading only them keeps the tests about pricing, not about which of the
# fifty curated venues the prompt's per-category cap lets through.
PRICE_TEST_VENUES = {"met-fifth-avenue", "moma", "guggenheim", "whitney", "brooklyn-botanic-garden", "nmai-new-york", "high-line"}


def copy_curated_subset(directory, slugs):
    directory.mkdir()
    for name in ("neighborhoods.csv", "place_aliases.csv"):
        shutil.copy(config.CURATED_DIR / name, directory / name)
    for name, key in (("venues.csv", "slug"), ("discount_rules.csv", "venue_slug")):
        with open(config.CURATED_DIR / name, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            rows = [row for row in reader if row[key] in slugs]
            fields = reader.fieldnames
        with open(directory / name, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    return directory


@pytest.fixture
def curated(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection = db.connect(tmp_path / "store.db")
    staging = tmp_path / "staging"
    staging.mkdir()
    load.load_store(connection, staging, copy_curated_subset(tmp_path / "curated", PRICE_TEST_VENUES))
    ids = {}
    for row in connection.execute("SELECT id, source_id FROM venues WHERE source = 'curated'"):
        ids[row["source_id"]] = "ven:" + str(row["id"])
    yield connection, ids
    connection.close()


def one_price(connection, candidate_id, plan_date, eligibility=(), party_size=1, start_min=None):
    return price_items(connection, [candidate_id], plan_date, eligibility, party_size, {candidate_id: start_min})[candidate_id]


def test_a_card_the_user_holds_is_applied_and_one_they_did_not_mention_is_only_a_condition(curated):
    connection, ids = curated
    tuesday = datetime.date(2026, 12, 8)
    plain = one_price(connection, ids["met-fifth-avenue"], tuesday)
    assert (plain.final_cents, plain.status, plain.applied_rule) == (3000, "verified", None)
    assert any("Students" in condition for condition in plain.conditions)
    student = one_price(connection, ids["met-fifth-avenue"], tuesday, eligibility=["student"])
    assert student.final_cents == 1700
    assert student.applied_rule.label == "Students"


def test_a_resident_pay_what_you_wish_uses_its_published_minimum(curated):
    connection, ids = curated
    price = one_price(connection, ids["met-fifth-avenue"], datetime.date(2026, 12, 8), eligibility=["nyc_resident"])
    assert price.final_cents == 1
    assert any("residency" in note for note in price.counted_notes)
    assert not any("residency" in condition for condition in price.conditions)


def test_a_reservation_only_deal_stays_a_potential_saving_outside_the_total(curated):
    connection, ids = curated
    friday = datetime.date(2026, 12, 11)
    price = one_price(connection, ids["moma"], friday, eligibility=["nyc_resident"], start_min=18 * 60)
    assert price.final_cents == 3000
    assert price.planning_cents == 3000
    assert price.potential_final_cents == 0
    assert "Reserve" in price.potential_rule.advance_step


def test_a_deal_applies_only_on_its_dates(curated):
    connection, ids = curated
    weekday = one_price(connection, ids["brooklyn-botanic-garden"], datetime.date(2027, 1, 19))
    weekend = one_price(connection, ids["brooklyn-botanic-garden"], datetime.date(2027, 1, 23))
    lightscape_weekend = one_price(connection, ids["brooklyn-botanic-garden"], datetime.date(2026, 12, 12))
    # Pay what you wish names no minimum, so the plan keeps the full price and says the visitor may pay less.
    assert weekday.planning_cents == 2200
    assert any("Pay what you wish" in condition for condition in weekday.conditions)
    assert not any("Pay what you wish" in condition for condition in weekend.conditions)
    assert any("Pay what you wish" in condition for condition in lightscape_weekend.conditions)


def test_a_party_pays_for_every_ticket_and_a_personal_discount_covers_one(curated):
    connection, ids = curated
    price = one_price(connection, ids["whitney"], datetime.date(2026, 12, 9), eligibility=["student"], party_size=3)
    assert price.final_cents == 2400
    assert price.total_cents == 2400 + 3000 + 3000
    assert price.quantity == 3
    assert any("your ticket only" in note for note in price.counted_notes)


def test_notes_on_the_counted_price_are_kept_apart_from_the_uncounted_conditions(curated):
    connection, ids = curated
    price = one_price(connection, ids["met-fifth-avenue"], datetime.date(2026, 12, 8), eligibility=["student"], party_size=2)
    assert price.applied_rule.label == "Students"
    assert price.total_cents == 1700 + 3000
    assert len(price.counted_notes) == 2
    assert price.counted_notes[0].startswith("Students: ")
    assert price.counted_notes[1] == "The students price is counted for your ticket only; the others pay $30"
    assert len(price.conditions) == 2
    assert price.conditions[0].startswith("Seniors 65 and over")
    assert price.conditions[1].startswith("Pay what you wish for New York State residents")


def test_a_price_range_is_never_a_confirmed_low_price(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, _ids = seeded_store(tmp_path / "store.db")
    ranged = add_event(connection, "Concert", "music", "mn-05", 1200, 1320, price_cents=2000, price_max_cents=8000)
    unknown = add_event(connection, "Mystery Show", "theater", "mn-05", 1200, 1320, price_cents=None)
    connection.commit()
    prices = price_items(connection, [ranged, unknown], SATURDAY_DATE, party_size=2)
    assert prices[ranged].final_cents is None
    assert prices[ranged].status == "range"
    assert prices[ranged].planning_cents == 16000
    assert prices[unknown].status == "unknown"
    assert prices[unknown].planning_cents is None
    open_ended = list_price(2000, True, "https://example.org", AS_OF, None)
    assert open_ended.status == "range"
    assert open_ended.planning_cents is None
    connection.close()


# Limits ------------------------------------------------------------------------

def paid(candidate_id, cents, start_min=840):
    return candidate(candidate_id, "fixed", start_min, start_min + 60, price=list_price(cents, False, "https://example.org", AS_OF, None))


def test_a_total_exactly_at_the_limit_fits_and_one_cent_over_does_not():
    # Two transit legs cost $6 in the test travel model.
    current = paid("evt:1", 0)
    exact = paid("evt:2", 2000)
    over = paid("evt:3", 2001)
    plan = plan_with(current, [exact, over], budget_cents=2600)
    options = plan.days[0].slots[0].options
    assert options[1].swap_safe is True
    assert options[2].swap_safe is False
    assert options[2].over_budget_cents == 1


def test_with_a_limit_an_unknown_price_can_be_swapped_in_with_an_unknown_cost_change():
    current = paid("evt:1", 0)
    unknown = candidate("evt:2", "fixed", 840, 900)
    plan = plan_with(current, [unknown], budget_cents=100000)
    option = plan.days[0].slots[0].options[1]
    assert option.swap_safe is True
    assert option.blocked_by is None
    assert option.delta.price_cents is None
    assert plan.budget.status == "verified"


def planning_model(ids, **overrides):
    replies = {"GuardResult": PLAN_GUARD, "ConstraintsPatch": patch(), "SelectionResult": selection(ids), "ReplyText": {"reply": "Here is your Saturday."}}
    replies.update(overrides)
    return FakeModel(replies)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    yield connection, ids
    connection.close()


def test_with_a_limit_an_unknown_price_stays_in_the_plan_and_the_budget_is_unverified(store):
    connection, ids = store
    session_id = create_session(connection)
    pick_unknown = selection(ids)
    pick_unknown["slots"][2] = {"pick": ids["poetry"], "alternatives": [ids["evening_comedy"]]}
    result = run_turn(connection, session_id, "plan it", planning_model(ids, SelectionResult=pick_unknown), no_embedding)
    plan = result["plan"]
    picked = [slot.selected for day in plan.days for slot in day.slots]
    assert ids["poetry"] in picked
    assert plan.budget.status == "unverified"
    assert plan.budget.unknown_price_items == 1
    assert plan.budget.remaining_cents is None
    assert plan.budget.total_cents <= plan.budget.limit_cents


def test_without_a_limit_unknown_prices_can_be_planned_but_are_labelled(store):
    connection, ids = store
    session_id = create_session(connection)
    pick_unknown = selection(ids)
    pick_unknown["slots"][2] = {"pick": ids["poetry"], "alternatives": []}
    model = planning_model(ids, SelectionResult=pick_unknown, ConstraintsPatch=patch(budget_usd=None, budget_no_limit=True))
    result = run_turn(connection, session_id, "plan it, no budget limit", model, no_embedding)
    budget = result["plan"].budget
    assert budget.status == "no_limit"
    assert budget.unknown_price_items == 1
    assert budget.remaining_cents is None


def option_in(plan, candidate_id):
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == candidate_id:
                    return option
    return None


def test_a_group_plan_counts_every_ticket(store):
    connection, ids = store
    session_id = create_session(connection)
    model = planning_model(ids, ConstraintsPatch=patch(party_size=2, budget_per_person=False))
    result = run_turn(connection, session_id, "plan it for two, $100 total", model, no_embedding)
    budget = result["plan"].budget
    comedy = option_in(result["plan"], ids["evening_comedy"])
    assert comedy.price.quantity == 2
    assert comedy.price.planning_cents == 3000
    assert "shared by 2 people" in budget.terms.text
    assert budget.total_cents <= 10000
    # Both people pay every transit fare.
    for day in result["plan"].days:
        for leg in day.legs:
            assert leg.fare_cents in (0, 600)
    assert budget.transport_cents == sum(leg.fare_cents for day in result["plan"].days for leg in day.legs)


def test_food_money_and_a_reserve_larger_than_the_limit_are_questioned_before_planning(store):
    connection, ids = store
    session_id = create_session(connection)
    model = planning_model(ids, ConstraintsPatch=patch(budget_usd=20, party_size=2, budget_per_person=False, meal_allowance_usd=15, reserve_usd=5))
    result = run_turn(connection, session_id, "$20 for the two of us, keep $15 each for food and hold back $5", model, no_embedding)
    assert result["outcome"] == "clarify"
    assert result["plan"] is None
    assert "Keeping $30 for food and holding back $5 comes to $35, more than your $20 budget." in result["reply"]
    assert model.count("SelectionResult") == 0


def test_food_money_and_a_reserve_that_use_up_the_limit_exactly_can_still_be_planned():
    result, notes = merged({"budget_usd": 20, "meal_allowance_usd": 15, "reserve_usd": 5})
    assert missing_fields(result) == []
    assert notes == []


def test_a_plan_whose_counted_costs_pass_the_limit_is_never_verified():
    pricey = paid("evt:1", 3000)
    plan = plan_with(pricey, [], budget_cents=2000)
    budget = plan.budget
    assert budget.total_cents == 3600
    assert budget.status == "over_limit"
    assert budget.status_reason == "The counted costs come to $36, $16 over the $20 limit."


def follow_up(**values):
    return patch(dates=None, window=None, start_location=None, **values)


def test_a_new_amount_for_a_group_asks_again_whether_it_is_shared_or_per_person(store):
    connection, ids = store
    session_id = create_session(connection)
    run_turn(connection, session_id, "me and my sister, $50 each", planning_model(ids, ConstraintsPatch=patch(budget_usd=50, party_size=2, budget_per_person=True)), no_embedding)
    result = run_turn(connection, session_id, "actually make it $100 for the two of us", planning_model(ids, ConstraintsPatch=follow_up(budget_usd=100)), no_embedding)
    assert result["outcome"] == "clarify"
    assert "whether the budget is shared by your whole group or is per person" in result["reply"]
    answered = run_turn(connection, session_id, "shared", planning_model(ids, ConstraintsPatch=follow_up(budget_usd=None, budget_per_person=False)), no_embedding)
    assert answered["plan"].budget.limit_cents == 10000
    assert "$100 shared by 2 people" in answered["plan"].budget.terms.text


def test_a_new_amount_without_a_period_is_read_for_the_whole_plan(store):
    connection, ids = store
    session_id = create_session(connection)
    two_dates = [{"iso": SATURDAY, "weekday": "saturday", "phrase": "Saturday"}, {"iso": SUNDAY, "weekday": "sunday", "phrase": "Sunday"}]
    run_turn(connection, session_id, "Saturday and Sunday, $30 a day", planning_model(ids, ConstraintsPatch=patch(dates=two_dates, budget_usd=30, budget_per_day=True)), no_embedding)
    result = run_turn(connection, session_id, "make it $100", planning_model(ids, ConstraintsPatch=follow_up(budget_usd=100)), no_embedding)
    terms = result["plan"].budget.terms
    assert terms.limit_cents == 10000
    assert "$100 for the whole plan across 2 dates" in terms.text


def test_restating_the_same_amount_keeps_how_it_was_read(store):
    connection, ids = store
    session_id = create_session(connection)
    run_turn(connection, session_id, "me and my sister, $50 each", planning_model(ids, ConstraintsPatch=patch(budget_usd=50, party_size=2, budget_per_person=True)), no_embedding)
    result = run_turn(connection, session_id, "still $50, and a relaxed pace", planning_model(ids, ConstraintsPatch=follow_up(budget_usd=50, pace="relaxed")), no_embedding)
    assert result["outcome"] in ("valid_plan", "partial_plan")
    assert result["constraints"].budget_scope == "per_person"


def friday_evening_model(ids, **values):
    friday = {"iso": "2026-12-11", "weekday": "friday", "phrase": "Friday"}
    extracted = patch(dates=[friday], window={"start": "17:00", "end": "22:00"}, start_location="chelsea", budget_usd=None, budget_no_limit=True)
    extracted.update(values)
    pick = {"reason": "An evening at the Whitney.", "slots": [{"pick": ids["whitney"], "alternatives": [ids["moma"]]}]}
    return FakeModel({"GuardResult": PLAN_GUARD, "ConstraintsPatch": extracted, "SelectionResult": pick, "ReplyText": {"reply": "Here is your Friday evening."}})


def selected_whitney(plan, ids):
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == ids["whitney"] and slot.selected == ids["whitney"]:
                    return option
    return None


def test_a_visit_scheduled_inside_a_friday_night_deal_gets_the_deal(curated):
    connection, ids = curated
    session_id = create_session(connection)
    result = run_turn(connection, session_id, "Friday 5 to 10 pm from Chelsea, no limit", friday_evening_model(ids), no_embedding, live=None)
    whitney = selected_whitney(result["plan"], ids)
    assert whitney.start_min >= 17 * 60
    assert whitney.price.potential_rule.label == "Free Friday Nights"
    assert whitney.price.potential_final_cents == 0
    assert whitney.price.planning_cents == 3000
    assert not any("Free Friday Nights" in condition for condition in whitney.price.conditions)
    assert result["plan"].budget.potential_savings_cents == 3000


def test_a_visit_scheduled_before_the_deal_starts_keeps_it_as_a_condition(curated):
    connection, ids = curated
    session_id = create_session(connection)
    model = friday_evening_model(ids, window={"start": "10:00", "end": "16:30"})
    result = run_turn(connection, session_id, "Friday 10 am to 4:30 pm from Chelsea, no limit", model, no_embedding, live=None)
    whitney = selected_whitney(result["plan"], ids)
    assert whitney.start_min < 17 * 60
    assert whitney.price.potential_rule is None
    assert any("Free Friday Nights" in condition for condition in whitney.price.conditions)
    assert result["plan"].budget.potential_savings_cents == 0


def test_a_deal_that_needs_no_ticket_lowers_the_counted_cost_only_inside_its_hours(curated):
    connection, ids = curated
    whitney_id = int(ids["whitney"].split(":")[1])
    connection.execute(
        "INSERT INTO discount_rules (venue_id, program, label, price_type, weekdays, start_min, end_min, source_url, verified_at) "
        "VALUES (?, 'late_hours', 'Free late hours', 'free', '[4]', 1140, 1320, 'https://example.org', '2026-11-30')",
        (whitney_id,),
    )
    connection.commit()
    late = run_turn(connection, create_session(connection), "Friday 7 to 10 pm", friday_evening_model(ids, window={"start": "19:00", "end": "22:00"}), no_embedding, live=None)
    whitney = selected_whitney(late["plan"], ids)
    assert whitney.price.applied_rule.label == "Free late hours"
    assert whitney.price.planning_cents == 0
    assert late["plan"].budget.admissions_cents == 0
    early = run_turn(connection, create_session(connection), "Friday 5 to 8 pm", friday_evening_model(ids, window={"start": "17:00", "end": "20:00"}), no_embedding, live=None)
    assert selected_whitney(early["plan"], ids).price.planning_cents == 3000


def test_an_open_visit_waits_for_a_cheaper_window_later_in_the_same_free_time(curated):
    connection, ids = curated
    whitney_id = int(ids["whitney"].split(":")[1])
    connection.execute(
        "INSERT INTO discount_rules (venue_id, program, label, price_type, weekdays, start_min, end_min, source_url, verified_at) "
        "VALUES (?, 'late_hours', 'Free late hours', 'free', '[4]', 1140, 1320, 'https://example.org', '2026-11-30')",
        (whitney_id,),
    )
    connection.commit()
    result = run_turn(connection, create_session(connection), "Friday 5 to 10 pm", friday_evening_model(ids), no_embedding, live=None)
    whitney = selected_whitney(result["plan"], ids)
    assert whitney.start_min == 1140
    assert whitney.price.planning_cents == 0
    assert result["plan"].budget.admissions_cents == 0


def test_an_open_visit_starts_inside_a_deal_it_can_use_by_booking_when_nothing_cheaper_fits(curated):
    connection, ids = curated
    session_id = create_session(connection)
    model = friday_evening_model(ids, window={"start": "10:00", "end": "22:00"})
    result = run_turn(connection, session_id, "Friday 10 am to 10 pm from Chelsea, no limit", model, no_embedding, live=None)
    whitney = selected_whitney(result["plan"], ids)
    assert whitney.start_min >= 17 * 60
    assert whitney.price.potential_final_cents == 0
    assert result["plan"].budget.potential_savings_cents == 3000


def test_a_discount_the_user_holds_brings_a_venue_with_a_higher_list_price_into_the_plan(curated):
    connection, ids = curated
    tuesday = {"iso": "2026-12-08", "weekday": "tuesday", "phrase": "Tuesday"}
    extracted = patch(dates=[tuesday], window={"start": "10:00", "end": "17:00"}, start_location="upper west side", budget_usd=25, eligibility=[{"flag": "student", "quote": "I'm a student"}])
    pick = {"reason": "The Met.", "slots": [{"pick": ids["met-fifth-avenue"], "alternatives": []}]}
    model = FakeModel({"GuardResult": PLAN_GUARD, "ConstraintsPatch": extracted, "SelectionResult": pick, "ReplyText": {"reply": "ok"}})
    result = run_turn(connection, create_session(connection), "Tuesday, $25, I'm a student", model, no_embedding, live=None)
    met = option_in(result["plan"], ids["met-fifth-avenue"])
    assert met is not None
    assert met.price.applied_rule.label == "Students"
    assert result["plan"].budget.total_cents <= 2500


def test_under_a_limit_a_venue_free_in_the_evening_can_be_planned_in_the_evening(curated):
    connection, ids = curated
    whitney_id = int(ids["whitney"].split(":")[1])
    connection.execute(
        "INSERT INTO discount_rules (venue_id, program, label, price_type, weekdays, start_min, end_min, source_url, verified_at) "
        "VALUES (?, 'late_hours', 'Free late hours', 'free', '[4]', 1140, 1320, 'https://example.org', '2026-11-30')",
        (whitney_id,),
    )
    connection.commit()
    model = friday_evening_model(ids, window={"start": "19:00", "end": "22:00"}, budget_usd=10, budget_no_limit=None)
    result = run_turn(connection, create_session(connection), "Friday 7 to 10 pm, $10", model, no_embedding, live=None)
    whitney = selected_whitney(result["plan"], ids)
    assert whitney is not None
    assert whitney.price.planning_cents == 0
    assert result["plan"].budget.total_cents <= 1000
