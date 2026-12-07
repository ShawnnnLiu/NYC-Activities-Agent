import datetime

from planner.models import (
    ClockWindow,
    Constraints,
    ConstraintsPatch,
    DateMention,
    PlanChange,
    StartPlace,
    TimeWindow,
)
from planner.orchestrator.constraints import (
    dates_to_plan,
    load_place_names,
    merge_patch,
    missing_fields,
    resolve_place,
    resolve_window,
)
from tests.planner_store import add_landmark, seeded_store

TODAY = datetime.date(2026, 12, 1)
COVERAGE = (datetime.date(2026, 11, 24), datetime.date(2026, 12, 20))
PLACE_NAMES = {"times square": "mn-05", "midtown": "mn-05", "midtown south": "mn-05", "williamsburg": "bk-01", "upper east side": "mn-08"}


def empty_patch(**values):
    fields = {}
    for name in ConstraintsPatch.model_fields:
        fields[name] = None
    fields.update(values)
    return ConstraintsPatch(**fields)


def month_and_day_words(iso):
    plan_date = datetime.date.fromisoformat(iso)
    return plan_date.strftime("%b ") + str(plan_date.day)


def mention(iso, weekday=None, phrase=None):
    if phrase is None:
        phrase = month_and_day_words(iso)
    return DateMention(iso=iso, weekday=weekday, phrase=phrase)


def test_a_bare_weekday_the_model_misdated_is_recomputed_from_today():
    patch = empty_patch(dates=[mention("2026-12-04", "saturday", "Saturday")])
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.dates == [datetime.date(2026, 12, 5)]
    assert notes == []


def test_a_weekday_that_disagrees_with_the_day_number_is_asked_about():
    # Seen in the 2026-12-03 red team: "Sunday Dec 12" was silently planned as Sunday, Dec 6.
    patch = empty_patch(dates=[mention("2026-12-12", "sunday", "Sunday Dec 12")], window=ClockWindow(start="11:00", end="18:00"))
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.dates == []
    assert notes == ["Dec 12 is a Saturday, not a Sunday. Did you mean Saturday, Dec 12, or Sunday, Dec 13?"]
    assert missing_fields(constraints) == ["dates", "start", "budget"]


def test_a_bare_iso_date_keeps_the_written_day_even_with_an_inferred_weekday():
    patch = empty_patch(dates=[mention("2026-12-12", "monday", "2026-12-07")])
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.dates == [datetime.date(2026, 12, 7)]
    assert notes == []


def test_an_explicit_weekday_can_conflict_with_an_iso_date():
    patch = empty_patch(dates=[mention("2026-12-12", "monday", "Monday 2026-12-07")])
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.dates == [datetime.date(2026, 12, 7)]
    assert notes == []

    patch = empty_patch(dates=[mention("2026-12-07", "monday", "Monday 2026-12-08")])
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.dates == []
    assert notes == ["Dec 8 is a Tuesday, not a Monday. Did you mean Tuesday, Dec 8, or Monday, Dec 7?"]


def test_the_nearest_matching_weekday_can_be_the_day_before():
    patch = empty_patch(dates=[mention("2026-12-13", "saturday", "Saturday Dec 13")])
    _constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert notes == ["Dec 13 is a Sunday, not a Saturday. Did you mean Sunday, Dec 13, or Saturday, Dec 12?"]


def test_a_stated_month_and_day_in_the_wrong_year_keeps_the_users_date():
    # Seen with Gemini on 2026-11-26: "Saturday Dec 5 and Sunday Dec 6" came back as 2025-12-05 and 2025-12-06.
    patch = empty_patch(dates=[mention("2025-12-05", "saturday"), mention("2025-12-06", "sunday"), mention("2025-12-08")])
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.dates == [datetime.date(2026, 12, 5), datetime.date(2026, 12, 6), datetime.date(2026, 12, 8)]
    assert notes == []


def test_a_january_date_asked_in_late_december_is_next_january():
    today = datetime.date(2026, 12, 30)
    coverage = (today, datetime.date(2027, 2, 28))
    patch = empty_patch(dates=[mention("2026-01-02"), mention("2026-01-03", "saturday", "Saturday Jan 3")])
    constraints, notes = merge_patch(Constraints(), patch, today, coverage, PLACE_NAMES)
    assert constraints.dates == [datetime.date(2027, 1, 2)]
    assert notes == ["Jan 3 is a Sunday, not a Saturday. Did you mean Sunday, Jan 3, or Saturday, Jan 2?"]


def test_a_past_year_the_user_typed_is_kept():
    today = datetime.date(2026, 11, 29)
    patch = empty_patch(dates=[mention("2025-11-01", phrase="Nov 1 2025"), mention("2025-12-05", phrase="Dec 5, 2025")])
    constraints, notes = merge_patch(Constraints(), patch, today, COVERAGE, PLACE_NAMES)
    assert constraints.dates == []
    assert notes == ["Sat, Nov 1 has already passed.", "Fri, Dec 5 has already passed."]


def test_past_dates_and_dates_beyond_the_listings_are_dropped_with_a_note():
    patch = empty_patch(dates=[mention("2026-11-28"), mention("2026-12-30"), mention("2026-12-05")])
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.dates == [datetime.date(2026, 12, 5)]
    assert notes == ["Sat, Nov 28 has already passed.", "I only have listings through Sun, Dec 20, so I can't plan Wed, Dec 30."]


def test_a_window_that_ends_after_midnight_runs_into_the_next_day():
    window, notes = resolve_window(ClockWindow(start="20:00", end="01:30"))
    assert window == TimeWindow(start_min=1200, end_min=1530)
    assert notes == []


def test_a_window_under_an_hour_is_rejected():
    window, notes = resolve_window(ClockWindow(start="10:00", end="10:45"))
    assert window is None
    assert len(notes) == 1


def test_the_longest_place_name_in_the_text_wins():
    assert resolve_place("near Midtown South", PLACE_NAMES).neighborhood_id == "mn-05"
    assert resolve_place("I'm in Williamsburg!", PLACE_NAMES).neighborhood_id == "bk-01"
    assert resolve_place("Upper East", PLACE_NAMES).neighborhood_id == "mn-08"
    assert resolve_place("Astoria", PLACE_NAMES) is None


def test_venue_names_place_a_start_unless_they_are_ambiguous_or_a_single_common_word(tmp_path):
    connection, _ids = seeded_store(tmp_path / "store.db")
    add_landmark(connection, "The Museum of Modern Art (MoMA)", "mn-05")
    add_landmark(connection, "Whitney Museum of American Art", "mn-02")
    add_landmark(connection, "Grand Army Plaza", "mn-02")
    add_landmark(connection, "Grand Army Plaza", "mn-07")
    add_landmark(connection, "The Pool", "mn-07")
    add_landmark(connection, "Poster House (Museum)", "mn-04")
    add_landmark(connection, "Miniature World (Temporarily Closed)", "mn-05")
    add_landmark(connection, "Adventurer’s Park", "mn-04")
    add_landmark(connection, "Times Square", "mn-02")
    names = load_place_names(connection)
    assert resolve_place("from the Museum of Modern Art", names).neighborhood_id == "mn-05"
    assert resolve_place("Museum of Modern Art", names).neighborhood_id == "mn-05"
    assert resolve_place("MoMA", names).neighborhood_id == "mn-05"
    assert resolve_place("the Whitney", names).neighborhood_id == "mn-02"
    assert resolve_place("Adventurer's Park", names).neighborhood_id == "mn-04"
    assert resolve_place("Times Square", names).neighborhood_id == "mn-05"
    assert resolve_place("near Grand Army Plaza", names) is None
    assert resolve_place("by the pool", names) is None
    assert "museum" not in names
    assert "temporarily closed" not in names
    assert resolve_place("Miniature World", names).neighborhood_id == "mn-05"


def test_an_unplaceable_start_and_a_typo_budget_are_missing():
    patch = empty_patch(
        dates=[mention("2026-12-05")],
        window=ClockWindow(start="10:00", end="18:00"),
        start_location="Astoria",
        budget_usd=150000,
    )
    constraints, notes = merge_patch(Constraints(), patch, TODAY, COVERAGE, PLACE_NAMES)
    assert missing_fields(constraints) == ["start", "budget"]
    assert len(notes) == 2


def test_a_new_date_reuses_the_known_window_and_merges_discount_cards():
    known = Constraints(
        dates=[datetime.date(2026, 12, 5)],
        windows={datetime.date(2026, 12, 5): TimeWindow(start_min=600, end_min=1080)},
        eligibility=["student"],
    )
    patch = empty_patch(dates=[mention("2026-12-05"), mention("2026-12-06")], eligibility=[{"flag": "idnyc", "quote": "I have IDNYC"}])
    constraints, _notes = merge_patch(known, patch, TODAY, COVERAGE, PLACE_NAMES)
    assert constraints.windows[datetime.date(2026, 12, 6)] == TimeWindow(start_min=600, end_min=1080)
    assert constraints.eligibility == ["student", "idnyc"]


class PlannedDay:
    def __init__(self, plan_date):
        self.date = plan_date
        self.subtotal_cents = 0


class PlannedPlan:
    def __init__(self, dates):
        self.days = []
        for plan_date in dates:
            self.days.append(PlannedDay(plan_date))


def two_day_constraints(budget_cents):
    saturday = datetime.date(2026, 12, 5)
    sunday = datetime.date(2026, 12, 6)
    window = TimeWindow(start_min=600, end_min=1080)
    return Constraints(
        dates=[saturday, sunday],
        windows={saturday: window, sunday: window},
        start=StartPlace(text="Midtown", neighborhood_id="mn-05"),
        budget_cents=budget_cents,
    )


def test_only_new_dates_are_planned_when_nothing_else_changed():
    saturday = datetime.date(2026, 12, 5)
    plan = PlannedPlan([saturday])
    assert dates_to_plan(two_day_constraints(5000), two_day_constraints(5000), plan, None) == [datetime.date(2026, 12, 6)]


def test_a_changed_setting_replans_every_date():
    plan = PlannedPlan([datetime.date(2026, 12, 5), datetime.date(2026, 12, 6)])
    replanned = dates_to_plan(two_day_constraints(5000), two_day_constraints(3000), plan, None)
    assert replanned == [datetime.date(2026, 12, 5), datetime.date(2026, 12, 6)]


def test_a_change_to_one_date_replans_only_that_date():
    plan = PlannedPlan([datetime.date(2026, 12, 5), datetime.date(2026, 12, 6)])
    change = PlanChange(dates=["2026-12-06"], instruction="make Sunday cheaper")
    assert dates_to_plan(two_day_constraints(5000), two_day_constraints(5000), plan, change) == [datetime.date(2026, 12, 6)]


def test_other_dates_are_replanned_when_they_already_exceed_a_reduced_budget():
    before = two_day_constraints(5000)
    after = two_day_constraints(3000)
    plan = PlannedPlan(before.dates)
    plan.days[0].subtotal_cents = 3500
    change = PlanChange(dates=["2026-12-06"], instruction="Change only Sunday if possible")
    assert dates_to_plan(before, after, plan, change) == before.dates

    plan.days[0].subtotal_cents = 3000
    assert dates_to_plan(before, after, plan, change) == [before.dates[1]]
