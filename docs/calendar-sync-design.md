# Calendar / tasks / notes sync — solution design (2026-12-19)

Follow-up to `docs/local-stores-caldav-sync.md`. The local stores are now the
source of truth (notes, tasks, events in piSynapse's own SQLite, owner-scoped,
exposed over `/stores`). This document chooses and specifies the sync layer.

## Decision

**Two-way CalDAV sync client against an optional remote** (option A of the
original note). The phone keeps syncing through its own CalDAV account
(DAVx5/iOS) against that same remote, so piSynapse and the phone converge on
the remote. No embedded CalDAV server (option B) until A proves insufficient.

- Remote examples: Nextcloud, Radicale, Baikal, Fastmail, Google (CalDAV).
- Credentials are per user, from the encrypted credential store
  (`user_credentials`, provider `nextcloud` today; a generic `caldav`
  provider can reuse the same shape {url, user, password}).
- Notes: CalDAV has no note standard. Notes sync in a later phase over the
  Nextcloud Notes REST/WebDAV API only when the remote is a Nextcloud;
  otherwise notes stay local.

## State model

```
sync_accounts(
  id, user_id, kind,            -- 'caldav'
  url, username,                -- credential lives in user_credentials
  enabled INTEGER DEFAULT 1,
  last_sync_at, last_error,
  UNIQUE(user_id, url, username)
)

sync_state(
  id, user_id, account_id,
  entity TEXT,                  -- 'event' | 'task'
  local_uid TEXT,               -- events.uid / tasks.uid
  remote_href TEXT,             -- absolute path of the remote resource
  remote_etag TEXT,
  local_dirty INTEGER DEFAULT 0,
  deleted INTEGER DEFAULT 0,     -- tombstone until the remote delete lands
  last_synced_at,
  UNIQUE(account_id, entity, local_uid)
)
```

`events` / `tasks` gain nothing: their `uid` is already the stable join key
and `updated_at` is the local clock. `local_dirty` is set by a trigger-free
convention in the db write functions (single place per store).

## Sync algorithm (per account, per entity)

Run under one advisory lock (`sync_lock` table row or a process lock) so two
requests never sync the same account at once.

1. **Discover** the remote collections (VEVENT / VTODO) with PROPFIND; keep
   `href`, `displayname`, `supported-calendar-component-set`.
2. **Pull**: `calendar-query` (or `sync-collection` with a sync-token when the
   server advertises it) for `href + getetag` (and `getcontent` when changed).
   For every remote item:
   - unknown `href` -> import (parse .ics, map UID to `local_uid`; insert if the
     UID is unknown, else update)
   - known and `etag` unchanged -> nothing
   - known and `etag` changed:
     - local not dirty -> overwrite local from remote
     - local dirty -> **conflict** (below)
   - remote missing but we have a `remote_href` -> remote deleted:
     - local not dirty -> delete local (tombstone)
     - local dirty -> keep local, clear `remote_href` -> it re-uploads as new
3. **Push**: every `local_dirty` row:
   - `deleted` -> `DELETE href`, then drop the state row
   - else serialize an .ics (VEVENT with DTSTART/DTEND/RRULE; VTODO with
     SUMMARY/DUE/PRIORITY/STATUS/DESCRIPTION), `PUT` to its href (or a new
     `<uid>.ics` when none), store the returned `ETag`
4. **Finish**: update `last_sync_at`, clear errors, log counts
   (pulled/imported/pushed/deleted/conflicts).

### Conflict policy

Last-write-wins on timestamps, but never silently:

- compare the remote `LAST-MODIFIED`/`DTSTAMP` with the local `updated_at`
  (both parsed as UTC; missing remote timestamp = remote wins only if the
  local side is older than the last sync)
- the loser is preserved: if the remote wins, the local version is saved as a
  new local row titled `"<summary> (çakışan kopya <date>)"`; if the local wins,
  the remote copy is exported to `docs/`-free storage? No - it is kept by
  writing the remote .ics into the `sync_conflicts` table for review.
- every conflict increments a counter shown in the UI ("N çakışma çözüldü").

```
sync_conflicts(id, user_id, account_id, entity, local_uid, remote_href,
               local_ics TEXT, remote_ics TEXT, resolved TEXT, created_at)
```

## Scheduling

- Manual: "Şimdi senkronize et" in Settings -> Connected accounts (next to
  the CalDAV credential block), plus a last-sync status line.
- Automatic: a background loop (same pattern as the corpus feeder's periodic
  loop) every `SYNC_INTERVAL_MINUTES` (default 15), skipped while a chat turn
  is running for that user, and a jittered first run after boot.
- The loop is per process, takes the lock per account; failures are recorded
  in `sync_accounts.last_error` and surfaced in settings (never raised into a
  chat turn).

## Engine / library

- The `caldav` package (already a dependency for the Nextcloud client)
  handles PROPFIND/REPORT/PUT/DELETE and .ics parsing.
- The .ics -> local mapping is a small pure module (`sync_ics.py`) so it can be
  unit-tested without a server: `event_to_ics(row)`, `ics_to_event(ics)`,
  `task_to_vtodo(row)`, `vtodo_to_task(ics)`.
- A fake CalDAV server (an in-process dict-backed object implementing
  list/get/put/delete in tests) covers the algorithm; a live smoke against a
  real Nextcloud stays optional (credentials needed).

## Phases (each its own commit series + full suite)

1. **Schema + pure mapping** (`sync_accounts`, `sync_state`, `sync_conflicts`,
   `sync_ics.py`) with unit tests.
2. **Events two-way sync** (pull/push/delete/conflict) against the fake server.
3. **Tasks sync** (VTODO) reusing the same engine.
4. **Settings UI**: CalDAV account row in Connected accounts (url/user/password
   reuse the per-user credential block), "Sync now", status line.
5. **Background loop** + config (`SYNC_INTERVAL_MINUTES`).
6. **Notes** (Nextcloud-only, later/optional).
7. **One-time migration** from the old global Nextcloud config, if any.

## Risks

- RRULE round-trips: we store the RRULE text and expand locally; pushing a
  single occurrence's edit needs RECURRENCE-ID handling (phase 2 keeps edits
  to the series level; per-instance overrides are explicitly out of scope
  until the UI can express them).
- Google CalDAV requires app passwords and has quirky VTODO support.
- ETags are not guaranteed on every server; fall back to "changed if content
  differs" when a server omits them.
