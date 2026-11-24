import time
from urllib.parse import quote

import mwparserfromhell
from mwparserfromhell.nodes import Heading, Template

from planner.ingest.http import get_json
from planner.ingest.normalize import clean_text, parse_float, slugify
from planner.ingest.records import StagedRecord, assign_unique_ids

SOURCE = "wikivoyage"
API_URL = "https://en.wikivoyage.org/w/api.php"
PAGE_URL = "https://en.wikivoyage.org/w/index.php"
BOROUGH_PAGES = {"Manhattan": "manhattan", "Brooklyn": "brooklyn"}
PAGES_PER_REQUEST = 5
SECONDS_BETWEEN_REQUESTS = 3

# Listing fields follow the Wikivoyage listing template: https://en.wikivoyage.org/wiki/Template:Listing
LISTING_TYPES = {"see", "do"}


def list_titles_with_prefix(prefix):
    titles = []
    params = {
        "action": "query",
        "list": "allpages",
        "apprefix": prefix,
        "apfilterredir": "nonredirects",
        "aplimit": 500,
        "format": "json",
        "formatversion": 2,
    }
    while True:
        response = get_json(API_URL, params)
        for page in response["query"]["allpages"]:
            titles.append(page["title"])
        if "continue" not in response:
            return titles
        params.update(response["continue"])


def list_page_titles():
    district_titles = []
    for borough_title in BOROUGH_PAGES:
        district_titles.extend(list_titles_with_prefix(borough_title + "/"))
    district_titles.sort()
    borough_titles = sorted(BOROUGH_PAGES)
    return district_titles + borough_titles


def fetch_page_batch(titles):
    params = {
        "action": "query",
        "titles": "|".join(titles),
        "prop": "revisions",
        "rvprop": "ids|timestamp|content",
        "rvslots": "main",
        "format": "json",
        "formatversion": 2,
    }
    response = get_json(API_URL, params)
    pages_by_title = {}
    for page in response["query"]["pages"]:
        if page.get("missing"):
            continue
        revision = page["revisions"][0]
        pages_by_title[page["title"]] = {
            "pageid": page["pageid"],
            "title": page["title"],
            "revid": revision["revid"],
            "timestamp": revision["timestamp"],
            "wikitext": revision["slots"]["main"]["content"],
        }
    return pages_by_title


def fetch():
    titles = list_page_titles()
    pages = []
    for start in range(0, len(titles), PAGES_PER_REQUEST):
        batch = titles[start:start + PAGES_PER_REQUEST]
        pages_by_title = fetch_page_batch(batch)
        for title in batch:
            if title in pages_by_title:
                pages.append(pages_by_title[title])
        time.sleep(SECONDS_BETWEEN_REQUESTS)
    return {"pages": pages}


def listing_type_of(template):
    name = str(template.name).strip().lower()
    if name in LISTING_TYPES:
        return name
    if name == "listing" and template.has("type"):
        listing_type = template.get("type").value.strip_code().strip().lower()
        if listing_type in LISTING_TYPES:
            return listing_type
    return None


def listing_field(template, name):
    if not template.has(name):
        return ""
    value = template.get(name).value
    return clean_text(value.strip_code())


def raw_listing_field(template, name):
    if not template.has(name):
        return ""
    return str(template.get(name).value).strip()


def borough_and_area(page_title):
    parts = page_title.split("/")
    borough = BOROUGH_PAGES.get(parts[0])
    area = None
    if len(parts) > 1:
        area = parts[-1]
    return borough, area


def permanent_link(page):
    return PAGE_URL + "?title=" + quote(page["title"].replace(" ", "_")) + "&oldid=" + str(page["revid"])


def build_record(template, listing_type, section, subsection, page, fetched_at):
    name = listing_field(template, "name")
    if name == "":
        return None
    wikidata_id = raw_listing_field(template, "wikidata")
    if wikidata_id:
        source_id = wikidata_id
    else:
        source_id = slugify(page["title"]) + ":" + slugify(name)
    borough, area = borough_and_area(page["title"])
    details = {
        "listing_type": listing_type,
        "section": section,
        "subsection": subsection or None,
        "hours_text": listing_field(template, "hours"),
        "price_text": listing_field(template, "price"),
        "wikidata": wikidata_id or None,
        "lastedit": raw_listing_field(template, "lastedit") or None,
        "page_title": page["title"],
        "page_revision": page["revid"],
    }
    website = raw_listing_field(template, "url")
    return StagedRecord(
        record_id=SOURCE + ":" + source_id,
        source=SOURCE,
        source_id=source_id,
        kind="venue",
        title=name,
        description=listing_field(template, "content"),
        category_hint=subsection or section,
        tags=[],
        location_text=listing_field(template, "address"),
        lat=parse_float(raw_listing_field(template, "lat")),
        lon=parse_float(raw_listing_field(template, "long")),
        borough=borough,
        area_hint=area,
        start=None,
        end=None,
        url=website or None,
        source_url=permanent_link(page),
        fetched_at=fetched_at,
        details=details,
    )


def extract_page(page, fetched_at):
    wikicode = mwparserfromhell.parse(page["wikitext"])
    section = ""
    subsection = ""
    records = []
    for node in wikicode.nodes:
        if isinstance(node, Heading):
            heading = clean_text(node.title.strip_code())
            if node.level <= 2:
                section = heading
                subsection = ""
            else:
                subsection = heading
            continue
        if not isinstance(node, Template):
            continue
        listing_type = listing_type_of(node)
        if listing_type is None:
            continue
        record = build_record(node, listing_type, section, subsection, page, fetched_at)
        if record is not None:
            records.append(record)
    return records


def duplicate_key(record):
    wikidata_id = record.details.get("wikidata")
    if wikidata_id:
        return wikidata_id
    return slugify(record.title)


def extract(payload, fetched_at):
    records = []
    seen_keys = set()
    for page in payload["pages"]:
        for record in extract_page(page, fetched_at):
            key = duplicate_key(record)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            records.append(record)
    return assign_unique_ids(records)
