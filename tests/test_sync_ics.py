"""Pure .ics <-> local row mapping for the CalDAV sync engine (phase 1)."""

from datetime import date, datetime

from sync_ics import (
    event_to_ics,
    ics_last_modified,
    ics_to_event,
    ics_uid,
    task_to_vtodo,
    vtodo_to_task,
)


def _event(**over):
    row = {
        "uid": "evt-1", "summary": "Dentist", "start_time": "2026-12-20T09:30",
        "end_time": "2026-12-20T10:15", "all_day": False, "location": "Clinic",
        "description": "Bring the card", "rrule": "", "updated_at": "2026-12-19 08:00:00",
    }
    row.update(over)
    return row


def _task(**over):
    row = {
        "uid": "task-1", "summary": "Buy milk", "due": "2026-12-21", "priority": 2,
        "notes": "two liters", "completed": False, "status": "NEEDS-ACTION",
        "updated_at": "2026-12-19 08:00:00",
    }
    row.update(over)
    return row


# ── Events ─────────────────────────────────────────────────────────────────

def test_event_round_trip_keeps_fields():
    parsed = ics_to_event(event_to_ics(_event()))
    assert parsed["uid"] == "evt-1"
    assert parsed["summary"] == "Dentist"
    assert parsed["start_time"] == "2026-12-20T09:30"
    assert parsed["end_time"] == "2026-12-20T10:15"
    assert parsed["location"] == "Clinic"
    assert parsed["description"] == "Bring the card"
    assert parsed["all_day"] is False


def test_event_rrule_round_trips_as_text():
    ics = event_to_ics(_event(rrule="FREQ=WEEKLY;BYDAY=MO"))
    parsed = ics_to_event(ics)
    assert parsed["rrule"] == "FREQ=WEEKLY;BYDAY=MO"
    # A series is still ONE VEVENT component -> one local row.
    assert ics.count("BEGIN:VEVENT") == 1


def test_all_day_event_round_trip():
    parsed = ics_to_event(event_to_ics(_event(
        start_time="2026-12-20", end_time="2026-12-21", all_day=True,
        rrule="", description="", location="",
    )))
    assert parsed["all_day"] is True
    assert parsed["start_time"] == "2026-12-20"
    assert parsed["end_time"] == "2026-12-21"


def test_event_missing_fields_is_tolerated():
    ics = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:bare\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    parsed = ics_to_event(ics)
    assert parsed["uid"] == "bare"
    assert parsed["summary"] == ""
    assert parsed["start_time"] == "" and parsed["rrule"] == ""
    assert parsed["all_day"] is False


def test_event_duration_fills_missing_end():
    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:dup\r\n"
        "DTSTART:20261220T090000\r\nDURATION:PT1H\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    parsed = ics_to_event(ics)
    assert parsed["start_time"] == "2026-12-20T09:00"
    assert parsed["end_time"] == "2026-12-20T10:00"


def test_series_with_override_keeps_master():
    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nUID:series\r\nSUMMARY:Master\r\nDTSTART:20261220T090000\r\n"
        "RRULE:FREQ=DAILY\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:series\r\nSUMMARY:Override\r\nRECURRENCE-ID:20261221T090000\r\n"
        "DTSTART:20261221T110000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    parsed = ics_to_event(ics)
    assert parsed["summary"] == "Master"
    assert parsed["rrule"] == "FREQ=DAILY"
    assert ics_uid(ics) == "series"


def test_last_modified_is_parsed_as_utc():
    ics = event_to_ics(_event(updated_at="2026-12-19 08:00:00"))
    modified = ics_last_modified(ics)
    assert modified is not None and modified.tzinfo is not None
    assert modified.hour == 8


def test_garbage_event_payload_returns_none():
    assert ics_to_event("not an ical payload") is None


# ── Tasks ──────────────────────────────────────────────────────────────────

def test_task_round_trip_keeps_fields():
    parsed = vtodo_to_task(task_to_vtodo(_task()))
    assert parsed["uid"] == "task-1"
    assert parsed["summary"] == "Buy milk"
    assert parsed["due"] == "2026-12-21"
    assert parsed["priority"] == 2
    assert parsed["notes"] == "two liters"
    assert parsed["completed"] is False
    assert parsed["status"] == "NEEDS-ACTION"


def test_completed_task_round_trip():
    parsed = vtodo_to_task(task_to_vtodo(_task(completed=True, status="COMPLETED")))
    assert parsed["completed"] is True
    assert parsed["status"] == "COMPLETED"


def test_task_missing_fields_is_tolerated():
    ics = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VTODO\r\nUID:t\r\nEND:VTODO\r\nEND:VCALENDAR\r\n"
    parsed = vtodo_to_task(ics)
    assert parsed["uid"] == "t"
    assert parsed["priority"] == 0 and parsed["due"] == ""
    assert parsed["completed"] is False


def test_task_percent_complete_marks_done():
    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VTODO\r\nUID:p\r\n"
        "PERCENT-COMPLETE:100\r\nEND:VTODO\r\nEND:VCALENDAR\r\n"
    )
    assert vtodo_to_task(ics)["completed"] is True


def test_task_datetime_due_round_trip():
    parsed = vtodo_to_task(task_to_vtodo(_task(due="2026-12-21T17:45")))
    assert parsed["due"] == "2026-12-21T17:45"


def test_garbage_task_payload_returns_none():
    assert vtodo_to_task("nope") is None


def test_event_and_task_are_not_confused():
    assert vtodo_to_task(event_to_ics(_event())) is None
    assert ics_to_event(task_to_vtodo(_task())) is None


def test_note_vjournal_roundtrip():
    from sync_ics import note_to_vjournal, vjournal_to_note

    row = {"uid": "n1", "title": "Alışveriş", "content": "süt\nekmek", "category": "günlük",
           "updated_at": "2026-12-19 10:00:00"}
    ics = note_to_vjournal(row)
    assert "BEGIN:VJOURNAL" in ics
    parsed = vjournal_to_note(ics)
    assert parsed["uid"] == "n1"
    assert parsed["title"] == "Alışveriş"
    assert parsed["content"] == "süt\nekmek"
    assert parsed["category"] == "günlük"
