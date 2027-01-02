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
    end = UI_JS.index("// MASTER→SLAVE", start)
    block = UI_JS[start:end]
    # Compact prompt: tool schemas carry the per-tool descriptions now; the
    # static system prompt only needs language rule, local-first framing,
    # hatch marker and untrusted-data warning (smaller preface = faster TTFT).
    assert "LANGUAGE RULE" in block
    assert "EVIDENCE STANDARD" in block
    assert "This is the local Android app" in block
    assert "open AUTOMATICALLY" in block
    # Server parity + untrusted framing + no static hatch invitation.
    assert "TOOL_NEEDED" not in block
    assert "<untrusted-data>" in block
    assert "do not invent facts" in block.lower() or "Do not invent facts" in block
    assert "(Nextcloud)" not in block


def test_markdown_engine_bundled_and_bare_latex_cleaned():
    root = Path(__file__).resolve().parent.parent
    assert (root / "static/vendor/marked.min.js").is_file()
    assert (root / "static/vendor/dompurify.min.js").is_file()
    app = (root / "static/app.html").read_text(encoding="utf-8")
    assert 'src="vendor/marked.min.js"' in app
    assert 'src="vendor/dompurify.min.js"' in app
    assert "function renderMd(raw)" in UI_JS
    assert "Bare LaTeX commands emitted without $ delimiters" in UI_JS
    assert "\\\\text|mathrm|mathbf" in UI_JS or "text|mathrm|mathbf" in UI_JS
    assert "function parseMath(s)" in UI_JS


def test_native_local_safety_ui_contracts():
    # Local confirm gate keeps the stream open and resolves via toolConfirm;
    # cancel aborts the pending confirm; audit/feedback updates persist into
    # local history metadata; group picker normalizes keys and centers on phones.
    assert "if(data.confirm.local)" in UI_JS
    assert "toolConfirm({audit_id: localId, confirm:true, params: params})" in UI_JS
    assert "toolConfirm({audit_id: act.audit_id, confirm:false})" in UI_JS
    assert "postHatch" not in UI_JS  # Kotlin-side marker name must not leak into JS
    assert "function _nativeUpdateAudit(auditId, patch)" in UI_JS
    assert "function _nativeUpdateMsgFeedback(mid, value, note)" in UI_JS
    assert "_nativeUpdateAudit(a.audit,{confirmed_at:" in UI_JS
    assert "_nativeUpdateAudit(auditId,{corrected_at:" in UI_JS
    assert "panel.scrollIntoView({block:'center', behavior:'smooth'})" in UI_JS
    assert "if(g && typeof g==='object') return String(g.key" in UI_JS
    # Local abort/leak retries rely on aborted/gen_retry resetting native history.
    assert "if(d.gen_retry){ _acc=''; }" in UI_JS
    assert "d.confirm && !d.confirm.local" in UI_JS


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
    # Native welcome chips keep the browser marquee (no static-grid override).
    assert "html.native-app .w-marquee .chip-track{animation:none!important" not in css
    # Performance fallbacks apply only outside glass mode; glass keeps blur.
    assert "html.native-app body.generating:not(.glass-mode) #aurora{display:none!important}" in css
    assert "html.native-app body.generating:not(.glass-mode) #sidebar{backdrop-filter:none!important" in css
    assert "html.native-app body.generating #sidebar{backdrop-filter:none!important" not in css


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
    assert "ps_perm_asked" not in UI_JS


def test_native_suppresses_bridge_console_payloads():
    assert "Capacitor's JS bridge logs every plugin result" in UI_JS
    assert "['log','debug','info','dir','table','group','groupCollapsed','groupEnd']" in UI_JS


def test_onboarding_model_select_and_loading_poll():
    assert "id=\"ob-model-select\" onchange=\"obModelPicked(this.value)\"" in UI_JS
    assert "async function obModelPicked(v)" in UI_JS
    assert "function preloadModelCheck()" in UI_JS
    assert "_NATIVE.llmWarm({ system: _nativeSystem() })" in UI_JS
    assert "_obModelPoll = setTimeout(()=>preloadModelCheck(), 1500)" in UI_JS
    assert "d.kind === 'embedding'" in UI_JS
    assert "obModelSelect:'Model seçimi'" in UI_JS
    assert "obModelSelect:'Model selection'" in UI_JS
    # Turkish copy typos fixed.
    assert "Yanıtlan üreten" not in UI_JS
    assert "çok yıllık bir dosyadır" not in UI_JS


def test_native_settings_model_manager():
    for fn in ("loadModelBox", "downloadModelFromSettings", "cancelModelFromSettings", "finishModelDownload"):
        assert f"function {fn}(" in SETTINGS_JS or f"async function {fn}(" in SETTINGS_JS, fn
    assert "id:'modelbox', control:'modelbox', labelKey:'modelBoxTitle'" in SETTINGS_JS
    assert "id=\"model-box-status\"" in SETTINGS_JS
    assert "id=\"model-box-dl\"" in SETTINGS_JS
    assert "id=\"model-box-cancel\"" in SETTINGS_JS
    assert "_NATIVE.startModelDownload({ target: target.id })" in SETTINGS_JS
    assert "const _reloadKeys = ['LLM_MODEL', 'LLM_BACKEND_TYPE', 'LLM_MTP', 'LLM_NUM_CTX'," in SETTINGS_JS
    assert "await _NATIVE.llmRelease()" in SETTINGS_JS
    assert "LLM_CONV_CACHE: ['assistant','Model']" in SETTINGS_JS
    for key in ("modelBoxTitle:", "modelBoxDesc:", "modelBoxSelected:", "modelBoxFileOk:",
                "modelBoxFileMissing:", "modelBoxLoading:", "modelBoxLoaded:",
                "modelBoxBackend:", "modelBoxDownload:", "modelBoxCancel:", "modelBoxError:"):
        assert UI_JS.count(key) >= 2, key


def test_onboarding_visual_fixes():
    css = (ROOT / "static" / "ui.css").read_text(encoding="utf-8")
    assert ".ob-btn{background:var(--md-sys-color-primary);border:none;border-radius:var(--md-shape-full);white-space:nowrap;" in css
    # Model select options are present before enhanceAllSelects wraps it.
    assert '<option value="gemma-4-E2B-it">Gemma 4 E2B (önerilen, ~2.5 GB)</option>' in UI_JS
    assert "sel._setValueSilent = (v)=>{ sel.value=v; buildMenu(); };" in UI_JS
    assert "if (sel._setValueSilent) sel._setValueSilent(cur); else sel.value = cur;" in UI_JS
    assert "if(back) back.textContent = t('back');" in UI_JS
    assert "obNext:'Devam'" in UI_JS and "obNext:'Continue'" in UI_JS
    assert "obModelStop:'Durdur'" in UI_JS and "obModelStop:'Stop'" in UI_JS


def test_native_welcome_chips_keep_marquee():
    css = (ROOT / "static" / "ui.css").read_text(encoding="utf-8")
    assert "if(!_NATIVE) initWelcomeMarquee();" not in UI_JS
    assert "  initWelcomeMarquee();" in UI_JS
    assert "html.native-app .w-marquee .chip-set" not in css
    assert ".w-marquee{display:flex;flex-direction:column" in css
    assert "STRINGS.tr.obTip4 = 'Yanlış yapan cevaplarda 👍/👎 kullanabilirsin.';" in UI_JS


def test_native_history_keeps_reasoning_and_serves_summary():
    assert "entry.reasoning = _r" in UI_JS
    assert "if(d.reasoning !== undefined && !d.done && !d.aborted" in UI_JS
    assert "P().sessionSummary({ session_id: sid })" in UI_JS
    assert "/^\\/chat\\/sessions\\/[^/]+\\/summary$/" in UI_JS


def test_native_no_auto_permission_ambush_after_onboarding():
    assert "ps_perm_asked" not in UI_JS
    assert "requestPermission({kind:k})" not in UI_JS


def test_native_settings_respects_status_bar_safe_area():
    css = (ROOT / "static" / "settings.css").read_text(encoding="utf-8")
    assert ".ps-rail{width:100%;height:100%;padding:calc(14px + env(safe-area-inset-top,0px)) 12px" in css
    assert ".ps-head{padding:calc(10px + env(safe-area-inset-top,0px)) 12px 8px;flex-wrap:nowrap}" in css
