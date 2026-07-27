"""Compare a fresh Canvas pull against stored state and emit typed events.

Event types: NEW_GRADE, NEW_ASSIGNMENT, DEADLINE_SOON, NEW_ANNOUNCEMENT.

Each event is a dict:
    {"type": <str>, "event_hash": <str>, "payload": <dict>}

`event_hash` is stable so main.py can dedupe via the sent_messages table.
DEADLINE_SOON uses one hash per (assignment, threshold) so each 48h / 24h
warning fires at most once.
"""
from datetime import datetime, timezone

DEADLINE_THRESHOLDS_HOURS = (48, 24)


def _parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _course_name(state, course_id):
    c = state["courses"].get(course_id)
    return c["name"] if c else f"course {course_id}"


def compute_events(fresh, prev, now=None):
    """Return a list of event dicts. `now` (tz-aware UTC) is injectable for tests."""
    if now is None:
        now = datetime.now(timezone.utc)
    events = []

    # --- NEW_ASSIGNMENT: assignment id not previously seen -------------------
    for aid, a in fresh["assignments"].items():
        if aid in prev["assignments"]:
            continue
        events.append({
            "type": "NEW_ASSIGNMENT",
            "event_hash": f"NEW_ASSIGNMENT:{aid}",
            "payload": {
                "course": _course_name(fresh, a["course_id"]),
                "assignment": a["name"],
                "due_at": a.get("due_at"),
                "points": a.get("points"),
            },
        })

    # --- NEW_GRADE: a score newly appears on a submission --------------------
    for aid, s in fresh["submissions"].items():
        score = s.get("score")
        if score is None:
            continue
        prev_s = prev["submissions"].get(aid)
        already_had_score = prev_s is not None and prev_s.get("score") is not None
        if already_had_score:
            continue
        a = fresh["assignments"].get(aid, {})
        events.append({
            "type": "NEW_GRADE",
            # include score so a regrade to a new value can fire again
            "event_hash": f"NEW_GRADE:{aid}:{score}",
            "payload": {
                "course": _course_name(fresh, a.get("course_id")),
                "assignment": a.get("name", f"assignment {aid}"),
                "score": score,
                "points": a.get("points"),
                "feedback": s.get("feedback") or None,
            },
        })

    # --- NEW_ANNOUNCEMENT: announcement id not previously seen ---------------
    for ann_id, ann in fresh["announcements"].items():
        if ann_id in prev["announcements"]:
            continue
        events.append({
            "type": "NEW_ANNOUNCEMENT",
            "event_hash": f"NEW_ANNOUNCEMENT:{ann_id}",
            "payload": {
                "course": _course_name(fresh, ann.get("course_id")),
                "title": ann["title"],
                "posted_at": ann.get("posted_at"),
            },
        })

    # --- DEADLINE_SOON: due_at crosses the 48h or 24h band ------------------
    for aid, a in fresh["assignments"].items():
        due = _parse_dt(a.get("due_at"))
        if due is None:
            continue
        hours_until = (due - now).total_seconds() / 3600.0
        if hours_until < 0:
            continue  # already past due
        threshold = _band(hours_until)
        if threshold is None:
            continue
        submitted = _is_submitted(fresh["submissions"].get(aid))
        events.append({
            "type": "DEADLINE_SOON",
            "event_hash": f"DEADLINE_SOON:{aid}:{threshold}",
            "payload": {
                "course": _course_name(fresh, a["course_id"]),
                "assignment": a["name"],
                "due_at": a.get("due_at"),
                "hours_until": round(hours_until, 1),
                "threshold_hours": threshold,
                "submitted": submitted,
            },
        })

    return events


def _band(hours_until):
    """Which threshold band this deadline currently sits in (tightest first).

    24 < h <= 48  -> 48   (first warning)
    0 <= h <= 24  -> 24   (final warning)
    Each threshold has its own hash, so both fire once as the clock ticks down.
    """
    if 0 <= hours_until <= 24:
        return 24
    if 24 < hours_until <= 48:
        return 48
    return None


def _is_submitted(submission):
    if not submission:
        return False
    # a graded submission or one with a score has clearly been submitted
    return submission.get("score") is not None or bool(submission.get("graded_at"))
