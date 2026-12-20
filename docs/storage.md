# Storage and ingest

How air-quality data is collected on a schedule and served from DynamoDB.

## Flow

```
EventBridge schedule (every 15 min)
  -> ingest Lambda (clearair.ingest.handler)
       for each ground in grounds.json:
         OpenAQ   measurements near the ground -> snapshot + validated readings
         Open-Meteo forecast for the ground    -> snapshot
       run summary                             -> INGEST record
  -> DynamoDB table

Frontend -> API Lambda (CLEARAIR_DATA_MODE=stored)
  -> reads snapshots, re-validates and scores them against the request time
```

The API stores what the providers *returned*, not the finished recommendation. Ages,
freshness labels and confidence are therefore always computed for the moment of the
request: data collected 40 minutes ago is shown as 40 minutes older, and it loses
confidence the way any older reading does. Nothing is presented as fresher than it is.

Calls per run for 2 grounds: about 2 OpenAQ searches plus up to 20 station lookups, and 2
Open-Meteo requests. At one run every 15 minutes that is roughly 90 OpenAQ calls an hour,
well inside the free tier (2,000 an hour), and API requests never call OpenAQ at all.

## Failure rules

| What fails | What happens |
|---|---|
| A provider, during ingest | The failure is recorded on the snapshot (`last_error`, `last_attempt_at`). The last good payload is **kept** and keeps being served, with a warning in the provider `status.warnings`. The run is logged as not ok and is not retried; the next scheduled run tries again. |
| A provider, before any success | The API reports that provider's error code (e.g. `rate_limited`) instead of data. |
| No ingest has run yet | Provider status `not_collected`. |
| DynamoDB, during ingest | Every ground is still attempted, then the run raises, so Lambda's async retry gets another chance to save the data. |
| DynamoDB, during a request | Provider status `store_unavailable`; if every source is unreadable the API answers 503. |
| A slow run finishing after a newer one | Conditional writes keep the newer data (`fetched_at` / `last_attempt_at` must increase). |

## Table

One table, on-demand capacity, keys `pk` (string) and `sk` (string), TTL on attribute `ttl`.
No secondary indexes. Every request is a `GetItem` or a single-partition `Query`.

| pk | sk | Attributes | Kept |
|---|---|---|---|
| `SNAP#measurements#<lat>,<lon>,<radius_km>` | `LATEST` | `payload` (JSON of the provider result), `fetched_at`, `last_attempt_at`, `last_error`, `last_error_message` | until replaced |
| `SNAP#forecast#<ground_id>` | `LATEST` | same | until replaced |
| `STATION#<station_id>` | `READING#<reported_at>` | `station_name`, `pm25`, `pm10`, `source` | 8 days (TTL) |
| `INGEST` | `RUN#<started_at>` | `summary` (JSON) | 30 days (TTL) |
| `INGEST` | `LATEST` | `summary`, `at` | until replaced |

Times are ISO-8601 UTC strings in one fixed format (`2026-12-19T02:30:00+00:00`), so string
order is time order; `READING#` range queries depend on that.

Snapshot payloads carry `"v": 1`. A payload with another version is reported as
`bad_snapshot`, never guessed at. Payloads over 350 KB are refused (DynamoDB's item limit is
400 KB); 100 stations near a ground come to about 40 KB.

Station readings come only from values that passed validation. A station with the same
report time in two runs is written once.

## IAM the functions need (Phase 7)

| Function | Actions | Resource |
|---|---|---|
| ingest | `dynamodb:PutItem`, `UpdateItem`, `BatchWriteItem`, `GetItem` | the table |
| API | `dynamodb:GetItem`, `Query` | the table |

## Running it locally

```
cd backend
python scripts/ingest_once.py            # real providers -> backend/.data/store.json (set OPENAQ_API_KEY)
python scripts/ingest_once.py --every 15 # keep collecting
python scripts/dev_server.py --stored    # serve it on :8000
```

`backend/.data/` is git-ignored. Tests use the same code with an in-memory store and
botocore's `Stubber` for DynamoDB. They need no AWS account and make no network calls.
