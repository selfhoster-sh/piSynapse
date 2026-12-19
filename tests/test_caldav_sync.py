"""CalDAV sync engine phases 2-3 against an in-process fake server.

The fake implements only the surface the engine uses (discovery, events/
todos, save_event/save_todo with ETags, delete), so nothing here touches the
network or the live assistant database.
"""

import asyncio

import pytest
from cryptography.fernet import Fernet

import db as dbmod
import sync_engine as engine
from sync_ics import event_to_ics, ics_uid, task_to_vtodo, vtodo_to_task


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _cred_key(monkeypatch):
    monkeypatch.setenv("MAIL_CREDS_KEY", Fernet.generate_key().decode())


# ── Fake CalDAV ────────────────────────────────────────────────────────────

class FakeItem:
    def __init__(self, href, data, etag):
        self.href = href
        self.data = data
        self.etag = etag


class FakeCollection:
    """Dict-backed collection: href -> ics payload + ETag."""

    supports = {"VEVENT", "VTODO"}

    def __init__(self, href):
        self.href = href
        self.items: dict[str, FakeItem] = {}
        self._seq = 0

    def _kind(self, item, kind):
        return f"BEGIN:{kind}" in (item.data or "")

    def events(self):
        return [i for i in self.items.values() if self._kind(i, "VEVENT")]

    def todos(self):
        return [i for i in self.items.values() if self._kind(i, "VTODO")]

    def put(self, ics, href=None):
        """Seed/edit a remote item; a new ETag is minted on every write."""
        uid = ics_uid(ics) or "item"
        href = href or f"{self.href.rstrip('/')}/{uid}.ics"
        self._seq += 1
        item = FakeItem(href, ics, f'"etag-{self._seq}"')
        self.items[href] = item
        return item

    def _save(self, ics, href):
        return self.put(ics, href)

    def save_event(self, ics, href=None):
        return self._save(ics, href)

    def save_todo(self, ics, href=None):
        return self._save(ics, href)

    def delete(self, href):
        self.items.pop(href, None)


class FakeRemote:
    def __init__(self, *collections):
        self.collections = list(collections)

    def discover(self):
        return self.collections


class BoomRemote:
    def discover(self):
        raise RuntimeError("boom: remote unreachable")


def _event_row(**over):
    row = {
        "uid": "r1", "summary": "Remote event", "start_time": "2026-12-20T09:00",
        "end_time": "2026-12-20T10:00", "all_day": False, "location": "",
        "description": "", "rrule": "", "updated_at": "2026-12-19 08:00:00",
    }
    row.update(over)
    return row


def _task_row(**over):
    row = {
        "uid": "t1", "summary": "Remote task", "due": "2026-12-22", "priority": 3,
        "notes": "", "completed": False, "status": "NEEDS-ACTION",
        "updated_at": "2026-12-19 08:00:00",
    }
    row.update(over)
    return row


def _account(user="alice", url="https://cal.example/dav/"):
    async def setup():
        await dbmod.save_credential(user, "nextcloud",
                                    {"url": url, "user": user, "password": "pw"})
        return await dbmod.ensure_sync_account(user, url, user)
    return _run(setup())


def _sync(user, account, remote):
    return _run(engine.sync_account(user, account, remote_factory=lambda a, c: remote))


# ── Events ─────────────────────────────────────────────────────────────────

def test_initial_pull_imports_remote_event():
    coll = FakeCollection("https://cal.example/dav/cal/")
    coll.put(event_to_ics(_event_row()))
    account = _account()

    result = _sync("alice", account, FakeRemote(coll))

    assert result["ok"] is True and result["imported"] == 1
    local = _run(dbmod.get_sync_local_event("alice", "r1"))
    assert local["summary"] == "Remote event"
    states = _run(dbmod.list_sync_state(account["id"], "alice", "event"))
    assert len(states) == 1 and states[0]["remote_href"].endswith("r1.ics")
    assert states[0]["local_dirty"] is False


def test_local_create_pushes_to_remote():
    coll = FakeCollection("https://cal.example/dav/cal/")
    account = _account()
    uid = _run(dbmod.create_local_event("alice", "New local", "2026-12-20T10:00", "2026-12-20T11:00"))

    result = _sync("alice", account, FakeRemote(coll))

    assert result["pushed"] == 1
    items = list(coll.items.values())
    assert len(items) == 1 and "New local" in items[0].data
    state = _run(dbmod.get_sync_state(account["id"], "alice", "event", uid))
    assert state["remote_href"] == items[0].href and state["local_dirty"] is False


def test_local_edit_updates_existing_remote_item():
    coll = FakeCollection("https://cal.example/dav/cal/")
    account = _account()
    uid = _run(dbmod.create_local_event("alice", "First", "2026-12-20T10:00", "2026-12-20T11:00"))
    _sync("alice", account, FakeRemote(coll))
    href = next(iter(coll.items))

    _run(dbmod.update_local_event(uid, "alice", summary="Edited"))
    assert _run(dbmod.get_sync_state(account["id"], "alice", "event", uid))["local_dirty"] is True
    result = _sync("alice", account, FakeRemote(coll))

    assert result["pushed"] == 1
    assert len(coll.items) == 1 and coll.items[href].data.find("Edited") >= 0


def test_remote_edit_updates_local_event():
    coll = FakeCollection("https://cal.example/dav/cal/")
    item = coll.put(event_to_ics(_event_row()))
    account = _account()
    _sync("alice", account, FakeRemote(coll))

    coll.put(event_to_ics(_event_row(summary="Changed remotely")), href=item.href)
    result = _sync("alice", account, FakeRemote(coll))

    assert result["pulled"] == 1 and result["conflicts"] == 0
    assert _run(dbmod.get_sync_local_event("alice", "r1"))["summary"] == "Changed remotely"


def test_local_delete_deletes_remote_item():
    coll = FakeCollection("https://cal.example/dav/cal/")
    coll.put(event_to_ics(_event_row()))
    account = _account()
    _sync("alice", account, FakeRemote(coll))

    _run(dbmod.delete_local_event("r1", "alice"))
    result = _sync("alice", account, FakeRemote(coll))

    assert result["deleted"] == 1
    assert coll.items == {}
    assert _run(dbmod.list_sync_state(account["id"], "alice", "event")) == []


def test_remote_delete_removes_local_item():
    coll = FakeCollection("https://cal.example/dav/cal/")
    item = coll.put(event_to_ics(_event_row()))
    account = _account()
    _sync("alice", account, FakeRemote(coll))

    coll.delete(item.href)
    result = _sync("alice", account, FakeRemote(coll))

    assert result["deleted"] == 1
    assert _run(dbmod.get_sync_local_event("alice", "r1")) is None
    assert _run(dbmod.list_sync_state(account["id"], "alice", "event")) == []


def test_conflict_keeps_both_versions():
    coll = FakeCollection("https://cal.example/dav/cal/")
    item = coll.put(event_to_ics(_event_row(summary="Base")))
    account = _account()
    _sync("alice", account, FakeRemote(coll))

    _run(dbmod.update_local_event("r1", "alice", summary="Local change"))
    coll.put(event_to_ics(_event_row(summary="Remote change",
                                     updated_at="2030-01-01 00:00:00")), href=item.href)
    result = _sync("alice", account, FakeRemote(coll))

    assert result["conflicts"] == 1
    # The remote version won on the original row...
    assert _run(dbmod.get_sync_local_event("alice", "r1"))["summary"] == "Remote change"
    # ...and the local version survived as a separate row.
    summaries = [e["summary"] for e in _run(dbmod.list_sync_local_events("alice"))]
    assert any(s.startswith("Local change (çakışan kopya") for s in summaries)
    conflicts = _run(dbmod.list_sync_conflicts("alice"))
    assert len(conflicts) == 1
    assert conflicts[0]["resolved"] == "remote"
    assert "Local change" in conflicts[0]["local_ics"]
    assert "Remote change" in conflicts[0]["remote_ics"]


def test_conflict_local_wins_pushes_local_version():
    coll = FakeCollection("https://cal.example/dav/cal/")
    item = coll.put(event_to_ics(_event_row(summary="Base",
                                            updated_at="2020-01-01 00:00:00")))
    account = _account()
    _sync("alice", account, FakeRemote(coll))

    _run(dbmod.update_local_event("r1", "alice", summary="Local wins"))
    # Remote changed too, but its LAST-MODIFIED stays older than the local edit.
    coll.put(event_to_ics(_event_row(summary="Stale remote",
                                     updated_at="2020-01-01 00:00:00")), href=item.href)
    result = _sync("alice", account, FakeRemote(coll))

    assert result["conflicts"] == 1 and result["pushed"] == 1
    assert _run(dbmod.get_sync_local_event("alice", "r1"))["summary"] == "Local wins"
    assert "Local wins" in coll.items[item.href].data
    conflict = _run(dbmod.list_sync_conflicts("alice"))[0]
    assert conflict["resolved"] == "local" and "Stale remote" in conflict["remote_ics"]


def test_rrule_series_stays_one_row():
    coll = FakeCollection("https://cal.example/dav/cal/")
    coll.put(event_to_ics(_event_row(
        uid="series", summary="Weekly", rrule="FREQ=WEEKLY;BYDAY=MO",
    )))
    account = _account()

    _sync("alice", account, FakeRemote(coll))
    _sync("alice", account, FakeRemote(coll))

    rows = _run(dbmod.list_sync_local_events("alice"))
    assert len(rows) == 1 and rows[0]["uid"] == "series"
    assert rows[0]["rrule"] == "FREQ=WEEKLY;BYDAY=MO"
    assert len(_run(dbmod.list_sync_state(account["id"], "alice", "event"))) == 1
    assert len(coll.items) == 1


# ── Tasks ──────────────────────────────────────────────────────────────────

def test_tasks_pull_push_and_edit():
    coll = FakeCollection("https://cal.example/dav/cal/")
    coll.put(task_to_vtodo(_task_row()))
    account = _account()

    result = _sync("alice", account, FakeRemote(coll))
    assert result["imported"] == 1
    task = _run(dbmod.get_sync_local_task("alice", "t1"))
    assert task["summary"] == "Remote task" and task["due"] == "2026-12-22"
    assert task["priority"] == 3

    uid = _run(dbmod.create_local_task("alice", "Local task", due="2026-12-23", priority=1))
    _sync("alice", account, FakeRemote(coll))
    assert len(coll.todos()) == 2

    _run(dbmod.update_local_task(uid, "alice", summary="Local edited", completed=True))
    _sync("alice", account, FakeRemote(coll))
    pushed = [t for t in coll.todos() if "Local edited" in t.data]
    assert len(pushed) == 1
    parsed = vtodo_to_task(pushed[0].data)
    assert parsed["completed"] is True


# ── Ownership + errors ────────────────────────────────────────────────────

def test_owner_isolation_between_two_accounts():
    coll_a = FakeCollection("https://a.example/dav/cal/")
    coll_b = FakeCollection("https://b.example/dav/cal/")
    coll_a.put(event_to_ics(_event_row(uid="a1", summary="Alice event")))
    coll_b.put(event_to_ics(_event_row(uid="b1", summary="Bob event")))
    account_a = _account("alice", "https://a.example/dav/")
    account_b = _account("bob", "https://b.example/dav/")

    _sync("alice", account_a, FakeRemote(coll_a))
    _sync("bob", account_b, FakeRemote(coll_b))

    assert [e["uid"] for e in _run(dbmod.list_sync_local_events("alice"))] == ["a1"]
    assert [e["uid"] for e in _run(dbmod.list_sync_local_events("bob"))] == ["b1"]
    assert _run(dbmod.get_sync_local_event("alice", "b1")) is None
    assert _run(dbmod.get_sync_local_event("bob", "a1")) is None
    assert len(_run(dbmod.list_sync_state(account_a["id"], "alice", "event"))) == 1
    assert len(_run(dbmod.list_sync_state(account_b["id"], "bob", "event"))) == 1


def test_remote_error_is_captured_not_raised():
    account = _account()

    result = _sync("alice", account, BoomRemote())

    assert result["ok"] is False and "boom" in result["error"]
    stored = _run(dbmod.get_sync_account(account["id"], "alice"))
    assert "boom" in (stored["last_error"] or "")
    # sync_user never raises either.
    out = _run(engine.sync_user("alice", remote_factory=lambda a, c: BoomRemote()))
    assert out and out[0]["ok"] is False


def test_missing_credential_is_captured():
    async def setup():
        return await dbmod.ensure_sync_account("carol", "https://cal.example/dav/", "carol")
    account = _run(setup())

    result = _sync("carol", account, FakeRemote(FakeCollection("https://cal.example/dav/")))

    assert result["ok"] is False and "credential" in result["error"].lower()
    assert _run(dbmod.get_sync_account(account["id"], "carol"))["last_error"]


# ── Background loop / turn registry (phase 5) ─────────────────────────────

def test_turn_registry_counts_concurrent_turns():
    engine.turn_started("loop-user")
    engine.turn_started("loop-user")
    try:
        assert engine.is_user_busy("loop-user") is True
        engine.turn_finished("loop-user")
        assert engine.is_user_busy("loop-user") is True
    finally:
        engine.turn_finished("loop-user")
    assert engine.is_user_busy("loop-user") is False


def test_sync_all_users_skips_busy_owner(monkeypatch):
    seen = []

    async def fake_ids():
        return ["busy", "idle"]

    async def fake_sync(user_id):
        seen.append(user_id)
        return []

    monkeypatch.setattr(dbmod, "list_sync_user_ids", fake_ids)
    monkeypatch.setattr(engine, "sync_user", fake_sync)
    engine.turn_started("busy")
    try:
        _run(engine.sync_all_users())
    finally:
        engine.turn_finished("busy")
    assert seen == ["idle"]


def test_periodic_loop_sleeps_first_and_between_runs():
    sleeps, runs = [], []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 3:
            raise asyncio.CancelledError

    async def fake_run():
        runs.append(1)

    with pytest.raises(asyncio.CancelledError):
        _run(engine.periodic_sync_loop(interval_minutes=15, sleep=fake_sleep,
                                      run_once=fake_run, jitter=0))

    assert runs == [1, 1]
    assert sleeps[0] == 0 and sleeps[1] == 900
