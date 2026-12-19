"""Topbar title caret (2026-12-18, user request): ChatGPT-style title chip.

The chat title gets a small chevron that opens the same session menu
(pin / rename / delete) as the sidebar row; it only exists once a chat is
open. Static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_title_caret_markup_in_both_shells():
    for shell in ("web.html", "app.html"):
        html = (ROOT / "static" / shell).read_text(encoding="utf-8")
        assert 'id="sess-title-caret"' in html
        assert "openCurrentSessionMenu(event)" in html


def test_title_caret_logic_reuses_session_menu():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function openCurrentSessionMenu" in js
    assert "openSessMenu(currentSid, document.getElementById('sess-title-caret'))" in js
    assert "function _syncSessionChrome" in js
    assert js.count("_syncSessionChrome()") >= 4


def test_title_caret_hidden_without_session():
    css = UI_CSS.read_text(encoding="utf-8")
    assert ".title-caret{display:none" in css
    assert "body.has-session .title-caret{display:inline-flex}" in css


def test_topbar_new_chat_moved_to_rail():
    css = UI_CSS.read_text(encoding="utf-8")
    # The pencil is hidden on desktop (the collapsed rail carries it) ...
    start = css.index("@media(min-width:721px){")
    block = css[start:css.index("\n}", start)]
    assert ".top-new-btn{display:none}" in block
    # ... and the rail's new-chat button uses the compose glyph.
    for shell in ("web.html", "app.html"):
        html = (ROOT / "static" / shell).read_text(encoding="utf-8")
        rail = html[html.index('id="rail-new"'):]
        rail = rail[:rail.index("</button>")]
        assert "M22 13.5A6.5" in rail  # compose bubble path


def test_non_glass_topbar_fades():
    css = UI_CSS.read_text(encoding="utf-8")
    rule = css[css.index("body:not(.glass-mode) #topbar{"):]
    rule = rule[:rule.index("}")]
    assert "linear-gradient(to bottom" in rule and "transparent 100%" in rule
