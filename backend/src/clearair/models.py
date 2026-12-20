"""Normalized input types shared by providers, validation and the service layer.

Two kinds of data are kept in separate types on purpose:

* **Measured**: what a monitoring station reported (``RawMeasurement``). Stations
  are never at the ground itself; distance is computed per ground later.
* **Modelled**: a forecast from an atmospheric model (``ForecastSeries``). It is
  never presented as a measurement.

Providers emit one ``RawMeasurement`` per station *per pollutant*, because real
sources (e.g. OpenAQ) report each sensor with its own timestamp. Validation
merges them into one ``ValidStation`` per station.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from .recommend import ForecastHour

DataSource = Literal["fixture", "openaq", "open-meteo", "geoapify"]
GroundType = Literal["sample", "real"]
Pollutant = Literal["pm25", "pm10"]

POLLUTANTS: tuple[str, ...] = ("pm25", "pm10")


@dataclass(frozen=True)
class Ground:
    id: str
    name: str
    lat: float
    lon: float
    ground_type: GroundType
    note: str | None = None  # e.g. how a sample ground's location was chosen


@dataclass(frozen=True)
class RawMeasurement:
    """One pollutant value from one station, exactly as a provider reported it."""
    station_id: str
    station_name: str
    lat: float
    lon: float
    pollutant: str             # expected "pm25" | "pm10"; anything else is rejected
    value: float | None
    unit: str | None
    reported_at: datetime | None  # when the station measured it
    source: DataSource


@dataclass(frozen=True)
class ValidStation:
    """A station's latest trusted values, ready to be placed relative to a ground."""
    station_id: str
    station_name: str
    lat: float
    lon: float
    reported_at: datetime      # UTC; the *oldest* timestamp among the values kept
    pm25: float | None
    pm10: float | None
    source: DataSource


@dataclass(frozen=True)
class ForecastSeries:
    """Hourly modelled concentrations for one ground."""
    ground_id: str
    model: str                 # e.g. "CAMS global"
    fetched_at: datetime
    source: DataSource
    hours: list[ForecastHour] = field(default_factory=list)
    kind: Literal["modelled"] = "modelled"
