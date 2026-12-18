"""Non-stream tool-execution loop (llm/chat.py) — was ~70% (the busy part).

The non-stream twin of the stream loop: run real tool_calls, audit via
run_verification, count save_memory, refuse duplicate side-effect calls,
reject hallucinated tools, and build the confirm (pending_action) path with
its previews. Also covers the parity fix: allowed_names is an EMPTY set (not
None) when no tools are offered, so a hallucinated call in a pure-chat round
is refused instead of executed.
"""
import asyncio

import pytest

import config
import llm.chat as llm_chat


def _tc(name, args="{}", cid="c1"):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}


def _text_round(content):
    return ({"choices": [{"message": {"content": content}}]},
            {"content": content, "tool_calls": []}, None)


def _tool_round(*calls):
    return ({"choices": [{"message": {"content": "", "tool_calls": list(calls)}}]},
            {"content": "", "tool_calls": list(calls)}, None)


def _run(monkeypatch, responses, *, intent="action", tool_group="notes",
         run_tool=None, validate=None, message="notlarımı listele", user_id=None):
    seq = list(responses)
    calls = []

    async def fake_req(msgs, **kwargs):
        return seq.pop(0)

    async def fake_tool(name, params, context=None):
        calls.append((name, params))
        if run_tool is not None:
            return run_tool(name, params)
        return "OK", None

    async def fake_verify(*a, **k):
        return (None, "verified")

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_req)
    monkeypatch.setattr(llm_chat, "run_tool", fake_tool)
    monkeypatch.setattr(llm_chat, "run_verification", fake_verify)
    if validate is not None:
        monkeypatch.setattr(llm_chat, "validate_confirm_params", validate)

    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": message}],
        intent=intent, tool_group=tool_group, user_id=user_id,
    ))
    return result, calls


def test_tool_executes_then_final_answer(monkeypatch):
    result, calls = _run(monkeypatch, [
        _tool_round(_tc("list_notes")),
        _text_round("İşte notların."),
    ])
    assert calls == [("list_notes", {})]
    assert result["reply"] == "İşte notların."
    assert result["pending_action"] is None


def test_save_memory_is_counted(monkeypatch):
    result, calls = _run(monkeypatch, [
        _tool_round(_tc("save_memory", '{"content": "x"}')),
        _text_round("kaydettim"),
    ], tool_group="memory")
    assert calls == [("save_memory", {"content": "x"})]
    assert result["memories_saved"] == 1


def test_tool_exception_recorded_and_loop_continues(monkeypatch):
    def boom(_name, _params):
        raise RuntimeError("tool down")

    result, calls = _run(monkeypatch, [
        _tool_round(_tc("list_notes")),
        _text_round("toparlandım"),
    ], run_tool=boom)
    assert calls  # it tried
    assert result["reply"] == "toparlandım"


def test_duplicate_side_effect_call_refused(monkeypatch):
    # create_note has max_exec=1: a repeat of the same signature is refused.
    result, calls = _run(monkeypatch, [
        _tool_round(_tc("create_note", '{"title": "A"}')),
        _tool_round(_tc("create_note", '{"title": "A"}')),
        _text_round("bitti"),
    ])
    assert calls == [("create_note", {"title": "A"})]  # executed exactly once
    assert result["reply"] == "bitti"


def test_pure_chat_hallucinated_call_is_refused(monkeypatch):
    # tool_group=None + intent=question → use_tools=False → allowed_names=set():
    # a hallucinated non-confirm call must be refused, never executed (parity).
    result, calls = _run(monkeypatch, [
        _tool_round(_tc("list_notes")),
        _text_round("düz cevap"),
    ], intent="question", tool_group=None)
    assert calls == []
    assert result["reply"] == "düz cevap"


def test_pure_chat_hallucinated_confirm_is_refused(monkeypatch):
    result, calls = _run(monkeypatch, [
        _tool_round(_tc("send_email", '{"to": "a@b.c"}')),
    ], intent="question", tool_group=None)
    assert calls == []
    assert result["reply"].startswith("[Rejected:")


def test_confirm_tool_returns_pending_action(monkeypatch):
    result, calls = _run(monkeypatch, [
        _tool_round(_tc("send_email", '{"to": "a@b.c"}')),
    ], tool_group="email", validate=lambda tool, params: None)
    assert result["pending_action"]["tool"] == "send_email"
    assert calls == []  # confirm tools never auto-execute


def test_confirm_invalid_params_returns_error(monkeypatch):
    result, _calls = _run(monkeypatch, [
        _tool_round(_tc("send_email", "{}")),
    ], tool_group="email", validate=lambda tool, params: "missing recipient")
    assert result["reply"] == "missing recipient"
    assert result["pending_action"] is None


def test_confirm_preview_for_update_calendar_event(tmp_path, monkeypatch):
    import db as dbmod
    import local_calendar

    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "toolloop.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    try:
        start = (datetime.now() + timedelta(hours=1)).replace(second=0, microsecond=0)
        asyncio.run(local_calendar.create_event(
            "Toplantı", start.isoformat(timespec="minutes"), user_id="t"))
        result, _calls = _run(monkeypatch, [
            _tool_round(_tc("update_calendar_event", '{"summary": "Toplantı", "new_summary": "X"}')),
        ], tool_group="calendar", validate=lambda tool, params: None, user_id="t")
    finally:
        asyncio.run(dbmod.close_db())
    assert result["pending_action"]["tool"] == "update_calendar_event"
    assert "Toplantı" in result["pending_action"].get("preview", "")


# Determinism rule (2026-11-16): no absolute date literals in test code.
from datetime import datetime, timedelta


@pytest.mark.parametrize("backend", ["litert", "ollama"])
def test_think_retry_fires_on_later_round_leak(monkeypatch, backend):
    """Aşama 2 item 3 — round-scope parity with the stream path.

    A leaked tool-call pattern in a FINALIZE round (after tool results) must
    get the same one-shot think-mode retry the stream path gives every round.
    Previously the guard was iteration-0-only, so a later-round leak fell
    straight through and the raw leak text reached the user. No loop risk:
    each firing needs a fresh round; rounds are capped by
    LLM_MAX_TOOL_ITERATIONS; a failed retry falls through as before.
    """
    calls = []  # (use_think, tool_msgs_seen)
    executed = []

    async def fake_req(msgs, *, use_think=False, use_tools=True, tool_list=None,
                       reasoning_effort=None, session_cache_key=None):
        tool_msgs = sum(1 for m in msgs if m.get("role") == "tool")
        calls.append((use_think, tool_msgs))
        if tool_msgs == 0:
            return _tool_round(_tc("list_notes", cid="c1"))
        if tool_msgs == 1 and not use_think:
            # Finalize round leaked the call as plain text, no tool_calls.
            return ({"done_reason": "stop"},
                    {"content": '<|tool_call|>search_notes {"q": "x"}',
                     "tool_calls": []},
                    None)
        if tool_msgs == 1 and use_think:
            # Think-mode retry recovers a real call.
            return _tool_round(_tc("search_notes", cid="c2"))
        return _text_round("İşte notların.")

    async def fake_tool(name, params, context=None):
        executed.append(name)
        return "OK", None

    async def fake_verify(*a, **k):
        return (None, "verified")

    monkeypatch.setattr(config, "LLM_BACKEND", backend)
    monkeypatch.setattr(llm_chat, "_llm_request", fake_req)
    monkeypatch.setattr(llm_chat, "run_tool", fake_tool)
    monkeypatch.setattr(llm_chat, "run_verification", fake_verify)

    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "notlarımı listele"}],
        intent="action", tool_group="notes",
    ))

    # Exact sequence: round 0 real call → round 1 leak → think-retry with the
    # recovered call → round 2 clean final answer.
    assert calls == [(False, 0), (False, 1), (True, 1), (False, 2)]
    assert executed == ["list_notes", "search_notes"]
    assert result["reply"] == "İşte notların."


@pytest.mark.parametrize("backend", ["litert", "ollama"])
def test_pure_chat_read_action_arms_hint_and_escalates(monkeypatch, backend):
    """Field bug 2026-12-15 (non-stream twin): in a pure-chat round (tools
    disabled, hint not armed) a leaked tool-call pattern must escalate to a
    tooled redo instead of returning simulated call text / dying empty.
    The leaked text itself never executes.
    """
    seen_use_tools = []
    executed = []

    async def fake_req(msgs, *, use_think=False, use_tools=True, tool_list=None,
                       reasoning_effort=None, session_cache_key=None):
        seen_use_tools.append(use_tools)
        if use_tools is False:
            # Pure-chat round: model simulates the call in plain text.
            return ({"done_reason": "stop"},
                    {"content": "read_email(5) çağırıyorum, bekleyin.",
                     "tool_calls": []},
                    None)
        if not any(m.get("role") == "tool" for m in msgs):
            return _tool_round(_tc("read_email", '{"message_id": "5"}', cid="c9"))
        return _text_round("Mozilla e-postasının tam metni özeti.")

    async def fake_tool(name, params, context=None):
        executed.append((name, params))
        return "MOZILLA TAM METİN", None

    async def fake_verify(*a, **k):
        return (None, "verified")

    monkeypatch.setattr(config, "LLM_BACKEND", backend)
    monkeypatch.setattr(llm_chat, "_llm_request", fake_req)
    monkeypatch.setattr(llm_chat, "run_tool", fake_tool)
    monkeypatch.setattr(llm_chat, "run_verification", fake_verify)

    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "mozilladan gelenin tümünü oku"}],
        intent="question", tool_group=None,
    ))

    assert seen_use_tools[0] is False
    assert all(seen_use_tools[1:])  # escalated rounds offer tools
    assert executed == [("read_email", {"message_id": "5"})]
    assert result["reply"] == "Mozilla e-postasının tam metni özeti."
    assert "read_email(" not in result["reply"]


def test_pure_chat_think_mode_marker_escalates(monkeypatch):
    """Field bug 2026-12-15 retest (non-stream twin): think-on pure chat
    emitting TOOL_NEEDED as content must escalate to a tooled redo; the
    marker itself never executes anything.
    """
    seen = []
    executed = []

    async def fake_req(msgs, *, use_think=False, use_tools=True, tool_list=None,
                       reasoning_effort=None, session_cache_key=None):
        seen.append((use_think, use_tools))
        if use_tools is False:
            return ({"done_reason": "stop"},
                    {"content": "TOOL_NEEDED", "tool_calls": []}, None)
        if not any(m.get("role") == "tool" for m in msgs):
            return _tool_round(_tc("read_email", '{"message_id": "5"}', cid="c9"))
        return _text_round("Mozilla e-postasının tam metni özeti.")

    async def fake_tool(name, params, context=None):
        executed.append(name)
        return "MOZILLA TAM METİN", None

    async def fake_verify(*a, **k):
        return (None, "verified")

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_req)
    monkeypatch.setattr(llm_chat, "run_tool", fake_tool)
    monkeypatch.setattr(llm_chat, "run_verification", fake_verify)

    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "mozilladan gelenin tümünü oku"}],
        intent="question", tool_group=None, think=True,
    ))
    assert seen[0] == (True, False)
    assert all(t for _th, t in seen[1:])
    assert executed == ["read_email"]
    assert result["reply"] == "Mozilla e-postasının tam metni özeti."
