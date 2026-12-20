"""Run the ingest job once against the real providers, saving to a local file (or DynamoDB).

  python scripts/ingest_once.py                 # -> backend/.data/store.json
  python scripts/ingest_once.py --every 15      # keep running every 15 minutes (Ctrl+C to stop)
  python scripts/ingest_once.py --table NAME    # write to a DynamoDB table instead (needs AWS credentials)

Then serve it:  python scripts/dev_server.py --stored

Needs OPENAQ_API_KEY in the environment for station data (Open-Meteo needs no key).
This is the same code the scheduled Lambda runs; only the store location differs.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from clearair.api.handler import DEFAULT_CONFIG  # noqa: E402
from clearair.config import ConfigError, load_config  # noqa: E402
from clearair.ingest import IngestError, run_ingest  # noqa: E402
from clearair.providers.openaq import OpenAQMeasurements  # noqa: E402
from clearair.providers.openmeteo import OpenMeteoForecast  # noqa: E402
from clearair.service import Settings  # noqa: E402
from clearair.store import LocalStore  # noqa: E402

DEFAULT_STORE = Path(__file__).resolve().parents[1] / ".data" / "store.json"


def once(cfg, store) -> bool:
    try:
        s = run_ingest(cfg.grounds, Settings.from_config(cfg), store,
                       OpenAQMeasurements(os.environ.get("OPENAQ_API_KEY")), OpenMeteoForecast())
    except IngestError as e:
        s = e.summary
    print(f"\n{s['started_at']}  ok={s['ok']}  ({s['duration_s']} s)")
    for g in s["grounds"]:
        m, f = g["measurements"], g["forecast"]
        meas = (f"{m['stations']} stations, {m['values']} values, {m.get('readings_saved', 0)} readings saved"
                if m["ok"] else f"FAILED ({m['error_code']})")
        fc = f"{f['hours']} h" if f["ok"] else f"FAILED ({f['error_code']})"
        print(f"  {g['id']:<12} measurements: {meas}; forecast: {fc}")
        for w in m.get("warnings", []):
            print(f"  {'':<12} warning: {w}")
    for e in s["store_errors"]:
        print(f"  store error: {json.dumps(e)}")
    return bool(s["ok"])


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--file", default=str(DEFAULT_STORE), help="local store file")
    p.add_argument("--table", help="DynamoDB table name (instead of --file)")
    p.add_argument("--every", type=float, metavar="MIN", help="repeat every MIN minutes")
    a = p.parse_args()

    try:
        cfg = load_config(a.config)
    except ConfigError as e:
        print("config problems:\n  " + "\n  ".join(e.problems), file=sys.stderr)
        return 2
    if not os.environ.get("OPENAQ_API_KEY"):
        print("warning: OPENAQ_API_KEY not set; station data will be recorded as failed (missing_api_key).", file=sys.stderr)
    if a.table:
        from clearair.store.dynamo import DynamoStore
        store = DynamoStore(a.table)
        where = f"DynamoDB table {a.table}"
    else:
        store = LocalStore(a.file)
        where = a.file
    print(f"Ingesting {len(cfg.grounds)} grounds into {where}")

    ok = once(cfg, store)
    while a.every:
        try:
            time.sleep(a.every * 60)
        except KeyboardInterrupt:
            break
        ok = once(cfg, store)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
