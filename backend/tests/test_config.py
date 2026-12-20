import copy
import json
from pathlib import Path

import pytest

from clearair.config import ConfigError, load_config, parse_config

EXAMPLE = Path(__file__).resolve().parents[2] / "config" / "grounds.example.json"

VALID = {
    "_comment": "ignored",
    "timezone": "Asia/Kolkata",
    "aqi_standard": "naqi",
    "practice_hours": {"start": 7, "end": 18, "window_hours": 2},
    "station_search_radius_km": 25,
    "grounds": [
        {"id": "a", "name": "Ground A", "lat": 28.61, "lon": 77.21, "ground_type": "sample",
         "note": "placed ~1 km from a reporting station"},
        {"id": "b", "name": "Ground B", "lat": 28.75, "lon": 77.05, "ground_type": "real"},
    ],
}


def with_changes(**changes):
    d = copy.deepcopy(VALID)
    d.update(changes)
    return d


def ground_with(**changes):
    d = copy.deepcopy(VALID)
    d["grounds"][0].update(changes)
    return d


def problems(data):
    with pytest.raises(ConfigError) as e:
        parse_config(data)
    return e.value.problems


def test_valid_config_parses():
    cfg = parse_config(VALID)
    assert cfg.timezone == "Asia/Kolkata" and cfg.aqi_standard == "naqi"
    assert (cfg.practice_start, cfg.practice_end, cfg.window_hours) == (7, 18, 2)
    assert [g.id for g in cfg.grounds] == ["a", "b"]
    assert cfg.ground("a").ground_type == "sample" and cfg.ground("a").note
    assert cfg.ground("b").note is None


def test_example_template_is_rejected_until_filled_in():
    with pytest.raises(ConfigError) as e:
        load_config(EXAMPLE)
    text = "\n".join(e.value.problems)
    assert "lat" in text and "lon" in text and "name" in text


@pytest.mark.parametrize("field", ["lat", "lon"])
def test_null_coordinates_fail_clearly(field):
    (p,) = problems(ground_with(**{field: None}))
    assert f"grounds[0] (a).{field}" in p and "None" in p


@pytest.mark.parametrize("lat,lon", [(91, 77), (28, -181), (True, 77), ("28.6", 77), (float("nan"), 77)])
def test_out_of_range_or_wrong_type_coordinates(lat, lon):
    assert problems(ground_with(lat=lat, lon=lon))


@pytest.mark.parametrize("gtype", [None, "fake", "Sample"])
def test_ground_type_required(gtype):
    (p,) = problems(ground_with(ground_type=gtype))
    assert "ground_type" in p


@pytest.mark.parametrize("name", ["REPLACE ME", "", "   ", None])
def test_placeholder_names_rejected(name):
    (p,) = problems(ground_with(name=name))
    assert ".name" in p


def test_duplicate_ground_ids_rejected():
    d = copy.deepcopy(VALID)
    d["grounds"][1]["id"] = "a"
    (p,) = problems(d)
    assert "duplicate id" in p


def test_all_problems_reported_together():
    d = with_changes(timezone="Mars/Olympus", aqi_standard="who", station_search_radius_km=0, grounds=[])
    assert len(problems(d)) == 4


@pytest.mark.parametrize("ph,needle", [
    ({"start": 18, "end": 7, "window_hours": 2}, "before end"),
    ({"start": 7, "end": 9, "window_hours": 3}, "longer than"),
    ({"start": 7, "end": 18, "window_hours": 0}, "window_hours"),
    ({"start": 7.5, "end": 18, "window_hours": 2}, "start"),
])
def test_practice_hours_checked(ph, needle):
    assert any(needle in p for p in problems(with_changes(practice_hours=ph)))


def test_missing_file_message_points_to_template(tmp_path):
    with pytest.raises(ConfigError) as e:
        load_config(tmp_path / "grounds.json")
    assert "grounds.example.json" in e.value.problems[0]


def test_invalid_json_reported(tmp_path):
    f = tmp_path / "grounds.json"
    f.write_text("{ not json", encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        load_config(f)
    assert "not valid JSON" in e.value.problems[0]


def test_load_from_file_roundtrip(tmp_path):
    f = tmp_path / "grounds.json"
    f.write_text(json.dumps(VALID), encoding="utf-8")
    assert load_config(f) == parse_config(VALID)
