"""Transparent data-confidence model.

Every station reading gets a *quality weight* in [0, 1]:

    weight = freshness(age_h) × proximity(distance_km) × completeness(pm25, pm10)

A ground's estimate is the weight-averaged PM2.5 / PM10 of its usable stations,
so a fresh nearby station always outweighs a stale or distant one.

The ground's confidence combines the evidence as if each station were an
independent chance of being right, then penalises disagreement:

    evidence   = 1 - Π(1 - weight_i)
    agreement  = 1 - min(0.5, CV(pm25 across stations))   (0.85 if only one station)
    confidence = evidence × agreement

All thresholds live in ``Thresholds`` and every factor is returned in the
breakdown, so the UI can show exactly why a score is what it is.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from datetime import datetime


@dataclass(frozen=True)
class Thresholds:
    fresh_h: float = 2.0      # ≤ this: full freshness credit
    stale_h: float = 6.0      # > this: labelled "stale"
    expired_h: float = 12.0   # > this: excluded from estimates
    onsite_km: float = 2.0    # ≤ this: full proximity credit
    nearby_km: float = 10.0   # > this: labelled "distant"
    max_km: float = 25.0      # > this: excluded from estimates
    single_station_agreement: float = 0.85


DEFAULT = Thresholds()


def _lerp(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def freshness(age_h: float | None, t: Thresholds = DEFAULT) -> tuple[float, str]:
    """1.0 when fresh, decays to 0.5 by ``stale_h``, to 0.1 by ``expired_h``, then 0."""
    if age_h is None:
        return 0.0, "missing"
    age_h = max(0.0, age_h)  # clock skew can make a reading look slightly from the future
    if age_h <= t.fresh_h:
        return 1.0, "fresh"
    if age_h <= t.stale_h:
        return _lerp(age_h, t.fresh_h, t.stale_h, 1.0, 0.5), "delayed"
    if age_h <= t.expired_h:
        return _lerp(age_h, t.stale_h, t.expired_h, 0.5, 0.1), "stale"
    return 0.0, "expired"


def proximity(distance_km: float, t: Thresholds = DEFAULT) -> tuple[float, str]:
    """1.0 on-site, decays to 0.4 by ``nearby_km``, to 0.1 by ``max_km``, then 0."""
    if distance_km <= t.onsite_km:
        return 1.0, "on-site"
    if distance_km <= t.nearby_km:
        return _lerp(distance_km, t.onsite_km, t.nearby_km, 1.0, 0.4), "nearby"
    if distance_km <= t.max_km:
        return _lerp(distance_km, t.nearby_km, t.max_km, 0.4, 0.1), "distant"
    return 0.0, "too far"


def completeness(pm25: float | None, pm10: float | None) -> float:
    n = sum(v is not None for v in (pm25, pm10))
    return {2: 1.0, 1: 0.7, 0: 0.0}[n]


@dataclass
class StationReading:
    station_id: str
    station_name: str
    distance_km: float
    reported_at: datetime | None  # when the station measured it (UTC, tz-aware)
    pm25: float | None
    pm10: float | None


@dataclass
class ScoredReading:
    station_id: str
    station_name: str
    distance_km: float
    reported_at: str | None
    age_h: float | None
    pm25: float | None
    pm10: float | None
    freshness: float
    freshness_label: str
    proximity: float
    proximity_label: str
    completeness: float
    weight: float
    used: bool
    excluded_reason: str | None


def score_reading(r: StationReading, now: datetime, t: Thresholds = DEFAULT) -> ScoredReading:
    age_h = None if r.reported_at is None else (now - r.reported_at).total_seconds() / 3600
    f, f_lab = freshness(age_h, t)
    p, p_lab = proximity(r.distance_km, t)
    c = completeness(r.pm25, r.pm10)
    w = f * p * c
    reason = None
    if f == 0:
        reason = f"reading {f_lab}" if age_h is None else f"reading {f_lab} ({age_h:.1f} h old)"
    elif p == 0:
        reason = f"station too far ({r.distance_km:.1f} km)"
    elif c == 0:
        reason = "no PM2.5 or PM10 value"
    return ScoredReading(
        station_id=r.station_id,
        station_name=r.station_name,
        distance_km=round(r.distance_km, 2),
        reported_at=r.reported_at.isoformat() if r.reported_at else None,
        age_h=None if age_h is None else round(age_h, 2),
        pm25=r.pm25,
        pm10=r.pm10,
        freshness=round(f, 3),
        freshness_label=f_lab,
        proximity=round(p, 3),
        proximity_label=p_lab,
        completeness=c,
        weight=round(w, 3),
        used=w > 0,
        excluded_reason=reason,
    )


@dataclass
class GroundEstimate:
    pm25: float | None
    pm10: float | None
    confidence: float          # 0..1
    confidence_label: str      # High / Medium / Low / None
    evidence: float
    agreement: float
    stations_used: int
    readings: list[ScoredReading] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def confidence_label(c: float) -> str:
    if c >= 0.7:
        return "High"
    if c >= 0.4:
        return "Medium"
    if c > 0:
        return "Low"
    return "None"


def _weighted_mean(pairs: list[tuple[float | None, float]]) -> float | None:
    pts = [(v, w) for v, w in pairs if v is not None and w > 0]
    tw = sum(w for _, w in pts)
    return None if tw == 0 else sum(v * w for v, w in pts) / tw


def _agreement(values: list[float], t: Thresholds) -> float:
    if len(values) < 2:
        return t.single_station_agreement if values else 0.0
    mean = sum(values) / len(values)
    if mean <= 0:
        return 1.0
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
    return 1.0 - min(0.5, sd / mean)


def estimate_ground(readings: list[StationReading], now: datetime, t: Thresholds = DEFAULT) -> GroundEstimate:
    scored = sorted((score_reading(r, now, t) for r in readings), key=lambda s: -s.weight)
    used = [s for s in scored if s.used]
    pm25 = _weighted_mean([(s.pm25, s.weight) for s in used])
    pm10 = _weighted_mean([(s.pm10, s.weight) for s in used])

    evidence = 1.0 - math.prod(1.0 - s.weight for s in used) if used else 0.0
    # Agreement is judged on PM2.5 (the smog driver); fall back to PM10 if no PM2.5.
    series = [s.pm25 for s in used if s.pm25 is not None] or [s.pm10 for s in used if s.pm10 is not None]
    agreement = _agreement(series, t)
    conf = evidence * agreement

    return GroundEstimate(
        pm25=None if pm25 is None else round(pm25, 1),
        pm10=None if pm10 is None else round(pm10, 1),
        confidence=round(conf, 3),
        confidence_label=confidence_label(conf),
        evidence=round(evidence, 3),
        agreement=round(agreement, 3),
        stations_used=len(used),
        readings=scored,
    )
