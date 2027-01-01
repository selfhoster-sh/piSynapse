"""Groq backend (opt-in cloud, OpenAI-compatible).

Covers the pieces that differ from the local backends: payload shape
(no litert-only extensions), per-request bearer auth, OpenAI-style message
normalization, the streaming request builder, model listing and the probe.
"""

import asyncio
import json

import config
from llm.chat import _llm_request
from llm.payload import _build_payload, _normalize_messages_for_backend
from llm.stream import _build_round_request
from llm.utils import llm_auth_headers


class _Resp:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self._body


def test_groq_payload_is_openai_compatible(monkeypatch):
    monkeypatch.setattr(config, "LLM_MODEL", "llama-3.3-70b-versatile")
    p = _build_payload([{"role": "user", "content": "hi"}],
                       think=False, use_tools=True, backend="groq")
    assert p["model"] == "llama-3.3-70b-versatile"
    assert p["max_tokens"] == config.LLM_MAX_OUTPUT_TOKENS
    assert "tools" in p
    # litert-only extensions must not leak into the OpenAI-compatible payload
    for unsupported in ("top_k", "session_id",
                        "max_completion_tokens", "think", "options", "keep_alive"):
        assert unsupported not in p
    # gpt-oss always reasons: think off means the cheapest level, hidden output
    assert p["reasoning_effort"] == "low"
    assert p["include_reasoning"] is False


def test_groq_payload_reasoning_effort_follows_think(monkeypatch):
    monkeypatch.setattr(config, "LLM_MODEL", "openai/gpt-oss-120b")
    msg = [{"role": "user", "content": "hi"}]
    high = _build_payload(msg, think=True, use_tools=False, backend="groq",
                          reasoning_effort="high")
    assert high["reasoning_effort"] == "high"
    assert high["include_reasoning"] is True
    medium = _build_payload(msg, think=True, use_tools=False, backend="groq",
                            reasoning_effort="medium")
    assert medium["reasoning_effort"] == "medium"
    off = _build_payload(msg, think=False, use_tools=False, backend="groq",
                         reasoning_effort="high")
    assert off["reasoning_effort"] == "low"
    assert off["include_reasoning"] is False


def test_groq_model_name_keeps_its_format(monkeypatch):
    # litert uses dashes; Groq ids (e.g. openai/gpt-oss-120b) must pass as-is.
    monkeypatch.setattr(config, "LLM_MODEL", "openai/gpt-oss-120b")
    p = _build_payload([{"role": "user", "content": "hi"}], use_tools=False, backend="groq")
    assert p["model"] == "openai/gpt-oss-120b"


def test_auth_headers_per_backend(monkeypatch):
    monkeypatch.setattr(config, "PISERVE_ADMIN_TOKEN", "tok")
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_x")
    assert llm_auth_headers("litert") == {"X-Admin-Token": "tok"}
    assert llm_auth_headers("groq") == {"Authorization": "Bearer gsk_x"}
    assert llm_auth_headers("ollama") == {}
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    assert llm_auth_headers("groq") == {}


def test_groq_request_url_auth_and_parse(monkeypatch):
    monkeypatch.setattr(config, "LLM_BACKEND", "groq")
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_test")
    seen = {}

    class C:
        async def post(self, url, json, headers=None):
            seen.update(url=url, headers=headers)
            return _Resp({"choices": [{"message": {"content": "ok"},
                                       "finish_reason": "stop"}]})

    import llm.chat as lc
    monkeypatch.setattr(lc, "_get_client", lambda: C())
    rj, msg, err = asyncio.run(
        _llm_request([{"role": "user", "content": "hi"}], use_tools=False))
    assert err is None and msg["content"] == "ok"
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["headers"] == {"Authorization": "Bearer gsk_test"}
    assert rj["done_reason"] == "stop"


def test_groq_message_normalization():
    msgs = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "web_search", "arguments": {"query": "x"}}}]},
        {"role": "tool", "tool_name": "web_search", "content": "res", "tool_call_id": "1"},
    ]
    out = _normalize_messages_for_backend(msgs, backend="groq")
    # arguments must be a JSON string on the wire
    assert isinstance(out[0]["tool_calls"][0]["function"]["arguments"], str)
    # tool attribution uses the OpenAI `name` field, no custom tool_name key
    assert out[1]["name"] == "web_search"
    assert "tool_name" not in out[1]


def test_build_round_request_groq(monkeypatch):
    monkeypatch.setattr(config, "LLM_MODEL", "llama-3.3-70b-versatile")
    payload, url = _build_round_request(
        "groq", [{"role": "system", "content": "s"}], [], False, None, False, "")
    assert url == "https://api.groq.com/openai/v1/chat/completions"
    assert payload["model"] == "llama-3.3-70b-versatile"
    assert payload["stream"] is True
    assert payload["reasoning_effort"] == "low"
    assert payload["include_reasoning"] is False


class _ReasoningSSEResp:
    """Fake SSE response carrying Groq-style `delta.reasoning` chunks."""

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
        for line in self._lines:
            yield (line + "\n").encode("utf-8")


def test_groq_stream_parses_reasoning_field(monkeypatch):
    import llm.stream as llm_stream

    class _Client:
        def stream(self, method, url, json=None, headers=None):
            return _ReasoningSSEResp([
                'data: {"choices":[{"delta":{"reasoning":"önce plan"},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{"content":"cevap"},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
                "data: [DONE]",
            ])

    monkeypatch.setattr(config, "LLM_BACKEND", "groq")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: _Client())

    async def collect():
        events = []
        async for ev in llm_stream.chat_with_ollama_stream(
                [{"role": "user", "content": "merhaba"}],
                intent="question", tool_group=None, think=True):
            events.append(ev)
        return events

    events = asyncio.run(collect())
    # Token-level reasoning events (the final done event repeats the full text).
    reasoning = "".join(ev.get("reasoning") or "" for ev in events
                        if not ev.get("done"))
    assert reasoning == "önce plan"
    done = [ev for ev in events if ev.get("done")]
    assert done and done[0].get("reasoning") == "önce plan"


def test_groq_probe_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    ok, detail = config.probe_backend("groq")
    assert not ok
    assert "GROQ_API_KEY" in detail


def test_start_backend_groq_has_nothing_to_start():
    ok, detail = config.start_backend("groq")
    assert not ok
    assert "cloud" in detail.lower()


def test_groq_model_options_from_live_api(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")

    class _HTTP:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=None):
            return json.dumps({"data": [{"id": "m-b"}, {"id": "m-a"}]}).encode()

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=0: _HTTP())
    config._MODEL_OPTIONS_CACHE.update({"data": [], "ts": 0.0, "backend": ""})
    opts = config._query_model_options_sync("groq")
    assert [o["value"] for o in opts] == ["m-a", "m-b"]


def test_groq_model_options_offline_fallback(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    config._MODEL_OPTIONS_CACHE.update({"data": [], "ts": 0.0, "backend": ""})
    assert config._query_model_options_sync("groq") == config.GROQ_MODEL_OPTIONS


def test_groq_is_wired_into_settings():
    assert any(o["value"] == "groq" for o in config.SETTINGS_SCHEMA["LLM_BACKEND"]["options"])
    assert "GROQ_API_KEY" in config.SETTINGS_SCHEMA
    # settable from settings (not protected), but masked by the API because
    # its name contains API_KEY
    assert "GROQ_API_KEY" not in config.PROTECTED_SETTINGS


# ── Quota counters (rate-limit headers -> UI) ────────────────────────────

def test_groq_rate_limits_parsing():
    from llm.utils import groq_rate_limits

    headers = {
        "x-ratelimit-limit-requests": "100",
        "x-ratelimit-remaining-requests": "98",
        "x-ratelimit-limit-tokens": "8000",
        "x-ratelimit-remaining-tokens": "7739",
        "x-ratelimit-reset-requests": "28m48s",
        "x-ratelimit-reset-tokens": "1.957s",
    }
    rl = groq_rate_limits(headers)
    assert rl["limit_requests"] == 100 and rl["remaining_requests"] == 98
    assert rl["limit_tokens"] == 8000 and rl["remaining_tokens"] == 7739
    assert rl["reset_requests"] == "28m48s" and rl["reset_tokens"] == "1.957s"
    assert groq_rate_limits({}) is None
    assert groq_rate_limits(None) is None
    # unparseable values are ignored, not fatal
    assert groq_rate_limits({"x-ratelimit-limit-requests": "nope"}) is None


class _StreamResp:
    def __init__(self, lines, headers=None):
        self._lines = lines
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class _StreamClient:
    def __init__(self, lines, headers):
        self._lines, self.headers = lines, headers

    def stream(self, method, url, json=None, headers=None):
        return _StreamResp(self._lines, self.headers)


def test_stream_forwards_groq_rate_limits(monkeypatch):
    import llm.stream as ls

    monkeypatch.setattr(config, "LLM_BACKEND", "groq")
    monkeypatch.setattr(config, "LLM_MODEL", "openai/gpt-oss-20b")
    headers = {
        "x-ratelimit-limit-requests": "100",
        "x-ratelimit-remaining-requests": "98",
        "x-ratelimit-limit-tokens": "8000",
        "x-ratelimit-remaining-tokens": "7739",
    }
    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"content": "hi"}}]}),
        "data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
        "data: [DONE]",
    ]
    monkeypatch.setattr(ls, "_get_client", lambda: _StreamClient(lines, headers))

    async def drain():
        return [ev async for ev in ls.chat_with_ollama_stream(
            [{"role": "user", "content": "hi"}], memories=[], think=False,
            summary="", user_id="t", session_id="s-groq-rl", intent="question",
            tool_group=None, reasoning_effort="")]

    events = asyncio.run(drain())
    rl = [e["rate_limits"] for e in events if "rate_limits" in e]
    assert rl and rl[0]["remaining_requests"] == 98 and rl[0]["limit_tokens"] == 8000


# ── Model capacity drives the context budget ────────────────────────────

import time as _time  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_model_info():
    config.reset_model_info_cache()
    yield
    config.reset_model_info_cache()


def _seed_info(model="openai/gpt-oss-120b", cw=131072, mct=65536):
    config._MODEL_INFO_CACHE.update({
        "backend": "groq", "ts": _time.time(),
        "info": {model: {"context_window": cw, "max_completion_tokens": mct}},
    })


def test_effective_context_window_uses_groq_model_info(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "groq")
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(config, "LLM_NUM_CTX", 8192)
    _seed_info()
    assert config.effective_context_window() == 131072
    # unknown model -> conservative local cap
    monkeypatch.setenv("LLM_MODEL", "unknown-model")
    assert config.effective_context_window() == 8192


def test_effective_context_window_local_backend(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    monkeypatch.setattr(config, "LLM_NUM_CTX", 6144)
    assert config.effective_context_window() == 6144


def test_effective_reserved_output_capped_by_model(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "groq")
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.setattr(config, "LLM_MAX_OUTPUT_TOKENS", 4096)
    config._MODEL_INFO_CACHE.update({
        "backend": "groq", "ts": _time.time(),
        "info": {"m": {"context_window": 4000, "max_completion_tokens": 2048}},
    })
    # ctx/4 = 1000 wins over both the configured 4096 and the model's 2048
    assert config.effective_reserved_output() == 1000


def test_model_options_label_the_context_capacity(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")

    class _HTTP:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=None):
            return json.dumps({"data": [
                {"id": "m1", "context_window": 131072, "max_completion_tokens": 65536},
            ]}).encode()

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=0: _HTTP())
    config._MODEL_OPTIONS_CACHE.update({"data": [], "ts": 0.0, "backend": ""})
    opts = config._query_model_options_sync("groq")
    assert opts[0]["value"] == "m1"
    assert "131k" in opts[0]["label"]["en"]


def test_context_budget_is_wired_into_chat_and_prompt():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    chat = (root / "routers" / "chat.py").read_text(encoding="utf-8")
    prompt = (root / "prompt.py").read_text(encoding="utf-8")
    stream = (root / "llm" / "stream.py").read_text(encoding="utf-8")
    chat_llm = (root / "llm" / "chat.py").read_text(encoding="utf-8")
    assert "_ctx = effective_context_window()" in chat
    assert "'reserve': effective_reserved_output()" in chat
    assert "effective_context_window() * 0.40" in prompt
    assert stream.count("context_window=effective_context_window()") == 2
    assert "context_window=effective_context_window()" in chat_llm


def test_groq_non_stream_reasoning_field(monkeypatch):
    # Groq non-stream returns reasoning in message.reasoning (not reasoning_content).
    import llm.chat as llm_chat

    async def fake_llm_request(msgs, **kwargs):
        return ({"done_reason": "stop"},
                {"content": "4", "reasoning": "2+2 dört eder"}, None)

    monkeypatch.setattr(config, "LLM_BACKEND", "groq")
    monkeypatch.setattr(llm_chat, "_llm_request", fake_llm_request)
    result = asyncio.run(llm_chat.chat_with_ollama(
        [{"role": "user", "content": "2+2?"}], intent="question", think=True))
    assert result["reply"] == "4"
    assert result["thinking"] == "2+2 dört eder"


class _RateLimitedResp:
    """Fake Groq 429 response: raise_for_status fails, body carries the hint."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def raise_for_status(self):
        import httpx
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        resp = httpx.Response(429, request=req)
        raise httpx.HTTPStatusError("Client error '429 Too Many Requests'",
                                   request=req, response=resp)

    async def aread(self):
        return (b'{"error":{"message":"Rate limit reached on tokens per minute (TPM). '
                b'Please try again in 100ms."}}')


def _run_stream(monkeypatch, client, text="merhaba"):
    import llm.stream as llm_stream

    monkeypatch.setattr(config, "LLM_BACKEND", "groq")
    monkeypatch.setattr(llm_stream, "_get_client", lambda: client)

    async def collect():
        return [ev async for ev in llm_stream.chat_with_ollama_stream(
            [{"role": "user", "content": text}],
            intent="question", tool_group=None, think=True)]

    return asyncio.run(collect())


def test_groq_rate_limit_is_retried_then_succeeds(monkeypatch):
    calls = {"n": 0}

    class _Client:
        def stream(self, method, url, json=None, headers=None):
            calls["n"] += 1
            if calls["n"] == 1:
                return _RateLimitedResp()
            return _ReasoningSSEResp([
                'data: {"choices":[{"delta":{"content":"tamam"},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
                "data: [DONE]",
            ])

    events = _run_stream(monkeypatch, _Client())
    assert calls["n"] == 2
    assert any((ev.get("gen_retry") or {}).get("reason") == "rate_limit" for ev in events)
    assert not any(ev.get("error") for ev in events)
    assert any(ev.get("done") for ev in events)


def test_groq_rate_limit_exhausted_shows_specific_error(monkeypatch):
    class _Client:
        def stream(self, method, url, json=None, headers=None):
            return _RateLimitedResp()

    events = _run_stream(monkeypatch, _Client())
    errors = [ev["error"] for ev in events if ev.get("error")]
    assert errors and "rate limit" in errors[0].lower()
    assert "connection error" not in errors[0].lower()


class _ToolChoiceResp:
    """Fake Groq 400: the model called a tool while tool_choice was none."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def raise_for_status(self):
        import httpx
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        resp = httpx.Response(400, request=req)
        raise httpx.HTTPStatusError("Client error '400 Bad Request'",
                                   request=req, response=resp)

    async def aread(self):
        return b'{"error":{"message":"Tool choice is none, but model called a tool","type":"invalid_request_error"}}'


def _ok_stream():
    return _ReasoningSSEResp([
        'data: {"choices":[{"delta":{"content":"düz cevap"},"finish_reason":null}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
        "data: [DONE]",
    ])


def test_groq_tool_choice_error_escalates_when_hint_armed(monkeypatch):
    calls = {"n": 0}

    class _Client:
        def stream(self, method, url, json=None, headers=None):
            calls["n"] += 1
            if calls["n"] == 1:
                assert not json.get("tools")
                return _ToolChoiceResp()
            assert json.get("tools")  # retry round must offer tools
            return _ok_stream()

    events = _run_stream(monkeypatch, _Client(), text="notlarımı listele")
    assert calls["n"] == 2
    assert any((ev.get("gen_retry") or {}).get("reason") == "tools_escalated" for ev in events)
    assert not any(ev.get("error") for ev in events)
    assert any(ev.get("done") for ev in events)


def test_groq_tool_choice_error_nudges_without_hint(monkeypatch):
    calls = {"n": 0}

    class _Client:
        def stream(self, method, url, json=None, headers=None):
            calls["n"] += 1
            if calls["n"] == 1:
                return _ToolChoiceResp()
            assert not json.get("tools")  # nudge never attaches tools
            return _ok_stream()

    events = _run_stream(monkeypatch, _Client(), text="merhaba")
    assert calls["n"] == 2
    assert any((ev.get("gen_retry") or {}).get("reason") == "no_tools_nudge" for ev in events)
    assert not any(ev.get("error") for ev in events)


def test_groq_summarize_uses_groq_endpoint(monkeypatch):
    """The rolling-summary call must use Groq's OpenAI-compatible endpoint
    (bearer auth), not the Ollama URL the pre-Groq else-branch pointed at.
    """
    import llm.chat as lchat

    monkeypatch.setattr(config, "LLM_BACKEND", "groq")
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(config, "GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    seen = {}

    class _R:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "Kısa özet."}}]}

    class _C:
        async def post(self, url, json=None, headers=None):
            seen.update(url=url, json=json, headers=headers)
            return _R()

    monkeypatch.setattr(lchat, "_get_client", lambda: _C())
    out = asyncio.run(lchat.summarize_conversation(
        [{"role": "user", "content": "merhaba"}], previous_summary=""))
    assert out == "Kısa özet."
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["headers"] == {"Authorization": "Bearer gsk_test"}
    body = seen["json"]
    assert body["max_tokens"] == 900
    assert body["include_reasoning"] is False
    assert "options" not in body


def test_groq_summarize_failure_keeps_previous_summary(monkeypatch):
    import llm.chat as lchat

    monkeypatch.setattr(config, "LLM_BACKEND", "groq")
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_test")

    class _C:
        async def post(self, url, json=None, headers=None):
            raise RuntimeError("network down")

    monkeypatch.setattr(lchat, "_get_client", lambda: _C())
    out = asyncio.run(lchat.summarize_conversation(
        [{"role": "user", "content": "merhaba"}], previous_summary="eski özet"))
    assert out == "eski özet"
