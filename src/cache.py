import json
import os
import sqlite3
from contextlib import contextmanager

_DB_PATH = os.getenv("CACHE_DB", "data/cache.db")


@contextmanager
def _connect():
    con = sqlite3.connect(_DB_PATH)
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS stop_cache (
            stop_id   TEXT PRIMARY KEY,
            stops     TEXT NOT NULL,
            cached_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    # Results depend on the departure time queried (and whether the timetable
    # covered it), so each entry records it. Older databases lack the column;
    # their rows get NULL and never match, i.e. are treated as stale.
    cols = {row[1] for row in con.execute("PRAGMA table_info(stop_cache)")}
    if "query_time" not in cols:
        con.execute("ALTER TABLE stop_cache ADD COLUMN query_time TEXT")
    try:
        yield con
    finally:
        con.close()


def get(stop_id: str, query_time: str) -> list[dict] | None:
    """Return stops cached for stop_id at query_time, or None if not cached."""
    with _connect() as con:
        row = con.execute(
            "SELECT stops FROM stop_cache WHERE stop_id = ? AND query_time = ?",
            (stop_id, query_time),
        ).fetchone()
    return json.loads(row[0]) if row else None


def set(stop_id: str, query_time: str, stops: list[dict]) -> None:
    """Store stops for stop_id, computed for departure at query_time."""
    with _connect() as con:
        con.execute(
            """
            INSERT INTO stop_cache (stop_id, query_time, stops)
            VALUES (?, ?, ?)
            ON CONFLICT(stop_id) DO UPDATE SET stops = excluded.stops,
                                               query_time = excluded.query_time,
                                               cached_at = datetime('now')
            """,
            (stop_id, query_time, json.dumps(stops)),
        )
        con.commit()
