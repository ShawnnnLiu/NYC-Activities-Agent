from dataclasses import dataclass

from planner.budget import (
    budget_status,
    budget_terms,
    caps_for,
    is_estimate,
    is_unresolved,
    meals_cents,
)
from planner.models import Budget, Day, OptionDelta, Plan, Slot, SlotOption, TimeWindow
from planner.orchestrator.formatting import activity_key, clock_label, date_label
from planner.orchestrator.plan_updates import day_on
from planner.orchestrator.scheduler import (
    DayContext,
    admission_cents,
    day_cost_cents,
    day_legs,
    fit_between,
    leg_into,
    leg_out_of,
    placed_at,
)
from planner.tools.get_travel import BASE_FARE_CENTS


def fares_out_of_reach(constraints):
    trip_cap, day_cap = caps_for(constraints, len(constraints.dates))
    round_trip = 2 * BASE_FARE_CENTS * constraints.party_size
    if day_cap is not None and day_cap < round_trip:
        return True
    return trip_cap is not None and trip_cap < round_trip * max(1, len(constraints.dates))


@dataclass
class PlanContext:
    constraints: object
    candidates: dict
    travel: object

    def terms(self):
        return budget_terms(self.constraints)

    def caps(self, planned_dates):
        return caps_for(self.constraints, planned_dates)

    def day_context(self, plan_date):
        travel = self.travel
        if hasattr(travel, "with_walk_limit"):
            travel = travel.with_walk_limit(self.constraints.max_walk_min, fares_out_of_reach(self.constraints))
        return DayContext(
            window=self.constraints.windows[plan_date],
            start_neighborhood_id=self.constraints.start.neighborhood_id,
            travel=travel,
            party_size=self.constraints.party_size,
            require_price=self.constraints.budget_cents == 0 or self.constraints.strict_budget,
        )

    def candidate(self, plan_date, candidate_id):
        for candidate in self.candidates[plan_date.isoformat()]:
            if candidate.candidate_id == candidate_id:
                return candidate
        raise KeyError(candidate_id)


def selected_option(slot):
    for option in slot.options:
        if option.candidate_id == slot.selected:
            return option
    raise KeyError(slot.selected)


def timeline_of(day, context):
    timeline = []
    for slot in day.slots:
        option = selected_option(slot)
        candidate = context.candidate(day.date, slot.selected)
        timeline.append(placed_at(candidate, option.start_min, option.end_min))
    return timeline


def slot_neighbors(timeline, index):
    previous = None
    if index > 0:
        previous = timeline[index - 1]
    following = None
    if index + 1 < len(timeline):
        following = timeline[index + 1]
    return previous, following


def slot_box(timeline, index, day_context):
    previous, following = slot_neighbors(timeline, index)
    start_min = day_context.window.start_min
    if previous is not None:
        start_min = previous.end_min
    end_min = day_context.window.end_min
    if following is not None:
        end_min = following.start_min
    return TimeWindow(start_min=start_min, end_min=end_min)


def price_difference(candidate, current):
    if is_unresolved(candidate.price) or is_unresolved(current.price):
        return None
    return admission_cents(candidate) - admission_cents(current)


def option_from(candidate, start_min, end_min, swap_safe, blocked_by, over_budget_cents, delta):
    return SlotOption(
        candidate_id=candidate.candidate_id,
        title=candidate.title,
        kind=candidate.kind,
        category=candidate.category,
        neighborhood=candidate.neighborhood,
        address=candidate.address,
        start_min=start_min,
        end_min=end_min,
        price=candidate.price,
        swap_safe=swap_safe,
        blocked_by=blocked_by,
        over_budget_cents=over_budget_cents,
        delta=delta,
        image_url=candidate.image_url,
        source_url=candidate.source_url,
    )


def current_option(placed):
    delta = OptionDelta(price_cents=0, fare_cents=0, travel_min=0)
    return option_from(placed.candidate, placed.start_min, placed.end_min, True, None, None, delta)


def evaluate_option(candidate, timeline, legs, index, totals, day_context, taken_keys):
    """Whether choosing `candidate` for slot `index` keeps the schedule and the limits. totals is
    (trip spending, trip cap, day spending, day cap), each cap None when there is no limit."""
    total_cents, limit_cents, day_total_cents, day_limit_cents = totals
    current = timeline[index]
    if candidate.candidate_id == current.candidate.candidate_id:
        return current_option(current)
    if activity_key(candidate.title) in taken_keys:
        return option_from(candidate, None, None, False, "duplicate", None, None)
    previous, following = slot_neighbors(timeline, index)
    placed = fit_between(candidate, previous, following, day_context)
    if placed is None:
        return option_from(candidate, None, None, False, "schedule", None, None)
    candidate = placed.candidate
    leg_in = leg_into(placed, previous, day_context)
    leg_out = leg_out_of(placed, following, day_context)
    current_in = legs[index]
    current_out = legs[index + 1]
    fare_change = leg_in.fare_cents + leg_out.fare_cents - current_in.fare_cents - current_out.fare_cents
    travel_change = leg_in.minutes + leg_out.minutes - current_in.minutes - current_out.minutes
    delta = OptionDelta(
        price_cents=price_difference(candidate, current.candidate),
        fare_cents=fare_change,
        travel_min=travel_change,
    )
    change = admission_cents(candidate) - admission_cents(current.candidate) + fare_change
    over = 0
    if limit_cents is not None:
        over = max(over, total_cents + change - limit_cents)
    if day_limit_cents is not None:
        over = max(over, day_total_cents + change - day_limit_cents)
    if over > 0:
        return option_from(candidate, placed.start_min, placed.end_min, False, "budget", over, delta)
    return option_from(candidate, placed.start_min, placed.end_min, True, None, None, delta)


def potential_savings_cents(candidate):
    """A saving that needs a reservation or sign-up, kept outside the committed total. Counted for the user's ticket."""
    price = candidate.price
    if price is None or price.potential_final_cents is None or price.final_cents is None:
        return 0
    return max(0, price.final_cents - price.fees_cents - price.potential_final_cents)


def oldest_verification(timelines):
    oldest = None
    for timeline in timelines:
        for placed in timeline:
            verified_at = placed.candidate.price.verified_at if placed.candidate.price else None
            if verified_at and (oldest is None or verified_at < oldest):
                oldest = verified_at
    return oldest


def plan_budget(timelines, legs_by_day, terms):
    """The committed totals. Unknown prices are counted, never added as zero, and they block a verified claim."""
    known = 0
    estimated = 0
    transport = 0
    savings = 0
    unknown = 0
    estimate_items = 0
    has_cafe = False
    for timeline in timelines:
        for placed in timeline:
            price = placed.candidate.price
            has_cafe |= price is not None and price.ticket_type == "cafe purchase"
            savings = savings + potential_savings_cents(placed.candidate)
            if is_unresolved(price):
                unknown = unknown + 1
            elif is_estimate(price):
                estimated = estimated + admission_cents(placed.candidate)
                estimate_items = estimate_items + 1
            else:
                known = known + admission_cents(placed.candidate)
    if has_cafe:
        terms = terms.model_copy(update={
            "included": [*terms.included, "listed café purchases"],
            "excluded": ["other food and drink" if item == "food and drink" else item for item in terms.excluded],
            "text": terms.text.replace("covering admissions", "covering admissions and listed café purchases"),
        })
    for legs in legs_by_day:
        for leg in legs:
            transport = transport + leg.fare_cents
    meals = meals_cents(terms, len(timelines))
    total = known + estimated + transport + meals + terms.reserve_cents
    remaining = None
    if terms.limit_cents is not None and unknown == 0:
        remaining = terms.limit_cents - total
    status, reason = budget_status(terms.limit_cents, total, unknown, estimate_items)
    return Budget(
        limit_cents=terms.limit_cents,
        admissions_cents=known + estimated,
        transport_cents=transport,
        total_cents=total,
        remaining_cents=remaining,
        potential_savings_cents=savings,
        unknown_price_items=unknown,
        terms=terms,
        meals_cents=meals,
        reserve_cents=terms.reserve_cents,
        known_cents=known + transport,
        estimated_cents=estimated,
        status=status,
        status_reason=reason,
        verified_as_of=oldest_verification(timelines),
    )


def selected_keys(timelines):
    keys = []
    for timeline in timelines:
        for placed in timeline:
            keys.append(activity_key(placed.candidate.title))
    return keys


def keys_taken_elsewhere(all_selected_keys, own_key):
    taken = set(all_selected_keys)
    if all_selected_keys.count(own_key) == 1:
        taken.discard(own_key)
    return taken


def refreshed_slots(day, timeline, legs, totals, day_context, context, all_selected_keys):
    slots = []
    for index, slot in enumerate(day.slots):
        taken_keys = keys_taken_elsewhere(all_selected_keys, activity_key(timeline[index].candidate.title))
        options = []
        for option in slot.options:
            candidate = context.candidate(day.date, option.candidate_id)
            options.append(evaluate_option(candidate, timeline, legs, index, totals, day_context, taken_keys))
        slots.append(Slot(
            slot_id=slot.slot_id,
            box=slot_box(timeline, index, day_context),
            selected=slot.selected,
            options=options,
        ))
    return slots


def refresh_plan(plan, context, version):
    """Recompute every leg, total, and option of the whole plan from the candidates. Nothing the caller wrote is trusted."""
    timelines = []
    legs_by_day = []
    for day in plan.days:
        timeline = timeline_of(day, context)
        timelines.append(timeline)
        legs_by_day.append(day_legs(timeline, context.day_context(day.date)))
    terms = context.terms()
    budget = plan_budget(timelines, legs_by_day, terms)
    trip_cap, day_cap = context.caps(len(plan.days))
    spent = budget.admissions_cents + budget.transport_cents
    all_selected_keys = selected_keys(timelines)
    days = []
    for day, timeline, legs in zip(plan.days, timelines, legs_by_day, strict=True):
        day_context = context.day_context(day.date)
        subtotal = day_cost_cents(timeline, legs)
        totals = (spent, trip_cap, subtotal, day_cap)
        days.append(Day(
            date=day.date,
            status=day.status,
            window=day.window,
            subtotal_cents=subtotal,
            limit_cents=day_cap,
            relax=day.relax,
            note=day.note,
            slots=refreshed_slots(day, timeline, legs, totals, day_context, context, all_selected_keys),
            legs=legs,
        ))
    status = "valid"
    for day in days:
        if day.status != "valid":
            status = "partial"
    return Plan(plan_id=plan.plan_id, version=version, status=status, budget=budget, warnings=late_night_warnings(days), days=days)


LATE_NIGHT_MIN = 22 * 60


def late_night_warnings(days):
    """A warning for each day whose last stop ends after 10 PM, since the trip home is not planned yet."""
    warnings = []
    for day in days:
        last_end = None
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id != slot.selected or option.end_min is None:
                    continue
                if last_end is None or option.end_min > last_end:
                    last_end = option.end_min
        if last_end is not None and last_end > LATE_NIGHT_MIN:
            warnings.append(
                date_label(day.date) + " ends at " + clock_label(last_end)
                + ". Check late-night subway service or a ride for your trip home before you go."
            )
    return warnings


def draft_option(candidate):
    return option_from(candidate, None, None, False, "schedule", None, None)


def draft_day(plan_date, window, timeline, alternatives_by_slot, status, relax, note=None):
    slots = []
    for index, placed in enumerate(timeline):
        options = [current_option(placed)]
        if index < len(alternatives_by_slot):
            for candidate in alternatives_by_slot[index]:
                options.append(draft_option(candidate))
        slots.append(Slot(
            slot_id=plan_date.isoformat() + "#" + str(index + 1),
            box=window,
            selected=placed.candidate.candidate_id,
            options=options,
        ))
    return Day(
        date=plan_date, status=status, window=window, subtotal_cents=0, relax=relax, note=note, slots=slots, legs=[],
    )


def keys_in_plan(plan):
    keys = set()
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                keys.add(activity_key(option.title))
    return keys


def choose_alternatives(plan, plan_date, ranked_pools, alternatives_per_slot, context):
    day = day_on(plan, plan_date)
    day_context = context.day_context(plan_date)
    timeline = timeline_of(day, context)
    used_keys = keys_in_plan(plan)
    trip_cap, day_cap = context.caps(len(plan.days))
    totals = (plan.budget.admissions_cents + plan.budget.transport_cents, trip_cap, day.subtotal_cents, day_cap)
    alternatives_by_slot = []
    for index, pool in enumerate(ranked_pools):
        affordable = []
        over_budget = []
        for candidate in pool:
            if activity_key(candidate.title) in used_keys:
                continue
            option = evaluate_option(candidate, timeline, day.legs, index, totals, day_context, set())
            if option.swap_safe:
                affordable.append(candidate)
            elif option.blocked_by == "budget":
                over_budget.append(candidate)
        chosen = (affordable + over_budget)[:alternatives_per_slot]
        for candidate in chosen:
            used_keys.add(activity_key(candidate.title))
        alternatives_by_slot.append(chosen)
    return alternatives_by_slot
