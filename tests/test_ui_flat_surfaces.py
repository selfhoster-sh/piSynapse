"""Flat surfaces (2026-12-18, user request): no separator hairlines.

The sidebar edge, header underline, footer rule, topbar underline and the
composer border are gone in both normal and glass mode.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
_BORDER = re.compile(r"border(?:-(?:top|right|bottom|left))?:\s*(?!none)")


def _rule(css: str, selector: str) -> str:
    start = css.index(selector)
    return css[start:css.index("}", start)]


def test_no_separator_borders():
    css = UI_CSS.read_text(encoding="utf-8")
    for selector in ("#sidebar{", ".sb-head{", ".sb-footer{", "#topbar{", "#input-container{"):
        rule = _rule(css, selector)
        assert not _BORDER.search(rule), (selector, rule)


def test_glass_topbar_has_no_border_color():
    css = UI_CSS.read_text(encoding="utf-8")
    rule = _rule(css, "body.glass-mode #topbar{")
    assert "border-bottom-color" not in rule
