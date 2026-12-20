import json
from datetime import datetime, timezone

import pytest

from clearair.models import RawMeasurement
from clearair.providers.base import ForecastResult, MeasurementsResult, ProviderStatus, StationInfo
from clearair.providers.fixtures import FixtureProvider
from clearair.snapshot import (SnapshotError, forecast_from_dict, forecast_to_dict, measurements_from_dict,
                               measurements_to_dict)

NOW = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)


def test_measurements_round_trip_through_json():
    fx = FixtureProvider("hard_part", NOW)
    g = fx.grounds()[0]
    m = fx.measurements_near(g.lat, g.lon, 25)
    back = measurements_from_dict(json.loads(json.dumps(measurements_to_dict(m))))
    assert back == m


def test_edge_values_survive_unchanged():
    """Naive timestamps, missing values and odd units are stored as-is, so validation still rejects them."""
    naive = datetime(2026, 12, 19, 2, 0)
    m = MeasurementsResult(
        ProviderStatus.success("openaq", ["one lookup failed"]),
        [StationInfo("s1", "Stn", 28.5, 77.2, "openaq", None, None, None)],
        [RawMeasurement("s1", "Stn", 28.5, 77.2, "pm25", None, "ppm", naive, "openaq"),
         RawMeasurement("s1", "Stn", 28.5, 77.2, "o3", 12.0, "µg/m³", None, "openaq")],
    )
    back = measurements_from_dict(json.loads(json.dumps(measurements_to_dict(m), ensure_ascii=False)))
    assert back == m
    assert back.measurements[0].reported_at.tzinfo is None
    assert back.status.warnings == ("one lookup failed",)


def test_forecast_round_trip_including_missing_series():
    fx = FixtureProvider("hard_part", NOW)
    f = fx.forecast("ground-a", 0.0, 0.0)
    assert forecast_from_dict(json.loads(json.dumps(forecast_to_dict(f)))) == f
    failed = ForecastResult(ProviderStatus.failure("open-meteo", "unavailable", "down"), None, {}, "note")
    assert forecast_from_dict(forecast_to_dict(failed)) == failed


@pytest.mark.parametrize("bad", [{"v": 2}, {}, [], {"v": 1, "status": {}}])
def test_unreadable_snapshots_raise_snapshot_error(bad):
    with pytest.raises(SnapshotError):
        measurements_from_dict(bad)
    with pytest.raises(SnapshotError):
        forecast_from_dict(bad)
