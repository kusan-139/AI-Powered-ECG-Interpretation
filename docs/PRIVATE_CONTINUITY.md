# Phase 7G · Private service continuity on D

Use the Windows account that provisioned staging. All commands below run from the D-drive project root. They do not publish the site. The prepared runtime is private to this account.

## Phase 7M Windows restart verification

Save work before restarting. Use the Windows account that provisioned staging. The verifier runs from D and uses the existing health task. It never initiates a restart, signs a user in, or starts Docker itself. Before a planned test, set the baseline once from the project root on D.

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgWindowsBoot.ps1 -Arm
```

Use **Start → Power → Restart**. Sign back into Windows normally, keep the machine awake and connected to power and the network, and leave Docker and the ECG launchers alone. The provisioning user's sign-in is required. The health task runs every five minutes. Allow about 10–15 minutes for startup, two scheduled observations and verification, longer if the disk is busy.

Read the private result at `.runtime/staging/windows-boot-watch.json` or use the commands below.

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgWindowsBoot.ps1
& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts
```

The verifier checks for a new Windows kernel startup event and a full boot type. A matching run ID links the scheduled task to the cold-start helper. It requires local engine startup, provisioning, relay and pinned TLS evidence. After two qualifying polls, a separate process runs the private continuity and restore checks. The report records the baseline hash, startup times, task result, release hash and warnings. Only `passed` confirms success. Completed results are archived as `windows-boot-<event>-<armed>.json` under private staging. A waiting state does not establish successful recovery. If verification stops at `needs_review`, inspect the latest private release and health reports. The release check retries at most three times for this baseline. Use `-Observe` to recheck pending evidence without launching services manually.

## Phase 7L unattended Docker startup

Automatic recovery runs under the provisioning user's interactive Windows session. Sign in after Windows starts and leave recovery enabled. The existing health task checks every five minutes. No Docker Desktop launch, password entry, service installation or separate scheduler is needed. A sleeping, powered-off or signed-out computer cannot provide this service.

For a verified offline or stopped stack, the health task launches a hidden D-drive PowerShell helper. An exclusive file lock prevents competing starts. The helper checks the recovery marker, manual pause and Windows listener ownership. It starts the dedicated engine if necessary, rechecks the recorded image and project configuration, then provisions the existing HTTPS stack. Only an absent Windows relay after successful container startup can cause one additional publication, subject to the existing 30-minute cooldown. A conflict, changed image, failed certificate or failed application probe stops recovery. The manual project on 8092 remains separate.

The monitor waits through second 120 of its own poll. If the helper is still working, the monitor reports startup in progress and checks again on its next regular run. The helper has its own bounded command waits, including up to 110 seconds for the daemon and 210 seconds per provisioning call. The final inspection deadline is nine minutes from helper setup. The independent history in `.runtime/staging/docker-startup.json` holds the last 48 attempts. A successful run requires the pinned Windows application probe, both loopback listeners and a healthy verified Docker project.

Read the private status from the project on D.

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgColdStart.ps1
& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts
```

### Controlled outage rehearsal

Run this only during an idle maintenance window. It stops private HTTPS and its dedicated Docker daemon, checks that 8443 is closed and leaves recovery to the existing timer. It checks for connected clients and unrelated containers before stopping anything. It leaves the native app and worker running. Do not manually launch Docker or the health task during verification.

```powershell
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgColdStart.ps1 -Exercise
# Wait for the scheduled recovery and two consecutive healthy scheduled observations.
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgRelease.ps1 -Continuity -Restore
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgColdStart.ps1 -Verify
```

The final command joins the offline record, first scheduled attempt, helper timings and latest private release report. A newer scheduled run requires a fresh release check. To suspend future automatic recovery while keeping monitoring active, run `& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgHealth.ps1 -DisableRecovery`. The existing manual HTTPS pause also takes precedence over automatic starts.

## Phase 7K monitor deadlines and diagnostics

The existing five-minute Windows task runs the project copy of `scripts\monitoring\Test-EcgHealth.ps1`. A real cold start under disk load exhausted the previous two-minute Windows limit during notification delivery. The four-minute limit leaves a minute before the next trigger. Keep the single-writer lock and overlapping-run suppression. Use the following read-only commands from the project on D.

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts
$runs = (Get-Content .runtime/staging/monitor-timing.json -Raw | ConvertFrom-Json).runs
$runs | Select-Object -Last 6 at, scheduled, result, elapsedMs, stage, timeout
$runs[-1].durationsMs
Get-ScheduledTaskInfo -TaskName 'ECG Research - Private staging health' |
    Select-Object LastRunTime, LastTaskResult, NextRunTime
```

The private timing file holds up to 48 runs including manual probes. Each stage transition atomically updates the file. Times are milliseconds on a shared stopwatch. The scheduled startup estimate includes PowerShell launch. `at` is the Unix time at setup. An interrupted run records time through its last transition only. The next invocation marks an unfinished run `interrupted`. Inspect its last stage. A timed-out child records the first expired stage under `timeout`. A completed `alert` can also indicate an operational issue with no deadline failure. Check the alert codes and the Windows result together. Keep this file under the same private ACL as health and backup records.

For a prior installation, run `& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgHealth.ps1 -TaskLimitMinutes 4` once while the task is idle. The command checks the D-drive shell, account, action and schedule before changing the limit and verifies them again afterward. Use `-TaskLimitMinutes 2` to restore the former scheduler setting with the earlier scripts. New installs already use four minutes.

Python loads while Windows checks the service owners. Docker inspection and dashboard delivery each verify the project, image, port and network independently. Each uses one running-container list. Short-lived probes have per-call limits and share the following deadlines in seconds since launch.

| Step | Routine check | Monitor during cold start | Relay repair |
| --- | ---: | ---: | ---: |
| Wait for startup or repair | — | 120 | 150 |
| Pinned TLS | 105 | Inside helper | 160 |
| Docker inspection, including recheck | 112 | 150 | 165 |
| Health report | 140 | 180 | 180 |
| Dashboard delivery | 159 | 190 | 190 |
| Windows journal queries | 179 | 197 | 197 |
| Local notification | 205 | 205 | 205 |

The monitor defers a relay repair if fewer than 100 seconds remain for it. A slow boot can need another poll. The remaining 35 seconds allow for cleanup and slow process startup. Windows remains the final limit for a blocked OS call or file operation. The release check still requires two complete scheduled runs under 120 seconds each. This leaves time for a slow recovery to finish without accepting it as evidence of normal operation.

If Windows dispatches a poll while suspending, the script may first execute after the computer wakes. For a delayed poll the monitor checks the matching Kernel-Power sleep and resume events (42 and 107) before raising a timeout alert. A matching interruption records `suspended` with the event numbers and preserves existing alerts. The interrupted run cannot establish healthy service or count toward continuity. An unrelated sleep event or missing event evidence leaves timeout handling in effect.

Failed health collection retains previously active issues. A failed notification stays pending for retry. A healthy HTTPS listener alone cannot prove dashboard delivery. For a `dashboard` alert inspect the HTTPS state, host and Docker clocks, report age and read-back check. Avoid copying raw service output into logs. Allow two regular scheduled runs after recovery. The release check binds both timing records to the Windows journal, rejects incomplete or timed-out runs and saves their stage durations in the private release report. A manual `-CheckOnly` run can replace the current health report and does not establish scheduled continuity.

## Phase 7I wake and restart checks

The Windows boot time reported by CIM shifted by two seconds after sleep on 20 December 2026. This split a single session into two history files. The monitor now identifies a boot using the Windows System log startup event (Kernel-General 12), including its record number. It cross-checks the CIM estimate within 120 seconds and reads the latest Power-Troubleshooter 1 event since startup. Missing startup evidence, conflicting identities or an inaccessible log require investigation. A restart exercise must have finished before the current startup event to count as evidence from an earlier boot.

The first scheduled run writes `.runtime/staging/continuity-v2-<startup epoch>.json` on D. It reads the original journals within 30 seconds of startup and accepts only observations from this boot, in time order, with valid timing and Boolean status fields. The original files stay unchanged. The history records the number of intervals over seven minutes, the most recent gap, the last wake and the start of the current sequence of successful checks. A gap indicates missing observations. Service availability during the gap is unknown.

After waking the computer, allow two regular scheduled checks. For a short sleep, a check from before wake cannot count toward the pair. From PowerShell in the D-drive repository, run

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgRelease.ps1 -Continuity -Restore
```

If evidence is stale, check the task result and next scheduled time. A missed sample resets the current sequence. After the next ordinary reboot, sign in on AC power and allow the tasks to run without manually starting them. Review the first sample, worker and backup task results and the new report. Sleep recovery alone does not demonstrate automatic recovery from a fresh Windows boot.

## Phase 7H verification

From the repository on D, run the checks in order. Use the prepared PowerShell runtime. No package installation, production credentials or browser trust changes are required.

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgPrivateSuite.ps1
if ($LASTEXITCODE) { throw 'Review the software test results' }
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgBrowser.ps1
if ($LASTEXITCODE) { throw 'Review the isolated browser result' }
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgRelease.ps1 -Continuity -Restore
if ($LASTEXITCODE) { throw 'Review private release checks and local alerts' }
```

The suite uses a disposable loopback PostgreSQL instance, generated logins and mocked mail delivery. It checks 503 responses during simulated connection and capacity failures, then completes ten sign-in and sign-out cycles. It also runs the focused Python, PowerShell, dependency and frontend checks. The browser uses its own database and D-drive profile. These launchers and the release check share the rehearsal lock. Calling pytest directly bypasses this serialization. Keep other heavy local work separate.

The health task keeps a private journal for each boot. It records the first observed poll, first stable pair time and last 24 samples. Only operational fields are recorded. The task checks its running state, D-drive executable and process start time. A direct check-only call cannot supply a scheduled sample. A manual start through Task Scheduler can contribute a sample, so use the history as evidence of observed availability. It does not establish who triggered a run, availability before the first sample or availability during a gap.

For the enhanced release check, allow two successful scheduled runs 240–360 seconds apart. The second must have both services running without another repair. Both must have recovery enabled and the backup check completed. A disk warning alone is allowed. A missing sample, a stale poll, an open reserve alert or an incomplete notification blocks verification. Wait until a poll completes before checking. After a maintenance interruption or a long sleep, allow two more regular polls. To inspect the current boot on the host, run

```powershell
. .\scripts\internal\PrivateContinuity.ps1
$boot = (Get-EcgBootContext).boot
Get-Content ".runtime/staging/continuity-v2-$boot.json" -Raw | ConvertFrom-Json
& $pw -NoProfile -File .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts
```

`-Continuity` checks current post-boot task evidence, the local rollback tag, the pinned 24-prediction rehearsal and all three original stage files against the model locks. It uses the previously verified 7F and 7E image pair. A new release needs a reviewed replacement evidence set. The six existing checks still validate source inputs, saved GPU rollback evidence, serving, browser evidence, backup and health. `-Restore` also performs a temporary local restore. Inspect the latest `.runtime/staging/release-*.json` and its referenced post-boot report. Passing all eight private checks gives no public release authorization.

## Check current readiness

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgRestart.ps1
& $pw -NoProfile -NonInteractive -File .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts
Get-Content .runtime/staging/health.json
Get-PSDrive D
```

The check expects the named Windows tasks, the original protected account and action arguments, limited interactive privileges, D-drive executable and working directory, task triggers and recent execution. It also checks process ancestry, one native web process tree, one worker tree, a verified private gateway, backup status, the current monitor sample and the notification state. A warning for low space alone is reported and allowed. Additional active alerts require attention. Each successful check writes a new private `readiness-*.json` report.

The GPU job launcher starts at sign-in and currently requires AC power to start. The backup runs at sign-in and daily at 02:00 local time. Its normal path skips duplicate verified archives. The recovery task repeats every five minutes while the user is signed in. It supervises port 8091 and private HTTPS on 8443. Port 8092 stays manual. The machine must be awake and signed in for monitoring and recovery.

## Restart exercise and post-boot evidence

Use a maintenance window. Check that the private sites are idle and that no training job is active. This command briefly interrupts the two supervised web services. It runs the normal backup check, verifies listener ownership and refuses an observed active browser connection. It then stops the two supervised services and triggers the existing health task. It leaves the GPU worker running.

```powershell
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgRestart.ps1 -Exercise
```

A passing exercise requires evidence of both starts, service health and current task results. Look for `.runtime/staging/exercise-*.json`. If recovery fails, use the [maintenance guide](PRIVATE_HTTPS.md#automatic-recovery) and check the local alerts. The exercise uses the same exclusive lock as other substantial rehearsals.

No command here reboots Windows. After a future normal reboot, sign in with the provisioning account on AC power. Allow the tasks to run and a fresh health sample to arrive. Run the following from the repository.

```powershell
$pw = (Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgRestart.ps1 -AfterBoot
```

This requires a successful exercise from an earlier boot. It checks the Windows boot timestamp, task runs since boot, service state and fresh monitoring before saving `.runtime/staging/afterboot-*.json`. It cannot prove availability during sleep, a network outage or a power failure.

The report separates passing service checks from available working space. If D is below the 1.5 GiB reserve or the latest sample still has a reserve or critical alert, the command saves the service evidence with `reserveBlocked=true` and `ready=false`, then exits with an error. Wait for sufficient free space and a new health sample before retrying. Only use a successful exercise for a later post-boot check.

On 20 December 2026 the first post-boot check found a healthy Docker stack without a Windows listener. The updated [recovery task](PRIVATE_HTTPS.md#automatic-recovery) restored the listener when triggered. The post-boot report verified the repaired state. A further unattended reboot would test the updated task from sign-in.

## Rollback rehearsal

```powershell
& $pw -NoProfile -NonInteractive -File .\scripts\testing\Test-EcgRollback.ps1
```

The command needs the running verified 7F gateway, the two retained local Docker images, the exact verification stamps, existing fixtures and the project-local D-drive engine. A new internal Compose network has no published ports. PostgreSQL uses temporary memory storage. Every step starts a fresh web container, temporary gateway configuration and test certificate. The same disposable database is retained during the switch. The driver tests current 7F, retained 7E and restored 7F. It verifies seven PTB-XL configurations and one MIT-BIH prediction each time and compares the pending review fingerprint across all three steps. It checks that no project containers, volumes or networks remain for the unique rehearsal name before reporting success.

The old image has a known HTML sign-in problem. The driver checks its old referrer header and rejection of a null origin. It uses a direct authenticated HTTP client with an explicit same-origin header for compatibility testing. **Do not put the prior image into normal browser service.** The test leaves the active image tag, Supabase, training queue and live TLS endpoints in place. See [release controls](PRIVATE_RELEASE.md) for the emergency procedure. A successful run writes `.runtime/docker/reports/rollback-*/summary.json`. A directory with incomplete stage files alone is not a passing result.

## Disk safeguards

These are local operating thresholds. They are checked before work starts and do not reserve space on the filesystem.

| Free space on D | Effect |
|---|---|
| Below 5 GiB | Keep the existing disk warning and block new builds through the staging launcher. |
| Below 1.5 GiB | Add a reserve alert. Defer new staging worker claims and automatic batches. Block new browser, rollback, restart, CUDA and Docker verification or capacity rehearsals. |
| Below 1 GiB | Add a critical alert. Block local restore drills and new backup creation under the existing backup minimum. |

The worker continues sending its idle heartbeat while waiting for space. Pending jobs keep their attempt count and resume on a later poll when space returns. An already running job continues. Monitoring, sign-in and service recovery remain available. Disk use can still grow from other programs, Windows or WSL. No automatic file removal, compression or Docker pruning is configured. Check `free_bytes` and timestamps in the private health file. The system scheduler's nonzero health result is expected while the disk warning remains.

## Provisioning and recovery of the launcher

The current installation already has the D-drive runtime. For a new provisioning account with a signed PowerShell 7 installation and private staging folder, run these commands **before** registering new tasks.

```powershell
& .\scripts\setup\Install-EcgTaskRuntime.ps1 -PrepareOnly
```

Preparation checks the source signature, available capacity and filesystem redirects, then compares the copies by SHA-256. For an existing installation using the current shell executable, run `& .\scripts\setup\Install-EcgTaskRuntime.ps1` from that same shell to migrate existing actions. It exports private task definitions under `.runtime/staging/task-actions-*`, changes just the executable path, and attempts to restore the former actions on a failed migration. It leaves existing processes alone. Check that the queue is idle before restarting a worker. Never stop unrelated Python processes. Recheck task actions and process ancestry after the switch.

Windows retains its own scheduler registration and system logs. The project-local executable and all project-owned evidence are on D. Keep the task definitions, account keys and runtime directory private. If the local runtime becomes unavailable, inspect the saved task definitions and restore only the affected action to a verified PowerShell 7 executable. Recheck with the readiness command. Off-device recovery and external outage monitoring remain separate requirements.
