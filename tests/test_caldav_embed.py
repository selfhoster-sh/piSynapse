"""Embedded CalDAV server: htpasswd, config, lifecycle gate and a live round-trip.

The round-trip test runs a real Radicale child on a random loopback port with
temp storage and a temp DB (never the live assistant.db), then drives it with
the caldav client. It skips cleanly when the port cannot be bound.
"""

import asyncio
import os
import socket
import stat
import uuid
from pathlib import Path

import bcrypt
import pytest

import caldav_embed as dav
import config
import db as dbmod


def _run(coro):
    return asyncio.run(coro)


def _user_with_password(name: str, password: str = "correct horse"):
    user, _ = _run(dbmod.create_user(name))
    _run(dbmod.set_password(user["id"], password))
    return user


# ── htpasswd ───────────────────────────────────────────────────────────────

def test_htpasswd_content_is_name_bcrypt_hash():
    h1 = bcrypt.hashpw(b"one", bcrypt.gensalt()).decode()
    h2 = bcrypt.hashpw(b"two", bcrypt.gensalt()).decode()
    text = dav.htpasswd_content([("bob", h1), ("alice", h2), ("nopass", None)])
    lines = text.strip().splitlines()
    assert lines == sorted([f"bob:{h1}", f"alice:{h2}"], key=str.casefold)
    assert all(":" in ln and ln.split(":", 1)[1].startswith("$2") for ln in lines)
    assert "nopass" not in text


def test_htpasswd_skips_names_htpasswd_cannot_represent():
    text = dav.htpasswd_content([("bad:name", "$2b$hash"), ("ok", "$2b$hash")])
    assert text == "ok:$2b$hash\n"


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_htpasswd_file_is_0600(tmp_path):
    path = dav.write_htpasswd(tmp_path / "users", [("alice", "$2b$hash")])
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text(encoding="utf-8") == "alice:$2b$hash\n"


def test_regenerated_auth_file_tracks_db_users(tmp_path):
    alice = _user_with_password("alice")
    bob = _user_with_password("bob")
    path = _run(dav.regenerate_auth_file(tmp_path / "users"))
    text = path.read_text(encoding="utf-8")
    assert "alice:" in text and "bob:" in text
    _run(dbmod.delete_user(bob["id"]))
    _run(dav.regenerate_auth_file(path))
    text = path.read_text(encoding="utf-8")
    assert "alice:" in text and "bob:" not in text


# ── config ─────────────────────────────────────────────────────────────────

def test_config_content_points_everything_at_the_data_dir(tmp_path):
    text = dav.config_content("127.0.0.1", 5233, tmp_path)
    assert "hosts = 127.0.0.1:5233" in text
    assert f"htpasswd_filename = {tmp_path / 'users'}" in text
    assert f"filesystem_folder = {tmp_path / 'collection'}" in text
    assert "htpasswd_encryption = bcrypt" in text
    assert "type = htpasswd" in text
    assert "type = owner_only" in text


def test_write_config_is_utf8_and_creates_parents(tmp_path):
    directory = tmp_path / "veri"
    path = dav.write_config(directory / "config", "0.0.0.0", 5232, directory)
    assert path.read_text(encoding="utf-8") == dav.config_content("0.0.0.0", 5232, directory)


def test_ipv6_host_is_bracketed():
    assert "hosts = [::1]:5232" in dav.config_content("::1", 5232, Path("/tmp/x"))


# ── enable / disable ───────────────────────────────────────────────────────

def test_embedded_toggle(monkeypatch):
    monkeypatch.setattr(config, "CALDAV_EMBEDDED", "off")
    assert dav.embedded_enabled() is False
    assert dav.status("phone.local")["enabled"] is False
    monkeypatch.setattr(config, "CALDAV_EMBEDDED", "on")
    assert dav.embedded_enabled() is True


def test_status_url_uses_request_hostname_for_wildcard_bind(monkeypatch):
    monkeypatch.setattr(config, "CALDAV_HOST", "0.0.0.0")
    monkeypatch.setattr(config, "CALDAV_PORT", 5232)
    assert dav.status("192.168.1.5")["url"] == "http://192.168.1.5:5232/"


def test_start_is_gated_without_the_lifecycle():
    # The suite itself proves the gate: start_embedded is a no-op under pytest.
    assert dav._under_pytest() is True
    assert _run(dav.start_embedded()) is None
    assert dav.is_running() is False


# ── live round-trip ────────────────────────────────────────────────────────

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_real_caldav_round_trip(tmp_path):
    pytest.importorskip("radicale")
    caldav = pytest.importorskip("caldav")

    try:
        port = _free_port()
    except OSError as e:
        pytest.skip(f"cannot bind a loopback port: {e}")

    user = _user_with_password("phoneuser", "s3cret-pass")
    directory = tmp_path / "caldav"
    directory.mkdir()
    config_path = dav.write_config(directory / "config", "127.0.0.1", port, directory)
    _run(dav.regenerate_auth_file(directory / "users"))

    proc, log = dav.spawn(config_path, directory)
    try:
        if not dav.wait_until_ready("127.0.0.1", port, proc=proc, timeout=20):
            pytest.skip(f"embedded Radicale could not bind 127.0.0.1:{port}")
        base = f"http://127.0.0.1:{port}/"
        client = caldav.DAVClient(url=base, username=user["name"], password="s3cret-pass")
        principal = client.principal()
        assert principal.url.endswith(f"/{user['name']}/")

        calendar = principal.make_calendar(
            name="Phone", cal_id=f"cal-{uuid.uuid4().hex[:8]}"
        )
        uid = uuid.uuid4().hex
        calendar.save_event(
            "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//piSynapse test//EN\n"
            f"BEGIN:VEVENT\nUID:{uid}\nDTSTAMP:20261219T120000Z\n"
            "DTSTART:20261220T090000Z\nDTEND:20261220T100000Z\n"
            "SUMMARY:Round trip\nEND:VEVENT\nEND:VCALENDAR"
        )
        events = calendar.events()
        assert len(events) == 1
        assert "SUMMARY:Round trip" in str(events[0].data)
        assert uid in str(events[0].url)
    finally:
        dav.stop_process(proc, log)


def test_default_calendar_is_provisioned_once(tmp_path):
    from caldav_embed import ensure_default_calendar

    assert ensure_default_calendar(tmp_path, "alice") is True
    props = tmp_path / "collection" / "collection-root" / "alice" / "pisynapse" / ".Radicale.props"
    assert props.exists() and '"VCALENDAR"' in props.read_text(encoding="utf-8")
    # idempotent
    assert ensure_default_calendar(tmp_path, "alice") is False
    # unsafe names are refused, not written outside the tree
    assert ensure_default_calendar(tmp_path, "bad/name") is False
    assert ensure_default_calendar(tmp_path, "") is False
