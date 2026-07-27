"""Deterministic checks for the two-way chat plumbing (no API, no Full Disk Access).

Builds a synthetic chat.db so we can test the iMessage reader + attributedBody
decoder + chat state helpers without touching the real Messages database.

Run: python test_chat.py
"""
import sqlite3
import tempfile
from pathlib import Path

import inbox
import store


def _attributed_body(s: str) -> bytes:
    """Fake a streamtyped NSAttributedString blob the way Messages stores it."""
    body = s.encode("utf-8")
    return (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84"
            b"NSString\x01\x94\x84\x01+" + bytes([len(body)]) + body
            + b"\x86\x84\x02iI\x01")


def test_decode_attributed_body():
    for msg in ["what did i get on my attendance grade for vis 11?",
                "when's my next dsc assignment?", "hi"]:
        assert inbox._decode_attributed_body(_attributed_body(msg)) == msg, msg
    assert inbox._decode_attributed_body(b"") is None
    assert inbox._decode_attributed_body(b"no marker here") is None
    print("ok: attributedBody decoder recovers message text")


def test_phone_match():
    assert inbox._phone_match("+15551234567", "+15551234567")
    assert inbox._phone_match("+1 (555) 123-4567", "5551234567")  # different formats
    assert not inbox._phone_match("+15550001111", "+15551234567")
    print("ok: phone matching compares last 10 digits across formats")


def _build_chat_db(path, rows):
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);"
        "CREATE TABLE message (ROWID INTEGER PRIMARY KEY, text TEXT, "
        "attributedBody BLOB, is_from_me INTEGER, handle_id INTEGER);"
    )
    con.execute("INSERT INTO handle (ROWID, id) VALUES (1, '+15551234567')")
    con.execute("INSERT INTO handle (ROWID, id) VALUES (2, '+15550009999')")
    for rowid, text, body, from_me, hid in rows:
        con.execute(
            "INSERT INTO message (ROWID, text, attributedBody, is_from_me, handle_id) "
            "VALUES (?, ?, ?, ?, ?)", (rowid, text, body, from_me, hid))
    con.commit()
    con.close()


def test_inbox_reads_the_right_messages():
    d = Path(tempfile.mkdtemp())
    db = d / "chat.db"
    _build_chat_db(db, [
        # rowid, text, attributedBody, is_from_me, handle_id
        (10, "old question", None, 1, 1),                       # before cursor -> skipped
        (11, "plain text question", None, 1, 1),                # from me, our thread -> yes
        (12, None, _attributed_body("attributedBody question"), 1, 1),  # decoded -> yes
        (13, "your grade is 12/16", None, 1, 1),                # from me (an agent reply) -> yes at inbox level
        (14, "gray echo", None, 0, 1),                          # is_from_me=0 -> skipped (self mode)
        (15, "text to a friend", None, 1, 2),                   # different handle -> skipped
    ])
    ib = inbox.Inbox("+15551234567", from_me=True, db_path=db)
    msgs = ib.new_messages(since_rowid=10)
    texts = [m["text"] for m in msgs]
    assert texts == ["plain text question", "attributedBody question", "your grade is 12/16"], texts
    assert ib.latest_rowid() == 15
    print("ok: inbox returns from-me thread messages after the cursor, decodes bodies, "
          "skips echoes + other threads")


def test_chat_state_helpers():
    db = Path(tempfile.mkdtemp()) / "folk.db"
    conn = store.connect(str(db))
    store.init_db(conn)
    assert store.get_chat_cursor(conn) is None
    store.set_chat_cursor(conn, 42)
    assert store.get_chat_cursor(conn) == 42
    # sent-log guards against answering our own replies (normalized match)
    reply = "your vis 11 attendance is 12/16. want the breakdown?"
    assert not store.was_chat_sent(conn, reply)
    store.record_chat_sent(conn, reply)
    assert store.was_chat_sent(conn, "  YOUR vis 11 attendance is 12/16.  want the breakdown? ")
    print("ok: chat cursor persists; sent-log dedupe is whitespace/case-insensitive")


if __name__ == "__main__":
    test_decode_attributed_body()
    test_phone_match()
    test_inbox_reads_the_right_messages()
    test_chat_state_helpers()
    print("\nall two-way chat plumbing checks passed.")
