"""Local-first tasks store (Phase 2, 2026-12-19).

Tasks live in our own DB with an opaque stable uid, behind the same
tool-facing interface the Nextcloud Tasks client had.
"""
import asyncio

import pytest

import db as dbmod
import local_tasks as lt


@pytest.fixture
def own_db(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "tasks.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    yield dbmod
    asyncio.run(dbmod.close_db())


def _run(c):
    return asyncio.run(c)


def test_create_list_complete_delete(own_db):
    txt, uid = _run(lt.create_task("Süt al", due="2026-12-20", priority=2, user_id="u1"))
    assert txt.startswith("OK") and uid
    raw, items = _run(lt.list_tasks(user_id="u1"))
    assert "Süt al" in raw and items[0]["uid"] == uid
    assert "Due: 2026-12-20" in raw
    assert _run(lt.complete_task(uid, user_id="u1")) == "OK Task completed."
    _raw, pending = _run(lt.list_tasks(user_id="u1"))
    assert pending == []
    _raw2, done = _run(lt.list_tasks(show_completed=True, user_id="u1"))
    assert len(done) == 1 and done[0]["completed"]
    assert _run(lt.delete_task(uid, user_id="u1")) == "OK Task deleted."
    assert _run(lt.delete_task(uid, user_id="u1")) == "NOOP: Task not found."


def test_uid_prefix_resolution(own_db):
    _txt, uid = _run(lt.create_task("Uzun kimlik", user_id="u1"))
    assert _run(lt.complete_task(uid[:8], user_id="u1")) == "OK Task completed."


def test_owner_isolation(own_db):
    _txt, uid = _run(lt.create_task("Gizli görev", user_id="alice"))
    assert _run(lt.complete_task(uid, user_id="bob")) == "NOOP: Task not found."
    assert _run(lt.delete_task(uid, user_id="bob")) == "NOOP: Task not found."
    _raw, items = _run(lt.list_tasks(show_completed=True, user_id="bob"))
    assert items == []
    assert _run(dbmod.get_local_task(uid, "alice"))["summary"] == "Gizli görev"


def test_search(own_db):
    _run(lt.create_task("Fatura öde", notes="elektrik", user_id="u1"))
    _run(lt.create_task("Alışveriş", user_id="u1"))
    _raw, items = _run(lt.search_tasks("elektrik", user_id="u1"))
    assert len(items) == 1 and items[0]["summary"] == "Fatura öde"
    raw2, items2 = _run(lt.search_tasks("yok-böyle", user_id="u1"))
    assert items2 == [] and "not found" in raw2


def test_dispatcher_uses_local_store(own_db):
    from tools.dispatcher import _run_tasks_tool

    txt, uid = _run(_run_tasks_tool("create_task", {"summary": "Yerel görev"}, user_id="u1"))
    assert txt.startswith("OK") and uid
    raw, _items = _run(_run_tasks_tool("list_tasks", {}, user_id="u1"))
    assert "Yerel görev" in raw
    raw2, _ = _run(_run_tasks_tool("list_tasks", {}, user_id="u2"))
    assert "No pending tasks." in raw2
