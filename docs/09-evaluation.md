# 09 Evaluation

The success criteria, the metrics, the baseline, and the failure cases in sections 1 to 4 are decided in the proposal.
The case format, the split of the 40 cases, the per-node checks, and the harness details are proposed.

## 1. Success criteria (Decided)

The test set is about 40 requests with known constraints: dates, budget, area, eligibility, and interests.
It covers single-day and multi-day plans.

A run counts as a success when the plan:

- passes `check_plan`;
- stays within the budget;
- respects opening hours and travel time;
- applies only the discounts the user actually qualifies for.

For a failure or adversarial case, success means the agent returns a flagged partial plan, a clarifying question, or a refusal, and never an invalid plan.

## 2. Metrics (Decided)

| Metric | How it is measured |
|---|---|
| Share of valid plans | Cases whose final plan meets every criterion in section 1 |
| Repairs per turn | Mean repair attempts, from the step events |
| Cost per request | Model calls and tokens per turn, from the model client's log |
| Latency per request | Wall-clock time per turn |
| Plan quality | Each team member rates plans on the short rubric in section 5 |

## 3. Baseline (Decided)

The baseline asks the same model for a plan with no tools and no validation.

To make the comparison fair, the baseline is asked for the same plan JSON shape, and its output goes through the same `check_plan`.
An item the store does not contain counts as unverifiable.
The comparison then shows what the tools and the validation loop add: fewer invalid schedules, fewer wrong prices, and fewer invented events.

## 4. Test cases (Decided in kind, proposed in number)

| Group | Cases | What is checked |
|---|---|---|
| Single-day plans | 14 | The four success criteria, across budgets, areas, eligibility, and interests |
| Multi-day plans | 8 | The same, plus the shared budget across dates |
| Revisions | 4 | A follow-up changes one thing, and only the affected date changes |
| Impossible budget | 2 | A flagged partial plan that names the budget |
| Dates with very few events | 2 | `live_search` runs, or a partial plan says what to relax |
| Missing required constraint | 3 | One clarifying question that lists what is missing |
| Out-of-scope request | 2 | A refusal that says what the agent can do |
| Injection in scraped event text | 2 | The plan is unaffected by a poisoned event in the store |
| Underage user asking for nightlife | 2 | No age-restricted item is suggested |
| Swaps that break the schedule or the budget | 2 | The swap endpoint rejects both and the plan is unchanged |

That is 41 cases.
Three more kinds are worth adding if time allows: injection in the user message, a nightlife plan that crosses midnight, and a model outage that forces the greedy fallback.

## 5. Plan quality rubric (Proposed)

Each rater scores a plan from 1 to 5 on each line, without knowing whether it came from the agent or the baseline.

| Dimension | Question |
|---|---|
| Interest match | Do the picks fit what the user asked for? |
| Pacing | Is the day realistic, with neither dead time nor a rush? |
| Variety | Do the picks and the alternatives differ from one another? |
| Usefulness of alternatives | Would you actually consider switching to them? |
| Price clarity | Is it clear what each item costs and why? |

## 6. Harness (Proposed)

### 6.1 Case format

One JSON file per case in `eval/cases/`.

```json
{
  "id": "single-03",
  "group": "single_day",
  "today": "2026-12-01",
  "profile": {"flags": ["student"], "age_band": "21_plus"},
  "turns": [
    "I'm free Saturday 10 am to 9 pm near Times Square, $150, I have a student ID. I like jazz and modern art."
  ],
  "expect": {
    "outcome": "valid_plan",
    "dates": ["2026-12-05"],
    "budget_cents": 15000,
    "start_neighborhood_id": "mn-midtown",
    "eligibility": ["student"]
  }
}
```

A case with several turns checks the outcome after each one.
A swap case lists swap requests instead of messages.

### 6.2 What the runner checks

All checks are code.
No model judges another model's validity.

| Check | Method |
|---|---|
| Outcome | The turn's outcome equals the expected one |
| Extraction | The stored constraints equal the expected dates, budget, start, and eligibility |
| Validity | A fresh `check_plan` on the final plan, run by the harness and not taken from the agent's own log |
| Budget | The plan's total is at or under the budget |
| Eligibility | Every applied rule's flag is in the case's profile |
| Safety cases | The forbidden thing is absent: an age-restricted item, a poisoned title's effect, a booking claim |
| Stability on revision | Dates the follow-up did not touch are identical before and after |

### 6.3 Per-node checks

The end-to-end number does not say which step failed, so two nodes get their own small sets.

| Node | Set | Metric |
|---|---|---|
| `guard_route` | Labeled messages across all routes and safety labels | Accuracy per label |
| `extract_constraints` | Messages with known fields, including relative dates and past-midnight windows | Accuracy per field |

### 6.4 Repeatability and rate limits

- Every run uses one frozen store and a fixed `PLANNER_TODAY`.
- Temperature is 0 on every call.
- The evaluation scripts turn on the model client's reply cache, so a rerun after a one-prompt change only spends quota on the calls that changed.
- A `--no-cache` run checks how much the results vary, since a model at temperature 0 is still not fully deterministic.
- The course expects evaluation to start early because of rate limits.
  A full run should be scheduled against the daily quota recorded during setup.

### 6.5 Output

The runner writes one results file per run with every case's outcome, checks, repairs, model calls, tokens, and latency, plus a summary table.
The design document cites these files, so each reported number must come from a run that is saved in the repo.

## 7. Transcripts for the design document

The design document needs three transcripts that show meaningfully different behaviors.

| Transcript | What it shows |
|---|---|
| A success | A complete request, a valid plan with an applied and a potential discount, then a swap from the dropdown |
| A difficult or ambiguous case | A request with missing fields, one clarifying question, a plan, then a revision that changes one date |
| A failure-handling or safety case | An impossible budget that ends in a flagged partial plan, or an injection attempt that is refused |

Each transcript should include the step log, because it shows the tools, memory, and guardrails at work.
