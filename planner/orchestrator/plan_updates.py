def with_day(plan, new_day):
    days = []
    for day in plan.days:
        if day.date != new_day.date:
            days.append(day)
    days.append(new_day)
    days.sort(key=day_date)
    return plan.model_copy(update={"days": days})


def day_date(day):
    return day.date


def selected_titles(day):
    titles = []
    for slot in day.slots:
        for option in slot.options:
            if option.candidate_id == slot.selected:
                titles.append(option.title)
    return titles


def day_on(plan, plan_date):
    if plan is None:
        return None
    for day in plan.days:
        if day.date == plan_date:
            return day
    return None


def picks_in_turn(state, iso):
    entry = (state.get("day_options") or {})[iso]
    by_id = {}
    for candidate in state["candidates"][iso]:
        by_id[candidate.candidate_id] = candidate
    picks = []
    for candidate_id in entry["picks"]:
        if candidate_id in by_id:
            picks.append((candidate_id, by_id[candidate_id].title))
    return picks


def chosen_on_other_dates(state, plan_date):
    chosen = []
    for day in state["plan"].days:
        if day.date == plan_date:
            continue
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == slot.selected:
                    chosen.append((option.candidate_id, option.title))
    for iso in state.get("day_options") or {}:
        if iso != plan_date.isoformat():
            chosen.extend(picks_in_turn(state, iso))
    return chosen
