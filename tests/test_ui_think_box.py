"""Think box (2026-12-18, user request): quiet text line, not a card.

Closed shows the elapsed time ("19s düşündü ›"), expanding reveals the full
reasoning; while thinking, the newest bold heading of the reasoning replaces
the generic "Düşünüyor…" label. Static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_box_is_borderless_text():
    css = UI_CSS.read_text(encoding="utf-8")
    rule = css[css.index(".think-box{"):]
    rule = rule[:rule.index("}")]
    assert "border:none" in rule and "background:none" in rule


def test_duration_label_and_live_heading():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _thoughtFor(secs)" in js
    assert "function _latestThinkHeading(text)" in js
    assert "_startTs = performance.now()" in js
    # Live reasoning updates the label from the newest bold heading.
    assert "_latestThinkHeading(fullReasoning) || t('thinkingLive')" in js
    # On completion the label carries the measured seconds.
    assert "_thoughtFor(secs)" in js


def test_live_label_fades_and_matches_stage_lines():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _setThinkLabel(box, txt)" in js
    assert "lab.classList.add('fading')" in js
    assert "_setThinkLabel(thinkBox, _latestThinkHeading(fullReasoning)" in js
    # Numbered/bulleted stage lines also count as headings.
    assert "\\d+[.)]" in js
    css = UI_CSS.read_text(encoding="utf-8")
    assert ".think-box .think-head .lab.fading{opacity:0}" in css


def test_fade_never_restarts_mid_swap():
    js = UI_JS.read_text(encoding="utf-8")
    assert "if(lab._fadeT || lab.textContent === txt) return;" in js
    assert "lab.textContent = lab._pending;" in js
