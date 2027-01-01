"""Device sync for local stores (/stores/sync/device): phone <-> server.

LWW on canonical UTC timestamps, tombstones propagate deletes both ways,
owner isolation and input validation. Timestamps derive from a runtime base
(no absolute date literals).
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import db as dbmod
import main as mainmod
from routers.local_stores import router as stores_router


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "stores_sync.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    dbmod.invalidate_user_cache()

    app = FastAPI()
    app.middleware("http")(mainmod.security_middleware)
    app.include_router(stores_router)
    client = TestClient(app, base_url="http://localhost")

    alice, alice_key = asyncio.run(dbmod.create_user("alice"))
    bob, bob_key = asyncio.run(dbmod.create_user("bob"))
    yield client, {
        "alice": (alice, {"x-api-key": alice_key}),
        "bob": (bob, {"x-api-key": bob_key}),
    }
    asyncio.run(dbmod.close_db())


def _h(ctx, name):
    return ctx[name][1]


def _ts(delta_seconds=0):
    dt = datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def _local_start(delta_hours=1):
    return (datetime.now() + timedelta(hours=delta_hours)).strftime("%Y-%m-%dT%H:%M")


def _sync(client, headers, notes=None, tasks=None, events=None):
    body = {"changes": {"notes": notes or [], "tasks": tasks or [], "events": events or []}}
    r = client.post("/stores/sync/device", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_sync_push_pull_roundtrip(api):
    client, ctx = api
    h = _h(ctx, "alice")
    t0 = _ts()
    start = _local_start()
    res = _sync(client, h,
                notes=[{"uid": "note-1", "title": "Market", "content": "süt", "category": "ev",
                        "updated_at": t0}],
                tasks=[{"uid": "task-1", "summary": "Süt al", "due": "2027-01-05", "priority": 2,
                        "updated_at": t0}],
                events=[{"uid": "evt-1", "summary": "Dişçi", "start_time": start,
                         "updated_at": t0}])
    assert res["applied"] == 3 and res["rejected"] == []
    assert res["server_time"].endswith("Z")
    assert {n["uid"] for n in res["notes"]} == {"note-1"}
    assert res["notes"][0]["updated_at"] == t0
    assert res["tasks"][0]["priority"] == 2 and res["tasks"][0]["completed"] is False
    ev = res["events"][0]
    assert ev["summary"] == "Dişçi" and ev["start_time"] == start
    # Default end = +1h when omitted.
    assert ev["end_time"] == (datetime.strptime(start, "%Y-%m-%dT%H:%M")
                              + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")

    # Visible through the regular REST endpoints (web UI / MCP source of truth).
    notes = client.get("/stores/notes", headers=h).json()
    assert [n["uid"] for n in notes] == ["note-1"]
    tasks = client.get("/stores/tasks", headers=h).json()
    assert [t["uid"] for t in tasks] == ["task-1"]
    events = client.get("/stores/events?days_ahead=2", headers=h).json()
    assert any(e["uid"] == "evt-1" for e in events)

    # Newer write wins; equal/older writes are dropped.
    t1 = _ts(5)
    res = _sync(client, h, tasks=[{"uid": "task-1", "summary": "Süt ve ekmek al",
                                   "completed": True, "updated_at": t1}])
    assert res["applied"] == 1
    assert res["tasks"][0]["completed"] is True
    assert res["tasks"][0]["summary"] == "Süt ve ekmek al"
    older = _sync(client, h, tasks=[{"uid": "task-1", "summary": "eski", "updated_at": t0}])
    assert older["applied"] == 0
    assert older["tasks"][0]["summary"] == "Süt ve ekmek al"
    equal = _sync(client, h, tasks=[{"uid": "task-1", "summary": "eşit", "updated_at": t1}])
    assert equal["applied"] == 0


def test_rest_delete_emits_tombstone_and_blocks_older_resurrection(api):
    client, ctx = api
    h = _h(ctx, "alice")
    note = client.post("/stores/notes", headers=h,
                       json={"title": "Silinecek", "content": "x"}).json()
    uid = note["uid"]
    # Server-generated writes use canonical UTC timestamps.
    assert note["updated_at"].endswith("Z") and "T" in note["updated_at"]
    assert any(n["uid"] == uid for n in _sync(client, h)["notes"])

    assert client.delete(f"/stores/notes/{note['id']}", headers=h).status_code == 200
    snap = _sync(client, h)
    assert not any(n["uid"] == uid and not n["deleted"] for n in snap["notes"])
    tombs = [n for n in snap["notes"] if n["uid"] == uid]
    assert len(tombs) == 1 and tombs[0]["deleted"] is True and tombs[0]["updated_at"].endswith("Z")

    # A delayed old live push cannot resurrect the deleted note.
    old = _sync(client, h, notes=[{"uid": uid, "title": "zombi",
                                   "updated_at": _ts(-3600)}])
    assert old["applied"] == 0
    assert client.get("/stores/notes", headers=h).json() == []
    assert any(n["uid"] == uid and n["deleted"] for n in old["notes"])

    # A strictly newer live write does resurrect and clears the tombstone.
    tomb_ts = datetime.strptime(tombs[0]["updated_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(
        tzinfo=timezone.utc)
    newer = (tomb_ts + timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    res = _sync(client, h, notes=[{"uid": uid, "title": "geri geldi", "updated_at": newer}])
    assert res["applied"] == 1
    assert [n["title"] for n in client.get("/stores/notes", headers=h).json()] == ["geri geldi"]
    snap2 = _sync(client, h)
    assert [n for n in snap2["notes"] if n["uid"] == uid][0]["deleted"] is False


def test_device_delete_tombstone_propagates_and_is_owner_scoped(api):
    client, ctx = api
    ha, hb = _h(ctx, "alice"), _h(ctx, "bob")
    t0 = _ts()
    _sync(client, ha,
          tasks=[{"uid": "shared-uid", "summary": "A görevi", "updated_at": t0}],
          events=[{"uid": "shared-evt", "summary": "A etkinliği",
                   "start_time": _local_start(), "updated_at": t0}])
    # Bob sees nothing of Alice's.
    bob_snap = _sync(client, hb)
    assert bob_snap["notes"] == [] and bob_snap["tasks"] == [] and bob_snap["events"] == []

    # Alice's device deletion removes the row and leaves a tombstone.
    res = _sync(client, ha,
                tasks=[{"uid": "shared-uid", "deleted": True, "updated_at": _ts(20)}])
    assert res["applied"] == 1
    assert client.get("/stores/tasks?show_completed=true", headers=ha).json() == []
    tomb = [t for t in res["tasks"] if t["uid"] == "shared-uid"]
    assert len(tomb) == 1 and tomb[0]["deleted"] is True
    # The tombstone is not leaked to Bob.
    assert _sync(client, hb)["tasks"] == []

    # Bob guessing Alice's uids only writes inside Bob's own namespace.
    _sync(client, hb,
          events=[{"uid": "shared-evt", "deleted": True, "updated_at": _ts(30)}])
    assert len(client.get("/stores/events?days_ahead=2", headers=ha).json()) == 1


def test_device_sync_validates_items_and_keeps_valid_ones(api):
    client, ctx = api
    h = _h(ctx, "alice")
    ts = _ts()
    start = _local_start()
    res = _sync(client, h,
                notes=[
                    {"uid": "ok-note", "title": "geçerli", "updated_at": ts},
                    {"uid": "no-title", "title": "   ", "updated_at": ts},
                    {"uid": "../../etc", "title": "kötü uid", "updated_at": ts},
                    {"uid": "bad-ts", "title": "x", "updated_at": "yarın"},
                ],
                tasks=[
                    {"uid": "ok-task", "summary": "geçerli", "updated_at": ts},
                    {"uid": "bad-prio", "summary": "x", "priority": 99, "updated_at": ts},
                    {"uid": "str-prio", "summary": "x", "priority": "yüksek", "updated_at": ts},
                    {"uid": "bool-prio", "summary": "x", "priority": True, "updated_at": ts},
                ],
                events=[
                    {"uid": "ok-evt", "summary": "geçerli", "start_time": start,
                     "updated_at": ts},
                    {"uid": "bad-rule", "summary": "x", "start_time": start,
                     "rrule": "FREQ=DAILY;X=1", "updated_at": ts},
                    {"uid": "bad-range", "summary": "x", "start_time": start,
                     "end_time": _local_start(0), "updated_at": ts},
                    {"uid": "no-start", "summary": "x", "updated_at": ts},
                ])
    assert res["applied"] == 3
    rejected = {(r["kind"], r["uid"]) for r in res["rejected"]}
    assert rejected == {
        ("note", "no-title"), ("note", "../../etc"), ("note", "bad-ts"),
        ("task", "bad-prio"), ("task", "str-prio"), ("task", "bool-prio"),
        ("event", "bad-rule"), ("event", "bad-range"), ("event", "no-start"),
    }
    assert [n["uid"] for n in res["notes"]] == ["ok-note"]
    assert [t["uid"] for t in res["tasks"]] == ["ok-task"]
    assert [e["uid"] for e in res["events"]] == ["ok-evt"]


def test_device_sync_all_day_event_normalized(api):
    client, ctx = api
    h = _h(ctx, "alice")
    day = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    res = _sync(client, h, events=[{
        "uid": "allday", "summary": "Tatil", "start_time": day, "all_day": True,
        "updated_at": _ts(),
    }])
    assert res["applied"] == 1
    ev = res["events"][0]
    assert ev["all_day"] is True and ev["start_time"] == day and ev["end_time"] > day


def test_device_sync_requires_auth(api):
    client, _ = api
    r = client.post("/stores/sync/device", json={"changes": {"notes": []}})
    assert r.status_code == 401
