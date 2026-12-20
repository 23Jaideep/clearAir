from datetime import datetime, timedelta, timezone

import pytest

from clearair.confidence import (
    StationReading, estimate_ground, freshness, proximity, score_reading,
)
from clearair.geo import haversine_km

NOW = datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc)


def reading(sid, km, age_h, pm25=100.0, pm10=200.0):
    at = None if age_h is None else NOW - timedelta(hours=age_h)
    return StationReading(sid, f"Station {sid}", km, at, pm25, pm10)


def test_haversine_known_distance():
    # One degree of latitude ≈ 111.2 km
    assert haversine_km(28.0, 77.0, 29.0, 77.0) == pytest.approx(111.19, abs=0.05)


@pytest.mark.parametrize("age,label", [(0.5, "fresh"), (4, "delayed"), (8, "stale"), (13, "expired"), (None, "missing")])
def test_freshness_labels(age, label):
    assert freshness(age)[1] == label


def test_freshness_is_monotonic_non_increasing():
    vals = [freshness(h / 4)[0] for h in range(0, 60)]
    assert all(a >= b for a, b in zip(vals, vals[1:]))


def test_proximity_is_monotonic_and_excludes_far():
    vals = [proximity(k / 2)[0] for k in range(0, 60)]
    assert all(a >= b for a, b in zip(vals, vals[1:]))
    assert proximity(30)[0] == 0 and proximity(30)[1] == "too far"


def test_stale_or_distant_never_equal_to_fresh_nearby():
    fresh_near = score_reading(reading("A", 1, 0.5), NOW).weight
    stale_near = score_reading(reading("B", 1, 8), NOW).weight
    fresh_far = score_reading(reading("C", 18, 0.5), NOW).weight
    assert fresh_near == 1.0
    assert stale_near < fresh_near and fresh_far < fresh_near


def test_expired_reading_is_excluded_with_reason():
    s = score_reading(reading("A", 1, 20), NOW)
    assert not s.used and "expired" in s.excluded_reason


def test_estimate_is_pulled_toward_trustworthy_station():
    est = estimate_ground([
        reading("near_fresh", 1, 0.5, pm25=80),
        reading("far_stale", 20, 9, pm25=300),
    ], NOW)
    assert est.stations_used == 2
    assert 80 <= est.pm25 < 100  # dominated by the fresh, nearby station


def test_no_usable_data_gives_no_estimate():
    est = estimate_ground([reading("A", 1, None), reading("B", 40, 0.5)], NOW)
    assert est.pm25 is None and est.confidence == 0 and est.confidence_label == "None"


def test_disagreement_lowers_confidence():
    agree = estimate_ground([reading("A", 1, 0.5, pm25=100), reading("B", 1, 0.5, pm25=105)], NOW)
    disagree = estimate_ground([reading("A", 1, 0.5, pm25=50), reading("B", 1, 0.5, pm25=250)], NOW)
    assert agree.confidence > disagree.confidence


def test_single_perfect_station_is_high_but_not_certain():
    est = estimate_ground([reading("A", 0.5, 0.2)], NOW)
    assert est.confidence == pytest.approx(0.85)
    assert est.confidence_label == "High"
