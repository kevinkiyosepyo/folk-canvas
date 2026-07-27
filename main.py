"""folk for canvas — watch UCSD Canvas and text proactive folk-style updates.

Usage:
    python main.py --dry-run     # pull real Canvas, print would-be texts (no send)
    python main.py --demo        # inject 3 fake events through brain -> iMessage
    python main.py               # run once: pull, diff, text real updates
    python main.py --loop        # poll every 15 minutes
Flags combine, e.g. `python main.py --demo --dry-run`.
"""
import argparse
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import agent
import brain
import diff
import notify
import store
from canvas import CanvasClient, CanvasError
from config import load_env
from inbox import Inbox, InboxError

DB_PATH = str(Path(__file__).with_name("folk.db"))
POLL_SECONDS = 15 * 60
CHAT_POLL_SECONDS = 3


# ---- delivery ---------------------------------------------------------------
def deliver(text, dry_run, conn=None):
    if dry_run:
        print(f"  [dry-run] would text: {text}")
        return
    notify.send_imessage(text)
    # Register proactive sends in the chat loop-guard log. On a self-thread our
    # own outbound texts come back as is_from_me=1, which is exactly what the
    # chat agent treats as inbound — without this it answers its own alerts.
    if conn is not None:
        store.record_chat_sent(conn, text)
    print(f"  texted: {text}")


# ---- Canvas pull ------------------------------------------------------------
def _context_course_id(ann):
    code = ann.get("context_code", "")
    if code.startswith("course_"):
        try:
            return int(code.split("course_", 1)[1])
        except ValueError:
            return None
    return None


def pull(client):
    """Fetch everything we track into a normalized state dict."""
    state = {"courses": {}, "assignments": {}, "submissions": {}, "announcements": {}}

    courses = client.get_courses()
    for c in courses:
        if "id" not in c:
            continue
        state["courses"][c["id"]] = {
            "id": c["id"],
            "name": c.get("name") or c.get("course_code") or f"course {c['id']}",
            "code": c.get("course_code"),
        }

    for cid in state["courses"]:
        for a in client.get_course_assignments(cid):
            state["assignments"][a["id"]] = {
                "id": a["id"],
                "course_id": cid,
                "name": a.get("name", ""),
                "due_at": a.get("due_at"),
                "points": a.get("points_possible"),
            }
            try:
                sub = client.get_submission_self(cid, a["id"])
            except CanvasError:
                continue
            if not isinstance(sub, dict):
                continue
            comments = sub.get("submission_comments") or []
            feedback = " | ".join(
                c.get("comment", "") for c in comments if c.get("comment")
            ) or None
            state["submissions"][a["id"]] = {
                "assignment_id": a["id"],
                "score": sub.get("score"),
                "graded_at": sub.get("graded_at"),
                "feedback": feedback,
            }

    for ann in client.get_announcements(list(state["courses"])):
        if "id" not in ann:
            continue
        state["announcements"][ann["id"]] = {
            "id": ann["id"],
            "course_id": _context_course_id(ann),
            "title": ann.get("title", ""),
            "posted_at": ann.get("posted_at"),
        }

    return state


# ---- run once ---------------------------------------------------------------
def run_once(dry_run=False):
    load_env()
    conn = store.connect(DB_PATH)
    store.init_db(conn)

    client = CanvasClient()  # raises CanvasError if no CANVAS_TOKEN/CANVAS_COOKIE
    try:
        fresh = pull(client)  # raises CanvasError on auth (401) or API failure
    finally:
        client.close()

    # show the user their real courses (satisfies dry-run acceptance)
    print(f"watching {len(fresh['courses'])} courses:")
    for c in fresh["courses"].values():
        print(f"  - {c['name']}")

    prev = store.load_state(conn)
    seeded = store.is_seeded(conn)

    # --dry-run is a read-only preview: never mutate saved state
    if not dry_run:
        # persist fresh state (upsert) before diffing against the snapshot
        store.upsert_all(conn, fresh)

    if not seeded:
        # First run: seed state, then "send" only the single connected message.
        if not dry_run:
            store.set_seeded(conn)
        msg = (
            f"connected to canvas, watching {len(fresh['courses'])} courses. "
            "i'll text you when something happens"
        )
        deliver(msg, dry_run, conn)
        if dry_run:
            print("(dry-run: nothing saved) a real first run seeds state, "
                  "then diffs fire from the next run onward.")
        else:
            print("first run: seeded state, diffs will fire from the next run onward.")
        return

    events = diff.compute_events(fresh, prev, now=datetime.now(timezone.utc))
    if not events:
        print("no new events.")
        return

    print(f"{len(events)} candidate event(s):")
    for ev in events:
        if store.has_sent(conn, ev["event_hash"]):
            continue  # already texted this exact event/threshold
        text = brain.generate(ev)  # raises BrainError if ANTHROPIC_API_KEY missing
        deliver(text, dry_run, conn)
        if not dry_run:
            store.record_sent(conn, ev["event_hash"])


# ---- demo -------------------------------------------------------------------
DEMO_EVENTS = [
    {
        "type": "NEW_GRADE",
        "payload": {
            "course": "MUS 5R",
            "assignment": "Sound Design Remix",
            "score": 94,
            "points": 100,
            "feedback": "great use of reverb, watch your levels on the low end",
        },
    },
    {
        "type": "DEADLINE_SOON",
        "payload": {
            "course": "MUS 5R",
            "assignment": "Final Project Submission",
            "hours_until": 24,
            "threshold_hours": 24,
            "submitted": False,
        },
    },
    {
        "type": "NEW_ANNOUNCEMENT",
        "payload": {
            "course": "MUS 5R",
            "title": "final listening session moved to friday 3pm",
        },
    },
]


def run_demo(dry_run=False):
    load_env()
    print("demo mode: 3 fake events through the full brain -> iMessage pipeline")
    # --dry-run stays read-only: don't open (or create) folk.db at all
    conn = None
    if not dry_run:
        conn = store.connect(DB_PATH)
        store.init_db(conn)
    for ev in DEMO_EVENTS:
        try:
            text = brain.generate(ev)
        except brain.BrainError as e:
            print(e)
            sys.exit(1)
        deliver(text, dry_run, conn)


# ---- two-way chat (answer questions about Canvas over iMessage) -------------
def run_chat(dry_run=False):
    load_env()
    phone = os.getenv("MY_PHONE")
    if not phone:
        print("set MY_PHONE in .env first.")
        sys.exit(1)

    conn = store.connect(DB_PATH)
    store.init_db(conn)
    client = CanvasClient()  # raises CanvasError if no CANVAS_TOKEN/CANVAS_COOKIE

    # self-thread (texting your own number): your questions are is_from_me=1.
    # With a separate number, set CHAT_INBOUND_FROM_ME=0 in .env.
    from_me = os.getenv("CHAT_INBOUND_FROM_ME", "1") == "1"
    inbox = Inbox(phone, from_me=from_me)

    # resume from the stored cursor, else start at "now" so we ignore old backlog
    cursor = store.get_chat_cursor(conn)
    if cursor is None:
        try:
            cursor = inbox.latest_rowid()
        except InboxError as e:
            print(e)
            sys.exit(1)
        store.set_chat_cursor(conn, cursor)

    print("listening for your imessages — text a question about your classes "
          "(ctrl-c to stop).")
    try:
        while True:
            try:
                msgs = inbox.new_messages(cursor)
            except InboxError as e:
                print(e)
                return
            for m in msgs:
                cursor = m["rowid"]
                store.set_chat_cursor(conn, cursor)
                if store.was_chat_sent(conn, m["text"]):
                    continue  # our own reply echoing back — never answer ourselves
                print(f"  Q: {m['text']}")
                try:
                    reply = agent.answer(m["text"], client)
                except Exception as e:
                    reply = ("hit a snag reaching canvas — might be an expired "
                             "cookie. mind running get_cookie.py?")
                    print(f"    (agent error: {e})")
                if dry_run:
                    print(f"    [dry-run] would reply: {reply}")
                    continue
                try:
                    notify.send_imessage(reply, phone)
                    store.record_chat_sent(conn, reply)
                    print(f"    A: {reply}")
                except notify.NotifyError as e:
                    print(f"    (send failed: {e})")
            time.sleep(CHAT_POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nstopped listening.")


# ---- entrypoint -------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="folk for canvas")
    parser.add_argument("--loop", action="store_true", help="poll every 15 minutes")
    parser.add_argument("--dry-run", action="store_true", help="print texts instead of sending")
    parser.add_argument("--demo", action="store_true", help="inject 3 fake events")
    parser.add_argument("--chat", action="store_true",
                        help="answer questions about your Canvas over iMessage")
    parser.add_argument("--accounts", action="store_true",
                        help="list signed-in iMessage accounts (for IMESSAGE_FROM)")
    args = parser.parse_args()

    if args.accounts:
        load_env()
        try:
            names = notify.list_accounts()
        except notify.NotifyError as e:
            print(e)
            sys.exit(1)
        current = os.getenv("IMESSAGE_FROM", "")
        print("iMessage accounts signed in to Messages:")
        for n in names:
            print(f"  - {n}{'   <- IMESSAGE_FROM' if n == current else ''}")
        if len(names) < 2:
            print("\nonly one account: the agent shares your identity, so a self-thread\n"
                  "shows every message twice. sign in a second Apple ID and set\n"
                  "IMESSAGE_FROM to it for clean blue/grey bubbles.")
        return

    if args.demo:
        try:
            run_demo(dry_run=args.dry_run)
        except brain.BrainError as e:
            print(e)
            sys.exit(1)
        return

    if args.chat:
        try:
            run_chat(dry_run=args.dry_run)
        except CanvasError as e:
            print(e)
            sys.exit(1)
        return

    if args.loop:
        print("looping every 15 minutes (ctrl-c to stop)")
        while True:
            try:
                run_once(dry_run=args.dry_run)
            except (CanvasError, brain.BrainError) as e:
                # e.g. an expired cookie mid-loop — report cleanly and retry next cycle
                print(f"error: {e}")
            except Exception as e:  # keep the loop alive across transient errors
                print(f"run failed, will retry next cycle: {e}")
            time.sleep(POLL_SECONDS)
    else:
        try:
            run_once(dry_run=args.dry_run)
        except (CanvasError, brain.BrainError) as e:
            print(e)
            sys.exit(1)


if __name__ == "__main__":
    main()
