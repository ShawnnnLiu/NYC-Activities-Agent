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
from planner.orchestrator.scheduler import (
    admission_cents,
    day_cost_cents,
    day_legs,
    insert,
)

AUDIENCE_SPECIFIC_CATEGORIES = {"fitness", "family"}
POOL_SIZE = 14
MAX_NODES = 20000
MAX_DAY_OPTIONS = 12
WEIGHT_PICK = 3.0
WEIGHT_ALTERNATIVE = 2.0
WEIGHT_OTHER = 1.0
MUST_DO_BONUS = 9.0
PREFERRED_CATEGORY_BONUS = 1.0
SCORE_WEIGHT = 1.0
VARIETY_BONUS = 0.4
USEFUL_HOUR_BONUS = 0.15
TRAVEL_MINUTE_PENALTY = 0.01
UNKNOWN_PRICE_PENALTY = 0.05
SAME_VALUE = 1e-9
KEPT_DAY_BONUS = 100.0


@dataclass
class DayOption:
    timeline: list
    cost_cents: int
    value: float
    travel_min: int
    candidate_ids: list = field(default_factory=list)
    keys: frozenset = frozenset()


def candidate_weights(candidates, picks, alternatives, preferred_categories=()):
    """How much the user would want each candidate: the model's pick, then its alternatives, then the rest by rank,
    with a bonus for the kinds of activity the user asked for more of. A place the user insisted on is worth more
    through `must_do_value`, once for each thing they asked for."""
    alternative_ids = set()
    for options in alternatives.values():
        alternative_ids.update(options)
    weights = {}
    for candidate in candidates:
        if candidate.candidate_id in picks:
            weight = WEIGHT_PICK
        elif candidate.candidate_id in alternative_ids:
            weight = WEIGHT_ALTERNATIVE
        else:
            weight = WEIGHT_OTHER
        if candidate.category in preferred_categories:
            weight = weight + PREFERRED_CATEGORY_BONUS
        weights[candidate.candidate_id] = weight + SCORE_WEIGHT * max(0.0, candidate.score)
    return weights


def ids_in(must_do_groups):
    ids = set()
    for group in must_do_groups:
        ids.update(group)
    return ids


def ranking_weights(weights, must_do_groups):
    """The weights the shortlist is ranked by, with every place the user insisted on first, so the search has it."""
    ranked = dict(weights)
    for candidate_id in ids_in(must_do_groups):
        if candidate_id in ranked:
            ranked[candidate_id] = weights[candidate_id] + MUST_DO_BONUS
    return ranked


def must_do_value(timeline, must_do_groups):
    """The bonus for each thing the user insisted on that the plan holds. A request several listings meet, such as
    ice skating at either rink, counts once, so the plan never takes two of them for it."""
    placed_ids = set()
    for placed in timeline:
        placed_ids.add(placed.candidate.candidate_id)
    value = 0.0
    for group in must_do_groups:
        if group & placed_ids:
            value = value + MUST_DO_BONUS
    return value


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
        if suits_the_day(candidate, chosen, pick_categories):
            suitable.append(candidate)
    return suitable


def suits_the_day(candidate, chosen, pick_categories):
    if candidate.category not in AUDIENCE_SPECIFIC_CATEGORIES:
        return True
    return candidate.candidate_id in chosen or candidate.category in pick_categories


def shortlist(candidates, weights, size=POOL_SIZE):
    """The candidates worth searching: every weighted pick first, then the best of the rest, at most `size`."""
    ordered = sorted(candidates, key=lambda candidate: (-weights[candidate.candidate_id], candidate.candidate_id))
    return ordered[:size]


def plan_value(timeline, legs, weights, must_do_groups=()):
    value = must_do_value(timeline, must_do_groups)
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
    value = value - TRAVEL_MINUTE_PENALTY * travel_min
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

    def __init__(self, pool, weights, slot_limit, cap_cents, day_context, must_do_groups=()):
        self.pool = pool
        self.weights = weights
        self.must_do_groups = must_do_groups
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
        value, travel_min = plan_value(timeline, legs, self.weights, self.must_do_groups)
        # The best plan for each set of activities, so the allocation can trade an activity to another date.
        keys = frozenset(activity_key(placed.candidate.title) for placed in timeline)
        ids = [placed.candidate.candidate_id for placed in timeline]
        option = DayOption(timeline, cost, value, travel_min, ids, keys)
        best = self.best_by_keys.get(keys)
        if best is None or better(option, best):
            self.best_by_keys[keys] = option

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
            placed = insert(timeline, candidate, self.day)
            if placed is None:
                continue
            if self.cap is not None and admissions_of(placed) > self.cap:
                continue
            self.visit(index + 1, placed, keys | {key})

    def run(self):
        self.visit(0, [], frozenset())
        return pareto(list(self.best_by_keys.values()))


def empty_option():
    return DayOption([], 0, 0.0, 0, [], frozenset())


def cost_order(option):
    return (option.cost_cents, -option.value)


def better(option, other):
    if option.value > other.value + SAME_VALUE:
        return True
    if option.value < other.value - SAME_VALUE:
        return False
    return option.cost_cents < other.cost_cents


def best_without(options, key):
    found = None
    for option in options:
        if key in option.keys:
            continue
        if found is None or better(option, found):
            found = option
    return found


def pareto(options):
    """Plans where spending more buys more value, cheapest first. For every activity in them, the best plan without
    it is kept too, so the allocation can move an activity to another date, and the empty plan is always kept."""
    ordered = sorted(options, key=cost_order)
    frontier = []
    for option in ordered:
        if not frontier or option.value > frontier[-1].value + SAME_VALUE:
            frontier.append(option)
    if len(frontier) > MAX_DAY_OPTIONS:
        # Keep the cheapest, the best, and an even spread between them.
        step = (len(frontier) - 1) / (MAX_DAY_OPTIONS - 1)
        frontier = [frontier[round(position * step)] for position in range(MAX_DAY_OPTIONS)]
    kept = list(frontier)
    kept_keys = set()
    activity_keys = set()
    for option in kept:
        kept_keys.add(option.keys)
        activity_keys.update(option.keys)
    for key in sorted(activity_keys):
        option = best_without(options, key)
        if option is not None and option.keys not in kept_keys:
            kept.append(option)
            kept_keys.add(option.keys)
    if frozenset() not in kept_keys:
        kept.append(empty_option())
    return sorted(kept, key=cost_order)


def kept_option(timeline, weights, cap_cents, day_context, must_do_groups=()):
    """The day the user already has as an option, or None when it no longer fits the cap."""
    legs = day_legs(timeline, day_context)
    cost = day_cost_cents(timeline, legs)
    if cap_cents is not None and cost > cap_cents:
        return None
    value, travel_min = plan_value(timeline, legs, weights, must_do_groups)
    ids = []
    keys = set()
    for placed in timeline:
        ids.append(placed.candidate.candidate_id)
        keys.add(activity_key(placed.candidate.title))
    return DayOption(timeline, cost, value + KEPT_DAY_BONUS, travel_min, ids, frozenset(keys))


def day_options(candidates, picks, alternatives, slot_limit, cap_cents, day_context, must_do_groups=(), kept_timeline=None, preferred_categories=()):
    """The feasible plans for one date. A kept timeline, the day the user already has, comes first when it fits.
    `must_do_groups` holds, for each place the user insisted on, the candidates that are it."""
    weights = candidate_weights(candidates, set(picks), alternatives, set(preferred_categories))
    suitable = suitable_candidates(candidates, set(picks), alternatives, ids_in(must_do_groups))
    # The shortlist is chosen by weight; the search inserts fixed-time events first, as the scheduler does.
    pool = sorted(shortlist(suitable, ranking_weights(weights, must_do_groups)), key=insertion_order)
    options = DaySearch(pool, weights, slot_limit, cap_cents, day_context, must_do_groups).run()
    if kept_timeline is None:
        return options
    kept = kept_option(kept_timeline, weights, cap_cents, day_context, must_do_groups)
    if kept is None:
        return options
    return [kept] + options


def best_of(options):
    best = options[0]
    for option in options:
        if option.value > best.value:
            best = option
    return best


def joins_within_cap(candidate, timeline, cap_cents, day_context):
    longer = insert(timeline, candidate, day_context)
    if longer is None:
        return False
    if cap_cents is None:
        return True
    return day_cost_cents(longer, day_legs(longer, day_context)) <= cap_cents


def topped_up_options(options, candidates, picks, alternatives, slot_limit, cap_cents, day_context, must_do_groups=(), preferred_categories=()):
    """More stops added around the best plan, for a day that plan leaves largely free. Its stops all stay, and the
    original options remain so the allocation can still trade an activity to another date. The stops searched are
    the best of those that fit into the plan within the cap, then the best of the rest, so a tight budget does not
    leave the search with only stops it cannot afford."""
    base = best_of(options)
    weights = candidate_weights(candidates, set(picks), alternatives, set(preferred_categories))
    suitable = suitable_candidates(candidates, set(picks), alternatives, ids_in(must_do_groups))
    ranking = ranking_weights(weights, must_do_groups)
    taken = set(base.candidate_ids)
    joinable = []
    others = []
    for candidate in suitable:
        if candidate.candidate_id in taken:
            continue
        if joins_within_cap(candidate, base.timeline, cap_cents, day_context):
            joinable.append(candidate)
        else:
            others.append(candidate)
    ranked = shortlist(joinable, ranking) + shortlist(others, ranking)
    pool = sorted(ranked[:POOL_SIZE], key=insertion_order)
    search = DaySearch(pool, weights, slot_limit, cap_cents, day_context, must_do_groups)
    search.visit(0, base.timeline, base.keys)
    return options + pareto(list(search.best_by_keys.values()))


def insertion_order(candidate):
    return (candidate.kind != "fixed", candidate.available.start_min, candidate.candidate_id)


def cost_gap(chosen):
    costs = []
    for option in chosen:
        costs.append(option.cost_cents)
    if len(costs) < 2:
        return 0
    return max(costs) - min(costs)


def better_combination(value, gap, spent, best):
    if best["value"] is None or value > best["value"] + SAME_VALUE:
        return True
    if value < best["value"] - SAME_VALUE:
        return False
    if gap != best["gap"]:
        return gap < best["gap"]
    return spent < best["cost"]


def allocate(options_by_date, trip_cap_cents):
    """One option per date with the highest total value whose spending fits the shared cap.

    The search compares every combination, so money goes where it buys the most across the dates, not to whichever
    date was planned first. Among equally good combinations, the more even split and then the cheaper one wins.
    Returns {date: DayOption}.
    """
    dates = sorted(options_by_date)
    best = {"value": None, "choice": None, "cost": None, "gap": None}

    def visit(index, chosen, spent, value, used_keys):
        if trip_cap_cents is not None and spent > trip_cap_cents:
            return
        if index == len(dates):
            gap = cost_gap(chosen)
            if better_combination(value, gap, spent, best):
                best.update({"value": value, "choice": list(chosen), "cost": spent, "gap": gap})
            return
        for option in options_by_date[dates[index]]:
            # The same activity is never planned on two dates.
            if option.keys & used_keys:
                continue
            visit(index + 1, chosen + [option], spent + option.cost_cents, value + option.value, used_keys | option.keys)

    visit(0, [], 0, 0.0, frozenset())
    if best["choice"] is None:
        empty_days = {}
        for plan_date in dates:
            empty_days[plan_date] = empty_option()
        return empty_days
    return dict(zip(dates, best["choice"], strict=True))


def stand_in(pick, added, alternatives, candidates_by_id):
    for candidate_id in alternatives.get(pick.candidate_id, []):
        if candidate_id in added:
            return candidate_id
    for candidate_id in added:
        if candidates_by_id[candidate_id].category == pick.category:
            return candidate_id
    return None


def substitutions(picks, chosen_ids, candidates_by_id, alternatives=None):
    """How the chosen day differs from the model's picks: pairs of a dropped pick and the stop that took its place,
    the picks dropped with nothing in their place, and the stops added beyond the picks. A dropped pick's stand-in is
    one of its alternatives, then a stop of its kind. Other new stops count as its stand-in only when there are no
    more of them than dropped picks, since extra stops fill free time rather than replace anything."""
    alternatives = alternatives or {}
    dropped = []
    for candidate_id in picks:
        if candidate_id not in chosen_ids:
            dropped.append(candidate_id)
    added = []
    for candidate_id in chosen_ids:
        if candidate_id not in picks:
            added.append(candidate_id)
    pairs = []
    unmatched = []
    for old_id in dropped:
        new_id = stand_in(candidates_by_id[old_id], added, alternatives, candidates_by_id)
        if new_id is None:
            unmatched.append(old_id)
        else:
            added.remove(new_id)
            pairs.append((candidates_by_id[old_id], candidates_by_id[new_id]))
    if len(added) > len(unmatched):
        return pairs, unmatched, added
    for old_id, new_id in zip(unmatched, added, strict=False):
        pairs.append((candidates_by_id[old_id], candidates_by_id[new_id]))
    return pairs, unmatched[len(added):], []
