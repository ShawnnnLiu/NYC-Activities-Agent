# 04 Data model

This doc defines the tables in the store and the JSON shapes that move between the tools, the orchestrator, the API, and the front end.

**Decided:** one SQLite file with three layers, hard filters followed by embedding ranking for events, exact lookup for discounts, three price numbers per item, flags in the profile and never ID numbers.

**Proposed:** every table, column, enum, and JSON shape below.
The shapes are the contract between team members, so they need a review before code depends on them.

## 1. The three layers (Decided)

| Layer | Tables | Changes | Written by |
|---|---|---|---|
| Knowledge base | `neighborhoods`, `place_aliases`, `venues`, `venue_hours`, `events`, `discount_rules`, `travel_times` | At ingest | The batch pipeline, and `live_search` for events |
| Session state | `sessions`, `turns`, `step_events`, `swap_log` | Every turn | The orchestrator |
| User profile | `profiles` | When the user states a standing fact | `save_profile` |

Two support tables sit beside them: `embedding_cache` and `ingest_runs`.

## 2. Tables

Types are SQLite types.
"Min" columns hold minutes from midnight, as defined in [02](02-architecture.md#6-conventions-proposed).

### 2.1 `neighborhoods`

A neighborhood is one of the city's community districts, a choice settled on 2026-11-24.
There are 12 in Manhattan, 18 in Brooklyn, and three park areas the city numbers separately: Central Park, Prospect Park, and the Brooklyn part of Gateway National Recreation Area, 33 in all.
The official boundaries place any item with coordinates, and the permitted-events dataset names a community board for every event, which is its only location data.
The boundaries and the land centroids are in `data/reference/community_districts.geojson`, and the display names are in `data/curated/neighborhoods.csv`.

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT, primary key | The borough and the district number, such as `mn-05` for Midtown or `bk-01` for Williamsburg and Greenpoint |
| `district` | INTEGER | The city's community district code, such as 105. Central Park is 164 and Prospect Park is 355. |
| `name` | TEXT | Display name |
| `borough` | TEXT | `manhattan` or `brooklyn` |
| `lat`, `lon` | REAL | Centroid of the district's land area, so a waterfront district's centroid does not fall in the harbor |
| `source_url`, `verified_at` | TEXT | The page the district's neighborhoods were read from, and when |

### 2.2 `place_aliases`

Maps what users type to a neighborhood.
It covers neighborhood names, common spellings, and landmarks such as "Times Square".
The first version holds the neighborhoods and landmarks that Wikipedia's lists of community boards name for each district.
It also holds the short names Wikipedia's articles give for a few landmarks, such as "the Met" and "Grand Central", each with that article's revision.
A neighborhood split across districts, such as Chinatown, maps to the district where it is listed without "part of".

| Column | Type | Notes |
|---|---|---|
| `alias` | TEXT, primary key | Lowercase |
| `neighborhood_id` | TEXT | References `neighborhoods` |
| `source_url`, `verified_at` | TEXT | |

### 2.3 `venues` and `venue_hours`

A venue is a place.
A venue with `visitable` set can be planned as an open-window visit, such as a museum.
Other venues only host events.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER, primary key | |
| `source`, `source_id` | TEXT | Where the row came from and the source's own id, unique together. A load matches rows on these. |
| `name` | TEXT | |
| `summary` | TEXT, nullable | Sanitized, at most 300 characters |
| `address` | TEXT, nullable | |
| `lat`, `lon` | REAL, nullable | |
| `neighborhood_id` | TEXT | References `neighborhoods` |
| `category` | TEXT | From the category list in 2.10 |
| `visitable` | INTEGER | 1 if it can be an open-window candidate |
| `visit_min` | INTEGER | Typical visit length, required when `visitable` is 1 |
| `admission_cents` | INTEGER, nullable | General adult admission. Null means unknown. 0 means free. |
| `min_age` | INTEGER, nullable | Null means no limit |
| `url` | TEXT, nullable | |
| `image_url` | TEXT, nullable | A picture of the venue from its source, shown on the option card |
| `source_url` | TEXT | The page the admission and hours were read from |
| `fetched_at` | TEXT, nullable | When a pipeline source was fetched |
| `verified_at` | TEXT, nullable | Date a person last confirmed the admission and hours. Required when `visitable` is 1. |
| `embedding` | BLOB | 768 float32 values, required when `visitable` is 1, so venue visits can be ranked by interest like events |

Wikivoyage listings load as venues with `visitable` set to 0, because their prices and hours are unverified free text.
Only a curated row with verified hours and admission makes a venue visitable.

`venue_hours` has one row per venue per weekday it is open.

| Column | Type | Notes |
|---|---|---|
| `venue_id` | INTEGER | References `venues` |
| `weekday` | INTEGER | 0 is Monday |
| `open_min` | INTEGER | |
| `close_min` | INTEGER | Above 1440 when it closes after midnight |

### 2.4 `events`

An event is a dated happening with a start time.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER, primary key | |
| `title` | TEXT | Sanitized, at most 120 characters |
| `summary` | TEXT, nullable | Sanitized, at most 300 characters. Used for embeddings and the item detail view, not for the planning prompt. |
| `category` | TEXT | From the category list in 2.10 |
| `tags` | TEXT | JSON array of short strings |
| `venue_id` | INTEGER, nullable | References `venues` when the venue is known |
| `location_text` | TEXT | The location as the source gave it |
| `lat`, `lon` | REAL, nullable | |
| `neighborhood_id` | TEXT | References `neighborhoods`. An event that cannot be placed is not loaded. |
| `date` | TEXT | The plan date the event belongs to |
| `start_min` | INTEGER | |
| `end_min` | INTEGER | Above 1440 when it ends after midnight |
| `end_estimated` | INTEGER | 1 when the source gave no end time and the pipeline used a category default |
| `drop_in` | INTEGER | 1 for a drop-in event, as described below |
| `visit_min` | INTEGER, nullable | The time to budget for a drop-in event. Required when `drop_in` is 1. |
| `list_price_cents` | INTEGER, nullable | The cheapest listed general ticket. Null means unknown. 0 means free. |
| `price_max_cents` | INTEGER, nullable | The top of the range, when the source gives one |
| `price_note` | TEXT, nullable | For example "cover at the door" |
| `min_age` | INTEGER, nullable | |
| `image_url` | TEXT, nullable | A picture from the source, shown on the option card. The NYC Parks feed has one for about a quarter of its events. |
| `source` | TEXT | `ticketmaster`, `nyc_permitted`, `nyc_parks`, and so on |
| `source_event_id` | TEXT | Unique together with `source` |
| `source_url` | TEXT | |
| `fetched_at` | TEXT | |
| `dedupe_key` | TEXT | See [06](06-data-pipeline.md#5-normalization-proposed) |
| `embedding` | BLOB | 768 float32 values |

Indexes: `(date, neighborhood_id)`, `(source, source_event_id)` unique, `dedupe_key`.

An event longer than 3 hours, such as a farmers market, a parade, or an exhibition, is a drop-in event.
Nobody stays for the whole span, so retrieval offers it as an open-window candidate: the user can arrive any time while it runs and stays for `visit_min`, which is 60 minutes for now.
Without this, a market open from 06:00 to 18:00 could never fit a free window that starts at 10:00.

### 2.5 `discount_rules`

Each row is one way to pay less at one venue.
In v1, rules attach to venue admissions only, not to ticketed events.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER, primary key | |
| `venue_id` | INTEGER | References `venues` |
| `program` | TEXT | For example `student`, `idnyc`, `culture_pass`, `free_hours`, `pay_what_you_wish` |
| `label` | TEXT | The text shown to the user |
| `requires_flag` | TEXT, nullable | An eligibility flag from 2.11. Null means open to everyone. |
| `price_type` | TEXT | `free`, `fixed`, `percent_off`, `amount_off`, `pay_what_you_wish` |
| `value` | INTEGER, nullable | Cents for `fixed` and `amount_off`, a percentage for `percent_off`, the amount to budget for `pay_what_you_wish` |
| `weekdays` | TEXT, nullable | Comma-separated weekdays. Null means every day. |
| `start_min`, `end_min` | INTEGER, nullable | Time-of-day window. Null means all day. |
| `valid_from`, `valid_to` | TEXT, nullable | Date range. Null means open-ended. |
| `needs_advance_step` | INTEGER | 1 when the user must do something first, such as reserve a pass or sign up for a membership |
| `advance_step` | TEXT, nullable | What the user must do, in one sentence |
| `source_url` | TEXT | Required |
| `verified_at` | TEXT | Required |
| `notes` | TEXT, nullable | |

How a rule becomes an applied or a potential discount is defined in [05](05-tools.md#3-price_items).

### 2.6 `travel_times`

One row per ordered pair of neighborhoods per period.

| Column | Type | Notes |
|---|---|---|
| `origin_id`, `dest_id` | TEXT | Neighborhood ids |
| `period` | TEXT | `day` or `late` |
| `walk_min` | INTEGER, nullable | Null when walking is not reasonable |
| `transit_min` | INTEGER | Door to door, including the wait |
| `transit_fare_cents` | INTEGER | |
| `source` | TEXT | How the row was produced |
| `computed_at` | TEXT | |

The primary key is `(origin_id, dest_id, period)`.

### 2.7 Profiles

`profiles` holds one row per user.
There are no accounts in v1.
The front end offers a profile picker, and the chosen id lives in the browser.

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT, primary key | |
| `display_name` | TEXT | A label for the picker, not a legal name |
| `flags` | TEXT | JSON array of eligibility flags from 2.11 |
| `age_band` | TEXT | `unknown`, `under_18`, `18_to_20`, `21_plus` |
| `home_text` | TEXT, nullable | What the user called their base |
| `home_neighborhood_id` | TEXT, nullable | |
| `interests` | TEXT | JSON array of short strings |
| `visited` | TEXT | JSON array of venue ids and event ids |
| `disliked` | TEXT | JSON array of venue ids and event ids |
| `updated_at` | TEXT | |

The profile never stores an ID number, a card number, or a birth date.
The user can view it and clear it.

### 2.8 Session tables

`sessions`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT, primary key | |
| `profile_id` | TEXT | |
| `today` | TEXT | The date the session treats as today |
| `constraints_json` | TEXT | The object in 3.1 |
| `plan_json` | TEXT, nullable | The object in 3.6 |
| `plan_version` | INTEGER | Increases on every plan change, including swaps |
| `candidates_json` | TEXT | Priced candidates per date, for swaps and revisions |
| `created_at`, `updated_at` | TEXT | |

`turns`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT, primary key | |
| `session_id` | TEXT | |
| `seq` | INTEGER | |
| `role` | TEXT | `user` or `agent` |
| `text` | TEXT | |
| `outcome` | TEXT, nullable | Set on agent turns, from [03](03-orchestration.md#7-termination-decided) |
| `created_at` | TEXT | |

`step_events` stores the events from [03](03-orchestration.md#9-step-events-proposed), one row each, with the `detail` object as JSON.

`swap_log`

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER, primary key | |
| `session_id`, `profile_id` | TEXT | |
| `date`, `slot_id` | TEXT | |
| `from_candidate`, `to_candidate` | TEXT | |
| `ts` | TEXT | |

The swap log is the raw material for learning preferences later.
Ranking that learns from it is a stretch goal.

### 2.9 Support tables

`embedding_cache` stores the vector for any text already embedded, keyed by a hash of the text and the model.
Interest strings repeat across requests, so this saves quota on the free tier.

`ingest_runs` records each load of a source into the store: source, start and end time, counts staged, inserted, updated, deleted, and skipped with the reason for each skip, any error, and the path of the raw snapshot.

### 2.10 Categories

One fixed list, used by venues, events, the selection prompt, and the variety rules.

`museum`, `art`, `music`, `theater`, `comedy`, `film`, `outdoors`, `tour_talk`, `market_food`, `family`, `fitness`, `sports`, `festival`, `nightlife`, `other`

An item in `nightlife` is offered only when the user asks for nightlife and the age band allows it.

`other` holds items whose source gives no label the mapping tables know, such as Wikivoyage landmarks and Parks events with no category.
It was added on 2026-11-24 so those items are kept instead of being forced into a wrong category.

### 2.11 Eligibility flags

A starting list.
The code treats a flag as an opaque string matched exactly against `requires_flag`, so adding one needs only new rows in the curated file.

`student`, `idnyc`, `library_card`, `nyc_resident`, `senior`

## 3. Contracts

These shapes are defined once as Pydantic models in `planner/models.py`.

### 3.1 Constraints

The resolved constraints, stored on the session.

```json
{
  "dates": ["2026-12-05"],
  "windows": {
    "2026-12-05": {"start_min": 600, "end_min": 1260}
  },
  "start": {"text": "near Times Square", "neighborhood_id": "mn-05"},
  "budget_cents": 15000,
  "eligibility": ["student"],
  "age_band": "unknown",
  "interests": ["jazz", "modern art"],
  "include_nightlife": false,
  "pace": "normal"
}
```

| Field | Notes |
|---|---|
| `dates` | 1 to 3 ISO dates, in order |
| `windows` | One free window per date |
| `start` | Where each day begins and ends |
| `budget_cents` | The amount the user stated, in integer cents, read with the fields below. Null with `budget_no_limit` false means not given yet. |
| `budget_no_limit` | True only when the user said there is no limit |
| `currency` | Always `USD`. A budget in another currency is not converted; the planner asks for dollars. |
| `party_size` | 1 to 10 people, counting the user. Every ticket is counted. |
| `budget_scope` | `group` (shared) or `per_person`. Null until stated; with two or more people and a budget, the planner asks. A new amount resets it unless the same message restates it, so "$50 each" followed by "$100 for the two of us" asks again. |
| `budget_period` | `trip` (all dates together, the default) or `per_day`. A new amount goes back to `trip` unless the same message says per day. |
| `meal_allowance_cents` | Optional food money per person per date, counted inside the limit only when the user asks |
| `reserve_cents` | Money the user wants held back, kept out of what activities may use. When the meal allowance for every date plus the reserve is more than the limit, the planner asks for a bigger budget or smaller amounts before planning. |
| `max_walk_min` | The longest walk the user accepts between stops. A longer limit allows longer walks but never forces one over faster transit, unless the budget cannot pay the fares. |
| `must_do` | Up to 5 activities or places the user insists on, in their words and casing, each kept once whatever its case. Each is matched to store listings by the rules in [03](03-orchestration.md#44-fill_constraints). |
| `eligibility` | Flags from 2.11. They are the user's own; in a group a personal discount covers one ticket. |
| `pace` | `relaxed`, `normal`, or `packed` |

**Built on 2026-11-26:** the budget is read into `BudgetTerms` by `planner/budget.py`: the limit in cents, the day limit when it is per day, what it covers (admissions and transit fares, plus a meal allowance when asked), what it does not (food and drink unless an allowance is set, shopping, taxis, tips), and a sentence the plan shows, such as "$100 shared by 2 people for the whole plan, covering admissions, transit fares".
Dollar amounts become cents with decimal arithmetic, rounding half a cent up.

### 3.2 Constraints patch

What `extract_constraints` returns.
Every field is null when the message did not mention it.

```json
{
  "dates": [
    {"iso": "2026-12-05", "weekday": "saturday", "phrase": "this Saturday"}
  ],
  "window": {"start": "10:00", "end": "21:00"},
  "window_overrides": [],
  "start_location": "near Times Square",
  "budget_usd": 150,
  "budget_no_limit": false,
  "eligibility": ["student"],
  "age_band": null,
  "interests": ["jazz", "modern art"],
  "avoid": null,
  "include_nightlife": null,
  "pace": null,
  "change": null,
  "profile_facts": {"flags": ["student"], "home": null, "interests": null}
}
```

| Field | Notes |
|---|---|
| `dates[].weekday` | The weekday the user named, or null. Code checks it against `iso`. |
| `dates[].phrase` | The user's words for the date. When they name no year, code may correct a past year in `iso`, see [03](03-orchestration.md#44-fill_constraints). |
| `window` | Applies to every date unless `window_overrides` lists a date |
| `change` | For a revision: `{"dates": [...], "instruction": "..."}` |
| `profile_facts` | Standing facts to save, as opposed to one-off constraints |

**Built as of 2026-11-30:** `ConstraintsPatch` in `planner/models.py` has no `window_overrides`, `avoid`, or `profile_facts`.
It adds `party_size`, `budget_per_person`, `budget_per_day`, `budget_currency`, `meal_allowance_usd`, `reserve_usd`, `max_walk_min`, `must_do`, and `refresh`, the dates to refresh when the user asks for the latest listings or prices.

### 3.3 Candidate

One row of the candidate list for a date.

```json
{
  "candidate_id": "ven:45",
  "kind": "open",
  "title": "Museum A",
  "category": "museum",
  "neighborhood_id": "mn-08",
  "neighborhood": "Upper East Side",
  "available": {"start_min": 600, "end_min": 1050},
  "duration_min": 120,
  "min_age": null,
  "score": 0.71,
  "closest_interest": "modern art",
  "price": {},
  "source": "curated",
  "source_url": "https://example.org/museum-a",
  "as_of": "2026-11-30"
}
```

| Field | Notes |
|---|---|
| `kind` | `fixed` or `open`. A drop-in event is `open`. |
| `available` | For `fixed`, the event's own start and end. For `open`, the opening hours or the drop-in event's span on that date, clipped to the free window. |
| `duration_min` | For `fixed`, end minus start. For `open`, the visit length. |
| `score` | Cosine similarity to the closest interest, 0 when the user gave no interests |
| `closest_interest` | The interest the item scored highest against, null when the user gave no interests. It is not evidence that the item matches, see [05](05-tools.md#2-search_events). |
| `price` | The object in 3.4, for a visit whose start time is not known yet |
| `prices_by_start` | For a venue with a time-bound deal on the date, `{start_min, end_min, price}` for a visit starting in each range. A stop placed at a time takes the price for its start. Empty otherwise. |
| `image_url` | The item's picture, or null. Each plan option carries it too. |

### 3.4 Price

```json
{
  "list_cents": 3000,
  "applied_discount_cents": 1300,
  "applied_rule": {"id": 12, "label": "Student admission"},
  "final_cents": 1700,
  "potential_discount_cents": 3000,
  "potential_final_cents": 0,
  "potential_rule": {
    "id": 31,
    "label": "Culture Pass",
    "advance_step": "Reserve a pass for this date with a library card"
  },
  "is_from_price": false,
  "note": null,
  "source_url": "https://example.org/museum-a/admission",
  "as_of": "2026-11-30"
}
```

| Field | Notes |
|---|---|
| `list_cents` | Null when unknown. Then every other amount is null too. |
| `applied_discount_cents` | Amount off the list price that the user can use as-is. 0 when none. |
| `final_cents` | List minus applied. This is what the budget counts. |
| `potential_discount_cents` | Amount off the list price if the user takes the advance step. Null when there is no potential discount better than the final price. |
| `potential_final_cents` | What the item would cost with the potential discount |
| `is_from_price` | True when the list price is the low end of a ticket range. The page never shows that low end as the charge, see `status` `range`. |
| `status` | `verified`: an applicable sourced price confirmed within 14 days, or a listing that says it is free. `estimated`: sourced but stale, or not found on the latest page check. `range`: only a low and high price, no applicable ticket. `unknown`: no usable amount, never treated as free. |
| `quantity` | Tickets for the party |
| `total_cents` | What the party pays at the applied prices, including mandatory fees. Null for a range or unknown. |
| `planning_cents` | What the budget commits: `total_cents`, or the top of a range times the quantity. Null when unresolved. |
| `fees_cents`, `max_cents` | A mandatory per-ticket fee, and the top of a range |
| `basis`, `ticket_type` | What the price is for, such as "Adult, bought at the box office", and the ticket counted |
| `verified_at`, `found_at` | When the price was last confirmed, and when the listing was found. They differ for venues. |
| `counted_notes` | Notes on the price that is counted, such as the applied discount's own note or "The students price is counted for your ticket only; the others pay $30" |
| `conditions` | Only deals the user may get but that are not counted: a card they did not mention, a pay-what-you-wish with no minimum, a time-bound deal outside the visit. The page marks each one "(not counted)". |

`final_cents` stays one ticket for the user, including fees, so the front end can show "$30 for you".
A potential discount, one that needs a reservation or sign-up, is never in `total_cents` or `planning_cents`.

### 3.5 Leg

```json
{
  "from": "start",
  "to": "ven:45",
  "mode": "transit",
  "depart_min": 600,
  "minutes": 18,
  "fare_cents": 300,
  "period": "day",
  "estimated": false
}
```

`from` and `to` are candidate ids, or `start` for the user's starting point.
`mode` is `walk` or `transit`.
`estimated` is true when the pair was missing from the table and the time came from the distance fallback, and for the fixed short walk between two places in the same neighborhood.

### 3.6 Plan

The plan is what the itinerary view renders and what `check_plan` validates.
The values below are made up to show the shape and they add up.

```json
{
  "plan_id": "p_0031",
  "version": 4,
  "status": "valid",
  "budget": {
    "limit_cents": 15000,
    "admissions_cents": 4200,
    "transport_cents": 900,
    "total_cents": 5100,
    "remaining_cents": 9900,
    "potential_savings_cents": 1700,
    "unknown_price_items": 0
  },
  "warnings": [],
  "days": [
    {
      "date": "2026-12-05",
      "status": "valid",
      "window": {"start_min": 600, "end_min": 1260},
      "subtotal_cents": 5100,
      "relax": [],
      "slots": [
        {
          "slot_id": "2026-12-05#1",
          "box": {"start_min": 600, "end_min": 840},
          "selected": "ven:45",
          "options": [
            {
              "candidate_id": "ven:45",
              "title": "Museum A",
              "kind": "open",
              "category": "museum",
              "neighborhood": "Upper East Side",
              "start_min": 618,
              "end_min": 738,
              "price": {
                "list_cents": 3000,
                "applied_discount_cents": 1300,
                "applied_rule": {"id": 12, "label": "Student admission"},
                "final_cents": 1700,
                "potential_discount_cents": 3000,
                "potential_final_cents": 0,
                "potential_rule": {
                  "id": 31,
                  "label": "Culture Pass",
                  "advance_step": "Reserve a pass for this date with a library card"
                },
                "is_from_price": false,
                "note": null,
                "source_url": "https://example.org/museum-a/admission",
                "as_of": "2026-11-30"
              },
              "swap_safe": true,
              "blocked_by": null,
              "delta": {"price_cents": 0, "fare_cents": 0, "travel_min": 0},
              "source_url": "https://example.org/museum-a"
            },
            {
              "candidate_id": "ven:51",
              "title": "Garden B",
              "kind": "open",
              "category": "outdoors",
              "neighborhood": "Prospect Heights",
              "start_min": 625,
              "end_min": 715,
              "price": {
                "list_cents": 2200,
                "applied_discount_cents": 0,
                "applied_rule": null,
                "final_cents": 2200,
                "potential_discount_cents": null,
                "potential_final_cents": null,
                "potential_rule": null,
                "is_from_price": false,
                "note": null,
                "source_url": "https://example.org/garden-b/visit",
                "as_of": "2026-11-30"
              },
              "swap_safe": true,
              "blocked_by": null,
              "delta": {"price_cents": 500, "fare_cents": 0, "travel_min": 9},
              "source_url": "https://example.org/garden-b"
            }
          ]
        },
        {
          "slot_id": "2026-12-05#2",
          "box": {"start_min": 738, "end_min": 1260},
          "selected": "evt:812",
          "options": [
            {
              "candidate_id": "evt:812",
              "title": "Afternoon Jazz at the Example Room",
              "kind": "fixed",
              "category": "music",
              "neighborhood": "Harlem",
              "start_min": 840,
              "end_min": 960,
              "price": {
                "list_cents": 2500,
                "applied_discount_cents": 0,
                "applied_rule": null,
                "final_cents": 2500,
                "potential_discount_cents": null,
                "potential_final_cents": null,
                "potential_rule": null,
                "is_from_price": true,
                "note": null,
                "source_url": "https://example.org/tickets/812",
                "as_of": "2026-12-01"
              },
              "swap_safe": true,
              "blocked_by": null,
              "delta": {"price_cents": 0, "fare_cents": 0, "travel_min": 0},
              "source_url": "https://example.org/tickets/812"
            }
          ]
        }
      ],
      "legs": [
        {"from": "start", "to": "ven:45", "mode": "transit", "depart_min": 600, "minutes": 18, "fare_cents": 300, "period": "day", "estimated": false},
        {"from": "ven:45", "to": "evt:812", "mode": "transit", "depart_min": 738, "minutes": 25, "fare_cents": 300, "period": "day", "estimated": false},
        {"from": "evt:812", "to": "start", "mode": "transit", "depart_min": 960, "minutes": 22, "fare_cents": 300, "period": "day", "estimated": false}
      ]
    }
  ]
}
```

How the example adds up:

- Admissions are 1700 + 2500 = 4200.
- Transport is three fares of 300 = 900.
- The total is 5100, which leaves 9900 of 15000.
- Potential savings are 1700, the gap between Museum A's final price and its potential final price.
- Garden B costs 500 more than Museum A, and its legs take 9 minutes longer in total.
- Choosing Garden B would bring the total to 5600, which is under the limit, so it is swap-safe.

| Field | Notes |
|---|---|
| `status` on the plan | `valid` when every day is valid, otherwise `partial` |
| `status` on a day | `valid`, `partial`, or `empty` |
| `relax` on a day | Suggestions such as `{"constraint": "budget", "detail": "14 more options if the budget is $40 higher"}` |
| `limit_cents` on a day | The day's limit for a per-day budget, otherwise null. The page shows "Day total $X of $Y". |
| `box` | The time range a swap in this slot must fit inside |
| `options` | The pick and its alternatives. `selected` names the pick. |
| `swap_safe` | True when the option fits the schedule and choosing it keeps the plan within the budget. Only a swap-safe option can be chosen. |
| `blocked_by` | Null when swap-safe, otherwise `schedule`, `budget`, or `duplicate`. `duplicate` means another slot already holds the same activity, such as another showing of the same show. An option with an unknown price can be chosen; its price change in `delta` is null. |
| `over_budget_cents` | For an option blocked by the budget, how far over the limit it would put the plan |
| `delta` | Difference against the current pick: admission price, fares, and total travel minutes for the two legs around the slot. Null for an option blocked by the schedule or a duplicate. |
| `legs` | One more than the number of slots: the first from `start`, the last back to `start` |
| `potential_savings_cents` | Sum over picks of final minus potential final, outside the committed total |
| `unknown_price_items` | Picks with an unknown price. They stay in the plan with or without a limit, and with a limit they make the budget `unverified`. |
| `budget.known_cents`, `budget.estimated_cents` | Verified admissions plus fares, and admissions counted from an estimate or the top of a range |
| `budget.meals_cents`, `budget.reserve_cents` | The meal allowance for the party and the dates, and the held-back amount |
| `budget.total_cents` | The planning total: known, estimated, meals, and reserve |
| `budget.remaining_cents` | Limit minus planning total, negative when the total is over the limit. Null when there is no limit or any price is unknown, so an unconfirmed balance is never shown as spendable. |
| `budget.status` | `verified`, `estimated`, `unverified`, `over_limit`, or `no_limit`, with `status_reason`. `over_limit` means the counted total is more than the limit, and it wins over the others. It is separate from the plan's `status`, which is about the schedule. The panel shows `status_reason` on hover; the prompts and the chat get a plain sentence for the status instead, such as "Every stop has a published price, and the plan fits your budget." |
| `budget.verified_as_of` | The oldest price confirmation date among the picks, or null |
| `budget.terms` | The `BudgetTerms` above |

### 3.7 Violations and warnings

`check_plan` returns these.
The codes are listed in [05](05-tools.md#5-check_plan).

```json
{
  "code": "NOT_ENOUGH_TRAVEL_TIME",
  "severity": "hard",
  "date": "2026-12-05",
  "slot_id": "2026-12-05#2",
  "message": "Arrives at 14:05 for a 14:00 start",
  "data": {"arrive_min": 845, "start_min": 840}
}
```

`severity` is `hard` for timing, eligibility, and data violations, `budget` for going over the budget, and `warning` for things the user should see but that do not block the plan.
Both `hard` and `budget` block a plan.

## 4. Retrieval (Decided)

| What | How |
|---|---|
| Events and venue visits | Hard filters on date, hours, area, price, and age. The survivors are ranked by cosine similarity between the item embedding and the embedding of the closest of the user's interests, each embedded separately. |
| Discounts | Exact match on venue, eligibility flag, weekday, time, and date range. Never a fuzzy match, because a fuzzy match is how an agent ends up calling something free when it is not. |
| Travel | Exact lookup on the neighborhood pair and period |
| Profile | Built on 2026-12-01. Read once when a session starts: flags, age band, interests, and home become the starting constraints, never dates, hours, or a budget. After a turn that changes the plan or asks a question, new flags, a known age band, and new interests are written back through `save_profile`. A failed write is logged and never fails the turn. Guest sessions read and write nothing. |
| Session state | Loaded at the start of every turn. Model calls get the state plus the last few turns, not the whole transcript. |
