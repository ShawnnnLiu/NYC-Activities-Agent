"""Public event facts from the DUMBO Improvement District calendar."""

import datetime
from urllib.parse import urlsplit

from planner.ingest.normalize import clean_text
from planner.ingest.records import StagedRecord

SOURCE = "dumbo_events"
FEED_URL = "https://dumbo.nyc/wp-json/tribe/events/v1/events"
PAGE_SIZE = 50
CATEGORIES = {"markets": "market_food", "music": "music", "art": "art", "holidays": "festival",
              "family": "family", "sports": "sports"}


def parameters(day):
    text = day.isoformat()
    return {"start_date": text + " 00:00:00", "end_date": text + " 23:59:59", "per_page": PAGE_SIZE}


def category(event):
    title = clean_text(event.get("title")).lower()
    if "market" in title or "flea" in title:
        return "market_food"
    return next((CATEGORIES[item["slug"]] for item in event.get("categories", [])
                 if isinstance(item, dict) and item.get("slug") in CATEGORIES), "other")


def extract(payload, fetched_at, day):
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        raise ValueError("DUMBO calendar did not return an event list")
    if payload.get("total_pages", 1) > 1:
        raise ValueError("DUMBO calendar exceeded the per-date page limit")
    records = []
    for event in payload["events"]:
        if not isinstance(event, dict):
            continue
        title = clean_text(event.get("title"))
        venue = event.get("venue")
        source_url = event.get("url", "")
        cost = clean_text(event.get("cost"))
        if not title or not isinstance(venue, dict) or event.get("status") != "publish":
            continue
        if not (isinstance(source_url, str) and urlsplit(source_url).scheme == "https"
                and urlsplit(source_url).hostname in {"dumbo.nyc", "www.dumbo.nyc"}):
            continue
        venue_name = clean_text(venue.get("venue"))
        city = clean_text(venue.get("city")).casefold()
        postal_code = clean_text(venue.get("zip"))
        if not venue_name or city not in {"brooklyn", "brooklyn, ny"} or postal_code != "11201":
            continue
        street = clean_text(venue.get("address"))
        venue_location = ", ".join(dict.fromkeys(part for part in (venue_name, street, "Brooklyn, NY 11201") if part))
        try:
            start = datetime.datetime.fromisoformat(event["start_date"])
            end = datetime.datetime.fromisoformat(event["end_date"])
            identity = str(int(event["id"]))
        except (KeyError, TypeError, ValueError):
            continue
        if start.tzinfo is not None or end.tzinfo is not None or start.date() != day:
            continue
        if not datetime.timedelta() < end - start <= datetime.timedelta(hours=18):
            continue
        source_id = identity + ":" + start.isoformat(timespec="minutes")
        details = {"community_board": "2", "free": cost.casefold() == "free"}
        if cost and not details["free"]:
            details["price_note"] = "Calendar lists " + cost[:70] + ". Confirm the all-in amount with the organizer."
        records.append(StagedRecord(
            record_id=SOURCE + ":" + source_id, source=SOURCE, source_id=source_id, kind="event",
            title=title, description="", category_hint=category(event), tags=[],
            location_text=venue_location,
            lat=None, lon=None, borough="brooklyn", area_hint="DUMBO",
            start=start.isoformat(timespec="minutes"), end=end.isoformat(timespec="minutes"),
            url=source_url, source_url=source_url, fetched_at=fetched_at, details=details,
        ))
    return records
