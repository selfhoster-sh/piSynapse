"""Embedded sync adapter (2026-12-20): local stores <-> Radicale storage dir.

The phone talks HTTP to the embedded server; piSynapse syncs straight on the
collection directory (no credentials, no HTTP hop).
"""
import asyncio
from datetime import datetime

import pytest

import caldav_embed
import db as dbmod


@pytest.fixture
def own_db(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "sync.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    yield tmp_path
    asyncio.run(dbmod.close_db())


def _run(c):
    return asyncio.run(c)


def test_embedded_dir_roundtrip(own_db, monkeypatch):
    monkeypatch.setattr(caldav_embed, "data_dir", lambda: own_db / "caldav")
    from sync_engine import ensure_embedded_accounts, sync_user

    user, _key = _run(dbmod.create_user("alice"))
    uid = user["id"]
    assert _run(ensure_embedded_accounts()) >= 1
    coll = own_db / "caldav" / "collection" / "collection-root" / "alice" / "pisynapse"

    # local -> storage dir
    _run(dbmod.create_local_event(uid, "Yerel etkinlik", "2026-12-21T10:00", "2026-12-21T11:00"))
    res = _run(sync_user(uid))
    assert res and res[0]["ok"], res
    files = list(coll.glob("*.ics"))
    assert files and any("Yerel etkinlik" in f.read_text(encoding="utf-8") for f in files)

    # storage dir (phone write) -> local
    (coll / "remote-1.ics").write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:remote-1\r\n"
        "DTSTAMP:20261220T100000Z\r\nDTSTART:20261222T090000\r\nDTEND:20261222T100000\r\n"
        "SUMMARY:Uzak etkinlik\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n", encoding="utf-8")
    _run(sync_user(uid))
    titles = {e["summary"] for e in _run(dbmod.list_local_events(uid, datetime(2026, 12, 1), datetime(2027, 1, 1)))}
    assert "Uzak etkinlik" in titles

    # local delete -> remote file removed
    local = next(e for e in _run(dbmod.list_local_events(uid, datetime(2026, 12, 1), datetime(2027, 1, 1)))
                 if e["summary"] == "Yerel etkinlik")
    assert _run(dbmod.delete_local_event(local["uid"], uid))
    _run(sync_user(uid))
    assert not any("Yerel etkinlik" in f.read_text(encoding="utf-8") for f in coll.glob("*.ics"))


def test_dir_signature_detects_phone_writes(tmp_path):
    from sync_engine import _dir_signature

    assert _dir_signature(tmp_path) == ()
    f = tmp_path / "a.ics"
    f.write_text("x", encoding="utf-8")
    first = _dir_signature(tmp_path)
    assert first
    f.write_text("xy", encoding="utf-8")
    assert _dir_signature(tmp_path) != first


def test_embedded_notes_journal_roundtrip(own_db, monkeypatch):
    monkeypatch.setattr(caldav_embed, "data_dir", lambda: own_db / "caldav")
    from sync_engine import ensure_embedded_accounts, sync_user

    user, _key = _run(dbmod.create_user("bob"))
    uid = user["id"]
    _run(ensure_embedded_accounts())
    _run(dbmod.create_local_note(uid, "Not başlık", "içerik"))
    _run(sync_user(uid))
    ndir = own_db / "caldav" / "collection" / "collection-root" / "bob" / "pisynapse-notes"
    files = list(ndir.glob("*.ics"))
    assert files and any("VJOURNAL" in f.read_text(encoding="utf-8") and "içerik" in f.read_text(encoding="utf-8") for f in files)

    (ndir / "j1.ics").write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VJOURNAL\r\nUID:j1\r\n"
        "DTSTAMP:20261220T120000Z\r\nSUMMARY:Telefon notu\r\nDESCRIPTION:uzaktan\r\n"
        "END:VJOURNAL\r\nEND:VCALENDAR\r\n", encoding="utf-8")
    _run(sync_user(uid))
    titles = {n["title"] for n in _run(dbmod.list_local_notes(uid))}
    assert "Telefon notu" in titles
