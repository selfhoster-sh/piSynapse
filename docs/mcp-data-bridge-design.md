# MCP data bridge - design sketch (2026-12-21)

> Cheapest experiment that answers "would I use piSynapse if the model were good?".
> Read-only first; stop at P0 if it does not click within a week.

## Why this shape

The app's own assistant is capped by CPU-served small models. But the data layer
(notes, tasks, calendar, CalDAV sync) is real. Exposing that data to a *good*
model over MCP separates the two problems: keep the data local, borrow the brain.

## Competitive reality (checked 2026-12-21)

Nextcloud already has several MCP servers (MCP for Cloud, MCP Connector,
Context Agent, ReQurv Hive with 316 tools). So "personal data as MCP" is not new.
The only honest differentiator left is the deployment: **one Python process, no
PHP/Nextcloud/Docker stack, runs on a Pi or a cheap VDS, with an embedded
CalDAV server phones already sync to.** That is narrow - this design tests
whether it is enough for the maintainer to use it daily.

## Architecture

```
Claude / opencode / any MCP client
        │ stdio (JSON-RPC)
        ▼
mcp_server.py  ──►  existing REST API (127.0.0.1:8765) or direct store calls
        │
        └── same auth/user scoping as the app (API key from .env / per-user key)
```

- **Transport P0:** stdio only (what Claude Desktop and opencode speak natively).
  No HTTP endpoint, no OAuth - a local process, one user.
- **Dependencies:** none new if we implement the small MCP JSON-RPC surface
  (`initialize`, `tools/list`, `tools/call`) over stdin/stdout with the stdlib;
  otherwise the official `mcp` package is the one justified dependency.
- **Data access:** call the existing routers' logic (or the REST API with the
  user's API key) instead of re-implementing store access, so permissions,
  validation and audit stay in one place.

## Tool surface

P0 - read only (target: half a day):

| Tool | Returns |
|---|---|
| `agenda(days=1)` | today's/upcoming events + due tasks in one compact block |
| `search_notes(query, limit=5)` | note id, title, snippet |
| `get_note(id)` | full note text |
| `list_tasks(status="open")` | id, title, due, done |
| `free_busy(start, end)` | busy slots from the calendar |

P1 - writes (target: one day): `create_note`, `create_task`, `complete_task`,
`create_event`. Each returns the created object with its id; destructive tools
(`delete_*`, `update_*`) stay out until P0 survives a week.

> 2027-01-01: P1 landed on both transports (read + write: 5 read tools +
> `create_note`, `create_task`, `complete_task`, `create_event`); `list_tasks`
> now prints each task's uid so `complete_task` can target it. Delete/update
> tools remain out. Settings -> Connection -> Connected apps (MCP) manages
> device keys from the web UI.

P2 - remote (only if P0/P1 are used): streamable HTTP MCP mount under the
existing FastAPI app, bearer auth, per-user scoping, rate limit, audit - the
same hardening the app already has.

> 2027-01-01: P2 landed as `routers/mcp.py` (`POST /mcp`, Streamable HTTP, JSON
> responses, no sessions/SSE) sharing the tool catalogue and formatters with
> `mcp_server.py`. Auth reuses the app middleware (`X-API-Key`, plus
> `Authorization: Bearer` on `/mcp` only); `POST /users/me/keys` issues device
> keys. P1 (write tools) is still open.

## Security notes

- Synced notes are **untrusted input** (they can arrive from other devices or
  services): frame them as data, never as instructions, and never let a note
  trigger a write tool in the same turn.
- Read-only P0 means the worst injection outcome is a misleading answer, not a
  deleted calendar.
- No secrets in tool arguments; log tool calls (name, user, latency) without
  note contents.
- The API key stays in the process environment; never in argv or logs.

## Test plan (one week)

1. Build P0, connect it to the maintainer's own Claude/opencode.
2. Use it normally for 7 days; write one line per day: did I open it without
   forcing myself?
3. Success: used on 3+ days in week one, and at least one "I'm glad that was
   there" moment. Failure: 0-2 days, or only used while testing.
4. Only on success: add P1 writes, then consider P2 remote and a README.

## Effort

| Phase | Estimate |
|---|---|
| P0 read-only stdio server + tests | 0.5-1 day |
| P1 write tools + approval framing | 1 day |
| P2 remote HTTP + auth | 2 days |

## Risks

- Nextcloud's MCP apps may already cover the same need for most users.
- If the maintainer already keeps notes/calendar in Nextcloud, this bridge has
  no job - the embedded CalDAV only matters to people who do not run Nextcloud.
- Even with a good model, the MCP client may prefer its own file/memory tools.
