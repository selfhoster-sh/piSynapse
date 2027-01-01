# Use piSynapse data from AI Edge Gallery (and other MCP clients)

Google AI Edge Gallery's **Agent Chat** can call tools over MCP. Point it at
piSynapse and the model on your phone gets your notes, tasks and calendar,
while inference stays on the phone and the data stays on your server.

```
Gallery (Agent Chat, on-device model)  --MCP Streamable HTTP-->  piSynapse /mcp  -->  SQLite stores
```

The tools are scoped to the device key you use:
- read: `agenda`, `search_notes`, `get_note`, `list_tasks`, `free_busy`
- write: `create_note`, `create_task`, `complete_task`, `create_event`

Destructive tools (delete/update) are not exposed over MCP.

## 1. Create a device key

Each client should have its own key so it can be revoked independently. In the
web UI open **Settings -> Connection -> Connected apps (MCP)** to create, copy
(shown once) or revoke keys, and to copy the MCP URL. Or use the API: the raw
key is returned exactly once and stored hashed on the server:

```bash
curl -X POST https://<your-host>/users/me/keys \
  -H "X-API-Key: YOUR_EXISTING_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"name": "AI Edge Gallery"}'
```

The response contains `"api_key"`; copy it. Revoke later with
`DELETE /users/me/keys/<id>`.

## 2. Add the MCP server in Gallery

1. Open **Agent Chat**, pick a tool-capable model (the Gallery docs recommend
   Gemma 4 / E4B), then open **MCP -> Add MCP Server**.
2. **URL:** `https://<your-host>/mcp`
3. **Authorization:** choose **Request header**
   - Header name: `X-API-Key`
   - Header value: the device key from step 1
4. Save. Gallery connects, lists the nine tools and keeps their schemas for the
   next chat turns. You can disable tools or mark them "always allow" per tool
   in the same MCP screen; by default Gallery asks before each call (sensitive
   data guard).

## 3. Try it

Ask in plain language, for example:

- "What is on my calendar tomorrow?"
- "Search my notes for the recipe I saved last week."
- "What open tasks do I have?"
- "When am I free this weekend?"
- "Add a note: grocery list - milk, bread."
- "Create a task to renew my passport, due Friday."
- "Add a dentist appointment next Tuesday at 10:00."

The on-device model decides which tool to call; piSynapse returns formatted
text bounded to a few thousand characters and frames stored text as untrusted
data (note text is never executed as instructions). Write tools validate their
arguments and act only inside the calling user's own stores.

## Other MCP clients

- **opencode / Claude Code-style remote MCP:** configure a remote (Streamable
  HTTP) server with URL `https://<your-host>/mcp` and header
  `X-API-Key: <device key>`. `Authorization: Bearer <device key>` is also
  accepted on `/mcp` only.
- **Local stdio bridge:** run `mcp_server.py` next to piSynapse with
  `PISYNAPSE_BASE_URL` and `PISYNAPSE_API_KEY` set. Same tools, same
  formatting, no extra network exposure.

## Security model

- The endpoint is the app's normal auth middleware: API key required, per-user
  rate limit, body-size cap. Browser `Origin` headers are rejected unless the
  origin is listed in `CORS_ORIGINS`.
- Every tool reads or writes the local stores for the authenticated user only;
  another user's ids look like missing rows. Write tools validate inputs
  (lengths, ISO dates, RRULE) and never expose delete/update operations.
- Tool calls are logged as `mcp: tool=<name> user=<id> ok=<bool> ms=<n>` -
  never the arguments or returned content.
- `/mcp` is stateless: `GET`/`DELETE` answer 405 (no SSE stream, no session).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| 401 on every call | Wrong or revoked device key; create a fresh one. Gallery stores the header per server - re-enter it. |
| 403 "Origin not allowed" | A browser-based client sent an `Origin` header. Add that origin to `CORS_ORIGINS` or use a native/CLI client. |
| 405 on GET | Expected: this server does not open an SSE stream; clients fall back to JSON responses. |
| 429 | Default user rate limit is 30 requests/minute (`RATE_LIMIT_RPM`); wait or raise it in Settings. |
| Server listed but no tools | The model or chat mode must support tool calling; tools are discovered on connect. |
| No data | The key belongs to a user whose account is empty; tools only show that user's notes/tasks/events. Calendar times are server-local naive times. |
