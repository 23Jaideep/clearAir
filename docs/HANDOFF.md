# Handoff: Clear Air Window (winterHacks)

State as of 2026-12-20. Read this first, then [README.md](../README.md), [api.md](api.md),
[storage.md](storage.md) and [deploy.md](deploy.md).

## What the project is

A hackathon app that helps a campus cricket captain pick a practice **ground and time** during
Delhi winter smog. It compares nearby air-quality station readings for each ground and shows
when each station last reported. The hard part, and the core of the design: comparing grounds
fairly when one has a station next door and another only has a distant, hours-old reading.
Each ground gets a confidence (freshness × proximity × completeness × agreement) and a
plausible AQI range. A ground that merely *looks* cleaner on weak evidence doesn't win
(decisions: `clear`, `safer_choice`, `close_call`, `only_option`, `insufficient_data`).

The hackathon requires **EventBridge, Lambda, DynamoDB and Amplify**. All four are used and deployed.

## Status: all 9 planned phases (0–8) are done and live

| | |
|---|---|
| Website | https://main.d35k9lp5t8p0gl.amplifyapp.com |
| API (Lambda function URL) | https://xsanmk6nhyiwdawrglgu4u7kca0krezo.lambda-url.us-east-1.on.aws/ |
| Stack | CloudFormation `clearair`, us-east-1, account 329995585730, 16 resources, `CREATE_COMPLETE` |
| Functions | `clearair-ApiFunction-8jxXkEaMELcX`, `clearair-IngestFunction-SokcCGQ7LGvk` |
| Table | `clearair-Table-SDF0IOD33POC` |
| Amplify app | `d35k9lp5t8p0gl`, branch `main` (manual zip deployments, no git connection); last job 2 = SUCCEED |
| Schedule | EventBridge rule, `rate(15 minutes)`, enabled |
| SSM parameters | `/clearair/grounds` (String, uploaded) · `/clearair/openaq-api-key` (SecureString, **missing**) |
| Tests | backend 315 passing (`cd backend; python -m pytest -q`) · frontend 28 passing (`cd frontend; npm test`) |

## Open items, in priority order

1. **OpenAQ key not in Parameter Store.** The live site shows the forecast only; station
   measurements are recorded as `missing_api_key`. Only the user may add it, from their own
   terminal:
   `aws ssm put-parameter --name /clearair/openaq-api-key --type SecureString --value $env:OPENAQ_API_KEY --region us-east-1 --overwrite`
   Never ask for the key in chat, print it, or write it to a file. Once it exists, run the ingest
   Lambda once (`lambda:Invoke` on the ingest function) and check that `/recommendation` has
   stations. The runtime caches SSM values for 5 minutes per warm Lambda.
2. **GitHub push not done.** Local repo with one commit `b198eeb` on `main` (104 files; the
   secret scan was clean). `origin` = `https://github.com/JaideepKaur/clearAir.git`. The push
   failed with "repository not found": the user `JaideepKaur` exists, but the repo is not publicly
   visible (not created yet, or private with Git signed in as another account). The user is
   running the push themselves; `gh` CLI is not installed. Never force-push. If the remote has
   commits, merge with `--allow-unrelated-histories`.
   The commit includes the AWS account ID and the live URLs. Earlier I offered to replace the
   account ID with a placeholder; the user hasn't answered. This file (`docs/HANDOFF.md`) is
   **not committed**.
3. Optional ideas, not started (a new phase needs user approval): frontend station-history
   view using the existing `/history` endpoint; more real grounds (add to `config/grounds.json`
   and update the SSM parameter; no redeploy needed).

## How the user wants you to work

- Build an approved phase end to end without check-in questions. Stop only for IAM grants,
  secrets, deploys/outward actions, or scope changes. Report at the end of each phase and wait
  for approval before starting the next.
- Ask for AWS permissions only when a step needs them.
- Confirm before any deploy or other outward-facing action (`sam deploy`, Amplify deployment,
  pushing).
- **Do not modify the original core logic**: `backend/src/clearair/aqi.py`, `confidence.py`,
  `recommend.py`, `geo.py` (and their original tests). Build around them.
- **Data honesty rules (enforced throughout):** never invent or backfill AQI; modelled
  forecasts are always labelled as forecasts, never as measurements; stale data ages visibly
  and loses confidence; fixture data is always labelled "made up".
- Keep the user's personal details out of anything sent to outside services.

## AWS access

- Work identity: IAM user `clearair-developer`. `AWS_PROFILE=clearair-developer` is a Windows
  user env var, and the `aws-mcp` server is configured with the same profile. The default
  profile is the root user (short-lived `aws login` session); don't use it.
- Use the **AWS MCP server** (`run_script` with `call_boto3`) for AWS calls, not the AWS CLI via
  Bash. Long calls return a task id; poll with `get_tasks`. The MCP sandbox can't read local
  files, so pass content inline.
- Deploy permissions: customer-managed policy `ClearAirDeployer`
  ([infra/iam/deployer-policy.json](../infra/iam/deployer-policy.json)), scoped to `clearair-*`
  resources, `/clearair/*` parameters and the SAM bucket in us-east-1. Anything outside that
  needs a new grant from the user (account owner).

## Architecture in one paragraph

EventBridge runs the **ingest Lambda** (`clearair.ingest.handler`) every 15 minutes. For each
ground in the SSM grounds config, it fetches OpenAQ measurements and the Open-Meteo forecast and
stores the *raw provider results* as snapshots in DynamoDB. It also stores validated station
readings (8-day TTL) and a run summary. The **API Lambda** (`clearair.api.handler`,
`CLEARAIR_DATA_MODE=stored`) re-validates and scores those snapshots against the **request's
own clock**, so ages and confidence are always correct at request time. A failed fetch never
overwrites good data: the last good snapshot is served, with a "refresh failing … collected X
ago" warning. The React/Vite frontend on Amplify calls the function URL. CORS is limited to the
Amplify origin.

API modes: `fixture` (made-up scenarios, local default), `live` (calls providers per request),
`stored` (deployed). Settings come from `backend/src/clearair/runtime.py`: local files and env
vars, or the SSM parameter names on AWS.

## Running locally

```powershell
cd backend; python -m pytest -q                       # 315 tests, no network, no AWS
python scripts/dev_server.py                          # fixture API on :8000
python scripts/dev_server.py --live                   # real providers (needs OPENAQ_API_KEY)
python scripts/ingest_once.py; python scripts/dev_server.py --stored   # local stored mode (.data/store.json)
python scripts/export_demo.py                         # re-record frontend/src/test-data/*.json (tests only) after changing API output
cd frontend; npm run dev                              # :5173; ?scenario=<name> against a local fixture API
npm test; npm run build                               # tests; typecheck + build
```
On Windows, set `PYTHONIOENCODING=utf-8` for scripts that print µ/± characters.

## Redeploying (procedure that worked)

- **Backend/infra:** build **outside OneDrive** (OneDrive locks files and `sam build` fails with
  "Access is denied"): `sam build --build-dir <temp dir>`, then
  `sam deploy --config-file infra/samconfig.toml --template-file <temp dir>/template.yaml --no-execute-changeset`.
  Show the user the change set, get approval, then run `ExecuteChangeSet` (via MCP) and wait for
  `*_COMPLETE`. The SAM CLI and cfn-lint were installed in a **session scratchpad venv that may
  be gone**; reinstall into a separate venv (`pip install aws-sam-cli cfn-lint`), not the main
  Python. Set `SAM_CLI_TELEMETRY=0`.
- **Frontend:** `VITE_API_URL=<ApiUrl> npm run build`. Zip `dist/` with **forward-slash paths**
  (Python `zipfile`, not PowerShell `Compress-Archive`, which writes backslashes Amplify won't
  serve). Then Amplify `CreateDeployment` → `curl -T dist.zip <zipUploadUrl>` →
  `StartDeployment` → poll `GetJob`.
- Template checks: `backend/tests/test_template.py` (least privilege, handler paths, no secrets
  in the template), `cfn-lint infra/template.yaml`, `sam validate --lint`.

## Gotchas already solved (don't re-debug)

- Vitest "failed to find the runner" when the Vite dev server had run → `vite.config.ts` now
  uses a separate `cacheDir` under `VITEST`.
- Public function URLs need **both** `lambda:InvokeFunctionUrl` and `lambda:InvokeFunction`
  (with `InvokedViaFunctionUrl: true`) since Oct 2025; both are in the template.
- OpenAQ v3: page through `/v3/locations` (results are sorted by id, not distance); merge
  co-located duplicates within 100 m; stations with null `last_reported_at` are silent.
  Units: "µg/m³" (U+00B5) from OpenAQ vs "μg/m³" (U+03BC) from Open-Meteo; both normalised.
- `tzdata` is bundled in the Lambda package (`backend/src/requirements.txt`) for `zoneinfo`.
- Lambda reserved concurrency was deliberately **not** set: new accounts have a total of 10,
  and reserving any would fail the deploy.

## Teardown (after the hackathon, only if the user asks)

`sam delete` (stack `clearair`), delete SSM `/clearair/grounds` and `/clearair/openaq-api-key`,
delete the SAM bucket stack `aws-sam-cli-managed-default` if unused, detach and delete the
`ClearAirDeployer` policy.
