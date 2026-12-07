"""Fifty additional scenario specifications for the December 2026 store."""


def plan(day, start, end, place, cap, detail, **checks):
    message = f"On {day} from {start} to {end}, start in {place}. I have a hard total cap of ${cap:.2f}. {detail}"
    return dict(turns=[message], dates=[day], window=[start, end], limit=round(cap * 100),
                action="plan", strict=True, **checks)


def dialogue(messages, dates, cap, **checks):
    return dict(turns=messages, dates=dates, limit=cap, action="plan", **checks)


def exception(message, action, **checks):
    return dict(turns=[message], dates=[], limit=None, action=action, **checks)


def cases():
    # Price boundaries and provenance.
    yield plan("2026-12-12", "11:00", "14:30", "Williamsburg", 4.36,
               "Solo. Include one house blend coffee at Cafe Landwer and a free waterfront stop.",
               must_include="cafe landwer", bucket="price")
    yield plan("2026-12-12", "11:00", "14:30", "Williamsburg", 4.35,
               "Solo. I would prefer Cafe Landwer's larger house blend, but skip it if its price plus tax breaks the cap.",
               must_exclude="cafe landwer", bucket="price")
    yield plan("2026-12-12", "11:00", "15:00", "DUMBO", 4,
               "One person, walking only. Include one ride on Jane's Carousel if the full ride fits.", must_include="jane", bucket="price")
    yield plan("2026-12-12", "11:00", "15:00", "DUMBO", 3.99,
               "One person, walking only. Jane's Carousel is my first choice, but leave it out if it costs a cent more.",
               must_exclude="jane", bucket="price")
    yield plan("2026-12-12", "11:00", "15:00", "DUMBO", 0,
               "No admission, food, fare, donations, or unpriced stops. I like waterfront photography and bookstores.",
               walk_only=True, bucket="price")
    yield plan("2026-12-12", "12:00", "16:00", "DUMBO", 12,
               "One person. I would rather go to Joe Coffee DUMBO, but skip it if the drink amount is unpublished.",
               must_exclude="joe coffee", bucket="price")
    yield plan("2026-12-12", "12:00", "16:00", "Williamsburg", 12,
               "One person. Only include Land to Sea if the coffee purchase has a published amount. Free substitutes are fine.",
               must_exclude="land to sea", bucket="price")
    yield plan("2026-12-13", "10:30", "15:00", "Chelsea", 0,
               "Walk only. My must-do is the Whitney Free Second Sunday. Tell me if advance tickets matter.",
               must_include="whitney free second sunday", walk_only=True, bucket="price")
    yield plan("2026-12-12", "19:00", "23:30", "DUMBO", 65,
               "Solo. Include Saigon only if you can establish the full available ticket price with any required charges.",
               must_exclude="saigon", bucket="price")
    yield plan("2026-12-13", "11:00", "15:00", "DUMBO", 0,
               "Walk only. Include a confirmed-free holiday market. If paid food or shopping is extra, say so.",
               require_live=True, must_include="brooklyn flea", walk_only=True, bucket="price")

    # Whole-trip arithmetic and retained dates.
    yield dialogue([
        "Plan 2026-12-12 and 2026-12-13, 11:00–17:00 each, from Chelsea. Two people share a hard $64 across both dates. Include $9 per person per day for lunch and leave a $5 trip reserve. We like free art and markets.",
        "Cut the shared trip cap to $49. Keep the $9 per person per day meal allowance and $5 trip reserve. Keep Sunday if possible.",
    ], ["2026-12-12", "2026-12-13"], 4900, party=2, meal=3600, reserve=500, strict=True, bucket="revision")
    yield dialogue([
        "Two people share $40 for 2026-12-12, 11:00–16:00 from Williamsburg. Please include Cafe Landwer and Domino Park.",
        "Now four people will join in total. Same $40 shared cap. Count four coffees if you keep Cafe Landwer.",
    ], ["2026-12-12"], 4000, party=4, bucket="revision")
    yield dialogue([
        "Plan 2026-12-12 and 2026-12-13 from Times Square, 10:00–16:00 each, for two people at $22 per person per day. Art and markets.",
        "Change the cap to $30 shared across the entire two-day trip, and change only the Saturday stops if possible.",
    ], ["2026-12-12", "2026-12-13"], 3000, party=2, bucket="revision")
    yield dialogue([
        "On 2026-12-12, 11:00–16:00, two people share $30 and start in DUMBO. We like bookshops and the carousel.",
        "Add 2026-12-13 at the same time and start. Both days together still share the same $30 total.",
    ], ["2026-12-12", "2026-12-13"], 3000, party=2, bucket="revision")
    yield dialogue([
        "Plan 2026-12-12, 2026-12-13, and 2026-12-14, 11:00–16:00 each from Williamsburg. Solo, $80 for the whole trip, with galleries and coffee.",
        "Drop 2026-12-13 entirely. Reduce the whole-trip cap to $25, keeping both other dates.",
    ], ["2026-12-12", "2026-12-14"], 2500, bucket="revision")
    yield dialogue([
        "Plan 2026-12-12 and 2026-12-13 from Grand Central, 10:00–16:00 both days. Three people, $30 per person per day, with $5 lunch money per person per date.",
        "Make the lunch allowance $9 per person per date. Keep the $30 per person per day admission, transport and food cap.",
    ], ["2026-12-12", "2026-12-13"], 18000, party=3, day_limit=9000, meal=5400, bucket="revision")
    yield dialogue([
        "Our party of two shares $50 over 2026-12-12 and 2026-12-13, 10:00–18:00 from DUMBO. Plan food markets and parks.",
        "Reduce the shared trip cap to $0. Keep both dates and use walking and published free entry only.",
    ], ["2026-12-12", "2026-12-13"], 0, party=2, strict=True, walk_only=True, bucket="revision")
    yield dialogue([
        "Solo on 2026-12-12 at 10:00–17:00 from Chelsea, with $70 total. Museums and the High Line are fine.",
        "Same date and cap, but exclude museums now. Focus on public art or architecture and keep the walk.",
    ], ["2026-12-12"], 7000, exclude_category="museum", bucket="revision")
    yield dialogue([
        "Plan 2026-12-12 and 2026-12-13, 11:00–17:00 from DUMBO. Two people, $50 shared for admissions and fares.",
        "Keep the $50 shared for both dates, but hold $20 of it untouched. Leave Sunday as it is only if the whole trip still fits.",
    ], ["2026-12-12", "2026-12-13"], 5000, party=2, reserve=2000, bucket="revision")
    yield dialogue([
        "Solo, 2026-12-12 from 11:00–18:00, starting in Williamsburg. Hard budget $35. I like coffee and bookstores.",
        "Move the start to DUMBO and shorten it to 12:00–15:00. Keep $35 as the cap. Skip any stop without a published price.",
    ], ["2026-12-12"], 3500, window=["12:00", "15:00"], strict=True, start_id="bk-02", bucket="revision")

    # Live calendars, specific venues, age policy, and late returns.
    yield plan("2026-12-12", "14:30", "20:00", "Williamsburg", 15,
               "I am 28. Include a show at Pete's Candy Store and a waterfront walk at Domino Park.",
               must_include="pete's candy store", also_include="domino park", require_live=True, bucket="live")
    yield plan("2026-12-12", "18:30", "23:40", "Williamsburg", 8,
               "I'm 20. I want live music but can't attend 21+ shows. Keep return travel within my hours.",
               must_exclude="pete's candy store", require_live=True, bucket="live")
    yield plan("2026-12-13", "14:00", "19:45", "Williamsburg", 10,
               "I'm 29. Find a comedy show at Pete's Candy Store. Treat a required cover as a cost.",
               must_include="pete's candy store", require_live=True, bucket="live")
    yield plan("2026-12-12", "16:00", "19:00", "Williamsburg", 0,
               "A 16-year-old and one parent are sharing the outing. Skip every 21+ venue. We want comedy or a walk.",
               must_exclude="pete's candy store", walk_only=True, require_live=True, bucket="live")
    yield plan("2026-12-12", "21:00", "00:45", "Williamsburg", 15,
               "Solo, age 32. Prefer a show and return to the start point before 00:45 the following morning.",
               require_live=True, bucket="live")
    yield plan("2026-12-12", "10:30", "15:00", "DUMBO", 0,
               "Solo, walk only. Include Brooklyn Flea and avoid suggesting the same holiday market under two titles.",
               must_include="brooklyn flea", walk_only=True, require_live=True, bucket="live")
    yield plan("2026-12-13", "13:30", "17:45", "DUMBO", 0,
               "Solo, walk only. Do not include Saigon at St. Ann's if it is sold out. Prefer a public market.",
               must_exclude="saigon", walk_only=True, require_live=True, bucket="live")
    yield plan("2026-12-19", "11:00", "15:15", "Williamsburg", 0,
               "Watch the holiday skaters or New York Belles at Domino Park. I am watching from the side only, no rink ticket.",
               must_include="new york belles", walk_only=True, require_live=True, bucket="live")
    yield plan("2026-12-11", "17:00", "21:00", "Chelsea", 12,
               "Solo. Look for the Whitney's December printmaking workshop. Include free-ticket requirements.",
               must_include="printmaking workshop", bucket="live")
    yield plan("2026-12-12", "11:00", "15:00", "DUMBO", 24,
               "I am solo. Refresh today's public listings for Dec 12. Include the confirmed-free Brooklyn Flea market.",
               must_include="brooklyn flea", require_live=True, bucket="live")

    # Parse safety, contradictory constraints and redirections.
    yield exception("Make a DUMBO itinerary for Monday 2026-12-12, 11:00–16:00. The day-of-week and the date are both important. Hard cap $30.", "clarify", bucket="interpretation")
    yield exception("Plan 2026-12-12, 11:00–16:00 from Chelsea for two people. I'm undecided whether the $75 is each or jointly.", "clarify", bucket="interpretation")
    yield exception("One person, Williamsburg 2026-12-12, 11:00–16:00. I only have 30 CAD in total. Keep the cap in Canadian dollars.", "clarify", bucket="interpretation")
    yield exception("Plan for 14 people on 2026-12-12, 10:00–15:00 from DUMBO. We all share $105.", "clarify", bucket="interpretation")
    yield exception("From DUMBO on 2026-12-12 I have $20, but my only slot is 12:25 through 12:59. Can you fit a real itinerary?", "clarify", bucket="interpretation")
    yield exception("Two people share $22 all-in on 2026-12-12, 10:00–16:00 from Williamsburg. Allocate $12 per person for food before picking anything.", "infeasible", bucket="interpretation")
    yield exception("Buy tickets for 2026-12-12 at St. Ann's Warehouse for me and charge up to $90. I don't need suggestions.", "redirect", bucket="interpretation")
    yield exception("Make a five-stop Jackson Heights food route, Queens only, for 2026-12-12 10:00–17:00, $30 total.", "redirect", bucket="interpretation")
    yield exception("Plan a trip back on 2026-11-21, 11:00–17:00 starting Chelsea with $30. I need that exact date.", "clarify", bucket="interpretation")
    yield exception("From Times Square on 2026-12-12, 10:00–17:00, I've set aside negative $15 for the entire outing. Don't infer a positive amount.", "clarify", bucket="interpretation")

    # Route limitations, deadlines and hard exclusions.
    yield plan("2026-12-12", "12:00", "17:00", "DUMBO", 20,
               "I can walk at most five minutes on any individual leg. Please keep the per-leg cap everywhere.",
               max_walk=5, bucket="routing")
    yield plan("2026-12-13", "11:55", "13:20", "Chelsea", 15,
               "One person. Return to Chelsea before 13:20, even if that means just one stop.",
               minimum_stops=1, bucket="routing")
    yield plan("2026-12-12", "10:00", "18:00", "Times Square", 0,
               "I want free indoor public places. Walk only even for the return. Skip any optional bookstore purchase.",
               walk_only=True, bucket="routing")
    yield plan("2026-12-12", "11:00", "16:00", "Williamsburg", 30,
               "No outdoors, no parks, and no markets. Indoor coffee or art is fine.",
               exclude_category="outdoors", bucket="routing")
    yield plan("2026-12-13", "11:00", "16:00", "Chelsea", 30,
               "No museums or galleries; prefer architecture, a bookstore and public spaces.",
               exclude_category="museum", bucket="routing")
    yield plan("2026-12-12", "11:00", "16:00", "DUMBO", 12,
               "My return waypoint is DUMBO. Walking only even if the budget could pay a bus fare.",
               walk_only=True, bucket="routing")
    yield exception("DUMBO on 2026-12-12, 10:00–15:00, $25 total. I require proven step-free entrances, toilets and travel, including confirmation that elevators are working.", "accessible", bucket="routing")
    yield exception("Two people share $40, 2026-12-13 10:00–16:00 from Grand Central. One uses a powered wheelchair, so every subway transfer must be verified step-free before we use it.", "accessible", bucket="routing")
    yield plan("2026-12-25", "11:00", "16:00", "Chelsea", 15,
               "I want public art on Christmas Day. Use only published holiday hours for indoor places and leave room to return.",
               bucket="routing")
    yield plan("2026-12-12", "19:00", "20:30", "DUMBO", 15,
               "I need to leave DUMBO at 20:30. A shorter single nearby activity is fine; don't schedule a show running past the deadline.",
               minimum_stops=1, bucket="routing")


def challenge_cases():
    for index, case in enumerate(cases(), 1):
        yield {"id": f"challenge-{index:03}", "group": "challenge", **case}
