# 07 Front end and API

The screen layout and its behavior are decided: a chat window beside a day-by-day itinerary with tabs, a dropdown of alternatives on each event, three price numbers per item, a budget bar, and a step log.
The HTTP API, the event stream, and the component details are proposed.

The front end has no owner recorded yet.
This doc is the contract between whoever builds it and the orchestrator.

## 1. Screen layout (Decided)

```text
+--------------------------------+------------------------------------------------+
| Chat                           | Budget bar: $51 of $150   potential -$17       |
|                                +------------------------------------------------+
|  user message                  | [ Fri Dec 4 ] [ Sat Dec 5 ] [ Sun Dec 6 ]      |
|  agent reply                   +------------------------------------------------+
|   > step log (collapsible)     | 10:00  Leave Midtown        transit 18 min  $3 |
|                                | 10:18  Museum A             Upper East Side    |
|  user message                  |        $30  -$13 student = $17                 |
|  agent reply                   |        potential -$30 with Culture Pass        |
|   > step log                   |        [ Alternatives v ]                      |
|                                | 12:18  transit 25 min  $3                      |
|                                | 14:00  Afternoon Jazz       Harlem             |
|                                |        from $25                                |
|                                |        [ Alternatives v ]                      |
| [ message box        ] [Send]  | 16:00  Trip home            transit 22 min  $3 |
+--------------------------------+------------------------------------------------+
```

| Area | Shows |
|---|---|
| Chat | The conversation, with a collapsible step log under each agent reply |
| Day tabs | One tab per date in the plan, one day visible at a time |
| Timeline | The day's events in time order, with the travel leg between each pair |
| Event card | Time, title, neighborhood, the three price numbers, the source and its date, and the alternatives dropdown |
| Budget bar | Admissions plus transport across all days against the budget, with a per-day subtotal |
| Profile chip | The active profile's flags, with a way to view and clear the profile |

**Built as of 2026-12-01:** the budget panel sits above the day tabs. The top bar has a profile picker (Guest, saved profiles, + New profile) and a "Forget me" button that needs a second click; the plan panel shows what is saved for the active profile.

## 2. Behavior

### 2.1 Alternatives (Decided)

- Each event has a dropdown of alternatives that are already checked to fit the slot.
- Each alternative shows its price difference and travel difference against the current pick, and its own potential discount.
- Choosing one calls the swap endpoint and updates the day and the budget bar without a model call.
- The budget is a hard constraint.
  An alternative that would put the plan over budget is shown as unavailable, with the amount it would go over.
- An alternative that stops fitting after a neighboring swap is shown as unavailable too.
- Both cases read the `swap_safe` and `blocked_by` fields, and an alternative can become available again after another swap.
- Anything bigger than a swap goes through chat.

**Built as of 2026-11-30:** instead of a dropdown, each slot shows up to three options as cards side by side, stacked on a phone, with the pick highlighted.
An option that cannot be chosen is greyed out and says why.

### 2.2 Prices (Decided)

| Case | Display |
|---|---|
| No discount | The list price |
| Applied discount | List price, the discount with its label, and the final price |
| Potential discount | A separate line with a (-) amount, the program, and the advance step, marked not guaranteed |
| Ticket range | "$20 to $80 a ticket, counted at $80", never "from $20" as the charge |
| Unknown price | "Price not published", never $0 |
| A party of two or more | "$60 for 2 ($30 for you)" |
| An estimate | The amount followed by "estimate" |

Every price links to its source and shows the date it was fetched or verified.

**Built on 2026-11-26:** each stop also shows its price basis, such as "Adult, bought at the box office", any mandatory fee, notes on the price, and "price checked" with the date of the last confirmation.
**Changed on 2026-11-30:** notes on the counted price come first and carry no label, such as "The students price is counted for your ticket only; the others pay $30".
Only the conditions that are not counted, such as student or senior prices the user did not claim or pay-what-you-wish without a minimum, end in "(not counted)".
Each alternative shows how much it changes the trip total, including fares, or why it cannot be chosen: over the limit by an amount, the schedule, or a duplicate.
An alternative without a published price can be chosen, and its cost change reads "unknown".

### 2.3 Budget bar (Decided)

- The total is known final prices plus fares, across all days.
- Potential savings are shown beside the total and are never subtracted from it.
- When picks have unknown prices, the bar says how many are left out of the total.
- With no budget limit, the bar shows the running total only.

**Built on 2026-11-26:** the panel shows the planned total against the limit with a status badge (Verified, Estimated, Not confirmed, or No limit, with the reason on hover), the sentence the budget was read as, rows for admissions, fares, the meal allowance, the held-back amount, the estimated part, and what is unallocated, a red line for any unknown price, and the categories the budget does not include.
When a planned stop has no published price, the badge reads "Not confirmed", the red line says how many stops have no published price and that the plan can't be confirmed to fit the limit, and "Unallocated" becomes "Left for unpublished prices", the limit minus the published total.
Each such stop reads "Price not published".
A day with a per-day limit shows "Day total $X of $Y".
**Changed on 2026-11-30:** a bar under the planned total fills with the total's share of the limit.
When the total is over the limit, the bar turns red and an "Over by" row replaces "Unallocated" or "Left for unpublished prices".
If a stop also has no published price, the red line says the plan may be more than that amount over the limit.
A budget status of `over_limit` shows the badge "Over limit".
Under the budget, a "Remembered:" line lists the kinds of activity the planner leaves out or favours, such as "Leaving out museums · Favouring markets and food".
The message and session responses carry these lines as `preferences`.
A mostly free day shows its note, such as "Few listings fit this day after leaving out museums." or, when the money left is what stops it, "Other listings fit the free time, but each would cost more than the $2 left in the budget for this day, travel included.", followed by any suggestions as "To get more options: ...".
When the health check reports a missing key or an empty store, a banner at the top says how to fix it.

### 2.4 Step log (Decided)

The step log renders the step events from [03](03-orchestration.md#9-step-events-proposed) as they arrive.
Each line is the event's `label`, with an icon for its `kind` and a mark for its `status`.
It is the main evidence in the demo that tools, memory, and guardrails are running.

**Built as of 2026-11-30:** the step log appears under the reply when the turn ends, collapsed as "N steps", because the message endpoint does not stream.

### 2.5 States the screen must handle (Proposed)

| State | What the user sees |
|---|---|
| First visit | Example requests to click, and a one-line description of what to include: dates, hours, starting point, budget, discount cards |
| Turn running | The step log filling in live, the send button disabled, and days appearing in the itinerary as each one is validated |
| Clarifying question | The question in chat, with the fields already understood shown as chips |
| Partial plan | The affected day marked, with the "what to relax" suggestions as clickable prompts |
| Empty day | A message on the day's tab saying nothing fit, with the same suggestions |
| Refusal | A short reply that says what the agent can do |
| Error | A retry button. The plan on screen is unchanged. |
| Warnings | Inline on the item or leg they belong to, such as an estimated travel time or stale data |
| Late night | The trip home shown as its own row, with the late-night travel time |

The rubric asks that a new user can use the agent with no instructions, so the first-visit state matters as much as the plan view.

**Built as of 2026-11-30:** a running turn shows "Planning…" with the send button disabled, and the plan changes when the turn ends.
A clarifying question has no chips, and the "what to relax" suggestions are plain text, not clickable prompts.
An empty day centers the suggestions under its message.
An error is a chat line asking the user to try again, with no retry button.

## 3. API (Proposed)

All routes are under `/api`.
The same FastAPI app serves the built front end at `/`.

| Method and path | Purpose |
|---|---|
| `GET /api/health` | Built. Cheap local checks: Python, the store and its listings coverage and age, whether a Gemini key is set and where it came from, and the live lookup log. Makes no external call. |
| `POST /api/diagnostics/connectivity` | Removed, because any web page could call it with a cross-origin POST and spend the Gemini quota. `python -m planner.doctor --online` makes the same real calls from the terminal |
| `GET /api/profiles` | Built. List profiles for the picker |
| `GET /api/profiles/{id}` | Built. Read a profile |
| `PUT /api/profiles/{id}` | Built. Create a profile or edit flags, age band, home, or interests; body `{"display_name": ..., "updates": {...}}` checked by `save_profile` |
| `DELETE /api/profiles/{id}` | Built. Clear a profile; its sessions are kept as guest sessions |
| `POST /api/sessions` | Start a session, for a profile when the body has `profile_id` |
| `GET /api/sessions/{id}` | Full session state: constraints, plan, turns, step events |
| `POST /api/sessions/{id}/messages` | Send a message and stream the turn |
| `POST /api/sessions/{id}/swap` | Choose an alternative |

**Built as of 2026-12-01:** all routes above except streaming. One `PUT` replaces the proposed `POST` and `PATCH`, because the front end picks the profile id from the name.

### 3.1 Sending a message

Request:

```json
{"text": "I'm free Saturday 10 am to 9 pm near Times Square, $150, student ID"}
```

The response is a server-sent event stream.
The browser's `EventSource` only supports GET, so the front end reads this stream with `fetch` and a stream reader.

| Event | Data | When |
|---|---|---|
| `step` | One step event | As each step finishes |
| `plan` | The whole plan object | After each date is validated, so the itinerary fills in day by day |
| `reply` | `{"turn_id", "outcome", "text", "plan", "constraints", "profile_changes"}` | Once, at the end |
| `error` | `{"message"}` | Instead of `reply` when the turn fails. The stored state is unchanged. |

```text
event: step
data: {"seq": 1, "node": "input_check", "kind": "guardrail", "status": "ok", "label": "Checked the request", "duration_ms": 610}

event: step
data: {"seq": 4, "node": "retrieve_and_price", "kind": "tool", "tool": "search_events", "status": "ok", "label": "Searched events for Sat, Dec 5", "detail": {"returned": 42}, "duration_ms": 35}

event: plan
data: {"plan_id": "p_0031", "version": 1, "status": "valid", "days": []}

event: reply
data: {"turn_id": "t_0142", "outcome": "valid_plan", "text": "Here is your Saturday."}
```

Status codes before the stream starts:

| Code | Meaning |
|---|---|
| 400 | Empty message |
| 404 | Unknown session |
| 409 | A turn is already running for this session |

**Built as of 2026-11-30:** the endpoint does not stream.
It answers once, when the turn ends, with `{"turn_id", "outcome", "text", "plan", "constraints", "events"}`.

### 3.2 Swapping

Request:

```json
{
  "date": "2026-12-05",
  "slot_id": "2026-12-05#1",
  "candidate_id": "ven:51",
  "plan_version": 4
}
```

Response:

```json
{
  "plan": {},
  "warnings": []
}
```

`plan` is the full updated plan from [04](04-data-model.md#36-plan), with a new version.

| Code | Meaning |
|---|---|
| 200 | The swap was applied |
| 404 | Unknown session |
| 409 | A turn is running, or `plan_version` is out of date. The front end reloads the session. |
| 422 | The option is not in the slot, does not fit the schedule, or would put the plan over budget. The plan is unchanged. |

### 3.3 Types

The Pydantic models in `planner/models.py` are the single definition.
FastAPI publishes them as an OpenAPI schema, and the front end generates its TypeScript types from that, so the two sides cannot drift.

**Built as of 2026-11-30:** the front end is plain JavaScript with no build step, so no types are generated.
It reads the JSON as `planner/models.py` defines it.

## 4. What the front end must not do

- It never computes a price, a total, or a time.
  It renders what the plan object says.
- It never decides whether a swap is allowed.
  It reads `swap_safe` and the response codes.
- It never sends profile details anywhere except this API.
