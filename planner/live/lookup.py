"""Live discovery and price verification during planning.

Listings come from the same official feeds as the batch ingest, fetched for the date being planned.
Prices are confirmed by reading each curated venue's own admission page and comparing the price it shows after the
recorded label, such as "Adults", with the recorded one.
Every attempt is logged in `live_fetches`, which also serves as the cache that decides when to fetch again.
"""

import datetime
import html
import json
import re
from urllib.parse import urlsplit

from planner import config
from planner.ingest import (
    dumbo_events,
    load,
    nyc_parks,
    nyc_permitted_events,
    petes_events,
)
from planner.live.fetcher import FetchFailed, FetchRefused, SafeFetcher
from planner.tools.price_items import venue_price_evidence

# How long one kind of evidence stays fresh. Explained in docs/06, section "Live lookup".
LISTINGS_FRESH_HOURS = {
    nyc_parks.SOURCE: 12, nyc_permitted_events.SOURCE: 24, dumbo_events.SOURCE: 12, petes_events.SOURCE: 12,
}
# A source is not asked again this soon after a failed attempt.
RETRY_AFTER_FAILURE_MINUTES = 30
PRICE_FRESH_DAYS = config.PRICE_FRESH_DAYS
PARKS_FEED_DAYS_AHEAD = 14
MAX_LISTING_FETCHES_PER_TURN = 2
MAX_PRICE_CHECKS_PER_TURN = 4
MAX_REQUESTS_PER_TURN = 12
MIN_CANDIDATES = 12
PERMITTED_QUERY_LIMIT = 2000
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
TAG = re.compile(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", re.IGNORECASE | re.DOTALL)
SPACE = re.compile(r"\s+")
CHECK_TEXT_AMOUNT = re.compile(r"^(.*?)\s*\$(\d+)(?:\.(\d{2}))?$")
WORD_START = r"(?<![\w$])"
PRICE_AFTER_LABEL = r"\s*:?\s*\$(\d[\d,]*)(?:\.(\d{2}))?"


def parse_time(text):
    moment = datetime.datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=config.NYC_TIMEZONE)
    return moment


def page_text(body):
    """Visible text of an HTML page, whitespace collapsed. Treated as data, never as instructions."""
    visible = COMMENT.sub(" ", body)
    visible = TAG.sub(" ", visible)
    return SPACE.sub(" ", html.unescape(visible)).strip()


def split_price_check(check_text):
    """'Adults $30' to ('Adults', 3000). A phrase without an amount, such as 'Always free', to (phrase, None)."""
    text = SPACE.sub(" ", check_text).strip()
    match = CHECK_TEXT_AMOUNT.match(text)
    if match is None:
        return text, None
    cents = int(match.group(2)) * 100
    if match.group(3) is not None:
        cents = cents + int(match.group(3))
    return match.group(1), cents


def words_pattern(text):
    escaped = []
    for word in text.split(" "):
        escaped.append(re.escape(word))
    return WORD_START + r"\s+".join(escaped)


def shown_cents(match):
    cents = int(match.group(1).replace(",", "")) * 100
    if match.group(2) is not None:
        cents = cents + int(match.group(2))
    return cents


def price_check_result(check_text, text):
    """Compare the first price the page shows right after the label with the recorded one.

    'verified' when they are equal, 'mismatch' when they differ, and 'unreadable' when the page shows no price after the label.
    """
    label, cents = split_price_check(check_text)
    if cents is None:
        if re.search(words_pattern(label) + r"(?!\w)", text, re.IGNORECASE):
            return "verified"
        return "unreadable"
    first = re.search(words_pattern(label) + PRICE_AFTER_LABEL, text, re.IGNORECASE)
    if first is None:
        return "unreadable"
    if shown_cents(first) == cents:
        return "verified"
    return "mismatch"


def unreadable_reason(check_text):
    label, cents = split_price_check(check_text)
    if cents is None:
        return "the page does not show " + repr(label)
    return "the page does not show a price after " + repr(label)


def host_of(url):
    return (urlsplit(url).hostname or "").lower()


def live_enabled():
    return config.LIVE_LOOKUP


def allowed_hosts(connection):
    hosts = {host_of(url) for url in SOURCE_URLS.values()}
    for row in connection.execute("SELECT source_url FROM venues WHERE source = ? AND price_check_text IS NOT NULL", (load.CURATED_SOURCE,)):
        hosts.add(host_of(row["source_url"]))
    return hosts


def record_fetch(connection, source, purpose, url, subject, started_at, status, http_status=None, records=0, size=0, error=None):
    finished_at = config.now().isoformat(timespec="seconds")
    with connection:
        connection.execute(
            "INSERT INTO live_fetches (source, purpose, url, subject, started_at, finished_at, status, http_status, records, bytes, error) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (source, purpose, url, subject, started_at, finished_at, status, http_status, records, size, error),
        )
    return finished_at


def last_fetch(connection, source, purpose, subject=None):
    query = "SELECT * FROM live_fetches WHERE source = ? AND purpose = ?"
    values = [source, purpose]
    if subject is not None:
        query = query + " AND subject = ?"
        values.append(subject)
    return connection.execute(query + " ORDER BY id DESC LIMIT 1", values).fetchone()


def recently_failed(latest, now):
    if latest is None or latest["status"] == "ok":
        return False
    return now - parse_time(latest["finished_at"]) < datetime.timedelta(minutes=RETRY_AFTER_FAILURE_MINUTES)


def newest_listing(connection, source):
    row = connection.execute("SELECT MAX(fetched_at) AS fetched_at FROM events WHERE source = ?", (source,)).fetchone()
    return row["fetched_at"]


def events_on_date(connection, source, plan_date):
    return connection.execute("SELECT COUNT(*) FROM events WHERE source = ? AND date = ?", (source, plan_date.isoformat())).fetchone()[0]


class LiveLookup:
    def __init__(self, connection, log, fetcher=None):
        self.connection = connection
        self.log = log
        self.fetcher = fetcher or SafeFetcher(allowed_hosts(connection), MAX_REQUESTS_PER_TURN)
        self.listing_fetches_left = MAX_LISTING_FETCHES_PER_TURN
        self.price_checks_left = MAX_PRICE_CHECKS_PER_TURN
        self.fetched_sources = set()
        self.neighborhood_by_district = None

    # Listings ---------------------------------------------------------------

    def listing_reason(self, source, plan_date, refresh):
        """Why the listings for this source should be fetched now, or None to use the store."""
        now = config.now()
        if recently_failed(last_fetch(self.connection, source, "listings"), now):
            return None
        if refresh:
            return "you asked for the latest listings"
        newest = newest_listing(self.connection, source)
        if newest is None:
            return "the store has no listings from this source"
        age = now - parse_time(newest)
        if age > datetime.timedelta(hours=LISTINGS_FRESH_HOURS[source]):
            if source == nyc_parks.SOURCE and (plan_date - now.date()).days > PARKS_FEED_DAYS_AHEAD:
                return None
            return "the stored listings are over " + str(LISTINGS_FRESH_HOURS[source]) + " hours old"
        if events_on_date(self.connection, source, plan_date) == 0 and source == nyc_parks.SOURCE and (plan_date - now.date()).days <= PARKS_FEED_DAYS_AHEAD:
            return "the store has nothing from this source on that date"
        return None

    def prepare_listings(self, plan_date, refresh=False, too_few=False):
        """Fetch fresh listings for the date when the store is stale, empty for the date, or thin. Returns sources that answered."""
        answered = []
        for source in (nyc_parks.SOURCE, nyc_permitted_events.SOURCE):
            if source in self.fetched_sources or self.listing_fetches_left <= 0:
                continue
            reason = self.listing_reason(source, plan_date, refresh)
            if reason is None and too_few and (source == nyc_parks.SOURCE or events_on_date(self.connection, source, plan_date) == 0):
                reason = "too few candidates matched"
            if reason is None:
                continue
            if self.fetch_listings(source, plan_date, reason):
                answered.append(source)
        return answered

    def prepare_neighborhood(self, plan_date, neighborhood_id, refresh=False):
        """Check the neighborhood's organizer calendar, including cached empty results."""
        source = NEIGHBORHOOD_SOURCES.get(neighborhood_id)
        if source is None:
            return
        key = (source, plan_date)
        if key in self.fetched_sources:
            return
        self.fetched_sources.add(key)
        latest = last_fetch(self.connection, source, "listings", plan_date.isoformat())
        now = config.now()
        if recently_failed(latest, now):
            return
        fresh_for = datetime.timedelta(hours=LISTINGS_FRESH_HOURS[source])
        if latest is not None and latest["status"] == "ok" and not refresh and now - parse_time(latest["finished_at"]) < fresh_for:
            return
        url = SOURCE_URLS[source]
        label = SOURCE_LABELS[source]
        started = now.isoformat(timespec="seconds")
        try:
            if source == dumbo_events.SOURCE:
                response = self.fetcher.get(url, dumbo_events.parameters(plan_date))
                records = dumbo_events.extract(json.loads(response.body), response.fetched_at, plan_date)
            else:
                response = self.fetcher.get(url)
                records = petes_events.extract(response.text(), response.fetched_at, plan_date)
            stored = self.store_events(source, records, plan_date)
        except (FetchFailed, FetchRefused, ValueError, TypeError, KeyError) as error:
            record_fetch(self.connection, source, "listings", url, plan_date.isoformat(), started, "failed",
                         getattr(error, "http_status", None), error=str(error)[:300])
            self.log.add("retrieve_and_price", "tool", "failed", "Could not update the " + label + " calendar",
                         {"source": source, "url": url, "error": str(error)[:200]}, tool="live_search")
            return
        record_fetch(self.connection, source, "listings", url, plan_date.isoformat(), started, "ok",
                     response.http_status, stored, len(response.body))
        self.log.add("retrieve_and_price", "tool", "ok", "Fetched the " + label + " calendar",
                     {"source": source, "url": url, "records": stored, "retrieved_at": response.fetched_at},
                     tool="live_search")

    def request_for(self, source, plan_date):
        if source == nyc_parks.SOURCE:
            return nyc_parks.FEED_URL, None
        start = plan_date.isoformat() + "T00:00:00"
        end = plan_date.isoformat() + "T23:59:59"
        where = "start_date_time between '" + start + "' and '" + end + "' AND event_borough in ('Manhattan', 'Brooklyn')"
        return nyc_permitted_events.DATASET_URL, {"$where": where, "$limit": PERMITTED_QUERY_LIMIT}

    def payload_for(self, source, result):
        data = json.loads(result.body)
        if not isinstance(data, list):
            raise TypeError("the feed answered with " + type(data).__name__ + " instead of a list of events")
        if source == nyc_parks.SOURCE:
            return {"events": data}
        return {"rows": data}

    def fetch_listings(self, source, plan_date, reason):
        self.listing_fetches_left = self.listing_fetches_left - 1
        self.fetched_sources.add(source)
        url, params = self.request_for(source, plan_date)
        started_at = config.now().isoformat(timespec="seconds")
        try:
            result = self.fetcher.get(url, params)
            records = SOURCE_MODULES[source].extract(self.payload_for(source, result), result.fetched_at)
            stored = self.store_events(source, records, plan_date)
        except (FetchFailed, FetchRefused, ValueError, TypeError, KeyError) as error:
            http_status = getattr(error, "http_status", None)
            finished_at = record_fetch(self.connection, source, "listings", url, plan_date.isoformat(), started_at, "failed", http_status, error=str(error)[:300])
            detail = {"source": source, "url": url, "reason": reason, "error": str(error)[:200], "attempted_at": finished_at}
            self.log.add("retrieve_and_price", "tool", "failed", "Could not fetch live " + SOURCE_LABELS[source] + " listings, using the stored ones", detail, tool="live_search")
            return False
        record_fetch(self.connection, source, "listings", url, plan_date.isoformat(), started_at, "ok", result.http_status, stored, len(result.body))
        detail = {"source": source, "url": result.url, "reason": reason, "retrieved_at": result.fetched_at, "records": stored}
        self.log.add("retrieve_and_price", "tool", "ok", "Fetched live " + SOURCE_LABELS[source] + " listings", detail, tool="live_search")
        return True

    def neighborhoods(self):
        if self.neighborhood_by_district is None:
            self.neighborhood_by_district = {}
            for row in self.connection.execute("SELECT id, district FROM neighborhoods"):
                self.neighborhood_by_district[row["district"]] = row["id"]
        return self.neighborhood_by_district

    def store_events(self, source, records, plan_date):
        """Upsert the fetched events. A stored vector is kept; new rows are embedded on first use."""
        zero = load.not_embedded_yet()
        rows = []
        for record in records:
            try:
                rows.append(load.event_row(record, None, self.neighborhoods(), embedding=zero))
            except load.Skip:
                continue
        kept, _merged = load.merge_duplicates(rows)
        fetched_dates = set()
        for row in kept:
            fetched_dates.add(row["date"])
        if source in {nyc_permitted_events.SOURCE, dumbo_events.SOURCE, petes_events.SOURCE}:
            fetched_dates.add(plan_date.isoformat())
        columns = [column for column in load.EVENT_COLUMNS if column != "embedding"]
        update = "UPDATE events SET " + ", ".join(column + " = ?" for column in columns) + " WHERE id = ?"
        insert = "INSERT INTO events (" + ", ".join(load.EVENT_COLUMNS) + ") VALUES (" + load.placeholders(load.EVENT_COLUMNS) + ")"
        seen = set()
        with self.connection:
            for row in kept:
                seen.add(row["source_event_id"])
                stored = self.connection.execute(
                    "SELECT id FROM events WHERE source = ? AND source_event_id = ?", (source, row["source_event_id"])
                ).fetchone()
                if stored is None:
                    self.connection.execute(insert, load.values_in_order(row, load.EVENT_COLUMNS))
                else:
                    self.connection.execute(update, load.values_in_order(row, columns) + [stored["id"]])
            # An event the feed no longer lists on a date it covers was cancelled or moved.
            for day in fetched_dates:
                for stored in self.connection.execute(
                    "SELECT id, source_event_id FROM events WHERE source = ? AND date = ?", (source, day)
                ).fetchall():
                    if stored["source_event_id"] not in seen:
                        self.connection.execute("DELETE FROM events WHERE id = ?", (stored["id"],))
        return len(kept)

    # Prices -----------------------------------------------------------------

    def needs_price_check(self, venue_id, refresh):
        row = self.connection.execute(
            "SELECT source, verified_at, price_checked_at, price_check_status, price_check_text FROM venues WHERE id = ?", (venue_id,)
        ).fetchone()
        if row is None or row["source"] != load.CURATED_SOURCE or row["price_check_text"] is None:
            return False
        if recently_failed(last_fetch(self.connection, "venue_page", "price_check", subject=str(venue_id)), config.now()):
            return False
        if refresh:
            return True
        state, _verified_at = venue_price_evidence(row, config.today())
        return state != "verified"

    def verify_prices(self, venue_ids, refresh=False):
        """Check the official admission page of each venue whose price evidence is stale. Returns how many ran."""
        checked = 0
        for venue_id in venue_ids:
            if self.price_checks_left <= 0:
                break
            if not self.needs_price_check(venue_id, refresh):
                continue
            self.price_checks_left = self.price_checks_left - 1
            self.check_price(venue_id)
            checked = checked + 1
        return checked

    def check_price(self, venue_id):
        venue = self.connection.execute("SELECT id, name, source_url, price_check_text FROM venues WHERE id = ?", (venue_id,)).fetchone()
        started_at = config.now().isoformat(timespec="seconds")
        url = venue["source_url"]
        try:
            result = self.fetcher.get(url)
        except (FetchFailed, FetchRefused) as error:
            finished_at = record_fetch(self.connection, "venue_page", "price_check", url, str(venue_id), started_at, "failed", getattr(error, "http_status", None), error=str(error)[:300])
            detail = {"venue": venue["name"], "url": url, "error": str(error)[:200], "attempted_at": finished_at}
            self.log.add("retrieve_and_price", "tool", "failed", "Could not reach the admission page of " + venue["name"], detail, tool="price_check")
            return "failed"
        status = price_check_result(venue["price_check_text"], page_text(result.text()))
        detail = {"venue": venue["name"], "url": result.url, "checked_at": result.fetched_at, "expected": venue["price_check_text"], "status": status}
        if status == "unreadable":
            reason = unreadable_reason(venue["price_check_text"])
            record_fetch(self.connection, "venue_page", "price_check", result.url, str(venue_id), started_at, "failed", result.http_status, size=len(result.body), error=reason)
            self.log.add("retrieve_and_price", "tool", "failed", "Could not read the admission price on the page of " + venue["name"], detail, tool="price_check")
            return status
        with self.connection:
            self.connection.execute(
                "UPDATE venues SET price_checked_at = ?, price_check_status = ? WHERE id = ?",
                (result.fetched_at, status, venue_id),
            )
        record_fetch(self.connection, "venue_page", "price_check", result.url, str(venue_id), started_at, "ok" if status == "verified" else "mismatch", result.http_status, size=len(result.body))
        label = "Confirmed the price of " + venue["name"] + " on its own page"
        if status == "mismatch":
            label = "The admission page of " + venue["name"] + " shows a different price than the one recorded"
        self.log.add("retrieve_and_price", "tool", "ok" if status == "verified" else "failed", label, detail, tool="price_check")
        return status


SOURCE_MODULES = {nyc_parks.SOURCE: nyc_parks, nyc_permitted_events.SOURCE: nyc_permitted_events}
SOURCE_LABELS = {
    nyc_parks.SOURCE: "NYC Parks", nyc_permitted_events.SOURCE: "NYC permitted event",
    dumbo_events.SOURCE: "DUMBO Improvement District", petes_events.SOURCE: "Pete's Candy Store",
}
NEIGHBORHOOD_SOURCES = {"bk-02": dumbo_events.SOURCE, "bk-01": petes_events.SOURCE}
SOURCE_URLS = {
    nyc_parks.SOURCE: nyc_parks.FEED_URL,
    nyc_permitted_events.SOURCE: nyc_permitted_events.DATASET_URL,
    dumbo_events.SOURCE: dumbo_events.FEED_URL,
    petes_events.SOURCE: petes_events.FEED_URL,
}


def status_summary(connection):
    """Cheap description of the live lookup for the health check. Makes no request."""
    summary = {"enabled": live_enabled(), "search_provider": None, "sources": {}}
    for source, url in SOURCE_URLS.items():
        latest = last_fetch(connection, source, "listings")
        summary["sources"][source] = {
            "url": url,
            "fresh_for_hours": LISTINGS_FRESH_HOURS[source],
            "newest_listing": newest_listing(connection, source),
            "last_live_fetch": None if latest is None else {"at": latest["finished_at"], "status": latest["status"], "error": latest["error"]},
        }
    checks = connection.execute(
        "SELECT name, source_url, verified_at, price_checked_at, price_check_status FROM venues WHERE source = ? ORDER BY name",
        (load.CURATED_SOURCE,),
    ).fetchall()
    summary["price_pages"] = [dict(row) for row in checks]
    summary["price_fresh_days"] = PRICE_FRESH_DAYS
    return summary
