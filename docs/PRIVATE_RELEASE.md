# Phase 7F · Private release checks

Use PowerShell 7 from the repository root on D while signed in as the Windows account that provisioned staging. No hosted release, public hostname, email alert, trust-store edit or production migration is part of this workflow.

## Owner alerts

```powershell
& .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts
Get-Content .runtime/staging/health.json
Get-ScheduledTaskInfo -TaskName 'ECG Research - Private staging health'
```

The existing task checks every five minutes while this Windows user is signed in. The [owner dashboard](https://localhost:8443/admin) shows current service flags and that site's request counts. On the host, the private file `.runtime/staging/alerts.json` records the latest active codes and the last 100 changes. A new or cleared issue triggers one Windows notification with operational codes. An unchanged warning stays open silently. The file is replaced atomically under the health check lock. A failed notification remains pending for the next poll. If issues change again before retry, the latest transition takes priority and the history retains earlier events.

Desktop alerts are local to the provisioning Windows user. Use a private Windows session. A submitted notification is not proof that someone read it. Windows notification settings can suppress pop-ups. There are no email recipients. The same computer cannot alert externally while asleep or offline. Check the last update time. A stale report after seven minutes requires investigation.

| Alert | What to check |
|---|---|
| disk | D has less than 5 GiB free. Check free space before adding data. No automatic deletion runs. |
| dashboard | The host could not deliver and read back the summary through the HTTPS container. Compare the running image with the verified tag. |
| monitor | The monitor failed to produce a valid result. Earlier open issues stay active until a fresh check. |
| https_unverified | Image, gateway or configuration identity differs. Complete verification or roll back. |
| backup | Check the latest encrypted archive age, completion status and hash. |
| worker, failed, backlog | Review activity, failed jobs or queued jobs in the owner dashboard. |

See [maintenance controls](PRIVATE_HTTPS.md#automatic-recovery) for supervised services. An intentional HTTPS pause alerts once. The health task continues to report a nonzero result while alerts remain active.

## Browser rehearsal

Run the browser and GPU rehearsals **sequentially**. Both PowerShell launchers take an exclusive file handle on D for the duration of the test. Windows releases the handle on exit. The empty lock file can stay in place. The guard does not stop the real worker or control other GPU applications.

The browser test caught a sign-in failure caused by an opaque origin on ordinary HTML form submissions. The app now uses `Referrer-Policy: same-origin` on HTML, retains `no-referrer` on other responses and rejects unapproved origins including a literal `null`. See [MDN on how referrer policy affects Origin](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Referrer-Policy#effect_on_the_origin_header). The test checks the form's actual origin and response, and uses the normal server-side CSRF checks.

```powershell
# First installation only, when the private Playwright folder is absent
& .\scripts\testing\Test-EcgBrowser.ps1 -Install
# Repeatable test on this machine
& .\scripts\testing\Test-EcgBrowser.ps1
```

The installer uses the system npm CLI with the existing D-drive Node executable and the pinned lock in `tests/browser`. It places Playwright Core under `.runtime/browser-test` and npm's cache under `.runtime/npm-cache`. The test runs the already-installed Microsoft Edge application with a temporary profile, downloads, cache and temporary database under `.runtime/tmp`. It uses synthetic fixtures and generated accounts in a disposable local PostgreSQL database. It starts Waitress on a temporary loopback port and blocks page requests to other origins. The browser never uses the staging owner's credentials. Check the aggregate evidence in `.runtime/docker/reports/browser-*.json`.

The browser exercises the benchmark link, ordinary sign-in, pending and patient permissions, a patient export, project help, researcher comparison, native-rate inputs, missing metadata, optional BiLSTM metadata, attribution, feedback, owner MFA and the contributor's updated review status. An owner marks the synthetic review uncertain. Separate disposable GPU tests cover approval, candidate promotion and rollback. These checks measure software behavior only.

## Verify the installed private release

Run the browser rehearsal first. The release check validates the latest browser result against the policy, test code, package lock, seven checkpoint hashes and required workflow steps. The private report records its digest for local consistency checks.

```powershell
& .\scripts\testing\Test-EcgRelease.ps1
# Also replay the most recent encrypted archive into disposable local PostgreSQL
& .\scripts\testing\Test-EcgRelease.ps1 -Restore
# Include post-boot task evidence, stable monitoring and the retained Docker image
& .\scripts\testing\Test-EcgRelease.ps1 -Continuity -Restore
```

Run after a fresh health check. The command inspects HTTPS, runs a local source scan, checks recovery evidence, hashes the seven feedback baselines, checks MIT-BIH benchmark evidence and compares each PTB-XL workflow report on HTTPS with the local verified report. It verifies form response headers on 8091 and HTTPS. The live check never creates an account, uploads data, starts a training job, promotes a model or writes to Supabase. The optional local restore uses the protected backup, checks its contents and removes the temporary PostgreSQL fixture. Preserve enough free space for the drill.

Read the newest `.runtime/staging/release-*.json` by timestamp, including its failed checks and warnings. Each invocation creates a separate file after the launcher preflight. The check waits up to 30 seconds for a scheduled poll to finish writing the health and alert files. The [enhanced check](PRIVATE_CONTINUITY.md#phase-7h-verification) allows an additional 15 seconds for the corresponding journal entry. Persistent mismatches, stale reports or pending delivery fail verification. A nonempty failed list blocks verification. Low disk space remains an explicit warning and keeps the scheduled monitor nonzero. Every report leaves public authorization disabled.

## Rollback and evidence

Use the [isolated rollback rehearsal](PRIVATE_CONTINUITY.md#rollback-rehearsal) first. It switches the web image only inside a disposable stack. The 7E image retained for comparison still has the HTML sign-in issue. Keep 7F as the active web release.

Before replacing the image, retain the current immutable ID, a rollback tag, verified image and HTTPS stamps and the matching configuration. Keep existing containers running while testing the candidate using `Verify` and `HttpsCheck`. The monitor may detect a temporary mismatch during image verification. Avoid active uploads and training when switching. Use the [GPU rehearsal](GPU_WORKER.md) for a new image. Review the resulting seven-job report, compare its image, HTTPS identity and baseline hashes, then pin the reviewed filename and SHA-256 in `tests/private_release.py`. Never repoint the evidence check to a file merely because it is the newest.

For the Phase 7F update the earlier local tag is `ecg-research:rollback-7e`. Its two verification stamps are in `.runtime/docker/reports/before-7f`. The prior image can reproduce the browser sign-in failure. Prefer a forward fix. For emergency rollback, use the commands below only with the original matching configuration, a verified idle staging site and the provisioned Windows account. Keep the newer tag and stamps for recovery.

```powershell
$old = '.runtime/docker/reports/before-7f'
$id = wsl.exe -d ECG-Docker-D --exec docker image inspect --format '{{.Id}}' ecg-research:rollback-7e
if (!$id -or $id -ne (Get-Content "$old/verified-image.txt") -or $id -ne (Get-Content "$old/verified-https.txt" -Head 1)) {throw 'Check rollback identity'}
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStop
# If the manual Docker site is running, stop it too
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Stop
wsl.exe -d ECG-Docker-D --exec docker tag ecg-research:rollback-7e ecg-research:phase7a
if ($LASTEXITCODE) {throw 'Tag change failed'}
Copy-Item "$old/verified-image.txt","$old/verified-https.txt" -Destination .runtime/docker/reports
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStart
# Only if the manual site was previously in use
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Start
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStatus
```

The Docker rollback leaves Windows source, accounts, backups, review history, GPU jobs and model releases unchanged. Repeat browser checks against the intended source before returning a previous version to use. For a model-only rollback, use the owner training dashboard and its versioned release history. Never restore a database to reverse an image or model selection.
