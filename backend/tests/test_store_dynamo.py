"""DynamoStore against botocore's Stubber: exact requests checked, no network, no AWS account."""
import json
from datetime import datetime, timedelta, timezone

import pytest

boto3 = pytest.importorskip("boto3")
from botocore.stub import ANY, Stubber  # noqa: E402

from clearair.store import StoredReading, StoreError  # noqa: E402
from clearair.store.dynamo import DynamoStore  # noqa: E402

T0 = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)
TS = "2026-12-19T02:30:00+00:00"
TABLE = "clearair-test"


@pytest.fixture
def stubbed():
    client = boto3.client("dynamodb", region_name="us-east-1",
                          aws_access_key_id="testing", aws_secret_access_key="testing")
    sleeps = []
    store = DynamoStore(TABLE, client=client, sleep=sleeps.append, max_batch_attempts=3)
    with Stubber(client) as stub:
        yield store, stub, sleeps
        stub.assert_no_pending_responses()


SNAP_KEY = {"pk": {"S": "SNAP#forecast#g1"}, "sk": {"S": "LATEST"}}


def test_save_success_is_a_guarded_put(stubbed):
    store, stub, _ = stubbed
    stub.add_response("put_item", {}, {
        "TableName": TABLE,
        "Item": {**SNAP_KEY, "kind": {"S": "forecast"}, "key": {"S": "g1"}, "payload": {"S": '{"a":1}'},
                 "fetched_at": {"S": TS}, "last_attempt_at": {"S": TS}},
        "ConditionExpression": "attribute_not_exists(fetched_at) OR fetched_at < :t",
        "ExpressionAttributeValues": {":t": {"S": TS}},
    })
    assert store.save_success("forecast", "g1", {"a": 1}, T0) is True


def test_save_success_keeps_newer_data(stubbed):
    store, stub, _ = stubbed
    stub.add_client_error("put_item", service_error_code="ConditionalCheckFailedException")
    assert store.save_success("forecast", "g1", {"a": 1}, T0) is False


def test_oversized_payload_is_refused_before_any_call(stubbed):
    store, _, _ = stubbed
    with pytest.raises(StoreError) as e:
        store.save_success("forecast", "g1", {"x": "y" * 400_000}, T0)
    assert e.value.code == "snapshot_too_large"


def test_save_failure_updates_only_attempt_fields(stubbed):
    store, stub, _ = stubbed
    stub.add_response("update_item", {}, {
        "TableName": TABLE, "Key": SNAP_KEY,
        "UpdateExpression": "SET last_attempt_at = :t, last_error = :c, last_error_message = :m",
        "ConditionExpression": "attribute_not_exists(last_attempt_at) OR last_attempt_at < :t",
        "ExpressionAttributeValues": {":t": {"S": TS}, ":c": {"S": "rate_limited"}, ":m": {"S": "slow down"}},
    })
    store.save_failure("forecast", "g1", "rate_limited", "slow down", T0)


def test_load_parses_item(stubbed):
    store, stub, _ = stubbed
    stub.add_response("get_item", {"Item": {
        **SNAP_KEY, "payload": {"S": '{"a":1}'}, "fetched_at": {"S": TS},
        "last_attempt_at": {"S": "2026-12-19T02:45:00+00:00"}, "last_error": {"S": "unavailable"},
        "last_error_message": {"S": "down"},
    }}, {"TableName": TABLE, "Key": SNAP_KEY, "ConsistentRead": True})
    snap = store.load("forecast", "g1")
    assert snap.payload == {"a": 1} and snap.fetched_at == T0
    assert snap.last_attempt_at == T0 + timedelta(minutes=15)
    assert snap.last_error == "unavailable" and snap.last_error_message == "down"


def test_load_failure_only_item_and_missing_item(stubbed):
    store, stub, _ = stubbed
    stub.add_response("get_item", {"Item": {**SNAP_KEY, "last_attempt_at": {"S": TS}, "last_error": {"S": "auth"}}})
    snap = store.load("forecast", "g1")
    assert snap.payload is None and snap.fetched_at is None and snap.last_error == "auth"
    stub.add_response("get_item", {})
    assert store.load("forecast", "g1") is None


def test_corrupt_payload_is_a_store_error(stubbed):
    store, stub, _ = stubbed
    stub.add_response("get_item", {"Item": {**SNAP_KEY, "payload": {"S": "{nope"}, "last_attempt_at": {"S": TS}}})
    with pytest.raises(StoreError) as e:
        store.load("forecast", "g1")
    assert e.value.code == "snapshot_corrupt"


@pytest.mark.parametrize("aws_code,ours", [
    ("ResourceNotFoundException", "store_not_found"),
    ("AccessDeniedException", "store_access_denied"),
    ("ProvisionedThroughputExceededException", "store_throttled"),
    ("InternalServerError", "store_error"),
])
def test_client_errors_become_store_errors(stubbed, aws_code, ours):
    store, stub, _ = stubbed
    stub.add_client_error("get_item", service_error_code=aws_code)
    with pytest.raises(StoreError) as e:
        store.load("forecast", "g1")
    assert e.value.code == ours


def _readings(n, station="st"):
    return [StoredReading(station, "Stn", T0 - timedelta(hours=i), 100.0 + i, None if i % 2 else 180.0, "openaq")
            for i in range(n)]


def test_put_readings_batches_by_25_and_drops_duplicate_keys(stubbed):
    store, stub, _ = stubbed
    rs = _readings(30)
    stub.add_response("batch_write_item", {}, {"RequestItems": {TABLE: ANY}})
    stub.add_response("batch_write_item", {}, {"RequestItems": {TABLE: ANY}})
    assert store.put_readings(rs + rs[:3], T0) == 30


def test_put_readings_item_shape(stubbed):
    store, stub, _ = stubbed
    ttl = str(int((T0 + timedelta(days=8)).timestamp()))
    stub.add_response("batch_write_item", {}, {"RequestItems": {TABLE: [
        {"PutRequest": {"Item": {"pk": {"S": "STATION#st"}, "sk": {"S": f"READING#{TS}"}, "station_name": {"S": "Stn"},
                                 "source": {"S": "openaq"}, "ttl": {"N": ttl}, "pm25": {"N": "100.0"}, "pm10": {"N": "180.0"}}}},
        {"PutRequest": {"Item": {"pk": {"S": "STATION#st"}, "sk": {"S": "READING#2026-12-19T01:30:00+00:00"},
                                 "station_name": {"S": "Stn"}, "source": {"S": "openaq"}, "ttl": {"N": ttl},
                                 "pm25": {"N": "101.0"}}}},
    ]}})
    store.put_readings(_readings(2), T0)


def test_unprocessed_items_are_retried_with_backoff(stubbed):
    store, stub, sleeps = stubbed
    rs = _readings(2)
    left = {TABLE: [{"PutRequest": {"Item": {"pk": {"S": "STATION#st"}, "sk": {"S": "READING#x"}}}}]}
    stub.add_response("batch_write_item", {"UnprocessedItems": left})
    stub.add_response("batch_write_item", {}, {"RequestItems": left})
    store.put_readings(rs, T0)
    assert sleeps == [0.1]


def test_unprocessed_items_give_up_eventually(stubbed):
    store, stub, sleeps = stubbed
    left = {TABLE: [{"PutRequest": {"Item": {"pk": {"S": "STATION#st"}, "sk": {"S": "READING#x"}}}}]}
    for _ in range(3):
        stub.add_response("batch_write_item", {"UnprocessedItems": left})
    with pytest.raises(StoreError) as e:
        store.put_readings(_readings(1), T0)
    assert e.value.code == "store_throttled" and sleeps == [0.1, 0.2]


def test_readings_query_follows_pages(stubbed):
    store, stub, _ = stubbed
    item = lambda t, v: {"pk": {"S": "STATION#st"}, "sk": {"S": f"READING#{t}"}, "station_name": {"S": "Stn"},
                         "pm25": {"N": str(v)}, "source": {"S": "openaq"}}
    expected = {
        "TableName": TABLE, "KeyConditionExpression": "pk = :p AND sk BETWEEN :a AND :b",
        "ExpressionAttributeValues": {":p": {"S": "STATION#st"}, ":a": {"S": "READING#2026-12-18T02:30:00+00:00"},
                                      ":b": {"S": f"READING#{TS}"}},
    }
    stub.add_response("query", {"Items": [item("2026-12-19T00:30:00+00:00", 90)],
                                "LastEvaluatedKey": {"pk": {"S": "STATION#st"}, "sk": {"S": "READING#2026-12-19T00:30:00+00:00"}}},
                      expected)
    stub.add_response("query", {"Items": [item("2026-12-19T01:30:00+00:00", 95)]},
                      {**expected, "ExclusiveStartKey": {"pk": {"S": "STATION#st"}, "sk": {"S": "READING#2026-12-19T00:30:00+00:00"}}})
    got = store.readings("st", T0 - timedelta(days=1), T0)
    assert [(r.reported_at.hour, r.pm25, r.pm10) for r in got] == [(0, 90.0, None), (1, 95.0, None)]


def test_runs(stubbed):
    store, stub, _ = stubbed
    summary = {"ok": True, "started_at": TS}
    body = json.dumps(summary, separators=(",", ":"))
    stub.add_response("put_item", {}, {"TableName": TABLE, "Item": {
        "pk": {"S": "INGEST"}, "sk": {"S": f"RUN#{TS}"}, "summary": {"S": body},
        "ttl": {"N": str(int((T0 + timedelta(days=30)).timestamp()))}}})
    stub.add_response("put_item", {}, {"TableName": TABLE, "Item": {
        "pk": {"S": "INGEST"}, "sk": {"S": "LATEST"}, "summary": {"S": body}, "at": {"S": TS}},
        "ConditionExpression": "attribute_not_exists(#at) OR #at < :t",
        "ExpressionAttributeNames": {"#at": "at"}, "ExpressionAttributeValues": {":t": {"S": TS}}})
    store.record_run(summary, T0)
    stub.add_response("get_item", {"Item": {"pk": {"S": "INGEST"}, "sk": {"S": "LATEST"}, "summary": {"S": body}}},
                      {"TableName": TABLE, "Key": {"pk": {"S": "INGEST"}, "sk": {"S": "LATEST"}}})
    assert store.latest_run() == summary
    stub.add_response("get_item", {})
    assert store.latest_run() is None
