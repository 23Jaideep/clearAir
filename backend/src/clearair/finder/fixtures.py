"""Made-up data for the finder in fixture mode (local dev and tests, no API key).

Grounds are invented and placed around whatever point is searched; forecast values
are invented too. The API labels every fixture response as made up. Only the city
coordinates in ``CITIES`` are real, so a search lands somewhere sensible.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from ..geo import haversine_km
from ..providers.base import ProviderStatus
from ..providers.geoapify import CricketGround, GroundSearchResult, Place, PlaceSearchResult, normalise_query

NOTE = "Made-up grounds and made-up forecast values for testing. Nothing here is real air-quality data."

# (bearing in degrees, distance in km, name or None for unnamed, kind)
_LAYOUT = [
    (20, 0.8, "Sample Campus Ground (made up)", "pitch"),
    (110, 1.6, "Sample Cricket Stadium (made up)", "stadium"),
    (200, 3.4, None, "pitch"),
    (300, 6.2, "Sample Club Nets (made up)", "nets"),
    (45, 9.1, "Sample Riverside Ground (made up)", "pitch"),
    (160, 14.5, "Sample Far Ground (made up)", "pitch"),
    (250, 21.0, "Sample Edge Ground (made up)", "pitch"),
]

CITIES = [  # real city-centre coordinates
    ("Delhi", "Delhi", 28.6315, 77.2167),
    ("Mumbai", "Maharashtra", 19.0176, 72.8562),
    ("Bengaluru", "Karnataka", 12.9757, 77.6011),
    ("Kolkata", "West Bengal", 22.5726, 88.3639),
    ("Chennai", "Tamil Nadu", 13.0827, 80.2707),
    ("Hyderabad", "Telangana", 17.3850, 78.4867),
    ("Pune", "Maharashtra", 18.5204, 73.8567),
    ("Ahmedabad", "Gujarat", 23.0225, 72.5714),
    ("Lucknow", "Uttar Pradesh", 26.8467, 80.9462),
    ("Dhanbad", "Jharkhand", 23.7957, 86.4304),
]


def _offset(lat: float, lon: float, bearing_deg: float, km: float) -> tuple[float, float]:
    b = math.radians(bearing_deg)
    dlat = km * math.cos(b) / 111.32
    dlon = km * math.sin(b) / (111.32 * math.cos(math.radians(lat)))
    return round(lat + dlat, 5), round(lon + dlon, 5)


class FixtureGrounds:
    def search(self, lat: float, lon: float, radius_km: float) -> GroundSearchResult:
        grounds = []
        for i, (bearing, km, name, kind) in enumerate(_LAYOUT):
            glat, glon = _offset(lat, lon, bearing, km)
            d = round(haversine_km(lat, lon, glat, glon), 3)
            if d > radius_km:
                continue
            grounds.append(CricketGround(
                place_id=f"fixture-{i}", name=name or "Unnamed cricket ground, Sample Area (made up)",
                named=name is not None, lat=glat, lon=glon, distance_km=d, kind=kind,
                area="Sample Area (made up)", sports=("cricket",), access="private" if i == 0 else None,
                osm_url=None))
        return GroundSearchResult(ProviderStatus.success("fixture"), grounds=grounds, radius_km=radius_km,
                                  searched_km=radius_km, complete=True, places_scanned=len(_LAYOUT))


class FixturePlaces:
    def search(self, text: str) -> PlaceSearchResult:
        q = normalise_query(text).casefold()
        places = [Place(f"{name}", f"{name}, {state}, India (sample search)", la, lo, "city", name, state)
                  for name, state, la, lo in CITIES if q in name.casefold() or name.casefold() in q]
        return PlaceSearchResult(ProviderStatus.success("fixture"), places=places[:5])


def forecast_fetch(now: datetime):
    """A fetch() that answers Open-Meteo multi-point requests with made-up values."""
    day0 = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    def fetch(url, params=None, headers=None):
        lats = [float(x) for x in params["latitude"].split(",")]
        lons = [float(x) for x in params["longitude"].split(",")]
        items = []
        for i, (la, lo) in enumerate(zip(lats, lons)):
            base = 60 + ((round(la * 10) * 7 + round(lo * 10) * 13) % 5) * 25
            times, pm25, pm10 = [], [], []
            for h in range(48):
                t = day0 + timedelta(hours=h)
                ist_hour = (t.hour + 5.5) % 24
                v = round(base * (1 + 0.5 * math.cos(2 * math.pi * (ist_hour - 22) / 24)), 1)  # worst late evening
                times.append(int(t.timestamp()))
                pm25.append(v)
                pm10.append(round(v * 1.7, 1))
            item = {"latitude": la, "longitude": lo, "hourly": {"time": times, "pm2_5": pm25, "pm10": pm10}}
            if i:
                item["location_id"] = i
            items.append(item)
        return items if len(items) > 1 else items[0]

    return fetch
