"""Local-first calendar store (Phase 3, 2026-12-19).

Events live in our own DB with an opaque stable uid; recurring events keep
their RRULE text in one row and are expanded on read. The tool-facing
contract mirrors the old Nextcloud CalDAV client.
"""
import asyncio
from datetime import date, datetime, time, timedelta

import pytest

import db as dbmod
import local_calendar as lc


@pytest.fixture
def own_db(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "calendar.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    yield dbmod
    asyncio.run(dbmod.close_db())


def _run(c):
    return asyncio.run(c)


def _soon(hours=1) -> datetime:
    return (datetime.now() + timedelta(hours=hours)).replace(second=0, microsecond=0)


def test_create_list_read_update_delete(own_db):
    start = _soon()
    txt, uid = _run(lc.create_event("Dişçi", start.isoformat(timespec="minutes"),
                                   duration_minutes=45, user_id="u1"))
    assert txt == "OK 'Dişçi' added to calendar." and uid

    raw, items = _run(lc.list_events(days_ahead=7, user_id="u1"))
    assert "Dişçi" in raw and items[0]["uid"] == uid
    assert items[0]["start"] == start.strftime("%Y-%m-%d %H:%M")

    row = _run(dbmod.get_local_event(uid, "u1"))
    assert row["summary"] == "Dişçi" and row["all_day"] is False

    assert _run(lc.update_event("Dişçi", new_summary="Kontrol", user_id="u1")).startswith("OK")
    assert _run(dbmod.get_local_event(uid, "u1"))["summary"] == "Kontrol"

    assert _run(lc.delete_event("Kontrol", user_id="u1")) == "OK 'Kontrol' deleted from calendar."
    assert _run(lc.delete_event("Kontrol", user_id="u1")) == "ERROR: 'Kontrol' not found."


def test_owner_isolation(own_db):
    _txt, uid = _run(lc.create_event("Gizli", _soon().isoformat(timespec="minutes"), user_id="alice"))
    raw, items = _run(lc.list_events(days_ahead=7, user_id="bob"))
    assert items == [] and "no events" in raw
    assert _run(dbmod.get_local_event(uid, "bob")) is None
    assert _run(lc.delete_event("Gizli", user_id="bob")) == "ERROR: 'Gizli' not found."
    assert _run(lc.delete_event("Gizli", event_uid=uid, user_id="bob")) == "ERROR: 'Gizli' not found."
    assert _run(dbmod.get_local_event(uid, "alice"))["summary"] == "Gizli"


def test_weekly_rrule_expands_three_times_but_one_row(own_db):
    start = _soon()
    txt, uid = _run(lc.create_event("Haftalık", start.isoformat(timespec="minutes"),
                                   rrule="FREQ=WEEKLY", user_id="u1"))
    assert txt.startswith("OK")

    raw, items = _run(lc.list_events(days_ahead=21, user_id="u1"))
    assert len(items) == 3
    assert {it["uid"] for it in items} == {uid}
    assert [it["start"] for it in items] == sorted(it["start"] for it in items)
    assert raw.count("Haftalık") == 3

    async def _count_rows():
        db = await dbmod.get_db()
        async with db.execute("SELECT COUNT(*) FROM events WHERE user_id = ?", ("u1",)) as cur:
            return (await cur.fetchone())[0]

    assert _run(_count_rows()) == 1


def test_find_events_by_summary_expands_window(own_db):
    start = _soon()
    _run(lc.create_event("Ekip toplantısı", start.isoformat(timespec="minutes"),
                         rrule="FREQ=DAILY", user_id="u1"))
    _run(lc.create_event("Alışveriş", (start + timedelta(hours=1)).isoformat(timespec="minutes"),
                         user_id="u1"))
    matches = _run(lc.find_events_by_summary("toplantı", days_back=1, days_ahead=3, user_id="u1"))
    assert len(matches) == 3
    assert all(m["summary"] == "Ekip toplantısı" for m in matches)


def test_free_slots_with_busy_event(own_db):
    today = date.today()
    busy_start = datetime.combine(today, time(10, 0))
    _run(lc.create_event("Meşgul", busy_start.isoformat(timespec="minutes"),
                         duration_minutes=60, user_id="u1"))
    text, slots = _run(lc.find_free_slots(today.isoformat(), duration_minutes=60, user_id="u1"))
    assert slots == [{"start": "09:00", "end": "10:00"}, {"start": "11:00", "end": "18:00"}]
    assert "10:00 - 11:00" not in text
    assert "1. 09:00 - 10:00" in text


def test_list_events_today_contract(own_db):
    today = date.today()
    at = datetime.combine(today, time(14, 30))
    _txt, uid = _run(lc.create_event("Öğle sonrası", at.isoformat(timespec="minutes"), user_id="u1"))
    items = _run(lc.list_events_today(user_id="u1"))
    assert items == [{"time": "14:30", "title": "Öğle sonrası", "uid": uid}]
    assert _run(lc.list_events_today(user_id="u2")) == []


def test_all_day_event_blocks_whole_day(own_db):
    today = date.today()
    _run(lc.create_event("Tatil", today.isoformat(), all_day=True, user_id="u1"))
    _raw, items = _run(lc.list_events(days_ahead=1, user_id="u1"))
    assert len(items) == 1
    _text, slots = _run(lc.find_free_slots(today.isoformat(), user_id="u1"))
    assert slots == []


def test_ambiguous_summary_refused(own_db):
    start = _soon().isoformat(timespec="minutes")
    _run(lc.create_event("Toplantı A", start, user_id="u1"))
    _run(lc.create_event("Toplantı B", start, user_id="u1"))
    result = _run(lc.delete_event("Toplantı", user_id="u1"))
    assert "matches multiple events" in result


def test_dispatcher_integration_create_list_delete_isolation(own_db):
    from tools.dispatcher import run_tool

    start = _soon().isoformat(timespec="minutes")
    created, uid = _run(run_tool(
        "create_calendar_event",
        {"summary": "Yerel etkinlik", "start_time": start},
        context={"session_id": "s1", "user_id": "u1"},
    ))
    assert created.startswith("OK") and uid

    listed, _ = _run(run_tool("list_calendar_events", {}, context={"session_id": "s1", "user_id": "u1"}))
    assert "Yerel etkinlik" in listed

    other, _ = _run(run_tool("list_calendar_events", {}, context={"session_id": "s2", "user_id": "u2"}))
    assert "Yerel etkinlik" not in other

    deleted, _ = _run(run_tool(
        "delete_calendar_event",
        {"summary": "Yerel etkinlik"},
        context={"session_id": "s1", "user_id": "u1"},
    ))
    assert deleted == "OK 'Yerel etkinlik' deleted from calendar."

    after, _ = _run(run_tool("list_calendar_events", {}, context={"session_id": "s1", "user_id": "u1"}))
    assert "Yerel etkinlik" not in after
