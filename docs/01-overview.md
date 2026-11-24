# 01 Overview

## 1. Problem and users (Decided)

New York has thousands of events every day, scattered across dozens of websites.
Discounts are harder to find than events, and residents, students, and tourists qualify for different deals.
Fitting events into a real day, with start times, opening hours, and travel between neighborhoods, is one more step.
The result is that people overpay, miss events, or make plans that do not work.

The intended users are residents, students, and tourists in New York with any budget.

## 2. What the agent does (Decided)

Example request: "I'm visiting Friday to Sunday, free from 10 am to 9 pm, staying near Times Square, with $150 total and a student ID."

Given a request like that, the agent:

- finds events that match the user's dates, hours, location, and interests;
- shows each event's final price after the discounts the user is eligible for;
- builds a timed itinerary for each day that fits the budget;
- updates the plan when the user asks for changes.

## 3. Scope (Decided)

| In scope | Out of scope |
|---|---|
| Manhattan and Brooklyn | Other boroughs and anywhere outside NYC |
| One to three specific dates per request | Open-ended ranges such as "sometime this month" |
| Recommending and explaining a plan | Buying tickets, making reservations, applying for cards |
| Admissions and transport in the budget | Food, shopping, and lodging costs |
| Nightlife, for now | Nightlife is dropped if it proves infeasible |

## 4. Main ideas

These are the ideas the whole design hangs on.
Each one traces back to the proposal or the Nov 14 discussion unless marked otherwise.

### 4.1 The model interprets, code computes (Decided)

The language model parses the request, ranks candidates, and explains the plan.
Code computes prices, assigns times, sums the budget, and validates the result.
The model returns ids, never prices or times, so every number the user sees comes from the store or from code.
This is what makes the agent work on a free-tier model, which is weaker at arithmetic and tool use.

### 4.2 Bounded propose, validate, repair (Decided)

The agent is a fixed pipeline with one repair loop, not open-ended ReAct.
The model proposes a selection, code schedules and checks it, and a failed check triggers a repair up to a fixed cap.
A turn always ends in one of five ways: a valid plan, a flagged partial plan that names what to relax, a clarifying question, a direct answer, or a refusal.

### 4.3 Honest prices (Decided)

Every item carries three numbers.

| Number | Meaning | Counts toward the budget |
|---|---|---|
| List price | The cost before any discount | Yes, when no discount applies |
| Applied discount | A discount the user can use as-is on that date | Yes |
| Potential discount | A discount that needs an advance step, such as a reservation | No, shown as a (-) and marked not guaranteed |

An unknown price stays unknown and is never treated as $0.
Every price shows its source and the date it was fetched or verified.

### 4.4 Options over reprompting (Decided)

A day is a list of slots.
Each slot has a pick and a dropdown of alternatives that were already checked to fit.
The user changes the plan by choosing, and a swap is re-validated in code without a model call.
The budget is a hard constraint, for the agent's plans and for swaps alike.
An option that would break the schedule or put the plan over budget cannot be chosen.

### 4.5 Store first, live only as a fallback (Decided)

Events are ingested in batches ahead of time into one SQLite file.
Requests read the local store, which avoids rate limits, keeps demo turns fast, and gives the evaluation a frozen snapshot.
One live path exists: if the store returns too few candidates for a date, a live search tool queries an allowlist of official sources.

### 4.6 Scraped text is untrusted (Decided)

Event pages are reduced to structured fields at ingestion.
Only normalized fields reach the planning prompt.

### 4.7 Every model call is followed by a code check (Proposed)

The prompt asks for a behavior and the code enforces it.
This pattern carried the HW3 agent and it maps directly onto the guardrail requirement.
The pairs are listed in [03 Orchestration](03-orchestration.md#5-model-calls).

### 4.8 "Today" is an input (Decided)

The current date is passed into the agent, never read from the clock inside a node.
Phrases like "this Sunday" then resolve the same way every run, so the evaluation set stays valid and the demo can be rehearsed on a frozen snapshot.

## 5. Nightlife constraints (Decided)

Nightlife is in for now.
These constraints are designed in from the start.

| Constraint | Consequence in the design |
|---|---|
| Many venues are 21+, some 18+ | Items carry a minimum age, and the agent needs an age band before suggesting them |
| Events run past midnight | Times are stored as minutes from the start of the plan date, so a plan can cross into the next calendar date |
| Cover charges are often unpublished | The price is stored as unknown, shown as unknown, and left out of the budget total with a warning |
| Late-night transit is slower | The travel table has a separate late-night period |
| The trip home matters | Every day ends with a leg back to the starting point, shown in the itinerary |

## 6. How the rubric maps to this design

| Rubric component | What satisfies it | Doc |
|---|---|---|
| Data incorporation | Batch ingest from official sources, curated venue and discount files, one normalized schema | [06](06-data-pipeline.md) |
| Memory and retrieval | One SQLite store with three layers: knowledge base, session state, user profile. Hard filters, then embedding ranking. Exact lookup for discounts. | [04](04-data-model.md) |
| Three tools | Six tools, four of them on the critical path of every plan | [05](05-tools.md) |
| Robust system design | Explicit nodes, routing, repair cap, and five termination outcomes | [03](03-orchestration.md) |
| Front end | Chat, day-by-day itinerary with alternatives, budget bar, step log | [07](07-frontend-and-api.md) |
| Guardrails and exception handling | Checks on input, tool calls, data, and output, with a failure path at every stage | [08](08-guardrails-and-threat-model.md) |
| Evaluation framework | About 40 requests, a no-tools baseline, failure and adversarial cases | [09](09-evaluation.md) |

The design document also needs a system flow graph, a threat model diagram, and three transcripts.
The flow graph starts from [03](03-orchestration.md#2-turn-flow), the threat model from [08](08-guardrails-and-threat-model.md), and the transcripts from [09](09-evaluation.md#7-transcripts-for-the-design-document).

## 7. Course constraints that shape the build

- **Free model:** the agent must work effectively with Gemini Flash or a free OpenRouter model, even if a paid model is used during development.
- **Rate limits:** the course expects teams to cache intermediate outputs and to run evaluation early, not at the end.
- **Demo-ready on Dec 7:** every team must be prepared that day, and presenters are picked at random at the start of class.
- **The demo must show every component:** input processing, data, memory and retrieval, tool calls, a guardrail intervening, progress tracking, and the final output.
- **Graders run the zip from the README:** there should be no services to start beyond one command.
- **Late days:** they apply to the deliverables only, and every team member must have one to use one.

## 8. Team

Ann Li, Elad Tisch, Kanykei Anarbekova, and Shawn Liu.

| Area | Owner |
|---|---|
| Agent orchestration | Shawn |
| Data pipeline, tools, front end, guardrails, evaluation | Not recorded yet |

## 9. Glossary

| Term | Meaning |
|---|---|
| Candidate | One thing the user could do on a date: a fixed-start event or an open-window visit to a venue |
| Fixed-start | A candidate with a set start and end, such as a 7 pm show |
| Open-window | A candidate the user can start any time within opening hours, such as a museum visit |
| Slot | One position in a day, holding a pick and its alternatives |
| Pick | The option currently selected in a slot |
| Alternative | Another option in the same slot that is already checked to fit |
| Leg | The trip between two consecutive stops, including the first trip from the start and the last trip back |
| Plan date | The calendar date a day of the plan belongs to, even if it runs past midnight |
| Swap | The user choosing an alternative in the itinerary view |
| Eligibility flag | A yes or no fact such as "student" or "idnyc", never an ID number |
| Applied discount | A discount usable as-is on that date, counted in the budget |
| Potential discount | A discount that needs an advance step, shown but not counted |
| Step event | One structured record the orchestrator emits per step, which the step log renders |
