# 2. High-Level Agent Design

The agent turns a free-text request into a validated, priced itinerary for one or more dates in Manhattan and Brooklyn.
A language model interprets the request, ranks options, and explains the plan, while deterministic code handles pricing, scheduling, and validation, so the system stays reliable on a free-tier model.
Figure 1 shows the flow for one conversational turn.

**Data collection and parsing.**
A batch pipeline ingests events from official and open sources (the Ticketmaster Discovery API and NYC Open Data listings of permitted and parks events) and from curated niche listings (such as Posh, Resident Advisor, The Skint, and Screen Slate), captured as weekly snapshots where each site's terms permit.
Each record is normalized into one schema (venue, neighborhood, time, duration, list price, age limit, source, and fetch date) and deduplicated.
Discount rules (IDNYC, Culture Pass, student and resident programs, museum free hours) are curated by hand, each with its eligibility, conditions, and source.

**Memory and retrieval.**
A single SQLite store holds three layers: a knowledge base (events, venues, discount rules, travel times), session state (constraints, candidates, the current plan, and a step log), and a small user profile (eligibility flags, home base, interests, and places visited or disliked).
Events are retrieved by hard filters on date, hours, area, and price, then ranked by embedding similarity to the user's interests.
Discounts are retrieved by exact match on venue, eligibility, and date.

**Tools.**
The agent can call six tools: `search_events`, `live_search` (a fallback when the store returns too few candidates), `price_items` (list price, applied discount, and potential discount), `get_travel` (time, mode, and fare), `check_plan` (timing, budget, and eligibility), and `save_profile`.

**Decision logic.**
Each message passes an input check and is routed as a plan request, a question, or a profile update.
The agent fills constraints from the message and profile, and asks a clarifying question if a required one is missing.
For each date it retrieves and prices candidates, the model assigns them to time slots with ranked alternatives, and code schedules and validates the result.
A failed check triggers a repair, up to a fixed cap.
A turn ends with a valid plan, a flagged partial plan that names what to relax, a clarifying question, a direct answer, or a refusal.

**Front end.**
A chat window sits beside an itinerary view that shows one day at a time in chronological order, with tabs to switch days.
Each event has a dropdown of pre-validated alternatives, so users change the plan by choosing instead of reprompting, and a swap is re-validated in code without a model call.
Each item shows its list price, applied discount, and potential savings marked as not guaranteed, and a budget bar tracks admissions plus transport.
A step log shows the agent's progress and tool calls.

**Guardrails.**
Inputs are checked for scope, injection attempts, and implausible values.
Tool calls are schema-validated, capped in number, and time-limited, and live search is restricted to an allowlist of sources.
Scraped text is treated as untrusted and never reaches the planning prompt.
Every plan must pass `check_plan` on timing and eligibility before it is shown, and prices come only from the store, with their source and date.
Nightlife suggestions require a 21+ flag, and the profile stores flags, never ID numbers.

---

**Figure 1.** Orchestration flow for one conversational turn.
A message passes the input check, is routed, and becomes a set of constraints.
For each requested date the agent retrieves and prices candidates, the model assigns them to time slots, and code schedules and validates the result, repairing at most *k* times.
Every reply passes the output check, and alternative swaps from the itinerary view are validated in code without a model call.
