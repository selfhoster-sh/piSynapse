"""Sidebar toggle placement (2026-12-18, user request).

Desktop: the menu toggle is pinned to the window's top-left corner
(Gemini-style) and stays there whether the sidebar is open or closed.
Mobile: unchanged in-topbar button that opens the drawer.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"


def test_desktop_toggle_fixed_in_corner():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "#logo-btn{position:fixed;left:10px;top:10px" in css
    start = css.index("@media(min-width:769px){")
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
