"""Tool verification hook.

Invoked after every completed tool call inside the tool-call loops
(llm/stream.py and llm/chat.py) and the manual routes (routers/chat.py).
For the create/update/delete tools in VERIFY_SCOPE, performs real backend
verification: the dispatcher carries a structured ``(result_string,
entity_id)`` tuple (UID / rowid returned by the create call, or the resolved
id used by the update/delete), and here the entity is re-read from the
backend to confirm the write actually landed (creates/updates) or the entity
actually disappeared (deletes — verification is inverted: absence proves
the deletion).

Dual mode (local-first stores): notes, tasks and calendar events live in our
own SQLite store now, Nextcloud is an optional remote for legacy/sync
deployments. The re-read therefore checks the LOCAL store first, always
owner-scoped with the caller's ``user_id``. Only when the local store has no
such entity is the Nextcloud client consulted (with the caller's NC
credential context bound, so one user's remote is never read for another).
An unavailable remote (not configured / ERROR / exception) never flips the
local verdict.

``verification_status`` values written to the audit log:
    "verified"              ID-based re-read confirmed the expected state
                            (entity present for creates/updates, absent for
                            deletes) — the authoritative signal.
    "verified_by_fallback"  ID unavailable -> content/summary match only
                            (low confidence; NOT a trustworthy positive).
    "unverified"            No ID and fallback match failed.
    "verification_failed"   ID present but backend re-read contradicts the
                            expected state (missing entity after create, or
                            still-present entity after delete).
    None                    Tool not in the verification scope, or the
                            tool call itself failed (nothing to verify).

Never raises: any failure inside verification is logged and swallowed so it
can never break or stall the tool-call loop.
"""
import inspect
import logging

from db import log_tool_call

logger = logging.getLogger("piSynapse")

# Tools whose create/update/delete outcome is verified against the real
# backend. A tool only lands here when the dispatcher can hand out a
# structured entity id (or a reliable fallback exists).
VERIFY_SCOPE = {
    "create_task",
    "create_calendar_event",
    "save_memory",
    # D-2: notes trio (create_note/update_note/delete_note)
    "create_note",
    "update_note",
    "delete_note",
    # D-2: task mutations beyond create
    "complete_task",
    "delete_task",
    # D-2: calendar mutations beyond create (dispatcher already returned uid)
    "update_calendar_event",
    "delete_calendar_event",
}

# Delete verification is INVERTED: the desired post-state is the entity being
# absent from the backend, not present.
_DELETE_TOOLS = {"delete_note", "delete_task", "delete_calendar_event"}


def _owner(user_id: str | None) -> str:
    """Owner key used by the local stores ("default" when unauthenticated)."""
    return user_id or "default"


async def _nc_items(list_fn, *args, user_id: str | None = None, **kwargs):
    """Re-read the Nextcloud remote for verification.

    Returns the raw items list, or ``None`` when the remote is unavailable
    (not configured / ERROR result) so the caller keeps the local verdict
    instead of treating "remote unreachable" as "absent". A genuine backend
    exception is NOT swallowed: it propagates to ``_verify`` and surfaces as
    ``verification_error`` (an unreadable backend proves nothing).

    Binds the caller's Nextcloud credential context first: the re-read must
    run as the caller, never as another user (invisibility hole).
    """
    from utils import bind_nc_context

    await bind_nc_context(user_id)
    raw = list_fn(*args, **kwargs)
    if inspect.isawaitable(raw):
        raw = await raw
    if isinstance(raw, tuple):
        text = raw[0] if raw else ""
        items = raw[1] if len(raw) > 1 else None
    else:
        text, items = raw, None
    if isinstance(text, str) and text.startswith("ERROR"):
        return None
    return items or []


# ── Local store re-reads (owner-scoped) ─────────────────────────────────────

async def _local_note(entity_id, owner: str):
    from db import get_local_note

    try:
        note_id = int(entity_id)
    except (TypeError, ValueError):
        return None
    return await get_local_note(note_id, owner)


async def _local_task(entity_id, owner: str):
    from db import get_local_task

    if entity_id is None or str(entity_id) == "":
        return None
    return await get_local_task(str(entity_id), owner)


async def _local_event(entity_id, owner: str):
    from db import get_local_event

    if entity_id is None or str(entity_id) == "":
        return None
    return await get_local_event(str(entity_id), owner)


async def run_verification(
    tool_name: str,
    params: dict,
    result: str,
    success: bool,
    *,
    entity_id: str | int | None = None,
    duration_ms: float | None = None,
    error: str | None = None,
    user_id: str | None = None,
) -> tuple[int | None, str | None]:
    """Verify a completed tool call and record it in the audit log.

    Deliberately async: the loops are async, and verification may need
    non-blocking I/O (the SQLite audit write and the backend re-read).
    Awaited at the call site so verification runs in order, right after the
    tool completes.

    Never raises: any failure inside verification (including DB errors) is
    logged and swallowed so it can never break or stall the tool-call loop.

    Returns a ``(audit_id, verification_status)`` tuple: ``audit_id`` is the
    audit_log id the UI attaches its correction to, and
    ``verification_status`` is the computed status the frontend needs to
    distinguish a claimed success (the ``is_tool_success`` heuristic) from a
    backend-verified one. Both are None when the audit write failed or
    verification was not applicable.

    Args:
        tool_name: Name of the tool that ran (e.g. "create_task").
        params: The parsed arguments the tool received.
        result: The result string returned by the tool.
        success: True if the tool completed without an error, False otherwise.
        entity_id: Structured ID returned by the dispatcher (UID or rowid).
        duration_ms: Wall-clock duration of the tool call, in milliseconds.
        error: Error text when the tool failed (None when successful).
        user_id: Caller, used to scope every re-read (local store owner and
            Nextcloud credential context).
    """
    try:
        verification_status = await _verify(tool_name, params, result, success, entity_id, user_id)
        audit_id = await log_tool_call(
            tool_name,
            params,
            success,
            duration_ms=duration_ms,
            error=error,
            verification_status=verification_status,
            user_id=user_id,
        )
        return audit_id, verification_status
    except Exception as e:
        logger.warning(f"Verification hook failed for tool '{tool_name}': {e}")
        return None, "verification_error"


async def _verify(
    tool_name: str,
    params: dict,
    result: str,
    success: bool,
    entity_id: str | int | None,
    user_id: str | None = None,
) -> str | None:
    """Compute the verification status for a finished tool call.

    Only tools in VERIFY_SCOPE are verified (other calls return None).
    A failed tool call has nothing to verify. When an ID is available it is
    authoritative; the content/summary fallback is used only when the ID is
    missing and is always marked ``verified_by_fallback``. For delete tools
    both paths check ABSENCE (the entity must no longer exist anywhere).

    ``user_id`` scopes every re-read: the local store is queried as its
    owner and the Nextcloud fallback is bound to the caller's credentials.
    An unscoped match could verify a write against ANOTHER user's identical
    content (multi-user invisibility).
    """
    if tool_name not in VERIFY_SCOPE:
        return None
    if not success:
        return None
    try:
        if entity_id is not None and entity_id != "":
            confirmed = await _confirm_by_id(tool_name, entity_id, params, user_id)
            return "verified" if confirmed else "verification_failed"
        matched = await _fallback_match(tool_name, params, user_id)
        return "verified_by_fallback" if matched else "unverified"
    except Exception as e:
        logger.warning(f"Verification for tool '{tool_name}' failed: {e}")
        # Visible signal (not silent None/"unverified"): the backend could not
        # be re-read, so nothing about this write is proven.
        return "verification_error"


async def _confirm_by_id(tool_name: str, entity_id: str | int, params: dict,
                         user_id: str | None = None) -> bool:
    """Re-read the mutated entity and match on ID.

    Local store first (owner-scoped), Nextcloud only when the local store
    has no such entity and the remote is available. Returns True when the
    backend holds the state the tool claimed to produce: creates/updates →
    entity present; deletes → entity absent (inverted, checked in both
    stores when the remote is reachable).
    """
    owner = _owner(user_id)

    if tool_name == "create_task":
        if await _local_task(entity_id, owner) is not None:
            return True
        from nextcloud_tasks import list_tasks

        items = await _nc_items(list_tasks, show_completed=True, user_id=user_id)
        return items is not None and any(str(item.get("uid")) == str(entity_id) for item in items)

    if tool_name == "complete_task":
        task = await _local_task(entity_id, owner)
        if task is not None:
            # The completion must have landed: still present AND completed.
            return bool(task.get("completed"))
        from nextcloud_tasks import list_tasks

        items = await _nc_items(list_tasks, show_completed=True, user_id=user_id)
        return items is not None and any(
            str(item.get("uid")) == str(entity_id) and bool(item.get("completed"))
            for item in items
        )

    if tool_name == "delete_task":
        if await _local_task(entity_id, owner) is not None:
            return False
        from nextcloud_tasks import list_tasks

        items = await _nc_items(list_tasks, show_completed=True, user_id=user_id)
        if items is None:
            return True  # local absence is final when no remote is reachable
        return not any(str(item.get("uid")) == str(entity_id) for item in items)

    if tool_name in ("create_calendar_event", "update_calendar_event"):
        if await _local_event(entity_id, owner) is not None:
            return True
        from calendar_ops import list_events

        items = await _nc_items(list_events, 30, user_id=user_id)
        return items is not None and any(str(item.get("uid")) == str(entity_id) for item in items)

    if tool_name == "delete_calendar_event":
        if await _local_event(entity_id, owner) is not None:
            return False
        from calendar_ops import list_events

        items = await _nc_items(list_events, 30, user_id=user_id)
        if items is None:
            return True
        return not any(str(item.get("uid")) == str(entity_id) for item in items)

    if tool_name == "save_memory":
        from db import get_db

        db = await get_db()
        async with db.execute("SELECT id FROM memories WHERE id = ?", (entity_id,)) as cur:
            return await cur.fetchone() is not None

    if tool_name in ("create_note", "update_note"):
        if await _local_note(entity_id, owner) is not None:
            return True
        from nextcloud_notes import list_notes

        items = await _nc_items(list_notes, user_id=user_id)
        return items is not None and any(str(item.get("id")) == str(entity_id) for item in items)

    if tool_name == "delete_note":
        if await _local_note(entity_id, owner) is not None:
            return False
        from nextcloud_notes import list_notes

        items = await _nc_items(list_notes, user_id=user_id)
        if items is None:
            return True
        return not any(str(item.get("id")) == str(entity_id) for item in items)

    return False


async def _fallback_match(tool_name: str, params: dict, user_id: str | None = None) -> bool:
    """Content/summary match used only when the ID is unavailable.

    Same dual mode as ``_confirm_by_id``: the local store (owner-scoped) is
    consulted first, Nextcloud only when the remote is available.
    """
    owner = _owner(user_id)

    if tool_name == "create_task":
        summary = (params.get("summary") or "").strip()
        if not summary:
            return False
        from db import search_local_tasks

        if await search_local_tasks(owner, summary):
            return True
        from nextcloud_tasks import search_tasks

        items = await _nc_items(search_tasks, summary, user_id=user_id)
        return bool(items)

    if tool_name == "complete_task":
        uid = str(params.get("uid") or "").strip()
        if not uid:
            return False
        task = await _local_task(uid, owner)
        if task is not None:
            return bool(task.get("completed"))
        from nextcloud_tasks import list_tasks

        items = await _nc_items(list_tasks, show_completed=True, user_id=user_id)
        return items is not None and any(
            str(item.get("uid")) == uid and bool(item.get("completed")) for item in items
        )

    if tool_name == "delete_task":
        uid = str(params.get("uid") or "").strip()
        if not uid:
            return False
        if await _local_task(uid, owner) is not None:
            return False
        from nextcloud_tasks import list_tasks

        items = await _nc_items(list_tasks, show_completed=True, user_id=user_id)
        return items is None or not any(str(item.get("uid")) == uid for item in items)

    if tool_name in ("create_calendar_event", "update_calendar_event"):
        from local_calendar import list_events

        summary = (params.get("new_summary") or params.get("summary") or "").strip().lower()
        if not summary:
            return False
        _, items = await list_events(30, user_id=user_id)
        if any(item.get("summary", "").strip().lower() == summary for item in items):
            return True
        from calendar_ops import list_events as nc_list_events

        items = await _nc_items(nc_list_events, 30, user_id=user_id)
        return items is not None and any(
            item.get("summary", "").strip().lower() == summary for item in items
        )

    if tool_name == "delete_calendar_event":
        from local_calendar import list_events

        summary = (params.get("summary") or "").strip().lower()
        if not summary:
            return False
        _, items = await list_events(30, user_id=user_id)
        if any(item.get("summary", "").strip().lower() == summary for item in items):
            return False
        from calendar_ops import list_events as nc_list_events

        items = await _nc_items(nc_list_events, 30, user_id=user_id)
        return items is None or not any(
            item.get("summary", "").strip().lower() == summary for item in items
        )

    if tool_name == "save_memory":
        from config import DEFAULT_USER
        from db import get_db

        content = (params.get("content") or "").strip()
        if not content:
            return False
        uid = user_id or DEFAULT_USER
        db = await get_db()
        async with db.execute(
            "SELECT COUNT(*) FROM memories WHERE content = ? AND user_id = ?", (content, uid)
        ) as cur:
            row = await cur.fetchone()
        return bool(row and row[0] > 0)

    if tool_name == "create_note":
        title = (params.get("title") or "").strip()
        content = (params.get("content") or "").strip()
        if not title:
            return False
        if await _note_fallback_present(title, content, owner):
            return True
        from nextcloud_notes import list_notes

        items = await _nc_items(list_notes, user_id=user_id)
        return items is not None and _notes_match_create(items, title, content)

    if tool_name == "update_note":
        title = (params.get("title") or "").strip()
        content = (params.get("content") or "").strip()
        if not content and not title:
            return False
        if await _note_fallback_updated(title, content, owner):
            return True
        from nextcloud_notes import list_notes

        items = await _nc_items(list_notes, user_id=user_id)
        return items is not None and _notes_match_update(items, title, content)

    if tool_name == "delete_note":
        title = (params.get("title") or "").strip()
        content = (params.get("content") or "").strip()
        if await _note_fallback_present(title, content, owner, any_match=True):
            return False
        from nextcloud_notes import list_notes

        items = await _nc_items(list_notes, user_id=user_id)
        if items is None:
            return True
        for item in items:
            if content and (item.get("content") or "").strip() == content:
                return False
            if title and (item.get("title") or "").strip().lower() == title.lower():
                return False
        return True  # nothing matches the deleted note → gone

    return False


async def _note_fallback_present(title: str, content: str, owner: str, any_match: bool = False) -> bool:
    """Local note content match used by the fallback paths.

    ``any_match`` returns True on any matching title/content (delete path
    needs "the note is still there", not "a create-looking match").
    """
    from db import list_local_notes

    items = await list_local_notes(owner)
    if any_match:
        for item in items:
            if content and (item.get("content") or "").strip() == content:
                return True
            if title and (item.get("title") or "").strip().lower() == title.lower():
                return True
        return False
    return _notes_match_create(items, title, content)


async def _note_fallback_updated(title: str, content: str, owner: str) -> bool:
    from db import list_local_notes

    return _notes_match_update(await list_local_notes(owner), title, content)


def _notes_match_create(items: list[dict], title: str, content: str) -> bool:
    if any((item.get("title") or "").strip().lower() == title.lower() for item in items):
        return True
    return bool(content) and any((item.get("content") or "").strip() == content for item in items)


def _notes_match_update(items: list[dict], title: str, content: str) -> bool:
    for item in items:
        if content and (item.get("content") or "").strip() == content:
            return True
        if not content and title and (item.get("title") or "").strip().lower() == title.lower():
            return True
    return False
