# NYC Activities Planner

An agent that turns a free-text request into a validated, priced itinerary for one to three dates in Manhattan and Brooklyn.
It is the final project for COMS 4995-15, Introduction to Designing LLM Agents.

**Status on 2026-11-26:** ingest, retrieval, live lookup, budget-driven planning, and a basic front end are in.
`planner/ingest` downloads the sources, embeds them, and loads them into the SQLite store, together with 7 curated venues whose prices and hours were checked on their own pages.
`planner/orchestrator` runs one turn as a LangGraph graph: input check, a rewrite of short follow-ups into self-contained requests, constraint extraction, and for each date live lookup, retrieval, pricing, selection, and a search over feasible day plans, then a step that splits the budget across the dates, followed by the reply.
While planning, the agent fetches current NYC Parks and permitted-event listings and confirms curated venue prices on the venues' own pages, as described in [docs/06](docs/06-data-pipeline.md#8a-live-lookup-built-on-2026-11-26). The itinerary shows pricing sources and freshness when available.
The React front end shows chat beside a day-by-day itinerary and a budget panel. It includes optional initial trip presets, a read-only Trip context, and execution records after each reply. Available alternatives switch without a model call. Start as a guest or use a saved profile to carry discount eligibility, age band, and interests into future trips.
[data/README.md](data/README.md) describes the data and how thin it still is: only 13 events say they are free and 7 venues have sourced prices, so most event prices are unknown.

The expanded catalog covers cafés, bookstores, and the carousel across Manhattan, DUMBO, and Williamsburg. The planner uses published weekly hours and recorded date exceptions. Each stop with a published address has a map link in its pricing details.
For starts in DUMBO and Williamsburg, the planner checks the [DUMBO Improvement District calendar](https://dumbo.nyc/events/) or [Pete's Candy Store's showtimes](https://www.petescandystore.com/calendar) for the requested date. The dated catalog also includes organizer listings for the Whitney, Domino Park, and St. Ann's Warehouse. Check the event link for ticket availability.

Not built yet: `check_plan` as a separate tool, the model-based repair attempt, the streamed step log, and accessibility needs such as step-free routes.
Until the travel table exists, every leg is an estimate from the distance between neighborhood centroids.

## How the budget works

- The budget is read as an amount in US dollars, shared or per person, for the whole plan or per date, covering admissions and transit fares, with an optional meal allowance and an amount to hold back. The plan shows that reading in one sentence and lists what it does not cover, such as food.
- When it matters and the request does not say, such as "$100 for two people", the agent asks one short question.
- Every price has a status: verified (sourced and recently confirmed, or the listing says it is free), estimated (sourced but stale), a range (counted at its top price), or unknown (never counted as free).
- For an explicit hard cap or a $0 budget, the scheduler excludes stops whose price has no usable amount or upper bound. A more flexible plan can include an unpublished price, which is never counted as free.
  With a limit, such a stop makes the budget "not confirmed", because the plan can't be shown to fit.
  The budget status, verified, estimated, or not confirmed, is kept separate from whether the schedule works.
- Discounts apply only on their dates and only when the user said they qualify. A deal that needs a reservation, or a pay-what-you-wish with no minimum, is shown but not counted.
- The agent compares complete feasible day plans, including the fares their routes need, tries a cheaper suitable stop before dropping one, and compares the dates together so the first date does not use up the money. It never rewards spending.
- Every swap, budget change, and party-size change recalculates the whole plan. A change that would break the limit is refused; the limit is never relaxed by the agent.
- A dated menu estimate covers the specified café drink, including estimated sales tax where shown. Other food and drink stay outside the plan unless you set a meal allowance.

## Running the agent on your computer

You need Python 3.11 or newer (tested on 3.12) and your own Gemini API key.
The React build also requires npm and Node.js 22.12 or newer in the 22.x series, or Node.js 24 or newer.
"Runs locally" means the app server, the browser page, and the SQLite store are on your computer.
Gemini and the live sources are still reached over the internet, so this is not offline inference.

**1. Get a Gemini API key.**
Create one in Google AI Studio at https://aistudio.google.com/apikey.
No key comes with this repository.
Keep it in your own `.env` file, which Git ignores, and never put it in the front end, a commit, a screenshot, or a log.

**2. Install, configure, load, and start.**

Run these commands from the repository root. Use the virtual environment's Python for the other Python commands below.

Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# Open .env and set your own GEMINI_API_KEY.
.\.venv\Scripts\python.exe -m planner.ingest.load
npm --prefix frontend ci
npm --prefix frontend run build
.\.venv\Scripts\python.exe -m planner.server
```

macOS or Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# Open .env and set your own GEMINI_API_KEY.
.venv/bin/python -m planner.ingest.load
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m planner.server
```

Then open http://127.0.0.1:8000/ for the React workspace. The original frontend is at http://127.0.0.1:8000/legacy/ and also serves `/` if FastAPI starts without a React build. See the [frontend README](frontend/README.md) for Vite development, proxy settings, and troubleshooting.
The load step builds `data/planner.db` from the staged files in the repository in about a second, and needs no key and no network.
`requirements.txt` includes `tzdata`, because Windows has no built-in time zone database for `America/New_York`.

**3. Check the setup.**

| Check | Command | Calls Gemini |
|---|---|---|
| Local status: Python, store, listings coverage and age, whether a key is set | `python -m planner.doctor` or `GET /api/health` | No |
| Real generation with both models and a real embedding | `python -m planner.doctor --online` | Yes |

Both report a missing key, an invalid key, a denied permission, an exhausted quota, an unavailable model, and a network failure as separate cases, each with what to do about it.
The server starts without a key, so the health check still works, and a chat message without a key answers with the setup steps instead of an error.

**Settings.** `.env.example` lists every setting.
A variable already set in your shell wins over `.env`.
If both `GOOGLE_API_KEY` and `GEMINI_API_KEY` are set, the Gemini SDK uses `GOOGLE_API_KEY`.
`MODEL_MAIN` (default `gemini-3.6-flash`) and `MODEL_LITE` (default `gemini-3.5-flash-lite`) must accept `thinking_level` `minimal`.
Changing `MODEL_EMBED` makes the staged vectors incompatible, and the load refuses them until you rebuild with the refresh command below.
Set `PLANNER_TODAY=2026-12-01` to pretend it is another day when demoing against the saved listings.
Without it, a plan for today starts no earlier than the current time in New York, and `PLANNER_NOW` can pretend it is another time.

**Refreshing the listings online.**
The load step only reads what is already staged.
To download fresh listings, embed any new text (this needs the key), and load them:

```bash
python -m planner.ingest.run --source all
python -m planner.ingest.load
```

On Windows, run the same two modules with `.\.venv\Scripts\python.exe -m ...`.
The three sources need no credential beyond the Gemini key.
During planning the agent also fetches listings and checks venue prices live, which needs no credential at all and no search provider.
Set `PLANNER_LIVE_LOOKUP=0` to plan from the store only.

**Tests.** They use fixtures and make no API calls, even when a key is set:

```bash
python -m pytest
```

**Lint.** `ruff.toml` pins ruff 0.17, so everyone gets the same default rules:

```bash
uvx ruff@0.17.6 check .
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
| [07 Front end and API](docs/07-frontend-and-api.md) | HTTP endpoints, execution records, the screen layout and its states | Front end, server |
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
