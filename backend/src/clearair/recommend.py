"""Rank candidate practice windows for a ground.

Inputs are *modelled* hourly PM forecasts (e.g. CAMS via Open-Meteo) plus the
ground's *measured* estimate from ``confidence.estimate_ground``. We keep the two
clearly separated and explain how they are combined:

1. Calibration (optional): if the measured estimate is at least Medium
   confidence, the forecast is scaled by ``measured_now / modelled_now``
   (clamped to [0.5, 2.0]). Models often under-predict Indian winter smog,
   so anchoring to real stations matters. The factor is reported.
2. Window AQI = the *worst* hour in the window (conservative for athletes).
3. Window confidence = lead-time factor × (0.5 + 0.5 × measured confidence).
   Forecast skill falls with lead time, and an unverifiable forecast (no good
   stations nearby) can never reach full confidence.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .aqi import compute_aqi
from .confidence import confidence_label

VERDICTS = {
    "naqi": {"Good": "Recommended", "Satisfactory": "Recommended", "Moderate": "Caution"},
    "us_epa": {"Good": "Recommended", "Moderate": "Recommended", "Unhealthy for Sensitive Groups": "Caution"},
}


@dataclass(frozen=True)
class ForecastHour:
    time: datetime  # tz-aware, start of the hour
    pm25: float | None
    pm10: float | None


@dataclass
class Window:
    start: str
    end: str
    aqi: int | None
    category: str | None
    dominant: str | None
    verdict: str          # Recommended / Caution / Avoid / Unknown
    confidence: float
    confidence_label: str
    lead_h: float
    calibration: float

    def to_dict(self) -> dict:
        return asdict(self)


def lead_factor(lead_h: float) -> float:
    """1.0 within 6 h, decaying linearly to 0.5 at 48 h, floor 0.5."""
    if lead_h <= 6:
        return 1.0
    return max(0.5, 1.0 - 0.5 * (lead_h - 6) / 42)


def calibration_factor(measured_pm25: float | None, measured_conf: float,
                       modelled_now_pm25: float | None) -> float:
    if measured_pm25 is None or modelled_now_pm25 is None or modelled_now_pm25 <= 0 or measured_conf < 0.4:
        return 1.0
    return max(0.5, min(2.0, measured_pm25 / modelled_now_pm25))


def rank_windows(
    forecast: list[ForecastHour],
    now: datetime,
    tz: str,
    measured_pm25: float | None,
    measured_conf: float,
    standard: str = "naqi",
    window_h: int = 2,
    day_start: int = 7,
    day_end: int = 18,
    top_n: int = 5,
) -> list[Window]:
    zone = ZoneInfo(tz)
    hours = sorted((h for h in forecast if h.time + timedelta(hours=1) > now), key=lambda h: h.time)
    if not hours:
        return []

    cal = calibration_factor(measured_pm25, measured_conf, hours[0].pm25)
    verdicts = VERDICTS[standard]
    out: list[Window] = []

    for i in range(len(hours) - window_h + 1):
        block = hours[i:i + window_h]
        # Must be consecutive hours.
        if any(block[j + 1].time - block[j].time != timedelta(hours=1) for j in range(window_h - 1)):
            continue
        start_local = block[0].time.astimezone(zone)
        end_local = (block[-1].time + timedelta(hours=1)).astimezone(zone)
        if start_local.hour < day_start or end_local.hour > day_end or end_local.date() != start_local.date():
            continue

        results = [
            compute_aqi(None if h.pm25 is None else h.pm25 * cal,
                        None if h.pm10 is None else h.pm10 * cal, standard)
            for h in block
        ]
        if any(r.aqi is None for r in results):
            worst, verdict = None, "Unknown"
        else:
            worst = max(results, key=lambda r: r.aqi)
            verdict = verdicts.get(worst.category, "Avoid")

        lead = max(0.0, (block[0].time - now).total_seconds() / 3600)
        conf = lead_factor(lead) * (0.5 + 0.5 * measured_conf)
        out.append(Window(
            start=start_local.isoformat(),
            end=end_local.isoformat(),
            aqi=worst.aqi if worst else None,
            category=worst.category if worst else None,
            dominant=worst.dominant if worst else None,
            verdict=verdict,
            confidence=round(conf, 3),
            confidence_label=confidence_label(conf),
            lead_h=round(lead, 1),
            calibration=round(cal, 3),
        ))

    # Best air first; among equal AQI prefer the more trustworthy window.
    out.sort(key=lambda w: (w.aqi is None, w.aqi if w.aqi is not None else 0, -w.confidence))
    return out[:top_n]
