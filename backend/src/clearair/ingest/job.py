"""One ingest run: fetch each ground's measurements and forecast, then store them.

Run on a schedule (EventBridge -> Lambda). Rules:

* A provider failure is recorded, not raised: the last good data stays in place and
  the next scheduled run simply tries again.
* A storage failure *is* raised after every ground has been attempted, so the run is
  marked failed (and Lambda's async retry gets a second chance to save the data).
* Only validated station values go into the reading history; the snapshot keeps the
  raw provider result so the API can re-validate it against its own clock.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Iterable

from ..models import Ground
from ..providers.base import ForecastProvider, MeasurementProvider
from ..service import Settings
from ..snapshot import forecast_to_dict, measurements_to_dict
from ..store.base import Store, StoredReading, StoreError, iso_utc, measurement_key
from ..validate import validate_measurements


class IngestError(Exception):
    def __init__(self, summary: dict):
        super().__init__(f"ingest stored only part of its data: {summary['store_errors']}")
        self.summary = summary


def run_ingest(grounds: Iterable[Ground], settings: Settings, store: Store,
               measurements: MeasurementProvider, forecasts: ForecastProvider,
               now: datetime | None = None) -> dict:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    t0 = time.monotonic()
    summary: dict = {"started_at": iso_utc(now), "grounds": [], "store_errors": []}

    for g in grounds:
        row: dict = {"id": g.id}
        # ---- measured ----
        m = measurements.measurements_near(g.lat, g.lon, settings.radius_km)
        mkey = measurement_key(g.lat, g.lon, settings.radius_km)
        info = {"ok": m.status.ok, "error_code": m.status.error_code, "stations": len(m.stations),
                "values": len(m.measurements), "warnings": list(m.status.warnings)}
        try:
            if m.status.ok:
                info["stored"] = store.save_success("measurements", mkey, measurements_to_dict(m), now)
                valid = validate_measurements(m.measurements, now).stations
                info["readings_saved"] = store.put_readings(
                    [StoredReading(s.station_id, s.station_name, s.reported_at, s.pm25, s.pm10, s.source) for s in valid], now)
            else:
                store.save_failure("measurements", mkey, m.status.error_code or "error", m.status.message, now)
        except StoreError as e:
            summary["store_errors"].append({"ground": g.id, "kind": "measurements", "code": e.code, "message": e.message})
        row["measurements"] = info

        # ---- modelled ----
        f = forecasts.forecast(g.id, g.lat, g.lon)
        finfo = {"ok": f.status.ok, "error_code": f.status.error_code,
                 "hours": len(f.series.hours) if f.series else 0}
        try:
            if f.status.ok and f.series is not None:
                finfo["stored"] = store.save_success("forecast", g.id, forecast_to_dict(f), now)
            else:
                store.save_failure("forecast", g.id, f.status.error_code or "no_series", f.status.message, now)
        except StoreError as e:
            summary["store_errors"].append({"ground": g.id, "kind": "forecast", "code": e.code, "message": e.message})
        row["forecast"] = finfo
        summary["grounds"].append(row)

    summary["duration_s"] = round(time.monotonic() - t0, 2)
    summary["providers_ok"] = all(r["measurements"]["ok"] and r["forecast"]["ok"] for r in summary["grounds"])
    summary["ok"] = summary["providers_ok"] and not summary["store_errors"]
    try:
        store.record_run(summary, now)
    except StoreError as e:
        summary["store_errors"].append({"ground": None, "kind": "run", "code": e.code, "message": e.message})
    if summary["store_errors"]:
        raise IngestError(summary)
    return summary
