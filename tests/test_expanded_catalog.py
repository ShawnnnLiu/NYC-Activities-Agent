import datetime
from contextlib import closing

from eval.planner_challenges import challenge_cases
from eval.planner_fixture import FixtureModel
from planner import db
from planner.ingest import dumbo_events, petes_events
from planner.ingest.load import event_row, load_store, not_embedded_yet
from planner.ingest.prices import stated_free
from planner.memory.session import create_session
from planner.models import SearchEventsRequest, TimeWindow
from planner.orchestrator.constraints import with_explicit_budget_words
from planner.orchestrator.matching import ListedPlace, resolve_named_places
from planner.orchestrator.scheduler import fit_between
from planner.orchestrator.turn import run_turn
from planner.tools.price_items import price_items
from planner.tools.search_events import search_events
from tests.test_constraints import empty_patch
from tests.test_scheduler import candidate, day_context


def no_embeddings(_texts):
    raise ValueError("Test uses keyword retrieval")


def test_hard_cap_excludes_unknown_prices_and_recovers_explicit_shared_scope():
    extracted = with_explicit_budget_words(empty_patch(budget_usd=18), "Keep our shared cap at a hard $18.")
    assert extracted.budget_per_person is False
    assert extracted.strict_budget is True
    assert with_explicit_budget_words(empty_patch(strict_budget=False), "I have a hard total cap of $18.").strict_budget
    assert not with_explicit_budget_words(empty_patch(strict_budget=False), "I have no hard budget.").strict_budget
    context = day_context()
    unknown = candidate("evt:1", "fixed", 660, 720)
    assert fit_between(unknown, None, None, context) is not None
    context.require_price = True
    assert fit_between(unknown, None, None, context) is None


def test_dumbo_calendar_only_imports_dated_local_published_events():
    day = datetime.date(2026, 12, 12)
    base = {
        "id": 20, "title": "Holiday Flea Market", "status": "publish",
        "start_date": "2026-12-12 10:00:00", "end_date": "2026-12-12 17:00:00", "cost": "Free",
        "venue": {"venue": "DUMBO Archway", "address": "80 Pearl Street", "city": "Brooklyn, NY", "zip": "11201"},
        "url": "https://dumbo.nyc/event/market/",
    }
    payload = {"events": [base, {**base, "id": 21, "cost": "$40"},
                          {**base, "id": 22, "status": "draft"},
                          {**base, "id": 23, "url": "https://example.org/"},
                          {**base, "id": 24, "venue": {**base["venue"], "zip": "11215"}}]}
    free, paid = dumbo_events.extract(payload, "2026-12-06T10:00:00-05:00", day)
    assert free.category_hint == "market_food"
    assert free.details["free"]
    assert free.location_text == "DUMBO Archway, 80 Pearl Street, Brooklyn, NY 11201"
    assert not paid.details["free"]
    assert "$40" in paid.details["price_note"]


def test_williamsburg_show_cards_keep_the_venue_age_policy_and_ticket_uncertainty():
    day = datetime.date(2026, 12, 12)
    body = """
    <p>All shows are free and 21+ to attend (unless otherwise listed)</p>
    <div class="CalendarStyles__styledDate">December 12th (Saturday)</div>
    <div class="CalendarStyles__event"><h3 class="CalendarStyles__styledTitle">Stand-up Comedy</h3>
    <p class="CalendarStyles__styledContent">8:00pm</p></div>
    <div class="CalendarStyles__event"><h3 class="CalendarStyles__styledTitle">The Band</h3>
    <p class="CalendarStyles__styledContent">8:30pm</p><a href="https://example.org/">tickets</a></div>
    <div class="CalendarStyles__event"><h3 class="CalendarStyles__styledTitle">Closed - Private Party</h3>
    <p class="CalendarStyles__styledContent">9:30pm</p></div>
    <div class="CalendarStyles__event"><h3 class="CalendarStyles__styledTitle">The Quartet</h3>
    <p class="CalendarStyles__styledContent">11:30pm</p><p>Sold out</p></div>
    <div class="CalendarStyles__styledDate">December 13th (Sunday)</div>
    <div class="CalendarStyles__event"><h3 class="CalendarStyles__styledTitle">Different date</h3>
    <p class="CalendarStyles__styledContent">8:30pm</p></div>"""
    records = petes_events.extract(body, "2026-12-06T10:00:00-05:00", day)
    free, ticketed = (event_row(record, None, {301: "bk-01"}, not_embedded_yet()) for record in records)
    assert (free["category"], free["list_price_cents"], free["min_age"]) == ("comedy", 0, 21)
    assert free["end_min"] == 20 * 60 + 30 and free["end_estimated"]
    assert ticketed["list_price_cents"] is None
    name = "a show at Pete's Candy Store"
    assert resolve_named_places([name], [ListedPlace(records[0].title, " ".join(records[0].tags), False)])[name]


def test_catalog_prioritizes_local_coffee_and_prices_the_selected_drink_for_the_party(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", "2026-12-06")
    day = datetime.date(2026, 12, 12)
    with closing(db.connect(tmp_path / "catalog.db")) as connection:
        load_store(connection)
        request = SearchEventsRequest(date=day, window=TimeWindow(start_min=660, end_min=990),
                                      start_neighborhood_id="bk-01", interests=["coffee"])
        found = search_events(connection, request, embed_queries=no_embeddings)
        assert all(stop.neighborhood_id == "bk-01" for stop in found.candidates[:3])
        cafe = next(stop for stop in found.candidates if stop.title == "Cafe Landwer Williamsburg")
        assert cafe.address == "247 Metropolitan Ave, Brooklyn, NY 11211"
        price = price_items(connection, [cafe.candidate_id], day, [], 2)[cafe.candidate_id]
        assert price.status == "estimated"
        assert price.planning_cents == 872
        assert price.ticket_type == "cafe purchase"
        performance = connection.execute("SELECT drop_in FROM events WHERE source_event_id = 'saigon-dec12'").fetchone()
        assert performance["drop_in"] == 0


def test_listing_does_not_treat_conditional_or_negated_admission_as_free():
    for text in ("No free admission this evening.", "Free admission for kids.", "Free admission with paid admission."):
        assert stated_free(text) is None
    assert stated_free("Free admission for all visitors.")


def test_published_event_plan_keeps_organizer_times_and_ticket_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", "2026-12-06")
    cases = {case["id"]: case for case in challenge_cases()}
    with closing(db.connect(tmp_path / "catalog.db")) as connection:
        load_store(connection)
        for case_id in ("challenge-028", "challenge-029"):
            case = cases[case_id]
            label = "watch the holiday skaters or New York Belles at Domino Park" if case_id == "challenge-028" else case["must_include"]
            model = FixtureModel({**case, "must_include": label})
            message = case["turns"][0]
            if case_id == "challenge-028":
                message = message.replace("11:00", "12:40")
            model.next_message(message)
            result = run_turn(connection, create_session(connection), message, model, live=None,
                              embed_queries=no_embeddings, embed_documents=no_embeddings)
            day = result["plan"].days[0]
            stops = [option for slot in day.slots for option in slot.options if option.candidate_id == slot.selected]
            event = next(option for option in stops if case["must_include"] in option.title.casefold())
            assert event.price.planning_cents == 0
            assert event.address in result["reply"]
            if case_id == "challenge-028":
                assert (event.kind, event.start_min) == ("fixed", 13 * 60 + 30)
                assert "couldn't find" not in result["reply"]
                assert "separate ticket" in result["reply"]
                assert event.source_url == "https://www.dominopark.com/events/skate-with-santa-26"
            else:
                assert 18 * 60 <= event.start_min < event.end_min <= 21 * 60
                assert "free museum admission ticket is required" in result["reply"]
                assert event.source_url == "https://whitney.org/events/printmaking-workshop-dec2026"


def test_ticketed_event_absence_reports_unknown_price_or_sold_out(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", "2026-12-06")
    case = next(case for case in challenge_cases() if case["id"] == "challenge-009")
    case = {**case, "must_include": "saigon"}
    with closing(db.connect(tmp_path / "catalog.db")) as connection:
        load_store(connection)
        for day, hours, expected in ((12, "18:00 to 23:30", "couldn't confirm the price for Saigon"),
                                     (13, "13:00 to 19:00", "as sold out for Sun, Dec 13")):
            model = FixtureModel(case)
            message = f"On 2026-12-{day} from {hours}, start in DUMBO. Hard total cap of $65. Include Saigon."
            model.next_message(message)
            result = run_turn(connection, create_session(connection), message, model, live=None,
                              embed_queries=no_embeddings, embed_documents=no_embeddings)
            assert expected in result["reply"]
            for day_plan in result["plan"].days:
                assert all("Saigon" not in option.title for slot in day_plan.slots for option in slot.options)
