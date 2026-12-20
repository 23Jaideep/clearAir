"""Turn raw provider data into trusted inputs, or reject it with a reason.

Validation answers "is this value usable at all?". It does **not** judge how old or
how far away a reading is: staleness and distance are graded later by
``confidence.score_reading``, so an old-but-valid reading is kept here and
down-weighted there.

Every rejection carries a machine-readable ``reason`` code (see ``REASONS``) so
it can be passed through the API and shown to the user.

Rules for station measurements, in the order they are checked:

1. Pollutant must be ``pm25`` or ``pm10``.
2. Station coordinates must be finite and in range.
3. Timestamp must exist, carry a timezone, and be no more than
   ``Limits.max_future`` ahead of ``now``. Timestamps are normalized to UTC.
4. Value must be a finite number.
5. Unit must be µg/m³ (common spellings accepted); other units are rejected, not
   converted.
   Then the value must be > 0 and no higher than the plausibility cap.
6. The same (station, pollutant, timestamp) reported twice is kept once.
7. Only the latest value per (station, pollutant) is kept.
8. If a station's PM2.5 and PM10 timestamps differ by more than
   ``Limits.sync_tolerance``, the older value is dropped, and the station's
   ``reported_at`` is the oldest timestamp among the values kept (conservative).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from .confidence import StationReading
from .geo import haversine_km
from .models import POLLUTANTS, ForecastSeries, Ground, RawMeasurement, ValidStation
from .recommend import ForecastHour

REASONS = {
    "unsupported_pollutant": "Pollutant is not PM2.5 or PM10.",
    "bad_coordinates": "Station latitude/longitude missing or out of range.",
    "missing_timestamp": "No measurement time was given.",
    "naive_timestamp": "Measurement time has no timezone, so its age cannot be known.",
    "future_timestamp": "Measurement time is in the future.",
    "missing_value": "No value was given.",
    "not_a_number": "Value is not a finite number.",
    "non_positive_value": "Value is zero or negative.",
    "implausible_value": "Value is above the plausibility cap for this pollutant.",
    "bad_unit": "Unit is missing or not µg/m³.",
    "duplicate": "Same station, pollutant and time was reported more than once.",
    "superseded": "A newer value for this station and pollutant exists.",
    "out_of_sync": "This pollutant's value is much older than the station's other value.",
}


@dataclass(frozen=True)
class Limits:
    max_future: timedelta = timedelta(minutes=10)   # tolerated clock skew
    max_pm25: float = 1000.0                        # µg/m³, hourly
    max_pm10: float = 2000.0                        # µg/m³, hourly
    sync_tolerance: timedelta = timedelta(hours=1)

    def cap(self, pollutant: str) -> float:
        return self.max_pm25 if pollutant == "pm25" else self.max_pm10


DEFAULT_LIMITS = Limits()


@dataclass(frozen=True)
class Rejection:
    subject: str            # station id, or "forecast:<ground id>"
    pollutant: str | None
    reason: str             # key of REASONS
    detail: str


@dataclass
class ValidationResult:
    stations: list[ValidStation]
    rejections: list[Rejection]


# ---------- helpers ----------

def _is_number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _finite_number(v: object) -> bool:
    return _is_number(v) and math.isfinite(v)  # type: ignore[arg-type]


def normalize_unit(unit: str | None) -> str | None:
    """Map common spellings of µg/m³ to "ug/m3"; return anything else lowercased."""
    if unit is None:
        return None
    u = unit.strip().lower().replace(" ", "")
    u = u.replace("µ", "u").replace("μ", "u").replace("³", "3")  # micro sign, Greek mu
    return u


def is_ugm3(unit: str | None) -> bool:
    return normalize_unit(unit) == "ug/m3"


def check_timestamp(ts: datetime | None, now: datetime, limits: Limits = DEFAULT_LIMITS) -> tuple[datetime | None, str | None, str]:
    """Return (utc_timestamp, None, "") if usable, else (None, reason, detail)."""
    if ts is None:
        return None, "missing_timestamp", "no timestamp"
    if ts.tzinfo is None or ts.utcoffset() is None:
        return None, "naive_timestamp", f"{ts.isoformat()} has no timezone"
    ts = ts.astimezone(timezone.utc)
    ahead = ts - now
    if ahead > limits.max_future:
        return None, "future_timestamp", f"{ahead.total_seconds() / 60:.0f} min ahead of now"
    return ts, None, ""


def check_value(pollutant: str, value: object, unit: str | None, limits: Limits = DEFAULT_LIMITS) -> tuple[str | None, str]:
    """Return (None, "") if the value is usable, else (reason, detail)."""
    if value is None:
        return "missing_value", "no value"
    if not _finite_number(value):
        return "not_a_number", f"value {value!r}"
    # Unit before range: a ppb value judged against a µg/m³ cap would be misreported.
    if not is_ugm3(unit):
        return "bad_unit", f"unit {unit!r}"
    if value <= 0:  # type: ignore[operator]
        return "non_positive_value", f"value {value}"
    if value > limits.cap(pollutant):  # type: ignore[operator]
        return "implausible_value", f"{value} > cap {limits.cap(pollutant)} µg/m³"
    return None, ""


# ---------- station measurements ----------

def validate_measurements(
    raw: list[RawMeasurement], now: datetime, limits: Limits = DEFAULT_LIMITS,
) -> ValidationResult:
    """Validate raw per-pollutant measurements and merge them into one entry per station."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    rejections: list[Rejection] = []
    accepted: list[tuple[RawMeasurement, datetime]] = []

    for m in raw:
        def reject(reason: str, detail: str) -> None:
            rejections.append(Rejection(m.station_id, m.pollutant, reason, detail))

        if m.pollutant not in POLLUTANTS:
            reject("unsupported_pollutant", f"pollutant {m.pollutant!r}")
            continue
        if not (_finite_number(m.lat) and _finite_number(m.lon)
                and -90 <= m.lat <= 90 and -180 <= m.lon <= 180):
            reject("bad_coordinates", f"lat={m.lat!r}, lon={m.lon!r}")
            continue
        ts, reason, detail = check_timestamp(m.reported_at, now, limits)
        if reason:
            reject(reason, detail)
            continue
        reason, detail = check_value(m.pollutant, m.value, m.unit, limits)
        if reason:
            reject(reason, detail)
            continue
        accepted.append((m, ts))  # type: ignore[arg-type]

    # Rule 6: exact duplicates (keep the first seen).
    seen: dict[tuple[str, str, datetime], float] = {}
    unique: list[tuple[RawMeasurement, datetime]] = []
    for m, ts in accepted:
        key = (m.station_id, m.pollutant, ts)
        if key in seen:
            same = seen[key] == m.value
            rejections.append(Rejection(
                m.station_id, m.pollutant, "duplicate",
                f"{ts.isoformat()} repeated" + ("" if same else f"; conflicting value {m.value} ignored, kept {seen[key]}"),
            ))
            continue
        seen[key] = m.value  # type: ignore[assignment]
        unique.append((m, ts))

    # Rule 7: latest per (station, pollutant).
    latest: dict[tuple[str, str], tuple[RawMeasurement, datetime]] = {}
    for m, ts in unique:
        key = (m.station_id, m.pollutant)
        if key not in latest or ts > latest[key][1]:
            if key in latest:
                old_m, old_ts = latest[key]
                rejections.append(Rejection(old_m.station_id, old_m.pollutant, "superseded", f"{old_ts.isoformat()} replaced by {ts.isoformat()}"))
            latest[key] = (m, ts)
        else:
            rejections.append(Rejection(m.station_id, m.pollutant, "superseded", f"{ts.isoformat()} older than {latest[key][1].isoformat()}"))

    # Rule 8: merge per station, dropping out-of-sync values.
    by_station: dict[str, dict[str, tuple[RawMeasurement, datetime]]] = {}
    for (sid, pol), pair in latest.items():
        by_station.setdefault(sid, {})[pol] = pair

    stations: list[ValidStation] = []
    for sid in sorted(by_station):
        vals = by_station[sid]
        newest = max(ts for _, ts in vals.values())
        kept: dict[str, tuple[RawMeasurement, datetime]] = {}
        for pol, (m, ts) in vals.items():
            if newest - ts > limits.sync_tolerance:
                rejections.append(Rejection(sid, pol, "out_of_sync", f"{(newest - ts).total_seconds() / 3600:.1f} h older than the station's newest value"))
            else:
                kept[pol] = (m, ts)
        first = next(iter(kept.values()))[0]
        stations.append(ValidStation(
            station_id=sid,
            station_name=first.station_name,
            lat=first.lat,
            lon=first.lon,
            reported_at=min(ts for _, ts in kept.values()),
            pm25=kept["pm25"][0].value if "pm25" in kept else None,
            pm10=kept["pm10"][0].value if "pm10" in kept else None,
            source=first.source,
        ))
    return ValidationResult(stations, rejections)


def to_station_readings(stations: list[ValidStation], ground: Ground) -> list[StationReading]:
    """Place validated stations relative to one ground (adds distance) for ``confidence``."""
    return [
        StationReading(
            station_id=s.station_id,
            station_name=s.station_name,
            distance_km=haversine_km(ground.lat, ground.lon, s.lat, s.lon),
            reported_at=s.reported_at,
            pm25=s.pm25,
            pm10=s.pm10,
        )
        for s in stations
    ]


# ---------- forecasts ----------

def validate_forecast(
    series: ForecastSeries, units: dict[str, str | None], limits: Limits = DEFAULT_LIMITS,
) -> tuple[ForecastSeries, list[Rejection]]:
    """Clean a modelled forecast.

    Hours without a usable timezone-aware time are dropped; bad individual values
    become ``None`` (the window ranker then reports that window as "Unknown").
    Duplicate hours keep the first. ``units`` maps pollutant -> unit string as the
    provider declared it for the whole series.
    """
    subject = f"forecast:{series.ground_id}"
    rejections: list[Rejection] = []
    for pol in POLLUTANTS:
        if pol in units and not is_ugm3(units[pol]):
            rejections.append(Rejection(subject, pol, "bad_unit", f"unit {units[pol]!r}; all {pol} values dropped"))
    bad_unit = {pol for pol in POLLUTANTS if pol in units and not is_ugm3(units[pol])}

    out: dict[datetime, ForecastHour] = {}
    for h in series.hours:
        if h.time is None or h.time.tzinfo is None or h.time.utcoffset() is None:
            rejections.append(Rejection(subject, None, "naive_timestamp" if h.time else "missing_timestamp", f"hour {h.time!r} dropped"))
            continue
        t = h.time.astimezone(timezone.utc)
        if t in out:
            rejections.append(Rejection(subject, None, "duplicate", f"hour {t.isoformat()} repeated"))
            continue
        clean: dict[str, float | None] = {}
        for pol in POLLUTANTS:
            v = getattr(h, pol)
            if pol in bad_unit or v is None:
                clean[pol] = None
                continue
            reason, detail = check_value(pol, v, "ug/m3", limits)
            if reason:
                rejections.append(Rejection(subject, pol, reason, f"{t.isoformat()}: {detail}"))
                clean[pol] = None
            else:
                clean[pol] = v
        out[t] = ForecastHour(t, clean["pm25"], clean["pm10"])

    hours = [out[t] for t in sorted(out)]
    return replace(series, hours=hours), rejections
