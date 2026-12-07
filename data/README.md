# Data

This folder holds the raw source downloads, the extracted records with their embeddings, the curated files, small reference files, and the SQLite store built from them.
The store's tables are described in [docs/04](../docs/04-data-model.md).

## Layout

| Path | What it holds |
|---|---|
| `snapshots/<source>/<date>.json.gz` | The raw response of one fetch, named by its New York date, so every staging build can be reproduced |
| `staging/<source>/records.jsonl` | One extracted record per line, cleaned but not yet normalized into the store schema |
| `staging/<source>/embeddings.npy` | A float32 matrix of unit-length vectors. Row i is the embedding of line i of `records.jsonl`. |
| `staging/<source>/manifest.json` | The snapshot used, the record count, and the embedding model, size, and text format |
| `curated/neighborhoods.csv` | The 33 community districts in Manhattan and Brooklyn that serve as neighborhoods, with display names |
| `curated/place_aliases.csv` | Neighborhood names and landmarks that users type, each mapped to a neighborhood |
| `curated/venues.csv` | Visitable venues checked on their own pages: price, price basis, fees, the text the live check looks for, hours, and the dates those hours hold |
| `curated/events.csv` | Dated organizer listings with a local start and end time, price evidence, and the organizer URL |
| `curated/discount_rules.csv` | Student, senior, resident, and free-hours rules for those venues, each with its conditions and source |
| `curated/travel_checks.csv` | Transit times checked by hand for sample neighborhood pairs, read from a trip planner. `planner.ingest.travel_table` fits its estimate to them. |
| `curated/travel_times.csv` | Built by `python -m planner.ingest.travel_table` from the checks, and loaded into `travel_times`. See "Travel times" below. |
| `reference/community_districts.geojson` | NYC community district boundaries with water areas included, from NYC Open Data dataset `6ak9-vek3`, plus each district's land centroid from dataset `5crt-au7u`. Used to place records by coordinates and to find their borough. |
| `planner.db` | The store, built from `staging/` and `curated/`. It is not committed, because it can be rebuilt in under a second with no API key. |

## Sources in the current build

The December 6 catalog adds cafés and other stops across the three requested areas. Café addresses were resolved using [NYC Planning GeoSearch](https://nycplanning.github.io/geosearch/). Café hours come from the business pages. A limited set of published drink prices comes from [Matto's menu](https://www.matto.com/menu) and [Café Landwer's Williamsburg menu](https://landwercafe.com/wp-content/uploads/2026/04/williamsburgmenu.pdf#page=2). The café cost includes estimated [NYC sales tax](https://portal.311.nyc.gov/article/?kanumber=KA-01675). Maps links open a search for the specific stop.

The live DUMBO adapter reads one requested date from the [DUMBO Improvement District calendar](https://dumbo.nyc/events/). It uses free admission only when the calendar explicitly says free. Paid amounts without fee and availability evidence remain unresolved. DICE and TikTok ingestion require an authorized feed. [DICE US Terms of Use](https://dicefm.zendesk.com/hc/en-gb/articles/4412973085841-United-States-Terms-of-Use) · [TikTok Display API](https://developers.tiktok.com/docs/en/display-api-overview)

The Williamsburg adapter reads show cards from [Pete's Candy Store's public calendar](https://www.petescandystore.com/calendar). It uses the venue's 21+ policy, includes the suggested donation in the price note, and leaves ticketed exceptions unpriced. The adapter estimates show duration from the next published start, up to 45 minutes.

Fetched on 2026-11-24, New York time.

| Source | Records | What a record is |
|---|---|---|
| `wikivoyage` | 335 venues | A "see" or "do" listing from the 23 Manhattan and Brooklyn district articles and the two borough articles. A venue listed on several pages is kept once, from the most specific page. |
| `nyc_parks` | 196 events | One event occurrence from the NYC Parks events feed, which reaches about two weeks ahead. Cancelled events, online events, and events placed outside Manhattan and Brooklyn are dropped. |
| `nyc_permitted_events` | 67 events | One date of a permitted public event: farmers markets, plaza events, parades, open streets, and block parties. Street events, sports permits, film shoots, other non-public types, and permits longer than 24 hours are dropped. |

## Rebuilding

```bash
python -m planner.ingest.run --source all
python -m planner.ingest.run --source nyc_parks --snapshot data/snapshots/nyc_parks/2026-11-24.json.gz
python -m planner.ingest.load
```

The first command fetches every source again and writes new snapshots.
The second rebuilds one source from a saved snapshot without fetching.
The third loads every staged source and the curated files into `planner.db`.
Embedding new text needs `GEMINI_API_KEY`, and loading does not.
A record whose embedding text has not changed reuses its stored vector, so a rebuild only pays for new or edited text.

## Record fields

| Field | Notes |
|---|---|
| `record_id` | `<source>:<source_id>`, stable across fetches |
| `kind` | `venue` or `event` |
| `title`, `description` | Cleaned of markup, URLs, and control characters |
| `category_hint` | The source's own label, such as a Wikivoyage section heading, a Parks category, or a permit type. The load maps it to the fixed category list with the tables in `planner/ingest/categories.py`. |
| `tags` | The source's extra labels, when it has any |
| `location_text`, `lat`, `lon` | As the source gave them |
| `borough` | `manhattan`, `brooklyn`, or null when it could not be determined |
| `area_hint` | The Wikivoyage district, for venues |
| `start`, `end` | Local New York time as `YYYY-MM-DDTHH:MM`, for events |
| `url` | The venue's or event's own page |
| `image_url` | A picture from the source, or null. NYC Parks gives one for some events, and it is stored over HTTPS. |
| `source_url` | Where the record came from. For Wikivoyage it is a permanent link to the exact page revision. |
| `details` | Source-specific fields, such as Wikivoyage's `price_text`, `hours_text`, and `lastedit`, a permitted event's `community_board`, or how a Parks event's borough was found |
| `embedding_text` | The exact text that was embedded |
| `embedding_sha256` | A hash of the model, the size, and the text, used to reuse vectors |

A new source joins the store by writing these three staging files and adding a category table for its labels.
The load does the rest: placement, plan dates, drop-in events, deduplication, and upserts.

## The store

The 2026-11-24 build holds 259 events and 313 venues.

| Count | What |
|---|---|
| 192 | Parks events. 4 have no coordinates and no park id, so they cannot be placed and are skipped. |
| 67 | Permitted events, placed by their community board |
| 64 | Events longer than 3 hours, loaded as drop-in events, mostly farmers markets |
| 313 | Wikivoyage venues, all with `visitable` set to 0. 22 have no coordinates and are skipped. |
| 71 | Visitable venues from `curated/venues.csv`, each with a sourced price, weekly hours, the dates those hours hold, and any date exceptions, with 218 discount rules. See "Curated venues" below. |
| 13 | Events whose own listing says they are free. Every other event's price is unknown. |

`search_events` returns events and the curated venues open on the date.
With a 10:00 to 21:00 window from Midtown, most dates from Nov 24 to Dec 8 have 9 to 16 candidates, about half of them fitness classes, and Saturday Dec 5 has 29.
After Dec 8 the Parks feed has not published yet, so those dates have almost nothing.

## Curated venues

Checked on 2026-11-30 on each venue's own visit or ticket page, which is the row's `source_url`.

- 71 venues: museums, historic houses, gardens, zoos, parks, landmarks, ferries, and rinks in Manhattan and Brooklyn, plus 10 seasonal entries.
- Seasonal entries use `hours_valid_from` and `hours_valid_to` so they are open only on their dates:
  - The Rink at Bryant Park, through 2027-02-28, open to midnight through 2027-01-03 as date exceptions. Its price is the cheapest skate rental, $18.72 with fees; skating with your own skates is free and shows as a potential saving.
  - The Bryant Park Holiday Shops, through 2027-01-03, with the dates and hours on Urbanspace's market page.
  - The Rockefeller Center tree lighting, 2026-12-02 from 19:00 to 22:00.
  - The Holiday Nostalgia Train, Sundays from 2026-12-06 to 2026-12-27. The schedule is from 6sqft's report of the Transit Museum's announcement, because the museum's page could not be read. Its price is the subway fare, left unknown.
  - The Union Square Holiday Market through 2026-12-24, the Columbus Circle Holiday Market from 2026-12-01 to 12-31, and the Herald Holiday Fair from 2026-12-02 to 2027-01-02, all from Urbanspace's market page.
  - Lightscape at Brooklyn Botanic Garden, through 2027-01-03. The ticket site sells entry windows from 4:30 to 8:15 pm, so the row's 21:30 close is an estimate of when the last visitors finish the trail. The 21+ nights (Dec 10 and 17) and the benefit night (Dec 8) are closed in the row. Peak nights are the list price; Off-Peak and Value Nights are one rule per date.
  - Brooklyn's Largest Menorah lighting at Grand Army Plaza, each night of Chanukah from 2026-12-04 to 12-11, at the times Chabad of Park Slope lists. The Manhattan menorah is left out until its 2026 times are published.
  - Wollman Rink, whose price depends on the day: Prime is the list price, and Peak and Off-Peak are one rule per date through January 2027, from the rink's calendar. Every price includes the $12 skate rental, and own skates are a $12 potential saving. WRAP tickets for IDNYC and New York Public Library cardholders are $16 with skates.
- Where most visitors must rent equipment, such as skates, the price counts the cheapest rental, and bringing your own is a potential saving rather than the default, so a plan never shows a rink as free when skating there costs money.
- Weekly hours hold from 2026-11-30 to 2027-02-28 unless the row says otherwise, such as the High Line's winter hours through March and Wollman Rink's season to 2027-03-16. The pages checked on 2026-11-30 gave no end date for these hours, so February assumes they do not change; Monday holidays (Jan 18 and Feb 15) were not rechecked. Brooklyn Botanic Garden stays valid only through Dec 31, because its January and February hours for 2027 are not published yet.
- Monthly programs are dated through February: Whitney free Second Sunday (Feb 14), Jewish Museum free Third Thursday evening (Feb 18), MAD pay what you wish on the first Wednesday (Feb 3), New Museum Family Day (Feb 7), and Poster House third Sundays through March.
- Wollman Rink's day types come from its 2026-27 calendar through the last Off-Peak day, March 13. Its Community Days (Jan 18, Feb 15, Mar 14 to 16) are free only for named groups that the flags do not cover, so those days keep the Prime price.
- Not added yet, because their 2027 dates are not announced on an official page: Central Park Winter Jam, the Chinatown Lunar New Year Firecracker Ceremony and Parade (Lunar New Year is Feb 6, 2027), and Brooklyn Museum First Saturdays.
- The 9/11 Memorial and the 9/11 Memorial Museum are separate venues: the outdoor Memorial is free and open 8 am to 8 pm every day, and the Museum is priced at its highest adult ticket, $36, since tickets run $24 to $36 by date and time. Its free Monday evenings (5:30 to 7 pm) and New York First Sundays (4 to 7 pm, for people who live, work, or study in New York) are potential savings, because both need a ticket from the museum website (`911memorial.org/visit`, `911memorial.org/faq/general`).
- Holiday hours were rechecked on 2026-12-01 for the indoor venues most likely to close, from each venue's own pages:
  - AMNH: closed Dec 25, open to 8 pm on Dec 5, Dec 19, and Jan 2, and 9 am to 8 pm on Dec 26 to 30 (`amnh.org/plan-your-visit/holiday-visit-tips`).
  - The Morgan: closes at 4 pm on Dec 24, closed Dec 25 and Jan 1 (`themorgan.org/visit`).
  - Neue Galerie: closes at 3 pm on Dec 24 and 31, closed Dec 25 and Jan 1 (`neuegalerie.org/visit/museum-holidays`).
  - Museum of the City of New York and Brooklyn Museum: closed Dec 25 and Jan 1 (`mcny.org/visit`, `brooklynmuseum.org/visit`).
  - Cooper Hewitt and the Intrepid: closed Dec 25 (`si.edu/museums/cooper-hewitt-smithsonian-design-museum`, `intrepidmuseum.org/plan-your-visit/visitor-information`).
  - New York Transit Museum: closed Dec 24, 25, and 31 and Jan 1 (`nytransitmuseumstore.com/hours-locations`).
  - 9/11 Museum: open 9 am to 7 pm every Tuesday in December, its usual closed day (`911memorial.org/special-hours`).
- Other venues are recorded only where a page showed them, such as the NYPL Schwarzman Building on Dec 4 and 6. The rest may still close on Dec 25 and Jan 1 without a row saying so; parks, the ferry, and outdoor spaces were not rechecked.
- `price_check_text` is filled only where the page's exact wording was seen. 27 venues have none yet, so the live price check skips them and their prices go stale after 14 days. Most are free parks, national memorials, and seasonal entries, and several seasonal prices change by date; AMNH lists the New York State resident price first, so a check text would match the wrong price, and MoMath and the Museum of Broadway write prices in forms the check cannot read.
- A pay-what-you-wish rule has a `value` only when the venue publishes a minimum.
- Monthly programs such as Second Sundays have one row per date, with `valid_from` and `valid_to` set to that date.
- The `senior` flag has no age, so a venue's own age limit is kept in the rule's note. MOCA counts seniors as over 55.
- Not modeled: discounts for students of named schools, and free or reduced entry for children, educators, military, and veterans, because the flags have no such groups. Where a venue offers it, its summary says so.
- Left out: the Morris-Jumel Mansion while it is temporarily closed, and the Manhattan menorah until its 2026 schedule is out.

## Embeddings

- Model: `gemini-embedding-2` at 768 dimensions.
- Documents are embedded as `title: {title} | text: {category}. {tags}. {description}`.
- Queries must be embedded as `task: search result | query: {query}`, through `planner.embeddings.embed_queries`, or the scores are not comparable.
- Both formats follow Google's guidance for retrieval with this model.
- The store keeps each query vector in `embedding_cache`, so a repeated interest costs no API call.

## Travel times

`curated/travel_times.csv` holds a transit time for every ordered pair of the 33 neighborhoods, by day and late at night, 2,112 rows.

- 10 routes between neighborhood centroids were checked in Google Maps on 2026-11-30: transit, the fastest option departing Wednesday, December 2, 2026, around noon.
- The fit is `minutes = 21.9 + 0.64 x ride`, where the ride is `get_travel`'s distance-based subway time. Late at night adds 10 minutes, as `get_travel` does.
- On routes left out of the fit, the error is 6.1 minutes on average and 8 at most. `get_travel`'s own estimate is off by 6.2 on average and 13 at most, so the fit mainly removes the large misses.
- A plain scale on the ride time was tried first and was worse than no calibration, 7.8 minutes on average and 18 at most: short trips take longer than their distance suggests because of the walk to and from stations, and long trips are faster because of express trains.
- Every row is still an estimate, and `get_travel` marks it as one.
- To refit, add routes to `curated/travel_checks.csv` and run `python -m planner.ingest.travel_table`, then `python -m planner.ingest.load`.

## Known gaps

- Wikivoyage prices and hours are free text written by volunteers.
  Most listings have no edit date or one from before 2022.
  They are leads for the checking pass, never prices to quote.
- 209 of the 313 Wikivoyage venues are in the `other` category, mostly landmarks and sights, because the fixed list has no category for them.
- 22 Wikivoyage venues have no coordinates.
- Permitted events have no description and no coordinates, and their titles are often terse.
  The "Special Event" type has 1,434 rows in Manhattan and Brooklyn, mostly private park permits, and is left out until someone filters it by hand.
- 4 Parks events have neither a park id nor coordinates, so their borough is null and the load skips them.
- No event source gives a price field. An event counts as free only when its own description says so without conditions, and every other event's price is unknown.
- A recurring event has one record per date, so the same title can fill a raw similarity ranking.
  Retrieval filters by date first, which removes most of this.

## Licenses and attribution

- Wikivoyage text is available under CC BY-SA 4.0.
  Any description shown to users must credit Wikivoyage and link to `source_url`.
- The neighborhood names and aliases come from Wikipedia's lists of community boards and, for a few landmark short names, the landmark's own article, under CC BY-SA 4.0, with the exact revision in each row's `source_url`.
- The permitted events dataset and the community district boundaries come from NYC Open Data, under the city's terms of use.
- The NYC Parks events feed is published on the agency's developer data page under the NYC.gov Terms of Use, read on 2026-12-01. Each event keeps its Parks `source_url`, and NYC Parks should be credited wherever its events are shown. See [docs/06](../docs/06-data-pipeline.md#22-notes-per-source).
