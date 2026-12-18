"""Local-first notes store (Phase 1, 2026-12-19).

Notes live in our own DB, owner-scoped, behind the same tool-facing
interface the Nextcloud client had (docs/local-stores-caldav-sync.md).
"""
import asyncio

import pytest

import db as dbmod
import local_notes as ln


@pytest.fixture
def own_db(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "notes.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    yield dbmod
    asyncio.run(dbmod.close_db())


def _run(c):
    return asyncio.run(c)


def test_create_list_read_update_delete(own_db):
    txt, nid = _run(ln.create_note("Alışveriş", "süt, ekmek", "günlük", user_id="u1"))
    assert txt.startswith("OK") and nid
    raw, items = _run(ln.list_notes(user_id="u1"))
    assert "Alışveriş" in raw and items[0]["id"] == nid
    got = _run(ln.get_note(nid, user_id="u1"))
    assert "süt, ekmek" in got
    assert _run(ln.update_note(nid, title="Market", user_id="u1")) == "OK Note updated."
    assert "Market" in _run(ln.get_note(nid, user_id="u1"))
    assert _run(ln.delete_note(nid, user_id="u1")) == "OK Note deleted."
    assert _run(ln.get_note(nid, user_id="u1")) == "Note not found."


def test_owner_isolation(own_db):
    _, nid = _run(ln.create_note("Gizli", "sadece alice", user_id="alice"))
    assert _run(ln.get_note(nid, user_id="bob")) == "Note not found."
    assert _run(ln.update_note(nid, title="hack", user_id="bob")) == "NOOP: Note not found."
    assert _run(ln.delete_note(nid, user_id="bob")) == "NOOP: Note not found."
    _raw, items = _run(ln.list_notes(user_id="bob"))
    assert items == []
    assert "alice" == _run(dbmod.get_local_note(nid, "alice"))["user_id"]


def test_search(own_db):
    _run(ln.create_note("Toplantı notları", "yarın 10:00 toplantı", user_id="u1"))
    _run(ln.create_note("Alışveriş", "süt", user_id="u1"))
    _raw, items = _run(ln.search_notes("toplantı", user_id="u1"))
    assert len(items) == 1 and items[0]["title"] == "Toplantı notları"
    raw2, items2 = _run(ln.search_notes("yok-böyle-bir-şey", user_id="u1"))
    assert items2 == [] and "not found" in raw2
    # LIKE wildcards in the query are literal
    _raw3, items3 = _run(ln.search_notes("%", user_id="u1"))
    assert items3 == []


def test_dispatcher_uses_local_store(own_db):
    from tools.dispatcher import _run_notes_tool

    txt, nid = _run(_run_notes_tool("create_note", {"title": "Pi notu", "content": "içerik"}, user_id="u1"))
    assert txt.startswith("OK") and nid
    raw, _items = _run(_run_notes_tool("list_notes", {}, user_id="u1"))
    assert "Pi notu" in raw
    raw2, _ = _run(_run_notes_tool("list_notes", {}, user_id="u2"))
    assert "No notes found." in raw2
