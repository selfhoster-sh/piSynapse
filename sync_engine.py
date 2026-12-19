"""Two-way CalDAV sync engine (docs/calendar-sync-design.md).

One account at a time, under a per-account lock: discover the remote
collections, pull (import/update/delete), push local changes, and resolve
conflicts without ever discarding a version. All failures are captured into
``sync_accounts.last_error`` - nothing here raises into a chat turn.

The engine talks to a small duck-typed remote surface (``discover`` returning
collections with ``events``/``todos``/``save_event``/``save_todo``/``delete``)
so tests run against an in-process fake. ``CalDAVRemote`` adapts the real
``caldav`` package to that surface.
"""

import asyncio
import hashlib
import inspect
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

import db
from sync_ics import (
    event_to_ics,
    ics_last_modified,
    ics_to_event,
    note_to_vjournal,
    task_to_vtodo,
    vtodo_to_task,
    vjournal_to_note,
)

logger = logging.getLogger("piSynapse")

# Bounded work per run: a huge remote must not stall a request or a loop.
MAX_ITEMS = 500
# Entities the engine understands, with the local row kind they map to.
ENTITIES = ("event", "task", "note")
_REMOTE_LIST = {"event": "events", "task": "todos", "note": "journals"}
_REMOTE_SAVE = {"event": "save_event", "task": "save_todo", "note": "save_journal"}

_locks: dict = {}


def _lock_for(account_id: int) -> asyncio.Lock:
    """Per-account lock, one per running event loop (tests use many loops)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    key = (id(loop), int(account_id))
    lock = _locks.get(key)
    if lock is None:
        for old in [k for k in _locks if k[1] == int(account_id) and k[0] != id(loop)]:
            _locks.pop(old, None)
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


async def _call(fn, *args, **kwargs):
    """Call a remote method that may be sync (fake) or async (real adapter)."""
    result = fn(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


def _utc(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            value = datetime.fromisoformat(text.replace(" ", "T", 1))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ── Real caldav adapter ────────────────────────────────────────────────────
# caldav 3.x is synchronous; each call is wrapped in a worker thread.

class _RealItem:
    def __init__(self, obj):
        self._obj = obj
        self.href = str(getattr(obj, "url", "") or "")
        self.etag = str(getattr(obj, "etag", "") or "")

    @property
    def data(self) -> str:
        data = getattr(self._obj, "data", None)
        if not data:
            try:
                self._obj.load()
                data = self._obj.data
            except Exception:
                data = ""
        return data or ""


class _RealCollection:
    def __init__(self, calendar):
        self._cal = calendar
        self.href = str(getattr(calendar, "url", "") or "")
        try:
            comps = calendar.get_supported_components()
        except Exception:
            comps = None
        self.supports = {str(c).upper() for c in comps} if comps else None

    async def events(self):
        def run():
            return [_RealItem(o) for o in (self._cal.events() or [])]
        return await asyncio.to_thread(run)

    async def todos(self):
        def run():
            return [_RealItem(o) for o in (self._cal.todos() or [])]
        return await asyncio.to_thread(run)

    async def journals(self):
        def run():
            fn = getattr(self._cal, "journals", None)
            return [_RealItem(o) for o in (fn() or [])] if fn else []
        return await asyncio.to_thread(run)

    async def save_journal(self, ics: str, href: str | None = None):
        def run():
            if href:
                obj = self._cal.object_by_url(href)
                obj.data = ics
                obj.save()
            else:
                obj = self._cal.save_journal(ics)
            return _RealItem(obj)
        return await asyncio.to_thread(run)

    async def save_event(self, ics: str, href: str | None = None):
        def run():
            if href:
                obj = self._cal.event_by_url(href)
                obj.data = ics
                obj.save()
            else:
                obj = self._cal.save_event(ics)
            return _RealItem(obj)
        return await asyncio.to_thread(run)

    async def save_todo(self, ics: str, href: str | None = None):
        def run():
            if href:
                obj = self._cal.todo_by_url(href)
                obj.data = ics
                obj.save()
            else:
                obj = self._cal.save_todo(ics)
            return _RealItem(obj)
        return await asyncio.to_thread(run)

    async def delete(self, href: str):
        def run():
            try:
                obj = self._cal.event_by_url(href)
            except Exception:
                obj = self._cal.todo_by_url(href)
            obj.delete()
        return await asyncio.to_thread(run)


class CalDAVRemote:
    """Minimal adapter over ``caldav.DAVClient`` for one account."""

    def __init__(self, url: str, username: str, password: str, timeout: int = 30):
        self.url = (url or "").strip()
        self.username = username or ""
        self.password = password or ""
        self.timeout = timeout

    def _candidates(self) -> list[str]:
        base = self.url.rstrip("/")
        out = [base + "/"]
        if "/remote.php" not in base:
            out.append(base + "/remote.php/dav/")
        return list(dict.fromkeys(out))

    async def discover(self):
        def run():
            import caldav

            last = None
            for candidate in self._candidates():
                try:
                    client = caldav.DAVClient(
                        url=candidate, username=self.username,
                        password=self.password, timeout=self.timeout,
                    )
                    calendars = client.principal().calendars() or []
                    if calendars:
                        return [_RealCollection(c) for c in calendars]
                except Exception as e:  # try the next candidate URL
                    last = e
            if last is not None:
                raise last
            return []
        return await asyncio.to_thread(run)


# ── Embedded Radicale storage adapter ─────────────────────────────────────
# The embedded CalDAV server keeps each collection as plain .ics files under
# <data>/collection/collection-root/<user>/<calendar>/. Syncing straight on
# that directory needs no credentials and no HTTP hop, while phones keep
# talking HTTP to Radicale.

EMBEDDED_URL = "embedded://caldav"


class _DirItem:
    def __init__(self, path: Path):
        self.path = path
        self.href = path.name
        data = path.read_text(encoding="utf-8", errors="replace")
        self.data = data
        self.etag = '"%s"' % hashlib.sha1(data.encode("utf-8")).hexdigest()


class _DirCollection:
    """Collection-shaped view over one Radicale collection directory."""

    href = "embedded"

    def __init__(self, path: Path, supports=frozenset({"VEVENT", "VTODO"})):
        self.path = path
        self.supports = set(supports)

    def _items(self) -> list[_DirItem]:
        if not self.path.is_dir():
            return []
        return [_DirItem(p) for p in sorted(self.path.glob("*.ics")) if not p.name.startswith(".")]

    async def events(self):
        return [i for i in self._items() if "BEGIN:VEVENT" in i.data]

    async def todos(self):
        return [i for i in self._items() if "BEGIN:VTODO" in i.data]

    async def journals(self):
        return [i for i in self._items() if "BEGIN:VJOURNAL" in i.data]

    async def _save(self, ics: str, href: str | None) -> _DirItem:
        self.path.mkdir(parents=True, exist_ok=True)
        target = self.path / (href or (uuid.uuid4().hex + ".ics"))
        tmp = target.with_suffix(".tmp")
        tmp.write_text(ics, encoding="utf-8")
        tmp.replace(target)
        return _DirItem(target)

    async def save_event(self, ics: str, href: str | None = None):
        return await self._save(ics, href)

    async def save_todo(self, ics: str, href: str | None = None):
        return await self._save(ics, href)

    async def save_journal(self, ics: str, href: str | None = None):
        return await self._save(ics, href)

    async def delete(self, href: str):
        try:
            (self.path / href).unlink()
        except FileNotFoundError:
            pass


class EmbeddedDirRemote:
    """Remote adapter for the embedded server: user's default collection dir."""

    def __init__(self, username: str, calendar_id: str = "pisynapse", notes_id: str = "pisynapse-notes"):
        self.username = username or ""
        self.calendar_id = calendar_id
        self.notes_id = notes_id

    def _base(self) -> Path:
        from caldav_embed import data_dir

        return data_dir() / "collection" / "collection-root" / self.username

    def collection_path(self) -> Path:
        return self._base() / self.calendar_id

    async def discover(self):
        cal = self.collection_path()
        cal.mkdir(parents=True, exist_ok=True)
        notes = self._base() / self.notes_id
        notes.mkdir(parents=True, exist_ok=True)
        return [_DirCollection(cal, {"VEVENT", "VTODO"}), _DirCollection(notes, {"VJOURNAL"})]


async def ensure_embedded_accounts() -> int:
    """One built-in sync account per user pointing at the embedded storage."""
    made = 0
    try:
        users = await db.list_users()
    except Exception as e:
        logger.warning("Embedded account fan-out failed: %s", e)
        return 0
    for u in users:
        name = (u.get("name") or "").strip()
        if not name:
            continue
        try:
            await db.ensure_sync_account(u["id"], EMBEDDED_URL, name)
            made += 1
        except Exception as e:
            logger.warning("Embedded account for %s failed: %s", name, e)
    return made


# ── Public entry points ────────────────────────────────────────────────────

async def sync_user(user_id: str, remote_factory=None, entities=ENTITIES) -> list[dict]:
    """Sync every enabled account of one owner. Never raises."""
    user_id = user_id or "default"
    try:
        cred = await db.get_credential(user_id, "nextcloud") or await db.get_credential(user_id, "caldav")
        if cred and cred.get("url"):
            await db.ensure_sync_account(user_id, cred["url"], cred.get("user", ""))
        accounts = await db.list_sync_accounts(user_id, enabled_only=True)
    except Exception as e:
        logger.warning("Sync account lookup failed for %s: %s", user_id, e)
        return [{"ok": False, "error": str(e)[:500]}]
    if not accounts:
        return []
    return [await sync_account(user_id, account, remote_factory=remote_factory, entities=entities)
            for account in accounts]


async def sync_account(user_id: str, account: dict, remote_factory=None,
                       entities=ENTITIES) -> dict:
    """Run one account's sync under its lock; returns a result summary."""
    user_id = user_id or "default"
    account_id = int(account["id"])
    result = {"account_id": account_id, "ok": False, "error": "",
              "pulled": 0, "imported": 0, "pushed": 0, "deleted": 0, "conflicts": 0}
    async with _lock_for(account_id):
        try:
            embedded = str(account.get("url") or "").startswith("embedded://")
            if embedded:
                remote = (remote_factory(account, {}) if remote_factory is not None
                          else EmbeddedDirRemote(account.get("username", "")))
            else:
                cred = await db.get_credential(user_id, "nextcloud") or await db.get_credential(user_id, "caldav")
                if not cred or not cred.get("url"):
                    raise RuntimeError("No CalDAV credential for this account")
                if remote_factory is not None:
                    remote = remote_factory(account, cred)
                else:
                    remote = CalDAVRemote(account["url"], account.get("username", ""),
                                          cred.get("password", ""))
            collections = await _call(remote.discover) or []
            for entity in entities:
                counts = await _sync_entity(user_id, account, entity, collections)
                for key in ("pulled", "imported", "pushed", "deleted", "conflicts"):
                    result[key] += counts.get(key, 0)
            result["ok"] = True
            await db.set_sync_account_status(account_id, user_id, last_sync_at=_now_text(),
                                             last_error=None)
            if any(result[k] for k in ("pulled", "imported", "pushed", "deleted", "conflicts")):
                from store_events import publish
                publish(user_id, ("events", "tasks", "notes"))
        except Exception as e:
            logger.warning("CalDAV sync failed for account %s: %s", account_id, e)
            result["error"] = str(e)[:500]
            try:
                await db.set_sync_account_status(account_id, user_id, last_error=result["error"])
            except Exception:
                pass
    return result


# ── Per-entity algorithm ──────────────────────────────────────────────────

def _supports(collection, entity: str) -> bool:
    if not getattr(collection, "supports", None):
        return True
    want = {"event": "VEVENT", "task": "VTODO", "note": "VJOURNAL"}[entity]
    return want in collection.supports


def _serialize(entity: str, row: dict) -> str:
    return {"event": event_to_ics, "task": task_to_vtodo, "note": note_to_vjournal}[entity](row)


def _parse(entity: str, ics: str) -> dict | None:
    return {"event": ics_to_event, "task": vtodo_to_task, "note": vjournal_to_note}[entity](ics)


async def _get_local(entity: str, user_id: str, uid: str) -> dict | None:
    if entity == "event":
        return await db.get_sync_local_event(user_id, uid)
    if entity == "task":
        return await db.get_sync_local_task(user_id, uid)
    return await db.get_sync_local_note(user_id, uid)


async def _upsert_local(entity: str, user_id: str, parsed: dict) -> str:
    if entity == "event":
        return await db.sync_upsert_event(user_id, parsed)
    if entity == "task":
        return await db.sync_upsert_task(user_id, parsed)
    return await db.sync_upsert_note(user_id, parsed)


async def _delete_local(entity: str, user_id: str, uid: str) -> bool:
    if entity == "event":
        return await db.sync_delete_event(user_id, uid)
    if entity == "task":
        return await db.sync_delete_task(user_id, uid)
    return await db.sync_delete_note(user_id, uid)


async def _list_local(entity: str, user_id: str) -> list[dict]:
    if entity == "event":
        return await db.list_sync_local_events(user_id)
    if entity == "task":
        return await db.list_sync_local_tasks(user_id)
    return await db.list_sync_local_notes(user_id)


def _same_local(entity: str, local: dict | None, parsed: dict) -> bool:
    if local is None:
        return False
    if entity == "event":
        keys = ("summary", "start_time", "end_time", "all_day", "location", "description", "rrule")
    elif entity == "note":
        keys = ("title", "content", "category")
    else:
        keys = ("summary", "due", "priority", "notes", "completed")
    return all((local.get(k) or ("" if k not in ("all_day", "completed", "priority") else 0))
               == (parsed.get(k) or ("" if k not in ("all_day", "completed", "priority") else 0))
               for k in keys)


async def _copy_local_as_conflict(entity: str, user_id: str, local: dict) -> None:
    """Preserve the losing local version as a new row (never discard)."""
    stamp = str(local.get("updated_at") or "")[:10] or datetime.now().strftime("%Y-%m-%d")
    summary = (str(local.get("summary") or "") + f" (çakışan kopya {stamp})")[:200]
    if entity == "event":
        await db.create_local_event(
            user_id, summary, local.get("start_time", ""), local.get("end_time", ""),
            all_day=local.get("all_day", False), location=local.get("location", ""),
            description=local.get("description", ""), rrule=local.get("rrule", ""),
        )
    elif entity == "note":
        await db.create_local_note(user_id, summary, local.get("content", ""), local.get("category", ""))
    else:
        await db.create_local_task(
            user_id, summary, due=local.get("due", ""),
            priority=local.get("priority", 0), notes=local.get("notes", ""),
        )


async def _resolve_conflict(user_id: str, account: dict, entity: str, state: dict,
                            href: str, remote_ics: str, parsed: dict) -> bool:
    """Keep both versions; returns True when the remote version won."""
    local = await _get_local(entity, user_id, state["local_uid"])
    local_ics = _serialize(entity, local) if local else ""
    remote_ts = _utc(parsed.get("last_modified")) or ics_last_modified(remote_ics)
    local_ts = _utc(local.get("updated_at")) if local else None
    last_sync = _utc(state.get("last_synced_at"))
    if remote_ts is None:
        remote_wins = bool(last_sync and local_ts and local_ts < last_sync)
    elif local_ts is None:
        remote_wins = True
    else:
        remote_wins = remote_ts >= local_ts
    await db.add_sync_conflict(
        user_id, account["id"], entity, state["local_uid"], href, local_ics, remote_ics,
        "remote" if remote_wins else "local",
    )
    if remote_wins:
        if local:
            await _copy_local_as_conflict(entity, user_id, local)
        await _upsert_local(entity, user_id, parsed)
        await db.upsert_sync_state(account["id"], user_id, entity, state["local_uid"],
                                   remote_href=href, remote_etag="", local_dirty=False,
                                   deleted=False, touch=True)
    else:
        # Local wins: push it over the remote on this same run.
        await db.upsert_sync_state(account["id"], user_id, entity, state["local_uid"],
                                   local_dirty=True)
    return remote_wins


async def _sync_entity(user_id: str, account: dict, entity: str,
                       collections: list) -> dict:
    counts = {"pulled": 0, "imported": 0, "pushed": 0, "deleted": 0, "conflicts": 0}
    account_id = int(account["id"])
    usable = [c for c in collections if _supports(c, entity)]
    if not usable:
        return counts

    # 1. Collect remote items (href -> (collection, item)).
    remote_items: dict = {}
    for collection in usable:
        if len(remote_items) >= MAX_ITEMS:
            break
        items = await _call(getattr(collection, _REMOTE_LIST[entity]))
        for item in items or []:
            href = getattr(item, "href", "") or ""
            if href and href not in remote_items:
                remote_items[href] = (collection, item)
            if len(remote_items) >= MAX_ITEMS:
                break

    states = await db.list_sync_state(account_id, user_id, entity)
    state_by_href = {s["remote_href"]: s for s in states if s["remote_href"]}
    state_by_uid = {s["local_uid"]: s for s in states}

    # 2. Pull: import new, update changed, resolve conflicts.
    for href, (collection, item) in remote_items.items():
        remote_ics = getattr(item, "data", "") or ""
        parsed = _parse(entity, remote_ics)
        if not parsed or not parsed.get("uid"):
            continue
        uid = parsed["uid"]
        etag = getattr(item, "etag", "") or ""
        state = state_by_href.get(href) or state_by_uid.get(uid)
        local = await _get_local(entity, user_id, uid)
        if state is None:
            await _upsert_local(entity, user_id, parsed)
            await db.upsert_sync_state(account_id, user_id, entity, uid, remote_href=href,
                                       remote_etag=etag, local_dirty=False, deleted=False,
                                       touch=True)
            counts["imported"] += 1
            counts["pulled"] += 1
            continue
        changed = True
        if etag and state.get("remote_etag"):
            changed = etag != state["remote_etag"]
        elif etag and not state.get("remote_etag"):
            changed = True
        else:
            changed = not _same_local(entity, local, parsed)
        if not changed:
            continue
        if not state.get("local_dirty"):
            await _upsert_local(entity, user_id, parsed)
            await db.upsert_sync_state(account_id, user_id, entity, uid, remote_href=href,
                                       remote_etag=etag, local_dirty=False, deleted=False,
                                       touch=True)
            counts["pulled"] += 1
        else:
            won = await _resolve_conflict(user_id, account, entity, state, href, remote_ics, parsed)
            counts["conflicts"] += 1
            if won:
                counts["pulled"] += 1

    # 3. Remote deletions: drop clean local copies, re-upload dirty ones.
    for state in states:
        if state.get("deleted") or not state.get("remote_href"):
            continue
        if state["remote_href"] in remote_items:
            continue
        if not state.get("local_dirty"):
            await _delete_local(entity, user_id, state["local_uid"])
            await db.delete_sync_state(account_id, user_id, entity, state["local_uid"])
            counts["deleted"] += 1
        else:
            await db.upsert_sync_state(account_id, user_id, entity, state["local_uid"],
                                       remote_href="", remote_etag="")

    # 4. Push local changes (dirty rows first, then brand-new local rows).
    href_to_collection = {href: coll for href, (coll, _item) in remote_items.items()}
    default_collection = usable[0]
    ops = 0
    for state in await db.list_sync_state(account_id, user_id, entity):
        if ops >= MAX_ITEMS:
            break
        if not state.get("local_dirty"):
            continue
        collection = href_to_collection.get(state.get("remote_href")) or default_collection
        if state.get("deleted"):
            if state.get("remote_href"):
                try:
                    await _call(collection.delete, state["remote_href"])
                except Exception as e:
                    logger.warning("Remote delete failed for %s: %s", state["remote_href"], e)
            await db.delete_sync_state(account_id, user_id, entity, state["local_uid"])
            counts["deleted"] += 1
            ops += 1
            continue
        local = await _get_local(entity, user_id, state["local_uid"])
        if local is None:
            await db.delete_sync_state(account_id, user_id, entity, state["local_uid"])
            continue
        saved = await _call(
            getattr(collection, _REMOTE_SAVE[entity]),
            _serialize(entity, local), state.get("remote_href") or None,
        )
        await db.upsert_sync_state(
            account_id, user_id, entity, state["local_uid"],
            remote_href=getattr(saved, "href", "") or state.get("remote_href") or "",
            remote_etag=getattr(saved, "etag", "") or "", local_dirty=False,
            deleted=False, touch=True,
        )
        counts["pushed"] += 1
        ops += 1

    tracked = {s["local_uid"] for s in await db.list_sync_state(account_id, user_id, entity)}
    for local in await _list_local(entity, user_id):
        if ops >= MAX_ITEMS:
            break
        uid = local.get("uid") or ""
        if not uid or uid in tracked:
            continue
        saved = await _call(
            default_collection.save_event if entity == "event" else default_collection.save_todo,
            _serialize(entity, local), None,
        )
        await db.upsert_sync_state(
            account_id, user_id, entity, uid,
            remote_href=getattr(saved, "href", "") or "",
            remote_etag=getattr(saved, "etag", "") or "", local_dirty=False,
            deleted=False, touch=True,
        )
        counts["pushed"] += 1
        ops += 1
    return counts


# ── Background loop + active-turn registry ────────────────────────────────
# The loop skips a user while a chat turn is running for them. The registry
# is in-process (this app runs one event loop); routers/chat.py marks turns.

_active_turns: dict[str, int] = {}


def turn_started(user_id: str) -> None:
    key = user_id or "default"
    _active_turns[key] = _active_turns.get(key, 0) + 1


def turn_finished(user_id: str) -> None:
    key = user_id or "default"
    left = _active_turns.get(key, 0) - 1
    if left > 0:
        _active_turns[key] = left
    else:
        _active_turns.pop(key, None)


def is_user_busy(user_id: str) -> bool:
    return _active_turns.get(user_id or "default", 0) > 0


def _dir_signature(path: Path) -> tuple:
    """Cheap fingerprint of one collection directory (phone writes change it)."""
    if not path.is_dir():
        return ()
    out = []
    for f in sorted(path.glob("*.ics")):
        try:
            st = f.stat()
            out.append((f.name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return tuple(out)


async def embedded_watch_loop(interval: float = 5.0, sleep=asyncio.sleep):
    """Near-instant bridge for the embedded CalDAV storage (5s poll + 1s debounce).

    Phones write straight to Radicale's files, so we notice a changed
    collection directory (or a local store write flagged by the router) and
    run the normal sync for that owner immediately - instead of waiting for
    the 15-minute loop.
    """
    from caldav_embed import data_dir
    from store_events import take_dirty

    seen: dict[str, tuple] = {}
    while True:
        try:
            for user_id in await db.list_sync_user_ids():
                accounts = await db.list_sync_accounts(user_id, enabled_only=True)
                embedded = [a for a in accounts if str(a.get("url") or "").startswith("embedded://")]
                if not embedded:
                    continue
                name = embedded[0].get("username") or ""
                path = data_dir() / "collection" / "collection-root" / name / "pisynapse"
                sig = _dir_signature(path)
                if seen.get(user_id) != sig or take_dirty(user_id):
                    seen[user_id] = sig
                    # Let the phone finish its write burst before syncing once.
                    await sleep(1.0)
                    seen[user_id] = _dir_signature(path)
                    if not is_user_busy(user_id):
                        await sync_user(user_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # the watcher must never die
            logger.warning("Embedded sync watcher error: %s", e)
        await sleep(interval)


async def sync_all_users() -> list[dict]:
    """Sync every owner with an account, skipping owners mid-chat. Never raises."""
    out: list[dict] = []
    try:
        user_ids = await db.list_sync_user_ids()
    except Exception as e:
        logger.warning("Sync user fan-out failed: %s", e)
        return out
    for user_id in user_ids:
        if is_user_busy(user_id):
            continue
        out.extend(await sync_user(user_id))
    return out


async def periodic_sync_loop(interval_minutes: float | None = None,
                             sleep=asyncio.sleep, run_once=None,
                             jitter: float | None = None) -> None:
    """Run the sync fan-out every interval until cancelled (never raises).

    Sleeps first (jittered after boot) so startup is never delayed by a sync.
    """
    import random

    from config import SYNC_INTERVAL_MINUTES

    if interval_minutes is None:
        interval_minutes = SYNC_INTERVAL_MINUTES or 15
    run = run_once or sync_all_users
    first = jitter if jitter is not None else random.uniform(5, max(6, interval_minutes * 15))
    await sleep(first)
    while True:
        try:
            await run()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("Periodic CalDAV sync failed, retrying next cycle: %s", e)
        await sleep(interval_minutes * 60)


async def sync_status(user_id: str) -> dict:
    """Owner-scoped status for the settings row. Never raises."""
    user_id = user_id or "default"
    try:
        accounts = await db.list_sync_accounts(user_id)
        conflicts = await db.count_sync_conflicts(user_id)
    except Exception:
        accounts, conflicts = [], 0
    return {
        "accounts": [
            {"id": a["id"], "url": a["url"], "username": a["username"],
             "last_sync_at": a["last_sync_at"], "last_error": a["last_error"]}
            for a in accounts
        ],
        "conflicts": conflicts,
    }
