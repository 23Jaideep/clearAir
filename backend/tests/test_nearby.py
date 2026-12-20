"""/nearby: the evidence-aware comparison for grounds near any point (made-up providers, no network)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from clearair import nearby
from clearair.api import handler
from clearair.finder.fixtures import FixtureGrounds
from clearair.providers.base import ProviderStatus
from clearair.providers.fixtures import ORIGIN, FixtureProvider
from clearair.providers.geoapify import GroundSearchResult

NOW = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)  # 08:00 IST
LAT, LON = ORIGIN


class EmptySearch:
    def search(self, lat, lon, radius_km):
        return GroundSearchResult(ProviderStatus.success("geoapify"), grounds=[], radius_km=radius_km,
                                  searched_km=radius_km, complete=True)


class FailingSearch:
    def search(self, lat, lon, radius_km):
        return GroundSearchResult(ProviderStatus.failure("geoapify", "rate_limited", "x"), radius_km=radius_km)


def run(search=None, scenario="hard_part", radius=15.0, measurements=None, forecasts=None):
    fx = FixtureProvider(scenario, NOW)
    return nearby.compare_nearby(
        LAT, LON, radius, NOW, ground_search=search or FixtureGrounds(),
        measurements=measurements or (lambda: fx), forecasts=forecasts or (lambda: fx))


def test_compares_the_nearest_grounds_with_the_full_method():
    out = run()
    assert out["outcome"] == "ok"
    cmp = out["comparison"]
    assert 1 <= len(cmp["grounds"]) <= nearby.MAX_GROUNDS
    assert out["search"]["grounds_compared"] == len(cmp["grounds"])
    assert all(g["id"].startswith("osm-") and g["ground_type"] == "real" for g in cmp["grounds"])
    # the same evidence-aware output as the dashboard: decision, per-ground confidence and ranges
    assert cmp["recommendation"]["ground"]["decision"] in (
        "clear", "safer_choice", "close_call", "only_option", "insufficient_data")
    for a in cmp["recommendation"]["ground"]["assessments"]:
        if a["has_data"]:
            assert a["aqi_low"] <= a["aqi"] <= a["aqi_high"]


def test_private_grounds_go_last_and_only_the_nearest_are_kept():
    found = FixtureGrounds().search(LAT, LON, 15).grounds
    picked = nearby.pick_grounds(found)
    assert len(picked) == min(nearby.MAX_GROUNDS, len(found))
    public = [g for g in picked if g.access != "private"]
    assert [g.distance_km for g in public] == sorted(g.distance_km for g in public)
    if any(g.access == "private" for g in picked):
        assert picked[-1].access == "private"


def test_ids_are_short_and_stable():
    g = FixtureGrounds().search(LAT, LON, 15).grounds[0]
    assert nearby.ground_id(g) == nearby.ground_id(g) and len(nearby.ground_id(g)) == 14


def test_no_grounds_found_is_an_answer_not_an_error():
    out = run(search=EmptySearch())
    assert out["outcome"] == "no_grounds" and out["comparison"] is None
    assert "No cricket grounds" in out["message"]


def test_ground_search_outage():
    out = run(search=FailingSearch())
    assert out["outcome"] == "grounds_unavailable" and out["search"]["error_code"] == "rate_limited"


def test_a_crashing_provider_is_reported_per_ground_never_invented():
    class Boom:
        source = "openaq"

        def measurements_near(self, lat, lon, radius_km):
            raise RuntimeError("bug")

    out = run(measurements=lambda: Boom())
    cmp = out["comparison"]
    for g in cmp["grounds"]:
        assert g["measured"]["status"]["ok"] is False and g["measured"]["pm25"] is None
    # forecast only: no ground is declared the winner on the forecast alone
    assert cmp["recommendation"]["ground"]["decision"] == "insufficient_data"


def test_every_provider_down_is_unavailable():
    out = run(scenario="provider_down")
    assert out["outcome"] == "unavailable"


# ---------- the HTTP route ----------

def call(params, monkeypatch, mode="stored"):
    monkeypatch.setenv("CLEARAIR_DATA_MODE", mode)
    resp = handler.lambda_handler({"rawPath": "/nearby", "queryStringParameters": params,
                                   "requestContext": {"http": {"method": "GET"}}}, now=NOW)
    return resp["statusCode"], json.loads(resp["body"])


@pytest.mark.parametrize("params,code", [
    ({"lat": "51.5", "lon": "-0.12"}, "outside_india"),
    ({"lat": "28.5", "lon": "77.1", "radius_km": "60"}, "bad_radius"),
    ({"lat": "abc", "lon": "77.1"}, "bad_request"),
    ({"lon": "77.1"}, "bad_request"),
])
def test_route_validation(params, code, monkeypatch):
    status, body = call(params, monkeypatch)
    assert status == 400 and body["error"]["code"] == code


def test_route_refuses_fixture_mode(monkeypatch):
    status, body = call({"lat": "28.5", "lon": "77.1"}, monkeypatch, mode="fixture")
    assert status == 400 and body["error"]["code"] == "nearby_unavailable"


def test_route_answers_with_the_comparison(monkeypatch):
    fx = FixtureProvider("hard_part", NOW)
    monkeypatch.setattr(handler, "_live_ground_search", lambda: FixtureGrounds())
    monkeypatch.setattr(handler, "OpenAQMeasurements", lambda key, fetch=None: fx)
    monkeypatch.setattr(handler, "OpenMeteoForecast", lambda fetch=None: fx)
    status, body = call({"lat": str(LAT), "lon": str(LON), "radius_km": "15"}, monkeypatch)
    assert status == 200 and body["outcome"] == "ok" and body["data_mode"] == "live"
    assert body["comparison"]["grounds"]
    assert "/nearby" in json.loads(handler.lambda_handler({"rawPath": "/"}, now=NOW)["body"])["endpoints"]


def test_route_no_grounds_is_200(monkeypatch):
    monkeypatch.setattr(handler, "_live_ground_search", lambda: EmptySearch())
    status, body = call({"lat": "28.5", "lon": "77.1"}, monkeypatch)
    assert status == 200 and body["outcome"] == "no_grounds"


def test_route_search_outage_is_503(monkeypatch):
    monkeypatch.setattr(handler, "_live_ground_search", lambda: FailingSearch())
    status, body = call({"lat": "28.5", "lon": "77.1"}, monkeypatch)
    assert status == 503 and body["error"]["code"] == "grounds_unavailable"
