"""Compare grounds whose evidence is uneven, and explain the choice.

This is the problem statement's hard part: Ground A has a station next door,
Ground B only a distant reading from hours ago. Ranking by the raw number would
let a stale, far-away reading that *happens* to look cleaner win. Instead:

1. **Plausible range.** Each ground's measured estimate gets a multiplicative
   uncertainty that widens as confidence falls::

       u      = u_min + (u_max - u_min) × (1 - confidence)
       range  = [pm / (1 + u), pm × (1 + u)]

   With the defaults, a High-confidence estimate (≈0.85) is good to about
   ±27 %, and a near-zero-confidence one could be anywhere from half to double.
   This is a stated modelling assumption, not a measured error model, and
   every number is returned so the UI can show it.

2. **Decision.** Start from the ground with the lowest best-guess AQI. If a
   ground with clearly more confidence (≥ ``confidence_gap`` higher) exists, and
   the cheaper ground's *pessimistic* AQI is no better than that ground's
   best guess, prefer the better-evidenced ground ("safer choice"). Otherwise
   keep the lowest best guess; if its range overlaps the runner-up's, call it
   a close call.

3. **Explain.** Every outcome comes with plain-English reasons naming the
   evidence: how far away the main station is and how old its reading is.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .aqi import compute_aqi
from .confidence import GroundEstimate

DECISIONS = {
    "clear": "One ground is better even allowing for uncertainty.",
    "safer_choice": "A ground with weaker evidence looks cleaner, but not by enough to trust it.",
    "close_call": "The grounds are within each other's uncertainty; either is reasonable.",
    "only_option": "Only one ground has usable measurements.",
    "insufficient_data": "No ground has usable measurements.",
}


@dataclass(frozen=True)
class Uncertainty:
    u_min: float = 0.15          # residual error even with a perfect on-site station
    u_max: float = 1.00          # at zero confidence: from half to double
    confidence_gap: float = 0.20  # how much more confidence counts as "clearly more"

    def factor(self, confidence: float) -> float:
        c = min(1.0, max(0.0, confidence))
        return self.u_min + (self.u_max - self.u_min) * (1.0 - c)


DEFAULT_UNCERTAINTY = Uncertainty()


@dataclass
class GroundAssessment:
    ground_id: str
    ground_name: str
    has_data: bool
    aqi: int | None
    category: str | None
    dominant: str | None
    aqi_low: int | None
    aqi_high: int | None
    category_high: str | None
    confidence: float
    confidence_label: str
    uncertainty: float | None   # the u used for the range
    evidence: str               # one-line description of the main evidence

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Comparison:
    decision: str                       # key of DECISIONS
    ground_id: str | None               # chosen ground, None if insufficient data
    ranking: list[str]                  # ground ids, best first (no-data grounds last)
    headline: str
    reasons: list[str] = field(default_factory=list)
    assessments: list[GroundAssessment] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "decision": self.decision,
            "decision_meaning": DECISIONS[self.decision],
            "ground_id": self.ground_id,
            "ranking": self.ranking,
            "headline": self.headline,
            "reasons": self.reasons,
            "assessments": [a.to_dict() for a in self.assessments],
        }


# ---------- helpers ----------

def fmt_age(age_h: float | None) -> str:
    if age_h is None:
        return "of unknown age"
    if age_h < 1:
        return f"{max(1, round(age_h * 60))} min old"
    return f"{age_h:.0f} h old" if age_h >= 10 else f"{age_h:.1f} h old".replace(".0 h", " h")


def describe_evidence(est: GroundEstimate) -> str:
    used = [r for r in est.readings if r.used]
    if not used:
        n_listed = len(est.readings)
        return "no usable station reading" + (f" ({n_listed} station(s) nearby, none usable)" if n_listed else " within range")
    top = max(used, key=lambda r: r.weight)
    s = f"main station {top.station_name} is {top.distance_km:.1f} km away, reading {fmt_age(top.age_h)}"
    if len(used) > 1:
        s += f" (+{len(used) - 1} other station{'s' if len(used) > 2 else ''})"
    return s


def assess(ground_id: str, ground_name: str, est: GroundEstimate, standard: str = "naqi",
           unc: Uncertainty = DEFAULT_UNCERTAINTY, unavailable: str | None = None) -> GroundAssessment:
    """``unavailable``: why measurements could not be fetched at all (e.g. provider outage).
    It replaces the evidence text so "no data" is not mistaken for "no stations nearby"."""
    has = est.pm25 is not None or est.pm10 is not None
    if not has:
        evidence = f"measurements unavailable: {unavailable}" if unavailable else describe_evidence(est)
        return GroundAssessment(ground_id, ground_name, False, None, None, None, None, None, None,
                                est.confidence, est.confidence_label, None, evidence)
    u = unc.factor(est.confidence)
    mid = compute_aqi(est.pm25, est.pm10, standard)
    lo = compute_aqi(None if est.pm25 is None else est.pm25 / (1 + u), None if est.pm10 is None else est.pm10 / (1 + u), standard)
    hi = compute_aqi(None if est.pm25 is None else est.pm25 * (1 + u), None if est.pm10 is None else est.pm10 * (1 + u), standard)
    return GroundAssessment(ground_id, ground_name, True, mid.aqi, mid.category, mid.dominant,
                            lo.aqi, hi.aqi, hi.category, est.confidence, est.confidence_label,
                            round(u, 3), describe_evidence(est))


def _line(a: GroundAssessment) -> str:
    if not a.has_data:
        return f"{a.ground_name}: no estimate ({a.evidence})."
    return (f"{a.ground_name}: AQI ~{a.aqi} ({a.category}), plausible range {a.aqi_low}-{a.aqi_high}, "
            f"{a.confidence_label} confidence; {a.evidence}.")


# ---------- decision ----------

def compare_grounds(
    estimates: list[tuple[str, str, GroundEstimate]],   # (ground_id, ground_name, estimate)
    standard: str = "naqi",
    unc: Uncertainty = DEFAULT_UNCERTAINTY,
    unavailable: dict[str, str] | None = None,           # ground_id -> why measurements failed
) -> Comparison:
    unavailable = unavailable or {}
    assessments = [assess(gid, name, est, standard, unc, unavailable.get(gid)) for gid, name, est in estimates]
    with_data = [a for a in assessments if a.has_data]
    without = [a for a in assessments if not a.has_data]

    if not with_data:
        return Comparison(
            "insufficient_data", None, [a.ground_id for a in assessments],
            "Not enough measured data to compare grounds right now.",
            [_line(a) for a in assessments] + ["No AQI is shown rather than a guess."],
            assessments,
        )

    by_point = sorted(with_data, key=lambda a: (a.aqi, -a.confidence))
    if len(with_data) == 1:
        (only,) = with_data
        headline = (f"{only.ground_name} is the only ground being compared." if len(assessments) == 1
                    else f"{only.ground_name} is the only ground with usable measurements.")
        return Comparison(
            "only_option", only.ground_id, [only.ground_id] + [a.ground_id for a in without],
            headline,
            [_line(a) for a in [only] + without],
            assessments,
        )

    pick = by_point[0]
    decision = None
    challengers = [a for a in with_data
                   if a is not pick and a.confidence >= pick.confidence + unc.confidence_gap and pick.aqi_high >= a.aqi]
    if challengers:
        cheap = pick
        pick = min(challengers, key=lambda a: (a.aqi, -a.confidence))
        decision = "safer_choice"

    others = sorted((a for a in with_data if a is not pick), key=lambda a: (a.aqi, -a.confidence))
    runner = others[0]
    if decision is None:
        decision = "close_call" if pick.aqi_high >= runner.aqi_low else "clear"

    reasons = [_line(pick)] + [_line(a) for a in others] + [_line(a) for a in without]
    if decision == "safer_choice":
        headline = f"{pick.ground_name} is the safer pick."
        reasons.append(
            f"{cheap.ground_name} looks cleaner (AQI ~{cheap.aqi}), but its evidence is weaker "
            f"({cheap.confidence_label} confidence: {cheap.evidence}); it could plausibly be as high as {cheap.aqi_high}, "
            f"no better than {pick.ground_name}'s best estimate of {pick.aqi}."
        )
    elif decision == "clear":
        headline = f"{pick.ground_name} has cleaner air, even allowing for uncertainty."
        reasons.append(f"Its worst plausible AQI ({pick.aqi_high}) is below {runner.ground_name}'s best plausible AQI ({runner.aqi_low}).")
    else:
        headline = f"Close call: {pick.ground_name} is slightly better, but the difference is within the uncertainty."
        reasons.append(f"Plausible ranges overlap ({pick.aqi_low}-{pick.aqi_high} vs {runner.aqi_low}-{runner.aqi_high}); "
                       "choose on convenience, and pick the time carefully.")

    ranking = [pick.ground_id] + [a.ground_id for a in others] + [a.ground_id for a in without]
    return Comparison(decision, pick.ground_id, ranking, headline, reasons, assessments)
