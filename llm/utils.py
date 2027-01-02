"""Shared HTTP client, tool-leak detection, and text cleanup for LLM modules."""
import json
import logging
import re

import httpx

from config import get
from tools import TOOL_NAMES

logger = logging.getLogger("piSynapse")

_http_client: httpx.AsyncClient | None = None

# Anti-loop guards (2026-08-22 notes tool-call loop incident): a small model
# may keep re-emitting the same tool call instead of summarizing its result.
# Shared by the streaming (llm/stream.py) and non-streaming (llm/chat.py) loops.
FINALIZE_NUDGE = (
    "[System note: your previous tool call was already executed and its full "
    "result is in the conversation above. Do NOT call any tool again — "
    "summarize that result for the user in plain text now.]"
)
EMPTY_ANSWER_FALLBACK = (
    "İşlem tamamlandı ancak özet oluşturulamadı. Lütfen isteğini tekrar dener misin?"
)

# -- Lookup-vs-mutation classification -------------------------------#
# Tools that only gather data. When a round calls nothing but lookups and the
# user's request asked for an action on what was found, a small model tends to
# stop and summarise instead of completing the mutation — the eval's dominant
# failure mode (cal-03/cal-05, task-04, note-03). These sets drive the
# deterministic continuation nudge in the tool loops.
LOOKUP_TOOLS = {
    "get_datetime", "get_weather",
    "list_emails", "read_email", "search_emails",
    "list_calendar_events", "list_notes", "read_note", "search_notes",
    "list_tasks", "search_tasks",
}

MUTATION_TOOLS = {
    "create_calendar_event", "create_note", "create_task",
    "update_calendar_event", "update_note",
    "delete_calendar_event", "delete_note", "delete_task",
    "complete_task", "send_email",
}


def is_lookup_tool(name: str) -> bool:
    return name in LOOKUP_TOOLS


def is_mutation_tool(name: str) -> bool:
    return name in MUTATION_TOOLS


# User-request cues that the message wants an ACTION on data the model must
# look up first. Turkish stems deliberately match with suffixes ("göndermem
# lazım"), other languages match whole words so "add" never fires on
# "address". Only feeds a nudge — misses are harmless, over-matching only
# appends one extra instruction to the context.
_ACTION_CUE_STEMS = (
    "hatırlat", "hatirlat", "kur", "oluştur", "olustur", "ekle", "kaydet",
    "sil", "kaldır", "kaldir", "düzenle", "duzenle", "güncelle", "guncelle",
    "değiştir", "degistir", "tamamla", "tamamlandı", "tamamlandi", "işaretle",
    "isaretle", "gönder", "gonder", "yolla", "hazırla", "ertele", "cevapla",
    "yeni etkinlik", "yeni görev", "yeni gorev", "yeni not", "yeni hatırlatıcı",
)
_ACTION_CUE_WORDS = (
    "create", "add", "make", "delete", "remove", "erase", "update", "edit",
    "change", "modify", "reschedule", "postpone", "complete", "mark as done",
    "send", "reply", "draft", "schedule", "set up", "remind",
    "löschen", "loeschen", "erstellen", "hinzufügen", "hinzufuegen", "ändern",
    "aendern", "verschieben", "erledigen", "senden", "schreiben", "beantworten",
    "erinnere", "supprime", "supprimer", "créer", "creer", "ajouter", "modifier",
    "changer", "déplacer", "deplacer", "envoyer", "répondre", "repondre",
    "terminer", "rappelle", "borrar", "crear", "agregar", "modificar",
    "cambiar", "mover", "enviar", "responder", "completar", "recordar",
    "recuérdame", "programar",
)
_ACTION_WORD_RE = re.compile(
    r"\b(" + "|".join(sorted(_ACTION_CUE_WORDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def user_requested_action(user_text: str) -> bool:
    """True when the user's request clearly asks for an action on data
    (create/update/delete/complete/send/draft). Used only to decide whether
    to nudge the model to continue — never gates actual execution.
    """
    if not user_text:
        return False
    ml = user_text.lower()
    return any(stem in ml for stem in _ACTION_CUE_STEMS) or bool(_ACTION_WORD_RE.search(ml))


# Appended to the last tool result when a lookup-only round ends while the
# user's request still expects an action. Explicitly references the pattern
# the eval proved the model of record falls into (list -> stop).
CONTINUATION_NOTE = (
    "\n\n[Continuation required: the tools called so far only LOOKED information "
    "up, but the user's request asked for an action on it (create, update, "
    "delete, complete, mark done, or send). The details you need are in the "
    "results above — call the matching action tool NOW with the matching item. "
    "Do NOT write a final reply until that action has been performed.]"
)

# Truncation continuation (Aşama 2 item 2). Appended as a user-role message
# right after the PARTIAL assistant answer is anchored into the conversation:
# the model must resume from where it stopped, not regenerate from scratch
# (a blind regenerate tends to hit the same output cap at the same point).
# Shared by the stream (llm/stream.py) and non-stream (llm/chat.py) loops.
TRUNCATION_RETRY_NOTE = (
    "[Note: The previous reply was cut off mid-answer. "
    "Continue where you left off — start on a NEW line — and COMPLETE "
    "the answer fully without stopping early. Do not repeat items already listed.]"
)


def _looks_truncated(text: str) -> bool:
    """Heuristic: True when the reply ends at a dangling list marker (e.g. '4.')"""
    if not text:
        return False
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False
    return bool(re.match(r"^\d+\.\s*$", lines[-1].strip()))


# ── Context-overflow recovery (Aşama 2 item 1) ────────────────────────────────
# Shared by the stream (llm/stream.py) and non-stream (llm/chat.py) loops.

def _normalize_usage(payload: dict | None) -> dict | None:
    """Normalize backend token usage into {prompt_tokens, completion_tokens}.

    piServe (litert): OpenAI-style ``usage`` block on the response / final
    SSE chunk (content-exact via the engine tokenizer). Ollama:
    ``prompt_eval_count`` / ``eval_count`` on the final response. Accepts
    either the container (response/chunk) or the usage dict itself.
    Returns None when nothing usable is present — callers omit usage.
    """
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("usage"), dict):
        payload = payload["usage"]
    pt = payload.get("prompt_tokens")
    if not isinstance(pt, int):
        pt = payload.get("prompt_eval_count")
    ct = payload.get("completion_tokens")
    if not isinstance(ct, int):
        ct = payload.get("eval_count")
    out: dict = {}
    if isinstance(pt, int):
        out["prompt_tokens"] = pt
    if isinstance(ct, int):
        out["completion_tokens"] = ct
    return out or None


def _is_context_overflow(err: Exception) -> bool:
    msg = str(err).lower()
    # LiteRT parse failures ("Failed to parse tool calls from code block")
    # are NOT context overflows — they are grammar/parser errors on the
    # model's tool-call syntax. Misclassifying them as overflow triggers the
    # shrink+retry path, which cannot fix a parse error and just wastes a round.
    if "failed to parse tool calls" in msg:
        return False
    return any(k in msg for k in ("too long", "context length", "context window",
                                  "exceeding the maximum", "token ids are"))


# Per-tool-message compaction budget (chars). Head keeps what the result IS,
# tail keeps the ending (totals, conclusions, the most recent rows) — the old
# uniform 600-char head cut was proven to drop the decisive fields.
_SHRINK_HEAD_CHARS = 400
_SHRINK_TAIL_CHARS = 200


def _compact_text_result(content: str) -> str:
    """Head+tail compaction with an EXPLICIT elision marker (review 2026-12-15):
    the model must know content was cut, never mistake it for complete.
    """
    skipped = len(content) - _SHRINK_HEAD_CHARS - _SHRINK_TAIL_CHARS
    return (
        content[:_SHRINK_HEAD_CHARS]
        + f"\n[... {skipped} characters skipped in the middle ...]\n"
        + content[-_SHRINK_TAIL_CHARS:]
    )


def _compact_json_result(content: str, *, max_items: int = 8) -> str | None:
    """Element-boundary compaction for structured tool outputs (review
    2026-12-15): cutting mid-JSON breaks the structure. Lists keep the first
    max_items items, dicts the first max_items keys, with an explicit
    skip-count marker. Returns None when the content is not JSON or already
    fits — the caller then leaves it alone or falls back to head+tail.
    """
    try:
        data = json.loads(content)
    except (ValueError, TypeError):
        return None
    if isinstance(data, list) and len(data) > max_items:
        kept = json.dumps(data[:max_items], ensure_ascii=False)
        out = kept + f"\n[... {len(data) - max_items} more items skipped ...]"
    elif isinstance(data, dict) and len(data) > max_items:
        kept = {k: data[k] for k in list(data.keys())[:max_items]}
        out = json.dumps(kept, ensure_ascii=False) + f"\n[... {len(data) - max_items} more keys skipped ...]"
    else:
        return None
    # Elements themselves can be huge — keep the total bounded.
    if len(out) > _SHRINK_HEAD_CHARS + _SHRINK_TAIL_CHARS:
        out = _compact_text_result(out)
    return out


def _shrink_tool_responses(current_msgs: list[dict]) -> None:
    """Compact oversized tool results so the prompt fits the context window.

    Information-preserving (Aşama 2 item 1): JSON-like results are cut at
    element/key boundaries with an explicit skip marker; other text keeps
    head+tail with the skipped-char count between them. Small results
    (<= the old 600-char trigger) are untouched.
    """
    threshold = _SHRINK_HEAD_CHARS + _SHRINK_TAIL_CHARS
    for m in current_msgs:
        if m.get("role") != "tool" or not isinstance(m.get("content"), str):
            continue
        content = m["content"]
        if len(content) <= threshold:
            continue
        structured = _compact_json_result(content)
        m["content"] = structured if structured is not None else _compact_text_result(content)


def empty_answer_fallback() -> str:
    """User-facing fallback in the instance's UI_LANGUAGE.

    Kept as a function so setting changes apply live; the module constant
    above remains the canonical Turkish text for backwards compatibility.
    """
    from messages import get_message

    return get_message("llm_empty_reply")
MAX_IDENTICAL_EXECUTIONS = 2

# Detect when the model emits a tool call within plain text (leak).
# Historical failure mode (E4B server): the model emitted a literal
# <|tool_call|> tag (or echoed "name": "send_email" JSON) as plain text
# instead of producing a real tool_calls object. All three detectors below
# are OR'ed inside _check_tool_leak.
_TOOL_NAMES_ALTERNATION = "|".join(re.escape(n) for n in sorted(TOOL_NAMES, key=len, reverse=True))
# 1. Tool name followed by an argument payload, e.g. `get_datetime {"..."}` / `send_email(to=...)`
_TOOL_LEAK_RE = re.compile(r'\b(' + _TOOL_NAMES_ALTERNATION + r')\s*[\{\(]')
# 2. Literal tool-call tag the model may emit as text: <|tool_call|>, <tool_call>, </tool_call>
#    Tolerates pipe-vs-underscore mangling inside the tag itself (<tool|call>).
_TOOL_TAG_RE = re.compile(r'<\|?/?tool[|_]call\|?>', re.IGNORECASE)
# 3. JSON echo of a tool_calls object: "name": "send_email" in the reply text
_TOOL_JSON_NAME_RE = re.compile(r'"name"\s*:\s*"(' + _TOOL_NAMES_ALTERNATION + r')"')
# 4. Bracketed placeholders the model writes instead of calling: `[web_search]`,
#    `[web_search_results]` (Gemma 4 E2B pure-chat tool simulation, 2026-12-28).
_BRACKET_TOOL_RE = re.compile(
    r'\[\s*(' + _TOOL_NAMES_ALTERNATION + r')(?:_results)?\s*\]'
)
# Defensive strip: Qwen-style <think>...</think> and Gemma 4 channel tags.
# litert-lm already separates thinking into channels (never in content), but
# keep this in case the raw format ever leaks into a response.
_THINKING_STRIP_RE = re.compile(r'<think>.*?</think>|<\|channel>thought\n.*?<channel\|>', re.DOTALL)

# Strip "piSynapse:" prefix the model may prepend to responses
_PREFIX_RE = re.compile(r'^(?:piSynapse|PiSynapse|pisynapse|PISYNAPSE)\s*:\s*', re.IGNORECASE)

# Reasoning-channel wrapper tags that may surround thinking text
_REASONING_WRAP_RE = re.compile(r'<\|channel>.*?\n|<channel\|>|</?think>', re.DOTALL)

# Literal leaked tool call the model may write as plain text instead of a
# structured tool_calls object, e.g. `<|tool_call|>call:read_email{id:5}<tool_call|>`.
# Tolerates Gemma's mangled channel-tag variants (`<|tool_call>` / `<tool_call|>`),
# doubled braces (`call:list_notes{{}}` — seen when the native call template leaks
# through think mode) and a missing argument payload entirely.
# Group 1 = tool name, group 2 = `key:value` argument payload (optional).
_TOOL_CALL_TAG_RE = re.compile(
    r'<\|?/?tool[|_]call\|?>\s*call:\s*(\w+)\s*(?:'
    r'\{\{?([^{}]*)\}?\}|\(([^()]*)\))?\s*<\|?/?tool[|_]call\|?>',
    re.DOTALL,
)

# Tag-less residue: a leak whose channel tags were already stripped surfaces
# as a bare `call:name{{...}}` or `call: name(...)` fragment (observed in
# saved history and in Gemma's parenthesized web_search leak, 2026-12-28).
# Restricted to known tool names so ordinary prose containing "call:" is never
# touched. Closing braces are optional inside the payload so truncated-stream
# variants like `call:read_email{id:` (no closing brace/tag) are consumed
# entirely; parentheses use key=value pairs.
_TOOL_CALL_BARE_RE = re.compile(
    r'\bcall:\s*(' + _TOOL_NAMES_ALTERNATION + r')\s*(?:'
    r'\{\{?([^{}]*)(?:\}?\})?|\(([^()]*)\))?'
)


def parse_leaked_tool_call(text: str) -> dict | None:
    """Recover a tool call the model emitted as plain text.

    Some small models write `<|tool_call|>call:read_email{id:5}<tool_call|>`
    in the content channel instead of producing a real ``tool_calls`` object.
    Returns an OpenAI-style tool-call dict when found, else ``None``.
    """
    if not text:
        return None
    m = _TOOL_CALL_TAG_RE.search(text) or _TOOL_CALL_BARE_RE.search(text)
    if not m:
        return None
    name = m.group(1)
    g2 = m.group(2) if m.lastindex and m.lastindex >= 2 else None
    g3 = m.group(3) if m.lastindex and m.lastindex >= 3 else None
    args_src = g2 if g2 is not None else (g3 or "")
    args: dict = {}
    for kq, ku, val in re.findall(
        r'(?:"(\w+)"|(\w+))\s*[:=]\s*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|[^,}\s)]+)',
        args_src,
    ):
        key = kq or ku
        if val.startswith('"') and val.endswith('"'):
            try:
                val = json.loads(val)
            except (ValueError, TypeError):
                val = val[1:-1]
        elif val.startswith("'") and val.endswith("'"):
            val = val[1:-1].replace("\\'", "'")
        elif val.isdigit():
            val = int(val)
        elif val == "true":
            val = True
        elif val == "false":
            val = False
        elif val == "null":
            val = None
        else:
            try:
                val = float(val)
            except ValueError:
                pass
        args[key] = val
    return {
        "id": f"leaked_{name}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


_FENCE_RE = re.compile(r"(```.*?```)", re.DOTALL)


def _collapse_spaces_outside_fences(text: str) -> str:
    """Collapse runs of spaces/tabs, but never inside ``` code fences —
    collapsing there would corrupt indentation in code-containing replies.
    """
    parts = _FENCE_RE.split(text)
    return "".join(
        p if p.startswith("```") else re.sub(r"[ \t]{2,}", " ", p) for p in parts
    )


def _is_tool_call_json(candidate: str) -> bool:
    """True when ``candidate`` parses as JSON and every item is a
    tool-call-shaped object referencing a KNOWN tool name.
    """
    try:
        data = json.loads(candidate)
    except (ValueError, TypeError):
        return False
    items = data if isinstance(data, list) else [data]
    if not items:
        return False
    return all(
        isinstance(it, dict)
        and isinstance(it.get("name"), str)
        and it["name"] in TOOL_NAMES
        and "arguments" in it
        for it in items
    )


def _strip_json_tool_echo(text: str) -> str:
    """Remove standalone JSON echoes of tool_calls objects (per line).

    Only lines that are EXACTLY one JSON object/array of known tool calls
    are removed — JSON embedded inside prose or unknown tool names survive,
    so legitimate content is never touched. Pretty-printed multi-line echoes
    are deliberately left alone (conservative).
    """
    kept = []
    for line in text.splitlines():
        s = line.strip()
        if (
            len(s) > 1
            and s[0] in "[{"
            and s[-1] in "]}"
            and '"name"' in s
            and _is_tool_call_json(s)
        ):
            continue
        kept.append(line)
    return "\n".join(kept)


def strip_tool_leaks(text: str) -> str:
    """Remove leaked <|tool_call|> fragments from assistant text."""
    if not text:
        return text
    text = _TOOL_CALL_TAG_RE.sub("", text)
    text = _TOOL_CALL_BARE_RE.sub("", text)
    text = _TOOL_TAG_RE.sub("", text)
    text = _BRACKET_TOOL_RE.sub("", text)
    text = _strip_json_tool_echo(text)
    return _collapse_spaces_outside_fences(text).strip()


def litert_auth_headers() -> dict[str, str]:
    """Auth header for piServe when the operator configured a token.

    piServe requires X-Admin-Token on chat requests once PISERVE_ADMIN_TOKEN
    is set (loopback trust applies only when it is unset), so every LiteRT
    call site presents the same value from .env.
    """
    token = str(get("PISERVE_ADMIN_TOKEN", "") or "")
    return {"X-Admin-Token": token} if token else {}


def groq_auth_headers() -> dict[str, str]:
    """Bearer header for the Groq API (empty when no key is configured)."""
    key = str(get("GROQ_API_KEY", "") or "")
    return {"Authorization": f"Bearer {key}"} if key else {}


def llm_auth_headers(backend: str | None = None) -> dict[str, str]:
    """Auth headers for the active LLM backend (piServe token or Groq key)."""
    backend = (backend or get("LLM_BACKEND", "litert") or "litert").strip().lower()
    if backend == "groq":
        return groq_auth_headers()
    if backend == "litert":
        return litert_auth_headers()
    return {}


def groq_rate_limits(headers) -> dict | None:
    """Extract Groq's rate-limit headers into plain values (None when absent).

    Groq documents two windows: requests are per DAY (RPD) and tokens per
    MINUTE (TPM); ``retry-after`` appears only on a 429. The values are what
    the API reported on the last response - the UI shows them as remaining
    quota, not as a local estimate.
    """
    if not headers:
        return None

    def _int(name):
        try:
            raw = headers.get(name)
            return int(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    out = {
        "limit_requests": _int("x-ratelimit-limit-requests"),
        "remaining_requests": _int("x-ratelimit-remaining-requests"),
        "limit_tokens": _int("x-ratelimit-limit-tokens"),
        "remaining_tokens": _int("x-ratelimit-remaining-tokens"),
        "reset_requests": str(headers.get("x-ratelimit-reset-requests") or ""),
        "reset_tokens": str(headers.get("x-ratelimit-reset-tokens") or ""),
        "retry_after": str(headers.get("retry-after") or ""),
    }
    return out if any(v not in (None, "") for v in out.values()) else None


def _get_client() -> httpx.AsyncClient:
    global _http_client
    timeout = float(get("LLM_TIMEOUT", 600))
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(timeout=timeout, headers=litert_auth_headers())
        return _http_client
    try:
        if _http_client.timeout.connect != timeout:
            _http_client.timeout = httpx.Timeout(timeout)
    except Exception:
        pass
    return _http_client


def _check_tool_leak(text: str) -> bool:
    if not text:
        return False
    if _TOOL_TAG_RE.search(text) or _TOOL_JSON_NAME_RE.search(text) or _BRACKET_TOOL_RE.search(text):
        return True
    if "{" not in text and "(" not in text:
        return False
    return bool(_TOOL_LEAK_RE.search(text))


def clean_reasoning(text: str) -> str:
    """Normalize raw thinking-channel text for display.

    Strips channel/tag wrappers, the Gemma reasoning scaffold header
    ("Thinking Process:" — every litert/ollama reasoning stream starts
    with it; showing it verbatim reads as leaked machinery), and collapses
    excessive blank lines.
    """
    if not text:
        return ""
    cleaned = _REASONING_WRAP_RE.sub("", text)
    cleaned = re.sub(r"^\s*Thinking Process:\s*\n?", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def strip_prefix(text: str) -> str:
    return _PREFIX_RE.sub('', text)


# ── Shared pure-chat hatch + chip helpers (stream + non-stream parity) ──
# These lived in llm/stream.py; both chat paths need identical behavior
# (audit K2: the non-stream path silently dropped tool-needing questions).
# Injected into pure-chat requests (tools disabled): gives small models a
# deterministic escape verb instead of hoping they improvise FC syntax.
_TOOL_ASK_HINT = (
    "[system note] You currently have NO tools available in this conversation turn. "
    "If fulfilling the user's request requires a tool (notes, tasks, email, calendar, "
    "weather, memory, web), begin your reply with the exact token TOOL_NEEDED as the very "
    "first thing, before any other text."
)


def _wants_tools_hint(text: str) -> bool:
    """True when a tool-less reply opens with the TOOL_NEEDED escape marker."""
    return bool(text) and text.lstrip().upper().startswith("TOOL_NEEDED")


def _bare_tool_name(text: str) -> bool:
    """True when a tool-less reply is NOTHING but a known tool name.

    Small models sometimes answer a tool-needing prompt by blurting a
    single tool name ('get_weather') instead of using the marker.
    """
    if not text:
        return False
    stripped = text.strip().strip(".!? ").lower()
    return stripped in TOOL_NAMES


def _escalation_tools(full_text: str, user_message: str = "") -> tuple[list, str]:
    """Pick the SMALLEST sufficient toolset for an escalated round.

    Escalating with the full combined set costs ~49s TTFT on litert; a single
    group (~7 tools) streams its first token in ~13s. Priority:
    1. group inferred from the leaked tool call's name (deterministic)
    2. group inferred from keyword heuristics on the user message
    3. full combined set as last resort
    Returns (tools, scope_label_for_logging).
    """
    from tools.definitions import (
        TOOL_GROUPS,
        get_combined_tools,
        get_tools_for_group,
    )

    name_to_group: dict[str, str] = {}
    for grp, names in TOOL_GROUPS.items():
        for n in names:
            name_to_group.setdefault(n, grp)

    leaked = parse_leaked_tool_call(full_text)
    if leaked:
        g = name_to_group.get(leaked["function"]["name"])
        if g:
            return get_tools_for_group(g), g
    # Placeholder / malformed-call forms (`[web_search]`, `web_search(...)`):
    # infer the group from the tool name the model tried to use.
    m = _BRACKET_TOOL_RE.search(full_text) or _TOOL_LEAK_RE.search(full_text)
    if m:
        g = name_to_group.get(m.group(1))
        if g:
            return get_tools_for_group(g), g
    try:
        from llm.intent import _hit_groups, _keyword_group
        groups = _hit_groups(user_message or "")
    except Exception:
        groups = set()
    if len(groups) == 1:
        return get_tools_for_group(next(iter(groups))), f"{next(iter(groups))} (keyword)"
    if len(groups) > 1:
        # Genuinely multi-domain ("hava durumunu maille gönder"): a single
        # group would misroute one of the intents, so fall through to the
        # full combined set.
        return get_combined_tools(), "combined"
    # No keyword group matched — as a last resort use the single first-hit
    # heuristic (or combined if even that finds nothing).
    try:
        g = _keyword_group(user_message or "")
    except Exception:
        g = None
    if g:
        return get_tools_for_group(g), f"{g} (keyword)"
    return get_combined_tools(), "combined"

# ── Chip-origin instant clarify ────────────────────────────────────────────────
# Welcome chips carry no details. Instead of burning an LLM round-trip to have
# the model ask "what should it contain?", answer deterministically here —
# zero latency, zero tokens, and no placeholder executions possible.
_CHIP_CREATE_PATTERNS: dict[str, tuple[str, ...]] = {
    "tasks":    ("oluştur", "olustur", "ekle", "görev yap", "task", "todo"),
    "calendar": ("etkinlik oluştur", "olustur", "etkinlik ekle", "planla",
                 "toplantı", "randevu", "create event", "schedule"),
    "notes":    ("not oluştur", "not al", "not yaz", "oluştur", "create note", "new note"),
    "email":    ("gönder", "gonder", "send", "compose", "mail yaz", "e-posta yaz"),
}

_CHIP_CLARIFY_Q: dict[str, tuple[str, str]] = {
    "tasks":    ("Tabii! Görevin ne olsun ve tarihi var mı?",
                 "Sure! What's the task, and when is it due?"),
    "calendar": ("Tabii! Etkinlik ne olsun ve hangi gün, saat kaçta?",
                 "Sure! What's the event about, and what date and time?"),
    "notes":    ("Tabii! Notun içeriği ne olsun?",
                 "Sure! What should the note say?"),
    "email":    ("Tabii! Alıcı adresi, konu ve mesajı yazar mısın?",
                 "Sure! Who is the recipient, and what are the subject and message?"),
}


def _chip_clarify_question(tool_group: str, message: str) -> str | None:
    """Deterministic clarifying question for chip-origin create requests.

    Returns the question in the message's own language (simple heuristic),
    or None when the group isn't a create/send target or no create verb
    appears (list/read chips flow normally).
    """
    if tool_group not in _CHIP_CREATE_PATTERNS:
        return None
    low = message.lower()
    if not any(p in low for p in _CHIP_CREATE_PATTERNS[tool_group]):
        return None
    tr_chars = any(c in low for c in "çğıöşüÇĞİÖŞÜ") or any(
        w in low for w in ("için", "yarın", "bugün", "nasıl", "var mı"))
    q_tr, q_en = _CHIP_CLARIFY_Q[tool_group]
    return q_tr if tr_chars else q_en


# Read/display action verbs (field bug 2026-12-15): "mozilladan gelenin
# tümünü oku" matched NO keyword group (bare "oku" is in no list; "gelenin"
# is not "gelen kutusu"), so the pure-chat gate stayed closed, the model
# simulated read_email in plain text, and the turn died on the empty
# fallback. Arming the hint only injects the TOOL_NEEDED escape verb;
# escalation still requires the model to actually emit the marker or a
# leaked call — false arms cost one prompt line, never an execution.
_READ_ACTION_RE = re.compile(
    r"\b(?:oku|okur|okuma|okuyun|okuyalım|okuyayım|okuyabilir|okuyabilirsin|"
    r"göster|listele|getir|aç|read|show|open|list)\b"
    r"|\boku(?:r|ma|yun|yalım|yayım|yabilir)?\b",
    re.IGNORECASE,
)


def should_arm_tool_hint(user_text: str) -> bool:
    """Shared pure-chat gate (stream + non-stream parity).

    True only when the message actually touches a tool domain (keyword hit)
    or is a read/display action ("... oku", "read it", "show me") that
    needs an item the model cannot reach without tools (field bug
    2026-12-15). Pure-chat turns get no hint, so small models are never
    pushed into spurious TOOL_NEEDED escalations.
    """
    if not user_text:
        return False
    if _READ_ACTION_RE.search(user_text):
        return True
    try:
        from llm.intent import _hit_groups
    except Exception:
        return False
    try:
        return bool(_hit_groups(user_text))
    except Exception:
        return False


def chip_clarify_response(origin: str, think: bool, tool_group: str | None, last_user_msg: str) -> str | None:
    """Shared chip-origin fast path (stream + non-stream parity).

    Returns the deterministic clarifying question when a create/send chip
    carries no details, else None (normal flow continues to the model).
    """
    if (origin or "").strip().lower() == "chip" and not think:
        return _chip_clarify_question(tool_group or "", last_user_msg or "")
    return None


# Post-tool continuation reminder (2026-12-19): small models sometimes restart
# the whole answer (or greet again) after seeing tool results. The reminder
# echoes the user's request and forbids a restart; it is replaced in place, not
# accumulated, and lives only in the in-turn message list.
_CONT_MARK = "[System note: continue the SAME answer"

# Input-language detector. The 2026-12-28 multilingual probe showed small
# models mirror the language of the most recent tool result (a Turkish
# "İzmir: 9.1°C, Kapalı..." made English/Italian/Hindi turns answer in
# Turkish) even though LANGUAGE RULE says to mirror the user's words. A
# generic "same language" nudge was not enough; naming the detected language
# in the post-tool reminder fixed mirroring for en/it/hi with the exact same
# tool result. Kept dependency-free and deterministic for short chat input.
_LATIN_LANGS = {
    "Turkish": frozenset("ve bir bu şu ne nasıl bugün hava mı mi mu mü için ile çok daha var yok değil ama ben sen o biz siz onlar nerede zaman saat lütfen teşekkür merhaba yarın bugünkü kaç nedir kimin hangi neden evet hayır".split()),
    "English": frozenset("the is are am was were be been what how today weather like please a an to of in on for and or do does did can could would should you your my me it its this that these those with at from by about not yes no hello hi thanks thank tomorrow where when who which why".split()),
    "German": frozenset("der die das den dem des ist sind bin bist wie heute wetter bitte ein eine einen einem einer und oder nicht ich du er sie es wir ihr mit für auf von zu sich auch noch mal was wo wann wer warum ja nein danke hallo morgen gestern welche welcher welches".split()),
    "French": frozenset("le la les un une des du de et ou est sont quel quelle quels quelles temps fait aujourd hui bonjour merci je tu il elle nous vous ils elles ne pas pour avec dans sur ce cette ces qui que quoi comment plaît plait météo meteo demain hier oui non salut".split()),
    "Spanish": frozenset("el la los las un una unos unas es son qué que tiempo hace hoy cómo como está esta están por para con sin del y o no sí muy más mas pero mi tu su yo tú usted nosotros ellos gracias hola mañana clima pronóstico donde cuando quien cual porque".split()),
    "Italian": frozenset("il lo la gli le è sono che tempo fa oggi come stai sto per con senza un uno una di del della e o non sì si molto più ma mio tuo suo io tu lui lei noi voi loro grazie ciao domani ieri meteo previsioni dove quando chi perché".split()),
    "Portuguese": frozenset("o a os as é são que tempo hoje como está esta estão por para com sem um uma uns umas de do da e ou não sim muito mais mas meu tua seu eu você vocês eles elas obrigado obrigada olá clima previsão amanhã ontem onde quando quem porque".split()),
    "Dutch": frozenset("de het een is zijn hoe weer vandaag wat ik jij hij zij wij jullie niet wel en of met voor van op in te dat dit deze die er maar ook nog alstublieft dank hallo morgen gisteren waar wanneer wie waarom ja nee".split()),
    "Polish": frozenset("jest są jak jaka jaki dzisiaj dziś pogoda pogody proszę dziękuję cześć nie tak i lub w we na z ze do od dla to ten ta te ja ty on ona my wy oni się bardzo więcej ale co gdzie kiedy jutro wczoraj dzień dobry".split()),
    "Indonesian": frozenset("bagaimana cuaca hari ini apa yang di ke dari untuk dengan dan atau tidak ya saya kamu anda dia kami kita mereka adalah ada besok kemarin halo terima kasih selamat pagi siang malam dimana kapan siapa mengapa".split()),
    "Vietnamese": frozenset("hôm nay thời tiết thế nào là gì có không và hoặc của cho với ở trong tôi bạn anh chị em họ xin chào cảm ơn ngày mai hôm qua tại sao khi nào ai".split()),
    "Swedish": frozenset("det en ett är och hur vädret idag vad jag du han hon vi ni de inte ja nej med för av på i till att som men också hej tack imorgon igår var när vem varför".split()),
    "Czech": frozenset("je jsou jak jaké dnes počasí prosím děkuji ahoj ne ano a nebo v ve na z ze do od pro to ten ta te já ty on ona my vy oni se velmi více ale co kde kdy zítra včera dobrý den".split()),
    "Romanian": frozenset("este sunt cum ce vremea azi astăzi mâine ieri te rog mulțumesc bună da nu și sau în pe cu pentru de la din un o eu tu el ea noi voi ei ele foarte mai mult dar unde când cine de ce".split()),
    "Hungarian": frozenset("van vannak hogy milyen ma időjárás kérem köszönöm szia igen nem és vagy a az egy ban ben on en nál nél tól től ról ről ba be hoz hez hozzá én te ő mi ti ők hol mikor ki miért".split()),
}
_CHAR_HINTS = {
    "Turkish": set("ğış"),
    "German": set("ß"),
    "Spanish": set("ñ¿¡"),
    "Portuguese": set("ãõ"),
    "Polish": set("ąćęłńśźż"),
    "Vietnamese": set("ơưđạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ"),
    "Czech": set("řěů"),
    "Romanian": set("ăâîșț"),
    "Hungarian": set("őű"),
}


def detect_language_name(text: str) -> str | None:
    """Best-effort deterministic language name for the user's message.

    Script-based detection covers non-Latin languages; Latin-script languages
    are scored with compact function-word sets plus distinctive characters.
    Returns None when the signal is absent or tied, in which case callers use
    the generic language reminder rather than guessing a language name.
    """
    if not text or not text.strip():
        return None
    s = text.lower().replace("\u0307", "")
    if any("\uac00" <= ch <= "\ud7a3" or "\u1100" <= ch <= "\u11ff" or "\u3130" <= ch <= "\u318f" for ch in s):
        return "Korean"
    if any("\u3040" <= ch <= "\u30ff" for ch in s):
        return "Japanese"
    if any("\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf" for ch in s):
        return "Chinese"
    if any("\u0600" <= ch <= "\u06ff" or "\u0750" <= ch <= "\u077f" for ch in s):
        if any(ch in s for ch in "پچژگ"):
            return "Persian"
        if any(ch in s for ch in "ٹڈڑںے"):
            return "Urdu"
        return "Arabic"
    if any("\u0900" <= ch <= "\u097f" for ch in s):
        return "Hindi"
    if any("\u0400" <= ch <= "\u04ff" for ch in s):
        if any(ch in s for ch in "їієґ"):
            return "Ukrainian"
        if "ў" in s:
            return "Belarusian"
        if any(ch in s for ch in "ђљњћџ"):
            return "Serbian"
        if any(ch in s for ch in "ѓќѕ"):
            return "Macedonian"
        return "Russian"
    if any("\u0370" <= ch <= "\u03ff" for ch in s):
        return "Greek"
    if any("\u0590" <= ch <= "\u05ff" for ch in s):
        return "Hebrew"
    if any("\u0e00" <= ch <= "\u0e7f" for ch in s):
        return "Thai"
    tokens = re.findall(r"[^\W\d_]+", s)
    scores = {
        lang: sum(1 for tok in tokens if tok in words)
        for lang, words in _LATIN_LANGS.items()
    }
    for lang, hints in _CHAR_HINTS.items():
        if any(ch in hints for ch in s):
            scores[lang] = scores.get(lang, 0) + 2
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    if not ranked or ranked[0][1] == 0:
        return None
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None
    return ranked[0][0]


def append_continuation_reminder(msgs: list, user_text: str) -> None:
    req = (user_text or "").strip().replace("\n", " ")[:300]
    lang = detect_language_name(req)
    if lang:
        tail = ("Reply only in the language of the user's request above ("
                + lang + ").")
    else:
        tail = ("Reply only in the language of the user's request above; "
                "tool results may use another language.")
    note = (_CONT_MARK + " for the user's request below. Do not greet again, "
            "do not restart, do not repeat the plan.\nUser's request: " + req
            + "]\n" + tail)
    for i in range(len(msgs) - 1, -1, -1):
        c = msgs[i].get("content") if isinstance(msgs[i], dict) else None
        if isinstance(c, str) and c.startswith(_CONT_MARK):
            msgs[i]["content"] = note
            return
    msgs.append({"role": "user", "content": note})
