"""Compare the cricket grounds near any point in India, with the dashboard's evidence-aware method.

    find real grounds near the point (Geoapify / OpenStreetMap)
      -> keep the nearest few
      -> for each, in parallel: live station readings (OpenAQ) and the forecast (Open-Meteo)
      -> service.build_recommendation: confidence from each station's distance, age and agreement,
         plausible AQI ranges, a decision that won't trust a cleaner-looking ground on weak evidence,
         and the best practice window

Nothing is invented: a ground with no usable station data says so, and the comparison then
refuses to rank it on the forecast alone (see compare.py).
"""
from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Callable, Protocol

from .models import Ground
from .providers.base import ForecastProvider, ForecastResult, MeasurementProvider, MeasurementsResult, ProviderStatus
from .providers.geoapify import CricketGround, GroundSearchResult
from .service import Settings, build_recommendation

MAX_GROUNDS = 4
DEFAULT_RADIUS_KM = 10.0
MAX_RADIUS_KM = 25.0
STATION_RADIUS_KM = 25.0
SETTINGS = Settings(timezone="Asia/Kolkata", aqi_standard="naqi", practice_start=7, practice_end=18,
                    window_hours=2, radius_km=STATION_RADIUS_KM)


class GroundSearch(Protocol):
    def search(self, lat: float, lon: float, radius_km: float) -> GroundSearchResult: ...


def ground_id(g: CricketGround) -> str:
    """Short, stable id for a found ground (Geoapify place ids are long)."""
    return "osm-" + hashlib.sha1(g.place_id.encode()).hexdigest()[:10]


def pick_grounds(found: list[CricketGround], n: int = MAX_GROUNDS) -> list[CricketGround]:
    """Nearest grounds first; grounds tagged private go last (a team usually can't book them)."""
    return sorted(found, key=lambda g: (g.access == "private", g.distance_km))[:n]


def to_ground(g: CricketGround) -> Ground:
    where = f" in {g.area}" if g.area else ""
    access = " Tagged private in OpenStreetMap." if g.access == "private" else ""
    return Ground(id=ground_id(g), name=g.name, lat=g.lat, lon=g.lon, ground_type="real",
                  note=f"Cricket {g.kind}{where}, {g.distance_km:.1f} km from the searched point "
                       f"(location from OpenStreetMap via Geoapify).{access}")


class _Prefetched:
    """Serves results fetched in parallel beforehand, keyed by coordinates / ground id."""

    def __init__(self, source: str, measurements: dict | None = None, forecasts: dict | None = None):
        self.source = source
        self._m = measurements or {}
        self._f = forecasts or {}

    def measurements_near(self, lat: float, lon: float, radius_km: float) -> MeasurementsResult:
        return self._m[(lat, lon)]

    def forecast(self, ground_id: str, lat: float, lon: float) -> ForecastResult:
        return self._f[ground_id]


def _safe(call: Callable[[], object], source: str, empty: Callable[[ProviderStatus], object]) -> object:
    try:
        return call()
    except Exception as e:  # a provider bug must not take the whole comparison down
        return empty(ProviderStatus.failure(source, "unavailable", f"{type(e).__name__}"))


def compare_nearby(
    lat: float, lon: float, radius_km: float, now: datetime, *,
    ground_search: GroundSearch,
    measurements: Callable[[], MeasurementProvider],
    forecasts: Callable[[], ForecastProvider],
    max_grounds: int = MAX_GROUNDS,
) -> dict:
    """``measurements`` / ``forecasts`` are factories: each ground gets its own provider instance,
    because providers keep per-call state and the calls run in parallel."""
    found = ground_search.search(lat, lon, radius_km)
    search = {
        "radius_km": radius_km,
        "searched_km": found.searched_km,
        "complete": found.complete,
        "grounds_found": len(found.grounds),
        "error_code": None if found.status.ok else found.status.error_code,
        "attribution": found.attribution,
        "note": found.note,
    }
    out: dict = {"query": {"lat": lat, "lon": lon, "radius_km": radius_km}, "search": search, "comparison": None}

    if not found.status.ok:
        return {**out, "outcome": "grounds_unavailable",
                "message": "The ground search is unavailable right now; try again shortly."}
    picked = pick_grounds(found.grounds, max_grounds)
    if not picked:
        return {**out, "outcome": "no_grounds",
                "message": f"No cricket grounds are mapped within {found.searched_km:g} km of this place. "
                           "Try a larger radius or another place."}

    grounds = [to_ground(g) for g in picked]
    with ThreadPoolExecutor(max_workers=2 * len(grounds)) as pool:
        m_jobs = {(g.lat, g.lon): pool.submit(
            _safe, lambda g=g: measurements().measurements_near(g.lat, g.lon, SETTINGS.radius_km),
            "openaq", lambda s: MeasurementsResult(s)) for g in grounds}
        f_jobs = {g.id: pool.submit(
            _safe, lambda g=g: forecasts().forecast(g.id, g.lat, g.lon),
            "open-meteo", lambda s: ForecastResult(s)) for g in grounds}
        m_done = {k: f.result() for k, f in m_jobs.items()}
        f_done = {k: f.result() for k, f in f_jobs.items()}

    comparison = build_recommendation(
        grounds, _Prefetched("openaq", measurements=m_done), _Prefetched("open-meteo", forecasts=f_done), now, SETTINGS,
    )
    search["grounds_compared"] = len(grounds)
    outcome = "unavailable" if comparison["status"] == "unavailable" else "ok"
    message = ("Air-quality data is unavailable right now; try again shortly." if outcome == "unavailable"
               else f"Compared the {len(grounds)} nearest of {len(found.grounds)} cricket grounds found.")
    return {**out, "outcome": outcome, "message": message, "comparison": comparison}
