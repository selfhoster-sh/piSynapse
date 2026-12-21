"""Tests for LLM payload construction and thinking-tag cleanup."""

import asyncio
import json
import logging

import config
from llm.chat import _llm_request
from llm.intent import contextual_email_followup
from llm.payload import _build_full_messages, _build_payload, trim_messages_for_context
from llm.stream import _is_context_overflow, _shrink_tool_responses
from llm.utils import _THINKING_STRIP_RE


def test_litert_payload_thinking_off():
    payload = _build_payload([{"role": "user", "content": "hi"}], think=False, use_tools=False, backend="litert")
    assert payload["reasoning_effort"] == "none"


def test_litert_payload_includes_sampling_params():
    payload = _build_payload([{"role": "user", "content": "hi"}], think=False, use_tools=False, backend="litert")
    assert payload["top_p"] == config.LLM_TOP_P
    assert payload["top_k"] == config.LLM_TOP_K
    assert payload["temperature"] == config.LLM_TEMPERATURE


def test_litert_payload_thinking_on(monkeypatch):
    monkeypatch.setattr(config, "LLM_REASONING_EFFORT", "high")
    payload = _build_payload([{"role": "user", "content": "hi"}], think=True, use_tools=False, backend="litert")
    assert payload["reasoning_effort"] == "high"


def test_litert_payload_invalid_effort_falls_back(monkeypatch):
    monkeypatch.setattr(config, "LLM_REASONING_EFFORT", "bogus")
    payload = _build_payload([{"role": "user", "content": "hi"}], think=True, use_tools=False, backend="litert")
    assert payload["reasoning_effort"] == "medium"


def test_ollama_payload_unaffected_by_thinking():
    payload = _build_payload([{"role": "user", "content": "hi"}], think=True, use_tools=False, backend="ollama")
    assert payload["think"] is True
    assert "reasoning_effort" not in payload


async def test_build_full_messages_has_no_qwen3_remnants():
    messages = await _build_full_messages([{"role": "user", "content": "hi"}], [], "", "")
    assert messages[0]["role"] == "system"
    assert "/no_think" not in messages[0]["content"]
    assert "reason step by step" not in messages[0]["content"]


def test_thinking_strip_re_qwen():
    assert _THINKING_STRIP_RE.sub("", "before <think>secret</think> after") == "before  after"


def test_thinking_strip_re_gemma_channel():
    text = "answer\n<|channel>thought\ninternal reasoning text<channel|>"
    assert "<channel|>" not in _THINKING_STRIP_RE.sub("", text)


class _FakeResponse:
    def __init__(self, content):
        self._content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._content}, "finish_reason": "stop"}]}


class _FakeClient:
    def __init__(self):
        self.last_payload = None

    async def post(self, url, json, headers=None):
        self.last_payload = json
        return _FakeResponse("ok")


def _capture_llm_request_payload(think):
    fake = _FakeClient()
    llm_chat = __import__("llm.chat", fromlist=["_get_client"])
    orig = llm_chat._get_client
    llm_chat._get_client = lambda: fake
    try:
        asyncio.run(_llm_request([{"role": "user", "content": "hi"}], use_think=think, use_tools=False))
    finally:
        llm_chat._get_client = orig
    return fake.last_payload


def test_llm_request_forwards_think_to_litert():
    payload = _capture_llm_request_payload(True)
    assert payload["reasoning_effort"] == "medium"


def test_llm_request_forwards_no_think_to_litert():
    payload = _capture_llm_request_payload(False)
    assert payload["reasoning_effort"] == "none"


def test_litert_payload_request_effort_beats_config(monkeypatch):
    monkeypatch.setattr(config, "LLM_REASONING_EFFORT", "medium")
    payload = _build_payload(
        [{"role": "user", "content": "hi"}], think=True, use_tools=False,
        backend="litert", reasoning_effort="high",
    )
    assert payload["reasoning_effort"] == "high"


def test_litert_payload_invalid_request_effort_falls_back(monkeypatch):
    monkeypatch.setattr(config, "LLM_REASONING_EFFORT", "low")
    payload = _build_payload(
        [{"role": "user", "content": "hi"}], think=True, use_tools=False,
        backend="litert", reasoning_effort="ultra",
    )
    assert payload["reasoning_effort"] == "medium"


def test_litert_payload_request_effort_off_disables():
    payload = _build_payload(
        [{"role": "user", "content": "hi"}], think=True, use_tools=False,
        backend="litert", reasoning_effort="none",
    )
    assert payload["reasoning_effort"] == "none"


def test_clean_reasoning_strips_wrappers():
    from llm.utils import clean_reasoning
    raw = "<|channel>thought\nkullanıcı aslında hava durumunu soruyor.\n<channel|>cevap\n\n\n\n"
    cleaned = clean_reasoning(raw)
    assert "channel" not in cleaned
    assert "kullanıcı" in cleaned
    assert "\n\n\n" not in cleaned


class _FakeStreamResp:
    """Fake httpx streaming response for the tool-call loop.

    First call (no tool result yet) streams a get_datetime tool call;
    once a tool result is present it streams a plain final answer.
    """

    def __init__(self, payload):
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        has_tool_result = any(m.get("role") == "tool" for m in self._payload.get("messages", []))
        if has_tool_result:
            lines = [
                'data: {"choices":[{"delta":{"content":"Done."},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
                "data: [DONE]",
            ]
        else:
            lines = [
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"get_datetime","arguments":""}}]},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{}"}}]},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}',
                "data: [DONE]",
            ]
        for line in lines:
            yield line

    async def aiter_bytes(self):
        async for line in self.aiter_lines():
            yield line.encode("utf-8") + b"\n"


class _FakeStreamClient:
    def stream(self, method, url, json=None, headers=None):
        return _FakeStreamResp(json or {})


class _FakeTextStreamResp:
    """Fake streaming response that emits only plain text, never tool calls."""

    def __init__(self, text):
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        lines = [
            f'data: {{"choices":[{{"delta":{{"content":{json.dumps(self._text)}}},"finish_reason":null}}]}}',
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
            "data: [DONE]",
        ]
        for line in lines:
            yield line

    async def aiter_bytes(self):
        async for line in self.aiter_lines():
            yield line.encode("utf-8") + b"\n"


class _FakeTextStreamClient:
    def __init__(self, text):
        self._text = text

    def stream(self, method, url, json=None, headers=None):
        return _FakeTextStreamResp(self._text)


class _LeakThenRetryClient(_FakeTextStreamClient):
    """Streams leak-text; captures think-retry POSTs and answers them with a
    real tool_calls object in the backend's non-stream format.
    """

    def __init__(self, text):
        super().__init__(text)
        self.posts = []

    async def post(self, url, json=None, headers=None):
        self.posts.append((url, json))

        class _R:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "choices": [{
                        "message": {
                            "content": "",
                            "tool_calls": [{
                                "id": "c1",
                                "type": "function",
                                "function": {"name": "get_datetime", "arguments": "{}"},
                            }],
                        },
                    }],
                }

        return _R()


def _collect_stream_events(messages, **kwargs):
    llm_stream = __import__("llm.stream", fromlist=["chat_with_ollama_stream"])
    return asyncio.run(
        _drain_stream(llm_stream, messages, kwargs)
    )


async def _drain_stream(llm_stream, messages, kwargs):
    events = []
    async for ev in llm_stream.chat_with_ollama_stream(messages, **kwargs):
        events.append(ev)
    return events


def test_verification_hook_fires_after_successful_tool_call(monkeypatch):
    import llm.stream as llm_stream
    calls = []

    async def fake_verify(name, params, result, success, **kwargs):
        calls.append((name, params, result, success, kwargs))
        return (None, None)

    import config as _cfg
    monkeypatch.setattr(_cfg, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _FakeStreamClient())
    monkeypatch.setattr(llm_stream, "run_verification", fake_verify)

    _collect_stream_events([{"role": "user", "content": "what time is it?"}], intent="action")

    assert calls, "verification hook was not invoked"
    name, params, result, success, kwargs = calls[0]
    assert name == "get_datetime"
    assert params == {}
    assert result.startswith("Current:")
    assert success is True
    assert kwargs["duration_ms"] >= 0
    assert kwargs["error"] is None


def test_verification_hook_reports_failure_when_tool_raises(monkeypatch):
    import llm.stream as llm_stream
    calls = []

    async def fake_verify(name, params, result, success, **kwargs):
        calls.append((name, params, result, success, kwargs))
        return (None, None)

    async def failing_tool(name, params, context=None):
        raise RuntimeError("boom")

    import config as _cfg
    monkeypatch.setattr(_cfg, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _FakeStreamClient())
    monkeypatch.setattr(llm_stream, "run_verification", fake_verify)
    monkeypatch.setattr(llm_stream, "run_tool", failing_tool)

    _collect_stream_events([{"role": "user", "content": "what time is it?"}], intent="action")

    assert calls, "verification hook was not invoked"
    name, params, result, success, kwargs = calls[0]
    assert name == "get_datetime"
    assert success is False
    assert result.startswith("ERROR")
    assert kwargs["duration_ms"] >= 0
    assert kwargs["error"].startswith("ERROR")


def test_verification_module_pass_through(monkeypatch):
    import asyncio

    import tool_verification

    calls = []

    async def fake_log(tool_name, params, success, duration_ms=None, error=None, verification_status=None,
                       user_id=None):
        calls.append((tool_name, params, success, verification_status, user_id))

    monkeypatch.setattr(tool_verification, "log_tool_call", fake_log)

    asyncio.run(tool_verification.run_verification("get_datetime", {}, "Current: 15 August 2026, 12:00", True))
    asyncio.run(tool_verification.run_verification("list_notes", {}, "ERROR: tool failed", False, duration_ms=5.0, error="ERROR: tool failed"))

    assert len(calls) == 2
    assert calls[0] == ("get_datetime", {}, True, None, None)
    assert calls[1][0] == "list_notes"
    assert calls[1][2] is False
    assert calls[1][3] is None


def test_check_tool_leak_detects_historical_tag_and_json_echo():
    from llm.utils import _check_tool_leak

    assert _check_tool_leak("<|tool_call|>get_current_time")
    assert _check_tool_leak("<tool_call>get_current_time</tool_call>")
    assert _check_tool_leak('{"tool_calls": [{"function": {"name": "send_email"}}]}')
    assert _check_tool_leak('get_datetime {"timezone": "UTC"}')
    assert not _check_tool_leak("Merhaba, bugün hava güzel.")
    assert not _check_tool_leak("")


def test_parse_leaked_tool_call_recovers_call_text():
    from llm.utils import parse_leaked_tool_call

    call = parse_leaked_tool_call("<|tool_call|>call:read_email{id:5}<tool_call|>")
    assert call is not None
    assert call["function"]["name"] == "read_email"
    args = json.loads(call["function"]["arguments"])
    assert args == {"id": 5}

    call2 = parse_leaked_tool_call('Bazı açıklama metni <|tool_call|>call:read_email{"message_id":"3"}<tool_call|> sonrası')
    assert call2 is not None
    assert json.loads(call2["function"]["arguments"]) == {"message_id": "3"}

    # Gemma channel-tag variants observed in the wild (think-mode leak,
    # 2026-08-22): mangled tags + doubled braces + empty payload.
    call3 = parse_leaked_tool_call("<|tool_call>call:list_notes{{}}<tool_call|>")
    assert call3 is not None
    assert call3["function"]["name"] == "list_notes"
    assert json.loads(call3["function"]["arguments"]) == {}

    # Doubled braces around a real argument payload.
    call4 = parse_leaked_tool_call('<|tool_call|>call:create_note{{"title":"X"}}<tool_call|>')
    assert call4 is not None
    assert json.loads(call4["function"]["arguments"]) == {"title": "X"}

    # Argument payload missing entirely.
    call5 = parse_leaked_tool_call("<|tool_call|>call:list_notes<tool_call|>")
    assert call5 is not None
    assert json.loads(call5["function"]["arguments"]) == {}

    assert parse_leaked_tool_call("Tamamen normal bir mesaj") is None
    assert parse_leaked_tool_call("") is None
    assert parse_leaked_tool_call(None) is None


def test_strip_tool_leaks_removes_fragments():
    from llm.utils import strip_tool_leaks

    assert strip_tool_leaks("<|tool_call|>call:read_email{id:5}<tool_call|>") == ""
    assert strip_tool_leaks("Merhaba <|tool_call|>call:read_email{id:5}<tool_call|> gibi") == "Merhaba gibi"
    assert strip_tool_leaks("<|tool_call>call:list_notes{{}}<tool_call|>") == ""
    assert strip_tool_leaks("") == ""
    assert strip_tool_leaks(None) is None


def test_stream_catches_tool_call_tag_leak_without_firing_tool(monkeypatch, caplog):
    import llm.stream as llm_stream

    calls = []

    async def fake_run_tool(name, params, context=None):
        calls.append(name)
        return "OK", None

    import config as _cfg
    monkeypatch.setattr(_cfg, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _FakeTextStreamClient("<|tool_call|>get_current_time"))
    monkeypatch.setattr(llm_stream, "run_tool", fake_run_tool)

    with caplog.at_level(logging.INFO, logger="piSynapse"):
        events = _collect_stream_events([{"role": "user", "content": "saat kaç"}], intent="action")

    assert calls == []
    assert any("Tool call pattern detected mid-stream" in r.message for r in caplog.records)
    assert any("No tool call found after suppression" in r.message for r in caplog.records)
    assert any(ev.get("done") for ev in events)


def test_chat_plain_text_cannot_fire_tool(monkeypatch, caplog):
    import llm.chat as llm_chat

    calls = []

    async def fake_run_tool(name, params, context=None):
        calls.append(name)
        return "OK", None

    async def fake_llm_request(msgs, *, use_think=False, use_tools=True, tool_list=None, reasoning_effort=None, session_cache_key=None):
        content = '<|tool_call|>send_email {"to": "a@b.c"}'
        return ({"choices": [{"message": {"content": content}}]}, {"content": content}, None)

    import config as _cfg
    monkeypatch.setattr(_cfg, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    monkeypatch.setattr(llm_chat, "run_tool", fake_run_tool)

    with caplog.at_level(logging.INFO, logger="piSynapse"):
        result = asyncio.run(
            llm_chat.chat_with_ollama([{"role": "user", "content": "email gönder"}], intent="action")
        )

    assert calls == []
    assert result["reply"].startswith("<|tool_call|>")
    assert any("tool leak" in r.message for r in caplog.records)


def test_chat_think_retry_preserves_reasoning_effort(monkeypatch):
    """Unified retry design: the non-stream retry fires on leak-text and must
    forward reasoning_effort so litert keeps its thinking budget.
    """
    import llm.chat as llm_chat

    seen = {}

    async def fake_llm_request(msgs, *, use_think=False, use_tools=True, tool_list=None, reasoning_effort=None, session_cache_key=None):
        seen["use_think"] = use_think
        seen["effort"] = reasoning_effort
        content = '<|tool_call|>send_email {"to": "a@b.c"}'
        return ({"choices": [{"message": {"content": content}}]}, {"content": content}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    asyncio.run(
        llm_chat.chat_with_ollama(
            [{"role": "user", "content": "email gönder"}],
            intent="action", reasoning_effort="high",
        )
    )
    assert seen["use_think"] is True
    assert seen["effort"] == "high"


def test_chat_no_retry_on_plain_answer_without_leak(monkeypatch):
    """A legitimate plain first answer (no leak) must not pay for an extra
    think-mode LLM call.
    """
    import llm.chat as llm_chat

    calls = []

    async def fake_llm_request(msgs, *, use_think=False, **kwargs):
        calls.append(use_think)
        return {"done_reason": "stop"}, {"content": "Merhaba!", "tool_calls": []}, None

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    result = asyncio.run(llm_chat.chat_with_ollama([{"role": "user", "content": "selam"}], intent="action"))
    assert calls == [False]
    assert result["reply"] == "Merhaba!"


def test_stream_litert_leak_retry_recovers_tool_calls(monkeypatch):
    """Parity fix: LiteRT streams get the same think-mode retry as Ollama —
    the retry POST goes to the litert URL with think/effort preserved and the
    recovered tool call is actually executed.
    """
    import llm.stream as llm_stream

    fake = _LeakThenRetryClient("<|tool_call|>get_current_time")
    executed = []

    async def fake_run_tool(name, params, context=None):
        executed.append(name)
        return "OK Current time", None

    async def noop_verification(*args, **kwargs):
        return (None, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)
    monkeypatch.setattr(llm_stream, "run_tool", fake_run_tool)
    monkeypatch.setattr(llm_stream, "run_verification", noop_verification)

    events = _collect_stream_events([{"role": "user", "content": "saat kaç"}], intent="action")

    assert fake.posts, "think-retry POST never fired for litert"
    retry_url, retry_payload = fake.posts[0]
    assert retry_url.endswith("/v1/chat/completions")
    assert "think" not in retry_payload  # litert format: effort, not think flag
    assert retry_payload["reasoning_effort"] == "medium"
    assert executed == ["get_datetime"]
    assert any(ev.get("done") for ev in events)


def test_build_payload_reads_live_sampling_config(monkeypatch):
    monkeypatch.setattr(config, "LLM_TEMPERATURE", 1.2)
    monkeypatch.setattr(config, "LLM_TOP_P", 0.9)
    monkeypatch.setattr(config, "LLM_TOP_K", 80)
    monkeypatch.setattr(config, "LLM_MODEL", "gemma4-e4b")
    payload = _build_payload([{"role": "user", "content": "hi"}], backend="litert", use_tools=False)
    assert payload["temperature"] == 1.2
    assert payload["top_p"] == 0.9
    assert payload["top_k"] == 80
    assert payload["model"] == "gemma4-e4b"


def test_build_payload_reads_live_max_output(monkeypatch):
    monkeypatch.setattr(config, "LLM_MAX_OUTPUT_TOKENS", 4096)
    payload = _build_payload([{"role": "user", "content": "hi"}], backend="litert", use_tools=False)
    assert payload["max_tokens"] == 4096
    assert payload["max_completion_tokens"] == 4096


def test_ollama_payload_includes_num_predict(monkeypatch):
    """Parity fix: MAX_OUTPUT_TOKENS must reach Ollama as options.num_predict,
    not be silently ignored on the main chat path.
    """
    monkeypatch.setattr(config, "LLM_MAX_OUTPUT_TOKENS", 777)
    payload = _build_payload([{"role": "user", "content": "hi"}], backend="ollama", use_tools=False)
    assert payload["options"]["num_predict"] == 777


def test_litert_payload_includes_max_completion_tokens(monkeypatch):
    """Parity counterpart: the same setting reaches LiteRT via max_completion_tokens."""
    monkeypatch.setattr(config, "LLM_MAX_OUTPUT_TOKENS", 512)
    payload = _build_payload([{"role": "user", "content": "hi"}], backend="litert", use_tools=False)
    assert payload["max_tokens"] == 512
    assert payload["max_completion_tokens"] == 512


def test_contextual_email_followup_positive():
    history = [
        {"role": "assistant", "content": "İşte son e-postalar:\n1. Gönderen: Ollama — Konu: DeepSeek — Özet: ..."},
        {"role": "user", "content": "başka şey sordum"},
    ]
    assert contextual_email_followup("Ollama'dan geleni detaylı anlat", history)
    assert contextual_email_followup("o epostanın içeriğini oku bana", history)


def test_contextual_email_followup_negative():
    history = [{"role": "assistant", "content": "Bugün hava 24 derece olacak."}]
    assert not contextual_email_followup("Ollama'dan geleni detaylı anlat", history)
    assert not contextual_email_followup("Python'da dict nasıl birleştirilir?", history)


def test_is_context_overflow():
    assert _is_context_overflow(RuntimeError("INVALID_ARGUMENT: Input token ids are too long. Exceeding the maximum number of tokens allowed: 5056 >= 6144"))
    assert _is_context_overflow(RuntimeError("context length exceeded"))
    assert not _is_context_overflow(RuntimeError("connection refused"))
    # LiteRT parse failures must NOT be misclassified as overflow (2026-11-18):
    assert not _is_context_overflow(RuntimeError("INVALID_ARGUMENT: Failed to parse tool calls from code block: call:save_memory{{\"content\": \"x\"}}"))


def test_shrink_tool_responses_truncates():
    msgs = [{"role": "tool", "tool_name": "read_email", "content": "H" * 400 + "M" * 1200 + "T" * 200}]
    _shrink_tool_responses(msgs)
    out = msgs[0]["content"]
    # Head+tail preserved with an explicit elision marker between them.
    assert out.startswith("H" * 400)
    assert out.endswith("T" * 200)
    assert "characters skipped in the middle" in out
    assert "1200" in out  # the skipped count is stated

    short = [{"role": "tool", "tool_name": "list_emails", "content": "short"}]
    _shrink_tool_responses(short)
    assert short[0]["content"] == "short"


def test_shrink_json_list_cuts_at_element_boundary():
    items = [{"id": i, "subject": f"mail {i}"} for i in range(30)]
    msgs = [{"role": "tool", "tool_name": "list_emails",
             "content": json.dumps(items, ensure_ascii=False)}]
    _shrink_tool_responses(msgs)
    out = msgs[0]["content"]
    assert out.startswith("[")  # still element-shaped, not cut mid-JSON
    assert "more items skipped" in out
    assert "22" in out  # skipped count stated
    # Kept part is itself valid JSON.
    kept = json.loads(out.split("\n[...")[0])
    assert len(kept) == 8


def test_shrink_json_dict_cuts_at_key_boundary():
    data = {f"key_{i}": f"value {i} " + "v" * 40 for i in range(20)}
    msgs = [{"role": "tool", "tool_name": "search_notes",
             "content": json.dumps(data, ensure_ascii=False)}]
    assert len(msgs[0]["content"]) > 600  # over the compaction threshold
    _shrink_tool_responses(msgs)
    out = msgs[0]["content"]
    assert "more keys skipped" in out
    kept = json.loads(out.split("\n[...")[0])
    assert len(kept) == 8


def test_shrink_small_json_untouched():
    msgs = [{"role": "tool", "tool_name": "list_tasks", "content": json.dumps([{"id": 1}, {"id": 2}])}]
    _shrink_tool_responses(msgs)
    assert msgs[0]["content"] == json.dumps([{"id": 1}, {"id": 2}])


def test_shrink_non_tool_messages_untouched():
    msgs = [{"role": "user", "content": "x" * 3000}]
    _shrink_tool_responses(msgs)
    assert msgs[0]["content"] == "x" * 3000


def test_http_error_detail_extracts_response_body():
    import httpx

    import llm.chat as llm_chat

    req = httpx.Request("POST", "http://localhost/x")
    resp = httpx.Response(500, request=req, content=b'{"error": "Input token ids are too long"}')
    err = httpx.HTTPStatusError("Server error '500'", request=req, response=resp)
    detail = llm_chat._http_error_detail(err)
    assert "too long" in detail

    assert llm_chat._http_error_detail(RuntimeError("no response attr")) == ""


def test_trim_fits_context_by_dropping_oldest():
    sys_msg = {"role": "system", "content": "system " * 200}           # ~200 tokens
    history = [{"role": "user", "content": f"u{i} " * 100} for i in range(6)]
    messages = [sys_msg] + history

    trimmed = trim_messages_for_context(messages, context_window=512, reserved_output=64)
    assert trimmed[0] is sys_msg
    assert trimmed[-1] == history[-1]
    assert len(trimmed) < len(messages)


def test_trim_keeps_current_user_message_when_tight():
    sys_msg = {"role": "system", "content": "sys " * 500}              # ~500 tokens
    user = {"role": "user", "content": "current request " * 20}
    history = [{"role": "user", "content": "old " * 200}, {"role": "assistant", "content": "old reply " * 200}]
    messages = [sys_msg] + history + [user]

    trimmed = trim_messages_for_context(messages, context_window=1024, reserved_output=128)
    assert trimmed[-1] == user
    assert trimmed[0] is sys_msg


def test_trim_drops_orphaned_tool_messages_at_boundary():
    sys_msg = {"role": "system", "content": "sys " * 100}
    # A tool result whose assistant caller is older and dropped
    messages = [
        sys_msg,
        {"role": "user", "content": "a " * 300},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x", "arguments": "{}"}, "id": "c1"}]},
        {"role": "tool", "content": "tool result " * 50, "tool_call_id": "c1"},
        {"role": "user", "content": "b " * 300},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "y", "arguments": "{}"}, "id": "c2"}]},
        {"role": "tool", "content": "tool result " * 50, "tool_call_id": "c2"},
    ]
    trimmed = trim_messages_for_context(messages, context_window=700, reserved_output=64)
    assert trimmed[0] is sys_msg
    assert not trimmed[1].get("role") == "tool" or trimmed[1].get("tool_call_id", "") not in ("c1",)


def test_trim_keeps_chain_intact_when_fits():
    sys_msg = {"role": "system", "content": "sys " * 50}
    messages = [
        sys_msg,
        {"role": "user", "content": "ok"},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x", "arguments": "{}"}, "id": "c1"}]},
        {"role": "tool", "content": "result", "tool_call_id": "c1"},
    ]
    trimmed = trim_messages_for_context(messages, context_window=2048, reserved_output=128)
    assert trimmed == messages


def test_stream_forwards_tool_group_to_build_full_messages(monkeypatch):
    """chat_with_ollama_stream must forward tool_group into
    _build_full_messages so the group-specific system prompt (e.g. the
    email list-number convention) is used — not just the tool filter.
    """
    import llm.stream as llm_stream

    captured = {}

    async def fake_build(messages, memories, summary, session_id, tool_group=None, user_id="default"):
        captured["tool_group"] = tool_group
        return [{"role": "user", "content": "hi"}]

    monkeypatch.setattr(llm_stream, "_build_full_messages", fake_build)
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _FakeStreamClient())
    async def _noop(*a, **k):
        return (None, None)
    monkeypatch.setattr(llm_stream, "run_verification", _noop)

    _collect_stream_events([{"role": "user", "content": "hi"}], intent="action", tool_group="email")

    assert captured.get("tool_group") == "email"


def test_stream_defaults_tool_group_to_none(monkeypatch):
    """Without an explicit tool_group, _build_full_messages must be called
    with tool_group=None (full default system prompt).
    """
    import llm.stream as llm_stream

    captured = {}

    async def fake_build(messages, memories, summary, session_id, tool_group=None, user_id="default"):
        captured["tool_group"] = tool_group
        return [{"role": "user", "content": "hi"}]

    monkeypatch.setattr(llm_stream, "_build_full_messages", fake_build)
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _FakeStreamClient())
    async def _noop(*a, **k):
        return (None, None)
    monkeypatch.setattr(llm_stream, "run_verification", _noop)

    _collect_stream_events([{"role": "user", "content": "hi"}], intent="action")

    assert captured.get("tool_group") is None


def test_stream_ollama_error_line_surfaces_as_error_event(monkeypatch):
    """Parity fix: Ollama mid-stream {"error": ...} NDJSON lines must surface
    as an error event instead of being silently ignored.
    """
    import llm.stream as llm_stream

    class _ErrResp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            yield '{"message":{"content":"par"},"done":false}'
            yield '{"error":"model runner has unexpectedly stopped"}'

    class _Client:
        def stream(self, method, url, json=None, headers=None):
            return _ErrResp()

    monkeypatch.setattr(config, "LLM_BACKEND", "ollama")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _Client())

    events = _collect_stream_events([{"role": "user", "content": "selam"}], intent="action")

    assert any("error" in ev for ev in events)


def test_normalize_litert_preserves_tool_name():
    from llm.payload import _normalize_messages_for_backend

    msgs = [
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x", "arguments": "{}"}}]},
        {"role": "tool", "tool_name": "x", "tool_call_id": "c1", "content": "42"},
    ]
    out = _normalize_messages_for_backend(msgs, backend="litert")
    assert out[1]["tool_name"] == "x"
    assert out[1]["name"] == "x"
    assert out[1]["tool_call_id"] == "c1"


def test_merge_indexless_single_call_accumulates():
    from llm.stream import _merge_tool_calls

    acc = [{"function": {"name": "send_email", "arguments": '{"to": "a'}}]
    tc = [{"function": {"arguments": '@x.com"}'}}]
    out = _merge_tool_calls(acc, tc)
    assert out[0]["function"] == {"name": "send_email", "arguments": '{"to": "a@x.com"}'}


def test_merge_indexless_multi_call_falls_back_to_replace():
    from llm.stream import _merge_tool_calls

    acc = [{"function": {"name": "a", "arguments": "{}"}}]
    tc = [{"function": {"name": "b"}}, {"function": {"name": "c"}}]
    assert _merge_tool_calls(acc, tc) == tc


def test_trim_never_splits_tool_triples():
    sys_msg = {"role": "system", "content": "sys " * 50}

    def _triple(tag, size=120):
        return [
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": tag, "arguments": "{}"}, "id": tag}]},
            {"role": "tool", "content": f"result {tag} " * size, "tool_call_id": tag},
        ]

    messages = [sys_msg, {"role": "user", "content": "q0"}] + _triple("a") + _triple("b") + [{"role": "user", "content": "q now"}]
    trimmed = trim_messages_for_context(messages, context_window=700, reserved_output=64)
    assert trimmed[0] is sys_msg
    assert trimmed[-1]["content"] == "q now"
    roles = [(m.get("role"), bool(m.get("tool_calls"))) for m in trimmed[1:]]
    # No leading orphan tool; every kept assistant-call is followed by results.
    assert not (roles and roles[0][0] == "tool")
    for i, (role, has_tc) in enumerate(roles):
        if role == "assistant" and has_tc:
            assert i + 1 < len(roles) and roles[i + 1][0] == "tool"


def test_parse_leaked_tool_call_literals():
    from llm.utils import parse_leaked_tool_call

    call = parse_leaked_tool_call('<|tool_call|>call:create_task{title:"Buy milk", priority:3, done:true, due:null, ratio:0.5}<tool_call|>')
    import json
    args = json.loads(call["function"]["arguments"])
    assert args == {"title": "Buy milk", "priority": 3, "done": True, "due": None, "ratio": 0.5}


def test_format_weather_summary_both_branches():
    from weather import format_weather_summary

    assert format_weather_summary(
        {"city": "Ankara", "temp_c": 20, "condition": "açık", "feels_c": 18}
    ) == "Ankara: 20°C, açık, feels like 18°C"
    assert format_weather_summary(
        {"city": "Ankara", "temp_c": 20, "condition": "açık", "feels_c": None}
    ) == "Ankara: 20°C, açık"


def test_litert_payload_carries_namespaced_session_key():
    from llm.payload import _build_payload, litert_cache_key

    assert litert_cache_key("alice", "s1") == "alice:s1"
    assert litert_cache_key(None, "s1") == "default:s1"
    payload = _build_payload(
        [{"role": "user", "content": "hi"}], backend="litert",
        session_cache_key=litert_cache_key("alice", "s1"),
    )
    assert payload["session_id"] == "alice:s1"
    # Ollama path never carries the litert-only key.
    payload = _build_payload(
        [{"role": "user", "content": "hi"}], backend="ollama",
        session_cache_key=litert_cache_key("alice", "s1"),
    )
    assert "session_id" not in payload
    # Absent key: wire-compatible with the old payloads.
    payload = _build_payload([{"role": "user", "content": "hi"}], backend="litert")
    assert "session_id" not in payload


# ── Aşama 2 item 2: continuation-aware truncation retry (stream + non-stream) ──

class _SSELinesResp:
    """Fake SSE response from explicit (chunk, finish_reason) lines."""

    def __init__(self, lines):
        self._lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aiter_bytes(self):
        async for line in self.aiter_lines():
            yield line.encode("utf-8") + b"\n"


def _sse_chunk(text="", finish=None):
    delta = {"content": text} if text else {}
    return f'data: {json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]})}'


class _TruncateThenContinueClient:
    """Round 1: cut-off answer (finish_reason=length). Round 2: continuation.

    Captures every stream() payload so tests can assert the continuation
    anchor (partial assistant message + user note) actually reached the wire.
    """

    def __init__(self, partial, continuation, second_finish="stop"):
        self.partial, self.continuation = partial, continuation
        self.second_finish = second_finish
        self.requests = []
        self._round = 0

    def stream(self, method, url, json=None, headers=None):
        self.requests.append(json)
        round_ = self._round
        self._round += 1
        if round_ == 0:
            lines = [_sse_chunk(self.partial), _sse_chunk(finish="length"), "data: [DONE]"]
        else:
            lines = [_sse_chunk(self.continuation), _sse_chunk(finish=self.second_finish), "data: [DONE]"]
        return _SSELinesResp(lines)


def test_stream_truncation_retry_anchors_partial(monkeypatch):
    """A length-cut final answer must be anchored (assistant partial + user
    note) and the round retried once; the user sees partial + continuation
    as one coherent stream.
    """
    import llm.stream as llm_stream

    partial = "1. Elma\n2. Armut\n3."
    continuation = " Kiraz\n4. İncir."
    fake = _TruncateThenContinueClient(partial, continuation)
    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)

    events = _collect_stream_events(
        [{"role": "user", "content": "1'den 4'e meyveleri listele"}],
        intent="action", tool_group="notes",
    )

    assert len(fake.requests) == 2
    retry_msgs = fake.requests[1]["messages"]
    assert {"role": "assistant", "content": partial} in retry_msgs
    note = next(m for m in retry_msgs if m.get("role") == "user" and "cut off" in m.get("content", ""))
    assert "Continue where you left off" in note["content"]
    text = "".join(e.get("token", "") for e in events)
    assert text == partial + continuation
    assert any(e.get("done") for e in events)


def test_stream_truncation_retry_pure_chat_without_tool_msgs(monkeypatch):
    """Pure-chat rounds (no tools, no tool msgs) get the same retry — the old
    guard required non-empty current_msgs, so a cut-off plain answer could
    never recover.
    """
    import llm.stream as llm_stream

    partial = "Bu sorunun çözümü adım adım şöyle: önce verileri toplarız, sonra"
    fake = _TruncateThenContinueClient(partial, " modeli eğitiriz ve sonucu değerlendiririz.")
    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)

    events = _collect_stream_events(
        [{"role": "user", "content": "uzun bir cevap yaz"}],
        intent="question", tool_group=None,
    )
    assert len(fake.requests) == 2
    text = "".join(e.get("token", "") for e in events)
    assert text.startswith(partial)
    assert any(e.get("done") for e in events)


def test_stream_truncation_second_cut_delivers_what_we_have(monkeypatch):
    """If the continuation round also cuts, we stop (no loop) and deliver
    partial + fragment instead of regenerating forever.
    """
    import llm.stream as llm_stream

    partial = "1. Elma\n2."
    fragment = " Armut\n3."
    fake = _TruncateThenContinueClient(partial, fragment, second_finish="length")
    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)

    events = _collect_stream_events(
        [{"role": "user", "content": "listele"}], intent="action", tool_group="notes",
    )
    assert len(fake.requests) == 2  # one retry only
    text = "".join(e.get("token", "") for e in events)
    assert text == partial + fragment
    assert any(e.get("done") for e in events)


def test_chat_truncation_retry_parity(monkeypatch):
    """Non-stream parity: a length-cut answer is anchored + retried once and
    the returned reply is partial + continuation as ONE text.
    """
    import llm.chat as llm_chat

    partial = "1. Elma\n2. Armut\n3."
    continuation = "Kiraz\n4. İncir."
    calls = []

    async def fake_llm_request(msgs, **kwargs):
        calls.append(msgs)
        if len(calls) == 1:
            return ({"done_reason": "length"}, {"content": partial, "tool_calls": []}, None)
        return ({"done_reason": "stop"}, {"content": continuation, "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "1'den 4'e meyveleri listele"}],
        intent="action", tool_group="notes",
    ))

    assert len(calls) == 2
    assert {"role": "assistant", "content": partial} in calls[1]
    note = next(m for m in calls[1] if m.get("role") == "user" and "cut off" in m.get("content", ""))
    assert "Continue where you left off" in note["content"]
    assert result["reply"] == partial + "\n" + continuation


def test_chat_truncation_second_cut_accumulates(monkeypatch):
    """A still-truncated continuation round delivers partial + fragment and
    never loops a third time.
    """
    import llm.chat as llm_chat

    partial = "1. Elma\n2."
    fragment = "Armut\n3."
    calls = []

    async def fake_llm_request(msgs, **kwargs):
        calls.append(msgs)
        if len(calls) == 1:
            return ({"done_reason": "length"}, {"content": partial, "tool_calls": []}, None)
        return ({"done_reason": "length"}, {"content": fragment, "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "listele"}], intent="action", tool_group="notes",
    ))
    assert len(calls) == 2
    assert result["reply"] == partial + "\n" + fragment


def test_chat_no_truncation_retry_on_complete_answer(monkeypatch):
    """A complete answer (stop, no dangling marker) must not pay for a retry
    round — exactly one LLM call.
    """
    import llm.chat as llm_chat

    calls = []

    async def fake_llm_request(msgs, **kwargs):
        calls.append(msgs)
        return ({"done_reason": "stop"}, {"content": "Tam bir cevap.", "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "selam"}], intent="action", tool_group="notes",
    ))
    assert len(calls) == 1
    assert result["reply"] == "Tam bir cevap."


def test_stream_length_cut_with_empty_partial_yields_fallback(monkeypatch):
    """done_reason=length with NOTHING generated (thinking ate the budget)
    must yield the localized fallback, not an empty bubble — and no retry
    round (there is nothing to anchor).
    """
    import llm.stream as llm_stream

    class _EmptyLenClient:
        def __init__(self):
            self.calls = 0

        def stream(self, method, url, json=None, headers=None):
            self.calls += 1
            return _SSELinesResp([
                _sse_chunk(finish="length"), "data: [DONE]",
            ])

    fake = _EmptyLenClient()
    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)

    events = _collect_stream_events(
        [{"role": "user", "content": "uzun cevap"}], intent="action", tool_group="notes",
    )
    assert fake.calls == 1
    text = "".join(e.get("token", "") for e in events)
    assert text.strip()  # fallback, not empty
    assert any(e.get("done") for e in events)


def test_chat_length_cut_with_empty_partial_returns_fallback(monkeypatch):
    import llm.chat as llm_chat

    calls = []

    async def fake_llm_request(msgs, **kwargs):
        calls.append(msgs)
        return ({"done_reason": "length"}, {"content": "", "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "uzun cevap"}], intent="action", tool_group="notes",
    ))
    assert len(calls) == 1  # no retry — nothing to anchor
    assert result["reply"].strip()  # friendly fallback, not an empty reply


# ── Aşama 2 item 1: runtime overflow / empty-after-tool (non-stream parity) ──

def _tool_call_msg(name="list_notes", args="{}", cid="c1"):
    return {"content": "", "tool_calls": [{"id": cid, "type": "function",
                                           "function": {"name": name, "arguments": args}}]}


def test_chat_overflow_error_shrinks_and_retries(monkeypatch):
    """A real-shaped litert overflow error (engine text inside the err
    string, as _llm_request now carries the HTTP body) triggers one
    shrink+retry in the NON-STREAM path — parity with the stream net.
    """
    import llm.chat as llm_chat

    calls = []
    big_tool_result = "R" * 1500

    async def fake_tool(name, params, context=None):
        return big_tool_result, None

    async def fake_verify(*a, **k):
        return (None, None)

    async def fake_req(msgs, **kwargs):
        calls.append(msgs)
        if len(calls) == 1:
            return ({"done_reason": "tool_calls"}, _tool_call_msg(), None)
        if len(calls) == 2:
            return (None, None,
                    "litert connection error | {\"error\": {\"message\": "
                    "\"INVALID_ARGUMENT: Input token ids are too long. "
                    "Exceeding the maximum number of tokens allowed: 14417 >= 8192\"}}")
        return ({"done_reason": "stop"}, {"content": "İşte notların özeti.", "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_req)
    monkeypatch.setattr(llm_chat, "run_tool", fake_tool)
    monkeypatch.setattr(llm_chat, "run_verification", fake_verify)

    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "notlarımı listele"}], intent="action", tool_group="notes",
    ))

    assert len(calls) == 3
    # The retry round saw the COMPACTED tool result (marker + head+tail).
    tool_msg = next(m for m in calls[2] if m.get("role") == "tool")
    assert "characters skipped in the middle" in tool_msg["content"]
    assert result["reply"] == "İşte notların özeti."


def test_chat_empty_after_tool_shrinks_and_retries(monkeypatch):
    """A completely empty generation after a tool round is usually context
    pressure — compact once and retry (stream parity); a second empty round
    returns the localized fallback instead of an empty bubble.
    """
    import llm.chat as llm_chat

    calls = []
    big_tool_result = "R" * 1500

    async def fake_tool(name, params, context=None):
        return big_tool_result, None

    async def fake_verify(*a, **k):
        return (None, None)

    async def fake_req(msgs, **kwargs):
        calls.append(msgs)
        if len(calls) == 1:
            return ({"done_reason": "tool_calls"}, _tool_call_msg(), None)
        if len(calls) == 2:
            return ({"done_reason": "stop"}, {"content": "", "tool_calls": []}, None)
        return ({"done_reason": "stop"}, {"content": "Tamamlandı.", "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_req)
    monkeypatch.setattr(llm_chat, "run_tool", fake_tool)
    monkeypatch.setattr(llm_chat, "run_verification", fake_verify)

    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "notlarımı listele"}], intent="action", tool_group="notes",
    ))
    assert len(calls) == 3
    tool_msg = next(m for m in calls[2] if m.get("role") == "tool")
    assert "characters skipped in the middle" in tool_msg["content"]
    assert result["reply"] == "Tamamlandı."


def test_chat_empty_after_tool_second_empty_returns_fallback(monkeypatch):
    import llm.chat as llm_chat

    calls = []

    async def fake_tool(name, params, context=None):
        return "R" * 1500, None

    async def fake_verify(*a, **k):
        return (None, None)

    async def fake_req(msgs, **kwargs):
        calls.append(msgs)
        if len(calls) == 1:
            return ({"done_reason": "tool_calls"}, _tool_call_msg(), None)
        return ({"done_reason": "stop"}, {"content": "", "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_req)
    monkeypatch.setattr(llm_chat, "run_tool", fake_tool)
    monkeypatch.setattr(llm_chat, "run_verification", fake_verify)

    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "notlarımı listele"}], intent="action", tool_group="notes",
    ))
    assert len(calls) == 3  # one retry only, no loop
    assert result["reply"].strip()  # localized fallback, never an empty reply


def test_stream_overflow_500_body_triggers_shrink_retry(monkeypatch):
    """END-TO-END stream parity with the REAL error shape: piServe answers a
    context overflow with HTTP 500 + the engine text in the body. The stream
    must extract the body (raise_for_status alone hides it), classify it as
    overflow, shrink and retry once.
    """
    import httpx

    import llm.stream as llm_stream

    overflow_body = ('{"error": {"message": "INVALID_ARGUMENT: Input token ids are too long. '
                     'Exceeding the maximum number of tokens allowed: 14417 >= 8192"}}')

    class _OverflowResp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def raise_for_status(self):
            req = httpx.Request("POST", "http://localhost:9379/v1/chat/completions")
            resp = httpx.Response(500, request=req, content=overflow_body.encode())
            raise httpx.HTTPStatusError("Server error '500 Internal Server Error'", request=req, response=resp)

        async def aread(self):
            return overflow_body.encode()

    class _ToolThenOkClient:
        def __init__(self):
            self.calls = 0
            self.requests = []

        def stream(self, method, url, json=None, headers=None):
            self.calls += 1
            self.requests.append(json)
            if self.calls == 1:
                lines = [
                    'data: {"choices":[{"delta":{"tool_calls":[{"id":"c1","type":"function","function":{"name":"list_notes","arguments":"{}"}}]},"finish_reason":null}]}',
                    'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}',
                    "data: [DONE]",
                ]
                return _SSELinesResp(lines)
            if self.calls == 2:
                return _OverflowResp()
            return _SSELinesResp([
                _sse_chunk("İşte notların özeti."), _sse_chunk(finish="stop"), "data: [DONE]",
            ])

    fake = _ToolThenOkClient()

    async def fake_tool(name, params, context=None):
        return "R" * 1500, None

    async def fake_verify(*a, **k):
        return (None, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)
    monkeypatch.setattr(llm_stream, "run_tool", fake_tool)
    monkeypatch.setattr(llm_stream, "run_verification", fake_verify)

    events = _collect_stream_events(
        [{"role": "user", "content": "notlarımı listele"}], intent="action", tool_group="notes",
    )
    assert fake.calls == 3
    assert any(e.get("gen_retry", {}).get("reason") == "overflow" for e in events)
    # The retry round saw the compacted tool result.
    tool_msg = next(m for m in fake.requests[2]["messages"] if m.get("role") == "tool")
    assert "characters skipped in the middle" in tool_msg["content"]
    text = "".join(e.get("token", "") for e in events)
    assert text == "İşte notların özeti."
    assert any(e.get("done") for e in events)


# ── Usage plumbing (2026-12-15): exact token counts reach the app layer ──────

def test_normalize_usage_backends():
    from llm.utils import _normalize_usage
    # piServe/litert: OpenAI-style usage block on the response.
    assert _normalize_usage({"usage": {"prompt_tokens": 22, "completion_tokens": 13}}) == {
        "prompt_tokens": 22, "completion_tokens": 13}
    # Usage dict passed directly.
    assert _normalize_usage({"prompt_tokens": 5}) == {"prompt_tokens": 5}
    # Ollama: prompt_eval_count/eval_count on the final response.
    assert _normalize_usage({"prompt_eval_count": 100, "eval_count": 9}) == {
        "prompt_tokens": 100, "completion_tokens": 9}
    # Nothing usable.
    assert _normalize_usage({}) is None
    assert _normalize_usage(None) is None
    assert _normalize_usage("nope") is None


def test_chat_result_carries_usage(monkeypatch):
    import llm.chat as llm_chat

    async def fake_llm_request(msgs, **kwargs):
        return ({"done_reason": "stop", "usage": {"prompt_tokens": 41, "completion_tokens": 6}},
                {"content": "Tamam.", "tool_calls": []}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "selam"}], intent="action", tool_group="notes",
    ))
    assert result["usage"] == {"prompt_tokens": 41, "completion_tokens": 6}


def test_stream_done_event_carries_usage(monkeypatch):
    import llm.stream as llm_stream

    class _UsageClient:
        def stream(self, method, url, json=None, headers=None):
            return _SSELinesResp([
                _sse_chunk("Merhaba!"),
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}], "usage": {"prompt_tokens": 42, "completion_tokens": 7}}',
                "data: [DONE]",
            ])

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _UsageClient())
    events = _collect_stream_events(
        [{"role": "user", "content": "selam"}], intent="action", tool_group="notes",
    )
    done = next(e for e in events if e.get("done"))
    assert done["usage"] == {"prompt_tokens": 42, "completion_tokens": 7}


# ── Field bug 2026-12-15: pure-chat tool simulation must escalate, not die ────
# Live turn: 'mozilladan gelenin tümünü oku' classified intent=question (tools
# disabled, hint not armed). The model simulated read_email(...) in plain text;
# the round was suppressed and died on the empty fallback. A leaked tool-call
# pattern in a pure-chat round now escalates (redo with the smallest toolset,
# gen_retry resets the client bubble) — the leaked text is never executed.

class _LeakThenEscalateClient:
    """Round 1 (no tools): leaks `read_email(5)` as plain text in two chunks
    (early flush happens before the '(' completes the pattern). Round 2
    (escalated, tools attached): structured read_email call. Round 3: reply.
    """

    def __init__(self):
        self.rounds_seen = []
        self._round = 0

    def stream(self, method, url, json=None, headers=None):
        self.rounds_seen.append(bool(json and json.get("tools")))
        r = self._round
        self._round += 1
        if r == 0:
            lines = [_sse_chunk("Şimdi okuyorum: read_email"),
                     _sse_chunk("(5) numarasını çağırıyorum."),
                     _sse_chunk(finish="stop"), "data: [DONE]"]
        elif r == 1:
            lines = [
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"read_email","arguments":""}}]},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"message_id\\": \\"5\\"}"}}]},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}',
                "data: [DONE]",
            ]
        else:
            lines = [_sse_chunk("Mozilla e-postasının tam metni: katkıda bulunmadığınızı görüyoruz."),
                     _sse_chunk(finish="stop"), "data: [DONE]"]
        return _SSELinesResp(lines)


def test_stream_pure_chat_read_action_arms_hint_and_escalates(monkeypatch):
    import llm.stream as llm_stream

    fake = _LeakThenEscalateClient()
    executed = []

    async def fake_run_tool(name, params, context=None):
        executed.append((name, params))
        return "MOZILLA TAM METİN", None

    async def fake_verify(*a, **k):
        return (None, None)

    import prompt as prompt_mod

    async def _empty_emails(session_id, user_id="default"):
        return []

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)
    monkeypatch.setattr(llm_stream, "run_tool", fake_run_tool)
    monkeypatch.setattr(llm_stream, "run_verification", fake_verify)
    monkeypatch.setattr(prompt_mod, "get_email_context", _empty_emails)

    events = _collect_stream_events(
        [{"role": "user", "content": "mozilladan gelenin tümünü oku"}],
        intent="question", tool_group=None,
    )

    # Round 1 offered no tools; the escalated rounds did.
    assert fake.rounds_seen[0] is False  # pure-chat round offered no tools
    assert all(fake.rounds_seen[1:])
    assert any(e.get("gen_retry", {}).get("reason") == "tools_escalated" for e in events)
    # The leaked text never executed; the structured redo call did.
    assert executed and executed[0][0] == "read_email"
    text = "".join(e.get("token", "") for e in events)
    assert "Mozilla e-postasının tam metni" in text
    assert "read_emailread_email" not in text  # no suppression garble


def test_stream_suppressed_round_no_duplicate_yield(monkeypatch):
    """Tools round: leak pattern completes AFTER early tokens already flushed
    and neither think-retry nor leaked-parse recovers a call. The terminal
    stripped text must NOT be re-yielded on top of the flushed prefix.
    """
    import llm.stream as llm_stream

    class _LateLeakClient(_FakeTextStreamClient):
        pass

    fake = _FakeTextStreamClient("Önce bunu söyleyeyim: read_email(5) çağırıyorum ve devam ediyorum.")
    posts = []

    async def fake_post(url, json=None):
        posts.append(url)

        class _R:
            def raise_for_status(self):
                return None

            def json(self):
                return {"choices": [{"message": {"content": "yine sızıntı read_email(5)", "tool_calls": []}}]}

        return _R()

    fake.post = fake_post

    async def fake_run_tool(name, params, context=None):
        raise AssertionError("leaked text must never execute")

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)
    monkeypatch.setattr(llm_stream, "run_tool", fake_run_tool)

    events = _collect_stream_events(
        [{"role": "user", "content": "postaları oku"}], intent="action", tool_group="email",
    )
    text = "".join(e.get("token", "") for e in events)
    # Flushed prefix appears exactly once — no stripped re-yield duplication.
    assert text.count("Önce bunu söyleyeyim") == 1
    assert text.count("read_email") == 1


def test_prompt_preserves_original_list_numbers():
    """Field bug 2026-12-15 (wrong email read): the system prompt told the
    model to renumber items consecutively and ignore tool-output numbers,
    so the user's '3.' (presented bullet) and read_email's list number
    diverged. The prompt must now demand ORIGINAL numbers verbatim.
    """
    from prompt import get_system_prompt, get_tool_system_prompt

    main = get_system_prompt()
    assert "ORIGINAL list number" in main
    assert "never renumber consecutively" in main
    assert "CONSECUTIVELY starting at 1" not in main

    email_prompt = get_tool_system_prompt("email")
    assert "never renumber consecutively" in email_prompt
    assert "do NOT copy any" not in email_prompt


def test_should_arm_tool_hint_read_actions():
    """Field bug 2026-12-15: 'mozilladan gelenin tümünü oku' hit NO keyword
    group (bare 'oku' is in no list), so the pure-chat gate stayed closed
    and the model simulated the tool call in text. Read/display actions in
    the USER's own words arm the hint; innocent chat never does.
    """
    from llm.utils import should_arm_tool_hint

    assert should_arm_tool_hint("mozilladan gelenin tümünü oku") is True
    assert should_arm_tool_hint("3. mailin tümünü okur musun") is True
    assert should_arm_tool_hint("bunu oku") is True
    assert should_arm_tool_hint("read the whole email") is True
    assert should_arm_tool_hint("show me the last one") is True

    assert should_arm_tool_hint("selam") is False
    assert should_arm_tool_hint("nasılsın") is False
    assert should_arm_tool_hint("bana bir hikaye anlat") is False
    assert should_arm_tool_hint("") is False
    # 'okul' (school) must not false-positive on the 'oku' stem.
    assert should_arm_tool_hint("okul nasıl gidiyor") is False


# ── Field bug 2026-12-15 (retest): think-on pure chat must still escalate ─────
# With think enabled the model plans in the reasoning channel and emits the
# TOOL_NEEDED marker as content. The hatch used to be gated on `not think`,
# so the marker leaked as the final answer and nothing executed. The marker
# is an explicit escape verb in the USER's tool-domain request — think mode
# no longer disables the hatch (reasoning-channel mentions alone never
# trigger it; only the content marker / leaked call do).

class _ThinkMarkerClient:
    """Round 1 (think on, no tools): reasoning scaffold + TOOL_NEEDED marker
    as content. Round 2 (escalated): structured read_email. Round 3: reply.
    """

    def __init__(self):
        self._round = 0

    def stream(self, method, url, json=None, headers=None):
        r = self._round
        self._round += 1
        if r == 0:
            lines = [
                'data: {"choices":[{"delta":{"reasoning_content":"Thinking Process:\\n\\n1. Analyze the request."},"finish_reason":null}]}',
                _sse_chunk("TOOL_NEEDED"),
                _sse_chunk(finish="stop"),
                "data: [DONE]",
            ]
        elif r == 1:
            lines = [
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"read_email","arguments":""}}]},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"message_id\\": \\"5\\"}"}}]},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}',
                "data: [DONE]",
            ]
        else:
            lines = [_sse_chunk("Mozilla e-postasının tam metni özeti."),
                     _sse_chunk(finish="stop"), "data: [DONE]"]
        return _SSELinesResp(lines)


def test_stream_think_mode_pure_chat_marker_escalates(monkeypatch):
    import llm.stream as llm_stream
    import prompt as prompt_mod

    fake = _ThinkMarkerClient()
    executed = []

    async def fake_run_tool(name, params, context=None):
        executed.append(name)
        return "MOZILLA TAM METİN", None

    async def fake_verify(*a, **k):
        return (None, None)

    async def _empty_emails(session_id, user_id="default"):
        return []

    monkeypatch.setattr(config, "LLM_BACKEND", "litert")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: fake)
    monkeypatch.setattr(llm_stream, "run_tool", fake_run_tool)
    monkeypatch.setattr(llm_stream, "run_verification", fake_verify)
    monkeypatch.setattr(prompt_mod, "get_email_context", _empty_emails)

    events = _collect_stream_events(
        [{"role": "user", "content": "mozilladan gelenin tümünü oku"}],
        intent="question", tool_group=None, think=True,
    )
    assert any(e.get("gen_retry", {}).get("reason") == "tools_escalated" for e in events)
    assert executed == ["read_email"]
    text = "".join(e.get("token", "") for e in events)
    assert "Mozilla e-postasının tam metni özeti." in text
    assert "TOOL_NEEDED" not in text
    done = events[-1]
    assert not done.get("reasoning", "").startswith("Thinking Process:")


def test_clean_reasoning_strips_thinking_process_header():
    from llm.utils import clean_reasoning

    assert clean_reasoning("Thinking Process:\n\n1. Analyze the request.") == "1. Analyze the request."
    assert clean_reasoning("  Thinking Process:\nAdım adım düşünüyorum.") == "Adım adım düşünüyorum."
    assert clean_reasoning("normal düşünce metni") == "normal düşünce metni"
