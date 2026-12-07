import sqlite3
from pathlib import Path

from planner import config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
ADDED_COLUMNS = [
    ("sessions", "profile_id", "TEXT REFERENCES profiles(id) ON DELETE SET NULL"),
    ("venues", "image_url", "TEXT"),
    ("events", "image_url", "TEXT"),
    ("venues", "fees_cents", "INTEGER NOT NULL DEFAULT 0"),
    ("venues", "price_basis", "TEXT"),
    ("venues", "price_check_text", "TEXT"),
    ("venues", "hours_valid_from", "TEXT"),
    ("venues", "hours_valid_to", "TEXT"),
    ("venues", "price_checked_at", "TEXT"),
    ("venues", "price_check_status", "TEXT"),
    ("events", "price_basis", "TEXT"),
    ("events", "sold_out", "INTEGER NOT NULL DEFAULT 0 CHECK (sold_out IN (0, 1))"),
]


def connect(path=None):
    if path is None:
        path = config.DATABASE_PATH
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def column_names(connection, table):
    names = set()
    for row in connection.execute("SELECT name FROM pragma_table_info(?)", (table,)):
        names.add(row["name"])
    return names


def add_missing_columns(connection):
    with connection:
        for table, column, column_type in ADDED_COLUMNS:
            if column not in column_names(connection, table):
                connection.execute("ALTER TABLE " + table + " ADD COLUMN " + column + " " + column_type)


def create_schema(connection):
    with open(SCHEMA_PATH, encoding="utf-8") as handle:
        connection.executescript(handle.read())
    add_missing_columns(connection)
