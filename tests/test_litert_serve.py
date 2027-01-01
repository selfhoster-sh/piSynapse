"""Tests for the piServe LiteRT HTTP server (validation logic only — no engine).

piServe depends on litert_lm, which only installs on the target device. When
missing we inject a minimal stub so the pure-HTTP logic stays testable here.
"""

import importlib.util
import sys
import types


def _ensure_litert_stub():
    if importlib.util.find_spec("litert_lm") is not None:
        return
    if "litert_lm" in sys.modules:
        return

    def _auto_init(self, **kwargs):
        self.__dict__.update(kwargs)

    engine_mod = types.ModuleType("litert_lm.engine")
    engine_mod.Engine = type("Engine", (), {})

    iface_mod = types.ModuleType("litert_lm.interfaces")
    for name in ("Backend", "SamplerConfig", "ThinkingConfig", "Tool",
                 "ConstrainedDecodingConfig"):
        setattr(iface_mod, name, type(name, (), {"__init__": _auto_init}))

    pkg = types.ModuleType("litert_lm")
    pkg.engine = engine_mod
    pkg.interfaces = iface_mod
    sys.modules["litert_lm"] = pkg
    sys.modules["litert_lm.engine"] = engine_mod
    sys.modules["litert_lm.interfaces"] = iface_mod


_ensure_litert_stub()


def _make_handler(model_id="gemma4-e2b"):
    import litert_serve.server as srv

    h = object.__new__(srv.Handler)
    sent = {}
    h._send_json = lambda status, obj: sent.update(status=status, obj=obj)
    h.model_id = model_id
    return h, sent


def test_unknown_model_rejected_with_409_and_allowed_list():
    h, sent = _make_handler()
    ok = h._validate_model({"model": "gpt-4o"})
    assert ok is False
    assert sent["status"] == 409
    assert "gpt-4o" in sent["obj"]["error"]["message"]
    assert sent["obj"]["error"]["allowed_models"] == ["gemma4-e2b"]


def test_missing_model_silently_falls_back_to_loaded_model():
    h, sent = _make_handler()
    body = {"messages": [{"role": "user", "content": "hi"}]}
    assert h._validate_model(body) is True
    assert body["model"] == "gemma4-e2b"
    assert sent == {}


def test_empty_string_model_falls_back_loaded_model():
    h, _ = _make_handler()
    body = {"model": "   "}
    assert h._validate_model(body) is True
    assert body["model"] == "gemma4-e2b"


def test_exact_loaded_model_passes():
    h, sent = _make_handler()
    assert h._validate_model({"model": "gemma4-e2b"}) is True
    assert sent == {}


# -- finish_reason mapping --

def _finish_reason(*args, **kwargs):
    import litert_serve.server as srv

    return srv._finish_reason(*args, **kwargs)


def test_finish_reason_length_from_engine_keys():
    for key in ("finish_reason", "stop_reason", "done_reason", "reason"):
        assert _finish_reason({key: "length"}) == "length"
        assert _finish_reason({key: "max_tokens"}) == "length"


def test_finish_reason_tool_calls_wins_over_truncation():
    assert _finish_reason({"stop_reason": "length"}, saw_tool_calls=True) == "tool_calls"
    assert _finish_reason({"tool_calls": [1], "stop_reason": "length"}) == "tool_calls"


def test_finish_reason_defaults_to_stop():
    assert _finish_reason(None) == "stop"
    assert _finish_reason({}) == "stop"
    assert _finish_reason({"finish_reason": "stop"}) == "stop"
    assert _finish_reason(saw_tool_calls=False) == "stop"


# -- conversation cache (session_id reuse) --

def _fake_conv(tag: str):
    conv = types.SimpleNamespace()
    conv.tag = tag
    conv.closed = False
    conv.close = lambda: setattr(conv, "closed", True)
    return conv


def _set_cache_max(n):
    import litert_serve.server as srv
    srv._cfg["conversation_cache_max"] = n
    srv.Handler._conv_cache.clear()


def test_cache_disabled_when_max_zero():
    import litert_serve.server as srv
    _set_cache_max(0)
    assert srv.Handler._cache_max() == 0
    assert srv.Handler._cached_conversation("s1") is None
    conv = _fake_conv("a")
    srv.Handler._preserve_conversation("s1", conv)
    assert srv.Handler._conv_cache == {}
    assert conv.closed is False


def test_cache_preserves_and_returns_same_conversation():
    import litert_serve.server as srv
    _set_cache_max(4)
    conv = _fake_conv("a")
    srv.Handler._preserve_conversation("s1", conv)
    got = srv.Handler._cached_conversation("s1")
    assert got is conv
    assert got.closed is False


def test_cache_evicts_least_recently_used():
    import litert_serve.server as srv
    _set_cache_max(2)
    a, b = _fake_conv("a"), _fake_conv("b")
    srv.Handler._preserve_conversation("s1", a)
    srv.Handler._preserve_conversation("s2", b)
    # Touch s1 (MRU), push s3 -> s2 becomes LRU and is evicted.
    assert srv.Handler._cached_conversation("s1") is a
    srv.Handler._preserve_conversation("s3", _fake_conv("c"))
    assert b.closed is True
    assert srv.Handler._cached_conversation("s2") is None
    assert srv.Handler._cached_conversation("s1") is a
    assert srv.Handler._cached_conversation("s3") is not None


# ── Tool-result conversion (litert-lm >= 0.20 compat, 2026-12-15) ──────────
# 0.20.1 silently drops role:tool messages with plain-string content; the
# canonical shape is a tool_response content block. Verified with a direct
# engine probe (variant A/B) before this fix landed.

def test_tool_result_plain_string_wraps_into_block(monkeypatch):
    import litert_serve.server as srv
    monkeypatch.setattr(srv, "_LITERT_GE_020", True)
    msg = {"role": "tool", "tool_name": "search_emails",
           "name": "search_emails", "content": "Fatura No 12345"}
    out = srv._convert_tool_result(msg)
    assert out["content"] == [{"type": "tool_response", "name": "search_emails",
                               "response": "Fatura No 12345"}]
    # Original keys survive (role, ids) — only content is replaced.
    assert out["role"] == "tool"
    assert out["tool_name"] == "search_emails"


def test_tool_result_name_falls_back_to_openai_name_field(monkeypatch):
    import litert_serve.server as srv
    monkeypatch.setattr(srv, "_LITERT_GE_020", True)
    out = srv._convert_tool_result({"role": "tool", "name": "read_note",
                                    "content": "not metni"})
    assert out["content"][0]["name"] == "read_note"


def test_tool_result_block_content_passthrough(monkeypatch):
    import litert_serve.server as srv
    monkeypatch.setattr(srv, "_LITERT_GE_020", True)
    block = {"role": "tool",
             "content": [{"type": "tool_response", "name": "x", "response": "y"}]}
    assert srv._convert_tool_result(block) is block


def test_tool_result_legacy_guard_keeps_plain_string(monkeypatch):
    import litert_serve.server as srv
    monkeypatch.setattr(srv, "_LITERT_GE_020", False)
    msg = {"role": "tool", "tool_name": "search_emails", "content": "legacy"}
    assert srv._convert_tool_result(msg) is msg


def test_tool_result_non_tool_messages_untouched(monkeypatch):
    import litert_serve.server as srv
    monkeypatch.setattr(srv, "_LITERT_GE_020", True)
    user = {"role": "user", "content": "selam"}
    assert srv._convert_tool_result(user) is user
    asst = {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}]}
    assert srv._convert_tool_result(asst) is asst


# ── Output-cap finish_reason detection (litert-lm exposes no stop reason) ──
# litert-lm <= 0.20.1 returns NO stop_reason on a max_output_tokens cut; the
# capped generation is indistinguishable from a natural stop. piServe now
# counts tokens with the engine's own tokenizer and reports "length".

class _FakeTokEngine:
    def __init__(self, n):
        self._n = n

    def tokenize(self, text):
        return [0] * self._n


def test_output_hit_cap_exact_boundary():
    import litert_serve.server as srv
    assert srv._output_hit_cap(_FakeTokEngine(40), "uzun cevap", 40) is True
    assert srv._output_hit_cap(_FakeTokEngine(39), "uzun cevap", 40) is False


def test_output_hit_cap_conservative_edges():
    import litert_serve.server as srv
    assert srv._output_hit_cap(None, "x", 40) is False
    assert srv._output_hit_cap(_FakeTokEngine(40), "", 40) is False
    assert srv._output_hit_cap(_FakeTokEngine(40), "x", 0) is False

    class _Boom:
        def tokenize(self, text):
            raise RuntimeError("boom")

    assert srv._output_hit_cap(_Boom(), "x", 40) is False


def test_chat_once_reports_length_when_cap_hit():
    h, sent = _make_handler()
    h.engine = _FakeTokEngine(40)

    class _Conv:
        def send_message(self, current, max_output_tokens=None, thinking_config=None):
            return {"role": "assistant", "content": "1. Bir\n2. İki\n3."}

    h._chat_once(_Conv(), {"role": "user", "content": "listele"}, 40, None)
    assert sent["obj"]["choices"][0]["finish_reason"] == "length"


def test_chat_once_keeps_stop_below_cap():
    h, sent = _make_handler()
    h.engine = _FakeTokEngine(39)

    class _Conv:
        def send_message(self, current, max_output_tokens=None, thinking_config=None):
            return {"role": "assistant", "content": "kısa cevap"}

    h._chat_once(_Conv(), {"role": "user", "content": "selam"}, 40, None)
    assert sent["obj"]["choices"][0]["finish_reason"] == "stop"


# ── Engine-failure eviction: a poisoned cached conversation must not serve ──
# Probe 2026-12-15: after a context-overflow INVALID_ARGUMENT mid-generation,
# the cached conversation fails EVERY later request with INTERNAL "Task
# failed with state: 7"; only a fresh session works. Evict on failure so the
# client's retry rebuilds from the full message list.

def test_evict_conversation_closes_and_drops():
    import litert_serve.server as srv
    _set_cache_max(4)
    conv = _fake_conv("a")
    srv.Handler._preserve_conversation("s1", conv)
    assert srv.Handler._cached_conversation("s1") is conv
    srv.Handler._evict_conversation("s1")
    assert srv.Handler._cached_conversation("s1") is None
    assert conv.closed is True
    # Missing / None ids are no-ops.
    srv.Handler._evict_conversation("missing")
    srv.Handler._evict_conversation(None)


def test_chat_engine_failure_evicts_cached_conversation():
    import threading

    import pytest as _pytest

    import litert_serve.server as srv

    _set_cache_max(2)
    h, sent = _make_handler()
    h._lock = threading.Lock()
    conv = _fake_conv("poisoned")

    def _boom(current, max_output_tokens=None, thinking_config=None):
        raise RuntimeError("INVALID_ARGUMENT: Input token ids are too long")

    conv.send_message = _boom

    body = {"messages": [{"role": "user", "content": "q"}], "session_id": "s1",
            "stream": False, "max_tokens": 50}
    fp = srv._conversation_fingerprint(
        body["messages"], None, None, None, None, 50, "none"
    )
    cache_key = f"s1|{fp}"
    srv.Handler._preserve_conversation(cache_key, conv)

    with _pytest.raises(RuntimeError):
        h._chat(body)

    # The poisoned conversation is gone and closed — the client's retry will
    # build a fresh one from the full message list.
    assert srv.Handler._cached_conversation(cache_key) is None
    assert conv.closed is True


# ── Usage block (context-pressure signal, 2026-12-15) ────────────────────────
# litert-lm reports no usage; piServe counts content tokens with the engine's
# own tokenizer (+~4/message template overhead) and emits an additive
# OpenAI-style usage block on both paths.

class _CharTokEngine:
    """Deterministic fake: one token per character."""

    def tokenize(self, text):
        return [0] * len(text)


def test_prompt_tokens_counts_content_plus_overhead():
    import litert_serve.server as srv
    msgs = [
        {"role": "system", "content": "abc"},       # 3 + 4
        {"role": "user", "content": "de"},          # 2 + 4
        {"role": "user", "content": [{"type": "text", "text": "fgh"}]},  # 3 + 4 (blocks)
    ]
    assert srv._prompt_tokens(_CharTokEngine(), msgs) == 20
    assert srv._prompt_tokens(None, msgs) is None
    assert srv._prompt_tokens(_CharTokEngine(), []) is None

    class _Boom:
        def tokenize(self, text):
            raise RuntimeError("boom")

    assert srv._prompt_tokens(_Boom(), msgs) is None


def test_chat_once_includes_usage_block():
    h, sent = _make_handler()
    h.engine = _CharTokEngine()

    class _Conv:
        def send_message(self, current, max_output_tokens=None, thinking_config=None):
            return {"role": "assistant", "content": "kısa"}

    h._chat_once(_Conv(), {"role": "user", "content": "q"}, 40, None, prompt_tokens=100)
    obj = sent["obj"]
    assert obj["usage"]["prompt_tokens"] == 100
    assert obj["usage"]["completion_tokens"] == len("kısa")


def test_chat_once_omits_usage_without_prompt_tokens():
    h, sent = _make_handler()
    h.engine = _CharTokEngine()

    class _Conv:
        def send_message(self, current, max_output_tokens=None, thinking_config=None):
            return {"role": "assistant", "content": "kısa"}

    h._chat_once(_Conv(), {"role": "user", "content": "q"}, 40, None, prompt_tokens=None)
    assert "usage" not in sent["obj"]


# -- fingerprint: cached conversations must match prompt/tools/generation settings --

def _fake_engine_for_chat():
    engine = types.SimpleNamespace()
    engine.created = []
    engine.convs = []

    def create_conversation(**kwargs):
        conv = _fake_conv(f"conv{len(engine.created)}")
        conv.kwargs = kwargs
        conv.send_message = lambda *a, **kw: {"content": "ok", "finish_reason": "stop"}
        engine.created.append(kwargs)
        engine.convs.append(conv)
        return conv

    engine.create_conversation = create_conversation
    return engine


def _chat_with_cache(body):
    h, sent = _make_handler()
    h.engine = _fake_engine_for_chat()
    h._chat(body)
    return h, sent


def test_cache_key_includes_system_prompt_and_toolset():
    _set_cache_max(2)
    first = {
        "session_id": "s1",
        "max_tokens": 128,
        "messages": [
            {"role": "system", "content": "prompt A"},
            {"role": "user", "content": "hi"},
        ],
    }
    second = {
        "session_id": "s1",
        "max_tokens": 128,
        "messages": [
            {"role": "system", "content": "prompt B"},
            {"role": "user", "content": "hi again"},
        ],
        "tools": [{
            "type": "function",
            "function": {"name": "get_weather", "parameters": {}},
        }],
    }
    h, _ = _chat_with_cache(first)
    assert len(h.engine.created) == 1
    assert h.engine.created[0]["tools"] is None

    h._chat(second)
    assert len(h.engine.created) == 2, "changed prompt/tools must not reuse a stale conversation"
    assert h.engine.created[1]["tools"] is not None
    assert h.engine.created[1]["messages"][0]["content"] == "prompt B"


def test_cache_still_reuses_when_stable_inputs_unchanged():
    _set_cache_max(2)
    tool = {"type": "function", "function": {"name": "get_weather", "parameters": {}}}
    body = {
        "session_id": "s2",
        "max_tokens": 128,
        "tools": [tool],
        "temperature": 0.6,
        "messages": [
            {"role": "system", "content": "same"},
            {"role": "user", "content": "one"},
        ],
    }
    h, _ = _chat_with_cache(body)
    assert len(h.engine.created) == 1
    h._chat({**body, "messages": [body["messages"][0], {"role": "user", "content": "two"}]})
    assert len(h.engine.created) == 1, "history growth must keep the cache key stable"


def test_fingerprint_changes_with_sampler_and_generation_settings():
    import litert_serve.server as srv
    messages = [{"role": "system", "content": "same"}]
    base = dict(
        messages=messages, tools=None, temperature=0.6, top_p=0.85, top_k=40,
        max_output=128, effort="none",
    )
    fp = srv._conversation_fingerprint(**base)
    assert fp == srv._conversation_fingerprint(**base)
    assert fp != srv._conversation_fingerprint(**{**base, "temperature": 0.9})
    assert fp != srv._conversation_fingerprint(**{**base, "max_output": 256})
    assert fp != srv._conversation_fingerprint(**{**base, "effort": "medium"})
    assert fp == srv._conversation_fingerprint(**{
        **base, "messages": messages + [{"role": "user", "content": "more"}]
    })

# -- hot reload: config-only edits must apply immediately --

def _reload_cfg(tmp_path, monkeypatch, **overrides):
    import json
    import os

    import litert_serve.server as srv

    cfg = dict(srv.DEFAULT_CONFIG)
    cfg["model_path"] = os.path.expanduser(cfg["model_path"])
    cfg.update(overrides)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setattr(srv, "_config_path", path)
    monkeypatch.setattr(srv, "_cfg", dict(cfg))
    monkeypatch.setattr(srv.Handler, "engine", getattr(srv.Handler, "engine", None), raising=False)
    return srv, cfg, path


def test_reload_applies_cache_only_config_and_clears_cache(tmp_path, monkeypatch):
    import json

    srv, cfg, path = _reload_cfg(tmp_path, monkeypatch, conversation_cache_max=2)
    srv.Handler._conv_cache.clear()
    stale = _fake_conv("stale")
    srv.Handler._conv_cache["u:s|old"] = stale

    def _no_engine(*a, **k):
        raise AssertionError("config-only reload must not recreate the engine")

    monkeypatch.setattr(srv, "_create_engine", _no_engine)
    cfg["conversation_cache_max"] = 0
    path.write_text(json.dumps(cfg))

    result = srv.reload_engine()
    assert result["ok"] is True
    assert result["changed"] is True
    assert result["config_changed"] == ["conversation_cache_max"]
    assert srv._cfg["conversation_cache_max"] == 0
    assert srv.Handler._conv_cache == {}
    assert stale.closed is True


def test_reload_treats_thread_count_as_engine_change(tmp_path, monkeypatch):
    import json
    import types

    srv, cfg, path = _reload_cfg(tmp_path, monkeypatch)
    calls = []
    srv.Handler.engine = types.SimpleNamespace(close=lambda: calls.append("old-closed"))
    fake_engine = types.SimpleNamespace(close=lambda: None)

    def _fake_create(new_cfg):
        calls.append(new_cfg["thread_count"])
        return fake_engine

    monkeypatch.setattr(srv, "_create_engine", _fake_create)
    cfg["thread_count"] = 8
    path.write_text(json.dumps(cfg))

    result = srv.reload_engine()
    assert result["ok"] is True
    assert result["changed"] is True
    assert calls[0] == 8
    assert "old-closed" in calls
    assert srv._cfg["thread_count"] == 8

# -- Prompt-token accounting must include tool payloads ----------------------
# Regression 2026-12-18: _prompt_tokens counted only plain text, so tool-call
# arguments and tool_response blocks (the bulk of tool-heavy turns) were
# dropped from the gauge.

def test_prompt_tokens_counts_tool_call_arguments():
    import litert_serve.server as srv
    eng = _CharTokEngine()
    args = '{"id": 5}'
    msgs = [{"role": "assistant", "content": "",
             "tool_calls": [{"function": {"name": "read_email", "arguments": args}}]}]
    assert srv._prompt_tokens(eng, msgs) == 4 + len("read_email") + len(args)


def test_prompt_tokens_counts_tool_response_blocks():
    import litert_serve.server as srv
    eng = _CharTokEngine()
    msgs = [{"role": "tool", "tool_name": "read_email",
             "content": [{"type": "tool_response", "name": "read_email",
                          "response": "Fatura No 12345"}]}]
    assert srv._prompt_tokens(eng, msgs) == 4 + len("Fatura No 12345")


def test_prompt_tokens_counts_text_once_and_skips_blobs():
    import litert_serve.server as srv
    eng = _CharTokEngine()
    msgs = [{"role": "user", "content": [
        {"type": "image", "blob": "AAAA"},
        {"type": "text", "text": "selam"},
    ]}]
    assert srv._prompt_tokens(eng, msgs) == 4 + len("selam")


# ── O6: body limit, chat auth, constant-time admin token ───────────────────
import http.client  # noqa: E402
import json as _json  # noqa: E402
import threading  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


def _start_server(monkeypatch, *, admin_token=""):
    import litert_serve.server as srv

    monkeypatch.setattr(srv, "ADMIN_TOKEN", admin_token)

    class H(srv.Handler):
        model_id = "gemma4-e2b"

        def log_message(self, *a):
            pass

        def _chat(self, body):
            self._send_json(200, {"ok": True, "messages": body.get("messages")})

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def _request(httpd, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = _json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=hdrs)
    r = conn.getresponse()
    payload = r.read()
    conn.close()
    return r.status, (_json.loads(payload) if payload else {})


_CHAT = {"messages": [{"role": "user", "content": "hi"}]}


def test_oversized_body_rejected_413(monkeypatch):
    import litert_serve.server as srv

    httpd = _start_server(monkeypatch)
    try:
        monkeypatch.setattr(srv, "MAX_BODY_BYTES", 10)
        status, _ = _request(httpd, "POST", "/v1/chat/completions", _CHAT)
        assert status == 413
    finally:
        httpd.shutdown()


def test_chat_requires_admin_token_when_configured(monkeypatch):
    httpd = _start_server(monkeypatch, admin_token="s3cret")
    try:
        assert _request(httpd, "POST", "/v1/chat/completions", _CHAT)[0] == 401
        assert _request(httpd, "POST", "/v1/chat/completions", _CHAT,
                        {"X-Admin-Token": "wrong"})[0] == 401
        status, body = _request(httpd, "POST", "/v1/chat/completions", _CHAT,
                                {"X-Admin-Token": "s3cret"})
        assert status == 200 and body["ok"] is True
    finally:
        httpd.shutdown()


def test_chat_loopback_trusted_without_token(monkeypatch):
    httpd = _start_server(monkeypatch)
    try:
        status, body = _request(httpd, "POST", "/v1/chat/completions", _CHAT)
        assert status == 200 and body["ok"] is True
    finally:
        httpd.shutdown()


def test_admin_config_uses_token(monkeypatch):
    httpd = _start_server(monkeypatch, admin_token="s3cret")
    try:
        assert _request(httpd, "GET", "/v1/admin/config")[0] == 401
        assert _request(httpd, "GET", "/v1/admin/config", headers={"X-Admin-Token": "nope"})[0] == 401
        assert _request(httpd, "GET", "/v1/admin/config", headers={"X-Admin-Token": "s3cret"})[0] == 200
    finally:
        httpd.shutdown()


def test_non_loopback_refused_without_token(monkeypatch):
    import litert_serve.server as srv

    monkeypatch.setattr(srv, "ADMIN_TOKEN", "")
    h = object.__new__(srv.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 1234)
    assert h._chat_authorized() is True
    h.client_address = ("::1", 1234)
    assert h._chat_authorized() is True
    h.client_address = ("192.168.1.50", 1234)
    assert h._chat_authorized() is False


# -- constrained decoding opt-in (2027-01-01) --------------------------------

def test_constrained_decoding_is_opt_in_by_default():
    import litert_serve.server as srv
    assert srv.DEFAULT_CONFIG["constrained_decoding"] is False


def test_chat_passes_constrained_config_only_when_enabled(monkeypatch):
    import litert_serve.server as srv
    _set_cache_max(0)
    tool = {"type": "function", "function": {"name": "get_weather", "parameters": {}}}
    body = {"messages": [{"role": "user", "content": "hava?"}], "tools": [tool],
            "max_tokens": 64, "stream": False}

    monkeypatch.setattr(srv, "_cfg", {**srv.DEFAULT_CONFIG, "constrained_decoding": False})
    h, _ = _chat_with_cache(body)
    assert h.engine.created[0]["constrained_decoding_config"] is None

    monkeypatch.setattr(srv, "_cfg", {**srv.DEFAULT_CONFIG, "constrained_decoding": True})
    h, _ = _chat_with_cache(body)
    cfg = h.engine.created[0]["constrained_decoding_config"]
    assert cfg is not None and cfg.enable is True

    # Without tools there is nothing to constrain: no config is created.
    h, _ = _chat_with_cache({"messages": [{"role": "user", "content": "hi"}],
                             "max_tokens": 64, "stream": False})
    assert h.engine.created[0]["constrained_decoding_config"] is None


def test_fingerprint_changes_with_constrained_flag():
    import litert_serve.server as srv
    base = dict(messages=[{"role": "system", "content": "s"}], tools=None,
                temperature=0.6, top_p=0.85, top_k=40, max_output=128, effort="none")
    assert srv._conversation_fingerprint(**base) != srv._conversation_fingerprint(
        **base, constrained=True)
