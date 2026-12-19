#!/usr/bin/env python3
"""piSynapse local stores REST API.

Owner-scoped CRUD for the local notes, tasks and calendar events so the web
UI can manage them without going through the LLM tools. Every handler reads
the caller from ``auth.current_user`` and delegates to the owner-guarded
``db`` functions; no SQL lives in this module.
"""

import asyncio
import json
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from auth import current_user
from store_events import subscribe, unsubscribe
from db import (
    create_local_event,
    create_local_note,
    create_local_task,
    delete_local_event,
    delete_local_note,
    delete_local_task,
    get_local_event,
    get_local_note,
    get_local_task,
    list_local_events,
    list_local_notes,
    list_local_tasks,
    update_local_event,
    update_local_note,
    update_local_task,
)
from sync_engine import sync_status, sync_user

router = APIRouter(prefix="/stores", tags=["stores"])


# ── Validation helpers ──────────────────────────────────────────────────────

def _check_rrule(rrule: str | None) -> None:
    """Reject malformed recurrence rules with 400 (shared tool-layer guard)."""
    if not rrule:
        return
    try:
        from tools.dispatcher import _validate_rrule
    except Exception:  # pragma: no cover - defensive fallback
        if "\n" in rrule or "\r" in rrule or not rrule.strip().upper().startswith("FREQ="):
            raise HTTPException(status_code=400, detail="Invalid recurrence rule")
        return
    err = _validate_rrule(rrule)
    if err:
        raise HTTPException(status_code=400, detail=err.replace("ERROR:", "", 1).strip())


def _parse_dt(raw: str, field: str) -> datetime:
    """Accept an ISO datetime, ``YYYY-MM-DD HH:MM`` or a bare date."""
    try:
        value = raw.strip()
        if "T" in value or " " in value:
            return datetime.fromisoformat(value.replace(" ", "T", 1))
        return datetime.combine(date.fromisoformat(value), datetime.min.time())
    except (AttributeError, ValueError):
        raise HTTPException(status_code=400, detail=f"Invalid {field}: expected ISO date or datetime")


@router.get("/stream")
async def store_stream(request: Request):
    """SSE: one event whenever this user's local stores change.

    Fed by the sync engine (phone writes pulled in) and by the /stores write
    middleware (this or another tab), so the UI refreshes without a reload.
    """
    uid = current_user(request)

    async def gen():
        q = subscribe(uid)
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(ev)}\n\n"
        finally:
            unsubscribe(uid, q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── Notes ───────────────────────────────────────────────────────────────────

class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = ""
    category: str = Field(default="", max_length=100)


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = None
    category: str | None = Field(default=None, max_length=100)


@router.get("/notes")
async def list_notes(request: Request) -> list[dict]:
    return await list_local_notes(current_user(request))


@router.post("/notes", status_code=201)
async def create_note(body: NoteCreate, request: Request) -> dict:
    uid = current_user(request)
    note_id = await create_local_note(uid, body.title, body.content, body.category)
    return await get_local_note(note_id, uid)


@router.patch("/notes/{note_id}")
async def update_note(note_id: int, body: NoteUpdate, request: Request) -> dict:
    uid = current_user(request)
    if await get_local_note(note_id, uid) is None:
        raise HTTPException(status_code=404, detail="Note not found")
    await update_local_note(note_id, uid, title=body.title, content=body.content,
                            category=body.category)
    return await get_local_note(note_id, uid)


@router.delete("/notes/{note_id}")
async def delete_note(note_id: int, request: Request) -> dict:
    uid = current_user(request)
    if not await delete_local_note(note_id, uid):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"deleted": True, "id": note_id}


# ── Tasks ───────────────────────────────────────────────────────────────────

class TaskCreate(BaseModel):
    summary: str = Field(min_length=1, max_length=200)
    due: str = Field(default="", max_length=100)
    priority: int = Field(default=0, ge=0, le=9)
    notes: str = ""


class TaskUpdate(BaseModel):
    summary: str | None = Field(default=None, min_length=1, max_length=200)
    due: str | None = Field(default=None, max_length=100)
    priority: int | None = Field(default=None, ge=0, le=9)
    notes: str | None = None
    completed: bool | None = None


@router.get("/tasks")
async def list_tasks(request: Request, show_completed: bool = False) -> list[dict]:
    return await list_local_tasks(current_user(request), show_completed)


@router.post("/tasks", status_code=201)
async def create_task(body: TaskCreate, request: Request) -> dict:
    uid = current_user(request)
    task_uid = await create_local_task(uid, body.summary, body.due, body.priority, body.notes)
    return await get_local_task(task_uid, uid)


@router.patch("/tasks/{uid}")
async def update_task(uid: str, body: TaskUpdate, request: Request) -> dict:
    owner = current_user(request)
    if await get_local_task(uid, owner) is None:
        raise HTTPException(status_code=404, detail="Task not found")
    await update_local_task(uid, owner, summary=body.summary, due=body.due,
                            priority=body.priority, notes=body.notes,
                            completed=body.completed)
    return await get_local_task(uid, owner)


@router.delete("/tasks/{uid}")
async def delete_task(uid: str, request: Request) -> dict:
    owner = current_user(request)
    task = await get_local_task(uid, owner)
    if task is None or not await delete_local_task(uid, owner):
        raise HTTPException(status_code=404, detail="Task not found")
    return {"deleted": True, "uid": task["uid"]}


# ── Calendar events ─────────────────────────────────────────────────────────

class EventCreate(BaseModel):
    summary: str = Field(min_length=1, max_length=200)
    start_time: str = Field(min_length=1, max_length=40)
    end_time: str = Field(default="", max_length=40)
    all_day: bool = False
    location: str = Field(default="", max_length=300)
    description: str = ""
    rrule: str = Field(default="", max_length=300)


class EventUpdate(BaseModel):
    summary: str | None = Field(default=None, min_length=1, max_length=200)
    start_time: str | None = Field(default=None, min_length=1, max_length=40)
    end_time: str | None = Field(default=None, max_length=40)
    all_day: bool | None = None
    location: str | None = Field(default=None, max_length=300)
    description: str | None = None
    rrule: str | None = Field(default=None, max_length=300)


@router.get("/events")
async def list_events(request: Request, days_ahead: int = Query(7, ge=1, le=365),
                      start: str | None = Query(None), end: str | None = Query(None)) -> list[dict]:
    # A month view needs an explicit window (including past days); the plain
    # list keeps the rolling days_ahead window.
    now = datetime.now()
    if start or end:
        try:
            ws = datetime.fromisoformat(start) if start else now
            we = datetime.fromisoformat(end) if end else now + timedelta(days=days_ahead)
        except ValueError:
            raise HTTPException(status_code=400, detail="start/end must be ISO datetimes")
        # Browsers send toISOString() ("...Z", timezone-aware); stored event
        # times are naive local. Normalize or the comparison raises.
        if ws.tzinfo is not None:
            ws = ws.astimezone().replace(tzinfo=None)
        if we.tzinfo is not None:
            we = we.astimezone().replace(tzinfo=None)
        if we <= ws:
            raise HTTPException(status_code=400, detail="end must be after start")
        if we - ws > timedelta(days=366 * 5):
            raise HTTPException(status_code=400, detail="start/end range too wide (max 5 years)")
    else:
        ws, we = now, now + timedelta(days=days_ahead)
    return await list_local_events(current_user(request), ws, we)


@router.post("/events", status_code=201)
async def create_event(body: EventCreate, request: Request) -> dict:
    owner = current_user(request)
    _check_rrule(body.rrule or None)
    start_dt = _parse_dt(body.start_time, "start_time")
    if body.end_time:
        end_dt = _parse_dt(body.end_time, "end_time")
    else:
        end_dt = start_dt + (timedelta(days=1) if body.all_day else timedelta(hours=1))
    if body.all_day:
        start_store = start_dt.date().isoformat()
        end_store = end_dt.date().isoformat()
    else:
        start_store = start_dt.isoformat(sep="T", timespec="minutes")
        end_store = end_dt.isoformat(sep="T", timespec="minutes")
    uid = await create_local_event(
        owner, body.summary, start_store, end_store, all_day=body.all_day,
        location=body.location, description=body.description, rrule=body.rrule,
    )
    return await get_local_event(uid, owner)


@router.patch("/events/{uid}")
async def update_event(uid: str, body: EventUpdate, request: Request) -> dict:
    owner = current_user(request)
    if await get_local_event(uid, owner) is None:
        raise HTTPException(status_code=404, detail="Event not found")
    _check_rrule(body.rrule)
    if body.start_time is not None:
        _parse_dt(body.start_time, "start_time")
    if body.end_time:
        _parse_dt(body.end_time, "end_time")
    await update_local_event(uid, owner, summary=body.summary, start_time=body.start_time,
                             end_time=body.end_time, all_day=body.all_day,
                             location=body.location, description=body.description,
                             rrule=body.rrule)
    return await get_local_event(uid, owner)


@router.delete("/events/{uid}")
async def delete_event(uid: str, request: Request) -> dict:
    owner = current_user(request)
    event = await get_local_event(uid, owner)
    if event is None or not await delete_local_event(uid, owner):
        raise HTTPException(status_code=404, detail="Event not found")
    return {"deleted": True, "uid": event["uid"]}


# ── CalDAV sync ────────────────────────────────────────────────────────────

@router.post("/sync")
async def sync_now(request: Request) -> dict:
    """Run the two-way CalDAV sync for every account of the caller.

    The engine captures its own per-account failures into the sync account
    rows, so this endpoint always answers with a result list instead of a 5xx.
    """
    owner = current_user(request)
    results = await sync_user(owner)
    status = await sync_status(owner)
    return {"results": results, **status}


@router.get("/sync/status")
async def sync_state(request: Request) -> dict:
    """Last sync timestamp / error per account plus the conflict count."""
    return await sync_status(current_user(request))


@router.get("/caldav")
async def caldav_embedded(request: Request) -> dict:
    """Embedded CalDAV endpoint state for phone sync (URL + running flag)."""
    current_user(request)  # owner-scoped: same auth as every /stores route
    from caldav_embed import status

    return status(request.url.hostname)
