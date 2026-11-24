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
