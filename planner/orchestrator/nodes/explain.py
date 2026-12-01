import re

from langgraph.runtime import Runtime

from planner.models import ReplyText
from planner.orchestrator.checks import previous_reply, reply_problems
from planner.orchestrator.formatting import (
    clock_label,
    date_label,
    kind_text,
    money,
    plan_summary,
    selected_options,
)
from planner.orchestrator.prompts import explain_prompt
from planner.orchestrator.state import call_model


def day_sentence(day):
    if not day.slots:
        sentence = "Nothing fit on " + date_label(day.date)
        if day.relax:
            sentence = sentence + "; " + day.relax[0].detail
        return sentence + "."
    first = selected_options(day)[0]
    sentence = date_label(day.date) + " starts with " + first.title + " at " + clock_label(first.start_min)
    others = len(day.slots) - 1
    if others == 1:
        sentence = sentence + ", then one more stop"
    elif others > 1:
        sentence = sentence + ", then " + str(others) + " more stops"
    return sentence + "."


def changed_days(plan, changed_dates):
    days = []
    for day in plan.days:
        if day.date in changed_dates:
            days.append(day)
    return days


def budget_text(budget):
    if budget.terms is None:
        return None
    return budget.terms.text


def budget_news(plan, previous_plan):
    """What is new about the budget: its reading on the first plan or after a change, and its status when it needs a caveat or changed."""
    budget = plan.budget
    if budget.limit_cents is None:
        return {"reading": False, "status": False}
    if previous_plan is None:
        return {"reading": budget.terms is not None, "status": True}
    previous = previous_plan.budget
    reading = budget.terms is not None and budget_text(previous) != budget_text(budget)
    status = budget.status != "verified" or previous.status != budget.status
    return {"reading": reading, "status": status}


def status_sentence(budget):
    if budget.status == "over_limit":
        return "The plan comes to " + money(budget.total_cents) + ", " + money(budget.total_cents - budget.limit_cents) + " over your budget."
    if budget.status == "unverified":
        if budget.unknown_price_items == 1:
            return "One stop has no published price, so I can't confirm the plan fits your budget."
        return str(budget.unknown_price_items) + " stops have no published price, so I can't confirm the plan fits your budget."
    if budget.status == "estimated":
        return "Some prices are estimates, counted at the higher amount."
    return "Every stop has a published price, and the plan fits your budget."


def unpublished_sentence(count):
    if count == 1:
        return "One stop has no published price, so the total leaves it out."
    return str(count) + " stops have no published price, so the total leaves them out."


def template_reply(plan, previous_plan, changed_dates, notes, first_plan):
    sentences = list(notes)
    days = changed_days(plan, changed_dates)
    if not days:
        sentences.append("Nothing in your plan changed.")
    for day in days:
        sentences.append(day_sentence(day))
    budget = plan.budget
    news = budget_news(plan, previous_plan)
    if news["reading"]:
        sentences.append("I read your budget as " + budget.terms.text + ".")
    if news["status"]:
        sentences.append(status_sentence(budget))
    elif first_plan and budget.unknown_price_items:
        sentences.append(unpublished_sentence(budget.unknown_price_items))
    if first_plan:
        sentences.append("Tap any choice in the panel to switch it.")
    return " ".join(sentences)


def stops_of(day):
    stops = []
    for option in selected_options(day):
        stops.append((option.candidate_id, option.start_min, option.end_min))
    return stops


def dates_that_changed(plan, previous_plan, replanned_dates):
    """The replanned dates whose stops or times differ from before. Planning a date again can give back the same day."""
    if previous_plan is None:
        return list(replanned_dates)
    before = {}
    for day in previous_plan.days:
        before[day.date] = stops_of(day)
    changed = []
    for day in plan.days:
        if day.date in replanned_dates and before.get(day.date) != stops_of(day):
            changed.append(day.date)
    return changed


LETTERS = re.compile(r"[a-z]+")
FILLER_WORDS = {"and", "the", "for", "with", "from"}
MIN_SHARED_STEM = 5


def word_stem(word):
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]
    return word


def words_match(first, second):
    """The same word, a plural of it, or two forms sharing a long stem, such as "history" and "historic"."""
    first = word_stem(first)
    second = word_stem(second)
    if first == second:
        return True
    shared = 0
    while shared < len(first) and shared < len(second) and first[shared] == second[shared]:
        shared = shared + 1
    return shared >= MIN_SHARED_STEM


def meaningful_words(text):
    words = []
    for word in LETTERS.findall(text.lower()):
        if len(word) >= 3 and word not in FILLER_WORDS:
            words.append(word)
    return words


def names_interest(option, interest):
    stop_words = meaningful_words(option.title + " " + kind_text(option.category))
    for wanted in meaningful_words(interest):
        for word in stop_words:
            if words_match(wanted, word):
                return True
    return False


def interest_matches(plan, changed_dates, interests):
    """For each interest, the stops on the changed days whose title or kind names it, so the reply never has to guess
    whether the day suits what the user likes."""
    if not interests or not changed_dates:
        return None
    parts = []
    for interest in interests:
        titles = []
        for day in changed_days(plan, changed_dates):
            for option in selected_options(day):
                if names_interest(option, interest) and option.title not in titles:
                    titles.append(option.title)
        if titles:
            parts.append(interest + ": " + ", ".join(titles))
        else:
            parts.append(interest + ": none of them")
    return "; ".join(parts)


def selected_by_id(day):
    found = {}
    for option in selected_options(day):
        found[option.candidate_id] = option
    return found


def day_changes(day, previous_day):
    """How a replanned date differs from the plan before this message: the stops it gained and lost, the kept stops
    that start at a new time, and the kept stops that did not move."""
    label = date_label(day.date)
    if previous_day is None:
        return "planned " + label
    before = selected_by_id(previous_day)
    after = selected_by_id(day)
    added = []
    moved = []
    kept = []
    for candidate_id, option in after.items():
        old = before.get(candidate_id)
        if old is None:
            added.append(option.title)
        elif old.start_min != option.start_min:
            moved.append(option.title + " to " + clock_label(option.start_min))
        else:
            kept.append(option.title)
    removed = []
    for candidate_id, option in before.items():
        if candidate_id not in after:
            removed.append(option.title)
    parts = []
    for verb, titles in (("added", added), ("removed", removed), ("moved", moved), ("kept", kept)):
        if titles:
            parts.append(verb + " " + ", ".join(titles))
    return "on " + label + ": " + "; ".join(parts)


def previous_day_on(previous_plan, plan_date):
    if previous_plan is None:
        return None
    for day in previous_plan.days:
        if day.date == plan_date:
            return day
    return None


def changed_text(plan, changed_dates, previous_plan=None):
    if not changed_dates:
        return "nothing, the plan stayed as it was"
    changes = []
    unchanged = []
    for day in plan.days:
        if day.date in changed_dates:
            changes.append(day_changes(day, previous_day_on(previous_plan, day.date)))
        else:
            unchanged.append(date_label(day.date))
    text = "; ".join(changes)
    if unchanged:
        text = text + "; left " + ", ".join(unchanged) + " as they were"
    return text


def explain(state, runtime: Runtime):
    services = runtime.context
    plan = state["plan"]
    outcome = "valid_plan"
    if plan.status != "valid":
        outcome = "partial_plan"
    changed_dates = dates_that_changed(plan, state.get("previous_plan"), state.get("dates_to_plan", []))
    notes = state.get("notes", [])
    first_plan = not state["had_plan"]
    previous_plan = state.get("previous_plan")
    news = budget_news(plan, previous_plan)
    earlier_reply = previous_reply(state["history"])
    plan_text = plan_summary(plan, focus_dates=set(changed_dates))
    if notes:
        plan_text = plan_text + "\nNotes to pass on: " + " ".join(notes)
    context = {
        "first_plan": first_plan,
        "budget_reading": news["reading"],
        "budget_status": news["status"],
        "request": state["request"],
        "changed": changed_text(plan, changed_dates, previous_plan),
        "interests": ", ".join(state["constraints"].interests) or "nothing in particular",
        "interest_matches": interest_matches(plan, changed_dates, state["constraints"].interests),
        "previous_reply": earlier_reply or "(none, this is your first reply)",
        "plan_text": plan_text,
    }
    problems = []
    for attempt in range(2):
        prompt = explain_prompt(context, problems)
        result = call_model(services, "explain", "explain_plan", "Wrote the reply", prompt, ReplyText, "lite")
        if result is None:
            continue
        problems = reply_problems(result.reply, plan, state["constraints"], earlier_reply)
        if not problems:
            return {"outcome": outcome, "reply": result.reply.strip()}
        services.log.add("explain", "guardrail", "retry", "Rejected a reply that did not match the plan", {"problems": problems})
    services.log.add("explain", "code", "fallback", "Wrote the reply from a template")
    return {"outcome": outcome, "reply": template_reply(plan, previous_plan, changed_dates, notes, first_plan)}
