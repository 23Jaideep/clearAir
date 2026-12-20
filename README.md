# Clear Air Window

**Live site:** https://main.d35k9lp5t8p0gl.amplifyapp.com

Helps a campus cricket captain pick a practice **ground and time** during winter smog. It compares
nearby air-quality station readings, shows when each station last reported, and is explicit about
how much to trust each comparison.

## The hard part, and how it is solved

One ground may have a monitoring station next door; another only a distant reading from hours ago.
Comparing their AQI numbers directly would be unfair, so every ground gets:

- **A confidence**: each station's reading is weighted by **freshness** (how long ago it reported),
  **proximity** (how far away it is) and **completeness**, then by how well the stations **agree**.
- **A plausible AQI range** that widens as confidence falls (about ±15% for a perfect on-site
  station, up to "half to double" with no confidence).
- **A decision that won't be fooled by weak evidence**: a ground that merely *looks* cleaner on
  distant or old readings only wins if even its pessimistic AQI beats the better-evidenced ground.
  Outcomes: `clear`, `safer_choice`, `close_call`, `only_option`, `insufficient_data`.
- **When**: the best practice window from the hourly forecast at the chosen ground, calibrated by
  its measured air. Forecasts are always labelled as modelled, never as measurements.

Real example on the live site (Delhi worked example): IIIT Delhi Cricket Ground has a station
0.3 km away; a cricket pitch near the Badarpur border only has stations 3.6 km and more away. The
pitch *looks* cleaner (AQI ~245 vs ~335), but its range (119-333) is wide, so the app calls it a
**close call** instead of crowning it.

## How to use it

1. Open the site and choose **where your team plays**: search a place in India or use your location.
2. The app finds the real cricket grounds near it (OpenStreetMap) and compares the nearest four with
   live station readings (OpenAQ) and the forecast (Open-Meteo): recommendation, confidence and range
   per ground, every station's distance and last report, and the best time.
3. Or open the **worked example**: three real Delhi grounds, collected every 15 minutes, with
   per-station history.

Only real data is shown. Made-up scenarios exist only in the tests and for local development.

## AWS architecture

| Service | Role |
|---|---|
| **EventBridge** | runs the ingest Lambda every 15 minutes |
| **Lambda** | ingest: fetches OpenAQ + Open-Meteo for the configured grounds and stores snapshots; API (function URL): `/recommendation`, `/history`, `/nearby`, `/finder`, `/places` |
| **DynamoDB** | single table: raw snapshots, validated station readings (8-day TTL, for history), run summaries |
| **Amplify** | hosts the React/Vite website |

Also: SSM Parameter Store (grounds list, API keys as SecureStrings), CloudWatch logs and an
ingest-failure alarm. Infrastructure is one SAM template: [infra/template.yaml](infra/template.yaml).

## Status

Built, tested (backend 482 tests, frontend 66) and deployed.

| Part | State |
|---|---|
| Comparison engine (confidence, ranges, decisions, time windows) | done |
| Providers: OpenAQ (stations), Open-Meteo (forecast), Geoapify (grounds and places) | done |
| Scheduled ingest + DynamoDB storage + station history | done, live |
| Compare the grounds near any place in India (`/nearby`) | done, live |
| Ground finder for a time window today (`/finder`) | done, live |
| Website on Amplify | done, live |

## How we built it

We built most of the system on 19 December: the data sources, the confidence
model, the comparison engine, the AWS stack and the first version of the
website. We created this repo and started committing on 20 December, so the
first commit contains the work from the 19th. The later commits show what we
added on the final day: station history, the Ground Finder, the switch to real
data only, and the search for grounds near any place in India.

## Layout

```
backend/
  src/clearair/
    aqi.py         AQI sub-indices (India NAQI, US EPA)
    confidence.py  freshness x proximity x completeness weighting, ground confidence
    recommend.py   practice-window ranking for one ground
    geo.py         great-circle distance
    models.py      normalized input types (measured vs modelled data kept separate)
    validate.py    turns raw provider data into trusted readings, or rejects with a reason
    config.py      loads and checks grounds config
    siting.py      suggests *sample* ground locations from real station positions
    compare.py     compares grounds with uneven evidence (plausible AQI ranges) and explains why
    service.py     build_recommendation(): providers -> validation -> confidence -> windows -> compare
    nearby.py      /nearby: real grounds near a point, compared live with the same method
    api/handler.py Lambda function URL handler: /health, /grounds, /recommendation, /history
    snapshot.py    provider results <-> JSON, for storage
    store/         LocalStore (JSON file, dev/tests) and DynamoStore (single table); see docs/storage.md
    ingest/        scheduled job: fetch every ground, store snapshots + station history
    runtime.py     settings source: local files/env, or SSM Parameter Store on AWS
    providers/
      base.py      provider interfaces; failures are returned as a status, never raised
      http.py      stdlib JSON-over-HTTP with timeouts and limited retries
      fixtures.py  made-up, labelled scenarios: hard_part, no_data, disagreeing_stations, all_stale, provider_down
      openaq.py    measured station data (OpenAQ v3, needs OPENAQ_API_KEY)
      openmeteo.py modelled CAMS forecast (Open-Meteo, no key)
      stored.py    serves what the ingest job saved, re-scored against the request's clock
  scripts/
    probe_providers.py   opt-in live check: near / forecast / suggest
    recommend.py         full recommendation: --scenario <name> (offline) or --live (real grounds)
    dev_server.py        local HTTP server running the real handler (port 8000)
    export_demo.py       records each fixture scenario's API response into frontend/src/test-data/ (tests only)
    ingest_once.py       run the ingest job locally (or --every 15 to keep collecting)
  tests/           (tests/providers/data holds saved API responses; tests never use the network)
frontend/          React + TypeScript (Vite) dashboard
  src/App.tsx      loads from the API, refreshes every 5 min, keeps ages ticking
  src/components/  recommendation, comparison range plot, hourly forecast, ground cards with station meters,
                   station history (stored data only)
  src/test-data/   recorded fixture responses (made up), used only by the tests
infra/
  template.yaml    SAM: EventBridge schedule, 2 Lambdas, function URL, DynamoDB, Amplify, IAM, logs
  samconfig.toml   sam build/deploy defaults (stack "clearair", us-east-1, asks before applying)
docs/
  api.md           API reference (endpoints, response fields, errors)
  storage.md       ingest flow, failure rules, DynamoDB table design
  deploy.md        Phase 8 runbook: permissions, steps, cost, teardown
config/
  grounds.example.json   template; copy to grounds.json (git-ignored)
```

## Running the tests

Requires Python 3.12+.

```
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

## Live data check (optional, uses the network)

```
cd backend
python scripts/probe_providers.py forecast --lat 28.6139 --lon 77.2090   # no key needed
set OPENAQ_API_KEY=...        # PowerShell: $env:OPENAQ_API_KEY = "..."
python scripts/probe_providers.py near    --lat 28.6139 --lon 77.2090
python scripts/probe_providers.py suggest --lat 28.6139 --lon 77.2090   # sample ground suggestions
```

Data credits: forecasts from Open-Meteo.com (CC BY 4.0), based on Copernicus CAMS.
Station data from OpenAQ (each station's original provider, e.g. CPCB, is shown per station).
Ground locations from OpenStreetMap, © OpenStreetMap contributors (ODbL).

## Grounds

`config/grounds.json` (git-ignored; template in `config/grounds.example.json`) holds two real
campus cricket grounds in south-east Delhi, ~4.5 km apart:

| id | Ground | OSM way | Nearest station when chosen |
|---|---|---|---|
| `iiitd` | IIIT Delhi Cricket Ground | 1062914862 | CRRI Mathura Road (IMD), 0.3 km |
| `hamdard` | Jamia Hamdard Cricket Field | 1409663980 | Dr. Karni Singh Shooting Range (DPCC), 2.3 km |

Chosen because they are the only campus grounds tagged `sport=cricket` in OpenStreetMap's Delhi
data, are close enough to be real alternatives for one captain, and differ in how close their
nearest station is. The extreme "only a distant, hours-old reading" case is shown with the
`hard_part` fixture scenario.

## Local API

```
cd backend
python scripts/dev_server.py          # fixture data: http://localhost:8000/recommendation?scenario=hard_part
python scripts/dev_server.py --live   # real grounds (set OPENAQ_API_KEY first)

python scripts/ingest_once.py         # collect real data into backend/.data/store.json (OPENAQ_API_KEY)
python scripts/dev_server.py --stored # serve the collected data, as the deployed API will
```

See [docs/api.md](docs/api.md).

## Frontend

Requires Node 20+.

```
cd frontend
npm install
npm run dev        # http://localhost:5173 (talks to the local API on :8000; set VITE_API_URL to change)
npm test           # component and formatting tests
npm run build      # type-check and production build into frontend/dist
```

URL option: `?scenario=<name>` picks a fixture scenario when a local development API serves
fixture data; the deployed API serves only real data and refuses it. There is no offline demo:
the website only ever shows real data. Every chart has a "Show as table" view; light and dark themes follow
the system and can be toggled.

**Station history.** When the API serves stored data (the deployed site, or `dev_server.py --stored`
locally), each station row has "Show history": that station's stored reports over 24 h, 3 days or
7 days, for PM2.5 or PM10, from `GET /history`. Gaps of more than 2 h without a report are shaded
and the line is never drawn across them; a station that is silent now is flagged. Fixture and live
data keep no history, so the button is hidden there.

## How grounds are compared

Each ground's measured estimate gets a plausible AQI range that widens as confidence falls
(about ±15% for a perfect on-site station, up to "half to double" at zero confidence; a stated
assumption). A ground with weaker evidence only wins if even its pessimistic AQI beats the
better-evidenced ground's best estimate. Outcomes: `clear`, `safer_choice`, `close_call`,
`only_option`, `insufficient_data`. The time comes from the best forecast window at the chosen
ground, calibrated by its measurements.

```
python scripts/recommend.py --scenario hard_part   # made-up example of the hard part (local, for development)
python scripts/recommend.py --live                 # real grounds; needs OPENAQ_API_KEY for measurements
```

## Data honesty rules

- Grounds have no sensors. The only measured evidence is from stations some distance away.
- Forecasts are *modelled*, never presented as measurements.
- Grounds are labelled `"ground_type": "sample"` or `"real"`; sample grounds are illustrative.
- "No usable data" is a normal outcome with its own message, never a made-up AQI.
