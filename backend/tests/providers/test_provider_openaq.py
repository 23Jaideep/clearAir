import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from clearair.providers.http import HttpStatusError, NetworkError
from clearair.providers.openaq import OpenAQMeasurements
from clearair.validate import validate_measurements

DATA = Path(__file__).parent / "data"
NOW = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)
LAT, LON = 28.6139, 77.2090


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


class FakeFetch:
    """Routes URLs to saved responses; a value may be an exception to raise."""
    def __init__(self, overrides=None):
        self.routes = {
            "/locations": load("openaq_locations.json"),
            "/locations/101/latest": load("openaq_latest_101.json"),
            "/locations/104/latest": load("openaq_latest_104.json"),
        }
        self.routes.update(overrides or {})
        self.calls = []

    def __call__(self, url, params=None, headers=None):
        path = url.split("/v3", 1)[1]
        self.calls.append((path, params, headers))
        out = self.routes[path]
        if isinstance(out, BaseException):
            raise out
        return out


def provider(fetch=None, **kw):
    return OpenAQMeasurements("test-key", fetch=fetch or FakeFetch(), now=lambda: NOW, **kw)


def test_missing_key_fails_without_network():
    fetch = FakeFetch()
    res = OpenAQMeasurements(None, fetch=fetch).measurements_near(LAT, LON, 25)
    assert not res.status.ok and res.status.error_code == "missing_api_key"
    assert fetch.calls == []


def test_search_request_shape():
    fetch = FakeFetch()
    provider(fetch).measurements_near(LAT, LON, 25)
    path, params, headers = fetch.calls[0]
    assert path == "/locations"
    assert params["coordinates"] == "28.6139,77.2090"  # lat,lon order
    assert params["radius"] == 25000
    assert headers == {"X-API-Key": "test-key"}


def test_radius_capped_at_25_km_with_warning():
    fetch = FakeFetch()
    res = provider(fetch).measurements_near(LAT, LON, 40)
    assert fetch.calls[0][1]["radius"] == 25000
    assert any("capped" in w for w in res.status.warnings)


def test_stations_parsed_filtered_and_sorted_by_distance():
    res = provider().measurements_near(LAT, LON, 25)
    assert res.status.ok
    ids = [s.station_id for s in res.stations]
    # 102 has no PM sensor; 105 has no coordinates; 101 (~0.9 km) before 103 (~1.5 km) before 104 (~15 km)
    assert ids == ["101", "103", "104"]
    s101 = res.stations[0]
    assert s101.is_monitor is True and s101.provider_name == "CPCB"
    assert s101.last_reported_at == datetime(2026, 12, 19, 7, 0, tzinfo=timezone.utc)
    assert res.stations[2].is_monitor is False


def test_latest_values_mapped_to_pollutants_via_sensor_id():
    res = provider().measurements_near(LAT, LON, 25)
    got = {(m.station_id, m.pollutant): (m.value, m.unit) for m in res.measurements}
    assert got == {
        ("101", "pm25"): (182.0, "µg/m³"),
        ("101", "pm10"): (311.0, "µg/m³"),
        ("104", "pm25"): (205.3, "µg/m³"),
    }  # the o3 value at 101 is ignored


def test_silent_station_listed_but_not_queried():
    fetch = FakeFetch()
    res = provider(fetch).measurements_near(LAT, LON, 25)
    assert "103" in [s.station_id for s in res.stations]
    assert "/locations/103/latest" not in [c[0] for c in fetch.calls]
    assert any("silent" in w for w in res.status.warnings)


def test_max_stations_limits_lookups():
    fetch = FakeFetch()
    res = provider(fetch, max_stations=1).measurements_near(LAT, LON, 25)
    assert [c[0] for c in fetch.calls] == ["/locations", "/locations/101/latest"]
    assert any("closest 1" in w for w in res.status.warnings)


def test_one_station_failing_is_a_warning_not_a_failure():
    fetch = FakeFetch({"/locations/104/latest": NetworkError("boom")})
    res = provider(fetch).measurements_near(LAT, LON, 25)
    assert res.status.ok
    assert {m.station_id for m in res.measurements} == {"101"}
    assert any("104" in w and "unavailable" in w for w in res.status.warnings)


@pytest.mark.parametrize("status,code", [(401, "auth"), (429, "rate_limited")])
def test_auth_or_rate_limit_stops_early(status, code):
    fetch = FakeFetch({"/locations/101/latest": HttpStatusError(status, "")})
    res = provider(fetch).measurements_near(LAT, LON, 25)
    assert not res.status.ok and res.status.error_code == code
    assert "/locations/104/latest" not in [c[0] for c in fetch.calls]


@pytest.mark.parametrize("err,code", [(NetworkError("down"), "unavailable"), (HttpStatusError(500, ""), "unavailable"),
                                      (HttpStatusError(401, ""), "auth")])
def test_search_failure_is_a_status_not_an_exception(err, code):
    res = provider(FakeFetch({"/locations": err})).measurements_near(LAT, LON, 25)
    assert not res.status.ok and res.status.error_code == code
    assert res.stations == [] and res.measurements == []


def test_malformed_response_is_bad_response():
    res = provider(FakeFetch({"/locations": {"unexpected": True}})).measurements_near(LAT, LON, 25)
    assert res.status.error_code == "bad_response"


def test_latest_cached_across_calls():
    fetch = FakeFetch()
    p = provider(fetch)
    p.measurements_near(LAT, LON, 25)
    p.measurements_near(LAT + 0.01, LON, 25)
    assert [c[0] for c in fetch.calls].count("/locations/101/latest") == 1


def test_output_validates_cleanly():
    res = provider().measurements_near(LAT, LON, 25)
    val = validate_measurements(res.measurements, NOW)
    assert val.rejections == []
    by_id = {s.station_id: s for s in val.stations}
    assert by_id["101"].pm25 == 182.0 and by_id["101"].pm10 == 311.0
    assert by_id["104"].pm10 is None


def test_naive_timestamp_from_provider_is_flagged_by_validation():
    latest = load("openaq_latest_104.json")
    latest["results"][0]["datetime"]["utc"] = "2026-12-19T06:00:00"  # offset missing
    res = provider(FakeFetch({"/locations/104/latest": latest})).measurements_near(LAT, LON, 25)
    val = validate_measurements(res.measurements, NOW)
    assert [r.reason for r in val.rejections] == ["naive_timestamp"]


# ---------- paging and duplicates ----------

def loc(i, lat, lon, last="2026-12-19T07:00:00Z"):
    return {"id": i, "name": f"L{i}", "coordinates": {"latitude": lat, "longitude": lon}, "isMonitor": True,
            "provider": {"id": 1, "name": "P"}, "datetimeLast": {"utc": last, "local": last},
            "sensors": [{"id": i * 10, "name": "pm25 µg/m³", "parameter": {"id": 2, "name": "pm25", "units": "µg/m³"}}]}


class PagedFetch:
    def __init__(self, pages, latest=None):
        self.pages, self.latest, self.calls = pages, latest or {}, []

    def __call__(self, url, params=None, headers=None):
        path = url.split("/v3", 1)[1]
        self.calls.append((path, dict(params or {})))
        if path == "/locations":
            p = params["page"]
            return {"meta": {}, "results": self.pages[p - 1] if p <= len(self.pages) else []}
        sid = int(path.split("/")[2])
        return {"meta": {}, "results": [{"datetime": {"utc": "2026-12-19T07:00:00Z"}, "value": self.latest.get(sid, 100.0), "sensorsId": sid * 10}]}


def test_pages_until_a_short_page(monkeypatch):
    monkeypatch.setattr(OpenAQMeasurements, "PAGE_SIZE", 2)
    pages = [[loc(1, 28.70, 77.2), loc(2, 28.71, 77.2)], [loc(3, 28.6139, 77.2090)]]  # closest is on page 2
    fetch = PagedFetch(pages)
    res = provider(fetch, max_stations=1).measurements_near(LAT, LON, 25)
    assert [c[1]["page"] for c in fetch.calls if c[0] == "/locations"] == [1, 2]
    assert res.stations[0].station_id == "3"
    assert [m.station_id for m in res.measurements] == ["3"]   # the closest one was queried
    assert not any("truncated" in w for w in res.status.warnings)


def test_paging_stops_at_max_pages_with_warning(monkeypatch):
    monkeypatch.setattr(OpenAQMeasurements, "PAGE_SIZE", 1)
    fetch = PagedFetch([[loc(i, 28.6 + i / 100, 77.2)] for i in range(1, 10)])
    res = provider(fetch, max_pages=3).measurements_near(LAT, LON, 25)
    assert len([c for c in fetch.calls if c[0] == "/locations"]) == 3
    assert any("truncated" in w for w in res.status.warnings)


def test_colocated_active_duplicates_merged_keeping_most_recent():
    pages = [[
        loc(1, 28.6200, 77.2100, last="2026-12-19T06:00:00Z"),
        loc(2, 28.6203, 77.2101, last="2026-12-19T07:00:00Z"),   # ~35 m from 1, newer
        loc(3, 28.6300, 77.2100),                                 # ~1.1 km away: separate site
    ]]
    fetch = PagedFetch(pages, latest={1: 999.0, 2: 150.0, 3: 120.0})
    res = provider(fetch).measurements_near(LAT, LON, 25)
    assert {m.station_id for m in res.measurements} == {"2", "3"}
    assert "/locations/1/latest" not in [c[0] for c in fetch.calls]
    assert any("co-located" in w for w in res.status.warnings)


def test_silent_copy_does_not_count_as_duplicate_of_live_station():
    pages = [[loc(1, 28.62, 77.21, last="2018-02-21T21:15:00Z"), loc(2, 28.62, 77.21)]]
    res = provider(PagedFetch(pages)).measurements_near(LAT, LON, 25)
    assert not any("co-located" in w for w in res.status.warnings)
    assert {m.station_id for m in res.measurements} == {"2"}


# ---------- real captured responses (Delhi, 2026-12-19) ----------

REAL_NOW = datetime(2026, 12, 19, 15, 50, tzinfo=timezone.utc)


class RealFetch:
    def __init__(self):
        self.locs = load("real_openaq_locations_delhi_p1.json")
        self.latest = {sid: load(f"real_openaq_latest_{sid}.json") for sid in (6358, 6254594, 4712609)}

    def __call__(self, url, params=None, headers=None):
        path = url.split("/v3", 1)[1]
        if path == "/locations":
            return self.locs if params["page"] == 1 else {"meta": {}, "results": []}
        return self.latest[int(path.split("/")[2])]


def test_real_delhi_responses_parse_and_validate():
    p = OpenAQMeasurements("k", fetch=RealFetch(), max_stations=3, now=lambda: REAL_NOW)
    res = p.measurements_near(LAT, LON, 25)
    assert res.status.ok
    # 236 / 5755 / 2597 are closer but last reported in 2016-2018: listed, not queried.
    assert p.queried_ids == {"6254594", "6358", "4712609"}
    val = validate_measurements(res.measurements, REAL_NOW)
    assert val.rejections == []
    by_id = {s.station_id: s for s in val.stations}
    assert (by_id["6358"].pm25, by_id["6358"].pm10) == (136.0, 202.0)          # Mandir Marg
    assert by_id["6358"].reported_at == datetime(2026, 12, 19, 14, 30, tzinfo=timezone.utc)
    assert by_id["4712609"].pm10 is None                                        # PM2.5-only sensor
    names = {s.station_id: s.name for s in res.stations}
    assert names["6358"] == "Mandir Marg, New Delhi - DPCC"


def test_real_units_are_micro_sign():
    locs = load("real_openaq_locations_delhi_p1.json")["results"]
    units = {s["parameter"]["units"] for l in locs for s in l["sensors"] if s["parameter"]["name"] in ("pm25", "pm10")}
    assert units == {"\u00b5g/m\u00b3"}  # micro sign, unlike Open-Meteo's Greek mu


def test_station_that_never_reported_is_treated_as_silent():
    never = loc(1, 28.6139, 77.2090)
    never["datetimeLast"] = None
    fetch = PagedFetch([[never, loc(2, 28.62, 77.21)]])
    res = provider(fetch).measurements_near(LAT, LON, 25)
    assert "1" in [s.station_id for s in res.stations]            # still listed
    assert "/locations/1/latest" not in [c[0] for c in fetch.calls]
    assert {m.station_id for m in res.measurements} == {"2"}
