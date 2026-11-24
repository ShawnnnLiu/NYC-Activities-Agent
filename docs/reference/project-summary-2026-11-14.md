# NYC Day Planner: Project Summary

*Status as of Saturday, November 14, 2026*

**Course:** COMS 4995-15, Introduction to Designing LLM Agents (final project)
**Team:** Ann Li, Elad Tisch, Kanykei Anarbekova, and me
**Working name:** NYC Day Planner

---

## 1. Deadlines

| What | When | Notes |
|---|---|---|
| Proposal (5 pts) | Mon, Nov 16, 11:59 PM ET | 2-page PDF on Gradescope |
| Demo (40 pts) | Dec 7 or Dec 14, in class | 20 min total, about 10 min live demo; no late days |
| Final agent + design doc (40 pts) | Mon, Dec 14, 11:59 PM ET | Gradescope; late days allowed |
| Participation (15 pts) | End of project | Survey completed by all team members |

---

## 2. Roles

| Area | Owner |
|---|---|
| Agent orchestration framework | Me |
| Everything else | Not yet recorded |

Rubric items the orchestration framework touches:

- Proposal: "Decision logic or system flow"
- Final agent: "Robust system design" (how the agent processes inputs, routes decisions, uses memory, calls tools, and terminates)
- Design doc: the system flow graph diagram

---

## 3. Proposal status

| Section | Status |
|---|---|
| 1. Problem, motivation, and scope | Draft v1 written (Nov 12), team feedback received |
| 2. High-level agent design | Draft v1 written (Nov 14) in `section2-agent-design.md`, with the figure in `orchestration-figure.drawio` and `orchestration-figure.png` |
| 3. Implementation and evaluation plan | No draft yet |

---

## 4. Section 1 draft (v1, as written)

**One-line pitch:** The user says when they are free, where they are, their budget, and which discount cards they have. The agent returns a timed plan of interesting events with the real price of each after discounts.

**Problem**

- NYC has thousands of events a day, scattered across dozens of websites.
- Discounts are harder to find than events. Examples in the draft: IDNYC gives residents free one-year memberships at 35+ cultural institutions, and an NYC library card gives free museum day passes through Culture Pass.
- Residents, students, and tourists qualify for different deals.
- Fitting events into a real day (start times, opening hours, travel between neighborhoods) is another step.
- Result: people overpay, miss events, or make plans that don't work.

**Intended users:** Residents, students, and tourists with any budget, especially people who want to save money.

**What the agent does**

Example request: *"I'm visiting Friday to Sunday, free from 10 am to 9 pm, staying near Times Square, with $150 total and a student ID."*

- Finds events matching the user's dates, hours, location, and interests
- Shows each event's final price after the discounts the user qualifies for
- Builds a timed itinerary for each day that fits the budget
- Updates the plan when the user asks for changes

**Scope**

- New York City only
- One to three days per request
- Recommends and explains only: no ticket buying, reservations, or card applications

---

## 5. Team feedback on the draft

*Recorded from the group chat (Nov 13). Not yet applied to the draft, and not yet decided.*

**Ann**

- Area: focus on Manhattan only, since there is already so much there
- Days: use specific dates ("today," "this Sunday," "Nov 20") instead of a number-of-days range
- Name: "NYC Activities Planner" instead of "NYC Day Planner" for now; pick a catchier name later
- Users: add people who want to save time planning a day out, and residents looking for things beyond the basic tourist spots

**Kanykei**

- Area: cover Manhattan and Brooklyn, since more budget events are in Brooklyn
- Asked whether a plan would cover both boroughs in one day or across multiple days
- Filter spots by the user's status (resident, student, tourist)

**Elad**

- Covering both boroughs is easy: the online search and scraping happen anyway, so the search area can simply be widened
- The planning logic stays the same; a wider area just gives more options
- Adds nightlife (clubs) as an option
- Said the team can get more specific once work starts (rest of the message not captured)

---

## 6. Rubric summary

### Part 1: Proposal (5 pts)

Groups of 3-4. A 2-page PDF with three sections:

1. **Problem, motivation, and scope:** the problem and why it matters, the intended user group, exactly what the agent will do. Must be narrow enough to finish in one month.
2. **High-level agent design:** the major components, including
   - Data collection and parsing
   - A memory store and retrieval mechanism
   - At least 3 tools the agent can call
   - Decision logic or system flow
   - A front end with a chat interface and ways to track the agent's progress
   - Guardrails or safety considerations
3. **Implementation and evaluation plan:** how success is judged, which tasks, examples, and failure cases will be tested, anticipated challenges and how to address them, and weekly milestones.

### Part 2: Final agent (40 pts)

**Deliverables:** a zip of the code with a README.md explaining how to run it, plus a design document PDF.

**Required components**

| Component | What it must do |
|---|---|
| Data incorporation | Collect, parse, clean, and organize external task data into a reliable form |
| Memory and retrieval | Keep a memory store and retrieve relevant information when needed |
| Three tools | At least 3 tools with a real functional role, not there just to meet the count |
| Robust system design | Clear, modular workflow with explicit logic for inputs, routing, memory, tool calls, and termination |
| Front end | Polished chat interface plus ways to track progress and state (plan so far, action log); usable by a new user with no instructions |
| Guardrails and exception handling | Check user inputs, constrain or verify tool calls, validate outputs; handle failure at every stage |
| Evaluation framework | Test intended tasks plus edge cases, failures, and adversarial inputs |

**Design document must include**

- Problem, intended user, motivation, and scope up front
- End-to-end description from user input to final output
- For each component: what was built, why, and the alternatives, tradeoffs, or limitations
- **System flow graph:** user inputs, decision points, memory reads and writes, tool calls, guardrail checks, branches, termination conditions
- **Threat model:** risks such as unsafe input, prompt injection, unsafe tool use, privacy leakage, harmful outputs, and where guardrails apply
- Evaluation methodology: tasks, success criteria, failure cases, adversarial cases
- **Three user transcripts** showing different behaviors (for example: a success, a difficult or ambiguous case, a failure-handling or safety case)

### Demo (40 pts)

- 20 minutes total: problem explanation, full design overview, and about 10 minutes of live demo through the front end
- Must show evidence of every required component: how input is processed, data incorporated, memory and retrieval used, tools selected and called, guardrails intervening, progress tracked in the front end, and the final output

### Participation (15 pts)

Based on an end-of-project survey from all team members about how work and responsibilities were shared.

---

## 7. Working decisions

*Recorded Nov 14 from the orchestration design discussion.*

| Topic | Decision |
|---|---|
| Area | Manhattan and Brooklyn, both in v1 |
| Days | One or several specific dates per request |
| Budget | Covers admissions and transport |
| Discounts in the budget | Only discounts usable as-is on that date count toward the budget |
| Other discounts | Shown as a potential (-) amount next to the pre-discount cost, because they are not guaranteed |
| Nightlife | In for now; drop later if not feasible |
| Front end | Chat window plus an itinerary view that shows one day at a time, with day switching, events in chronological order, and a dropdown of alternatives on each event so users pick from options instead of reprompting |

**Nightlife constraints to design for**

- Age: many venues are 21+ (some 18+), so the agent needs an age check before suggesting them.
- Hours: events run past midnight, so the schedule must handle a plan that crosses into the next date.
- Price: cover charges are often unpublished, so an unknown price must stay unknown and never be treated as $0.
- Transport: late-night service is slower, so travel times based on daytime data will be too optimistic.
- Safety: the plan should account for the trip home at the end of the night.
