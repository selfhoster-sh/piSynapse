"""Pins for the web login/register flows (field report 2026-12-18).

A registration POST that failed with a server error (501 from a static file
server) surfaced as "Invalid key" — misleading. The login overlay's
quick-register also created a passwordless account and kept the key in
storage without ever showing it; registration now routes through the full
onboarding register flow (password + one-time key ceremony), and password
logins clear any stale stored key so the session cookie is the credential.
"""
from pathlib import Path

UI_JS = Path(__file__).resolve().parent.parent / "static" / "ui.js"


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


def test_overlay_register_uses_full_onboarding_flow():
    body = _fn_body(UI_JS.read_text(encoding="utf-8"), "loginRegister")
    # No passwordless quick-register against /users/register from the overlay.
    assert "/users/register" not in body
    assert "pickWebPath('register')" in body
    assert "'onboard'" in body


def test_register_server_errors_do_not_claim_invalid_key():
    src = UI_JS.read_text(encoding="utf-8")
    # The onboarding register catch must surface a connection/server error,
    # never the key-verification message.
    assert "catch(e){ toast(t('loginInvalidKey'), true); return; }" not in src
    assert "catch(e){ toast(t('connErr'), true); return; }" in src


def test_password_logins_clear_stale_stored_key():
    src = UI_JS.read_text(encoding="utf-8")
    for fn in ("loginWithPassword", "obLoginSubmit"):
        body = _fn_body(src, fn)
        assert "setApiKey('')" in body, f"{fn} must clear a stale ps_api_key"
