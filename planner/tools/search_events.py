import json
import re
from dataclasses import dataclass

import httpx
import numpy as np
from google.genai import errors

from planner import embeddings
from planner.embeddings import blob_to_vector
from planner.memory.embedding_cache import document_vectors, query_vectors
from planner.memory.knowledge import (
    events_on,
    load_neighborhoods,
    visitable_venues_open_on,
)
from planner.models import Candidate, SearchEventsResult, TimeWindow
from planner.tools.price_items import lowest_venue_price
from planner.travel import lower_bound_transit_minutes, table_transit_minutes

MAX_TRANSIT_MIN_FROM_START = 60
YOUNGEST_AGE_IN_BAND = {"under_18": 0, "18_to_20": 18, "21_plus": 21}
FILTER_NAMES = ["sold_out", "hours", "area", "price", "age", "nightlife", "category", "excluded"]
WORD = re.compile(r"[a-z0-9]+")
CAFE_INTEREST = re.compile(r"\b(?:coffee|caf[eé]s?|espresso|latte|matcha|pastr(?:y|ies)|brunch)\b", re.IGNORECASE)
STOP_WORDS = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with"}
WHITESPACE = re.compile(r"\s+")
EMBEDDING_ERRORS = (errors.APIError, httpx.HTTPError, RuntimeError, ValueError)


@dataclass
class Item:
    candidate_id: str
    kind: str
    title: str
    category: str
    keywords: str
    neighborhood_id: str
    open_min: int
    close_min: int
    duration_min: int
    list_price_cents: int | None
    min_age: int | None
    image_url: str | None
    source: str
    source_url: str
    as_of: str
    vector: np.ndarray
    summary: str | None = None
    lowest_price_cents: int | None = None
    address: str | None = None
    cafe: bool = False
    sold_out: bool = False


def event_item(row):
    tags = json.loads(row["tags"])
    kind = "fixed"
    duration_min = row["end_min"] - row["start_min"]
    if row["drop_in"]:
        kind = "open"
        duration_min = row["visit_min"]
    return Item(
        candidate_id="evt:" + str(row["id"]),
        kind=kind,
        title=row["title"],
        category=row["category"],
        keywords=" ".join([row["title"], row["category"]] + tags),
        neighborhood_id=row["neighborhood_id"],
        open_min=row["start_min"],
        close_min=row["end_min"],
        duration_min=duration_min,
        list_price_cents=row["list_price_cents"],
        min_age=row["min_age"],
        image_url=row["image_url"],
        source=row["source"],
        source_url=row["source_url"],
        as_of=row["fetched_at"][:10],
        vector=blob_to_vector(row["embedding"]),
        address=row["location_text"],
        sold_out=bool(row["sold_out"]),
    )


def venue_item(row):
    cafe = row["source_id"].startswith("cafe-") and row["source"] == "curated"
    return Item(
        candidate_id="ven:" + str(row["id"]),
        kind="open",
        title=row["name"],
        category=row["category"],
        keywords=row["name"] + (" coffee cafe espresso" if cafe else " " + row["category"]),
        neighborhood_id=row["neighborhood_id"],
        open_min=row["open_min"],
        close_min=row["close_min"],
        duration_min=row["visit_min"],
        list_price_cents=row["admission_cents"],
        min_age=row["min_age"],
        image_url=row["image_url"],
        source=row["source"],
        source_url=(row["url"] if cafe else None) or row["source_url"],
        as_of=row["verified_at"][:10],
        vector=blob_to_vector(row["embedding"]),
        summary=row["summary"],
        address=row["address"],
        cafe=cafe,
    )


def items_on(connection, plan_date):
    items = []
    for row in events_on(connection, plan_date):
        items.append(event_item(row))
    for row in visitable_venues_open_on(connection, plan_date):
        item = venue_item(row)
        item.lowest_price_cents = lowest_venue_price(connection, row["id"], row["admission_cents"], plan_date)
        items.append(item)
    return items


def available_window(item, window):
    if item.kind == "fixed":
        return item.open_min, item.close_min
    return max(item.open_min, window.start_min), min(item.close_min, window.end_min)


def fits_hours(item, request, context):
    window = request.window
    if item.kind == "fixed":
        return window.start_min <= item.open_min and item.close_min <= window.end_min
    start_min, end_min = available_window(item, window)
    return end_min - start_min >= item.duration_min


def within_area(item, request, context):
    return context["transit_min"][item.neighborhood_id] <= MAX_TRANSIT_MIN_FROM_START


def within_price(item, request, context):
    price = item.list_price_cents
    if item.lowest_price_cents is not None:
        price = item.lowest_price_cents
    if price is None or request.max_price_cents is None:
        return True
    return price <= request.max_price_cents


def allowed_by_age(item, request, context):
    if item.min_age is None:
        return True
    if request.age_band == "unknown":
        return False
    return item.min_age <= YOUNGEST_AGE_IN_BAND[request.age_band]


def allowed_nightlife(item, request, context):
    return item.category != "nightlife" or request.include_nightlife


def wanted_category(item, request, context):
    if item.category in request.exclude_categories:
        return False
    return not item.cafe or context["wants_cafe"] or title_key(item.title) in context["named"]


def not_excluded(item, request, context):
    return item.candidate_id not in context["excluded"]


FILTERS = {
    "sold_out": lambda item, _request, _context: not item.sold_out,
    "hours": fits_hours,
    "area": within_area,
    "price": within_price,
    "age": allowed_by_age,
    "nightlife": allowed_nightlife,
    "category": wanted_category,
    "excluded": not_excluded,
}


def transit_minutes_from_start(connection, start_id, neighborhoods):
    from_table = table_transit_minutes(connection, start_id, "day")
    start = neighborhoods[start_id]
    minutes = {}
    for neighborhood_id, neighborhood in neighborhoods.items():
        if neighborhood_id == start_id:
            minutes[neighborhood_id] = 0
        elif neighborhood_id in from_table:
            minutes[neighborhood_id] = from_table[neighborhood_id]
        else:
            minutes[neighborhood_id] = lower_bound_transit_minutes(start, neighborhood)
    return minutes


def apply_filters(items, request, context):
    survivors = []
    filter_counts = {}
    for name in FILTER_NAMES:
        filter_counts[name] = 0
    for item in items:
        failed = []
        for name in FILTER_NAMES:
            if not FILTERS[name](item, request, context):
                failed.append(name)
        if not failed:
            survivors.append(item)
        elif len(failed) == 1:
            filter_counts[failed[0]] = filter_counts[failed[0]] + 1
    return survivors, filter_counts


def normalized_interests(interests):
    normalized = []
    for interest in interests:
        text = WHITESPACE.sub(" ", interest.strip().lower())
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def content_words(text):
    words = set()
    for word in WORD.findall(text.lower()):
        if word not in STOP_WORDS:
            words.add(word)
    return words


def embedding_scores(items, interest_vectors):
    item_matrix = np.zeros((len(items), interest_vectors.shape[1]), dtype=np.float32)
    for index, item in enumerate(items):
        item_matrix[index] = item.vector
    similarities = item_matrix @ interest_vectors.T
    best_interest = np.argmax(similarities, axis=1)
    scores = []
    for index in range(len(items)):
        scores.append((float(similarities[index, best_interest[index]]), int(best_interest[index])))
    return scores


def keyword_scores(items, interests):
    interest_words = []
    for interest in interests:
        interest_words.append(content_words(interest))
    scores = []
    for item in items:
        item_words = content_words(item.keywords)
        best_score = 0.0
        best_index = 0
        for index, words in enumerate(interest_words):
            if not words:
                continue
            share = len(words & item_words) / len(words)
            if share > best_score:
                best_score = share
                best_index = index
        scores.append((best_score, best_index))
    return scores


def score_order(entry):
    item, score, _closest_interest = entry
    return (-score, item.candidate_id)


def interest_vectors_or_none(connection, interests, embed_queries):
    try:
        return query_vectors(connection, interests, embed_queries)
    except EMBEDDING_ERRORS:
        return None


def document_text(item):
    body = item.category
    if item.summary:
        body = body + ". " + item.summary
    return embeddings.DOCUMENT_FORMAT.format(title=item.title or "none", text=body)


def fill_missing_vectors(connection, items, embed_documents):
    """Items loaded without a vector (curated venues, live listings) are embedded once and cached. False when that fails."""
    missing = []
    for item in items:
        if not np.any(item.vector):
            missing.append(item)
    if not missing:
        return True
    if embed_documents is None:
        return False
    texts = []
    for item in missing:
        texts.append(document_text(item))
    try:
        vectors = document_vectors(connection, texts, embed_documents)
    except EMBEDDING_ERRORS:
        return False
    for item, vector in zip(missing, vectors, strict=True):
        item.vector = vector
    return True


def rank_by_interest(connection, items, interests, embed_queries, embed_documents=None):
    interest_vectors = None
    if fill_missing_vectors(connection, items, embed_documents):
        interest_vectors = interest_vectors_or_none(connection, interests, embed_queries)
    if interest_vectors is None:
        scores = keyword_scores(items, interests)
        ranking = "keyword"
    else:
        scores = embedding_scores(items, interest_vectors)
        ranking = "embedding"
    entries = []
    for item, (score, interest_index) in zip(items, scores, strict=True):
        closest_interest = None
        if score > 0:
            closest_interest = interests[interest_index]
        entries.append((item, score, closest_interest))
    entries.sort(key=score_order)
    return entries, ranking


def price_order(item):
    if item.list_price_cents is None:
        return (1, 0, item.title, item.candidate_id)
    return (0, item.list_price_cents, item.title, item.candidate_id)


def rank_round_robin(items):
    by_category = {}
    for item in items:
        by_category.setdefault(item.category, []).append(item)
    queues = []
    for category in sorted(by_category):
        queues.append(sorted(by_category[category], key=price_order))
    entries = []
    position = 0
    while len(entries) < len(items):
        for queue in queues:
            if position < len(queue):
                entries.append((queue[position], 0.0, None))
        position = position + 1
    return entries


def to_candidate(item, score, closest_interest, request, neighborhoods):
    start_min, end_min = available_window(item, request.window)
    return Candidate(
        candidate_id=item.candidate_id,
        kind=item.kind,
        title=item.title,
        category=item.category,
        neighborhood_id=item.neighborhood_id,
        neighborhood=neighborhoods[item.neighborhood_id]["name"],
        address=item.address,
        available=TimeWindow(start_min=start_min, end_min=end_min),
        duration_min=item.duration_min,
        min_age=item.min_age,
        score=round(score, 4),
        closest_interest=closest_interest,
        image_url=item.image_url,
        source=item.source,
        source_url=item.source_url,
        as_of=item.as_of,
    )


def title_key(title):
    return " ".join(WORD.findall(title.lower()))


def named_first(entries, named_titles):
    """The ranked items with the places the user insisted on moved to the front, so the limit never cuts them."""
    wanted = set()
    for title in named_titles:
        wanted.add(title_key(title))
    named = []
    others = []
    for entry in entries:
        if title_key(entry[0].title) in wanted:
            named.append(entry)
        else:
            others.append(entry)
    return named + others


def filter_context(connection, request, neighborhoods):
    if request.start_neighborhood_id not in neighborhoods:
        raise ValueError(f"Unknown start neighborhood {request.start_neighborhood_id}")
    return {
        "transit_min": transit_minutes_from_start(connection, request.start_neighborhood_id, neighborhoods),
        "excluded": set(request.exclude_ids),
        "named": {title_key(title) for title in request.named_titles},
        "wants_cafe": any(CAFE_INTEREST.search(interest) for interest in request.interests),
    }


@dataclass
class Listing:
    candidate_id: str
    title: str
    category: str
    venue: bool
    words: str
    failed: list
    candidate: Candidate | None


def listings_on(connection, request):
    """Every item listed on the request's date with the filters it fails, so the planner can say why one is not in
    the plan. An item that passes them all comes with its candidate, so it can be priced and scheduled."""
    neighborhoods = load_neighborhoods(connection)
    context = filter_context(connection, request, neighborhoods)
    listings = []
    for item in items_on(connection, request.date):
        failed = []
        for name in FILTER_NAMES:
            if not FILTERS[name](item, request, context):
                failed.append(name)
        candidate = None
        if not failed:
            candidate = to_candidate(item, 0.0, None, request, neighborhoods)
        words = item.keywords + " " + (item.summary or "")
        listings.append(Listing(item.candidate_id, item.title, item.category, item.candidate_id.startswith("ven:"), words, failed, candidate))
    return listings


def search_events(connection, request, embed_queries=embeddings.embed_queries, embed_documents=None):
    neighborhoods = load_neighborhoods(connection)
    context = filter_context(connection, request, neighborhoods)
    survivors, filter_counts = apply_filters(items_on(connection, request.date), request, context)
    interests = normalized_interests(request.interests)
    if not survivors:
        entries = []
        ranking = "none"
    elif interests:
        entries, ranking = rank_by_interest(connection, survivors, interests, embed_queries, embed_documents)
    else:
        entries = rank_round_robin(survivors)
        ranking = "category_round_robin"
    if context["wants_cafe"]:
        nearby = [entry for entry in entries if entry[0].cafe and entry[0].neighborhood_id == request.start_neighborhood_id]
        other = [entry for entry in entries if not (entry[0].cafe and entry[0].neighborhood_id == request.start_neighborhood_id)]
        entries = nearby[:5] + other + nearby[5:]
    entries = named_first(entries, request.named_titles)
    candidates = []
    for item, score, closest_interest in entries[:request.limit]:
        candidates.append(to_candidate(item, score, closest_interest, request, neighborhoods))
    store_as_of = None
    for candidate in candidates:
        if store_as_of is None or candidate.as_of < store_as_of:
            store_as_of = candidate.as_of
    return SearchEventsResult(
        candidates=candidates,
        ranking=ranking,
        filter_counts=filter_counts,
        store_as_of=store_as_of,
    )
