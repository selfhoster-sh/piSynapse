"""S3 hardening regressions from the 2026-12-19 audit (O1-O12).

Each test pins one item of docs/security-audit-2026-12-19.md §3 "Open /
accepted residual". Kept in one module so the audit trail maps 1:1 to tests.
"""

import re
from pathlib import Path

from fastapi.testclient import TestClient

import main as mainmod

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


def _fn_body(src: str, name: str) -> str:
    start = src.index("function " + name)
    brace = src.index("{", start)
    depth = 0
    for i in range(brace, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[brace:i + 1]
    raise AssertionError(f"unterminated function {name}")


# ── O1: no API key in web localStorage + CSP ────────────────────────────────


def test_shells_have_no_inline_script_blocks():
    for name in ("web.html", "app.html", "index.html"):
        html = (STATIC / name).read_text(encoding="utf-8")
        for m in re.finditer(r"<script\b[^>]*>", html):
            assert "src=" in m.group(0), f"{name}: inline script block {m.group(0)!r}"


def test_csp_header_present_and_strict():
    client = TestClient(mainmod.app, base_url="http://localhost")
    r = client.get("/static/web.html")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    # Inline onclick= handlers stay allowed, injected <script> elements do not.
    assert "script-src-attr 'unsafe-inline'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe-eval" not in csp
    assert "script-src 'self' 'unsafe-inline'" not in csp


def test_web_shell_never_persists_api_key():
    src = (STATIC / "ui.js").read_text(encoding="utf-8")
    body = _fn_body(src, "setApiKey")
    # Only the native branch may write the key to storage.
    assert "if(_NATIVE)" in body
    assert "localStorage.setItem('ps_api_key'" in body
    # Web purges a key left by older builds.
    assert "localStorage.removeItem('ps_api_key')" in body


def test_web_shell_purges_legacy_stored_key_at_boot():
    src = (STATIC / "ui.js").read_text(encoding="utf-8")
    assert "if(!_NATIVE){ try{ localStorage.removeItem('ps_api_key'); }catch(e){} }" in src


# ── O2: raw user messages in INFO logs ──────────────────────────────────────


def test_log_preview_is_bounded():
    from utils import LOG_PREVIEW_CHARS, log_preview

    out = log_preview("a" * 60 + "TAIL-MARKER", limit=LOG_PREVIEW_CHARS)
    assert "TAIL-MARKER" not in out
    assert len(out) <= LOG_PREVIEW_CHARS + 3  # repr quotes + ellipsis


def test_intent_info_log_never_carries_the_full_message(monkeypatch, caplog):
    import asyncio
    import logging

    import llm.intent as intentmod

    long_msg = "kisa bas " + "GIZLI" * 40

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(intentmod, "_audit_intent", noop)
    monkeypatch.setattr(intentmod, "_hit_groups", lambda m: {"notes", "tasks"})
    with caplog.at_level(logging.INFO, logger="piSynapse"):
        asyncio.run(intentmod._classify_intent(long_msg))
    text = caplog.text
    # Routing signal kept, message body dropped beyond the bounded preview.
    assert "Multi-domain keyword hits" in text
    assert "GIZLI" * 10 not in text


# ── O4: dead fail-open key→user resolver ────────────────────────────────────


def test_fail_open_key_resolver_is_gone():
    """Unknown keys must never resolve to the default user: the only key
    resolver is the DB-backed resolve_user_by_key (fail-closed).
    """
    import config

    assert not hasattr(config, "get_user_id_for_key")
    assert not hasattr(config, "_API_KEY_USER_MAP")


# ── O6: piServe hardening ──────────────────────────────────────────────────


def test_litert_auth_headers_follow_config(monkeypatch):
    import config
    from llm.utils import litert_auth_headers

    monkeypatch.setattr(config, "PISERVE_ADMIN_TOKEN", "")
    assert litert_auth_headers() == {}
    monkeypatch.setattr(config, "PISERVE_ADMIN_TOKEN", "tok-123")
    assert litert_auth_headers() == {"X-Admin-Token": "tok-123"}


# ── O9: constant-time user lookup on login ─────────────────────────────────


def test_unknown_user_still_pays_one_bcrypt_check(monkeypatch):
    import asyncio

    import bcrypt

    import db as dbmod

    seen = []
    real = bcrypt.checkpw
    monkeypatch.setattr(bcrypt, "checkpw", lambda pw, h: seen.append(h) or real(pw, h))
    assert asyncio.run(dbmod.verify_password(None, "whatever")) is False
    assert asyncio.run(dbmod.verify_password("no-such-user", "whatever")) is False
    assert len(seen) == 2  # one dummy hash check each: no existence oracle


# ── O12: registration closed by default ────────────────────────────────────


def test_registration_closed_by_default():
    import config
    import install

    assert config.SETTINGS_SCHEMA["REGISTRATION_OPEN"]["default"] == "off"
    assert "REGISTRATION_OPEN=off" in Path(install.__file__).read_text(encoding="utf-8")
    assert "REGISTRATION_OPEN=off" in (ROOT / "example.env").read_text(encoding="utf-8")
