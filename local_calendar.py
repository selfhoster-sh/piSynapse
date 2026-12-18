"""piSynapse local calendar store.

Phase 3 of the local-first stores plan (docs/local-stores-caldav-sync.md):
events are rows in our own database, owner-scoped, behind the same
tool-facing interface the Nextcloud CalDAV client exposed. Recurring events
store the raw RFC 5545 RRULE text in a single row and are expanded on read
within the requested window. Nextcloud stays as an optional remote for the
sync phases; nothing here talks to it.
"""

import logging
from datetime import date, datetime, time, timedelta

from db import (
    create_local_event,
    delete_local_event,
    get_local_event,
    list_local_events,
    search_local_events,
    update_local_event,
)
from utils import sanitize_external_text

logger = logging.getLogger("piSynapse")

# Same wide match window calendar_ops used for update/delete lookups.
_MATCH_DAYS_BACK = 30
_MATCH_DAYS_AHEAD = 90


def _uid(user_id: str | None) -> str:
    return user_id or "default"


def _parse_dt(raw: str) -> datetime:
    """Accept an ISO datetime, a ``YYYY-MM-DD HH:MM`` string, or a bare date."""
    raw = (raw or "").strip()
    if "T" in raw or " " in raw:
        return datetime.fromisoformat(raw.replace(" ", "T", 1))
    return datetime.combine(date.fromisoformat(raw), time.min)


def _start_dt(event: dict) -> datetime | None:
    try:
        return _parse_dt(event.get("start_time") or "")
    except ValueError:
        return None


def _fmt(value: str, all_day: bool) -> str:
    try:
        dt = _parse_dt(value)
    except ValueError:
        return value or ""
    return dt.strftime("%Y-%m-%d") if all_day else dt.strftime("%Y-%m-%d %H:%M")


async def create_event(summary: str, start_time_str: str, duration_minutes: int = 60,
                       all_day: bool = False, rrule: str | None = None,
                       user_id: str | None = None) -> tuple[str, str]:
    """Create a calendar event. Returns ``(result_text, uid)``."""
    try:
        start_dt = _parse_dt(start_time_str)
        if all_day:
            start_store = start_dt.date().isoformat()
            end_store = (start_dt.date() + timedelta(days=1)).isoformat()
        else:
            end_dt = start_dt + timedelta(minutes=duration_minutes)
            start_store = start_dt.isoformat(sep="T", timespec="minutes")
            end_store = end_dt.isoformat(sep="T", timespec="minutes")
        uid = await create_local_event(
            _uid(user_id), summary, start_store, end_store,
            all_day=all_day, rrule=(rrule or "").strip(),
        )
        return f"OK '{summary}' added to calendar.", uid
    except ValueError as e:
        logger.error("Invalid start time for calendar event '%s': %s", summary, e)
        return f"ERROR: Could not create event '{summary}' (invalid start time).", ""
    except Exception as e:
        logger.error("Local calendar error (create): %s", e)
        return f"ERROR: Could not create event '{summary}'.", ""


async def list_events(days_ahead: int = 7, user_id: str | None = None) -> tuple[str, list[dict]]:
    """List upcoming events (recurrences expanded) with numbered text.

    Returns ``(display_text, items)`` where ``items`` are
    ``{"uid": ..., "summary": ..., "start": ...}`` dicts in the exact order
    they are numbered in ``display_text``.
    """
    try:
        now = datetime.now()
        events = await list_local_events(_uid(user_id), now, now + timedelta(days=days_ahead))
        if not events:
            return f"Next {days_ahead} days: no events.", []
        lines = []
        items: list[dict] = []
        for i, ev in enumerate(events, 1):
            s = ev.get("summary") or "Untitled"
            ts = _fmt(ev.get("start_time") or "", ev.get("all_day", False))
            line = f"   {i}. {ts} | {s}"
            desc = ev.get("description") or ""
            if desc and desc != s:
                line += f"\n      {sanitize_external_text(desc)[:100]}"
            lines.append(line)
            items.append({"uid": ev.get("uid", ""), "summary": s, "start": ts})
        return "Events:\n" + "\n".join(lines), items
    except Exception as e:
        logger.error("Failed to list calendar events: %s", e)
        return "ERROR: Could not load calendar events.", []


async def list_events_today(user_id: str | None = None) -> list[dict]:
    """Structured today's events for the widget: ``{time, title, uid}``."""
    try:
        today = datetime.combine(date.today(), time.min)
        events = await list_local_events(_uid(user_id), today, today + timedelta(days=1))
        result = []
        for ev in events:
            dt = _start_dt(ev)
            result.append({
                "time": dt.strftime("%H:%M") if dt else "",
                "title": ev.get("summary") or "Untitled",
                "uid": ev.get("uid", ""),
            })
        return sorted(result, key=lambda x: (x["time"], x["title"]))
    except Exception as e:
        logger.error("Failed to list today's events: %s", e)
        return []


async def find_events_by_summary(summary: str, days_back: int = 30, days_ahead: int = 90,
                                 user_id: str | None = None) -> list[dict]:
    """Find events whose summary contains ``summary`` in the search window."""
    try:
        now = datetime.now()
        events = await list_local_events(
            _uid(user_id), now - timedelta(days=days_back), now + timedelta(days=days_ahead)
        )
        q = (summary or "").lower()
        return [
            {
                "summary": ev.get("summary") or "",
                "start": _fmt(ev.get("start_time") or "", ev.get("all_day", False)),
                "uid": ev.get("uid", ""),
            }
            for ev in events
            if q in (ev.get("summary") or "").lower()
        ]
    except Exception as e:
        logger.error("Failed to search calendar events for '%s': %s", summary, e)
        return []


async def _match_event(summary: str, event_uid: str, user_id: str) -> tuple:
    """Find one event by UID (exact/prefix) or summary substring.

    Returns ``(event, matched_summary, status)`` where status is ``""`` on a
    unique match, ``"not_found"``, ``"ambiguous"`` (never auto-picks) or
    ``"error"``. Base rows are matched, so a recurring event counts once.
    """
    try:
        if event_uid:
            row = await get_local_event(event_uid, user_id)
            matches = [row] if row else []
        else:
            rows = await search_local_events(user_id, summary, limit=10)
            q = (summary or "").lower()
            matches = [r for r in rows if q in (r.get("summary") or "").lower()]
        if not matches:
            return None, None, "not_found"
        if len(matches) > 1:
            labels = ", ".join(f"'{m.get('summary')}'" for m in matches[:5])
            logger.warning(
                "Ambiguous calendar match for %r (%d events: %s)",
                event_uid or summary, len(matches), labels,
            )
            return None, None, "ambiguous"
        ev = matches[0]
        return ev, ev.get("summary") or "", ""
    except Exception as e:
        logger.error("Failed to match calendar event: %s", e)
        return None, None, "error"


async def delete_event(summary: str, event_uid: str = "", user_id: str | None = None) -> str:
    try:
        owner = _uid(user_id)
        ev, s, status = await _match_event(summary, event_uid, owner)
        if status == "ambiguous":
            return f"'{summary}' matches multiple events — use a more specific title or the event UID."
        if status == "error":
            return "ERROR: Could not match event."
        if ev is None:
            return f"ERROR: '{summary}' not found."
        if not await delete_local_event(ev["uid"], owner):
            return f"ERROR: '{summary}' not found."
        return f"OK '{s}' deleted from calendar."
    except Exception as e:
        logger.error("Failed to delete calendar event '%s': %s", summary, e)
        return "ERROR: Could not delete event."


async def update_event(summary: str, new_summary: str = "", new_start_time: str = "",
                       new_duration_minutes: int = 0, event_uid: str = "",
                       user_id: str | None = None) -> str:
    try:
        owner = _uid(user_id)
        ev, s, status = await _match_event(summary, event_uid, owner)
        if status == "ambiguous":
            return f"'{summary}' matches multiple events — use a more specific title or the event UID."
        if status == "error":
            return "ERROR: Could not match event."
        if ev is None:
            return f"ERROR: '{summary}' not found."

        all_day = bool(ev.get("all_day"))
        old_start = _parse_dt(ev.get("start_time") or "")
        old_end = _parse_dt(ev.get("end_time") or "") if ev.get("end_time") else old_start + timedelta(hours=1)

        fields: dict = {}
        if new_summary:
            fields["summary"] = new_summary
        if new_start_time:
            new_dt = _parse_dt(new_start_time)
            if all_day:
                # All-day event: DTEND is always the next day (RFC 5545),
                # duration_minutes is ignored.
                fields["start_time"] = new_dt.date().isoformat()
                fields["end_time"] = (new_dt.date() + timedelta(days=1)).isoformat()
            else:
                fields["start_time"] = new_dt.isoformat(sep="T", timespec="minutes")
                if new_duration_minutes and new_duration_minutes > 0:
                    new_end = new_dt + timedelta(minutes=new_duration_minutes)
                else:
                    new_end = new_dt + (old_end - old_start)
                fields["end_time"] = new_end.isoformat(sep="T", timespec="minutes")
        elif new_duration_minutes > 0 and not all_day:
            new_end = old_start + timedelta(minutes=new_duration_minutes)
            fields["end_time"] = new_end.isoformat(sep="T", timespec="minutes")

        ok = await update_local_event(ev["uid"], owner, **fields)
        if not ok:
            return f"ERROR: '{summary}' not found."
        parts = []
        if new_summary:
            parts.append(f"title '{s}' → '{new_summary}'")
        if new_start_time:
            parts.append(f"time → {new_start_time}")
        if new_duration_minutes > 0:
            parts.append(f"duration → {new_duration_minutes}min")
        return f"OK '{s}' updated ({', '.join(parts)})."
    except Exception as e:
        logger.error("Failed to update calendar event '%s': %s", summary, e)
        return "ERROR: Could not update event."


async def find_free_slots(date_str: str, duration_minutes: int = 60, day_start: str = "09:00",
                          day_end: str = "18:00", user_id: str | None = None) -> tuple[str, list[dict]]:
    """Find free slots on a day. Returns ``(display_text, slots)``."""
    try:
        day_date = datetime.fromisoformat(date_str).date()
        day_start_dt = datetime.combine(day_date, datetime.strptime(day_start, "%H:%M").time())
        day_end_dt = datetime.combine(day_date, datetime.strptime(day_end, "%H:%M").time())
        events = await list_local_events(_uid(user_id), day_start_dt, day_end_dt)

        busy = []
        for ev in events:
            st = _start_dt(ev)
            if st is None:
                continue
            try:
                et = _parse_dt(ev.get("end_time") or "") if ev.get("end_time") else st + timedelta(hours=1)
            except ValueError:
                et = st + timedelta(hours=1)
            if et <= day_start_dt or st >= day_end_dt:
                continue
            st = max(st, day_start_dt)
            et = min(et, day_end_dt)
            start_min = int((st - day_start_dt).total_seconds() / 60)
            end_min = int((et - day_start_dt).total_seconds() / 60)
            busy.append((start_min, end_min))

        busy.sort()
        merged = []
        for s, e in busy:
            if not merged or s > merged[-1][1]:
                merged.append([s, e])
            else:
                merged[-1][1] = max(merged[-1][1], e)

        total_min = int((day_end_dt - day_start_dt).total_seconds() / 60)
        slots = []
        cursor = 0
        for s, e in merged:
            if s - cursor >= duration_minutes:
                slot_start = day_start_dt + timedelta(minutes=cursor)
                slot_end = day_start_dt + timedelta(minutes=s)
                slots.append({"start": slot_start.strftime("%H:%M"), "end": slot_end.strftime("%H:%M")})
            cursor = max(cursor, e)
        if total_min - cursor >= duration_minutes:
            slot_start = day_start_dt + timedelta(minutes=cursor)
            slot_end = day_start_dt + timedelta(minutes=total_min)
            slots.append({"start": slot_start.strftime("%H:%M"), "end": slot_end.strftime("%H:%M")})

        if not slots:
            return f"No free slots of {duration_minutes}min on {date_str} between {day_start}-{day_end}.", []

        lines = [f"Free slots on {date_str} ({duration_minutes}min min, {day_start}-{day_end}):"]
        for i, sl in enumerate(slots, 1):
            lines.append(f"  {i}. {sl['start']} - {sl['end']}")
        return "\n".join(lines), slots
    except Exception as e:
        logger.error("Failed to find free slots for %s: %s", date_str, e)
        return f"ERROR: Could not find free slots for {date_str}.", []
