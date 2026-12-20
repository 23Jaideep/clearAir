# Clear Air Window API

JSON over HTTPS, `GET` only. Served by one Lambda function behind a **function URL**
(`clearair.api.handler.lambda_handler`); locally by `backend/scripts/dev_server.py`, which runs
the same handler.

```
python backend/scripts/dev_server.py            # fixture data on http://localhost:8000
python backend/scripts/dev_server.py --live     # real grounds; needs OPENAQ_API_KEY for measurements
```

## Data modes

| Mode | Grounds | Measurements | Forecast | Set by |
|---|---|---|---|---|
| `fixture` (default) | made-up scenario grounds | made-up stations | made-up day shape | `CLEARAIR_DATA_MODE=fixture` |
| `live` | `config/grounds.json` | OpenAQ v3 | Open-Meteo (CAMS) | `CLEARAIR_DATA_MODE=live` |
| `stored` | `config/grounds.json` | OpenAQ v3, as last collected by the ingest job | Open-Meteo, as last collected | `CLEARAIR_DATA_MODE=stored` + `CLEARAIR_TABLE` or `CLEARAIR_STORE_FILE` |

In `stored` mode no provider is called per request. The ingest job (run on a schedule) saves
what each provider returned; each request then validates and scores that data against the
request's own clock, so a reading collected 40 minutes ago is shown as 40 minutes older and its
confidence drops to match. If the latest collection failed, the last good data is still served
and the provider `status.warnings` say so ("refresh failing (…); showing data collected 40 min
ago"). See [storage.md](storage.md).

Every response says which mode served it (`data_mode`), and fixture responses start their
`notes` with `FIXTURE DATA: ...`.

## Endpoints

### `GET /health`
```json
{"status": "ok", "version": "0.1.0", "data_mode": "fixture", "time": "2026-12-19T16:17:11+00:00"}
```
In stored mode it also has `last_ingest`: `{"at": "<run start, UTC>", "ok": true, "providers_ok": true}`,
or `null` before the first run. `ok: false` means a provider or the store failed in that run.

### `GET /grounds`
Query (fixture mode only): `scenario`.
```json
{"data_mode": "live", "grounds": [
  {"id": "iiitd", "name": "IIIT Delhi Cricket Ground", "lat": 28.54841, "lon": 77.27391,
   "ground_type": "real", "note": "Location from OpenStreetMap (way 1062914862). ..."}]}
```

### `GET /recommendation`
Query (fixture mode only): `scenario` = `hard_part` | `no_data` | `disagreeing_stations` |
`all_stale` | `provider_down`. Default from `CLEARAIR_SCENARIO`, else `hard_part`.

Top level:

| Field | Meaning |
|---|---|
| `status` | `ok` · `insufficient_data` (no ground has usable measurements) · `unavailable` (providers down; HTTP 503) |
| `data_mode`, `scenario` | how this response was produced (`scenario` only in fixture mode) |
| `last_ingest` | stored mode only: newest ingest run, as in `/health` |
| `generated_at` | UTC time the answer was computed; all ages are relative to it |
| `data_sources` | providers used, e.g. `["open-meteo", "openaq"]` |
| `timezone`, `aqi_standard` | e.g. `Asia/Kolkata`, `naqi` |
| `recommendation.headline` | one sentence for the top of the screen |
| `recommendation.ground` | the comparison: `decision`, `ground_id`, `ranking`, `reasons[]`, `assessments[]` |
| `recommendation.time` | best window at the chosen ground (or `null`), with `advice` and `verified_by_measurements` |
| `grounds[]` | per-ground detail (below) |
| `notes[]` | caveats to show: fixture warning, AQI method, uncertainty assumption, forecast model |

`recommendation.ground.decision`:

| Value | Meaning |
|---|---|
| `clear` | One ground is better even allowing for uncertainty. |
| `safer_choice` | A ground with weaker evidence looks cleaner, but not by enough to trust it. |
| `close_call` | The grounds are within each other's uncertainty; either is reasonable. |
| `only_option` | Only one ground has usable measurements (or only one is configured). |
| `insufficient_data` | No ground has usable measurements; no AQI is given. |

`recommendation.ground.assessments[]` (one per ground):
`aqi`, `category`, `dominant`, plausible range `aqi_low`–`aqi_high` (+ `category_high`),
`confidence` (0–1), `confidence_label`, `uncertainty` (the `u` used), and `evidence` (text such
as `"main station X is 16.0 km away, reading 9 h old"`). All AQI fields are `null` when
`has_data` is false.

`grounds[]`:

| Field | Meaning |
|---|---|
| `id`, `name`, `lat`, `lon`, `ground_type` (`real`/`sample`), `note` | the ground |
| `measured` | `kind: "measured"`, provider `status`, weighted `pm25`/`pm10` (µg/m³, `null` if none), `confidence`, `confidence_label`, `evidence` (numeric 0–1 evidence term), `agreement`, `stations_used` |
| `stations[]` | every station with a value: `distance_km`, `reported_at`, `age_h`, `pm25`, `pm10`, `freshness_label` (`fresh`/`delayed`/`stale`/`expired`), `proximity_label` (`on-site`/`nearby`/`distant`/`too far`), `weight`, `used`, `excluded_reason`, `provider`, `is_monitor`, `lat`, `lon` |
| `silent_stations[]` | stations nearby that returned no usable value but reported within 30 days: `distance_km`, `last_reported_at`, `age_h` |
| `silent_stations_hidden` | count of stations silent for over 30 days (often decommissioned duplicates) |
| `rejections[]` | values dropped by validation: `subject`, `pollutant`, `reason` (code), `detail` |
| `forecast` | `kind: "modelled"`, provider `status`, `model`, `note`, `hours`, `fetched_at`, and `hourly[]` (when a forecast exists): the next 36 hours, each with `time` (local ISO), `pm25`, `pm10` and `aqi`/`category` *after* calibration to this ground's measurement, `in_practice_hours`, `calibration` (1.0 = not adjusted) |
| `windows[]` | up to 5 practice windows, best first: `start`, `end` (local ISO), `label`, `aqi`, `category`, `verdict` (`Recommended`/`Caution`/`Avoid`/`Unknown`), `confidence`, `lead_h`, `calibration` |

Note: `grounds[].measured.evidence` is a number (the evidence term of the confidence model),
while `assessments[].evidence` is a sentence.

Times: `reported_at`, `fetched_at`, `generated_at` are UTC; window `start`/`end` are local time
with offset. A client should compute "last reported X ago" from `reported_at` against its own
clock, so labels keep ageing without refetching.

#### Example (fixture `hard_part`, trimmed to one ground and one window)

```json
{
  "data_mode": "fixture", "scenario": "hard_part",
  "generated_at": "2026-12-19T02:30:00+00:00", "status": "ok",
  "data_sources": ["fixture"], "timezone": "Asia/Kolkata", "aqi_standard": "naqi",
  "recommendation": {
    "headline": "Practice at Sample Ground A (station next door), 13:30-15:30 today (forecast AQI ~107, Moderate). Sample Ground A (station next door) is the safer pick.",
    "ground": {
      "decision": "safer_choice",
      "decision_meaning": "A ground with weaker evidence looks cleaner, but not by enough to trust it.",
      "ground_id": "ground-a", "ranking": ["ground-a", "ground-b"],
      "headline": "Sample Ground A (station next door) is the safer pick.",
      "reasons": [
        "Sample Ground A (station next door): AQI ~324 (Very Poor), plausible range 291-356, High confidence; main station Fixture Station 1 is 0.8 km away, reading 18 min old.",
        "Sample Ground B (far from stations): AQI ~218 (Poor), plausible range 88-350, Low confidence; main station Fixture Station 2 is 16.0 km away, reading 9 h old.",
        "Sample Ground B (far from stations) looks cleaner (AQI ~218), but its evidence is weaker (...); it could plausibly be as high as 350, no better than Sample Ground A (station next door)'s best estimate of 324."
      ],
      "assessments": [{
        "ground_id": "ground-b", "ground_name": "Sample Ground B (far from stations)", "has_data": true,
        "aqi": 218, "category": "Poor", "dominant": "pm25", "aqi_low": 88, "aqi_high": 350,
        "category_high": "Very Poor", "confidence": 0.071, "confidence_label": "Low", "uncertainty": 0.94,
        "evidence": "main station Fixture Station 2 is 16.0 km away, reading 9 h old"
      }]
    },
    "time": {
      "ground_id": "ground-a", "label": "13:30-15:30 today", "verified_by_measurements": true,
      "advice": "Air is expected to be moderate: keep intense drills short and watch players with asthma.",
      "start": "2026-12-19T13:30:00+05:30", "end": "2026-12-19T15:30:00+05:30",
      "aqi": 107, "category": "Moderate", "dominant": "pm10", "verdict": "Caution",
      "confidence": 0.925, "confidence_label": "High", "lead_h": 5.5, "calibration": 0.714
    }
  },
  "grounds": [{
    "id": "ground-b", "name": "Sample Ground B (far from stations)", "lat": 28.5, "lon": 77.406999,
    "ground_type": "sample", "note": "Fixture: made-up location ~30 km from Ground A; nearest station 16 km away.",
    "measured": {
      "kind": "measured",
      "status": {"source": "fixture", "ok": true, "error_code": null, "message": "", "warnings": []},
      "pm25": 95.0, "pm10": 170.0, "confidence": 0.071, "confidence_label": "Low",
      "evidence": 0.084, "agreement": 0.85, "stations_used": 1
    },
    "stations": [{
      "station_id": "fx-2", "station_name": "Fixture Station 2", "distance_km": 16.0,
      "reported_at": "2026-12-18T17:30:00+00:00", "age_h": 9.0, "pm25": 95, "pm10": 170,
      "freshness": 0.3, "freshness_label": "stale", "proximity": 0.28, "proximity_label": "distant",
      "completeness": 1.0, "weight": 0.084, "used": true, "excluded_reason": null,
      "provider": "Fixture", "is_monitor": true, "lat": 28.5, "lon": 77.570732
    }],
    "silent_stations": [], "silent_stations_hidden": 0, "rejections": [],
    "forecast": {
      "status": {"source": "fixture", "ok": true, "error_code": null, "message": "", "warnings": []},
      "kind": "modelled", "note": "Fixture forecast: made-up winter-smog day shape, identical for every ground.",
      "model": "Fixture diurnal profile", "hours": 49, "fetched_at": "2026-12-19T02:30:00+00:00"
    },
    "windows": [{
      "start": "2026-12-19T13:30:00+05:30", "end": "2026-12-19T15:30:00+05:30", "aqi": 184,
      "category": "Moderate", "dominant": "pm25", "verdict": "Caution", "confidence": 0.535,
      "confidence_label": "Medium", "lead_h": 5.5, "calibration": 1.0, "label": "13:30-15:30 today"
    }]
  }],
  "notes": [
    "FIXTURE DATA: grounds, stations and values in this response are made up for testing and demos.",
    "Indicative India NAQI from latest hourly PM values (official NAQI uses 24-h averages).",
    "Plausible ranges assume an error of about ±15% for a perfect on-site station, growing to 'half to double' as confidence falls to zero. This is a stated assumption, not a measured error model.",
    "Fixture forecast: made-up winter-smog day shape, identical for every ground."
  ]
}
```

### `GET /history`
Stored mode only. When one station reported over a recent window, and where it went quiet.

Query: `station` (a `station_id` from `/recommendation`, required), `hours` (1–168, default 24).
```json
{"station_id": "6358", "station_name": "CRRI Mathura Road, Delhi - IMD",
 "since": "2026-12-18T16:00:00+00:00", "until": "2026-12-19T16:00:00+00:00",
 "last_reported_at": "2026-12-19T15:00:00+00:00",
 "readings": [{"reported_at": "2026-12-19T09:00:00+00:00", "pm25": 136.0, "pm10": 202.0}],
 "gaps": [{"from": "2026-12-19T09:00:00+00:00", "to": "2026-12-19T15:00:00+00:00", "hours": 6.0}],
 "note": "A gap is more than 2 h without a report inside the window. ..."}
```
A gap with `"to": null` means the station is silent now. Readings are sampled each time the
ingest job runs, so the history is only as fine-grained as the schedule. An unknown station
returns an empty `readings` list, not an error. Times are UTC.

## Errors

All errors: `{"error": {"code": "...", "message": "..."}}`.

| HTTP | `code` | When |
|---|---|---|
| 400 | `unknown_scenario` | `scenario` is not a known fixture scenario |
| 400 | `scenario_not_allowed` | `scenario` sent while serving live or stored data |
| 400 | `history_unavailable` | `/history` outside stored mode |
| 400 | `bad_request` | `/history` without `station`, or `hours` outside 1–168 |
| 404 | `not_found` | unknown path |
| 405 | `method_not_allowed` | anything but `GET`/`HEAD`/`OPTIONS` (`Allow` header set) |
| 500 | `config_error` | bad `CLEARAIR_DATA_MODE`, invalid `grounds.json` (message lists the problems), or stored mode with no store configured |
| 500 | `internal_error` | unexpected failure; details are logged, never returned |
| 503 | `store_unavailable` | `/history` could not read the store |
| 503 | `providers_unavailable` | every provider failed; the full body is still returned (with `status: "unavailable"`) plus `error`, and `Retry-After: 300` |

A single provider failing is **not** an HTTP error: the response is 200 with that provider's
`status.ok: false` and `error_code` (`unavailable`, `auth`, `rate_limited`, `http_error`,
`bad_response`, `missing_api_key`; in stored mode also `not_collected`, `store_unavailable`,
`bad_snapshot`), and the comparison explains it.

## Headers and CORS

`Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`.
CORS headers are added only when `CORS_ALLOW_ORIGIN` is set (the dev server sets `*`). On AWS,
configure CORS on the function URL instead, so headers are not sent twice. `OPTIONS` returns 204.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `CLEARAIR_DATA_MODE` | `fixture` | `fixture`, `live` or `stored` |
| `CLEARAIR_SCENARIO` | `hard_part` | default fixture scenario |
| `CLEARAIR_CONFIG` | `config/grounds.json` | grounds file for live and stored mode, and for the ingest job |
| `CLEARAIR_TABLE` | – | DynamoDB table for stored mode and the ingest job |
| `CLEARAIR_STORE_FILE` | – | local JSON store instead of DynamoDB (development) |
| `OPENAQ_API_KEY` | – | OpenAQ key for live measurements |
| `CORS_ALLOW_ORIGIN` | – | set for local development only |
