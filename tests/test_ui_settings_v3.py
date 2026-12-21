"""Settings v3 (2026-12-19, user request: rewrite the settings screen).

Five pages instead of seven, rarely-touched server keys folded behind one
"Advanced settings" expander, and a single-column row layout. The registry
and save/dirty logic stay; this guards the new structure.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_JS = ROOT / "static" / "settings.js"
SETTINGS_CSS = ROOT / "static" / "settings.css"
UI_JS = ROOT / "static" / "ui.js"


def test_advanced_page_folded_into_assistant():
    js = SETTINGS_JS.read_text(encoding="utf-8")
    assert "{ id:'advanced'" not in js
    assert "const advanced = page === 'advanced';" in js
    assert "if (advanced) { page = 'assistant'; section = 'Advanced'; }" in js
    assert 'class="ps-adv"' in js
    assert "psAdvanced" in UI_JS.read_text(encoding="utf-8")


def test_search_opens_the_expander():
    js = SETTINGS_JS.read_text(encoding="utf-8")
    assert "if (det.querySelector('.ps-row:not([hidden])')) det.open = true;" in js


def test_single_column_layout_and_mobile_sheet():
    css = SETTINGS_CSS.read_text(encoding="utf-8")
    assert ".ps-row{display:flex;flex-direction:column" in css
    assert "@media (max-width:680px)" in css
    assert ".ps-nav{flex-direction:column" in css


def test_role_comes_from_config():
    # settings.js reads window._isAdmin; the bootstrap config must provide it.
    js = UI_JS.read_text(encoding="utf-8")
    assert "window._isAdmin = config.is_admin !== false;" in js
    py = (ROOT / "routers" / "config.py").read_text(encoding="utf-8")
    assert '"is_admin"' in py


def test_phone_drilldown():
    js = SETTINGS_JS.read_text(encoding="utf-8")
    css = SETTINGS_CSS.read_text(encoding="utf-8")
    assert "function psBack()" in js
    assert "document.body.classList.add('ps-drill')" in js
    assert "document.body.classList.remove('ps-drill'); // phones start" in js
    assert "body.ps-drill .ps-rail{display:none}" in css
    assert "body.ps-drill .ps-main{display:flex}" in css


def test_app_scrollbar():
    # One themed thin bar globally (ui.css), not the browser's wide slab.
    css = (ROOT / "static" / "ui.css").read_text(encoding="utf-8")
    assert "scrollbar-width:thin" in css
    assert "::-webkit-scrollbar{width:8px;height:8px}" in css
    assert "::-webkit-scrollbar-track{background:transparent}" in css


def test_local_context_knob_hidden_on_groq():
    """Groq's context window comes from the provider; the local knob is ignored."""
    js = SETTINGS_JS.read_text(encoding="utf-8")
    assert "key === 'LLM_NUM_CTX'" in js
    assert "(data.LLM_BACKEND || {}).value" in js
