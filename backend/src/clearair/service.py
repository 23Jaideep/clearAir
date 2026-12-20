"""One call that turns providers + grounds into the full, JSON-ready answer.

Pipeline per ground::

    provider.measurements_near -> validate_measurements -> to_station_readings
        -> confidence.estimate_ground                      (measured, now)
    provider.forecast -> validate_forecast
        -> recommend.rank_windows(calibrated by the estimate) (modelled, when)

Then ``compare.compare_grounds`` chooses *where*, and the best window at that
ground says *when*. Measured and modelled data stay separately labelled in the
output, and every failure is reported as data, never raised.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .aqi import AQI_METHOD_NOTE, compute_aqi
from .compare import DEFAULT_UNCERTAINTY, Uncertainty, compare_grounds
from .confidence import DEFAULT, Thresholds, estimate_ground
from .config import Config
from .geo import haversine_km
from .models import Ground
from .providers.base import ForecastProvider, MeasurementProvider, ProviderStatus
from .recommend import ForecastHour, Window, calibration_factor, rank_windows
from .validate import Rejection, to_station_readings, validate_forecast, validate_measurements

HIDE_SILENT_AFTER = timedelta(days=30)   # stations silent this long are counted, not listed
UNCERTAINTY_NOTE = (
    "Plausible ranges assume an error of about ±15% for a perfect on-site station, growing to "
    "'half to double' as confidence falls to zero. This is a stated assumption, not a measured error model."
)
TIME_ADVICE = {
    "Recommended": "Air is expected to be acceptable for a normal session.",
    "Caution": "Air is expected to be moderate: keep intense drills short and watch players with asthma.",
    "Avoid": "Even the best window has poor air: prefer a light or indoor session, or shorten practice.",
    "Unknown": "The forecast has gaps for this window, so its air quality is unknown.",
}


@dataclass(frozen=True)
class Settings:
    timezone: str = "Asia/Kolkata"
    aqi_standard: str = "naqi"
    practice_start: int = 7
    practice_end: int = 18
    window_hours: int = 2
    radius_km: float = 25.0

    @staticmethod
    def from_config(cfg: Config) -> "Settings":
        return Settings(cfg.timezone, cfg.aqi_standard, cfg.practice_start, cfg.practice_end,
                        cfg.window_hours, cfg.station_search_radius_km)


def _status(s: ProviderStatus) -> dict:
    return {"source": s.source, "ok": s.ok, "error_code": s.error_code, "message": s.message, "warnings": list(s.warnings)}


def _rej(r: Rejection) -> dict:
    return {"subject": r.subject, "pollutant": r.pollutant, "reason": r.reason, "detail": r.detail}


def describe_window(w: Window, now: datetime, tz: str) -> str:
    zone = ZoneInfo(tz)
    start, end = datetime.fromisoformat(w.start), datetime.fromisoformat(w.end)
    today = now.astimezone(zone).date()
    day = {0: "today", 1: "tomorrow"}.get((start.date() - today).days, start.strftime("%a %d %b"))
    return f"{start:%H:%M}-{end:%H:%M} {day}"


def hourly_detail(hours: list[ForecastHour], now: datetime, settings: Settings,
                  measured_pm25: float | None, measured_conf: float, horizon_h: int = 36) -> list[dict]:
    """Hour-by-hour modelled AQI for charts, scaled by the same calibration factor
    ``rank_windows`` uses, so the chart and the window ranking agree."""
    upcoming = sorted((h for h in hours if h.time + timedelta(hours=1) > now), key=lambda h: h.time)
    if not upcoming:
        return []
    cal = calibration_factor(measured_pm25, measured_conf, upcoming[0].pm25)
    zone = ZoneInfo(settings.timezone)
    out = []
    for h in upcoming:
        if h.time > now + timedelta(hours=horizon_h):
            break
        pm25 = None if h.pm25 is None else round(h.pm25 * cal, 1)
        pm10 = None if h.pm10 is None else round(h.pm10 * cal, 1)
        a = compute_aqi(pm25, pm10, settings.aqi_standard)
        local = h.time.astimezone(zone)
        out.append({
            "time": local.isoformat(), "pm25": pm25, "pm10": pm10, "aqi": a.aqi, "category": a.category,
            "in_practice_hours": settings.practice_start <= local.hour < settings.practice_end,
            "calibration": round(cal, 3),
        })
    return out


def _ground_block(g: Ground, measurements: MeasurementProvider, forecasts: ForecastProvider,
                  settings: Settings, now: datetime, thresholds: Thresholds) -> tuple[dict, object, list[Window]]:
    m = measurements.measurements_near(g.lat, g.lon, settings.radius_km)
    val = validate_measurements(m.measurements, now)
    est = estimate_ground(to_station_readings(val.stations, g), now, thresholds)

    info = {s.station_id: s for s in m.stations}
    stations = []
    for r in est.readings:
        s = info.get(r.station_id)
        d = r.to_dict() if hasattr(r, "to_dict") else dict(r.__dict__)
        d.update({"provider": s.provider_name if s else None, "is_monitor": s.is_monitor if s else None,
                  "lat": s.lat if s else None, "lon": s.lon if s else None})
        stations.append(d)
    valid_ids = {s.station_id for s in val.stations}
    silent, hidden = [], 0
    for s in m.stations:
        if s.station_id in valid_ids:
            continue
        if s.last_reported_at is None or now - s.last_reported_at > HIDE_SILENT_AFTER:
            hidden += 1
            continue
        silent.append({"station_id": s.station_id, "station_name": s.name, "provider": s.provider_name,
                       "distance_km": round(haversine_km(g.lat, g.lon, s.lat, s.lon), 2),
                       "last_reported_at": s.last_reported_at.isoformat(),
                       "age_h": round((now - s.last_reported_at).total_seconds() / 3600, 1)})
    silent.sort(key=lambda x: x["distance_km"])

    f = forecasts.forecast(g.id, g.lat, g.lon)
    windows: list[Window] = []
    f_rej: list[Rejection] = []
    forecast_block = {"status": _status(f.status), "kind": "modelled", "note": f.note, "model": None, "hours": 0}
    if f.series is not None:
        clean, f_rej = validate_forecast(f.series, f.units)
        forecast_block.update(model=clean.model, hours=len(clean.hours), fetched_at=clean.fetched_at.isoformat())
        windows = rank_windows(clean.hours, now, settings.timezone, est.pm25, est.confidence,
                               settings.aqi_standard, settings.window_hours,
                               settings.practice_start, settings.practice_end)
        forecast_block["hourly"] = hourly_detail(clean.hours, now, settings, est.pm25, est.confidence)

    est_dict = est.to_dict()
    est_dict.pop("readings")
    block = {
        "id": g.id, "name": g.name, "lat": g.lat, "lon": g.lon, "ground_type": g.ground_type, "note": g.note,
        "measured": {"kind": "measured", "status": _status(m.status), **est_dict},
        "stations": stations,
        "silent_stations": silent,
        "silent_stations_hidden": hidden,
        "rejections": [_rej(r) for r in val.rejections + f_rej],
        "forecast": forecast_block,
        "windows": [dict(w.to_dict(), label=describe_window(w, now, settings.timezone)) for w in windows],
    }
    return block, est, windows


def build_recommendation(
    grounds: list[Ground] | tuple[Ground, ...],
    measurements: MeasurementProvider,
    forecasts: ForecastProvider,
    now: datetime,
    settings: Settings = Settings(),
    thresholds: Thresholds = DEFAULT,
    uncertainty: Uncertainty = DEFAULT_UNCERTAINTY,
) -> dict:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    blocks, ests, wins = [], [], {}
    for g in grounds:
        block, est, windows = _ground_block(g, measurements, forecasts, settings, now, thresholds)
        blocks.append(block)
        ests.append((g.id, g.name, est))
        wins[g.id] = windows

    unavailable = {b["id"]: b["measured"]["status"]["error_code"] or "error"
                   for b in blocks if not b["measured"]["status"]["ok"]}
    cmp = compare_grounds(ests, settings.aqi_standard, uncertainty, unavailable)
    names = {g.id: g.name for g in grounds}

    m_ok = any(b["measured"]["status"]["ok"] for b in blocks)
    f_ok = any(b["forecast"]["status"]["ok"] for b in blocks)
    if not m_ok and not f_ok:
        status = "unavailable"
    elif cmp.ground_id is None:
        status = "insufficient_data"
    else:
        status = "ok"

    # When: best window at the chosen ground; without one, the best modelled window anywhere (unverified).
    window, window_ground, verified = None, None, False
    if cmp.ground_id and wins.get(cmp.ground_id):
        window, window_ground, verified = wins[cmp.ground_id][0], cmp.ground_id, True
    else:
        candidates = [(w, gid) for gid, ws in wins.items() for w in ws[:1] if w.aqi is not None]
        if candidates:
            window, window_ground = min(candidates, key=lambda x: x[0].aqi)

    if window is not None:
        when = describe_window(window, now, settings.timezone)
        time_block = {"ground_id": window_ground, "label": when, "verified_by_measurements": verified,
                      "advice": TIME_ADVICE[window.verdict], **window.to_dict()}
    else:
        when = None
        time_block = None

    if status == "unavailable":
        headline = "Air-quality data is unavailable right now. Try again shortly."
    elif cmp.ground_id is None:
        headline = cmp.headline
        if time_block:
            headline += (f" The forecast alone suggests {when} as the cleanest slot (AQI ~{window.aqi}), "
                         "but no station can confirm it.")
    else:
        headline = f"Practice at {names[cmp.ground_id]}"
        headline += f", {when} (forecast AQI ~{window.aqi}, {window.category})." if time_block else "."
        headline += " " + cmp.headline

    sources = sorted({b["measured"]["status"]["source"] for b in blocks} | {b["forecast"]["status"]["source"] for b in blocks})
    notes = [AQI_METHOD_NOTE[settings.aqi_standard], UNCERTAINTY_NOTE]
    notes += sorted({b["forecast"]["note"] for b in blocks if b["forecast"]["note"]})
    if "fixture" in sources:
        notes.insert(0, "FIXTURE DATA: grounds, stations and values in this response are made up for testing and demos.")

    return {
        "generated_at": now.isoformat(),
        "status": status,
        "data_sources": sources,
        "timezone": settings.timezone,
        "aqi_standard": settings.aqi_standard,
        "recommendation": {
            "headline": headline,
            "ground": cmp.to_dict(),
            "time": time_block,
        },
        "grounds": blocks,
        "notes": notes,
    }
