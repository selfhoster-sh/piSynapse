# piSynapse

[![CI](https://github.com/selfhoster-sh/piSynapse/actions/workflows/ci.yml/badge.svg)](https://github.com/selfhoster-sh/piSynapse/actions)
[![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![Self-hosted](https://img.shields.io/badge/self--hosted-yes-success)

**Privacy-first, self-hosted personal AI assistant — with its own memory and tools, running on your hardware.**

piSynapse runs entirely on your own machines — no subscriptions, no cloud, no data leaving your devices. It connects your calendar, email, notes, tasks, and local LLM into a single conversational interface, on your own server (a Raspberry Pi 5 is enough to start) and every browser around it.

> **Why the name?** *pi* stands for **p**rivate **i**ntelligence — and a *synapse* is where neurons connect. Your data, your memory, and your tools all meet in one private place: your own machines.

---

## Why piSynapse

piSynapse is a personal AI assistant that lives on your own machine — a home server, a Raspberry Pi (enough to start), any Linux box. It chats, remembers, and uses tools (email, calendar, tasks, notes, weather) on your behalf. No cloud account, no subscription, no cloud in the middle.

- **Your data stays home.** Conversations, memories, and tool data live in a local database on your hardware. The model runs locally too. The only traffic that ever leaves is the one you explicitly connect: your mail provider, an optional Nextcloud/CalDAV remote, a weather lookup for your city.
- **It remembers.** Every session is searchable by keyword and by meaning; long conversations fold into rolling summaries so context survives small context windows; follow-ups like "keep going" resolve to what you meant. Memory is a store, not a prompt trick.
- **It verifies before it trusts.** Small models get things wrong — the system is built on that assumption. Tool calls are re-read to confirm they did what they claim; destructive actions ask first; every call lands in an audit log; thumbs up/down feed corrections back into routing. The loop exists because perfection doesn't.
- **Many people, no mixing.** Each user's sessions, settings, and files are invisible to the others — enforced in every query and tested both directions. Yet feedback improves routing for everyone: corrections become anonymous, quorum-gated patterns, never shared sentences.
- **Small hardware, honestly.** Developed and tested on a Raspberry Pi 5 with a ~2 GB model. That choice has a price (see limits), and it buys independence: no GPU server, no per-token bill.

### Honest limits

- **Reasoning is small-model reasoning.** It can misroute, hallucinate a tool, or need a nudge. Verification and confirmations exist precisely for this — and feedback keeps improving it.
- **Speed follows your hardware.** A heavy question's first answer can take up to a minute on a Pi. That's normal here.
- **Some integrations have owners.** ProtonMail needs the paid Bridge app; Gmail needs an app password. Nothing phones home on its own.

---

## Philosophy

Most AI assistants require handing your data to someone else's infrastructure. piSynapse doesn't. Your conversations, memories, calendar events, notes, tasks, and emails stay on your device. The project is licensed under **GNU GPLv3**, so it can't be quietly closed or commercialized down the line.

It runs well on a Raspberry Pi 5 — that's the primary hardware it's been developed and tested on — but there's nothing stopping you from running it on any Linux machine.

### Privacy & External Services

piSynapse is designed to work **100% locally**. All external service integrations are **optional** and opt-in:

| Integration | Purpose | Data leaving your device? |
|-------------|---------|--------------------------|
| **Open-Meteo** | Weather forecasts | City name only (no location tracking) |
| **Nominatim** | City → coordinates geocoding | City name only |
| **Gmail SMTP/IMAP** | Email read/send | Email content (requires your credentials) |
| **ProtonBridge** | ProtonMail read/send | Email content (runs locally, bridge talks to Proton servers) |
| **Nextcloud / CalDAV** (optional) | Sync calendar, tasks (and notes) with a remote you choose | Data stays on your Nextcloud server (self-hosted or trusted provider); by default everything is local |
| **Web search** (optional, only when you ask) | Look something up on the web | The search query goes to the chosen search provider (DuckDuckGo/Wikipedia by default, or your Brave/SearXNG). Result pages are only opened when page enrichment is enabled |

When you disable all external integrations, **zero data leaves your device**. No telemetry, no analytics, no phone-home.

### "Collective learning" — on-device only

The name is aspirational, not a sharing channel. "Collective learning" mines **your own** tool-success patterns from your own conversations (quorum tallies in `pattern_approvals`, contradiction review in the admin queue) to improve intent routing — everything is computed locally on the device that holds the data. No pattern, vote, or conversation ever leaves your machine; there is no cross-user or cross-device aggregation, and no opt-in to enable because there is nothing to opt into. If you see the term anywhere in the codebase (`corpus_feeder`, `tools/definitions`, `routers/admin`), it refers to this local-only loop.

---

## Features

- 💬 **Web UI** — Clean chat interface with session management, **hybrid titles (instant + LLM)**, **regenerate**, memory panel, think mode (opt-in), and multi-language support (EN/TR)
- 🔍 **Search** — **Hybrid FTS5 + semantic** (keyword + meaning, cross-language, offline fallback) over all sessions with highlighted snippets
- 📅 **Calendar** — local month view with event dots, manual events and inline editing (Nextcloud CalDAV stays as an optional sync remote)
- 📧 **Email** — Gmail and ProtonMail (via ProtonBridge) read/send/search; per-user accounts
- 📝 **Notes** — create/read/update/delete/search, stored locally per user with an optional Nextcloud remote
- ✅ **Tasks** — create/list/complete/delete/search with in-progress/completed sections, stored locally per user
- 🌤️ **Weather** — Real-time forecasts via Open-Meteo (no tracking)
- 🌐 **Web search** — Keyless provider chain (DuckDuckGo → Wikipedia, opt-in Bing) with automatic fallback; optional Brave or your own SearXNG; results are framed as untrusted data and fetched URLs are SSRF-checked
- 🧠 **Long-Term Memory** — Semantic search and deduplication using local embeddings
- 🎤 **Voice Input** — Whisper (fast/accurate), Gemma4 native audio, or browser Web Speech transcription
- 🔊 **Voice Output** — Piper TTS (local/offline) or browser Web Speech API
- 🖼️ **Image Upload** — Drag-and-drop, paste, or attach images to send to the model
- 🎨 **Themes** — 6 accent colors on one true-black scheme, Liquid Glass mode (real refraction on Chromium)
- 📊 **Context gauge** — exact context usage per reply, threshold banner, rolling-summary visibility
- 🧩 **First-class settings** — per-user connected accounts, a phone drill-down layout, search and advanced-folded server keys
- 🔐 **Accounts & Auth** — Password login with browser sessions (HttpOnly cookies), per-device API keys, multi-user accounts with an admin panel, approval-gated onboarding, rate limiting
- 📱 **PWA** — Installable on mobile and desktop with offline caching
- 🤖 **Local LLM** — LiteRT or Ollama backend with intent classification and tool calling

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| **API** | FastAPI (async Python) |
| **LLM Serving** | **piServe** — OpenAI-compatible LiteRT server (`litert_serve/`); Ollama as the alternative backend |
| **Tool Calling** | LLM-native function calling (JSON schema) |
| **Intent Classification** | Lightweight LLM call (≤20 tokens; evidence prompt ≤120) + embedding similarity |
| **Storage** | SQLite + aiosqlite + FTS5 (`unicode61`) |
| **Search** | Hybrid FTS5 (BM25) + semantic (FastEmbed, cosine) |
| **Embeddings** | FastEmbed (local ONNX) |
| **Email** | Gmail IMAP/SMTP, ProtonMail via ProtonBridge |
| **Calendar/Tasks/Notes** | Local SQLite stores (per user); Nextcloud clients kept for optional CalDAV/WebDAV sync |
| **TTS** | Piper (local), Web Speech API (browser) |
| **STT** | Whisper, Gemma4 native audio |
| **Frontend** | Vanilla JS + CSS on Material 3 Expressive tokens (no build step), Liquid Glass mode |
| **Weather** | Open-Meteo API |

---

## Hardware Requirements

| Resource | Minimum | Recommended |
|----------|---------|-------------|
| **RAM** | 4 GB | 8 GB+ |
| **Storage** | 8 GB free | 16 GB+ (model + voice files) |
| **CPU** | 4 cores (ARM or x86) | 8 cores |
| **Network** | Internet (for initial setup only) | Internet |

- **zRAM** is strongly recommended on low-RAM devices (Raspberry Pi 5, etc.). It compresses memory pages in real time and can reduce memory pressure by 30–50%.
- The LLM model (Gemma4 E2B ~2.4 GB or E4B ~3.4 GB via piServe/LiteRT) is loaded into RAM and stays resident while the server is running. With Ollama the same models may use more RAM due to different quantization. On 8 GB devices, budget accordingly.
- Piper TTS voices add ~60 MB per voice.

---

## Project Structure

```
piSynapse/
├── main.py              # FastAPI app, middleware, security, lifespan
├── config.py            # Settings, SETTINGS_SCHEMA, sync_config()
├── prompt.py            # System prompt builder (per-request)
├── db.py                # SQLite with WAL mode and auto-reconnect
├── embedding.py         # Semantic embeddings (FastEmbed ONNX)
├── mail.py              # Gmail and ProtonMail clients (per-user credentials)
├── local_notes.py       # Notes store tool layer (local-first)
├── local_tasks.py       # Tasks store tool layer
├── local_calendar.py    # Calendar store tool layer (RRULE expansion)
├── sync_engine.py       # Two-way CalDAV sync: pull/push/delete/conflict + embedded dir adapter
├── sync_ics.py          # Pure VEVENT/VTODO/VJOURNAL <-> local row mapping
├── caldav_embed.py      # Embedded CalDAV server (Radicale) for phone sync
├── store_events.py      # Store change fan-out (SSE) + sync dirty flags
├── credstore.py         # Per-user encrypted credential store
├── auth.py              # API key + session-cookie authentication
├── mcp_server.py        # MCP stdio bridge (notes/tasks/calendar tools, shared formatters)
├── calendar_ops.py      # Nextcloud CalDAV client (optional sync remote)
├── nextcloud_notes.py   # Nextcloud Notes REST client (optional sync remote)
├── nextcloud_tasks.py   # Nextcloud Tasks CalDAV client (optional sync remote)
├── weather.py           # Open-Meteo + Nominatim geocoding
├── utils.py             # Retry decorator, text helpers
├── install.py           # Setup wizard (resumable, logged)
├── litert_serve/        # piServe — OpenAI-compatible LiteRT-LM server
│   ├── server.py        # SSE streaming, tool-schema passthrough, MTP decoding
│   └── config.example.json  # Model + context settings (installer generates config.json from it)
├── example.env          # Configuration template
├── requirements.txt
├── LICENSE
├── llm/                 # LLM bridge — chat, stream, intent, payload
│   ├── __init__.py
│   ├── chat.py
│   ├── stream.py
│   ├── intent.py
│   ├── payload.py
│   └── utils.py
├── tools/               # Tool definitions and dispatcher
│   ├── __init__.py
│   ├── definitions.py
│   └── dispatcher.py
├── models/              # ONNX embedding models (auto-downloaded)
├── static/
│   ├── index.html       # Boot loader: native app → app.html, browser → web.html
│   ├── web.html         # MASTER view (server dashboard)
│   ├── app.html         # SLAVE view (phone app shell)
│   ├── ui.js / ui.css   # Shared SPA code + styles (no build step)
│   ├── settings.js/css  # Registry-driven settings screen
│   ├── sw.js            # Service worker for PWA
│   ├── manifest.json    # PWA manifest
│   ├── piSynapse_Icon.svg
│   ├── fonts/           # DM Sans (bundled locally)
│   └── *.png            # PWA icons
└── routers/
    ├── chat.py          # Chat, session, memory, execute endpoints
    ├── local_stores.py  # /stores REST API, SSE stream, CalDAV sync endpoints
    ├── mcp.py           # POST /mcp - remote MCP (Streamable HTTP) endpoint
    ├── users.py         # Registration, sessions, per-user credentials
    ├── media.py         # Transcription and TTS endpoints
    ├── config.py        # Settings API with file locking
    ├── tools.py         # Tool taxonomy endpoint (/tools/groups)
    └── widgets.py       # Weather/calendar sidebar widgets
```

---

## Getting Started

### Quick Start

```bash
git clone https://github.com/selfhoster-sh/piSynapse.git
cd piSynapse
python3 install.py
```

The installer:

1. Checks your Python version (3.10+ required).
2. Installs system dependencies (ffmpeg, build tools).
3. Creates a Python virtual environment and installs dependencies.
4. Lets you choose an LLM backend: **LiteRT-LM** (recommended — imports models from HuggingFace) or **Ollama** (downloads via `ollama pull`).
5. Downloads Piper TTS voices (optional — Turkish and English).
6. Writes server defaults and secrets (API key, credential-encryption key); personal setup — name, city, and optional mail/Nextcloud connections — happens per-user in the browser onboarding after first launch. The embedded CalDAV server (port 5232) starts automatically for phone sync.
7. Optionally creates systemd services for auto-start on boot (`pisynapse.service`, plus `piserve.service` when you pick the LiteRT backend).

### Manual Setup

```bash
# 1. Install LLM backend (pick one)
#    LiteRT-LM (served via piServe, see below):
#      uv tool install litert-lm
#      litert-lm import --from-huggingface-repo litert-community/gemma-4-E2B-it-litert-lm gemma-4-E2B-it.litertlm gemma4-e2b
#      python3 litert_serve/server.py          # OpenAI-compatible server on :9379
#
#    Or Ollama (save the installer first, review it, then run):
#      curl -fsSL -o ollama-install.sh https://ollama.com/install.sh && sh ollama-install.sh && ollama pull gemma4:e2b

# 2. Clone and install dependencies
git clone https://github.com/selfhoster-sh/piSynapse.git
cd piSynapse
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Choose email provider
#    Option A — ProtonMail (requires ProtonBridge running locally):
#      cp example.env .env
#      Then set: MAIL_PROVIDER=proton, PROTON_USER, PROTON_PASSWORD
#
#    Option B — Gmail (requires App Password):
#      cp example.env .env
#      Then set: MAIL_PROVIDER=gmail, GMAIL_USER, GMAIL_APP_PASSWORD
#
#    Option C — No email (leave MAIL_PROVIDER unset all values empty):

# 3b. Generate the API key (REQUIRED — an empty API_KEY means the API
#     answers 503 fail-closed):
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
#     Paste the printed value into .env as API_KEY=<value>

# 4. Edit configuration
nano .env

# 5. Run
python3 -m uvicorn main:app --host 0.0.0.0 --port 8765
```

Then open `http://<your-pi-ip>:8765` in your browser. The installer can also create a `pisynapse.service` systemd unit that runs on port 8765 and starts on boot.

> **Remote access & voice input:** plain HTTP works on your home LAN for chat, but browser microphone and PWA install need HTTPS. See [`docs/remote-access.md`](docs/remote-access.md) for the three tiers (same-WiFi, Tailscale HTTPS, own domain + reverse proxy). Expose the embedded CalDAV port (5232) through the same TLS proxy, never directly.

---

## Configuration

All settings are in `.env`. See [`example.env`](example.env) for the full list with documentation. Key settings:

| Variable | Description | Default |
|----------|-------------|---------|
| `LLM_BACKEND` | Backend: `litert`, `ollama` or `groq` (opt-in cloud) | `litert` |
| `LLM_MODEL` | Model name | `gemma4-e2b` |
| `LITERT_BASE_URL` | LiteRT/piServe server URL | `http://localhost:9379` |
| `OLLAMA_BASE_URL` | Ollama server URL | `http://localhost:11434` |
| `GROQ_API_KEY` | Groq API key (opt-in; empty = disabled). Settable in Settings, stored in `.env`, masked in the UI | — |
| `GROQ_BASE_URL` | Groq API base URL | `https://api.groq.com/openai/v1` |
| `PISERVE_ADMIN_TOKEN` | piServe shared secret (optional; required for `/v1/admin/*` and chat requests once set) | — |
| `API_KEY` | Auth key (auto-generated by installer) | — |
| `MAIL_CREDS_KEY` | Per-user credential encryption key (auto-generated) | — |
| `SESSION_COOKIE_SECURE` | Session cookie Secure flag — enable only behind HTTPS | `off` |
| `MAIL_PROVIDER` | `gmail`, `proton`, or leave empty (disabled) | `—` (disabled) |
| `GMAIL_USER` | Gmail address | — |
| `GMAIL_APP_PASSWORD` | Gmail App Password (16 chars, no spaces) | — |
| `PROTON_USER` | ProtonMail address | — |
| `PROTON_PASSWORD` | ProtonBridge password | — |
| `CALDAV_EMBEDDED` | Embedded CalDAV server for phone sync (`on`/`off`) | `on` |
| `CALDAV_HOST` / `CALDAV_PORT` | Embedded server bind address/port | `0.0.0.0` / `5232` |
| `CALDAV_DATA_DIR` | Embedded server runtime data (config, htpasswd, collections) | `caldav_data/` |
| `SYNC_INTERVAL_MINUTES` | Background CalDAV sync interval (0 = manual only) | `15` |
| `SUMMARY_TOKEN_TRIGGER_PCT` | Context-pressure summary trigger (% of usable window) | `75` |
| `SUMMARY_PRESSURE_KEEP` | Messages kept verbatim when summarizing under pressure | `6` |
| `NEXTCLOUD_URL` | Optional Nextcloud/CalDAV remote URL (per-user via settings) | — |
| `NEXTCLOUD_USER` | Nextcloud username | — |
| `NEXTCLOUD_PASSWORD` | Nextcloud app password | — |
| `ASSISTANT_USER` | Your name | `default` |
| `DEFAULT_CITY` | City for weather | — |
| `STT_ENGINE` | `whisper`, `gemma4`, or `browser` | `whisper` |
| `TTS_ENGINE` | `piper` or `browser` | `piper` |
| `TTS_VOICE` | Piper voice model | `en_US-lessac-medium` |

**piServe:** When `LLM_BACKEND=litert`, piServe serves at `LITERT_BASE_URL` (`:9379`) and is configured via `litert_serve/config.json` (model, context window, MTP). The installer generates it automatically.
**Groq (opt-in):** paste a key in Settings → Assistant → Model (or set `GROQ_API_KEY` in `.env`), then pick **Groq** as the engine and a model from the live list. The key is masked in the UI and never returned by the API. Nothing is sent to Groq unless you switch to it; the local backends stay the default.
**Gmail:** Enable 2FA and generate an [App Password](https://myaccount.google.com/apppasswords).
**ProtonMail:** Install [ProtonBridge](https://proton.me/mail/bridge), enable bridge, set SMTP credentials in `.env`.
**Nextcloud (optional):** notes, tasks and calendar are stored locally now. To sync with a remote, each user connects their own account in Settings → Connection (encrypted credential store); Nextcloud remains one possible remote. Create an [App Password](https://docs.nextcloud.com/server/latest/user_manual/en/session_management.html#app-passwords) there.

### Web search

`web_search` gives the assistant a real web lookup without any search account.
The query goes to a provider chain (keyless by default) and the model gets
numbered results with title, URL and a short snippet. A failing provider is
logged and the next one is tried, so a single blocked engine never breaks the
tool.

- Results are **untrusted data**: HTML is stripped, invisible characters are
  removed, instruction-like patterns are neutralized and the whole block is
  framed with an explicit data-only marker. The model reads them first; they
  are never auto-fed back into another tool call.
- Only URLs the search provider returned are ever opened (page enrichment is
  off by default), and every request - including every redirect hop - must be
  http(s) to a public address. Loopback, private, link-local and cloud-metadata
  ranges are refused.
- A query that looks like it carries a secret (API key, token, password) is
  refused before anything leaves the machine; queries are masked in logs and
  audit rows.
- Results are cached in memory for a few minutes and limited per user per
  minute.

| Variable | Description | Default |
|----------|-------------|---------|
| `WEB_SEARCH_BACKEND` | `auto` or `duckduckgo` / `bing` / `wikipedia` / `brave` / `searxng` | `auto` |
| `WEB_SEARCH_MAX_RESULTS` | Results per search (hard cap 8) | `5` |
| `WEB_SEARCH_TIMEOUT` | Whole-call timeout in seconds | `10` |
| `WEB_SEARCH_RPM` | Searches per user per minute (0 = unlimited) | `6` |
| `WEB_SEARCH_CACHE_TTL` | In-memory result cache TTL, seconds (0 = off) | `300` |
| `WEB_SEARCH_FETCH_PAGES` | Fetch the top N result pages for richer snippets (0-3) | `2` |
| `WEB_SEARCH_SEARXNG_URL` | Your own SearXNG instance | — |
| `BRAVE_API_KEY` | Brave Search API key | — |

Public SearXNG instances and datacenter IPs are routinely rate-limited or
challenged by search engines - that is exactly what the fallback chain is for.
Bing is opt-in because it can return unrelated cached results to some IPs.

### MCP server (external models)

Any MCP-speaking client can read and add to your notes, tasks and calendar
through the same per-user data the assistant uses - no separate integration per
app:

- **Streamable HTTP:** `POST https://<your-host>/mcp` (inside the app, same
  API-key auth as every other route). Send `X-API-Key: <device key>`; on this
  endpoint `Authorization: Bearer <device key>` is accepted too. `GET`/`DELETE`
  answer 405 - the server is stateless and opens no SSE stream.
- **stdio bridge:** `mcp_server.py` for local clients (`PISYNAPSE_BASE_URL`,
  `PISYNAPSE_API_KEY`).

Tools (scoped to the calling user):
- read: `agenda`, `search_notes`, `get_note`, `list_tasks`, `free_busy`
- write: `create_note`, `create_task`, `complete_task`, `create_event`
  (destructive `delete_*` / `update_*` tools are not exposed)

Note/task/event text is framed as untrusted data (never instructions); inputs
are validated and tool calls are logged by name, user, latency and result only.
Gallery asks the user before each tool call (its own permission guard).

Create a device key from **Settings -> Connection -> Connected apps (MCP)** (web
UI: create, copy once, revoke) or via the API (returned once, stored hashed):

```bash
curl -X POST https://<your-host>/users/me/keys \
  -H "X-API-Key: YOUR_API_KEY" -H "Content-Type: application/json" \
  -d '{"name": "AI Edge Gallery"}'
```

Connect from Google AI Edge Gallery (Agent Chat -> MCP -> Add MCP Server):

- URL: `https://<your-host>/mcp`
- Auth: Request header, name `X-API-Key`, value = your device key.

Step-by-step instructions, other clients and troubleshooting:
[`docs/gallery-setup.md`](docs/gallery-setup.md).

Quick check:

```bash
curl -s https://<your-host>/mcp \
  -H "X-API-Key: YOUR_DEVICE_KEY" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

---

## API

```bash
# Chat (streaming SSE)
curl -X POST http://localhost:8765/chat/stream \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_API_KEY" \
  -d '{"message": "What'\''s on my calendar today?", "session_id": "main"}'

# Chat (non-streaming)
curl -X POST http://localhost:8765/chat/ \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_API_KEY" \
  -d '{"message": "Hello!", "session_id": "main"}'

# Execute a tool directly (bypass LLM)
curl -X POST http://localhost:8765/chat/execute \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_API_KEY" \
  -d '{"tool": "list_calendar_events", "params": {"days_ahead": 7}, "session_id": "test"}'

# List sessions
curl http://localhost:8765/chat/sessions \
  -H "X-API-Key: YOUR_API_KEY"

# Get conversation history
curl http://localhost:8765/chat/history?session_id=main \
  -H "X-API-Key: YOUR_API_KEY"

# Clear a session
curl -X DELETE "http://localhost:8765/chat/history?session_id=main" \
  -H "X-API-Key: YOUR_API_KEY"

# List memories
curl http://localhost:8765/chat/memories?user_id=default \
  -H "X-API-Key: YOUR_API_KEY"

# Delete all memories
curl -X DELETE "http://localhost:8765/chat/memories?user_id=default" \
  -H "X-API-Key: YOUR_API_KEY"

# Search sessions (hybrid keyword + semantic)
curl "http://localhost:8765/chat/search?q=your+query" \
  -H "X-API-Key: YOUR_API_KEY"

# Local stores (per-user notes / tasks / calendar events)
curl http://localhost:8765/stores/notes -H "X-API-Key: YOUR_API_KEY"
curl -X POST http://localhost:8765/stores/events \
  -H "Content-Type: application/json" -H "X-API-Key: YOUR_API_KEY" \
  -d '{"summary": "Dentist", "start_time": "2026-12-21T10:00:00", "duration_minutes": 45}'

# Live store updates (SSE; browser clients use the session cookie)
curl -N http://localhost:8765/stores/stream -H "X-API-Key: YOUR_API_KEY"

# Trigger a CalDAV sync / read the embedded endpoint
curl -X POST http://localhost:8765/stores/sync -H "X-API-Key: YOUR_API_KEY"
curl http://localhost:8765/stores/caldav -H "X-API-Key: YOUR_API_KEY"

# Rolling summary of a chat (numbers + text, on demand)
curl http://localhost:8765/chat/sessions/SESSION_ID/summary -H "X-API-Key: YOUR_API_KEY"

# Per-user connected accounts (secrets are never returned)
curl http://localhost:8765/users/me/credentials -H "X-API-Key: YOUR_API_KEY"

# Health check (no auth required)
curl http://localhost:8765/health
```

## Security Notes

- The server is intended for **trusted home LAN use**. Authentication is per-user
  (API keys and HttpOnly session cookies), every data path is owner-scoped, and
  external-account secrets live in a Fernet-encrypted per-user store. Plain HTTP
  still means credentials travel in cleartext on the wire: do **not** expose the
  server to the public internet without a TLS reverse proxy (Caddy/nginx).
- The embedded CalDAV endpoint (port 5232) authenticates phones with each user's
  piSynapse name/password (bcrypt htpasswd, owner-only collections). Expose it
  through the same TLS proxy, never directly.
- A full audit lives in [`docs/security-audit-2026-12-19.md`](docs/security-audit-2026-12-19.md)
  (no critical/high findings; five medium issues fixed with regression tests).
- Keep `.env` permissions locked down (`chmod 600 .env`) - it contains API and
  encryption secrets.
- Rate limiting keys on the client IP. Behind a reverse proxy, set
  `TRUST_X_FORWARDED_FOR=1` so proxy-forwarded IPs are used; leave it unset
  (default) for direct access so clients cannot spoof their IP.

---

## Current Roadmap

- [x] **Web UI** — Chat interface with sessions, memory panel, weather/calendar widgets
- [x] **Proton Mail** — Read/send via ProtonBridge SMTP/IMAP
- [x] **Voice I/O** — Whisper/Gemma4 transcription, Piper TTS, Web Speech API
- [x] **Image Upload** — Drag-drop, paste, attach images
- [x] **PWA** — Installable on mobile and desktop
- [x] **Security** — API key auth, CORS, rate limiting, trusted-host enforcement
- [x] **Local-first stores** — Notes, tasks and calendar in piSynapse's own DB (per user) with a REST API and sidebar views
- [x] **CalDAV sync** — Two-way sync engine + embedded CalDAV server for phones (DAVx5, KashCal, jtx Board); Nextcloud as an optional remote
- [x] **Context gauge** — Exact context usage per reply, threshold banner, rolling-summary visibility
- [x] **Settings v3** — Registry-driven screen, five pages, advanced folded, phone drill-down
- [x] **Liquid Glass** — L1 frost everywhere, L2 refraction on the composer (Chromium)
- [x] **Intent Classification** — LLM + embedding + keyword fallback routing
- [x] **Tool Confirmation Cards** — Destructive actions require user approval
- [x] **Tool-Call Indicators** — Real-time status pills during tool execution
- [x] **Multi-Domain Routing** — Combined toolset when request spans multiple domains
- [x] **Constrained Decoding** — LL-guidance for reliable tool-call output
- [x] **Session Titles** — Instant first-words + LLM enriched (background, toggle)
- [x] **Regenerate** — Retry last assistant reply
- [x] **Hybrid Search** — FTS5 + semantic over all sessions, offline fallback, snippets
- [x] **Multi-User Accounts** — Passwords, browser sessions, per-device keys, admin panel with approvals and review queue
- [x] **Collective Learning** — Thumbs/corrections become anonymous quorum-gated routing patterns; per-user encrypted mail/Nextcloud credentials
- [x] **Guided Onboarding** — Register/login gateway, once-shown API key ceremony, city/mail/Nextcloud steps with skip paths
- [x] **Web Search** — Keyless provider chain with fallback, untrusted-content framing, SSRF-safe fetching
- [ ] **Nextcloud Contacts** — CardDAV contact search
- [ ] **Nextcloud News** — RSS feed integration

---

## Screenshots

![Desktop UI](static/piSynapseui-1.png)
![Desktop Chat](static/piSynapseui-2.png)
![Session list with the pin and options menu](static/piSynapseui-sidebar.png)
![Context gauge](static/piSynapseui-gauge.png)
![Compose menu](static/piSynapseui-compose.png)
![Mobile](static/piSynapseui-mobile.png)

---

## Development

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python -m pytest -q          # full suite (~1300 tests, ~2 min)
ruff check .                 # lint (CI gates on this too)
```

Conventions: one item = one commit + `py_compile` + green suite; user-facing strings go through the `messages` catalog (tr/en, default EN — never hardcoded); `docs/` holds the security audit (`security-audit-2026-12-19.md`), the installer analysis (`installer-analysis.md`), the store/sync design (`local-stores-caldav-sync.md`, `calendar-sync-design.md`) and operational guides (`remote-access.md`, `backup-restore.md`).

---

## License

GNU General Public License v3.0 — see [LICENSE](LICENSE).

piSynapse is free and open-source, and the license ensures it stays that way.

---

## Contributing & Support

Issues and pull requests welcome on [GitHub](https://github.com/selfhoster-sh/piSynapse/issues).
