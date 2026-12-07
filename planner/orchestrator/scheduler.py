from dataclasses import dataclass

from planner.budget import committed_cents, is_unresolved
from planner.config import ARRIVAL_BUFFER_MIN
from planner.models import Leg, TimeWindow

START = "start"


@dataclass
class Placed:
    candidate: object
    start_min: int
    end_min: int


@dataclass
class DayContext:
    window: TimeWindow
    start_neighborhood_id: str
    travel: object
    # Everyone in the party pays a fare on every transit leg.
    party_size: int = 1
    require_price: bool = False


def party_leg(values, day):
    values = dict(values)
    values["fare_cents"] = values["fare_cents"] * day.party_size
    return Leg(**values)


def buffer_before(candidate):
    if candidate.kind == "fixed":
        return ARRIVAL_BUFFER_MIN
    return 0


def trip_minutes(day, from_neighborhood_id, to_neighborhood_id, depart_min):
    return day.travel.trip(from_neighborhood_id, to_neighborhood_id, depart_min)["minutes"]


def arrival_after(previous, candidate, day):
    if previous is None:
        leave_min = day.window.start_min
        from_neighborhood_id = day.start_neighborhood_id
    else:
        leave_min = previous.end_min
        from_neighborhood_id = previous.candidate.neighborhood_id
    return leave_min + trip_minutes(day, from_neighborhood_id, candidate.neighborhood_id, leave_min)


def visit_times(candidate, arrive_min):
    if candidate.kind == "fixed":
        if arrive_min + ARRIVAL_BUFFER_MIN > candidate.available.start_min:
            return None
        return candidate.available.start_min, candidate.available.end_min
    start_min = max(arrive_min, candidate.available.start_min)
    end_min = start_min + candidate.duration_min
    if end_min > candidate.available.end_min:
        return None
    return start_min, end_min


def reaches_next(candidate, end_min, following, day):
    if following is None:
        travel_min = trip_minutes(day, candidate.neighborhood_id, day.start_neighborhood_id, end_min)
        return end_min + travel_min <= day.window.end_min
    travel_min = trip_minutes(day, candidate.neighborhood_id, following.candidate.neighborhood_id, end_min)
    ready_min = end_min + travel_min + buffer_before(following.candidate)
    return ready_min <= following.start_min


def priced_at(candidate, start_min):
    for timed in candidate.prices_by_start:
        if timed.start_min <= start_min < timed.end_min:
            if timed.price == candidate.price:
                return candidate
            return candidate.model_copy(update={"price": timed.price})
    return candidate


def placed_at(candidate, start_min, end_min):
    return Placed(priced_at(candidate, start_min), start_min, end_min)


def start_choices(candidate, earliest_start_min):
    """When an open visit could start: as early as it can, and at the start of each later price range, such as a
    free evening, while the visit still ends before closing."""
    choices = [earliest_start_min]
    if candidate.kind == "fixed":
        return choices
    for timed in candidate.prices_by_start:
        later = timed.start_min > earliest_start_min
        if later and timed.start_min + candidate.duration_min <= candidate.available.end_min:
            choices.append(timed.start_min)
    return choices


def placement_cost(placed):
    """How a placement ranks: a known price before an unknown one, then the counted price, then the price a deal
    that needs a booking would give, then the earlier start."""
    price = placed.candidate.price
    counted = committed_cents(price)
    if counted is None:
        return (1, 0, 0, placed.start_min)
    potential = price.potential_final_cents
    if potential is None:
        potential = counted
    return (0, counted, potential, placed.start_min)


def fit_between(candidate, previous, following, day):
    times = visit_times(candidate, arrival_after(previous, candidate, day))
    if times is None:
        return None
    best = None
    for start_min in start_choices(candidate, times[0]):
        end_min = start_min + times[1] - times[0]
        if not reaches_next(candidate, end_min, following, day):
            continue
        placed = placed_at(candidate, start_min, end_min)
        if day.require_price and is_unresolved(placed.candidate.price):
            continue
        if best is None or placement_cost(placed) < placement_cost(best):
            best = placed
    return best


def neighbors(timeline, index):
    previous = None
    if index > 0:
        previous = timeline[index - 1]
    following = None
    if index < len(timeline):
        following = timeline[index]
    return previous, following


def insert(timeline, candidate, day):
    """The timeline with the candidate in the first gap it fits, or, for a venue whose price changes during the day,
    in the gap where it costs least."""
    best = None
    best_index = None
    for index in range(len(timeline) + 1):
        previous, following = neighbors(timeline, index)
        placed = fit_between(candidate, previous, following, day)
        if placed is None:
            continue
        if not candidate.prices_by_start:
            return timeline[:index] + [placed] + timeline[index:]
        if best is None or placement_cost(placed)[:3] < placement_cost(best)[:3]:
            best = placed
            best_index = index
    if best is None:
        return None
    return timeline[:best_index] + [best] + timeline[best_index:]


def schedule(picks, day):
    fixed_picks = []
    open_picks = []
    for candidate in picks:
        if candidate.kind == "fixed":
            fixed_picks.append(candidate)
        else:
            open_picks.append(candidate)
    timeline = []
    unplaced = []
    for candidate in fixed_picks + open_picks:
        placed_timeline = insert(timeline, candidate, day)
        if placed_timeline is None:
            unplaced.append(candidate)
        else:
            timeline = placed_timeline
    return timeline, unplaced


def still_fits_at_its_time(placed, previous, day):
    candidate = placed.candidate
    if day.require_price and is_unresolved(candidate.price):
        return False
    if placed.start_min < arrival_after(previous, candidate, day) + buffer_before(candidate):
        return False
    if candidate.kind == "fixed":
        return placed.start_min == candidate.available.start_min and placed.end_min == candidate.available.end_min
    return candidate.available.start_min <= placed.start_min and placed.end_min <= candidate.available.end_min


def timeline_still_fits(timeline, day):
    """True when every stop can still happen at its current time with the travel between them."""
    previous = None
    for placed in timeline:
        if not still_fits_at_its_time(placed, previous, day):
            return False
        previous = placed
    return previous is None or reaches_next(previous.candidate, previous.end_min, None, day)


def stop_id(placed):
    if placed is None:
        return START
    return placed.candidate.candidate_id


def stop_neighborhood(placed, day):
    if placed is None:
        return day.start_neighborhood_id
    return placed.candidate.neighborhood_id


def first_leg_departure(first, day):
    probe_min = trip_minutes(day, day.start_neighborhood_id, first.candidate.neighborhood_id, day.window.start_min)
    latest_departure = first.start_min - probe_min - buffer_before(first.candidate)
    return max(day.window.start_min, latest_departure)


def leg_into(placed, previous, day):
    if previous is None:
        depart_min = first_leg_departure(placed, day)
    else:
        depart_min = previous.end_min
    values = day.travel.leg(stop_id(previous), stop_id(placed), stop_neighborhood(previous, day), placed.candidate.neighborhood_id, depart_min)
    return party_leg(values, day)


def leg_out_of(placed, following, day):
    values = day.travel.leg(stop_id(placed), stop_id(following), placed.candidate.neighborhood_id, stop_neighborhood(following, day), placed.end_min)
    return party_leg(values, day)


def day_legs(timeline, day):
    if not timeline:
        return []
    legs = []
    previous = None
    for placed in timeline:
        legs.append(leg_into(placed, previous, day))
        previous = placed
    legs.append(leg_out_of(timeline[-1], None, day))
    return legs


def admission_cents(candidate):
    """What this stop commits for the party. An unresolved price adds nothing here; it is counted separately as an
    unknown, which keeps the budget from being called verified."""
    value = committed_cents(candidate.price)
    if value is None:
        return 0
    return value


def unresolved_count(timeline):
    count = 0
    for placed in timeline:
        if is_unresolved(placed.candidate.price):
            count = count + 1
    return count


def day_cost_cents(timeline, legs):
    total = 0
    for placed in timeline:
        total = total + admission_cents(placed.candidate)
    for leg in legs:
        total = total + leg.fare_cents
    return total
