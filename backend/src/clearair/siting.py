"""Suggest *sample* ground locations from real station positions.

We have no real grounds, so for demos we place illustrative grounds where they
reproduce the problem statement's hard part using real stations:

* **Ground A, "station next door"**: ``offset_km`` north of the active monitor
  that reported most recently within ``fresh_h`` and is closest to the city centre.
* **Ground B, "far from any station"**: the grid point closest to the city centre
  whose nearest active station is at least ``far_min_km`` away (and at most
  ``far_max_km``, so it still has *some* distant evidence).

These are suggestions only: a person must check them on a map (a grid point can
land in a river or on a highway) and approve them before they go into
``config/grounds.json``. Each suggestion carries a ``note`` explaining how it was
chosen, which ends up in the config and the UI.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from .geo import haversine_km
from .providers.base import StationInfo

KM_PER_DEG_LAT = 111.195


@dataclass(frozen=True)
class Suggestion:
    id: str
    name: str
    lat: float
    lon: float
    note: str
    nearest_station: str
    nearest_km: float
    meets_target: bool

    def to_config(self) -> dict:
        return {"id": self.id, "name": self.name, "lat": self.lat, "lon": self.lon,
                "ground_type": "sample", "note": self.note}


def _move(lat: float, lon: float, east_km: float, north_km: float) -> tuple[float, float]:
    return (round(lat + north_km / KM_PER_DEG_LAT, 5),
            round(lon + east_km / (KM_PER_DEG_LAT * math.cos(math.radians(lat))), 5))


def _nearest(lat: float, lon: float, stations: list[StationInfo]) -> tuple[StationInfo, float]:
    best = min(stations, key=lambda s: haversine_km(lat, lon, s.lat, s.lon))
    return best, haversine_km(lat, lon, best.lat, best.lon)


def active(stations: list[StationInfo], now: datetime, within_h: float) -> list[StationInfo]:
    return [s for s in stations if s.last_reported_at is not None and now - s.last_reported_at <= timedelta(hours=within_h)]


def suggest_next_door(
    stations: list[StationInfo], center: tuple[float, float], now: datetime,
    fresh_h: float = 2.0, offset_km: float = 0.8,
) -> Suggestion | None:
    fresh = active(stations, now, fresh_h)
    monitors = [s for s in fresh if s.is_monitor] or fresh
    if not monitors:
        return None
    s = min(monitors, key=lambda s: haversine_km(center[0], center[1], s.lat, s.lon))
    lat, lon = _move(s.lat, s.lon, 0, offset_km)
    _, d = _nearest(lat, lon, active(stations, now, 48))
    return Suggestion(
        "sample-a", "Sample Ground A (station next door)", lat, lon,
        f"Sample location placed {offset_km} km north of real station '{s.name}' "
        f"(OpenAQ id {s.station_id}), which had reported within {fresh_h:g} h when chosen.",
        s.name, round(d, 2), True,
    )


def suggest_far(
    stations: list[StationInfo], center: tuple[float, float], now: datetime,
    far_min_km: float = 10.0, far_max_km: float = 20.0, search_km: float = 30.0, step_km: float = 1.0,
    active_within_h: float = 48.0,
) -> Suggestion | None:
    live = active(stations, now, active_within_h)
    if not live:
        return None
    n = int(search_km / step_km)
    best_ok: tuple[float, float, float, StationInfo] | None = None   # (dist_from_centre, lat, lon, station)
    best_any: tuple[float, float, float, StationInfo, float] | None = None  # (nearest_km, lat, lon, station, centre_d)
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            if math.hypot(i * step_km, j * step_km) > search_km:
                continue
            lat, lon = _move(center[0], center[1], i * step_km, j * step_km)
            st, d = _nearest(lat, lon, live)
            centre_d = haversine_km(center[0], center[1], lat, lon)
            if far_min_km <= d <= far_max_km and (best_ok is None or centre_d < best_ok[0]):
                best_ok = (centre_d, lat, lon, st)
            if d <= far_max_km and (best_any is None or d > best_any[0]):
                best_any = (d, lat, lon, st, centre_d)
    if best_ok:
        _, lat, lon, st = best_ok
        d = haversine_km(lat, lon, st.lat, st.lon)
        ok = True
    elif best_any:
        d, lat, lon, st, _ = best_any
        ok = False
    else:
        return None
    note = (f"Sample location chosen as the point nearest the city centre whose closest active station "
            f"('{st.name}', OpenAQ id {st.station_id}) is {d:.1f} km away.")
    if not ok:
        note += f" No point within {search_km:g} km was {far_min_km:g}+ km from every station; this is the farthest found."
    return Suggestion("sample-b", "Sample Ground B (far from stations)", lat, lon, note, st.name, round(d, 2), ok)
