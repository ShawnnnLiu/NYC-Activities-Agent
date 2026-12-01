import datetime

from planner.models import Constraints, TimeWindow
from planner.orchestrator.checks import reply_problems
from planner.orchestrator.formatting import clock_label, plan_summary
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


def test_a_leave_time_given_as_a_stop_time_is_caught():
    plan = sample_plan()
    leave = clock_label(plan.days[0].legs[0].depart_min)
    reply = "Historic New York: Fire Watch Tower at " + leave + " is the one to see."
    assert reply_problems(reply, plan, constraints()) == ["the time " + leave + " is not when Historic New York: Fire Watch Tower starts or ends"]
    ending = clock_label(plan.days[0].legs[1].depart_min + plan.days[0].legs[1].minutes)
    reply = "Historic New York: Fire Watch Tower runs from 1:00 PM to " + ending + "."
    assert reply_problems(reply, plan, constraints()) == ["the time " + ending + " is not when Historic New York: Fire Watch Tower starts or ends"]


def test_a_stop_named_with_its_own_times_or_a_leave_time_for_it_passes():
    plan = sample_plan()
    leave = clock_label(plan.days[0].legs[0].depart_min)
    assert reply_problems("Historic New York: Fire Watch Tower runs from 1:00 PM to 3:00 PM.", plan, constraints()) == []
    assert reply_problems("Historic New York: Fire Watch Tower, which starts at 1 pm, is the one to see.", plan, constraints()) == []
    assert reply_problems("Head to Historic New York: Fire Watch Tower at " + leave + ".", plan, constraints()) == []
    assert reply_problems("Leave at " + leave + " for Historic New York: Fire Watch Tower.", plan, constraints()) == []
    assert reply_problems("Historic New York: Fire Watch Tower at 5th Avenue is the one to see.", plan, constraints()) == []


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


def test_an_unpublished_price_cannot_be_called_zero_dollars():
    problems = reply_problems("The fire watch tour is $0.", sample_plan(), constraints())
    assert problems == ["the amount $0 is not in the plan"]


def test_a_mostly_free_day_is_flagged_for_the_reply():
    summary = plan_summary(sample_plan())
    assert "mostly free: activities fill 2 of 11 free hours" in summary


def test_a_sentence_repeated_from_the_previous_reply_is_caught():
    earlier = "Saturday starts at 1:00 PM. Since only a couple of spots fit, you might widen your hours."
    reply = "Sunday is quieter. Since only a couple of spots fit, you might widen your hours."
    problems = reply_problems(reply, sample_plan(), constraints(), earlier)
    assert problems == ["it repeats this sentence from your previous reply: Since only a couple of spots fit, you might widen your hours."]


def test_a_reply_that_opens_with_the_same_words_is_caught():
    problems = reply_problems("Your day starts at 1:00 PM.", sample_plan(), constraints(), "Your day starts early.")
    assert problems == ["it opens with the same words as your previous reply"]


def test_a_title_cut_short_at_a_word_is_accepted_but_a_changed_word_is_not():
    plan = plan_with(candidate("Wreath Interpretations at the Arsenal Gallery", "fixed", 780, 900), [], budget_cents=6000)
    assert reply_problems("Start with Wreath Interpretations at 1:00 PM.", plan, constraints()) == []
    assert reply_problems("Start with Wreath Interpretations.", plan, constraints()) == []
    problems = reply_problems("Start with Wreath Interpretations at the Central Gallery.", plan, constraints())
    assert len(problems) == 1
    assert problems[0].startswith("\"Wreath Interpretations at the Central Gallery")


def test_the_plan_text_carries_travel_minutes():
    summary = plan_summary(sample_plan())
    assert "leaves the start point at" in summary
    assert "min by transit ($3)" in summary
    assert "heads back at 3:00 PM" in summary
