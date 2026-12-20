"""Opt-in live check of the data providers. Makes real network calls.

Examples (run from backend/):

  # What exists around a point? (OpenAQ needs OPENAQ_API_KEY in the environment)
  python scripts/probe_providers.py near --lat 28.6139 --lon 77.2090

  # Suggest sample grounds (A: next to a fresh station, B: far from stations)
  python scripts/probe_providers.py suggest --lat 28.6139 --lon 77.2090

  # Forecast only (no key needed)
  python scripts/probe_providers.py forecast --lat 28.6139 --lon 77.2090

Nothing is written to disk. Suggestions are printed as JSON for you to review
on a map before copying into config/grounds.json.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from clearair.geo import haversine_km  # noqa: E402
from clearair.providers.http import get_json  # noqa: E402
from clearair.providers.openaq import OpenAQMeasurements  # noqa: E402
from clearair.providers.openmeteo import OpenMeteoForecast  # noqa: E402
from clearair.siting import KM_PER_DEG_LAT, suggest_far, suggest_next_door  # noqa: E402
from clearair.validate import validate_forecast, validate_measurements  # noqa: E402


def ago(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return "never"
    h = (now - dt).total_seconds() / 3600
    return f"{h * 60:.0f} min ago" if h < 1 else f"{h:.1f} h ago"


def saving_fetch(folder: Path):
    """Wrap get_json so every response is also written to ``folder`` (no headers, so no API key)."""
    folder.mkdir(parents=True, exist_ok=True)

    def save(url, params, body):
        name = re.sub(r"[^A-Za-z0-9]+", "_", url.split("/v3/", 1)[-1]).strip("_")
        record = {"_url": url, "_params": params, "body": body}
        (folder / f"openaq_{name}.json").write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")

    def fetch(url, params=None, headers=None):
        try:
            data = get_json(url, params=params, headers=headers)
        except Exception as e:
            save(url, params, {"_probe_error": f"{type(e).__name__}: {e}"})
            raise
        save(url, params, data)
        return data

    return fetch


def cmd_near(a: argparse.Namespace) -> int:
    now = datetime.now(timezone.utc)
    kw = {"fetch": saving_fetch(Path(a.save_raw))} if a.save_raw else {}
    oaq = OpenAQMeasurements(os.environ.get("OPENAQ_API_KEY"), max_stations=a.max_stations, **kw)
    res = oaq.measurements_near(a.lat, a.lon, a.radius)
    print(f"OpenAQ status: {'ok' if res.status.ok else 'FAILED'} {res.status.error_code or ''} {res.status.message}")
    for w in res.status.warnings:
        print(f"  warning: {w}")
    print(f"  {len(res.measurements)} PM value(s) received from {len({m.station_id for m in res.measurements})} station(s)")
    if a.save_raw:
        print(f"  raw responses saved in {Path(a.save_raw).resolve()}")
    val = validate_measurements(res.measurements, now)
    by_id = {s.station_id: s for s in val.stations}
    print(f"\n{len(res.stations)} PM station(s) within {a.radius:g} km:")
    for s in res.stations:
        d = haversine_km(a.lat, a.lon, s.lat, s.lon)
        v = by_id.get(s.station_id)
        if v:
            vals = f"PM2.5={v.pm25} PM10={v.pm10} measured {ago(v.reported_at, now)}"
        elif s.station_id in oaq.queried_ids:
            vals = "queried: no usable PM value"
        elif s.last_reported_at is None or (now - s.last_reported_at).total_seconds() > 48 * 3600:
            vals = "silent, not queried"
        else:
            vals = f"not queried (beyond closest {a.max_stations}, or co-located duplicate)"
        kind = "monitor" if s.is_monitor else "sensor" if s.is_monitor is False else "?"
        print(f"  {d:5.1f} km  {s.name[:40]:40} [{kind}, {s.provider_name}]  last seen {ago(s.last_reported_at, now)}  {vals}")
    if val.rejections:
        print(f"\n{len(val.rejections)} value(s) rejected by validation:")
        for r in val.rejections[:30]:
            print(f"  {r.subject} {r.pollutant}: {r.reason} ({r.detail})")
    # Repeated at the end because terminals often keep only the last lines.
    print(f"\nSummary: status {'ok' if res.status.ok else 'FAILED ' + str(res.status.error_code)}; "
          f"{len(res.stations)} station(s) listed, {len(oaq.queried_ids)} queried, "
          f"{len(val.stations)} with usable values, {len(val.rejections)} value(s) rejected.")
    for w in res.status.warnings:
        print(f"  warning: {w}")
    return 0 if res.status.ok else 1


def cmd_forecast(a: argparse.Namespace) -> int:
    res = OpenMeteoForecast().forecast("probe", a.lat, a.lon)
    print(f"Open-Meteo status: {'ok' if res.status.ok else 'FAILED'} {res.status.error_code or ''} {res.status.message}")
    if res.series:
        clean, rej = validate_forecast(res.series, res.units)
        print(f"{len(clean.hours)} hours, units {res.units}, {len(rej)} rejected value(s). {res.note}")
        for h in clean.hours[:12]:
            print(f"  {h.time.isoformat()}  PM2.5={h.pm25}  PM10={h.pm10}")
    return 0 if res.status.ok else 1


def cmd_suggest(a: argparse.Namespace) -> int:
    now = datetime.now(timezone.utc)
    oaq = OpenAQMeasurements(os.environ.get("OPENAQ_API_KEY"))
    if not os.environ.get("OPENAQ_API_KEY"):
        print("Set OPENAQ_API_KEY first (free key from explore.openaq.org/register).")
        return 1
    span = a.search + 25  # stations just outside the search area still count as "nearest"
    dlat = span / KM_PER_DEG_LAT
    dlon = span / (KM_PER_DEG_LAT * max(0.1, abs(math.cos(math.radians(a.lat)))))
    locs, found = oaq.search_bbox(a.lon - dlon, a.lat - dlat, a.lon + dlon, a.lat + dlat)
    stations = [s for s in (oaq.station_info(l) for l in locs) if s is not None]
    print(f"{len(stations)} station(s) in the area" + (f" (API reports {found} found; results may be truncated)" if found and found > len(locs) else ""))
    a_s = suggest_next_door(stations, (a.lat, a.lon), now)
    b_s = suggest_far(stations, (a.lat, a.lon), now, search_km=a.search)
    for label, s in (("Ground A", a_s), ("Ground B", b_s)):
        if s is None:
            print(f"\n{label}: no suggestion (not enough active stations).")
            continue
        flag = "" if s.meets_target else "  (target not met; see note)"
        print(f"\n{label}: nearest station '{s.nearest_station}' {s.nearest_km} km{flag}")
        print(f"  map: https://www.openstreetmap.org/?mlat={s.lat}&mlon={s.lon}#map=14/{s.lat}/{s.lon}")
        print("  " + json.dumps(s.to_config(), ensure_ascii=False))
    print("\nReview both on a map before copying them into config/grounds.json.")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("near", "forecast", "suggest"):
        sp = sub.add_parser(name)
        sp.add_argument("--lat", type=float, required=True)
        sp.add_argument("--lon", type=float, required=True)
        if name == "near":
            sp.add_argument("--radius", type=float, default=25.0, help="km, max 25")
            sp.add_argument("--max-stations", type=int, default=10)
            sp.add_argument("--save-raw", metavar="DIR", help="also save each raw OpenAQ response as JSON in DIR")
        if name == "suggest":
            sp.add_argument("--search", type=float, default=30.0, help="km around the centre to place Ground B")
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return {"near": cmd_near, "forecast": cmd_forecast, "suggest": cmd_suggest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
