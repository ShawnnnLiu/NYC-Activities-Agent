# 10 Milestones and open decisions

## 1. Dates

| What | When | Notes |
|---|---|---|
| Proposal | Mon, Nov 16, 2026 | Deadline passed. The latest local copy is in `docs/reference`. |
| Demo-ready | Mon, Dec 7, 2026, in class | Every team must be prepared. Presenters are picked at random that day. |
| Possible demo day | Mon, Dec 7 or Mon, Dec 14 | 20 minutes, with about 10 minutes of live demo. No late days. |
| Final code and design document | Mon, Dec 14, 2026, 11:59 PM ET | A zip with a README, and a PDF. Late days need every member to have one. |
| Participation survey | End of project | Completed by every member |

## 2. Milestones

### 2.1 From the proposal (Decided)

| Week | Work |
|---|---|
| 1 | Data pipeline, SQLite schema, first event snapshot, retrieval, and the pricing, travel, and `check_plan` tools, with unit tests |
| 2 | The orchestration loop, repair logic, guardrails, and the front end |
| 3 | Run the full evaluation, fix the main failures, and prepare the final demo |

The proposal gives no calendar dates for these weeks.
Counting from the proposal deadline, week 1 is Nov 17 to 23, week 2 is Nov 24 to 30, and week 3 is Dec 1 to 7.
Thanksgiving is Thursday, Nov 26, inside week 2.

As of Nov 23, this folder contains the spec and no code.
The team's progress on week 1 is not recorded here.

### 2.2 Build order for orchestration (Proposed)

This order lets orchestration move without waiting for real data.

| Step | Work | Depends on |
|---|---|---|
| 1 | Agree the contracts in [04](04-data-model.md) with the team and write `models.py` | Team review |
| 2 | A small seeded test database and a fake model client | Step 1 |
| 3 | The scheduler and the alternatives rules, with unit tests | Step 2 |
| 4 | `check_plan`, with unit tests for every violation code | Step 2 |
| 5 | The model client, ported from HW3, with the live-path retry rules | None |
| 6 | `input_check` and `fill_constraints`, with their per-node test sets | Step 5 |
| 7 | The per-date loop: retrieve, select, schedule, repair, and the greedy fallback | Steps 3, 4, 6 |
| 8 | `explain`, `output_check`, and the five outcomes end to end | Step 7 |
| 9 | Step events and the streamed message endpoint | Step 8 |
| 10 | The swap endpoint | Steps 3, 4 |
| 11 | `answer_question` and `update_profile` | Step 8 |
| 12 | Hooks for the evaluation harness, and a first full run | Step 9, real data |

Steps 3 and 4 are pure code and carry most of the correctness, so they come first.

### 2.3 What other areas must hand over, and when

| Needed by orchestration | From | Needed before |
|---|---|---|
| Agreed contracts | Everyone | Step 1 |
| `search_events`, `price_items`, `get_travel` against real data | Tools and data | Step 12, since the fake versions cover steps 2 to 11 |
| A store with at least one full week of events, venues, and discount rules | Data | The first evaluation run |
| A front end that reads the event stream | Front end | The first demo rehearsal |

## 3. Open decisions

Each row is something this spec assumed in order to be complete.
The recommendation is what the docs currently describe.
A recommendation that starts with "Proposed, awaiting team sign-off" is what the code does today, and the team has not agreed to it yet.

### 3.1 For the team

| # | Decision | Recommendation | Why it matters |
|---|---|---|---|
| 1 | Who owns data, tools, front end, guardrails, and evaluation | Assign now | Only orchestration has an owner on record |
| 2 | Sign-off on the contracts in [04](04-data-model.md) and the API in [07](07-frontend-and-api.md) | Review together once, then freeze | Every area codes against these shapes |
| 3 | Front-end stack | React with Vite, served by FastAPI | The alternatives dropdown and day tabs need a real component framework |
| 4 | Which model ids, and their free-tier limits | Record the limits from AI Studio on a free-tier project, then pick | The agent must work on a free model, and the call budget depends on the limits |
| 5 | Nightlife: keep or drop | Decide at the end of week 2, based on whether any source gives usable prices and ages | It adds an age check, past-midnight scheduling, and unknown prices |
| 6 | Niche sources | Official sources first, niche only after the terms are read | They are fragile and optional |
| 7 | The demo's frozen date and store | Pick a `PLANNER_TODAY` and rebuild the store a day or two before Dec 7 | The Parks feed only reaches two weeks ahead |

### 3.2 For orchestration

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| 8 | Orchestration runtime | Settled: LangGraph, see 3.5 | Plain Python nodes over a typed state |
| 9 | Guard and extraction as one call or two | Two, for separate measurement and cheaper refusals | One call, if rate limits bite |
| 10 | Question route | A bounded tool loop of at most 3 calls | Answer from the current plan only, with no tools |
| 11 | Repair order | Code first, then one model reselection, cap of 2 per date | Model first |
| 12 | Selection fallback | Greedy code-only selection when the model fails | Fail the date |
| 13 | Budget split across dates | Proposed, awaiting team sign-off (since 2026-11-26): split the money only after every date's feasible plans are compared, keeping an empty day as an option, see [03](03-orchestration.md#411-the-per-date-loop-and-the-shared-budget) | A hard day cap with a small reserve for later dates, plus a soft even target, or plan all dates in one model call |
| 14 | Trip home | Planned, shown, and budgeted, but allowed to end after the free window | Require it inside the window |

### 3.3 For pricing and data

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| 15 | Items with an unknown price | Proposed, awaiting team sign-off (since 2026-11-30): with or without a limit, an item with no published price can be picked and counts as unknown, never as $0. The selection prompt prefers a priced item when two suit the user equally well. With a limit, the budget status is `unverified` and the reply and the panel say the plan can't be confirmed to fit. | Exclude them whenever a budget limit is set. Tried until 2026-11-30: only 7 venues and 13 free events have prices, so a budgeted day had 3 to 7 options and almost no events. |
| 16 | Scope of potential discounts | Only programs whose flag the user already has | Also programs the user could get, such as a resident without an IDNYC card |
| 17 | Ticket price ranges | Proposed, awaiting team sign-off (since 2026-11-26): budget a range at its top price for every ticket and show it as a range, because the cheapest ticket is not a confirmed payable price. A range with no top price counts as unknown. | Budget the cheapest listed ticket and label it "from", or budget the midpoint |
| 18 | Party size | Proposed, awaiting team sign-off (since 2026-11-26): plans cover 1 to 10 people. Every ticket is counted, a personal discount covers the user's ticket only, and a budget for two or more people asks whether it is shared or per person. | One person in v1 |
| 19 | Start location outside Manhattan and Brooklyn | Ask for a starting point inside the two boroughs | Accept any start and add travel from it |
| 20 | Events from sources with no price field | Proposed, awaiting team sign-off (since 2026-11-26): an event is free only when its own listing says so without conditions. Every other event price is unknown. | Also accept a source-wide price that a cited page states, or assume free |
| 21 | Travel time table | A calibrated estimate first, with its error measured | A routing API in batch |
| 22 | Profiles | A picker with no accounts | Real sign-in |
| 23 | A category for sights such as observation decks, bridges, and landmarks | Add `landmark` to the fixed list when the curated venues are written. Today 209 of the 313 Wikivoyage venues fall in `other`, most of them sights. | Leave sights in `other` |
| 24 | Budget currency and reading | Proposed, awaiting team sign-off (since 2026-11-26): budgets are in US dollars only, and a budget in another currency gets a request for dollars. A budget is read as shared or per person and per date or for the whole plan, with an optional meal allowance and reserve, see [04](04-data-model.md#31-constraints). | Convert other currencies at a stated rate |

### 3.4 Carried from earlier discussions

These were written into the Nov 14 drafts as assumptions and were not confirmed one by one.
Both are now in the proposal.

- A small user profile.
- Store-first retrieval with a live fallback.

### 3.5 Settled since the first version of this spec

| Date | Decision |
|---|---|
| 2026-11-23 | The budget is a hard constraint. This replaces the earlier assumption that an over-budget swap is flagged and allowed. A swap that would go over budget cannot be chosen. |
| 2026-11-24 | Neighborhoods are the city's community districts: 33 areas in Manhattan and Brooklyn, with official boundaries. See [04](04-data-model.md#21-neighborhoods). |
| 2026-11-24 | `search_events` embeds each interest separately and scores an item by its closest interest. See [05](05-tools.md#2-search_events). |
| 2026-11-24 | The "Street Event" permit type is dropped from ingest. See [06](06-data-pipeline.md#22-notes-per-source). |
| 2026-11-23 | The orchestration runs as a LangGraph graph, with each node a plain function over the turn state. |
| 2026-11-24 | Each slot shows three options, the pick and two alternatives, that the user switches between. See [03](03-orchestration.md#49-alternatives). |

## 4. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Free-tier rate limits | Slow or failed demo turns, and an evaluation that cannot finish | Few calls per turn, a code fallback for selection and explanation, a reply cache for evaluation, and evaluation started early |
| A weak free model returns malformed output | Invalid selections | Schema validation, id checks, one retry, then the greedy fallback |
| Too little priced data | The "real price" claim is thin | Put the curated venues and discount rules first |
| Thanksgiving in week 2 | Less time for the orchestration loop and front end | Start the pure-code parts now, against fake tools |
| Stale or cancelled events on demo day | A plan that names something that is not happening | Rebuild the store right before the demo, show fetch dates |
| The Parks dataset on Open Data is stale | A planned source is unusable | Use the live Parks feed, as [06](06-data-pipeline.md#2-sources) describes |
| Travel times are estimates | Schedules that look valid but are not | Measure the error and keep the arrival buffer |
| Scope creep from nightlife and niche sources | The core plan loop is late | Both are optional and have a decision point |
| The contracts change late | Rework across every area | Review and freeze them first |
