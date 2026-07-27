"""SQLite state: schema, idempotent upserts, and pre-upsert snapshots."""
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS courses (
    id    INTEGER PRIMARY KEY,
    name  TEXT,
    code  TEXT
);
CREATE TABLE IF NOT EXISTS assignments (
    id        INTEGER PRIMARY KEY,
    course_id INTEGER,
    name      TEXT,
    due_at    TEXT,
    points    REAL
);
CREATE TABLE IF NOT EXISTS submissions (
    assignment_id INTEGER PRIMARY KEY,
    score         REAL,
    graded_at     TEXT,
    feedback      TEXT
);
CREATE TABLE IF NOT EXISTS announcements (
    id        INTEGER PRIMARY KEY,
    course_id INTEGER,
    title     TEXT,
    posted_at TEXT
);
CREATE TABLE IF NOT EXISTS sent_messages (
    event_hash TEXT PRIMARY KEY,
    sent_at    TEXT
);
CREATE TABLE IF NOT EXISTS chat_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS chat_sent (
    norm_text TEXT PRIMARY KEY,
    sent_at   TEXT
);
"""


def _norm(text):
    return " ".join((text or "").split()).lower()


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


# ---- snapshot (read state BEFORE upserting fresh data) ----------------------
def load_state(conn):
    def rows(table):
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]

    return {
        "courses": {r["id"]: r for r in rows("courses")},
        "assignments": {r["id"]: r for r in rows("assignments")},
        "submissions": {r["assignment_id"]: r for r in rows("submissions")},
        "announcements": {r["id"]: r for r in rows("announcements")},
    }


# ---- idempotent upserts -----------------------------------------------------
def upsert_course(conn, c):
    conn.execute(
        "INSERT INTO courses (id, name, code) VALUES (?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, code=excluded.code",
        (c["id"], c["name"], c.get("code")),
    )


def upsert_assignment(conn, a):
    conn.execute(
        "INSERT INTO assignments (id, course_id, name, due_at, points) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET course_id=excluded.course_id, "
        "name=excluded.name, due_at=excluded.due_at, points=excluded.points",
        (a["id"], a["course_id"], a["name"], a.get("due_at"), a.get("points")),
    )


def upsert_submission(conn, s):
    conn.execute(
        "INSERT INTO submissions (assignment_id, score, graded_at, feedback) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(assignment_id) DO UPDATE SET score=excluded.score, "
        "graded_at=excluded.graded_at, feedback=excluded.feedback",
        (s["assignment_id"], s.get("score"), s.get("graded_at"), s.get("feedback")),
    )


def upsert_announcement(conn, ann):
    conn.execute(
        "INSERT INTO announcements (id, course_id, title, posted_at) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET course_id=excluded.course_id, "
        "title=excluded.title, posted_at=excluded.posted_at",
        (ann["id"], ann.get("course_id"), ann["title"], ann.get("posted_at")),
    )


def upsert_all(conn, fresh):
    for c in fresh["courses"].values():
        upsert_course(conn, c)
    for a in fresh["assignments"].values():
        upsert_assignment(conn, a)
    for s in fresh["submissions"].values():
        upsert_submission(conn, s)
    for ann in fresh["announcements"].values():
        upsert_announcement(conn, ann)
    conn.commit()


# ---- meta / seeding ---------------------------------------------------------
def is_seeded(conn):
    row = conn.execute("SELECT value FROM meta WHERE key='seeded'").fetchone()
    return row is not None and row["value"] == "1"


def set_seeded(conn):
    conn.execute(
        "INSERT INTO meta (key, value) VALUES ('seeded', '1') "
        "ON CONFLICT(key) DO UPDATE SET value='1'"
    )
    conn.commit()


# ---- dedupe -----------------------------------------------------------------
def has_sent(conn, event_hash):
    row = conn.execute(
        "SELECT 1 FROM sent_messages WHERE event_hash=?", (event_hash,)
    ).fetchone()
    return row is not None


def record_sent(conn, event_hash):
    conn.execute(
        "INSERT OR IGNORE INTO sent_messages (event_hash, sent_at) VALUES (?, ?)",
        (event_hash, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


# ---- two-way chat state -----------------------------------------------------
def get_chat_cursor(conn):
    row = conn.execute(
        "SELECT value FROM chat_state WHERE key='last_rowid'"
    ).fetchone()
    return int(row["value"]) if row else None


def set_chat_cursor(conn, rowid):
    conn.execute(
        "INSERT INTO chat_state (key, value) VALUES ('last_rowid', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(rowid),),
    )
    conn.commit()


def record_chat_sent(conn, text):
    conn.execute(
        "INSERT OR IGNORE INTO chat_sent (norm_text, sent_at) VALUES (?, ?)",
        (_norm(text), datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


def was_chat_sent(conn, text):
    row = conn.execute(
        "SELECT 1 FROM chat_sent WHERE norm_text=?", (_norm(text),)
    ).fetchone()
    return row is not None
