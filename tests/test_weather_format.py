"""Weather tool reply must use the shared summary format, no prompt hacks.

The old "Report this exact city." suffix was a stopgap for an Akşehir
hallucination whose real cause was a stale per-user DEFAULT_CITY row. That
root cause is fixed in the settings propagation path; the suffix only added
tokens and put an instruction inside tool-result data.
"""
import asyncio

import config
import weather


def _data(city="Bergama", temp=25, condition="sunny", feels=27):
    return {
        "city": city,
        "temp_c": temp,
        "condition": condition,
        "feels_c": feels,
    }


def test_get_weather_uses_shared_summary_format(monkeypatch):
    data = _data()
    monkeypatch.setattr(config, "DEFAULT_CITY", "Bergama")

    async def _fake(city=""):
        return data

    monkeypatch.setattr(weather, "_weather_data", _fake)
    result = asyncio.run(weather.get_weather("Bergama"))
    assert result == weather.format_weather_summary(data)
    assert "Report this exact city" not in result
    assert result.startswith("Bergama: 25°C, sunny")


def test_get_weather_without_feels_like(monkeypatch):
    data = _data(feels=None)

    async def _fake(city=""):
        return data

    monkeypatch.setattr(weather, "_weather_data", _fake)
    result = asyncio.run(weather.get_weather("Bergama"))
    assert result == "Bergama: 25°C, sunny"


def test_get_weather_missing_city_keeps_error(monkeypatch):
    async def _fake(city=""):
        return None

    monkeypatch.setattr(weather, "_weather_data", _fake)
    assert asyncio.run(weather.get_weather("Nowhere")) == "ERROR: City not found: Nowhere"
