# Data

This folder holds the raw source downloads, the extracted records with their embeddings, and small reference files.
The SQLite store described in [docs/04](../docs/04-data-model.md) is not built yet.
The staged records are the input it will be loaded from.

## Layout

| Path | What it holds |
|---|---|
| `snapshots/<source>/<date>.json.gz` | The raw response of one fetch, named by its New York date, so every staging build can be reproduced |
| `staging/<source>/records.jsonl` | One extracted record per line, cleaned but not yet normalized into the store schema |
| `staging/<source>/embeddings.npy` | A float32 matrix of unit-length vectors. Row i is the embedding of line i of `records.jsonl`. |
| `staging/<source>/manifest.json` | The snapshot used, the record count, and the embedding model, size, and text format |
| `reference/borough_boundaries.geojson` | NYC borough boundaries with water areas included, from NYC Open Data dataset `wh2p-dxnf`, used to place events by coordinates |

## Sources in the current build

Fetched on 2026-11-24, New York time.

| Source | Records | What a record is |
|---|---|---|
| `wikivoyage` | 335 venues | A "see" or "do" listing from the 23 Manhattan and Brooklyn district articles and the two borough articles. A venue listed on several pages is kept once, from the most specific page. |
| `nyc_parks` | 216 events | One event occurrence from the NYC Parks events feed, which reaches about two weeks ahead. Events placed outside Manhattan and Brooklyn are dropped. |
| `nyc_permitted_events` | 154 events | One date of a permitted public event: street events, farmers markets, plaza events, parades, open streets, and block parties. Sports permits, film shoots, and other non-public types are dropped. |

## Rebuilding

```bash
python -m planner.ingest.run --source all
python -m planner.ingest.run --source nyc_parks --snapshot data/snapshots/nyc_parks/2026-11-24.json.gz
```

The first command fetches every source again and writes new snapshots.
The second rebuilds one source from a saved snapshot without fetching.
Embedding new text needs `GEMINI_API_KEY`.
A record whose embedding text has not changed reuses its stored vector, so a rebuild only pays for new or edited text.

## Record fields

| Field | Notes |
|---|---|
| `record_id` | `<source>:<source_id>`, stable across fetches |
| `kind` | `venue` or `event` |
| `title`, `description` | Cleaned of markup, URLs, and control characters |
| `category_hint` | The source's own label, such as a Wikivoyage section heading, a Parks category, or a permit type. Mapping to the fixed category list is a later step. |
| `tags` | The source's extra labels, when it has any |
| `location_text`, `lat`, `lon` | As the source gave them |
| `borough` | `manhattan`, `brooklyn`, or null when it could not be determined |
| `area_hint` | The Wikivoyage district, for venues |
| `start`, `end` | Local New York time as `YYYY-MM-DDTHH:MM`, for events |
| `url` | The venue's or event's own page |
| `source_url` | Where the record came from. For Wikivoyage it is a permanent link to the exact page revision. |
| `details` | Source-specific fields, such as Wikivoyage's `price_text`, `hours_text`, and `lastedit`, or how a Parks event's borough was found |
| `embedding_text` | The exact text that was embedded |
| `embedding_sha256` | A hash of the model, the size, and the text, used to reuse vectors |

## Embeddings

- Model: `gemini-embedding-2` at 768 dimensions.
- Documents are embedded as `title: {title} | text: {category}. {tags}. {description}`.
- Queries must be embedded as `task: search result | query: {query}`, through `planner.ingest.embed.embed_queries`, or the scores are not comparable.
- Both formats follow Google's guidance for retrieval with this model.

## Known gaps

- Wikivoyage prices and hours are free text written by volunteers.
  Most listings have no edit date or one from before 2022.
  They are leads for the checking pass, never prices to quote.
- 22 Wikivoyage venues have no coordinates.
- Permitted events have no description and no coordinates, and their titles are often terse.
  The "Special Event" type has 1,434 rows in Manhattan and Brooklyn, mostly private park permits, and is left out until someone filters it by hand.
- 4 Parks events have neither a park id nor coordinates, so their borough is null.
- A recurring event has one record per date, so the same title can fill a raw similarity ranking.
  Retrieval filters by date first, which removes most of this.

## Licenses and attribution

- Wikivoyage text is available under CC BY-SA 4.0.
  Any description shown to users must credit Wikivoyage and link to `source_url`.
- The permitted events dataset and the borough boundaries come from NYC Open Data, under the city's terms of use.
- The terms for the NYC Parks events feed have not been read yet, which is an open point in [docs/06](../docs/06-data-pipeline.md#9-open-points-for-the-data-owner).
