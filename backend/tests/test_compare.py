from datetime import datetime, timedelta, timezone

import pytest

from clearair.compare import DECISIONS, Uncertainty, assess, compare_grounds, fmt_age
from clearair.confidence import StationReading, estimate_ground

NOW = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)


def est(pm25, km=1.0, age_h=0.5, pm10=None, extra=()):
    readings = [StationReading("s0", "Station Zero", km, NOW - timedelta(hours=age_h), pm25, pm10)]
    readings += [StationReading(f"s{i + 1}", f"Station {i + 1}", k, NOW - timedelta(hours=a), p, None)
                 for i, (p, k, a) in enumerate(extra)]
    return estimate_ground(readings, NOW)


def none_est():
    return estimate_ground([], NOW)


def cmp(**grounds):
    return compare_grounds([(gid, gid.upper(), e) for gid, e in grounds.items()])


# ---------- uncertainty ----------

def test_uncertainty_widens_as_confidence_falls():
    u = Uncertainty()
    vals = [u.factor(c / 10) for c in range(11)]
    assert all(a >= b for a, b in zip(vals, vals[1:]))
    assert u.factor(1.0) == pytest.approx(0.15) and u.factor(0.0) == pytest.approx(1.0)
    assert u.factor(-1) == u.factor(0) and u.factor(2) == u.factor(1)


def test_range_contains_point_and_low_confidence_is_wider():
    good = assess("a", "A", est(100, km=0.5, age_h=0.2))
    weak = assess("b", "B", est(100, km=16, age_h=9))
    for a in (good, weak):
        assert a.aqi_low <= a.aqi <= a.aqi_high
    assert (weak.aqi_high - weak.aqi_low) > (good.aqi_high - good.aqi_low)
    assert good.aqi == weak.aqi  # same value, different trust


def test_fmt_age():
    assert fmt_age(0.3) == "18 min old"
    assert fmt_age(9) == "9 h old"
    assert fmt_age(2.5) == "2.5 h old"
    assert fmt_age(None) == "of unknown age"


# ---------- decisions ----------

def test_hard_part_prefers_trustworthy_ground_over_stale_distant_cleaner_reading():
    c = cmp(a=est(150, km=0.8, age_h=0.3, pm10=270), b=est(95, km=16, age_h=9, pm10=170))
    assert c.decision == "safer_choice" and c.ground_id == "a"
    assert c.ranking == ["a", "b"]
    text = " ".join(c.reasons)
    assert "16.0 km away" in text and "9 h old" in text and "looks cleaner" in text


def test_weak_evidence_still_wins_when_the_gap_is_large():
    # Even B's pessimistic value is far below A's measured value: honesty means picking B.
    c = cmp(a=est(250, km=0.5, age_h=0.2), b=est(40, km=16, age_h=9))
    assert c.ground_id == "b" and c.decision == "clear"


def test_clear_win_between_equally_trusted_grounds():
    c = cmp(a=est(200, km=1), b=est(40, km=1))
    assert c.decision == "clear" and c.ground_id == "b"
    assert "even allowing for uncertainty" in c.headline


def test_close_call_when_ranges_overlap():
    c = cmp(a=est(110, km=1), b=est(100, km=1))
    assert c.decision == "close_call" and c.ground_id == "b"
    assert "within the uncertainty" in c.headline


def test_similar_confidence_does_not_trigger_safer_choice():
    # Confidence gap below 0.2: lower best guess wins (as a close call or clear), not "safer".
    c = cmp(a=est(150, km=1.0, age_h=0.3), b=est(120, km=2.5, age_h=1.0))
    assert c.decision != "safer_choice" and c.ground_id == "b"


def test_only_option_and_no_data_ranked_last():
    c = cmp(a=none_est(), b=est(150))
    assert c.decision == "only_option" and c.ground_id == "b" and c.ranking == ["b", "a"]
    assert "only ground with usable measurements" in c.headline


def test_single_configured_ground():
    c = cmp(a=est(150))
    assert c.decision == "only_option" and "only ground being compared" in c.headline


def test_insufficient_data_shows_no_aqi():
    c = cmp(a=none_est(), b=none_est())
    assert c.decision == "insufficient_data" and c.ground_id is None
    assert all(a.aqi is None and a.aqi_high is None for a in c.assessments)
    assert any("No AQI is shown" in r for r in c.reasons)


def test_unavailable_reason_replaces_no_station_text():
    c = compare_grounds([("a", "A", none_est())], unavailable={"a": "rate_limited"})
    assert "measurements unavailable: rate_limited" in c.assessments[0].evidence


def test_to_dict_is_complete():
    d = cmp(a=est(150), b=est(100)).to_dict()
    assert d["decision_meaning"] == DECISIONS[d["decision"]]
    assert {a["ground_id"] for a in d["assessments"]} == {"a", "b"}


def test_evidence_mentions_other_stations():
    a = assess("a", "A", est(150, extra=[(140, 3.0, 0.5), (160, 4.0, 0.5)]))
    assert "+2 other stations" in a.evidence
