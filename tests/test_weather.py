"""Weather city resolution (field bug 2026-12-15: 'yanlış konum').

weather.py used to fall back to a HARDCODED "London" when no city was
resolvable, so a user whose prompt promised their own default city
(Bergama) got London weather. Resolution is now: explicit city ->
config.DEFAULT_CITY -> honest None/ERROR, never an invented location.
Callers (dispatcher, widget) resolve the per-user DEFAULT_CITY via
effective_setting before calling.
"""

import asyncio

import config
import weather as weather_mod


def test_get_weather_no_city_anywhere_is_honest_error(monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_CITY", "")
    result = asyncio.run(weather_mod.get_weather(""))
    assert result.startswith("ERROR: no city specified")


def test_weather_data_no_city_returns_none(monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_CITY", "")
    assert asyncio.run(weather_mod._weather_data("")) is None


def test_get_weather_uses_config_default(monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_CITY", "Bergama")
    seen = {}

    async def fake_data(city=""):
        seen["city"] = city
        return {"city": city, "temp_c": 20.0, "feels_c": 19.0,
                "condition": "Açık", "wmo_code": 0, "kind": "clear"}

    monkeypatch.setattr(weather_mod, "_weather_data", fake_data)
    result = asyncio.run(weather_mod.get_weather(""))
    assert seen["city"] == "Bergama"
    # Shared summary format (Pi 9b6e0fc): no "Report this exact city" hack.
    assert result == "Bergama: 20.0°C, Açık, feels like 19.0°C"
