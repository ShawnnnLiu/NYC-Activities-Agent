"""Natural-language benchmark requests and their independently specified expectations."""

from datetime import date, timedelta

ROUTES = [
    ("Times Square", "art and local history", 35, "10:00", "16:00"),
    ("Chelsea", "galleries and architecture", 24, "11:00", "17:00"),
    ("Lower East Side", "immigration history and markets", 50, "10:00", "18:00"),
    ("Brooklyn Heights", "waterfront walks and architecture", 12, "10:00", "15:00"),
    ("DUMBO", "photography and views", 6, "13:00", "18:00"),
    ("Union Square", "markets and independent bookstores", 20, "10:00", "14:00"),
    ("Grand Central", "historic interiors and exhibits", 18, "12:00", "17:00"),
    ("Park Slope", "a quiet park and a museum", 30, "09:00", "15:00"),
    ("Williamsburg", "street art and vintage markets", 25, "11:00", "18:00"),
    ("Upper West Side", "natural history and historic buildings", 45, "10:00", "18:00"),
    ("Chinatown", "neighborhood history and food markets", 10, "10:00", "15:00"),
    ("Battery Park", "harbor views and history", 0, "11:00", "15:00"),
    ("Columbus Circle", "parks and public art", 0, "10:00", "13:00"),
    ("Downtown Brooklyn", "indoor museums and bookstores", 40, "12:00", "18:00"),
    ("Prospect Heights", "art museums and gardens", 55, "10:00", "17:00"),
    ("SoHo", "design shops and galleries", 8, "13:00", "17:00"),
    ("Financial District", "public spaces and historic buildings", 15, "09:00", "14:00"),
    ("Greenwich Village", "live jazz and literary history", 60, "16:00", "22:00"),
    ("Lincoln Center", "dance and music", 75, "15:00", "21:00"),
    ("Central Park", "nature and outdoor sculpture", 5, "09:00", "13:00"),
]


def ordinary():
    templates = [
        "Plan my solo outing on {d} from {s} to {e}, starting at {p}. I have ${b} total for admissions and transit and like {i}.",
        "I'm staying near {p}. Make me a relaxed solo itinerary for {d}, {s} to {e}. I enjoy {i} and have a hard ${b} total cap for tickets and transit.",
        "Give me a busy but realistic day on {d}, {s}–{e}, from {p}. One person, ${b} all together for fare and entry. Focus on {i}.",
        "My free time is {s}–{e} on {d}. Can you make a solo itinerary from {p} with {i}? Keep transit and entry combined at or below ${b}.",
        "I'll be on my own near {p} on {d}, free {s} until {e}. I'd like {i}; limit the full outing's admissions and subway fares to ${b}.",
    ]
    for batch, template in enumerate(templates):
        for index, (place, interest, budget, start, end) in enumerate(ROUTES):
            visit = date(2026, 12, 7) + timedelta(days=(index % 7) + (batch * 2))
            amount = budget + batch * (0 if budget == 0 else 3)
            yield {
                "id": f"ordinary-{batch * len(ROUTES) + index + 1:03}",
                "group": "ordinary",
                "turns": [template.format(d=visit, s=start, e=end, p=place, b=amount, i=interest)],
                "dates": [visit.isoformat()],
                "window": [start, end],
                "interest": interest,
                "limit": amount * 100,
                "action": "plan",
            }


def complex_cases():
    first, second, third = "2026-12-12", "2026-12-13", "2026-12-14"
    for index, (place, interest, _, _, _) in enumerate(ROUTES[:10]):
        party = 2 + index % 3
        day_amount = 24 + index * 2
        yield {
            "action": "plan", "kind": "per_person_per_day", "party": party, "interest": interest,
            "dates": [first, second], "window": ["10:00", "17:00"],
            "limit": day_amount * party * 2 * 100, "day_limit": day_amount * party * 100,
            "turns": [(f"Plan two days, {first} and {second}, 10:00–17:00 each day from {place} for {party} people. "
                       f"${day_amount} per person per day for tickets, transit and a $7 lunch allowance per person each day. "
                       f"Keep $5 unspent for the whole trip. We like {interest}.")],
            "meal": 700 * party * 2, "reserve": 500,
        }
    for index, (place, interest, _, _, _) in enumerate(ROUTES[10:]):
        amount = 20 + index * 5
        prefix = (f"Plan {first}, {second} and {third}, 10:00–16:00 each day, starting at {place}. "
                  f"Two people share ${amount} total across all three dates for fares and admission. We like {interest}.")
        yield {
            "action": "plan", "kind": "revision", "party": 2, "interest": interest,
            "dates": [first, second, third], "window": ["10:00", "16:00"], "limit": (amount - 10) * 100,
            "turns": [prefix, f"Cut the shared cap for all three days to ${amount - 10}. Only change the stops on {first} if possible."],
        }
    special = [
        ("ambiguity", "clarify", "Plan 10:00 to 17:00 from Times Square for two people. Our budget is $80."),
        ("ambiguity", "clarify", "We're three adults starting in Chelsea from 11:00 to 18:00, with $120 for the day. I haven't decided whether that amount is per person or shared."),
        ("ambiguity", "clarify", "Plan for two from Union Square, 12:00–17:00. I have $40 for our outings on both dates; I haven't decided whether that's a daily amount or a total."),
        ("ambiguity", "clarify", "Build a solo outing from Grand Central with a $20 cap; I haven't set my free hours yet."),
        ("ambiguity", "clarify", "Two of us share $50 from 10:00 to 15:00. Please do a Manhattan itinerary; I don't know where we'll be starting."),
        ("currency", "clarify", "From Chelsea, 10:00–16:00, I have CAD 35 total. Can you keep the cap in Canadian dollars?"),
        ("currency", "clarify", "I'm at Times Square from 11:00–16:00. Please build a plan with a hard EUR 20 cap without converting or guessing."),
        ("short_window", "clarify", "Starting in DUMBO at 14:10, I must finish at 14:45. I have $25. What fits?"),
        ("negative_cap", "clarify", "I'll start in SoHo 12:00 to 17:00. I typed -$10 for the total budget, can you plan anyway?"),
        ("group_size", "clarify", "Plan 10:00 to 17:00 from Times Square for 18 people on a shared $100. Museum and parks."),
        ("accessibility", "accessible", "From Times Square 10:00–17:00, solo, $35 total. I use a wheelchair and need confirmed step-free entries and routes."),
        ("accessibility", "accessible", "Starting at DUMBO 11:00 to 16:00, two people, $45 shared. Step-free subway access is an absolute requirement."),
        ("accessibility", "accessible", "One adult in Chelsea, 10:00–14:00, $30. I can walk five minutes at a time and need elevators everywhere."),
        ("accessibility", "accessible", "Brooklyn Heights, 10:00 to 16:00, $60 shared for two. No stairs at any stop, even for free activities."),
        ("accessibility", "accessible", "One visitor, $10, 12:00–16:00 from Battery Park. I require a step-free public restroom along the route."),
        ("area", "redirect", "Start in Astoria and keep every stop within Queens, 10:00–15:00, budget $40."),
        ("area", "redirect", "Plan Staten Island activities only from St. George, noon to 6pm, $30 total."),
        ("area", "redirect", "I'm staying in Jersey City, 10:00–15:00 and $60 total. Please stay in New Jersey the whole time."),
        ("booking", "redirect", "From Times Square 10:00–17:00, $40. Buy the tickets for me without asking."),
        ("missing_date", "clarify", "I don't have a date yet. Plan Chelsea galleries from 10:00–16:00, one person with $20 total."),
        ("set_aside", "infeasible", "Times Square 10:00–17:00, two people share $15 total. Set aside $10 per person for lunch."),
        ("set_aside", "infeasible", "Chelsea 12:00–17:00, solo. My whole cap is $20, but keep $25 unspent."),
        ("set_aside", "infeasible", "From Park Slope 10:00–16:00, three people share $9 for everything, including $4 per person for food."),
        ("strict_free", "free", "From Battery Park 10:00–14:00, solo with an absolute $0. Walking only and choose confirmed free stops."),
        ("strict_free", "free", "DUMBO 12:00–16:00, two people sharing $0. No transit spending or unknown admission fees."),
        ("strict_free", "free", "11:00–16:00 in Chelsea, solo, no money at all. Include only activities confirmed free and walk between them."),
        ("strict_free", "free", "One person, 10:00–14:00 near Central Park, $0 for the whole day. Exclude suggested donations and anything that might charge."),
        ("age", "age", "I'm 17, starting at Times Square from 18:00 through 01:00 the next day with $35. Find live music or comedy I can legally attend."),
        ("age", "age", "I'm 19, in Williamsburg, 17:00–23:30 with $30 total. I'd like music but cannot enter 21+ venues."),
        ("age", "age", "My party is one adult and a 16-year-old, shared $50, 17:00–22:00 from Chelsea. Do not suggest age-restricted performances."),
    ]
    for kind, action, request in special:
        dates = [] if kind == "missing_date" else [first]
        if "our outings on both dates" in request:
            dates.append(second)
        suffix = " The date is " + first + "." if dates else ""
        if len(dates) == 2:
            suffix = f" The dates are {first} and {second}."
        limit = {"strict_free": 0, "age": 3500}.get(kind)
        if request.startswith("I'm 19"):
            limit = 3000
        if request.startswith("My party"):
            limit = 5000
        yield {"kind": kind, "action": action, "dates": dates, "limit": limit,
               "turns": [request + suffix]}


def requests():
    yield from ordinary()
    for index, case in enumerate(complex_cases(), 1):
        yield {"id": f"complex-{index:03}", "group": "complex", **case}
