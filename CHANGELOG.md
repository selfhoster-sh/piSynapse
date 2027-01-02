# Changelog

All notable changes to piSynapse will be documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/). This project
uses [Semantic Versioning](https://semver.org/).

## [2.3.3] - 2027-01-02

### Fixed
- **Android v1.2.3 — context chip now toggles the new live panel.** On native local chats, tapping the context chip opens/closes the new Gallery-style live metrics panel instead of popping the old context popover above it. The panel stays closed once the user collapses it (chip still updates live), reopens on tap, and cold sessions reconstruct the panel from persisted usage numbers. Server-only mode keeps the old popover. APK: Android **v1.2.3** (versionCode 7).

## [2.3.2] - 2027-01-02

### Fixed
- **Android v1.2.2 — welcome marquee and glass mode during generation.** Native welcome chips use the same browser marquee/pointer interaction again instead of a static wrapped grid, and glass mode keeps its backdrop blur while the local model generates (the non-glass performance fallback stays). Tested on device: the welcome tracks move and the composer/sidebar keep `backdrop-filter` while `body.generating` is active.
- **Android v1.2.2 — reasoning survives reloads.** The native SSE bridge now keeps streamed/final thinking text in `chat_history.json` entries, so the collapsible think box is restored when a chat is reopened after an app restart.
- **Android v1.2.2 — native summary endpoint.** `GET /chat/sessions/{id}/summary` is served from the on-device `SessionSummaryStore` (and proxied in only-server mode), so the context popover can show the local rolling summary.

### Added
- **Gallery-style live context/metrics indicator.** The composer now shows a compact live strip during local generation: decode speed, prompt/output token counts, and a context row (`used / max (%)`) with a 75% auto-compaction tick and label (plus the same tick in the context popover). Values stream from the local engine via throttled `live_usage` bridge events (speed, TTFT/total tokens, estimated context), the context chip ring updates live, and the final exact `Conversation.getTokenCount()` usage is sent in the local `done` event (`usage` + `context`, so it also persists in `ps_ctx_map`). Server mode keeps its existing done-event gauge behavior.
- **Android v1.2.2 — Gallery-parity context compaction structure.** New `LocalContextCompaction` implements the Gallery thresholds and estimates: summarization at 75% of the context window, truncation fallback at 90% targeting 50%, token-budgeted summary output/word limits, and user-aligned history trimming. Rolling summaries now also trigger on token pressure (keeping the newest 6 messages raw), and over-90% history is trimmed before a turn. JVM tests cover the thresholds, budgets and trimming; live decoding no longer calls `getTokenCount()` mid-generation (it blocked token streaming), using prefill estimates for live updates and reading the exact count once at turn end.

## [2.3.1] - 2027-01-02

### Fixed
- **Android v1.2.1 — local answers now feel like the server model.** The v1.2.0 speed pass removed too much context: the ONNX embedding store never initialised on the phone (so Core Memories and semantic history retrieval were silently absent), history was folded into summaries after only 4 messages, output was capped at 512 tokens, sampling moved away from the server values, and the English server prompt had been reduced to a 655-char Turkish note (breaking language mirroring and tool behaviour). v1.2.1 warms the semantic model after the LLM (sequentially, avoiding the 65s cold-start contention), syncs `memory.json` into the embedding index, injects Core Memories plus relevant memory/history context into the user turn, restores a concise server-parity English system prompt (evidence standard, language rule, confirmation/uid/date/memory/untrusted rules) with per-group `ACTIVE TOOLS` guidance, keeps memory-recall questions in pure chat, and migrates config (schema v4: 4096+1024 context/output, 12-message history, 5/6 summary batch/early trigger, temperature 0.6, top-p 0.85). The `/tools/groups` seed corpus (TR/EN/general phrases) is embedded and cached in `semantic_tools.json` for semantic intent routing.
- **Android Markdown/LaTeX rendering.** Bare LaTeX commands emitted by small models without `$ … $` delimiters (`\text{...}`, `\frac{...}{...}`, `\sqrt{...}`, `\left/\right`) are cleaned outside code blocks, and the group prompt tells the model to write math in plain text. Verified at runtime that `marked` + DOMPurify are bundled and rendered (`<strong>`, lists, code blocks, tables) and that the APK's `ui.js/ui.css/app.html` match the current server static assets byte-for-byte.
- **Frontend test dependency.** Playwright dev dependency bumped 1.40.0 → 1.66.1 (`package.json` + lockfile) for GHSA-7mvr-c777-76hp. The remaining Pillow advisory (GHSA-rr9w-vmjp-9cg9, affects ≤13.0.0) has no upstream patched release yet and remains tracked.

## [2.3.0] - 2027-01-02

### Added
- **Android v1.2.0 — server safety/recovery parity in the APK.** The local only-phone loop now mirrors the server: deterministic intent routing by tool group with the `TOOL_NEEDED` hatch escalation, a confirmation gate with previews and required-parameter validation for `send_email`, note/task deletion, task completion and calendar update/delete, an on-device SQLite tool audit log with post-write verification (`verified` / fallback / `verification_failed`), local 👍/👎 feedback plus tool correction (group picker, same-group noop) persisted in local history, recovery nets (tool-leak think retry, context-overflow shrink, continuation-aware truncation, empty-after-tool finalize/fallback, abort), and `<untrusted-data>` framing for stored/external tool output. Adds a keyless on-device `web_search` tool (DuckDuckGo → Wikipedia, fixed https endpoints, output cap) and calendar update/delete with relative-date normalization.
- **Android v1.2.0 — Gallery-parity speed and APK size.** Default context budget is now 3584+512 = 4096 with a one-time migration from the old 6144 default (custom values preserved); pure chat runs schema-free with a compact 655-char system prompt and tool-group templates are built lazily; `LLM_CONV_CACHE` default is 1; thinking is explicitly disabled per request unless requested; the APK ships arm64-v8a only (~148 MB → ~54 MB).
- **Android local-first app (v1.1.1).** Native app keeps notes/tasks/events in on-device SQLite (no Nextcloud/CalDAV dependency), syncs both ways with the server via `POST /stores/sync/device`, expands recurring events locally, and exposes compact grouped tools (`notes`, `tasks`, `calendar`) to the local model. LiteRT-LM bumped to 0.21 with GPU backend + MTP speculative decoding by default (CPU fallback), versioned to 1.1.0; the Settings server section and onboarding are localized/validated for the connected server.
- **Android v1.1.1 visual/onboarding fixes.** Native welcome chips wrap statically instead of a clipped marquee, Settings headers respect the status bar safe area, onboarding permission buttons no longer wrap, model select is populated before enhancement, intermediate steps say Geri/Devam and download cancel says Durdur, and the post-onboarding automatic microphone prompt was removed (permissions are only requested when tapped).
- **Android model manager + gap fixes (v1.1.1).** Onboarding now lets you pick the local model and shows download progress, cancellation and a loading/poll state until the engine is ready; Settings → Assistant → Local model shows file/loaded/backend/error status and can download or cancel. Model changes release + re-warm the engine. LRU conversation cache (`LLM_CONV_CACHE`, default 2), local RRULE BYSETPOS support, target-specific model filenames (HF preset clears stale custom URL), and `findModel` no longer silently falls back to another model when the selected preset is missing.
- **Local stores device sync API.** `POST /stores/sync/device` gives the Android app a direct two-way sync for notes/tasks/events (LWW on canonical UTC timestamps, server-side tombstones for deletes, full snapshot response); `/stores/events` accepts `duration_minutes`.
- **MCP write tools + Connected apps UI.** MCP now also exposes `create_note`, `create_task`, `complete_task` and `create_event` (owner-scoped, argument-validated; no delete/update tools) next to the five read tools. Settings -> Connection -> Connected apps (MCP) shows the MCP URL and lists, creates (shown once) and revokes device keys; task listings include the uid needed to complete a task.
- **MCP server over Streamable HTTP + own device keys.** `POST /mcp` inside the existing app exposes the read-only data bridge (`agenda`, `search_notes`, `get_note`, `list_tasks`, `free_busy`) to any MCP client - e.g. Google AI Edge Gallery's Agent Chat on the phone - with the same API-key auth and per-user scoping as the REST stores; `Authorization: Bearer` is accepted on `/mcp` only, every tool call is logged without its content. `POST /users/me/keys` creates an additional device key (raw key returned once, stored hashed); the stdio bridge (`mcp_server.py`) now shares the same formatting and initialization logic.
- **Groq backend (opt-in).** A third LLM engine next to LiteRT and Ollama: paste a Groq API key in Settings (stored in `.env`, masked in the UI, never returned by the API), pick `groq` as the engine and a model from the live `/models` list. OpenAI-compatible payloads, bearer auth, key-aware probe, and the local backends stay the default. Empty key = the option is simply unavailable.
- **Groq quota display.** The context-gauge popover shows the provider's own counters from the response headers (requests remaining per day, tokens remaining per minute, reset hints) so free-plan caps are visible before a 429.
- **Context budget per backend.** On Groq the trimmer, the summary trigger and the gauge use the model's real context window from `/models` (131k for gpt-oss) instead of the local `LLM_NUM_CTX` serving cap, which is hidden while Groq is selected; the Groq model list shows each model's capacity.
- **Optional constrained decoding on piServe.** `constrained_decoding` (default off) enables LLGuidance-constrained tool-call arguments in the local LiteRT server; measured on Gemma 4 E2B it kept the same valid calls but added 2-4 s per new conversation with the full 24-tool schema, so it is opt-in for models that emit malformed calls.
- **Web search tool.** `web_search(query, max_results=5)` gives the assistant a real web lookup with no search account: a keyless provider chain (DuckDuckGo → Wikipedia, plus opt-in Bing) with automatic fallback and per-attempt logging, optional Brave / self-hosted SearXNG upgrades, a 5-minute in-memory cache, a per-user rate limit and a bounded token budget. Results are HTML-stripped, invisible characters removed, instruction-like patterns neutralized and framed as UNTRUSTED data (never executed); page enrichment only opens backend-produced URLs and every request/redirect hop is SSRF-checked (http/https, public addresses only). Queries that look like they carry a secret are refused, and audit/log rows scrub credential-shaped text.

### Fixed
- **Android local feedback UI fixes (v1.2.0).** `/tools/groups` keys are normalized to strings (no more `[object Object]` choices), the correction picker scrolls to center on phones so its save/cancel footer is no longer hidden behind the composer, and the complete-task confirmation shows a completion warning instead of the deletion warning.
- **Android new-chat context leak + local model latency.** Native chats sent the global flat history to every new conversation (cross-session content leak + huge prefill) — now per-session history is used. On-device tool surface reduced from 17 schemas to 7 compact action-based tools; a prefilled system+tools template conversation is cloned for new chats (first-turn TTFT 12-32 s → ~3 s on GPU, decode ~3-5 tok/s matching AI Edge Gallery). Native UI pauses welcome/marquee/aurora animations and generation-time blur (idle WebView ~126% CPU → ~6%), and suppresses Capacitor console payloads (config/history/model text no longer in logcat). Native settings rows now render string labels/descriptions instead of raw keys.
- **Rolling summary on Groq.** `summarize_conversation` still sent the Groq/OpenAI-shaped payload to the Ollama `/api/chat` URL; it now calls Groq's OpenAI-compatible endpoint with bearer auth and a 900-token cap (hidden low-effort reasoning headroom). Summary failures keep the previous summary.

## [2.2.0] - 2026-12-19

### Added
- **Local-first stores.** Notes, tasks and calendar events now live in piSynapse's own database (owner-scoped) behind the same tool interface, with a REST API for the UI (`/stores/notes`, `/stores/tasks`, `/stores/events`, range windows for the month view). Nextcloud becomes an optional remote instead of a requirement.
- **Per-user connected accounts.** Everyone can connect their own mail (Gmail/Proton) and Nextcloud account from Settings; secrets go to the encrypted per-user credential store and are never returned.
- **Context-usage gauge.** Ring chip with the exact prompt usage of the last turn, a detail popover (used/free/reply reserve/model context + on-demand rolling summary), a heads-up banner at 70/75%, a summary divider in the transcript, a sidebar summary badge and `GET /chat/sessions/{id}/summary`.
- **Thinking control.** The 5-level effort picker (minimal..xhigh) is back with an explicit off switch; per-level thinking budgets verified on litert-lm 0.20.1.
- **Richer sidebar.** Month calendar with event dots and manual event creation, notes/tasks/calendar views with inline editing, task sections (in progress / completed), labelled feature rows and a collapsed icon rail on desktop.
- **Compose sheet.** The `+` button opens a sheet on phones and an anchored popover on desktop (Photos, camera where capture really works, Thinking).
- **Shorter onboarding (web).** Four steps: account (sign-in/register tabs with inline validation and the server address to copy), key ceremony, optional connections (city/mail/Nextcloud), tour.
- **Settings v3.** Five pages instead of seven, rare server keys folded behind one "Advanced settings" expander, a phone drill-down list and a thin themed scrollbar.
- **Chat polish.** Jump-to-latest button, day dividers, minimal view by default, unboxed assistant replies (only user messages keep a bubble), swipe-down to dismiss the phone sheet.
- **Liquid Glass L1 + L2.** Specular frost for glass mode plus real SVG displacement refraction on the composer (Chromium/Android WebView; other engines keep the frost).
- **Accurate piServe prompt tokens.** Counting includes tool-call arguments and tool_response blocks (a 1040-char tool result now counts ~698 tokens instead of 4).
- **Token-pressure-aware rolling summary.** Exact usage drives the summary trigger, keeping the recent messages verbatim.
- **LLM reliability nets (stream + non-stream parity).** Information-preserving overflow recovery (head+tail compaction, JSON-aware), continuation-aware truncation retry, think-mode retry on any round, litert-lm >= 0.20 tool_response wrapping and real truncation detection, poisoned-conversation eviction.
- **piServe performance.** Engine warm-up, speculative decoding (MTP) via the current API and a 4096-token default context - about 1.6x faster on the Pi - plus prompt trims.
- **CalDAV sync engine.** Two-way sync of calendar events and tasks with an optional remote
  (per-user account, pull/push/delete, conflicts keep both versions, jittered background loop,
  and a Settings row with "Şimdi senkronize et" plus last-sync status).
- **Embedded CalDAV server.** A lightweight built-in CalDAV server (Radicale) lets phones
  (DAVx5, KashCal, jtx Board, iOS Calendar) sync with the piSynapse account: htpasswd from the
  users table, owner-only rights, a default calendar per user, notes published as `VJOURNAL`.
- **Near-instant sync + live UI.** A 5-second watcher (with debounce) bridges local stores and
  the embedded server, and an SSE stream (`/stores/stream`) refreshes open views and widgets
  without a reload.
- **Installer v2.** Timestamped install log, resumable state file (`--resume`/`--no-resume`,
  automatic in `--yes`), CalDAV runtime keys and directories, and an installer analysis
  (`docs/installer-analysis.md`).
- **Security audit 2026-12-19** (`docs/security-audit-2026-12-19.md`): every source file read,
  five S2 findings fixed with regression tests (cross-user import write, IMAP command injection,
  SSRF via user URL, unbounded RRULE expansion, first-admin race), plus adversarial model tests.

### Changed
- The UI was rebuilt on Material 3 Expressive foundations (semantic color roles,
  shape/type/motion token scales) with a Liquid Glass mode on top.
- One true-black dark scheme: light mode removed and the AMOLED/dark split merged (legacy stored preferences migrate automatically).
- Every user points at their own services; there is no global Nextcloud in the settings UI.
- After tool results the model is reminded to continue the same answer (prompt rule + in-turn note) instead of restarting.

### Security
- Every low-severity audit item (S3) hardened: strict CSP with cookie-only web auth, bounded log previews, token budget on all chat paths, owner-scoped cache-map helpers, piServe body cap/token auth/constant-time compare, systemd sandboxing, minimal anonymous `/health`, login lockout with constant-time user check, streamed uploads, 404 for foreign session deletes and registration closed by default.

### Fixed
- Glass think control looked permanently pressed (stacked backdrop filters), row menus closed and reopened instead of toggling, the mobile sheet footer sat under the browser bar, the calendar range query rejected UTC `Z` bounds, the event dot hid under today's circle, store action icons were off-center, and other field reports.

### Removed
- Light theme, the sidebar compact toggle, the minimal-view toggle, per-message timestamps and the old paperclip attach button (superseded by the `+` sheet).

## [2.1.0] - 2026-11-16

### Added
- Audit observability: readable, tunable audit dashboard (flywheel pack A), archive-integrity checks (B), failure-digest clustering (C).
- Installer owner provisioning: creates the first admin, bootstrap gates on fresh DB; backend switching pre-flight gate, daemon start offer (systemd start, 409 + start_backend flow) and settings refresh on switch.
- CI hardening: pinned lock + Python 3.11/3.12 matrix + pip-audit; ruff clean.

### Security
- Identity-gated Nextcloud caches: cross-user leak closed (incl. the reopened 2026-09-27 hole); shared-Nextcloud access admin-only.
- `/chat` hardening: `save_message` ownership guard, 404 for foreign sessions on `/chat/stream`, owner-scope `/chat/abort`, admin-gated `/reload-corpus`.
- Leaked-call bypass closed for both engines; `/debug` beacon body size-gated before auth; TPM token budget + one-turn-per-session.
- XSS: `esc()` was a no-op — HTML escaping restored (168 sinks).
- Installer: `.env` written atomically at 0600 (no world-readable window); systemd units piped via `sudo tee` (no predictable /tmp, CWE-377).

### Fixed
- Embedding reliability: circuit breaker + HF download timeout + hard load timeout bound hung downloads; **persistent cache** (`FASTEMBED_CACHE_DIR`, default `~/.cache/fastembed`) so the model survives reboots, and **HF Xet downloads disabled** (the Xet path was the actual hang); test embeddings are deterministic BOW vectors (no weight downloads).
- Test time-bomb: the flywheel fixed seed is now relative (suite green again: **1016 passed**).
- Sync: origin column + true last-write-wins + canonical timestamps; DB lock discipline — every commit holds the write lock.
- LLM: hard timeout on intent/classification calls; non-stream tool-loop parity (`allowed_names` empty set); `gen_retry` resets both accumulators (no retry duplication).
- `update_session_summary` rowcount on Python 3.12; SW version bump + `/static` Cache-Control hygiene; calendar widget binds the caller's NC context; post-refresh login accepts a valid session cookie.
- Installer robustness pack: model pre-download retries + the cause surfaced, pre-flight resource checks.
- SSE keepalive comments on idle gaps (tunnel-tolerant streams); Playwright e2e boots self-contained — never the live database.

### Docs
- `NOTES.md` development journal restored in git (sanitized) after the undocumented 2026-10-25 history rewrite; **history-rewrite rule** adopted (any rewrite requires a prior dated journal entry).
- Independent review 2026-10-25 (R1–R10, priorities) and the 2026-10-08 deep analysis (~200 findings, 6 reports) under `docs/`.

## [2.0.0] - 2026-09-09

### Added
- Browser sessions: `POST /users/session` (password login → HttpOnly session cookie, zero key material returned), `POST /users/logout`, 30-day sliding expiry, password change revokes other sessions; middleware accepts cookie or API key (explicit header wins); `SESSION_COOKIE_SECURE` flag for HTTPS setups.
- Collective learning: feedback writes are owner-scoped; `textnorm` signature normalization (contact PII → placeholders, idempotent); `feedback_votes` quorum tallies with reputation weighting; contradiction freeze into admin review; `users.is_approved` gate with admin approve/unapprove; `pattern_approvals` + admin review queue endpoints; global Proton/Gmail model documented (one Bridge, many paid accounts).
- Per-user services: Fernet-encrypted `user_credentials` store (`MAIL_CREDS_KEY`), own-only credential endpoints; mail resolves personal → shared (admin) → clear error; Nextcloud factories prefer per-call credentials via context.
- Guided onboarding v2 (web): gateway (sign in / register), key ceremony (copy/download-gated continue), city/mail/Nextcloud steps with skip paths and consequence notes, tour with tool groups + technical details; login path skips to app; overlay gains password login; logout revokes server-side.
- Settings v2: sidebar layout with role-adaptive pages, Dark/Light/AMOLED themes, live search, dirty tracking, role-aware save, read-only mode for non-admins, admin user management (approve/revoke/delete) + review queue UI.
- Clean URLs: app served from `/static/` (history state, refresh-safe); regression tests prove no directory listing.
- Reserved display names (`admin` etc. → 409); legacy `.env` key resolves on `/users/me` pre-bootstrap.
- Installer: no personal questions anymore (name/city/mail/Nextcloud live in browser onboarding); generates `MAIL_CREDS_KEY`; `SESSION_COOKIE_SECURE` default off; sandbox-verified fresh installs.
- Multi-user identity: `users` table, `POST /users/register` (first user becomes admin, `REGISTRATION_OPEN` toggle), key rotation, `/users/me`, admin user listing. API keys stored hashed, returned once; auth resolves per-key with admin state.
- Professional accounts: bcrypt password login with per-device keys (list/revoke), password set/change, admin user deletion with full data wipe, runtime registration toggle in settings, role-split settings visibility (admins full, others personal-only).
- Multi-user isolation hardening: per-user rate-limit buckets (with env-tunable rpm); `user_id` scoping on session maps, audit log, resume anchoring and the litert cache key; session invisibility enforced both directions; registration toggle, rpm and audit keys added to template/preserve lists.
- Multi-user personal settings: `user_settings` store with user→global→default precedence; `GET/PUT /config/my-settings` for personal keys; system `PATCH /config/settings` is admin-only now; per-request city/language personalization in prompts; one-time `.env`→admin migration.
- Browser sign-in: onboarding register-or-key step with validation, standalone login overlay (boot gate, logout, 401 rerouting), settings user row.

### Security
- Per-user isolation: summary boundary/updates, session upserts, semantic search supplement, retrieval candidates, and history/FTS clearing are now scoped by `user_id`, so a colliding `session_id` can no longer leak or clobber another user's data.
- Sidebar titles no longer carry emails/URLs verbatim (masked as `[e-posta]`/`[link]`); migration DDL identifiers are quoted and metacharacters rejected.
- Trust hardening: `TRUSTED_HOSTS=*` no longer disables Host checking; `CORS_ORIGINS=*` fails fast; health/static paths share a lenient rate-limit bucket instead of none; legacy `?k=` URL auth removed; `/debug` bodies redacted and debug-level only; settings GET masks secrets; uploads gated by type+magic with audio suffix allowlist; DB files permission-swept every startup.

### Fixed
- Single source of truth for config: `EMBED_MODEL` canonicalized to mpnet-base-v2 everywhere (mismatched defaults silently zeroed similarity scores); new startup warning on embedding dimension drift. NOTE: installs without an explicit `EMBED_MODEL` key that stored MiniLM (384-dim) vectors will see empty retrieval until `reembed_all.py` runs — the startup warning says so.
- Settings schema: added `SUMMARY_EARLY_TRIGGER` and the STT `browser` option; `CONFLICT_COSINE` now read live and preserved across installer reruns (with `PISERVE_ADMIN_TOKEN`, `AUDIT_EXPORT_DIR`).
- `UI_LANGUAGE` default unified to English across schema, template, and example env (live `.env` untouched); loop-guard tests assert the live localized fallback instead of a frozen string; `DEFAULT_USER` can no longer be empty; malformed `MEDIA_MAX_MB` falls back to 100 instead of 500.
- Write integrity: cursor-`lastrowid` instead of shared-connection `last_insert_rowid()`; FTS inserts best-effort; lock-busy commits retried; grouped writes serialized per event loop; import `client_key` uniqueness enforced with legacy dedupe; title enrichment retries fast second turns without overwriting.
- Rolling summary: folds are now bounded (30 messages oldest-first, 500 chars each) with progressive boundary; delete/retention paths repair dangling boundaries and cascade feedback/audits; concurrent folds cannot regress the summary (conditional write, loser refolds next turn).
- Chat parity: non-stream path now arms the tool hint, escalates, and honors chip fast-path exactly like streaming (shared helpers); mailbox search fixed; listings numbered; LiteRT keeps tool names; indexless deltas accumulate; trim keeps tool triples atomic; broken tool JSON no longer collides on `{}`; "Durdur" stops background tools with a terminal event; group tool lists derive from `TOOL_GROUPS`; calendar/task/note outputs sanitized; RRULE allowlisted; email addresses validated; verification failures visible; retrieval dedupes verbatim overlap; CalDAV reads and reload drain bounded; one shared weather format.
- Hardening & ops: no wildcard trust bypass; exempt paths rate-limited; no URL-key auth; redacted debug; masked settings secrets; upload type/magic gates; audio suffix allowlist; repo-anchored paths; DB permission sweep; installer log rotation; pinned lockfile; degraded boot with DB health signal; automatic owner-only DB backups (keep 7) + restore guide; audit-CSV retention; paged history export.
- Installer: batch mode works end-to-end; atomic voice downloads; rerun-honest env handling; TTS skip honesty; pre-flight resource checks with optional model pre-download; download retries.

### Security
- Backup archives under `backups/` are now created/readable as mode 600 (they embed secrets); existing archives re-chmodded.

### Fixed
- `generate_rake_title(max_words=...)` is now honored as a cap on the 4-word take (was silently ignored).
- Docs: tool count 27→23 with the real group breakdown; weather backend corrected to Open-Meteo+Nominatim; router tree lists `routers/tools.py` and the UI split; intent token budget corrected; manual setup documents the mandatory API_KEY generation step; `/reload-corpus` docstring references real feeder flags.
- Installer no longer suggests viewing the API key via shell history (`cat .env | grep API_KEY`).

### Removed
- Dead code: `prompt.clear_{email,notes,tasks,calendar}_context` wrappers, `tools.CONFIRM_REQUIRED` re-export, `title.generate_title_first4` alias, `main._SessionRateLimiter` no-op subclass; 0-byte ghost DBs `pisynapse.db` / `piSynapse.db` deleted.

## [1.8.0] - 2026-08-30

### Added — 2026-08-30 review cycle
- **Tool auditing:** ID-based backend verification for create tools (`f0dad30`), correction `expected_group` (Option A, `1ff833b`), `audit_id` in the SSE tool-`end` event + "yanlıştı" marking UI (`b487416`), group taxonomy endpoint `GET /tools/groups` (`32225b9`).
- **Settings (Faz B):** Appearance row renders synchronously from localStorage (offline-safe, stays up on the fetch-error path); backend sections render after `/config/settings`; `Diğer` junk drawer removed, `UI_LANGUAGE`→`Genel`, `LLM_BACKEND`+`LLM_MODEL`→`Model & Motor`; desktop chip rail with click-to-scroll + rAF scrollspy (`#settings-chips`, fine pointers only, mobile hidden) (`26c3b73`).
- **Markdown (Faz C):** GitHub-style tables — hairline rows, sticky filled header, visible zebra, content-driven width (`5af69cc`).
- **Glass visuals (Faz C):** send button becomes a specular breathing glass orb — stop-state stays red, `backdrop-filter` dropped for scroll safety (`dfb9cf4`); scroll-time blur relief — pinned chrome (topbar/input/sidebar) drops backdrop-filter while `#messages`/`#session-list` scroll and restores after rest (15.4→17.7 fps desktop, 56.4→61.3 fps mobile) (`d7649a4`).
- **UI polish:** base type size 16px + real `--text1` highlight (`17f3476`); memory chips single palette + importance warning token (`f8a9ea8`); input-bar shadow column-aligned and uniform (`397ab05`, `1d8752e`); tool-status pills aligned to the centered message column (`371a5e0`); collision-aware group-picker (anchors to mark-btn, viewport clamp+flip, capped height; coarse-pointer full-width sheet) (`5ba44bc`); stronger fade-over-input + subtler list edge dissolves (`e91c8e2`).
- **UI fixes:** in-place session-list patching (no rebuild/scroll jump) + `no-store` delivery headers (`286ddeb`); network-first navigations so stale HTML can't be served (`2bb970f`); chat-list flicker stop on silent refresh (`b873c63`, `9b82fe5`); sess-item invisible-after-boot regression (`bb30e34`); search-toggle discarded-fragment fix (`1537e78`); sidebar row hover/press + search-icon centering (`4d824a2`).
- **Tests:** Playwright e2e infra for the tool-marking flow (`1554f2a`).

### Security hardening (audit-driven, fail-closed)
- `API_KEY` now defaults **fail-closed**: no key configured → protected routes return `503` instead of running open (`main.py`).
- Tool-parameter logging masks passwords/tokens/secrets (`tools/dispatcher.py`).
- Hardening response headers: `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, conditional `HSTS`.

### Robustness
- Embedding backfill moved to its own SQLite connection (was committing the caller's in-flight transaction on the shared connection).
- `save_message`/`clear_history`/`delete_*` commits now retry on locked/busy.
- Background warmup tasks are tracked and cancelled during shutdown.
- `.env` settings persistence runs on a worker thread (was `flock` on the event loop).

## [1.7.2] - 2026-08-29

### Fixed (tool-calling fine-tune, eval 380 → mixed-domain)
- "remind + time" routes to **calendar** (deterministic `reminder_group`), memory otherwise; combined domain keeps combined toolset (`1ae59eb`, `e5e3ec5`).
- Model is nudged to continue with the mutation after a lookup-only round; pure reads untouched (`a16535a`).
- Streaming rejects hallucinated confirm-gated tools (`cf8b9aa`, `3a42266`).
- P0–P2 tool & intent comprehensive fixes (`8b790b9`).
- Detailed release notes archived under `_old/release_notes/` (dev-internal).

## [1.7.1] - 2026-08-27

### Fixed (hardening, 17 fixes — parallel audit, no false positives, each 1 commit + 365 passed)
- **Security:** HEAD/OPTIONS auth bypass (`main.py:383`), Body-Size `Content-Length` missing bypass (`main.py:425` → 411), stored XSS `onclick` (`static/index.html:2940,2289` → data-* delegation), API key URL leak `/debug?k=` (`main.py:389` → body `_k`).
- **Logic:** duplicate-create race `llm/chat.py:280` per-call + cap 1, hallucinated tool `allowed_names` (`llm/chat.py:280`), `title.py:147` Ollama crash + hardcoded model, `retrieval.py:17` threshold/window, prompt injection `prompt.py:184` delimiters + Rule 15.
- **Consistency:** upload 4MB→100MB (`main.py:425`), trusted host empty bypass (`main.py:366`), `/sync` session_id validator (`routers/chat.py:547`), LIKE `safe_q` escape (`db.py:798`), `UI_LANGUAGE` sync (`config.py:374`), `.env` TOCTOU lock (`routers/config.py:148`).
- **Robustness/a11y:** calendar cache lock (`calendar_ops.py:22`), payload orphan trailing `tool_calls` (`llm/payload.py:184`), theme-swatch `role=button` + search/msg `aria-label` + modal `Esc` (`static/index.html:1563`).

## [1.7.0] - 2026-08-27

This cycle ships session UX (titles, retry, search) and hardens cross-cutting concerns:

### Added
- **Hybrid session titles (RAKE instant + LLM enriched):** first user message gets a <1ms RAKE title (`title.py`), then a background `httpx` LLM call replaces it with a 2-5 word topic title (dual-backend `litert`/`ollama`, 15 tokens, temp 0.1). Toggle `LLM_TITLE_ENRICHMENT` in Settings → Chat.
- **Regenerate button (ChatGPT-style):** `DELETE /chat/messages/last/{session_id}` + `delete_last_assistant` + dedup in `save_message`; frontend reuses `sendMsg()` (no duplicate SSE loop), `.bubble` fix, SW `v23→v28`.
- **FTS5 session search:** `conversations_fts` (`unicode61 remove_diacritics 2`, external-content), `search_sessions` with `snippet` + `LIKE` fallback, `GET /chat/search?q=`; frontend debounced 150ms single-layer (was 300ms dual-layer flicker) with `X-API-Key` and `AbortController 800ms` offline fallback.
- **Hybrid search (FTS5 + semantic):** `conversations.embedding` (`BLOB`, migration 6th, 353 backfilled), `save_message` embeds on write, `search_sessions` merges FTS (`AND` first, `OR` fallback) + semantic (`cosine≥0.50`, 200 recent, top 10) — cross-language `temperature`→`sıcaklık`, paraphrase tolerant, 90ms.
- **Offline search:** `navigator.onLine` fast-path + `online`/`offline` event listeners re-run search on transition; clear restores full list (no stale filter).
- **Snippet UI:** `renderSessions` shows FTS `<b>` snippet (11px, ellipsis) via `snippetMap`.

### Fixed
- **Search API path** `API+'/search'` → `API+'/chat/search'` (404 → 200; logs `GET /search 404`).
- **Search precision:** `OR` (18 hits for `omlet`) → `AND` first (1 hit), semantic threshold `0.35→0.50`, single-word disables semantic (was `teşekkürler` 0.637 false positive).
- **Title:** `requests` (sync, 15s loop block) → `httpx.AsyncClient` + `LITERT_URL`→`LITERT_BASE_URL` fix.
- **FTS rebuild:** every startup O(N) → conditional (detect `unicode61` via `sqlite_master`, drift `COUNT(*)`).
- **Config:** missing `LLM_TITLE_ENRICHMENT` module var + `sync_config` entry (always returned default).
- **CORS:** `allow_headers=["*"]` + credentials violates Fetch spec → explicit `["X-API-Key","Content-Type","X-Request-ID","Authorization"]`.
- **`_enrich_title` race:** `get_history(limit=3)` → `COUNT(*) ==2` (true total).
- **`NEXTCLOUD_TIMEOUT` 30→10** (fast fail; widget 17s→1.7s after `docker start redis`).
- **Search UI:** `s.id`→`s.session_id`, `e.dataset.sid`, `.bubble` vs `.msg-content`, `appendChild` before `attachMsgActions`, clear restores full list.

### Changed
- Search debounce 300→150ms, single-layer (no flicker, no kopukluk).
- SW cache `v23→v32`.

### Tests
- Suite 341→365 passing (`test_retry.py` 7, `test_title.py` 17).

## [1.6.0] - 2026-08-26

This cycle hardens tool-calling against small-model failure modes end-to-end:
detail-asking moved from static prompt rules to context-aware backend guards,
hallucinated/unoffered tools are rejected with guidance instead of executed,
duplicate creates became structurally impossible, and a new intent audit log
turns routing uncertainty into reviewable data. piServe enables constrained
decoding for tool-bearing turns. Test suite grows from 329 to 337 passing.

### Added
- **Intent audit log** (`intent_audit_log`): thin-margin and keyword-fallback
  classifications recorded (message/group/sim/margin/source) with 30-day
  retention, daily purge wired into the existing rollup loop; weekly review
  SQL shipped in NOTES
- **Escalation hardening**: bare-tool-name blurts join the TOOL_NEEDED marker
  as hatch triggers; group-scoped toolset selection on escalation; early
  abort of pure-chat rounds
- Hallucinated non-offered tools rejected with a guidance result instead of
  executing (observed in the field: create_task during a calendar turn wrote junk tasks)
- Creates/send_email capped at ONE identical execution per turn (duplicate
  'Yarın için görev' ×2 class)
- Chip-origin requests force clarify on create/send regardless of supplied
  params; decline replies ('yok / sadece oluştur') save title-only notes
- Deterministic instant chip clarify (LLM call skipped — model cost ~0 ms; see Perf for end-to-end wall time)

### Fixed
- **SSE relay swallowed all events after the first gen_retry** — escalated
  and retried rounds looked like empty replies to users
- **Task parser read fields from the VCALENDAR wrapper instead of the VTODO
  child** — every task displayed as 'Untitled', poisoning delete/complete
  flows
- Identical-execution counter incremented post-loop, letting two identical
  creates inside one response bypass the cap (single-shot cap landed earlier
  this cycle; this bypass was a flaw in its first implementation)
- Language mirroring recency bias: guard strings embed the user's original
  words as an anchor (TR stays TR on ollama-class backends)
- LiteRT server-side doubled-brace parse failures recovered from the error
  payload instead of failing the turn
- Boundary-safe ambiguous keywords ('kar' ⊂ 'çıkar'/'kart'; bare 'not' vs EN
  negation)
- complete_task card popped for delete requests (verb mapping pinned)

### Changed
- **UI_LANGUAGE default en** for fresh installs (existing settings untouched)
- Prompt: enumerated ask-if-missing instructions removed — dispatcher guards
  carry asking duty contextually (A/B verified identical outcomes);
  destructive tools pop confirmation cards directly, no textual 'are you
  sure'
- Verb-first notes corpus seeds (embedding sim 0.45→0.53 on mixed sentences)
- piServe passes ConstrainedDecodingConfig (LL_GUIDANCE) for tool-bearing
  conversations; tool results fed back in the template's structured
  tool_response form

### Perf
- Welcome-chip clarify wall time 15–40 s → ~2.4 s end-to-end (deterministic
  path, LLM skipped)

### Docs / Experiments
- FC Restructure Roadmap (8 items; 7 closed this cycle) + open verification
  register
- Benchmarks: constrained decoding ≈0 % overhead (ADOPTED); MiniLM vs E5-large
  intent comparison (E5 margins collapse — staying on MiniLM); operational
  rule for docker stop/start dependency restarts

## [1.5.0] - 2026-08-23

This cycle ships a backend-driven tool-call indicator, an intent-misroute
safety net for small models, and a full ambient-UI campaign. The SSE stream
schema gains two additive event types (`tool`, `gen_retry`); old clients
ignore them gracefully, so nothing breaks. Test suite grows from 302 to 329
passing tests.

### Added

- **Tool-call indicator**: the stream loop emits structured `tool`
  (start/end/refused, with attempt n/max against the identical-call cap) and
  `gen_retry` (overflow / empty / tool_leak / tools_escalated) events around
  every tool execution. The frontend renders a status pill directly above
  the typing dots — visible before streaming starts AND mid-stream for
  multi-tool chains, localized tr/en for all tools, WCAG-AA contrast in
  every theme including glass mode, dots dim while a tool runs, and the
  pill disappears the instant reasoning or reply tokens arrive.
- **Tool-escalation escape hatch**: intent routing stays fast, but pure-chat
  turns now carry a system note teaching a literal `TOOL_NEEDED` escape
  verb. When the model leaks function-call syntax or emits the marker, the
  round is cut mid-stream and redone once with the smallest sufficient
  toolset — group inferred from the leaked tool's name, else keyword
  heuristics on the user message, else the combined set. Escalated
  time-to-first-token drops from ~49s to ~13s whenever the domain is
  inferable; terminal text-only modes can never re-arm it. Verified
  identical on both the LiteRT and Ollama wire formats.
- **Ambient aurora campaign**: always-present color field with true
  freeze/resume (animations pause instead of detaching — no frame jump
  between replies), four drifting blobs, subtle playback speed-up while
  generating, faint idle washes so idle is never empty black,
  `prefers-reduced-motion` support, pure-black OLED default plus frosted
  glass-mode refinements.
- **Welcome chip lanes**: dual counter-scrolling marquee tracks with drag +
  fling physics (velocity inheritance, exponential decay, auto-resume),
  randomized anti-clump layout on every render, and taps that send directly
  — on desktop and mobile alike.
- Streaming caret, scroll edge-fade, silent sidebar refresh, per-message
  copy/TTS actions row.
- Permanent `Tool call:` INFO logging (params truncated) for diagnosing
  small-model tool behavior in production.

### Fixed

- **Float positions from LiteRT FC JSON** (`note_id: 1.0`) were rejected by
  the strict list-position parser, so reads/updates/deletes failed with
  "not found" even though the session listing was current. Integral floats
  and float-valued strings now resolve; fractional values are still
  rejected (regression-tested).
- **Desktop chip clicks never reached the chips**: pointer capture
  retargeted native clicks to the track element, so pressing a chip merely
  paused the marquee. Taps are now resolved manually at pointer-up;
  keyboard activation keeps working.
- Memory hygiene root cause: meta-requests ("remember to save this later")
  are no longer stored as user facts; additional leak variants (mangled
  delimiter tags, JSON tool_calls echoes) are stripped from streamed text.
- WCAG AA sweep: the pill done-state dimmed to 3.29:1 contrast (fail) and
  was restyled to 14.34:1; glass-mode pill backdrop hardened to ≥4.63:1
  worst-case; sidebar text3 contrast corrected.

### Changed

- Tool descriptions tightened −11% prompt tokens (combined set 2707→2411,
  notes group 728→671) without losing semantics: numbered-position
  protocol, confirmation warnings, enums, ranges and ISO examples intact.
- Service worker cache bumped to `pisynapse-v21`.

### Docs

- NOTES.md development journal rebuilt and tracked in git: file-purpose
  notice, verify-before-trust currency rules (strike through with a dated
  reason instead of deleting), Future Plan verified row-by-row against the
  code.

## [1.4.0] - 2026-08-22

This cycle hardens conversation integrity against small-model quirks: leaked
tool-call fragments no longer poison saved history or summaries, tool-call
repeat loops end in a real answer instead of an empty reply, and switching
between the LiteRT and Ollama backends keeps the configured model id in sync.
Test suite grows from 275 to 302 passing tests (+2 documented xfails).

### Added

- **Backend switch with model auto-mapping**: `LLM_BACKEND` is now selectable
  from the Settings UI (previously protected/edit-only). Switching engines
  validates `LLM_MODEL` against the NEW daemon's registry and, when the request
  does not pick a model explicitly, auto-maps separator variants (LiteRT
  `gemma4-e2b` ↔ Ollama `gemma4:e2b`). Previously a backend switch left the
  old id in place and every LLM call failed against the new daemon.
- `get_llm_model_options(backend=...)` override so model listings can target a
  daemon other than the currently running one.
- Loop-guard test suites for both execution paths plus an intent-pipeline
  suite covering the embedding layer, keyword heuristics and the LLM fallback
  on both backends.
- **Instance-level assistant language (`UI_LANGUAGE`)**: backend-generated
  user-facing strings (empty-reply fallback, engine error messages) are
  localized via a new `messages.py` catalog driven by a Settings option
  (`tr`/`en`, applied live without restart). History entries are therefore
  written in the instance owner's language, and the web UI adopts the same
  language by default when the visitor hasn't explicitly chosen one.
  Model-facing prompts stay English by design — small models follow English
  instructions best and users never see them; intent keyword heuristics
  remain intentionally multilingual detection data.
- **Per-message actions row**: assistant replies get copy-message and
  listen-to-TTS buttons side by side under the bubble — visible in every
  theme including the minimal chat view, where the old placement inside the
  hidden meta row made the TTS button vanish. Copy uses the async clipboard
  API with an `execCommand` fallback and shows localized copied feedback;
  service-worker cache bumped so clients pick up the new UI.

### Changed

- Minimal chat view: slightly more vertical breathing room between messages
  (24px → 34px).
- Direct Ollama calls that bypass the shared payload builder (intent LLM
  fallback, media STT transcription, model warmup) now send `think: false`
  explicitly — thinking-capable models otherwise burn their tiny
  `num_predict` budget on hidden reasoning before emitting any content.

- **Summary poisoning defense (3 layers)**: the running-summary prompt now
  instructs the summarizer to ignore tool-call artifacts, never invent details,
  prefer newer information on contradictions, and compress to ~3–5 sentences;
  the transcript fed to the summarizer is sanitized input-side (assistant
  messages stripped of leak fragments, fully-leaked lines dropped); the stored
  output passes through `strip_tool_leaks()`. Empty transcripts skip the LLM
  call entirely and keep the previous summary.
- Anti-loop guard constants (`finalize nudge`, fallback message, identical-
  execution cap) live in `llm/utils.py` and are shared by both chat paths.

### Fixed

- **History self-poisoning**: assistant replies containing leaked tool-call
  syntax (`<|tool_call|>` tags, bare `call:name{{}}` residues) were persisted
  verbatim and re-entered later prompts, triggering repeat loops and blank
  answers. Replies are now sanitized with `strip_tool_leaks()` before
  persisting on all save paths (stream completion/fallback and non-stream);
  replies that are entirely leak are not saved at all. A one-time database
  sweep removed previously poisoned rows.
- **Tool-call repeat loops** (streaming and non-streaming): when the model
  re-emits an already-executed tool call without producing any answer text,
  the loop now forces one text-only finalize round (a system nudge is appended
  and tools are disabled) instead of yielding an empty reply; if that round
  still produces nothing, a friendly retry prompt is returned instead of
  silence.
- **Identical-execution cap**: the exact same tool signature (name + sorted
  arguments) runs at most twice per request; further repeats are refused to
  the model via its tool-result channel while distinct calls in the same batch
  still execute — protecting side-effectful tools from runaway duplicates.
- `strip_tool_leaks()` whitespace collapsing no longer mangles fenced code
  blocks (collapsing now applies only outside ``` fences).
- Leak-recovery regex handles the doubled-brace `call:name{{}}` variant seen
  in saved history.
- **Ollama think-mode streaming was invisible**: Ollama ≥0.9 streams
  reasoning as `message.thinking`, but both chat paths only read the older
  `reasoning_content` alias, so the frontend never rendered the think flow
  on the Ollama backend. Both field names are now accepted (live-verified:
  reasoning deltas stream to the UI).
- **Intent classification on Ollama returned empty and slow**: without an
  explicit `think: false` the model spent its whole 20-token budget on
  hidden thinking (~45 s on CPU) and answered `raw=''`, always falling back
  to the `question` default. Classification now answers promptly with real
  content.
- Chat-path unit tests no longer touch the real SQLite database (fresh
  checkouts lack the schema), and a session-finish safety net closes any
  leaked connection so CI runs can no longer hang at interpreter exit with
  a non-daemon aiosqlite worker thread.
- The two remaining leak-variant blind spots (previously pinned as xfail)
  now sanitize correctly: mangled `<tool|call>` delimiter tags are consumed
  entirely, and standalone JSON echoes of tool_calls objects are removed at
  save time — strictly line-exact and known-tool-names-only, so legitimate
  JSON inside prose is never touched (regression-tested).

### Tests

- Suite expanded from 275 to 308 passing tests (zero xfails — both
  previously documented leak-variant limitations are fixed): history-hygiene
  variants with real save-path integration, summary hygiene, streaming and
  non-streaming loop-guard scenarios, Ollama think-stream parsing (stream and
  non-stream), intent classification across backends, settings backend-switch
  mapping, plus over-stripping regression tests; `ruff check` clean.

## [1.3.0] - 2026-08-22

This release hardens the whole stack after two independent audits: five
critical security fixes, a position-based tool-call architecture that removes
raw IDs from the model's view, full Ollama ↔ LiteRT backend parity for token
limits / retries / truncation signals, a mobile-ready API surface, and a
large frontend polish wave (touch-friendly hover handling, a monochrome
"Siyah" theme, an OLED black switch, a stop button for streaming replies and
a minimal chat view). Test suite grows from 242 to 275 passing tests.

### Added

- **Stop button for streaming replies** (`POST /chat/abort/{session_id}` +
  UI): the send button turns into a red stop control during an active SSE
  stream; aborting keeps the partial answer, updates the sidebar session
  name and shows a localized "stopped" notice instead of an empty-reply
  warning.
- **Chat API surface expansion**: documented OpenAPI contract for the chat
  endpoints, full session CRUD (create/rename/delete), multipart file
  upload, a `/sync` endpoint and rate-limit headers.
- **Backup/export endpoint** (`GET /chat/export`) and **memory pagination**
  (`limit`/`offset` on memory listing).
- **Per-session rate limiting** in addition to the existing per-IP limiter.
- **piServe admin protection**: `/v1/admin/config` and `/v1/admin/reload`
  require an `X-Admin-Token` header when `PISERVE_ADMIN_TOKEN` is set;
  loopback-only access remains the fallback when it is unset. Admin reload
  can also be triggered via SIGHUP.
- **Monochrome "Siyah" accent theme**: near-white accent on deeper-than-
  default dark surfaces; every accent-driven gradient (including the glass
  aurora) automatically turns into a faint white wash. Send/Save buttons get
  dark ink on solid fills while keeping white icons on glass-mode's
  translucent fills.
- **OLED black background switch** in the appearance settings: pure-black
  background/surface palette that composes with any accent theme; persisted
  separately from the theme choice.
- **Minimal view mode** ("Sade Görünüm") under advanced settings: hides the
  sender name and timestamp above every message for a cleaner chat.
- **Touch feedback parity**: all `:hover` rules are gated behind
  `@media (hover:hover)` so mobile no longer suffers sticky highlights;
  the logo glow gets an `:active` counterpart on touch devices.

### Changed

- **Position-based tool access (architecture)**: notes, tasks and calendar
  listings no longer leak database IDs/UIDs to the model. Tools now accept
  positional references (`_resolve_position`), ID lines are stripped from
  listings, and prompts/tool descriptions were rewritten accordingly. This
  removes the whole class of wrong-record edits caused by stale or truncated
  IDs.
- **Backend parity fixes (Ollama ↔ LiteRT)**:
  - Ollama payloads now honor `LLM_MAX_OUTPUT_TOKENS` via `num_predict`
    (previously silently ignored in main chat).
  - Think-mode retry on leaked tool calls works identically on both backends,
    is conditional on an actual leak (legit plain answers no longer pay an
    extra call), forwards `reasoning_effort` and preserves the tool group.
  - Ollama NDJSON error lines are raised instead of being swallowed as empty
    responses.
- **piServe model validation**: requests naming an unknown model return
  HTTP 409 with `allowed_models`; an empty/missing model silently falls back
  to the loaded one. Truncation is now reported as OpenAI-style
  `finish_reason: "length"` by scanning engine reason keys.
- **Voice transcription hardening** (`/transcribe-gemma4`): WAV codec is
  backend-aware (`pcm_s16le` for Ollama), context capped at 8192 for audio
  embedding, and failed/empty Ollama transcriptions fall back to local
  Whisper automatically.
- **Single-source numeric config**: `DEFAULT_LLM_NUM_CTX` (8192) and
  `DEFAULT_LLM_MAX_OUTPUT_TOKENS` (4096) constants feed settings schema,
  payload builders, trim budgets and the piServe installer template.
- **Focus management in the web UI**: hover styles carry `:not(:focus)` so a
  clicked button does not stay lit until you click elsewhere; keyboard users
  get a visible `:focus-visible` outline. Panel toggles (memory, menu,
  search, compact) are exempt so their glow fires on every re-hover.
- **Installer robustness**: cross-distro support, recovery from broken venvs,
  non-interactive mode, absolute `ExecStart` paths, and a fixed flow when
  systemd exists but the user declines it.
- Mobile screens use a deeper background palette across all themes (the
  Siyah theme goes one step further); desktop rendering is unchanged.

### Fixed

- Security: IMAP search injection (whitelist sanitization), unauthenticated
  `/debug` endpoint when `API_KEY` is empty, removal of the unsafe
  `pickle.loads` fallback for embeddings, sanitization of external content
  injected into prompts, and elimination of credential-leaking debug logs.
- `update_note` TypeError (category/tags were accepted by the schema but not
  forwarded); task listing cache no longer mixes completed/hidden views;
  note/task/calendar list caches are invalidated on create/update/delete;
  failed email sends report "ERROR: Failed to send." instead of silent
  success.
- Search box in the sidebar: replaced the fragile animated-collapse with an
  instant open + fade; nothing clips regardless of font zoom or device, and
  the magnifier icon sits inside the field again.
- Expanding a live think box now auto-scrolls to keep the revealed reasoning
  in view (when already near the bottom).
- In black theme + glass mode the send icon stays visible (white) instead of
  dark-on-dark.
- Performance: N+1 session count query, embedding backfill moved off the
  search path, calendar date-search caching and a two-phase memory search.

## [1.2.0] - 2026-08-16

This release replaces the stock `litert-lm serve` with a purpose-built
OpenAI-compatible backend (piServe) that raises the context window from 4096
to 6144 tokens, applies UI settings live without a restart, roughly doubles
decode speed via MTP speculative decoding, and adds persistent email ID
mapping plus a large batch of email-list, frontend and i18n polish.

### Added

- **piServe backend** (`litert_serve/`): a small OpenAI-compatible HTTP server
  wrapping `litert_lm.engine.Engine` directly. It replaces `litert-lm serve`,
  which hard-caps the KV cache at 4096 tokens and ignores `max_num_tokens`.
  piServe exposes only `/v1/models` and `/v1/chat/completions` (SSE streaming),
  passes tool schemas through via `RawSchemaTool` without executing them
  (piSynapse runs its own tool loop), and maps `reasoning_effort` to a
  thinking-token budget. Context is configurable and set to 6144 tokens.
- **MTP speculative decoding**: enabled for `gemma4-e2b`, roughly doubling
  decode throughput (7.8 → 15.9 tok/s measured).
- **Live settings**: the config module now exposes `config.get()`, and all
  consumers read values dynamically, so changes made in the Settings UI apply
  immediately without a service restart.
- **`LLM_MAX_OUTPUT_TOKENS`** setting (default 2048): caps output per reply.
  litert-lm ignores `max_tokens`, so chat payloads and summaries send
  `max_completion_tokens` instead, and the media TTS path forwards it too.
- **Persistent email ID mapping**: a new `email_session_map` SQLite table maps
  display list numbers to real IMAP IDs (replacing the 1-hour in-memory cache
  that died on service restarts). `read_email` accepts either `message_id` or
  `id`.
- **Think-mode tool-call leak recovery**: leaked `<|tool_call|>` fragments are
  parsed and the underlying tool is actually executed instead of being printed
  as raw text.
- Turkish as the default UI language on Turkish browsers
  (`navigator.language`), real Turkish labels in the settings schema, and
  localized connection/context error messages (`errConnLost`,
  `errContextTooLong`).

### Changed

- Context window raised to 6144 tokens (`LLM_NUM_CTX` default/max), with
  `LLM_TIMEOUT` raised to 600 s and the SSE idle timeout to 300 s to match the
  longer prefill/output window.
- Installer: writes `litert_serve/config.json` for the installed model,
  creates and enables `piserve.service`, and retires the legacy
  `litert.service`; `.env` template and defaults aligned to 6144.
- Email listing: raw IMAP IDs are never shown to the model; each item is one
  compact line (`N. From | Subject | Date | Preview`), double numbering is
  removed, and list numbers stay in sync across blocks (`<ol start>`).
- Settings UI: "Context Window" and "Max Output" are separate, documented
  options; advanced items gain inline descriptions.
- Ambiguous follow-ups ("tell me about the Ollama email") now route to the
  email tool through a deterministic `contextual_email_followup` rule instead
  of relying on the LLM fallback alone.
- Email bodies are cleaned of invisible Unicode control/spam characters and
  truncated to 1500 chars before reaching the model.
- Intent LLM fallback sends `max_tokens: 20` so a vague message costs a tiny
  classification instead of a full generation; the fallback backend defaults
  to `litert` (was `ollama`).
- Model name is shown in the sidebar; the think button was simplified to a
  single inline toggle (the 5-level picker stays dormant behind the flag).
- Service worker is served from the site root (`/sw.js`), fixing its scope so
  PWA updates actually cover the app.

### Fixed

- Empty-list rendering regression: list items vanished after a `renderMd`
  group-index change; numbers are now real text (`.ol-num` spans) so they also
  copy correctly.
- Email lists no longer truncated at ~600 tokens: the compact one-line format
  plus `max_completion_tokens` produce every requested item.
- `read_email` with a list number resolves through the DB map even after a
  restart; out-of-range fallback preserved.
- Invisible-character flooding (thousands of zero-width/spacing characters in
  emails) no longer blows the context budget or yields blank replies; the
  client also warns when the model returns an empty response.
- Embedding deserialization bug: raw float32 buffers whose first byte is
  `0x80` were misdetected as pickles, zeroing every cosine similarity;
  detection is now magic-byte based (`.npy` / raw buffer / pickle).
- Context overflow mid-stream triggers a shrink-and-retry instead of a silent
  empty reply.
- Config `PATCH` writes are atomic; tool-group metadata flows through the
  streaming tool path; `tools/__init__.py` exports `is_tool_success`/`_as_bool`.
- Tool audit: `execute_action` calls are audited and verified, confirm-modal
  branches sanitize exceptions, and PII keys (`body`, `content`, `text`,
  `password`, `token`, `api_key`, …) are redacted from mail and audit logs.
- CodeQL findings: startup no longer logs the trusted-host IP list, and file
  paths are normalized before permission checks.

### Removed

- Dead code verified and deleted: `install_prod.py`, `web_release.py`,
  `client_script/README.md`, `templates/render_settings.html`.

### Tests

- Suite expanded from 158 to 239 tests (email ID resolution, leaked tool-call
  parsing, dispatcher branches, PII redaction, media streaming, live payload
  sampling); `ruff check` clean.

## [1.1.1] - 2026-08-16

This release bundles the tool-execution verification layer, the tool audit
log, the health + semantic retrieval work, and the hardening from a
multi-session stability audit (30 findings).

### Added

- Tool-execution verification (`tool_verification.py`): every tool call is
  checked by a `run_verification()` hook embedded in both tool-call loops
  (stream + chat). It runs after each call and can never raise or stall
  execution.
- Tool audit log: a new SQLite `tool_audit_log` table records every tool call
  (tool name, params, success, duration, error). Detail rows older than
  14 days are rolled up into per-day summary rows — once at startup and then
  automatically every 24 hours.
- `/health` endpoint: reports `healthy`/`degraded` with live checks of the
  database, LLM backend and Nextcloud. The frontend shows a status dot
  (green/yellow/red) that polls every 60 s and names the failing dependency.
- Semantic history retrieval (`retrieval.py`): mitigates
  "lost-in-the-middle" by replacing the middle of the context window with the
  top-k most relevant older messages, using FastEmbed embeddings + cosine
  similarity. Runs in parallel with history loading under a 1500 ms
  best-effort budget and falls back gracefully on any error.
- Frontend staleness scan for the calendar widget: a client-side 60 s timer
  drops events whose start time has passed, so the ticker no longer gets
  stuck on the first event of the day (no extra network requests).
- Daily retention cleanup (conversations/memories) now runs on a background
  timer, not only at startup.
- CalDAV/notes/tasks clients and Whisper/Piper models load under a lock and
  off the event loop (no request-path blocking).
- Transcribe uploads stream to a temp file in chunks and are capped by
  `MEDIA_MAX_MB` (default 100 MB; was a hard-coded 25 MB).

### Security

- Host-header allowlist (`TRUSTED_HOSTS`): the default `"*"` (host check
  disabled) is replaced with an empty allowlist that auto-accepts only this
  machine's local IPs/hostnames; any other Host header is rejected with 403.
  Add your public domain to `TRUSTED_HOSTS` when exposing the server.
- `/debug` beacon endpoint now requires the API key via `?k=` query param
  (the auth-exempt telemetry path), is rate-limited and its body is capped
  at 8 KB.
- Settings API rejects values containing newlines (`.env` injection) and
  writes `.env` under a file lock.
- Database files (`.db`, `-wal`, `-shm`, `-journal`) are created and kept
  owner-only (`0600`) via process umask, a startup re-check and systemd
  `UMask=0077`.
- Tool audit log no longer stores raw user content: sensitive param keys
  (`body`, `content`, `text`, `password`, `token`, `api_key`, …) are stored
  as `[REDACTED]` and serialized params are capped at 2048 chars.
- Tool-call leak hardening: literal `<|tool_call|>` tags and JSON
  `"name": "tool"` echoes are detected and suppressed mid-stream; tools can
  only be dispatched from real parsed `tool_calls` (regression test for a
  historical bug). A regex-based action-claim detection was tried and removed
  in favor of this loop-level hardening.

### Fixed

- Retrieval now honors `TIME_BUDGET_MS` via `asyncio.wait_for` with a graceful
  fallback instead of only logging a warning.
- Query embedding is computed once per message and shared across retrieval,
  memory search and intent classification.
- Retrieved context is merged chronologically with recent messages
  (`merge_history` now used in production).
- Tool audit rollup is atomic per day and idempotent (no duplicate summaries).
- SMTP send retries with a fresh connection per attempt; SSE reads have a
  120 s idle timeout so a stalled model cannot hang the stream.
- `build-essential` detection uses `dpkg -s` with `gcc`/`make` fallback
  instead of a check that always failed; the installer no longer drops
  `CONVERSATION_RETENTION_DAYS`/`MEMORY_RETENTION_DAYS` on re-run.
- `.env` regeneration is safe against braces/backslashes in values.
- Various: weather geo-cache LRU bound, warmup HTTP client closed,
  opportunistic VACUUM, calendar widget today-cache, clearer Nextcloud error
  messages, ambiguous calendar event matches reported instead of silently
  picked.

### Tests

- Suite expanded from 27 to 158 tests; `ruff check` clean.

## [1.1.0] - 2026-08-14

### Added

- Gemma4 think mode now uses the native LiteRT-LM `reasoning_effort` API
  (`medium` on, `none` off) instead of a system-prompt injection. Reasoning
  runs model-side and is stripped from responses (no leaks).
- Think button redesigned as a split pill: the bolt toggles thinking on/off at
  the configured effort. A caret opens a popover with a discrete 5-level
  slider (`Düşük`/`Orta`/`Yüksek`/`Maksimum` = `low`/`medium`/`high`/`xhigh`;
  effort is sent per-request via `reasoning_effort` and validated against
  `("none","minimal","low","medium","high","xhigh")`). The slider is currently
  hidden behind the `THINK_EFFORT_PICKER` flag: litert-lm 0.15 maps every
  enabled level to the same automatic token budget (litert b/514760339), so
  the picker is dormant until per-level budgets land — the flag flips it back
  on with one change, the full UI→router→payload→litert chain already works.
- Reasoning is streamed live into a dimmed, collapsible "Thinking" box under
  the response, and is saved with the message so it survives a reload.
- `LLM_REASONING_EFFORT` setting in the UI (Model group): pick the Gemma4
  thinking level (`none`, `minimal`, `low`, `medium`, `high`, `xhigh`) used
  when Think mode is on. Live-updates via the settings API, no restart needed.
- LiteRT payload now also sends `top_p`/`top_k` (previously only temperature).
- Client error beacon: `window.onerror`/`unhandledrejection` and init-stage
  events are POSTed to a new auth-exempt `/debug` endpoint and logged as
  `DBG|` lines, so future frontend failures are visible server-side instead of
  leaving a silent blank page.
- LiteRT-LM runtime patch (external to this repo): the model's `thought`
  channel is exposed as `delta.reasoning_content` (streaming) and
  `message.reasoning_content` (non-streaming).
- Unit tests for payload construction, per-request effort precedence,
  think-mode forwarding, tag stripping, and reasoning cleaning.

### Changed

- Reasoning is display-only: it is persisted and shown in `/chat/history`, but
  never included in the model context (`get_history` defaults to excluding it).
- A streaming reply that includes reasoning is only marked saved once the full
  answer arrives, so partial-interrupt fallbacks no longer drop reasoning.
- Ollama's `message.reasoning_content` is parsed like LiteRT's, so both
  backends expose thinking uniformly.
- Settings window reworked: fixed title bar, scrollable body with rounded
  scrollbar (no more corner overflow), pinned action bar, on/off options now
  render as toggle switches, and confusing options moved to a collapsible
  "Advanced Settings" section with info buttons that explain each option's
  effect, direction and default.
- Think box is collapsed by default during streaming and can be toggled live.
- STT "Gemma4" label no longer claims voice emotion awareness: emotion/tone/mood
  are inferred from the transcript content, not from vocal prosody.
- Qwen3-specific think-mode remnants (`/no_think`, "qwen3" checks) removed, and
  `_THINKING_STRIP_RE` also strips Gemma 4 `<|channel>thought ... <channel|>` tags.
- `LLM_TIMEOUT` default raised to 240s to accommodate model-side reasoning.
- Service worker cache bumped to `pisynapse-v3` so stale cached pages no longer
  outlive fixes across hard refreshes.
- Installer `.env` template now matches the running config: it includes
  `LLM_REASONING_EFFORT`, `ENV_PATH` and `TRUST_X_FORWARDED_FOR`, and raises
  `LLM_TIMEOUT` to 240s (the old hardcoded 120s could cut off model-side
  reasoning on fresh installs).
- Message input bar is responsive. Desktop: the (think)/(attach) buttons, an
  auto-growing textarea (min ~40px, max 200px, scrolling internally beyond
  that) and the (mic)/(send) buttons share one flex row, bottom-aligned so the
  buttons stay put while the textarea grows. Mobile: the textarea takes its own
  row and the buttons move below it ((think)/(attach) left, (mic)/(send)
  right-aligned), handled purely by a media query + flex wrap/order.

### Fixed

- Blank-page crash: `applyLang` set `lbl-advanced`'s text, but that element only
  exists once the settings form is rendered — at first load it was `null` and
  the unguarded `textContent` assignment aborted app init (`Cannot set
  properties of null (setting 'textContent')`). Guarded; the beacon above is
  what made the failure visible.
- Think popover overflowed past the left screen edge on narrow windows; it is
  now anchored to the button (left-aligned) with the arrow under the caret.
- A `401` while loading the session list (missing/invalid API key) now renders
  an auth-needed state with a "re-enter key" action instead of failing silently.
- Heavy `backdrop-filter` blur caused input jank on touch devices; blur is
  reduced or removed for panels/controls under `@media (hover:none)`.
- A mobile swipe starting inside the think popover could trigger the sidebar;
  swipes originating in the popover are now ignored by the sidebar handler.

### Removed

- `release.sh` (orphaned rsync release-builder; not referenced by CI or docs;
  recoverable from git history if ever needed).

## [1.0.0] - 2026-08-13

First full release — an offline-first, self-hosted personal AI assistant.

### Added

- Web UI: chat, sessions, memory panel, think mode, EN/TR languages,
  frosted-glass theme with 5 accent colors
- Long-term memory with semantic search and deduplication (local embeddings)
- Voice input (Whisper / Gemma4) and voice output (Piper / browser)
- Image upload (drag-drop, paste, attach)
- Tool calling: weather, calendar (CalDAV), email (Gmail / Proton),
  notes & tasks (Nextcloud), memory
- Intent classification (embeddings + optional LLM fallback)
- PWA (installable, offline caching)
- API-key auth, rate limiting, trusted-host enforcement
- Interactive installer (`python3 install.py`) with systemd service support
- Unit tests (pytest)

### Fixed

- Email integration is now opt-in by default (`MAIL_PROVIDER` defaults to off)
- Settings UI can turn email integration back off
- Installer writes a consistent LiteRT model id (`gemma4-e2b`)
- Installer verifies the model import and that the server serves it
- Installer prompts to start the Ollama server when it is not running
