"""DynamoDB store: one table, on-demand billing, TTL on attribute ``ttl``.

Key design (pk / sk, both strings)::

    SNAP#measurements#<lat>,<lon>,<radius>   LATEST          latest stations + values near a ground
    SNAP#forecast#<ground_id>                LATEST          latest forecast for a ground
    STATION#<station_id>                     READING#<time>  one validated report (TTL 8 days)
    INGEST                                   RUN#<time>      ingest run summary (TTL 30 days)
    INGEST                                   LATEST          copy of the newest run summary

Every read the API makes is a GetItem or a single-partition Query; there are no scans
and no secondary indexes. Times are ISO-8601 UTC strings in one fixed format, so they
sort correctly as strings.

Writes are guarded so an older, slower ingest run can't overwrite newer data.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Callable

from .base import READING_TTL, RUN_TTL, Snapshot, SnapshotKind, StoredReading, StoreError, iso_utc

MAX_PAYLOAD_BYTES = 350_000   # DynamoDB items are capped at 400 KB
BATCH = 25                    # BatchWriteItem limit

_CODES = {
    "ResourceNotFoundException": "store_not_found",
    "AccessDeniedException": "store_access_denied",
    "UnrecognizedClientException": "store_access_denied",
    "ProvisionedThroughputExceededException": "store_throttled",
    "ThrottlingException": "store_throttled",
    "RequestLimitExceeded": "store_throttled",
}


def make_client(region: str | None = None) -> Any:
    """boto3 is imported here only: the rest of the package stays standard-library only."""
    import boto3
    from botocore.config import Config

    cfg = Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=3, read_timeout=5)
    return boto3.client("dynamodb", region_name=region, config=cfg)


def _s(v: str) -> dict:
    return {"S": v}


def _n(v: float | int) -> dict:
    return {"N": str(v)}


def _epoch(d: datetime) -> int:
    return int(d.timestamp())


class DynamoStore:
    def __init__(self, table: str, client: Any = None, sleep: Callable[[float], None] = time.sleep,
                 max_batch_attempts: int = 5):
        self.table = table
        self.client = client if client is not None else make_client()
        self.sleep = sleep
        self.max_batch_attempts = max_batch_attempts

    # ---------- plumbing ----------

    def _call(self, op: str, **kwargs: Any) -> dict:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return getattr(self.client, op)(**kwargs)
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code == "ConditionalCheckFailedException":
                raise
            raise StoreError(_CODES.get(code, "store_error"), f"DynamoDB {op} failed: {code}") from None
        except BotoCoreError as e:
            raise StoreError("store_unavailable", f"DynamoDB {op} failed: {type(e).__name__}") from None

    def _conditional(self, op: str, **kwargs: Any) -> bool:
        """Run a conditional write; False if the condition said 'keep what is there'."""
        from botocore.exceptions import ClientError

        try:
            self._call(op, **kwargs)
            return True
        except ClientError:  # only ConditionalCheckFailedException is re-raised by _call
            return False

    # ---------- snapshots ----------

    @staticmethod
    def _snap_key(kind: SnapshotKind, key: str) -> dict:
        return {"pk": _s(f"SNAP#{kind}#{key}"), "sk": _s("LATEST")}

    def save_success(self, kind: SnapshotKind, key: str, payload: dict, at: datetime) -> bool:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(body.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise StoreError("snapshot_too_large", f"{kind} snapshot for {key} is {len(body)} bytes")
        t = iso_utc(at)
        item = {**self._snap_key(kind, key), "kind": _s(kind), "key": _s(key), "payload": _s(body),
                "fetched_at": _s(t), "last_attempt_at": _s(t)}
        return self._conditional(
            "put_item", TableName=self.table, Item=item,
            ConditionExpression="attribute_not_exists(fetched_at) OR fetched_at < :t",
            ExpressionAttributeValues={":t": _s(t)},
        )

    def save_failure(self, kind: SnapshotKind, key: str, code: str, message: str, at: datetime) -> None:
        t = iso_utc(at)
        self._conditional(
            "update_item", TableName=self.table, Key=self._snap_key(kind, key),
            UpdateExpression="SET last_attempt_at = :t, last_error = :c, last_error_message = :m",
            ConditionExpression="attribute_not_exists(last_attempt_at) OR last_attempt_at < :t",
            ExpressionAttributeValues={":t": _s(t), ":c": _s(code), ":m": _s(message[:500])},
        )

    def load(self, kind: SnapshotKind, key: str) -> Snapshot | None:
        item = self._call("get_item", TableName=self.table, Key=self._snap_key(kind, key), ConsistentRead=True).get("Item")
        if not item:
            return None
        try:
            payload = json.loads(item["payload"]["S"]) if "payload" in item else None
        except ValueError:
            raise StoreError("snapshot_corrupt", f"stored {kind} snapshot for {key} is not JSON") from None
        fetched = item.get("fetched_at", {}).get("S")
        return Snapshot(kind, key, payload, datetime.fromisoformat(fetched) if fetched else None,
                        datetime.fromisoformat(item["last_attempt_at"]["S"]),
                        item.get("last_error", {}).get("S"), item.get("last_error_message", {}).get("S", ""))

    # ---------- readings ----------

    def put_readings(self, readings: list[StoredReading], at: datetime) -> int:
        ttl = _n(_epoch(at + READING_TTL))
        items: dict[tuple[str, str], dict] = {}  # one request may not contain the same key twice
        for r in readings:
            pk, sk = f"STATION#{r.station_id}", f"READING#{iso_utc(r.reported_at)}"
            item = {"pk": _s(pk), "sk": _s(sk), "station_name": _s(r.station_name), "source": _s(r.source), "ttl": ttl}
            if r.pm25 is not None:
                item["pm25"] = _n(r.pm25)
            if r.pm10 is not None:
                item["pm10"] = _n(r.pm10)
            items[(pk, sk)] = item
        puts = [{"PutRequest": {"Item": i}} for i in items.values()]
        for start in range(0, len(puts), BATCH):
            self._batch_write(puts[start:start + BATCH])
        return len(puts)

    def _batch_write(self, requests: list[dict]) -> None:
        pending = requests
        for attempt in range(self.max_batch_attempts):
            resp = self._call("batch_write_item", RequestItems={self.table: pending})
            pending = (resp.get("UnprocessedItems") or {}).get(self.table) or []
            if not pending:
                return
            if attempt < self.max_batch_attempts - 1:
                self.sleep(min(0.1 * 2 ** attempt, 2.0))
        raise StoreError("store_throttled", f"{len(pending)} readings were not written after {self.max_batch_attempts} attempts")

    def readings(self, station_id: str, since: datetime, until: datetime) -> list[StoredReading]:
        out: list[StoredReading] = []
        kwargs: dict[str, Any] = {
            "TableName": self.table,
            "KeyConditionExpression": "pk = :p AND sk BETWEEN :a AND :b",
            "ExpressionAttributeValues": {":p": _s(f"STATION#{station_id}"), ":a": _s(f"READING#{iso_utc(since)}"),
                                          ":b": _s(f"READING#{iso_utc(until)}")},
        }
        while True:
            resp = self._call("query", **kwargs)
            for i in resp.get("Items", []):
                out.append(StoredReading(
                    station_id, i["station_name"]["S"], datetime.fromisoformat(i["sk"]["S"].removeprefix("READING#")),
                    float(i["pm25"]["N"]) if "pm25" in i else None, float(i["pm10"]["N"]) if "pm10" in i else None,
                    i.get("source", {}).get("S", ""),
                ))
            if "LastEvaluatedKey" not in resp:
                return out
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # ---------- runs ----------

    def record_run(self, summary: dict, at: datetime) -> None:
        body = _s(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
        t = iso_utc(at)
        self._call("put_item", TableName=self.table, Item={"pk": _s("INGEST"), "sk": _s(f"RUN#{t}"), "summary": body, "ttl": _n(_epoch(at + RUN_TTL))})
        self._conditional(
            "put_item", TableName=self.table, Item={"pk": _s("INGEST"), "sk": _s("LATEST"), "summary": body, "at": _s(t)},
            ConditionExpression="attribute_not_exists(#at) OR #at < :t",
            ExpressionAttributeNames={"#at": "at"}, ExpressionAttributeValues={":t": _s(t)},
        )

    def latest_run(self) -> dict | None:
        item = self._call("get_item", TableName=self.table, Key={"pk": _s("INGEST"), "sk": _s("LATEST")}).get("Item")
        return json.loads(item["summary"]["S"]) if item else None
