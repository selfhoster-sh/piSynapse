"""Session pin/rename menu (sidebar redesign, 2026-12-18).

Backend half: PATCH /chat/sessions/{id} accepts `pinned` alongside `name`,
pinning is owner-scoped, and the session list orders pinned rows first.
"""
import asyncio
import types

import pytest

import db as dbmod
import routers.chat as rc


@pytest.fixture
def own_db(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "pin.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    yield dbmod
    asyncio.run(dbmod.close_db())


def _req(uid="u1"):
    return types.SimpleNamespace(state=types.SimpleNamespace(user_id=uid, is_admin=False))


def _run(coro):
    return asyncio.run(coro)


def _session(sid, uid="u1", name=None):
    async def _go():
        db = await dbmod.get_db()
        await db.execute(
            "INSERT INTO sessions (id, name, created_at, last_active, user_id) "
            "VALUES (?, ?, datetime('now'), datetime('now'), ?)",
            (sid, name or sid, uid),
        )
        await db.commit()
    _run(_go())


def test_patch_pinned_toggles_flag(own_db):
    _session("s1")
    assert _run(rc.rename_session("s1", rc.RenameRequest(pinned=True), _req()))["ok"] is True
    rows = {s["session_id"]: s for s in _run(rc.list_sessions(_req()))["sessions"]}
    assert rows["s1"]["pinned"] == 1

    _run(rc.rename_session("s1", rc.RenameRequest(pinned=False), _req()))
    rows = {s["session_id"]: s for s in _run(rc.list_sessions(_req()))["sessions"]}
    assert rows["s1"]["pinned"] == 0


def test_patch_name_only_keeps_pin(own_db):
    _session("s1")
    _run(rc.rename_session("s1", rc.RenameRequest(pinned=True), _req()))
    _run(rc.rename_session("s1", rc.RenameRequest(name="Yeni ad"), _req()))
    rows = {s["session_id"]: s for s in _run(rc.list_sessions(_req()))["sessions"]}
    assert rows["s1"]["name"] == "Yeni ad"
    assert rows["s1"]["pinned"] == 1


def test_pinned_sessions_sort_first(own_db):
    _session("old")
    _session("new")
    # make "new" the most recent, then pin the older one
    async def _bump():
        db = await dbmod.get_db()
        await db.execute("UPDATE sessions SET last_active = datetime('now','+1 hour') WHERE id='new'")
        await db.commit()
    _run(_bump())
    _run(rc.rename_session("old", rc.RenameRequest(pinned=True), _req()))
    ids = [s["session_id"] for s in _run(rc.list_sessions(_req()))["sessions"]]
    assert ids[0] == "old"


def test_pin_is_owner_scoped(own_db):
    _session("s1", uid="alice")
    _run(rc.rename_session("s1", rc.RenameRequest(pinned=True), _req("bob")))
    rows = {s["session_id"]: s for s in _run(rc.list_sessions(_req("alice")))["sessions"]}
    assert rows["s1"]["pinned"] == 0


def test_pinned_migration_on_old_db(tmp_path, monkeypatch):
    """A pre-pin database gains sessions.pinned via the append-only MIGRATIONS list."""
    import aiosqlite

    path = str(tmp_path / "old.db")

    async def build_old():
        con = await aiosqlite.connect(path)
        await con.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, created_at DATETIME, "
            "last_active DATETIME, name TEXT, summary TEXT, summarized_until INTEGER DEFAULT 0, "
            "user_id TEXT DEFAULT 'default')"
        )
        _idx = next(i for i, (tb, c, _d) in enumerate(dbmod.MIGRATIONS)
                    if (tb, c) == ("sessions", "pinned"))
        await con.execute(f"PRAGMA user_version = {_idx}")
        await con.commit()
        await con.close()

    _run(build_old())
    monkeypatch.setattr(dbmod, "DB_PATH", path)
    _run(dbmod.close_db())
    _run(dbmod.init_db())

    async def _cols():
        db = await dbmod.get_db()
        cur = await db.execute("PRAGMA table_info(sessions)")
        return {r[1] for r in await cur.fetchall()}

    assert "pinned" in _run(_cols())
    _run(dbmod.close_db())
