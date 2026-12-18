"""Think toggle hover regression (field report 2026-12-18).

Toggling think on->off leaves the button focused. The hover rules used
:hover:not(:focus), so moving the pointer back over the button showed no
hover feedback (glass glow/background and base hover both dead). Think
controls now use plain :hover (active state still wins while think is on).
"""
from pathlib import Path

UI_CSS = Path(__file__).resolve().parent.parent / "static" / "ui.css"


def test_think_hover_rules_ignore_focus_lock():
    css = UI_CSS.read_text(encoding="utf-8")
    assert ".inline-think-btn:hover:not(:focus)" not in css
    assert ".think-split:hover:not(:focus)" not in css
    assert ".think-bolt:hover:not(:focus)" not in css
    assert ".think-caret:hover:not(:focus)" not in css
    assert ".inline-think-btn:hover{" in css
    assert ".think-split:hover{" in css
    assert ".think-bolt:hover,.think-caret:hover{" in css


def test_glass_think_hover_preserves_active_state():
    css = UI_CSS.read_text(encoding="utf-8")
    # Glass hover rules exist and skip the active button so the accent
    # "think on" look is not replaced by hover styling.
    assert css.count("body.glass-mode .inline-think-btn:hover:not(.active)") >= 2
    assert "body.glass-mode .inline-think-btn:hover:not(:focus)" not in css


def test_glass_think_halves_not_double_frosted():
    css = UI_CSS.read_text(encoding="utf-8")
    # The halves live inside the frosted split; a second backdrop-filter each
    # stacked the frost and looked permanently pressed (field report 2026-12-18).
    assert "body.glass-mode .think-bolt," not in css
    assert "body.glass-mode .think-caret," not in css
    # Active state is painted once, by the split.
    assert ".inline-think-btn.active{color:var(--md-sys-color-primary)}" in css
