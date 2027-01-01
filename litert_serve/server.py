#!/usr/bin/env python3
"""piServe - a small OpenAI-compatible HTTP server for LiteRT-LM.

Why this exists: `litert-lm serve` hard-caps the KV-cache context at 4096
tokens with no way to raise it (no CLI flag; config.json is ignored by serve).
piSynapse needs up to 8192. This server wraps the litert_lm Python API and
sets max_num_tokens explicitly, exposing only the endpoints piSynapse uses
(/v1/models, /v1/chat/completions including SSE streaming).

Tools are NOT executed here. piSynapse runs its own tool loop, so this server
only (1) feeds the tool schemas to the model, (2) returns tool_calls when the
model asks for one, and (3) accepts tool-result messages in later turns.

Config: config.json next to this file (see DEFAULT_CONFIG). CLI flags override.
Hot reload: POST /v1/admin/reload or send SIGHUP to re-read config.json
and recreate the engine (handles max_num_tokens, model switch, etc.).
"""
import argparse
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from litert_lm.engine import Engine
from litert_lm.interfaces import Backend, SamplerConfig, ThinkingConfig, Tool

LOG = logging.getLogger("piserve")

# Optional shared-secret guard for the /v1/admin/* endpoints AND for chat when
# set. piServe binds to 127.0.0.1 only, so without a token the endpoints are
# open to local processes (the OS account is the trust boundary); a configured
# token is required from EVERY caller, and without one non-loopback clients
# are refused. Compare with hmac.compare_digest (constant time).
ADMIN_TOKEN = os.environ.get("PISERVE_ADMIN_TOKEN", "")

# Cap on a single request body (chat payloads carry full conversations).
# Overridable for constrained deployments; the default is generous but bounded.
MAX_BODY_BYTES = int(os.environ.get("PISERVE_MAX_BODY_MB", "16")) * 1024 * 1024

DEFAULT_CONFIG = {
    "model_id": "gemma4-e2b",
    # '~' is expanded at load time — never commit an absolute home path here.
    "model_path": "~/.litert-lm/models/gemma4-e2b/model.litertlm",
    "max_num_tokens": 8192,
    "speculative_decoding": True,
    "speculative_lenience": 0.1,
    "use_ringbuffers_local_attention": True,
    "enable_ynnpack": False,
    "thread_count": 4,
    "cache_dir": None,
    # Number of session-keyed conversations kept alive across requests (LRU).
    # 0 = stateless (every request builds and closes its own conversation).
    # 2 = reuse the KV cache for follow-up turns in the same session (~2.5x
    # faster TTFB on a Pi 5). Trade-off: cached conversation holds the system
    # prompt + history from the first turn; a session switch or retry can desync.
    # Disable (0) if you see stale-context answers.
    "conversation_cache_max": 2,
    # Enable LiteRT's LLGuidance constrained decoding for tool-call arguments.
    # Off by default: on Gemma 4 E2B it produced no visible validity gain over
    # plain prose-level schemas and added ~2-4 s of constraint setup per new
    # conversation with 24 tools (measured 2027-01-01). Opt in if a model
    # emits malformed tool-call JSON.
    "constrained_decoding": False,
    # Must match the app's LITERT_BASE_URL port (config.LITERT_PORT).
    "host": "127.0.0.1",
    "port": 9379,
}

REASONING_BUDGET = {
    "minimal": 256,
    "low": 512,
    "medium": 1024,
    "high": 2048,
    "xhigh": 4096,
}

# Mutable state for hot-reload
_cfg: dict = {}
_config_path: Path | None = None
_reload_lock = threading.Lock()
_active_requests = 0
_active_lock = threading.Lock()
_reload_event = threading.Event()
_reload_event.set()


class RawSchemaTool(Tool):
    """Tool whose OpenAPI description comes straight from the request.

    automatic_tool_calling is disabled, so execute() is never called - the
    client (piSynapse) runs the actual tool code.
    """

    def __init__(self, schema: dict):
        self._schema = schema

    def get_tool_description(self) -> dict:
        return self._schema

    def execute(self, param):
        raise RuntimeError("tools are executed by the client, not by piserve")


def _text_of(resp: dict) -> str:
    """Extract plain text from a litert message dict (content may be blocks)."""
    content = resp.get("content") or ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "")
            for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return str(content)


def _convert_content(msg: dict) -> dict:
    """Convert OpenAI content blocks to LiteRT-LM format.

    OpenAI sends:  {"type": "input_audio", "input_audio": {"data": "..."}}
                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}}
    LiteRT-LM:    {"type": "audio", "blob": "..."}
                   {"type": "image", "blob": "..."}
    """
    content = msg.get("content")
    if not isinstance(content, list):
        return msg
    converted = []
    for block in content:
        if not isinstance(block, dict):
            converted.append(block)
            continue
        btype = block.get("type", "")
        if btype == "input_audio":
            data = (block.get("input_audio") or {}).get("data", "")
            converted.append({"type": "audio", "blob": data})
        elif btype == "image_url":
            url = (block.get("image_url") or {}).get("url", "")
            if url.startswith("data:"):
                blob = url.split(",", 1)[1] if "," in url else ""
                converted.append({"type": "image", "blob": blob})
            else:
                converted.append(block)
        else:
            converted.append(block)
    return {**msg, "content": converted}


def _litert_supports_tool_response_blocks() -> bool:
    """True when litert-lm expects tool results as Content.ToolResponse blocks.

    litert-lm >= 0.20 silently DROPS a role:tool message whose content is a
    plain string (probe 2026-12-15, e4b + 0.20.1: the model answered "no
    emails found" right after a search_emails result; the canonical
    tool_response block shape worked). Older runtimes (0.19.x, the Pi's
    current engine) accept the plain string, so the conversion is
    version-guarded. Parse failure is conservative (False = legacy shape).
    """
    try:
        from importlib.metadata import version
        raw = version("litert-lm")
        major, minor = (int(x) for x in raw.split(".")[:2])
        return (major, minor) >= (0, 20)
    except Exception:
        return False


_LITERT_GE_020 = _litert_supports_tool_response_blocks()


def _convert_tool_result(msg: dict) -> dict:
    """Wrap a plain-string tool result into litert-lm's tool_response block.

    Only active on litert-lm >= 0.20 (see _litert_supports_tool_response_
    blocks). Block-shaped content (a list) and non-tool messages pass
    through untouched. The tool name prefers the bridge's tool_name, then
    the OpenAI-style name field.
    """
    if not _LITERT_GE_020 or not isinstance(msg, dict) or msg.get("role") != "tool":
        return msg
    content = msg.get("content")
    if not isinstance(content, str):
        return msg
    name = msg.get("tool_name") or msg.get("name") or ""
    return {
        **msg,
        "content": [{"type": "tool_response", "name": name, "response": content}],
    }


def _conversation_fingerprint(
    messages: list,
    tools,
    temperature,
    top_p,
    top_k,
    max_output: int,
    effort: str,
    constrained: bool = False,
) -> str:
    """Stable fingerprint of conversation-level request inputs.

    A cached conversation is created once with the system prompt, tool schemas
    and generation settings from the first request of a session. Those values
    must be part of the cache key: when a later request changes any of them
    (memory / tool-group / settings update), reusing the old conversation would
    silently keep the first turn's prompt and toolset.

    Growing conversational history is deliberately EXCLUDED. It is appended
    inside the conversation by send_message(); hashing it would change the key
    on every turn and disable KV-cache reuse altogether.
    """
    system = [
        m for m in (messages or [])
        if isinstance(m, dict) and m.get("role") in ("system", "developer")
    ]
    stable = {
        "system": system,
        "tools": tools if isinstance(tools, list) else None,
        "sampler": [temperature, top_p, top_k],
        "max_output": max_output,
        "effort": effort,
        "constrained": constrained,
    }
    blob = json.dumps(stable, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _create_engine(cfg: dict) -> Engine:
    """Create a new Engine from config dict."""
    LOG.info(
        "creating engine: model=%s max_num_tokens=%d speculative_decoding=%s ringbuffers=%s ynnpack=%s threads=%s cache_dir=%s",
        cfg["model_path"], cfg["max_num_tokens"], cfg["speculative_decoding"],
        cfg["use_ringbuffers_local_attention"], cfg["enable_ynnpack"],
        cfg.get("thread_count"), cfg.get("cache_dir"),
    )
    import os
    cache_dir = cfg.get("cache_dir")
    if cache_dir:
        cache_dir = os.path.expanduser(cache_dir)
        os.makedirs(cache_dir, exist_ok=True)
    from litert_lm import interfaces
    spec_config = None
    if cfg.get("speculative_decoding", True):
        spec_config = interfaces.SpeculativeDecodingConfig(
            mode=interfaces.SpeculativeDecodingMode.ON,
            lenience=float(cfg.get("speculative_lenience", 0.0)),
        )
    return Engine(
        model_path=cfg["model_path"],
        backend=Backend.CPU(thread_count=cfg.get("thread_count")),
        max_num_tokens=cfg["max_num_tokens"],
        speculative_decoding_config=spec_config,
        use_ringbuffers_local_attention=bool(cfg["use_ringbuffers_local_attention"]),
        enable_ynnpack=bool(cfg["enable_ynnpack"]),
        cache_dir=cache_dir,
        enable_benchmark=False,
        vision_backend=Backend.CPU(),
        audio_backend=Backend.CPU(),
    )


def reload_engine() -> dict:
    """Reload config.json and recreate the engine. Thread-safe.

    Waits for in-flight requests to finish, then swaps the engine.
    Returns status dict.
    """
    global _cfg, _active_requests

    if not _config_path or not _config_path.exists():
        return {"ok": False, "error": "config.json not found"}

    with _reload_lock:
        try:
            new_cfg = dict(DEFAULT_CONFIG)
            new_cfg.update(json.loads(_config_path.read_text(encoding="utf-8")))
            new_cfg["model_path"] = os.path.expanduser(new_cfg["model_path"])
        except Exception as e:
            return {"ok": False, "error": f"config parse error: {e}"}

        # Engine-affecting keys need a recreate; everything else (cache size,
        # host, port, ...) is applied in place. thread_count/cache_dir were
        # missing here, so editing them never took effect until a restart.
        engine_keys = ("model_path", "max_num_tokens", "speculative_decoding", "speculative_lenience",
                        "use_ringbuffers_local_attention", "enable_ynnpack",
                        "thread_count", "cache_dir")
        engine_changed = {k: (_cfg.get(k), new_cfg[k]) for k in engine_keys
                          if _cfg.get(k) != new_cfg.get(k)}
        config_changed = {k: (_cfg.get(k), new_cfg.get(k)) for k in new_cfg
                          if k not in engine_keys and _cfg.get(k) != new_cfg.get(k)}
        model_changed = _cfg.get("model_id") != new_cfg.get("model_id")

        # Wait for in-flight requests to drain
        LOG.info("reload: waiting for in-flight requests to drain...")
        _reload_event.clear()
        _drain_deadline = time.monotonic() + 30
        with _active_lock:
            while _active_requests > 0:
                if time.monotonic() > _drain_deadline:
                    LOG.warning(
                        "reload: drain timed out with %d in-flight request(s); proceeding",
                        _active_requests,
                    )
                    break
                _active_lock.release()
                time.sleep(0.1)
                _active_lock.acquire()
        LOG.info("reload: all requests drained")

        # Cached conversations belong to the old engine AND the old cache
        # settings. Drop them on EVERY explicit reload — historically a
        # config-only edit returned early and left stale conversations alive
        # even when the operator had just turned the cache off.
        with Handler._conv_cache_lock:
            for _, victim in Handler._conv_cache.items():
                try:
                    victim.close()
                except Exception:
                    LOG.warning("reload: failed to close cached conversation", exc_info=True)
            Handler._conv_cache.clear()

        if not engine_changed and not model_changed:
            # Config-only edit (e.g. conversation_cache_max 2 -> 0): apply it
            # in place instead of paying for an engine recreate.
            _cfg = new_cfg
            Handler.model_id = new_cfg.get("model_id", Handler.model_id)
            return {
                "ok": True,
                "changed": bool(config_changed),
                "message": "config updated" if config_changed else "no changes",
                "config": {k: new_cfg[k] for k in engine_keys},
                "config_changed": sorted(config_changed),
            }

        old_engine = Handler.engine
        try:
            new_engine = _create_engine(new_cfg)
            Handler.engine = new_engine
            Handler.model_id = new_cfg.get("model_id", Handler.model_id)
            _cfg = new_cfg
        except Exception as e:
            _reload_event.set()
            return {"ok": False, "error": f"engine creation failed: {e}"}

    # Close old engine outside the lock (may take a moment)
    _reload_event.set()
    if old_engine:
        try:
            old_engine.close()
            LOG.info("reload: old engine closed")
        except Exception:
            LOG.warning("reload: old engine close failed", exc_info=True)

    return {"ok": True, "changed": True, "config": {
        k: new_cfg[k] for k in engine_keys
    }}


# Engine-reported reasons that mean the generation was cut off by
# max_completion_tokens. Clients (e.g. llm/stream.py truncation retry) depend
# on finish_reason="length" to distinguish this from a natural stop.
_TRUNCATION_REASONS = {"length", "max_tokens", "token_limit", "truncated"}


def _output_hit_cap(engine, text: str, max_output: int) -> bool:
    """True when the generated output used its whole token budget.

    litert-lm (<= 0.20.1) exposes NO stop reason: a generation cut by
    max_output_tokens is indistinguishable from a natural stop in the
    response message (verified 2026-12-15: capped runs return finish
    "stop" with no stop_reason key anywhere). The engine DOES expose its
    own tokenizer, so count exactly: len(tokenize(text)) >= max_output
    means the cap was hit (generation can never exceed the cap, so >= is
    effectively ==). Conservative on any tokenizer failure (False).
    """
    if engine is None or not text or max_output <= 0:
        return False
    try:
        return len(engine.tokenize(text)) >= max_output
    except Exception:
        return False


def _message_token_texts(m: dict) -> list:
    """Every text fragment a message contributes to the prompt.

    Content alone is NOT enough: assistant tool calls (name + JSON
    arguments) and tool_response blocks carry most of a tool-heavy turn's
    tokens, and they are not "text" blocks. Missing them made the gauge
    under-report exactly when the context was most at risk (2026-12-18).
    Binary blobs (image/audio) are model-specific and deliberately not
    counted.
    """
    parts = []
    text = _text_of(m)
    if text:
        parts.append(text)
    for tc in m.get("tool_calls") or []:
        fn = (tc or {}).get("function") or {}
        if fn.get("name"):
            parts.append(str(fn["name"]))
        args = fn.get("arguments")
        if args:
            parts.append(args if isinstance(args, str) else json.dumps(args, ensure_ascii=False))
    content = m.get("content")
    if isinstance(content, list):
        for blk in content:
            if not isinstance(blk, dict):
                continue
            # text blocks are already covered by _text_of above
            if blk.get("type") == "tool_response" and blk.get("response"):
                parts.append(str(blk["response"]))
    return parts


def _prompt_tokens(engine, messages: list) -> int | None:
    """Content-exact prompt token count for the request's message list.

    litert-lm does not report prompt usage; the engine's own tokenizer
    gives an exact CONTENT count (chat-template/role overhead is
    approximated with a small per-message constant, ~4 tokens). On cached
    conversations the prelude texts still represent the occupied context,
    so counting prelude + current is the right pressure signal. None on
    any failure — the caller then omits the usage block entirely.
    """
    if engine is None or not messages:
        return None
    try:
        total = 0
        for m in messages:
            for frag in _message_token_texts(m):
                total += len(engine.tokenize(frag))
            total += 4  # role/turn template overhead per message
        return total
    except Exception:
        return None


def _finish_reason(resp: dict | None = None, *, saw_tool_calls: bool = False) -> str:
    """Map an engine result to an OpenAI-style finish_reason.

    Falls back to "stop" when the engine exposes no recognizable reason key,
    matching the pre-audit behaviour.
    """
    if saw_tool_calls or (resp or {}).get("tool_calls"):
        return "tool_calls"
    r = resp or {}
    for key in ("finish_reason", "stop_reason", "done_reason", "reason"):
        if str(r.get(key) or "").strip().lower() in _TRUNCATION_REASONS:
            return "length"
    return "stop"


class Handler(BaseHTTPRequestHandler):
    engine = None
    model_id = "gemma4-e2b"
    _lock = threading.Lock()
    # session_id -> live Conversation kept across requests (LRU). Off unless
    # config "conversation_cache_max" > 0; a reload drains and clears it.
    _conv_cache: dict[str, object] = {}
    _conv_cache_lock = threading.Lock()
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        LOG.info("http: " + fmt % args)

    def _send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message):
        self._send_json(status, {"error": {"message": message}})

    def _sse(self, obj):
        self.wfile.write(
            ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")
        )
        self.wfile.flush()

    def _sse_done(self):
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def _admin_authorized(self) -> bool:
        if not ADMIN_TOKEN:
            return True
        presented = self.headers.get("X-Admin-Token", "") or ""
        # Constant-time: a plain == leaks the matching prefix length.
        return hmac.compare_digest(presented.encode("utf-8"), ADMIN_TOKEN.encode("utf-8"))

    def _client_is_loopback(self) -> bool:
        host = (self.client_address or ("",))[0]
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def _chat_authorized(self) -> bool:
        """Chat access: token when configured, else loopback-only.

        With PISERVE_ADMIN_TOKEN set every caller (the app sends it from
        .env) must present it; without a token the historical loopback trust
        stays, but a request from another host is refused instead of silently
        riding an exposed port.
        """
        if ADMIN_TOKEN:
            presented = self.headers.get("X-Admin-Token", "") or ""
            return hmac.compare_digest(presented.encode("utf-8"), ADMIN_TOKEN.encode("utf-8"))
        return self._client_is_loopback()

    def _body_length_error(self, length: int) -> bool:
        """Answer 413 and return True for an over-limit body (never read it)."""
        if length <= MAX_BODY_BYTES:
            return False
        self.close_connection = True
        self._error(413, f"Request body too large (max {MAX_BODY_BYTES // (1024 * 1024)} MB)")
        return True

    @staticmethod
    def _cache_max() -> int:
        try:
            return max(0, int(_cfg.get("conversation_cache_max", 0)))
        except (TypeError, ValueError):
            return 0

    @classmethod
    def _cached_conversation(cls, session_id: str):
        """Return a live conversation for session_id, or None if not cached.

        Caller holds self._lock, so LRU bookkeeping is race-free here.
        """
        if cls._cache_max() <= 0:
            return None
        with cls._conv_cache_lock:
            conv = cls._conv_cache.get(session_id)
            if conv is None:
                return None
            # LRU touch: move to most-recently-used position.
            del cls._conv_cache[session_id]
            cls._conv_cache[session_id] = conv
            return conv

    @classmethod
    def _preserve_conversation(cls, session_id: str, conv) -> None:
        """Store conv for session_id, evicting least-recently-used when full."""
        if cls._cache_max() <= 0:
            return
        max_convs = cls._cache_max()
        with cls._conv_cache_lock:
            cls._conv_cache[session_id] = conv
            while len(cls._conv_cache) > max_convs:
                # dict preserves insertion order; next(iter()) = least recently used.
                key = next(iter(cls._conv_cache))
                victim = cls._conv_cache.pop(key)
                try:
                    victim.close()
                except Exception:
                    LOG.warning("failed to close evicted conversation", exc_info=True)

    @classmethod
    def _evict_conversation(cls, session_id: str | None) -> None:
        """Drop (and close) a session's cached conversation after an engine
        failure.

        An engine exception mid-generation (e.g. a context-overflow
        INVALID_ARGUMENT) leaves the cached conversation PERMANENTLY broken:
        every later request on it fails with INTERNAL "Task failed with
        state: 7" (probe 2026-12-15: poisoned session kept erroring, a fresh
        session worked). Evicting lets the client's retry rebuild a fresh
        conversation from the full message list (prelude).
        """
        if not session_id:
            return
        # Cache keys are "session_id|fingerprint" (legacy entries may be bare
        # session_id); drop every cached conversation belonging to the session
        # so a poisoned entry cannot be reused under any fingerprint.
        prefix = f"{session_id}|"
        with cls._conv_cache_lock:
            victims = [
                cls._conv_cache.pop(k)
                for k in list(cls._conv_cache)
                if k == session_id or k.startswith(prefix)
            ]
        for conv in victims:
            try:
                conv.close()
            except Exception:
                LOG.warning("evict: failed to close poisoned conversation", exc_info=True)

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/")
        if path == "/v1/models":
            self._send_json(200, {
                "object": "list",
                "data": [{
                    "id": self.model_id,
                    "object": "model",
                    "created": 0,
                    "owned_by": "litert-lm",
                }],
            })
            return
        if path == "/v1/admin/config":
            if not self._admin_authorized():
                self._error(401, "Admin token required")
                return
            self._send_json(200, {
                "model_id": _cfg.get("model_id"),
                "model_path": _cfg.get("model_path"),
                "max_num_tokens": _cfg.get("max_num_tokens"),
                "speculative_decoding": _cfg.get("speculative_decoding"),
                "use_ringbuffers_local_attention": _cfg.get("use_ringbuffers_local_attention"),
                "enable_ynnpack": _cfg.get("enable_ynnpack"),
                "conversation_cache_max": _cfg.get("conversation_cache_max"),
                "port": _cfg.get("port"),
            })
            return
        self._error(404, "Not found")

    def do_POST(self):
        path = self.path.split("?")[0].rstrip("/")
        if self.headers.get("Transfer-Encoding", "").strip().lower() not in ("", "identity"):
            self.close_connection = True
            self._error(411, "Content-Length required (chunked encoding not supported)")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            self.close_connection = True
            self._error(400, "Invalid Content-Length header")
            return
        if length < 0:
            self.close_connection = True
            self._error(400, "Invalid Content-Length header")
            return
        if self._body_length_error(length):
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except Exception as e:
            self._error(400, f"Invalid request body: {e}")
            return

        if path == "/v1/admin/reload":
            if not self._admin_authorized():
                self._error(401, "Admin token required")
                return
            result = reload_engine()
            self._send_json(200 if result.get("ok") else 500, result)
            return
        if path != "/v1/chat/completions":
            self._error(404, "Not found")
            return
        if not self._chat_authorized():
            self._error(401, "Admin token required")
            return
        if not self._validate_model(body):
            return
        try:
            _active_lock.acquire()
            global _active_requests
            _active_requests += 1
            _active_lock.release()
            _reload_event.wait()
            self._chat(body)
        except Exception as e:
            LOG.exception("chat request failed")
            try:
                self._error(500, str(e))
            except Exception:
                pass
        finally:
            _active_lock.acquire()
            _active_requests -= 1
            _active_lock.release()

    def _validate_model(self, body) -> bool:
        """Model field gate: empty/missing silently falls back to the loaded
        model; an explicit unknown model is rejected with 409 + allowed list.
        Returns False when an error response was already sent.
        """
        requested = str(body.get("model") or "").strip()
        if not requested:
            body["model"] = self.model_id
            return True
        if requested != self.model_id:
            self._send_json(409, {
                "error": {
                    "message": f"Unknown model '{requested}'",
                    "allowed_models": [self.model_id],
                },
            })
            return False
        return True

    def _chat(self, body):
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages:
            self._error(400, "messages must be a non-empty list")
            return

        stream = bool(body.get("stream", False))
        max_output = int(body.get("max_completion_tokens") or body.get("max_tokens") or 2048)
        effort = str(body.get("reasoning_effort") or "none").lower()
        tools = body.get("tools")
        tool_objs = (
            [RawSchemaTool(t) for t in tools if isinstance(t, dict)]
            if isinstance(tools, list)
            else None
        )

        temp, top_p, top_k = body.get("temperature"), body.get("top_p"), body.get("top_k")
        sampler = None
        if temp is not None or top_p is not None or top_k is not None:
            sampler = SamplerConfig(
                temperature=None if temp is None else float(temp),
                top_p=None if top_p is None else float(top_p),
                top_k=None if top_k is None else int(top_k),
            )

        thinking = None
        if effort != "none":
            thinking = ThinkingConfig(
                enable_thinking=True,
                thinking_token_budget=REASONING_BUDGET.get(effort, 1024),
            )

        current = _convert_tool_result(_convert_content(messages[-1]))
        prelude = [_convert_tool_result(_convert_content(m)) for m in messages[:-1]]
        # Context-pressure signal for the app (usage block): content-exact
        # count via the engine tokenizer (see _prompt_tokens).
        prompt_tokens = _prompt_tokens(self.engine, prelude + [current])
        session_id = str(body.get("session_id") or "").strip() or None

        # The cached conversation holds the FIRST request's system prompt,
        # tool schemas and generation settings. Fold a fingerprint of those
        # stable inputs into the key so a changed prompt / toolset / sampler
        # can never reuse a stale conversation. History is intentionally
        # excluded: it grows inside the conversation and would defeat reuse.
        constrained = bool(_cfg.get("constrained_decoding", False))
        fingerprint = _conversation_fingerprint(
            messages, tools, temp, top_p, top_k, max_output, effort,
            constrained=constrained,
        )
        cache_key = f"{session_id}|{fingerprint}" if session_id else None

        # A post-tool user message (e.g. piSynapse append_continuation_reminder)
        # sits AFTER the tool result: cache reuse only sends messages[-1], so
        # reusing a conversation here would silently drop the tool result and
        # the model would hallucinate placeholder weather/data (2026-12-28).
        # Rebuild from the full message list instead.
        last_role = messages[-1].get("role") if isinstance(messages[-1], dict) else ""
        prev_role = (messages[-2].get("role")
                     if len(messages) > 1 and isinstance(messages[-2], dict) else "")
        post_tool_user = last_role == "user" and prev_role == "tool"
        can_reuse = cache_key is not None and self._cache_max() > 0 and not post_tool_user
        reused = None
        if can_reuse:
            reused = self._cached_conversation(cache_key)

        with self._lock:
            if reused is not None:
                conv = reused
            else:
                cdec = None
                if constrained and tool_objs:
                    try:
                        from litert_lm.interfaces import ConstrainedDecodingConfig
                        cdec = ConstrainedDecodingConfig(enable=True)
                    except Exception as e:  # older litert_lm / stub without it
                        LOG.warning("constrained_decoding requested but unavailable: %s", e)
                conv = self.engine.create_conversation(
                    messages=prelude or None,
                    tools=tool_objs,
                    automatic_tool_calling=False,
                    sampler_config=sampler,
                    max_output_tokens=max_output,
                    constrained_decoding_config=cdec,
                )
                if can_reuse:
                    self._preserve_conversation(cache_key, conv)
            try:
                if stream:
                    self._chat_stream(conv, current, max_output, thinking, session_id, prompt_tokens)
                else:
                    self._chat_once(conv, current, max_output, thinking, prompt_tokens)
            except Exception:
                # Engine failure poisons the cached conversation (see
                # _evict_conversation) — drop it so the client's retry
                # rebuilds a fresh one instead of hitting a dead session.
                if can_reuse:
                    self._evict_conversation(session_id)
                raise
            finally:
                # Only close conversations we are NOT caching — a cached
                # conversation must stay open for reuse (closing it makes the
                # next request fail with "Conversation is closed").
                if reused is None and not can_reuse:
                    conv.close()

    def _usage_block(self, prompt_tokens: int | None, text: str) -> dict | None:
        """OpenAI-style usage for a response (additive; omitted on failure)."""
        if prompt_tokens is None:
            return None
        usage: dict = {"prompt_tokens": prompt_tokens}
        try:
            if text:
                usage["completion_tokens"] = len(self.engine.tokenize(text))
            else:
                usage["completion_tokens"] = 0
        except Exception:
            pass
        return usage

    def _chat_once(self, conv, current, max_output, thinking, prompt_tokens=None):
        resp = conv.send_message(
            current, max_output_tokens=max_output, thinking_config=thinking
        )
        message = {
            "role": "assistant",
            "content": _text_of(resp),
            "reasoning_content": resp.get("reasoning_content") or "",
        }
        if resp.get("tool_calls"):
            message["tool_calls"] = resp["tool_calls"]
        reason = _finish_reason(resp)
        if reason == "stop" and not resp.get("tool_calls") and _output_hit_cap(
            self.engine, message["content"], max_output
        ):
            reason = "length"
        out = {
            "id": f"chatcmpl-{int(time.time() * 1000)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": self.model_id,
            "choices": [{
                "index": 0,
                "message": message,
                "finish_reason": reason,
            }],
        }
        usage = self._usage_block(prompt_tokens, message["content"])
        if usage is not None:
            out["usage"] = usage
        self._send_json(200, out)

    def _chat_stream(self, conv, current, max_output, thinking, session_id=None, prompt_tokens=None):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.flush()
        saw_tool_calls = False
        last_chunk: dict | None = None
        text_acc: list[str] = []
        try:
            for chunk in conv.send_message_async(
                current, max_output_tokens=max_output, thinking_config=thinking
            ):
                last_chunk = chunk
                delta = {}
                if chunk.get("reasoning_content"):
                    delta["reasoning_content"] = chunk["reasoning_content"]
                if chunk.get("content"):
                    text = _text_of(chunk)
                    if text:
                        delta["content"] = text
                        text_acc.append(text)
                if chunk.get("tool_calls"):
                    delta["tool_calls"] = chunk["tool_calls"]
                    saw_tool_calls = True
                if delta:
                    self._sse({"choices": [{"index": 0, "delta": delta, "finish_reason": None}]})
            reason = _finish_reason(last_chunk, saw_tool_calls=saw_tool_calls)
            if reason == "stop" and not saw_tool_calls and _output_hit_cap(
                self.engine, "".join(text_acc), max_output
            ):
                reason = "length"
            final = {
                "choices": [{
                    "index": 0,
                    "delta": {},
                    "finish_reason": reason,
                }],
            }
            usage = self._usage_block(prompt_tokens, "".join(text_acc))
            if usage is not None:
                final["usage"] = usage
            self._sse(final)
            self._sse_done()
        except Exception as e:
            LOG.exception("stream failed")
            # Engine failure poisons the cached conversation (see
            # _evict_conversation) — drop it so the client's retry rebuilds
            # a fresh one. SSE already started, so no re-raise: just report.
            if session_id:
                self._evict_conversation(session_id)
            try:
                self._sse({"error": {"message": str(e)}})
            except Exception:
                pass


def main():
    global _cfg, _config_path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--max-num-tokens", type=int, default=None)
    parser.add_argument("--model", default=None, help="path to the .litertlm file")
    parser.add_argument("--ringbuffers", action="store_true", default=None, help="use_ringbuffers_local_attention=True")
    parser.add_argument("--no-mtp", action="store_true", default=None, help="disable speculative decoding (MTP)")
    parser.add_argument("--ynnpack", action="store_true", default=None, help="enable YNNPACK delegate")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    cfg = dict(DEFAULT_CONFIG)
    _config_path = Path(__file__).resolve().parent / "config.json"
    if _config_path.exists():
        cfg.update(json.loads(_config_path.read_text(encoding="utf-8")))
        cfg["model_path"] = os.path.expanduser(cfg["model_path"])
    if args.port is not None:
        cfg["port"] = args.port
    if args.max_num_tokens is not None:
        cfg["max_num_tokens"] = args.max_num_tokens
    if args.model is not None:
        cfg["model_path"] = args.model
    if args.ringbuffers is not None:
        cfg["use_ringbuffers_local_attention"] = args.ringbuffers
    if args.no_mtp is not None:
        cfg["speculative_decoding"] = not args.no_mtp
    if args.ynnpack is not None:
        cfg["enable_ynnpack"] = args.ynnpack

    engine = _create_engine(cfg)
    _cfg = cfg

    # Warm up the engine on startup so the first real request doesn't pay
    # the kernel-compilation / cache-warming penalty.  Best-effort: a
    # failure here must not prevent the server from starting.
    try:
        LOG.info("warming up engine...")
        warmup_conv = engine.create_conversation(
            messages=None,
            automatic_tool_calling=False,
        )
        warmup_conv.send_message("Merhaba", max_output_tokens=4)
        warmup_conv.close()
        LOG.info("engine warm-up complete")
    except Exception as e:
        LOG.warning("engine warm-up failed (non-fatal): %s", e)

    Handler.engine = engine
    Handler.model_id = cfg["model_id"]

    def _sighup_handler(signum, frame):
        LOG.info("SIGHUP received — reloading config.json")
        result = reload_engine()
        if result.get("ok"):
            LOG.info("reload: %s", result.get("message") or "engine reloaded")
        else:
            LOG.error("reload failed: %s", result.get("error"))

    signal.signal(signal.SIGHUP, _sighup_handler)

    server = ThreadingHTTPServer((cfg["host"], int(cfg["port"])), Handler)
    server.daemon_threads = True
    LOG.info("piserve listening on http://%s:%d (SIGHUP=reload)", cfg["host"], int(cfg["port"]))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            engine.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
