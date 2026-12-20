"""AQI sub-index calculation from PM2.5 / PM10 concentrations (µg/m³).

Two published breakpoint tables are supported:

* ``naqi``  – India National AQI (CPCB, 2014).
* ``us_epa`` – US EPA AQI (PM2.5 table as revised Feb 2024).

Important honesty notes (surfaced to the UI via ``AQI_METHOD_NOTE``):

* Both standards are defined on 24-hour averages. We apply them to the latest
  hourly value, so the result is an *indicative* AQI, not an official one.
* CPCB publishes the NAQI "Severe" band as open-ended (PM2.5 > 250, PM10 > 430).
  To interpolate inside it we assume the band is as wide as the band below it
  (PM2.5 250-380, PM10 430-510) and cap the index at 500. This is an
  assumption, not part of the standard.
"""
from __future__ import annotations

from dataclasses import dataclass

# (conc_lo, conc_hi, idx_lo, idx_hi, category)
Breakpoints = list[tuple[float, float, int, int, str]]

NAQI: dict[str, Breakpoints] = {
    "pm25": [
        (0, 30, 0, 50, "Good"),
        (30, 60, 51, 100, "Satisfactory"),
        (60, 90, 101, 200, "Moderate"),
        (90, 120, 201, 300, "Poor"),
        (120, 250, 301, 400, "Very Poor"),
        (250, 380, 401, 500, "Severe"),  # upper bound assumed, see module doc
    ],
    "pm10": [
        (0, 50, 0, 50, "Good"),
        (50, 100, 51, 100, "Satisfactory"),
        (100, 250, 101, 200, "Moderate"),
        (250, 350, 201, 300, "Poor"),
        (350, 430, 301, 400, "Very Poor"),
        (430, 510, 401, 500, "Severe"),  # upper bound assumed, see module doc
    ],
}

US_EPA: dict[str, Breakpoints] = {
    "pm25": [
        (0.0, 9.0, 0, 50, "Good"),
        (9.0, 35.4, 51, 100, "Moderate"),
        (35.4, 55.4, 101, 150, "Unhealthy for Sensitive Groups"),
        (55.4, 125.4, 151, 200, "Unhealthy"),
        (125.4, 225.4, 201, 300, "Very Unhealthy"),
        (225.4, 325.4, 301, 500, "Hazardous"),
    ],
    "pm10": [
        (0, 54, 0, 50, "Good"),
        (54, 154, 51, 100, "Moderate"),
        (154, 254, 101, 150, "Unhealthy for Sensitive Groups"),
        (254, 354, 151, 200, "Unhealthy"),
        (354, 424, 201, 300, "Very Unhealthy"),
        (424, 604, 301, 500, "Hazardous"),
    ],
}

STANDARDS = {"naqi": NAQI, "us_epa": US_EPA}

AQI_METHOD_NOTE = {
    "naqi": "Indicative India NAQI from latest hourly PM values (official NAQI uses 24-h averages).",
    "us_epa": "Indicative US EPA AQI from latest hourly PM values (official AQI uses 24-h averages).",
}


@dataclass(frozen=True)
class AqiResult:
    aqi: int | None
    category: str | None
    dominant: str | None  # "pm25" | "pm10" | None
    sub_indices: dict[str, int]


def sub_index(pollutant: str, conc: float | None, standard: str = "naqi") -> tuple[int, str] | None:
    """Linear interpolation inside the breakpoint band containing ``conc``.

    Returns ``None`` for missing or negative (invalid) concentrations.
    """
    if conc is None or conc < 0:
        return None
    table = STANDARDS[standard][pollutant]
    for c_lo, c_hi, i_lo, i_hi, cat in table:
        if conc <= c_hi:
            # Bands are contiguous; the first band whose upper bound covers conc wins.
            idx = i_lo + (i_hi - i_lo) * (conc - c_lo) / (c_hi - c_lo)
            return round(max(i_lo, min(i_hi, idx))), cat
    # Above the top of the table: cap at 500 in the top category.
    return 500, table[-1][4]


def compute_aqi(pm25: float | None, pm10: float | None, standard: str = "naqi") -> AqiResult:
    """Overall AQI = max of available sub-indices (standard practice for both tables)."""
    subs: dict[str, tuple[int, str]] = {}
    for name, val in (("pm25", pm25), ("pm10", pm10)):
        r = sub_index(name, val, standard)
        if r is not None:
            subs[name] = r
    if not subs:
        return AqiResult(None, None, None, {})
    dominant = max(subs, key=lambda k: subs[k][0])
    aqi, cat = subs[dominant]
    return AqiResult(aqi, cat, dominant, {k: v[0] for k, v in subs.items()})
