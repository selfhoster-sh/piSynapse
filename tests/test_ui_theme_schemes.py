"""Theme-scheme pins (user request 2026-12-18): single true-black dark scheme.

Light mode was removed and the dark/AMOLED split was collapsed into one
true-black (AMOLED) base palette, so glass mode can no longer render two
near-identical dark variants. These are static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_light_scheme_removed():
    css = UI_CSS.read_text(encoding="utf-8")
    js = UI_JS.read_text(encoding="utf-8")
    assert "theme-light" not in css
    assert "modeLight" not in js
    assert 'data-mode="light"' not in js
    # Stored 'light' must fall back to dark, not re-enable a light branch.
    assert "mode === 'light'" not in js
