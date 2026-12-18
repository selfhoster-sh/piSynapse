"""Settings appearance labels: openSettings rebuilds the panel HTML, so every
label element must be populated there (applyLang runs before the modal exists).
Field report 2026-12-18: the language select rendered with an empty label.
"""
from pathlib import Path

UI_JS = Path(__file__).resolve().parent.parent / "static" / "ui.js"


def _fn_body(src: str, marker: str) -> str:
    start = src.index(marker)
    brace = src.index("{", start)
    depth = 0
    for i in range(brace, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[brace:i + 1]
    raise AssertionError(f"unterminated {marker}")


def test_open_settings_populates_language_label():
    body = _fn_body(UI_JS.read_text(encoding="utf-8"), "async function openSettings()")
    assert "getElementById('lbl-lang-select')" in body
    assert "textContent = t('langLabel')" in body
