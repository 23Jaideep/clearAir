"""Run the full recommendation from the command line.

  python scripts/recommend.py --scenario hard_part        # offline, made-up fixture data
  python scripts/recommend.py --live                      # real grounds (config/grounds.json),
                                                          # OpenAQ (OPENAQ_API_KEY) + Open-Meteo
  python scripts/recommend.py --live --json               # full JSON response

Live mode makes network calls; without OPENAQ_API_KEY it still runs, with the
forecast only, and says that no station can confirm it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clearair.config import ConfigError, load_config  # noqa: E402
from clearair.providers.fixtures import FixtureProvider, list_scenarios  # noqa: E402
from clearair.providers.openaq import OpenAQMeasurements  # noqa: E402
from clearair.providers.openmeteo import OpenMeteoForecast  # noqa: E402
from clearair.service import Settings, build_recommendation  # noqa: E402


def summary(r: dict) -> str:
    out = [f"[{r['status']}] {r['recommendation']['headline']}", ""]
    for reason in r["recommendation"]["ground"]["reasons"]:
        out.append(f"  - {reason}")
    t = r["recommendation"]["time"]
    if t:
        out.append(f"\n  When: {t['label']}, forecast AQI ~{t['aqi']} ({t['category']}), {t['verdict']}. {t['advice']}")
    for g in r["grounds"]:
        m = g["measured"]
        out.append(f"\n{g['name']} [{g['ground_type']}]  measured: {m['status']['source']} "
                   f"{'ok' if m['status']['ok'] else 'FAILED ' + str(m['status']['error_code'])}")
        for s in g["stations"][:5]:
            flag = "" if s["used"] else f"  (excluded: {s['excluded_reason']})"
            out.append(f"    {s['distance_km']:5.1f} km  {s['station_name'][:38]:38}  PM2.5={s['pm25']}  {s['freshness_label']}, weight {s['weight']}{flag}")
        if g["silent_stations"]:
            out.append(f"    + {len(g['silent_stations'])} recently silent station(s); {g['silent_stations_hidden']} long-dead hidden")
        best = g["windows"][0] if g["windows"] else None
        out.append(f"    best window: {best['label']} AQI ~{best['aqi']} ({best['confidence_label']} confidence)" if best else "    no forecast windows")
    out.append("")
    out += [f"Note: {n}" for n in r["notes"]]
    return "\n".join(out)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scenario", choices=list_scenarios())
    mode.add_argument("--live", action="store_true")
    p.add_argument("--config", default=str(ROOT.parent / "config" / "grounds.json"))
    p.add_argument("--json", action="store_true", help="print the full JSON response")
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    now = datetime.now(timezone.utc)
    if a.scenario:
        fx = FixtureProvider(a.scenario, now)
        result = build_recommendation(fx.grounds(), fx, fx, now)
    else:
        try:
            cfg = load_config(a.config)
        except ConfigError as e:
            print(e)
            return 2
        result = build_recommendation(cfg.grounds, OpenAQMeasurements(os.environ.get("OPENAQ_API_KEY")),
                                      OpenMeteoForecast(), now, Settings.from_config(cfg))
    print(json.dumps(result, indent=2, ensure_ascii=False) if a.json else summary(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
