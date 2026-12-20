import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from clearair.finder.forecast import MAX_CELLS, cell_of, fetch_cells
from clearair.providers.http import HttpStatusError, NetworkError
from clearair.providers.openmeteo import URL

REAL_DELHI = json.loads((Path(__file__).parents[1] / "providers" / "data" / "openmeteo_delhi.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 20, 8, 30, tzinfo=timezone.utc)


def fetcher(response):
    calls = []

    def fetch(url, params=None, headers=None):
        calls.append((url, params))
        if isinstance(response, BaseException):
            raise response
        return response

    return fetch, calls


def item(pm25=50.0, pm10=90.0, n=3, location_id=None):
    # Hand-written: made-up values in the Open-Meteo response format.
    t0 = int(datetime(2026, 12, 20, tzinfo=timezone.utc).timestamp())
    d = {"latitude": 28.6, "longitude": 77.2,
         "hourly": {"time": [t0 + 3600 * i for i in range(n)], "pm2_5": [pm25] * n, "pm10": [pm10] * n}}
    if location_id is not None:
        d["location_id"] = location_id
    return d


@pytest.mark.parametrize("point, cell", [
    ((28.5484, 77.2739), (28.5, 77.3)),  # matches the grid point Open-Meteo returned in the live check
    ((19.0176, 72.8562), (19.0, 72.9)),
    ((12.9757, 77.6011), (13.0, 77.6)),
])
def test_cell_of(point, cell):
    assert cell_of(*point) == cell


def test_request_has_one_point_per_cell():
    fetch, calls = fetcher([item(), item(location_id=1)])
    fetch_cells([(28.6, 77.2), (28.5, 77.3)], fetch=fetch, now=lambda: NOW)
    url, params = calls[0]
    assert url == URL
    assert params["latitude"] == "28.6,28.5" and params["longitude"] == "77.2,77.3"
    assert params["hourly"] == "pm2_5,pm10" and params["timeformat"] == "unixtime"
    assert params["timezone"] == "GMT" and params["forecast_days"] == 2


def test_real_single_point_response():
    fetch, _ = fetcher(REAL_DELHI)
    r = fetch_cells([(28.6, 77.2)], fetch=fetch, now=lambda: NOW)
    assert r.status.ok and r.fetched_at == NOW
    cf = r.cells[(28.6, 77.2)]
    assert len(cf.hours) == len(REAL_DELHI["hourly"]["time"])
    assert all(t.tzinfo is not None and t.minute == 0 for t in cf.hours)


def test_list_response_is_mapped_by_location_id():
    fetch, _ = fetcher([item(pm25=10.0), item(pm25=20.0, location_id=1), item(pm25=30.0, location_id=2)])
    cells = [(28.6, 77.2), (28.5, 77.3), (28.4, 77.1)]
    r = fetch_cells(cells, fetch=fetch, now=lambda: NOW)
    assert [next(iter(r.cells[c].hours.values())).pm25 for c in cells] == [10.0, 20.0, 30.0]


def test_nulls_are_kept_as_missing():
    it = item()
    it["hourly"]["pm10"][1] = None
    fetch, _ = fetcher(it)
    hours = list(fetch_cells([(28.6, 77.2)], fetch=fetch).cells[(28.6, 77.2)].hours.values())
    assert hours[1].pm10 is None and hours[1].pm25 == 50.0


@pytest.mark.parametrize("response", [
    [item()],                                     # one item for two cells
    [item(), item(location_id=5)],                # unknown location_id
    [item(), item(location_id=0)],                # duplicate
    [item(), {"hourly": {"time": [1, 2], "pm2_5": [1]}}],  # ragged arrays
    "not json object",
])
def test_bad_shapes(response):
    fetch, _ = fetcher(response)
    r = fetch_cells([(28.6, 77.2), (28.5, 77.3)], fetch=fetch)
    assert not r.status.ok and r.status.error_code == "bad_response" and r.cells == {}


def test_error_object():
    fetch, _ = fetcher({"error": True, "reason": "Latitude must be in range"})
    r = fetch_cells([(28.6, 77.2)], fetch=fetch)
    assert r.status.error_code == "http_error" and "Latitude" in r.status.message


@pytest.mark.parametrize("exc, code", [(NetworkError("timeout"), "unavailable"), (HttpStatusError(429, ""), "rate_limited")])
def test_http_problems(exc, code):
    fetch, _ = fetcher(exc)
    assert fetch_cells([(28.6, 77.2)], fetch=fetch).status.error_code == code


def test_no_cells_no_call():
    fetch, calls = fetcher(item())
    assert fetch_cells([], fetch=fetch).status.ok and calls == []


def test_too_many_cells():
    with pytest.raises(ValueError):
        fetch_cells([(i * 0.1, 77.0) for i in range(MAX_CELLS + 1)], fetch=fetcher(item())[0])
