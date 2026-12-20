"""Provider interfaces and result types.

A measurement provider answers "which stations are near this point, and what did
each last report?" in one call, because some sources (OpenAQ) need a search and
then a per-station lookup. Stations that exist but returned no current value are
still listed in ``stations`` so the UI can say "a station 3 km away has gone quiet".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from ..models import DataSource, ForecastSeries, RawMeasurement


@dataclass(frozen=True)
class ProviderStatus:
    source: DataSource
    ok: bool
    error_code: str | None = None   # unavailable / auth / rate_limited / http_error / bad_response / missing_api_key
    message: str = ""
    warnings: tuple[str, ...] = ()  # partial problems, e.g. one station's lookup failed

    @staticmethod
    def success(source: DataSource, warnings: list[str] | None = None) -> "ProviderStatus":
        return ProviderStatus(source, True, warnings=tuple(warnings or ()))

    @staticmethod
    def failure(source: DataSource, code: str, message: str) -> "ProviderStatus":
        return ProviderStatus(source, False, code, message)


@dataclass(frozen=True)
class StationInfo:
    station_id: str
    name: str
    lat: float
    lon: float
    source: DataSource
    is_monitor: bool | None = None          # reference-grade monitor vs low-cost sensor, if known
    last_reported_at: datetime | None = None  # provider's own "last seen", may be older than any value we got
    provider_name: str | None = None        # who runs the station, e.g. "CPCB"


@dataclass
class MeasurementsResult:
    status: ProviderStatus
    stations: list[StationInfo] = field(default_factory=list)
    measurements: list[RawMeasurement] = field(default_factory=list)


@dataclass
class ForecastResult:
    status: ProviderStatus
    series: ForecastSeries | None = None
    units: dict[str, str | None] = field(default_factory=dict)  # pollutant -> unit as declared
    note: str = ""  # caveats about the model, shown to users


class MeasurementProvider(Protocol):
    source: DataSource

    def measurements_near(self, lat: float, lon: float, radius_km: float) -> MeasurementsResult: ...


class ForecastProvider(Protocol):
    source: DataSource

    def forecast(self, ground_id: str, lat: float, lon: float) -> ForecastResult: ...
