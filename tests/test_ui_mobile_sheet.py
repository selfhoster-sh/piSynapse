"""Mobile composer sheet (2026-12-18, user request).

Phones get ChatGPT-style "+" actions (Camera / Photos / Thinking) instead of
the inline attach + think controls; the Thinking row swaps the sheet into the
effort picker. Desktop keeps the inline split control. Static guards.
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


def test_sheet_logic():
    js = UI_JS.read_text(encoding="utf-8")
    for fn in ("function openMobSheet", "function closeMobSheet", "function mobPick",
               "function _renderMobPicker", "function mobSetThink"):
        assert fn in js
    assert "setThinkEffort(effort)" in js
    assert "THINK_LEVELS.map" in js


def test_mobile_only_layout():
    css = UI_CSS.read_text(encoding="utf-8")
    start = css.index("@media (max-width:768px){\n  /* The sheet owns attach")
    block = css[start:start + 400]
    assert "#attach-btn{display:none}" in block
    assert ".think-wrap{display:none}" in block
    assert "#mob-plus-btn{display:flex}" in block
    assert "#mob-plus-btn{display:none}" in css
    assert ".mob-sheet-panel{" in css
