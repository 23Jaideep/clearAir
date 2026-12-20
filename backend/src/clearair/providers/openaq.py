"""Measured station data from OpenAQ API v3 (https://docs.openaq.org).

Two steps per search point:

1. ``GET /v3/locations?coordinates=lat,lon&radius=<m>`` (radius ≤ 25 km) lists
   stations and their sensors. Each sensor names its parameter and units.
2. ``GET /v3/locations/{id}/latest`` returns each sensor's last value. Results do
   **not** say which pollutant they are, so they are matched to step 1's sensor
   list by ``sensorsId``.

Requests are kept within the free tier (60/min, 2,000/h) by only looking up the
closest ``max_stations`` stations, skipping stations whose last report is older
than ``skip_older_than_h`` (they are still listed, as silent), and caching
lookups per provider instance so overlapping grounds share them.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

from ..geo import haversine_km
from ..models import RawMeasurement
from .base import MeasurementsResult, ProviderStatus, StationInfo
from .http import Fetch, HttpProblem, get_json

BASE_URL = "https://api.openaq.org/v3"
MAX_RADIUS_M = 25_000
WANTED = {"pm25", "pm10"}


def parse_utc(value: object) -> datetime | None:
    """Parse an ISO timestamp. A string without an offset is returned naive on
    purpose, so validation rejects it as ``naive_timestamp`` (visible) rather
    than it silently becoming "missing"."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _dt_utc(obj: object) -> datetime | None:
    """OpenAQ datetime objects look like {"utc": "...Z", "local": "...+05:30"}."""
    return parse_utc(obj.get("utc")) if isinstance(obj, dict) else None


class OpenAQMeasurements:
    source = "openaq"
    PAGE_SIZE = 100
    COLOCATED_KM = 0.1  # active stations closer than this are treated as one site

    def __init__(
        self,
        api_key: str | None,
        fetch: Fetch = get_json,
        max_stations: int = 10,
        skip_older_than_h: float = 48.0,
        max_pages: int = 5,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self._key = api_key
        self._fetch = fetch
        self._max = max_stations
        self._skip_h = skip_older_than_h
        self._max_pages = max_pages
        self._now = now
        self._latest_cache: dict[str, list[dict]] = {}
        self._truncated = False
        self.queried_ids: set[str] = set()  # stations whose latest values were looked up in the last call

    # ---------- public ----------

    def measurements_near(self, lat: float, lon: float, radius_km: float) -> MeasurementsResult:
        if not self._key:
            return MeasurementsResult(ProviderStatus.failure(
                self.source, "missing_api_key", "Set OPENAQ_API_KEY (free key from explore.openaq.org/register)."))
        radius_m = int(min(radius_km * 1000, MAX_RADIUS_M))
        self._truncated = False
        try:
            locations = self.search(lat, lon, radius_m)
        except HttpProblem as e:
            return MeasurementsResult(ProviderStatus.failure(self.source, e.code, str(e)))
        except (KeyError, TypeError, ValueError) as e:
            return MeasurementsResult(ProviderStatus.failure(self.source, "bad_response", f"unexpected locations shape: {e!r}"))

        warnings: list[str] = []
        if radius_km * 1000 > MAX_RADIUS_M:
            warnings.append(f"search radius capped at {MAX_RADIUS_M // 1000} km (OpenAQ limit)")
        if self._truncated:
            warnings.append(f"station list truncated at {self._max_pages * self.PAGE_SIZE}; some stations may be missing")

        stations: list[StationInfo] = []
        sensors_by_station: dict[str, dict[int, tuple[str, str | None]]] = {}
        for loc in locations:
            info, sensors = self._parse_location(loc)
            if info is None or not sensors:
                continue  # no coordinates, or no PM sensor
            stations.append(info)
            sensors_by_station[info.station_id] = sensors
        stations.sort(key=lambda s: haversine_km(lat, lon, s.lat, s.lon))

        now = self._now()
        # A station with no "last reported" time at all has never delivered data: treat it as silent.
        candidates = [
            s for s in stations
            if s.last_reported_at is not None and now - s.last_reported_at <= timedelta(hours=self._skip_h)
        ]
        skipped_silent = len(stations) - len(candidates)
        candidates, merged = self._drop_colocated(candidates)
        to_query = candidates[: self._max]
        if skipped_silent:
            warnings.append(f"{skipped_silent} station(s) silent for over {self._skip_h:.0f} h; not queried")
        if merged:
            warnings.append(f"{merged} co-located duplicate station(s) merged (within {self.COLOCATED_KM * 1000:.0f} m; most recent kept)")
        if len(candidates) > self._max:
            warnings.append(f"only the closest {self._max} active stations were queried")
        self.queried_ids = {s.station_id for s in to_query}

        measurements: list[RawMeasurement] = []
        for s in to_query:
            try:
                rows = self.latest(s.station_id)
            except HttpProblem as e:
                if e.code in ("auth", "rate_limited"):
                    # No point continuing: every further call will fail the same way.
                    return MeasurementsResult(ProviderStatus.failure(self.source, e.code, str(e)), stations, measurements)
                warnings.append(f"station {s.station_id}: latest lookup failed ({e.code})")
                continue
            except (KeyError, TypeError, ValueError) as e:
                warnings.append(f"station {s.station_id}: unexpected latest shape ({e!r})")
                continue
            measurements.extend(self._to_measurements(s, sensors_by_station[s.station_id], rows))

        return MeasurementsResult(ProviderStatus.success(self.source, warnings), stations, measurements)

    def search(self, lat: float, lon: float, radius_m: int) -> list[dict]:
        """All locations in the circle. Results come ordered by id, not distance, so a
        truncated first page can miss the closest stations: keep paging."""
        out: list[dict] = []
        for page in range(1, self._max_pages + 1):
            data = self._get("/locations", {"coordinates": f"{lat:.4f},{lon:.4f}", "radius": radius_m,
                                            "limit": self.PAGE_SIZE, "page": page})
            results = list(data["results"])
            out.extend(results)
            if len(results) < self.PAGE_SIZE:
                return out
        self._truncated = True
        return out

    def search_bbox(self, min_lon: float, min_lat: float, max_lon: float, max_lat: float, limit: int = 1000) -> tuple[list[dict], int | None]:
        """For siting suggestions: all locations in a box. Returns (results, found)."""
        data = self._get("/locations", {"bbox": f"{min_lon:.4f},{min_lat:.4f},{max_lon:.4f},{max_lat:.4f}", "limit": limit})
        found = data.get("meta", {}).get("found")
        return list(data["results"]), found if isinstance(found, int) else None

    def latest(self, station_id: str) -> list[dict]:
        if station_id not in self._latest_cache:
            data = self._get(f"/locations/{station_id}/latest", {})
            self._latest_cache[station_id] = list(data["results"])
        return self._latest_cache[station_id]

    def _drop_colocated(self, stations: list[StationInfo]) -> tuple[list[StationInfo], int]:
        """OpenAQ lists some sites several times (e.g. one id per data feed). Two copies
        counted as independent evidence would inflate confidence, so among stations
        within ``COLOCATED_KM`` of each other keep only the most recently reporting one.
        Order (by distance) is preserved."""
        far_past = datetime.min.replace(tzinfo=timezone.utc)
        by_recency = sorted(stations, key=lambda s: s.last_reported_at or far_past, reverse=True)
        kept: list[StationInfo] = []
        for s in by_recency:
            if all(haversine_km(s.lat, s.lon, k.lat, k.lon) >= self.COLOCATED_KM for k in kept):
                kept.append(s)
        keep_ids = {s.station_id for s in kept}
        return [s for s in stations if s.station_id in keep_ids], len(stations) - len(kept)

    # ---------- parsing ----------

    def _get(self, path: str, params: dict) -> dict:
        data = self._fetch(f"{BASE_URL}{path}", params=params, headers={"X-API-Key": self._key or ""})
        if not isinstance(data, dict) or "results" not in data:
            raise ValueError("response has no 'results'")
        return data

    def station_info(self, loc: dict) -> StationInfo | None:
        info, _ = self._parse_location(loc)
        return info

    def _parse_location(self, loc: dict) -> tuple[StationInfo | None, dict[int, tuple[str, str | None]]]:
        coords = loc.get("coordinates") or {}
        la, lo = coords.get("latitude"), coords.get("longitude")
        if not isinstance(la, (int, float)) or not isinstance(lo, (int, float)):
            return None, {}
        sensors: dict[int, tuple[str, str | None]] = {}
        for s in loc.get("sensors") or []:
            p = s.get("parameter") or {}
            if p.get("name") in WANTED and isinstance(s.get("id"), int):
                sensors[s["id"]] = (p["name"], p.get("units"))
        provider = loc.get("provider") or {}
        info = StationInfo(
            station_id=str(loc["id"]),
            name=loc.get("name") or f"OpenAQ location {loc['id']}",
            lat=float(la), lon=float(lo),
            source=self.source,
            is_monitor=loc.get("isMonitor") if isinstance(loc.get("isMonitor"), bool) else None,
            last_reported_at=_dt_utc(loc.get("datetimeLast")),
            provider_name=provider.get("name") if isinstance(provider, dict) else None,
        )
        return info, sensors

    def _to_measurements(self, s: StationInfo, sensors: dict[int, tuple[str, str | None]], rows: list[dict]) -> list[RawMeasurement]:
        out = []
        for r in rows:
            sid = r.get("sensorsId")
            if sid not in sensors:
                continue  # a non-PM sensor at this station
            pollutant, unit = sensors[sid]
            value = r.get("value")
            out.append(RawMeasurement(
                station_id=s.station_id,
                station_name=s.name,
                lat=s.lat, lon=s.lon,
                pollutant=pollutant,
                value=value if isinstance(value, (int, float)) and not isinstance(value, bool) else None,
                unit=unit,
                reported_at=_dt_utc(r.get("datetime")),
                source=self.source,
            ))
        return out
