"""Modelled PM forecast from the Open-Meteo Air Quality API (no API key needed).

The data is CAMS model output, not measurement. Outside Europe it comes from CAMS
Global: a ~45 km grid, 3-hourly, updated every 12 h. Grounds a few km apart will
usually get the *same* forecast, so the forecast can tell you *when* air is likely
cleaner, but only station measurements can tell grounds apart.

We request ``timeformat=unixtime`` so times are unambiguous UTC epoch seconds.
Attribution: data from Open-Meteo.com (CC BY 4.0), based on CAMS / Copernicus.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from ..models import ForecastSeries
from ..recommend import ForecastHour
from .base import ForecastResult, ProviderStatus
from .http import Fetch, HttpProblem, get_json

URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
MODEL_NAME = "CAMS (via Open-Meteo)"
NOTE = (
    "Modelled forecast (CAMS via Open-Meteo), about 45 km resolution outside Europe. "
    "Nearby grounds usually share one forecast; station readings are what tell them apart."
)


class OpenMeteoForecast:
    source = "open-meteo"

    def __init__(self, fetch: Fetch = get_json, forecast_days: int = 2,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        if not 1 <= forecast_days <= 7:
            raise ValueError("forecast_days must be 1-7")
        self._fetch = fetch
        self._days = forecast_days
        self._now = now

    def forecast(self, ground_id: str, lat: float, lon: float) -> ForecastResult:
        params = {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "hourly": "pm2_5,pm10",
            "timeformat": "unixtime",
            "timezone": "GMT",
            "forecast_days": self._days,
        }
        try:
            data = self._fetch(URL, params=params)
        except HttpProblem as e:
            return ForecastResult(ProviderStatus.failure(self.source, e.code, str(e)), note=NOTE)
        try:
            return self._parse(ground_id, data)
        except (KeyError, TypeError, ValueError) as e:
            return ForecastResult(ProviderStatus.failure(self.source, "bad_response", f"unexpected response shape: {e!r}"), note=NOTE)

    def _parse(self, ground_id: str, data: object) -> ForecastResult:
        if not isinstance(data, dict):
            raise TypeError("top level is not an object")
        if data.get("error"):
            return ForecastResult(ProviderStatus.failure(self.source, "http_error", str(data.get("reason", "unknown error"))), note=NOTE)
        hourly = data["hourly"]
        units = data.get("hourly_units", {})
        times = hourly["time"]
        pm25 = hourly.get("pm2_5", [None] * len(times))
        pm10 = hourly.get("pm10", [None] * len(times))
        if not (len(times) == len(pm25) == len(pm10)):
            raise ValueError("hourly arrays have different lengths")
        hours = [
            ForecastHour(datetime.fromtimestamp(int(t), tz=timezone.utc), a, b)
            for t, a, b in zip(times, pm25, pm10)
        ]
        warnings = []
        if all(v is None for v in pm25):
            warnings.append("no PM2.5 values in forecast")
        series = ForecastSeries(ground_id, MODEL_NAME, self._now(), self.source, hours)
        return ForecastResult(
            ProviderStatus.success(self.source, warnings),
            series=series,
            units={"pm25": units.get("pm2_5"), "pm10": units.get("pm10")},
            note=NOTE,
        )
