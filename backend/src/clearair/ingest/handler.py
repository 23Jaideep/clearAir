"""Lambda entry point for the scheduled ingest (EventBridge rule -> this function).

Environment:

    CLEARAIR_CONFIG      grounds.json (same file the API uses); on AWS CLEARAIR_CONFIG_PARAM (SSM)
    OPENAQ_API_KEY       OpenAQ key; on AWS OPENAQ_API_KEY_PARAM (SSM SecureString)
    CLEARAIR_TABLE       DynamoDB table   (or CLEARAIR_STORE_FILE for a local JSON file)

The event body is ignored: every run ingests every configured ground. Logs one JSON
line per run (no secrets; the API key is never logged).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ..api.handler import DEFAULT_CONFIG
from ..providers.openaq import OpenAQMeasurements
from ..providers.openmeteo import OpenMeteoForecast
from ..runtime import load_runtime_config, openaq_api_key
from ..service import Settings
from ..store import Store, store_from_env
from .job import IngestError, run_ingest


def lambda_handler(event: dict | None = None, context: object = None, now: datetime | None = None,
                   store: Store | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    cfg = load_runtime_config(DEFAULT_CONFIG)
    store = store or store_from_env()
    try:
        summary = run_ingest(cfg.grounds, Settings.from_config(cfg), store,
                             OpenAQMeasurements(openaq_api_key()), OpenMeteoForecast(), now)
    except IngestError as e:
        print(json.dumps({"level": "error", "event": "ingest", "summary": e.summary}))
        raise
    print(json.dumps({"level": "info" if summary["ok"] else "warning", "event": "ingest", "summary": summary}))
    return summary
