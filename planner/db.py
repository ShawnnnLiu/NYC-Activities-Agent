import sqlite3
from pathlib import Path

from planner import config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect(path=None):
    if path is None:
        path = config.DATABASE_PATH
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def create_schema(connection):
    with open(SCHEMA_PATH, encoding="utf-8") as handle:
        connection.executescript(handle.read())
