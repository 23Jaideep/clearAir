import json
from pathlib import Path

import pytest

from clearair.providers.geoapify import AUTOCOMPLETE_URL, CachedPlaceSearch, GeoapifyPlaces, parse_place
from clearair.providers.http import HttpStatusError, NetworkError

DATA = Path(__file__).parent / "data"
REAL_DADAR = json.loads((DATA / "real_geoapify_autocomplete_dadar.json").read_text(encoding="utf-8"))
KEY = "test-key-places-0123456789abcdef"


def provider(*responses, key=KEY):
    calls = []

    def fetch(url, params=None, headers=None, timeout_s=None):
        calls.append((url, dict(params)))
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(r, BaseException):
            raise r
        return r

    return GeoapifyPlaces(key, fetch=fetch), calls


def test_request_shape():
    p, calls = provider({"results": []})
    p.search("  Dadar,   Mumbai ")
    url, params = calls[0]
    assert url == AUTOCOMPLETE_URL
    assert params == {"text": "Dadar, Mumbai", "filter": "countrycode:in", "limit": 5, "format": "json",
                      "lang": "en", "apiKey": KEY}


def test_real_dadar_response():
    r = provider(REAL_DADAR)[0].search("Dadar, Mumbai")
    assert r.status.ok and r.credits_estimate == 1 and len(r.places) == 5
    first = r.places[0]
    assert first.name == "Dadar" and "Mumbai" in first.label and first.state
    assert 18.9 < first.lat < 19.1 and 72.8 < first.lon < 72.9
    assert all("Mumbai" in p.label for p in r.places)


def test_non_india_and_malformed_results_dropped():
    results = [
        {"name": "Elsewhere", "formatted": "Elsewhere, Nepal", "lat": 27.7, "lon": 85.3, "country_code": "np"},
        {"name": "No coords", "country_code": "in"},
        {"formatted": "", "country_code": "in", "lat": 1, "lon": 2},
        {"address_line1": "Line One", "formatted": "Line One, Delhi", "lat": 28.6, "lon": 77.2, "country_code": "in"},
        {"address_line1": "Line One", "formatted": "Line One, Delhi", "lat": 28.6, "lon": 77.2, "country_code": "in"},
        "junk",
    ]
    r = provider({"results": results})[0].search("line one")
    assert [(p.name, p.label) for p in r.places] == [("Line One", "Line One, Delhi")]


def test_label_falls_back_to_name():
    p = parse_place({"name": "Somewhere", "lat": 1, "lon": 2, "country_code": "in"})
    assert p.label == "Somewhere"


@pytest.mark.parametrize("text", ["", "ab", "  a  ", "x" * 101])
def test_query_length(text):
    p, calls = provider({"results": []})
    with pytest.raises(ValueError):
        p.search(text)
    assert calls == []


@pytest.mark.parametrize("key", [None, "", lambda: None])
def test_missing_key(key):
    p, calls = provider({"results": []}, key=key)
    r = p.search("Dadar")
    assert r.status.error_code == "missing_api_key" and calls == []


def test_http_error_is_scrubbed():
    r = provider(HttpStatusError(401, f"bad key {KEY}"))[0].search("Dadar")
    assert r.status.error_code == "auth" and KEY not in r.status.message


@pytest.mark.parametrize("resp, code", [({"nope": 1}, "bad_response"), ({"results": "x"}, "bad_response"),
                                        (NetworkError("down"), "unavailable")])
def test_failures(resp, code):
    assert provider(resp)[0].search("Dadar").status.error_code == code


def test_cache_by_normalised_query():
    p, calls = provider(REAL_DADAR)
    c = CachedPlaceSearch(p)
    first = c.search("Dadar, Mumbai")
    again = c.search("  dadar,  MUMBAI ")
    assert len(calls) == 1 and not first.cached and again.cached and again.credits_estimate == 0
    assert again.places == first.places


def test_cache_skips_failures_and_expires():
    t = [0.0]
    p, calls = provider(NetworkError("down"), {"results": []})
    c = CachedPlaceSearch(p, ttl_s=10, clock=lambda: t[0])
    assert not c.search("Dadar").status.ok
    assert c.search("Dadar").status.ok
    c.search("Dadar")
    assert len(calls) == 2
    t[0] = 11
    c.search("Dadar")
    assert len(calls) == 3
