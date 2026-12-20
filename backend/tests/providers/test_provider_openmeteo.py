import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from clearair.providers.http import HttpStatusError, NetworkError
from clearair.providers.openmeteo import URL, OpenMeteoForecast
from clearair.recommend import rank_windows
from clearair.validate import validate_forecast

DATA = Path(__file__).parent / "data"
REAL = json.loads((DATA / "openmeteo_delhi.json").read_text(encoding="utf-8"))
FETCHED = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)


def provider(response):
    calls = []

    def fetch(url, params=None, headers=None):
        calls.append((url, params))
        if isinstance(response, BaseException):
            raise response
        return response

    return OpenMeteoForecast(fetch=fetch, now=lambda: FETCHED), calls


def test_request_shape():
    p, calls = provider(REAL)
    p.forecast("g1", 28.6139, 77.2090)
    url, params = calls[0]
    assert url == URL
    assert params["hourly"] == "pm2_5,pm10"
    assert params["timeformat"] == "unixtime" and params["timezone"] == "GMT"
    assert params["latitude"] == "28.6139"


def test_real_response_parses_to_utc_hours():
    p, _ = provider(REAL)
    res = p.forecast("g1", 28.6139, 77.2090)
    assert res.status.ok and res.series is not None
    hours = res.series.hours
    assert len(hours) == len(REAL["hourly"]["time"]) == 48
    assert all(h.time.tzinfo == timezone.utc for h in hours)
    assert all(b.time - a.time == timedelta(hours=1) for a, b in zip(hours, hours[1:]))
    assert hours[0].pm25 == REAL["hourly"]["pm2_5"][0]
    assert res.series.kind == "modelled" and res.series.source == "open-meteo"
    assert "45 km" in res.note


def test_real_units_greek_mu_pass_validation():
    p, _ = provider(REAL)
    res = p.forecast("g1", 28.6139, 77.2090)
    assert res.units["pm25"] == "\u03bcg/m\u00b3"  # Greek mu, as Open-Meteo actually sends it
    clean, rej = validate_forecast(res.series, res.units)
    assert rej == [] and len(clean.hours) == 48


def test_real_forecast_feeds_existing_window_ranker():
    p, _ = provider(REAL)
    res = p.forecast("g1", 28.6139, 77.2090)
    clean, _ = validate_forecast(res.series, res.units)
    now = clean.hours[0].time
    wins = rank_windows(clean.hours, now, "Asia/Kolkata", measured_pm25=None, measured_conf=0.0)
    assert wins and all(w.aqi is not None for w in wins)


def test_nulls_become_none_and_warn_when_all_missing():
    data = json.loads(json.dumps(REAL))
    data["hourly"]["pm2_5"] = [None] * len(data["hourly"]["time"])
    p, _ = provider(data)
    res = p.forecast("g1", 0, 0)
    assert res.status.ok and all(h.pm25 is None for h in res.series.hours)
    assert any("PM2.5" in w for w in res.status.warnings)


def test_api_error_body():
    p, _ = provider({"error": True, "reason": "Cannot initialize WeatherVariable"})
    res = p.forecast("g1", 0, 0)
    assert not res.status.ok and res.status.error_code == "http_error" and "WeatherVariable" in res.status.message


@pytest.mark.parametrize("err,code", [(NetworkError("down"), "unavailable"), (HttpStatusError(400, ""), "http_error")])
def test_network_problems_are_statuses(err, code):
    p, _ = provider(err)
    res = p.forecast("g1", 0, 0)
    assert not res.status.ok and res.status.error_code == code and res.series is None


@pytest.mark.parametrize("bad", [[], {"hourly": {}}, {"hourly": {"time": [1, 2], "pm2_5": [1.0]}}])
def test_malformed_shapes_are_bad_response(bad):
    p, _ = provider(bad)
    assert p.forecast("g1", 0, 0).status.error_code == "bad_response"


def test_forecast_days_bounds():
    with pytest.raises(ValueError):
        OpenMeteoForecast(forecast_days=8)
