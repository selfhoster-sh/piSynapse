"""Connected apps (MCP) settings section: device key management UI.

Static guards for the settings.js descriptor/panel and its i18n strings; the
API side (POST/GET/DELETE /users/me/keys) is covered in test_users_api.py.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_JS = (ROOT / "static" / "settings.js").read_text(encoding="utf-8")
UI_JS = (ROOT / "static" / "ui.js").read_text(encoding="utf-8")
SETTINGS_CSS = (ROOT / "static" / "settings.css").read_text(encoding="utf-8")


def test_descriptor_and_renderer_exist():
    assert "id:'apps', control:'apps', labelKey:'appsTitle'" in SETTINGS_JS
    assert "if (d.control === 'apps')" in SETTINGS_JS
    for fid in ("apps-mcp-url", "apps-keys", "apps-key-name", "apps-new-key", "apps-create-btn"):
        assert f'id="{fid}"' in SETTINGS_JS, fid
    # The MCP URL shown is the origin + /mcp
    assert "window.location.origin + '/mcp'" in SETTINGS_JS


def test_key_lifecycle_functions_and_endpoints():
    for fn in ("loadAppsBox", "createAppKey", "showNewAppKey", "revokeAppKey"):
        assert f"function {fn}(" in SETTINGS_JS or f"async function {fn}(" in SETTINGS_JS, fn
    assert "api('GET', '/users/me/keys')" in SETTINGS_JS
    assert "api('POST', '/users/me/keys'" in SETTINGS_JS
    assert "api('DELETE', '/users/me/keys/' + encodeURIComponent(id))" in SETTINGS_JS
    assert "data-ps-revoke=" in SETTINGS_JS
    assert "if (document.getElementById('apps-keys')) loadAppsBox();" in SETTINGS_JS


def test_raw_key_is_rendered_as_dom_value_not_html():
    # The one-time raw key comes from showNewAppKey via input.value/textContent.
    start = SETTINGS_JS.index("function showNewAppKey(")
    end = SETTINGS_JS.index("async function revokeAppKey(", start)
    body = SETTINGS_JS[start:end]
    assert "document.createElement('input')" in body
    assert "inp.value = r.api_key" in body
    assert "box.textContent = ''" in body
    assert "innerHTML" not in body


def test_key_names_and_ids_are_escaped():
    assert "esc(k.name || 'device')" in SETTINGS_JS
    assert 'data-ps-revoke="${esc(k.id)}"' in SETTINGS_JS


def test_i18n_strings_both_languages():
    for key in ("appsTitle:", "appsDesc:", "appsMcpUrl:", "appsMcpHint:", "appsKeys:",
                "appsNoKeys:", "appsKeyNamePh:", "appsCreateKey:", "appsNewKeyTitle:",
                "appsRevoke:", "appsKeyCreated:"):
        assert UI_JS.count(key) >= 2, key
    assert "Bağlı uygulamalar (MCP)" in UI_JS
    assert "Connected apps (MCP)" in UI_JS


def test_styles_present():
    for sel in (".apps-key-row{", ".apps-key-name{", ".apps-new-key{", ".apps-new-key-row{"):
        assert sel in SETTINGS_CSS, sel
