"""Storage interface shared by the local store (dev/tests) and DynamoDB.

Three kinds of record:

* **Snapshot**: the latest provider result for one lookup, e.g. measurements near a
  ground or the forecast for a ground. A *failed* fetch never replaces good data:
  it only records when the attempt was and what went wrong, so the API can keep
  serving the last good data (ageing honestly) and say that refreshing failed.
* **Reading**: one station's validated values at one report time, kept for a week,
  so we can show when each station reported and where it went quiet.
* **Run**: a summary of each ingest run, for health checks.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal, Protocol

SnapshotKind = Literal["measurements", "forecast"]

READING_TTL = timedelta(days=8)
RUN_TTL = timedelta(days=30)


class StoreError(Exception):
    """Storage failed (unreachable, throttled, misconfigured). ``code`` is short and safe to show."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def iso_utc(d: datetime) -> str:
    """One fixed timestamp format, so stored strings sort in time order."""
    if d.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def measurement_key(lat: float, lon: float, radius_km: float) -> str:
    """Key for 'measurements near this point': same point and radius, same snapshot."""
    return f"{lat:.5f},{lon:.5f},{radius_km:g}"


@dataclass(frozen=True)
class Snapshot:
    kind: SnapshotKind
    key: str
    payload: dict | None             # None: never fetched successfully
    fetched_at: datetime | None      # when the payload was fetched
    last_attempt_at: datetime        # latest attempt, successful or not
    last_error: str | None = None    # error code of the latest attempt, None if it succeeded
    last_error_message: str = ""

    @property
    def refresh_failing(self) -> bool:
        return self.last_error is not None


@dataclass(frozen=True)
class StoredReading:
    station_id: str
    station_name: str
    reported_at: datetime
    pm25: float | None
    pm10: float | None
    source: str


class Store(Protocol):
    def save_success(self, kind: SnapshotKind, key: str, payload: dict, at: datetime) -> bool:
        """Store a fresh payload. Returns False if a newer one is already stored (it is kept)."""

    def save_failure(self, kind: SnapshotKind, key: str, code: str, message: str, at: datetime) -> None:
        """Record a failed attempt without touching the stored payload."""

    def load(self, kind: SnapshotKind, key: str) -> Snapshot | None: ...

    def put_readings(self, readings: list[StoredReading], at: datetime) -> int:
        """Store station readings (idempotent per station and report time). Returns how many were written."""

    def readings(self, station_id: str, since: datetime, until: datetime) -> list[StoredReading]:
        """Readings with since <= reported_at <= until, oldest first."""

    def record_run(self, summary: dict, at: datetime) -> None: ...

    def latest_run(self) -> dict | None: ...
