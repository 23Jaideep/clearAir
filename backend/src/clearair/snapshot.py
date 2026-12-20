"""Turn provider results into plain JSON-safe dicts and back, for storage.

What is stored is exactly what a provider returned, *before* validation. The API
re-runs validation, confidence and comparison on every request against the
request's own clock, so a stored reading ages honestly: a snapshot collected 3 h
ago yields readings that are 3 h older and a confidence that has dropped to match.

Timestamps keep their exact form: a naive timestamp from a provider stays naive,
so validation still rejects it later instead of storage quietly "fixing" it.
"""
from __future__ import annotations

from datetime import datetime

from .models import ForecastSeries, RawMeasurement
from .providers.base import ForecastResult, MeasurementsResult, ProviderStatus, StationInfo
from .recommend import ForecastHour

SCHEMA_VERSION = 1


class SnapshotError(ValueError):
    """A stored snapshot can't be read (wrong schema version or malformed)."""


def _dt(d: datetime | None) -> str | None:
    return d.isoformat() if d is not None else None


def _parse_dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s is not None else None


def _status_to_dict(s: ProviderStatus) -> dict:
    return {"source": s.source, "ok": s.ok, "error_code": s.error_code, "message": s.message, "warnings": list(s.warnings)}


def _status_from_dict(d: dict) -> ProviderStatus:
    return ProviderStatus(d["source"], bool(d["ok"]), d.get("error_code"), d.get("message", ""), tuple(d.get("warnings", ())))


def _check_version(d: dict) -> None:
    if not isinstance(d, dict) or d.get("v") != SCHEMA_VERSION:
        got = d.get("v") if isinstance(d, dict) else type(d).__name__
        raise SnapshotError(f"unsupported snapshot schema {got!r}; expected {SCHEMA_VERSION}")


# ---------- measurements ----------

def measurements_to_dict(m: MeasurementsResult) -> dict:
    return {
        "v": SCHEMA_VERSION,
        "status": _status_to_dict(m.status),
        "stations": [{
            "station_id": s.station_id, "name": s.name, "lat": s.lat, "lon": s.lon, "source": s.source,
            "is_monitor": s.is_monitor, "last_reported_at": _dt(s.last_reported_at), "provider_name": s.provider_name,
        } for s in m.stations],
        "measurements": [{
            "station_id": r.station_id, "station_name": r.station_name, "lat": r.lat, "lon": r.lon,
            "pollutant": r.pollutant, "value": r.value, "unit": r.unit, "reported_at": _dt(r.reported_at), "source": r.source,
        } for r in m.measurements],
    }


def measurements_from_dict(d: dict) -> MeasurementsResult:
    _check_version(d)
    try:
        return MeasurementsResult(
            _status_from_dict(d["status"]),
            [StationInfo(s["station_id"], s["name"], s["lat"], s["lon"], s["source"], s.get("is_monitor"),
                         _parse_dt(s.get("last_reported_at")), s.get("provider_name")) for s in d["stations"]],
            [RawMeasurement(r["station_id"], r["station_name"], r["lat"], r["lon"], r["pollutant"], r.get("value"),
                            r.get("unit"), _parse_dt(r.get("reported_at")), r["source"]) for r in d["measurements"]],
        )
    except (KeyError, TypeError, ValueError) as e:
        raise SnapshotError(f"malformed measurements snapshot: {e!r}") from None


# ---------- forecast ----------

def forecast_to_dict(f: ForecastResult) -> dict:
    series = None
    if f.series is not None:
        s = f.series
        series = {
            "ground_id": s.ground_id, "model": s.model, "fetched_at": _dt(s.fetched_at), "source": s.source,
            "hours": [{"time": _dt(h.time), "pm25": h.pm25, "pm10": h.pm10} for h in s.hours],
        }
    return {"v": SCHEMA_VERSION, "status": _status_to_dict(f.status), "series": series, "units": dict(f.units), "note": f.note}


def forecast_from_dict(d: dict) -> ForecastResult:
    _check_version(d)
    try:
        s = d.get("series")
        series = None
        if s is not None:
            series = ForecastSeries(
                s["ground_id"], s["model"], _parse_dt(s["fetched_at"]), s["source"],
                [ForecastHour(_parse_dt(h["time"]), h.get("pm25"), h.get("pm10")) for h in s["hours"]],
            )
        return ForecastResult(_status_from_dict(d["status"]), series, dict(d.get("units", {})), d.get("note", ""))
    except (KeyError, TypeError, ValueError) as e:
        raise SnapshotError(f"malformed forecast snapshot: {e!r}") from None
