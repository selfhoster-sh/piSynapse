"""Composer + sheet (2026-12-18, user request).

One "+" button (desktop and mobile) opens a sheet: Camera (web only, real
capture input), Photos, Thinking. The Thinking view hosts the existing
effort popover (slider bar, compact) instead of a level list. Attach is
retired. Static guards.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_plus_button_and_camera_input_in_both_shells():
    for shell in ("web.html", "app.html"):
        html = (ROOT / "static" / shell).read_text(encoding="utf-8")
        assert 'id="mob-plus-btn"' in html
        assert 'id="camera-input"' in html and 'capture="environment"' in html


def test_sheet_logic_hosts_slider():
    js = UI_JS.read_text(encoding="utf-8")
    for fn in ("function openMobSheet", "function closeMobSheet", "function mobPick",
               "function _renderMobPicker", "function mobPickerBack", "function _restoreThinkPopover"):
        assert fn in js
    # The picker reuses the one popover (slider + dots + hint) instead of a list.
    assert "pop.classList.add('in-sheet')" in js
    assert "host.appendChild(pop)" in js
    assert "wrap.appendChild(pop)" in js
    assert "#mob-sheet .mob-row.on" not in js
    # Camera row only where capture actually works (web).
    assert "matchMedia('(pointer:coarse)')" in js and "const camRow = canCapture" in js


def test_sheet_available_on_desktop_and_attach_retired():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "#attach-btn{display:none}" in css
    assert "#mob-plus-btn{display:none}" not in css
    # The think split is retired everywhere; the + menu is the only entry.
    assert "\n.think-wrap{display:none}" in css
    assert ".mob-sheet-panel{" in css
    assert ".think-popover.in-sheet{" in css
