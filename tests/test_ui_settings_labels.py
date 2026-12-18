"""Settings appearance labels (2026-12-19, post settings-shell merge).

The settings screen is registry-driven (static/settings.js): each row names
a labelKey, so the language row can no longer render without its label.
The old inline openSettings() in ui.js is gone.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_JS = ROOT / "static" / "settings.js"
UI_JS = ROOT / "static" / "ui.js"


def test_language_row_declares_its_label():
    js = SETTINGS_JS.read_text(encoding="utf-8")
    assert "id:'lang', control:'select', labelKey:'langLabel'" in js


def test_every_standard_control_has_a_label_key():
    import re
    js = SETTINGS_JS.read_text(encoding="utf-8")
    rows = re.findall(r"\{ page:'[^']+', section:'[^']*', id:'[^']+'[^\n]*", js)
    assert rows, "registry rows not found"
    # readonly/apikey/identity/admin rows draw their own headers.
    standard = [r for r in rows if re.search(r"control:'(select|switch|swatches)'", r)]
    assert standard
    missing = [r for r in standard if "labelKey:" not in r]
    assert not missing, missing


def test_inline_settings_opener_removed():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function openSettings(" not in js
