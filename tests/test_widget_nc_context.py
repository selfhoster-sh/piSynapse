"""Calendar widget user scoping (local-first store).

`/widget/calendar` used to read the CALLER's Nextcloud through
`bind_nc_context`; it now reads the caller's rows from the local calendar
store. `utils.bind_nc_context` survives as the ONE binder for the remaining
Nextcloud-backed tools (the dispatcher), so its unit contract is still
covered here.
"""
import asyncio
import os
import re
from datetime import date, datetime, time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import main as mainmod

ROOT = os.path.join(os.path.dirname(__file__), "..")


@pytest.fixture
def widget_app(tmp_path, monkeypatch):
    import db as dbmod

    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "w.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    alice, alice_key = asyncio.run(dbmod.create_user("alice"))
    admin, admin_key = asyncio.run(dbmod.create_user("patron", is_admin=True))
    carol, carol_key = asyncio.run(dbmod.create_user("carol"))

    start = datetime.combine(date.today(), time(9, 0)).isoformat(timespec="minutes")
    end = datetime.combine(date.today(), time(10, 0)).isoformat(timespec="minutes")
    asyncio.run(dbmod.create_local_event(alice["id"], "Alice event", start, end))
    asyncio.run(dbmod.create_local_event(carol["id"], "Carol event", start, end))

    app = FastAPI()
    app.middleware("http")(mainmod.trusted_host_middleware)
    app.middleware("http")(mainmod.security_middleware)
    from routers.widgets import router as widgets_router

    app.include_router(widgets_router)

    client = TestClient(app, base_url="http://localhost")
    yield {"client": client,
           "keys": {"alice": alice_key, "admin": admin_key, "carol": carol_key}}
    asyncio.run(dbmod.close_db())


def _titles(response):
    return [e["title"] for e in response.json()["events"]]


def test_widget_returns_callers_events(widget_app):
    r = widget_app["client"].get("/widget/calendar", headers={"x-api-key": widget_app["keys"]["alice"]})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert _titles(r) == ["Alice event"]


def test_widget_is_owner_scoped(widget_app):
    r = widget_app["client"].get("/widget/calendar", headers={"x-api-key": widget_app["keys"]["carol"]})
    assert r.status_code == 200
    assert _titles(r) == ["Carol event"]


def test_widget_without_events_is_empty(widget_app):
    r = widget_app["client"].get("/widget/calendar", headers={"x-api-key": widget_app["keys"]["admin"]})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "events": []}


def test_widget_requires_auth(widget_app):
    r = widget_app["client"].get("/widget/calendar")
    assert r.status_code == 401


def test_dispatcher_uses_shared_binder_no_inline_drift():
    """The binder must stay in ONE place — no re-inlined copies."""
    src = open(os.path.join(ROOT, "tools/dispatcher.py"), encoding="utf-8").read()
    assert "bind_nc_context" in src
    # The old inline pattern must not come back next to the helper.
    assert not re.search(r"NC_CREDS\.set\(", src), "dispatcher must not set NC_CREDS inline — use bind_nc_context"
    assert not re.search(r"NC_SHARED_OK\.set\(", src)

    widgets_src = open(os.path.join(ROOT, "routers/widgets.py"), encoding="utf-8").read()
    assert "local_calendar" in widgets_src
    assert "calendar_ops" not in widgets_src


def test_bind_nc_context_unit(monkeypatch):
    import db as dbmod
    import utils

    async def _creds(uid, provider):
        return {"url": "https://u.example", "user": uid, "password": "p"} if uid == "u1" else None

    async def _get_user(uid):
        return {"id": uid, "is_admin": uid == "u9"} if uid else None

    monkeypatch.setattr(dbmod, "get_credential", _creds)
    monkeypatch.setattr(dbmod, "get_user", _get_user)

    async def _scenario():
        # ContextVar sets live in the TASK's context copy — assertions must
        # read from inside the same task (the docstring contract).
        await utils.bind_nc_context("u1")
        r1 = (utils.NC_CREDS.get(), utils.NC_SHARED_OK.get())
        await utils.bind_nc_context("u9")
        r2 = (utils.NC_CREDS.get(), utils.NC_SHARED_OK.get())
        await utils.bind_nc_context(None)
        r3 = (utils.NC_CREDS.get(), utils.NC_SHARED_OK.get())
        return r1, r2, r3

    r1, r2, r3 = asyncio.run(_scenario())
    assert r1[0]["user"] == "u1" and r1[1] is False      # own creds, no shared
    assert r2[0] is None and r2[1] is True               # admin → shared ok
    assert r3[0] is None and r3[1] is False              # anonymous → deny
