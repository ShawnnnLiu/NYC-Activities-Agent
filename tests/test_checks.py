import datetime

from planner.models import Constraints, TimeWindow
from planner.orchestrator.checks import reply_problems
from planner.orchestrator.formatting import clock_label, plan_summary
from planner.tools.price_items import list_price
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


def test_a_reply_naming_a_listing_left_out_of_the_plan_is_caught():
    reply = "Historic New York: Fire Watch Tower starts the day, and Museum of Arts and Design is nearby."
    problems = reply_problems(reply, sample_plan(), constraints(), other_titles=["Museum of Arts and Design"], told="planned Sat, Dec 5")
    assert problems == ["it names Museum of Arts and Design, which is not in the plan"]


def test_a_listing_outside_the_plan_may_be_named_when_the_model_was_told_about_it():
    reply = "Museum of Arts and Design did not fit the budget, so the day starts with Historic New York: Fire Watch Tower."
    told = "Notes to pass on: Museum of Arts and Design did not fit the budget with the rest of the day."
    assert reply_problems(reply, sample_plan(), constraints(), other_titles=["Museum of Arts and Design"], told=told) == []
    told = "Historic New York: Fire Watch Tower, Central Park, kind tour"
    assert reply_problems("Historic New York: Fire Watch Tower is by Central Park.", sample_plan(), constraints(), other_titles=["Central Park"], told=told) == []


def test_a_listing_whose_title_sits_inside_a_plan_title_is_not_flagged():
    reply = "Historic New York: Fire Watch Tower runs 1:00 PM to 3:00 PM."
    assert reply_problems(reply, sample_plan(), constraints(), other_titles=["Fire Watch Tower"], told="planned Sat, Dec 5") == []


def test_a_swap_the_changes_do_not_show_is_caught():
    expected = ["it says a stop was swapped or replaced, but nothing in the plan was"]
    for reply in ("I swapped in Historic New York: Fire Watch Tower.", "I chose Historic New York: Fire Watch Tower over a pricier pick."):
        assert reply_problems(reply, sample_plan(), constraints(), changes="planned Sat, Dec 5") == expected
    changes = "on Sat, Dec 5: added Historic New York: Fire Watch Tower; removed Historic New York: Gravesend"
    assert reply_problems("I swapped in Historic New York: Fire Watch Tower.", sample_plan(), constraints(), changes=changes) == []
    assert reply_problems("Tap any choice in the panel to swap it.", sample_plan(), constraints(), changes="planned Sat, Dec 5") == []


def test_an_amount_written_in_words_is_caught():
    for reply in ("The plan fits your limit at sixty dollars.", "You have seventy-eight dollars left."):
        assert "write amounts with a $ and digits, as the plan does" in reply_problems(reply, sample_plan(), constraints())
    assert reply_problems("It's a good day for two people at $60.", sample_plan(), constraints()) == []


def priced_plan():
    price = list_price(1500, False, "https://example.org", datetime.date(2026, 11, 24), None)
    show = candidate("Historic New York: Fire Watch Tower", "fixed", 780, 900, price=price)
    return plan_with(show, [], budget_cents=6000)


def test_a_claim_of_unpriced_stops_on_an_all_priced_plan_is_caught_however_it_is_worded():
    expected = "it says a stop has no published price, but every stop in the plan has one"
    assert priced_plan().budget.unknown_price_items == 0
    claims = [
        "The total leaves out stops without a listed price.",
        "The total leaves out stops without a published price.",
        "Two stops are unpriced.",
        "A few stops lack published prices.",
        "Some places don't have a listed price.",
        "One stop has no published price, so the total leaves it out.",
    ]
    for reply in claims:
        assert expected in reply_problems(reply, priced_plan(), constraints())
    assert reply_problems("Every stop has a published price, and the plan fits your $60 budget.", priced_plan(), constraints()) == []


def test_a_claim_of_no_budget_limit_is_caught_when_there_is_one():
    expected = "it says there is no budget limit, but the plan has a $60 limit"
    claims = [
        "Since there is no budget limit, the total leaves that stop out.",
        "You didn't set a budget, so everything is counted.",
        "With no spending limit, the day is wide open.",
    ]
    for reply in claims:
        assert expected in reply_problems(reply, sample_plan(), constraints())
    assert reply_problems("Historic New York: Fire Watch Tower fits your $60 limit with no limit on time there.", sample_plan(), constraints()) == []


def test_a_swap_is_allowed_when_a_note_says_what_was_chosen_instead():
    changes = "planned Sat, Dec 5 Museum of Arts and Design costs $40 for 2 people, so I chose Historic New York: Fire Watch Tower instead."
    reply = "Museum of Arts and Design costs too much, so I swapped it for Historic New York: Fire Watch Tower."
    assert reply_problems(reply, sample_plan(), constraints(), changes=changes) == []


def test_characters_from_another_script_are_caught():
    reply = "Historic New York: Fire Watch Tower和Gravesend runs 1:00 PM to 3:00 PM."
    assert "it has characters that are not in the plan: 和" in reply_problems(reply, sample_plan(), constraints())
    assert reply_problems("Historic New York: Fire Watch Tower runs 1:00 PM to 3:00 PM.", sample_plan(), constraints()) == []


def test_a_hyphenated_amount_in_words_is_caught():
    assert "write amounts with a $ and digits, as the plan does" in reply_problems("I read your sixty-dollar budget.", sample_plan(), constraints())


def test_a_title_cut_short_before_a_comma_is_not_flagged():
    museum = candidate("National Museum of the American Indian, New York", "fixed", 780, 900)
    plan = plan_with(museum, [], budget_cents=6000)
    assert reply_problems("Start at National Museum of the American Indian. It runs 1:00 PM to 3:00 PM.", plan, constraints()) == []
    assert reply_problems("Start at National Museum of the American Indian, New York at 1:00 PM.", plan, constraints()) == []
    flagged = reply_problems("Start at National Museum of the American Indians at 1:00 PM.", plan, constraints())
    assert len(flagged) == 1
