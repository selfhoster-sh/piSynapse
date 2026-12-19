"""Tests for ID-based backend verification (tool_verification.py).

Covers every tool in VERIFY_SCOPE — the create trio (create_task,
create_calendar_event, save_memory) and the D-2 extensions (notes trio,
complete_task, delete_task, update/delete_calendar_event):
- success/failure mapping to the five verification_status values
- deleted entities verify by ABSENCE (inverted confirmation)
- duplicate summary/content DISCRIMINATION: verification must be driven by
  the structured entity_id (UID/rowid), NOT by matching the human-readable
  summary/content — two identical creates must verify independently.
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from tool_verification import _verify


class TestScopeAndFailure:
    async def test_non_scope_tool_is_not_verified(self):
        assert await _verify("list_tasks", {}, "OK", True, None) is None
        assert await _verify("send_email", {}, "OK", True, None) is None

    async def test_failed_tool_call_is_not_verified(self):
        assert await _verify("create_task", {}, "ERROR: failed", False, "uid-x") is None
        assert await _verify("save_memory", {}, "ERROR: failed", False, 3) is None

    async def test_failure_without_entity_id_stays_none(self):
        assert await _verify("create_calendar_event", {}, "ERROR: failed", False, None) is None


class TestCreateTask:
    async def test_verified_by_uid(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t1", "summary": "Buy milk"}]))):
            status = await _verify("create_task", {"summary": "Buy milk"}, "OK Task created.", True, "t1")
        assert status == "verified"

    async def test_uid_miss_reports_failed(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "OTHER", "summary": "x"}]))):
            status = await _verify("create_task", {"summary": "Buy milk"}, "OK Task created.", True, "t1")
        assert status == "verification_failed"

    async def test_duplicate_summary_discriminates_by_uid(self):
        # Two creates with the IDENTICAL summary must verify independently:
        # A's uid exists, B's does not. Summary-based matching would wrongly
        # mark both verified — ID-based verification must tell them apart.
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "A", "summary": "Meet"}]))):
            status_a = await _verify("create_task", {"summary": "Meet"}, "OK", True, "A")
            status_b = await _verify("create_task", {"summary": "Meet"}, "OK", True, "B")
        assert status_a == "verified"
        assert status_b == "verification_failed"

    async def test_fallback_content_match_when_uid_missing(self):
        with patch("nextcloud_tasks.search_tasks", new=AsyncMock(return_value=("", [{"uid": "t1", "summary": "Buy milk"}]))):
            status = await _verify("create_task", {"summary": "Buy milk"}, "OK", True, None)
        assert status == "verified_by_fallback"

    async def test_fallback_miss_is_unverified(self):
        with patch("nextcloud_tasks.search_tasks", new=AsyncMock(return_value=("Nothing found.", []))):
            status = await _verify("create_task", {"summary": "Ghost task"}, "OK", True, None)
        assert status == "unverified"

    async def test_fallback_skipped_when_uid_present_but_missing(self):
        # Even if the summary would match, missing UID must NOT fall back.
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "A", "summary": "Meet"}]))), \
             patch("nextcloud_tasks.search_tasks", new=AsyncMock(return_value=("", [{"uid": "A", "summary": "Meet"}]))):
            status = await _verify("create_task", {"summary": "Meet"}, "OK", True, "MISSING")
        assert status == "verification_failed"


class TestCreateCalendarEvent:
    async def test_verified_by_uid(self):
        with patch("db.get_local_event", new=AsyncMock(return_value={"uid": "ev-1", "summary": "Dentist"})):
            status = await _verify("create_calendar_event", {"summary": "Dentist", "start_time": _DT}, "OK", True, "ev-1")
        assert status == "verified"

    async def test_uid_miss_reports_failed(self):
        with patch("db.get_local_event", new=AsyncMock(return_value=None)), \
             patch("calendar_ops.list_events", return_value=("", [{"uid": "OTHER", "summary": "Dentist"}])):
            status = await _verify("create_calendar_event", {"summary": "Dentist", "start_time": _DT}, "OK", True, "ev-1")
        assert status == "verification_failed"

    async def test_duplicate_summary_discriminates_by_uid(self):
        async def _only_a(uid, owner):
            return {"uid": uid, "summary": "Meet"} if uid == "A" else None

        with patch("db.get_local_event", new=AsyncMock(side_effect=_only_a)), \
             patch("calendar_ops.list_events", return_value=("", [{"uid": "A", "summary": "Meet"}])):
            status_a = await _verify("create_calendar_event", {"summary": "Meet", "start_time": _DT}, "OK", True, "A")
            status_b = await _verify("create_calendar_event", {"summary": "Meet", "start_time": _DT}, "OK", True, "B")
        assert status_a == "verified"
        assert status_b == "verification_failed"

    async def test_fallback_summary_match_when_uid_missing(self):
        with patch("local_calendar.list_events", new=AsyncMock(return_value=("", [{"uid": "ev-1", "summary": "Dentist"}]))):
            status = await _verify("create_calendar_event", {"summary": "Dentist", "start_time": _DT}, "OK", True, None)
        assert status == "verified_by_fallback"

    async def test_fallback_miss_is_unverified(self):
        with patch("local_calendar.list_events", new=AsyncMock(return_value=("No events.", []))), \
             patch("calendar_ops.list_events", return_value=("No events.", [])):
            status = await _verify("create_calendar_event", {"summary": "Dentist", "start_time": _DT}, "OK", True, None)
        assert status == "unverified"

    async def test_owner_id_is_passed_to_local_store(self):
        with patch("db.get_local_event", new=AsyncMock(return_value=None)) as mock_get, \
             patch("calendar_ops.list_events", return_value=("ERROR: no remote", [])):
            await _verify("create_calendar_event", {"summary": "Dentist"}, "OK", True, "ev-1", "alice")
        mock_get.assert_awaited_once_with("ev-1", "alice")


@pytest.fixture
def mem_db(tmp_path, monkeypatch):
    import db as dbmod
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "verify.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    yield dbmod
    asyncio.run(dbmod.close_db())


class TestSaveMemory:
    async def _seed(self, mem_db, content, mem_id=7):
        db = await mem_db.get_db()
        await db.execute(
            "INSERT INTO memories (id, user_id, content, category, importance) VALUES (?, ?, ?, ?, ?)",
            (mem_id, "default", content, "general", 5),
        )
        await db.commit()

    async def test_verified_by_rowid(self, mem_db):
        await self._seed(mem_db, "Kullanıcı Python sever")
        status = await _verify("save_memory", {"content": "Kullanıcı Python sever"}, "Memory saved.", True, 7)
        assert status == "verified"

    async def test_rowid_miss_reports_failed(self, mem_db):
        await self._seed(mem_db, "Kullanıcı Python sever")
        status = await _verify("save_memory", {"content": "Kullanıcı Python sever"}, "Memory saved.", True, 999)
        assert status == "verification_failed"

    async def test_duplicate_content_discriminates_by_rowid(self, mem_db):
        # Same content saved twice: the second time returns the EXISTING
        # memory's rowid (dedupe). ID-based check must verify each rowid
        # independently of the shared content.
        await self._seed(mem_db, "Kahveyi şekersiz sever")
        await self._seed(mem_db, "Kahveyi şekersiz sever", mem_id=8)
        status_a = await _verify("save_memory", {"content": "Kahveyi şekersiz sever"}, "Memory saved.", True, 7)
        status_b = await _verify("save_memory", {"content": "Kahveyi şekersiz sever"}, "Memory saved.", True, 8)
        status_c = await _verify("save_memory", {"content": "Kahveyi şekersiz sever"}, "Memory updated (similar content exists).", True, 77)
        assert status_a == "verified"
        assert status_b == "verified"
        assert status_c == "verification_failed"

    async def test_fallback_content_match_when_rowid_missing(self, mem_db):
        await self._seed(mem_db, "Kullanıcı Python sever")
        status = await _verify("save_memory", {"content": "Kullanıcı Python sever"}, "Memory saved.", True, None)
        assert status == "verified_by_fallback"

    async def test_fallback_miss_is_unverified(self, mem_db):
        status = await _verify("save_memory", {"content": "Var olmayan içerik"}, "Memory saved.", True, None)
        assert status == "unverified"


class TestCreateNotes:
    async def test_verified_by_id(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 11, "title": "Alışveriş", "content": "süt"}]))):
            status = await _verify("create_note", {"title": "Alışveriş", "content": "süt"}, "OK Note 'Alışveriş' created.", True, 11)
        assert status == "verified"

    async def test_id_miss_reports_failed(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 12, "title": "x"}]))):
            status = await _verify("create_note", {"title": "Alışveriş", "content": "süt"}, "OK", True, 11)
        assert status == "verification_failed"

    async def test_duplicate_content_discriminates_by_id(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 1, "title": "N", "content": "aynı"}]))):
            status_a = await _verify("create_note", {"title": "N", "content": "aynı"}, "OK", True, 1)
            status_b = await _verify("create_note", {"title": "N", "content": "aynı"}, "OK", True, 2)
        assert status_a == "verified"
        assert status_b == "verification_failed"

    async def test_fallback_content_match_when_id_missing(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 1, "title": "N", "content": "süt"}]))):
            status = await _verify("create_note", {"title": "N", "content": "süt"}, "OK", True, None)
        assert status == "verified_by_fallback"

    async def test_fallback_miss_is_unverified(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("No notes found.", []))):
            status = await _verify("create_note", {"title": "N", "content": "hayalet"}, "OK", True, None)
        assert status == "unverified"


class TestUpdateNote:
    async def test_verified_when_updated_note_present(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 7, "title": "T", "content": "yeni"}]))):
            status = await _verify("update_note", {"note_id": 1, "content": "yeni"}, "OK Note updated.", True, 7)
        assert status == "verified"

    async def test_id_miss_reports_failed(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 8, "title": "T"}]))):
            status = await _verify("update_note", {"note_id": 1, "content": "yeni"}, "OK", True, 7)
        assert status == "verification_failed"


class TestDeleteNote:
    async def test_verified_by_absence(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 8, "title": "other"}]))):
            status = await _verify("delete_note", {"note_id": 1}, "OK Note deleted.", True, 7)
        assert status == "verified"

    async def test_still_present_reports_failed(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 7, "title": "ghost"}]))):
            status = await _verify("delete_note", {"note_id": 1}, "OK Note deleted.", True, 7)
        assert status == "verification_failed"


class TestCompleteTask:
    async def test_verified_when_completed(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t9", "summary": "x", "completed": True}]))):
            status = await _verify("complete_task", {"uid": "1"}, "OK marked done.", True, "t9")
        assert status == "verified"

    async def test_present_but_not_completed_reports_failed(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t9", "summary": "x", "completed": False}]))):
            status = await _verify("complete_task", {"uid": "1"}, "OK marked done.", True, "t9")
        assert status == "verification_failed"

    async def test_missing_task_reports_failed(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", []))):
            status = await _verify("complete_task", {"uid": "1"}, "OK marked done.", True, "t9")
        assert status == "verification_failed"


class TestDeleteTask:
    async def test_verified_by_absence(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t1", "completed": True}]))):
            status = await _verify("delete_task", {"uid": 2}, "OK Task deleted.", True, "t9")
        assert status == "verified"

    async def test_still_present_reports_failed(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t9", "completed": False}]))):
            status = await _verify("delete_task", {"uid": 2}, "OK Task deleted.", True, "t9")
        assert status == "verification_failed"


class TestUpdateCalendarEvent:
    async def test_verified_by_uid(self):
        with patch("db.get_local_event", new=AsyncMock(return_value={"uid": "ev-9", "summary": "Yeni"})):
            status = await _verify("update_calendar_event", {"summary": "Eski", "new_summary": "Yeni"}, "OK", True, "ev-9")
        assert status == "verified"

    async def test_uid_miss_reports_failed(self):
        with patch("db.get_local_event", new=AsyncMock(return_value=None)), \
             patch("calendar_ops.list_events", return_value=("", [{"uid": "ev-1", "summary": "Eski"}])):
            status = await _verify("update_calendar_event", {"summary": "Eski", "new_summary": "Yeni"}, "OK", True, "ev-9")
        assert status == "verification_failed"

    async def test_fallback_new_summary_match(self):
        with patch("local_calendar.list_events", new=AsyncMock(return_value=("", [{"uid": "ev-9", "summary": "Yeni"}]))):
            status = await _verify("update_calendar_event", {"summary": "Eski", "new_summary": "Yeni"}, "OK", True, "")
        assert status == "verified_by_fallback"


class TestDeleteCalendarEvent:
    async def test_verified_by_absence(self):
        with patch("db.get_local_event", new=AsyncMock(return_value=None)), \
             patch("calendar_ops.list_events", return_value=("", [{"uid": "ev-1", "summary": "Kalsın"}])):
            status = await _verify("delete_calendar_event", {"summary": "Silinecek"}, "OK", True, "ev-9")
        assert status == "verified"

    async def test_still_present_reports_failed(self):
        with patch("db.get_local_event", new=AsyncMock(return_value=None)), \
             patch("calendar_ops.list_events", return_value=("", [{"uid": "ev-9", "summary": "Silinecek"}])):
            status = await _verify("delete_calendar_event", {"summary": "Silinecek"}, "OK", True, "ev-9")
        assert status == "verification_failed"


class TestInvariantStatusNonNull:
    """D-1b invariant: a scope-tool call that succeeds ALWAYS produces a
    non-NULL verification_status (verified / verified_by_fallback /
    unverified / verification_failed). The resolver predicate
    ``success=1 AND (status IS NULL OR status IN ('verified','verified_by_fallback'))``
    is safe ONLY because of this: NULL status on a success=1 row is a
    reliable "outside scope" signal, never an unconfirmed scope create.
    """

    async def test_scope_success_with_id_is_non_null(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t1", "summary": "Buy milk"}]))):
            assert await _verify("create_task", {"summary": "Buy milk"}, "OK", True, "t1") is not None
        with patch("db.get_local_event", new=AsyncMock(return_value={"uid": "ev-1", "summary": "Dentist"})):
            assert await _verify("create_calendar_event", {"summary": "Dentist"}, "OK", True, "ev-1") is not None

    async def test_scope_success_without_id_is_non_null(self):
        # No entity_id + success -> content fallback runs (match or miss) — never None.
        with patch("nextcloud_tasks.search_tasks", new=AsyncMock(return_value=("Nothing found.", []))):
            assert await _verify("create_task", {"summary": "Ghost"}, "OK", True, None) is not None
        with patch("local_calendar.list_events", new=AsyncMock(return_value=("No events.", []))):
            assert await _verify("create_calendar_event", {"summary": "Ghost"}, "OK", True, None) is not None

    async def test_scope_success_backend_error_is_non_null(self):
        # The backend re-read itself errors -> mapped to verification_failed — still not NULL.
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(side_effect=RuntimeError("nextcloud down"))):
            assert await _verify("create_task", {"summary": "X"}, "OK", True, "t1") is not None

    async def test_scope_success_save_memory_non_null(self, mem_db):
        db = await mem_db.get_db()
        await db.execute(
            "INSERT INTO memories (id, user_id, content, category, importance) VALUES (?, ?, ?, ?, ?)",
            (7, "default", "İnvariant control", "general", 5),
        )
        await db.commit()
        assert await _verify("save_memory", {"content": "İnvariant control"}, "Memory saved.", True, 7) is not None
        assert await _verify("save_memory", {"content": "İnvariant control"}, "Memory saved.", True, None) is not None

    async def test_scope_success_d2_tools_non_null(self):
        # D-2: every extend-ed scope tool that succeeds must carry a status —
        # verified / verification_failed / verified_by_fallback / unverified.
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", []))):
            assert await _verify("create_note", {"title": "T", "content": "C"}, "OK", True, None) is not None
            assert await _verify("update_note", {"note_id": 1, "title": "T"}, "OK", True, 7) is not None
            assert await _verify("delete_note", {"note_id": 1}, "OK", True, 7) is not None
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", []))):
            assert await _verify("complete_task", {"uid": "1"}, "OK", True, "t9") is not None
            assert await _verify("delete_task", {"uid": "1"}, "OK", True, "t9") is not None
        with patch("db.get_local_event", new=AsyncMock(return_value=None)), \
             patch("calendar_ops.list_events", return_value=("", [])):
            assert await _verify("update_calendar_event", {"summary": "S"}, "OK", True, "ev-9") is not None
            assert await _verify("delete_calendar_event", {"summary": "S"}, "OK", True, "ev-9") is not None

    async def test_scope_success_d2_fallback_default_is_non_null(self):
        # A D-2 tool with no id and no identifiable fallback content still
        # settles as 'unverified' — never NULL (resolver safety).
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", []))):
            assert await _verify("delete_note", {"note_id": 1}, "OK", True, "") is not None
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", []))):
            assert await _verify("delete_task", {"uid": ""}, "OK", True, "") is not None

    async def test_non_scope_success_is_null(self):
        assert await _verify("send_email", {}, "Email sent!", True, None) is None
        assert await _verify("get_datetime", {}, "12:00", True, None) is None


def test_run_verification_passes_status_to_audit(monkeypatch):
    import tool_verification as tv

    captured = {}

    async def fake_log(*args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)

    monkeypatch.setattr(tv, "log_tool_call", fake_log)
    with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t1", "summary": "Buy milk"}]))):
        asyncio.run(
            tv.run_verification(
                "create_task", {"summary": "Buy milk"}, "OK Task created.", True,
                entity_id="t1", duration_ms=5.0,
            )
        )
    assert captured.get("verification_status") == "verified"
    assert captured["args"][:3] == ("create_task", {"summary": "Buy milk"}, True)


def test_run_verification_never_raises(monkeypatch):
    import tool_verification as tv

    async def boom_log(**kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(tv, "log_tool_call", boom_log)
    # Even with log_tool_call exploding, run_verification must not raise.
    asyncio.run(
        tv.run_verification("create_task", {"summary": "X"}, "OK", True, entity_id="t1")
    )


def test_run_verification_backend_error_swallowed(monkeypatch):
    import tool_verification as tv

    captured = {}

    async def fake_log(*args, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(tv, "log_tool_call", fake_log)
    with patch("nextcloud_tasks.list_tasks", new=AsyncMock(side_effect=RuntimeError("nextcloud down"))):
        asyncio.run(tv.run_verification("create_task", {"summary": "X"}, "OK", True, entity_id="t1"))
    # Backend failure -> visible verification_error status, no raise.
    assert captured.get("verification_status") == "verification_error"


class TestVerificationErrorSignal:
    async def test_confirm_exception_surfaces_verification_error(self):
        with patch("tool_verification._confirm_by_id", side_effect=OSError("backend down")):
            status = await _verify("create_task", {"summary": "x"}, "OK", True, "uid-1")
        assert status == "verification_error"

    async def test_hook_exception_surfaces_verification_error(self):
        from tool_verification import run_verification

        with patch("tool_verification.log_tool_call", side_effect=OSError("db down")):
            audit_id, status = await run_verification(
                "create_task", {}, "OK", True, entity_id="uid-1"
            )
        assert audit_id is None
        assert status == "verification_error"


class TestFallbackUserScoping:
    """The content fallback must never verify a write against ANOTHER user's
    identical content (multi-user invisibility). Regression for the missing
    user_id in _verify -> _fallback_match (save_memory query was unscoped).
    """

    async def test_cross_user_content_does_not_verify(self, mem_db):
        db = await mem_db.get_db()
        await db.execute(
            "INSERT INTO memories (id, user_id, content) VALUES (1, 'alice', 'ortak metin')"
        )
        await db.commit()
        # bob claims the same content: verification must NOT match alice's row.
        import tool_verification as tv

        bob_status = await tv._verify(
            "save_memory", {"content": "ortak metin"}, "Memory saved.", True, None, "bob"
        )
        assert bob_status == "unverified"
        # alice's own row still verifies by fallback.
        alice_status = await tv._verify(
            "save_memory", {"content": "ortak metin"}, "Memory saved.", True, None, "alice"
        )
        assert alice_status == "verified_by_fallback"


class TestFallbackBranches:
    """Content/summary fallback for the tool types an ID-only test never hit:
    complete_task, delete_task, update/delete_calendar_event, notes trio, and
    the empty-parameter guards that must refuse to verify.
    """

    async def _fb(self, tool, params, user_id=None):
        import tool_verification as tv

        return await tv._fallback_match(tool, params, user_id)

    async def test_complete_task_fallback(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t1", "completed": True}]))):
            assert await self._fb("complete_task", {"uid": "t1"}) is True
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t1", "completed": False}]))):
            assert await self._fb("complete_task", {"uid": "t1"}) is False

    async def test_delete_task_fallback_checks_absence(self):
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", []))):
            assert await self._fb("delete_task", {"uid": "t1"}) is True
        with patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("", [{"uid": "t1"}]))):
            assert await self._fb("delete_task", {"uid": "t1"}) is False

    async def test_delete_calendar_event_fallback_checks_absence(self):
        with patch("local_calendar.list_events", new=AsyncMock(return_value=("", []))), \
             patch("calendar_ops.list_events", return_value=("ERROR: no remote", [])):
            assert await self._fb("delete_calendar_event", {"summary": "Toplantı"}) is True
        with patch("local_calendar.list_events", new=AsyncMock(return_value=("", [{"summary": "Toplantı"}]))):
            assert await self._fb("delete_calendar_event", {"summary": "Toplantı"}) is False

    async def test_create_note_fallback(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"title": "Liste", "content": "süt"}]))):
            assert await self._fb("create_note", {"title": "Liste"}) is True           # title match
            assert await self._fb("create_note", {"title": "Yok", "content": "süt"}) is True  # content match
            assert await self._fb("create_note", {"title": "Yok", "content": "yokk"}) is False
            assert await self._fb("create_note", {"title": ""}) is False              # title is required

    async def test_update_note_fallback(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"title": "T", "content": "yeni"}]))):
            assert await self._fb("update_note", {"content": "yeni"}) is True
            assert await self._fb("update_note", {"title": "T"}) is True
            assert await self._fb("update_note", {"content": "eski"}) is False

    async def test_delete_note_fallback_checks_absence(self):
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"title": "X", "content": "y"}]))):
            assert await self._fb("delete_note", {"content": "y"}) is False  # still present
            assert await self._fb("delete_note", {"content": "z"}) is True   # nothing matches -> gone

    async def test_empty_parameter_guards_refuse_to_verify(self):
        assert await self._fb("create_task", {"summary": ""}) is False
        assert await self._fb("complete_task", {"uid": ""}) is False
        assert await self._fb("delete_task", {"uid": ""}) is False
        assert await self._fb("delete_calendar_event", {"summary": ""}) is False
        assert await self._fb("update_note", {}) is False
        assert await self._fb("save_memory", {"content": ""}) is False


class TestLocalStoreVerification:
    """Dual mode: the local store is re-read first, owner-scoped.

    Local rows are seeded through the real ``db`` CRUD on the tmp DB; the
    Nextcloud side is either left unreachable (must not flip the local
    verdict) or mocked to prove the fallback.
    """

    @staticmethod
    def _nc_note_unavailable():
        return patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("ERROR: Nextcloud credentials missing.", [])))

    @staticmethod
    def _nc_task_unavailable():
        return patch("nextcloud_tasks.list_tasks", new=AsyncMock(return_value=("ERROR: Nextcloud not configured.", [])))

    @staticmethod
    def _nc_calendar_unavailable():
        return patch("calendar_ops.list_events", return_value=("ERROR: Nextcloud credentials missing.", []))

    async def test_create_note_verified_locally(self, mem_db):
        nid = await mem_db.create_local_note("alice", "Alışveriş", "süt")
        with self._nc_note_unavailable():
            status = await _verify(
                "create_note", {"title": "Alışveriş", "content": "süt"},
                "OK Note 'Alışveriş' created.", True, nid, "alice",
            )
        assert status == "verified"

    async def test_update_note_verified_locally(self, mem_db):
        nid = await mem_db.create_local_note("alice", "T", "eski")
        await mem_db.update_local_note(nid, "alice", content="yeni")
        with self._nc_note_unavailable():
            status = await _verify("update_note", {"note_id": nid, "content": "yeni"}, "OK Note updated.", True, nid, "alice")
        assert status == "verified"

    async def test_delete_note_absence_confirmed_locally(self, mem_db):
        nid = await mem_db.create_local_note("alice", "Silinecek", "x")
        assert await mem_db.delete_local_note(nid, "alice") is True
        with self._nc_note_unavailable():
            status = await _verify("delete_note", {"note_id": nid}, "OK Note deleted.", True, nid, "alice")
        assert status == "verified"

    async def test_create_task_verified_locally(self, mem_db):
        uid = await mem_db.create_local_task("alice", "Süt al")
        with self._nc_task_unavailable():
            status = await _verify("create_task", {"summary": "Süt al"}, "OK Task created.", True, uid, "alice")
        assert status == "verified"

    async def test_complete_task_verified_locally(self, mem_db):
        uid = await mem_db.create_local_task("alice", "Süt al")
        assert await mem_db.complete_local_task(uid, "alice") is True
        with self._nc_task_unavailable():
            status = await _verify("complete_task", {"uid": uid}, "OK Task completed.", True, uid, "alice")
        assert status == "verified"

    async def test_delete_task_absence_confirmed_locally(self, mem_db):
        uid = await mem_db.create_local_task("alice", "Silinecek")
        assert await mem_db.delete_local_task(uid, "alice") is True
        with self._nc_task_unavailable():
            status = await _verify("delete_task", {"uid": uid}, "OK Task deleted.", True, uid, "alice")
        assert status == "verified"

    async def test_create_event_verified_locally(self, mem_db):
        start = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        uid = await mem_db.create_local_event("alice", "Dişçi", start, start)
        with self._nc_calendar_unavailable():
            status = await _verify("create_calendar_event", {"summary": "Dişçi"}, "OK added.", True, uid, "alice")
        assert status == "verified"

    async def test_delete_event_absence_confirmed_locally(self, mem_db):
        start = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        uid = await mem_db.create_local_event("alice", "Silinecek", start, start)
        assert await mem_db.delete_local_event(uid, "alice") is True
        with self._nc_calendar_unavailable():
            status = await _verify("delete_calendar_event", {"summary": "Silinecek"}, "OK deleted.", True, uid, "alice")
        assert status == "verified"

    async def test_cross_user_note_does_not_verify(self, mem_db):
        nid = await mem_db.create_local_note("alice", "Özel", "alice verisi")
        with self._nc_note_unavailable():
            status = await _verify("create_note", {"title": "Özel"}, "OK", True, nid, "bob")
        assert status == "verification_failed"

    async def test_cross_user_task_does_not_verify(self, mem_db):
        uid = await mem_db.create_local_task("alice", "Özel görev")
        with self._nc_task_unavailable():
            status = await _verify("create_task", {"summary": "Özel görev"}, "OK", True, uid, "bob")
        assert status == "verification_failed"

    async def test_cross_user_event_does_not_verify(self, mem_db):
        start = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        uid = await mem_db.create_local_event("alice", "Özel etkinlik", start, start)
        with self._nc_calendar_unavailable():
            status = await _verify("update_calendar_event", {"summary": "Özel etkinlik"}, "OK", True, uid, "bob")
        assert status == "verification_failed"

    async def test_local_hit_skips_nextcloud(self, mem_db):
        nid = await mem_db.create_local_note("alice", "Yerel", "x")
        with patch("nextcloud_notes.list_notes", new=AsyncMock()) as nc_list:
            status = await _verify("create_note", {"title": "Yerel"}, "OK", True, nid, "alice")
        assert status == "verified"
        nc_list.assert_not_awaited()

    async def test_local_miss_falls_back_to_nextcloud(self, mem_db):
        # Legacy deployment: the entity only exists on the Nextcloud remote.
        with patch("nextcloud_notes.list_notes", new=AsyncMock(return_value=("", [{"id": 99, "title": "Uzak"}]))):
            status = await _verify("create_note", {"title": "Uzak"}, "OK", True, 99, "alice")
        assert status == "verified"


# Determinism rule (2026-11-16): no absolute date literals in test code.
from datetime import datetime, timedelta, timezone

_DT = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT10:00:00")
