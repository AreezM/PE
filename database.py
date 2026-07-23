"""
Prime Experts — Inspection Spot Mapping
Database layer (SQLite)
Designed and Developed by Areez Mulla
"""
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "prime_experts.db")


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL mode lets reads and writes happen concurrently instead of locking
    # the whole file on every write — matters once multiple field
    # inspectors are submitting spots from different devices at once.
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS project (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    location TEXT,
    client TEXT,
    cover_image TEXT DEFAULT '',
    created_date TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS layout (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    name TEXT DEFAULT 'Layout',
    file_path TEXT NOT NULL,
    original_name TEXT,
    width INTEGER,
    height INTEGER,
    sort_order INTEGER DEFAULT 0,
    created_date TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS spot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    layout_id INTEGER REFERENCES layout(id) ON DELETE CASCADE,
    spot_number TEXT NOT NULL,
    spot_name TEXT DEFAULT '',
    reporter TEXT DEFAULT '',
    x_position REAL NOT NULL,
    y_position REAL NOT NULL,
    component TEXT,
    defect_type TEXT,
    crack_types TEXT DEFAULT '',
    crack_width TEXT DEFAULT '',
    severity TEXT DEFAULT 'none',
    status TEXT DEFAULT 'open',
    description TEXT,
    recommendation TEXT,
    created_date TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS photo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spot_id INTEGER NOT NULL REFERENCES spot(id) ON DELETE CASCADE,
    image_path TEXT NOT NULL,
    capture_date TEXT DEFAULT (datetime('now'))
);
"""


def _ensure_column(conn, table: str, column: str, ddl: str):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA)
    # Migrations for databases created before these columns existed —
    # keeps existing projects/spots intact when the app is updated.
    _ensure_column(conn, "project", "cover_image", "cover_image TEXT DEFAULT ''")
    _ensure_column(conn, "spot", "spot_name", "spot_name TEXT DEFAULT ''")
    _ensure_column(conn, "spot", "reporter", "reporter TEXT DEFAULT ''")
    _ensure_column(conn, "spot", "crack_types", "crack_types TEXT DEFAULT ''")
    _ensure_column(conn, "spot", "crack_width", "crack_width TEXT DEFAULT ''")
    conn.commit()
    conn.close()
