"""F3: an admin's personal settings must survive the settings form round-trip.

get_settings used to read user_settings ONLY for non-admin callers, so an admin
who saved DEFAULT_CITY via /config/my-settings saw the global .env value again
on the next open — and the settings form could silently overwrite their choice.
"""
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import config as config_module
import db as dbmod
import main as mainmod


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "admin-personal.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    dbmod.invalidate_user_cache()
    monkeypatch.setenv("API_KEY", "")
    monkeypatch.setenv("DEFAULT_CITY", "Ankara")
    monkeypatch.setenv("UI_LANGUAGE", "en")
    monkeypatch.setenv("LLM_MODEL", "gemma4-e2b")
    # Host .env may pin different engines — make the global fallback explicit.
    monkeypatch.setenv("STT_ENGINE", "whisper")
    monkeypatch.setenv("TTS_ENGINE", "piper")
    monkeypatch.setattr(config_module, "DEFAULT_CITY", "Ankara")
    monkeypatch.setattr(config_module, "STT_ENGINE", "whisper")
    monkeypatch.setattr(config_module, "TTS_ENGINE", "piper")
    app = FastAPI()
    app.middleware("http")(mainmod.security_middleware)
    from routers.config import router as config_router
    from routers.users import router as users_router

    app.include_router(config_router)
    app.include_router(users_router)
    yield TestClient(app, base_url="http://localhost")
    asyncio.run(dbmod.close_db())


def _admin_key(api):
    _, key = asyncio.run(dbmod.create_user("root", is_admin=True))
    return key


def test_admin_sees_own_personal_value(api):
    key = _admin_key(api)
    assert api.put("/config/my-settings",
                   json={"values": {"DEFAULT_CITY": "Bergama"}},
                   headers={"x-api-key": key}).status_code == 200

    settings = api.get("/config/settings", headers={"x-api-key": key}).json()
    assert settings["DEFAULT_CITY"]["value"] == "Bergama"
    assert settings["UI_LANGUAGE"]["value"] == "en"   # global fallback still works


def test_admin_system_keys_still_come_from_env(api):
    key = _admin_key(api)
    settings = api.get("/config/settings", headers={"x-api-key": key}).json()
    assert settings["LLM_MODEL"]["value"] == "gemma4-e2b"


def test_regular_users_personal_value_does_not_leak_to_admin(api):
    admin_key = _admin_key(api)
    _, user_key = asyncio.run(dbmod.create_user("bob"))
    assert api.put("/config/my-settings",
                   json={"values": {"DEFAULT_CITY": "İzmir"}},
                   headers={"x-api-key": user_key}).status_code == 200

    assert api.get("/config/settings", headers={"x-api-key": admin_key}
                   ).json()["DEFAULT_CITY"]["value"] == "Ankara"
    assert api.get("/config/settings", headers={"x-api-key": user_key}
                   ).json()["DEFAULT_CITY"]["value"] == "İzmir"

# -- F5/F6: /config bootstrap must resolve personal keys by caller --

def test_config_bootstrap_is_personal(api):
    import routers.config as rc

    _, alice = asyncio.run(dbmod.create_user("alice"))
    _, bob = asyncio.run(dbmod.create_user("bob"))
    assert api.put("/config/my-settings", json={"values": {
        "ASSISTANT_USER": "Alice", "DEFAULT_CITY": "Bergama",
        "STT_ENGINE": "gemma4", "TTS_ENGINE": "browser",
        "AUTO_SEND_ON_VOICE": "on",
    }}, headers={"x-api-key": alice}).status_code == 200
    assert api.put("/config/my-settings", json={"values": {
        "ASSISTANT_USER": "Bob", "DEFAULT_CITY": "İzmir",
    }}, headers={"x-api-key": bob}).status_code == 200

    a = api.get("/config", headers={"x-api-key": alice}).json()
    b = api.get("/config", headers={"x-api-key": bob}).json()
    assert a["username"] == "Alice"
    assert a["default_city"] == "Bergama"
    assert a["stt_engine"] == "gemma4"
    assert a["tts_engine"] == "browser"
    assert a["auto_send_on_voice"] == "on"
    assert b["username"] == "Bob"
    assert b["default_city"] == "İzmir"
    assert b["stt_engine"] == "whisper"        # global fallback
    # System keys are never personal.
    assert a["model"] == b["model"] == "gemma4-e2b"


def test_config_bootstrap_direct_call_stays_global(api, monkeypatch):
    import routers.config as rc

    # Patch module attrs directly: sync_config() would re-read the whole host
    # .env and permanently mutate unrelated globals (e.g. UI_LANGUAGE), which
    # leaks into later tests.
    monkeypatch.setattr(config_module, "ASSISTANT_USER", "GlobalName")
    monkeypatch.setattr(config_module, "DEFAULT_CITY", "Ankara")
    result = asyncio.run(rc.get_config())
    assert result["username"] == "GlobalName"
    assert result["default_city"] == "Ankara"

