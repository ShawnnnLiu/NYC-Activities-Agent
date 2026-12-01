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
| `curated/discount_rules.csv` | Student, senior, resident, and free-hours rules for those venues, each with its conditions and source |
| `curated/travel_checks.csv` | Transit times checked by hand for sample neighborhood pairs, read from a trip planner. `planner.ingest.travel_table` fits its estimate to them. |
| `curated/travel_times.csv` | Built by `python -m planner.ingest.travel_table` from the checks, and loaded into `travel_times`. See "Travel times" below. |
| `reference/community_districts.geojson` | NYC community district boundaries with water areas included, from NYC Open Data dataset `6ak9-vek3`, plus each district's land centroid from dataset `5crt-au7u`. Used to place records by coordinates and to find their borough. |
| `planner.db` | The store, built from `staging/` and `curated/`. It is not committed, because it can be rebuilt in under a second with no API key. |

## Sources in the current build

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
| 7 | Visitable venues from `curated/venues.csv`, each with a sourced price, weekly hours, date exceptions, and discount rules |
| 13 | Events whose own listing says they are free. Every other event's price is unknown. |

`search_events` returns events and the curated venues open on the date.
With a 10:00 to 21:00 window from Midtown, most dates from Nov 24 to Dec 8 have 9 to 16 candidates, about half of them fitness classes, and Saturday Dec 5 has 29.
After Dec 8 the Parks feed has not published yet, so those dates have almost nothing.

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
- The terms for the NYC Parks events feed have not been read yet, which is an open point in [docs/06](../docs/06-data-pipeline.md#9-open-points-for-the-data-owner).
