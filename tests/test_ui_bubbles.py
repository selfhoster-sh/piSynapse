"""Message bubbles (2026-12-18, user request): only user turns are boxed.

Assistant answers render as plain text on the page background; the user's
own messages keep the tonal bubble. Static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def _rule(css: str, selector: str) -> str:
    start = css.index(selector)
    return css[start:css.index("}", start)]


def test_assistant_bubble_has_no_box():
    css = UI_CSS.read_text(encoding="utf-8")
    rule = _rule(css, ".msg-group.assistant .bubble{")
    assert "background:none" in rule
    assert "border-radius:0" in rule


def test_user_bubble_kept():
    css = UI_CSS.read_text(encoding="utf-8")
    rule = _rule(css, ".msg-group.user .bubble{")
    assert "background:var(--md-sys-color-primary-container)" in rule


def test_high_contrast_outline_only_on_user_bubble():
    css = UI_CSS.read_text(encoding="utf-8")
    start = css.index("@media (prefers-contrast: more)")
    block = css[start:css.index("\n}", start)]
    assert ".msg-group.user .bubble{outline" in block
    assert ".msg-group.assistant .bubble{outline" not in block
