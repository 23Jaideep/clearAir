"""Rank nearby cricket grounds for one practice window today (IST).

Rules (all enforced here, whatever the frontend does):

* **Today only.** The window is on today's date in Asia/Kolkata, starts no earlier
  than now, lasts 1–3 whole hours and ends by midnight.
* **Strict completeness.** A ground is rated only if the forecast has both PM2.5
  and PM10 for every forecast hour overlapping the window (forecast hours start
  at half past in IST, so a 2-hour window touches 3 of them). Otherwise it is "not rated" and never
  recommended. No value is invented, filled in or carried over.
* **Worst hour.** Window AQI is the worst hourly AQI (conservative for players),
  the same rule as ``recommend.rank_windows``.
* **Ties are said out loud.** Grounds in one forecast cell get identical values;
  they are marked tied and ordered by distance only.
* **Honest confidence.** No station is used, so confidence is a heuristic:
  ``lead_factor(hours ahead) × 0.5``. It can never exceed 0.5 (Medium).
  The plausible range uses the same uncertainty model as ground comparison.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date as Date, datetime, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

from ..aqi import AQI_METHOD_NOTE, compute_aqi
from ..compare import DEFAULT_UNCERTAINTY
from ..confidence import confidence_label
from ..providers.geoapify import ATTRIBUTION as GROUNDS_ATTRIBUTION, CricketGround, GroundSearchResult
from ..recommend import VERDICTS, ForecastHour, lead_factor
from . import forecast as fc

TZ = ZoneInfo("Asia/Kolkata")
MIN_HOURS, MAX_HOURS = 1, 3
DEFAULT_RADIUS_KM, MAX_RADIUS_KM = 10.0, 25.0
MAX_RESULTS = 5
NOT_STATION_FACTOR = 0.5  # cap for confidence when nothing is measured

DATA_LABEL = "Modelled forecast (CAMS via Open-Meteo), not a station reading."
CONFIDENCE_LABEL = (
    "Heuristic: forecast lead-time factor × 0.5. No station measurement is used, "
    "so confidence never goes above Medium."
)
TIE_LABEL = "Same forecast cell as another ground: the forecast cannot tell them apart, so they are ordered by distance."
ALL_TIED_NOTE = (
    "All grounds shown share one forecast, so air quality can't separate them. "
    "Choose by distance or access."
)
FORECAST_ATTRIBUTION = "Air quality: Open-Meteo.com (CC BY 4.0), based on CAMS / Copernicus"


class FinderInputError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class GroundSearch(Protocol):
    def search(self, lat: float, lon: float, radius_km: float) -> GroundSearchResult: ...


# ---------- window ----------

@dataclass(frozen=True)
class PlayWindow:
    day: Date
    start: datetime          # IST
    end: datetime            # IST
    hours: int
    utc_hours: tuple[datetime, ...]  # every forecast hour overlapping the window

    def to_dict(self, now: datetime) -> dict:
        return {
            "date": self.day.isoformat(),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "hours": self.hours,
            "lead_h": round(lead_hours(self, now), 1),
            "timezone": "Asia/Kolkata",
        }


def lead_hours(w: PlayWindow, now: datetime) -> float:
    return max(0.0, (w.start - now).total_seconds() / 3600)


def today(now: datetime) -> Date:
    return now.astimezone(TZ).date()


def play_window(now: datetime, start_hour: int, hours: int, day: str | None = None) -> PlayWindow:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if isinstance(hours, bool) or not isinstance(hours, int) or not MIN_HOURS <= hours <= MAX_HOURS:
        raise FinderInputError("bad_hours", f"Choose a practice length of {MIN_HOURS} to {MAX_HOURS} hours.")
    if isinstance(start_hour, bool) or not isinstance(start_hour, int) or not 0 <= start_hour <= 23:
        raise FinderInputError("bad_start", "Start must be a whole hour from 0 to 23 (IST).")
    d = today(now)
    if day is not None and day != d.isoformat():
        raise FinderInputError("date_not_today", f"Only today ({d.isoformat()}, IST) can be chosen.")
    start = datetime(d.year, d.month, d.day, start_hour, tzinfo=TZ)
    end = start + timedelta(hours=hours)
    if start < now:
        raise FinderInputError("start_in_past", "That start time has already passed. Choose a later hour today.")
    if end > datetime(d.year, d.month, d.day, tzinfo=TZ) + timedelta(days=1):
        raise FinderInputError("ends_after_today", "The practice must end by midnight today (IST).")
    return PlayWindow(d, start, end, hours, forecast_hours(start, end))


def forecast_hours(start: datetime, end: datetime) -> tuple[datetime, ...]:
    """UTC forecast hours that overlap [start, end).

    Open-Meteo hours start on the UTC hour, which is half past in IST, so a
    15:00-17:00 IST window overlaps the 14:30, 15:30 and 16:30 IST forecast hours.
    All of them must be present, and the worst counts.
    """
    t = start.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    out = []
    while t < end:
        out.append(t)
        t += timedelta(hours=1)
    return tuple(out)


def available_start_hours(now: datetime, hours: int) -> list[int]:
    """Start hours still possible today for a window of ``hours``."""
    out = []
    for h in range(24):
        try:
            play_window(now, h, hours)
        except FinderInputError:
            continue
        out.append(h)
    return out


# ---------- rating ----------

def window_values(cell: fc.CellForecast | None, w: PlayWindow) -> list[ForecastHour] | None:
    """The window's hours, or None unless every hour has both PM2.5 and PM10 (>= 0)."""
    if cell is None:
        return None
    out = []
    for t in w.utc_hours:
        h = cell.hours.get(t)
        if h is None or h.pm25 is None or h.pm10 is None or h.pm25 < 0 or h.pm10 < 0:
            return None
        out.append(h)
    return out


def coverage_end(cells: dict[fc.Cell, fc.CellForecast]) -> datetime | None:
    """End of the last hour that has both PM values, in any cell."""
    ends = [t + timedelta(hours=1) for c in cells.values() for t, h in c.hours.items()
            if h.pm25 is not None and h.pm10 is not None]
    return max(ends) if ends else None


@dataclass
class RatedGround:
    rank: int
    name: str
    named: bool
    distance_km: float
    lat: float
    lon: float
    kind: str
    area: str | None
    access: str | None
    osm_url: str | None
    aqi: int
    aqi_low: int
    aqi_high: int
    category: str
    dominant: str
    verdict: str
    confidence: float
    confidence_label: str
    forecast_cell: str
    tied_with: int
    hourly: list[dict] = field(default_factory=list)


def _rate(g: CricketGround, hours: list[ForecastHour], cell: fc.Cell, conf: float, standard: str) -> dict:
    u = DEFAULT_UNCERTAINTY.factor(conf)
    results = [compute_aqi(h.pm25, h.pm10, standard) for h in hours]
    lows = [compute_aqi(h.pm25 / (1 + u), h.pm10 / (1 + u), standard).aqi for h in hours]
    highs = [compute_aqi(h.pm25 * (1 + u), h.pm10 * (1 + u), standard).aqi for h in hours]
    worst = max(results, key=lambda r: r.aqi)
    return {
        "ground": g,
        "aqi": worst.aqi,
        "aqi_low": max(lows),
        "aqi_high": max(highs),
        "category": worst.category,
        "dominant": worst.dominant,
        "verdict": VERDICTS[standard].get(worst.category, "Avoid"),
        "cell": cell,
        "tie_key": tuple((h.pm25, h.pm10) for h in hours),
        "hourly": [
            {"time": h.time.astimezone(TZ).isoformat(), "pm25": h.pm25, "pm10": h.pm10, "aqi": r.aqi}
            for h, r in zip(hours, results)
        ],
    }


# ---------- main ----------

def find_grounds(
    lat: float, lon: float, radius_km: float, start_hour: int, hours: int, *,
    now: datetime,
    grounds: GroundSearch,
    forecast_fetch=fc.default_fetch,
    standard: str = "naqi",
    day: str | None = None,
    max_results: int = MAX_RESULTS,
) -> dict:
    if not 0 < radius_km <= MAX_RADIUS_KM:
        raise FinderInputError("bad_radius", f"Radius must be more than 0 and at most {MAX_RADIUS_KM:g} km.")
    window = play_window(now, start_hour, hours, day)
    lead = lead_hours(window, now)
    conf = round(lead_factor(lead) * NOT_STATION_FACTOR, 3)

    out = {
        "outcome": "ok",
        "message": "",
        "window": window.to_dict(now),
        "search": {"lat": lat, "lon": lon, "radius_km": radius_km},
        "counts": {"found": 0, "rated": 0, "not_rated": 0, "shown": 0},
        "results": [],
        "notes": [],
        "forecast": {"kind": "modelled", "source": fc.SOURCE, "model": fc.MODEL_NAME,
                     "fetched_at": None, "covers_until": None},
        "labels": {"data": DATA_LABEL, "confidence": CONFIDENCE_LABEL, "tie": TIE_LABEL},
        "aqi_standard": standard,
        "aqi_method_note": AQI_METHOD_NOTE[standard],
        "attribution": [GROUNDS_ATTRIBUTION, FORECAST_ATTRIBUTION],
    }

    found = grounds.search(lat, lon, radius_km)
    out["search"].update({
        "searched_km": found.searched_km, "complete": found.complete,
        "places_scanned": found.places_scanned, "cached": found.cached,
        "warnings": list(found.status.warnings),
    })
    out["notes"].append(found.note)
    if not found.status.ok:
        out["search"]["error_code"] = found.status.error_code
        return _stop(out, "grounds_unavailable", "Couldn't search for grounds right now. Try again in a minute.")
    if not found.complete:
        out["notes"].append(
            f"Search stopped at {found.searched_km:g} km of {radius_km:g} km because the area has many sports places; "
            "grounds farther out were not checked.")
    out["counts"]["found"] = len(found.grounds)
    if not found.grounds:
        return _stop(out, "no_grounds", f"No places tagged for cricket were found within {found.searched_km:g} km.")

    # One forecast point per cell, nearest grounds' cells first.
    cells: list[fc.Cell] = []
    for g in found.grounds:
        c = fc.cell_of(g.lat, g.lon)
        if c not in cells:
            cells.append(c)
    skipped_cells = cells[fc.MAX_CELLS:]
    cells = cells[:fc.MAX_CELLS]

    fr = fc.fetch_cells(cells, fetch=forecast_fetch, now=lambda: now)
    if not fr.status.ok:
        out["forecast"]["error_code"] = fr.status.error_code
        return _stop(out, "forecast_unavailable",
                     "The air-quality forecast couldn't be fetched, so no ground can be recommended. Try again shortly.")
    cov = coverage_end(fr.cells)
    out["forecast"]["fetched_at"] = fr.fetched_at.isoformat() if fr.fetched_at else None
    out["forecast"]["covers_until"] = cov.astimezone(TZ).isoformat() if cov else None

    rated, not_rated = [], 0
    for g in found.grounds:
        c = fc.cell_of(g.lat, g.lon)
        vals = window_values(fr.cells.get(c), window)
        if vals is None:
            not_rated += 1
            continue
        rated.append(_rate(g, vals, c, conf, standard))
    out["counts"].update({"rated": len(rated), "not_rated": not_rated})
    if skipped_cells:
        out["notes"].append(f"{sum(fc.cell_of(g.lat, g.lon) in skipped_cells for g in found.grounds)} farther grounds "
                            "were not rated: too many forecast cells in one search.")
    if not rated:
        if cov is None or cov < window.utc_hours[-1] + timedelta(hours=1):
            until = f" (it currently ends {cov.astimezone(TZ):%H:%M} IST)" if cov else ""
            msg = f"The forecast doesn't cover this whole window yet{until}, so no ground is recommended."
        else:
            msg = "The forecast is missing PM2.5 or PM10 for some hours in this window, so no ground is recommended."
        return _stop(out, "insufficient_data", msg)

    rated.sort(key=lambda r: (r["aqi"], r["ground"].distance_km, r["ground"].name))
    ties: dict[tuple, int] = {}
    for r in rated:
        ties[r["tie_key"]] = ties.get(r["tie_key"], 0) + 1
    shown = rated[:max_results]
    out["results"] = [asdict(RatedGround(
        rank=i + 1,
        name=r["ground"].name, named=r["ground"].named, distance_km=r["ground"].distance_km,
        lat=r["ground"].lat, lon=r["ground"].lon, kind=r["ground"].kind, area=r["ground"].area,
        access=r["ground"].access, osm_url=r["ground"].osm_url,
        aqi=r["aqi"], aqi_low=r["aqi_low"], aqi_high=r["aqi_high"],
        category=r["category"], dominant=r["dominant"], verdict=r["verdict"],
        confidence=conf, confidence_label=confidence_label(conf),
        forecast_cell=f"{r['cell'][0]:.1f},{r['cell'][1]:.1f}",
        tied_with=ties[r["tie_key"]] - 1,
        hourly=r["hourly"],
    )) for i, r in enumerate(shown)]
    out["counts"]["shown"] = len(shown)
    if len(shown) > 1 and len({r["tie_key"] for r in shown}) == 1:
        out["notes"].append(ALL_TIED_NOTE)
    if len(rated) > len(shown):
        out["notes"].append(f"Showing the best {len(shown)} of {len(rated)} rated grounds.")
    return out


def _stop(out: dict, outcome: str, message: str) -> dict:
    out["outcome"] = outcome
    out["message"] = message
    return out
