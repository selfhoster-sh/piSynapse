"""Jump-to-latest button (2026-12-18, user request).

While the reader is scrolled away from the bottom of a chat, a circular
down-arrow appears above the composer; clicking it returns to the newest
message. Static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_button_in_both_shells_and_wired():
    for shell in ("web.html", "app.html"):
        html = (ROOT / "static" / shell).read_text(encoding="utf-8")
        assert 'id="scroll-bottom-btn"' in html
        assert 'onscroll="_updateScrollBtn()"' in html
        assert 'onclick="scrollToBottom()"' in html
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _updateScrollBtn" in js
    assert "function scrollToBottom" in js
    assert "prefers-reduced-motion: reduce" in js


def test_button_styling():
    css = UI_CSS.read_text(encoding="utf-8")
    rule = css[css.index("#scroll-bottom-btn{"):]
    rule = rule[:rule.index("}")]
    assert "border-radius:var(--md-shape-full)" in rule
    assert "pointer-events:auto" in rule
