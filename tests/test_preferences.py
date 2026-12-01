import datetime

import pytest

from planner.memory.session import create_session, load_session
from planner.models import Constraints, ConstraintsPatch
from planner.orchestrator.constraints import (
    dates_to_plan,
    preference_notes,
    resolve_categories,
)
from planner.orchestrator.formatting import preference_lines
from planner.orchestrator.nodes.schedule_and_validate import day_hints
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    SATURDAY,
    SUNDAY,
    TODAY,
    FakeModel,
    no_embedding,
    patch,
    seeded_store,
    selection,
    unit_vector,
)

SATURDAY_DATE = datetime.date.fromisoformat(SATURDAY)
SUNDAY_DATE = datetime.date.fromisoformat(SUNDAY)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    yield connection, ids
    connection.close()


def follow_up(**values):
    settings = {"dates": None, "window": None, "start_location": None, "budget_usd": None}
    settings.update(values)
    return patch(**settings)


def model_for(ids, constraints_patch, picks=None):
    replies = {
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": constraints_patch,
        "SelectionResult": picks or selection(ids),
        "ReplyText": {"reply": "Here is your plan."},
    }
    return FakeModel(replies)


def categories_in(day):
    found = set()
    for slot in day.slots:
        for option in slot.options:
            found.add(option.category)
    return found


def day_on(plan, plan_date):
    for day in plan.days:
        if day.date == plan_date:
            return day
    return None


def notes_passed_on(prompt):
    for line in prompt.splitlines():
        if line.startswith("Notes to pass on:"):
            return line
    return ""


def preference_patch(**values):
    return ConstraintsPatch.model_validate(follow_up(**values))


def test_a_kind_moves_between_avoided_and_favoured_and_can_be_allowed_again():
    start = Constraints()
    avoid, prefer = resolve_categories(start, preference_patch(avoid_categories=["museum", "fitness"]))
    assert (avoid, prefer) == (["museum", "fitness"], [])
    avoiding = Constraints(avoid_categories=avoid, prefer_categories=prefer)
    avoid, prefer = resolve_categories(avoiding, preference_patch(prefer_categories=["museum", "market_food"]))
    assert (avoid, prefer) == (["fitness"], ["museum", "market_food"])
    avoid, prefer = resolve_categories(avoiding, preference_patch(allow_categories=["museum"]))
    assert (avoid, prefer) == (["fitness"], [])


def test_a_preference_change_is_confirmed_once_and_shown_in_the_panel():
    start = Constraints(avoid_categories=["fitness"])
    notes = preference_notes(start, ["fitness", "museum"], ["market_food"])
    assert notes == ["I'll leave out museums from now on.", "I'll favour markets and food from now on."]
    assert preference_notes(start, [], []) == ["I'll stop leaving out fitness classes. Ask me to rework a day if you want them added."]
    assert preference_notes(start, ["fitness"], []) == []
    remembered = Constraints(avoid_categories=["museum", "fitness"], prefer_categories=["market_food"])
    assert preference_lines(remembered) == ["Leaving out museums and fitness classes", "Favouring markets and food"]


def test_an_avoided_kind_leaves_the_plan_is_remembered_and_stays_out_of_new_dates(store):
    connection, ids = store
    session_id = create_session(connection)
    first = run_turn(connection, session_id, "plan Saturday", model_for(ids, patch()), no_embedding)
    assert "art" in categories_in(day_on(first["plan"], SATURDAY_DATE))

    model = model_for(ids, follow_up(avoid_categories=["art"]))
    second = run_turn(connection, session_id, "no art please", model, no_embedding)
    saturday = day_on(second["plan"], SATURDAY_DATE)
    assert saturday.slots
    assert "art" not in categories_in(saturday)
    assert load_session(connection, session_id)["constraints"].avoid_categories == ["art"]
    assert "I'll leave out art from now on." in notes_passed_on(model.last_prompt("ReplyText"))

    sunday_dates = [{"iso": SATURDAY, "weekday": "saturday", "phrase": "Saturday"}, {"iso": SUNDAY, "weekday": "sunday", "phrase": "Sunday"}]
    model = model_for(ids, follow_up(dates=sunday_dates))
    third = run_turn(connection, session_id, "add Sunday too", model, no_embedding)
    for day in third["plan"].days:
        assert "art" not in categories_in(day)
    assert "I'll leave out art" not in notes_passed_on(model.last_prompt("ReplyText"))


def test_avoiding_a_kind_replans_only_the_dates_that_hold_it(store):
    connection, ids = store
    session_id = create_session(connection)
    plan = run_turn(connection, session_id, "plan Saturday", model_for(ids, patch()), no_embedding)["plan"]
    before = Constraints(dates=[SATURDAY_DATE, SUNDAY_DATE])
    after = Constraints(dates=[SATURDAY_DATE, SUNDAY_DATE], avoid_categories=["art"])
    assert dates_to_plan(before, after, plan, None) == [SATURDAY_DATE, SUNDAY_DATE]
    no_film = Constraints(dates=[SATURDAY_DATE, SUNDAY_DATE], avoid_categories=["film"])
    assert dates_to_plan(before, no_film, plan, None) == [SUNDAY_DATE]


def test_a_favoured_kind_is_named_to_the_model_that_picks_activities(store):
    connection, ids = store
    session_id = create_session(connection)
    model = model_for(ids, patch(prefer_categories=["market_food"]))
    run_turn(connection, session_id, "plan Saturday, more markets", model, no_embedding)
    assert "Kinds of activity the user asked for more of: markets and food." in model.last_prompt("SelectionResult")


def test_picks_that_leave_the_day_mostly_free_are_topped_up(store):
    connection, ids = store
    session_id = create_session(connection)
    one_pick = {"reason": "Just one.", "slots": [{"pick": ids["gallery_talk"], "alternatives": []}]}
    model = model_for(ids, patch(), one_pick)
    result = run_turn(connection, session_id, "plan Saturday", model, no_embedding)
    saturday = day_on(result["plan"], SATURDAY_DATE)
    assert len(saturday.slots) > 1
    labels = []
    for event in result["events"]:
        labels.append(event.label)
    assert "Looked for more stops because the picks left hours of Sat, Dec 5 free" in labels
    assert ids["gallery_talk"] in [slot.selected for slot in saturday.slots]
    assert "to fill more of your free time on Sat, Dec 5." in model.last_prompt("ReplyText")


def test_a_mostly_free_day_never_suggests_longer_hours_and_says_what_was_left_out():
    counts = {"hours": 8, "area": 2, "category": 5}
    constraints = Constraints(avoid_categories=["museum"])
    relax, note = day_hints("valid", True, counts, constraints)
    assert [suggestion.constraint for suggestion in relax] == ["area"]
    assert note == "Few listings fit this day after leaving out museums."
    relax, note = day_hints("partial", False, counts, constraints)
    assert [suggestion.constraint for suggestion in relax] == ["hours", "area"]
    assert note is None
    assert day_hints("valid", False, counts, constraints) == ([], None)


def test_a_day_the_budget_stops_short_names_the_budget_instead_of_few_listings(store):
    connection, ids = store
    session_id = create_session(connection)
    model = model_for(ids, patch(budget_usd=6))
    result = run_turn(connection, session_id, "plan Saturday on $6", model, no_embedding)
    saturday = day_on(result["plan"], SATURDAY_DATE)
    assert saturday.subtotal_cents == 600
    assert saturday.note == "The budget for this day is used up, so other listings that fit the free time were left out."
    assert [suggestion.constraint for suggestion in saturday.relax] == ["price"]
    prompt = model.last_prompt("ReplyText")
    assert "note: The budget for this day is used up" in prompt
    assert "Few listings fit" not in prompt


def test_a_budget_note_gives_the_money_left_and_a_thin_day_with_money_left_keeps_the_listings_note():
    counts = {"price": 2, "hours": 8}
    constraints = Constraints()
    relax, note = day_hints("valid", True, counts, constraints, money_left_cents=200, listings_over_budget=3, listings_within_budget=0)
    assert note == "Other listings fit the free time, but each would cost more than the $2 left in the budget for this day, travel included."
    assert relax[0].detail == "5 more events would fit with a higher budget"
    relax, note = day_hints("valid", True, counts, constraints, money_left_cents=200, listings_over_budget=3, listings_within_budget=1)
    assert note == "Few listings fit this day."
    relax, note = day_hints("valid", True, counts, constraints)
    assert note == "Few listings fit this day."
    assert relax[0].detail == "2 more events would fit with a higher budget"


def test_the_reply_is_told_which_stops_a_replanned_day_gained_lost_and_kept_and_what_kind_each_is(store):
    connection, ids = store
    session_id = create_session(connection)
    first = {"reason": "Two stops.", "slots": [
        {"pick": ids["jazz_brunch"], "alternatives": []},
        {"pick": ids["gallery_talk"], "alternatives": []},
    ]}
    first_patch = patch(window={"start": "10:00", "end": "16:00"}, pace="relaxed")
    run_turn(connection, session_id, "plan Saturday 10 to 4, relaxed", model_for(ids, first_patch, first), no_embedding)
    second = {"reason": "No art.", "slots": [{"pick": ids["jazz_brunch"], "alternatives": []}]}
    change = follow_up(change={"dates": [SATURDAY], "instruction": "no art"}, avoid_categories=["art"])
    model = model_for(ids, change, second)
    run_turn(connection, session_id, "no art", model, no_embedding)
    prompt = model.last_prompt("ReplyText")
    assert "What changed this turn: on Sat, Dec 5: added Chelsea Market Walk; removed Gallery Talk; kept Jazz Brunch" in prompt
    assert ": Jazz Brunch, Greenwich Village and SoHo, kind music, free" in prompt
    assert ": Chelsea Market Walk, Chelsea and Hell's Kitchen, kind market food, free" in prompt
    assert "say what changed, naming any stop that was removed" in prompt


def test_the_reply_is_told_which_stops_name_each_interest(store):
    connection, ids = store
    session_id = create_session(connection)

    def same_vector(queries):
        vectors = []
        for _query in queries:
            vectors.append(unit_vector())
        return vectors

    model = model_for(ids, patch(interests=["music", "dance"]))
    run_turn(connection, session_id, "plan Saturday, I like music and dance", model, same_vector)
    prompt = model.last_prompt("ReplyText")
    assert "What the user likes: music, dance" in prompt
    assert "Stops on the changed days whose title or kind names each: music: Jazz Brunch" in prompt
    assert "dance: none of them" in prompt


def test_the_reply_is_told_what_the_user_likes_and_not_to_claim_changes_that_did_not_happen(store):
    connection, ids = store
    session_id = create_session(connection)
    model = model_for(ids, patch())
    run_turn(connection, session_id, "plan Saturday", model, no_embedding)
    prompt = model.last_prompt("ReplyText")
    assert "What the user likes: nothing in particular" in prompt
    assert "If nothing in the plan changed this turn, pass on the notes, then say so" in prompt
    assert "never claim more than they" in prompt


def test_a_day_with_a_free_evening_gets_a_note_instead_of_longer_hours(store):
    from planner.models import TimeWindow
    from planner.orchestrator.nodes.schedule_and_validate import leaves_time_free
    from planner.orchestrator.scheduler import Placed
    from tests.test_scheduler import candidate

    window = TimeWindow(start_min=600, end_min=1200)
    morning = [Placed(candidate("evt:1", "fixed", 600, 780), 600, 780), Placed(candidate("evt:2", "fixed", 800, 1040), 800, 1040)]
    assert leaves_time_free(morning, window) is True
    full = morning + [Placed(candidate("evt:3", "fixed", 1060, 1190), 1060, 1190)]
    assert leaves_time_free(full, window) is False


def test_replanning_a_date_that_comes_back_the_same_is_reported_as_no_change(store):
    connection, ids = store
    session_id = create_session(connection)
    run_turn(connection, session_id, "plan Saturday", model_for(ids, patch()), no_embedding)
    same_again = follow_up(change={"dates": [SATURDAY], "instruction": "no fitness classes"}, avoid_categories=["fitness"])
    model = model_for(ids, same_again)
    run_turn(connection, session_id, "no fitness classes", model, no_embedding)
    prompt = model.last_prompt("ReplyText")
    assert "What changed this turn: nothing, the plan stayed as it was" in prompt
    assert "I'll leave out fitness classes from now on." in notes_passed_on(prompt)
