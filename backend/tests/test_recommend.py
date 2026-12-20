from datetime import datetime, timedelta, timezone

from clearair.recommend import ForecastHour, calibration_factor, lead_factor, rank_windows

TZ = "Asia/Kolkata"
# 2026-12-13 00:30 UTC = 06:00 IST
NOW = datetime(2026, 12, 13, 0, 30, tzinfo=timezone.utc)


def flat_forecast(pm25_by_ist_hour: dict[int, float], days: int = 1):
    """Hourly forecast starting at 00:00 UTC; values keyed by IST hour (default 200)."""
    start = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
    out = []
    for i in range(24 * days):
        t = start + timedelta(hours=i)
        ist_hour = (t + timedelta(hours=5, minutes=30)).hour
        out.append(ForecastHour(t, pm25_by_ist_hour.get(ist_hour, 200.0), None))
    return out


def test_lead_factor_decays():
    assert lead_factor(0) == 1.0 and lead_factor(48) == 0.5 and lead_factor(100) == 0.5


def test_calibration_only_with_trusted_measurement():
    assert calibration_factor(200, 0.8, 100) == 2.0
    assert calibration_factor(200, 0.2, 100) == 1.0  # low confidence -> don't calibrate
    assert calibration_factor(50, 0.8, 1000) == 0.5   # clamped


def test_cleanest_daylight_window_ranks_first():
    fc = flat_forecast({13: 40.0, 14: 45.0})  # cleaner early afternoon IST
    wins = rank_windows(fc, NOW, TZ, measured_pm25=None, measured_conf=0.0)
    best = wins[0]
    assert best.start[11:16] == "13:30"          # 13:30-15:30 IST covers the 40 and 45 hours
    assert best.category == "Satisfactory" and best.verdict == "Recommended"
    # All windows stay inside 07:00-18:00 local
    for w in wins:
        assert 7 <= int(w.start[11:13]) and int(w.end[11:13]) <= 18


def test_worst_hour_sets_window_aqi():
    fc = flat_forecast({10: 20.0, 11: 150.0})
    wins = rank_windows(fc, NOW, TZ, None, 0.0, top_n=50)
    w = next(w for w in wins if w.start[11:16] == "10:30")
    assert w.category == "Very Poor"  # driven by the 150 µg/m³ hour, not the 20


def test_unverified_forecast_is_never_high_confidence():
    wins = rank_windows(flat_forecast({}), NOW, TZ, None, 0.0, top_n=50)
    assert all(w.confidence <= 0.5 for w in wins)


def test_calibration_applied_and_reported():
    wins = rank_windows(flat_forecast({}), NOW, TZ, measured_pm25=300.0, measured_conf=0.9)
    assert all(w.calibration == 1.5 for w in wins)
