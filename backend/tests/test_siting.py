from datetime import datetime, timedelta, timezone

from clearair.geo import haversine_km
from clearair.providers.base import StationInfo
from clearair.siting import suggest_far, suggest_next_door

NOW = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)
CENTER = (28.60, 77.20)


def st(sid, lat, lon, age_h=0.5, monitor=True):
    return StationInfo(sid, f"Station {sid}", lat, lon, "openaq", monitor, NOW - timedelta(hours=age_h))


def test_next_door_uses_fresh_monitor_closest_to_centre():
    stations = [
        st("far-fresh", 28.80, 77.20),
        st("near-stale", 28.601, 77.20, age_h=5),
        st("near-sensor", 28.602, 77.20, monitor=False),
        st("mid-fresh", 28.65, 77.20),
    ]
    s = suggest_next_door(stations, CENTER, NOW)
    assert s.nearest_station in ("Station mid-fresh",)  # stale and non-monitor skipped
    assert 0.7 <= haversine_km(s.lat, s.lon, 28.65, 77.20) <= 0.9
    assert s.to_config()["ground_type"] == "sample" and "mid-fresh" in s.note


def test_next_door_falls_back_to_sensors_when_no_monitor():
    s = suggest_next_door([st("sensor", 28.6, 77.2, monitor=False)], CENTER, NOW)
    assert s is not None


def test_next_door_none_without_fresh_station():
    assert suggest_next_door([st("old", 28.6, 77.2, age_h=10)], CENTER, NOW) is None


def test_far_point_meets_distance_target():
    stations = [st("c", 28.60, 77.20)]  # single station at the centre
    s = suggest_far(stations, CENTER, NOW, step_km=2)
    assert s.meets_target and 10 <= s.nearest_km <= 20
    # it is the closest qualifying point to the centre, so roughly 10-12 km out
    assert haversine_km(CENTER[0], CENTER[1], s.lat, s.lon) < 12.5


def test_far_reports_when_target_not_met():
    # Dense grid of stations every ~4 km: no point is 10 km from all of them.
    stations = [st(f"{i}-{j}", 28.60 + i * 0.036, 77.20 + j * 0.041) for i in range(-9, 10) for j in range(-9, 10)]
    s = suggest_far(stations, CENTER, NOW, step_km=3)
    assert s is not None and not s.meets_target and "farthest found" in s.note


def test_far_ignores_silent_stations():
    stations = [st("silent", 28.60, 77.20, age_h=100)]
    assert suggest_far(stations, CENTER, NOW) is None
