"""Load and check the grounds configuration (``config/grounds.json``).

All problems are collected and reported together in one ``ConfigError`` so the
file can be fixed in a single pass. Keys starting with ``_`` (e.g. ``_comment``)
are ignored.

Every ground must say whether it is a ``"sample"`` ground (illustrative location,
used for demos) or a ``"real"`` one, so the UI can never present a sample ground
as a real place.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .aqi import STANDARDS
from .models import Ground

GROUND_TYPES = ("sample", "real")
PLACEHOLDER_NAMES = {"", "replace me"}


class ConfigError(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("Invalid grounds config:\n" + "\n".join(f"  - {p}" for p in problems))


@dataclass(frozen=True)
class Config:
    timezone: str
    aqi_standard: str
    practice_start: int
    practice_end: int
    window_hours: int
    station_search_radius_km: float
    grounds: tuple[Ground, ...]

    def ground(self, ground_id: str) -> Ground:
        for g in self.grounds:
            if g.id == ground_id:
                return g
        raise KeyError(ground_id)


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_finite(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def parse_config(data: object) -> Config:
    problems: list[str] = []
    if not isinstance(data, dict):
        raise ConfigError(["top level must be a JSON object"])

    tz = data.get("timezone")
    if not isinstance(tz, str):
        problems.append("timezone: required string, e.g. \"Asia/Kolkata\"")
    else:
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            problems.append(f"timezone: unknown timezone {tz!r}")

    std = data.get("aqi_standard")
    if std not in STANDARDS:
        problems.append(f"aqi_standard: must be one of {sorted(STANDARDS)}, got {std!r}")

    ph = data.get("practice_hours")
    start = end = win = None
    if not isinstance(ph, dict):
        problems.append("practice_hours: required object with start, end, window_hours")
    else:
        start, end, win = ph.get("start"), ph.get("end"), ph.get("window_hours")
        if not (_is_int(start) and 0 <= start <= 23):
            problems.append(f"practice_hours.start: integer hour 0-23, got {start!r}")
        if not (_is_int(end) and 1 <= end <= 24):
            problems.append(f"practice_hours.end: integer hour 1-24, got {end!r}")
        if not (_is_int(win) and win >= 1):
            problems.append(f"practice_hours.window_hours: integer >= 1, got {win!r}")
        if _is_int(start) and _is_int(end) and _is_int(win):
            if start >= end:
                problems.append(f"practice_hours: start ({start}) must be before end ({end})")
            elif win > end - start:
                problems.append(f"practice_hours.window_hours ({win}) longer than the practice day ({end - start} h)")

    radius = data.get("station_search_radius_km")
    if not (_is_finite(radius) and 0 < radius <= 100):
        problems.append(f"station_search_radius_km: number in (0, 100], got {radius!r}")

    grounds_raw = data.get("grounds")
    grounds: list[Ground] = []
    if not isinstance(grounds_raw, list) or not grounds_raw:
        problems.append("grounds: required non-empty list")
        grounds_raw = []
    seen_ids: set[str] = set()
    for i, g in enumerate(grounds_raw):
        where = f"grounds[{i}]"
        if not isinstance(g, dict):
            problems.append(f"{where}: must be an object")
            continue
        gid, name = g.get("id"), g.get("name")
        lat, lon, gtype, note = g.get("lat"), g.get("lon"), g.get("ground_type"), g.get("note")
        if isinstance(gid, str) and gid.strip():
            where = f"grounds[{i}] ({gid})"
        ok = True
        if not (isinstance(gid, str) and gid.strip()):
            problems.append(f"{where}.id: required non-empty string"); ok = False
        elif gid in seen_ids:
            problems.append(f"{where}.id: duplicate id {gid!r}"); ok = False
        else:
            seen_ids.add(gid)
        if not (isinstance(name, str) and name.strip().lower() not in PLACEHOLDER_NAMES):
            problems.append(f"{where}.name: required, and not a placeholder, got {name!r}"); ok = False
        if not (_is_finite(lat) and -90 <= lat <= 90):
            problems.append(f"{where}.lat: number between -90 and 90, got {lat!r}"); ok = False
        if not (_is_finite(lon) and -180 <= lon <= 180):
            problems.append(f"{where}.lon: number between -180 and 180, got {lon!r}"); ok = False
        if gtype not in GROUND_TYPES:
            problems.append(f"{where}.ground_type: must be one of {list(GROUND_TYPES)}, got {gtype!r}"); ok = False
        if note is not None and not isinstance(note, str):
            problems.append(f"{where}.note: must be a string if given"); ok = False
        if ok:
            grounds.append(Ground(gid, name.strip(), float(lat), float(lon), gtype, note))

    if problems:
        raise ConfigError(problems)
    return Config(
        timezone=tz, aqi_standard=std,
        practice_start=start, practice_end=end, window_hours=win,
        station_search_radius_km=float(radius),
        grounds=tuple(grounds),
    )


def load_config(path: str | Path) -> Config:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError([f"file not found: {p} (copy config/grounds.example.json to start)"]) from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ConfigError([f"{p}: not valid JSON ({e.msg} at line {e.lineno})"]) from None
    return parse_config(data)
