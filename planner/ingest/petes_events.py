"""Read dated show cards from Pete's Candy Store's public calendar."""

import datetime
import re

from planner.ingest.normalize import clean_text, slugify
from planner.ingest.records import StagedRecord

SOURCE = "petes_events"
FEED_URL = "https://www.petescandystore.com/calendar"
ADDRESS = "709 Lorimer Street, Brooklyn, NY 11211"
DATE = re.compile(r'<div class="[^"]*__styledDate">([A-Za-z]+) (\d{1,2})(?:st|nd|rd|th) \(([A-Za-z]+)\)</div>')
CARD = re.compile(r'<div class="[^"]*__event">')
TITLE = re.compile(r'<h3 class="[^"]*__styledTitle">(.*?)</h3>', re.DOTALL)
START = re.compile(r'<p class="[^"]*__styledContent">\s*(\d{1,2}[:.]\d{2}\s*[ap]m)\s*</p>', re.IGNORECASE)
PAID_OR_CONDITIONAL = re.compile(
    r"\$\s*\d|>\s*(?:tickets?|buy)\s*<|\b(?:sold out|ticket required|minimum|required donation|cover charge)\b",
    re.IGNORECASE,
)
DEFAULT_POLICY = re.compile(r"All shows are free and 21\+ to attend", re.IGNORECASE)
UNAVAILABLE = re.compile(r"\b(?:cancelled|canceled|sold out)\b|^closed\b", re.IGNORECASE)
MONTHS = {name: number for number, name in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August", "September",
     "October", "November", "December"), 1)}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def extract(body, fetched_at, day):
    dates = list(DATE.finditer(body))
    if not dates or not DEFAULT_POLICY.search(body):
        raise ValueError("Pete's calendar did not contain its expected dated show cards and admission policy")
    records = []
    for index, date_heading in enumerate(dates):
        month, day_number, weekday = date_heading.groups()
        if (MONTHS.get(month), int(day_number), weekday) != (day.month, day.day, WEEKDAYS[day.weekday()]):
            continue
        end_of_day = dates[index + 1].start() if index + 1 < len(dates) else len(body)
        section = body[date_heading.end():end_of_day].split("</section>", 1)[0]
        timed = []
        for card in CARD.split(section)[1:]:
            title_match, start_match = TITLE.search(card), START.search(card)
            if not title_match or not start_match:
                continue
            title = clean_text(title_match.group(1))
            if not title or UNAVAILABLE.search(title) or re.search(r"\bsold out\b", clean_text(card), re.IGNORECASE):
                continue
            clock = start_match.group(1).replace(".", ":").replace(" ", "")
            start = datetime.datetime.combine(day, datetime.datetime.strptime(clock, "%I:%M%p").time())
            if start.hour < 5:
                start += datetime.timedelta(days=1)
            timed.append((start, title, card))
        for start, title, card in sorted(timed):
            later = [entry[0] for entry in timed if entry[0] > start]
            end = min(start + datetime.timedelta(minutes=45), min(later, default=datetime.datetime.max))
            source_id = f"{day.isoformat()}:{start:%H%M}:{slugify(title)}"
            free = not PAID_OR_CONDITIONAL.search(card)
            note = "Ages 21+. Show duration is an estimate. The venue lists a $10 suggested donation."
            if not free:
                note = "Ages 21+ unless the organizer lists an exception. Show duration is an estimate. Check the ticket price and any minimum with the organizer."
            category = "comedy" if re.search(r"\b(?:comedy|stand.up)\b", card, re.IGNORECASE) else "music"
            if re.search(r"\b(?:reading series|trivia|story collider|workshop|experimental salon)\b",
                         clean_text(card), re.IGNORECASE):
                category = "tour_talk"
            records.append(StagedRecord(
                record_id=SOURCE + ":" + source_id, source=SOURCE, source_id=source_id, kind="event",
                title=title + " at Pete's Candy Store", description="", category_hint=category,
                tags=["Pete's Candy Store show"],
                location_text=ADDRESS, lat=None, lon=None, borough="brooklyn", area_hint="Williamsburg",
                start=start.isoformat(timespec="minutes"), end=end.isoformat(timespec="minutes"),
                url=FEED_URL, source_url=FEED_URL, fetched_at=fetched_at,
                details={"community_board": "1", "min_age": 21, "free": free, "price_note": note},
            ))
    return records
