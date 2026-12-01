import type { Constraints, Plan, Turn } from "./api";

export function swapBlockReason(plan: Plan, constraints: Constraints, turns: Turn[]) {
  const lastPlanningTurn = [...turns].reverse().find((turn) =>
    turn.outcome === "clarify" || turn.outcome === "valid_plan" || turn.outcome === "partial_plan",
  );
  if (lastPlanningTurn?.outcome === "clarify") {
    return "Answer the assistant’s planning question before swapping activities.";
  }

  // Clarification can persist new constraints with the previous plan and version.
  // These comparisons catch visible mismatches without attempting to validate a plan locally.
  const terms = plan.budget.terms;
  const amount = constraints.budget_no_limit ? null : constraints.budget_cents;
  const budgetMatches = terms
    && terms.amount_cents === amount
    && terms.party_size === constraints.party_size
    && terms.scope === (constraints.budget_scope ?? "group")
    && terms.period === constraints.budget_period
    && terms.meal_allowance_cents === constraints.meal_allowance_cents
    && terms.reserve_cents === constraints.reserve_cents;
  const datesMatch = plan.days.length === constraints.dates.length && plan.days.every((day) => {
    const window = constraints.windows[day.date];
    return constraints.dates.includes(day.date)
      && window?.start_min === day.window.start_min
      && window.end_min === day.window.end_min;
  });
  const pricesMatchParty = plan.days.every((day) =>
    day.slots.every((slot) => slot.options.every((option) => option.price.quantity === constraints.party_size)),
  );
  if (!constraints.start || (!constraints.budget_no_limit && amount === null)
    || !budgetMatches || !datesMatch || !pricesMatchParty) {
    return "Ask the assistant to replan all days with your current trip details before swapping.";
  }
  return null;
}
