"""SQLite storage shared by the web app and the collector.

Two processes use the same file, so the database runs in WAL mode and
every connection is short-lived. All queries use parameters, never string
formatting.
"""

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    ref_lat REAL,
    ref_lon REAL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT,
    latitude REAL,
    longitude REAL,
    signal_dbm INTEGER
);

CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at REAL
);
"""

# Columns added after the first version of the project. Older databases
# are upgraded in place, so existing measurements are kept.
EXTRA_MEASUREMENT_COLUMNS = {
    "session_id": "INTEGER",
    "satellites": "INTEGER",
    "hdop": "REAL",
    "ssid": "TEXT",
    "freq_mhz": "INTEGER",
    "stop_label": "TEXT",
}

# Columns added to sessions after the first version.
EXTRA_SESSION_COLUMNS = {
    "weather": "TEXT",  # JSON: {"start": {...}, "end": {...}}
}


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@contextmanager
def connect():
    path = config.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(measurements)")}
        for column, col_type in EXTRA_MEASUREMENT_COLUMNS.items():
            if column not in existing:
                # Column names come from the constant above, not from user input.
                conn.execute(f"ALTER TABLE measurements ADD COLUMN {column} {col_type}")
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
        for column, col_type in EXTRA_SESSION_COLUMNS.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {column} {col_type}")  # nosec B608
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_measurements_session ON measurements(session_id)"
        )


# --- key/value state -------------------------------------------------------

def set_state(key, value):
    with connect() as conn:
        conn.execute(
            "INSERT INTO state (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, json.dumps(value), time.time()),
        )


def get_state(key, default=None):
    with connect() as conn:
        row = conn.execute("SELECT value, updated_at FROM state WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default, None
    return json.loads(row["value"]), row["updated_at"]


# --- sessions --------------------------------------------------------------

def active_session_id():
    value, _ = get_state("active_session_id")
    return value


def create_session(name, ref_lat=None, ref_lon=None, notes=None):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO sessions (name, started_at, ref_lat, ref_lon, notes) VALUES (?, ?, ?, ?, ?)",
            (name, now_iso(), ref_lat, ref_lon, notes),
        )
        return cur.lastrowid


def start_session(name, ref_lat=None, ref_lon=None):
    current = active_session_id()
    if current is not None:
        stop_session()
    session_id = create_session(name, ref_lat, ref_lon)
    set_state("active_session_id", session_id)
    return session_id


def stop_session():
    session_id = active_session_id()
    if session_id is None:
        return None
    set_state("active_stop", None)
    with connect() as conn:
        conn.execute(
            "UPDATE sessions SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
            (now_iso(), session_id),
        )
    set_state("active_session_id", None)
    return session_id


def finish_session(session_id):
    """Mark a session as ended (used for sessions created outside start/stop)."""
    with connect() as conn:
        conn.execute("UPDATE sessions SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
                     (now_iso(), session_id))


def _session_dict(row):
    session = dict(row)
    try:
        session["weather"] = json.loads(session["weather"]) if session.get("weather") else None
    except ValueError:
        session["weather"] = None
    return session


def get_session(session_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT s.*, COUNT(m.id) AS point_count FROM sessions s "
            "LEFT JOIN measurements m ON m.session_id = s.id WHERE s.id = ? GROUP BY s.id",
            (session_id,),
        ).fetchone()
    return _session_dict(row) if row else None


def list_sessions():
    with connect() as conn:
        rows = conn.execute(
            "SELECT s.*, COUNT(m.id) AS point_count FROM sessions s "
            "LEFT JOIN measurements m ON m.session_id = s.id GROUP BY s.id ORDER BY s.id DESC"
        ).fetchall()
    return [_session_dict(r) for r in rows]


def set_session_weather(session_id, moment, weather):
    """Store a weather snapshot under 'start' or 'end' of a session."""
    session = get_session(session_id)
    if session is None or weather is None:
        return False
    data = session["weather"] or {}
    data[moment] = weather
    with connect() as conn:
        conn.execute("UPDATE sessions SET weather = ? WHERE id = ?", (json.dumps(data), session_id))
    return True


def update_session_reference(session_id, ref_lat, ref_lon):
    with connect() as conn:
        cur = conn.execute(
            "UPDATE sessions SET ref_lat = ?, ref_lon = ? WHERE id = ?",
            (ref_lat, ref_lon, session_id),
        )
        return cur.rowcount > 0


def set_session_notes(session_id, notes):
    with connect() as conn:
        cur = conn.execute("UPDATE sessions SET notes = ? WHERE id = ?", (notes, session_id))
        return cur.rowcount > 0


# --- static stops (repeatability test) --------------------------------------

def active_stop():
    value, _ = get_state("active_stop")
    return value


def start_stop(label):
    set_state("active_stop", label)


def end_stop():
    label = active_stop()
    set_state("active_stop", None)
    return label


def delete_session(session_id):
    if active_session_id() == session_id:
        stop_session()
    with connect() as conn:
        conn.execute("DELETE FROM measurements WHERE session_id = ?", (session_id,))
        cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return cur.rowcount > 0


# --- measurements ----------------------------------------------------------

def insert_measurement(session_id, lat, lon, signal_dbm, satellites=None, hdop=None,
                       ssid=None, freq_mhz=None, timestamp=None, stop_label=None):
    with connect() as conn:
        conn.execute(
            "INSERT INTO measurements (session_id, timestamp, latitude, longitude, signal_dbm, "
            "satellites, hdop, ssid, freq_mhz, stop_label) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, timestamp or now_iso(), lat, lon, signal_dbm, satellites, hdop,
             ssid, freq_mhz, stop_label),
        )


def fetch_measurements(session_id=None):
    """All measurements, or only those of one session (None = every session)."""
    query = "SELECT * FROM measurements"
    params = ()
    if session_id is not None:
        query += " WHERE session_id = ?"
        params = (session_id,)
    query += " ORDER BY id"
    with connect() as conn:
        return [dict(r) for r in conn.execute(query, params).fetchall()]


def latest_measurement(session_id=None):
    query = "SELECT * FROM measurements"
    params = ()
    if session_id is not None:
        query += " WHERE session_id = ?"
        params = (session_id,)
    query += " ORDER BY id DESC LIMIT 1"
    with connect() as conn:
        row = conn.execute(query, params).fetchone()
    return dict(row) if row else None
