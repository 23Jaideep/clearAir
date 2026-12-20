"""Named, clearly labelled made-up scenarios (offline; for tests, local dev and demos).

Everything here is invented: ground and station names say "Sample"/"Fixture",
coordinates are offsets from an arbitrary origin, and every result is tagged
``source="fixture"``. Ages are relative to the ``now`` you pass in, so a
scenario looks the same whenever it runs.

Scenarios
---------
hard_part             Ground A has a fresh station 0.8 km away. Ground B, ~30 km
                      across the city, only has a station 16 km away last heard
                      from 9 h ago, which happens to read cleaner.
no_data               The only station is 40 km away (outside the search radius).
disagreeing_stations  Two fresh nearby stations disagree strongly (PM2.5 60 vs 220).
all_stale             Stations nearby but 8-20 h old, plus one that has gone silent.
provider_down         Both providers report "unavailable".

The forecast is a typical winter-smog day shape (worst overnight and early
morning, cleanest early afternoon) and is the *same* for every ground, as a
~45 km model grid would be.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from ..geo import haversine_km
from ..models import ForecastSeries, Ground, RawMeasurement
from ..recommend import ForecastHour
from .base import ForecastResult, MeasurementsResult, ProviderStatus, StationInfo

ORIGIN = (28.50, 77.10)          # arbitrary; scenario coordinates are made up
KM_PER_DEG_LAT = 111.195
IST = timezone(timedelta(hours=5, minutes=30))
UNIT = "µg/m³"

# PM2.5 (µg/m³) by IST hour for a smoggy winter day; PM10 is ~1.8x.
DIURNAL_PM25 = {
    0: 220, 1: 225, 2: 230, 3: 230, 4: 228, 5: 225, 6: 220, 7: 210, 8: 190, 9: 160,
    10: 130, 11: 110, 12: 95, 13: 85, 14: 80, 15: 85, 16: 100, 17: 130, 18: 170,
    19: 195, 20: 205, 21: 210, 22: 215, 23: 218,
}
FORECAST_NOTE = "Fixture forecast: made-up winter-smog day shape, identical for every ground."


def offset(east_km: float, north_km: float) -> tuple[float, float]:
    lat0, lon0 = ORIGIN
    lat = lat0 + north_km / KM_PER_DEG_LAT
    lon = lon0 + east_km / (KM_PER_DEG_LAT * math.cos(math.radians(lat0)))
    return round(lat, 6), round(lon, 6)


@dataclass(frozen=True)
class FixtureGround:
    id: str
    name: str
    east_km: float
    north_km: float
    note: str


@dataclass(frozen=True)
class FixtureStation:
    id: str
    name: str
    east_km: float
    north_km: float
    age_h: float
    pm25: float | None
    pm10: float | None
    is_monitor: bool = True


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    grounds: tuple[FixtureGround, ...]
    stations: tuple[FixtureStation, ...]
    forecast_scale: float = 1.0
    provider_down: bool = False


SCENARIOS: dict[str, Scenario] = {s.name: s for s in [
    Scenario(
        "hard_part",
        "One ground has a fresh station next door; the other only a distant, 9-hour-old reading that looks cleaner.",
        grounds=(
            FixtureGround("ground-a", "Sample Ground A (station next door)", 0, 0,
                          "Fixture: made-up location 0.8 km from a fresh station."),
            FixtureGround("ground-b", "Sample Ground B (far from stations)", 30, 0,
                          "Fixture: made-up location ~30 km from Ground A; nearest station 16 km away."),
        ),
        stations=(
            FixtureStation("fx-1", "Fixture Station 1", -0.8, 0, age_h=0.3, pm25=150, pm10=270),
            FixtureStation("fx-2", "Fixture Station 2", 46, 0, age_h=9, pm25=95, pm10=170),
        ),
    ),
    Scenario(
        "no_data",
        "No station within the search radius of the ground.",
        grounds=(FixtureGround("ground-a", "Sample Ground A (no stations nearby)", 0, 0,
                               "Fixture: made-up location 40 km from the only station."),),
        stations=(FixtureStation("fx-1", "Fixture Station 1", 40, 0, age_h=0.5, pm25=120, pm10=220),),
    ),
    Scenario(
        "disagreeing_stations",
        "Two fresh nearby stations report very different values.",
        grounds=(FixtureGround("ground-a", "Sample Ground A (stations disagree)", 0, 0,
                               "Fixture: made-up location between two stations that disagree."),),
        stations=(
            FixtureStation("fx-1", "Fixture Station 1", 3, 0, age_h=0.5, pm25=60, pm10=110),
            FixtureStation("fx-2", "Fixture Station 2", 0, 4, age_h=0.7, pm25=220, pm10=390),
        ),
    ),
    Scenario(
        "all_stale",
        "Stations nearby but all reports are hours old; one station has gone silent.",
        grounds=(FixtureGround("ground-a", "Sample Ground A (stale data)", 0, 0,
                               "Fixture: made-up location with only old readings nearby."),),
        stations=(
            FixtureStation("fx-1", "Fixture Station 1", 2, 0, age_h=8, pm25=140, pm10=250),
            FixtureStation("fx-2", "Fixture Station 2", 0, 5, age_h=11, pm25=170, pm10=300),
            FixtureStation("fx-3", "Fixture Station 3", -3, 0, age_h=20, pm25=130, pm10=240),
            FixtureStation("fx-4", "Fixture Station 4 (silent)", 0, -1.5, age_h=72, pm25=None, pm10=None),
        ),
    ),
    Scenario(
        "provider_down",
        "Both data providers are unavailable.",
        grounds=(FixtureGround("ground-a", "Sample Ground A", 0, 0, "Fixture: made-up location."),),
        stations=(),
        provider_down=True,
    ),
]}


def list_scenarios() -> list[str]:
    return list(SCENARIOS)


class FixtureProvider:
    """Implements both ``MeasurementProvider`` and ``ForecastProvider``."""
    source = "fixture"

    def __init__(self, scenario: str, now: datetime):
        if scenario not in SCENARIOS:
            raise KeyError(f"unknown scenario {scenario!r}; choose from {list_scenarios()}")
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        self.scenario = SCENARIOS[scenario]
        self.now = now.astimezone(timezone.utc)

    def grounds(self) -> list[Ground]:
        out = []
        for g in self.scenario.grounds:
            lat, lon = offset(g.east_km, g.north_km)
            out.append(Ground(g.id, g.name, lat, lon, "sample", g.note))
        return out

    def measurements_near(self, lat: float, lon: float, radius_km: float) -> MeasurementsResult:
        if self.scenario.provider_down:
            return MeasurementsResult(ProviderStatus.failure(self.source, "unavailable", "Fixture: simulated outage."))
        stations: list[StationInfo] = []
        measurements: list[RawMeasurement] = []
        for st in self.scenario.stations:
            slat, slon = offset(st.east_km, st.north_km)
            if haversine_km(lat, lon, slat, slon) > radius_km:
                continue
            at = self.now - timedelta(hours=st.age_h)
            stations.append(StationInfo(st.id, st.name, slat, slon, self.source, st.is_monitor, at, "Fixture"))
            for pol, val in (("pm25", st.pm25), ("pm10", st.pm10)):
                if val is not None:
                    measurements.append(RawMeasurement(st.id, st.name, slat, slon, pol, val, UNIT, at, self.source))
        stations.sort(key=lambda s: haversine_km(lat, lon, s.lat, s.lon))
        return MeasurementsResult(ProviderStatus.success(self.source), stations, measurements)

    def forecast(self, ground_id: str, lat: float, lon: float) -> ForecastResult:
        if self.scenario.provider_down:
            return ForecastResult(ProviderStatus.failure(self.source, "unavailable", "Fixture: simulated outage."), note=FORECAST_NOTE)
        start = self.now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
        hours = []
        for i in range(49):
            t = start + timedelta(hours=i)
            pm25 = DIURNAL_PM25[t.astimezone(IST).hour] * self.scenario.forecast_scale
            hours.append(ForecastHour(t, round(pm25, 1), round(pm25 * 1.8, 1)))
        series = ForecastSeries(ground_id, "Fixture diurnal profile", self.now, self.source, hours)
        return ForecastResult(ProviderStatus.success(self.source), series, {"pm25": UNIT, "pm10": UNIT}, FORECAST_NOTE)
