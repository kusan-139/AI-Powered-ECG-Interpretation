# Production release and recovery

Keep the service private until each gate below has a recorded result for the intended host. Treat ECGs and context as sensitive research data. Do not use the service for diagnosis or clinical decisions.

## How the private test works

The Windows web launcher uses the project virtual environment. Only the worker receives the CUDA overlay. Run PowerShell 7 from the project root on D. All example tests use disposable accounts and test keys. Never set a production database URI in the test shell.

```powershell
$py = (Resolve-Path .venv-local/Scripts/python.exe).Path
$env:TEMP = $env:TMP = (Resolve-Path .runtime/tmp).Path
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONPATH = (Resolve-Path .runtime/pg17).Path
& $py -m pip check
& $py -m tests.release_scan
& $py -m pytest -q tests --tb=short
Get-ChildItem tests -Filter 'test_*frontend.cjs' | ForEach-Object {
    & .\.runtime\node\node.exe $_.FullName
    if ($LASTEXITCODE) { throw 'Frontend verification failed' }
}
$report = Join-Path $env:TEMP ("waitress-" + [guid]::NewGuid() + ".json")
& $py -m tests.production_http_smoke --checkpoint runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth --fixture runs/phase6-smoke/ptbxl.csv --out $report
& $py -m tests.edge_https --nginx .runtime/nginx-check/nginx-1.30.9/nginx.exe
$env:PYTHONPATH += ';' + (Resolve-Path .runtime/cuda).Path
& $py -m pip check
& $py -m tests.feedback_smoke
```

The edge rehearsal needs the local 100 Hz CSV and MIT-BIH XML in `runs/phase6-smoke`, `.runtime/ptbxl-500.csv`, the two baseline checkpoints and `runs/ptbxl/workflow-v1`. Keep these synthetic or de-identified fixtures private. It uses temporary certificates, a test-only proxy address, the [NGINX template](edge.nginx.example), real Waitress, an isolated PostgreSQL cluster and local model scoring. It tests rejection without a client certificate, direct access, wrong hosts, compressed bodies, insecure methods, CSRF failures and rate limits. It makes no public listener. For another machine use a supported [NGINX release](https://nginx.org/en/download.html) with real-IP and SSL modules. Verify the [release signature](https://nginx.org/en/pgp_keys.html) before use. Keep the Windows binary for the rehearsal. Use a maintained production reverse proxy on the host.

## Prepare the public boundary

1. Use a dedicated staging hostname first. On the selected managed edge enable DDoS mitigation, managed WAF rules, HTTPS-only traffic, certificate validation to the origin, no caching, no request-body or credential logging, and rate and size filtering. Require a unique per-site client certificate. See [authenticated origin pulls](https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/). Block direct network access to the origin except the provider's maintained egress ranges. Block external access to the Waitress port entirely.
2. Have the provider **replace** `X-ECG-Client-IP` with a single verified visitor IP and remove inbound forwarding and proxy credentials. Configure the [real-IP module](https://nginx.org/en/docs/http/ngx_http_realip_module.html) with the same narrow trust ranges. Replace the example hostname, TEST-NET range, certificate paths, loopback port and restricted log location in the template. Never trust all source addresses. Keep the proxy and Waitress on the same isolated host or network namespace. Only the proxy should connect to Waitress.
3. Generate an independent 32-byte secret with your secret manager. Mount the proxy include as read-only to the proxy service. Its sole line is `proxy_set_header X-ECG-Proxy "<64 lowercase hex characters>";`. Inject the matching `ECG_PROXY_SECRET` only into the web service. Use the exact origin with standard HTTPS port and no trailing slash. Include the template once in the NGINX HTTP block and verify with `nginx -t`. Do not export a rendered configuration containing the secret. Rotate both ends together while traffic is drained.
4. Follow [database provisioning](OPERATIONS.md#fresh-installation-in-a-dedicated-database) and the [service variable example](service.env.example). Separate migration, runtime, worker and backup credentials. Do not source the project root `.env` into services. Keep both private schemas out of [Supabase exposed schemas](https://supabase.com/docs/guides/database/hardening-data-api). Runtime supplies the server identity for shared tables. The Flask authorization checks enforce user ownership. Direct public SQL access is unsupported. Validate the current role grants and confirm owner MFA, independent doctor verification, SMTP delivery and recovery with authorized test recipients.
5. Set `ECG_EVENT_DIR` to an existing private absolute folder per web instance. Give web read-only access to verified models, no access to signing keys for training, and no administrative database credentials. Set `ECG_REQUIRED_MODELS=ptbxl,mitbih`. Keep Gemini disabled on the mixed site. Launch the web and worker separately under service supervision. Apply job, memory, restart, egress and disk limits at the host. Use the worker's session-pooled or direct connection for its singleton lock.
6. Verify TLS and redirects at the real hostname, denial of direct origin requests, real visitor IP handling, no cache hits between users, dashboard and export access, valid uploads at all three rates, invalid encoding, CSRF, 413, 429 and retry handling. Verify false positives against normal comparison and explanation traffic. Use controlled synthetic traffic within approved staging limits. Record provider policy versions and alert receipts. A local rehearsal does not establish managed WAF coverage, DDoS capacity or external availability.

## Monitor and recover

See [private service continuity](PRIVATE_CONTINUITY.md) for restart checks, the older image's browser limitation, and the D-drive safeguards. Windows recovery still depends on an interactive sign-in.

The [Phase 7F private release guide](PRIVATE_RELEASE.md) covers local Windows notifications, service recovery, release checks and rollback. A local desktop notification only reaches the provisioning Windows session. Independent delivery and monitoring of a complete host outage remain public hosting requirements.

Private Windows staging records request time, server endpoint name, status and duration only, with five rotating files of approximately 2 MB each. Paths, account identifiers, cookies, tokens, raw inputs and response contents are excluded. Keep logs private. The proxy and provider require separate redaction and retention settings. [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)

```powershell
& .\scripts\monitoring\Test-EcgHealth.ps1
Get-ScheduledTaskInfo -TaskName 'ECG Research - Private staging health'
Get-Content .runtime/staging/health.json
# Only on a new Windows staging install, after private HTTPS verification
# & .\scripts\monitoring\Test-EcgHealth.ps1 -Install
```

See [private recovery](PRIVATE_HTTPS.md#automatic-recovery) for the Windows-only startup policy, certificate checks and manual pause. The existing health task uses the provisioning account and staging schema. Port 8092 and the GPU worker remain independent. The hosted monitor command below uses its own environment and has no Windows recovery behavior.

The limited task checks every five minutes while the provisioning user is signed in. The owner dashboard flags reports older than seven minutes. Five-minute warning thresholds start at 15 denials, 10 throttled requests, 5 server errors, 5 requests taking at least 10 seconds or 3,000 total requests. Other checks include model readiness, access grants, failed jobs and credential mail, a two-minute idle worker heartbeat, six-hour busy worker and queue checks, 5 GiB free space and the age and hash of the most recent verified encrypted backup. The maximum backup age is 36 hours. Thresholds are initial operational choices. Tune against measured usage.

For a hosted service schedule `python -m api.monitor --port 8080` in the protected web environment. Alerts produce exit code 1. Forward aggregate results and missing-heartbeat alerts to a separate, tested monitoring service. The Windows backup check is specific to the staging DPAPI format. Host backups need an independent recovery check. No notification is sent by the local task. To stop staging checks use `Disable-ScheduledTask -TaskName 'ECG Research - Private staging health'`.

Follow the [restore drill](OPERATIONS.md#staging-backup-and-recovery-drill). D-only backups depend on this computer and Windows account. Before production establish a separately recoverable encrypted backup, record recovery targets and verify a restore including artifacts, users, withdrawal states and audit history. Keep restored sessions, codes and pending messages invalid. For rollback drain traffic, stop workers, retain an encrypted pre-change snapshot, revert the proxy and application together, reconcile data before any database restore and rerun the access and prediction checks. Never roll back to public self-assignment of verified roles.

## Dependency and source checks

Before replacing a worker environment, disable automatic batching and wait for an idle worker and an empty queue. Record the Windows process IDs and creation times. Stop the registered task and verify the child Python interpreter also exited. The Windows virtual environment launcher can leave a child alive after the task stops. If that happens, confirm the old process belongs to this project and has no active job before stopping it. Never stop all Python processes. Keep a separate verified installation for rollback until the replacement has completed its GPU check and published a fresh heartbeat. The advisory lock prevents overlapping training but cannot retire an old process.

Use the isolated auditor. Scan the base and overlay separately to avoid deduplicating versions by package name. An upstream version lookup for a local CUDA build is a supplemental check. Verify the actual wheel source and GPU tests separately. The pattern scan checks common credentials in release source files. It excludes private runtime folders and does not review repository history.

```powershell
$py = (Resolve-Path .venv-local/Scripts/python.exe).Path
$env:TEMP = $env:TMP = (Resolve-Path .runtime/tmp).Path
$env:PIP_CACHE_DIR = (Resolve-Path .runtime/pip-cache).Path
# On a new installation only
# & $py -m pip install --only-binary=:all: --target .runtime/auditor pip-audit==2.10.1
$env:PYTHONPATH = (Resolve-Path .runtime/auditor).Path
& $py -m pip_audit --cache-dir .runtime/audit-cache --path .venv-local/Lib/site-packages
& $py -m pip_audit --cache-dir .runtime/audit-cache --path .runtime/cuda --path .runtime/pg17
@('torch==2.14.1','torchvision==0.29.1') | Set-Content -LiteralPath .runtime/tmp/upstream-cu130.txt -Encoding ascii
& $py -m pip_audit --cache-dir .runtime/audit-cache --no-deps --disable-pip -r .runtime/tmp/upstream-cu130.txt
Remove-Item Env:PYTHONPATH
```

Run [pip-audit](https://pypi.org/project/pip-audit/) after any dependency update. Review skipped packages and advisories, verify a clean build in the target hosting environment, and use a locked dependency inventory and an independent secret scanner in the release pipeline.
