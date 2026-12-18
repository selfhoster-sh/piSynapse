"""piSynapse local tasks store.

Phase 2 of the local-first stores plan (docs/local-stores-caldav-sync.md).
Same tool-facing interface as the Nextcloud Tasks client; rows live in our
own DB and the opaque uid keeps the session list-number resolution intact.
"""

import logging

from db import (
    complete_local_task,
    create_local_task,
    delete_local_task,
    get_local_task,
    list_local_tasks,
    search_local_tasks,
)
from utils import sanitize_external_text

logger = logging.getLogger("piSynapse")


def _uid(user_id: str | None) -> str:
    return user_id or "default"


def _list_text(tasks: list[dict], show_completed: bool) -> str:
    if not tasks:
        return "No tasks found." if show_completed else "No pending tasks."
    lines = [" Tasks:\n"]
    for i, t in enumerate(tasks, 1):
        status_icon = "x" if t["completed"] else "o"
        lines.append(f"   {i}. [{status_icon}] {t['summary']}")
        meta = []
        if t["due"]:
            meta.append(f"Due: {t['due']}")
        if t["priority"]:
            meta.append(f"P: {t['priority']}")
        if meta:
            lines.append(f"      {' | '.join(meta)}")
        if t.get("notes"):
            lines.append(f"      Notes: {sanitize_external_text(t['notes'])[:120]}")
        lines.append("")
    return "\n".join(lines)


async def create_task(summary: str, due: str = "", priority: int = 0, notes: str = "",
                      user_id: str | None = None) -> tuple[str, str]:
    """Create a task. Returns ``(result_text, uid)`` for the verifier."""
    try:
        uid = await create_local_task(_uid(user_id), summary, due, priority, notes)
        return f"OK Task '{summary}' created.", uid
    except Exception as e:
        logger.error("Local tasks error (create): %s", e)
        return "ERROR: Failed to create task.", ""


async def list_tasks(show_completed: bool = False, user_id: str | None = None) -> tuple[str, list[dict]]:
    """Numbered task listing + raw items in the same order."""
    tasks = await list_local_tasks(_uid(user_id), show_completed)
    if not tasks and show_completed:
        return "No tasks found.", []
    return _list_text(tasks, show_completed), tasks


async def complete_task(uid_prefix: str, user_id: str | None = None) -> str:
    """Mark a task completed by uid (or unique prefix)."""
    try:
        ok = await complete_local_task(uid_prefix, _uid(user_id))
        return "OK Task completed." if ok else "NOOP: Task not found."
    except Exception as e:
        logger.error("Local tasks error (complete): %s", e)
        return "ERROR: Failed to complete task."


async def delete_task(uid_prefix: str, user_id: str | None = None) -> str:
    """Delete a task by uid (or unique prefix)."""
    try:
        ok = await delete_local_task(uid_prefix, _uid(user_id))
        return "OK Task deleted." if ok else "NOOP: Task not found."
    except Exception as e:
        logger.error("Local tasks error (delete): %s", e)
        return "ERROR: Failed to delete task."


async def search_tasks(query: str, limit: int = 10, user_id: str | None = None) -> tuple[str, list[dict]]:
    """Search tasks by summary or notes."""
    matches = await search_local_tasks(_uid(user_id), query, limit)
    if not matches:
        return f"'{query}' not found in tasks.", []
    lines = [f" Search Results for '{query}':\n"]
    for i, t in enumerate(matches, 1):
        icon = "x" if t["completed"] else "o"
        lines.append(f"   {i}. [{icon}] {t['summary']}")
        if t["due"]:
            lines.append(f"      Due: {t['due']}")
        lines.append("")
    return "\n".join(lines), matches
