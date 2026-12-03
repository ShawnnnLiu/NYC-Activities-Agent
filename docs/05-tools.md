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

Returns the candidates for one date: fixed-start events, drop-in events, and open-window venue visits.

**Called by:** `retrieve_and_price`, and the model in `answer_question`.

**Built:** `planner/tools/search_events.py`, on 2026-11-24, with the request and result shapes in `planner/models.py`.

**Input**

| Field | Type | Notes |
|---|---|---|
| `date` | date | Required |
| `window` | start and end minutes | Required |
| `start_neighborhood_id` | string | Required |
| `max_price_cents` | integer, nullable | The day cap. Null means no limit. |
| `interests` | list of strings | May be empty. At most 10, each at most 40 characters. |
| `age_band` | string | `unknown`, `under_18`, `18_to_20`, or `21_plus` |
| `include_nightlife` | boolean | |
| `exclude_ids` | list of candidate ids | Visited, disliked, or already picked |
| `exclude_categories` | list of categories | Kinds the user left out |
| `named_titles` | list of strings | Titles of the places the user insists on, matched by the orchestrator. At most 50. |
| `limit` | integer | Default 60 |

**Hard filters**

The date filter runs in SQL, together with the visitable flag and weekday for venues.
The other filters run in code over that date's rows, one named function each, so every count in `filter_counts` is exact.
A date holds a few hundred rows at most, so this costs nothing measurable.

| Filter | Rule |
|---|---|
| Date | Events on that plan date. Visitable venues with hours on that weekday. |
| Hours | A fixed event must start and end inside the window. A drop-in event's span or a venue's hours, clipped to the window, must leave room for the visit length. |
| Area | The item's neighborhood is within 60 transit minutes of the start. Every neighborhood in the store is in Manhattan or Brooklyn. |
| Price | The list price, or for a venue the lowest price any of its discounts gives on the date, is at or under the cap. Unknown prices pass this filter and are handled in pricing, which applies only the discounts the user holds. |
| Age | The item's minimum age is at most the youngest age in the band: 0 for `under_18`, 18 for `18_to_20`, 21 for `21_plus`. An item with a minimum age is excluded when the band is unknown. |
| Nightlife | The `nightlife` category is excluded unless requested |
| Exclusions | Not in `exclude_ids` |

The area filter reads the minutes from `travel_times`.
For a pair the table lacks, which is every pair until that table is built, it uses the straight-line distance between the two centroids at the average subway speed of 28 km/h (17.4 mph).
Real trips are slower than that, so the estimate drops only items that are clearly too far, such as Coney Island from Washington Heights.
`check_plan` remains the real timing check.

**Ranking**

1. Trim and lowercase the interests and drop repeats.
2. Embed each interest separately, through the embedding cache, in one API call for the ones not cached yet.
3. Score each survivor by its cosine similarity to its closest interest, and report that interest as `closest_interest`.
4. Sort by score, then by candidate id so ties are stable.
5. Move every item whose title is in `named_titles` to the front, keeping their order, and return the top `limit`.
   A place the user insists on is never cut by the limit or by the shortlist after it, whatever its score or price rank.

Each interest is embedded on its own because a combined string blurs them.
In a check on 2026-11-24, "jazz" alone ranked Smoke, Small's, and Birdland first at about 0.74, and "modern art" alone ranked MoMA first at 0.74.
"jazz and modern art" as one string dropped the best score to 0.68 and interleaved the two lists.

Scores rank well but do not tell a real match from a near miss.
Over the whole store, each query's scores have a mean near 0.6 and a standard deviation between 0.02 and 0.06.
Real matches for "history", such as Federal Hall, Bowling Green, and the Old Stone House, sit 2.4 to 3.4 standard deviations above that mean.
False matches land in the same range: Birdland Jazz Club for "birdwatching" and Carnegie Hall for "comedy" at 2.7, and Top of the Rock for "rock climbing" at 3.6.
No threshold, raw or standardized, separates them, so retrieval makes no relevance claim.
`closest_interest` is the nearest interest only, and the selection and explanation steps must judge from the title whether an item really fits.
On a date with no jazz, a Zumba class still has "jazz" as its closest interest.

With no interests, every score is 0 and results are ordered round-robin across categories in alphabetical order, cheapest known price first and unknown prices last.
Named places still come first.
If the embedding call fails, the score falls back to the share of an interest's content words found in the title, category, and tags, taking the best interest.

**Output**

- `candidates`: a list of the candidate object from [04](04-data-model.md#33-candidate), without prices.
- `ranking`: `embedding`, `keyword` when the embedding fallback ran, `category_round_robin` with no interests, or `none` when nothing passed the filters.
  The step log shows it, so a quota failure is visible.
- `filter_counts`: for each hard filter except the date, how many more items would pass if that one filter were removed.
  The date is the user's choice, not something to relax.
  The orchestrator turns these into "what to relax".
- `store_as_of`: the oldest fetch date among the returned items.

**Why an item is missing:** `listings_on` takes the same request and returns every item on the date with the names of the hard filters it fails, its description words, and, when it fails none, its candidate.
The orchestrator uses it to say why a place the user asked for, or a listing for one of their interests, is not in the plan, with the same filters the search applied.

## 3. `price_items`

**Built on 2026-11-26:** `planner/tools/price_items.py` prices each candidate for the party on the date, with the user's flags, and returns the status, totals, and evidence fields in [04](04-data-model.md#34-price).
Rules 2 to 6 below are implemented with three refinements: a rule that needs a card covers one ticket in a group; a pay-what-you-wish rule applies at its published minimum and, without one, stays a condition while the full price is counted; and a rule with a time window applies only when the visit's start time is known and inside it.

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
   When `start_min` is null, rules with a time window are skipped here and handled by the prices for each start time, as described below.
3. Keep the rules the user qualifies for: `requires_flag` is null or in `eligibility`.
4. Among those with `needs_advance_step` set to 0, the one with the lowest resulting price is the **applied** discount.
   Discounts do not stack.
5. Among those with `needs_advance_step` set to 1, the one with the lowest resulting price is the **potential** discount.
   It is returned only if it beats the final price.
6. The final price is the list price minus the applied discount.

**Time-bound deals**

A rule with a time window, such as free entry on one evening a week, changes the price only at certain hours.
Before scheduling, the visit time is not known.

**Built on 2026-11-30:** `prices_by_start` splits the day at every deal window's edges and prices the venue once for a visit starting in each range.
`retrieve_and_price` stores the ranges on the candidate as `prices_by_start`, and `price` stays the price for an unknown start, which leaves every time-bound deal as a condition.
Whenever a stop is placed at a time (scheduling, an alternative's evaluation, a swap, or rebuilding the plan), it takes the price for its start, so a deal applies only inside its window and never survives outside it.
The scheduler tries the start of each later range too, so an open visit waits for a cheaper window in the same free time instead of starting as early as it can.
A deal that needs a ticket in advance becomes a potential saving, and one that does not lowers the counted cost.
The planned extra candidates with ids `ven:<id>@<rule id>` were not built, so the scheduler does not move a visit into a deal's window.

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
2. Within one neighborhood, return a fixed short walk and set `estimated` to true, because the stops' exact places are not used.
3. Look up the pair and period in `travel_times`.
4. The mode is `walk` when a walk time exists and is 20 minutes or less, with a fare of 0.
   Otherwise the mode is `transit` with the table's time and fare.

**Built on 2026-11-30:** the user's walking limit (`max_walk_min`, 20 by default) is a ceiling, never a reason to walk.
A walk within it is taken when it is 20 minutes or less or no slower than transit.
When the budget cannot pay for a transit round trip for the party on each date, every walk within the limit is taken to save the fares.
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
| `ESTIMATED_TRAVEL` | A leg came from the distance fallback or the fixed walk inside one neighborhood |
| `TIGHT_CONNECTION` | Less than 10 minutes of slack before a fixed event, beyond the buffer |
| `LATE_RETURN` | The trip home departs in the late period |
| `STALE_DATA` | A pick's data is more than 7 days old |
| `END_TIME_ESTIMATED` | An event's end time is a category default, not from the source |

## 6. `live_search`

**Built:** `planner/live/lookup.py` and `planner/live/fetcher.py`, on 2026-11-26.
It runs for stale, missing, or thin listings and for stale venue prices, not only for a thin date.
The triggers, freshness rules, and limits are in [06](06-data-pipeline.md#8a-live-lookup-built-on-2026-11-26).
The text below is the original proposal.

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
