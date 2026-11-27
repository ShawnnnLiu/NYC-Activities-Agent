import datetime
import time

from planner.memory.knowledge import load_neighborhoods
from planner.memory.session import load_session, new_id, save_swap
from planner.models import Slot
from planner.orchestrator.formatting import date_label
from planner.orchestrator.itinerary import PlanContext, refresh_plan
from planner.orchestrator.plan_updates import day_on
from planner.orchestrator.state import EventLog
from planner.tools.get_travel import Travel


class SwapRejected(Exception):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def find_slot(day, slot_id):
    for index, slot in enumerate(day.slots):
        if slot.slot_id == slot_id:
            return index, slot
    raise SwapRejected(422, "That slot is not in the plan.")


def find_option(slot, candidate_id):
    for option in slot.options:
        if option.candidate_id == candidate_id:
            return option
    raise SwapRejected(422, "That option is not one of this slot's choices.")


def with_selection(plan, plan_date, slot_index, option):
    days = []
    for day in plan.days:
        if day.date != plan_date:
            days.append(day)
            continue
        slots = list(day.slots)
        old_slot = slots[slot_index]
        options = []
        for existing in old_slot.options:
            if existing.candidate_id == option.candidate_id:
                options.append(option)
            else:
                options.append(existing)
        slots[slot_index] = Slot(slot_id=old_slot.slot_id, box=old_slot.box, selected=option.candidate_id, options=options)
        days.append(day.model_copy(update={"slots": slots}))
    return plan.model_copy(update={"days": days})


def apply_swap(connection, session_id, plan_date, slot_id, candidate_id, plan_version):
    started = time.perf_counter()
    session = load_session(connection, session_id)
    plan = session["plan"]
    if plan is None or plan.version != plan_version:
        raise SwapRejected(409, "The plan changed since it was loaded.")
    day = day_on(plan, plan_date)
    if day is None:
        raise SwapRejected(422, "That date is not in the plan.")
    slot_index, slot = find_slot(day, slot_id)
    if slot.selected == candidate_id:
        return plan
    travel = Travel(connection, load_neighborhoods(connection))
    context = PlanContext(constraints=session["constraints"], candidates=session["candidates"], travel=travel)
    fresh = refresh_plan(plan, context, plan.version)
    fresh_slot = find_slot(day_on(fresh, plan_date), slot_id)[1]
    option = find_option(fresh_slot, candidate_id)
    if not option.swap_safe:
        raise SwapRejected(422, "That option no longer fits the schedule or the budget.")
    swapped = refresh_plan(with_selection(fresh, plan_date, slot_index, option), context, plan.version + 1)
    limit_cents = swapped.budget.limit_cents
    if limit_cents is not None and swapped.budget.total_cents > limit_cents:
        raise SwapRejected(422, "That option would put the plan over budget.")
    for day in swapped.days:
        if day.limit_cents is not None and day.subtotal_cents > day.limit_cents:
            raise SwapRejected(422, "That option would put " + date_label(day.date) + " over its daily budget.")
    if limit_cents is not None and swapped.budget.unknown_price_items:
        raise SwapRejected(422, "That option has no published price, so it can't be counted against your budget.")
    log = EventLog(new_id("w"))
    event = log.add(
        "swap",
        "code",
        "ok",
        "Switched to " + option.title + " on " + date_label(plan_date),
        {"date": plan_date.isoformat(), "slot_id": slot_id, "from": slot.selected, "to": candidate_id},
        started=started,
    )
    swap = {"date": plan_date.isoformat(), "slot_id": slot_id, "from_candidate": slot.selected, "to_candidate": candidate_id}
    save_swap(connection, session_id, swapped, event, swap)
    return swapped


def parse_date(text):
    try:
        return datetime.date.fromisoformat(text)
    except ValueError as error:
        raise SwapRejected(422, "That date is not valid.") from error
