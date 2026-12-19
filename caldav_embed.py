"""Embedded CalDAV server (Radicale) for phone calendar sync.

One piSynapse install doubles as a CalDAV endpoint: Radicale runs as a
managed child process, authenticates against an htpasswd file regenerated
from the ``users`` table (the stored bcrypt hashes are reused verbatim) and
stores collections under the runtime data directory. Users connect their
phone (DAVx5 on Android, Settings -> Calendar -> CalDAV on iOS) with the same
name and password they use for piSynapse.

Lifecycle is driven from ``main.lifespan`` (start/stop). Nothing here runs
under pytest unless a test passes explicit paths: the no-argument helpers
short-circuit, so the suite never binds a port or writes into the repo.
"""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterable
from pathlib import Path

import config

logger = logging.getLogger("piSynapse.caldav")

# Managed child process and its log file handle (module-global: one server per
# process, owned by the FastAPI lifespan).
_process: subprocess.Popen | None = None
_log_handle = None

_TRUTHY = {"on", "1", "true", "yes"}


def embedded_enabled() -> bool:
    """CALDAV_EMBEDDED=on|off (default on)."""
    return str(config.get("CALDAV_EMBEDDED", "on")).strip().lower() in _TRUTHY


def caldav_host() -> str:
    return str(config.get("CALDAV_HOST", "0.0.0.0") or "0.0.0.0")


def caldav_port() -> int:
    try:
        return int(config.get("CALDAV_PORT", 5232))
    except (TypeError, ValueError):
        return 5232


def data_dir() -> Path:
    """Runtime data directory (config/auth/storage/logs); gitignored."""
    return Path(config.get("CALDAV_DATA_DIR", Path(__file__).resolve().parent / "caldav_data"))


def _under_pytest() -> bool:
    # Import-time-safe gate: the suite (and TestClient lifespans inside it)
    # must never start a real server or touch the repo data dir.
    return "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ


def htpasswd_content(users: Iterable[tuple[str, str | None]]) -> str:
    """Render ``name:bcrypt-hash`` lines, skipping users without a password.

    Radicale's htpasswd backend reads one credential per line; the stored
    bcrypt hash is already in the right format. Names containing ``:`` or a
    newline cannot be represented in htpasswd and are skipped.
    """
    lines: list[str] = []
    for name, password_hash in users:
        name = (name or "").strip()
        password_hash = (password_hash or "").strip()
        if not name or not password_hash:
            continue
        if ":" in name or "\n" in name or "\r" in name:
            logger.warning("CalDAV: skipping user with unsupported name")
            continue
        lines.append(f"{name}:{password_hash}")
    return "\n".join(sorted(lines, key=str.casefold)) + ("\n" if lines else "")


def write_htpasswd(path: Path | str, users: Iterable[tuple[str, str | None]]) -> Path:
    """Write the htpasswd file atomically with owner-only permissions."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(htpasswd_content(users))
    try:
        os.chmod(tmp, 0o600)
    except OSError as e:  # Windows has no POSIX permission bits
        logger.debug("CalDAV: chmod not supported (%s)", e)
    os.replace(tmp, path)
    return path


async def db_users() -> list[tuple[str, str | None]]:
    """(name, password_hash) for every user that can log in via CalDAV."""
    from db import get_db

    db = await get_db()
    cur = await db.execute(
        "SELECT name, password_hash FROM users ORDER BY name COLLATE NOCASE"
    )
    return [(row[0], row[1]) for row in await cur.fetchall()]


async def regenerate_auth_file(path: Path | str) -> Path:
    """Rewrite the htpasswd file from the current users table."""
    return write_htpasswd(Path(path), await db_users())


async def refresh_auth_file() -> None:
    """Lifecycle hook: refresh the embedded server's htpasswd after user changes.

    Called from user create / password change / delete. A no-op when the
    embedded server is disabled or when running under pytest (no live file).
    """
    if not embedded_enabled() or _under_pytest():
        return
    try:
        await regenerate_auth_file(data_dir() / "users")
    except Exception as e:  # never fail the user operation because of CalDAV
        logger.warning("CalDAV auth file refresh skipped: %s", e)


def config_content(host: str, port: int, directory: Path) -> str:
    """Radicale INI for the embedded server (all state under ``directory``)."""
    directory = Path(directory)
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"  # IPv6 literal
    return (
        "[server]\n"
        f"hosts = {host}:{int(port)}\n"
        "\n"
        "[auth]\n"
        "type = htpasswd\n"
        f"htpasswd_filename = {directory / 'users'}\n"
        "htpasswd_encryption = bcrypt\n"
        "\n"
        "[storage]\n"
        f"filesystem_folder = {directory / 'collection'}\n"
        "\n"
        "[rights]\n"
        "type = owner_only\n"
        "\n"
        "[logging]\n"
        # info keeps a request trail for phone-sync debugging (the log is 0600).
        "level = info\n"
    )


def write_config(path: Path | str, host: str, port: int, directory: Path) -> Path:
    """Write the Radicale config (utf-8) and return its path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(config_content(host, port, Path(directory)))
    return path


def spawn(config_path: Path | str, directory: Path | str) -> tuple[subprocess.Popen, object]:
    """Start Radicale as a child of this interpreter; returns (process, log).

    ``sys.executable -m radicale`` keeps the child on the same venv as the
    app on every OS (no shell, no PATH lookup).
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    log_handle = open(directory / "radicale.log", "ab")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "radicale", "--config", str(config_path)],
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            cwd=str(directory),
        )
    except Exception:
        log_handle.close()
        raise
    return proc, log_handle


def stop_process(proc: subprocess.Popen | None, log_handle=None) -> None:
    """Terminate (then kill) the child and close its log handle."""
    try:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    finally:
        if log_handle is not None:
            try:
                log_handle.close()
            except Exception:
                pass


def wait_until_ready(host: str, port: int, proc: subprocess.Popen | None = None,
                     timeout: float = 15.0) -> bool:
    """Poll the TCP port until Radicale accepts connections (or timeout)."""
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with socket.create_connection((host, int(port)), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def ensure_default_calendar(directory: Path | str, username: str, calendar_id: str = "pisynapse") -> bool:
    """Create the user's default VCALENDAR collection if it is missing.

    A freshly added DAVx5 account with zero calendars shows an empty list, so
    every piSynapse user gets one. Radicale's multifilesystem layout is
    ``collection-root/<user>/<calendar>/.Radicale.props`` where the props JSON
    carries ``{"tag": "VCALENDAR"}``. Idempotent; returns True when created.
    """
    name = (username or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return False
    cal = Path(directory) / "collection" / "collection-root" / name / calendar_id
    props = cal / ".Radicale.props"
    if props.exists():
        return False
    cal.mkdir(parents=True, exist_ok=True)
    props.write_text('{"tag": "VCALENDAR"}', encoding="utf-8")
    return True


async def ensure_default_calendars(directory: Path) -> int:
    made = 0
    for name, _hash in await db_users():
        for cal_id in ("pisynapse", "pisynapse-notes"):
            try:
                if ensure_default_calendar(directory, name, cal_id):
                    made += 1
            except OSError as e:
                logger.warning("Default calendar for %s failed: %s", name, e)
    return made


async def start_embedded() -> subprocess.Popen | None:
    """Start the managed server (lifespan startup). No-op under pytest/off."""
    global _process, _log_handle
    if not embedded_enabled() or _under_pytest():
        return None
    if _process is not None and _process.poll() is None:
        return _process
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    config_path = write_config(directory / "config", caldav_host(), caldav_port(), directory)
    await regenerate_auth_file(directory / "users")
    _process, _log_handle = spawn(config_path, directory)
    try:
        made = await ensure_default_calendars(directory)
        if made:
            logger.info("Provisioned %d default CalDAV calendar(s)", made)
    except Exception as e:  # provisioning must never block startup
        logger.warning("Default CalDAV calendar provisioning failed: %s", e)
    logger.info(
        "Embedded CalDAV (Radicale) started on %s:%s (data: %s)",
        caldav_host(), caldav_port(), directory,
    )
    return _process


async def stop_embedded() -> None:
    """Stop the managed server (lifespan shutdown)."""
    global _process, _log_handle
    proc, handle = _process, _log_handle
    _process, _log_handle = None, None
    if proc is not None:
        stop_process(proc, handle)
        logger.info("Embedded CalDAV (Radicale) stopped.")


def is_running() -> bool:
    return _process is not None and _process.poll() is None


def status(hostname: str | None = None) -> dict:
    """Small state payload for the settings UI."""
    host = caldav_host()
    if host in ("0.0.0.0", "::", ""):
        host = hostname or "localhost"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return {
        "enabled": embedded_enabled(),
        "url": f"http://{host}:{caldav_port()}/",
        "running": is_running(),
    }
