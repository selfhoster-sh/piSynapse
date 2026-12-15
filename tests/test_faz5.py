"""FAZ 5 coverage: rate limiter, embedding cosine, widgets, and the llm/chat
tool loop (including the confirmation path).
"""

import asyncio
import json
import time

import numpy as np
import pytest

import main as mainmod
from embedding import cosine_similarity
from llm import chat as lc

# -- Rate limiter --

def test_rate_limiter_allows_burst_then_blocks():
    rl = mainmod._RateLimiter(rpm=3)
    assert all(rl.allow("1.2.3.4")[0] for _ in range(3))
    assert not rl.allow("1.2.3.4")[0]
    assert rl.allow("5.6.7.8")[0]  # different IP unaffected


def test_rate_limiter_expires_old_requests():
    rl = mainmod._RateLimiter(rpm=2)
    assert rl.allow("ip")[0] and rl.allow("ip")[0]
    assert not rl.allow("ip")[0]
    rl._buckets["ip"] = [time.time() - 61.0]  # falls out of the 60s window
    assert rl.allow("ip")[0]


def test_rate_limiter_rejects_new_ip_when_bucket_table_full():
    rl = mainmod._RateLimiter(rpm=5, max_buckets=2)
    assert rl.allow("a")[0] and rl.allow("a")[0]
    assert rl.allow("b")[0] and rl.allow("b")[0]
    assert not rl.allow("c")[0]  # table full and new IP → rejected
    assert rl.allow("a")[0]  # existing IP still passes


def test_rate_limiter_cleanup_drops_stale_buckets():
    rl = mainmod._RateLimiter(rpm=1)
    rl.allow("stale")
    rl._buckets["stale"] = [time.time() - 200.0]
    rl._last_cleanup = time.time() - 61.0
    rl.allow("fresh")
    rl._cleanup(time.time())
    assert "stale" not in rl._buckets
    assert "fresh" in rl._buckets


def test_rate_limiter_remaining():
    rl = mainmod._RateLimiter(rpm=3)
    assert rl.remaining("1.2.3.4") == 3
    rl.allow("1.2.3.4")
    assert rl.remaining("1.2.3.4") == 2
    rl.allow("1.2.3.4")
    rl.allow("1.2.3.4")
    assert rl.remaining("1.2.3.4") == 0


# -- Session CRUD (new endpoints) --

def test_create_and_delete_session(monkeypatch, tmp_path):
    # Wildcard no longer disables Host checking: allow the TestClient host.
    monkeypatch.setattr(mainmod, "TRUSTED_HOSTS", {"testserver"})
    # Isolated DB: the real app lifespan (init_db + admin bootstrap) must
    # never touch the developer's live database from tests.
    import db as dbmod

    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "faz5.db"))
    import asyncio as _asyncio

    _asyncio.run(dbmod.close_db())
    from fastapi.testclient import TestClient

    from main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        # create
        r = c.post("/chat/sessions", json={"name": "Test Session"}, headers={"X-API-Key": mainmod.API_KEY or ""})
        assert r.status_code == 200
        sid = r.json()["session_id"]
        assert r.json()["name"] == "Test Session"
        # list includes it
        r2 = c.get("/chat/sessions", headers={"X-API-Key": mainmod.API_KEY or ""})
        assert any(s["session_id"] == sid for s in r2.json()["sessions"])
        # delete
        r3 = c.delete(f"/chat/sessions/{sid}", headers={"X-API-Key": mainmod.API_KEY or ""})
        assert r3.status_code == 200 and r3.json()["ok"]


# -- Embedding cosine --

def test_cosine_identical_vectors_is_one():
    v = np.array([0.5, -1.0, 2.0], dtype="float32")
    assert cosine_similarity(v.tobytes(), v.tobytes()) == pytest.approx(1.0)


def test_cosine_orthogonal_vectors_is_zero():
    a = np.array([1.0, 0.0], dtype="float32")
    b = np.array([0.0, 1.0], dtype="float32")
    assert cosine_similarity(a.tobytes(), b.tobytes()) == pytest.approx(0.0)


def test_cosine_empty_blob_is_zero():
    assert cosine_similarity(b"", b"\x00\x00\x00\x00") == 0.0


def test_cosine_zero_vector_is_zero():
    z = np.zeros(4, dtype="float32")
    v = np.ones(4, dtype="float32")
    assert cosine_similarity(z.tobytes(), v.tobytes()) == 0.0


# -- Widgets --

def test_widget_weather_missing_city(monkeypatch):
    import config
    from routers import widgets

    monkeypatch.setattr(config, "DEFAULT_CITY", "")

    async def _eff(uid, key, default=""):
        return ""

    monkeypatch.setattr("db.effective_setting", _eff)
    result = asyncio.run(widgets.widget_weather(_widget_request()))
    assert result["ok"] is False
    assert result["error"]
    assert result["summary"] == ""


def test_widget_weather_returns_structured_data(monkeypatch):
    import config
    from routers import widgets

    async def fake_weather(city):
        assert city == "Ankara"
        return {"city": "Ankara", "temp_c": 24, "feels_c": 26,
                "condition": "Parçalı bulutlu", "wmo_code": 2, "kind": "partly"}

    monkeypatch.setattr(config, "DEFAULT_CITY", "Ankara")

    async def _eff(uid, key, default=""):
        return "Ankara"

    monkeypatch.setattr("db.effective_setting", _eff)
    monkeypatch.setattr("weather._weather_data", fake_weather)
    result = asyncio.run(widgets.widget_weather(_widget_request()))
    assert result["ok"] is True
    assert result["temp_c"] == 24
    assert result["feels_c"] == 26
    assert result["condition"] == "Parçalı bulutlu"
    assert result["kind"] == "partly"
    assert result["wmo_code"] == 2
    assert "24°C" in result["summary"]


def test_widget_weather_unknown_city_returns_ok_false(monkeypatch):
    import config
    from routers import widgets

    async def fake_weather(city):
        return None

    monkeypatch.setattr(config, "DEFAULT_CITY", "Atlantis")

    async def _eff(uid, key, default=""):
        return "Atlantis"

    monkeypatch.setattr("db.effective_setting", _eff)
    monkeypatch.setattr("weather._weather_data", fake_weather)
    result = asyncio.run(widgets.widget_weather(_widget_request()))
    assert result["ok"] is False
    assert result["error"]
    assert result["summary"] == ""


def _widget_request(uid="w-tester"):
    """Request double for the widget handlers (auth resolved by middleware)."""
    from types import SimpleNamespace

    return SimpleNamespace(state=SimpleNamespace(user_id=uid, is_admin=False))


def test_widget_calendar_returns_events(monkeypatch):
    import calendar_ops
    from routers import widgets

    monkeypatch.setattr(
        calendar_ops, "list_events_today",
        lambda: [{"time": "09:00", "title": "Standup", "uid": "u1"}],
    )
    # NC binder double: this suite drives handlers without a DB fixture.
    async def _noop_bind(_uid):
        return None

    monkeypatch.setattr("utils.bind_nc_context", _noop_bind)
    result = asyncio.run(widgets.widget_calendar(_widget_request()))
    assert result["ok"] is True
    assert result["events"] == [{"time": "09:00", "title": "Standup", "uid": "u1"}]


def test_widget_calendar_error_returns_empty(monkeypatch):
    import calendar_ops
    from routers import widgets

    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(calendar_ops, "list_events_today", boom)

    async def _noop_bind(_uid):
        return None

    monkeypatch.setattr("utils.bind_nc_context", _noop_bind)
    result = asyncio.run(widgets.widget_calendar(_widget_request()))
    assert result["ok"] is False
    assert result["events"] == []


# -- llm/chat tool loop --

async def _noop_verification(*args, **kwargs):
    return (None, None)


def test_chat_returns_reply_when_no_tool_calls(monkeypatch):
    async def fake_llm(msgs, **kw):
        return {"done_reason": "stop"}, {"content": "Direct answer", "tool_calls": []}, None

    monkeypatch.setattr(lc, "_llm_request", fake_llm)
    result = asyncio.run(lc.chat_with_ollama([{"role": "user", "content": "hi"}], intent="question"))
    assert result["reply"] == "Direct answer"
    assert result["pending_action"] is None
    assert result["thinking"] == ""


def test_chat_confirm_path_returns_pending_action_and_thinking(monkeypatch):
    confirm_call = {"id": "c1", "function": {"name": "send_email", "arguments": json.dumps({"to": "a@b.com", "subject": "s", "body": "b"})}}

    async def fake_llm(msgs, **kw):
        msg = {"content": "", "reasoning_content": "reasoning text", "tool_calls": [confirm_call]}
        return {"done_reason": "stop"}, msg, None

    monkeypatch.setattr(lc, "_llm_request", fake_llm)
    result = asyncio.run(lc.chat_with_ollama([{"role": "user", "content": "send mail"}]))
    assert result["pending_action"]["tool"] == "send_email"
    assert result["pending_action"]["params"]["to"] == "a@b.com"
    assert result["thinking"] == "reasoning text"


def test_chat_confirm_missing_params_returns_error(monkeypatch):
    confirm_call = {"id": "c1", "function": {"name": "send_email", "arguments": json.dumps({"to": ""})}}

    async def fake_llm(msgs, **kw):
        msg = {"content": "", "tool_calls": [confirm_call]}
        return {"done_reason": "stop"}, msg, None

    monkeypatch.setattr(lc, "_llm_request", fake_llm)
    result = asyncio.run(lc.chat_with_ollama([{"role": "user", "content": "send mail"}]))
    assert result["pending_action"] is None
    assert "requires" in result["reply"]


def test_chat_executes_tool_then_returns_final(monkeypatch):
    calls = []
    tool_results = []

    async def fake_llm(msgs, **kw):
        calls.append(msgs)
        if len(calls) == 1:
            msg = {"content": "", "tool_calls": [{"id": "c1", "function": {"name": "get_weather", "arguments": {}}}]}
            return {"done_reason": "stop"}, msg, None
        return {"done_reason": "stop"}, {"content": "final answer", "tool_calls": []}, None

    async def fake_run_tool(name, args, context):
        tool_results.append((name, args))
        return "OK sunny", None

    monkeypatch.setattr(lc, "_llm_request", fake_llm)
    monkeypatch.setattr(lc, "run_tool", fake_run_tool)
    monkeypatch.setattr(lc, "run_verification", _noop_verification)
    result = asyncio.run(lc.chat_with_ollama([{"role": "user", "content": "weather?"}]))
    assert result["reply"] == "final answer"
    assert len(calls) == 2  # tool result fed back for a second model call
    assert tool_results == [("get_weather", {})]
