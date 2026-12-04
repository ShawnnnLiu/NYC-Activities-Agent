# 02 Architecture

## 1. Components (Decided)

The system has an offline side and a request side.
They meet in one SQLite file.

```mermaid
flowchart LR
    subgraph Offline
        SRC["Sources: APIs, feeds, curated files"] --> ING["Batch ingest: fetch, normalize, dedupe, embed"]
    end
    subgraph Store["SQLite store"]
        KB[("Knowledge base")]
        SS[("Session state")]
        UP[("User profile")]
    end
    subgraph Request["Request side, one process"]
        FE["Front end: chat, itinerary, step log"] --> API["HTTP API"]
        API --> ORC["Orchestrator"]
        ORC --> LLM["Model client"]
        ORC --> TOOLS["Six tools"]
    end
    ING --> KB
    TOOLS --> KB
    TOOLS --> UP
    ORC --> SS
    ORC --> UP
    API --> SS
```

| Component | Responsibility | Spec |
|---|---|---|
| Batch ingest | Pull events from sources, normalize them into one schema, deduplicate, embed, and load curated files | [06](06-data-pipeline.md) |
| Knowledge base | Events, venues, opening hours, discount rules, travel times, neighborhoods | [04](04-data-model.md) |
| Session state | Constraints, candidates, the current plan, turns, and the step log for one conversation | [04](04-data-model.md) |
| User profile | Eligibility flags, age band, home base, interests, places visited or disliked | [04](04-data-model.md) |
| Tools | `search_events`, `live_search`, `price_items`, `get_travel`, `check_plan`, `save_profile` | [05](05-tools.md) |
| Orchestrator | Runs one turn: input check, routing, constraints, the per-date plan loop, repair, explanation, output check | [03](03-orchestration.md) |
| Model client | One wrapper for every model call: structured output, retries, fallback model, evaluation cache | [03](03-orchestration.md#5-model-calls) |
| HTTP API | Guest sessions, messages with completed-turn events, and swaps. Streaming and profiles are deferred. | [07](07-frontend-and-api.md) |
| Front end | React guest chat, Trip context, a day-by-day itinerary with pricing and alternatives, a budget bar, and completed-turn execution records | [07](07-frontend-and-api.md) |

## 2. Tech stack (Proposed)

SQLite is decided in the proposal.
Everything else in this table is proposed.
It reuses the stack that already passed in-person grading for HW3, where a clean unzip installed and ran in under a minute with one API key.

| Layer | Choice | Why | Alternative considered |
|---|---|---|---|
| Language | Python 3.11 or newer | Matches HW3 and the course examples | None |
| Orchestration runtime | LangGraph: one function per node over a typed turn state, chosen on 2026-11-23 | The graph is the design document's system flow, and the nodes stay plain functions that are easy to test | Plain Python nodes with no framework |
| Model | Gemini Flash family through `google-genai`, with a lite tier for short classification calls and the main tier for extraction and selection | The course names Gemini Flash as sufficient and HW3 already has a tested client | A free OpenRouter model behind the same client interface |
| Embeddings | `gemini-embedding-2` at 768 dimensions, stored with each event and venue | One API key for graders. Google's newer stable model, free on the free tier, and normalized at 768 dimensions. 768 dimensions keeps the zip small, where HW3's 3,072 dimensions made it 27 MB. | `gemini-embedding-001`, the older text-only model. A local embedding model, which was too slow and memory-hungry in HW3. |
| Vector search | Brute-force cosine in `numpy` over the rows that survive the SQL filters | A few thousand events at most, so there is no separate vector database to keep in sync | sqlite-vec |
| Store | One SQLite file through the standard library `sqlite3` module | Decided. Graders run the zip from a README with no services to start. | None |
| Data contracts | Pydantic models, shared by the tools, the orchestrator, and the API | One definition gives validation, the JSON schema for model output, and the API types | Hand-written dicts |
| Server | FastAPI with uvicorn, which also serves the built front end | One command on one port | Separate front-end server |
| Progress stream (deferred) | Proposed server-sent events on the message endpoint | The proposed log and itinerary would fill in as the agent works | Polling |
| Front end (built) | React, Vite, TypeScript, Tailwind, and shadcn/ui | Matches HW3. The client types describe the FastAPI response fields it reads. | Streamlit or Gradio, which make the alternatives dropdown and day tabs harder to polish |
| Tests | `pytest`, with a fake model client and a small seeded database | Orchestration can be tested with no API calls | None |

Known-good version pins from HW3, as a starting set for `requirements.txt` and `package.json`:
`google-genai==2.34.0`, `fastapi==0.162.0`, `uvicorn==0.54.0`, `numpy==2.4.6`, `requests==2.34.2`, `react 19.3.1`, `vite 8.3.5`.

### Model ids and free-tier limits

Model ids are configuration, not code.
HW3 used `gemini-3.5-flash-lite` for the lite tier and `gemini-3.5-flash` for the main tier.
HW3 ran on a paid key, so the free-tier behavior of those ids is not yet confirmed for this project.

Google's rate-limit page, read on 2026-11-23, no longer lists a fixed free-tier table.
It says limits are per project, depend on the usage tier, and are shown in AI Studio, and that daily quotas reset at midnight Pacific time.
The first setup task is therefore to open AI Studio on a free-tier project and record the requests per minute and per day for the two chosen models and the embedding model.
The call budget in [03](03-orchestration.md#8-limits-proposed) should then be checked against those numbers.

## 3. Repository layout (Proposed)

```text
NYC-Activities-Agent/
  README.md
  requirements.txt
  docs/
  planner/
    config.py
    models.py
    llm.py
    db.py
    schema.sql
    embeddings.py
    travel.py
    server.py
    orchestrator/
      turn.py
      state.py
      events.py
      prompts.py
      scheduler.py
      repair.py
      swap.py
      nodes/
        input_check.py
        route.py
        fill_constraints.py
        retrieve_and_price.py
        select_into_slots.py
        schedule_and_validate.py
        explain.py
        output_check.py
        answer_question.py
        update_profile.py
    tools/
      registry.py
      search_events.py
      live_search.py
      price_items.py
      get_travel.py
      check_plan.py
      save_profile.py
    memory/
      knowledge.py
      embedding_cache.py
      session.py
      profile.py
    ingest/
      run.py
      load.py
      ticketmaster.py
      nyc_permitted_events.py
      nyc_parks.py
      wikivoyage.py
      curated.py
      districts.py
      categories.py
      normalize.py
      embed.py
  frontend/
    workspace/       # React source and bundled assets
    legacy/          # Original static frontend
    dist/            # Generated build, ignored by Git
  data/
    planner.db
    curated/
      neighborhoods.csv
      place_aliases.csv
      venues.csv
      venue_hours.csv
      discount_rules.csv
      travel_times.csv
    snapshots/
    staging/
    reference/
      community_districts.geojson
  eval/
    cases/
    run_eval.py
    baseline.py
  tests/
```

| Path | Holds |
|---|---|
| `planner/models.py` | The shared contracts from [04](04-data-model.md). Every other module imports from here. |
| `planner/llm.py` | The model client. Ported from HW3's `src/llm.py`. |
| `planner/orchestrator/turn.py` | `run_turn`, the only entry point the server calls for a message |
| `planner/orchestrator/nodes/` | One file per node in the flow, each a function from turn state to turn state |
| `planner/orchestrator/scheduler.py` | Pure code that turns a selection into timed slots and swap-safe alternatives |
| `planner/tools/registry.py` | Argument validation, timeouts, caps, and step-event logging for every tool call |
| `planner/memory/` | Read and write helpers for the three layers of the store, and the query embedding cache |
| `planner/embeddings.py` | The embedding formats and API calls, shared by ingest and the request side |
| `planner/travel.py` | Distance and travel-time helpers, used by the area filter now and by `get_travel` later |
| `planner/ingest/` | Offline only. Nothing here is imported by the request side except `normalize.py`, which `live_search` reuses. |
| `planner/ingest/load.py` | Loads the staged records and the curated files into the store: placement, plan dates, categories, deduplication, and upserts |
| `data/planner.db` | The store. It ships in the zip so graders need no ingest step. |
| `data/curated/` | Hand-maintained CSV files, each row with a source and a verified date |
| `data/snapshots/` | Raw source responses per ingest run, kept so a run can be reproduced |
| `data/staging/` | Extracted records and their embeddings per source, the input the store is loaded from |
| `data/reference/` | Small fixed files the pipeline needs, such as the community district boundaries |

## 4. Configuration (Proposed)

All settings are read once in `planner/config.py` from environment variables with defaults.

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | none, required | The only key needed. Read from the shell or from `.env`, which is loaded first and never overrides the shell. If `GOOGLE_API_KEY` is also set, the SDK uses that one. |
| `TICKETMASTER_API_KEY` | none, optional | Needed for ingest and for the Ticketmaster part of `live_search`. Without it, `live_search` uses the keyless sources only. |
| `PLANNER_DB` | `data/planner.db` | Path to the store |
| `PLANNER_TODAY` | unset | A date such as `2026-12-05`. When set, it replaces the real date everywhere. Used for evaluation and demo rehearsal. With it set and `PLANNER_NOW` unset, today's free hours are planned as stated. |
| `PLANNER_NOW` | unset | A New York time such as `2026-12-03T17:45`. Today's free hours start no earlier than it, and its date is today unless `PLANNER_TODAY` is set. Used by tests and the red-team evaluation. |
| `MODEL_LITE` | `gemini-3.5-flash-lite` | Short classification calls. Must accept `thinking_level` `minimal`. |
| `MODEL_MAIN` | `gemini-3.6-flash` | Extraction, selection, question answering. `gemini-3.5-flash`, the earlier default, is not a published model. |
| `PLANNER_LIVE_LOOKUP` | `1` | `0` plans from the store only, with no live listing or price request |
| `MODEL_EMBED` | `gemini-embedding-2` | Interest, event, and venue embeddings |
| `LLM_CACHE` | unset | Path to a reply cache. Set only by the evaluation scripts. |

The numeric limits live in the same file and are listed in [03](03-orchestration.md#8-limits-proposed).

## 5. Run flow (Built on 2026-11-26)

The commands for Windows PowerShell and for macOS or Linux are in the [README](../README.md#running-the-agent-on-your-computer).
Build the React workspace before starting FastAPI to serve it at `/`. The original HTML, CSS, and JavaScript frontend is still available at `/legacy/` and serves `/` if the build is absent at startup. The [frontend README](../frontend/README.md) covers the Vite development server and hot reload.
The store is not committed: `python -m planner.ingest.load` builds it from the committed staging files in about a second, with no key and no network.
Refreshing the listings is a separate command pair, `python -m planner.ingest.run --source all` then `python -m planner.ingest.load`.
`python -m planner.doctor` reports the setup, and `--online` adds real Gemini and live source calls.

## 6. Conventions (Proposed)

These rules apply across every module, and breaking any of them causes subtle bugs.

| Topic | Rule |
|---|---|
| Money | Integer cents everywhere. `null` means unknown and is never coerced to 0. |
| Time zone | All times are America/New_York. |
| Time of day | Minutes from 00:00 of the plan date. A value of 1440 or more is after midnight, so 01:30 the next morning is 1530. |
| Dates | ISO `YYYY-MM-DD` strings. |
| Today | Read from `config.today()` only, which honors `PLANNER_TODAY`. No node calls the clock directly. The time today's hours start from comes from `config.planning_now()`, which honors `PLANNER_NOW` and `PLANNER_TODAY`. |
| Candidate ids | `evt:<id>` for an event and `ven:<id>` for a venue visit. A time-bound deal changes a venue's price by start time instead of adding a candidate. |
| Model output | Always structured JSON against a schema, validated before use. The model returns ids, never prices or times. |
| Tool results | Tools never raise into the orchestrator. They return an envelope with `ok`, `data`, and `error`. |
| State writes | Session state is saved once, after the turn succeeds. A failed turn leaves the stored state unchanged. |
| Concurrency | One turn at a time per session, enforced by a per-session lock. |
| Secrets and privacy | Keys come from the environment only. The profile stores flags and an age band, never ID numbers or a birth date. |
| Provenance | Every event, venue, price, discount rule, and travel row carries a source and a fetched or verified date. |
