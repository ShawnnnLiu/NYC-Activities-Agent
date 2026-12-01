from langgraph.runtime import Runtime

from planner.models import SelectionResult
from planner.orchestrator.formatting import candidate_row, category_list, date_label
from planner.orchestrator.itinerary import PlanContext
from planner.orchestrator.plan_updates import (
    chosen_on_other_dates,
    day_on,
    selected_titles,
)
from planner.orchestrator.prompts import select_prompt
from planner.orchestrator.selection import check_selection, greedy_selection, stop_limit
from planner.orchestrator.state import call_model

NO_VALID_PICK = "none of the picked ids are in the candidate list"


def titles_on_other_dates(state, plan_date):
    titles = []
    for _candidate_id, title in chosen_on_other_dates(state, plan_date):
        if title not in titles:
            titles.append(title)
    return titles


def current_picks(state, plan_date):
    if not state.get("instruction"):
        return []
    previous_day = day_on(state.get("previous_plan"), plan_date)
    if previous_day is None:
        return []
    return selected_titles(previous_day)


def preferred_text(constraints):
    if not constraints.prefer_categories:
        return None
    return category_list(constraints.prefer_categories)


def model_selection(state, services, plan_date, candidates, slot_limit):
    rows = []
    candidates_by_id = {}
    for candidate in candidates:
        rows.append(candidate_row(candidate))
        candidates_by_id[candidate.candidate_id] = candidate
    problem = None
    for attempt in range(2):
        prompt = select_prompt(
            plan_date,
            state["constraints"].windows[plan_date],
            rows,
            slot_limit,
            state["day_target"],
            state["constraints"].interests,
            preferred_text(state["constraints"]),
            titles_on_other_dates(state, plan_date),
            state.get("instruction"),
            current_picks(state, plan_date),
            problem,
        )
        label = "Chose activities for " + date_label(plan_date)
        result = call_model(services, "select_into_slots", "select_slots", label, prompt, SelectionResult, "main")
        if result is None:
            continue
        picks, alternatives = check_selection(result, candidates_by_id, slot_limit)
        if picks:
            return picks, alternatives
        problem = NO_VALID_PICK
    return None, None


def kept_selection(previous_day, candidates):
    """The current picks that are still available, with their times, and the ones that are gone."""
    available = set()
    for candidate in candidates:
        available.add(candidate.candidate_id)
    picks = []
    gone = []
    alternatives = {}
    times = {}
    categories = {}
    for slot in previous_day.slots:
        still_listed = []
        for option in slot.options:
            if option.candidate_id == slot.selected:
                times[slot.selected] = (option.start_min, option.end_min)
                categories[slot.selected] = option.category
            elif option.candidate_id in available:
                still_listed.append(option.candidate_id)
        alternatives[slot.selected] = still_listed
        if slot.selected in available:
            picks.append(slot.selected)
        else:
            gone.append(slot.selected)
    return {"picks": picks, "alternatives": alternatives, "source": "kept", "gone": gone, "times": times, "categories": categories}


def select_into_slots(state, runtime: Runtime):
    services = runtime.context
    plan_date = state["dates_to_plan"][state["date_index"]]
    candidates = state["candidates"][plan_date.isoformat()]
    if plan_date in state.get("recheck_dates", []):
        selection = kept_selection(day_on(state["previous_plan"], plan_date), candidates)
        detail = {"kept": len(selection["picks"]), "gone": len(selection["gone"])}
        services.log.add("select_into_slots", "code", "ok", "Kept the current picks for " + date_label(plan_date), detail)
        return {"selection": selection}
    constraints = state["constraints"]
    slot_limit = stop_limit(constraints.pace, constraints.windows[plan_date])
    picks, alternatives = model_selection(state, services, plan_date, candidates, slot_limit)
    source = "model"
    if picks is None:
        context = PlanContext(constraints=state["constraints"], candidates=state["candidates"], travel=services.travel)
        picks = greedy_selection(candidates, slot_limit, state["day_cap"], context.day_context(plan_date))
        alternatives = {}
        source = "greedy"
        services.log.add("select_into_slots", "code", "fallback", "Picked activities by score because the model could not", {"picks": len(picks)})
    return {"selection": {"picks": picks, "alternatives": alternatives, "source": source}}
