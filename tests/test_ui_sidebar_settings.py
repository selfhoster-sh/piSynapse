"""Settings entry placement (2026-12-18, user request).

The settings gear moved from the sidebar header into the footer, on the
right of the memory row. Static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"


def test_settings_button_lives_in_footer_row():
    for shell in ("web.html", "app.html"):
        html = (ROOT / "static" / shell).read_text(encoding="utf-8")
        head = html[html.index('class="sb-top-controls"'):html.index("</div>", html.index('class="sb-top-controls"'))]
        footer = html[html.index('class="sb-footer"'):]
        footer = footer[:footer.index("</aside>")]
        assert 'id="settings-btn"' not in head
        assert 'id="settings-btn"' in footer
        assert 'class="sb-footer-row"' in footer


def test_footer_row_styles():
    css = UI_CSS.read_text(encoding="utf-8")
    assert ".sb-footer-row{display:flex;align-items:center;gap:6px}" in css
    assert ".sb-footer-row #settings-btn{" in css
