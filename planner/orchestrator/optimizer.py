"""Choose day plans and split the budget across dates by comparing complete feasible plans.

The model ranks which activities suit the user. This module decides what fits: it searches combinations of the
shortlisted candidates, schedules each, prices it with the travel it needs, and keeps only plans inside the caps.
Plans are ranked by how much the model and the interests favour their stops, variety, useful time, and travel burden.
Spending earns nothing, so a cheaper stop that serves the user as well wins, and a stop is dropped only when no
cheaper suitable substitute fits.
"""

from dataclasses import dataclass, field

from planner.budget import is_unresolved
from planner.config import MAX_PICKS_PER_CATEGORY
from planner.orchestrator.formatting import activity_key
from planner.orchestrator.scheduler import admission_cents, day_cost_cents, day_legs, insert

AUDIENCE_SPECIFIC_CATEGORIES = {"fitness", "family"}
POOL_SIZE = 14
MAX_NODES = 20000
MAX_DAY_OPTIONS = 12
WEIGHT_PICK = 3.0
WEIGHT_ALTERNATIVE = 2.0
WEIGHT_OTHER = 1.0
WEIGHT_MUST_DO = 10.0
PREFERRED_CATEGORY_BONUS = 1.0
SCORE_WEIGHT = 1.0
VARIETY_BONUS = 0.4
USEFUL_HOUR_BONUS = 0.15
TRAVEL_MINUTE_PENALTY = 0.01
# A small preference for the cheaper of two equally good plans, never a reason to spend.
DOLLAR_PENALTY = 0.004
IMBALANCE_DOLLAR_PENALTY = 0.002
UNKNOWN_PRICE_PENALTY = 0.05
KEPT_DAY_BONUS = 100.0


@dataclass
class DayOption:
    timeline: list
    cost_cents: int
    value: float
    travel_min: int
    candidate_ids: list = field(default_factory=list)
    keys: frozenset = frozenset()


def candidate_weights(candidates, picks, alternatives, must_do_ids, preferred_categories=()):
    """How much the user would want each candidate: the model's pick, then its alternatives, then the rest by rank,
    with a bonus for the kinds of activity the user asked for more of."""
    alternative_ids = set()
    for options in alternatives.values():
        alternative_ids.update(options)
    weights = {}
    for candidate in candidates:
        if candidate.candidate_id in must_do_ids:
            weight = WEIGHT_MUST_DO
        elif candidate.candidate_id in picks:
            weight = WEIGHT_PICK
        elif candidate.candidate_id in alternative_ids:
            weight = WEIGHT_ALTERNATIVE
        else:
            weight = WEIGHT_OTHER
        if candidate.category in preferred_categories:
            weight = weight + PREFERRED_CATEGORY_BONUS
        weights[candidate.candidate_id] = weight + SCORE_WEIGHT * max(0.0, candidate.score)
    return weights


def suitable_candidates(candidates, picks, alternatives, must_do_ids):
    """Every candidate except classes for one audience, such as fitness or family events, that the model neither
    picked nor offered as an alternative, unless one of the picks is of that kind."""
    chosen = set(picks)
    for options in alternatives.values():
        chosen.update(options)
    chosen.update(must_do_ids)
    pick_categories = set()
    for candidate in candidates:
        if candidate.candidate_id in picks:
            pick_categories.add(candidate.category)
    suitable = []
    for candidate in candidates:
        if candidate.category not in AUDIENCE_SPECIFIC_CATEGORIES:
            suitable.append(candidate)
        elif candidate.candidate_id in chosen or candidate.category in pick_categories:
            suitable.append(candidate)
    return suitable


def shortlist(candidates, weights, size=POOL_SIZE):
    """The candidates worth searching: every weighted pick first, then the best of the rest, at most `size`."""
    ordered = sorted(candidates, key=lambda candidate: (-weights[candidate.candidate_id], candidate.candidate_id))
    return ordered[:size]


def plan_value(timeline, legs, weights, cost_cents):
    value = 0.0
    categories = set()
    useful_min = 0
    unknown_prices = 0
    for placed in timeline:
        value = value + weights[placed.candidate.candidate_id]
        categories.add(placed.candidate.category)
        useful_min = useful_min + placed.end_min - placed.start_min
        if is_unresolved(placed.candidate.price):
            unknown_prices = unknown_prices + 1
    travel_min = 0
    for leg in legs:
        travel_min = travel_min + leg.minutes
    value = value + VARIETY_BONUS * len(categories) + USEFUL_HOUR_BONUS * useful_min / 60
    value = value - TRAVEL_MINUTE_PENALTY * travel_min - DOLLAR_PENALTY * cost_cents / 100
    value = value - UNKNOWN_PRICE_PENALTY * unknown_prices
    return value, travel_min


def admissions_of(timeline):
    total = 0
    for placed in timeline:
        total = total + admission_cents(placed.candidate)
    return total


def category_count(timeline, category):
    count = 0
    for placed in timeline:
        if placed.candidate.category == category:
            count = count + 1
    return count


class DaySearch:
    """Depth-first search over subsets of the shortlist, bounded by `MAX_NODES` and pruned by admissions cost."""

    def __init__(self, pool, weights, slot_limit, cap_cents, day_context):
        self.pool = pool
        self.weights = weights
        self.slot_limit = slot_limit
        self.cap = cap_cents
        self.day = day_context
        self.nodes = 0
        self.best_by_keys = {}

    def record(self, timeline):
        legs = day_legs(timeline, self.day)
        cost = day_cost_cents(timeline, legs)
        if self.cap is not None and cost > self.cap:
            return
        value, travel_min = plan_value(timeline, legs, self.weights, cost)
        # The best plan for each set of activities, so the allocation can trade an activity to another date.
        keys = frozenset(activity_key(placed.candidate.title) for placed in timeline)
        best = self.best_by_keys.get(keys)
        if best is None or value > best.value:
            ids = [placed.candidate.candidate_id for placed in timeline]
            self.best_by_keys[keys] = DayOption(timeline, cost, value, travel_min, ids, keys)

    def visit(self, start, timeline, keys):
        self.nodes = self.nodes + 1
        self.record(timeline)
        if len(timeline) >= self.slot_limit:
            return
        for index in range(start, len(self.pool)):
            if self.nodes >= MAX_NODES:
                return
            candidate = self.pool[index]
            key = activity_key(candidate.title)
            if key in keys or category_count(timeline, candidate.category) >= MAX_PICKS_PER_CATEGORY:
                continue
            if self.cap is not None and admissions_of(timeline) + admission_cents(candidate) > self.cap:
                continue
            placed = insert(timeline, candidate, self.day)
            if placed is None:
                continue
            self.visit(index + 1, placed, keys | {key})

    def run(self):
        self.visit(0, [], frozenset())
        return pareto(list(self.best_by_keys.values()))


def pareto(options):
    """Plans where spending more buys more value, cheapest first, plus the best plan for each set of activities, so
    the allocation can swap an activity out when another date needs it. The empty plan is always kept."""
    ordered = sorted(options, key=lambda option: (option.cost_cents, -option.value))
    frontier = []
    for option in ordered:
        if not frontier or option.value > frontier[-1].value + 1e-9:
            frontier.append(option)
    frontier_keys = {option.keys for option in frontier}
    best_by_keys = {}
    for option in options:
        if option.keys in frontier_keys:
            continue
        held = best_by_keys.get(option.keys)
        if held is None or option.value > held.value:
            best_by_keys[option.keys] = option
    extras = sorted(best_by_keys.values(), key=lambda option: -option.value)[:MAX_DAY_OPTIONS]
    frontier = sorted(frontier + extras, key=lambda option: (option.cost_cents, -option.value))
    if len(frontier) > 2 * MAX_DAY_OPTIONS:
        # Keep the cheapest, the best, and an even spread between them.
        limit = 2 * MAX_DAY_OPTIONS
        step = (len(frontier) - 1) / (limit - 1)
        frontier = [frontier[round(position * step)] for position in range(limit)]
    return frontier


def kept_option(timeline, weights, cap_cents, day_context):
    """The day the user already has as an option, or None when it no longer fits the cap."""
    legs = day_legs(timeline, day_context)
    cost = day_cost_cents(timeline, legs)
    if cap_cents is not None and cost > cap_cents:
        return None
    value, travel_min = plan_value(timeline, legs, weights, cost)
    ids = []
    keys = set()
    for placed in timeline:
        ids.append(placed.candidate.candidate_id)
        keys.add(activity_key(placed.candidate.title))
    return DayOption(timeline, cost, value + KEPT_DAY_BONUS, travel_min, ids, frozenset(keys))


def day_options(candidates, picks, alternatives, slot_limit, cap_cents, day_context, must_do_ids=(), kept_timeline=None, preferred_categories=()):
    """The feasible plans for one date. A kept timeline, the day the user already has, comes first when it fits."""
    weights = candidate_weights(candidates, set(picks), alternatives, set(must_do_ids), set(preferred_categories))
    suitable = suitable_candidates(candidates, set(picks), alternatives, set(must_do_ids))
    # The shortlist is chosen by weight; the search inserts fixed-time events first, as the scheduler does.
    pool = sorted(shortlist(suitable, weights), key=insertion_order)
    options = DaySearch(pool, weights, slot_limit, cap_cents, day_context).run()
    if kept_timeline is None:
        return options
    kept = kept_option(kept_timeline, weights, cap_cents, day_context)
    if kept is None:
        return options
    return [kept] + options


def best_of(options):
    best = options[0]
    for option in options:
        if option.value > best.value:
            best = option
    return best


def topped_up_options(options, candidates, picks, alternatives, slot_limit, cap_cents, day_context, must_do_ids=(), preferred_categories=()):
    """More stops added around the best plan, for a day that plan leaves largely free. Its stops all stay, and the
    original options remain so the allocation can still trade an activity to another date."""
    base = best_of(options)
    weights = candidate_weights(candidates, set(picks), alternatives, set(must_do_ids), set(preferred_categories))
    suitable = suitable_candidates(candidates, set(picks), alternatives, set(must_do_ids))
    taken = set(base.candidate_ids)
    pool = []
    for candidate in sorted(shortlist(suitable, weights, POOL_SIZE + len(taken)), key=insertion_order):
        if candidate.candidate_id not in taken:
            pool.append(candidate)
    search = DaySearch(pool, weights, slot_limit, cap_cents, day_context)
    search.visit(0, base.timeline, base.keys)
    return options + pareto(list(search.best_by_keys.values()))


def insertion_order(candidate):
    return (candidate.kind != "fixed", candidate.available.start_min, candidate.candidate_id)


def imbalance_penalty(costs):
    if len(costs) < 2:
        return 0.0
    return IMBALANCE_DOLLAR_PENALTY * (max(costs) - min(costs)) / 100


def allocate(options_by_date, trip_cap_cents):
    """One option per date with the highest total value whose spending fits the shared cap.

    The search compares every combination, so money goes where it buys the most across the dates, not to whichever
    date was planned first. Returns {date: DayOption}.
    """
    dates = sorted(options_by_date)
    best = {"value": None, "choice": None, "cost": None}

    def visit(index, chosen, spent, value, used_keys):
        if trip_cap_cents is not None and spent > trip_cap_cents:
            return
        if index == len(dates):
            costs = [option.cost_cents for option in chosen]
            score = value - imbalance_penalty(costs)
            better = best["value"] is None or score > best["value"] + 1e-9
            tie = best["value"] is not None and abs(score - best["value"]) <= 1e-9 and spent < best["cost"]
            if better or tie:
                best.update({"value": score, "choice": list(chosen), "cost": spent})
            return
        for option in options_by_date[dates[index]]:
            # The same activity is never planned on two dates.
            if option.keys & used_keys:
                continue
            visit(index + 1, chosen + [option], spent + option.cost_cents, value + option.value, used_keys | option.keys)

    visit(0, [], 0, 0.0, frozenset())
    if best["choice"] is None:
        return {}
    return dict(zip(dates, best["choice"], strict=True))


def substitutions(picks, chosen_ids, candidates_by_id):
    """Plain-language notes on how the chosen day differs from the model's picks."""
    dropped = [candidate_id for candidate_id in picks if candidate_id not in chosen_ids]
    added = [candidate_id for candidate_id in chosen_ids if candidate_id not in picks]
    notes = []
    for old_id, new_id in zip(dropped, added, strict=False):
        notes.append((candidates_by_id[old_id], candidates_by_id[new_id]))
    return notes, dropped[len(added):], added[len(dropped):]
