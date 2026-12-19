"""Tests for the /health endpoint's dependency aggregation (collect_health)."""

import asyncio

import main as mainmod


async def _ok():
    return "ok"


def test_collect_health_all_ok(monkeypatch):
    monkeypatch.setattr(mainmod, "_check_db", _ok)
    monkeypatch.setattr(mainmod, "_check_llm", _ok)
    monkeypatch.setattr(mainmod, "_check_nextcloud", _ok)

    result = asyncio.run(mainmod.collect_health())

    assert result["status"] == "healthy"
    assert result["dependencies"] == {"db": "ok", "llm": "ok", "nextcloud": "ok"}
    assert "model" in result


def test_collect_health_degraded_when_dependency_fails(monkeypatch):
    async def llm_err():
        return "error"

    monkeypatch.setattr(mainmod, "_check_db", _ok)
    monkeypatch.setattr(mainmod, "_check_llm", llm_err)
    monkeypatch.setattr(mainmod, "_check_nextcloud", _ok)

    result = asyncio.run(mainmod.collect_health())

    assert result["status"] == "degraded"
    assert result["dependencies"]["llm"] == "error"


def test_collect_health_disabled_nextcloud_does_not_degrade(monkeypatch):
    async def nc_disabled():
        return "disabled"

    monkeypatch.setattr(mainmod, "_check_db", _ok)
    monkeypatch.setattr(mainmod, "_check_llm", _ok)
    monkeypatch.setattr(mainmod, "_check_nextcloud", nc_disabled)

    result = asyncio.run(mainmod.collect_health())

    assert result["status"] == "healthy"
    assert result["dependencies"]["nextcloud"] == "disabled"


def test_degraded_flag_surfaces_in_health(monkeypatch):
    import main as mainmod

    async def _ok():
        return "ok"

    monkeypatch.setattr(mainmod, "_check_db", _ok)
    monkeypatch.setattr(mainmod, "_check_llm", _ok)
    monkeypatch.setattr(mainmod, "_check_nextcloud", _ok)
    monkeypatch.setattr(mainmod, "DB_DEGRADED", "OperationalError: boom")
    payload = asyncio.run(mainmod.collect_health())
    assert payload["status"] == "degraded"
    assert payload["startup_error"] == "OperationalError: boom"


# ── O8: /health detail only for trusted callers ─────────────────────────────

from fastapi.testclient import TestClient  # noqa: E402


def _client():
    return TestClient(mainmod.app, base_url="http://localhost")


def _stub_checks(monkeypatch):
    async def ok():
        return "ok"

    monkeypatch.setattr(mainmod, "_check_db", ok)
    monkeypatch.setattr(mainmod, "_check_llm", ok)
    monkeypatch.setattr(mainmod, "_check_nextcloud", ok)


def test_health_minimal_for_unauthenticated(monkeypatch):
    _stub_checks(monkeypatch)
    r = _client().get("/health")
    assert r.status_code == 200
    assert set(r.json()) == {"status"}
    assert r.json()["status"] == "healthy"


def test_health_hides_startup_error_when_unauthenticated(monkeypatch):
    _stub_checks(monkeypatch)
    monkeypatch.setattr(mainmod, "DB_DEGRADED", "OperationalError: /secret/path.db")
    r = _client().get("/health")
    assert r.json() == {"status": "degraded"}
    assert "secret" not in r.text


def test_health_detail_with_api_key(monkeypatch):
    import os

    _stub_checks(monkeypatch)
    r = _client().get("/health", headers={"x-api-key": os.environ["API_KEY"]})
    body = r.json()
    assert body["status"] == "healthy"
    assert "model" in body and "dependencies" in body


def test_health_detail_with_debug_flag(monkeypatch):
    import config

    _stub_checks(monkeypatch)
    monkeypatch.setattr(config, "HEALTH_DEBUG", True)
    body = _client().get("/health").json()
    assert "model" in body and "dependencies" in body
