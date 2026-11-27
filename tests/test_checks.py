import datetime

from planner.models import Constraints, TimeWindow
from planner.orchestrator.checks import reply_problems
from tests.test_scheduler import candidate, plan_with

SATURDAY = datetime.date(2026, 12, 5)


def sample_plan():
    show = candidate("Historic New York: Fire Watch Tower", "fixed", 780, 900)
    other = candidate("Historic New York: Gravesend", "fixed", 780, 870)
    return plan_with(show, [other], budget_cents=6000)


def constraints():
    return Constraints(dates=[SATURDAY], windows={SATURDAY: TimeWindow(start_min=600, end_min=1260)}, budget_cents=6000)


def test_a_reply_that_matches_the_plan_passes():
    reply = "Historic New York: Fire Watch Tower runs 1:00 PM to 3:00 PM. Fares come to $6 of your $60 budget."
    assert reply_problems(reply, sample_plan(), constraints()) == []


def test_invented_amounts_and_times_are_caught():
    reply = "It starts at 2:15 pm and costs $12."
    problems = reply_problems(reply, sample_plan(), constraints())
    assert problems == ["the amount $12 is not in the plan", "the time 2:15 pm is not in the plan"]


def test_a_time_without_am_or_pm_matches_either_half_of_the_day():
    assert reply_problems("Leave at 10:00 and be back by 9:00.", sample_plan(), constraints()) == []


def test_a_misspelled_title_is_caught_even_when_another_title_shares_its_start():
    reply = "Start with Historic New York: Fire Watch Trust."
    problems = reply_problems(reply, sample_plan(), constraints())
    assert len(problems) == 1
    assert problems[0].startswith("\"Historic New York: Fire Watch Trust")


def test_a_booking_claim_is_caught():
    problems = reply_problems("I booked the tour for you.", sample_plan(), constraints())
    assert problems == ["it claims something was booked or bought"]


def test_calling_a_priced_stop_unpublished_is_caught():
    from planner.tools.price_items import list_price

    free_show = candidate("Free Show", "fixed", 780, 900, price=list_price(0, False, "https://example.org", SATURDAY, None))
    plan = plan_with(free_show, [], budget_cents=6000)
    problems = reply_problems("Free Show has no published price.", plan, constraints())
    assert problems == ["it says a stop has no published price, but every stop in the plan has one"]
