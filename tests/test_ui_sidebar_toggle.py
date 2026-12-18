"""Sidebar toggle placement (2026-12-18, user request).

Desktop: the menu toggle is pinned to the window's top-left corner
(Gemini-style) and stays there whether the sidebar is open or closed.
Mobile: unchanged in-topbar button that opens the drawer.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_desktop_toggle_fixed_in_corner():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "#logo-btn{position:fixed;left:10px;top:6px" in css
    start = css.index("@media(min-width:1025px){")
    block = css[start:css.index("\n}", start)]
    assert "#logo-btn{position:fixed" in block
    assert "#topbar{z-index:70" in block
    # The header and topbar leave room so nothing sits under the toggle.
    assert ".sb-head .sb-top-controls{padding-left:40px}" in css
    assert "padding-left:56px} /* above the fixed sidebar" in css


def test_mobile_toggle_unchanged():
    css = UI_CSS.read_text(encoding="utf-8")
    start = css.index("@media(max-width:768px){")
    block = css[start:start + 3000]
    assert "#logo-btn{position:fixed" not in block


def test_drawer_breakpoint_is_1024():
    css = UI_CSS.read_text(encoding="utf-8")
    js = UI_JS.read_text(encoding="utf-8")
    # Narrow windows overlay the sidebar instead of squeezing the chat.
    assert "@media(max-width:1024px){" in css
    assert "@media(min-width:1025px){" in css
    assert "window.innerWidth <= 1024" in js
