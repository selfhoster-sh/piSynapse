"""Web search UI surfaces: pill labels (tr/en), short chip name, group label.

The UI is vanilla JS with no build step, so the static strings are the
contract - the same style as the other test_ui_* guards.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_JS = (ROOT / "static" / "ui.js").read_text(encoding="utf-8")


def test_tool_pill_labels_exist_in_both_languages():
    assert 'web_search:"Web\'de arıyorum"' in UI_JS
    assert "web_search:'Searching the web'" in UI_JS


def test_short_chip_name_in_both_languages():
    # TOOL_SHORT carries a compact name for the multi-tool correction chips.
    assert UI_JS.count("web_search:'Web'") == 2


def test_group_label_in_both_languages():
    assert UI_JS.count("web:'Web'") == 2


def test_pill_row_contract_unchanged():
    # The tool event still renders through the generic toolLabel(name) path;
    # no data-* / class contract was renamed for web search.
    assert "function toolLabel(n){ return (TOOL_LABELS[lang] && TOOL_LABELS[lang][n]) || n; }" in UI_JS
    assert '<span class="tspin"></span><span class="tlab"></span>' in UI_JS
