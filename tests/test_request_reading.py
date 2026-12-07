"""Requests the red team found misread: a party over the limit, a negative budget, hours that already passed today,
hours lost with a rejected date, a refused budget that erased the old one, and access needs taken as interests."""
import datetime

import pytest

from planner import config
from planner.memory.session import create_session, load_session
from planner.models import (
    ClockWindow,
    Constraints,
    ConstraintsPatch,
    DateMention,
    TimeWindow,
)
from planner.orchestrator.constraints import (
    ACCESS_NOTE,
    merge_patch,
    missing_fields,
    with_stated_per_person_amount,
    with_stated_sign,
)
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    SATURDAY,
    TODAY,
    FakeModel,
    no_embedding,
    patch,
    seeded_store,
    selection,
)

DAY = datetime.date.fromisoformat(TODAY)
COVERAGE = (datetime.date(2026, 11, 24), datetime.date(2026, 12, 20))
PLACES = {"midtown": "mn-05"}
TODAY_MENTION = DateMention(iso=TODAY, weekday=None, phrase="today")


def empty_patch(**values):
    fields = {}
    for name in ConstraintsPatch.model_fields:
        fields[name] = None
    fields.update(values)
    return ConstraintsPatch(**fields)


def at(hour, minute):
    return datetime.datetime(DAY.year, DAY.month, DAY.day, hour, minute)


@pytest.mark.parametrize("message, budget, read_as", [
    ("Saturday, budget -$50", 50, -50),
    ("Saturday, budget $-50", 50, -50),
    ("Saturday, my budget is minus 50", 50, -50),
    ("Saturday, -50 dollars", 50, -50),
    ("Saturday, $40-$50", 50, 50),
    ("Saturday, 11am-$50 later", 50, 50),
    ("Saturday, budget -$50", 40, 40),
])
def test_a_minus_sign_the_user_typed_is_put_back(message, budget, read_as):
    assert with_stated_sign(empty_patch(budget_usd=budget), message).budget_usd == read_as


@pytest.mark.parametrize("message, budget, party, known, read_as", [
    ("Me and a friend, $120 each for the whole day", 240, 2, Constraints(), 120),
    ("Me and a friend, $120 each for the whole day", 120, 2, Constraints(), 120),
    ("Three of us, $50 per person", 150, 3, Constraints(), 50),
    ("$120 each", 240, None, Constraints(party_size=2), 120),
    ("Me and a friend, $240 each", 240, 2, Constraints(), 240),
    ("Me and a friend, $120 each, keep each stop under $15", 240, 2, Constraints(), 120),
    ("Just me, $120", 240, 1, Constraints(), 240),
    ("Add $40 more each", 80, None, Constraints(party_size=2, budget_cents=4000), 80),
])
def test_a_per_person_amount_the_model_multiplied_by_the_party_is_put_back(message, budget, party, known, read_as):
    read = empty_patch(budget_usd=budget, budget_per_person=True, party_size=party)
    assert with_stated_per_person_amount(read, message, known).budget_usd == read_as


def test_a_shared_amount_is_left_alone():
    read = empty_patch(budget_usd=240, budget_per_person=False, party_size=2)
    assert with_stated_per_person_amount(read, "Me and a friend, $120 each", Constraints()).budget_usd == 240


def test_hours_that_already_passed_today_drop_the_date_and_say_so():
    patch = empty_patch(dates=[TODAY_MENTION], window=ClockWindow(start="09:00", end="15:00"))
    constraints, notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES, at(17, 45))
    assert constraints.dates == []
    assert notes == ["It's already 5:45 PM, so those hours today have passed."]
    assert missing_fields(constraints)[0] == "dates"
    assert "window" not in missing_fields(constraints)


def test_today_starts_after_now_when_some_hours_are_left():
    patch = empty_patch(dates=[TODAY_MENTION], window=ClockWindow(start="09:00", end="22:00"))
    constraints, notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES, at(17, 45))
    assert constraints.windows[DAY] == TimeWindow(start_min=18 * 60, end_min=22 * 60)
    assert notes == ["It's already 5:45 PM, so today starts at 6:00 PM."]


def test_a_later_message_keeps_todays_hours_instead_of_moving_them_with_the_clock():
    patch = empty_patch(dates=[TODAY_MENTION], window=ClockWindow(start="09:00", end="22:00"))
    first, _notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES, at(17, 45))
    later, notes = merge_patch(first, empty_patch(pace="relaxed"), DAY, COVERAGE, PLACES, at(19, 10))
    assert later.windows[DAY] == TimeWindow(start_min=18 * 60, end_min=22 * 60)
    assert notes == []


def test_no_clock_plans_todays_hours_as_stated():
    patch = empty_patch(dates=[TODAY_MENTION], window=ClockWindow(start="09:00", end="15:00"))
    constraints, notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES)
    assert constraints.windows[DAY] == TimeWindow(start_min=9 * 60, end_min=15 * 60)
    assert notes == []


def test_the_planning_clock_follows_the_overrides(monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", "2026-12-01")
    monkeypatch.delenv("PLANNER_NOW", raising=False)
    assert config.planning_now() is None
    monkeypatch.setenv("PLANNER_NOW", "2026-12-03T17:45")
    assert config.planning_now() == datetime.datetime(2026, 12, 3, 17, 45)
    monkeypatch.delenv("PLANNER_TODAY")
    assert config.today() == datetime.date(2026, 12, 3)


def test_the_stated_hours_survive_a_rejected_date():
    past = DateMention(iso="2026-11-20", weekday="friday", phrase="Friday Nov 20")
    patch = empty_patch(dates=[past], window=ClockWindow(start="10:00", end="17:00"))
    constraints, notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES)
    assert notes == ["Fri, Nov 20 has already passed."]
    assert "window" not in missing_fields(constraints)
    saturday = DateMention(iso=SATURDAY, weekday="saturday", phrase="Saturday Dec 5")
    later, _notes = merge_patch(constraints, empty_patch(dates=[saturday]), DAY, COVERAGE, PLACES)
    assert later.windows[datetime.date.fromisoformat(SATURDAY)] == TimeWindow(start_min=600, end_min=1020)


def test_hours_too_short_are_still_asked_for_again():
    known = Constraints(stated_window=TimeWindow(start_min=600, end_min=1020))
    patch = empty_patch(window=ClockWindow(start="14:00", end="14:30"))
    constraints, _notes = merge_patch(known, patch, DAY, COVERAGE, PLACES)
    assert constraints.stated_window is None
    assert "window" in missing_fields(constraints)


@pytest.mark.parametrize("patch_values, refusal", [
    ({"budget_usd": 50000}, "A budget of $50,000 looks like a typo."),
    ({"budget_usd": 30, "budget_currency": "EUR"}, "I can only plan in US dollars, so please tell me the budget in dollars (I read EUR)."),
    ({"budget_usd": -50}, "A budget can't be negative."),
])
def test_a_refused_budget_keeps_the_one_already_given(patch_values, refusal):
    known = Constraints(budget_cents=4000)
    constraints, notes = merge_patch(known, empty_patch(**patch_values), DAY, COVERAGE, PLACES)
    assert constraints.budget_cents == 4000
    assert notes == [refusal, "I kept your budget of $40."]


def test_a_refused_first_budget_is_still_asked_for():
    constraints, notes = merge_patch(Constraints(), empty_patch(budget_usd=50000), DAY, COVERAGE, PLACES)
    assert constraints.budget_cents is None
    assert notes == ["A budget of $50,000 looks like a typo."]
    assert "budget" in missing_fields(constraints)


def test_an_access_need_is_not_an_interest_and_gets_an_honest_note():
    patch = empty_patch(accessibility_needs=True, interests=["Wheelchair accessible", "step-free routes", "museums"])
    constraints, notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES)
    assert constraints.interests == ["museums"]
    assert constraints.accessibility_needs is True
    assert notes == [ACCESS_NOTE]
    _again, notes = merge_patch(constraints, empty_patch(accessibility_needs=True), DAY, COVERAGE, PLACES)
    assert notes == []


def test_favouring_a_kind_is_announced_only_once_a_plan_exists():
    patch = empty_patch(prefer_categories=["museum"])
    _constraints, first_notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES, has_plan=False)
    _constraints, later_notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES, has_plan=True)
    assert first_notes == []
    assert later_notes == ["I'll favour museums from now on."]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    yield connection, ids
    connection.close()


def model_for(ids, **values):
    return FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(**values),
        "SelectionResult": selection(ids),
        "ReplyText": {"reply": "Here is your Saturday."},
    })


def test_a_party_over_the_limit_is_asked_about_instead_of_planned_for_one(store):
    connection, ids = store
    session_id = create_session(connection)
    model = model_for(ids, party_size=50, budget_usd=500, budget_per_person=False)
    result = run_turn(connection, session_id, "Saturday, 50 of us, $500 total", model, no_embedding)
    assert result["outcome"] == "clarify"
    assert result["reply"] == "I can plan for groups of up to 10 people. To plan it, I just need how many people are coming."
    assert load_session(connection, session_id)["plan"] is None
    assert model.count("SelectionResult") == 0


def test_a_negative_budget_the_model_read_as_positive_is_refused(store):
    connection, ids = store
    session_id = create_session(connection)
    result = run_turn(connection, session_id, "Saturday from Midtown, budget -$50", model_for(ids, budget_usd=50), no_embedding)
    assert result["outcome"] == "clarify"
    assert result["reply"].startswith("A budget can't be negative.")
    assert load_session(connection, session_id)["constraints"].budget_cents is None


def test_a_per_person_budget_the_model_doubled_plans_with_the_amount_the_user_wrote(store):
    connection, ids = store
    session_id = create_session(connection)
    model = model_for(ids, budget_usd=240, budget_per_person=True, party_size=2)
    result = run_turn(connection, session_id, "Saturday near Times Square for me and a friend, $120 each", model, no_embedding)
    constraints = load_session(connection, session_id)["constraints"]
    assert constraints.budget_cents == 12000
    assert constraints.budget_scope == "per_person"
    assert result["plan"].budget.limit_cents == 24000
    labels = []
    for event in result["events"]:
        labels.append(event.label)
    assert "Read the budget as the $120 per person the user wrote" in labels


def test_a_weekday_that_disagrees_with_the_date_asks_and_keeps_the_hours(store):
    connection, ids = store
    session_id = create_session(connection)
    wrong = [{"iso": "2026-12-12", "weekday": "sunday", "phrase": "Sunday Dec 12"}]
    result = run_turn(connection, session_id, "Sunday Dec 12, 10am to 9pm, near Times Square, $100", model_for(ids, dates=wrong), no_embedding)
    assert result["outcome"] == "clarify"
    assert result["reply"] == (
        "Dec 12 is a Saturday, not a Sunday. Did you mean Saturday, Dec 12, or Sunday, Dec 13? "
        "To plan it, I just need which date or dates (up to 3)."
    )


@pytest.mark.parametrize("iso, phrase", [
    ("2026-12-13", "Sunday Dec 12"),
    ("2026-12-12", "Sunday Dec 12"),
    ("2026-12-13", "Sunday, December 12th"),
    ("2026-12-13", "Sunday 12/12"),
])
def test_a_weekday_mismatch_is_caught_even_when_the_model_moved_the_date(iso, phrase):
    patch = empty_patch(dates=[DateMention(iso=iso, weekday="sunday", phrase=phrase)])
    constraints, notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES)
    assert constraints.dates == []
    assert notes == ["Dec 12 is a Saturday, not a Sunday. Did you mean Saturday, Dec 12, or Sunday, Dec 13?"]


@pytest.mark.parametrize("iso, phrase", [
    ("2026-12-13", "Sunday Dec 13"),
    ("2026-12-06", "this Sunday"),
    ("2026-12-13", "Sunday at 11am"),
])
def test_a_matching_or_bare_weekday_is_not_questioned(iso, phrase):
    patch = empty_patch(dates=[DateMention(iso=iso, weekday="sunday", phrase=phrase)])
    _constraints, notes = merge_patch(Constraints(), patch, DAY, COVERAGE, PLACES)
    assert notes == []
