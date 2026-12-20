"""Providers that read what the ingest job stored, instead of calling the network.

The service layer can't tell them from live providers: it validates and scores the
stored values against the request's clock, so stored readings age honestly.

What they add on top of the stored data:

* never collected   -> failure ``not_collected`` (or the error of the failed attempts)
* refresh failing   -> the last good data, plus a warning saying when it was collected
* storage broken    -> failure ``store_unavailable`` (the API then answers 503)
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from ..snapshot import SnapshotError, forecast_from_dict, measurements_from_dict
from ..store.base import Snapshot, SnapshotKind, Store, StoreError, measurement_key
from .base import ForecastResult, MeasurementsResult, ProviderStatus

FORECAST_OLD_AFTER = timedelta(hours=6)


def _age(now: datetime, then: datetime) -> str:
    h = (now - then).total_seconds() / 3600
    return f"{round(h * 60)} min" if h < 1 else f"{h:.1f} h"


class _StoredBase:
    def __init__(self, store: Store, now: datetime, source: str):
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        self.store, self.now, self.source = store, now, source

    def _load(self, kind: SnapshotKind, key: str) -> tuple[Snapshot | None, ProviderStatus | None]:
        """The snapshot, or a failure status explaining why there is no usable data."""
        try:
            snap = self.store.load(kind, key)
        except StoreError as e:
            return None, ProviderStatus.failure(self.source, "store_unavailable", e.message)
        if snap is None or snap.payload is None:
            if snap is not None and snap.last_error:
                return None, ProviderStatus.failure(
                    self.source, snap.last_error, f"No data collected yet; the last attempt failed: {snap.last_error_message}")
            return None, ProviderStatus.failure(self.source, "not_collected", "No data has been collected for this ground yet.")
        return snap, None

    def _warnings(self, snap: Snapshot, status: ProviderStatus) -> ProviderStatus:
        extra = []
        if snap.refresh_failing and snap.fetched_at is not None:
            extra.append(f"refresh failing ({snap.last_error}) since {snap.last_attempt_at.isoformat()}; "
                         f"showing data collected {_age(self.now, snap.fetched_at)} ago")
        return replace(status, warnings=tuple(status.warnings) + tuple(extra)) if extra else status


class StoredMeasurements(_StoredBase):
    def __init__(self, store: Store, now: datetime, source: str = "openaq"):
        super().__init__(store, now, source)

    def measurements_near(self, lat: float, lon: float, radius_km: float) -> MeasurementsResult:
        snap, fail = self._load("measurements", measurement_key(lat, lon, radius_km))
        if fail:
            return MeasurementsResult(fail)
        try:
            result = measurements_from_dict(snap.payload)
        except SnapshotError as e:
            return MeasurementsResult(ProviderStatus.failure(self.source, "bad_snapshot", str(e)))
        result.status = self._warnings(snap, result.status)
        return result


class StoredForecast(_StoredBase):
    def __init__(self, store: Store, now: datetime, source: str = "open-meteo"):
        super().__init__(store, now, source)

    def forecast(self, ground_id: str, lat: float, lon: float) -> ForecastResult:
        snap, fail = self._load("forecast", ground_id)
        if fail:
            return ForecastResult(fail)
        try:
            result = forecast_from_dict(snap.payload)
        except SnapshotError as e:
            return ForecastResult(ProviderStatus.failure(self.source, "bad_snapshot", str(e)))
        status = self._warnings(snap, result.status)
        if snap.fetched_at is not None and self.now - snap.fetched_at > FORECAST_OLD_AFTER and not snap.refresh_failing:
            status = replace(status, warnings=status.warnings + (f"forecast collected {_age(self.now, snap.fetched_at)} ago",))
        result.status = status
        return result
