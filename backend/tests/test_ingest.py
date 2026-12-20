"""Ingest -> store -> stored providers -> service: the full Phase 6 path, offline."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from clearair.ingest import IngestError, run_ingest
from clearair.ingest import handler as ingest_handler
from clearair.providers.fixtures import FixtureProvider
from clearair.providers.stored import StoredForecast, StoredMeasurements
from clearair.service import Settings, build_recommendation
from clearair.store import LocalStore, StoreError, measurement_key

NOW = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)
SETTINGS = Settings()


def ingest(scenario="hard_part", now=NOW, store=None):
    fx = FixtureProvider(scenario, now)
    store = store if store is not None else LocalStore()
    return run_ingest(fx.grounds(), SETTINGS, store, fx, fx, now), store, fx


def from_store(store, grounds, now):
    return build_recommendation(grounds, StoredMeasurements(store, now), StoredForecast(store, now), now, SETTINGS)


@pytest.mark.parametrize("scenario", ["hard_part", "no_data", "disagreeing_stations", "all_stale"])
def test_stored_answer_equals_direct_answer_at_the_same_moment(scenario):
    _, store, fx = ingest(scenario)
    direct = build_recommendation(fx.grounds(), fx, fx, NOW, SETTINGS)
    assert from_store(store, fx.grounds(), NOW) == direct


def test_stored_readings_age_with_the_request_clock():
    _, store, fx = ingest()
    later = NOW + timedelta(hours=3)
    fresh = from_store(store, fx.grounds(), NOW)
    aged = from_store(store, fx.grounds(), later)
    a0 = {s["station_id"]: s for g in fresh["grounds"] for s in g["stations"]}
    a3 = {s["station_id"]: s for g in aged["grounds"] for s in g["stations"]}
    assert a3["fx-1"]["age_h"] == pytest.approx(a0["fx-1"]["age_h"] + 3)
    assert a0["fx-1"]["freshness_label"] == "fresh" and a3["fx-1"]["freshness_label"] != "fresh"
    c0 = fresh["grounds"][0]["measured"]["confidence"]
    c3 = aged["grounds"][0]["measured"]["confidence"]
    assert c3 < c0  # older evidence, lower confidence; nothing pretends the data is new


def test_summary_counts_and_run_record():
    summary, store, _ = ingest()
    assert summary["ok"] and summary["providers_ok"] and summary["store_errors"] == []
    a = next(g for g in summary["grounds"] if g["id"] == "ground-a")
    assert a["measurements"]["ok"] and a["measurements"]["stored"] and a["measurements"]["readings_saved"] >= 1
    assert a["forecast"]["ok"] and a["forecast"]["hours"] == 49
    assert store.latest_run() == summary


def test_history_is_written_from_validated_values_only():
    _, store, _ = ingest()
    rows = store.readings("fx-1", NOW - timedelta(hours=1), NOW)
    assert len(rows) == 1 and rows[0].pm25 == 150


def test_provider_outage_keeps_last_good_data_and_says_so():
    _, store, fx = ingest("hard_part", NOW)
    down = FixtureProvider("provider_down", NOW + timedelta(minutes=15))
    summary = run_ingest(fx.grounds(), SETTINGS, store, down, down, NOW + timedelta(minutes=15))
    assert not summary["ok"] and not summary["providers_ok"] and summary["store_errors"] == []

    later = NOW + timedelta(minutes=20)
    result = from_store(store, fx.grounds(), later)
    a = next(g for g in result["grounds"] if g["id"] == "ground-a")
    assert a["measured"]["status"]["ok"]  # still serving the earlier data...
    assert any("refresh failing (unavailable)" in w for w in a["measured"]["status"]["warnings"])  # ...and saying so
    assert any("collected 20 min ago" in w for w in a["measured"]["status"]["warnings"])
    assert result["status"] == "ok"


def test_never_collected_is_honest():
    fx = FixtureProvider("hard_part", NOW)
    result = from_store(LocalStore(), fx.grounds(), NOW)
    assert result["status"] == "unavailable"
    assert {g["measured"]["status"]["error_code"] for g in result["grounds"]} == {"not_collected"}


def test_first_runs_all_failing_report_the_provider_error():
    fx = FixtureProvider("provider_down", NOW)
    summary, store, _ = ingest("provider_down")
    result = from_store(store, fx.grounds(), NOW)
    assert result["status"] == "unavailable"
    assert result["grounds"][0]["measured"]["status"]["error_code"] == "unavailable"


class BrokenReadings(LocalStore):
    def put_readings(self, readings, at):
        raise StoreError("store_throttled", "throttled")


def test_storage_errors_finish_every_ground_then_raise():
    store = BrokenReadings()
    with pytest.raises(IngestError) as e:
        ingest(store=store)
    s = e.value.summary
    assert [x["kind"] for x in s["store_errors"]] == ["measurements", "measurements"]
    assert all(g["forecast"]["stored"] for g in s["grounds"])  # forecasts were still saved
    assert store.latest_run() == s


class UnreadableStore(LocalStore):
    def load(self, kind, key):
        raise StoreError("store_unavailable", "network")


def test_unreadable_store_becomes_a_provider_failure():
    fx = FixtureProvider("hard_part", NOW)
    result = from_store(UnreadableStore(), fx.grounds(), NOW)
    assert result["status"] == "unavailable"
    assert result["grounds"][0]["measured"]["status"]["error_code"] == "store_unavailable"


def test_bad_snapshot_is_reported_not_crashing():
    fx = FixtureProvider("hard_part", NOW)
    store = LocalStore()
    g = fx.grounds()[0]
    store.save_success("measurements", measurement_key(g.lat, g.lon, SETTINGS.radius_km), {"v": 99}, NOW)
    m = StoredMeasurements(store, NOW).measurements_near(g.lat, g.lon, SETTINGS.radius_km)
    assert not m.status.ok and m.status.error_code == "bad_snapshot"


def test_old_forecast_gets_a_warning():
    _, store, fx = ingest()
    g = fx.grounds()[0]
    f = StoredForecast(store, NOW + timedelta(hours=7)).forecast(g.id, g.lat, g.lon)
    assert f.status.ok and any("forecast collected 7.0 h ago" in w for w in f.status.warnings)


def test_lambda_entry_point(monkeypatch, tmp_path, capsys):
    """Wiring only: real providers are swapped for fixtures, the store for a local file."""
    fx = FixtureProvider("hard_part", NOW)
    cfg = tmp_path / "grounds.json"
    cfg.write_text(json.dumps({
        "timezone": "Asia/Kolkata", "aqi_standard": "naqi",
        "practice_hours": {"start": 7, "end": 18, "window_hours": 2}, "station_search_radius_km": 25,
        "grounds": [{"id": g.id, "name": g.name, "lat": g.lat, "lon": g.lon, "ground_type": "sample", "note": None}
                    for g in fx.grounds()],
    }), encoding="utf-8")
    monkeypatch.setenv("CLEARAIR_CONFIG", str(cfg))
    monkeypatch.setenv("CLEARAIR_STORE_FILE", str(tmp_path / "store.json"))
    monkeypatch.delenv("CLEARAIR_TABLE", raising=False)
    monkeypatch.setenv("OPENAQ_API_KEY", "not-a-real-key")
    monkeypatch.setattr(ingest_handler, "OpenAQMeasurements", lambda key: fx)
    monkeypatch.setattr(ingest_handler, "OpenMeteoForecast", lambda: fx)
    summary = ingest_handler.lambda_handler({"source": "aws.events"}, None, now=NOW)
    assert summary["ok"]
    out = capsys.readouterr().out
    log = json.loads(out.strip().splitlines()[-1])
    assert log["event"] == "ingest" and log["level"] == "info"
    assert "not-a-real-key" not in out
    assert LocalStore(tmp_path / "store.json").latest_run() == summary
