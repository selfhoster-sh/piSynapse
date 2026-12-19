"""Security regression tests from the 2026-12-19 audit.

Each test pins one fixed finding:
- import_messages must respect session ownership (like save_message).
- the first-admin decision must be atomic under concurrent registrations.
- IMAP mailbox names must never carry control characters into imaplib.
- user-supplied Nextcloud URLs are scheme/host validated (SSRF surface).
- recurrence expansion is occurrence-capped (no unbounded window blowup).
"""

import asyncio
from datetime import datetime

import pytest

import db as dbmod
from mail import MailClient, _safe_mailbox


# ── import_messages: session ownership ──────────────────────────────────────


def test_import_rejects_foreign_session():
    async def _go():
        alice, _ = await dbmod.create_user("alice")
        bob, _ = await dbmod.create_user("bob")
        await dbmod.save_message("shared-sess", "user", "alice here", user_id=alice["id"])
        n = await dbmod.import_messages(
            "shared-sess", [{"role": "user", "content": "bob was here"}], "k1",
            user_id=bob["id"],
        )
        alice_hist = await dbmod.get_history("shared-sess", user_id=alice["id"])
        bob_hist = await dbmod.get_history("shared-sess", user_id=bob["id"])
        return n, [m["content"] for m in alice_hist], bob_hist

    n, alice_contents, bob_hist = asyncio.run(_go())
    assert n == 0
    assert alice_contents == ["alice here"]
    assert bob_hist == []


def test_import_allows_own_session():
    async def _go():
        bob, _ = await dbmod.create_user("bob")
        n = await dbmod.import_messages(
            "bobs-sess", [{"role": "user", "content": "mine"}], "k2", user_id=bob["id"],
        )
        return n, await dbmod.get_history("bobs-sess", user_id=bob["id"])

    n, hist = asyncio.run(_go())
    assert n == 1
    assert [m["content"] for m in hist] == ["mine"]


# ── first admin: atomic under concurrency ───────────────────────────────────


def test_only_one_concurrent_first_admin():
    async def _go():
        await asyncio.gather(
            dbmod.create_user("first", first_admin=True),
            dbmod.create_user("second", first_admin=True),
        )
        return await dbmod.list_users()

    users = asyncio.run(_go())
    assert len(users) == 2
    assert sum(1 for u in users if u["is_admin"]) == 1
    # and the admin is approved (quorum-eligible) like the old first user
    assert [u["is_approved"] for u in users if u["is_admin"]] == [True]


def test_first_admin_flag_is_one_shot():
    async def _go():
        await dbmod.create_user("first", first_admin=True)
        u, _ = await dbmod.create_user("later", first_admin=True)
        return u

    later = asyncio.run(_go())
    assert later["is_admin"] is False


# ── per-user session rate-limit bucket ─────────────────────────────────────


def test_session_rate_limit_bucket_is_per_user(monkeypatch):
    import sys
    import types

    from tests.test_chat_endpoint import _call, _install_fakes, _req

    _install_fakes(monkeypatch)
    seen = []
    fake_main = sys.modules["main"]
    fake_main._session_limiter = types.SimpleNamespace(
        allow=lambda key: (seen.append(key) or (True, None))
    )
    _call(_req())
    # The bucket key carries the authenticated user, not the bare session id
    # (a foreign session id must not be able to burn another user's quota).
    assert seen == ["tester:s1"]


# ── request fan-out caps ───────────────────────────────────────────────────


def test_batch_requests_are_capped():
    from pydantic import ValidationError

    import routers.chat as rc

    with pytest.raises(ValidationError):
        rc.SyncRequest(commands=[
            {"tool": "get_datetime", "params": {}, "timestamp": "2026-01-01"}
        ] * 51)
    with pytest.raises(ValidationError):
        rc.ImportHistoryRequest(
            session_id="s", client_key="k",
            messages=[{"role": "user", "content": "x"}] * 2001,
        )
    with pytest.raises(ValidationError):
        rc.SyncItemsRequest(items=[
            {"uuid": f"u{i}", "updated_at": "2026-01-01T00:00:00Z"} for i in range(1001)
        ])
    # at the cap still accepted
    assert rc.SyncRequest(commands=[
        {"tool": "get_datetime", "params": {}, "timestamp": "2026-01-01"}
    ] * 50)


# ── IMAP mailbox injection ─────────────────────────────────────────────────


class _StubMail(MailClient):
    def __init__(self):
        self.calls = []

    def _connect_imap(self):  # pragma: no cover - never used
        raise AssertionError

    def _get_sender_email(self):  # pragma: no cover
        return "x@y.z"

    def _login_smtp(self, smtp):  # pragma: no cover
        return None

    def _list_emails(self, limit=10, mailbox="INBOX"):
        self.calls.append(mailbox)
        return []

    def _search_emails(self, query, limit=10, mailbox="INBOX"):
        self.calls.append(mailbox)
        return []


@pytest.mark.parametrize("bad", [
    "INBOX\r\nDELETE 1",
    "INBOX\nA1 LOGOUT",
    "INBOX\x00",
    "x" * 201,
])
def test_mailbox_rejects_control_chars(bad):
    client = _StubMail()
    with pytest.raises(ValueError):
        asyncio.run(client.get_messages(1, bad))
    with pytest.raises(ValueError):
        asyncio.run(client.search_messages(1, "q", 10, bad))
    assert client.calls == []


def test_mailbox_accepts_normal_folder():
    client = _StubMail()
    asyncio.run(client.get_messages(1, "Sent Items"))
    asyncio.run(client.search_messages(1, "q", 10, None))
    assert client.calls == ["Sent Items", "INBOX"]


# ── Nextcloud URL validation (SSRF surface) ────────────────────────────────


@pytest.mark.parametrize("url", [
    "https://cloud.example.com",
    "http://192.168.1.10:8080",
    "http://localhost:8080",
])
def test_service_url_accepts_real_nextcloud_targets(url):
    from credstore import validate_service_url

    assert validate_service_url(url) is None


@pytest.mark.parametrize("url", [
    "",
    "file:///etc/passwd",
    "ftp://cloud.example.com",
    "gopher://127.0.0.1:6379/",
    "http://169.254.169.254/latest/meta-data",
    "http://[fe80::1]/",
    "http://metadata.google.internal/",
    "http://0.0.0.0/",
])
def test_service_url_rejects_ssrf_targets(url):
    from credstore import validate_service_url

    assert validate_service_url(url) is not None


def test_save_credential_rejects_bad_nextcloud_url():
    async def _go():
        alice, _ = await dbmod.create_user("alice")
        bad = await dbmod.save_credential(
            alice["id"], "nextcloud",
            {"url": "http://169.254.169.254", "user": "u", "password": "p"},
        )
        good = await dbmod.save_credential(
            alice["id"], "nextcloud",
            {"url": "https://cloud.example.com", "user": "u", "password": "p"},
        )
        return bad, good

    assert asyncio.run(_go()) == (False, True)


# ── RRULE expansion bound ──────────────────────────────────────────────────


def test_recurring_expansion_is_bounded_for_huge_window():
    import time

    async def _go():
        alice, _ = await dbmod.create_user("alice")
        await dbmod.create_local_event(
            alice["id"], "daily", "2020-01-01T09:00", "2020-01-01T10:00",
            rrule="FREQ=DAILY",
        )
        t0 = time.perf_counter()
        items = await dbmod.list_local_events(
            alice["id"], datetime(2, 1, 1), datetime(9999, 1, 1)
        )
        return items, time.perf_counter() - t0

    items, elapsed = asyncio.run(_go())
    assert 0 < len(items) <= 1000
    # Unbounded materialization of a ~9000-year daily rule takes seconds;
    # the occurrence-capped loop is milliseconds. Wide margin on purpose.
    assert elapsed < 2.0, f"recurrence expansion took {elapsed:.2f}s"
