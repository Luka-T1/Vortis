"""MET Norway weather: cache, place lookup, facts for the model, fallback."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from core import weather_met as W


def _series(hours=60):
    t0 = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    rows = []
    for h in range(hours):
        rows.append({"time": (t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "data": {"instant": {"details": {"air_temperature": 10 + (h % 5),
                                                      "wind_speed": 3.0, "relative_humidity": 70}},
                              "next_1_hours": {"summary": {"symbol_code": "lightrain_day"},
                                               "details": {"precipitation_amount": 0.5,
                                                           "probability_of_precipitation": 40}}}})
    return {"properties": {"timeseries": rows}}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "WEATHER_CACHE", tmp_path / "w.json")
    monkeypatch.setattr(W, "_GEO_GAP", 0.0)
    monkeypatch.setattr(W, "place_zone", lambda lat, lon: timezone.utc)
    calls = []

    def fetch(url, headers):
        calls.append(url)
        if "nominatim" in url:
            return 200, {}, json.dumps([{"display_name": "Belgrade, Serbia", "lat": "44.817812", "lon": "20.456897"}]).encode()
        return 200, {"expires": "Wed, 01 Jan 2200 00:00:00 GMT"}, json.dumps(_series()).encode()
    monkeypatch.setattr(W, "_weather_fetch", fetch)
    return calls


def test_place_and_forecast_are_cached_and_rounded(fake):
    fc = W.forecast_days("Belgrade", days=2)
    assert fc["place"] == "Belgrade, Serbia" and fc["lat"] == 44.8178
    assert fc["now"]["symbol"] == "lightrain" and fc["daily"]
    W.forecast_days("  belgrade ", days=2)
    assert len(fake) == 2                     # one place search, one forecast
    assert "lat=44.8178" in fake[1]


def test_user_agent_identifies_vortis(monkeypatch):
    monkeypatch.setattr(W, "_contact", lambda: "")
    assert W.weather_ua().startswith("Vortis-assistant")
    monkeypatch.setattr(W, "_contact", lambda: "me@example.org")
    assert W.weather_ua() == "Vortis-assistant (+me@example.org)"


def test_weather_report_gives_numbers(fake):
    import actions.weather_report as R
    out = R.weather_action({"city": "Belgrade", "time": "tomorrow"})
    assert "Belgrade, Serbia" in out and "°C" in out and "tomorrow" in out


def test_weather_report_falls_back_to_open_meteo(monkeypatch):
    import actions.weather_report as R
    from core import cloud
    monkeypatch.setattr(R, "facts_for", lambda c, w="": (_ for _ in ()).throw(RuntimeError("down")))
    monkeypatch.setattr(cloud, "weather_today", lambda c: {"place": "X", "now_c": 5, "now": "fog",
                        "min_c": 1, "max_c": 7, "rain_chance_pct": 10, "wind_max_kmh": 9, "today": "fog"})
    assert "Open-Meteo" in R.weather_action({"city": "X"})


def test_weather_report_asks_without_a_city(monkeypatch):
    import actions.weather_report as R
    monkeypatch.setattr(R, "_remembered_city", lambda: "")
    assert "status=" in R.weather_action({})
