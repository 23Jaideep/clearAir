"""In-memory store, optionally saved to one JSON file (local development and tests).

Same behaviour as the DynamoDB store; it is not meant for concurrent writers.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path

from .base import Snapshot, SnapshotKind, StoredReading, StoreError, iso_utc


class LocalStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._snaps: dict[str, dict] = {}
        self._readings: dict[str, dict[str, dict]] = {}
        self._runs: list[dict] = []
        self._reload()

    # ---------- persistence ----------

    def _reload(self) -> None:
        """Pick up writes from another process (e.g. ingest_once.py while dev_server runs)."""
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._snaps, self._readings, self._runs = data["snapshots"], data["readings"], data["runs"]
            except (OSError, ValueError, KeyError) as e:
                raise StoreError("store_unreadable", f"Can't read {self.path}: {e}") from None

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps({"snapshots": self._snaps, "readings": self._readings, "runs": self._runs},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)  # atomic: readers never see half a file

    # ---------- snapshots ----------

    def save_success(self, kind: SnapshotKind, key: str, payload: dict, at: datetime) -> bool:
        with self._lock:
            self._reload()
            k = f"{kind}#{key}"
            cur = self._snaps.get(k)
            if cur and cur.get("fetched_at") and cur["fetched_at"] >= iso_utc(at):
                return False
            self._snaps[k] = {"payload": payload, "fetched_at": iso_utc(at), "last_attempt_at": iso_utc(at),
                              "last_error": None, "last_error_message": ""}
            self._save()
            return True

    def save_failure(self, kind: SnapshotKind, key: str, code: str, message: str, at: datetime) -> None:
        with self._lock:
            self._reload()
            k = f"{kind}#{key}"
            cur = self._snaps.get(k) or {"payload": None, "fetched_at": None}
            if cur.get("last_attempt_at") and cur["last_attempt_at"] >= iso_utc(at):
                return  # a newer attempt is already recorded
            cur.update({"last_attempt_at": iso_utc(at), "last_error": code, "last_error_message": message})
            self._snaps[k] = cur
            self._save()

    def load(self, kind: SnapshotKind, key: str) -> Snapshot | None:
        with self._lock:
            self._reload()
            cur = self._snaps.get(f"{kind}#{key}")
        if cur is None:
            return None
        return Snapshot(kind, key, cur.get("payload"),
                        datetime.fromisoformat(cur["fetched_at"]) if cur.get("fetched_at") else None,
                        datetime.fromisoformat(cur["last_attempt_at"]), cur.get("last_error"), cur.get("last_error_message", ""))

    # ---------- readings ----------

    def put_readings(self, readings: list[StoredReading], at: datetime) -> int:
        with self._lock:
            self._reload()
            for r in readings:
                self._readings.setdefault(r.station_id, {})[iso_utc(r.reported_at)] = {
                    "station_name": r.station_name, "pm25": r.pm25, "pm10": r.pm10, "source": r.source}
            self._save()
        return len({(r.station_id, iso_utc(r.reported_at)) for r in readings})

    def readings(self, station_id: str, since: datetime, until: datetime) -> list[StoredReading]:
        with self._lock:
            self._reload()
            rows = dict(self._readings.get(station_id, {}))
        lo, hi = iso_utc(since), iso_utc(until)
        return [StoredReading(station_id, v["station_name"], datetime.fromisoformat(t), v["pm25"], v["pm10"], v["source"])
                for t, v in sorted(rows.items()) if lo <= t <= hi]

    # ---------- runs ----------

    def record_run(self, summary: dict, at: datetime) -> None:
        with self._lock:
            self._reload()
            self._runs = (self._runs + [{"at": iso_utc(at), "summary": summary}])[-50:]
            self._save()

    def latest_run(self) -> dict | None:
        with self._lock:
            self._reload()
            return self._runs[-1]["summary"] if self._runs else None
