"""Cricket grounds near a point, from the Geoapify Places API (OpenStreetMap data).

Geoapify has no cricket category, so we ask for sport pitches, stadiums and sports
centres nearest-first and keep only places whose raw OSM ``sport`` tag mentions
cricket. Results come back nearest-first in pages; we page until the results pass
the search radius or a page cap is hit, and say how far the search really reached.

Known gap: open recreation grounds (``leisure=recreation_ground``) where cricket
is played but which carry no sport tag are not in any Geoapify sport category, so
they are never found. The UI must say so.

Credits: Geoapify charges 1 credit per 20 places returned, so one full page of 500
costs 25 credits. Results may be cached and stored (Geoapify terms), which is what
``CachedGroundSearch`` does, in memory only.

The API key is sent as a query parameter. It is never logged, never put in a
message, and scrubbed from any error text before that text leaves this module.

Attribution required wherever results are shown: "Powered by Geoapify" and
"© OpenStreetMap contributors".
"""
from __future__ import annotations

import dataclasses
import functools
import math
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable

from ..geo import haversine_km
from .base import ProviderStatus
from .http import Fetch, HttpProblem, get_json

SOURCE = "geoapify"
PLACES_URL = "https://api.geoapify.com/v2/places"
CATEGORIES = "sport.pitch,sport.stadium,sport.sports_centre"
PAGE_SIZE = 500          # Geoapify maximum
MAX_PAGES = 2            # at most 1,000 places scanned, about 50 credits
MAX_RADIUS_KM = 25.0     # what callers may ask for
HARD_MAX_RADIUS_KM = 30.0  # provider limit, leaves room for the cache's padding
CREDITS_PER_PLACES = 20  # 1 credit per 20 places returned
MERGE_DISTANCE_KM = 0.15  # an unnamed cricket pitch this close to a named cricket place is the same ground

ATTRIBUTION = "Powered by Geoapify · © OpenStreetMap contributors"
COVERAGE_NOTE = (
    "Only places tagged for cricket in OpenStreetMap are found. Open recreation grounds "
    "with no sport tag are missed."
)

CRICKET_SPORTS = {"cricket", "cricket_nets"}
AREA_FIELDS = ("suburb", "neighbourhood", "quarter", "district", "city", "county")
OSM_TYPES = {"n": "node", "w": "way", "r": "relation"}

# Time budget. The API Lambda has 10 s in total and must also fetch the forecast (3.5 s).
# A full 500-place page in central Delhi took 4.3 s in a live check (3.4 s before the first
# byte), so the ground search gets 5.5 s overall: each page may use what is left, and a
# second page is only requested if at least 2 s remain. Cut-short searches say how far
# they reached. No retries: there is no time for them.
SEARCH_BUDGET_S = 5.5
MIN_PAGE_S = 2.0
PLACE_TIMEOUT_S = 5.0  # autocomplete took 2.7-4.2 s in a live check
default_fetch: Fetch = functools.partial(get_json, timeout_s=SEARCH_BUDGET_S, retries=0)
places_fetch: Fetch = functools.partial(get_json, timeout_s=PLACE_TIMEOUT_S, retries=0)


@dataclass(frozen=True)
class CricketGround:
    place_id: str
    name: str                 # display name; never empty
    named: bool               # False when ``name`` is our "Unnamed cricket ..." label
    lat: float
    lon: float
    distance_km: float        # from the searched point
    kind: str                 # pitch / stadium / sports_centre / nets
    area: str | None          # suburb or nearest area name, for context
    sports: tuple[str, ...]   # every sport tagged on the place, e.g. ("cricket", "soccer")
    access: str | None        # OSM access tag, e.g. "private"; None when untagged
    osm_url: str | None


@dataclass
class GroundSearchResult:
    status: ProviderStatus
    grounds: list[CricketGround] = field(default_factory=list)
    radius_km: float = 0.0
    searched_km: float = 0.0  # how far the search really reached; equals radius_km when complete
    complete: bool = False    # False when the page cap (or a failed later page) cut the search short
    places_scanned: int = 0
    credits_estimate: int = 0  # at 1 credit per 20 places; 0 when served from cache
    cached: bool = False
    attribution: str = ATTRIBUTION
    note: str = COVERAGE_NOTE


def _split_sports(value: object) -> tuple[str, ...]:
    if not isinstance(value, str):
        return ()
    return tuple(s.strip().lower() for s in value.split(";") if s.strip())


def _kind(props: dict, raw: dict, sports: tuple[str, ...]) -> str:
    if "cricket" not in sports:
        return "nets"
    leisure = raw.get("leisure")
    if leisure in ("pitch", "stadium", "sports_centre"):
        return leisure
    for cat in props.get("categories") or ():
        if cat.startswith("sport.") and cat[6:] in ("pitch", "stadium", "sports_centre"):
            return cat[6:]
    return "pitch"


def _area(props: dict) -> str | None:
    for f in AREA_FIELDS:
        v = props.get(f)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _unnamed_label(kind: str, area: str | None) -> str:
    base = {"stadium": "Unnamed cricket stadium", "nets": "Unnamed cricket nets"}.get(kind, "Unnamed cricket ground")
    return f"{base}, {area}" if area else base


def parse_feature(feature: object, lat: float, lon: float) -> CricketGround | None:
    """One GeoJSON feature -> a CricketGround, or None if it is not a cricket place."""
    if not isinstance(feature, dict):
        return None
    props = feature.get("properties")
    if not isinstance(props, dict):
        return None
    raw = (props.get("datasource") or {}).get("raw") or {}
    sports = _split_sports(raw.get("sport"))
    if not CRICKET_SPORTS.intersection(sports):
        return None
    try:
        glat, glon = float(props["lat"]), float(props["lon"])
    except (KeyError, TypeError, ValueError):
        coords = (feature.get("geometry") or {}).get("coordinates")
        if not (isinstance(coords, list) and len(coords) == 2):
            return None
        glon, glat = float(coords[0]), float(coords[1])
    place_id = props.get("place_id")
    if not isinstance(place_id, str) or not place_id:
        return None

    kind = _kind(props, raw, sports)
    area = _area(props)
    name = props.get("name") or raw.get("name")
    named = isinstance(name, str) and bool(name.strip())
    osm_type, osm_id = OSM_TYPES.get(raw.get("osm_type")), raw.get("osm_id")
    access = raw.get("access")
    return CricketGround(
        place_id=place_id,
        name=name.strip() if named else _unnamed_label(kind, area),
        named=named,
        lat=glat,
        lon=glon,
        distance_km=round(haversine_km(lat, lon, glat, glon), 3),
        kind=kind,
        area=area,
        sports=sports,
        access=access if isinstance(access, str) else None,
        osm_url=f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if osm_type and osm_id else None,
    )


def merge_duplicates(grounds: list[CricketGround]) -> list[CricketGround]:
    """Drop repeats: the same place_id twice, and unnamed cricket places lying within
    MERGE_DISTANCE_KM of a named one (OSM often maps the pitch inside a named stadium)."""
    seen: set[str] = set()
    unique = []
    for g in grounds:
        if g.place_id not in seen:
            seen.add(g.place_id)
            unique.append(g)
    named = [g for g in unique if g.named]
    return [
        g for g in unique
        if g.named or not any(haversine_km(g.lat, g.lon, n.lat, n.lon) <= MERGE_DISTANCE_KM for n in named)
    ]


class GeoapifyGrounds:
    source = SOURCE

    def __init__(self, api_key: str | Callable[[], str | None] | None, fetch: Fetch = default_fetch,
                 page_size: int = PAGE_SIZE, max_pages: int = MAX_PAGES,
                 budget_s: float = SEARCH_BUDGET_S, min_page_s: float = MIN_PAGE_S,
                 clock: Callable[[], float] = time.monotonic):
        self._key = api_key
        self._fetch = fetch
        self._page_size = page_size
        self._max_pages = max_pages
        self._budget = budget_s
        self._min_page = min_page_s
        self._clock = clock

    def _api_key(self) -> str | None:
        key = self._key() if callable(self._key) else self._key
        return key.strip() if isinstance(key, str) and key.strip() else None

    def search(self, lat: float, lon: float, radius_km: float) -> GroundSearchResult:
        if not (0 < radius_km <= HARD_MAX_RADIUS_KM):
            raise ValueError(f"radius_km must be > 0 and <= {HARD_MAX_RADIUS_KM}")
        key = self._api_key()
        if key is None:
            return GroundSearchResult(
                ProviderStatus.failure(SOURCE, "missing_api_key", "Geoapify API key is not configured."),
                radius_km=radius_km)

        def scrub(text: str) -> str:
            return text.replace(key, "***")

        params = {
            "categories": CATEGORIES,
            "filter": f"circle:{lon:.5f},{lat:.5f},{round(radius_km * 1000)}",
            "bias": f"proximity:{lon:.5f},{lat:.5f}",
            "limit": self._page_size,
            "apiKey": key,
        }
        found: list[CricketGround] = []
        scanned = credits = 0
        farthest_km = 0.0
        complete = False
        warnings: list[str] = []
        started = self._clock()
        for page in range(self._max_pages):
            remaining = self._budget - (self._clock() - started)
            if page > 0 and remaining < self._min_page:
                warnings.append(f"stopped after page {page}: not enough time left for another page")
                break
            try:
                data = self._fetch(PLACES_URL, params={**params, "offset": page * self._page_size},
                                   timeout_s=max(remaining, self._min_page))
                feats = data["features"]  # type: ignore[index]
                if not isinstance(feats, list):
                    raise TypeError("features is not a list")
            except HttpProblem as e:
                if page == 0:
                    return GroundSearchResult(ProviderStatus.failure(SOURCE, e.code, scrub(str(e))), radius_km=radius_km)
                warnings.append(f"page {page + 1} failed ({e.code}); search stopped early")
                break
            except (KeyError, TypeError) as e:
                if page == 0:
                    return GroundSearchResult(
                        ProviderStatus.failure(SOURCE, "bad_response", scrub(f"unexpected response shape: {e!r}")),
                        radius_km=radius_km)
                warnings.append(f"page {page + 1} had an unexpected shape; search stopped early")
                break
            scanned += len(feats)
            credits += math.ceil(len(feats) / CREDITS_PER_PLACES) if feats else 1
            for ft in feats:
                d = _feature_distance_km(ft, lat, lon)
                if d is not None:
                    farthest_km = max(farthest_km, d)
                g = parse_feature(ft, lat, lon)
                if g is not None and g.distance_km <= radius_km:
                    found.append(g)
            if len(feats) < self._page_size:
                complete = True
                break

        grounds = sorted(merge_duplicates(found), key=lambda g: (g.distance_km, g.name))
        return GroundSearchResult(
            ProviderStatus.success(SOURCE, warnings),
            grounds=grounds,
            radius_km=radius_km,
            searched_km=radius_km if complete else round(min(farthest_km, radius_km), 2),
            complete=complete,
            places_scanned=scanned,
            credits_estimate=credits,
        )


def _feature_distance_km(feature: object, lat: float, lon: float) -> float | None:
    try:
        p = feature["properties"]  # type: ignore[index]
        return haversine_km(lat, lon, float(p["lat"]), float(p["lon"]))
    except (KeyError, TypeError, ValueError):
        return None


class CachedGroundSearch:
    """In-memory cache in front of GeoapifyGrounds (per Lambda container; no DB writes).

    The search centre is snapped to a 0.01° grid (about 1.1 km) so nearby requests share
    one paid search. The shared search covers the radius plus a 1 km pad, then distances
    are recomputed from the caller's real point and grounds outside the radius dropped.
    Only successful searches are cached.
    """

    GRID_DEG = 0.01
    PAD_KM = 1.0

    def __init__(self, provider: GeoapifyGrounds, ttl_s: float = 24 * 3600, max_entries: int = 256,
                 clock: Callable[[], float] = time.monotonic):
        self._provider = provider
        self._ttl = ttl_s
        self._max = max_entries
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple, tuple[float, GroundSearchResult]] = OrderedDict()

    def search(self, lat: float, lon: float, radius_km: float) -> GroundSearchResult:
        if not (0 < radius_km <= MAX_RADIUS_KM):
            raise ValueError(f"radius_km must be > 0 and <= {MAX_RADIUS_KM}")
        clat = round(round(lat / self.GRID_DEG) * self.GRID_DEG, 4)
        clon = round(round(lon / self.GRID_DEG) * self.GRID_DEG, 4)
        key = (clat, clon, radius_km)
        now = self._clock()
        cached = False
        with self._lock:
            hit = self._entries.get(key)
            if hit and now - hit[0] < self._ttl:
                self._entries.move_to_end(key)
                shared, cached = hit[1], True
        if not cached:
            shared = self._provider.search(clat, clon, radius_km + self.PAD_KM)
            if not shared.status.ok:
                return GroundSearchResult(shared.status, radius_km=radius_km)
            with self._lock:
                self._entries[key] = (now, shared)
                self._entries.move_to_end(key)
                while len(self._entries) > self._max:
                    self._entries.popitem(last=False)
        return _recentre(shared, lat, lon, radius_km, clat, clon, cached)


def _recentre(shared: GroundSearchResult, lat: float, lon: float, radius_km: float,
              clat: float, clon: float, cached: bool) -> GroundSearchResult:
    offset_km = haversine_km(lat, lon, clat, clon)
    grounds = []
    for g in shared.grounds:
        d = round(haversine_km(lat, lon, g.lat, g.lon), 3)
        if d <= radius_km:
            grounds.append(dataclasses.replace(g, distance_km=d))
    grounds.sort(key=lambda g: (g.distance_km, g.name))
    reach = radius_km if shared.complete else max(0.0, min(radius_km, shared.searched_km - offset_km))
    return GroundSearchResult(
        shared.status,
        grounds=grounds,
        radius_km=radius_km,
        searched_km=round(reach, 2),
        complete=shared.complete,
        places_scanned=shared.places_scanned,
        credits_estimate=0 if cached else shared.credits_estimate,
        cached=cached,
    )


# ---------- place search (Geoapify Autocomplete) ----------
#
# Autocomplete, not /geocode/search: in a live check "Dadar, Mumbai" sent to search
# returned a Dadar in Madhya Pradesh; autocomplete returned Dadar, Mumbai first.
# Both cost 1 credit per request. Called when the captain submits, not per keystroke.

AUTOCOMPLETE_URL = "https://api.geoapify.com/v1/geocode/autocomplete"
PLACE_LIMIT = 5
MIN_QUERY_LEN, MAX_QUERY_LEN = 3, 100


@dataclass(frozen=True)
class Place:
    name: str
    label: str            # full address, so the captain can tell two "Dadar"s apart
    lat: float
    lon: float
    kind: str | None      # Geoapify result_type: amenity, suburb, city, street, ...
    city: str | None
    state: str | None


@dataclass
class PlaceSearchResult:
    status: ProviderStatus
    places: list[Place] = field(default_factory=list)
    cached: bool = False
    credits_estimate: int = 0
    attribution: str = ATTRIBUTION


def normalise_query(text: str) -> str:
    return " ".join(text.split())


def parse_place(r: object) -> Place | None:
    if not isinstance(r, dict) or r.get("country_code") != "in":
        return None
    try:
        lat, lon = float(r["lat"]), float(r["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    label = r.get("formatted") or ""
    name = r.get("name") or r.get("address_line1") or label
    if not isinstance(name, str) or not name.strip():
        return None
    return Place(name.strip(), label.strip() if isinstance(label, str) and label.strip() else name.strip(),
                 lat, lon, r.get("result_type"), r.get("city"), r.get("state"))


class GeoapifyPlaces:
    source = SOURCE

    def __init__(self, api_key: str | Callable[[], str | None] | None, fetch: Fetch = places_fetch,
                 limit: int = PLACE_LIMIT):
        self._key = api_key
        self._fetch = fetch
        self._limit = limit

    def search(self, text: str) -> PlaceSearchResult:
        text = normalise_query(text)
        if not MIN_QUERY_LEN <= len(text) <= MAX_QUERY_LEN:
            raise ValueError(f"query must be {MIN_QUERY_LEN}-{MAX_QUERY_LEN} characters")
        key = self._key() if callable(self._key) else self._key
        key = key.strip() if isinstance(key, str) and key.strip() else None
        if key is None:
            return PlaceSearchResult(ProviderStatus.failure(SOURCE, "missing_api_key", "Geoapify API key is not configured."))
        params = {"text": text, "filter": "countrycode:in", "limit": self._limit, "format": "json", "lang": "en",
                  "apiKey": key}
        try:
            data = self._fetch(AUTOCOMPLETE_URL, params=params)
            results = data["results"]  # type: ignore[index]
            if not isinstance(results, list):
                raise TypeError("results is not a list")
        except HttpProblem as e:
            return PlaceSearchResult(ProviderStatus.failure(SOURCE, e.code, str(e).replace(key, "***")))
        except (KeyError, TypeError) as e:
            return PlaceSearchResult(ProviderStatus.failure(SOURCE, "bad_response", f"unexpected response shape: {e!r}"))
        places, seen = [], set()
        for r in results:
            p = parse_place(r)
            if p is not None and (p.label, round(p.lat, 4), round(p.lon, 4)) not in seen:
                seen.add((p.label, round(p.lat, 4), round(p.lon, 4)))
                places.append(p)
        return PlaceSearchResult(ProviderStatus.success(SOURCE), places=places, credits_estimate=1)


class CachedPlaceSearch:
    """In-memory cache by normalised, case-folded query. Only successes are cached."""

    def __init__(self, provider: GeoapifyPlaces, ttl_s: float = 24 * 3600, max_entries: int = 512,
                 clock: Callable[[], float] = time.monotonic):
        self._provider = provider
        self._ttl = ttl_s
        self._max = max_entries
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, PlaceSearchResult]] = OrderedDict()

    def search(self, text: str) -> PlaceSearchResult:
        key = normalise_query(text).casefold()
        now = self._clock()
        with self._lock:
            hit = self._entries.get(key)
            if hit and now - hit[0] < self._ttl:
                self._entries.move_to_end(key)
                return dataclasses.replace(hit[1], cached=True, credits_estimate=0)
        result = self._provider.search(text)
        if result.status.ok:
            with self._lock:
                self._entries[key] = (now, result)
                self._entries.move_to_end(key)
                while len(self._entries) > self._max:
                    self._entries.popitem(last=False)
        return result