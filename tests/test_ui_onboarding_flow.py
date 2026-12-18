"""Web onboarding flow (2026-12-18, user request: flow + address + signup).

Register: account (tabs + inline validation + server address) -> key
ceremony -> optional connections (city/mail/Nextcloud accordions) -> tour.
Login: account tab only, then straight in. The native wizard steps are
untouched. Static guards.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_JS = ROOT / "static" / "ui.js"
UI_CSS = ROOT / "static" / "ui.css"


def test_web_flow_is_short():
    js = UI_JS.read_text(encoding="utf-8")
    assert "const WEB_STEPS_REGISTER = ['start','keyceremony','setup','tour'];" in js
    assert "const WEB_STEPS_LOGIN = ['start'];" in js
    # Native wizard unchanged.
    assert "['s1','s2','s3','s6','s4','s5']" in js


def test_start_step_has_tabs_inline_error_and_address():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function pickWebPath(path)" in js
    assert "_ob.step = 0;" in js
    assert 'class="ob-tabs"' in js
    assert 'id="ob-err"' in js and "function _obErr(msg)" in js
    assert "function obCopyAddr()" in js
    assert "obAddrHint" in js and "obCopyAddr" in js


def test_setup_step_combines_optional_connections():
    js = UI_JS.read_text(encoding="utf-8")
    assert "if(action === 'setup')" in js
    for fid in ("ob-city2", "ob-mail-address", "ob-nc-url"):
        assert f'id="{fid}"' in js
    assert "obSetupSkip" in js and "obSetupSave" in js


def test_onboarding_styles():
    css = UI_CSS.read_text(encoding="utf-8")
    for sel in (".ob-tabs{", ".ob-tab{", ".ob-err{", ".ob-addr{", ".ob-acc{"):
        assert sel in css
