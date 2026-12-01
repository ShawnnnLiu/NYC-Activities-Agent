from planner.models import BudgetTerms, Constraints
from planner.orchestrator.checks import reply_problems
from planner.orchestrator.formatting import plan_summary
from planner.orchestrator.nodes.explain import (
    budget_news,
    day_changes,
    interest_matches,
    template_reply,
)
from tests.test_scheduler import candidate, plan_from, plan_with


def terms(text, limit_cents):
    return BudgetTerms(amount_cents=limit_cents, limit_cents=limit_cents, text=text)


def with_budget(**values):
    plan = plan_with(candidate("evt:1", "fixed", 660, 720), [], budget_cents=6000)
    return plan.model_copy(update={"budget": plan.budget.model_copy(update=values)})


def test_the_first_plan_gives_the_budget_reading_and_status():
    plan = with_budget(limit_cents=6000, terms=terms("$60 for you", 6000), status="verified")
    assert budget_news(plan, None) == {"reading": True, "status": True}


def test_a_later_plan_with_the_same_verified_budget_says_nothing_about_it():
    plan = with_budget(limit_cents=6000, terms=terms("$60 for you", 6000), status="verified")
    assert budget_news(plan, plan) == {"reading": False, "status": False}


def test_an_unverified_budget_is_flagged_on_every_plan():
    plan = with_budget(limit_cents=6000, terms=terms("$60 for you", 6000), status="unverified", unknown_price_items=2)
    assert budget_news(plan, plan) == {"reading": False, "status": True}


def test_a_changed_budget_is_read_back_with_its_new_status():
    previous = with_budget(limit_cents=6000, terms=terms("$60 for you", 6000), status="unverified", unknown_price_items=1)
    plan = with_budget(limit_cents=10000, terms=terms("$100 for you", 10000), status="verified")
    assert budget_news(plan, previous) == {"reading": True, "status": True}


def test_a_plan_without_a_limit_has_no_budget_news():
    plan = with_budget(limit_cents=None, terms=None, status="no_limit")
    assert budget_news(plan, None) == {"reading": False, "status": False}


def test_the_template_reply_says_an_unverified_plan_cannot_be_confirmed_without_repeating_the_panel_hint():
    plan = with_budget(limit_cents=6000, terms=terms("$60 for you", 6000), status="unverified", unknown_price_items=1)
    reply = template_reply(plan, plan, [plan.days[0].date], [], False)
    assert "One stop has no published price, so I can't confirm the plan fits your budget." in reply
    assert "I read your budget" not in reply
    assert "panel" not in reply


def test_the_first_template_reply_reads_the_budget_back_and_points_to_the_panel():
    plan = with_budget(limit_cents=6000, terms=terms("$60 for you", 6000), status="verified")
    reply = template_reply(plan, None, [plan.days[0].date], [], True)
    assert "I read your budget as $60 for you." in reply
    assert "Every stop has a published price, and the plan fits your budget." in reply
    assert "Tap any choice in the panel to switch it." in reply


def test_without_a_limit_the_first_reply_says_the_total_leaves_out_unpublished_stops():
    plan = with_budget(limit_cents=None, terms=None, status="no_limit", unknown_price_items=2)
    reply = template_reply(plan, None, [plan.days[0].date], [], True)
    assert "2 stops have no published price, so the total leaves them out." in reply
    assert "transit fares" not in reply


def test_an_over_limit_plan_says_by_how_much_on_every_plan():
    plan = with_budget(limit_cents=6000, terms=terms("$60 for you", 6000), status="over_limit", total_cents=7500, remaining_cents=-1500)
    assert budget_news(plan, plan) == {"reading": False, "status": True}
    reply = template_reply(plan, plan, [plan.days[0].date], [], False)
    assert "The plan comes to $75, $15 over your budget." in reply
    assert reply_problems(reply, plan, Constraints(budget_cents=6000)) == []
    assert "-15" not in plan_summary(plan)


def test_a_replanned_day_names_what_it_gained_lost_moved_and_kept():
    museum = candidate("ven:1", "open", 600, 1080, duration_min=120, title="Big Museum")
    show = candidate("evt:1", "fixed", 640, 700, title="Morning Show")
    talk = candidate("evt:2", "fixed", 960, 1020, title="Evening Talk")
    walk = candidate("evt:3", "fixed", 1080, 1140, title="Night Walk")
    before = plan_from([museum, talk, walk], [[], [], []], 6000).days[0]
    after = plan_from([show, museum, walk], [[], [], []], 6000).days[0]
    assert day_changes(after, before) == "on Sat, Dec 5: added Morning Show; removed Evening Talk; moved Big Museum to 12:00 PM; kept Night Walk"


def test_each_interest_lists_the_stops_whose_title_or_kind_names_it():
    jazz = candidate("evt:1", "fixed", 660, 750, title="Jazz Brunch", category="music")
    market = candidate("evt:2", "fixed", 840, 900, title="Union Square Greenmarket", category="market_food")
    tower = candidate("evt:3", "fixed", 960, 1020, title="Historic New York: Fire Watch Tower", category="tour_talk")
    plan = plan_from([jazz, market, tower], [[], [], []], 6000)
    changed = [plan.days[0].date]
    matches = interest_matches(plan, changed, ["live music", "markets", "history", "food and drink", "dance"])
    assert matches == "live music: Jazz Brunch; markets: Union Square Greenmarket; history: Historic New York: Fire Watch Tower; food and drink: Union Square Greenmarket; dance: none of them"
    assert interest_matches(plan, [], ["music"]) is None
    assert interest_matches(plan, changed, []) is None
