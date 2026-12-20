from datetime import datetime, timedelta, timezone

import pytest

from clearair.confidence import estimate_ground
from clearair.providers.fixtures import IST, SCENARIOS, FixtureProvider, list_scenarios
from clearair.validate import to_station_readings, validate_forecast, validate_measurements

NOW = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)  # 08:00 IST
RADIUS = 25


def estimates(scenario):
    p = FixtureProvider(scenario, NOW)
    out = {}
    for g in p.grounds():
        res = p.measurements_near(g.lat, g.lon, RADIUS)
        val = validate_measurements(res.measurements, NOW)
        out[g.id] = (estimate_ground(to_station_readings(val.stations, g), NOW), res, val)
    return p, out


def test_expected_scenarios_exist():
    assert set(list_scenarios()) >= {"hard_part", "no_data", "disagreeing_stations", "all_stale", "provider_down"}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_everything_is_labelled_as_fixture(name):
    p = FixtureProvider(name, NOW)
    for g in p.grounds():
        assert g.ground_type == "sample" and g.name.startswith("Sample") and "Fixture" in g.note
        res = p.measurements_near(g.lat, g.lon, RADIUS)
        assert res.status.source == "fixture"
        assert all(m.source == "fixture" and m.station_name.startswith("Fixture") for m in res.measurements)


@pytest.mark.parametrize("name", [n for n, s in SCENARIOS.items() if not s.provider_down])
def test_fixture_data_passes_validation(name):
    _, est = estimates(name)
    for _, _, val in est.values():
        assert val.rejections == []


def test_hard_part_contrast():
    _, est = estimates("hard_part")
    a, b = est["ground-a"][0], est["ground-b"][0]
    # A: one fresh on-site station -> trustworthy
    assert a.stations_used == 1 and a.confidence_label == "High"
    assert a.readings[0].distance_km == pytest.approx(0.8, abs=0.05)
    # B: only a distant, 9-hour-old station -> low confidence, but it *looks* cleaner
    assert b.stations_used == 1 and b.confidence_label == "Low"
    assert b.readings[0].distance_km == pytest.approx(16, abs=0.1)
    assert b.readings[0].age_h == pytest.approx(9)
    assert b.pm25 < a.pm25


def test_hard_part_grounds_do_not_share_stations():
    _, est = estimates("hard_part")
    a_ids = {r.station_id for r in est["ground-a"][0].readings}
    b_ids = {r.station_id for r in est["ground-b"][0].readings}
    assert a_ids.isdisjoint(b_ids)


def test_no_data_gives_no_estimate():
    _, est = estimates("no_data")
    e, res, _ = est["ground-a"]
    assert res.status.ok and res.stations == []
    assert e.pm25 is None and e.confidence_label == "None"


def test_disagreeing_stations_lower_confidence():
    _, est = estimates("disagreeing_stations")
    e = est["ground-a"][0]
    assert e.stations_used == 2 and e.agreement < 0.6


def test_all_stale_lists_silent_station_and_excludes_expired():
    _, est = estimates("all_stale")
    e, res, val = est["ground-a"]
    assert "fx-4" in [s.station_id for s in res.stations]          # silent station still listed
    assert "fx-4" not in [s.station_id for s in val.stations]       # but has no values
    labels = {r.station_id: r.freshness_label for r in e.readings}
    assert labels == {"fx-1": "stale", "fx-2": "stale", "fx-3": "expired"}
    assert e.confidence_label in ("Low", "Medium") and e.stations_used == 2


def test_provider_down():
    p = FixtureProvider("provider_down", NOW)
    g = p.grounds()[0]
    m = p.measurements_near(g.lat, g.lon, RADIUS)
    f = p.forecast(g.id, g.lat, g.lon)
    assert not m.status.ok and m.status.error_code == "unavailable"
    assert not f.status.ok and f.series is None


def test_forecast_same_for_all_grounds_and_cleanest_in_early_afternoon():
    p = FixtureProvider("hard_part", NOW)
    ga, gb = p.grounds()
    fa, fb = p.forecast(ga.id, ga.lat, ga.lon), p.forecast(gb.id, gb.lat, gb.lon)
    assert [h.pm25 for h in fa.series.hours] == [h.pm25 for h in fb.series.hours]
    clean, rej = validate_forecast(fa.series, fa.units)
    assert rej == []
    best = min(clean.hours[:24], key=lambda h: h.pm25)
    assert best.time.astimezone(IST).hour == 14


def test_ages_are_relative_to_now():
    later = NOW + timedelta(days=3)
    p = FixtureProvider("hard_part", later)
    g = p.grounds()[0]
    (m, *_) = p.measurements_near(g.lat, g.lon, RADIUS).measurements
    assert later - m.reported_at == timedelta(hours=0.3)


def test_bad_inputs():
    with pytest.raises(KeyError):
        FixtureProvider("nope", NOW)
    with pytest.raises(ValueError):
        FixtureProvider("hard_part", datetime(2026, 12, 19))
