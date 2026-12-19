"""Pure .ics <-> local row mapping for the CalDAV sync engine.

No network and no DB here: the engine calls these functions and unit tests
round-trip them directly. Events map to VEVENT, tasks to VTODO. Parsing is
deliberately tolerant (a missing SUMMARY/DUE/RRULE is not an error) because
remote clients write wildly different payloads.
"""

from datetime import date, datetime, timedelta, timezone

from icalendar import Calendar, Event, Journal, Todo, vRecur

PRODID = "-//piSynapse//CalDAV sync//EN"


# ── Shared helpers ──────────────────────────────────────────────────────────

def _store_dt(value) -> str:
    """Local row text for a date/datetime: date-only or minute ISO."""
    if isinstance(value, datetime):
        return value.isoformat(sep="T", timespec="minutes")
    if isinstance(value, date):
        return value.isoformat()
    return ""


def parse_store_dt(raw: str):
    """Parse a stored start/end/due value into date or naive datetime."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        if "T" in text or " " in text:
            return datetime.fromisoformat(text.replace(" ", "T", 1)).replace(tzinfo=None)
        return date.fromisoformat(text)
    except ValueError:
        return None


def _local_naive(value):
    """Normalize an ical date/datetime to the naive local form we store."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone().replace(tzinfo=None)
        return value
    return value


def _as_utc(value) -> datetime | None:
    """Interpret a stored/naive timestamp as UTC (SQLite CURRENT_TIMESTAMP)."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            value = datetime.fromisoformat(text.replace(" ", "T", 1))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _last_modified(component):
    for key in ("last-modified", "dtstamp"):
        prop = component.get(key)
        if prop is not None and getattr(prop, "dt", None) is not None:
            return _as_utc(prop.dt)
    return None


def _master(components: list):
    """Pick the master component of a series (no RECURRENCE-ID), else first."""
    for comp in components:
        if comp.get("recurrence-id") is None:
            return comp
    return components[0] if components else None


def _parse_calendar(ics: str):
    try:
        return Calendar.from_ical(ics)
    except Exception:
        return None


def _rrule_text(component) -> str:
    prop = component.get("rrule")
    if prop is None:
        return ""
    try:
        return prop.to_ical().decode("utf-8").strip()
    except Exception:
        return str(prop).strip()


def ics_uid(ics: str) -> str:
    """UID of the master component, or '' when the payload has none."""
    cal = _parse_calendar(ics)
    if cal is None:
        return ""
    for name in ("VEVENT", "VTODO", "VJOURNAL"):
        comp = _master(cal.walk(name))
        if comp is not None:
            return str(comp.get("uid") or "").strip()
    return ""


def ics_last_modified(ics: str) -> datetime | None:
    """LAST-MODIFIED/DTSTAMP of the master component as an aware UTC datetime."""
    cal = _parse_calendar(ics)
    if cal is None:
        return None
    for name in ("VEVENT", "VTODO", "VJOURNAL"):
        comp = _master(cal.walk(name))
        if comp is not None:
            return _last_modified(comp)
    return None


def _new_calendar() -> Calendar:
    cal = Calendar()
    cal.add("prodid", PRODID)
    cal.add("version", "2.0")
    return cal


# ── Events (VEVENT) ────────────────────────────────────────────────────────

def event_to_ics(row: dict) -> str:
    """Local event row -> one VEVENT (RRULE kept as text, series in one row)."""
    cal = _new_calendar()
    ev = Event()
    ev.add("uid", str(row.get("uid") or ""))
    ev.add("summary", str(row.get("summary") or ""))
    start = parse_store_dt(row.get("start_time"))
    end = parse_store_dt(row.get("end_time"))
    if start is not None:
        ev.add("dtstart", start)
        if end is not None:
            ev.add("dtend", end)
        elif isinstance(start, datetime):
            ev.add("duration", timedelta(hours=1))
    if row.get("location"):
        ev.add("location", str(row["location"]))
    if row.get("description"):
        ev.add("description", str(row["description"]))
    rrule_text = str(row.get("rrule") or "").strip()
    if rrule_text:
        if rrule_text.upper().startswith("RRULE:"):
            rrule_text = rrule_text[6:]
        try:
            ev.add("rrule", vRecur.from_ical(rrule_text))
        except Exception:
            pass
    modified = _as_utc(row.get("updated_at"))
    if modified is not None:
        ev.add("last-modified", modified)
    cal.add_component(ev)
    return cal.to_ical().decode("utf-8")


def ics_to_event(ics: str) -> dict | None:
    """VEVENT payload -> local event fields (tolerant of missing properties)."""
    cal = _parse_calendar(ics)
    if cal is None:
        return None
    ev = _master(cal.walk("VEVENT"))
    if ev is None:
        return None
    start = _local_naive(getattr(ev.get("dtstart"), "dt", None))
    end = _local_naive(getattr(ev.get("dtend"), "dt", None))
    if end is None:
        duration = getattr(ev.get("duration"), "dt", None)
        if start is not None and isinstance(duration, timedelta):
            end = start + duration
    all_day = isinstance(start, date) and not isinstance(start, datetime)
    modified = _last_modified(ev)
    return {
        "uid": str(ev.get("uid") or "").strip(),
        "summary": str(ev.get("summary") or ""),
        "start_time": _store_dt(start),
        "end_time": _store_dt(end),
        "all_day": all_day,
        "location": str(ev.get("location") or ""),
        "description": str(ev.get("description") or ""),
        "rrule": _rrule_text(ev),
        "last_modified": modified.isoformat() if modified else "",
    }


# ── Tasks (VTODO) ──────────────────────────────────────────────────────────

def _priority(value) -> int:
    try:
        return max(0, min(9, int(value)))
    except (TypeError, ValueError):
        return 0


def task_to_vtodo(row: dict) -> str:
    """Local task row -> one VTODO."""
    cal = _new_calendar()
    todo = Todo()
    todo.add("uid", str(row.get("uid") or ""))
    todo.add("summary", str(row.get("summary") or ""))
    due = parse_store_dt(row.get("due"))
    if due is not None:
        todo.add("due", due)
    priority = _priority(row.get("priority"))
    if priority:
        todo.add("priority", priority)
    completed = bool(row.get("completed"))
    status = str(row.get("status") or ("COMPLETED" if completed else "NEEDS-ACTION"))
    todo.add("status", status)
    todo.add("percent-complete", 100 if completed else 0)
    if row.get("notes"):
        todo.add("description", str(row["notes"]))
    modified = _as_utc(row.get("updated_at"))
    if modified is not None:
        todo.add("last-modified", modified)
    cal.add_component(todo)
    return cal.to_ical().decode("utf-8")


def vtodo_to_task(ics: str) -> dict | None:
    """VTODO payload -> local task fields (tolerant of missing properties)."""
    cal = _parse_calendar(ics)
    if cal is None:
        return None
    todo = _master(cal.walk("VTODO"))
    if todo is None:
        return None
    status = str(todo.get("status") or "").upper()
    try:
        percent = int(todo.get("percent-complete") or 0)
    except (TypeError, ValueError):
        percent = 0
    completed = status == "COMPLETED" or percent >= 100
    modified = _last_modified(todo)
    return {
        "uid": str(todo.get("uid") or "").strip(),
        "summary": str(todo.get("summary") or ""),
        "due": _store_dt(_local_naive(getattr(todo.get("due"), "dt", None))),
        "priority": _priority(todo.get("priority")),
        "notes": str(todo.get("description") or ""),
        "completed": completed,
        "status": status or ("COMPLETED" if completed else "NEEDS-ACTION"),
        "last_modified": modified.isoformat() if modified else "",
    }


# ── Notes (VJOURNAL) ──────────────────────────────────────────────────────
# jtx Board and other CalDAV journal clients read these, so piSynapse notes
# reach the phone without any proprietary API.

def note_to_vjournal(row: dict) -> str:
    """Local note row -> one VJOURNAL."""
    cal = _new_calendar()
    journal = Journal()
    journal.add("uid", str(row.get("uid") or ""))
    journal.add("summary", str(row.get("title") or ""))
    if row.get("content"):
        journal.add("description", str(row["content"]))
    if row.get("category"):
        journal.add("categories", [str(row["category"])])
    dtstamp = _as_utc(row.get("updated_at")) or datetime.now(timezone.utc)
    journal.add("dtstamp", dtstamp)
    journal.add("last-modified", dtstamp)
    cal.add_component(journal)
    return cal.to_ical().decode("utf-8")


def vjournal_to_note(ics: str) -> dict | None:
    """VJOURNAL payload -> local note fields (tolerant of missing properties)."""
    cal = _parse_calendar(ics)
    if cal is None:
        return None
    journal = _master(cal.walk("VJOURNAL"))
    if journal is None:
        return None
    categories = journal.get("categories")
    if hasattr(categories, "cats"):            # icalendar vCategory
        category = ", ".join(str(c) for c in categories.cats)
    elif isinstance(categories, list):
        category = ", ".join(str(c) for c in categories)
    else:
        category = str(categories or "")
    modified = _last_modified(journal)
    return {
        "uid": str(journal.get("uid") or "").strip(),
        "title": str(journal.get("summary") or ""),
        "content": str(journal.get("description") or ""),
        "category": category,
        "last_modified": modified.isoformat() if modified else "",
    }
