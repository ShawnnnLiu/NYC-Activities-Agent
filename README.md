# NYC Activities Planner

An agent that turns a free-text request into a validated, priced itinerary for one to three dates in Manhattan and Brooklyn.
It is the final project for COMS 4995-15, Introduction to Designing LLM Agents.

**Status on 2026-11-24:** ingest, retrieval, a first slice of the orchestration, and a basic front end are in.
`planner/ingest` downloads the sources, embeds them, and loads them into the SQLite store, and `planner/tools/search_events.py` returns the ranked candidates for a date.
`planner/orchestrator` runs one turn as a LangGraph graph: input check, constraint extraction, and for each date retrieval, selection, and scheduling, followed by the explanation.
The front end is a chat beside the plan, with three choices per time slot that switch without a model call.
[data/README.md](data/README.md) describes the data and how thin it still is.

Not built yet: `check_plan`, `live_search`, discount rules in `price_items`, the `save_profile` tool (its storage is in `planner/memory/profiles.py`), the model-based repair attempt, and the streamed step log.
The curated venues, opening hours, and discount rules are in `data/curated/`. Stage them with `python -m planner.ingest.run --source curated`, which needs `GEMINI_API_KEY`, before loading.
Until the travel table exists, every leg is an estimate from the distance between neighborhood centroids.

## Running the agent

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m planner.ingest.load
export GEMINI_API_KEY="..."
python -m planner.server
```

Then open http://127.0.0.1:8000.
Set `PLANNER_TODAY=2026-12-01` to pretend it is another day, and `MODEL_LITE` or `MODEL_MAIN` to try other Gemini models.

To run the tests, which make no API calls:

```bash
python -m pytest
```

## The idea in four lines

- The user says when they are free, where they are, their budget, and which discount cards they have.
- The agent returns a timed plan for each date, with the real price of every item after discounts.
- A language model interprets the request, ranks options, and explains the plan.
- Deterministic code does the pricing, scheduling, and validation, so the system stays reliable on a free-tier model.

## Where to find things

| Doc | What it covers | Read it if you are building |
|---|---|---|
| [01 Overview](docs/01-overview.md) | Problem, users, scope, main ideas, rubric map, glossary | Anything |
| [02 Architecture](docs/02-architecture.md) | Components, tech stack, repo layout, configuration, conventions | Anything |
| [03 Orchestration](docs/03-orchestration.md) | Turn flow, nodes, model calls, scheduler, repair loop, termination, swap path, step events | The agent loop |
| [04 Data model](docs/04-data-model.md) | SQLite tables and the JSON contracts (constraints, candidates, prices, plan) | Anything that reads or writes state |
| [05 Tools](docs/05-tools.md) | Contracts for the six tools | Tools, orchestration |
| [06 Data pipeline](docs/06-data-pipeline.md) | Sources and their checked status, ingest, normalization, curated files | Data collection |
| [07 Front end and API](docs/07-frontend-and-api.md) | HTTP endpoints, the event stream, the screen layout and its states | Front end, server |
| [08 Guardrails and threat model](docs/08-guardrails-and-threat-model.md) | Checks at each stage, threats, failure handling | Guardrails, design doc |
| [09 Evaluation](docs/09-evaluation.md) | Test set, metrics, baseline, adversarial cases, transcripts | Evaluation |
| [10 Milestones and open decisions](docs/10-milestones-and-open-decisions.md) | Dates, build order, the calls the team still has to make, risks | Planning |

The orchestration figure from the proposal is in [docs/assets](docs/assets) as a PNG and as an editable draw.io file.

## How to read the status labels

Every section in the docs is marked one of two ways.

- **Decided** means it is in the proposal or was settled in the design discussion on 2026-11-14.
- **Proposed** means it was filled in on 2026-11-23 so the spec is complete enough to build from, and the team has not reviewed it yet.

The proposed items that most need a team decision are collected in [doc 10](docs/10-milestones-and-open-decisions.md#3-open-decisions).
Numbers such as caps and thresholds are starting values to tune during evaluation, not measured results.

## Key dates

| What | When |
|---|---|
| Demo-ready (presenters are picked at random) | Mon, Dec 7, 2026, in class |
| Final code and design document | Mon, Dec 14, 2026, 11:59 PM ET |

## Source material

These files are frozen copies kept for reference.
The numbered docs above are the source of truth for implementation.

| File | What it is |
|---|---|
| [docs/reference/proposal-2026-11-16.pdf](docs/reference/proposal-2026-11-16.pdf) | The two-page proposal, latest local copy from Nov 16 |
| [docs/reference/proposal-section2-draft.md](docs/reference/proposal-section2-draft.md) | The longer Section 2 draft the proposal was cut down from |
| [docs/reference/project-summary-2026-11-14.md](docs/reference/project-summary-2026-11-14.md) | Rubric summary, team feedback, and the Nov 14 working decisions |
