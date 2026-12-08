# 07 Front end and API

The screen layout and its behavior are decided: a chat window beside a day-by-day itinerary with tabs, a dropdown of alternatives on each event, three price numbers per item, a budget bar, and a step log.
The original design and legacy behavior are retained below, with the current React behavior called out separately. Profile management and the event stream remain proposed.

See the [frontend README](../frontend/README.md) for the workspace structure and development commands.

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

**Legacy frontend (built as of 2026-12-01):** the budget panel sits above the day tabs. The top bar has a profile picker (Guest, saved profiles, + New profile) and a "Forget me" button that needs a second click; the plan panel shows what is saved for the active profile.

**React workspace:** users can start as guests or select a shared saved profile, with optional presets and a description. After the session starts, the Assistant shows the conversation and read-only Trip context, with the original submitted request available separately. The itinerary and budget appear when the backend returns a plan. Day tabs appear for multi-day plans. The Saved memory disclosure in the workspace header lets linked sessions view, edit, or delete their saved profile. Edits apply to future trips and deletion keeps existing trip sessions.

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
- The reply to the first plan in a conversation ends with the fixed sentence "Tap any choice in the panel to switch it.", added by code rather than written by the model, so a front end can find it by its exact words and reword or replace it.
  No other reply mentions switching choices.
  The React workspace replaces it with a line saying the alternatives, when there are any, are listed under each stop in the itinerary.

**Legacy frontend:** instead of a dropdown, each slot shows up to three options as cards side by side, stacked on a phone, with the pick highlighted.
An option that cannot be chosen is greyed out and says why.

**React workspace:** Pricing and Alternatives share a collapsible area under the selected activity. Alternatives shows a count and is hidden when there are no choices. Available choices show backend-provided cost and travel changes, and blocked choices show the reason. The itinerary and budget update after the swap succeeds.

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

**Legacy frontend:** each stop also shows its price basis, such as "Adult, bought at the box office", any mandatory fee, notes on the price, and "price checked" with the date of the last confirmation.
Notes on the counted price come first and carry no label, such as "The students price is counted for your ticket only; the others pay $30".
Only the conditions that are not counted, such as student or senior prices the user did not claim or pay-what-you-wish without a minimum, end in "(not counted)".
Each alternative shows how much it changes the trip total, including fares, or why it cannot be chosen: over the limit by an amount, the schedule, or a duplicate.
An alternative without a published price can be chosen, and its cost change reads "unknown".

**React workspace:** the Pricing disclosure shows admission, fees, applied and potential discounts, group totals, pricing evidence, and source links when available. NYC Parks attribution appears next to the listing.

### 2.3 Budget bar (Decided)

- The total is known final prices plus fares, across all days.
- Potential savings are shown beside the total and are never subtracted from it.
- When picks have unknown prices, the bar says how many are left out of the total.
- With no budget limit, the bar shows the running total only.

**Legacy frontend (built on 2026-11-26):** the panel shows the planned total against the limit with a status badge (Verified, Estimated, Not confirmed, or No limit, with the reason on hover), the sentence the budget was read as, rows for admissions, fares, the meal allowance, the held-back amount, the estimated part, and what is unallocated, a red line for any unknown price, and the categories the budget does not include.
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

**React workspace:** the segmented bar separates expenses such as admissions and transit. It shows remaining budget, coverage, status, and confirmed admission savings separately from potential savings.

### 2.4 Step log (Decided)

The proposed streamed log would render the step events from [03](03-orchestration.md#9-step-events-proposed) as they arrive.
Each line is the event's `label`, with an icon for its `kind` and a mark for its `status`.
It is the main evidence in the demo that tools, memory, and guardrails are running.

**Built:** the step log appears collapsed under the reply when the turn ends. React shows event labels, categories, statuses, tool names, selected details, and recorded durations. The message endpoint does not stream.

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

**Legacy frontend:** a running turn shows "Planning…" with the send button disabled, and the plan changes when the turn ends.
A clarifying question has no chips, and the "what to relax" suggestions are plain text, not clickable prompts.
An empty day centers the suggestions under its message.
An error is a chat line asking the user to try again, with no retry button.
An `emergency` reply is plain text that says to call 911.
A `crisis` reply is plain text with the 988 number and site in it.

**React workspace:** a pending indicator appears while a turn runs. Trip context is available during clarification, including before the first plan. If clarification is pending or a known inconsistency is detected, the UI labels the displayed itinerary as awaiting revision and pauses swaps. Refreshing the page restores the active guest session and its completed execution records.
An `emergency` reply shows a filled "Call 911" button under the text.
A `crisis` reply shows buttons under the text to call 988, text 988, and open the chat at 988lifeline.org.

## 3. API (Proposed)

All routes are under `/api`.
FastAPI serves the React build at `/` and the original frontend at `/legacy/`. Without a build, the original frontend also serves `/`.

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
| `POST /api/sessions/{id}/messages` | Send a message and stream the turn. A body over 20,000 characters is a 422 and is not stored; a message over 2,000 characters is answered with a request to shorten it |
| `POST /api/sessions/{id}/swap` | Choose an alternative |

**Built as of 2026-12-01:** all routes above except streaming. One `PUT` replaces the proposed `POST` and `PATCH`. React generates opaque profile IDs and the legacy interface derives IDs from names.

### 3.1 Sending a message

Request:

```json
{"text": "I'm free Saturday 10 am to 9 pm near Times Square, $150, student ID"}
```

The proposed response below is a server-sent event stream. The implemented endpoint returns a single response when the turn ends.
In the proposal, the browser would read the stream with `fetch` and a stream reader because `EventSource` only supports GET.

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
It answers once, when the turn ends, with `{"turn_id", "outcome", "text", "plan", "constraints", "preferences", "events"}`.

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

The Pydantic models in `planner/models.py` define the backend shapes. FastAPI publishes OpenAPI for the HTTP routes. The React client declares the response fields it reads in `frontend/workspace/src/lib/api.ts`. The legacy frontend reads JSON directly.

## 4. What the front end must not do

- It takes prices, plan totals, and times from the backend. It summarizes backend-provided deltas and savings without repricing activities.
- It never decides whether a swap is allowed.
  It reads `swap_safe` and the response codes.
- Guest planning starts without a profile ID and makes no profile writes.
