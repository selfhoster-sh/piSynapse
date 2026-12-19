"""Sidebar local stores + collapsed icon rail (2026-12-19).

The sidebar surfaces the local notes / tasks / calendar stores through the
same one-view-at-a-time panel the memory list uses, and collapsing it on
desktop leaves a 64px icon rail instead of hiding it. Static guards: the UI
is CSS/JS only, so markup hooks, JS entry points and the rail CSS are the
contract.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def _shell(name):
    return (ROOT / "static" / name).read_text(encoding="utf-8")


def test_store_buttons_are_labelled_rows_under_new_chat():
    # Gemini-style feature entries (user request 2026-12-19), not tiny icons.
    for shell in ("web.html", "app.html"):
        html = _shell(shell)
        nav = html[html.index('class="sb-feature-nav"'):]
        nav = nav[:nav.index("</div>")]
        for kind, btn in (("notes", 'id="sb-notes-btn"'), ("tasks", 'id="sb-tasks-btn"'), ("events", 'id="sb-events-btn"')):
            assert btn in nav
            assert f'id="lbl-sb-{kind}"' in nav
        start = html.index('class="sb-label sb-chats-label"')
        row = html[start:html.index("</div>", start)]
        assert 'id="sb-notes-btn"' not in row


def test_store_panel_markup_in_both_shells():
    for shell in ("web.html", "app.html"):
        html = _shell(shell)
        assert 'id="sb-store-head"' in html
        assert 'id="sb-store-label"' in html
        assert 'id="store-back"' in html and 'onclick="closeStoreView()"' in html
        assert 'id="sidebar-store-list"' in html


def test_icon_rail_markup_in_both_shells():
    for shell in ("web.html", "app.html"):
        html = _shell(shell)
        aside = html[html.index('<aside id="sidebar">'):html.index("</aside>") + 9]
        assert 'id="sb-rail"' in aside
        for rail in ('rail-new', 'rail-notes', 'rail-tasks', 'rail-events', 'rail-mem', 'rail-settings'):
            assert f'id="{rail}"' in aside


def test_store_js_uses_the_local_store_api():
    js = UI_JS.read_text(encoding="utf-8")
    for fn in ("function openStoreView", "function closeStoreView", "async function loadStoreView",
               "async function createStoreItem", "async function toggleStoreTask",
               "function askDeleteStore", "function railOpen"):
        assert fn in js
    for path in ("'/stores/notes'", "'/stores/tasks'"):
        assert path in js
    # The events view requests an explicit month window.
    assert "/stores/events?" in js
    # Deletes go straight to the local stores, not through the LLM tool loop.
    assert "'/stores/notes/'" in js and "'/stores/tasks/'" in js and "'/stores/events/'" in js
    assert "tool === 'store_delete_note'" in js


def test_store_strings_are_localized_in_both_languages():
    js = UI_JS.read_text(encoding="utf-8")
    for key in ("notesTitle", "tasksTitle", "eventsTitle", "noNotes", "noTasks",
                "noEventsSidebar", "noteNewPh", "taskNewPh", "noteUntitled"):
        assert js.count(key + ":") >= 2, key
    assert "notesTitle:'Notlar'" in js and "notesTitle:'Notes'" in js
    assert "tasksTitle:'Görevler'" in js and "tasksTitle:'Tasks'" in js


def test_rail_css_replaces_hidden_sidebar_on_desktop_only():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "#sb-rail{display:none" in css
    desktop = css[css.index("@media(min-width:721px){"):]
    desktop = desktop[:desktop.index("\n}", desktop.index("body.sidebar-closed #topbar-right-widgets"))]
    assert "body.sidebar-closed #sidebar{transform:none;width:64px;min-width:64px}" in desktop
    assert "body.sidebar-closed #main{margin-left:64px}" in desktop
    assert "body.sidebar-closed #sb-rail{display:flex}" in desktop
    assert "body.sidebar-closed #sidebar #sidebar-scroll-container" in desktop
    # The <=720px drawer keeps its old behaviour: the rail never shows there.
    mobile = css[css.index("@media(max-width:720px){"):]
    mobile = mobile[:mobile.index("@media(min-width:721px)") if "@media(min-width:721px)" in mobile else len(mobile)]
    assert "body.sidebar-closed #sb-rail" not in mobile


def test_store_cards_share_the_glass_recipe():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "body.glass-mode .mem-card,\nbody.glass-mode .store-card," in css
    assert "body.glass-mode .rail-btn," in css
