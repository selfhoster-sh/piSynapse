"""Streamable HTTP MCP endpoint (`POST /mcp`) for piSynapse data.

The remote twin of the stdio bridge (`mcp_server.py`), for clients that cannot
spawn a local process: AI Edge Gallery's Agent Chat, remote MCP clients, etc.
It exposes the same read-only tool set, scoped to the caller of the API key
that authenticated the request (the security middleware runs before us, so
`request.state.user_id` is already resolved; `X-API-Key` or, on this path only,
`Authorization: Bearer`).

Protocol: MCP Streamable HTTP (2025-03-26 / 2025-06-18):
- `POST /mcp` accepts one JSON-RPC message or a batch. Requests get a JSON
  response, notifications get `202 Accepted`; we do not open an SSE stream
  (a JSON response is explicitly allowed by the transport spec).
- `GET /mcp` answers 405 (no server-initiated stream); `DELETE /mcp` answers
  405 (stateless: there is no session to terminate; no `Mcp-Session-Id` is
  issued, so clients never send one).
- Browser `Origin` headers are rejected unless listed in `CORS_ORIGINS`
  (DNS-rebinding hardening); native and CLI clients send no Origin.
- `MCP-Protocol-Version`, when present, must be a version we speak.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

import mcp_server as core
from auth import current_user
from db import (
    complete_local_task,
    create_local_event,
    create_local_note,
    create_local_task,
    get_local_note,
    get_local_task,
    list_local_events,
    list_local_notes,
    list_local_tasks,
)

logger = logging.getLogger("piSynapse")
router = APIRouter(tags=["mcp"])


def _rpc_error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _valid_id(value) -> bool:
    """JSON-RPC id: string, number or null (bools are not numbers here)."""
    return value is None or isinstance(value, (str, int, float)) and not isinstance(value, bool)


def _reject_constant(name: str):
    # NaN/Infinity are not JSON; reject them as a parse error.
    raise ValueError(f"invalid JSON constant: {name}")


# ── Tool implementations (direct store access, caller-scoped) ───────────────

async def _tool_agenda(args: dict, user_id: str) -> str:
    days = max(1, min(30, int(args.get("days") or 1)))
    now = datetime.now()
    events = await list_local_events(user_id, now, now + timedelta(days=days))
    tasks = await list_local_tasks(user_id, False)
    return core.format_agenda(events, tasks, days)


async def _tool_search_notes(args: dict, user_id: str) -> str:
    query, limit = core.search_args(args)
    notes = await list_local_notes(user_id)
    return core.format_search_notes(notes, query, limit)


async def _tool_get_note(args: dict, user_id: str) -> str:
    note_id = int(args.get("note_id"))
    note = await get_local_note(note_id, user_id)
    if note is None:
        raise ValueError(f"note {note_id} not found")
    return core.format_note(note)


async def _tool_list_tasks(args: dict, user_id: str) -> str:
    show_completed = core.parse_bool(args.get("show_completed"))
    tasks = await list_local_tasks(user_id, show_completed)
    return core.format_tasks(tasks)


async def _tool_free_busy(args: dict, user_id: str) -> str:
    start, end = core.free_busy_window(args)
    events = await list_local_events(user_id, start, end)
    return core.format_free_busy(events, start, end)


async def _tool_create_note(args: dict, user_id: str) -> str:
    payload = core.note_payload(args)
    note_id = await create_local_note(user_id, payload["title"], payload["content"],
                                      payload["category"])
    return core.format_created_note({"id": note_id, "title": payload["title"]})


async def _tool_create_task(args: dict, user_id: str) -> str:
    payload = core.task_payload(args)
    uid = await create_local_task(user_id, payload["summary"], payload["due"],
                                  payload["priority"], payload["notes"])
    return core.format_created_task({"uid": uid, "summary": payload["summary"],
                                     "due": payload["due"]})


async def _tool_complete_task(args: dict, user_id: str) -> str:
    uid = core.uid_arg(args)
    if not await complete_local_task(uid, user_id):
        raise ValueError(f"task {uid} not found")
    task = await get_local_task(uid, user_id)
    if task is None:
        task = {"uid": uid, "summary": ""}
    return core.format_completed_task(task)


async def _tool_create_event(args: dict, user_id: str) -> str:
    payload = core.event_payload(args)
    uid = await create_local_event(
        user_id, payload["summary"], payload["start_time"], payload["end_time"],
        all_day=payload["all_day"], location=payload["location"],
        description=payload["description"], rrule=payload["rrule"])
    return core.format_created_event({**payload, "uid": uid})


_ASYNC_HANDLERS = {
    "agenda": _tool_agenda,
    "search_notes": _tool_search_notes,
    "get_note": _tool_get_note,
    "list_tasks": _tool_list_tasks,
    "free_busy": _tool_free_busy,
    "create_note": _tool_create_note,
    "create_task": _tool_create_task,
    "complete_task": _tool_complete_task,
    "create_event": _tool_create_event,
}


async def _call_tool(name: str, args: dict, user_id: str) -> dict:
    """Run one tool and return an MCP CallToolResult (never raises)."""
    handler = _ASYNC_HANDLERS.get(name)
    if handler is None:
        return {"content": [{"type": "text", "text": f"Unknown tool: {core._clip(name, 80)}"}],
                "isError": True}
    started = time.monotonic()
    try:
        text = await handler(args, user_id)
        result = {"content": [{"type": "text", "text": text}], "isError": False}
    except (ValueError, TypeError, OverflowError) as exc:
        result = {"content": [{"type": "text",
                               "text": f"Tool error: {core._clip(str(exc), 200)}"}],
                  "isError": True}
    except Exception:
        # Store failure: log the detail for the operator, give the client a
        # generic message (no SQL/schema text leaves the server).
        logger.exception("mcp: tool %s failed for user %s", name, user_id)
        result = {"content": [{"type": "text", "text": "Tool error: internal error"}],
                  "isError": True}
    logger.info("mcp: tool=%s user=%s ok=%s ms=%d", name, user_id,
                not result["isError"], int((time.monotonic() - started) * 1000))
    return result


# ── JSON-RPC dispatch ───────────────────────────────────────────────────────

async def _handle_message(msg, user_id: str) -> dict | None:
    """One JSON-RPC message. Returns the reply, or None for notifications."""
    if not isinstance(msg, dict):
        return _rpc_error(None, -32600, "Invalid Request")
    if msg.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid Request")
    has_id = "id" in msg
    msg_id = msg.get("id")
    if has_id and not _valid_id(msg_id):
        return _rpc_error(None, -32600, "Invalid Request")
    method = msg.get("method")
    if method is None:
        # A JSON-RPC response / malformed message: nothing to answer.
        return None if not has_id else _rpc_error(msg_id, -32600, "Invalid Request")
    if not isinstance(method, str) or not method:
        return _rpc_error(msg_id if has_id else None, -32600, "Invalid Request")
    if not has_id:
        # JSON-RPC notification: never gets a reply.
        return None
    if method.startswith("notifications/"):
        return _rpc_error(msg_id, -32600, "Notifications must not carry an id")
    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(msg_id, -32602, "Invalid params")

    if method == "initialize":
        return {"jsonrpc": "2.0", "id": msg_id, "result": core.initialize_result(params)}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": core.TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return _rpc_error(msg_id, -32602, "Invalid params: name is required")
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _rpc_error(msg_id, -32602, "Invalid params: arguments must be an object")
        result = await _call_tool(name, args, user_id)
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    return _rpc_error(msg_id, -32601, f"Method not found: {core._clip(method, 80)}")


async def _safe_handle(msg, user_id: str) -> dict | None:
    """_handle_message with a last-resort error reply (one bad item never kills a batch)."""
    msg_id = msg.get("id") if isinstance(msg, dict) and _valid_id(msg.get("id")) else None
    try:
        return await _handle_message(msg, user_id)
    except Exception:
        logger.exception("mcp: unhandled error for user %s", user_id)
        return _rpc_error(msg_id, -32603, "Internal error")


# ── Routes ──────────────────────────────────────────────────────────────────

def _reject(status: int, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": message}},
        status_code=status, headers=headers)


@router.post("/mcp")
async def mcp_post(request: Request):
    user_id = current_user(request)

    origin = request.headers.get("origin")
    if origin:
        import config
        if origin not in (config.get("CORS_ORIGINS", []) or []):
            return _reject(403, "Origin not allowed")

    proto = request.headers.get("mcp-protocol-version")
    if proto and proto not in core.SUPPORTED_PROTOCOLS:
        return _reject(400, "Unsupported MCP-Protocol-Version")

    ctype = request.headers.get("content-type", "")
    if ctype and ctype.split(";")[0].strip().lower() != "application/json":
        return _reject(415, "Content-Type must be application/json")
    accept = request.headers.get("accept", "")
    if accept:
        lowered = accept.lower()
        if not any(tok in lowered for tok in ("application/json", "text/event-stream", "*/*")):
            return _reject(406, "Accept must allow application/json")

    raw = await request.body()
    try:
        payload = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return JSONResponse(_rpc_error(None, -32700, "Parse error"), status_code=400)

    if isinstance(payload, list):
        if not payload:
            return JSONResponse(_rpc_error(None, -32600, "Invalid Request"), status_code=400)
        replies = []
        for item in payload:
            reply = await _safe_handle(item, user_id)
            if reply is not None:
                replies.append(reply)
        if not replies:
            return Response(status_code=202)
        return JSONResponse(replies)

    reply = await _safe_handle(payload, user_id)
    if reply is None:
        return Response(status_code=202)
    return JSONResponse(reply)


@router.get("/mcp")
async def mcp_get():
    # No server-initiated SSE stream: the transport spec allows 405 here.
    return _reject(405, "SSE stream not supported; use POST", headers={"Allow": "POST"})


@router.delete("/mcp")
async def mcp_delete():
    # Stateless server: no session to terminate.
    return _reject(405, "No session state; use POST", headers={"Allow": "POST"})
