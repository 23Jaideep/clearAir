# Deploying to AWS (Phase 8 runbook)

> Status: **deployed 2026-12-19** as stack `clearair` in us-east-1.
> Website: https://main.d35k9lp5t8p0gl.amplifyapp.com ·
> API: https://xsanmk6nhyiwdawrglgu4u7kca0krezo.lambda-url.us-east-1.on.aws/
> The deploy permissions are in [infra/iam/deployer-policy.json](../infra/iam/deployer-policy.json)
> (attached to `clearair-developer` as `ClearAirDeployer`).

One CloudFormation stack (`clearair`, us-east-1) holds everything:

| Service | Resource | Role |
|---|---|---|
| EventBridge | schedule rule, `rate(15 minutes)` | triggers the ingest job |
| Lambda | `IngestFunction` | collects OpenAQ + Open-Meteo data into DynamoDB |
| Lambda | `ApiFunction` + public function URL | serves `/recommendation` etc. from stored data |
| DynamoDB | `Table` (on-demand, TTL) | snapshots, station history, run log ([storage.md](storage.md)) |
| Amplify | `AmplifyApp` + branch `main` | hosts the built frontend |
| SSM Parameter Store | 3 parameters, created by hand | grounds config, the OpenAQ key and the Geoapify key (both SecureString) |
| CloudWatch | 2 log groups (14-day retention), 1 alarm | logs; alert when ingest fails repeatedly |

## Permissions the deploying user needs

`clearair-developer` can already work with DynamoDB, EventBridge and Amplify. Deploying also needs
the IAM actions it lacks today, because SAM creates one execution role per function:

- `iam:CreateRole`, `iam:DeleteRole`, `iam:GetRole`, `iam:PutRolePolicy`, `iam:DeleteRolePolicy`,
  `iam:AttachRolePolicy`, `iam:DetachRolePolicy`, `iam:TagRole`, `iam:PassRole` (scoped to roles named
  `clearair-*`)
- CloudFormation (create/update/delete stacks and change sets), S3 for the SAM artifact bucket,
  Lambda, CloudWatch Logs and alarms, `ssm:PutParameter` on `/clearair/*`

## Steps

1. **Settings in Parameter Store.** The key goes in from your own terminal, not from chat or a file:
   ```powershell
   aws ssm put-parameter --name /clearair/grounds --type String --value file://config/grounds.json
   aws ssm put-parameter --name /clearair/openaq-api-key --type SecureString --value $env:OPENAQ_API_KEY
   aws ssm put-parameter --name /clearair/geoapify-api-key --type SecureString --value $env:GEOAPIFY_API_KEY
   ```
   The Geoapify key is only for the ground finder (`/finder`, `/places`); without it those two
   routes return 503 and the rest of the app is unaffected.
2. **Backend.** `sam deploy` shows the change set and waits for a yes before applying it:
   ```powershell
   cd infra
   # Build outside OneDrive: OneDrive locks files while syncing and sam build fails with "Access is denied".
   sam build --build-dir $env:TEMP\clearair-sam-build
   sam deploy --template-file $env:TEMP\clearair-sam-build\template.yaml --config-file samconfig.toml
   ```
   Note the `ApiUrl`, `WebsiteUrl`, `AmplifyAppId` and `IngestFunctionName` outputs.
3. **First collection** (otherwise the API says `not_collected` until the schedule fires):
   ```powershell
   aws lambda invoke --function-name <IngestFunctionName> ingest-out.json; Get-Content ingest-out.json
   ```
4. **Frontend.** Build against the deployed API, then upload it to the Amplify branch:
   ```powershell
   cd frontend
   $env:VITE_API_URL = "<ApiUrl>"
   npm run build
   # Not Compress-Archive: on Windows PowerShell 5.1 it writes backslashes into zip paths, which Amplify won't serve.
   python -c "import zipfile,pathlib;r=pathlib.Path('dist');z=zipfile.ZipFile('dist.zip','w',zipfile.ZIP_DEFLATED);[z.write(p,p.relative_to(r).as_posix()) for p in r.rglob('*') if p.is_file()];z.close()"
   aws amplify create-deployment --app-id <AmplifyAppId> --branch-name main   # returns jobId + zipUploadUrl
   curl.exe -T dist.zip "<zipUploadUrl>"
   aws amplify start-deployment --app-id <AmplifyAppId> --branch-name main --job-id <jobId>
   ```
5. **Check.** `curl <ApiUrl>health` shows `last_ingest`. Open `<WebsiteUrl>`: the toolbar should
   say "Live data (collected on a schedule)".

## Cost (rough, free tier aside)

About 2,900 ingest runs a month, a few seconds each at 256 MB, and roughly 30 DynamoDB writes
per run. That comes to cents a month, plus $0.10 for the alarm. The API's function URL is public,
so its cost grows with traffic; each request is a handful of DynamoDB reads.

## Updating and removing

- Change grounds: update the `/clearair/grounds` parameter. It takes effect within 5 minutes, with no redeploy.
- Code or template changes: `sam build; sam deploy` again.
- Remove everything: `sam delete` (stack, table, functions, Amplify app), then delete the three SSM
  parameters.
- Ground finder release notes, checks and rollback: [handover-ground-finder.md](handover-ground-finder.md).
