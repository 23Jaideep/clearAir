import json
from datetime import datetime, timedelta, timezone

import pytest

from clearair.config import parse_config
from clearair.models import Ground, RawMeasurement
from clearair.providers.base import MeasurementsResult, ProviderStatus, StationInfo
from clearair.providers.fixtures import FixtureProvider
from clearair.service import Settings, build_recommendation

NOW = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)  # 08:00 IST


def run(scenario, now=NOW):
    p = FixtureProvider(scenario, now)
    return build_recommendation(p.grounds(), p, p, now)


def ground(r, gid):
    return next(g for g in r["grounds"] if g["id"] == gid)


@pytest.mark.parametrize("scenario", ["hard_part", "no_data", "disagreeing_stations", "all_stale", "provider_down"])
def test_every_scenario_is_json_serializable_and_labelled(scenario):
    r = run(scenario)
    json.dumps(r)
    assert r["notes"][0].startswith("FIXTURE DATA")
    assert r["data_sources"] == ["fixture"]
    for g in r["grounds"]:
        assert g["measured"]["kind"] == "measured" and g["forecast"]["kind"] == "modelled"
        assert g["ground_type"] == "sample"


def test_hard_part_end_to_end():
    r = run("hard_part")
    rec = r["recommendation"]
    assert r["status"] == "ok"
    assert rec["ground"]["ground_id"] == "ground-a" and rec["ground"]["decision"] == "safer_choice"
    assert rec["headline"].startswith("Practice at Sample Ground A")
    reasons = " ".join(rec["ground"]["reasons"])
    assert "16.0 km away" in reasons and "9 h old" in reasons
    t = rec["time"]
    assert t["ground_id"] == "ground-a" and t["verified_by_measurements"] is True
    assert t["label"].endswith("today") and t["advice"]
    # Ground A's forecast is calibrated by its trusted station; B's is not.
    assert ground(r, "ground-a")["windows"][0]["calibration"] != 1.0
    assert ground(r, "ground-b")["windows"][0]["calibration"] == 1.0


def test_station_details_are_passed_through():
    a = ground(run("hard_part"), "ground-a")
    (s,) = a["stations"]
    assert s["station_name"] == "Fixture Station 1" and s["provider"] == "Fixture"
    assert s["reported_at"] and s["age_h"] == pytest.approx(0.3) and s["freshness_label"] == "fresh"
    assert "readings" not in a["measured"]          # station detail lives in "stations" only
    assert a["measured"]["status"]["ok"] is True


def test_no_data_never_invents_an_aqi():
    r = run("no_data")
    assert r["status"] == "insufficient_data"
    g = r["grounds"][0]
    assert g["measured"]["pm25"] is None and g["measured"]["confidence_label"] == "None"
    assert r["recommendation"]["ground"]["ground_id"] is None
    t = r["recommendation"]["time"]
    assert t is not None and t["verified_by_measurements"] is False
    assert "no station can confirm it" in r["recommendation"]["headline"]


def test_provider_down_is_unavailable_not_an_error():
    r = run("provider_down")
    assert r["status"] == "unavailable" and r["recommendation"]["time"] is None
    g = r["grounds"][0]
    assert g["measured"]["status"]["error_code"] == "unavailable"
    assert g["forecast"]["status"]["ok"] is False and g["windows"] == []


def test_all_stale_lists_silent_and_explains_expired():
    g = run("all_stale")["grounds"][0]
    assert [s["station_id"] for s in g["silent_stations"]] == ["fx-4"]
    expired = next(s for s in g["stations"] if s["station_id"] == "fx-3")
    assert expired["used"] is False and "expired" in expired["excluded_reason"]


# ---------- custom providers for edge cases ----------

G = Ground("g", "Ground G", 28.6, 77.2, "real")


class OneStation:
    source = "openaq"

    def __init__(self, ok=True, extra_stations=()):
        self.ok, self.extra = ok, list(extra_stations)

    def measurements_near(self, lat, lon, radius_km):
        if not self.ok:
            return MeasurementsResult(ProviderStatus.failure("openaq", "rate_limited", "slow down"))
        at = NOW - timedelta(minutes=20)
        st = StationInfo("s1", "Real-ish Station", 28.601, 77.2, "openaq", True, at, "CPCB")
        ms = [RawMeasurement("s1", st.name, st.lat, st.lon, "pm25", 140.0, "µg/m³", at, "openaq"),
              RawMeasurement("s1", st.name, st.lat, st.lon, "pm10", -5.0, "µg/m³", at, "openaq")]
        return MeasurementsResult(ProviderStatus.success("openaq"), [st] + self.extra, ms)


def fixture_forecast():
    return FixtureProvider("hard_part", NOW)


def test_long_dead_stations_hidden_but_counted():
    dead = StationInfo("old", "Old Station", 28.6, 77.21, "openaq", True, NOW - timedelta(days=400), "caaqm")
    never = StationInfo("never", "Never Station", 28.6, 77.22, "openaq", True, None, "x")
    recent = StationInfo("quiet", "Quiet Station", 28.6, 77.23, "openaq", True, NOW - timedelta(days=3), "CPCB")
    r = build_recommendation([G], OneStation(extra_stations=[dead, never, recent]), fixture_forecast(), NOW)
    g = r["grounds"][0]
    assert [s["station_id"] for s in g["silent_stations"]] == ["quiet"]
    assert g["silent_stations_hidden"] == 2


def test_validation_rejections_surface_in_response():
    g = build_recommendation([G], OneStation(), fixture_forecast(), NOW)["grounds"][0]
    assert {"subject": "s1", "pollutant": "pm10", "reason": "non_positive_value", "detail": "value -5.0"} in g["rejections"]
    assert g["measured"]["pm25"] == 140.0 and g["measured"]["pm10"] is None


def test_measurement_failure_with_forecast_is_insufficient_data_with_reason():
    r = build_recommendation([G], OneStation(ok=False), fixture_forecast(), NOW)
    assert r["status"] == "insufficient_data"
    assert "measurements unavailable: rate_limited" in r["recommendation"]["ground"]["reasons"][0]


def test_real_ground_type_is_kept_and_no_fixture_note():
    r = build_recommendation([G], OneStation(), fixture_forecast(), NOW)
    assert r["grounds"][0]["ground_type"] == "real"
    assert "openaq" in r["data_sources"]


def test_settings_from_config():
    cfg = parse_config({
        "timezone": "Asia/Kolkata", "aqi_standard": "us_epa",
        "practice_hours": {"start": 6, "end": 10, "window_hours": 1}, "station_search_radius_km": 15,
        "grounds": [{"id": "a", "name": "A", "lat": 28.6, "lon": 77.2, "ground_type": "real"}],
    })
    s = Settings.from_config(cfg)
    assert (s.aqi_standard, s.practice_start, s.practice_end, s.window_hours, s.radius_km) == ("us_epa", 6, 10, 1, 15.0)
    r = build_recommendation(cfg.grounds, OneStation(), fixture_forecast(), NOW, s)
    for w in r["grounds"][0]["windows"]:
        start = datetime.fromisoformat(w["start"])
        assert 6 <= start.hour and datetime.fromisoformat(w["end"]).hour <= 10


def test_naive_now_rejected():
    with pytest.raises(ValueError):
        build_recommendation([G], OneStation(), fixture_forecast(), datetime(2026, 12, 19, 2, 30))


def test_hourly_detail_matches_window_ranking():
    r = run("hard_part")
    a = ground(r, "ground-a")
    hourly = a["forecast"]["hourly"]
    assert 30 <= len(hourly) <= 37
    assert all(h["calibration"] == a["windows"][0]["calibration"] for h in hourly)
    # the best window's AQI equals the worst hour inside it in the hourly series
    w = a["windows"][0]
    start, end = datetime.fromisoformat(w["start"]), datetime.fromisoformat(w["end"])
    inside = [h for h in hourly if start <= datetime.fromisoformat(h["time"]) < end]
    assert max(h["aqi"] for h in inside) == w["aqi"]
    assert any(h["in_practice_hours"] for h in hourly) and any(not h["in_practice_hours"] for h in hourly)
    assert hourly[0]["time"].endswith("+05:30")


def test_no_hourly_without_forecast():
    g = run("provider_down")["grounds"][0]
    assert "hourly" not in g["forecast"]
