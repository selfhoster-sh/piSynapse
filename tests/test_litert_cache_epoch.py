"""Epoch-based piserve conversation invalidation (M1).

Delete / regenerate / logout must not let the next chat reuse the old cached
conversation in piserve: it still holds the pre-delete turn in its KV cache.
"""
import asyncio
from types import SimpleNamespace

import pytest

import db as dbmod
import llm.payload as payload
import routers.chat as rc
import routers.config as rconfig
import routers.users as ru


@pytest.fixture(autouse=True)
def _fresh_epochs(monkeypatch):
    monkeypatch.setattr(payload, "_GLOBAL_EPOCH", 0)
    monkeypatch.setattr(payload, "_USER_EPOCHS", {})
    monkeypatch.setattr(payload, "_PAIR_EPOCHS", {})
    yield


def _req(uid="alice"):
    return SimpleNamespace(state=SimpleNamespace(user_id=uid))


def test_epoch_zero_keeps_legacy_key_format():
    assert payload.litert_cache_key("alice", "s1") == "alice:s1"
    assert payload.litert_cache_key(None, "s1") == "default:s1"


def test_session_invalidation_changes_only_that_key():
    before = payload.litert_cache_key("alice", "s1")
    payload.invalidate_litert_cache("alice", "s1")
    after = payload.litert_cache_key("alice", "s1")
    assert before == "alice:s1"
    assert after != before
    assert payload.litert_cache_key("alice", "s2") == "alice:s2"
    assert payload.litert_cache_key("bob", "s1") == "bob:s1"


def test_logout_invalidation_covers_all_of_users_chats():
    payload.invalidate_litert_cache("alice")
    assert payload.litert_cache_key("alice", "s1") != "alice:s1"
    assert payload.litert_cache_key("alice", "s2") != "alice:s2"
    assert payload.litert_cache_key("bob", "s1") == "bob:s1"


def test_global_invalidation_changes_every_key():
    payload.invalidate_litert_cache()
    for uid, sid in (("alice", "s1"), ("bob", "s2"), (None, "s3")):
        assert payload.litert_cache_key(uid, sid) != f"{uid or 'default'}:{sid}"


def test_delete_regenerate_branch_routes_invalidate(monkeypatch):
    seen = []

    async def _noop(*a, **k):
        return True

    monkeypatch.setattr(rc, "clear_history", _noop)

    async def _owned(*a, **k):
        return True

    monkeypatch.setattr(rc, "session_owned_by", _owned)
    monkeypatch.setattr(rc, "delete_last_assistant", _noop)
    monkeypatch.setattr(rc, "delete_branch", _noop)
    monkeypatch.setattr(rc, "invalidate_litert_cache",
                        lambda user_id=None, session_id=None: seen.append((user_id, session_id)))

    req = _req("alice")
    asyncio.run(rc.delete_session("s1", req))
    asyncio.run(rc.delete_last_msg("s2", req))
    branch_req = SimpleNamespace(message_id=4, state=req.state)
    asyncio.run(rc.delete_branch_msg("s3", branch_req, req))
    assert seen == [("alice", "s1"), ("alice", "s2"), ("alice", "s3")]


def test_logout_invalidates_before_revoking(monkeypatch):
    seen = []

    async def _revoke(token):
        seen.append(("revoke", token))
        return True

    monkeypatch.setattr(dbmod, "revoke_session", _revoke)
    monkeypatch.setattr(ru, "invalidate_litert_cache",
                        lambda user_id=None, session_id=None: seen.append(("inv", user_id)))
    req = SimpleNamespace(state=SimpleNamespace(user_id="alice"), cookies={"ps_session": "tok"})
    resp = SimpleNamespace(delete_cookie=lambda *a, **k: None)
    asyncio.run(ru.close_session(req, resp))
    assert seen == [("inv", "alice"), ("revoke", "tok")]


def test_dead_logout_stays_noop(monkeypatch):
    seen = []

    async def _revoke(token):
        seen.append(token)
        return False

    monkeypatch.setattr(dbmod, "revoke_session", _revoke)
    monkeypatch.setattr(ru, "invalidate_litert_cache",
                        lambda user_id=None, session_id=None: seen.append("inv"))
    req = SimpleNamespace(state=SimpleNamespace(user_id=""), cookies={})
    resp = SimpleNamespace(delete_cookie=lambda *a, **k: None)
    asyncio.run(ru.close_session(req, resp))
    assert seen == [""]


def test_backend_or_model_change_invalidates_globally(monkeypatch, tmp_path):
    import config as cfg

    seen = []

    async def _options(backend=None):
        return [{"value": "gemma4-e2b"}, {"value": "gemma4:e2b"}]

    monkeypatch.setattr(rconfig, "get_llm_model_options", _options)
    monkeypatch.setattr(rconfig, "invalidate_litert_cache", lambda: seen.append(True))
    monkeypatch.setattr(cfg, "probe_backend", lambda b: (True, ""))
    # update_settings ends with sync_config(), which would re-read the host .env
    # and permanently mutate unrelated module attrs (UI_LANGUAGE etc.).
    monkeypatch.setattr(cfg, "sync_config", lambda: None)
    monkeypatch.setattr(rconfig, "ENV_PATH", tmp_path / ".env")
    (tmp_path / ".env").write_text("LLM_BACKEND=litert\nLLM_MODEL=gemma4-e2b\n")
    monkeypatch.setenv("LLM_BACKEND", "litert")
    monkeypatch.setenv("LLM_MODEL", "gemma4-e2b")

    admin = SimpleNamespace(state=SimpleNamespace(user_id="default", is_admin=True))
    result = asyncio.run(rconfig.update_settings(
        rconfig.SettingsUpdate(values={"LLM_MODEL": "gemma4:e2b"}), admin))
    assert result["ok"] is True
    assert seen == [True]
