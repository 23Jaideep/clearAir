import pytest

from clearair.aqi import compute_aqi, sub_index


@pytest.mark.parametrize("conc,expected", [
    (0, (0, "Good")),
    (30, (50, "Good")),
    (60, (100, "Satisfactory")),
    (90, (200, "Moderate")),
    (120, (300, "Poor")),
    (250, (400, "Very Poor")),
    (380, (500, "Severe")),
    (999, (500, "Severe")),  # capped
])
def test_naqi_pm25_breakpoint_edges(conc, expected):
    assert sub_index("pm25", conc, "naqi") == expected


def test_naqi_pm25_interpolates_inside_band():
    # 75 is midway through 60-90 -> midway through 101-200 = 150.5 -> 150 (banker's) or 151
    aqi, cat = sub_index("pm25", 75, "naqi")
    assert cat == "Moderate" and 150 <= aqi <= 151


def test_us_epa_2024_pm25_table():
    assert sub_index("pm25", 9.0, "us_epa") == (50, "Good")
    assert sub_index("pm25", 35.4, "us_epa") == (100, "Moderate")
    assert sub_index("pm10", 154, "us_epa") == (100, "Moderate")


def test_missing_and_invalid_values():
    assert sub_index("pm25", None) is None
    assert sub_index("pm25", -3) is None
    r = compute_aqi(None, None)
    assert r.aqi is None and r.category is None


def test_overall_is_max_subindex_and_reports_dominant():
    r = compute_aqi(pm25=100, pm10=80, standard="naqi")  # pm25 Poor (~234) vs pm10 Satisfactory (~80)
    assert r.dominant == "pm25" and r.category == "Poor"
    assert r.aqi == r.sub_indices["pm25"] > r.sub_indices["pm10"]


def test_single_pollutant_still_produces_aqi():
    r = compute_aqi(pm25=None, pm10=300)
    assert r.dominant == "pm10" and r.category == "Poor"
