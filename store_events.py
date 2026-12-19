"""In-process change fan-out for the local stores (SSE).

The stores live in one process, so a tiny per-user subscriber registry is
enough: the sync engine and the /stores router publish, the SSE endpoint in
routers/local_stores.py drains. No external broker, no cross-process magic.

Two signals:
- ``publish(user_id)`` tells connected UIs to refresh (event payload).
- ``mark_dirty``/``take_dirty`` tells the fast sync watcher that a local
  write needs pushing to the embedded CalDAV storage.
"""
import asyncio

_subscribers: dict[str, set[asyncio.Queue]] = {}
_dirty: set[str] = set()


def _uid(user_id: str | None) -> str:
    return user_id or "default"


def subscribe(user_id: str | None) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=64)
    _subscribers.setdefault(_uid(user_id), set()).add(q)
    return q


def unsubscribe(user_id: str | None, q: asyncio.Queue) -> None:
    key = _uid(user_id)
    subs = _subscribers.get(key)
    if subs is not None:
        subs.discard(q)
        if not subs:
            _subscribers.pop(key, None)


def publish(user_id: str | None, kinds: tuple = ()) -> int:
    """Queue one change event for every open stream of that user."""
    sent = 0
    for q in list(_subscribers.get(_uid(user_id), ())):
        try:
            q.put_nowait({"kinds": list(kinds)})
            sent += 1
        except asyncio.QueueFull:
            pass
    return sent


def mark_dirty(user_id: str | None) -> None:
    _dirty.add(_uid(user_id))


def take_dirty(user_id: str | None) -> bool:
    key = _uid(user_id)
    if key in _dirty:
        _dirty.discard(key)
        return True
    return False


def subscriber_count(user_id: str | None = None) -> int:
    if user_id is None:
        return sum(len(v) for v in _subscribers.values())
    return len(_subscribers.get(_uid(user_id), ()))
