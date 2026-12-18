"""Message timestamps (2026-12-18, user request).

Minimal view is the only view; per-message timestamps are gone. A day
divider appears above a message only when the previous one is more than a
day older. Static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_minimal_view_is_default_and_not_configurable():
    js = UI_JS.read_text(encoding="utf-8")
    assert "let minimal = true;" in js
    assert "minimal-toggle" not in js
    assert "minimalLabel" not in js and "minimalDesc" not in js


def test_no_per_message_timestamps():
    js = UI_JS.read_text(encoding="utf-8")
    assert '<span class="ts">' not in js
    assert "layoutTimestamps();" not in js  # no call left in refreshLastState


def test_day_divider_only_for_long_gaps():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _maybeDateSeparator" in js
    assert "gap <= 86400000" in js
    assert "msg-date-sep" in UI_CSS.read_text(encoding="utf-8")
    assert "_lastMsgTs = null" in js  # reset per conversation
