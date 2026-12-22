# Phase 7C · Private HTTPS on D

Use [the local sign-in page](https://localhost:8443/signin) and [owner dashboard](https://localhost:8443/admin) with the existing staging accounts. The local gateway is designed for the owner’s computer. Keep it private. Do not publish its port, run a public tunnel to it or expose it to a LAN.

## Phase 7J connection and prediction timings

Use `https://localhost:8443`. Windows tried `::1` before reaching the IPv4-only Docker mapping, adding about two seconds to a new connection in the Windows Python client. Docker still publishes only `127.0.0.1:8443`. The project Python runtime listens exclusively on `[::1]:8443` and forwards encrypted bytes to that IPv4 socket. TLS ends at the existing NGINX gateway. No hosts file, DNS, machine trust, firewall or system IPv6 settings change.

The supervised launch checks the WSL listener and authenticates the IPv4 endpoint using the local certificate before opening the IPv6 port. The bridge accepts at most 28 simultaneous streams with bounded buffers and timeouts. It holds no application credentials. The recovery task starts a missing bridge for a healthy stack and leaves foreign listeners alone. `HttpsStop` signals the managed bridge to stop before removing the HTTPS containers. `HttpsStart` restores both listeners. A manual pause still prevents the task from starting them. Restart verification now requires both listeners.

Run these commands separately with the existing private PowerShell runtime. The first measures ten fresh HTTPS connections against the local site. The second repeats the connection test and runs an isolated prediction benchmark.

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgLatency.ps1 -ConnectionsOnly
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgLatency.ps1
```

The client uses the normal Windows resolver with certificate validation. The connection check requires all ten TLS connections through IPv6 loopback in under 500 ms each. This is a local regression threshold. Reports under `.runtime/docker/reports/localhost-*.json` separate TCP and TLS setup from total response time.

For predictions, the command launches a temporary Compose project on its own Docker bridge network. It publishes only the test gateway on IPv4 loopback port 18443. The Windows test runs the same IPv6 forwarding code on that port and uses a temporary pinned certificate. Four disposable researchers sign in with normal CSRF protection. The test uses local PostgreSQL, the verified web image, one CPU, 2 GiB memory and the repository's CSV and XML fixtures. It compares all eight checkpoint hashes with their locks, checks input length and scores and counts connections to confirm actual reuse. Test containers, volumes, network and certificate are removed on completion. The test never uses a real user session or sends ECGs to Supabase.

### Windows prediction results on 20 December 2026

Each row has one initial request, then four pairs of fresh and reused TLS requests. Times in milliseconds include preparing and uploading the multipart request, authentication of the session, parsing, model execution and receiving the full API response. Sign-in, browser rendering and model attribution are outside these timings.

| Configuration | First request | Fresh median | Reused median |
|---|---:|---:|---:|
| CNN + Transformer 100 Hz, age, sex and weight | 82.99 | 102.17 | 66.15 |
| CNN + Transformer 500 Hz, ECG only | 219.02 | 213.99 | 170.75 |
| CNN + BiLSTM 100 Hz, ECG only | 115.09 | 82.78 | 68.68 |
| CNN + BiLSTM 500 Hz, ECG only | 202.81 | 212.72 | 150.04 |
| CNN + BiLSTM 500 Hz, opt-in age, sex and weight | 197.93 | 203.34 | 153.77 |
| ResNet1D 100 Hz, ECG only | 115.41 | 126.32 | 65.56 |
| ResNet1D 500 Hz, age, sex and blank height and weight | 198.06 | 217.31 | 176.84 |
| MIT-BIH 360 Hz beat | 40.59 | 37.95 | 22.98 |

See `.runtime/docker/reports/predictions-20261220T144413876110Z.json` for raw samples. The fixture records one first request per model in a shared running server. The sample size is small. The shared resources, local database, repeated inputs and sequential schedule limit generalization. Real staging account queries can add Supabase network time. These results do not establish public capacity or clinical performance.

## Start and verify

Use PowerShell 7 from the project on D under the Windows account that owns the staging files. See the [Docker guide](DOCKER.md) for the engine, models and test fixtures. Keep enough space on D for container layers, backups and temporary PostgreSQL data. Run Build and Verify first for a new image. For an existing, running HTTPS stack just use HttpsStatus.

```powershell
Get-PSDrive D
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsCheck
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStart
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStatus
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action CheckMail
```

- HttpsCheck uses an isolated network with no published ports, temporary PostgreSQL, test accounts and a separate temporary certificate. It requires the verified app image. The gateway uses a digest-pinned [official NGINX image](https://hub.docker.com/_/nginx). The command validates TLS, cookie flags, roles, direct access denial, CSRF, upload controls, all workflows, attribution and signed feedback. It exercises 120 sequential predictions on a one-second schedule over four authenticated sessions. All eight configurations receive 15 requests each. It also checks server and gateway quotas with retry guidance, recovery and redacted request fields. The test stack and in-memory configuration volumes are removed on exit.
- HttpsStart checks the tested app and gateway configuration before accepting settings. It publishes only port 8443 on IPv4 loopback and uses the restricted Supabase staging schema. Waitress binds to loopback within the shared container network namespace. The app has a 1 CPU and 2 GiB limit. NGINX has a separate 192 MiB limit. Temporary proxy credentials and a single fixed TEST-NET identity are internal to this private gateway. Local clients share IP quotas, and their account quotas remain separate. The [public edge design](PRODUCTION.md) requires different network controls.
- HttpsStatus checks the pinned certificate, sign-in response, protected dashboard redirect, hidden readiness probe and seven PTB-XL configurations. The existing scheduled Windows check still monitors the native staging service. HTTPS request logs rotate in memory and disappear on shutdown.
- CheckMail uses only the encrypted SMTP settings. It authenticates to Gmail with TLS, requests NOOP, and disconnects. It does not send mail or verify delivery. The HTTPS site uses the same staging email settings and queue as the Windows site. Ordinary registration or recovery may send real email.

## Certificate and browser

The two isolated runs on 17 December 2026 completed 120 requests each. In the final run the median was 147.82 ms, the 95th percentile was 172.05 ms and the maximum was 299.60 ms. These are local results using a disposable database and four researcher sessions at a combined rate of one scheduled request per second. They do not measure hosted database latency, model accuracy or maximum throughput. See the [phase checklist](../RESEARCH_CHECKLIST.md) for evidence hashes.

Each installation generates a 90-day self-signed server certificate for `localhost` only. Its key is protected with Windows DPAPI under `.runtime/staging/localhost-tls.dpapi`. The public certificate is `.runtime/staging/localhost.crt`. The launcher reuses that identity across restarts. Neither the browser nor Windows trust store is modified. A browser without explicit trust for this certificate may show a certificate warning. Use the exact hostname localhost. Do not ignore certificate warnings or disable TLS validation.

```powershell
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStatus
curl.exe --noproxy "*" --cacert .runtime/staging/localhost.crt --silent --show-error --output NUL --write-out "%{http_code}" https://localhost:8443/signin
```

The Python check in HttpsStatus is the reference check. If a client cannot use the local certificate, use the existing [private HTTP service](http://127.0.0.1:8092/signin) while arranging browser trust. Never distribute the DPAPI file. For renewal, stop the stack, keep the previous encrypted file under a new, private backup name in the same directory and run HttpsStart again. Recheck the new fingerprint. The public certificate file will be refreshed.

## Automatic recovery

The [continuity guide](PRIVATE_CONTINUITY.md) describes the signed local PowerShell dependency, restart exercises and disk limits. Use the provisioning account and the D-drive task runtime for the checks.

See [owner alerts and rollback](PRIVATE_RELEASE.md) for the release procedure, notification behavior and the last 100 incident changes. Run `& .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts` to inspect them locally.

From PowerShell 7 at the project root on D, use the same Windows account that provisioned the staging secrets. The existing **ECG Research - Private staging health** task runs every five minutes while that user is signed in. On this machine the opt-in is already enabled. After sign-in, allow one interval plus startup time. The task has a four-minute execution limit. The [cold-start helper](PRIVATE_CONTINUITY.md#phase-7l-unattended-docker-startup) can finish loading the engine and containers while the monitor waits for its next scheduled observation. A sleeping or signed-out computer cannot provide continuous availability.

```powershell
# Inspect without starting either app. A warning makes this command fail.
& .\scripts\monitoring\Test-EcgHealth.ps1 -CheckOnly
Get-Content .runtime/staging/health.json
Get-ScheduledTaskInfo -TaskName 'ECG Research - Private staging health'

# Before stopping the Windows app for maintenance
& .\scripts\monitoring\Test-EcgHealth.ps1 -DisableRecovery
# Resume automatic starts and check now
& .\scripts\monitoring\Test-EcgHealth.ps1 -EnableRecovery
```

The opt-in persists in `.runtime/staging/recovery.enabled`. DisableRecovery keeps monitoring active. CheckOnly suppresses startup for a single check. A file lock prevents concurrent checks. If another check holds it, wait for that run to finish. No second scheduler, downloads, background training or changes to the Windows trust store are needed.

The native check accepts the project's Python service on IPv4 loopback port 8091. A missing listener can start the existing hidden Windows launcher. The HTTPS check verifies the recorded image, configuration hashes, loopback binding, gateway namespace and container health. It can start the D-drive engine and restore a stopped stack or recreate a verified partial stack. It leaves a conflicting listener, configuration mismatch, starting service, failed TLS probe or running unhealthy stack for inspection. The Docker site on port 8092 stays under manual control.

After sign-in, Docker can report healthy while Windows has no listener on 8443. When recovery is enabled, the task checks for an absent listener twice and recreates the verified HTTPS stack to republish its loopback port. It records the attempt time in `.runtime/staging/relay-retry.lock` and limits this repair to once every 30 minutes. A manual pause or check-only run prevents the repair. A passing Windows certificate and application probe is required. If `https_unreachable` persists, check the WSL relay, the latest health report and the task result before trying another restart.

The task probes the local certificate, sign-in cookie, anonymous admin redirect, blocked readiness route and seven PTB-XL configurations. Certificate renewal warnings begin below 14 whole days remaining. The private health file records actions and alerts. The owner dashboard on each site reads its own five-minute traffic totals. Only aggregate values go to HTTPS container memory. The dashboard flags a missing report after seven minutes. Alerts such as `disk` (below 5 GiB free), `https_paused` or `https_unverified` produce a nonzero result even when other checks succeed. Check the timestamp as well as the alerts. No external alert is sent.

## Rollback

```powershell
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStop
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Status
```

This removes only the HTTPS containers and their temporary volumes. Staging records, training jobs, checkpoints, the Windows app and the original Docker app stay in place. A manual HttpsStop leaves a private pause marker until a successful manual `& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStart`. Use that pair after changing staging secrets. Rerun HttpsCheck when the image or HTTPS configuration changes. A successful local test gives no evidence of public DNS, managed filtering, remote uptime or denial-of-service capacity.
