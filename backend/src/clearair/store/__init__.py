"""Storage for ingested provider data. See base.py for the record types."""
from __future__ import annotations

import os

from .base import Snapshot, SnapshotKind, Store, StoredReading, StoreError, iso_utc, measurement_key
from .local import LocalStore

__all__ = ["LocalStore", "Snapshot", "SnapshotKind", "Store", "StoreError", "StoredReading", "iso_utc",
           "measurement_key", "store_from_env"]


def store_from_env() -> Store:
    """CLEARAIR_TABLE selects DynamoDB (on AWS); CLEARAIR_STORE_FILE a local JSON file (development)."""
    table = os.environ.get("CLEARAIR_TABLE")
    if table:
        from .dynamo import DynamoStore
        return DynamoStore(table)
    path = os.environ.get("CLEARAIR_STORE_FILE")
    if path:
        return LocalStore(path)
    raise StoreError("store_not_configured", "Set CLEARAIR_TABLE (DynamoDB) or CLEARAIR_STORE_FILE (local file).")
