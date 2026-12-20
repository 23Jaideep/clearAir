import json
from pathlib import Path

import pytest

from clearair.geo import haversine_km
from clearair.providers.geoapify import (
    ATTRIBUTION, CATEGORIES, PLACES_URL, CachedGroundSearch, GeoapifyGrounds, merge_duplicates, parse_feature,
)
from clearair.providers.http import HttpStatusError, NetworkError

DATA = Path(__file__).parent / "data"
REAL_DHANBAD = json.loads((DATA / "real_geoapify_places_dhanbad.json").read_text(encoding="utf-8"))
DHANBAD = (23.7957, 86.4304)
KEY = "test-key-0123456789abcdef0123456"

# Hand-written features below use made-up names and ids.
CENTRE = (19.0, 72.85)


def feat(pid, lat, lon, sport="cricket", name=None, leisure="pitch", **props):
    raw = {"sport": sport, "leisure": leisure, "osm_type": "w", "osm_id": 1000 + len(pid)}
    if sport is None:
        raw.pop("sport")
    p = {"place_id": pid, "lat": lat, "lon": lon, "categories": ["sport", f"sport.{leisure}"],
         "datasource": {"sourcename": "openstreetmap", "raw": raw}, **props}
    if name:
        p["name"] = name
    return {"type": "Feature", "properties": p, "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def provider(*pages, key=KEY, page_size=500, max_pages=2, **kw):
    calls = []

    def fetch(url, params=None, headers=None, timeout_s=None):
        calls.append((url, dict(params)))
        timeouts.append(timeout_s)
        r = pages[min(len(calls) - 1, len(pages) - 1)]
        if isinstance(r, BaseException):
            raise r
        return r

    timeouts = []
    p = GeoapifyGrounds(key, fetch=fetch, page_size=page_size, max_pages=max_pages, **kw)
    p.timeouts = timeouts
    return p, calls


def fc(*features):
    return {"type": "FeatureCollection", "features": list(features)}


# ---------- request ----------

def test_request_shape():
    p, calls = provider(fc())
    p.search(*DHANBAD, 10)
    url, params = calls[0]
    assert url == PLACES_URL
    assert params["categories"] == CATEGORIES
    assert params["filter"] == "circle:86.43040,23.79570,10000"
    assert params["bias"] == "proximity:86.43040,23.79570"
    assert params["limit"] == 500 and params["offset"] == 0
    assert params["apiKey"] == KEY


def test_callable_key_is_read_per_search():
    keys = iter(["k1", "k2"])
    calls = []
    p = GeoapifyGrounds(lambda: next(keys), fetch=lambda url, params=None, headers=None, timeout_s=None: calls.append(params) or fc())
    p.search(*CENTRE, 5)
    p.search(*CENTRE, 5)
    assert [c["apiKey"] for c in calls] == ["k1", "k2"]


@pytest.mark.parametrize("key", [None, "", "   ", lambda: None])
def test_missing_key_makes_no_call(key):
    p, calls = provider(fc(), key=key)
    r = p.search(*CENTRE, 5)
    assert not r.status.ok and r.status.error_code == "missing_api_key"
    assert calls == []


@pytest.mark.parametrize("radius", [0, -1, 30.5])
def test_radius_out_of_range(radius):
    p, _ = provider(fc())
    with pytest.raises(ValueError):
        p.search(*CENTRE, radius)


# ---------- real response ----------

def test_real_dhanbad_response():
    p, calls = provider(REAL_DHANBAD)
    r = p.search(*DHANBAD, 10)
    assert r.status.ok and r.complete and len(calls) == 1
    assert r.places_scanned == 15 and r.credits_estimate == 1
    assert r.searched_km == 10
    # The unnamed pitch lies inside Railway Cricket Stadium and is merged into it.
    assert [g.name for g in r.grounds] == ["Railway Cricket Stadium"]
    g = r.grounds[0]
    assert g.named and g.kind == "sports_centre" and g.sports == ("cricket",)
    assert 0.3 < g.distance_km < 0.5
    assert g.area == "Kasturba Nagar"
    assert g.osm_url == "https://www.openstreetmap.org/way/544893785"
    assert r.attribution == ATTRIBUTION and "recreation grounds" in r.note


# ---------- cricket filter and labels ----------

def test_keeps_only_cricket():
    r = provider(fc(
        feat("a", 19.001, 72.85, sport="tennis", name="Tennis Court"),
        feat("b", 19.002, 72.85, sport=None, name="Untagged Pitch"),
        feat("c", 19.010, 72.85, sport="soccer;Cricket", name="Mixed Ground"),
        feat("d", 19.020, 72.85, sport="cricket_nets", name="Nets"),
        feat("e", 19.030, 72.85, sport="cricketball", name="Not cricket"),
    ))[0].search(*CENTRE, 10)
    assert [g.name for g in r.grounds] == ["Mixed Ground", "Nets"]
    assert r.grounds[0].sports == ("soccer", "cricket")
    assert r.grounds[1].kind == "nets"


def test_unnamed_labels_use_area_context():
    a = parse_feature(feat("a", 19.01, 72.85, suburb="Dadar West", city="Mumbai"), *CENTRE)
    b = parse_feature(feat("b", 19.01, 72.85, city="Mumbai"), *CENTRE)
    c = parse_feature(feat("c", 19.01, 72.85), *CENTRE)
    d = parse_feature(feat("d", 19.01, 72.85, leisure="stadium", district="Worli"), *CENTRE)
    assert a.name == "Unnamed cricket ground, Dadar West" and not a.named
    assert b.name == "Unnamed cricket ground, Mumbai"
    assert c.name == "Unnamed cricket ground" and c.area is None
    assert d.name == "Unnamed cricket stadium, Worli" and d.kind == "stadium"


def test_name_falls_back_to_raw_osm_name():
    f = feat("a", 19.01, 72.85)
    f["properties"]["datasource"]["raw"]["name"] = "Raw Name Ground"
    assert parse_feature(f, *CENTRE).name == "Raw Name Ground"


def test_access_tag_is_carried():
    f = feat("a", 19.01, 72.85, name="College Ground")
    f["properties"]["datasource"]["raw"]["access"] = "private"
    assert parse_feature(f, *CENTRE).access == "private"


@pytest.mark.parametrize("bad", [None, "x", {}, {"properties": None},
                                 {"properties": {"datasource": {"raw": {"sport": "cricket"}}}}])
def test_malformed_features_are_skipped(bad):
    assert parse_feature(bad, *CENTRE) is None


def test_geometry_used_when_properties_lack_coordinates():
    f = feat("a", 19.01, 72.86, name="G")
    del f["properties"]["lat"], f["properties"]["lon"]
    g = parse_feature(f, *CENTRE)
    assert (g.lat, g.lon) == (19.01, 72.86)


def test_distance_is_from_search_point():
    g = parse_feature(feat("a", 19.05, 72.85, name="G"), *CENTRE)
    assert g.distance_km == pytest.approx(haversine_km(*CENTRE, 19.05, 72.85), abs=0.001)


def test_grounds_outside_radius_are_dropped():
    r = provider(fc(feat("near", 19.01, 72.85, name="Near"), feat("far", 19.2, 72.85, name="Far")))[0].search(*CENTRE, 5)
    assert [g.name for g in r.grounds] == ["Near"]


# ---------- duplicates ----------

def test_merge_duplicates():
    named = parse_feature(feat("n", 19.01, 72.85, name="Stadium"), *CENTRE)
    inside = parse_feature(feat("u1", 19.0105, 72.85), *CENTRE)    # ~55 m away
    separate = parse_feature(feat("u2", 19.0140, 72.85), *CENTRE)  # ~450 m away
    out = merge_duplicates([named, inside, separate, named])
    assert [g.place_id for g in out] == ["n", "u2"]


def test_two_nearby_named_grounds_both_kept():
    a = parse_feature(feat("a", 19.01, 72.85, name="Ground A"), *CENTRE)
    b = parse_feature(feat("b", 19.0102, 72.85, name="Ground B"), *CENTRE)
    assert len(merge_duplicates([a, b])) == 2


# ---------- paging ----------

def test_full_pages_hit_the_cap_and_report_reach():
    page1 = fc(*[feat(f"a{i}", 19.0 + 0.001 * i, 72.85, name=f"A{i}") for i in range(1, 4)])
    page2 = fc(*[feat(f"b{i}", 19.0 + 0.01 * i, 72.85, sport="tennis") for i in range(1, 4)])
    p, calls = provider(page1, page2, page_size=3, max_pages=2)
    r = p.search(*CENTRE, 10)
    assert [c[1]["offset"] for c in calls] == [0, 3]
    assert not r.complete and r.places_scanned == 6
    assert r.searched_km == pytest.approx(haversine_km(*CENTRE, 19.03, 72.85), abs=0.01)
    assert len(r.grounds) == 3


def test_short_page_completes_the_search():
    page1 = fc(*[feat(f"a{i}", 19.0 + 0.001 * i, 72.85, sport="tennis") for i in range(1, 4)])
    page2 = fc(feat("b", 19.02, 72.85, name="B"))
    p, calls = provider(page1, page2, page_size=3, max_pages=3)
    r = p.search(*CENTRE, 10)
    assert len(calls) == 2 and r.complete and r.searched_km == 10
    assert r.credits_estimate == 2


def test_failed_later_page_keeps_first_page_with_warning():
    page1 = fc(*[feat(f"a{i}", 19.0 + 0.001 * i, 72.85, name=f"A{i}") for i in range(1, 4)])
    p, _ = provider(page1, NetworkError("timeout"), page_size=3)
    r = p.search(*CENTRE, 10)
    assert r.status.ok and not r.complete and len(r.grounds) == 3
    assert any("page 2" in w for w in r.status.warnings)


# ---------- failures ----------

def test_first_page_http_error_is_a_failure_without_the_key():
    p, _ = provider(HttpStatusError(401, f'{{"message":"Invalid apiKey {KEY}"}}'))
    r = p.search(*CENTRE, 10)
    assert not r.status.ok and r.status.error_code == "auth"
    assert KEY not in r.status.message and "***" in r.status.message


def test_bad_shape_is_bad_response():
    r = provider({"unexpected": True})[0].search(*CENTRE, 10)
    assert not r.status.ok and r.status.error_code == "bad_response"


def test_network_error():
    r = provider(NetworkError("URLError: timed out"))[0].search(*CENTRE, 10)
    assert r.status.error_code == "unavailable" and r.grounds == []


# ---------- cache ----------

class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def cached(*pages, **kw):
    p, calls = provider(*pages)
    clock = Clock()
    return CachedGroundSearch(p, clock=clock, **kw), calls, clock


def test_cache_shares_one_search_per_grid_cell():
    c, calls, _ = cached(fc(feat("a", 19.02, 72.85, name="G")))
    r1 = c.search(19.0012, 72.8511, 10)
    r2 = c.search(18.9988, 72.8489, 10)
    assert len(calls) == 1
    assert calls[0][1]["filter"] == "circle:72.85000,19.00000,11000"  # snapped centre, radius + 1 km pad
    assert not r1.cached and r2.cached and r2.credits_estimate == 0
    assert r1.grounds[0].distance_km == pytest.approx(haversine_km(19.0012, 72.8511, 19.02, 72.85), abs=0.001)
    assert r2.grounds[0].distance_km == pytest.approx(haversine_km(18.9988, 72.8489, 19.02, 72.85), abs=0.001)


def test_cache_applies_callers_radius():
    c, _, _ = cached(fc(feat("a", 19.02, 72.85, name="Near"), feat("b", 19.095, 72.85, name="Edge")))
    r = c.search(19.0, 72.85, 10)
    assert [g.name for g in r.grounds] == ["Near"]  # Edge is ~10.6 km: inside the padded search, outside 10 km


def test_cache_key_includes_radius():
    c, calls, _ = cached(fc())
    c.search(*CENTRE, 5)
    c.search(*CENTRE, 10)
    assert len(calls) == 2


def test_cache_expires():
    c, calls, clock = cached(fc(), ttl_s=100)
    c.search(*CENTRE, 5)
    clock.t = 99
    c.search(*CENTRE, 5)
    clock.t = 101
    c.search(*CENTRE, 5)
    assert len(calls) == 2


def test_failures_are_not_cached():
    p, calls = provider(NetworkError("down"), fc(feat("a", 19.01, 72.85, name="G")))
    c = CachedGroundSearch(p)
    assert not c.search(*CENTRE, 5).status.ok
    assert c.search(*CENTRE, 5).grounds[0].name == "G"
    assert len(calls) == 2


def test_cache_evicts_oldest():
    c, calls, _ = cached(fc(), max_entries=2)
    for lat in (19.0, 19.1, 19.2):
        c.search(lat, 72.85, 5)
    c.search(19.2, 72.85, 5)  # still cached
    c.search(19.0, 72.85, 5)  # evicted, fetched again
    assert len(calls) == 4


def test_cached_incomplete_search_reach_accounts_for_offset():
    page = fc(*[feat(f"a{i}", 19.0 + 0.01 * i, 72.85, name=f"A{i}") for i in range(1, 4)])
    p, _ = provider(page, page, page_size=3, max_pages=1)
    c = CachedGroundSearch(p)
    r = c.search(19.004, 72.85, 10)  # snapped to 19.00, ~0.44 km south of the caller
    shared_reach = haversine_km(19.0, 72.85, 19.03, 72.85)
    assert not r.complete
    assert r.searched_km == pytest.approx(shared_reach - haversine_km(19.004, 72.85, 19.0, 72.85), abs=0.02)


def test_cache_rejects_bad_radius():
    c, calls, _ = cached(fc())
    with pytest.raises(ValueError):
        c.search(*CENTRE, 26)
    assert calls == []


# ---------- time budget ----------

class Steps:
    """A clock that moves forward a set amount each time a page is fetched."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_first_page_gets_the_whole_budget():
    p, _ = provider(fc())
    p.search(*CENTRE, 10)
    assert p.timeouts == [pytest.approx(5.5, abs=0.05)]


def test_second_page_skipped_when_time_is_short():
    clock = Steps()
    page = fc(*[feat(f"a{i}", 19.0 + 0.001 * i, 72.85, name=f"A{i}") for i in range(1, 4)])
    p, calls = provider(page, page, page_size=3, clock=clock)
    orig = p._fetch

    def slow(url, params=None, headers=None, timeout_s=None):
        clock.t += 4.3  # a slow first page, like central Delhi (5.5 - 4.3 < 2 s left)
        return orig(url, params=params, headers=headers, timeout_s=timeout_s)

    p._fetch = slow
    r = p.search(*CENTRE, 10)
    assert len(calls) == 1 and r.status.ok and not r.complete and len(r.grounds) == 3
    assert any("not enough time" in w for w in r.status.warnings)


def test_second_page_gets_the_remaining_time():
    clock = Steps()
    page = fc(*[feat(f"a{i}", 19.0 + 0.001 * i, 72.85, name=f"A{i}") for i in range(1, 4)])
    p, calls = provider(page, fc(), page_size=3, clock=clock)
    orig = p._fetch

    def fetch(url, params=None, headers=None, timeout_s=None):
        clock.t += 1.5
        return orig(url, params=params, headers=headers, timeout_s=timeout_s)

    p._fetch = fetch
    r = p.search(*CENTRE, 10)
    assert len(calls) == 2 and r.complete
    assert p.timeouts == [5.5, 4.0]