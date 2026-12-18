"""Session row actions (sidebar redesign, 2026-12-18, user request).

Each chat row shows the title with a trailing pin toggle + "more" menu
(Pin / Rename / Delete) on hover, replacing the old always-top trash icon.
Static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_row_has_pin_and_menu_actions():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _sessActionsHtml" in js
    assert "sess-pin-btn" in js and "sess-menu-btn" in js
    assert "openSessMenu(" in js and "toggleSessionPin(" in js and "renameSession(" in js
    assert "data-act=\"pin\"" in js and "data-act=\"rename\"" in js and "data-act=\"delete\"" in js
    # The old standalone trash button is gone (delete now lives in the menu).
    assert 'class="sess-del"' not in js
    assert ".sess-del" not in UI_CSS.read_text(encoding="utf-8")


def test_row_actions_centered_and_circular():
    css = UI_CSS.read_text(encoding="utf-8")
    block = css[css.index(".sess-actions{"):]
    block = block[:block.index("}")]
    # Vertically centered on the title row instead of pinned to the top.
    assert "top:50%" in block and "transform:translateY(-50%)" in block
    for sel in (".sess-pin-btn,", ".sess-menu-btn{"):
        rule = css[css.index(sel):]
        rule = rule[:rule.index("}")]
        assert "border-radius:var(--md-shape-full)" in rule


def test_menu_survives_glass_and_effects_lite():
    css = UI_CSS.read_text(encoding="utf-8")
    assert ".sess-menu{" in css
    assert "body.glass-mode .sess-menu-btn" in css
    assert "html.effects-lite .sess-menu-btn" in css


def test_pinned_rows_keep_pin_visible():
    css = UI_CSS.read_text(encoding="utf-8")
    assert ".sess-item.pinned .sess-actions{opacity:1;pointer-events:auto}" in css
    assert ".sess-pin-btn.on{" in css


def test_open_menu_keeps_row_actions_visible():
    js = UI_JS.read_text(encoding="utf-8")
    css = UI_CSS.read_text(encoding="utf-8")
    assert "_sessMenuRow.classList.add('menu-open')" in js
    assert "_sessMenuRow.classList.remove('menu-open')" in js
    assert ".sess-item.menu-open .sess-time{opacity:0}" in css
    assert ".sess-item.menu-open .sess-actions{opacity:1;pointer-events:auto}" in css


def test_rename_uses_in_app_modal_not_prompt():
    js = UI_JS.read_text(encoding="utf-8")
    assert "prompt(t('renamePrompt')" not in js
    assert "tool: 'rename_session'" in js
    assert "action.tool==='rename_session'" in js
    assert "tool === 'rename_session'" in js
    # Enter confirms, Escape cancels, empty names disable the action.
    assert "e.key==='Enter'" in js and "e.key==='Escape'" in js
    assert "okBtn.disabled=!inp.value.trim()" in js
    # Counter mirrors the input length against the 100-char server cap.
    assert "inp.setAttribute('maxlength','100')" in js
