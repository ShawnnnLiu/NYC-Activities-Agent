# 06 Data pipeline

The proposal decides the shape of this component: a batch pipeline, official sources first, niche listings as snapshots where terms permit, one normalized schema, deduplication, and hand-curated discount rules with a source for each.
The source checks below were run on 2026-11-23.
The normalization rules and file formats are proposed.

## 1. What the pipeline must deliver

The orchestrator and the tools read only the store, so everything they need has to be loaded ahead of time.

| Deliverable | Table | Needed for |
|---|---|---|
| Dated events with times, a place, and a price or an explicit unknown | `events` | Fixed-start candidates |
| Visitable venues with hours, admission, and visit length | `venues`, `venue_hours` | Open-window candidates, and every discount |
| Discount rules with eligibility, conditions, and a source | `discount_rules` | Applied and potential discounts |
| Travel time and fare for every neighborhood pair, by day and late night | `travel_times` | Scheduling and the transport budget |
| Neighborhoods and the names people use for places | `neighborhoods`, `place_aliases` | Resolving the start location, the area filter |
| An embedding per event and venue | `events.embedding`, `venues.embedding` | Interest ranking |

The pitch is the real price after discounts.
That depends on the curated venues and discount rules more than on the event feeds, so those two files are the highest-value data work.

## 2. Sources

### 2.1 Status on 2026-11-23

| Source | Access | Status | Use |
|---|---|---|---|
| Ticketmaster Discovery API | Official, free key | Docs confirm a default of 5,000 calls a day and 5 requests a second. A key was requested on 2026-11-30; the portal reviews each request and says access is not guaranteed. Not yet called from this project. | Backbone: concerts, theater, comedy, sports, with prices when the listing has them |
| NYC Permitted Event Information, dataset `tvpp-9vvx` | Open data, no key | Live. The dataset was updated the same day it was checked. | Street events, markets, plaza events, parades. Needs heavy filtering, see 2.2. |
| NYC Parks events feed, `nycgovparks.org/xml/events_300_rss.json` | Public JSON feed, no key | Live. It returned 499 events dated 2026-11-23 to 2026-12-07. | Free tours, art, nature, history, and fitness events in parks |
| NYC Parks Events Listing on Open Data, dataset `fudw-fgrp` | Open data | **Stale. Do not use.** Last updated in August 2021, and its newest event is dated 2019-12-28. | None. The Parks feed above replaces it. |
| Wikivoyage district articles for Manhattan and Brooklyn | MediaWiki API, no key | Live. 335 "see" and "do" listings after removing duplicates, fetched 2026-11-24. Prices and hours are free text, and most listings are undated or were last edited before 2022. | Seed list of visitable venues with coordinates and descriptions. Its prices are leads for the curated checking pass and are never quoted. |
| Curated venue and discount files | Hand-maintained | 71 venues and 218 discount rules, checked on 2026-11-30 and 2026-12-01, see section 3 | Museums, gardens, and similar venues, and all discount rules |

The proposal says "NYC Open Data".
The permitted-events dataset still fits that wording, and the Parks feed is the working replacement for the stale Parks dataset.

### 2.2 Notes per source

**Ticketmaster Discovery API**

- Query by a point and radius or by city, with a start and end date-time, and page through the results.
- Check the paging limits in the docs before writing the fetch loop, and slice requests by day so each stays small.
- A listing has a price range only some of the time.
  A missing range is stored as an unknown price.
- The response headers report how much of the daily quota is left.

**NYC Permitted Event Information**

- Endpoint: `https://data.cityofnewyork.us/resource/tvpp-9vvx.json`.
- It has 6,769 rows citywide, of which 2,353 are in Manhattan and 1,987 in Brooklyn.
- 61 percent of the rows are sports field permits, typed "Sport - Youth" and "Sport - Adult".
  These are not public events and must be filtered out.
- Kept types: "Farmers Market", "Plaza Event", "Plaza Partner Event", "Open Street Partner Event", "Parade", and "Block Party".
  A hand-checked subset of "Special Event" could be added later.
- Types to drop: the two sport types, "Production Event", "Theater Load in and Load Outs", "Religious Event", "Sidewalk Sale", and "Street Event".
- "Street Event" was dropped on 2026-11-24.
  In the 2026-11-24 snapshot, nearly all of its 82 rows in Manhattan and Brooklyn were health outreach vans, food pantries, store displays, beverage carts, and corporate permits.
  The few real activities among them, such as a tree lighting, are one-off events that the special-events sources cover.
- A permit that spans more than 24 hours is dropped, because those are installations and displays, not events with a time.
- Fields: an id, a name, start and end date-times, the agency, the type, the borough, a location as text, and a community board.
- It has no price, no coordinates, and no description.
  The neighborhood comes from the community board, which matches the community districts the store uses as neighborhoods.
- Rows can be dated more than a year ahead, so always filter by date.

**NYC Parks events feed**

- Fields: title, description, start and end date, start and end time, location, park names, park ids, coordinates, categories, a link, and a registration link.
- It has no price field.
- A park id starts with a borough letter.
  In the checked response, 84 events had an id starting with M and 51 with B, and 159 had no park id, so the borough for those must come from the coordinates.
- The feed reaches only about two weeks ahead.
  It has to be fetched within two weeks of the dates being planned.
- The largest categories were fitness classes.
  The more distinctive ones for this project are art, history, nature, tours, and waterfront.
- The feed marks a cancellation only in the title, which starts with "CANCELED:".
  Those events are dropped, 30 in the 2026-11-24 snapshot, 17 of them in Manhattan and Brooklyn.
- Events tagged "Virtual/Online Events" are dropped, because there is nowhere to go.
- Terms, read on 2026-12-01: NYC Parks publishes the feed on its developer data page, nycgovparks.org/bigapps, as "NYC Parks Public Events - Upcoming 14 Days", with an RSS and a JSON version and a data dictionary.
  That page carries no license of its own and links the NYC.gov Terms of Use.
  Those terms ask for lawful use that does not disrupt the City's servers, say the content is the City's property with all rights reserved, and say that permission to reuse City material is requested from the agency.
  They do not forbid reading a published feed.
  What this project does: fetch it at most every 12 hours, keep each event's `source_url` so the plan links back to the Parks page, credit NYC Parks wherever an event is shown, and keep the snapshot only to rebuild the store.
  The snapshot in the submitted zip is a copy of City content; if that matters for grading, ship the zip without `data/snapshots/nyc_parks` and rebuild from the live feed.

### 2.3 Niche sources (Decided as optional)

The proposal names Resident Advisor and The Skint as examples, captured as weekly snapshots where each site's terms permit.
The longer draft also names Posh and Screen Slate.

What the Nov 14 check found, not rechecked since:

| Source | Finding |
|---|---|
| Resident Advisor | No official API. The site uses an undocumented endpoint. |
| Posh | No public API. Its date filter only offers today, this week, or this month. |
| The Skint | An active site with daily free and cheap picks, the closest match to the budget angle |
| Screen Slate | An active site with daily repertory film and gallery listings |
| Luma | The official API covers only calendars you own |
| Eventbrite | Public search was shut down. It works only by a known venue or event id. |
| SeatGeek | A free client id. The rate limit was not confirmed. |
| Dice | No API and heavy bot protection. Skip. |

Rules for any niche source:

- Read the site's terms before fetching anything.
- Fetch as an offline snapshot only.
  `live_search` never calls them.
- Build the official sources first and add these only as time allows.

## 3. Curated files (Proposed)

These live in `data/curated/` as CSV, one row per record, and load into the tables of the same name.
Every row carries a `source_url` and a `verified_at` date.
A row without both is rejected at load time.

| File | Rows to aim for | Notes |
|---|---|---|
| `neighborhoods.csv` | Every neighborhood in Manhattan and Brooklyn the team wants to distinguish | A centroid for each |
| `place_aliases.csv` | Neighborhood names, common spellings, and the landmarks a visitor would name | Lowercase |
| `venues.csv` | 40 to 60 visitable venues: museums, gardens, zoos, historic sites, observation decks | Admission, visit length, category |
| `venue_hours.csv` | One row per venue per open weekday | |
| `discount_rules.csv` | Every rule the team can source for those venues | Columns as in [04](04-data-model.md#25-discount_rules) |
| `travel_times.csv` | Every ordered neighborhood pair, for day and late night | See section 6 |

**Built on 2026-11-26:** `venues.csv` (7 venues) and `discount_rules.csv` (15 rules).
Each venue was checked on its own official page on 2026-11-26, in a browser where the site refused automated requests.
Paid: The Met, MoMA, the Guggenheim, the Whitney, and Brooklyn Botanic Garden.
Free, stated by the operator: the National Museum of the American Indian in New York ("Always free, No tickets required") and the High Line.
Venues whose admission page did not state the price or a free entry (the Morgan, the Brooklyn Museum, Top of the Rock, Central Park, Chelsea Market, the public libraries, Federal Hall's hours) were left out rather than filled from memory.
`venues.csv` holds the weekly hours, the dates those hours are valid for, date exceptions such as holidays, the price basis, any mandatory fee, and a short `price_check_text` that the live check looks for on the page.
On Christmas Day, New Year's Day, and Thanksgiving, an indoor venue with no exception for that date is treated as closed, because most are and an unchecked one would be planned on its weekly hours; open-air places keep their weekly hours.
A venue that does open on those days needs its checked hours as an exception, such as `2026-12-25 12:00-17:00`.
Student and senior prices are discount rules with a `requires_flag`, so they apply only to a user who says they hold that status.
A free or pay-what-you-wish program that needs a reservation has `needs_advance_step` set, so it stays a potential saving.

**Extended on 2026-11-30:** 71 venues and 218 discount rules, each checked on the venue's or organizer's own page, listed in [data/README.md](../data/README.md#curated-venues).
Seasonal entries, such as the December markets, Lightscape, and the Brooklyn menorah lighting, use `hours_valid_from` and `hours_valid_to` so they are open only on their dates.
A price that changes by date, such as Wollman Rink's Peak and Off-Peak days, is the highest price as the list price plus one fixed-price rule per date.
43 venues have a `price_check_text`; the rest are free places or show prices in a form the live check cannot read.

Programs to cover, from the proposal: IDNYC, Culture Pass, student and resident programs, and museum free hours.

The earlier drafts describe IDNYC and Culture Pass from memory.
The details that matter for pricing must be confirmed on each program's own page when the rules are written: who qualifies, which venues, and whether the user has to reserve or sign up first.
That last point decides whether a rule is an applied or a potential discount.

## 4. Ingest flow (Proposed)

```mermaid
flowchart LR
    F["Fetch from one source"] --> S["Save the raw response to data/snapshots"]
    S --> N["Normalize to the events schema"]
    N --> Q["Sanitize and quarantine suspicious text"]
    Q --> D["Deduplicate against the store"]
    D --> E["Embed new and changed rows"]
    E --> W["Write to the store and record the run"]
```

One command runs it:

```bash
python -m planner.ingest.run --source ticketmaster --from 2026-12-01 --to 2026-12-14
python -m planner.ingest.run --source nyc_parks
python -m planner.ingest.run --source curated
```

As built on 2026-11-24, this is two steps.
`python -m planner.ingest.run` fetches a source, saves the snapshot, extracts records, and embeds them into `data/staging/<source>/`.
`python -m planner.ingest.load` loads every staged source and the curated files into the store, and needs no API key.
The load does the placement, plan dates, categories, and deduplication, so a teammate's source only has to write staging files in the same format and add a category table in `planner/ingest/categories.py`.

Each load writes one row per source to `ingest_runs` with its counts, so the team can see what a load changed.
A load is safe to repeat: rows are matched on the source and the source's own id, and updated in place, so an unchanged event keeps its id.
A row whose source no longer stages it, such as a cancelled event, is deleted.
The whole load is one transaction, so a failed load leaves the store as it was.

## 5. Normalization (Proposed)

| Topic | Rule |
|---|---|
| Area | Keep only Manhattan and Brooklyn |
| Neighborhood | The community district that contains the coordinates, else the first community board the source names. An item that cannot be placed, or falls outside Manhattan and Brooklyn, is skipped and counted. |
| Plan date | An event that starts before 05:00 belongs to the previous plan date, with 1440 added to its minutes |
| End time | When the source gives none, use a default length and set `end_estimated`. The default is 120 minutes for every category until a source needs it. |
| Multi-day events | One row per date |
| Drop-in events | An event longer than 3 hours becomes a drop-in event with a 60-minute visit, see [04](04-data-model.md#24-events) |
| Price | Stored only when the source states it. A missing price is null, never 0. A source-wide default, such as "all events from this source are free", is allowed only with a cited page saying so. |
| Price ranges | The low end goes to `list_price_cents` and the high end to `price_max_cents` |
| Category | One mapping table per source into the fixed list in [04](04-data-model.md#210-categories). The first of the source's labels that the table knows decides it, and an item with no known label gets `other`. |
| Minimum age | From the source when present. Every `nightlife` item gets 21 unless the source states a different limit. |
| Text | Strip HTML, URLs, and control characters, collapse whitespace, cap the title at 120 characters and the summary at 300. Raw page text is never stored. |
| Suspicious text | A title or summary that matches instruction-like patterns is quarantined: the event is skipped and logged for review. Not built yet. |
| Deduplication | The key is the normalized title, the plan date, the start hour, and the neighborhood. On a match, keep the row from the higher-priority source and fill its empty fields from the other. |
| Source priority | Curated, then Ticketmaster, then Parks, then permitted events, then niche snapshots |
| Provenance | Every row keeps its source, source id, source URL, and fetch time |

## 6. Travel times (Built on 2026-11-30)

The proposal says travel times come from a cached table of common routes, to stay inside API limits.
How the table is filled is still open.

| Option | Quality | Cost |
|---|---|---|
| A routing API, run once in batch and saved | Best | Needs a key, and the quota and terms for bulk use must be checked |
| A distance-based estimate, calibrated on a hand-checked sample of real routes | Acceptable if the error is measured | No key, an hour of checking |
| Static transit schedules | Good | Too much work for the time left |

Recommended: start with the calibrated estimate so scheduling is unblocked, record `source` as `estimate` on those rows, and replace them with routed values if time allows.
Whichever option is used, report the error on a held-out sample of pairs, because every schedule depends on these numbers.

**Built on 2026-11-30** with the calibrated estimate, in `planner/ingest/travel_table.py`:

- 10 routes between neighborhood centroids were checked in Google Maps: transit, the fastest option departing Wednesday, December 2, 2026, around noon. They are in `data/curated/travel_checks.csv`.
- The fit is `minutes = 21.9 + 0.64 x ride`, where the ride is the distance-based subway time from `get_travel`.
- Held out one route at a time, the error is 6.1 minutes on average and 8 at most. `get_travel`'s own estimate is off by 6.2 on average and 13 at most.
- A plain scale on the ride time, the first version, was worse than no calibration: 7.8 minutes on average and 18 at most. Short trips take longer than their distance suggests, because of the walk to and from stations, and long trips are faster, because of express trains.
- The rows are written with `source` set to `calibrated_estimate`, and `get_travel` keeps marking them as estimates.

Late-night rows must be slower than daytime rows.
The fare is read from the official fare page, stored in the table with its date, and never written as a constant in code.

## 7. Embeddings (Proposed)

- The model is `gemini-embedding-2` at 768 dimensions, stored as unit-length float32.
  It replaced `gemini-embedding-001` on 2026-11-23 because it is Google's newer stable model, it is free on the free tier, and it returns normalized vectors at 768 dimensions.
- A document is embedded as `title: {title} | text: {category}. {tags}. {description}`, and a query as `task: search result | query: {query}`, following Google's retrieval guidance for this model.
  The two formats must always be used together.
- Rows are embedded at ingest, in batches of at most 100, and only when their text is new or changed.
- Records and their vectors are staged in `data/staging/<source>/`, as described in [data/README.md](../data/README.md), and the load copies the vectors into the store.
- Query-side embeddings go through `embedding_cache`, using `planner.embeddings.embed_queries`, which the request side shares with ingest.
  On the request side it retries a rate-limit or server error twice, after 1 and 2 seconds, and ingest waits longer.

## 8. Freshness and snapshots (Decided in outline)

- Every record carries its source and fetch date, and the itinerary shows them.
- Raw responses are kept in `data/snapshots/` so a store can be rebuilt exactly.
- The evaluation runs on one frozen store with `PLANNER_TODAY` set to a matching date.
- Ingest is run again right before the demo, and the demo is rehearsed on that store.
- The store that ships in the final zip is the frozen one, with its date stated in the README.

## 8a. Live lookup (Built on 2026-11-26)

`planner/live` fetches current listings and checks prices while a plan is being made.
No web search provider is used, so nothing beyond the Gemini key is needed, and the Gemini key is not used for lookups.

| Source | What it gives | Fresh for | Fetched again when |
|---|---|---|---|
| NYC Parks events feed, `www.nycgovparks.org` | Events for about two weeks ahead | 12 hours | Stored listings are older than that, the date has no Parks events and is within 14 days, the date has fewer than 12 candidates, or the user asks for the latest listings |
| NYC Open Data permitted events, `data.cityofnewyork.us`, queried for the one date | Markets, plaza events, parades | 24 hours | Same rules |
| Each curated venue's own admission page | Confirms that the page still shows the recorded price after its label, such as "Adults $30" | 14 days | The last confirmation is older than 14 days, the last check could not find the price, or the user asks |

How the evidence is kept:

- Every attempt, successful or not, is a row in `live_fetches` with its URL, start and finish times, HTTP status, and error.
  The step log of the turn carries the same URL and time, and the front end shows them.
- An event keeps its own `fetched_at`, the time the listing was found.
  A venue keeps `verified_at`, when the curated row was checked by hand, and `price_checked_at` with `price_check_status`, when the live check last ran and what it found.
- A price confirmed within 14 days is verified.
  An older one is stale and is labelled with its age.
  A price the page no longer shows, or that the page builds with JavaScript, is unconfirmed.
- A listing is free only when its own text says so without conditions, for example "This event is free and open to the public."
  The exact sentence is stored in `price_basis`.
  A listing that is silent about price stays unknown and is never treated as free.
- After a failure, the same source is not asked again for 30 minutes, and the plan uses the stored data with its date.

Safety limits, in `planner/live/fetcher.py`:

- HTTPS only, on port 443, to hosts on an allowlist built from the two feeds and the curated venues' own pages.
  No URL comes from the model or from a user message.
- Every address a host resolves to must be public, which rules out loopback, private ranges, link-local addresses including the cloud metadata address 169.254.169.254, and IPv6 equivalents.
  Each redirect is checked the same way, and at most 3 are followed.
- A 4 second connect and 8 second read timeout, one retry after a timeout or a 5xx, a 6 MB response cap, at most 12 requests, 2 listing fetches, and 4 price checks per turn.
- Fetched text is parsed into the same structured fields as the batch ingest, and page text is only searched for the expected price.
  It never reaches a prompt as instructions.
- The address check runs before the request, so a host that changes its DNS answer between the check and the connection is not caught.
  The allowlist keeps that exposure to a handful of official hosts.

What happened on the first live run, 2026-11-26: both feeds answered.
Brooklyn Botanic Garden, the Whitney, and the High Line pages confirmed their prices.
The Met answered HTTP 429, MoMA and the Smithsonian HTTP 403, and the Guggenheim page builds its prices with JavaScript, so those four keep their hand-checked date and turn stale 14 days after it.
All seven curated rows and their discount rules were rechecked by hand on the official pages on 2026-11-30, so that date is now their `verified_at`.
A live check of all seven on 2026-11-30 gave the same split: Brooklyn Botanic Garden, the Whitney, and the High Line confirmed, and the other four could not be read.
Set `PLANNER_LIVE_LOOKUP=0` to plan from the store only, for example in a demo without internet.

## 9. Open points for the data owner

1. Confirm the Ticketmaster key works and how many NYC events a two-week window returns.
2. Read the terms for the Parks feed.
3. Decide whether "Special Event" is worth a hand filter. The other permitted-event types were settled on 2026-11-24, see 2.2.
4. Decide how events from sources with no price field are priced: unknown, or a cited source-wide rule.
5. Extend the venue list and the discount rules beyond the first 7 venues, with a source and a verified date on every row.
6. Choose the travel time method and measure its error. Done on 2026-11-30, see section 6.
7. Decide which niche sources, if any, are in.

Status on 2026-12-01: point 1 is waiting on the key; point 2 is done, see 2.2; point 5 is done, see section 3.
