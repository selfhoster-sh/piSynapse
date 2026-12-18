"""piSynapse local notes store.

Phase 1 of the local-first stores plan (docs/local-stores-caldav-sync.md):
notes are rows in our own database, owner-scoped, behind the same
tool-facing interface the Nextcloud Notes client exposes. Nextcloud stays as
an optional remote for the sync phases; nothing here talks to it.
"""

import logging

from db import (
    create_local_note,
    delete_local_note,
    get_local_note,
    list_local_notes,
    search_local_notes,
    update_local_note,
)
from utils import sanitize_external_text

logger = logging.getLogger("piSynapse")


def _uid(user_id: str | None) -> str:
    return user_id or "default"


async def list_notes(user_id: str | None = None) -> tuple[str, list[dict]]:
    """List all notes, newest first.

    Returns ``(display_text, items)`` where ``items`` are the raw note dicts
    in the exact order they are numbered in ``display_text`` (the model only
    sees list positions; real IDs never appear in tool output).
    """
    notes = await list_local_notes(_uid(user_id))
    if not notes:
        return "No notes found.", []
    lines = [" Notes:\n"]
    for i, n in enumerate(notes, 1):
        lines.append(f"   {i}. {n.get('title') or 'Untitled'}")
        meta = []
        if n.get("category"):
            meta.append(f"Category: {n['category']}")
        if meta:
            lines.append(f"      {' | '.join(meta)}")
        if n.get("content"):
            preview = sanitize_external_text(n["content"])[:80].replace(chr(10), " ")
            lines.append(f"      Preview: {preview}")
        lines.append("")
    return "\n".join(lines), notes


async def get_note(note_id: int, user_id: str | None = None) -> str:
    """Get a single note with its full content."""
    note = await get_local_note(int(note_id), _uid(user_id))
    if not note:
        return "Note not found."
    lines = [f"   {note.get('title') or 'Untitled'}"]
    meta = []
    if note.get("category"):
        meta.append(f"Category: {note['category']}")
    if note.get("updated_at"):
        meta.append(f"Modified: {note['updated_at']}")
    if meta:
        lines.append(f"      {' | '.join(meta)}")
    lines += ["", note.get("content") or ""]
    return "\n".join(lines)


async def create_note(title: str, content: str = "", category: str = "",
                      user_id: str | None = None) -> tuple[str, int | None]:
    """Create a note. Returns ``(result_text, note_id)`` for the verifier."""
    try:
        nid = await create_local_note(_uid(user_id), title, content, category)
        return f"OK Note '{title}' created.", nid
    except Exception as e:
        logger.error("Local notes error (create): %s", e)
        return "ERROR: Failed to create note.", None


async def update_note(note_id: int, title: str | None = None, content: str | None = None,
                      category: str | None = None, tags: list[str] | None = None,
                      user_id: str | None = None) -> str:
    """Update an existing note. Only provided fields change (tags unsupported)."""
    try:
        ok = await update_local_note(int(note_id), _uid(user_id),
                                     title=title, content=content, category=category)
        return "OK Note updated." if ok else "NOOP: Note not found."
    except Exception as e:
        logger.error("Local notes error (update): %s", e)
        return "ERROR: Failed to update note."


async def delete_note(note_id: int, user_id: str | None = None) -> str:
    """Delete a note."""
    try:
        ok = await delete_local_note(int(note_id), _uid(user_id))
        return "OK Note deleted." if ok else "NOOP: Note not found."
    except Exception as e:
        logger.error("Local notes error (delete): %s", e)
        return "ERROR: Failed to delete note."


async def search_notes(query: str, limit: int = 10, user_id: str | None = None) -> tuple[str, list[dict]]:
    """Search notes by title or content (same contract as ``list_notes``)."""
    matches = await search_local_notes(_uid(user_id), query, limit)
    if not matches:
        return f"'{query}' not found in notes.", []
    lines = [f" Search Results for '{query}':\n"]
    for i, n in enumerate(matches, 1):
        lines.append(f"   {i}. {n.get('title') or 'Untitled'}")
        preview = (n.get("content") or "")[:100].replace("\n", " ")
        if preview:
            lines.append(f"      Preview: {preview}...")
        lines.append("")
    return "\n".join(lines), matches
