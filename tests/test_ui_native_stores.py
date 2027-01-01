"""Native (Capacitor) local stores + server sync UI wiring (2027-01-01).

Static guards: the web UI's /stores/* calls are routed to the Kotlin bridge
on native, the store-change event refreshes open views, onboarding validates
the server connection, and native settings expose a sync status box while
hiding server-only credential/MCP panels.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_JS = (ROOT / "static" / "ui.js").read_text(encoding="utf-8")
SETTINGS_JS = (ROOT / "static" / "settings.js").read_text(encoding="utf-8")


def test_native_api_routes_all_store_endpoints():
    for token in (
        "P().notesList()", "P().noteCreate(", "P().noteUpdate(", "P().noteDelete(",
        "P().tasksList(", "P().taskCreate(", "P().taskUpdate(", "P().taskDelete(",
        "P().eventsList(", "P().eventCreate(", "P().eventUpdate(", "P().eventDelete(",
        "P().storesStatus()", "P().syncNow()",
    ):
        assert token in UI_JS, token
    for path in ("/stores/notes", "/stores/tasks", "/stores/events", "/stores/status", "/stores/sync"):
        assert f"'{path}'" in UI_JS, path
    # Note ids are the local uid on native; PATCH/DELETE path segments are decoded.
    assert "_sp.startsWith('/stores/notes/')" in UI_JS
    assert "_sp.startsWith('/stores/events/')" in UI_JS


def test_widget_calendar_falls_back_to_local_events():
    start = UI_JS.index("if(method === 'GET' && path === '/widget/calendar'){")
    block = UI_JS[start:start + 700]
    assert "P().eventsList" in block
    assert "events: (r && r.events) || []" in block


def test_native_system_prompt_describes_local_stores():
    start = UI_JS.index("function _nativeSystem(){")
    block = UI_JS[start:start + 1800]
    assert "notes (notlar: list/read/create/update/delete/search)" in block
    assert "tasks (görevler: list/create/complete/delete/search)" in block
    assert "calendar (takvim: list/create)" in block
    assert "(Nextcloud)" not in block
    assert "save_memory" in block


def test_stores_changed_listener_is_wired():
    assert "function _initNativeStoresListener()" in UI_JS
    assert "_NATIVE.addListener('storesChanged'" in UI_JS
    assert "_initNativeStoresListener();" in UI_JS


def test_onboarding_validates_server_before_advancing():
    start = UI_JS.index("if(action === 'server'){")
    block = UI_JS[start:start + 1800]
    assert "values.SYNC_ALWAYS = 'on'" in block
    assert "_NATIVE.serverCheck()" in block
    assert "if(!chk || !chk.ok){ _obErr(" in block
    assert "await _NATIVE.syncNow()" in block


def test_native_settings_sync_box_and_hidden_server_only_panels():
    assert "if (d.control === 'serversync')" in SETTINGS_JS
    assert "id=\"server-sync-status\"" in SETTINGS_JS
    assert "async function loadServerSyncBox()" in SETTINGS_JS
    assert "async function nativeSyncNow()" in SETTINGS_JS
    assert "d.nativeOnly && !_NATIVE" in SETTINGS_JS
    assert "_NATIVE && (d.id === 'creds' || d.id === 'apps' || d.id === 'server_origin')" in SETTINGS_JS
    # Phone-only settings land on the right pages instead of Advanced/Other.
    for key in ("LLM_BACKEND_TYPE", "LLM_MTP", "SYNC_MODE", "SYNC_ALWAYS",
                "SERVER_URL", "SERVER_USER", "SERVER_API_KEY", "LLM_HISTORY_LIMIT"):
        assert f"{key}: [" in SETTINGS_JS, key
    for key in ("serverSyncTitle:", "serverSyncDesc:", "serverSyncNotConfigured:",
                "serverSyncPending:", "serverSyncIdle:", "serverSyncLast:", "serverSyncCounts:"):
        assert UI_JS.count(key) >= 2, key


def test_native_chat_sends_only_current_session_history():
    # New chats must not carry every previous session's messages (huge prefill
    # + cross-session context leak).
    old = "_nativeSSEResponse(Object.assign({}, _payload, { system: _nativeSystem(), messages: _nativeHistory.slice(-200) }))"
    assert old not in UI_JS
    assert "const _sessHist = (sid && _nativeSessionHistory[sid]) ? _nativeSessionHistory[sid] : [];" in UI_JS
    assert "messages: _sessHist.slice(-200)" in UI_JS


def test_native_ui_pauses_ambient_animations():
    css = (ROOT / "static" / "ui.css").read_text(encoding="utf-8")
    assert "document.documentElement.classList.add('native-app')" in UI_JS
    assert "html.native-app #aurora .ab{animation-play-state:paused!important}" in css
    assert "html.native-app .w-marquee .chip-track{animation:none!important;transform:none!important}" in css
    assert "html.native-app body.generating #aurora{display:none!important}" in css
    assert "html.native-app body.generating #sidebar{backdrop-filter:none!important" in css


def test_native_prewarms_tool_template():
    assert "_NATIVE.llmWarm({ system: _nativeSystem() })" in UI_JS


def test_native_settings_read_string_labels_and_hide_web_origin():
    assert "typeof entry.label === 'string'" in SETTINGS_JS
    assert "typeof entry.desc === 'string'" in SETTINGS_JS
    assert "d.id === 'server_origin'" in SETTINGS_JS
    assert "d.id === 'creds' || d.id === 'apps' || d.id === 'server_origin'" in SETTINGS_JS


def test_native_onboarding_copy_is_local_first():
    assert "if(_NATIVE){\n  STRINGS.tr.obTip1 = 'Her şey telefonunda" in UI_JS
    assert "STRINGS.tr.obS6T = 'Sunucu bağlantısı (opsiyonel)'" in UI_JS
    assert "STRINGS.en.obS6T = 'Server connection (optional)'" in UI_JS
    assert "STRINGS.en.obTip1 = 'Everything stays on your phone" in UI_JS
    # Local calendar no longer needs the system calendar permission.
    assert "{k:'calendar', label: t('obPermCal')" not in UI_JS
    assert "const want = ['microphone','location']" in UI_JS


def test_native_suppresses_bridge_console_payloads():
    assert "Capacitor's JS bridge logs every plugin result" in UI_JS
    assert "['log','debug','info','dir','table','group','groupCollapsed','groupEnd']" in UI_JS
