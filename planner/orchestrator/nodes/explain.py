
from langgraph.runtime import Runtime

from planner.ingest.load import ORGANIZER_EVENT_SOURCES
from planner.models import ReplyText
from planner.orchestrator.absences import interest_findings
from planner.orchestrator.checks import mentions_amount, previous_reply, reply_problems
from planner.orchestrator.formatting import (
    clock_label,
    date_label,
    money,
    plan_summary,
    price_text,
    selected_options,
    status_sentence,
    unpublished_sentence,
)
from planner.orchestrator.itinerary import PlanContext
from planner.orchestrator.matching import names_interest, wanted_words
from planner.orchestrator.prompts import explain_prompt
from planner.orchestrator.state import call_model

PANEL_TIP = "Tap any choice in the panel to switch it."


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
    if news["status"] and any(day.slots for day in plan.days):
        sentences.append(status_sentence(budget))
    elif first_plan and budget.unknown_price_items:
        sentences.append(unpublished_sentence(budget.unknown_price_items))
    return with_panel_tip(" ".join(sentences), first_plan)


def event_sentences(days, candidates):
    for day in days:
        published_ids = {candidate.candidate_id for candidate in candidates.get(day.date.isoformat(), [])
                         if candidate.candidate_id.startswith("evt:") and candidate.source in ORGANIZER_EVENT_SOURCES}
        for option in selected_options(day):
            if option.candidate_id not in published_ids:
                continue
            when = "starts at " if option.kind == "fixed" else "is planned for "
            place = option.address or option.neighborhood
            yield f"{option.title} {when}{clock_label(option.start_min)} on {date_label(day.date)} at {place}."
            price = price_text(option.price)
            yield f"Admission is {price}." if price != "price not published" else "I couldn't confirm the admission price."
            if option.price.note:
                yield option.price.note.rstrip(".") + "."


def with_panel_tip(reply, first_plan):
    """The first plan's reply ends with how to switch a choice, in fixed words the app can recognize."""
    if not first_plan:
        return reply
    return reply + " " + PANEL_TIP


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


def stops_named(plan, changed_dates, interest):
    titles = []
    for day in changed_days(plan, changed_dates):
        for option in selected_options(day):
            if names_interest(option, interest) and option.title not in titles:
                titles.append(option.title)
    return titles


def interest_matches(plan, changed_dates, interests, findings=None):
    """For each interest, the stops on the changed days that serve it, or the reason none does when code found one,
    so the reply never has to guess whether the day suits what the user likes or why it does not."""
    if not interests or not changed_dates:
        return None
    findings = findings or {}
    parts = []
    for interest in interests:
        titles = stops_named(plan, changed_dates, interest)
        finding = findings.get(interest)
        if not titles and finding is not None:
            titles = finding.stops
        if titles:
            parts.append(interest + ": " + ", ".join(titles))
        elif finding is not None and finding.reason is not None:
            parts.append(interest + ": none of them, because " + finding.reason.rstrip("."))
        else:
            parts.append(interest + ": none of them")
    return "; ".join(parts)


def interests_to_report(constraints):
    """The interests, leaving out any that is also a place the user insisted on, since a note covers those."""
    insisted = []
    for name in constraints.must_do:
        insisted.append(wanted_words(name))
    interests = []
    for interest in constraints.interests:
        if wanted_words(interest) not in insisted:
            interests.append(interest)
    return interests


def unmatched_interests(plan, changed_dates, interests):
    unmatched = []
    for interest in interests:
        if not stops_named(plan, changed_dates, interest):
            unmatched.append(interest)
    return unmatched


def interest_facts(services, state, plan, changed_dates):
    interests = interests_to_report(state["constraints"])
    if not interests or not changed_dates:
        return None
    unmatched = unmatched_interests(plan, changed_dates, interests)
    findings = {}
    if unmatched:
        context = PlanContext(constraints=state["constraints"], candidates=state["candidates"], travel=services.travel)
        findings = interest_findings(services, state, plan, changed_dates, unmatched, context)
    return interest_matches(plan, changed_dates, interests, findings)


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


def budget_reading_problems(reply, budget, news, first_plan):
    """When a change gives the budget a new reading, the reply has to give its amount, so a misread budget is visible
    in the chat and not only in the panel."""
    if first_plan or not news["reading"] or budget.terms is None:
        return []
    for cents in (budget.terms.amount_cents, budget.limit_cents):
        if cents is not None and mentions_amount(reply, cents):
            return []
    return ["say the budget amount, " + money(budget.limit_cents) + ", when you say how you read the budget"]


def budget_status_fact(plan, news):
    if not news["status"]:
        return None
    return status_sentence(plan.budget)


def unpriced_fact(plan, first_plan):
    """On a first plan with no limit, that the total leaves out the stops with no published price, and only when there are some."""
    budget = plan.budget
    if not first_plan or budget.limit_cents is not None or not budget.unknown_price_items:
        return None
    return unpublished_sentence(budget.unknown_price_items)


def candidate_titles(candidates_by_date):
    titles = []
    if not candidates_by_date:
        return titles
    for candidates in candidates_by_date.values():
        for candidate in candidates:
            if candidate.title not in titles:
                titles.append(candidate.title)
    return titles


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
    events = list(event_sentences(changed_days(plan, changed_dates), state.get("candidates") or {}))
    if events:
        services.log.add("explain", "code", "ok", "Wrote the reply from the selected event facts")
        return {"outcome": outcome, "reply": template_reply(plan, previous_plan, changed_dates, [*notes, *events], first_plan)}
    news = budget_news(plan, previous_plan)
    earlier_reply = previous_reply(state["history"])
    plan_text = plan_summary(plan, focus_dates=set(changed_dates))
    if notes:
        plan_text = plan_text + "\nNotes to pass on: " + " ".join(notes)
    context = {
        "first_plan": first_plan,
        "budget_reading": news["reading"],
        "budget_status": budget_status_fact(plan, news),
        "unpriced_stops": plan.budget.unknown_price_items,
        "unpriced_fact": unpriced_fact(plan, first_plan),
        "request": state["request"],
        "changed": changed_text(plan, changed_dates, previous_plan),
        "interests": ", ".join(state["constraints"].interests) or "nothing in particular",
        "interest_matches": interest_facts(services, state, plan, changed_dates),
        "previous_reply": earlier_reply or "(none, this is your first reply)",
        "plan_text": plan_text,
    }
    interest_text = context["interest_matches"] or ""
    told = " ".join([state["request"], context["changed"], plan_text, interest_text])
    changes = " ".join([context["changed"]] + list(notes))
    facts = " ".join(list(notes) + [interest_text])
    other_titles = candidate_titles(state.get("candidates"))
    problems = []
    for attempt in range(2):
        prompt = explain_prompt(context, problems)
        result = call_model(services, "explain", "explain_plan", "Wrote the reply", prompt, ReplyText, "lite")
        if result is None:
            continue
        reply = with_panel_tip(result.reply.strip(), first_plan)
        problems = reply_problems(reply, plan, state["constraints"], earlier_reply, other_titles, told, changes, facts)
        problems.extend(budget_reading_problems(reply, plan.budget, news, first_plan))
        if not problems:
            return {"outcome": outcome, "reply": reply}
        services.log.add("explain", "guardrail", "retry", "Rejected a reply that did not match the plan", {"problems": problems})
    services.log.add("explain", "code", "fallback", "Wrote the reply from a template")
    return {"outcome": outcome, "reply": template_reply(plan, previous_plan, changed_dates, notes, first_plan)}
