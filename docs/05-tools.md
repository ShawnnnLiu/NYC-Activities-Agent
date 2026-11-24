# 05 Tools

The six tools and their roles are decided in the proposal.
Their inputs, outputs, and rules below are proposed.

| Tool | Role | On the critical path of every plan |
|---|---|---|
| `search_events` | Query the store for candidates on a date | Yes |
| `price_items` | List price, applied discount, and potential discount for this user | Yes |
| `get_travel` | Time, mode, and fare between two stops | Yes |
| `check_plan` | Validate timing, budget, and eligibility | Yes |
| `live_search` | Fallback when the store returns too few candidates | No |
| `save_profile` | Write a standing fact to the profile | No |

## 1. Rules for every tool

Every call goes through `planner/tools/registry.py`, whether the workflow or the model asked for it.

- **Validation:** arguments are checked against the tool's schema before the tool runs.
  A bad argument returns an error and never reaches the store.
- **Envelope:** a tool returns `{"ok": true, "data": ...}` or `{"ok": false, "error": {"code": "...", "message": "..."}}`.
  It never raises into the orchestrator.
- **Timeout:** every tool has one.
  Local tools get 2 seconds, `live_search` gets 8.
- **Caps:** the model may choose at most 3 tool calls per question turn, and `live_search` runs at most once per date per turn.
- **Logging:** every call emits a step event with the tool name, a summary of the arguments, result counts, status, and duration.
- **Read only by default:** only `save_profile` and `live_search` write to the store.
- **Determinism:** `price_items`, `get_travel`, and `check_plan` are pure functions of the store and their arguments, so they can be unit tested without a model.

## 2. `search_events`

Returns the candidates for one date: fixed-start events and open-window venue visits.

**Called by:** `retrieve_and_price`, and the model in `answer_question`.

**Input**

| Field | Type | Notes |
|---|---|---|
| `date` | date | Required |
| `window` | start and end minutes | Required |
| `start_neighborhood_id` | string | Required |
| `max_price_cents` | integer, nullable | The day cap. Null means no limit. |
| `interests` | list of strings | May be empty |
| `age_band` | string | |
| `include_nightlife` | boolean | |
| `exclude_ids` | list of candidate ids | Visited, disliked, or already picked |
| `limit` | integer | Default 60 |

**Hard filters, in SQL**

| Filter | Rule |
|---|---|
| Date | Events on that plan date. Venues open on that weekday. |
| Hours | A fixed event must start and end inside the window. A venue's hours, clipped to the window, must leave room for its visit length. |
| Area | The item's neighborhood is in Manhattan or Brooklyn and within 60 transit minutes of the start |
| Price | The list price is at or under the cap. Unknown prices pass this filter and are handled in pricing. |
| Age | The item's minimum age is allowed by the age band. An item with a minimum age is excluded when the band is unknown. |
| Nightlife | The `nightlife` category is excluded unless requested |
| Exclusions | Not in `exclude_ids` |

**Ranking**

1. Embed the interests as one string, through the embedding cache.
2. Score each survivor by cosine similarity with its stored embedding.
3. Sort by score and return the top `limit`.

With no interests, every score is 0 and results are ordered round-robin across categories, cheaper first.
If the embedding call fails, the score falls back to the share of interest words found in the title, category, and tags.

**Output**

- `candidates`: a list of the candidate object from [04](04-data-model.md#33-candidate), without prices.
- `filter_counts`: for each hard filter, how many more items would pass if that one filter were removed.
  The orchestrator turns these into "what to relax".
- `store_as_of`: the oldest fetch date among the returned items.

## 3. `price_items`

Returns the three price numbers for each item, for this user, on this date.

**Called by:** `retrieve_and_price`, `update_profile`, `check_plan`, and the model in `answer_question`.

**Input**

| Field | Type | Notes |
|---|---|---|
| `items` | list of `{candidate_id, date, start_min}` | `start_min` may be null before scheduling |
| `eligibility` | list of flags | |

**Rules**

1. Read the list price from the event or the venue.
   If it is unknown, return a price with every amount null and stop.
2. Collect the discount rules for the venue that match the date: weekday, date range, and time window.
   When `start_min` is null, rules with a time window are skipped here and handled as separate candidates, as described below.
3. Keep the rules the user qualifies for: `requires_flag` is null or in `eligibility`.
4. Among those with `needs_advance_step` set to 0, the one with the lowest resulting price is the **applied** discount.
   Discounts do not stack.
5. Among those with `needs_advance_step` set to 1, the one with the lowest resulting price is the **potential** discount.
   It is returned only if it beats the final price.
6. The final price is the list price minus the applied discount.

**Time-bound deals**

A rule with a time window, such as free entry on one evening a week, changes the price only at certain hours.
Before scheduling, the visit time is not known.
`retrieve_and_price` therefore adds one extra candidate per such rule, with the id `ven:<id>@<rule id>`, the deal's window as its available time, and the deal's price.
The scheduler treats it like any open-window item with a narrower window.
`check_plan` later reprices every pick at its scheduled start time, so a deal price can never survive outside its window.

**Output:** one price object from [04](04-data-model.md#34-price) per item.

**Open point:** whether a potential discount should also cover programs the user does not hold but could get.
This is listed in [10](10-milestones-and-open-decisions.md#3-open-decisions).

## 4. `get_travel`

Returns the time, mode, and fare between two stops.

**Called by:** the scheduler, the swap path, `check_plan`, and the model in `answer_question`.

**Input**

| Field | Type | Notes |
|---|---|---|
| `from_id`, `to_id` | neighborhood ids | The caller maps a candidate or the start to its neighborhood |
| `depart_min` | integer | Decides the period |

**Rules**

1. The period is `late` when the departure is at or after 23:00 or before 05:00, and `day` otherwise.
2. Within one neighborhood, return a fixed short walk.
3. Look up the pair and period in `travel_times`.
4. The mode is `walk` when a walk time exists and is 20 minutes or less, with a fare of 0.
   Otherwise the mode is `transit` with the table's time and fare.
5. If the pair is missing, estimate from the distance between the two centroids and set `estimated` to true.
   `check_plan` turns that into a warning.

**Output:** the fields of the leg object in [04](04-data-model.md#35-leg), without `from`, `to`, and `depart_min`.

The fare is a value in the table, taken from the official fare page at ingest with its date, not a constant in code.

## 5. `check_plan`

Validates a plan against the store, the constraints, and the profile.
It recomputes everything and trusts nothing the scheduler wrote.

**Called by:** `schedule_and_validate`, `repair`, `update_profile`, the swap path, `output_check`, and the evaluation harness.

**Input:** the plan, the constraints, the eligibility flags, and the age band.

**Output**

```json
{
  "ok_to_show": true,
  "within_budget": true,
  "violations": [],
  "warnings": [],
  "budget": {
    "limit_cents": 15000,
    "admissions_cents": 4200,
    "transport_cents": 900,
    "total_cents": 5100,
    "remaining_cents": 9900,
    "potential_savings_cents": 1700,
    "unknown_price_items": 0
  }
}
```

`ok_to_show` is true when there is no hard violation.
`within_budget` is true when there is no budget violation.
Every plan needs both, whether the agent built it or a swap produced it.
The budget is a hard constraint.
The two fields stay separate only so that repair can tell a budget problem from a timing problem and pick the right fix.

**Hard violations**

| Code | Check |
|---|---|
| `UNKNOWN_ITEM` | Every pick exists in the store |
| `OUT_OF_AREA` | Every pick is in Manhattan or Brooklyn |
| `DUPLICATE_ITEM` | No venue or event appears twice in the plan |
| `OUTSIDE_WINDOW` | Every pick starts and ends inside the free window of its date |
| `TIME_MISMATCH` | A fixed event's times equal the store's times |
| `VENUE_CLOSED` | An open-window visit is inside the venue's hours for that weekday |
| `DEAL_WINDOW_MISSED` | A time-bound deal's visit starts inside the deal's window |
| `OVERLAP` | No two picks on a date overlap |
| `NOT_ENOUGH_TRAVEL_TIME` | The end of one pick plus the leg, plus the arrival buffer for a fixed event, is no later than the start of the next |
| `AGE_RESTRICTED` | The pick's minimum age is allowed by the age band |
| `DISCOUNT_NOT_ELIGIBLE` | The applied rule's flag is in the user's eligibility |
| `DISCOUNT_NOT_USABLE` | The applied rule needs no advance step |
| `PRICE_MISMATCH` | The recorded price equals a fresh `price_items` result at the scheduled time |

**Budget violation**

| Code | Check |
|---|---|
| `OVER_BUDGET` | Known final prices plus all fares are at or under the budget, across all dates |

**Warnings**

| Code | Meaning |
|---|---|
| `UNKNOWN_PRICE` | A pick's price is not published, so the totals leave it out |
| `ESTIMATED_TRAVEL` | A leg came from the distance fallback |
| `TIGHT_CONNECTION` | Less than 10 minutes of slack before a fixed event, beyond the buffer |
| `LATE_RETURN` | The trip home departs in the late period |
| `STALE_DATA` | A pick's data is more than 7 days old |
| `END_TIME_ESTIMATED` | An event's end time is a category default, not from the source |

## 6. `live_search`

A fallback for a thin date.
It queries official sources live, normalizes the results with the same code as the batch pipeline, saves them to the store, and returns them as candidates.

**Called by:** `retrieve_and_price`, only when `search_events` returns fewer than 12 candidates.

**Input:** `date`, `window`, and `start_neighborhood_id`.

**Rules**

- **Allowlist:** only the official sources in [06](06-data-pipeline.md#2-sources).
  It never calls an undocumented endpoint and never fetches an arbitrary URL.
- **Same sanitization as ingest:** results pass through `normalize.py`, so only structured fields are stored.
- **Limits:** one call per date per turn, an 8 second timeout, and a cap of 100 new events per call.
- **Keys:** without a Ticketmaster key it uses the keyless sources only.
- **Failure:** a timeout or an error returns an empty list with `ok` set to false.
  The turn continues with what the store had.

**Output:** the new candidates, the number saved, and the sources that answered.

## 7. `save_profile`

Writes a standing fact to the user's profile.

**Called by:** `fill_constraints` and `update_profile`.

**Input**

| Field | Type | Notes |
|---|---|---|
| `profile_id` | string | |
| `add_flags`, `remove_flags` | lists of flags | Only flags from the known list are accepted |
| `age_band` | string, nullable | |
| `home` | text and neighborhood id, nullable | |
| `add_interests`, `remove_interests` | lists of strings | Each at most 40 characters |
| `add_visited`, `add_disliked` | lists of ids | |

**Rules**

- It accepts only the fields above.
  Free text other than short interest strings and the home label is rejected.
- A value that looks like an ID or card number is rejected.
- It returns the list of changes, and the reply tells the user what was saved.
- The request overrides the profile for one plan without changing the profile.
  Only a standing fact is saved.

**Output:** the updated profile and the list of changes.
