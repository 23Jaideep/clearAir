"""Hourly PM forecasts for many grounds in one Open-Meteo request.

Open-Meteo snaps every point to its nearest 0.1° grid point, so grounds in the
same 0.1° cell always get the same forecast. We therefore ask once per cell, at the
cell's grid point, in a single multi-coordinate request (charged one call per
coordinate). The response is a JSON list in input order; a single coordinate
returns a plain object.

Values are CAMS model output, not measurements.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from ..providers.base import ProviderStatus
from ..providers.http import Fetch, HttpProblem, get_json
from ..providers.openmeteo import MODEL_NAME, URL
from ..recommend import ForecastHour

SOURCE = "open-meteo"
CELL_DEG = 0.1
MAX_CELLS = 36  # a 25 km circle spans about 25 cells

Cell = tuple[float, float]

# Open-Meteo took ~2.9 s from India in a live check; 3.5 s fits the API's 10 s with the 5.5 s ground search.
default_fetch: Fetch = functools.partial(get_json, timeout_s=3.5, retries=0)


def cell_of(lat: float, lon: float) -> Cell:
    return (round(round(lat / CELL_DEG) * CELL_DEG, 1), round(round(lon / CELL_DEG) * CELL_DEG, 1))


@dataclass(frozen=True)
class CellForecast:
    cell: Cell
    grid_lat: float | None          # the grid point Open-Meteo actually used
    grid_lon: float | None
    hours: dict[datetime, ForecastHour]  # keyed by UTC start of hour


@dataclass
class CellForecastResult:
    status: ProviderStatus
    cells: dict[Cell, CellForecast] = field(default_factory=dict)
    fetched_at: datetime | None = None
    model: str = MODEL_NAME


def _parse_item(cell: Cell, item: object) -> CellForecast:
    if not isinstance(item, dict):
        raise TypeError("forecast item is not an object")
    hourly = item["hourly"]
    times = hourly["time"]
    pm25 = hourly.get("pm2_5", [None] * len(times))
    pm10 = hourly.get("pm10", [None] * len(times))
    if not (len(times) == len(pm25) == len(pm10)):
        raise ValueError("hourly arrays have different lengths")
    hours = {}
    for t, a, b in zip(times, pm25, pm10):
        ts = datetime.fromtimestamp(int(t), tz=timezone.utc)
        hours[ts] = ForecastHour(ts, None if a is None else float(a), None if b is None else float(b))
    return CellForecast(cell, item.get("latitude"), item.get("longitude"), hours)


def fetch_cells(cells: list[Cell], fetch: Fetch = default_fetch,
                now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> CellForecastResult:
    if len(cells) > MAX_CELLS:
        raise ValueError(f"at most {MAX_CELLS} cells per request")
    if not cells:
        return CellForecastResult(ProviderStatus.success(SOURCE), fetched_at=now())
    params = {
        "latitude": ",".join(f"{c[0]:.1f}" for c in cells),
        "longitude": ",".join(f"{c[1]:.1f}" for c in cells),
        "hourly": "pm2_5,pm10",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "forecast_days": 2,  # UTC days; together they always cover the whole of today in IST
    }
    try:
        data = fetch(URL, params=params)
    except HttpProblem as e:
        return CellForecastResult(ProviderStatus.failure(SOURCE, e.code, str(e)))
    if isinstance(data, dict) and data.get("error"):
        return CellForecastResult(ProviderStatus.failure(SOURCE, "http_error", str(data.get("reason", "unknown error"))))
    items = data if isinstance(data, list) else [data]
    try:
        if len(items) != len(cells):
            raise ValueError(f"asked for {len(cells)} points, got {len(items)}")
        out = {}
        for i, item in enumerate(items):
            idx = item.get("location_id", i) if isinstance(item, dict) else i
            if not isinstance(idx, int) or not 0 <= idx < len(cells):
                raise ValueError(f"bad location_id {idx!r}")
            out[cells[idx]] = _parse_item(cells[idx], item)
        if len(out) != len(cells):
            raise ValueError("duplicate location_id")
    except (KeyError, TypeError, ValueError) as e:
        return CellForecastResult(ProviderStatus.failure(SOURCE, "bad_response", f"unexpected response shape: {e!r}"))
    return CellForecastResult(ProviderStatus.success(SOURCE), cells=out, fetched_at=now())
