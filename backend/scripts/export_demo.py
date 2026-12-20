"""Write the frontend's test data: one API response per fixture scenario (made-up values).

  python scripts/export_demo.py                  # -> ../frontend/src/test-data/<scenario>.json

Uses the actual Lambda handler in fixture mode at a fixed moment (08:00 IST), so the frontend
tests see exactly what the API returns, with no network and no randomness. These files are
only imported by tests; the website never loads them.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clearair.api.handler import lambda_handler  # noqa: E402
from clearair.providers.fixtures import list_scenarios  # noqa: E402

AT = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)  # 08:00 IST
OUT = ROOT.parent / "frontend" / "src" / "test-data"


def main() -> int:
    os.environ["CLEARAIR_DATA_MODE"] = "fixture"
    os.environ.pop("CORS_ALLOW_ORIGIN", None)
    OUT.mkdir(parents=True, exist_ok=True)
    for name in list_scenarios():
        event = {"rawPath": "/recommendation", "queryStringParameters": {"scenario": name},
                 "requestContext": {"http": {"method": "GET"}}}
        resp = lambda_handler(event, None, now=AT)
        body = json.loads(resp["body"])
        (OUT / f"{name}.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{name:22} HTTP {resp['statusCode']}  -> {OUT / (name + '.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
