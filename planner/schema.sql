CREATE TABLE IF NOT EXISTS neighborhoods (
    id TEXT PRIMARY KEY,
    district INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL,
    borough TEXT NOT NULL CHECK (borough IN ('manhattan', 'brooklyn')),
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    source_url TEXT NOT NULL,
    verified_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS place_aliases (
    alias TEXT PRIMARY KEY,
    neighborhood_id TEXT NOT NULL REFERENCES neighborhoods (id),
    source_url TEXT NOT NULL,
    verified_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS venues (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    name TEXT NOT NULL,
    summary TEXT,
    address TEXT,
    lat REAL,
    lon REAL,
    neighborhood_id TEXT NOT NULL REFERENCES neighborhoods (id),
    category TEXT NOT NULL CHECK (category IN (
        'museum', 'art', 'music', 'theater', 'comedy', 'film', 'outdoors', 'tour_talk',
        'market_food', 'family', 'fitness', 'sports', 'festival', 'nightlife', 'other'
    )),
    visitable INTEGER NOT NULL DEFAULT 0 CHECK (visitable IN (0, 1)),
    visit_min INTEGER CHECK (visit_min > 0),
    admission_cents INTEGER CHECK (admission_cents >= 0),
    min_age INTEGER,
    url TEXT,
    image_url TEXT,
    source_url TEXT NOT NULL,
    fetched_at TEXT,
    verified_at TEXT,
    embedding BLOB,
    fees_cents INTEGER NOT NULL DEFAULT 0 CHECK (fees_cents >= 0),
    price_basis TEXT,
    price_check_text TEXT,
    hours_valid_from TEXT,
    hours_valid_to TEXT,
    price_checked_at TEXT,
    price_check_status TEXT,
    UNIQUE (source, source_id),
    CHECK (
        visitable = 0
        OR (visit_min IS NOT NULL AND embedding IS NOT NULL AND verified_at IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS venue_hours (
    venue_id INTEGER NOT NULL REFERENCES venues (id) ON DELETE CASCADE,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    open_min INTEGER NOT NULL,
    close_min INTEGER NOT NULL,
    PRIMARY KEY (venue_id, weekday),
    CHECK (close_min > open_min)
);

CREATE TABLE IF NOT EXISTS venue_hour_exceptions (
    venue_id INTEGER NOT NULL REFERENCES venues (id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    open_min INTEGER,
    close_min INTEGER,
    PRIMARY KEY (venue_id, date),
    CHECK ((open_min IS NULL AND close_min IS NULL) OR close_min > open_min)
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    category TEXT NOT NULL CHECK (category IN (
        'museum', 'art', 'music', 'theater', 'comedy', 'film', 'outdoors', 'tour_talk',
        'market_food', 'family', 'fitness', 'sports', 'festival', 'nightlife', 'other'
    )),
    tags TEXT NOT NULL DEFAULT '[]',
    venue_id INTEGER REFERENCES venues (id),
    location_text TEXT,
    lat REAL,
    lon REAL,
    neighborhood_id TEXT NOT NULL REFERENCES neighborhoods (id),
    date TEXT NOT NULL,
    start_min INTEGER NOT NULL,
    end_min INTEGER NOT NULL,
    end_estimated INTEGER NOT NULL DEFAULT 0 CHECK (end_estimated IN (0, 1)),
    sold_out INTEGER NOT NULL DEFAULT 0 CHECK (sold_out IN (0, 1)),
    drop_in INTEGER NOT NULL DEFAULT 0 CHECK (drop_in IN (0, 1)),
    visit_min INTEGER CHECK (visit_min > 0),
    list_price_cents INTEGER CHECK (list_price_cents >= 0),
    price_max_cents INTEGER,
    price_note TEXT,
    price_basis TEXT,
    min_age INTEGER,
    image_url TEXT,
    source_url TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    dedupe_key TEXT NOT NULL,
    embedding BLOB NOT NULL,
    UNIQUE (source, source_event_id),
    CHECK (end_min > start_min),
    CHECK (drop_in = 0 OR visit_min IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS events_by_date_and_neighborhood ON events (date, neighborhood_id);
CREATE INDEX IF NOT EXISTS events_by_dedupe_key ON events (dedupe_key);

CREATE TABLE IF NOT EXISTS discount_rules (
    id INTEGER PRIMARY KEY,
    venue_id INTEGER NOT NULL REFERENCES venues (id),
    program TEXT NOT NULL,
    label TEXT NOT NULL,
    requires_flag TEXT,
    price_type TEXT NOT NULL CHECK (price_type IN ('free', 'fixed', 'percent_off', 'amount_off', 'pay_what_you_wish')),
    value INTEGER,
    weekdays TEXT,
    start_min INTEGER,
    end_min INTEGER,
    valid_from TEXT,
    valid_to TEXT,
    needs_advance_step INTEGER NOT NULL DEFAULT 0 CHECK (needs_advance_step IN (0, 1)),
    advance_step TEXT,
    source_url TEXT NOT NULL,
    verified_at TEXT NOT NULL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS travel_times (
    origin_id TEXT NOT NULL REFERENCES neighborhoods (id),
    dest_id TEXT NOT NULL REFERENCES neighborhoods (id),
    period TEXT NOT NULL CHECK (period IN ('day', 'late')),
    walk_min INTEGER,
    transit_min INTEGER NOT NULL,
    transit_fare_cents INTEGER NOT NULL,
    source TEXT NOT NULL,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (origin_id, dest_id, period)
);

CREATE TABLE IF NOT EXISTS embedding_cache (
    text_sha256 TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    vector BLOB NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_fetches (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK (purpose IN ('listings', 'price_check')),
    url TEXT NOT NULL,
    subject TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ok', 'failed', 'mismatch')),
    http_status INTEGER,
    records INTEGER NOT NULL DEFAULT 0,
    bytes INTEGER NOT NULL DEFAULT 0,
    error TEXT
);

CREATE INDEX IF NOT EXISTS live_fetches_by_source ON live_fetches (source, purpose, started_at);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    staged INTEGER NOT NULL DEFAULT 0,
    inserted INTEGER NOT NULL DEFAULT 0,
    updated INTEGER NOT NULL DEFAULT 0,
    deleted INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    skipped_reasons TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    snapshot TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    today TEXT NOT NULL,
    constraints_json TEXT NOT NULL,
    plan_json TEXT,
    plan_version INTEGER NOT NULL DEFAULT 0,
    candidates_json TEXT NOT NULL DEFAULT '{}',
    -- The profile this session reads and updates; NULL for a guest session.
    profile_id TEXT REFERENCES profiles(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS turns (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'agent')),
    text TEXT NOT NULL,
    outcome TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (session_id, seq)
);

CREATE TABLE IF NOT EXISTS step_events (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    turn_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS step_events_by_turn ON step_events (turn_id, seq);

CREATE TABLE IF NOT EXISTS swap_log (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    slot_id TEXT NOT NULL,
    from_candidate TEXT NOT NULL,
    to_candidate TEXT NOT NULL,
    ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    flags TEXT NOT NULL DEFAULT '[]',
    age_band TEXT NOT NULL DEFAULT 'unknown' CHECK (age_band IN ('unknown', 'under_18', '18_to_20', '21_plus')),
    home_text TEXT,
    home_neighborhood_id TEXT REFERENCES neighborhoods (id),
    interests TEXT NOT NULL DEFAULT '[]',
    visited TEXT NOT NULL DEFAULT '[]',
    disliked TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);
