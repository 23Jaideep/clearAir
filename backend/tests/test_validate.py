from datetime import datetime, timedelta, timezone

import pytest

from clearair.confidence import estimate_ground, score_reading, StationReading
from clearair.models import ForecastSeries, Ground, RawMeasurement
from clearair.recommend import ForecastHour
from clearair.validate import (
    REASONS, Limits, normalize_unit, to_station_readings, validate_forecast, validate_measurements,
)

NOW = datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc)
IST = timezone(timedelta(hours=5, minutes=30))


def m(sid="s1", pol="pm25", value=120.0, unit="µg/m³", age_h=1.0, at=..., lat=28.6, lon=77.2):
    if at is ...:
        at = NOW - timedelta(hours=age_h)
    return RawMeasurement(sid, f"Station {sid}", lat, lon, pol, value, unit, at, "fixture")


def reasons(result):
    return [r.reason for r in result.rejections]


# ---------- happy path ----------

def test_valid_pair_merges_into_one_station():
    res = validate_measurements([m(pol="pm25", value=120), m(pol="pm10", value=240)], NOW)
    assert res.rejections == []
    (s,) = res.stations
    assert (s.pm25, s.pm10) == (120, 240)
    assert s.reported_at == NOW - timedelta(hours=1)
    assert s.source == "fixture"


def test_timestamps_are_normalized_to_utc():
    at = datetime(2026, 12, 13, 12, 30, tzinfo=IST)  # = 07:00 UTC
    (s,) = validate_measurements([m(at=at)], NOW).stations
    assert s.reported_at.tzinfo == timezone.utc
    assert s.reported_at == datetime(2026, 12, 13, 7, 0, tzinfo=timezone.utc)


def test_every_reason_code_is_documented():
    assert all(isinstance(v, str) and v for v in REASONS.values())


# ---------- per-measurement rules ----------

@pytest.mark.parametrize("unit", ["µg/m³", "μg/m³", "ug/m3", "UG/M3", " µg / m³ ", "µg/m3"])
def test_common_microgram_spellings_accepted(unit):
    res = validate_measurements([m(unit=unit)], NOW)
    assert res.rejections == [] and len(res.stations) == 1


@pytest.mark.parametrize("unit", ["ppb", "ppm", "mg/m³", None, ""])
def test_other_units_rejected_not_converted(unit):
    res = validate_measurements([m(unit=unit)], NOW)
    assert res.stations == [] and reasons(res) == ["bad_unit"]


def test_unit_checked_before_range():
    # 5000 ppb must be reported as a unit problem, not an implausible µg/m³ value.
    assert reasons(validate_measurements([m(value=5000, unit="ppb")], NOW)) == ["bad_unit"]


@pytest.mark.parametrize("value,reason", [
    (None, "missing_value"),
    (float("nan"), "not_a_number"),
    (float("inf"), "not_a_number"),
    ("120", "not_a_number"),
    (True, "not_a_number"),
    (0, "non_positive_value"),
    (-5, "non_positive_value"),
    (1000.1, "implausible_value"),
])
def test_bad_values_rejected(value, reason):
    res = validate_measurements([m(value=value)], NOW)
    assert res.stations == [] and reasons(res) == [reason]


def test_pm10_has_higher_plausibility_cap_than_pm25():
    assert validate_measurements([m(pol="pm10", value=1500)], NOW).stations
    assert reasons(validate_measurements([m(pol="pm10", value=2000.1)], NOW)) == ["implausible_value"]


def test_caps_are_configurable():
    assert reasons(validate_measurements([m(value=600)], NOW, Limits(max_pm25=500))) == ["implausible_value"]


def test_missing_timestamp_rejected():
    assert reasons(validate_measurements([m(at=None)], NOW)) == ["missing_timestamp"]


def test_naive_timestamp_is_rejected_not_a_crash():
    naive = datetime(2026, 12, 13, 7, 0)
    res = validate_measurements([m(at=naive)], NOW)
    assert res.stations == [] and reasons(res) == ["naive_timestamp"]


def test_raw_naive_timestamp_would_crash_existing_scoring():
    # Documents why validation is needed: confidence.score_reading assumes aware datetimes.
    with pytest.raises(TypeError):
        score_reading(StationReading("s", "S", 1.0, datetime(2026, 12, 13, 7, 0), 100, 200), NOW)


def test_small_clock_skew_tolerated_but_future_rejected():
    assert validate_measurements([m(at=NOW + timedelta(minutes=9))], NOW).stations
    assert reasons(validate_measurements([m(at=NOW + timedelta(minutes=11))], NOW)) == ["future_timestamp"]


def test_old_readings_are_kept_for_confidence_to_grade():
    # Staleness is not a validation failure; confidence.py down-weights it.
    (s,) = validate_measurements([m(age_h=30)], NOW).stations
    assert s.reported_at == NOW - timedelta(hours=30)


@pytest.mark.parametrize("pol", ["o3", "no2", "PM2.5", ""])
def test_unsupported_pollutant_rejected(pol):
    assert reasons(validate_measurements([m(pol=pol)], NOW)) == ["unsupported_pollutant"]


@pytest.mark.parametrize("lat,lon", [(91, 77), (28, 181), (None, 77), (float("nan"), 77)])
def test_bad_coordinates_rejected(lat, lon):
    assert reasons(validate_measurements([m(lat=lat, lon=lon)], NOW)) == ["bad_coordinates"]


def test_now_must_be_timezone_aware():
    with pytest.raises(ValueError):
        validate_measurements([m()], datetime(2026, 12, 13, 8, 0))


# ---------- cross-measurement rules ----------

def test_exact_duplicate_kept_once():
    res = validate_measurements([m(value=120), m(value=120)], NOW)
    assert len(res.stations) == 1 and reasons(res) == ["duplicate"]


def test_conflicting_duplicate_keeps_first_and_says_so():
    res = validate_measurements([m(value=120), m(value=300)], NOW)
    assert res.stations[0].pm25 == 120
    assert reasons(res) == ["duplicate"] and "conflicting" in res.rejections[0].detail


def test_only_latest_value_per_pollutant_kept():
    res = validate_measurements([m(value=100, age_h=3), m(value=150, age_h=1), m(value=90, age_h=2)], NOW)
    (s,) = res.stations
    assert s.pm25 == 150 and s.reported_at == NOW - timedelta(hours=1)
    assert reasons(res).count("superseded") == 2


def test_out_of_sync_pollutant_dropped():
    res = validate_measurements([m(pol="pm25", value=120, age_h=1), m(pol="pm10", value=240, age_h=5)], NOW)
    (s,) = res.stations
    assert s.pm25 == 120 and s.pm10 is None
    assert reasons(res) == ["out_of_sync"]


def test_reported_at_is_oldest_kept_value_when_in_sync():
    res = validate_measurements([m(pol="pm25", age_h=1), m(pol="pm10", age_h=1.5)], NOW)
    (s,) = res.stations
    assert s.pm25 is not None and s.pm10 is not None
    assert s.reported_at == NOW - timedelta(hours=1.5)


def test_rejected_pollutant_does_not_drop_the_station():
    res = validate_measurements([m(pol="pm25", value=120), m(pol="pm10", value=-1)], NOW)
    (s,) = res.stations
    assert s.pm25 == 120 and s.pm10 is None


def test_stations_are_separated_and_sorted():
    res = validate_measurements([m(sid="b"), m(sid="a")], NOW)
    assert [s.station_id for s in res.stations] == ["a", "b"]


def test_empty_input_is_a_normal_result():
    res = validate_measurements([], NOW)
    assert res.stations == [] and res.rejections == []


# ---------- hand-off to confidence ----------

def test_to_station_readings_adds_distance_and_feeds_confidence():
    ground = Ground("g1", "Ground 1", 28.0, 77.0, "sample")
    res = validate_measurements([
        m(sid="near", lat=28.0, lon=77.0, value=100),
        m(sid="far", lat=29.0, lon=77.0, value=300),  # ~111 km: excluded by confidence
    ], NOW)
    readings = to_station_readings(res.stations, ground)
    by_id = {r.station_id: r for r in readings}
    assert by_id["near"].distance_km == pytest.approx(0.0, abs=1e-6)
    assert by_id["far"].distance_km == pytest.approx(111.19, abs=0.05)
    est = estimate_ground(readings, NOW)
    assert est.stations_used == 1 and est.pm25 == 100


# ---------- forecasts ----------

def fh(hour, pm25=80.0, pm10=160.0, tz=timezone.utc):
    return ForecastHour(datetime(2026, 12, 13, hour, 0, tzinfo=tz) if tz else datetime(2026, 12, 13, hour, 0), pm25, pm10)


def series(hours):
    return ForecastSeries("g1", "test-model", NOW, "fixture", hours)


UNITS = {"pm25": "μg/m³", "pm10": "μg/m³"}


def test_forecast_sorted_and_normalized():
    clean, rej = validate_forecast(series([fh(10), fh(9), fh(11, tz=IST)]), UNITS)
    assert rej == []
    assert [h.time for h in clean.hours] == sorted(h.time for h in clean.hours)
    assert all(h.time.tzinfo == timezone.utc for h in clean.hours)
    assert clean.kind == "modelled"


def test_forecast_naive_and_duplicate_hours_dropped():
    clean, rej = validate_forecast(series([fh(9), fh(9), fh(10, tz=None)]), UNITS)
    assert len(clean.hours) == 1
    assert sorted(r.reason for r in rej) == ["duplicate", "naive_timestamp"]


def test_forecast_bad_value_becomes_none_not_dropped_hour():
    clean, rej = validate_forecast(series([fh(9, pm25=-3)]), UNITS)
    (h,) = clean.hours
    assert h.pm25 is None and h.pm10 == 160
    assert [r.reason for r in rej] == ["non_positive_value"]


def test_forecast_wrong_unit_drops_that_pollutant():
    clean, rej = validate_forecast(series([fh(9)]), {"pm25": "ppb", "pm10": "µg/m³"})
    (h,) = clean.hours
    assert h.pm25 is None and h.pm10 == 160
    assert [r.reason for r in rej] == ["bad_unit"]


def test_normalize_unit():
    assert normalize_unit("µg/m³") == normalize_unit("μg/m³") == "ug/m3"
    assert normalize_unit(None) is None
