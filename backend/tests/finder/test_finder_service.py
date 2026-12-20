"""Finder service tests. All grounds and forecast values here are made up."""
from datetime import datetime, timedelta, timezone

import pytest

from clearair.finder import service as svc
from clearair.finder.service import FinderInputError, available_start_hours, find_grounds, forecast_hours, play_window
from clearair.providers.base import ProviderStatus
from clearair.providers.geoapify import CricketGround, GroundSearchResult
from clearair.providers.http import NetworkError
from clearair.recommend import lead_factor

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 8, 30, tzinfo=UTC)  # 14:00 IST
DAY0 = datetime(2026, 12, 20, tzinfo=UTC)


def ground(pid, lat, lon, dist, name=None):
    return CricketGround(pid, name or f"Ground {pid}", True, lat, lon, dist, "pitch", "Test Area",
                         ("cricket",), None, None)


A = ground("A", 28.61, 77.21, 1.0)   # cell 28.6,77.2
B = ground("B", 28.62, 77.19, 2.0)   # same cell as A
C = ground("C", 28.52, 77.31, 3.0)   # cell 28.5,77.3


class Grounds:
    def __init__(self, grounds=(), ok=True, complete=True, searched_km=10.0):
        self.calls = []
        self.result = GroundSearchResult(
            ProviderStatus.success("geoapify") if ok else ProviderStatus.failure("geoapify", "unavailable", "down"),
            grounds=list(grounds), radius_km=10, searched_km=searched_km, complete=complete, places_scanned=10)

    def search(self, lat, lon, radius_km):
        self.calls.append((lat, lon, radius_km))
        return self.result


def forecast(values=None, hours=48, error=None):
    """values: {cell: fn(utc_hour) -> (pm25, pm10)}; default 40/80 everywhere."""
    calls = []

    def fetch(url, params=None, headers=None):
        calls.append(params)
        if error:
            raise error
        lats = params["latitude"].split(",")
        lons = params["longitude"].split(",")
        items = []
        for i, (la, lo) in enumerate(zip(lats, lons)):
            fn = (values or {}).get((float(la), float(lo)), lambda t: (40.0, 80.0))
            times = [DAY0 + timedelta(hours=h) for h in range(hours)]
            vals = [fn(t) for t in times]
            it = {"latitude": float(la), "longitude": float(lo), "hourly": {
                "time": [int(t.timestamp()) for t in times],
                "pm2_5": [v[0] for v in vals], "pm10": [v[1] for v in vals]}}
            if i:
                it["location_id"] = i
            items.append(it)
        return items if len(items) > 1 else items[0]

    return fetch, calls


def run(grounds, fetch, start=15, hours=2, now=NOW, **kw):
    return find_grounds(28.6, 77.2, 10, start, hours, now=now, grounds=grounds, forecast_fetch=fetch, **kw)


# ---------- window ----------

def test_window_is_today_in_ist():
    w = play_window(NOW, 15, 2)
    assert w.day.isoformat() == "2026-12-20"
    assert w.start.isoformat() == "2026-12-20T15:00:00+05:30" and w.end.isoformat() == "2026-12-20T17:00:00+05:30"


def test_forecast_hours_overlap_half_hour_offset():
    w = play_window(NOW, 15, 2)
    assert [t.isoformat() for t in w.utc_hours] == [
        "2026-12-20T09:00:00+00:00", "2026-12-20T10:00:00+00:00", "2026-12-20T11:00:00+00:00"]
    assert len(forecast_hours(w.start, w.start + timedelta(hours=1))) == 2


def test_ist_date_differs_from_utc_date():
    late = datetime(2026, 12, 20, 19, 0, tzinfo=UTC)  # 00:30 IST on 21 Dec
    assert play_window(late, 6, 1).day.isoformat() == "2026-12-21"
    with pytest.raises(FinderInputError) as e:
        play_window(late, 6, 1, day="2026-12-20")
    assert e.value.code == "date_not_today"


@pytest.mark.parametrize("start, hours, day, code", [
    (15, 2, "2026-12-21", "date_not_today"),
    (15, 2, "2026-12-19", "date_not_today"),
    (13, 1, None, "start_in_past"),
    (23, 2, None, "ends_after_today"),
    (15, 0, None, "bad_hours"),
    (15, 4, None, "bad_hours"),
    (15, True, None, "bad_hours"),
    (24, 1, None, "bad_start"),
    (-1, 1, None, "bad_start"),
    ("15", 1, None, "bad_start"),
])
def test_window_rejections(start, hours, day, code):
    with pytest.raises(FinderInputError) as e:
        play_window(NOW, start, hours, day)
    assert e.value.code == code and e.value.message


def test_window_edges_allowed():
    assert play_window(NOW, 14, 1).start == NOW  # starts right now
    assert play_window(NOW, 23, 1).end.hour == 0  # ends exactly at midnight
    assert play_window(NOW, 15, 2, day="2026-12-20")


def test_naive_now_rejected():
    with pytest.raises(ValueError):
        play_window(datetime(2026, 12, 20, 8), 15, 1)


def test_available_start_hours():
    assert available_start_hours(NOW, 2) == list(range(14, 23))
    assert available_start_hours(NOW, 3) == list(range(14, 22))
    assert available_start_hours(datetime(2026, 12, 20, 18, 0, tzinfo=UTC), 1) == []  # 23:30 IST


def test_no_start_hours_left_late_at_night():
    late = datetime(2026, 12, 20, 18, 31, tzinfo=UTC)  # 00:01 IST next day -> whole new day open
    assert available_start_hours(late, 1)[0] == 1
    nearly = datetime(2026, 12, 20, 18, 29, tzinfo=UTC)  # 23:59 IST
    assert available_start_hours(nearly, 1) == []


# ---------- ranking ----------

def test_ranks_cleaner_cell_first_and_marks_ties():
    fetch, calls = forecast({(28.5, 77.3): lambda t: (20.0, 40.0)})
    out = run(Grounds([A, B, C]), fetch)
    assert out["outcome"] == "ok"
    assert [r["name"] for r in out["results"]] == ["Ground C", "Ground A", "Ground B"]
    assert [r["tied_with"] for r in out["results"]] == [0, 1, 1]
    assert [r["forecast_cell"] for r in out["results"]] == ["28.5,77.3", "28.6,77.2", "28.6,77.2"]
    assert calls[0]["latitude"] == "28.6,28.5"  # one point per cell
    assert out["counts"] == {"found": 3, "rated": 3, "not_rated": 0, "shown": 3}


def test_result_fields_and_labels():
    fetch, _ = forecast()
    out = run(Grounds([A]), fetch)
    r = out["results"][0]
    assert r["rank"] == 1 and r["named"] and r["distance_km"] == 1.0
    assert r["aqi_low"] <= r["aqi"] <= r["aqi_high"]
    assert [h["time"] for h in r["hourly"]] == [
        "2026-12-20T14:30:00+05:30", "2026-12-20T15:30:00+05:30", "2026-12-20T16:30:00+05:30"]
    assert out["forecast"]["kind"] == "modelled"
    assert "not a station reading" in out["labels"]["data"]
    assert "Heuristic" in out["labels"]["confidence"]
    assert any("Geoapify" in a for a in out["attribution"]) and any("Open-Meteo" in a for a in out["attribution"])
    assert any("OpenStreetMap" in a for a in out["attribution"])
    assert "24-h" in out["aqi_method_note"]
    assert out["window"]["lead_h"] == 1.0


def test_worst_hour_counts():
    worst_at = DAY0 + timedelta(hours=11)  # last overlapping hour (16:30 IST)
    fetch, _ = forecast({(28.6, 77.2): lambda t: (200.0, 250.0) if t == worst_at else (20.0, 40.0)})
    r = run(Grounds([A]), fetch)["results"][0]
    assert r["aqi"] == max(h["aqi"] for h in r["hourly"]) and r["aqi"] > 200
    assert r["verdict"] == "Avoid"


def test_clean_air_is_recommended():
    fetch, _ = forecast({(28.6, 77.2): lambda t: (10.0, 20.0)})
    assert run(Grounds([A]), fetch)["results"][0]["verdict"] == "Recommended"


def test_confidence_is_lead_factor_times_half():
    fetch, _ = forecast()
    soon = run(Grounds([A]), fetch)["results"][0]
    assert soon["confidence"] == 0.5 and soon["confidence_label"] == "Medium"
    early = datetime(2026, 12, 19, 19, 0, tzinfo=UTC)  # 00:30 IST
    later = run(Grounds([A]), fetch, start=23, hours=1, now=early)["results"][0]
    assert later["confidence"] == round(lead_factor(22.5) * 0.5, 3)
    assert later["confidence"] < 0.5


def test_max_five_results_and_note():
    grounds = [ground(str(i), 28.6 + i * 0.001, 77.2, float(i)) for i in range(8)]
    fetch, _ = forecast()
    out = run(Grounds(grounds), fetch)
    assert len(out["results"]) == 5 and out["counts"]["rated"] == 8
    assert [r["distance_km"] for r in out["results"]] == [0.0, 1.0, 2.0, 3.0, 4.0]  # tied: by distance
    assert any("best 5 of 8" in n for n in out["notes"])
    assert svc.ALL_TIED_NOTE in out["notes"]


def test_untied_results_have_no_all_tied_note():
    fetch, _ = forecast({(28.5, 77.3): lambda t: (20.0, 40.0)})
    assert svc.ALL_TIED_NOTE not in run(Grounds([A, C]), fetch)["notes"]


# ---------- strict completeness ----------

def test_missing_pm10_in_one_hour_excludes_ground():
    gap = DAY0 + timedelta(hours=10)
    fetch, _ = forecast({(28.6, 77.2): lambda t: (40.0, None) if t == gap else (40.0, 80.0)})
    out = run(Grounds([A, B, C]), fetch)
    assert [r["name"] for r in out["results"]] == ["Ground C"]
    assert out["counts"]["not_rated"] == 2


def test_negative_value_excludes_ground():
    fetch, _ = forecast({(28.6, 77.2): lambda t: (-1.0, 80.0)})
    out = run(Grounds([A]), fetch)
    assert out["outcome"] == "insufficient_data" and out["results"] == []


def test_forecast_too_short_says_so():
    fetch, _ = forecast(hours=10)  # ends 10:00Z = 15:30 IST, window needs up to 11:00Z
    out = run(Grounds([A, C]), fetch)
    assert out["outcome"] == "insufficient_data" and out["results"] == []
    assert "doesn't cover" in out["message"] and "15:30" in out["message"]
    assert out["forecast"]["covers_until"] == "2026-12-20T15:30:00+05:30"


def test_gap_inside_coverage_says_missing():
    gap = DAY0 + timedelta(hours=9)
    fetch, _ = forecast({(28.6, 77.2): lambda t: (None, 80.0) if t == gap else (40.0, 80.0)})
    out = run(Grounds([A]), fetch)
    assert out["outcome"] == "insufficient_data" and "missing PM2.5 or PM10" in out["message"]


# ---------- failures and empty searches ----------

def test_forecast_failure_recommends_nothing():
    fetch, _ = forecast(error=NetworkError("down"))
    out = run(Grounds([A]), fetch)
    assert out["outcome"] == "forecast_unavailable" and out["results"] == []
    assert out["counts"]["found"] == 1


def test_ground_search_failure_skips_forecast():
    fetch, calls = forecast()
    out = run(Grounds(ok=False), fetch)
    assert out["outcome"] == "grounds_unavailable" and calls == []


def test_no_grounds():
    fetch, calls = forecast()
    out = run(Grounds([]), fetch)
    assert out["outcome"] == "no_grounds" and calls == [] and "10 km" in out["message"]


def test_incomplete_search_is_disclosed():
    fetch, _ = forecast()
    out = run(Grounds([A], complete=False, searched_km=4.5), fetch)
    assert any("4.5 km of 10 km" in n for n in out["notes"])
    assert out["search"]["complete"] is False and out["search"]["searched_km"] == 4.5


def test_recreation_ground_gap_is_always_noted():
    fetch, _ = forecast()
    assert any("recreation grounds" in n for n in run(Grounds([A]), fetch)["notes"])


@pytest.mark.parametrize("radius", [0, -5, 25.1])
def test_bad_radius(radius):
    fetch, _ = forecast()
    with pytest.raises(FinderInputError) as e:
        find_grounds(28.6, 77.2, radius, 15, 2, now=NOW, grounds=Grounds([A]), forecast_fetch=fetch)
    assert e.value.code == "bad_radius"


def test_bad_window_raises_before_any_call():
    g = Grounds([A])
    fetch, calls = forecast()
    with pytest.raises(FinderInputError):
        run(g, fetch, start=10)
    assert g.calls == [] and calls == []
