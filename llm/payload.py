"""Constructs LLM request payloads (messages, tool schemas) per backend format."""
import json
import logging
import threading

from tools import TOOLS

logger = logging.getLogger("piSynapse")

_VALID_REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")


def _reasoning_effort(think: bool, requested: str | None = None) -> str:
    """Map think flag + level to a litert-lm reasoning_effort value.

    An explicit per-request level (UI menu) wins; otherwise fall back to the
    configured default read dynamically from the config module so that live
    settings updates take effect without a server restart.
    """
    if not think:
        return "none"
    from config import get
    if requested is None:
        requested = get("LLM_REASONING_EFFORT", "medium") or "medium"
    effort = requested.strip().lower()
    if effort not in _VALID_REASONING_EFFORTS:
        logger.warning(f"Invalid reasoning_effort={effort!r}, falling back to 'medium'")
        return "medium"
    return effort


def _groq_reasoning_effort(think: bool, requested: str | None = None) -> str:
    """Map to Groq's reasoning_effort set: gpt-oss accepts low/medium/high.

    The gpt-oss family always reasons (there is no true off switch), so
    think=False maps to the cheapest level; the caller also hides the
    reasoning from the response in that case.
    """
    if not think:
        return "low"
    from config import get
    if requested is None:
        requested = get("LLM_REASONING_EFFORT", "medium") or "medium"
    effort = requested.strip().lower()
    if effort in ("high", "xhigh"):
        return "high"
    if effort in ("none", "minimal", "low"):
        return "low"
    return "medium"


# piserve keeps live conversations keyed by the string we send as session_id.
# Deleting / regenerating a chat in the app leaves the old conversation alive
# over there (with the pre-delete turn inside its KV cache). Bumping an epoch
# makes the next call use a fresh key — hence a fresh conversation — without
# adding a new piserve endpoint or crossing process boundaries.
_EPOCH_LOCK = threading.Lock()
_GLOBAL_EPOCH = 0
_USER_EPOCHS: dict[str, int] = {}
_PAIR_EPOCHS: dict[tuple[str, str], int] = {}
_MAX_EPOCH_KEYS = 1024


def invalidate_litert_cache(user_id: str | None = None, session_id: str | None = None) -> None:
    """Make existing piserve conversations in this scope unreachable.

    user_id + session_id -> one chat (delete / regenerate / branch).
    user_id only         -> all chats of that user (logout).
    neither              -> all chats in this process (backend / model switch).
    """
    global _GLOBAL_EPOCH
    with _EPOCH_LOCK:
        if user_id is None:
            _GLOBAL_EPOCH += 1
            _USER_EPOCHS.clear()
            _PAIR_EPOCHS.clear()
            return
        uid = user_id or "default"
        if session_id is None:
            _USER_EPOCHS[uid] = _USER_EPOCHS.get(uid, 0) + 1
            _PAIR_EPOCHS.clear()
            while len(_USER_EPOCHS) > _MAX_EPOCH_KEYS:
                _USER_EPOCHS.pop(next(iter(_USER_EPOCHS)))
        else:
            key = (uid, session_id)
            _PAIR_EPOCHS[key] = _PAIR_EPOCHS.get(key, 0) + 1
            while len(_PAIR_EPOCHS) > _MAX_EPOCH_KEYS:
                _PAIR_EPOCHS.pop(next(iter(_PAIR_EPOCHS)))


def litert_cache_key(user_id: str | None, session_id: str) -> str:
    """User-scoped piserve conversation key with an invalidation epoch.

    Always sent on litert payloads (the server ignores it while
    conversation_cache_max is 0); two users sharing a session_id can never
    share a live conversation. The `#g..u..s..` suffix appears only AFTER an
    explicit invalidation, so the historical key format stays byte-identical
    at epoch 0.
    """
    uid = user_id or "default"
    with _EPOCH_LOCK:
        g = _GLOBAL_EPOCH
        u = _USER_EPOCHS.get(uid, 0)
        pair_epoch = _PAIR_EPOCHS.get((uid, session_id), 0)
    base = f"{uid}:{session_id or ''}"
    return f"{base}#g{g}u{u}s{pair_epoch}" if (g or u or pair_epoch) else base


def _build_payload(
    messages: list[dict],
    *,
    stream: bool = False,
    think: bool = False,
    use_tools: bool = True,
    tool_list: list[dict] | None = None,
    backend: str | None = None,
    reasoning_effort: str | None = None,
    session_cache_key: str | None = None,
) -> dict:
    # Read live values so UI setting changes apply without a restart.
    from config import DEFAULT_LLM_MAX_OUTPUT_TOKENS, DEFAULT_LLM_NUM_CTX, get
    backend = (backend or get("LLM_BACKEND", "litert")).lower()
    model_name = get("LLM_MODEL", "gemma4-e2b")
    temperature = get("LLM_TEMPERATURE", 0.6)
    top_p = get("LLM_TOP_P", 0.85)
    top_k = get("LLM_TOP_K", 40)
    max_output = int(get("LLM_MAX_OUTPUT_TOKENS", DEFAULT_LLM_MAX_OUTPUT_TOKENS) or DEFAULT_LLM_MAX_OUTPUT_TOKENS)

    if backend in ("litert", "groq"):
        # Both are OpenAI-compatible chat APIs; groq is a hosted cloud API,
        # so it gets neither the piServe conversation cache nor litert's
        # reasoning_effort/top_k extensions.
        payload = {
            "model": model_name.replace(":", "-") if backend == "litert" else model_name,
            "messages": messages,
            "stream": stream,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_output,
        }
        if backend == "litert":
            payload["top_k"] = top_k
            # litert-lm only reads max_completion_tokens; max_tokens is ignored.
            payload["max_completion_tokens"] = max_output
            # Gemma 4 thinking is a native request-level feature (litert-lm >= 0.15):
            # "none" disables it, any of minimal/low/medium/high/xhigh enables it.
            payload["reasoning_effort"] = _reasoning_effort(think, reasoning_effort)
            if session_cache_key:
                payload["session_id"] = session_cache_key
        else:
            # Groq reasoning models (gpt-oss) always reason; the effort level
            # controls how much and include_reasoning keeps the reasoning out
            # of the response when think mode is off.
            payload["reasoning_effort"] = _groq_reasoning_effort(think, reasoning_effort)
            payload["include_reasoning"] = bool(think)
        if use_tools:
            payload["tools"] = tool_list if tool_list is not None else TOOLS
        return payload

    payload = {
        "model": model_name,
        "messages": messages,
        "stream": stream,
        "think": think,
        "options": {
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "num_ctx": get("LLM_NUM_CTX", DEFAULT_LLM_NUM_CTX),
            "num_batch": get("LLM_NUM_BATCH", 256),
            # Cap generation length so MAX_OUTPUT_TOKENS behaves the same as
            # litert's max_completion_tokens (done_reason="length" on cutoff).
            "num_predict": max_output,
        },
        "keep_alive": get("LLM_KEEP_ALIVE", "4h"),
    }
    if use_tools:
        payload["tools"] = tool_list if tool_list is not None else TOOLS
    return payload


async def _build_full_messages(
    base_msgs: list[dict],
    memories: list[dict],
    summary: str,
    email_session_id: str,
    tool_group: str | None = None,
    user_id: str | None = None,
) -> list[dict]:
    from db import effective_setting
    from messages import set_request_language
    from prompt import build_context, get_email_context, get_system_prompt, get_tool_system_prompt

    # Per-user preferences, resolved once per request (single source:
    # user row -> live global -> code default).
    user_city = await effective_setting(user_id, "DEFAULT_CITY", "")
    set_request_language(await effective_setting(user_id, "UI_LANGUAGE", "en"))

    ctx = build_context(
        memories=memories or None,
        summary=summary,
        email_context=await get_email_context(email_session_id, user_id or "default") or None,
    )
    if tool_group:
        system = get_tool_system_prompt(tool_group, user_city=user_city) + ctx
        if tool_group == "web":
            # The appended context (current date) sits AFTER the group prompt;
            # with the web group selected for an external factual lookup the
            # small model then asked a clarifying question instead of calling
            # web_search (2026-12-28). Re-assert the action after the context.
            system += (
                "\n\nFor this request, call web_search first before answering; "
                "do not ask the user to clarify a named title or entity."
            )
    else:
        system = get_system_prompt(user_city=user_city) + ctx

    return [{"role": "system", "content": system}] + base_msgs


def _estimate_msg_tokens(message: dict) -> int:
    """Rough token estimate (chars/4; ~850 for images/audio) for one message."""
    content = message.get("content") or ""
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict):
                ptype = part.get("type", "")
                if ptype in ("image_url", "input_audio"):
                    total += 850
                else:
                    total += len(str(part.get("text") or "")) // 4
            else:
                total += len(str(part)) // 4
        return max(1, total)
    return max(1, len(str(content)) // 4)


def trim_messages_for_context(
    messages: list[dict],
    *,
    context_window: int,
    reserved_output: int,
    tools_tokens: int = 0,
) -> list[dict]:
    """Drop the oldest history messages so the prompt fits the model's context.

    ``messages[0]`` is assumed to be the system message and is always kept, as
    is the newest (current) message. Older messages are dropped from the oldest
    side once the estimated token budget is exceeded. The output reservation is
    capped at a quarter of the context so as much room as possible goes to
    history (important for small-context backends like litert's server ceiling).
    """
    if len(messages) <= 1:
        return messages
    system = messages[0]
    rest = messages[1:]
    fixed = _estimate_msg_tokens(system) + max(0, int(tools_tokens))
    floor = 128

    # The current turn (last user message + any in-flight tool round-trips) is
    # mandatory — the model must see the user's request to answer it.
    last_user_idx = len(rest) - 1
    for i in range(len(rest) - 1, -1, -1):
        if rest[i].get("role") == "user":
            last_user_idx = i
            break
    mandatory = rest[last_user_idx:]
    mandatory_tokens = sum(_estimate_msg_tokens(m) for m in mandatory)

    reserve = min(int(reserved_output), max(floor, context_window // 4))
    reserve = max(1, min(reserve, context_window - fixed - mandatory_tokens - floor))
    budget = context_window - fixed - reserve - mandatory_tokens
    if budget <= 0:
        logger.debug("Context trim: no room for history (ctx=%d, fixed=%d), keeping only the current turn", context_window, fixed)
        return [system] + mandatory

    older = rest[:last_user_idx]
    total_older = sum(_estimate_msg_tokens(m) for m in older)
    if total_older <= budget:
        return messages

    extra = []
    used = 0
    for m in reversed(older):
        cost = _estimate_msg_tokens(m)
        if used + cost > budget:
            break
        extra.append(m)
        used += cost
    extra.reverse()
    # Atomic triple pass: an assistant+tool_calls keeps only the tool results
    # that immediately follow it; orphan results (assistant call cut away) and
    # trailing assistant calls without results are dropped so the backend
    # never sees a split triple.
    kept: list[dict] = []
    i = 0
    while i < len(extra):
        m = extra[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            kept.append(m)
            i += 1
            while i < len(extra) and extra[i].get("role") == "tool":
                kept.append(extra[i])
                i += 1
        elif m.get("role") == "tool":
            i += 1  # orphan result without its assistant call
        else:
            kept.append(m)
            i += 1
    while kept and kept[-1].get("role") == "assistant" and kept[-1].get("tool_calls"):
        kept.pop()
    extra = kept
    logger.debug(
        "Context trim: %d -> %d history msgs (ctx=%d, fixed=%d, reserve=%d)",
        len(older), len(extra), context_window, fixed, reserve,
    )
    return [system] + extra + mandatory


def _normalize_messages_for_backend(messages: list[dict], backend: str = "ollama") -> list[dict]:
    if backend not in ("litert", "groq"):
        return messages

    result = []
    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")
        images = msg.get("images")

        new_msg: dict = {"role": role}

        if images and role in ("user",):
            parts = [{"type": "text", "text": content or ""}]
            for img_b64 in images:
                if isinstance(img_b64, str):
                    if img_b64.startswith("data:"):
                        header = img_b64.split(",")[0] if "," in img_b64 else ""
                        data = img_b64.split(",", 1)[1] if "," in img_b64 else img_b64
                        if "audio" in header:
                            parts.append({"type": "input_audio", "input_audio": {"data": data}})
                        else:
                            parts.append({"type": "image_url", "image_url": {"url": img_b64}})
                    else:
                        parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}})
            new_msg["content"] = parts
        else:
            new_msg["content"] = content

        if "tool_calls" in msg:
            tcs = msg["tool_calls"]
            normalized_tcs = []
            for tc in tcs:
                fn = tc.get("function", {})
                args = fn.get("arguments", {})
                if isinstance(args, dict):
                    fn["arguments"] = json.dumps(args)
                normalized_tcs.append(tc)
            new_msg["tool_calls"] = normalized_tcs
        if "tool_call_id" in msg:
            new_msg["tool_call_id"] = msg["tool_call_id"]
        # Tool-result attribution: the bridge sets tool_name on tool results;
        # LiteRT also accepts the OpenAI `name` field. Dropping both left
        # multi-turn tool results indistinguishable (audit Y12). Groq is
        # strict OpenAI: only `name` is safe there (no custom tool_name key).
        if "tool_name" in msg:
            if backend == "litert":
                new_msg["tool_name"] = msg["tool_name"]
            new_msg["name"] = msg.get("name") or msg["tool_name"]
        elif "name" in msg:
            new_msg["name"] = msg["name"]

        result.append(new_msg)

    return result
