#!/usr/bin/env python3
"""piSynapse Chat API Router
Handles chat messages, streaming responses, session management, and memory.
"""

import asyncio
import json
import logging
import re
import traceback

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from auth import current_user, require_admin
from config import (
    DEFAULT_LLM_MAX_OUTPUT_TOKENS,
    DEFAULT_LLM_NUM_CTX,
    get,
)

# SSE keepalive between events (seconds). Slow middleboxes/tunnels drop
# streams that go quiet; browsers skip the resulting `: ping` comments.
KEEPALIVE_S = 15
from db import (
    _commit_with_retry,
    clear_history,
    delete_branch,
    delete_last_assistant,
    delete_memory,
    get_all_memories,
    get_all_sessions,
    get_db,
    get_history,
    get_memories,
    get_messages_to_summarize,
    get_session_meta,
    link_audits_to_message,
    save_message,
    search_memories,
    session_foreign,
    session_owned_by,
    set_session_pinned,
    update_session_name,
    update_session_summary,
)
from llm import chat_with_ollama, chat_with_ollama_stream, strip_prefix, summarize_conversation
from llm.payload import invalidate_litert_cache
from retrieval import merge_history, retrieve_relevant_history
from utils import log_preview

logger = logging.getLogger("piSynapse")


def _clean_assistant_reply(text: str) -> str:
    """Sanitize an assistant reply before it reaches history.

    Strips leaked tool-call fragments (`call:name{{...}}`, mangled channel
    tags) so the model can never imitate its own leaked syntax on later
    turns — that self-poisoning caused a tool-call loop (2026-08-22).
    Returns "" when nothing but leak fragments remain, signalling callers
    to skip persisting entirely.
    """
    from llm.utils import strip_tool_leaks

    return strip_tool_leaks(strip_prefix(text or ""))

router = APIRouter(prefix="/chat", tags=["chat", "sessions", "memories"])

# Per-session abort flags: session_id -> asyncio.Event (set = abort requested).
# Known limitation (accepted): two concurrent streams on the SAME session
# overwrite each other's event, so an abort targets the newest stream only.
# Single-user deployment + the UI's stop button always targets the current
# stream, so this race has no practical impact.
_abort_events: dict[str, asyncio.Event] = {}

# Sessions with an in-flight /stream turn. One active turn per session
# (reject policy, per LangSmith/Zylos): two parallel turns would both read
# the pre-existing history and interleave assistant writes, and the second
# would overwrite the first's abort event.
_busy_sessions: set[str] = set()

# Output allowance reserved at TPM pre-check time (actual usage is debited
# when the stream finishes). Bounds the turn before the model is invoked.
_TPM_OUTPUT_ALLOWANCE = 16384


# -- Token budget (OWASP LLM10) helpers --
# The limiter lives in main.py (process-global, per-user sliding window);
# imported lazily to avoid a circular import at module load.
def _estimate(text: object) -> int:
    from main import estimate_tokens

    return estimate_tokens(str(text or ""))


def _tpm_precheck(user_id: str, tokens: int) -> None:
    """Raise 429 when this turn would exceed the caller's per-minute budget."""
    from main import _token_limiter

    if not _token_limiter.check(user_id, tokens)[0]:
        raise HTTPException(status_code=429, detail="Token budget exceeded. Try again in a minute.")


def _tpm_debit(user_id: str, tokens: int) -> None:
    """Record actual usage after the work ran (never breaks the response)."""
    try:
        from main import _token_limiter

        _token_limiter.debit(user_id, tokens)
    except Exception:
        pass

# -- Follow-up resolution (web-aware) --
async def _resolve_followup(message: str, history: list[dict], session_id: str,
                           user_id: str) -> tuple[str, str] | None:
    """Resolve a follow-up message to (intent, tool_group), or None.

    Strict anaphoric follow-ups ("devam edelim ...") keep the LLM evidence
    resolver as a last resort; looser topic follow-ups ("hakkında daha
    detaylı bilgi ver") only trust deterministic session evidence (the last
    executed tool group / history markers), never a guess.
    """
    from llm import is_contextual_followup, is_topic_followup, llm_resolve_with_evidence, resolve_resume_context

    strict = is_contextual_followup(message)
    if not strict and not is_topic_followup(message):
        return None
    resolved = await resolve_resume_context(
        message, history, session_id=session_id, user_id=user_id, relaxed=not strict)
    if resolved:
        logger.info(f"Resume resolver -> {resolved} (session history): {log_preview(message)}")
        return "action", resolved
    if strict:
        return await llm_resolve_with_evidence(message, history)
    return None


async def _inject_previous_web_context(history: list[dict], session_id: str,
                                       user_id: str, message: str) -> bool:
    """Put the selected parts of the session's last web result before a follow-up.

    The result itself was never persisted in history; ``previous_web_context``
    re-runs the audited query (cached) and extracts what the new question is
    about. Attached to the current user turn in memory (never stored).
    """
    from web_search import previous_web_context

    block = await previous_web_context(session_id, user_id, message)
    if not block:
        return False
    # Attach to the CURRENT user turn (in memory only - the stored message is
    # untouched). A mid-conversation system message is treated as background
    # by the small model and ignored; context inside the user turn is used.
    last_user = next((m for m in reversed(history) if m.get("role") == "user"), None)
    if last_user is not None:
        last_user["content"] = (last_user.get("content") or "") + "\n\n" + block
    else:
        history.append({"role": "user", "content": block})
    return True


# -- Session ID validation --
# Allow: alphanumeric, hyphens, underscores. Max 64 chars.
# Rejects injection attempts, excessively long IDs, and path-traversal patterns.
_SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _validate_session_id(session_id: str) -> str:
    """Return session_id if valid, else raise 400."""
    if not _SESSION_ID_RE.match(session_id):
        raise HTTPException(
            status_code=400,
            detail="Invalid session_id: use only letters, numbers, hyphens, underscores (max 64 chars).",
        )
    return session_id


def _uid(request: Request) -> str:
    """Resolve the authenticated user_id set by the auth middleware.

    Never trust a client-supplied user_id: the middleware binds the API key
    to a user, overriding any spoofed value in the request body. Falls back
    to "default" on exempt paths where the middleware sets no user.
    """
    try:
        return current_user(request)
    except HTTPException:
        return "default"


# -- Request/Response Models --

class ChatRequest(BaseModel):
    message: str
    session_id: str = "default_session"
    user_id: str = "default"
    think_mode: bool = False
    images: list[str] = []
    reasoning_effort: str = ""
    # Set to "chip" by the UI when the send came from a welcome chip:
    # chip texts carry no details, so create/send tools must ask first.
    origin: str = ""


class ChatResponse(BaseModel):
    reply: str
    session_id: str
    history_length: int
    memories_saved: int
    pending_action: dict | None = None
    thinking: str | None = None
    verification_status: str | None = None
    retrieved_count: int = 0
    retrieval_ms: int = 0


class RenameRequest(BaseModel):
    name: str | None = None
    pinned: bool | None = None


class ExecuteRequest(BaseModel):
    session_id: str
    user_id: str = "default"
    tool: str
    params: dict


# -- Helpers --

async def _gather_memories(message: str, user_id: str, query_embedding: bytes | None = None) -> list[dict]:
    core = await get_memories(user_id=user_id, limit=5)
    relevant = await search_memories(message, user_id=user_id, limit=get("MEMORY_LIMIT", 10), query_embedding=query_embedding)
    seen, combined = set(), []
    for mem in core + relevant:
        if mem["id"] not in seen:
            seen.add(mem["id"])
            combined.append(mem)
    return combined[:get("MEMORY_LIMIT", 10)]


async def _shared_query_embedding(message: str) -> bytes | None:
    """Embed the query once so retrieval, intent and memory search share a
    single inference instead of embedding the message three times.
    """
    try:
        from embedding import embed_async
        return await embed_async(message)
    except Exception as e:
        logger.warning(f"Shared query embedding failed (falling back to per-call): {e}")
        return None


def _summary_token_trigger() -> int:
    """Prompt-token count that switches the summarizer into pressure mode.

    Mirrors trim_messages_for_context's reserve math so the trigger and the
    trimmer agree on what "usable" means:
    usable = ctx - min(max_output, max(128, ctx // 4)).
    """
    ctx = int(get("LLM_NUM_CTX", DEFAULT_LLM_NUM_CTX))
    max_out = int(get("LLM_MAX_OUTPUT_TOKENS", DEFAULT_LLM_MAX_OUTPUT_TOKENS) or DEFAULT_LLM_MAX_OUTPUT_TOKENS)
    reserve = min(max_out, max(128, ctx // 4))
    pct = float(get("SUMMARY_TOKEN_TRIGGER_PCT", 75) or 75)
    return max(1, int((ctx - reserve) * pct / 100.0))


async def _update_summary(session_id: str, user_id: str = "default", prompt_tokens: int | None = None):
    try:
        meta = await get_session_meta(session_id, user_id=user_id)
        # Token-pressure-aware trigger (2026-12-15): under real prompt
        # pressure (exact counts from piServe usage / ollama eval counts),
        # fold aged-out history AGGRESSIVELY — keep only the last
        # SUMMARY_PRESSURE_KEEP messages verbatim instead of waiting for
        # the message-count ladder. Prevents the long-tool-output overflow
        # class (few messages, huge context) the count ladder cannot see.
        pressure = prompt_tokens is not None and prompt_tokens >= _summary_token_trigger()
        to_summarize, new_boundary = await get_messages_to_summarize(
            session_id,
            get("SUMMARY_PRESSURE_KEEP", 6) if pressure else get("HISTORY_LIMIT", 12),
            meta["summarized_until"],
            1 if pressure else get("SUMMARY_BATCH_SIZE", 5),
            early_trigger=0 if pressure else get("SUMMARY_EARLY_TRIGGER", 6),
            user_id=user_id,
        )
        if not to_summarize:
            return
        new_summary = await summarize_conversation(to_summarize, meta["summary"])
        applied = await update_session_summary(
            session_id, new_summary, new_boundary, user_id=user_id,
            expected_until=meta["summarized_until"],
        )
        if not applied:
            logger.info(
                f"Summary write skipped for {session_id}: boundary advanced "
                "concurrently; the pending span refolds next turn."
            )
    except Exception as e:
        logger.error(f"Summary update failed for {session_id}: {e}")


async def _enrich_title(session_id: str, user_id: str = "default"):
    """Background task: replace the instant title with an LLM-generated one.

    Runs at the first opportunity (up to 4 messages, covering a fast second
    turn that lands before this background task) and only while the current
    name is still the instant title — an already enriched or user-renamed session
    is never overwritten. Reads the FIRST user + assistant messages from DB,
    calls the LLM, updates the session name. Failure is silent — the instant
    title stays as fallback.
    """
    try:
        if get("LLM_TITLE_ENRICHMENT", "on") != "on":
            return
        db = await get_db()
        async with db.execute("SELECT COUNT(*) FROM conversations WHERE session_id = ? AND user_id = ?", (session_id, user_id)) as cur:
            total = (await cur.fetchone())[0]
        if total < 2 or total > 4:
            return
        history = await get_history(session_id, limit=4, user_id=user_id)
        # get_history returns chronological (ASC) order: the first turn is first.
        user_msg = next((m["content"] for m in history if m["role"] == "user"), "")
        asst_msg = next((m["content"] for m in history if m["role"] == "assistant"), "")
        if not user_msg or not asst_msg:
            return
        from title import generate_instant_title, generate_llm_title
        async with db.execute(
            "SELECT name FROM sessions WHERE id = ? AND user_id = ?", (session_id, user_id)
        ) as cur:
            row = await cur.fetchone()
        current_name = row[0] if row else ""
        # Enrichable = no name yet, the create_session placeholder, or the
        # Instant title. Anything else was enriched or user-renamed.
        if current_name and current_name not in ("New Chat", "Yeni Sohbet") \
                and current_name != generate_instant_title(user_msg):
            return  # already enriched or renamed — never overwrite
        title = await generate_llm_title(user_msg, asst_msg)
        if title:
            await update_session_name(session_id, title, user_id=user_id)
    except Exception as e:
        logger.error(f"Title enrichment failed for {session_id}: {e}")


# -- Endpoints --

@router.post("/", response_model=ChatResponse)
async def chat_endpoint(req: ChatRequest, request: Request, background_tasks: BackgroundTasks):
    user_id = _uid(request)
    _validate_session_id(req.session_id)
    if not req.message.strip() and not req.images:
        raise HTTPException(status_code=400, detail="Message or image is required.")

    # Per-session rate limit (20 req/min per session)
    from main import _session_limiter
    # Bucket key includes the caller: a session id is not a capability, so a
    # foreign user must not be able to burn (or observe) another user's quota.
    allowed, _ = _session_limiter.allow(f"{user_id}:{req.session_id}")
    if not allowed:
        raise HTTPException(status_code=429, detail="Session rate limit exceeded. Try again later.")

    # Token budget pre-check (same contract as /chat/stream): bound the
    # unbounded user input before it reaches the model; actual usage is
    # debited in the finally below.
    _tpm_precheck(user_id, _estimate(req.message) + _TPM_OUTPUT_ALLOWANCE)

    from sync_engine import turn_finished, turn_started
    turn_started(user_id)
    try:
        await save_message(req.session_id, "user", req.message, images=req.images or None, user_id=user_id)

        from llm import _classify_intent
        query_embedding = await _shared_query_embedding(req.message)
        history_coro = get_history(req.session_id, limit=get("HISTORY_LIMIT", 12), user_id=user_id)
        retrieval_coro = retrieve_relevant_history(req.session_id, req.message, query_embedding=query_embedding, user_id=user_id)
        memories_coro = _gather_memories(req.message, user_id, query_embedding=query_embedding)
        meta_coro = get_session_meta(req.session_id, user_id=user_id)
        intent_coro = _classify_intent(req.message, query_embedding=query_embedding)

        history, retrieved, memories, meta, (intent, tool_group) = await asyncio.gather(
            history_coro, retrieval_coro, memories_coro, meta_coro, intent_coro
        )
        retrieved_msgs, ret_stats = retrieved
        history = merge_history(history, retrieved_msgs)

        if intent == "question" and tool_group is None:
            resolved_turn = await _resolve_followup(req.message, history, req.session_id, user_id)
            if resolved_turn:
                intent, tool_group = resolved_turn
                if tool_group == "web":
                    await _inject_previous_web_context(history, req.session_id, user_id, req.message)

        result = await chat_with_ollama(
            history, memories=memories, think=req.think_mode,
            summary=meta["summary"], user_id=user_id, session_id=req.session_id,
            intent=intent, tool_group=tool_group, reasoning_effort=req.reasoning_effort,
        )

        if result["pending_action"]:
            return ChatResponse(
                reply="", session_id=req.session_id, history_length=len(history),
                memories_saved=0, pending_action=result["pending_action"],
                retrieved_count=len(retrieved_msgs), retrieval_ms=round(ret_stats["latency_ms"]),
            )

        reply_text = _clean_assistant_reply(result["reply"])
        if reply_text:
            await save_message(req.session_id, "assistant", reply_text, reasoning=result.get("thinking"), user_id=user_id)
        else:
            logger.warning("Non-stream assistant reply empty after sanitization — not saved (session %s)", req.session_id)
        background_tasks.add_task(
            _update_summary, req.session_id, user_id,
            (result.get("usage") or {}).get("prompt_tokens"),
        )
        background_tasks.add_task(_enrich_title, req.session_id, user_id)

        return ChatResponse(
            reply=reply_text or result["reply"], session_id=req.session_id,
            history_length=len(history), memories_saved=result["memories_saved"],
            thinking=result.get("thinking"),
            retrieved_count=len(retrieved_msgs), retrieval_ms=round(ret_stats["latency_ms"]),
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Chat endpoint error: %s\n%s", e, traceback.format_exc())
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
    finally:
        turn_finished(user_id)
        # Debit actual usage (input + history + reply) after the turn.
        try:
            hist = sum(_estimate(m.get("content") or "") for m in history) if isinstance(history, list) else 0
            _tpm_debit(user_id, _estimate(req.message) + hist + _estimate(locals().get("reply_text")))
        except Exception:
            pass


@router.post("/stream")
async def chat_stream(req: ChatRequest, request: Request, background_tasks: BackgroundTasks):
    user_id = _uid(request)
    _validate_session_id(req.session_id)
    if not req.message.strip() and not req.images:
        raise HTTPException(status_code=400, detail="Message or image is required.")

    # Per-session rate limit (20 req/min per session)
    from main import _session_limiter
    # Bucket key includes the caller: a session id is not a capability, so a
    # foreign user must not be able to burn (or observe) another user's quota.
    allowed, _ = _session_limiter.allow(f"{user_id}:{req.session_id}")
    if not allowed:
        raise HTTPException(status_code=429, detail="Session rate limit exceeded. Try again later.")

    # One active turn per session (reject policy). See _busy_sessions doc.
    if req.session_id in _busy_sessions:
        raise HTTPException(status_code=409, detail="A reply is already being generated for this session.")
    _busy_sessions.add(req.session_id)
    from sync_engine import turn_finished as _turn_finished
    from sync_engine import turn_started as _turn_started
    _turn_started(user_id)

    # Token budget pre-check (OWASP LLM10): bound the unbounded user input
    # BEFORE it reaches the model. Actual usage (history + output) is debited
    # when the stream finishes, so a burst cannot outrun the budget.
    from main import _token_limiter, estimate_tokens
    if not _token_limiter.check(user_id, estimate_tokens(req.message) + _TPM_OUTPUT_ALLOWANCE)[0]:
        _busy_sessions.discard(req.session_id)
        _turn_finished(user_id)
        raise HTTPException(status_code=429, detail="Token budget exceeded. Try again in a minute.")

    # Ownership: a session id owned by another user answers exactly like a
    # nonexistent one (404) — no existence oracle, same contract as the
    # feedback paths. Runs before save_message so a foreign turn never
    # burns model compute on a reply that could not be persisted anyway.
    if await session_foreign(req.session_id, user_id):
        _busy_sessions.discard(req.session_id)
        _turn_finished(user_id)
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        await save_message(req.session_id, "user", req.message, images=req.images or None, user_id=user_id)

        from llm import _classify_intent
        query_embedding = await _shared_query_embedding(req.message)
        history_coro = get_history(req.session_id, limit=get("HISTORY_LIMIT", 12), user_id=user_id)
        retrieval_coro = retrieve_relevant_history(req.session_id, req.message, query_embedding=query_embedding, user_id=user_id)
        memories_coro = _gather_memories(req.message, user_id, query_embedding=query_embedding)
        meta_coro = get_session_meta(req.session_id, user_id=user_id)
        intent_coro = _classify_intent(req.message, query_embedding=query_embedding)

        history, retrieved, memories, meta, (intent, tool_group) = await asyncio.gather(
            history_coro, retrieval_coro, memories_coro, meta_coro, intent_coro
        )
        retrieved_msgs, ret_stats = retrieved
        history = merge_history(history, retrieved_msgs)

        if intent == "question" and tool_group is None:
            resolved_turn = await _resolve_followup(req.message, history, req.session_id, user_id)
            if resolved_turn:
                intent, tool_group = resolved_turn
                if tool_group == "web":
                    await _inject_previous_web_context(history, req.session_id, user_id, req.message)
    except Exception as e:
        # Setup failed before generate() ran, so its finally never fires —
        # release the session turn slot here.
        _busy_sessions.discard(req.session_id)
        _turn_finished(user_id)
        logger.error("Chat stream setup error: %s\n%s", e, traceback.format_exc())
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")

    reply_parts: list[str] = []
    reply_saved = False
    # Latest turn's prompt-token count (from the stream's done event usage) —
    # feeds the pressure-aware summary task added in generate()'s finally.
    stream_prompt_tokens: int | None = None
    abort_event = asyncio.Event()
    _abort_events[req.session_id] = abort_event

    async def generate():
        nonlocal reply_saved, reply_parts, stream_prompt_tokens
        stream_audit_ids: list[str] = []
        # Tunnel-tolerance fan-in: the model stream pumps into a queue while
        # this loop drains it. Idle gaps yield SSE comments (browsers skip
        # them — verified reader) so slow middleboxes never see a dead
        # stream. The inner iterator is NEVER cancelled (wait_for on it could
        # corrupt generator state); only the harmless queue.get times out.
        queue: asyncio.Queue = asyncio.Queue()

        async def pump():
            try:
                async for event in chat_with_ollama_stream(
                    history, memories=memories, think=req.think_mode,
                    summary=meta["summary"], user_id=user_id, session_id=req.session_id,
                    intent=intent, tool_group=tool_group, reasoning_effort=req.reasoning_effort,
                    origin=(req.origin or "").strip().lower(),
                    abort_event=abort_event,
                ):
                    await queue.put(event)
            finally:
                await queue.put(None)

        pump_task = asyncio.ensure_future(pump())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_S)
                except asyncio.TimeoutError:
                    if pump_task.done() and queue.empty():
                        break
                    yield ": ping\n\n"
                    continue
                if event is None:
                    break
                if abort_event.is_set():
                    logger.info("Stream aborted for session %s", req.session_id)
                    break
                if event.get("aborted"):
                    # Terminal abort from the stream itself (tools stopped):
                    # forward it, do NOT save as a full reply — the finally
                    # block below persists whatever partial text exists.
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    break
                if "token" in event:
                    reply_parts.append(event["token"])
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                elif event.get("done"):
                    full = _clean_assistant_reply("".join(reply_parts))
                    reply_saved = True  # also when skipped — never let finally re-save raw parts
                    stream_prompt_tokens = (event.get("usage") or {}).get("prompt_tokens")
                    done_payload = {'done': True, 'session_id': req.session_id,
                                    'memories_saved': event.get('memories_saved', 0),
                                    'retrieved_count': len(retrieved_msgs),
                                    'retrieval_ms': round(ret_stats['latency_ms'])}
                    if event.get("usage"):
                        # Forward to the client too (additive key; the context
                        # gauge UI consumes it).
                        done_payload['usage'] = event['usage']
                    # Exact context budget for the gauge: usable = ctx - reserve
                    # (same math as trim_messages_for_context).
                    _ctx = int(get("LLM_NUM_CTX", DEFAULT_LLM_NUM_CTX))
                    done_payload['context'] = {
                        'ctx': _ctx,
                        'reserve': min(int(get("LLM_MAX_OUTPUT_TOKENS", DEFAULT_LLM_MAX_OUTPUT_TOKENS)), _ctx // 4),
                    }
                    if full:
                        msg_id = await save_message(req.session_id, "assistant", full, reasoning=event.get("reasoning") or None, user_id=user_id)
                        await link_audits_to_message(msg_id, stream_audit_ids)
                        # Anchor for per-message regenerate branching (the frontend
                        # stores this id on the bubble and truncates context from it).
                        done_payload['message_id'] = msg_id
                    else:
                        logger.info("Streamed assistant reply empty after sanitization — not saved (session %s)", req.session_id)
                    yield f"data: {json.dumps(done_payload)}\n\n"
                elif "reasoning" in event:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                elif "rate_limits" in event:
                    # Provider quota counters (Groq) - forwarded as-is, the UI
                    # shows them next to the context gauge.
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                elif "confirm" in event:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                elif "tool" in event:
                    tinfo = event.get("tool") or {}
                    if tinfo.get("phase") == "end" and tinfo.get("audit_id") is not None:
                        stream_audit_ids.append(tinfo["audit_id"])
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                elif "gen_retry" in event:
                    # NOT terminal — the inner loop keeps generating after an
                    # in-flight retry (escalation/overflow/tool_leak). Returning
                    # here silently swallowed every post-retry token.
                    # The discarded attempt's already-streamed tokens must not
                    # reach the SAVED reply either: drop them so only the
                    # final round's text persists (retry duplication bug).
                    reply_parts = []
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                elif "error" in event:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    return
            if pump_task.done() and not pump_task.cancelled() and pump_task.exception() is not None:
                raise pump_task.exception()
        except Exception as e:
            logger.error("Chat stream generate error: %s\n%s", e, traceback.format_exc())
            yield f"data: {json.dumps({'error': 'Stream error'})}\n\n"
        finally:
            if not pump_task.done():
                pump_task.cancel()
            _abort_events.pop(req.session_id, None)
            # Release the one-turn-per-session slot and the sync busy marker.
            _busy_sessions.discard(req.session_id)
            _turn_finished(user_id)
            # Debit actual token usage (input history + message + output).
            # Estimate-only, guarded — never let accounting break the turn.
            try:
                from main import _token_limiter, estimate_tokens
                out = estimate_tokens("".join(reply_parts))
                hist = sum(estimate_tokens(str(m.get("content") or "")) for m in history) if isinstance(history, list) else 0
                _token_limiter.debit(user_id, estimate_tokens(req.message) + hist + out)
            except Exception:
                pass
            if not reply_saved and reply_parts:
                try:
                    partial = _clean_assistant_reply("".join(reply_parts))
                    if partial:
                        msg_id = await save_message(req.session_id, "assistant", partial, user_id=user_id)
                        await link_audits_to_message(msg_id, stream_audit_ids)
                        logger.info("Saved partial assistant reply after stream interruption")
                    else:
                        logger.info("Partial assistant reply empty after sanitization — not saved")
                    reply_saved = True
                except Exception as e:
                    logger.error("Failed to save partial reply: %s\n%s", e, traceback.format_exc())
            # Pressure-aware summary task: registered HERE (post-stream) so
            # the turn's real prompt-token count — captured from the done
            # event — reaches the trigger. Runs after the response finishes
            # (Starlette background semantics); None falls back to the
            # message-count ladder.
            summary_bg.add_task(_update_summary, req.session_id, user_id, stream_prompt_tokens)

    summary_bg = BackgroundTasks()
    summary_bg.add_task(_enrich_title, req.session_id, user_id)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        background=summary_bg,
    )


@router.post("/abort/{session_id}")
async def abort_generation(session_id: str, request: Request):
    _validate_session_id(session_id)
    event = _abort_events.get(session_id)
    if not event:
        return {"ok": True, "aborted": False}
    # Owner-only: a foreign session answers exactly like an idle one, so an
    # attacker cannot use the endpoint as a liveness oracle. The stream
    # handler saves the session row before creating the event, so any live
    # event has an owner to check against.
    if not await session_owned_by(session_id, _uid(request)):
        return {"ok": True, "aborted": False}
    event.set()
    logger.info("Abort requested for session %s", session_id)
    return {"ok": True, "aborted": True}


@router.post("/execute", response_model=ChatResponse)
async def execute_action(req: ExecuteRequest, request: Request):
    import time

    user_id = _uid(request)
    _validate_session_id(req.session_id)
    # Token budget: bound params before the tool runs, debit its output after.
    _tpm_precheck(user_id, _estimate(req.tool) + _estimate(json.dumps(req.params, ensure_ascii=False, default=str)))
    result = ""
    from tool_verification import run_verification
    from tools import CONFIRM_TOOLS, is_tool_success, run_tool, validate_confirm_params
    try:
        if req.tool in CONFIRM_TOOLS:
            err = validate_confirm_params(req.tool, req.params)
            if err:
                raise HTTPException(status_code=400, detail=err)
        t0 = time.perf_counter()
        try:
            result, entity_id = await run_tool(req.tool, req.params, context={"user_id": user_id, "session_id": req.session_id})
            success = is_tool_success(result)
        except Exception as e:
            logger.error("Execute action error: %s\n%s", e, traceback.format_exc())
            result = f"ERROR: {e}"
            entity_id = None
            success = False
        duration_ms = (time.perf_counter() - t0) * 1000
        # Manual executions (confirmed destructive actions) are exactly the
        # ones that must be audit-logged — the model loop already logs its
        # own tool calls, but /execute runs outside that loop.
        audit_id, verification_status = await run_verification(req.tool, req.params, result, success, entity_id=entity_id, duration_ms=duration_ms, error=None if success else result, user_id=user_id)
        msg_id = await save_message(req.session_id, "assistant", result, user_id=user_id)
        if audit_id is not None:
            await link_audits_to_message(msg_id, [audit_id])
        return ChatResponse(reply=result, session_id=req.session_id, history_length=0, memories_saved=0, verification_status=verification_status)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Execute action error: %s\n%s", e, traceback.format_exc())
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
    finally:
        _tpm_debit(user_id, _estimate(result))


class CorrectionRequest(BaseModel):
    audit_id: int
    expected_tool: str | None = None
    expected_group: str | None = None


@router.post("/tool-correction")
async def set_tool_correction(req: CorrectionRequest, request: Request):
    """Set a correction on a tool audit log entry for fine-tuning data collection.

    Called when the user identifies a tool call was incorrect. The user may
    send EITHER a precise expected_tool (exact tool name, power-user / curl)
    OR an expected_group (domain key from GET /tools/groups, the UI path) —
    at least one is required. Updates the fields and sets corrected_at.
    Scoped to the caller's own audit rows (multi-user invisibility).
    """
    from db import get_audit_tool_name, set_tool_correction
    from llm.intent import tool_group_keys
    from tools.definitions import TOOL_NAMES, TOOL_TO_GROUP

    uid = current_user(request)
    from db import FEEDBACK_DAILY_CAP, count_user_votes_today, record_feedback_vote

    if await count_user_votes_today(uid) >= FEEDBACK_DAILY_CAP:
        raise HTTPException(status_code=429, detail="Daily feedback limit reached. Try again tomorrow.")

    if not req.expected_tool and not req.expected_group:
        raise HTTPException(
            status_code=400,
            detail="Provide at least one of expected_tool or expected_group",
        )

    if req.expected_tool is not None and req.expected_tool not in TOOL_NAMES:
        valid_tools = ", ".join(sorted(TOOL_NAMES))
        raise HTTPException(
            status_code=400,
            detail=f"Invalid expected_tool: '{req.expected_tool}'. Valid tools: {valid_tools}",
        )

    if req.expected_group is not None and req.expected_group not in tool_group_keys():
        valid_groups = ", ".join(tool_group_keys())
        raise HTTPException(
            status_code=400,
            detail=f"Invalid expected_group: '{req.expected_group}'. Valid groups: {valid_groups}",
        )

    ok = await set_tool_correction(req.audit_id, req.expected_tool, req.expected_group, user_id=uid)
    if not ok:
        raise HTTPException(status_code=404, detail="Audit log entry not found")
    vote_group = req.expected_group or (TOOL_TO_GROUP.get(req.expected_tool) if req.expected_tool else None)
    await record_feedback_vote(req.audit_id, uid, "correct", vote_group)

    # Same-group "correction" (BUG-5): the picked group already matches the
    # tool's own group — a no-op, not a real correction. Surface it so the UI
    # can warn and so corpus_feeder skips these as noise.
    noop = False
    if req.expected_group is not None and req.expected_tool is None:
        tool_name = await get_audit_tool_name(req.audit_id, user_id=uid)
        if tool_name and TOOL_TO_GROUP.get(tool_name) == req.expected_group:
            noop = True

    return {
        "ok": True,
        "noop": noop,
        "audit_id": req.audit_id,
        "expected_tool": req.expected_tool,
        "expected_group": req.expected_group,
    }


class ConfirmRequest(BaseModel):
    audit_id: int


@router.post("/tool-confirm")
async def set_tool_confirmation(req: ConfirmRequest, request: Request):
    """Record a positive confirmation on a tool audit log entry.

    Called when the user marks a tool call as correct. A confirmation is the
    opposite of a correction, so any previously stored correction fields on
    the row are cleared (and vice versa) — a row holds at most one signal.
    Scoped to the caller's own audit rows (multi-user invisibility).
    """
    from db import set_tool_confirmation
    from tools.definitions import TOOL_TO_GROUP

    uid = current_user(request)
    from db import FEEDBACK_DAILY_CAP, count_user_votes_today, get_audit_tool_name, record_feedback_vote

    if await count_user_votes_today(uid) >= FEEDBACK_DAILY_CAP:
        raise HTTPException(status_code=429, detail="Daily feedback limit reached. Try again tomorrow.")

    ok = await set_tool_confirmation(req.audit_id, user_id=uid)
    if not ok:
        raise HTTPException(status_code=404, detail="Audit log entry not found")
    tool_name = await get_audit_tool_name(req.audit_id, user_id=uid)
    await record_feedback_vote(req.audit_id, uid, "confirm", TOOL_TO_GROUP.get(tool_name) if tool_name else None)
    return {"ok": True, "audit_id": req.audit_id}


class MessageFeedbackRequest(BaseModel):
    message_id: int
    value: str
    note: str | None = None


@router.post("/message-feedback")
async def post_message_feedback(req: MessageFeedbackRequest, request: Request):
    """Store a 👍/👎 verdict for an assistant message that had no tool call.

    The thumbs are now universal: every round is markable, so subtle failures —
    the model asking a clarifying question instead of acting, dropping the
    intent, or hallucinating a no-tool reply — are captured as data instead of
    silently lost. One row per message; marking the other thumb overwrites it.
    A free-text note on 👎 records *why* it was wrong.
    Scoped to the caller's own messages (multi-user invisibility).
    """
    from db import upsert_message_feedback

    if req.value not in ("up", "down"):
        raise HTTPException(status_code=400, detail="value must be 'up' or 'down'")

    ok = await upsert_message_feedback(req.message_id, req.value, req.note, user_id=current_user(request))
    if not ok:
        raise HTTPException(
            status_code=404,
            detail="Message not found, or it is not an assistant message",
        )
    return {"ok": True, "message_id": req.message_id, "value": req.value}


# -- Sessions --

@router.get("/sessions")
async def list_sessions(request: Request):
    return {"sessions": await get_all_sessions(_uid(request))}


@router.patch("/sessions/{session_id}")
async def rename_session(session_id: str, req: RenameRequest, request: Request):
    _validate_session_id(session_id)
    user_id = _uid(request)
    if req.name is not None:
        name = (req.name or "").strip()[:100] or "Unnamed"
        await update_session_name(session_id, name, user_id=user_id)
    if req.pinned is not None:
        await set_session_pinned(session_id, req.pinned, user_id=user_id)
    return {"ok": True}


@router.get("/sessions/{session_id}/summary")
async def get_session_summary(session_id: str, request: Request):
    """Rolling-summary visibility: the summary text and what it folded in.

    Numbers only on the gauge; the summary content is fetched on demand here
    and never embedded in SSE events.
    """
    _validate_session_id(session_id)
    user_id = _uid(request)
    meta = await get_session_meta(session_id, user_id=user_id)
    until = meta.get("summarized_until") or 0
    folded = 0
    if until:
        db = await get_db()
        async with db.execute(
            "SELECT COUNT(*) FROM conversations WHERE session_id = ? AND user_id = ? AND id <= ?",
            (session_id, user_id, until),
        ) as cur:
            folded = (await cur.fetchone())[0]
    return {
        "session_id": session_id,
        "summary": meta.get("summary") or "",
        "summarized_until": until,
        "folded_msgs": folded,
    }


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, request: Request):
    """Delete a session and all its messages, maps, and metadata.

    A foreign or unknown session answers 404 exactly like the stream path:
    deleting nothing must not look like success, and the status must not
    reveal that someone else owns the id.
    """
    _validate_session_id(session_id)
    uid = _uid(request)
    if not await session_owned_by(session_id, uid):
        raise HTTPException(status_code=404, detail="Session not found")
    await clear_history(session_id, user_id=uid)
    invalidate_litert_cache(user_id=uid, session_id=session_id)
    return {"ok": True, "message": f"Session '{session_id}' deleted."}


@router.delete("/messages/last/{session_id}")
async def delete_last_msg(session_id: str, request: Request):
    """Delete the last assistant message for regenerate.

    Called by the frontend before re-sending the user message so the
    stale reply never appears in the model's context window.
    """
    _validate_session_id(session_id)
    uid = _uid(request)
    removed = await delete_last_assistant(session_id, user_id=uid)
    invalidate_litert_cache(user_id=uid, session_id=session_id)
    return {"ok": True, "removed": removed}


class BranchRequest(BaseModel):
    message_id: int


@router.delete("/messages/branch/{session_id}")
async def delete_branch_msg(session_id: str, req: BranchRequest, request: Request):
    """Truncate a conversation from an anchored message onward.

    Per-message regenerate: the clicked assistant message is the anchor; it and
    everything saved after it are removed so the re-run draws a clean branch
    (same prompt, fresh reply) — matching ChatGPT/Claude branch semantics.
    """
    _validate_session_id(session_id)
    uid = _uid(request)
    removed = await delete_branch(session_id, req.message_id, user_id=uid)
    invalidate_litert_cache(user_id=uid, session_id=session_id)
    return {"ok": True, "removed": removed}


@router.get("/search")
async def search_messages(q: str = Query(..., min_length=1), request: Request = None):
    """FTS5 full-text search across all session messages."""
    from db import search_sessions
    results = await search_sessions(q, user_id=_uid(request))
    return {"ok": True, "results": results}


@router.post("/sessions")
async def create_session(req: RenameRequest | None = None, request: Request = None):
    """Explicitly create a new session with an optional name."""
    import uuid
    user_id = _uid(request)
    session_id = str(uuid.uuid4())[:12]
    name = (req.name.strip()[:100] if req and req.name else "New Chat") or "New Chat"
    from db import _write_lock, get_db
    db = await get_db()
    async with _write_lock():
        await db.execute(
            "INSERT OR IGNORE INTO sessions (id, name, created_at, last_active, user_id) VALUES (?, ?, datetime('now'), datetime('now'), ?)",
            (session_id, name, user_id),
        )
        await _commit_with_retry(db)
    return {"ok": True, "session_id": session_id, "name": name}


# -- History --

@router.get("/history")
async def get_chat_history(session_id: str = Query(...), request: Request = None):
    _validate_session_id(session_id)
    msgs = await get_history(session_id, limit=50, include_reasoning=True, include_audits=True, user_id=_uid(request))
    return {"session_id": session_id, "messages": msgs}


@router.post("/reload-corpus")
async def reload_corpus(request: Request):
    """Force the intent-routing corpus (base + additions.jsonl) to rebuild live.

    Normally the cache revalidates automatically via the additions file mtime on
    the next classification; this endpoint makes the refresh immediate and
    deterministic (e.g. after corpus_feeder.py --dry-run, or a --reset rebuild).
    Admin only — every user shares one embedding corpus, so the rebuild must
    not be triggerable by a normal authenticated session.
    """
    require_admin(request)
    from llm.intent import reset_tool_embed_cache
    reset_tool_embed_cache()
    return {"ok": True, "reloaded": True}


@router.delete("/history")
async def clear_chat_history(session_id: str = Query(...), request: Request = None):
    _validate_session_id(session_id)
    await clear_history(session_id, user_id=_uid(request))
    return {"status": "success", "message": f"'{session_id}' deleted."}


class ImportHistoryRequest(BaseModel):
    session_id: str
    # Bounded: one request must not be able to insert an unbounded number of
    # rows (the 4 MB body cap alone still allows thousands of tiny messages).
    messages: list[dict] = Field(max_length=2000)
    client_key: str


@router.post("/history/import")
async def import_chat_history(req: ImportHistoryRequest, request: Request):
    """Idempotently import a phone's local chat history for one session.

    Each message is keyed by `client_key` + index so re-syncs never create
    duplicate rows. Used by paired devices with SYNC_ALWAYS=on to mirror
    sessions created while offline.
    """
    _validate_session_id(req.session_id)
    from db import import_messages
    n = await import_messages(req.session_id, req.messages, req.client_key, user_id=_uid(request))
    return {"ok": True, "imported": n}


@router.get("/history/pull")
async def pull_chat_history(request: Request):
    """One-request snapshot of every session + message for device sync.

    A single round-trip replaces N per-session history calls so a phone
    restoring its sidebar stays well under the 30 rpm rate limiter.
    """
    user_id = _uid(request)
    from db import get_all_history, get_all_sessions
    sessions = await get_all_sessions(user_id)
    history = await get_all_history(user_id)
    # Only ship sessions that have at least one message.
    sessions = [s for s in sessions if s["session_id"] in history]
    return {"ok": True, "sessions": sessions, "session_history": history}


# -- Memories --

@router.get("/memories")
async def list_memories(request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    # Never trust a client-supplied user_id — bind to the authenticated key.
    eff = _uid(request)
    all_mems = await get_all_memories(eff)
    page = all_mems[offset:offset + limit]
    return {"user_id": eff, "count": len(all_mems), "limit": limit, "offset": offset, "memories": page}


@router.delete("/memories")
async def delete_memory_endpoint(request: Request, id: str = Query(...)):
    eff = _uid(request)
    try:
        memory_id = int(id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid memory ID.")
    await delete_memory(user_id=eff, memory_id=memory_id)
    return {"status": "success", "message": f"Memory {id} deleted."}


# -- Export --

@router.get("/export")
async def export_data(request: Request):
    """Export all user data as JSON (memories + sessions summary)."""
    eff = _uid(request)
    from db import get_all_memories, get_all_sessions
    mems = await get_all_memories(eff)
    sessions = await get_all_sessions(eff)
    return {
        "user_id": eff,
        "memories": [{"id": m["id"], "content": m["content"], "category": m["category"], "importance": m["importance"]} for m in mems],
        "sessions": sessions,
        "session_count": len(sessions),
        "memory_count": len(mems),
    }


# -- Image Upload (multipart, for mobile clients) --

@router.post("/upload", tags=["media"])
async def upload_image(file: UploadFile = File(...)):
    """Upload an image as multipart/form-data. Returns base64 string for use in chat.

    The incoming file is streamed into a bounded, owner-only temp file while
    the magic bytes and the size cap are checked, so a large upload is never
    buffered whole in RAM (the base64 response is the only full copy). The
    temp file is always removed, on success and on rejection.
    """
    import base64
    import os
    import tempfile

    from config import get as cfg
    try:
        max_mb = int(cfg("MEDIA_MAX_MB", 100))
    except (TypeError, ValueError):
        max_mb = 100
    max_bytes = max_mb * 1024 * 1024
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if not content_type.startswith("image/"):
        await file.close()
        raise HTTPException(status_code=415, detail=f"Only image/* uploads accepted (got {content_type or 'unknown'}).")
    tmp = tempfile.NamedTemporaryFile(prefix="ps-upload-", suffix=".img", delete=False)
    try:
        total = 0
        head = b""
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            if not head:
                head = chunk[:16]
                if not _looks_like_image(head):
                    raise HTTPException(status_code=415, detail="File content is not a recognized image (JPEG/PNG/GIF/WebP/BMP/media).")
            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(status_code=413, detail=f"File too large (max {max_mb} MB).")
            tmp.write(chunk)
        if total == 0:
            raise HTTPException(status_code=400, detail="Empty file.")
        tmp.flush()
        tmp.seek(0)
        # 3 MiB blocks (multiple of 3) so base64 chunks concatenate cleanly.
        encoded = b"".join(
            base64.b64encode(block) for block in iter(lambda: tmp.read(3 * 1024 * 1024), b"")
        )
        return {"ok": True, "base64": encoded.decode("utf-8"), "size_bytes": total}
    finally:
        try:
            tmp.close()
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass
        await file.close()


def _looks_like_image(head: bytes) -> bool:
    """Magic-byte sniff for common image formats (plus ISO-BMFF media).

    The content-type check above gates the declared type; this gates the
    actual bytes so executables/scripts cannot ride in as image/*.
    """
    if head.startswith(b"\xff\xd8\xff"):  # JPEG
        return True
    if head.startswith(b"\x89PNG\r\n\x1a\n"):  # PNG
        return True
    if head.startswith((b"GIF87a", b"GIF89a")):  # GIF
        return True
    if head.startswith(b"RIFF") and len(head) >= 12 and head[8:12] == b"WEBP":  # WebP
        return True
    if head.startswith(b"BM"):  # BMP
        return True
    if len(head) >= 8 and head[4:8] == b"ftyp":  # HEIC/HEIF + ISO-BMFF media
        return True
    return False


# -- Offline Sync (mobile) --

class SyncCommand(BaseModel):
    tool: str
    params: dict
    timestamp: str
    session_id: str = "default_session"

    @field_validator("session_id")
    @classmethod
    def validate_sid(cls, v: str) -> str:
        if not _SESSION_ID_RE.match(v):
            raise ValueError("Invalid session_id: use only letters, numbers, hyphens, underscores (max 64 chars).")
        return v


class SyncRequest(BaseModel):
    # Each command runs a real tool (network/disk/LLM): one request must not
    # fan out into an unbounded batch.
    commands: list[SyncCommand] = Field(max_length=50)


class SyncItem(BaseModel):
    uuid: str
    entity_type: str = "generic"
    data: dict = Field(default_factory=dict)
    updated_at: str
    deleted: bool = False
    # Device origin (sync-compatibility rule: updated_at + deleted + origin).
    # Optional with default '' — older clients that don't send it keep working.
    origin: str = ""


class SyncItemsRequest(BaseModel):
    user_id: str = "default"
    items: list[SyncItem] = Field(max_length=1000)


@router.post("/sync", tags=["sync"])
async def sync_commands(req: SyncRequest, background_tasks: BackgroundTasks, request: Request):
    """Process batched offline commands from mobile client.

    Each command is executed sequentially. Safe tools run immediately;
    confirm tools are queued and returned for user approval.

    Returns results for each command in order.
    """
    user_id = _uid(request)
    from tool_verification import run_verification
    from tools import CONFIRM_TOOLS, OFFLINE_SAFE_TOOLS, is_tool_success, run_tool

    # Token budget: one pre-check for the whole batch (nothing runs when the
    # budget is exhausted), debited with the actual results afterwards.
    input_tokens = sum(
        _estimate(c.tool) + _estimate(json.dumps(c.params, ensure_ascii=False, default=str))
        for c in req.commands
    )
    _tpm_precheck(user_id, input_tokens)
    spent = input_tokens

    results = []
    for i, cmd in enumerate(req.commands):
        if cmd.tool in CONFIRM_TOOLS and cmd.tool not in OFFLINE_SAFE_TOOLS:
            results.append({
                "index": i,
                "status": "needs_confirm",
                "tool": cmd.tool,
                "params": cmd.params,
                "session_id": cmd.session_id,
            })
            continue

        import time
        t0 = time.perf_counter()
        try:
            result, entity_id = await run_tool(
                cmd.tool, cmd.params,
                context={"user_id": user_id, "session_id": cmd.session_id},
            )
            success = is_tool_success(result)
            spent += _estimate(result)
            duration_ms = (time.perf_counter() - t0) * 1000
            is_noop = isinstance(result, str) and result.startswith("NOOP")
            audit_id, verification_status = await run_verification(cmd.tool, cmd.params, result, success, entity_id=entity_id, duration_ms=duration_ms, user_id=user_id)
            results.append({
                "index": i,
                "status": "noop" if is_noop else ("ok" if success else "error"),
                "tool": cmd.tool,
                "result": result if not success else None,
                "verification_status": verification_status,
            })
        except Exception as e:
            logger.error(f"Sync command {i} failed: {e}")
            results.append({
                "index": i,
                "status": "error",
                "tool": cmd.tool,
                "result": str(e),
            })

    ok_count = sum(1 for r in results if r["status"] == "ok")
    confirm_count = sum(1 for r in results if r["status"] == "needs_confirm")
    error_count = sum(1 for r in results if r["status"] == "error")
    _tpm_debit(user_id, spent)
    return {"ok": True, "total": len(req.commands), "executed": ok_count, "needs_confirm": confirm_count, "errors": error_count, "results": results}


# ── Two-way device sync items ─────────────────────────────────────────────
# Generic last-write-wins entity sync. The phone stores its local items
# (tasks, phone-side notes/memory) in the server's sync_items table and pulls
# back other devices' changes, including tombstones.

@router.get("/sync/items", tags=["sync"])
async def get_sync_items_local(request: Request, entity_type: str | None = Query(None), since: str | None = Query(None)):
    """Return the user's sync items, optionally filtered by entity_type or an
    ISO `since` cutoff (exclusive). Includes tombstones (deleted=true).
    """
    eff = _uid(request)
    from db import get_sync_items
    items = await get_sync_items(eff, entity_type=entity_type, since=since)
    return {"ok": True, "user_id": eff, "items": items}


@router.post("/sync/items", tags=["sync"])
async def post_sync_items_local(req: SyncItemsRequest, request: Request):
    """Upsert the user's items (last-write-wins). Items carry uuid/entity_type/data/
    updated_at/deleted; a deleted item acts as a tombstone that replicates the
    removal to other devices. Returns the applied count.
    """
    eff = _uid(request)
    from db import upsert_sync_items
    n = await upsert_sync_items(eff, [it.model_dump() for it in req.items])
    return {"ok": True, "user_id": eff, "applied": n}

