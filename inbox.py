"""Read incoming iMessages from the macOS Messages database (chat.db).

Modern macOS stores message text in a binary `attributedBody` blob when the
plain `text` column is null, so we decode both. Reading chat.db requires
Full Disk Access for the terminal running this.
"""
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path

CHAT_DB = Path.home() / "Library" / "Messages" / "chat.db"

FDA_HELP = (
    "can't read your Messages database — grant Full Disk Access:\n"
    "  System Settings > Privacy & Security > Full Disk Access > enable your "
    "terminal (Terminal / iTerm), then quit & reopen it and rerun."
)


class InboxError(Exception):
    pass


def _decode_attributed_body(data):
    """Extract the message text from a streamtyped NSAttributedString blob."""
    if not data:
        return None
    idx = data.find(b"NSString")
    if idx == -1:
        return None
    # after 'NSString' come class/version bytes + a type marker, then a length
    p = idx + len(b"NSString") + 5
    if p >= len(data):
        return None
    first = data[p]
    if first == 0x81:  # 0x81 => 2-byte little-endian length follows
        length = int.from_bytes(data[p + 1:p + 3], "little")
        p += 3
    else:
        length = first
        p += 1
    text = data[p:p + length].decode("utf-8", errors="ignore").strip()
    return text or None


def _digits(s):
    return re.sub(r"\D", "", s or "")


def _phone_match(handle, phone):
    """True if `handle` refers to `phone` (compare last 10 digits, or exact)."""
    if not handle:
        return True  # 1:1 self-thread rows can have a null handle — don't over-filter
    hd, pd = _digits(handle), _digits(phone)
    if len(hd) >= 10 and len(pd) >= 10:
        return hd[-10:] == pd[-10:]
    return handle == phone


class Inbox:
    def __init__(self, phone, from_me=True, db_path=CHAT_DB):
        self.phone = phone
        self.from_me = 1 if from_me else 0
        self.db_path = Path(db_path)
        self._tmpdir = Path(tempfile.mkdtemp(prefix="folk_msgs_"))
        self._copy_mtime = None

    def _snapshot(self):
        """Copy chat.db (+ wal/shm) to temp when it changes; return the copy's path."""
        if not self.db_path.exists():
            raise InboxError(f"no Messages database at {self.db_path}. is Messages set up?")
        try:
            mtime = self.db_path.stat().st_mtime
        except PermissionError:
            raise InboxError(FDA_HELP)
        dst = self._tmpdir / "chat.db"
        if self._copy_mtime != mtime or not dst.exists():
            try:
                for suffix in ("", "-wal", "-shm"):
                    src = Path(str(self.db_path) + suffix)
                    if src.exists():
                        shutil.copy2(src, str(dst) + suffix)
            except PermissionError:
                raise InboxError(FDA_HELP)
            self._copy_mtime = mtime
        return dst

    def _connect(self):
        return sqlite3.connect(f"file:{self._snapshot()}?mode=ro", uri=True)

    def latest_rowid(self):
        con = self._connect()
        try:
            row = con.execute("SELECT COALESCE(MAX(ROWID), 0) FROM message").fetchone()
            return row[0] if row else 0
        finally:
            con.close()

    def new_messages(self, since_rowid):
        """Return [{rowid, text, handle}] for the target thread, after since_rowid."""
        con = self._connect()
        con.row_factory = sqlite3.Row
        out = []
        try:
            rows = con.execute(
                """
                SELECT m.ROWID AS rowid, m.text AS text, m.attributedBody AS body,
                       m.is_from_me AS is_from_me, h.id AS handle
                FROM message m
                LEFT JOIN handle h ON m.handle_id = h.ROWID
                WHERE m.ROWID > ?
                ORDER BY m.ROWID ASC
                """,
                (since_rowid,),
            )
            for r in rows:
                if r["is_from_me"] != self.from_me:
                    continue
                if not _phone_match(r["handle"], self.phone):
                    continue
                text = r["text"] or _decode_attributed_body(r["body"])
                if not text or not text.strip():
                    continue
                out.append({"rowid": r["rowid"], "text": text.strip(), "handle": r["handle"]})
        finally:
            con.close()
        return out
