# Handover: deploying the Smart Ground Finder

For whoever deploys stack `clearair` (us-east-1). This adds one feature, the **ground finder**:
a captain picks a place (search or device location), a practice time today and a radius, and
gets up to 5 nearby cricket grounds ranked by the Open-Meteo air-quality *forecast*. Grounds come
from Geoapify (OpenStreetMap data). Everything else (dashboard, Station History, ingest,
DynamoDB, schedule) works exactly as before.

Nothing has been deployed. It was developed and tested locally only; no AWS calls were made.

## What you need to do, in short

1. Merge branch `yash-dev` (review it first).
2. Create one new SSM SecureString: `/clearair/geoapify-api-key`.
3. `sam build` + `sam deploy` (the change set adds 1 parameter, 1 env var and 1 IAM statement).
4. Rebuild the frontend against the same `ApiUrl` and upload it to Amplify.
5. Run the checks in [After deploying](#after-deploying).

## 1. Get the code

```powershell
git fetch origin
git log --oneline main..origin/yash-dev   # Station History, the type-check fix, and the finder
git switch main
git merge --ff-only origin/yash-dev       # or open a pull request yash-dev -> main and merge it there
```

## 2. What changed

| Area | Files | Notes |
|---|---|---|
| Ground search | `backend/src/clearair/providers/geoapify.py` (new) | Geoapify Places, keeps only OSM `sport=cricket`/`cricket_nets`; Autocomplete for place search; in-memory caches (24 h) |
| Ranking | `backend/src/clearair/finder/` (new: `service.py`, `forecast.py`, `fixtures.py`) | today only (IST), 1–3 h, strict PM2.5+PM10 completeness, worst hour, max 5 results |
| API | `backend/src/clearair/api/handler.py` | new `GET /finder`, `GET /places`; existing routes unchanged |
| Key loading | `backend/src/clearair/runtime.py` | `geoapify_api_key()`: env `GEOAPIFY_API_KEY` locally, SSM name in `GEOAPIFY_API_KEY_PARAM` on AWS |
| Types | `backend/src/clearair/models.py` | `"geoapify"` added as a data source label |
| Template | `infra/template.yaml` | see [Infrastructure change](#3-infrastructure-change) |
| Frontend | `frontend/src/components/GroundFinder.tsx`, `frontend/src/finderTime.ts` (new); `App.tsx`, `api.ts`, `types.ts`, `styles.css` | new section below the dashboard; dashboard code unchanged |
| Docs | `docs/api.md`, `docs/deploy.md`, this file | |
| Tests | `backend/tests/finder/`, `test_api_finder.py`, `test_provider_geoapify*.py`, `test_template.py`, `test_runtime.py`, `test_api.py`; `frontend/src/**/*.test.ts(x)` | 467 backend tests (Python 3.13 and 3.14), 66 frontend tests, all passing |

**Dependencies:** none added. The backend is still standard library + `tzdata`
(`backend/src/requirements.txt` unchanged); the frontend `package.json` is unchanged.

**Configuration files:** `config/grounds.json` and `infra/samconfig.toml` are unchanged. The
finder doesn't use `grounds.json`: it finds grounds live around the point the captain picks.

## 3. Infrastructure change

In `infra/template.yaml`, and nothing else:

- **New parameter** `GeoapifyApiKeyParameterName`, default `/clearair/geoapify-api-key`.
- **API function only:** new env var `GEOAPIFY_API_KEY_PARAM` (the parameter *name*, never the key),
  and a new policy statement `ReadFinderKey` allowing `ssm:GetParameter` on that one parameter.
  The ingest function gets nothing new; the API still can't read the OpenAQ key.
- Unchanged: table, schedule, timeouts (API 10 s), memory (256 MB), CORS, Amplify, outputs.

No new resource types, so the existing `ClearAirDeployer` permissions are enough
(`ssm:PutParameter` on `/clearair/*` is already in them). With the default `aws/ssm` encryption
key, no KMS permission is needed, the same as for the OpenAQ key.

Checked locally: `cfn-lint infra/template.yaml` is clean, and `sam build` with Python 3.13
succeeds and includes the new `clearair/finder` package.

## 4. Environment variables and SSM parameters

| Name | Where | Value |
|---|---|---|
| `/clearair/geoapify-api-key` | SSM, **SecureString**, new | the Geoapify API key |
| `GEOAPIFY_API_KEY_PARAM` | API function env, set by the template | `/clearair/geoapify-api-key` |
| `GEOAPIFY_API_KEY` | local development only | the key, for `scripts/dev_server.py --live` |

The existing `/clearair/grounds` and `/clearair/openaq-api-key` parameters stay as they are.

**The Geoapify key:** a free Geoapify account allows 3,000 credits a day. Agree with Yash whose
account the key comes from; ask for it outside chat and put it in from your own terminal.

## 5. Deploy

From the repo root, in PowerShell:

```powershell
# 1. The key: type it into this prompt rather than pasting it into a file or a chat.
$k = Read-Host "Geoapify API key" -AsSecureString
$plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($k))
aws ssm put-parameter --region us-east-1 --name /clearair/geoapify-api-key --type SecureString --value $plain
Remove-Variable plain, k

# 2. Backend (same commands as docs/deploy.md)
cd infra
sam build --build-dir $env:TEMP\clearair-sam-build
sam deploy --template-file $env:TEMP\clearair-sam-build\template.yaml --config-file samconfig.toml
cd ..
```

`sam deploy` shows the change set and waits for you to say yes. Expect only **Modify** on
`ApiFunction` and its role (`ApiFunctionRole`), plus the new parameter. If it shows anything
being **Replaced or Deleted** (especially `Table` or `AmplifyApp`), say no and check before
going on.

If you deploy before creating the parameter, nothing breaks: `/finder` and `/places` answer
503 until it exists. They start working within 5 minutes of creating it, with no redeploy.

**Frontend** (same as `docs/deploy.md` step 4; `ApiUrl` and `AmplifyAppId` haven't changed):

```powershell
cd frontend
$env:VITE_API_URL = "https://xsanmk6nhyiwdawrglgu4u7kca0krezo.lambda-url.us-east-1.on.aws/"
npm ci
npm test
npm run build
python -c "import zipfile,pathlib;r=pathlib.Path('dist');z=zipfile.ZipFile('dist.zip','w',zipfile.ZIP_DEFLATED);[z.write(p,p.relative_to(r).as_posix()) for p in r.rglob('*') if p.is_file()];z.close()"
aws amplify create-deployment --app-id <AmplifyAppId> --branch-name main   # returns jobId + zipUploadUrl
curl.exe -T dist.zip "<zipUploadUrl>"
aws amplify start-deployment --app-id <AmplifyAppId> --branch-name main --job-id <jobId>
```

## After deploying

Run these before 22:00 IST: the finder only allows windows that start later today.

```powershell
$api = "https://xsanmk6nhyiwdawrglgu4u7kca0krezo.lambda-url.us-east-1.on.aws/"
$start = (Get-Date).ToUniversalTime().AddHours(5.5).Hour + 1      # next whole hour, IST

curl.exe -s "${api}"                                                # endpoints include /finder and /places
curl.exe -s "${api}health"                                          # unchanged, shows last_ingest
curl.exe -s "${api}places?q=Shivaji%20Park%20Mumbai"                # 200, places[0].label mentions Mumbai
curl.exe -s "${api}finder?lat=19.0273&lon=72.8384&start=$start&hours=2"   # 200, "outcome":"ok", up to 5 results
curl.exe -s "${api}finder?lat=28.6318&lon=77.2194&start=$start&hours=2"   # Delhi: 200; may note "Search stopped at ~9 km"
curl.exe -s "${api}finder?lat=28.6318&lon=77.2194&start=0&hours=1"        # 400 start_in_past
curl.exe -s "${api}finder?lat=51.5&lon=-0.12&start=$start"                # 400 outside_india
curl.exe -s "${api}recommendation" | Select-String '"status"'             # dashboard data, unchanged
```

Then on the website:

- [ ] The dashboard and Station History look and behave as before.
- [ ] "Find a ground near you" appears below the dashboard.
- [ ] The date shows today and can't be changed; past hours aren't offered.
- [ ] Searching "Dadar, Mumbai", choosing a match and pressing **Find grounds** shows up to 5
      cards labelled "Forecast, not measured", with the Geoapify, OpenStreetMap and Open-Meteo
      credits at the bottom.
- [ ] "Use my location" asks for permission (it needs HTTPS, which the Amplify site has).

In CloudWatch (`/clearair/clearair/api`), the finder logs only error codes, such as
`{"code": "grounds_unavailable", "detail": "provider error_code=..."}`. It never logs
coordinates, search text or the key. `missing_api_key` means the parameter is missing or
unreadable; `rate_limited` means the day's Geoapify credits are used up.

## Limits to know about

- **Response time.** Measured from India: 4–8 s for a search, about 3 s when the grounds are
  already cached. The time budget is 5.5 s for Geoapify plus 3.5 s for Open-Meteo, inside the
  API's 10 s. From us-east-1 it should be faster. If CloudWatch shows `Task timed out`, report it
  rather than raising the timeout, because the budget is set in the code.
- **Geoapify credits.** An uncached search costs about 5–25 credits (1 per 20 places scanned)
  and a place search costs 1. Searches within about 1 km of a recent one (same radius) come from
  the warm Lambda's cache for free. The free tier is 3,000 a day, so roughly 120 or more
  uncached searches. The function URL is public, so anyone with it can spend credits. If that
  becomes a problem, a reserved-concurrency limit on `ApiFunction` would cap it (a template
  change: ask first).
- **Open-Meteo** (free, no key, non-commercial use) is charged one call per 0.1° forecast cell.
  That's 1–25 calls per search, inside its 10,000 a day.
- **Coverage.** Only places tagged for cricket in OpenStreetMap are found. Open recreation
  grounds with no sport tag are missed, and the UI says so. Nearby grounds usually share one
  forecast cell, so they tie; the UI says that too.

## Rolling back

- **Finder only:** delete the parameter (`aws ssm delete-parameter --name /clearair/geoapify-api-key`).
  Within about 5 minutes new searches return 503 and the website shows that message; nothing else
  is affected. A warm Lambda can still answer areas it searched in the last 24 h from its
  in-memory cache. To cut that off at once, change any setting on `ApiFunction` (or redeploy),
  which starts fresh instances.
- **Everything:** check out the previous `main` commit and run `sam build` / `sam deploy` and the
  frontend upload again.
