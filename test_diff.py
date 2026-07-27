"""Unit checks for diff.py using the real MUS 5R (course 76448) fixtures.

Run: python test_diff.py
"""
from datetime import datetime, timezone

import diff

COURSE_ID = 76448

# Real upcoming assignments from the account (id -> name, due_at).
FIXTURES = {
    1152661: ("Final Project Submission", "2026-07-30T06:59:59Z"),
    1152663: ("Group Peer Evaluations", "2026-07-30T06:59:59Z"),
    1152659: ("Future of Sound", "2026-07-31T06:59:59Z"),
    1152634: ("Quiz 1", "2026-08-01T06:59:59Z"),
    1152637: ("Quiz 2", "2026-08-01T06:59:59Z"),
}


def _state_with_fixtures():
    courses = {COURSE_ID: {"id": COURSE_ID, "name": "MUS 5R", "code": "MUS 5R"}}
    assignments = {
        aid: {"id": aid, "course_id": COURSE_ID, "name": name, "due_at": due, "points": 100}
        for aid, (name, due) in FIXTURES.items()
    }
    return {"courses": courses, "assignments": assignments, "submissions": {}, "announcements": {}}


def _empty_state():
    return {"courses": {}, "assignments": {}, "submissions": {}, "announcements": {}}


def _deadline_events(fresh, prev, now):
    return [e for e in diff.compute_events(fresh, prev, now) if e["type"] == "DEADLINE_SOON"]


def test_no_deadline_far_out():
    # 2026-07-27: everything is >48h away -> no DEADLINE_SOON yet.
    now = datetime(2026, 7, 27, 0, 0, tzinfo=timezone.utc)
    fresh = _state_with_fixtures()
    events = _deadline_events(fresh, fresh, now)  # prev==fresh so no NEW_* noise
    assert events == [], f"expected no deadline events, got {events}"
    print("ok: no deadline warnings when all dues are >48h out (2026-07-27)")


def test_48h_band_fires():
    # ~43h before the 07-30 06:59:59Z due -> 48h band for both 07-30 assignments.
    now = datetime(2026, 7, 28, 12, 0, tzinfo=timezone.utc)
    fresh = _state_with_fixtures()
    events = _deadline_events(fresh, fresh, now)
    thresholds = {(e["payload"]["assignment"], e["payload"]["threshold_hours"]) for e in events}
    assert ("Final Project Submission", 48) in thresholds, thresholds
    assert ("Group Peer Evaluations", 48) in thresholds, thresholds
    # 07-31 and 08-01 are still >48h out
    assert ("Future of Sound", 48) not in thresholds, thresholds
    print("ok: 48h warning fires for the two 07-30 assignments at 2026-07-28 12:00Z")


def test_24h_band_fires():
    # ~19h before the 07-30 due -> 24h band.
    now = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    fresh = _state_with_fixtures()
    events = _deadline_events(fresh, fresh, now)
    thresholds = {(e["payload"]["assignment"], e["payload"]["threshold_hours"]) for e in events}
    assert ("Final Project Submission", 24) in thresholds, thresholds
    # "Future of Sound" (07-31) is ~43h out -> should be in the 48h band now
    assert ("Future of Sound", 48) in thresholds, thresholds
    print("ok: 24h warning fires for 07-30 assignment at 2026-07-29 12:00Z")


def test_past_due_silent():
    now = datetime(2026, 8, 2, 0, 0, tzinfo=timezone.utc)
    fresh = _state_with_fixtures()
    events = _deadline_events(fresh, fresh, now)
    assert events == [], f"expected silence after everything is past due, got {events}"
    print("ok: no warnings once assignments are past due")


def test_threshold_hash_stable_for_dedupe():
    # Same inputs must yield the same event_hash so sent_messages dedupe works.
    now = datetime(2026, 7, 28, 12, 0, tzinfo=timezone.utc)
    fresh = _state_with_fixtures()
    h1 = {e["event_hash"] for e in _deadline_events(fresh, fresh, now)}
    h2 = {e["event_hash"] for e in _deadline_events(fresh, fresh, now)}
    assert h1 == h2 and h1, (h1, h2)
    assert "DEADLINE_SOON:1152661:48" in h1, h1
    print("ok: deadline event hashes are stable and threshold-scoped")


def test_new_assignment_events():
    # Empty prev -> every fixture is a NEW_ASSIGNMENT.
    now = datetime(2026, 7, 27, 0, 0, tzinfo=timezone.utc)
    fresh = _state_with_fixtures()
    events = [e for e in diff.compute_events(fresh, _empty_state(), now)
              if e["type"] == "NEW_ASSIGNMENT"]
    assert len(events) == len(FIXTURES), events
    print(f"ok: {len(events)} NEW_ASSIGNMENT events when prev is empty")


def test_new_grade_event():
    now = datetime(2026, 7, 27, 0, 0, tzinfo=timezone.utc)
    fresh = _state_with_fixtures()
    fresh["submissions"][1152661] = {
        "assignment_id": 1152661, "score": 94, "graded_at": "2026-07-27T10:00:00Z",
        "feedback": "nice work",
    }
    prev = _state_with_fixtures()
    prev["submissions"][1152661] = {
        "assignment_id": 1152661, "score": None, "graded_at": None, "feedback": None,
    }
    grades = [e for e in diff.compute_events(fresh, prev, now) if e["type"] == "NEW_GRADE"]
    assert len(grades) == 1 and grades[0]["payload"]["score"] == 94, grades
    # already-graded submissions must not re-fire
    again = [e for e in diff.compute_events(fresh, fresh, now) if e["type"] == "NEW_GRADE"]
    assert again == [], again
    print("ok: NEW_GRADE fires once when a score first appears, not again")


if __name__ == "__main__":
    test_no_deadline_far_out()
    test_48h_band_fires()
    test_24h_band_fires()
    test_past_due_silent()
    test_threshold_hash_stable_for_dedupe()
    test_new_assignment_events()
    test_new_grade_event()
    print("\nall diff.py checks passed.")
