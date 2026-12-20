from datetime import datetime, timedelta, timezone

import pytest

from clearair.store import LocalStore, StoredReading, StoreError, iso_utc, measurement_key, store_from_env

T0 = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)


def test_success_then_failure_keeps_the_payload():
    s = LocalStore()
    assert s.save_success("forecast", "g1", {"a": 1}, T0)
    s.save_failure("forecast", "g1", "unavailable", "down", T0 + timedelta(minutes=15))
    snap = s.load("forecast", "g1")
    assert snap.payload == {"a": 1}
    assert snap.fetched_at == T0
    assert snap.last_attempt_at == T0 + timedelta(minutes=15)
    assert snap.last_error == "unavailable" and snap.refresh_failing


def test_new_success_clears_the_error():
    s = LocalStore()
    s.save_failure("forecast", "g1", "unavailable", "down", T0)
    assert s.load("forecast", "g1").payload is None
    s.save_success("forecast", "g1", {"a": 2}, T0 + timedelta(minutes=15))
    snap = s.load("forecast", "g1")
    assert snap.payload == {"a": 2} and snap.last_error is None


def test_older_writes_never_replace_newer_ones():
    s = LocalStore()
    s.save_success("forecast", "g1", {"new": True}, T0)
    assert s.save_success("forecast", "g1", {"old": True}, T0 - timedelta(minutes=15)) is False
    s.save_failure("forecast", "g1", "unavailable", "late failure report", T0 - timedelta(minutes=5))
    snap = s.load("forecast", "g1")
    assert snap.payload == {"new": True} and snap.last_error is None


def test_missing_snapshot_is_none():
    assert LocalStore().load("measurements", "nope") is None


def test_readings_are_idempotent_and_range_filtered():
    s = LocalStore()
    rs = [StoredReading("st", "Stn", T0 - timedelta(hours=h), 100.0 + h, None, "openaq") for h in (0, 1, 5)]
    assert s.put_readings(rs + rs[:1], T0) == 3
    got = s.readings("st", T0 - timedelta(hours=2), T0)
    assert [r.pm25 for r in got] == [101.0, 100.0]  # oldest first, 5 h ago excluded
    assert s.readings("other", T0 - timedelta(days=1), T0) == []


def test_runs_and_file_persistence(tmp_path):
    path = tmp_path / "store.json"
    a = LocalStore(path)
    a.save_success("measurements", measurement_key(28.5, 77.2, 25), {"x": 1}, T0)
    a.record_run({"ok": True, "started_at": iso_utc(T0)}, T0)
    b = LocalStore(path)  # another process
    assert b.load("measurements", "28.50000,77.20000,25").payload == {"x": 1}
    assert b.latest_run() == {"ok": True, "started_at": iso_utc(T0)}
    a.record_run({"ok": False}, T0 + timedelta(minutes=15))
    assert b.latest_run() == {"ok": False}  # sees the other process's newer write


def test_corrupt_file_is_a_store_error(tmp_path):
    path = tmp_path / "store.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(StoreError) as e:
        LocalStore(path)
    assert e.value.code == "store_unreadable"


def test_timestamps_must_be_aware():
    with pytest.raises(ValueError):
        iso_utc(datetime(2026, 12, 19))


def test_store_from_env(monkeypatch, tmp_path):
    monkeypatch.delenv("CLEARAIR_TABLE", raising=False)
    monkeypatch.delenv("CLEARAIR_STORE_FILE", raising=False)
    with pytest.raises(StoreError) as e:
        store_from_env()
    assert e.value.code == "store_not_configured"
    monkeypatch.setenv("CLEARAIR_STORE_FILE", str(tmp_path / "s.json"))
    assert isinstance(store_from_env(), LocalStore)
    monkeypatch.setenv("CLEARAIR_TABLE", "clearair")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    from clearair.store.dynamo import DynamoStore
    assert isinstance(store_from_env(), DynamoStore)  # client creation makes no network call
