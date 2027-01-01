"""REST API for the local stores (/stores): notes, tasks and events.

Every endpoint is owner-scoped through the authenticated caller; the DB
layer stays the only place that runs SQL. Cross-user access must look like
a missing row (404 / empty list), never like a permission leak.
"""

import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import db as dbmod
import main as mainmod
from routers.local_stores import router as stores_router


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "stores.db"))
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


# ── Notes ───────────────────────────────────────────────────────────────────

def test_notes_crud(api):
    client, ctx = api
    h = _h(ctx, "alice")

    created = client.post("/stores/notes", headers=h,
                          json={"title": "Groceries", "content": "milk", "category": "home"})
    assert created.status_code == 201, created.text
    note = created.json()
    nid = note["id"]
    assert note["title"] == "Groceries" and note["user_id"] == ctx["alice"][0]["id"]

    listed = client.get("/stores/notes", headers=h)
    assert listed.status_code == 200
    assert [n["id"] for n in listed.json()] == [nid]

    patched = client.patch(f"/stores/notes/{nid}", headers=h,
                           json={"title": "Market", "content": "bread"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["title"] == "Market" and patched.json()["content"] == "bread"

    deleted = client.delete(f"/stores/notes/{nid}", headers=h)
    assert deleted.status_code == 200 and deleted.json() == {"deleted": True, "id": nid}
    assert client.get("/stores/notes", headers=h).json() == []
    assert client.patch(f"/stores/notes/{nid}", headers=h, json={"title": "x"}).status_code == 404


# ── Tasks ───────────────────────────────────────────────────────────────────

def test_tasks_crud(api):
    client, ctx = api
    h = _h(ctx, "alice")

    created = client.post("/stores/tasks", headers=h,
                          json={"summary": "Buy milk", "due": "2026-12-20", "priority": 2})
    assert created.status_code == 201, created.text
    task = created.json()
    uid = task["uid"]
    assert task["summary"] == "Buy milk" and task["completed"] is False

    assert [t["uid"] for t in client.get("/stores/tasks", headers=h).json()] == [uid]

    done = client.patch(f"/stores/tasks/{uid}", headers=h, json={"completed": True})
    assert done.status_code == 200 and done.json()["completed"] is True
    assert client.get("/stores/tasks", headers=h).json() == []
    assert len(client.get("/stores/tasks?show_completed=true", headers=h).json()) == 1

    edited = client.patch(f"/stores/tasks/{uid}", headers=h,
                          json={"summary": "Buy bread", "priority": 1})
    assert edited.json()["summary"] == "Buy bread" and edited.json()["priority"] == 1

    deleted = client.delete(f"/stores/tasks/{uid}", headers=h)
    assert deleted.status_code == 200 and deleted.json() == {"deleted": True, "uid": uid}
    assert client.patch(f"/stores/tasks/{uid}", headers=h, json={"summary": "x"}).status_code == 404
    assert client.delete(f"/stores/tasks/{uid}", headers=h).status_code == 404


# ── Events ─────────────────────────────────────────────────────────────────

def test_events_crud(api):
    client, ctx = api
    h = _h(ctx, "alice")
    start = (datetime.now() + timedelta(hours=1)).replace(second=0, microsecond=0)
    end = start + timedelta(hours=1)

    created = client.post("/stores/events", headers=h, json={
        "summary": "Dentist",
        "start_time": start.isoformat(timespec="minutes"),
        "end_time": end.isoformat(timespec="minutes"),
    })
    assert created.status_code == 201, created.text
    event = created.json()
    uid = event["uid"]
    assert event["summary"] == "Dentist" and event["rrule"] == ""

    listed = client.get("/stores/events?days_ahead=7", headers=h)
    assert listed.status_code == 200
    assert [e["uid"] for e in listed.json()] == [uid]

    patched = client.patch(f"/stores/events/{uid}", headers=h,
                           json={"summary": "Dentist checkup", "rrule": "FREQ=WEEKLY;COUNT=2"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["summary"] == "Dentist checkup"
    assert patched.json()["rrule"] == "FREQ=WEEKLY;COUNT=2"

    deleted = client.delete(f"/stores/events/{uid}", headers=h)
    assert deleted.status_code == 200 and deleted.json() == {"deleted": True, "uid": uid}
    assert client.get("/stores/events?days_ahead=7", headers=h).json() == []
    assert client.patch(f"/stores/events/{uid}", headers=h, json={"summary": "x"}).status_code == 404


# ── Cross-user isolation ───────────────────────────────────────────────────

def test_cross_user_isolation(api):
    client, ctx = api
    a, b = _h(ctx, "alice"), _h(ctx, "bob")
    start = (datetime.now() + timedelta(hours=1)).replace(second=0, microsecond=0)

    nid = client.post("/stores/notes", headers=a, json={"title": "Secret note"}).json()["id"]
    tuid = client.post("/stores/tasks", headers=a, json={"summary": "Secret task"}).json()["uid"]
    euid = client.post("/stores/events", headers=a, json={
        "summary": "Secret event", "start_time": start.isoformat(timespec="minutes"),
    }).json()["uid"]

    assert client.get("/stores/notes", headers=b).json() == []
    assert client.get("/stores/tasks?show_completed=true", headers=b).json() == []
    assert client.get("/stores/events?days_ahead=30", headers=b).json() == []

    assert client.patch(f"/stores/notes/{nid}", headers=b, json={"title": "x"}).status_code == 404
    assert client.delete(f"/stores/notes/{nid}", headers=b).status_code == 404
    assert client.patch(f"/stores/tasks/{tuid}", headers=b, json={"summary": "x"}).status_code == 404
    assert client.delete(f"/stores/tasks/{tuid}", headers=b).status_code == 404
    assert client.patch(f"/stores/events/{euid}", headers=b, json={"summary": "x"}).status_code == 404
    assert client.delete(f"/stores/events/{euid}", headers=b).status_code == 404

    # Alice's rows are untouched.
    assert len(client.get("/stores/notes", headers=a).json()) == 1
    assert len(client.get("/stores/tasks", headers=a).json()) == 1
    assert len(client.get("/stores/events?days_ahead=30", headers=a).json()) == 1


# ── Validation / auth ──────────────────────────────────────────────────────

def test_validation_errors(api):
    client, ctx = api
    h = _h(ctx, "alice")

    assert client.post("/stores/notes", headers=h, json={}).status_code == 422
    assert client.post("/stores/notes", headers=h, json={"title": "x" * 201}).status_code == 422
    assert client.post("/stores/tasks", headers=h, json={"summary": ""}).status_code == 422
    assert client.post("/stores/tasks", headers=h,
                       json={"summary": "ok", "priority": 99}).status_code == 422
    assert client.post("/stores/events", headers=h, json={"summary": "ok"}).status_code == 422
    assert client.post("/stores/events", headers=h,
                       json={"summary": "ok", "start_time": "not-a-date"}).status_code == 400
    assert client.post("/stores/events", headers=h, json={
        "summary": "ok", "start_time": "2026-12-20T10:00", "rrule": "FREQ=HOURLY",
    }).status_code == 400
    assert client.get("/stores/events?days_ahead=0", headers=h).status_code == 422
    assert client.get("/stores/events?days_ahead=999", headers=h).status_code == 422


def test_requires_authentication(api):
    client, _ctx = api
    assert client.get("/stores/notes").status_code == 401
    assert client.post("/stores/tasks", json={"summary": "x"}).status_code == 401
    assert client.get("/stores/events").status_code == 401
    assert client.post("/stores/sync").status_code == 401
    assert client.get("/stores/sync/status").status_code == 401


# ── CalDAV sync ───────────────────────────────────────────────────────────

def test_sync_status_and_now_without_an_account(api):
    client, ctx = api
    h = _h(ctx, "alice")

    status = client.get("/stores/sync/status", headers=h)
    assert status.status_code == 200
    assert status.json() == {"accounts": [], "conflicts": 0}

    # No CalDAV credential/account: nothing to sync, and no error either.
    now = client.post("/stores/sync", headers=h)
    assert now.status_code == 200
    assert now.json()["results"] == [] and now.json()["accounts"] == []


def test_sync_status_is_owner_scoped(api):
    client, ctx = api
    alice_id = ctx["alice"][0]["id"]

    async def seed():
        await dbmod.ensure_sync_account(alice_id, "https://cal.example/dav/", "alice")

    asyncio.run(seed())
    assert len(client.get("/stores/sync/status", headers=_h(ctx, "alice")).json()["accounts"]) == 1
    assert client.get("/stores/sync/status", headers=_h(ctx, "bob")).json()["accounts"] == []


def test_event_duration_minutes_is_honoured(api):
    client, ctx = api
    h = _h(ctx, "alice")
    day = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
    created = client.post("/stores/events", headers=h, json={
        "summary": "Kısa toplantı", "start_time": f"{day}T10:00:00",
        "duration_minutes": 30,
    })
    assert created.status_code == 201, created.text
    ev = created.json()
    assert ev["start_time"] == f"{day}T10:00" and ev["end_time"] == f"{day}T10:30"
    uid = ev["uid"]
    patched = client.patch(f"/stores/events/{uid}", headers=h,
                           json={"duration_minutes": 120})
    assert patched.status_code == 200, patched.text
    assert patched.json()["start_time"] == f"{day}T10:00"
    assert patched.json()["end_time"] == f"{day}T12:00"
