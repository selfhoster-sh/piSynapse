"""POST /chat/ (non-stream) endpoint — was 0% (tests only hit /stream).

Mirrors chat_stream's setup but calls the non-stream `chat_with_ollama`.
Exercised here against in-memory fakes so every branch is controlled:
happy reply, pending_action (confirmation), empty-after-sanitize, the
resume-resolver branch, and the 400/429/500 error paths.
"""
import asyncio
import sys
import types

import pytest
from fastapi import BackgroundTasks, HTTPException

import routers.chat as rc


def _install_fakes(monkeypatch, *, intent=("question", None), result=None,
                   followup=False, resume=None, evidence=("question", None)):
    saved = []

    async def save_stub(session_id, role, content, **kw):
        saved.append((role, content))
        return 1

    async def fake_embed(_msg):
        return b"emb"

    async def _empty(*a, **k):
        return []

    async def fake_retrieve(*a, **k):
        return [], {"latency_ms": 0.0}

    async def fake_meta(*a, **k):
        return {"summary": ""}

    async def fake_intent(*a, **k):
        return intent

    async def fake_chat(*a, **k):
        return result if result is not None else {
            "reply": "Merhaba!", "pending_action": None, "memories_saved": 0, "thinking": None,
        }

    async def fake_resume(*a, **k):
        return resume

    async def fake_evidence(*a, **k):
        return evidence

    monkeypatch.setattr(rc, "save_message", save_stub)
    monkeypatch.setattr(rc, "_shared_query_embedding", fake_embed)
    monkeypatch.setattr(rc, "get_history", _empty)
    monkeypatch.setattr(rc, "_gather_memories", _empty)
    monkeypatch.setattr(rc, "retrieve_relevant_history", fake_retrieve)
    monkeypatch.setattr(rc, "get_session_meta", fake_meta)
    monkeypatch.setattr(rc, "merge_history", lambda h, r: list(h))
    monkeypatch.setattr(rc, "chat_with_ollama", fake_chat)

    import llm

    monkeypatch.setattr(llm, "_classify_intent", fake_intent)
    monkeypatch.setattr(llm, "is_contextual_followup", lambda *_a: followup)
    monkeypatch.setattr(llm, "resolve_resume_context", fake_resume)
    monkeypatch.setattr(llm, "llm_resolve_with_evidence", fake_evidence)

    fake_main = types.SimpleNamespace(
        _session_limiter=types.SimpleNamespace(allow=lambda sid: (True, None)),
        _token_limiter=types.SimpleNamespace(
            check=lambda who, tokens: (True, 0), debit=lambda who, tokens: None,
        ),
        estimate_tokens=lambda text: max(1, len(str(text).encode("utf-8", errors="replace")) // 3),
    )
    monkeypatch.setitem(sys.modules, "main", fake_main)
    return saved


def _req(message="selam", session_id="s1", images=None):
    return rc.ChatRequest(message=message, session_id=session_id, images=images or [])


def _call(req):
    fake_request = types.SimpleNamespace(state=types.SimpleNamespace(user_id="tester"))
    return asyncio.run(rc.chat_endpoint(req, fake_request, BackgroundTasks()))


def test_happy_path_saves_assistant_reply(monkeypatch):
    saved = _install_fakes(monkeypatch)
    resp = _call(_req())
    assert resp.reply == "Merhaba!"
    assert ("assistant", "Merhaba!") in saved


def test_pending_action_short_circuits_without_save(monkeypatch):
    saved = _install_fakes(monkeypatch, result={
        "reply": "", "pending_action": {"tool": "send_email", "params": {}},
        "memories_saved": 0, "thinking": None,
    })
    resp = _call(_req())
    assert resp.pending_action == {"tool": "send_email", "params": {}}
    assert all(role != "assistant" for role, _c in saved)  # nothing persisted


def test_empty_after_sanitize_not_saved(monkeypatch):
    # A reply that sanitizes to empty must not be persisted.
    saved = _install_fakes(monkeypatch, result={
        "reply": "   \n  ", "pending_action": None, "memories_saved": 0, "thinking": None,
    })
    _call(_req())
    assert all(role != "assistant" for role, _c in saved)


def test_resume_resolver_promotes_question_to_action(monkeypatch):
    _install_fakes(monkeypatch, followup=True, resume="notes")
    resp = _call(_req("devam edelim"))
    assert resp.reply == "Merhaba!"  # ran to completion


def test_resume_evidence_fallback_when_no_resume(monkeypatch):
    saved = _install_fakes(monkeypatch, followup=True, resume=None,
                           evidence=("action", "calendar"))
    _call(_req("peki ya yarın"))
    assert ("assistant", "Merhaba!") in saved


def test_empty_message_400(monkeypatch):
    _install_fakes(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        _call(_req(message="   "))
    assert exc.value.status_code == 400


def test_session_rate_limited_429(monkeypatch):
    _install_fakes(monkeypatch)
    fake_main = sys.modules["main"]
    fake_main._session_limiter = types.SimpleNamespace(allow=lambda sid: (False, None))
    with pytest.raises(HTTPException) as exc:
        _call(_req())
    assert exc.value.status_code == 429


def test_setup_failure_wrapped_as_500(monkeypatch):
    _install_fakes(monkeypatch)

    async def boom(*a, **k):
        raise RuntimeError("backend exploded")

    monkeypatch.setattr(rc, "save_message", boom)
    with pytest.raises(HTTPException) as exc:
        _call(_req())
    assert exc.value.status_code == 500


def test_resume_log_keeps_signal_but_truncates_message(monkeypatch, caplog):
    """O2: the resume decision is logged, the raw user message is not."""
    import logging

    _install_fakes(monkeypatch, followup=True, resume="notes")
    long_msg = "devam " + "GIZLI" * 40
    with caplog.at_level(logging.INFO, logger="piSynapse"):
        _call(_req(long_msg))
    assert "Resume resolver -> notes" in caplog.text
    assert "GIZLI" * 10 not in caplog.text


def test_token_budget_denied_429(monkeypatch):
    _install_fakes(monkeypatch)
    fake_main = sys.modules["main"]
    fake_main._token_limiter = types.SimpleNamespace(
        check=lambda who, tokens: (False, 0), debit=lambda who, tokens: None,
    )
    with pytest.raises(HTTPException) as exc:
        _call(_req())
    assert exc.value.status_code == 429


def test_token_budget_debits_after_turn(monkeypatch):
    _install_fakes(monkeypatch)
    fake_main = sys.modules["main"]
    debits = []
    fake_main._token_limiter = types.SimpleNamespace(
        check=lambda who, tokens: (True, 0),
        debit=lambda who, tokens: debits.append((who, tokens)),
    )
    _call(_req())
    assert debits and debits[0][0] == "tester" and debits[0][1] > 0


def test_web_followup_injects_previous_web_context(monkeypatch):
    _install_fakes(monkeypatch, intent=("question", None), followup=True, resume="web")
    captured = {}

    async def fake_prev(session_id, user_id, message):
        captured["args"] = (session_id, user_id, message)
        return "PREVIOUS WEB RESULTS (selected)\nJim Caviezel John Reese"

    import web_search as wsmod
    monkeypatch.setattr(wsmod, "previous_web_context", fake_prev)

    async def fake_chat(history, **kw):
        captured["history"] = history
        return {"reply": "ok", "pending_action": None, "memories_saved": 0, "thinking": None}

    monkeypatch.setattr(rc, "chat_with_ollama", fake_chat)
    _call(_req(message="oyuncular hakkında daha detaylı bilgi"))
    assert captured["args"][0] == "s1"
    assert any(m.get("role") == "system" and "PREVIOUS WEB RESULTS" in (m.get("content") or "")
               for m in captured["history"])


def test_non_web_followup_does_not_inject(monkeypatch):
    _install_fakes(monkeypatch, intent=("question", None), followup=True, resume="notes")
    called = []

    import web_search as wsmod

    async def fake_prev(*a, **k):
        called.append(1)
        return "x"

    monkeypatch.setattr(wsmod, "previous_web_context", fake_prev)
    _call(_req(message="devam edelim"))
    assert not called
