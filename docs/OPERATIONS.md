# Private ECG research operations

## Boundaries and rollout

This installation uses the existing Supabase project `ecg-research`, database `postgres`, with private staging tables under `ecg_staging`. The original `ecg_accounts` schema remains separate. The schemas share database capacity, backups and administrative access. Use synthetic examples in staging. Local tests create disposable PostgreSQL clusters under `.runtime/tmp`. The production cutover requires an accepted staging restore, account and contributor review, smoke tests through the intended edge and approval of the target. Stop old web and worker instances before cutover. Version 002 expires existing sessions and sends prior researchers through enrollment. Back up both the database and private artifacts before applying changes.

### Access this Windows staging installation

Migration 007 enables the administrative email alias on the existing owner record. Use the associated email or username with the same password and authenticator. App credentials confer no Supabase project membership. Migration 008 adds email verification and recovery.

1. In a private, interactive PowerShell 7 window under the Windows account that provisioned staging, change to the repository root on D and run `.\scripts\setup\Show-EcgStagingOwner.ps1`. Avoid terminal recording, transcription and screen sharing. Save the generated password in a password manager. Add the authenticator setup key as a time-based account with SHA-1, six digits and a 30-second period. Close the private window after enrollment.
2. Open [staging sign-in](http://127.0.0.1:8091/signin) on this computer. Enter your provisioned owner username, the password and a fresh authenticator code. Each code works once. Sign-in redirects to the [owner dashboard](http://127.0.0.1:8091/admin). Use the same hostname throughout.
3. If the web process has stopped, run `.\scripts\deployment\Start-EcgStaging.ps1` in a separate PowerShell window. Leave it running. Check [readiness](http://127.0.0.1:8091/api/ready). To process approved jobs, run `.\scripts\deployment\Start-EcgStaging.ps1 -Worker` in another terminal. Automatic batching starts disabled. Stop foreground processes with Ctrl+C.

The launcher uses Windows user-bound DPAPI files under the restricted, ignored `.runtime/staging` directory. Keep that directory private. Both the initial password and enrollment key can be recovered by this Windows user. After confirming enrollment and password-manager access, the owner can remove `password.dpapi` to retire local password display. The web service needs `otp.dpapi` for code verification. Use separate managed secrets and a different owner enrollment for production.

The launcher selects `ECG_DB_SCHEMA=ecg_staging` for both services. The web login belongs to `ecg_staging_runtime` and the job login belongs to `ecg_staging_worker`. Keep the schema outside the exposed Data API list. Staging and live worker advisory locks are distinct. For an authorized future staging upgrade, set `$env:ECG_DB_SCHEMA = 'ecg_staging'` in the migration terminal before invoking the runner with a migration URI. Without this setting the runner targets `ecg_accounts`. Never run the fresh-install commands below for the already provisioned staging owner. To take staging offline, stop only its worker and web processes and retain the schema and encrypted files for recovery.

### Transactional email and recovery

On this Windows installation, run the following from the repository root in private PowerShell 7. Have your mail provider’s SMTP host, port, verified sender, SMTP username and provider-issued SMTP password ready. Use a credential dedicated to this app. The setup command writes only a Windows user-encrypted configuration to `.runtime/staging/smtp.dpapi`. It does not send mail. Stop the previous staging web process before starting a new instance.

```powershell
.\scripts\setup\Set-EcgStagingMail.ps1
.\scripts\deployment\Start-EcgStaging.ps1
```

For a hosted web process, set the five `ECG_SMTP_*` secrets in [service.env.example](service.env.example) using the hosting secret manager. Use certificate-verified implicit TLS on 465 or mandatory STARTTLS on 587. Keep the credentials out of worker and migration environments. Missing configuration returns 503 for code requests. Existing sign-ins remain available. No codes appear on the page, in a URL, or in application logs. The verification code is a 128-bit random value shown as 32 hexadecimal characters. Paste it into the matching form. Requesting a fresh code replaces the previous one for that address and purpose.

Verify delivery with a controlled mailbox. Register a test patient, sign in on two devices, request a reset, check both sessions end and the password-change notice arrives, then sign in again. Check the provider's delivery events and spam placement. The local smoke test below captures outgoing messages in memory and cannot check provider acceptance or inbox placement. SMTP delivery uses a bounded in-process queue, so a restart can interrupt delivery. Retry using a new code after any outage. Configure alerts on the redacted delivery-failure log.

```powershell
$env:PYTHONPATH = (Resolve-Path .runtime/cuda).Path
$env:TMP = $env:TEMP = (Resolve-Path .runtime/tmp).Path
& .\.venv-local\Scripts\python.exe -m pytest -q tests/test_email_access.py tests/test_accounts.py tests/test_owner.py
& .\.venv-local\Scripts\python.exe -m tests.email_http_smoke
```

The owner alias must be independently confirmed when provisioning. Email recovery still requires MFA. After changing the initial owner password, the local enrollment helper can only display the obsolete initial password. If the authenticator is lost, use a separately secured backup of the enrollment key. If that is unavailable, require independent identity confirmation and a controlled administrative rotation of the web TOTP secret with all web processes stopped, owner sessions revoked and recovery challenges invalidated. Keep a private audit record and test the replacement before reopening access. No public MFA bypass is provided.

Keep schema 008 for rollback. If mail fails, suspend requests for new codes by removing the mail configuration and restarting the web process. Existing passwords and sessions continue to work. Do not revert to unrestricted username-only registration.

### Staging backup and recovery drill

Windows Task Scheduler runs **ECG Research - Daily staging backup** at 02:00 local time (India on the configured machine) and at sign-in. The task runs under the provisioning user with limited privileges. That Windows user must be logged on. If the PC was off or the user was signed out, the next available run catches up. A verified archive in the same 02:00-to-02:00 cycle suppresses duplicates only if its SHA-256 still matches. New concurrent task instances are ignored. Windows retries a failure up to three times at 15-minute intervals. The task has a 30-minute limit.

The job reads only the hosted `ecg_staging` schema using a dedicated PostgreSQL reader with a two-connection limit. The login URI is user-encrypted in `.runtime/staging/backup-url.dpapi`. The job does not load the administrative connection. Use PowerShell 7 under the same Windows user in the D-drive repository.

```powershell
$name = 'ECG Research - Daily staging backup'
Get-ScheduledTaskInfo -TaskName $name
Get-Content .runtime/staging/backups/status.json
Get-Content .runtime/staging/backups/last-verified.json
Start-ScheduledTask -TaskName $name
# To explicitly produce an additional archive in the current cycle
.\scripts\backup\Invoke-EcgBackup.ps1 -ForceBackup
```

Review the last success time as well as the task result. A missing or stale record, a nonzero result, or a run stuck in progress beyond 30 minutes requires investigation. The private `history.jsonl` records attempts. Free space below 1 GiB stops new backups. Failures leave previous verified archives in place. No automatic pruning is enabled. If a process was forcibly terminated, check for a leftover temporary PostgreSQL process or data directory before restarting. Never serve a partially restored database.

For a new staging installation only, install the matching PostgreSQL binaries without replacing the original project dependencies. Provisioning is a one-time administrative operation that creates a new restricted reader and a user-table read policy. Do not reprovision over an existing role or key. To reinstall a missing task when the encrypted key still exists, run only the installer.

```powershell
$env:TMP = $env:TEMP = (Resolve-Path .runtime/tmp).Path
$env:PIP_CACHE_DIR = (Resolve-Path .runtime/pip-cache).Path
& .\.venv-local\Scripts\python.exe -m pip install --only-binary=:all: --no-deps --target .runtime/pg17 postgresql-binaries==17.11.0
.\scripts\backup\Invoke-EcgBackup.ps1 -Provision
.\scripts\setup\Install-EcgBackupTask.ps1
```

To check an existing archive offline, use the filename in the last successful verification record. No Supabase login is required.

```powershell
$env:TMP = $env:TEMP = (Resolve-Path .runtime/tmp).Path
$env:PYTHONPATH = (Resolve-Path .runtime/pg17).Path
$entry = Get-Content .runtime/staging/backups/last-verified.json -Raw | ConvertFrom-Json
& .\.venv-local\Scripts\python.exe -m tests.staging_restore --verify $entry.file
if ($LASTEXITCODE) { throw 'Recovery drill failed' }
```

Each scheduled backup takes a consistent read-only snapshot of `ecg_staging` and creates a timestamped Windows user-encrypted archive under `.runtime/staging/backups`. It excludes session, email code and rate counter data. It restores only into a disposable loopback PostgreSQL cluster under the private staging directory. It checks all retained table fingerprints, empty transient tables, selected role permissions, user row security and retained source hashes. Hosted `pg_attver` column options are omitted only when replaying schema definitions on stock local PostgreSQL. The original archive retains them.

The drill has a 64 MiB staging limit including table indexes. Review capacity before collecting large waveform sets. Treat archives as private research data. Windows user-bound encryption depends on this profile. Backups are D-only by owner choice. Losing the profile or drive can prevent recovery. Model artifacts, external secrets, PostgreSQL login credentials and other schemas require separate backups. Reconcile withdrawals before any real restore. To pause scheduling use `Disable-ScheduledTask -TaskName $name` and to resume use `Enable-ScheduledTask -TaskName $name`. Pausing leaves the reader and all archives intact.

### Access rules

| Principal | Access |
|---|---|
| Anonymous | Public project pages, aggregate benchmark evidence and model catalog, account forms, liveness and readiness |
| Patient | Dashboard, own patient prediction response, waveform and local project guide |
| Pending researcher | Application status, resubmission, sign-out |
| Verified researcher | Detailed predictions, client-side exports, supported explanations, save and track own reviews, withdraw consent |
| Suspended account | Public resources only. Sessions are revoked |
| Owner | Authenticator sign-in, credential checks, review decisions, job controls and release history |
| Worker | Approved view, job state and automatic batching flag. Separate OS identity and PostgreSQL login |

The public gateway can further restrict all non-probe pages. Clinical responses use server-resolved permissions. Opaque sessions last 12 hours. Owner mutations, credential records, review details and job reports require sign-in within 10 minutes. Sign out and sign in with the next authenticator code to renew. A submitted role is an application choice. The unique owner is provisioned privately.

## Fresh installation in a dedicated database

Use PowerShell 7 in the project root. Follow the [dependency setup](REFERENCE.md#run-the-dashboard-on-windows) first. Inject only the relevant values from [service.env.example](service.env.example) into each process. Keep the private schema `ecg_accounts` outside Supabase's exposed schemas. Remote PostgreSQL connections use certificate verification. Supply a trusted CA using the URI sslrootcert option when required.

Use an administrative connection to the approved staging database with schema ownership and role administration privileges. The migration runner applies the numbered SQL files under a transaction lock and maintains a ledger. Use this single migration path for this release.

```powershell
$py = (Resolve-Path '.venv-local/Scripts/python.exe').Path
$env:ECG_MIGRATION_DB_URL = Read-Host 'Staging migration PostgreSQL URI' -MaskInput
& $py -m api.account_db
```

The migrations define two group roles. Create fresh login roles through the database administrator, set independent passwords via a protected prompt, and grant membership. For example, with psql on the staging database run

```sql
CREATE ROLE ecg_web_login LOGIN CONNECTION LIMIT 12;
CREATE ROLE ecg_worker_login LOGIN CONNECTION LIMIT 2;
GRANT ecg_runtime TO ecg_web_login;
GRANT ecg_worker TO ecg_worker_login;
\password ecg_web_login
\password ecg_worker_login
```

The worker needs a direct connection or session pooler for its advisory lock. Use distinct passwords and keep migration credentials out of both services. Use the runtime login for ECG_SUPABASE_DB_URL. The server refuses a superuser, RLS bypass role or worker membership. [PostgreSQL roles](https://supabase.com/docs/guides/database/postgres/roles) · [RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)

Generate a random 20-byte secret in a password manager encoded as 32 uppercase base32 characters. Enroll the same secret privately in an authenticator with SHA-1, six digits and a 30-second period. Store it as ECG_OWNER_TOTP_SECRET in the web secret manager. The owner command prompts locally for a new password and one code. A second owner or an existing username is rejected.

```powershell
$env:ECG_OWNER_TOTP_SECRET = Read-Host 'Owner TOTP secret' -MaskInput
& $py -m api.owner (Read-Host 'New owner username') --email (Read-Host 'Confirmed owner email')
Remove-Item Env:ECG_MIGRATION_DB_URL,Env:ECG_OWNER_TOTP_SECRET
```

For recovery, the database administrator verifies the owner independently, revokes that user's sessions, replaces the secret across instances, resets last_otp to -1 and confirms a new sign-in. Rotate credentials and invalidate all sessions during a suspected compromise.

## Web process

Use the model paths in [Windows setup, step 3](REFERENCE.md#run-the-dashboard-on-windows). Supply independent random high-entropy receipt and training keys of at least 32 characters through managed secrets. Share the receipt key across all instances. Rotation expires outstanding receipts. The training key belongs only in the worker. The same protected artifact tree must be visible to both processes. Grant the web identity read access to evaluation files only. Keep snapshots, raw data and signing secrets private.

```powershell
$py = (Resolve-Path '.venv-local/Scripts/python.exe').Path
$env:ECG_SUPABASE_DB_URL = Read-Host 'Web login URI' -MaskInput
$env:ECG_RECEIPT_SECRET = Read-Host 'Shared receipt secret' -MaskInput
$env:ECG_OWNER_TOTP_SECRET = Read-Host 'Owner TOTP secret' -MaskInput
$env:ECG_CANDIDATE_DIR = Join-Path $PWD '.runtime/candidates'
& $py -m api.serve --port 8080
```

The local site is at [ECG Research](http://127.0.0.1:8080). Browser POSTs use the session-bound form token, sent as X-CSRF-Token for API requests. scripts\deployment\Open-EcgSession.ps1 attaches it after sign-in. Upload CSV or the [project XML schema](REFERENCE.md#ecg-research-xml). Keep filenames, example IDs and context de-identified.

## Credential checks

Open **Owner dashboard → Credential checks** within ten minutes of MFA sign-in. Filter by status and expand the recent checks to see who recorded each finding, the source, UTC time and private rationale. The applicant sees their own status and any requested field correction. Private notes and competing claims stay in the owner view.

In /admin open Credential checks. For India this release collects the State Medical Council registration number as text. Check name, jurisdiction, council, number and available license status against the [National Medical Register](https://upir.nmc.org.in/search-doctor), [Indian Medical Register](https://nmc.org.in/information-desk/indian-medical-register) or issuing council. The process is manual. Resolve duplicate claims privately. Record the public register and conclusion, then separately confirm the holder using independently obtained institutional contact details or owner-inspected identity evidence. Record only the verification method. Discard transient proof after inspection.

1. Record the registry comparison. Use ambiguous for spelling variations, missing for absent entries and unavailable for outages. All keep access pending. For a correctable form error select **Correction requested** and the field. A decline permits a fresh application. Neither outcome grants access.
2. Record an active match only after the registry details agree. Then select the independent holder-confirmation method. Record how the holder was verified without uploading evidence or retaining document numbers. A verified mailbox alone cannot establish identity. Review competing claims explicitly. Resolve an existing active claim before approving another account with that registration.
3. Use **Re-verification required** when credentials change or a new check is due. An applicant can also edit and resubmit. All edits require both checks again. Each decision signs out the applicant. A stale form must be refreshed before continuing.
4. Use confirmed mismatch or official license suspension only with confirmed findings. This suspends access, flags affected approvals and invalidates dependent jobs. To lift a suspension record a documented reason, reopen the case, repeat both verification steps and explicitly revalidate each affected feedback approval. Restrict audit access and apply the institution's approved retention schedule.

Migration 009 adds a private notification outbox. A submission queues one receipt for the applicant and a review alert for the application owner. The verified applicant email and the administratively configured owner alias determine recipients. The SMTP sender is configured separately. Registry checks, corrections, declines, approval, suspension and re-verification queue applicant updates. Only a fixed message is sent. Private reasons, names, registration numbers, source evidence, predictions and documents are excluded.

The Waitress service checks the outbox at startup, on a local change and at least once per minute when idle. Failed deliveries retry after one and two minutes. A five-minute lease permits recovery from an interrupted send. Superseded pending notices are skipped. SMTP acceptance is recorded as sent. As with any external SMTP call, a crash after acceptance can result in a duplicate. Check delivery status on the current revision and use **Retry** for failed or unlinked notifications after fixing SMTP or linking the account email. Missing mail settings leave jobs queued. The owner can review applications during an outage. Restoring a backup must never replay past mail.

Run these checks in a fresh PowerShell session at the project root. They use disposable PostgreSQL clusters, simulated email delivery and the local Python environment. No real doctor or SMTP credential is needed.

```powershell
$env:TEMP = $env:TMP = (Resolve-Path .runtime/tmp).Path
$env:PYTHONPATH = (Resolve-Path .runtime/pg17).Path
$py = (Resolve-Path .venv-local/Scripts/python.exe).Path
& $py -m pytest -q tests/test_credential_mail.py tests/test_governance.py tests/test_queue.py tests/test_accounts.py tests/test_email_access.py tests/test_deployment.py
& $py -m pytest -q tests/test_owner.py tests/test_staging_schema.py tests/test_daily_backup.py
node tests/test_credential_frontend.cjs
```

## Feedback, training and deployment

A researcher selects a specific result and explicitly consents to source retention. A one-hour account-bound receipt covers the exact bytes, model, context, preprocessing, decision and input. A single transaction stores private PostgreSQL bytea, review and audit event. Repeating the identical submission returns its existing ID. My reviews shows the author's records and supports withdrawal.

In [Feedback queue](http://127.0.0.1:8091/admin#queue), inspect the registered author, verification, original result, quality, labels, related reviews and audit history. Open **Correct labels**, set the reviewed values and save a private reason. Unreviewed labels stay unknown. Review the new saved revision before using the separate approval form. A general verdict alone never creates a training target. Use the flagged filter after a suspension. Revalidate each affected approval after the contributor completes verification again.

Confirm independent labels and enter stable pseudonymous 64-character lowercase hex keys from a controlled linkage service for the patient and recording. Use the same patient key across recordings, the same recording key across rates, and exclude any known official subject overlap. Keep the linkage key, identifiers and patient notes outside this system. The software checks physical hashes and recording keys. Protection against renamed or modified signals depends on independent lineage verification. Never derive targets solely from the model.

### Check eligibility and run a batch

Migration `202612130010_review_batches.sql` adds a limited approval projection, a worker check-in and job evidence. The dashboard counts unique patients after grouping. These are preliminary counts until the worker re-parses source bytes, verifies file hashes, checks official overlap and applies the same patient and class rules again. Incomplete PTB-XL targets can contribute to training only. The minimum distinct subjects by partition are shown below.

| Task | Training | Selection | Calibration | Threshold fitting | Evaluation |
| --- | ---: | ---: | ---: | ---: | ---: |
| PTB-XL per rate | 10 | 5 | 5 | 20 | 10 |
| MIT-BIH | 10 | 5 | 5 | — | 10 |

PTB-XL requires positives and negatives per label in training and evaluation plus ten patients per outcome per label for threshold fitting. MIT-BIH requires all five classes in training and evaluation. The fixed subject hash allocates 60/10/10/10/10 percent in expectation. MIT-BIH leaves the threshold partition unused. Real collections may need substantially more subjects to satisfy every condition.

Open **Training runs**, check the last worker contact and queue a baseline. A blocked run reports what is missing. Corrections and withdrawals can invalidate earlier runs. A new set of approvals creates a new job. Retry a failed or blocked job with the same configuration and approvals. A retry writes to a fresh attempt directory. The owner can enable automatic batching explicitly. Only configurations passing the preliminary checks are scheduled automatically. An idle worker polls every 30 seconds. A long evaluation can delay the next check-in.

Compare held-out accuracy, F1, log loss, Brier score, calibration and support. Check the full report and source versions before promoting. A promotion requires recent owner MFA, the displayed checkpoint digest and the current release revision. Deployment checks the report, protocol, checkpoint, baseline and active approvals. A duplicate or stale release decision returns 409. To revert, open the currently selected candidate and choose **Restore frozen baseline**. Review the release history. No automatic promotion is available.

### Windows staging worker

The scheduled worker uses the provisioning user's limited interactive Windows identity and a separate PostgreSQL login. Only the worker database credential and training key are injected into Python. It runs while that user is signed in. For unattended production, provision a dedicated OS identity with access only to worker secrets, read-only baselines and the private candidate volume. Process isolation on the staging machine relies on the provisioning account.

```powershell
# Install once from the project root. The task starts immediately and at sign-in.
& .\scripts\setup\Install-EcgWorkerTask.ps1
$name = 'ECG Research - Private staging worker'
Get-ScheduledTask -TaskName $name
Get-ScheduledTaskInfo -TaskName $name
# Maintenance only. Wait for active jobs to finish first.
Stop-ScheduledTask -TaskName $name
Start-ScheduledTask -TaskName $name
```

For a manual installation use `& .\scripts\deployment\Start-EcgStaging.ps1 -Worker` without the scheduled task. Disable automatic batching before maintenance. A database advisory lock prevents simultaneous claims. After an interruption, the next poll marks unfinished jobs failed for manual retry. Restores omit the worker check-in and notification outbox. Reconcile approvals, withdrawals, snapshots and candidate files before restarting a restored service. The database backup does not include private model files. Never expose the candidate volume through static routes.

Start the worker from the project root under a dedicated service identity. Use a process supervisor for restart after machine or service failure.

```powershell
$py = (Resolve-Path '.venv-local/Scripts/python.exe').Path
$env:PYTHONPATH = (Resolve-Path '.runtime/cuda').Path
$env:ECG_WORKER_DB_URL = Read-Host 'Worker session URI' -MaskInput
$env:ECG_TRAINING_SECRET = Read-Host 'Private snapshot signing key' -MaskInput
$env:ECG_CANDIDATE_DIR = Join-Path $PWD '.runtime/candidates'
& $py -m api.worker --device cuda:0
```

Use `--once` to claim at most one job. Start an explicit batch in Training runs or enable automatic batching for the seven waveform baselines. Job identity includes the training configuration and current approval IDs and versions. Inspect blocked reasons and the [coverage requirements](REFERENCE.md#review-and-retraining). The worker takes at most 2,000 approved records per dataset and 512 MiB of source data per snapshot. Larger cohorts need a reviewed capacity change. GPU preflight and label coverage checks precede fitting. Retry an interrupted run from the dashboard. Each attempt writes a distinct directory under the job ID. Versioned manifests, raw files and fitted checkpoints are sensitive research artifacts.

Each candidate uses the existing paired waveform seed 42 PTB-XL or MIT-BIH baseline, two fine-tuning epochs, development calibration and separate test evaluation. Inspect the job report including test support, log loss and calibration before promoting. PTB-XL releases appear as an explicit ECG-only researcher choice for their exact architecture and rate. The selected metadata workflow remains separately benchmarked. MIT-BIH switches only when the serving baseline hash matches. New candidates have no verified attribution maps. Restore the frozen baseline from the job page. Release history is retained. Changes to reviewed targets and withdrawal invalidate prior dependent jobs and block serving those candidates.

Withdrawal clears the final retained copy of bytes in the sources table once all reviews sharing the hash have withdrawn. The audit trail and invalidated artifacts require a separate retention schedule. Restrict artifact access immediately, locate affected snapshots by review ID, purge expired copies under institutional policy and reapply withdrawals after any restore. Review deletion requirements for prediction payloads, credentials and backup copies before accepting real data.

## Legacy recovery

Freeze old SQLite writes, take a consistent SQLite backup using the backup API, preserve the original and reviewer codes, and record the database hash. Run the offline export against a private, isolated copy using its old curator key. Dry-run reconciliation by checking source SHA-256 values, request IDs, reviewer aliases, labels, review history and consent against the original. Record unmatched rows and counts. A historical alias requires owner reconciliation with a verified account. Require renewed permission, a fresh signed submission and an independent owner decision before inclusion. The live worker accepts only the current PostgreSQL approval view. Retain the legacy copy for rollback per the approved retention period.

## Project help

The [project help page](http://127.0.0.1:8091/help) and `POST /api/chat` require an active session. The web app rechecks database status and protects chat with the same CSRF token as account forms. Patients use local help. The guide for verified researchers adds attribution, credential and review instructions. The owner guide adds credential adjudication, patient coverage and deployment. The owner setting requires recent MFA. Disabling it switches subsequent questions to local help without a restart.

The reviewed passages in `api/help_library.py` summarize project documentation, model cards and workflow instructions. Update them when changing an upload contract or workflow. Chat accepts one printable question of at most 320 characters. Each request stands alone. The browser keeps up to five turns in memory, clears them on page exit and provides a clear button. There is no conversation database. Do not log request bodies at the proxy, app or provider client.

The optional [Google Gen AI SDK](https://ai.google.dev/gemini-api/docs/libraries) receives only approved topic words and up to four role-appropriate passages. It can choose up to two passage IDs. The server verifies the entire selection and supplies the text and local citations. No model-supplied HTML, URLs, tools or arbitrary output are executed. An unsupported question receives a scope or documentation message. Provider errors and timeouts fall back to the local guide. Each call has a 12-second application deadline, a 10-second SDK timeout (the shortest deadline accepted by the live provider during testing), one attempt and a 256-token output cap. The browser waits up to 20 seconds. Two requests may be in flight per web process. The shared service limits chat to 6 per minute and 50 per day per account, 20 per minute and 150 per day per IP, and 80 per minute and 500 per day site-wide. These are request limits, not a spending guarantee.

### Optional professional Gemini setup

Reviewed on 14 December 2026. [Google's terms](https://ai.google.dev/gemini-api/terms) limit use to professional or business purposes and exclude clinical practice, medical advice, and sites directed to or likely to be accessed by minors. Keep the consumer or mixed-audience site local. The standard Windows staging launcher clears provider settings. Restrict the entire professional deployment to authorized adults before setting the eligibility flag. A registration choice or credential check by itself does not establish age or permitted use. Verify [service regions](https://ai.google.dev/gemini-api/docs/available-regions), institutional approval, data tier and current terms. Google requires paid services when making a client available in the EEA, Switzerland or UK.

1. Follow [Google's API key guidance](https://ai.google.dev/gemini-api/docs/api-key) to create a separate project key in [AI Studio](https://aistudio.google.com/apikey). Restrict the credential to the intended Gemini API and use project quotas and billing alerts. Choose an available [Gemini text model](https://ai.google.dev/gemini-api/docs/models) that supports structured JSON through generateContent.
2. Inject the three settings below into the dedicated web service only. The app does not automatically import Gemini values from a repository `.env` file. Never put the credential in a browser, database feature flag, worker, support message or tracked file.
3. Run the optional test in a private server shell. It makes one potentially billable call with synthetic CSV keywords. It does not save a key or change the owner setting. The normal automated tests replace the network transport.

```powershell
# Only in the separately secured adult professional environment
$py = (Resolve-Path .venv-local/Scripts/python.exe).Path
$env:ECG_GEMINI_PROFESSIONAL_ONLY = '1'
$env:ECG_GEMINI_MODEL = Read-Host 'Supported Gemini text model ID'
$env:ECG_GEMINI_KEY = Read-Host 'Gemini API key' -MaskInput
& $py -m api.check_gemini --probe
if ($LASTEXITCODE) { throw 'Check provider setup before enabling Gemini' }
# With the other restricted web settings already injected
& $py -m api.serve --port 8092
```

4. After a successful probe sign in as owner and open **Owner dashboard → Services → Enable Gemini project help**. Check the Gemini-assisted status and ask about CSV uploads. Verify a source link. The test command checks connectivity, while the owner switch controls interactive use. To roll back, disable the switch, remove the credential from all web instances and restart them. Rotate the credential in Google if needed.

### Private Windows verification

The saved key in `.runtime/staging/gemini.dpapi` is encrypted for the Windows account that provisioned it. Keep the directory and file restricted to that account and outside version control. Run these optional checks from the repository root in PowerShell 7 as that user. The launcher decrypts the key for the test process only. The mixed-audience staging launcher does not load this key.

```powershell
# One potentially billable selection using fixed CSV keywords
& .\scripts\testing\Test-EcgGemini.ps1 -Mode Probe
# Up to three potentially billable selections through the Flask test client
& .\scripts\testing\Test-EcgGemini.ps1 -Mode Integration
```

Both default to `gemini-3.1-flash-lite`. To test another supported model, pass `-Model` and its model ID. Integration creates disposable PostgreSQL accounts, checks the owner switch, tests researcher and owner citations and confirms zero provider calls for patient, personal medical and private-data cases. It never changes hosted settings or exposes a listener. If checks fail, inspect the sanitized failure category or test line and check [project limits](https://aistudio.google.com/rate-limit) before repeating. The tests do not measure sustained service availability or establish billing limits.

Run offline checks with the project virtual environment and PostgreSQL binaries on D.

```powershell
$env:TEMP = $env:TMP = (Resolve-Path .runtime/tmp).Path
$env:PYTHONPATH = (Resolve-Path .runtime/pg17).Path
& .\.venv-local\Scripts\python.exe -m pytest -q tests/test_help.py tests/test_help_http.py tests/test_runtime.py
& .\.runtime\node\node.exe tests/test_help_frontend.cjs
```

## Edge, monitoring and recovery

Follow the [Phase 6 runbook](PRODUCTION.md) for the proxy secret, client certificate, private event files, scheduled checks, dependency scans and release gates. A successful local rehearsal validates the origin configuration only.

Keep Waitress on loopback. For a public environment configure an exact HTTPS ECG_PUBLIC_ORIGIN and separate gateway ECG_USERNAME and ECG_PASSWORD. Use a managed DDoS and WAF service, authenticated origin TLS and provider-only firewall rules. Adapt the [proxy example](edge.nginx.example) to the actual provider, hostname, certificate chain and trusted address ranges. Overwrite forwarded headers. Disable cache and request body logging. Block compressed uploads, cap bodies at 4 MiB and limit methods, connections and timeouts. The app applies smaller contract-specific limits and disables XML entities. Verify gateway denials, quota responses and retry headers, origin isolation, TLS, secure cookies, timeouts and synthetic uploads through the real staging edge before opening public traffic. [OWASP authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) · [Availability guidance](https://cheatsheetseries.owasp.org/cheatsheets/Denial_of_Service_Cheat_Sheet.html)

Collect redacted endpoint, status, latency and saturation counts only. Alert on repeated 401/403, sustained 429/503, failed or stalled jobs, low disk and backup failures. Restrict audit and backup privileges, encrypt backups and test restoration to a separate staging database. Verify account counts, artifact digests, receipt invalidation and withdrawals, then revoke restored sessions before reconnecting. For release rollback stop traffic and workers, restore a compatible code and database pair from the restricted backup, reconcile intervening changes and repeat access checks. Keep legacy self-registration privileges disabled.

## Verification on D:

```powershell
$py = (Resolve-Path '.venv-local/Scripts/python.exe').Path
$env:TMP = $env:TEMP = (Resolve-Path '.runtime/tmp').Path
$env:PYTHONPATH = (Resolve-Path '.runtime/cuda').Path
& $py -m pip check
& $py -m pytest -q tests --tb=short
& .\.runtime\node\node.exe --test tests/test_attribution_frontend.cjs tests/test_waveform_frontend.cjs
& $py -m tests.feedback_smoke
$evidence = Join-Path $env:TMP ("waitress-" + [guid]::NewGuid() + ".json")
& $py -m tests.production_http_smoke --checkpoint runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth --fixture runs/phase6-smoke/ptbxl.csv --out $evidence
```

Run the deployment environment's dependency advisory and secret scanners before release. Keep reports private. The local synthetic GPU suite removes its temporary artifacts on exit.
