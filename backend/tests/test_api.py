import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from clearair.api import handler as h
from clearair.models import RawMeasurement
from clearair.providers.base import ForecastResult, MeasurementsResult, ProviderStatus, StationInfo
from clearair.providers.fixtures import FixtureProvider

NOW = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)
ENV = ("CLEARAIR_DATA_MODE", "CLEARAIR_SCENARIO", "CLEARAIR_CONFIG", "OPENAQ_API_KEY", "CORS_ALLOW_ORIGIN",
       "CLEARAIR_TABLE", "CLEARAIR_STORE_FILE", "GEOAPIFY_API_KEY", "GEOAPIFY_API_KEY_PARAM")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


def event(path="/", method="GET", query=None):
    return {"version": "2.0", "rawPath": path, "queryStringParameters": query,
            "requestContext": {"http": {"method": method, "path": path}}}


def call(path="/", method="GET", query=None):
    r = h.lambda_handler(event(path, method, query), None, now=NOW)
    body = json.loads(r["body"]) if r["body"] else None
    return r["statusCode"], r["headers"], body


# ---------- basics ----------

def test_health():
    status, headers, body = call("/health")
    assert status == 200 and body["status"] == "ok" and body["data_mode"] == "fixture"
    assert body["version"] == h.VERSION
    assert headers["Content-Type"].startswith("application/json") and headers["Cache-Control"] == "no-store"


def test_root_lists_endpoints_and_trailing_slash_ok():
    assert call("/")[2]["endpoints"] == ["/finder", "/grounds", "/health", "/history", "/nearby", "/places", "/recommendation"]
    assert call("/health/")[0] == 200


def test_unknown_path_404():
    status, _, body = call("/nope")
    assert status == 404 and body["error"]["code"] == "not_found"


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_only_get(method):
    status, headers, body = call("/recommendation", method)
    assert status == 405 and body["error"]["code"] == "method_not_allowed" and "GET" in headers["Allow"]


def test_head_has_no_body():
    r = h.lambda_handler(event("/health", "HEAD"), None, now=NOW)
    assert r["statusCode"] == 200 and r["body"] == ""


# ---------- CORS ----------

def test_no_cors_headers_unless_configured():
    _, headers, _ = call("/health")
    assert not any(k.startswith("Access-Control") for k in headers)


def test_cors_headers_and_preflight(monkeypatch):
    monkeypatch.setenv("CORS_ALLOW_ORIGIN", "http://localhost:5173")
    _, headers, _ = call("/recommendation")
    assert headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    status, headers, body = call("/recommendation", "OPTIONS")
    assert status == 204 and body is None and "GET" in headers["Access-Control-Allow-Methods"]


# ---------- fixture mode ----------

def test_recommendation_default_scenario():
    status, _, body = call("/recommendation")
    assert status == 200 and body["data_mode"] == "fixture" and body["scenario"] == "hard_part"
    assert body["recommendation"]["ground"]["ground_id"] == "ground-a"
    assert body["notes"][0].startswith("FIXTURE DATA")


def test_scenario_query_and_env_default(monkeypatch):
    assert call("/recommendation", query={"scenario": "no_data"})[2]["status"] == "insufficient_data"
    monkeypatch.setenv("CLEARAIR_SCENARIO", "all_stale")
    assert call("/recommendation")[2]["scenario"] == "all_stale"


def test_unknown_scenario_400():
    status, _, body = call("/recommendation", query={"scenario": "bogus"})
    assert status == 400 and body["error"]["code"] == "unknown_scenario" and "hard_part" in body["error"]["message"]


def test_provider_down_returns_503_with_body():
    status, headers, body = call("/recommendation", query={"scenario": "provider_down"})
    assert status == 503 and headers["Retry-After"] == "300"
    assert body["error"]["code"] == "providers_unavailable" and body["status"] == "unavailable"
    assert body["grounds"][0]["measured"]["status"]["error_code"] == "unavailable"


def test_grounds_fixture():
    status, _, body = call("/grounds", query={"scenario": "hard_part"})
    assert status == 200 and [g["id"] for g in body["grounds"]] == ["ground-a", "ground-b"]
    assert all(g["ground_type"] == "sample" for g in body["grounds"])


def test_bad_mode_is_config_error(monkeypatch):
    monkeypatch.setenv("CLEARAIR_DATA_MODE", "prod")
    status, _, body = call("/health")
    assert status == 500 and body["error"]["code"] == "config_error"


def test_internal_errors_are_not_leaked(monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail")
    monkeypatch.setattr(h, "build_recommendation", boom)
    status, _, body = call("/recommendation")
    assert status == 500 and body["error"]["code"] == "internal_error"
    assert "secret" not in json.dumps(body)
    assert "secret internal detail" in capsys.readouterr().out   # but it is logged


# ---------- live mode (providers replaced, no network) ----------

CONFIG = {
    "timezone": "Asia/Kolkata", "aqi_standard": "naqi",
    "practice_hours": {"start": 7, "end": 18, "window_hours": 2}, "station_search_radius_km": 25,
    "grounds": [{"id": "g1", "name": "Real Ground", "lat": 28.55, "lon": 77.27, "ground_type": "real"}],
}


class FakeOpenAQ:
    source = "openaq"
    seen_keys = []

    def __init__(self, api_key):
        FakeOpenAQ.seen_keys.append(api_key)

    def measurements_near(self, lat, lon, radius_km):
        at = NOW - timedelta(minutes=30)
        st = StationInfo("s1", "Near Station", lat + 0.003, lon, "openaq", True, at, "CPCB")
        return MeasurementsResult(ProviderStatus.success("openaq"), [st], [
            RawMeasurement("s1", st.name, st.lat, st.lon, "pm25", 160.0, "µg/m³", at, "openaq")])


class FakeOpenMeteo:
    source = "open-meteo"

    def forecast(self, ground_id, lat, lon):
        f = FixtureProvider("hard_part", NOW).forecast(ground_id, lat, lon)
        series = f.series.__class__(**{**f.series.__dict__, "source": "open-meteo"})
        return ForecastResult(ProviderStatus.success("open-meteo"), series, f.units, "fake forecast note")


@pytest.fixture
def live(monkeypatch, tmp_path):
    cfg = tmp_path / "grounds.json"
    cfg.write_text(json.dumps(CONFIG), encoding="utf-8")
    monkeypatch.setenv("CLEARAIR_DATA_MODE", "live")
    monkeypatch.setenv("CLEARAIR_CONFIG", str(cfg))
    monkeypatch.setenv("OPENAQ_API_KEY", "k-123")
    monkeypatch.setattr(h, "OpenAQMeasurements", FakeOpenAQ)
    monkeypatch.setattr(h, "OpenMeteoForecast", FakeOpenMeteo)
    return cfg


def test_live_recommendation_uses_config_and_key(live):
    status, _, body = call("/recommendation")
    assert status == 200 and body["data_mode"] == "live" and "scenario" not in body
    assert body["grounds"][0]["name"] == "Real Ground" and body["grounds"][0]["ground_type"] == "real"
    assert body["data_sources"] == ["open-meteo", "openaq"]
    assert not any(n.startswith("FIXTURE") for n in body["notes"])
    assert FakeOpenAQ.seen_keys[-1] == "k-123"


def test_live_rejects_scenario(live):
    status, _, body = call("/recommendation", query={"scenario": "hard_part"})
    assert status == 400 and body["error"]["code"] == "scenario_not_allowed"


def test_live_grounds(live):
    body = call("/grounds")[2]
    assert body == {"data_mode": "live", "grounds": [
        {"id": "g1", "name": "Real Ground", "lat": 28.55, "lon": 77.27, "ground_type": "real", "note": None}]}


def test_live_bad_config_is_500_config_error(live):
    live.write_text("{}", encoding="utf-8")
    status, _, body = call("/recommendation")
    assert status == 500 and body["error"]["code"] == "config_error" and "timezone" in body["error"]["message"]


# ---------- dev server ----------

def test_dev_server_round_trip(monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import dev_server

    monkeypatch.setenv("CORS_ALLOW_ORIGIN", "*")
    srv = dev_server.make_server(0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/recommendation?scenario=hard_part", timeout=10) as r:
            body = json.loads(r.read().decode("utf-8"))
            assert r.status == 200 and r.headers["Access-Control-Allow-Origin"] == "*"
        assert body["recommendation"]["ground"]["ground_id"] == "ground-a"
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/nope", timeout=10)
        assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_to_event_shape():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import dev_server
    e = dev_server.to_event("GET", "/recommendation?scenario=no_data&x=", {"Origin": "http://a"})
    assert e["rawPath"] == "/recommendation"
    assert e["queryStringParameters"] == {"scenario": "no_data", "x": ""}
    assert e["requestContext"]["http"]["method"] == "GET" and e["headers"]["origin"] == "http://a"


# ---------- stored mode (Phase 6) ----------

from clearair.ingest import run_ingest  # noqa: E402
from clearair.service import Settings  # noqa: E402
from clearair.store import LocalStore  # noqa: E402


@pytest.fixture
def stored(monkeypatch, tmp_path):
    """API in stored mode over a local store filled by one ingest run of the hard_part fixture."""
    fx = FixtureProvider("hard_part", NOW)
    cfg = tmp_path / "grounds.json"
    cfg.write_text(json.dumps({
        "timezone": "Asia/Kolkata", "aqi_standard": "naqi",
        "practice_hours": {"start": 7, "end": 18, "window_hours": 2}, "station_search_radius_km": 25,
        "grounds": [{"id": g.id, "name": g.name, "lat": g.lat, "lon": g.lon, "ground_type": "sample", "note": None}
                    for g in fx.grounds()],
    }), encoding="utf-8")
    path = tmp_path / "store.json"
    monkeypatch.setenv("CLEARAIR_DATA_MODE", "stored")
    monkeypatch.setenv("CLEARAIR_CONFIG", str(cfg))
    monkeypatch.setenv("CLEARAIR_STORE_FILE", str(path))
    return fx, path


def fill(fx, path, now=NOW):
    run_ingest(fx.grounds(), Settings(), LocalStore(path), fx, fx, now)


def test_stored_before_any_ingest_is_503_not_collected(stored):
    status, _, body = call("/recommendation")
    assert status == 503 and body["data_mode"] == "stored" and body["last_ingest"] is None
    assert body["grounds"][0]["measured"]["status"]["error_code"] == "not_collected"


def test_stored_recommendation_after_ingest(stored):
    _, path = stored
    t = NOW - timedelta(minutes=10)
    fill(FixtureProvider("hard_part", t), path, t)
    status, _, body = call("/recommendation")
    assert status == 200 and body["data_mode"] == "stored"
    assert body["recommendation"]["ground"]["ground_id"] == "ground-a"
    assert body["last_ingest"] == {"at": "2026-12-19T02:20:00+00:00", "ok": True, "providers_ok": True}
    st = {s["station_id"]: s for g in body["grounds"] for s in g["stations"]}
    assert st["fx-1"]["age_h"] == pytest.approx(0.3 + 10 / 60, abs=0.05)  # aged by the 10 min since ingest


def test_stored_rejects_scenario(stored):
    status, _, body = call("/recommendation", query={"scenario": "hard_part"})
    assert status == 400 and body["error"]["code"] == "scenario_not_allowed"


def test_stored_health_reports_last_ingest(stored):
    fx, path = stored
    assert call("/health")[2]["last_ingest"] is None
    fill(fx, path)
    body = call("/health")[2]
    assert body["data_mode"] == "stored" and body["last_ingest"]["ok"] is True


def test_stored_mode_without_store_is_config_error(stored, monkeypatch):
    monkeypatch.delenv("CLEARAIR_STORE_FILE")
    status, _, body = call("/recommendation")
    assert status == 500 and body["error"]["code"] == "config_error"
    assert "CLEARAIR_TABLE" in body["error"]["message"]


def test_history_reports_readings_and_gaps(stored):
    fx, path = stored
    # Ingest at 3 moments; the station keeps a 0.3 h-old reading each time, but skip a 5 h stretch.
    for t in (NOW - timedelta(hours=8), NOW - timedelta(hours=7), NOW - timedelta(hours=1)):
        fill(FixtureProvider("hard_part", t), path, t)
    status, _, body = call("/history", query={"station": "fx-1", "hours": "12"})
    assert status == 200 and body["station_name"] == "Fixture Station 1"
    assert len(body["readings"]) == 3 and body["readings"][0]["pm25"] == 150
    assert body["last_reported_at"] == "2026-12-19T01:12:00+00:00"
    gaps = body["gaps"]
    assert [g["hours"] for g in gaps] == [3.7, 6.0]  # before the first report, then the 6 h silence
    assert gaps[-1]["to"] == "2026-12-19T01:12:00+00:00"


def test_history_open_ended_gap_when_station_is_silent_now(stored):
    fx, path = stored
    t = NOW - timedelta(hours=5)
    fill(FixtureProvider("hard_part", t), path, t)
    body = call("/history", query={"station": "fx-1", "hours": "6"})[2]
    assert body["gaps"][-1]["to"] is None and body["gaps"][-1]["hours"] == pytest.approx(5.3, abs=0.05)


def test_history_unknown_station_is_empty_not_error(stored):
    status, _, body = call("/history", query={"station": "nope"})
    assert status == 200 and body["readings"] == [] and body["last_reported_at"] is None


@pytest.mark.parametrize("query", [None, {"station": ""}, {"station": "fx-1", "hours": "0"},
                                   {"station": "fx-1", "hours": "169"}, {"station": "fx-1", "hours": "abc"},
                                   {"station": "x" * 129}])
def test_history_bad_requests(stored, query):
    status, _, body = call("/history", query=query)
    assert status == 400 and body["error"]["code"] == "bad_request"


def test_history_needs_stored_mode():
    status, _, body = call("/history", query={"station": "fx-1"})
    assert status == 400 and body["error"]["code"] == "history_unavailable"
