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
    for name in ("Backend", "SamplerConfig", "ThinkingConfig", "Tool"):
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
    import litert_serve.server as srv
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
    import litert_serve.server as srv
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

