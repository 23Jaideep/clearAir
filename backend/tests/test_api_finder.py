"""/finder and /places through the Lambda handler. No network: fixture mode, fakes, or a missing key."""
import json
from datetime import datetime, timezone

import pytest

from clearair.api import handler as h
from clearair.finder import fixtures as fx
from clearair.providers.base import ProviderStatus
from clearair.providers.geoapify import CricketGround, GroundSearchResult, Place, PlaceSearchResult
from clearair.providers.http import NetworkError

NOW = datetime(2026, 12, 20, 8, 30, tzinfo=timezone.utc)  # 14:00 IST
ENV = ("CLEARAIR_DATA_MODE", "CLEARAIR_SCENARIO", "CLEARAIR_CONFIG", "OPENAQ_API_KEY", "CORS_ALLOW_ORIGIN",
       "CLEARAIR_TABLE", "CLEARAIR_STORE_FILE", "GEOAPIFY_API_KEY", "GEOAPIFY_API_KEY_PARAM")
DELHI = {"lat": "28.6315", "lon": "77.2167"}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    h.reset_live_caches()
    yield
    h.reset_live_caches()


def call(path, query=None, method="GET"):
    ev = {"version": "2.0", "rawPath": path, "queryStringParameters": query,
          "requestContext": {"http": {"method": method, "path": path}}}
    r = h.lambda_handler(ev, None, now=NOW)
    return r["statusCode"], r["headers"], (json.loads(r["body"]) if r["body"] else None)


def finder(**q):
    return call("/finder", {**DELHI, "start": "15", **q})


# ---------- fixture mode ----------

def test_fixture_finder_is_labelled_made_up():
    status, headers, body = finder(hours="2")
    assert status == 200 and body["data_mode"] == "fixture" and body["outcome"] == "ok"
    assert "Made-up" in body["fixture_note"]
    assert body["counts"]["found"] == 5  # default 10 km radius
    assert all("made up" in r["name"] for r in body["results"])
    assert body["forecast"]["kind"] == "modelled" and "not a station reading" in body["labels"]["data"]
    assert any("Geoapify" in a for a in body["attribution"])
    assert headers["Cache-Control"] == "no-store"


def test_fixture_finder_max_five_of_wider_radius():
    status, _, body = finder(radius_km="25")
    assert status == 200 and body["counts"]["found"] == 7 and len(body["results"]) == 5


def test_defaults_two_hours():
    assert finder()[2]["window"]["hours"] == 2


def test_today_date_accepted_other_days_rejected():
    assert finder(date="2026-12-20")[0] == 200
    status, _, body = finder(date="2026-12-21")
    assert status == 400 and body["error"]["code"] == "date_not_today"


@pytest.mark.parametrize("query, code", [
    ({"lon": "77.2", "start": "15"}, "bad_request"),
    ({"lat": "abc", "lon": "77.2", "start": "15"}, "bad_request"),
    ({"lat": "nan", "lon": "77.2", "start": "15"}, "bad_request"),
    ({"lat": "1e2", "lon": "77.2", "start": "15"}, "bad_request"),
    ({"lat": "51.5", "lon": "-0.12", "start": "15"}, "outside_india"),
    ({**DELHI, "start": "15", "radius_km": "0.5"}, "bad_radius"),
    ({**DELHI, "start": "15", "radius_km": "26"}, "bad_radius"),
    ({**DELHI}, "bad_request"),
    ({**DELHI, "start": "1.5"}, "bad_request"),
    ({**DELHI, "start": "-1"}, "bad_request"),
    ({**DELHI, "start": "13"}, "start_in_past"),
    ({**DELHI, "start": "23", "hours": "2"}, "ends_after_today"),
    ({**DELHI, "start": "15", "hours": "4"}, "bad_hours"),
    ({**DELHI, "start": "15", "hours": "0"}, "bad_hours"),
])
def test_finder_validation(query, code):
    status, _, body = call("/finder", query)
    assert status == 400 and body["error"]["code"] == code and body["error"]["message"]


def test_fixture_places():
    status, _, body = call("/places", {"q": "del"})
    assert status == 200 and [p["name"] for p in body["places"]] == ["Delhi"]
    assert "Sample" in body["fixture_note"]


@pytest.mark.parametrize("q", [None, "", "ab", "x" * 101])
def test_places_validation(q):
    status, _, body = call("/places", {"q": q} if q is not None else None)
    assert status == 400 and body["error"]["code"] == "bad_request"


# ---------- live and stored mode ----------

class FakeGrounds:
    def __init__(self, ok=True):
        self.ok = ok

    def search(self, lat, lon, radius_km):
        if not self.ok:
            return GroundSearchResult(ProviderStatus.failure("geoapify", "rate_limited", "429"), radius_km=radius_km)
        g = CricketGround("p1", "Test Ground", True, 28.64, 77.22, 1.0, "pitch", "Area", ("cricket",), None, None)
        return GroundSearchResult(ProviderStatus.success("geoapify"), grounds=[g], radius_km=radius_km,
                                  searched_km=radius_km, complete=True)


@pytest.fixture(params=["live", "stored"])
def real_mode(request, monkeypatch):
    monkeypatch.setenv("CLEARAIR_DATA_MODE", request.param)
    return request.param


def test_live_finder_uses_geoapify_and_open_meteo(real_mode, monkeypatch):
    monkeypatch.setattr(h, "_live_ground_search", lambda: FakeGrounds())
    monkeypatch.setattr(h, "finder_forecast_fetch", fx.forecast_fetch(NOW))
    status, _, body = finder()
    assert status == 200 and body["data_mode"] == real_mode and "fixture_note" not in body
    assert [r["name"] for r in body["results"]] == ["Test Ground"]


def test_live_finder_without_key_is_503_and_makes_no_call(real_mode, monkeypatch, capsys):
    monkeypatch.setattr(h, "finder_forecast_fetch", lambda *a, **k: pytest.fail("no forecast call expected"))
    status, headers, body = finder()
    assert status == 503 and body["error"]["code"] == "grounds_unavailable" and headers["Retry-After"] == "60"
    assert body["results"] == [] and body["search"]["error_code"] == "missing_api_key"
    log = capsys.readouterr().out
    assert "missing_api_key" in log and "28.63" not in log  # no coordinates in logs


def test_live_finder_ground_search_failure(real_mode, monkeypatch):
    monkeypatch.setattr(h, "_live_ground_search", lambda: FakeGrounds(ok=False))
    status, _, body = finder()
    assert status == 503 and body["search"]["error_code"] == "rate_limited"


def test_live_finder_forecast_failure(real_mode, monkeypatch):
    monkeypatch.setattr(h, "_live_ground_search", lambda: FakeGrounds())

    def down(*a, **k):
        raise NetworkError("timeout")

    monkeypatch.setattr(h, "finder_forecast_fetch", down)
    status, _, body = finder()
    assert status == 503 and body["error"]["code"] == "forecast_unavailable" and body["results"] == []
    assert body["counts"]["found"] == 1


def test_live_search_object_is_reused_per_container(monkeypatch):
    monkeypatch.setenv("CLEARAIR_DATA_MODE", "live")
    assert h._live_ground_search() is h._live_ground_search()
    assert h._live_place_search() is h._live_place_search()


class FakePlaces:
    def search(self, text):
        return PlaceSearchResult(ProviderStatus.success("geoapify"),
                                 places=[Place("Dadar", "Dadar, Mumbai, MH, India", 19.02, 72.84, "amenity", "Mumbai", "MH")])


def test_live_places(real_mode, monkeypatch):
    monkeypatch.setattr(h, "_live_place_search", lambda: FakePlaces())
    status, _, body = call("/places", {"q": "Dadar"})
    assert status == 200 and body["places"][0]["label"] == "Dadar, Mumbai, MH, India"
    assert "fixture_note" not in body and "Geoapify" in body["attribution"]


def test_live_places_without_key_is_503(real_mode, capsys):
    status, _, body = call("/places", {"q": "Shivaji Park"})
    assert status == 503 and body["error"]["code"] == "places_unavailable"
    assert "Shivaji" not in capsys.readouterr().out  # query text not logged
