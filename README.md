# AI-Powered-ECG-Interpretation

## Windows quick start

After the [Windows prerequisites](docs/LAPTOP_SETUP.md), open PowerShell in the project folder on D. The local demo uses synthetic data and an ephemeral Patient account. Choose the command for your current step.

| Action | Command |
| --- | --- |
| First setup and launch | `.\setup.ps1` |
| Start an installed demo | `.\start.ps1` |
| Inspect the demo | `.\status.ps1` |
| Stop and discard the demo session | `.\stop.ps1` |

Open [the local demo](http://127.0.0.1:18092/signin) with the credentials printed at startup. On a provisioned private host, use PowerShell 7 and `.\status.ps1 -PrivateHttps` to check port 8443. See the [script guide and scheduled task upgrade](scripts/README.md) for advanced operations.

## Download the project, models and datasets

Install Git and Python 3.10 or newer for the downloader. Run this single line in a new parent directory on D using PowerShell. It creates `AI-Powered-ECG-Interpretation` and restores every data batch. The application dependencies are installed separately.

```powershell
git clone --no-tags --depth 1 --single-branch --branch main https://github.com/kusan-139/AI-Powered-ECG-Interpretation.git AI-Powered-ECG-Interpretation; if ($LASTEXITCODE -eq 0) { Set-Location AI-Powered-ECG-Interpretation; python -B tools/fetch_ecg_data.py }
```

Already cloned the project? From the project root run `python -B tools/fetch_ecg_data.py`. The command resumes from matching files, places both studies under `data/` and restores training manifests under `prepared/`. Use `--raw-only` to skip the derived files. The trained models and reports come with `main`. No GitHub login or Git LFS is required for a public download.

Read the [manual batch instructions and verification steps](docs/DOWNLOAD.md) and [dataset licenses](data/NOTICES.md). A clean checkout excludes the host's accounts, credentials, private uploads, operating environments and Docker disk. Follow the [fresh laptop guide](docs/LAPTOP_SETUP.md) to configure a new environment before using host-only commands below.

**Hosting the demo on this Windows PC?** Follow [ngrok enrollment, Docker startup and Vercel Drop](docs/NGROK.md). From the project root, the following single command checks the local stack, saves credentials at a hidden prompt on first use, and prepares the static page. Public activation is a separate opt-in.

```powershell
& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\setup\Setup-EcgTunnel.ps1
```

**Opening an invitation?** Follow the [visitor sign-in and sample upload guide](docs/VISITOR.md). Visitors need only a browser and their invitation and ECG account.

**Phase 8B · [Free ngrok HTTPS, automatic startup and Vercel](docs/NGROK.md)** — The original D-drive installation can run an isolated end-to-end rehearsal with `& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Check`. The separate Windows recovery task stays inactive until explicit activation. The offline test never publishes the app. Use only synthetic ECGs and test accounts for this demonstration.

Once connected, follow the [private credential index and live HTTPS checks](docs/NGROK.md#local-credential-index-and-repeatable-https-check). Run `& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\testing\Test-EcgPublicLink.ps1` to check the invitation, sign-in page and model availability. Add the verified production origin to the local index to include the Vercel page.

**Phase 8A · [Docker gateway and Cloudflare Tunnel](docs/GATEWAY.md)** — Run the isolated offline check on the original D-drive installation with `& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\deployment\Invoke-EcgGateway.ps1 -Action Check`. No public route is configured. This check does not need a domain or Cloudflare credentials.


For a shareable address see [Vercel setup and application hosting](docs/VERCEL.md). Deploy only the separate link page to Vercel. Keep the project, model evidence, .env and backend credentials private. For the original owner's installation see [private HTTPS](docs/PRIVATE_HTTPS.md).

**Phase 7M Windows restart verification** records the full Windows boot, scheduled Docker startup, two health checks and private release report. After signing back in, leave Docker closed and follow the [restart verification guide](docs/PRIVATE_CONTINUITY.md#phase-7m-windows-restart-verification).

**Phase 7L unattended Docker startup** uses the existing signed-in Windows health task and the dedicated D-drive engine. See the [cold-start guide](docs/PRIVATE_CONTINUITY.md#phase-7l-unattended-docker-startup) for status, the controlled outage test and verification.

**Phase 7K scheduled monitoring** records stage timings for the last 48 checks on D. The Windows task runs every five minutes with a four-minute safety limit. See [monitor deadlines and diagnostics](docs/PRIVATE_CONTINUITY.md#phase-7k-monitor-deadlines-and-diagnostics) for the update command and how to verify recovery.

**Phase 7J private HTTPS performance** keeps [localhost](https://localhost:8443/signin) on the same certificate and supports IPv6 and IPv4 loopback. Run `& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\testing\Test-EcgLatency.ps1` from the repository on D for the [connection and actual prediction checks](docs/PRIVATE_HTTPS.md#phase-7j-connection-and-prediction-timings).

**Phase 7I sleep and restart checks** track the Windows startup event, the latest recorded wake and gaps between scheduled checks. Use `& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts` to inspect the private history. Review the [wake and restart procedure](docs/PRIVATE_CONTINUITY.md#phase-7i-wake-and-restart-checks) before running release verification.

**Phase 7H private verification** records scheduled recovery checks on D and verifies the retained rollback image. From the D-drive repository, run the [isolated software suite and continuity checks](docs/PRIVATE_CONTINUITY.md#phase-7h-verification) in sequence. The enhanced release check needs two healthy scheduled polls, a completed restart exercise from an earlier boot and the original private Windows account.

**Phase 7G private continuity** covers [Docker rollback, restart checks and D-drive safeguards](docs/PRIVATE_CONTINUITY.md). All three scheduled tasks use the signed D-drive PowerShell installation. For a service check run `& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\testing\Test-EcgRestart.ps1`. The retained 7E image has a known browser sign-in issue. Keep the verified 7F web image active.

**Phase 7F private release** adds [release and rollback checks, Windows alerts and an isolated browser rehearsal](docs/PRIVATE_RELEASE.md). In PowerShell 7 from the D-drive repository, use `& .\scripts\monitoring\Test-EcgHealth.ps1 -ShowAlerts` for local history, `& .\scripts\testing\Test-EcgRelease.ps1 -Restore` for release verification with a temporary database restore and `& .\scripts\testing\Test-EcgBrowser.ps1` for the synthetic end-to-end UI test. The [private sign-in page](https://localhost:8443/signin) uses a local self-signed certificate.

**Phase 7E private recovery** is enabled on this Windows account. While signed in, the existing five-minute health task can start [private HTTPS](https://localhost:8443/signin) and the [Windows app on 8091](http://127.0.0.1:8091/signin). The Docker HTTP site on 8092 stays manual. See [recovery and maintenance](docs/PRIVATE_HTTPS.md#automatic-recovery) before stopping a service. A low-space alert on D keeps the health command at exit code 1 even when the sites work.

**Phase 7D GPU worker** uses Windows CUDA to train reviewed-feedback candidates and the private Docker HTTPS service to evaluate their serving behavior. The [GPU worker guide](docs/GPU_WORKER.md) explains the split, readiness requirements, synthetic rehearsal, and rollback. In PowerShell 7 from the D-drive project, run `& .\scripts\deployment\Start-EcgStaging.ps1 -CheckWorker` for a read-only check. Run `& .\scripts\deployment\Start-EcgStaging.ps1 -RehearseWorker` to exercise the isolated queue. Neither command submits jobs to Supabase.

**Phase 7C private HTTPS** is available at [https://localhost:8443/signin](https://localhost:8443/signin) while the TLS stack is running. Use your staging account. The local certificate is self-signed. Read the [private HTTPS guide](docs/PRIVATE_HTTPS.md) for verification, browser trust, startup and rollback. The public site remains disabled.

```powershell
# Run from the repository on D in PowerShell 7
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStatus
# For a new installation, after Build and Verify
# & .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsCheck
# & .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStart
```

**Phase 7B capacity checks** use the verified image, a disposable database, and three CPU and RAM limits. Run `& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Benchmark` from PowerShell 7 on D. The [capacity report](docs/CAPACITY.md) covers timing, memory, busy responses, and limitations. The existing private web instance stays up.

**Phase 7A Docker** runs on [127.0.0.1 port 8092](http://127.0.0.1:8092/signin) using the existing project-local `ECG-Docker-D` engine. See the [Docker guide](docs/DOCKER.md) for requirements, checks, storage, and rollback. Use PowerShell 7 at the project root on D.

```powershell
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Build
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Verify
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Start
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Status
# To take down only the Docker web service
# & .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Stop
```

If the verified container is already running, use `Status`. For an update, build and verify first, then stop the previous instance and start the new one. The two private web apps share the staging database and browser cookies on 127.0.0.1. Use separate browser profiles when testing both.

**Private staging** is available on [this computer](http://127.0.0.1:8091/signin) when the Windows web process is running. The [owner dashboard](http://127.0.0.1:8091/admin) shows service health, the last check time and five-minute request counts. Run `& .\scripts\monitoring\Test-EcgHealth.ps1` in PowerShell 7 to refresh. The [Phase 6 release guide](docs/PRODUCTION.md) covers HTTPS verification, isolated access, monitoring and rollout gates. Public hosting is still pending.

This project provides a browser dashboard, a prediction API, and a reproducible pipeline for studying two ECG classification tasks. PTB-XL predicts diagnostic superclass annotations for a 10-second ECG. MIT-BIH classifies one presegmented beat. Both are research tools.

- [Run the dashboard](#run-the-dashboard-on-windows)
- [Train and predict with the selected PTB-XL inputs](#selected-ptb-xl-workflow)
- [Reproduce the paired PTB-XL study](#paired-ptb-xl-study)
- [Review ECGs and evaluate feedback](#review-and-retraining)
- [Phase checklist and verified artifacts](RESEARCH_CHECKLIST.md)
- [What works today](#what-works-today)
- [Prepare data and retrain](#prepare-versioned-datasets)
- [Upload formats and API](#research-upload-api)
- [Model card and evidence](#research-documentation)

## Run the dashboard on Windows

Open the project folder that contains `README.md`, `requirements.txt`, `api`, and `runs`. In File Explorer, click the address bar, type `powershell`, and press Enter. Run each line in PowerShell and press Enter after it.

### 1. Check the project runtimes

```powershell
.\.runtime\python\python.exe --version
.\.runtime\node\node.exe --version
```

This Windows workspace has Python and Node.js inside `.runtime` on D:. For a fresh checkout, install Python 3.14 into `.runtime\python` and place `node.exe` in `.runtime\node`. Node.js runs the frontend regression tests.

### 2. Install dependencies once

```powershell
if (!(Test-Path '.venv-local\Scripts\python.exe')) {
    .\.runtime\python\python.exe -m venv .venv-local
}
New-Item -ItemType Directory -Path '.runtime\tmp' -Force | Out-Null
$env:TEMP = (Resolve-Path '.runtime\tmp').Path
$env:TMP = $env:TEMP
.\.venv-local\Scripts\python.exe -m pip --isolated --require-virtualenv --cache-dir '.runtime\pip-cache' install -r requirements.txt
$env:Path = "$((Resolve-Path '.venv-local\Scripts').Path);$((Resolve-Path '.runtime\node').Path);$env:Path"
```

The Python packages live in `.venv-local\Lib\site-packages`. The commands also direct pip's cache and temporary files into the project. The last line selects the local versions of `python` and `node` for the training and verification commands in this PowerShell window.

### 3. Tell the app where the trained models are

Run these lines in the same PowerShell window. The study directory supplies the paired PTB-XL selectors and reports. The other paths keep the original reference endpoints and MIT-BIH available. Serving uses the local CPU environment. Configure private accounts, review storage and signing secrets first using [Operations](docs/OPERATIONS.md).

```powershell
$env:PYTHONPATH = $null
$env:ECG_WORKFLOW_DIR = (Resolve-Path 'runs/ptbxl/workflow-v1' -ErrorAction Stop).Path
$env:ECG_STUDY_DIR = (Resolve-Path 'runs/ptbxl/paired-v1' -ErrorAction Stop).Path
$env:ECG_PTBXL_CHECKPOINT = (Resolve-Path 'runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth' -ErrorAction Stop).Path
$env:ECG_MITBIH_CHECKPOINT = (Resolve-Path 'runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth' -ErrorAction Stop).Path
```

### 4. Start the server

Configure [Supabase account storage](#connect-supabase-account-storage) before accepting registrations.

```powershell
.\.venv-local\Scripts\python.exe -m api.serve --port 8080
```

Wait until PowerShell shows `ECG WSGI server listening on loopback port=8080`. Leave that window open while using the dashboard. Press **Ctrl+C** in that window to stop the server. Repeat steps 3 and 4 in a new PowerShell window. The [prediction catalog](http://127.0.0.1:8080/api/workflow) shows which checkpoints have matching evidence.

### 5. Open the dashboard and try an example

1. Open the [project page](http://127.0.0.1:8080) for the dataset download links, model descriptions, and frozen benchmark results. Open [Features](http://127.0.0.1:8080/features) for the dashboard capabilities. Click **Try now** to open the [dashboard](http://127.0.0.1:8080/dashboard) and choose PTB-XL or MIT-BIH.
2. Choose the format under **ECG Source**, enter an example ID such as `demo-1`, and attach the matching fixture below. Enter the file’s sampling rate and select its waveform type. For CSV, choose the voltage unit.
4. The server checks current permissions on every request. Patients receive a summary and waveform. Researchers receive scores, thresholds, explanations and review tools after credential and holder verification.
4. The role saved at registration selects the prediction view. Patient accounts receive a plain-language summary and waveform. Researcher / Doctor accounts receive scores, thresholds, model details and the existing research tools. Printing and JSON downloads follow the signed-in role.

### Register and sign in

Configure [transactional email](docs/OPERATIONS.md#transactional-email-and-recovery) and migration 008 first. The standard local web port is 8080. This Windows staging installation uses [port 8091](http://127.0.0.1:8091/signin).

Open **Register**, enter your email, then paste the single-use code from your inbox within 15 minutes. Choose **Patient** or **Researcher / Doctor** and confirm a password of 12–128 characters. A username is optional. Only submission with a valid code creates the account. Sign in with your email or username. Existing users without email can link an address under **Account** using their current password and an email code.

Use **Forgot password?** to request a recovery code. Choose a new password and sign in again. Owners also need a fresh authenticator code and a minimum of 16 password characters. **Account** lets you change your password or sign out everywhere. Successful password changes and resets invalidate all sessions. Research approval and suspension status stay unchanged.

Research applicants supply their registered name, jurisdiction, issuing council and council registration number. The owner records a register check and confirms identity separately. Applicants can view status or resubmit at [Credential application](http://127.0.0.1:8080/application).

For India use the State Medical Council registration number, including leading zeros. Check **Credentials** for a requested correction or a pending identity check. Resubmitting pauses research access and signs you out on all devices. Email updates contain no registration numbers or private review notes. Owners can review pending applications, competing claims, recent decisions and email delivery in **Credential checks**. See [verification procedures](docs/OPERATIONS.md#credential-checks).

### Connect Supabase account storage

Use the private PostgreSQL schema and separate migration, web and worker logins described in [Operations](docs/OPERATIONS.md). Apply migrations on isolated staging first. Migration 002 revokes existing sessions and requires credential enrollment for prior researcher accounts.

To run the integration tests, install the development dependency into the same D: virtual environment using `.\.venv-local\Scripts\python.exe -m pip --cache-dir .runtime/pip-cache install -r requirements-test.txt`. The tests start disposable PostgreSQL databases on loopback under `.runtime/tmp`.

| Dashboard | Example waveform | Form settings |
| --- | --- | --- |
| PTB-XL | [ptbxl.csv](runs/phase6-smoke/ptbxl.csv) | Research ECG (CSV), 100 Hz, complete ECG record, mV |
| MIT-BIH | [mitbih.xml](runs/phase6-smoke/mitbih.xml) | ECG Research XML, 360 Hz, presegmented beat, units in the file |

These fixtures are development examples for checking the application. The held-out model results are reported separately below.

If the upload controls stay disabled, check [readiness](http://127.0.0.1:8080/api/ready). By default it returns HTTP 503 if either model is missing or incompatible. A loaded model can still serve its own endpoint. Confirm the checkpoint paths and restart the server after correcting them. [Deployment and troubleshooting guide](docs/DEPLOYMENT.md)

## Selected PTB-XL workflow

Training, the prediction form, the API and the benchmark page share the seven choices below. Seed 42 is the serving seed. Omit `mode` to choose the default for an architecture and native rate.

| Architecture in API | Native rate | Default mode and ordered context fields | Research option |
| --- | --- | --- | --- |
| `transformer` | 100 Hz | `weight` · age, sex, weight | |
| `transformer` | 500 Hz | `waveform` · ECG only | |
| `bilstm` | 100 Hz | `waveform` · ECG only | |
| `bilstm` | 500 Hz | `waveform` · ECG only | `weight` · age, sex, weight |
| `resnet1d` | 100 Hz | `waveform` · ECG only | |
| `resnet1d` | 500 Hz | `both` · age, sex, height, weight | |

Each mode uses a complete native ten-second ECG with the 12 standard leads. Use 1,000 samples per lead at 100 Hz and 5,000 at 500 Hz. The service checks CSV timestamps or XML rate declarations when present and requires agreement with the checkpoint. It uses the saved lead order and per-lead centering in mV.

Enter age at recording in years, recorded sex as 0 (male) or 1 (female), height in cm and weight in kg. Age 90 and older, including the PTB-XL value 300, maps to 90+. For a metadata checkpoint, an omitted field or JSON `null` uses the fitted encoder’s missing category. Omitting all fields still selects that metadata checkpoint. Height and weight have independent missing flags and use no estimated measurements. An ECG-only request omits `context`. Supplying an unsupported field returns a validation error. The serialized field list gives the accepted input order. The historical 12-position encoder keeps unused measurement positions constant. Numeric scaling uses folds 1–8 only.

### Train and publish

Run from the project root with the prepared paired dataset and local CUDA environment. The first training command fits the six defaults. The second fits only the optional BiLSTM. Completed fits are checked on rerun. Each model has its own directory, preprocessing contract, temperature, thresholds and SHA-256 identity.

```powershell
$py = (Resolve-Path '.venv-local/Scripts/python.exe').Path
$env:PYTHONPATH = (Resolve-Path '.runtime/cuda').Path
$env:TEMP = (Resolve-Path '.runtime/tmp').Path
$env:TMP = $env:TEMP
$env:TORCH_HOME = Join-Path $PWD '.runtime/torch'
$env:CUDA_CACHE_PATH = Join-Path $PWD '.runtime/cuda-cache'
$env:CUBLAS_WORKSPACE_CONFIG = ':4096:8'
& $py -m src.study.device --device cuda:0
& $py -m src.study.train_workflow --device cuda:0
& $py -m src.study.train_workflow --device cuda:0 --architecture bilstm --rate 500 --research-metadata
& $py -m src.study.release_workflow --device cuda:0 --research-metadata
```

For a single default, pass e.g. `--architecture resnet1d --rate 500` to the trainer. To publish just the six defaults, omit `--research-metadata` from the release command. Fold 9 has separate patient groups for selection, calibration and thresholds. Reports and per-ECG predictions for the locked candidates use fold 10. [Checkpoint identities](runs/ptbxl/workflow-v1/lock-with-optional.json) · [Model card](docs/MODEL_CARD.md#selected-prediction-workflow)

### Predict from PowerShell 7

Start the service using steps 3 and 4 above. In a second PowerShell 7 window in the same project, sign in with a registered researcher account for detailed API output. Patient accounts receive a `summary` instead.

```powershell
$url = 'http://127.0.0.1:8080/api/predict_ecg_ptbxl'
$ecgSession = & .\scripts\deployment\Open-EcgSession.ps1
$form = @{
    waveform = Get-Item 'runs/phase6-smoke/ptbxl.csv'
    format = 'csv'
    unit = 'mV'
    source = 'research_export'
    sample_rate_hz = '100'
    input_mode = 'record'
    example_id = 'example-100'
    context = (@{ age = 58; sex = 1; weight = 68 } | ConvertTo-Json -Compress)
}
$result = Invoke-RestMethod -Method Post -Uri "${url}?architecture=transformer&rate=100" -Form $form -WebSession $ecgSession
$result.model.candidate
$result.scores
```

Use the 500 Hz fixture with the following three commands to compare ResNet1D with blank measurements and both BiLSTM choices.

```powershell
$form.waveform = Get-Item '.runtime/ptbxl-500.csv'
$form.sample_rate_hz = '500'
$form.context = (@{ age = 58; sex = 1; height = $null; weight = $null } | ConvertTo-Json -Compress)
(Invoke-RestMethod -Method Post -Uri "${url}?architecture=resnet1d&rate=500" -Form $form -WebSession $ecgSession).scores
$form.Remove('context')
(Invoke-RestMethod -Method Post -Uri "${url}?architecture=bilstm&rate=500" -Form $form -WebSession $ecgSession).scores
$form.context = (@{ age = 58; sex = 1; weight = 68 } | ConvertTo-Json -Compress)
(Invoke-RestMethod -Method Post -Uri "${url}?architecture=bilstm&rate=500&mode=weight" -Form $form -WebSession $ecgSession).scores
```

For a fresh checkout with the native PTB-XL data, this command creates the 500 Hz CSV fixture if it is missing.

```powershell
if (!(Test-Path '.runtime/ptbxl-500.csv')) {
    & .\.venv-local\Scripts\python.exe -c "import wfdb,numpy as np; x,h=wfdb.rdsamp('data/ptbxl/records500/00000/00009_hr'); np.savetxt('.runtime/ptbxl-500.csv',x,fmt='%.3f',delimiter=',',header=','.join(h['sig_name']),comments='')"
}
```

Run all seven HTTP predictions, including checkpoint/report linkage and same-file comparisons, with the following command. Pass `-Csv100` and `-Csv500` to use your own native-rate CSV fixtures in mV. See [upload formats](#research-upload-api) for lead names and timing requirements.

```powershell
& .\tests\workflow_http.ps1
```

## What works today

| Component | Current behavior |
| --- | --- |
| PTB-XL classification | Ten seconds on 12 named leads at native 100 or 500 Hz. CNN + Transformer is the interface default. Compare ResNet1D and CNN + BiLSTM on the same file. Five temperature-scaled sigmoid scores have independently fitted thresholds. An empty set is an abstention. |
| Patient context and explanation | The selected checkpoint determines the context fields. The 500 Hz BiLSTM offers an explicit research variant. Signed Integrated Gradients and coarse Grad-CAM appear where the selected checkpoint passed development checks. |
| Researcher feedback | Explicit saves bind an original CSV or XML to a selected result. An authorized curator can review, export and create a signed training snapshot. |
| MIT-BIH classification | Exactly 200 samples at 360 Hz from named MLII and V1, centered on one beat. Returns temperature-scaled softmax scores and selects one beat class. Class `N` includes several beat types and does not establish normal rhythm. |
| Inputs and quality | The browser accepts named-lead CSV and ECG Research XML. The API also accepts a JSON matrix. The shared contract checks lead identities, units and waveform geometry before testing finite values, low variation and sustained clipping. |
| Reports and deployment | Request-bound waveform, labels and scores with JSON and PDF export. Waitress serves the app locally with configurable origins and access controls, liveness and readiness probes, and bounded uploads and inference. |
| Research pipeline | Patient-disjoint prepared datasets, repeatable training, validation-only calibration and threshold fitting, frozen holdout reports, subgroup analysis, and a separate PTB-XL site holdout. |

### Measured performance and limitations

In the [paired study](docs/MODEL_CARD.md#paired-ptb-xl-study), each of 24 fitted candidates was evaluated on the same 2,121 ECGs from 1,843 fold-10 patients. The largest observed seed-42 waveform macro AP was 0.7722 for ResNet1D at 100 Hz. The paired study and the original reference evaluations below have different eligibility rules. Interpret their results separately.

| Frozen seed-42 evaluation | Eligible observations | Held-out macro average precision |
| --- | ---: | ---: |
| PTB-XL official fold 10 | 2,157 ECGs from 1,876 patients | 0.722 |
| MIT-BIH patient holdout | 20,080 beats from 8 patients | 0.300 |

PTB-XL differed from the exact annotated label set on about half of issued seed-42 predictions. MIT-BIH had zero recall for the F and Q classes and lower beat accuracy than the training-majority baseline. External generalization, continuous beat detection and wearable compatibility remain unverified. The quality checks cover specific waveform faults, and their performance under distribution shift is unmeasured. [Model card](docs/MODEL_CARD.md) · [Subgroup and acquisition results](docs/GENERALIZATION.md)

### Verify the project

```powershell
.\.venv-local\Scripts\python.exe -m pytest -q -p no:cacheprovider
.\.runtime\node\node.exe tests/test_waveform_frontend.cjs
.\.runtime\node\node.exe tests/test_attribution_frontend.cjs
.\.venv-local\Scripts\python.exe -m src.study.verify --raw
.\.venv-local\Scripts\python.exe -m tests.verify_delivery
```

Run the verification commands in the CPU environment from step 3. The raw audit reads both WFDB trees and recomputes scores, decisions and metrics from saved logits without another test inference pass. See the [paired verification record](RESEARCH_CHECKLIST.md) and [historical verification record](docs/DELIVERY.md#reproduce-the-primary-benchmark).

## Paired PTB-XL study

### Background GPU study with patient metadata

The follow-up study runs in a separate Windows process using project-local packages. It trains five metadata variants for all three architectures, both rates and both seeds. Its 12 waveform references come from the existing paired study. The original dashboard and historical checkpoints stay unchanged.

From a PowerShell window in this project, launch or resume the study with the following command. An active worker holds a process lock. If Windows stops the process, re-launching reuses verified completed fits. A partially trained model starts from its original seed. The process needs Windows running and the user signed in. Keep the machine awake while it works.

```powershell
.\scripts\training\Start-Fusion.ps1
$run = 'runs/ptbxl/fusion-v2'
Get-Content "$run/status.json" -Raw | ConvertFrom-Json
Get-ChildItem $run -Filter '*.log' | Sort-Object LastWriteTime -Descending | Select-Object -First 1 | Get-Content -Tail 8
```

The detached worker saves its own logs, checkpoints, selection data, locked comparisons and test predictions on D:. No further chat messages are required for training or scoring. Once complete, open `pair-accuracy.csv` for the 12 matched comparisons and `common-accuracy.csv` for the same metadata choice across the six model/rate pairs. `results.json` binds each comparison to the selected checkpoints and reports. In each table, `before_pct` and `after_pct` are percentages, and `change_pp`, `low_pp` and `high_pp` give the difference and 95% paired patient bootstrap interval in percentage points.

Age and recorded sex are included in every variant. The optional fields are height, weight, both with explicit missingness, or both with grouped supervised estimates for missing values. The best variant maximizes per-label accuracy on the selection patients of fold 9 averaged over seeds, breaking ties by exact match and then fixed candidate order. The same choice is applied to both seeds. This follow-up reuses fold 10, so treat the comparison as exploratory.

After the background job has completed, run the following read-only prediction audit to generate the local comparison report. It checks the 60 training identities, the development choices, the test ECGs and patients, and the paired differences. It does not repeat test inference.

```powershell
$env:PYTHONPATH = $null
.\.venv-local\Scripts\python.exe -m src.study.verify_fusion
if ($LASTEXITCODE) { throw 'Fusion verification failed' }
Invoke-Item '.\runs\ptbxl\fusion-v2\accuracy.html'
```

### Use the fitted models

Open [PTB-XL](http://127.0.0.1:8080/ptbxl.html), choose the native rate and submit a complete 12-lead file. Changing rate requires the corresponding native file. In Clinical view the comparison table shows each score, threshold and decision. Click a model heading to change the active result while keeping the lead, zoom and pan. The Patient and Clinical views, exports, explanation and feedback follow that selection. The [project benchmark](http://127.0.0.1:8080/#benchmarks) has separate architecture, rate, input mode and seed selectors. Missing or inconsistent evidence disables that combination.

The [selected PTB-XL workflow](#selected-ptb-xl-workflow) determines which patient fields appear for each model. Changing a field invalidates the result. Select **Analyze ECG** again to score the edited context.

Use **Explain prediction** to select a label and method on the active result. Orange indicates positive and blue negative signed attribution to a raw logit. Grad-CAM is coarse and shared across leads. Patient inputs stay fixed. The [model card](docs/MODEL_CARD.md#attribution-checks) describes the development gates and why the BiLSTM overlays are disabled. A highlight cannot establish ST elevation, QRS widening or any other clinical finding.

### Check the GPU

Run from the project root on D:. This workspace already has the CUDA overlay. In a fresh environment only, after installing the base requirements in step 2, install the matching wheels with the following command.

```powershell
$env:TEMP = $env:TMP = (Resolve-Path .runtime/tmp).Path
.\.venv-local\Scripts\python.exe -m pip --isolated --require-virtualenv --no-cache-dir install --only-binary=:all: --no-deps --target .runtime\cuda --index-url https://download.pytorch.org/whl/cu130 torch==2.14.1+cu130 torchvision==0.29.1+cu130
$env:PYTHONPATH = (Resolve-Path .runtime/cuda).Path
.\.venv-local\Scripts\python.exe -m pip check
```

Use a separate PowerShell session for GPU work. Keep this session open for the study or the feedback commands.

```powershell
$py = (Resolve-Path '.venv-local\Scripts\python.exe').Path
$env:TEMP = (Resolve-Path '.runtime\tmp').Path
$env:TMP = $env:TEMP
$env:PYTHONPATH = (Resolve-Path '.runtime\cuda').Path
$env:TORCH_HOME = Join-Path $PWD '.runtime\torch'
$env:CUBLAS_WORKSPACE_CONFIG = ':4096:8'
$env:OMP_NUM_THREADS = '2'
$env:MKL_NUM_THREADS = '2'
& $py -m src.study.device
if ($LASTEXITCODE) { throw 'GPU preflight failed. Stop before training.' }
```

Default `auto` requires CUDA device 0. Use `--device cuda:1` for a second enumerated GPU. If no CUDA device appears, check `nvidia-smi`, driver compatibility, the selected Python executable and the CUDA build printed by preflight. A `+cpu` build indicates a missing or inactive overlay. Fix the path or install matching CUDA wheels locally and rerun the probe. If allocation or an optimizer step runs out of memory, free GPU memory and repeat preflight and all six smoke tests before resuming. The planned physical batches are 64 at 100 Hz and 32 at 500 Hz with respectively one and two accumulation steps. Changing that protocol requires a new study. CPU training requires explicit `--device cpu` on the smoke and training commands in a separate reproduction. No automatic fallback is used.

### Prepare, train, calibrate, freeze and evaluate

The delivered study has already been scored. To inspect it, run the verification commands above. For a fresh reproduction, use a separate working copy with empty study output paths, the same corrected [100 Hz target manifest](prepared/cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7/examples.jsonl), and PTB-XL 1.0.3 under `data/ptbxl` including `SHA256SUMS.txt`, `ptbxl_database.csv`, `scp_statements.csv`, `records100` and `records500`. Keep the historical runs and the delivered `runs/ptbxl/paired-v1` untouched. The following commands use the GPU session above.

```powershell
& $py -m src.study.paired
if ($LASTEXITCODE) { throw 'Pairing failed' }
& $py -m src.study.smoke --device cuda:0
if ($LASTEXITCODE) { throw 'Six optimizer checks required' }
& $py -m src.study.train --device cuda:0
if ($LASTEXITCODE) { throw 'Fitting or calibration failed' }
& $py -m src.study.evaluate freeze
if ($LASTEXITCODE) { throw 'Candidate lock failed' }
& $py -m src.study.evaluate test --device cuda:0
if ($LASTEXITCODE) { throw 'Frozen evaluation failed' }
$env:PYTHONPATH = $null
& $py -m src.study.attribution
& $py -m src.study.verify --raw
```

`train` performs epoch selection, temperature calibration and threshold fitting on three separate fold-9 patient groups for every checkpoint. It also fits the supervised regressors and creates patient-grouped out-of-fold estimates. `freeze` checks all fitted identities before `test` opens fold 10 for scoring. A completed report index prevents repeat scoring. `attribution` uses development examples only. See the [study evidence](RESEARCH_CHECKLIST.md) for artifact identities and conditions of interpretation.

## Project help

Sign in and open [Project help](http://127.0.0.1:8091/help). Ask one general question at a time about uploads, dataset requirements, model inputs or benchmarks. Follow the cited guide entries for details. Verified researchers and owners also see instructions for their permitted workflows. Keep identifying information, waveform samples, private predictions and medical questions out of chat.

The patient-facing staging site uses local answers. An eligible professional deployment can enable Gemini through the owner dashboard after [server configuration and verification](docs/OPERATIONS.md#optional-professional-gemini-setup). Google receives approved topic words and guide passages only. A provider outage leaves the local guide available. To check the saved Windows key separately, run `& .\scripts\testing\Test-EcgGemini.ps1 -Mode Integration` from PowerShell 7. This [private test](docs/OPERATIONS.md#private-windows-verification) makes up to three potentially billable synthetic requests and leaves the site settings unchanged.

## Review and retraining

Ordinary prediction processes the upload in memory. Verified researchers can select the exact model result, submit a verdict, enter label corrections and confirm permission to retain the source. The private queue stores the original bytes and review in one PostgreSQL transaction. Track status and withdraw under **My reviews**.

Use the [local owner dashboard](http://127.0.0.1:8091/admin) with a fresh authenticator code. Choose a feedback item, inspect the original prediction and use **Correct labels** to save any changes. Approve the saved revision separately after checking the targets and subject and recording keys. The flagged filter lists cases requiring revalidation. Under **Training runs** check the worker contact time and patient counts, then choose a baseline. Insufficient support blocks fitting. A ready candidate has a comparison report and needs a separate owner decision before serving. Roll back from the selected job. Refer to [operations](docs/OPERATIONS.md#check-eligibility-and-run-a-batch) for eligibility, retention and release details.

On the provisioned Windows staging installation, the private worker starts at sign-in. Use the following PowerShell commands to inspect the task and reproduce the synthetic GPU checks with isolated PostgreSQL. These checks never publish test candidates to Supabase.

```powershell
Get-ScheduledTask -TaskName 'ECG Research - Private staging worker'
$py = (Resolve-Path .venv-local/Scripts/python.exe).Path
$env:TEMP = $env:TMP = (Resolve-Path .runtime/tmp).Path
$env:PYTHONPATH = (Resolve-Path .runtime/pg17).Path + ';' + (Resolve-Path .runtime/cuda).Path
& $py -m src.study.device --device cuda:0
& $py -m pytest -q tests/test_queue.py tests/test_batch_checks.py tests/test_automatic_batches.py tests/test_paired_study.py
& $py -m tests.feedback_smoke
```

Snapshot construction needs the corresponding verified manifests and local benchmark sources. It groups exact files, canonical physical samples and verified recording keys. It quarantines conflicts, failed quality checks, known benchmark matches, unverified identity and pending reviews. A deterministic subject hash assigns 60% training and 10% each for selection, calibration, threshold fitting and evaluation. Actual counts vary. Partial PTB-XL training labels are masked. All evaluation labels must be known.

| Minimum distinct patients per dataset and native rate | Training | Selection | Calibration | Thresholds | Test |
| --- | ---: | ---: | ---: | ---: | ---: |
| PTB-XL | 10 | 5 | 5 | 20 | 10 |
| MIT-BIH | 10 | 5 | 5 | 0 | 10 |

PTB-XL needs both outcomes for every label in training and test, with at least ten patients per outcome and label for thresholds. MIT-BIH needs each class in training and test. These are eligibility floors. A small sample can still give highly uncertain estimates. Each run compares the frozen original with a two-epoch supervised fine-tune on the same feedback test subjects. Selection and calibration use only feedback development patients. Test log loss is primary. Reports require human review and no candidate is promoted automatically. `& $py -m tests.feedback_smoke` exercises both workflows on temporary synthetic inputs only.

## Research documentation

- [Delivery index](docs/DELIVERY.md) for checkpoints, reports, end-to-end reproduction commands and remaining experiments.
- [Artifact schemas](docs/SCHEMAS.md) for dataset, split, preprocessing and checkpoint contracts.
- [Remediation checklist and audit matrix](REMEDIATION.md) for the history of fixes and verification.
- [Archived historical results](models/legacy/README.md) for the original checkpoints and reports.

## Project layout

| Path | Contents |
| --- | --- |
| `data/` | WFDB waveforms, source metadata, and historical MIT-BIH beat caches |
| `src/data/` | Dataset loading, preprocessing, labels, and partitioning |
| `src/models/`, `src/training/` | PyTorch models and research training entry points |
| `src/inference/`, `api/`, `frontend/` | Model integration, Flask routes, and the research interface |
| `models/legacy/` | Original checkpoints, confusion matrices, training histories, and reports |
| `prepared/`, `runs/` | Versioned dataset manifests, fitted checkpoints, experiment reports, and serving evidence |
| `tests/` | Automated verification |

Use `python -m src.training.train_ptbxl --help` and `python -m src.training.train_mitbih --help` to inspect the prepared-data training commands. The old split and target paths are available for historical reproduction through `src.training.train_historical_ptbxl` and `src.training.train_historical_mitbih`. Their archived outputs retain the loss accounting and protocol of the original runs.

## Prepare versioned datasets

```powershell
python -m src.data.prepare mitbih --split-seed 42 --window-samples 200 --normalization per_channel_zscore
python -m src.data.prepare ptbxl --normalization centered_mv
```

Each command prints the path to a bundle under `prepared/<dataset_id>/`. Use `--data-dir` to select a raw source directory and `--cache-dir` to place bundles on a drive with space. An existing valid bundle is reused only after its requested source and recipe identities and file hashes match.

Each bundle contains `dataset.json` (recipe and file hashes), `sources.json` (canonical input files and SHA-256 values), `split.json` (partition assignments and class and patient support), and `examples.jsonl` (provenance and eligibility, including excluded examples). MIT-BIH compresses its example manifest as `examples.jsonl.gz`. Both datasets use verified native waveforms. Pass the raw directory to `PreparedDataset(path, raw_dir=...)` for waveform access. `PreparedDataset.partition(name)` returns waveform, target, and example ID together.

The MIT-BIH recipe uses 200 native 360 Hz samples centered on a reference annotation with an exclusive window end. It requires MLII and V1 and keeps the paced-beat mapping to Q. Records without the pair remain visible as excluded. The canonical release catalog, fixed patient holdout, and four grouped development folds are versioned. The development folds use only the primary training subjects. `excluded_sources.json` records detected source aliases. `--window-samples 256` builds a separate bundle using the same subject assignments.

Use `prepared.development_fold(fold, "train")` and `prepared.development_fold(fold, "validation")` for MIT-BIH cross-validation, with fold numbers 1 through 4. Read the per-class beat, recording, and subject counts from `split.json`. Leave sensitivity and average precision undefined for a validation class with zero positives. The primary test partition is reserved for final evaluation.

PTB-XL uses the native 100 Hz waveforms and official folds 1–8, 9, and 10 for training, validation, and test, respectively. It keeps mapped SCP statements with unknown likelihood and excludes ECGs without a mapped diagnostic superclass. The official trainer verifies the release metadata, fits on folds 1–8, selects the epoch on fold 9, and writes a fresh checkpoint without reading fold-10 waveforms for model fitting or evaluation.

```powershell
python -m src.training.train_ptbxl --prepared prepared/<ptbxl-dataset-id> --out-dir runs/ptbxl/new-baseline --epochs 5
python -m src.training.train_mitbih --prepared prepared/<mitbih-dataset-id> --out-dir runs/mitbih/new-baseline --epochs 5
```

`src.models.checkpoint` validates versioned bundles against architecture, labels, preprocessing, and dataset/split identities. `ResearchPredictor` returns the model, checkpoint, example, and input hashes with each prediction. Evaluation reports identify the exact predictions used for their metrics. Bundles with fitted thresholds or fixed argmax can issue labels. Bundles with an unfitted decision policy provide scores only.

### Training reductions and reproducibility

Training and validation use distinct manifest-backed views. Cross-entropy loss sums exclude ignored hard targets. Its denominator is the number of valid targets for unweighted loss and the sum of their class weights for weighted loss. BCE divides the weighted loss sum by the number of eligible label elements. In BCE, element and positive-label weights change the numerator. The current PTB-XL prepared data exposes only rows with five eligible targets. The shared runner also supports Boolean masks for partial eligibility.

Each optimizer step uses the effective denominator across its accumulation group, including the final partial group. The epoch history records sums, denominators, processed observations and optimizer steps. Evaluation loss on fixed predictions is invariant to batch partitioning within floating-point tolerance. Training trajectories can change when batch composition changes because the optimizer, batch normalization and dropout depend on batches. The runner is single-process.

Each run records ordered train and validation example IDs, their digest, dataset and split hashes, seeds and runtime settings. The loader and random sampler use separate seeded generators. Worker processes seed Python and NumPy from PyTorch's worker seed. Deterministic Torch algorithms are enabled and unsupported deterministic kernels fail explicitly. The CPU path is verified. Reproducibility across CUDA, CPU, library releases and hardware requires separate verification. [PyTorch reproducibility documentation](https://docs.pytorch.org/docs/2.15/notes/randomness.html)

The default development criterion is unweighted validation loss. Use `--selection validation_macro_ap` to select by macro average precision. The same criterion drives optional `--patience` early stopping, and the earliest tied epoch wins. Both trainers save a checkpoint, reload it, and export per-example validation predictions. The report records fixed 0.5 thresholds for PTB-XL or argmax for MIT-BIH when calculating decision metrics. The report's provisional decisions are separate from fitted serving policies.

Use `--epochs 2 --limit 19 --batch-size 8 --accumulation-steps 2` to exercise a small run. Its first 19 eligible examples in each development partition form a smoke subset, and the checkpoint is restricted to development. Choose a fresh output directory for every run.

### Architecture ablations

Use the fixed prepared recipes and a separate output directory for each comparison:

```powershell
python -m src.training.compare_architectures --prepared prepared/<ptbxl-dataset-id> --raw-dir data/ptbxl --out-dir runs/ptbxl/new-architecture-study --epochs 1 --batch-size 64 --threads 2
python -m src.training.compare_architectures --prepared prepared/<mitbih-dataset-id> --raw-dir data/mitbih --out-dir runs/mitbih/new-architecture-study --epochs 1 --batch-size 128 --threads 1
```

PTB-XL compares the same CNN–BiLSTM initialized with the same seed. One head uses the final output timestep, which combines the final forward state with the reverse direction at the final input timestep. The terminal-state head concatenates the final forward and final reverse states of the top LSTM layer, so both directions traverse the full feature sequence. Both require the complete 10-second ECG. [PyTorch LSTM documentation](https://docs.pytorch.org/docs/2.15/generated/torch.nn.LSTM.html)

MIT-BIH compares the beat CNN with the same beat embedding plus the previous two annotation-derived RR intervals, in seconds, and two validity indicators. The first beat has no history and the second has one interval. Intervals reset at recording boundaries and use only earlier mapped beat centers, including beats excluded from waveform training by signal quality or boundary rules. Context coefficients start at zero so both arms start with the same beat prediction. The centered window already requires about 278 ms of samples after the center at 200 samples and 360 Hz. The RR features add no future-beat lookahead. A live implementation would require an independently evaluated beat detector and measured detector delay. The comparison uses reference annotation times and its context checkpoint is restricted to the research manifest.

The comparison uses unweighted training and the same train and validation membership for both arms. It selects the epoch and ranks the arms by development macro average precision, with the first arm winning a tie. The short one-seed runs characterize these schedules. Held-out partitions remain reserved, and serving checkpoints are chosen separately.

### Frozen corrected baseline evaluation

Run each stage in order with the same prepared bundle and output path. Use the 12-lead centered-mV recipe for PTB-XL and the 200-sample z-scored recipe for MIT-BIH.

```powershell
python -m src.training.benchmark_protocol plan --prepared prepared/<dataset-id> --raw-dir data/<dataset> --out-dir runs/<dataset>/new-benchmark
python -m src.training.benchmark_protocol train --prepared prepared/<dataset-id> --raw-dir data/<dataset> --out-dir runs/<dataset>/new-benchmark
python -m src.training.evaluate_benchmark freeze --prepared prepared/<dataset-id> --raw-dir data/<dataset> --out-dir runs/<dataset>/new-benchmark
python -m src.training.evaluate_benchmark test --prepared prepared/<dataset-id> --raw-dir data/<dataset> --out-dir runs/<dataset>/new-benchmark
```

The protocol trains fresh unweighted CNN baselines for seeds 42 and 43, with 42 the primary seed. It selects the earliest epoch with minimum unweighted loss from a two-epoch run. Selection, calibration and PTB-XL threshold fitting use separate validation patients, allocated by a fixed hash of patient ID. MIT-BIH reserves its decision-development role and uses fixed multiclass argmax. The other validation roles have independent patient membership, although the MIT-BIH calibration subset is small. The baselines use the frozen Phase 5 preprocessing and bypass the Phase 7 architecture ablations.

Calibration fits one positive scalar temperature by minimizing eligible-instance negative log likelihood on calibration patients. MIT-BIH applies softmax to scaled logits and PTB-XL applies a separate sigmoid to each scaled logit. The per-label F1 thresholds use calibrated scores on a separate PTB-XL development subset. A PTB-XL record with an empty predicted label set abstains. MIT-BIH issues a label after the fixed quality checks. The risk–coverage curve points in the report are descriptive sweeps, using maximum softmax score for MIT-BIH and minimum distance to any fitted cutoff for PTB-XL. These sweeps have no role in test-time threshold selection or out-of-distribution detection. [Temperature scaling method](https://arxiv.org/abs/1706.04599)

Freeze writes the calibration and decision inputs, support, fitted checkpoint hashes, and evaluation code and dependency identities. Test verifies the lock before opening test waveforms. Compressed JSON Lines exports contain each example's raw logits, scores, reference targets, mask, decision, patient and source IDs and input hash. Classification metrics use all eligible examples. PTB-XL includes an abstention as an empty predicted set, and selective error reports exact-set mistakes among issued predictions. Population coverage uses all label-eligible examples, including those excluded by the physical input contract. Subgroups use source sex codes, age bands, site, recorded quality flags where available, and annotation validation. MIT-BIH demographics come from the source headers. Its signal quality breakdown uses the preprocessing eligibility reason.

Log loss is mean categorical negative log likelihood for MIT-BIH and mean binary negative log likelihood over eligible label elements for PTB-XL. Multiclass Brier score sums squared one-vs-rest errors per beat and averages over beats. Multilabel Brier averages the squared errors over eligible label elements. Reliability has 15 equal-width bins over `[0,1]`, left-closed and right-open except for the final right edge. ECE is the weighted mean absolute difference between observed positive rate and mean score, with weight proportional to bin count. The report includes classwise curves, macro and pooled classwise ECE, and MIT-BIH top-label reliability. Classwise binary log loss clips probabilities to `[1e-15, 1-1e-15]`; aggregate network log loss uses logits directly.

Macro average precision and aggregate log loss are primary. Over 500 bootstrap replicates, patient IDs are drawn with replacement and all observations from each drawn patient are retained. Replicates without positives leave that class's AP undefined. Macro AP excludes replicates missing any class supported in the full held-out cohort, and reported intervals include the valid and undefined replicate counts. Reports compare to train-only prevalence probabilities and train-only majority decisions. Both seeds use the same held-out patients, so the range across seeds describes run variation on one split.

### Subgroups and acquisition generalization

Run the subgroup analysis on saved Phase 8 test predictions. The acquisition-site experiment uses only PTB-XL folds 1–9 and publishes its own checkpoint outside the official benchmark.

```powershell
python -m src.training.subgroup_evaluation --prepared prepared/<dataset-id> --benchmark runs/<dataset>/benchmark-v1 --out-dir runs/<dataset>/new-subgroups
python -m src.training.site_holdout --prepared prepared/<ptbxl-dataset-id> --raw-dir data/ptbxl --out-dir runs/ptbxl/new-site-holdout
```

The [generalization report](docs/GENERALIZATION.md) identifies the measured populations, provides results and uncertainty rules, and documents the external cohort compatibility requirements and execution commands.

## Targets and decisions

PTB-XL predicts five diagnostic annotation indicators in this order: `CD`, `HYP`, `MI`, `NORM`, `STTC`. Each has an independent logit and sigmoid score. Any present SCP statement mapped to a diagnostic superclass is eligible, including likelihood 0, which indicates unknown likelihood. Multiple statements for a superclass set the same bit. A zero bit on an eligible record means the superclass was unannotated under this benchmark policy. The input manifest preserves the original SCP values. Records with no mapped superclass have an all-false eligibility mask and are excluded from supervised fitting and scored evaluation. The five targets on other eligible records are scored together with unweighted binary cross-entropy. [PhysioNet PTB-XL documentation](https://physionet.org/content/ptb-xl/1.0.3/) · [PhysioNet aggregation example](https://physionet.org/content/ptb-xl/1.0.3/example_physionet.py)

Fit one threshold per class by maximizing F1 on fold 9. Ties prefer the threshold closest to 0.5 and then the higher threshold. Fewer than 10 unique patients on either side of a label triggers a 0.5 fallback for that label. The generated checkpoint includes thresholds and their fitting provenance. Sigmoid scores remain uncalibrated at this stage.

```powershell
python -m src.training.audit_label_policy --prepared prepared/<ptbxl-dataset-id> --out runs/ptbxl/label-policy-v1.json
python -m src.training.fit_ptbxl_thresholds --prepared prepared/<ptbxl-dataset-id> --checkpoint runs/ptbxl/official-baseline-v1/checkpoint.pth --out-dir runs/ptbxl/thresholds-v1
```

MIT-BIH maps the following WFDB annotations to mutually exclusive benchmark beat classes. Symbol case matters. Other symbols are recorded as unmapped and excluded. Mapped beats must also meet the lead, window, and signal eligibility rules.

| Class | Source symbols | Benchmark meaning |
| --- | --- | --- |
| N | `N L R e j B` | Reference N group, including bundle branch block and escape beats. |
| S | `A a J S` | Supraventricular premature or ectopic beat group. |
| V | `V E` | Ventricular premature or escape beat group. |
| F | `F` | Ventricular fusion beat group. |
| Q | `P / f Q` | Project group for paced, paced-fusion, and unclassifiable annotations. The mapping accepts uppercase `P` explicitly. |

The paced-beat policy retains eligible `/` and `f` beats in Q. WFDB pacemaker artifacts `^` and other unmapped markers are excluded. N is a beat category and carries no recording-level rhythm verdict. Q is a supervised category with source annotations. Input rejection is a separate application state. [WFDB annotation codes](https://physionet.org/physiotools/wpg/wpg_36.htm)

The imbalance comparison uses the same CNN, initialization, batches, and fixed epoch count for both candidates in each development fold. The weighted candidate uses weights proportional to the inverse square root of beat frequency, normalized to mean weight one over training beats. Counts come from the current training fold. Both candidates shuffle without replacement and report each patient's draw share and loss weight share. Model selection uses pooled out-of-fold macro average precision. After selection the command refits the winner on the primary training partition for the same number of epochs. Fold checkpoints are restricted to development. The primary validation and test waveforms stay outside this comparison and refit.

```powershell
python -m src.training.compare_mitbih_imbalance --prepared prepared/<mitbih-dataset-id> --out-dir runs/mitbih/imbalance-v1 --epochs 3
```

Precision divides true positives by predicted positives. Recall divides true positives by annotated positives. F1 is their harmonic mean, equivalently `2TP / (2TP + FP + FN)`. Average precision summarizes the precision-recall curve for the corresponding score. Undefined ratios and average precision without positives are reported as JSON null. Macro metrics average defined class values and include the number of contributing labels. Micro metrics pool label decisions. Exact-match accuracy is the fraction of records whose entire target set matches. Labelwise accuracy is the fraction of all binary label decisions that match. The latter includes true negatives and can be high for sparse labels.

## Waveform input contract

`physical-ecg-v2` accepts a time-major numeric matrix with an explicit sampling rate, lead names, units per column, and input mode. The local JSON endpoints are `/api/predict_ecg_ptbxl` and `/api/predict_ecg_mitbih`. Set `ECG_PTBXL_CHECKPOINT` or `ECG_MITBIH_CHECKPOINT` to an absolute path to a current research checkpoint before running the API. JSON requests must include `samples`, `sample_rate_hz`, `channels`, `units`, `input_mode`, and `example_id`. Each row is one timestamp and its columns follow the submitted lead list. Unit names are `V`, `mV`, `uV`, `µV`, or `μV`. The API converts to millivolts and reorders uniquely named leads. Header-backed local dataset loading converts digital WFDB values using baseline and gain before applying the same checks. [WFDB header specification](https://wfdb.io/spec/header-files.html)

| Model | Input mode | Sample count and rate | Required lead names |
| --- | --- | --- | --- |
| Paired PTB-XL | `record` | Exactly 1,000 at 100 Hz or 5,000 at 500 Hz | I, II, III, AVR, AVL, AVF, V1–V6 |
| Historical PTB-XL lead II experiment | `record` | Exactly 1,000 at 100 Hz | II |
| MIT-BIH dashboard | `presegmented_beat` | Exactly 200 at 360 Hz | MLII and V1 |

Lead names are unique and case-insensitive. The server reorders them to the model contract. The MIT-BIH beat must already be centered. The app checks optional CSV timestamps and XML declarations. It does no beat detection, resampling, cropping or padding. The native study uses `paired-centered-mv-v1` with per-lead centering. Historical checkpoints retain their own contracts. [PTB-XL waveform documentation](https://physionet.org/content/ptb-xl/1.0.3/) · [MIT-BIH waveform documentation](https://physionet.org/content/mitdb/1.0.0/)

Quality checks operate on physical scale before centering. The research guardrails reject nonfinite samples, values outside ±50 mV, required leads with standard deviation below 0.005 mV, and a run of identical samples at a required lead's observed maximum or minimum lasting at least 100 ms. The scale bound is deliberately broad for catching gross unit or encoding errors. The variation floor prevents z-scoring nearly flat microvolt-level noise. The plateau rule targets sustained clipping or saturation and tolerates isolated extreme values and brief quantization plateaus. Physical-only input has no ADC rail metadata, so the plateau rule is a heuristic and can miss brief or soft clipping. These rules do not classify morphology, diagnose noise, or validate a device. Equivalent supported inputs are compared as float32 tensors with absolute and relative tolerances of `1e-6`.

The development comparison retrains from random initialization with identical examples, seeds and training schedules. Centered millivolts subtract each lead's mean and preserve its amplitude differences. The comparison selects by primary validation macro average precision and writes one checkpoint and score file per arm. Final test partitions remain reserved.

```powershell
python -m src.data.prepare ptbxl --normalization centered_mv
python -m src.data.prepare mitbih --normalization centered_mv
python -m src.data.prepare ptbxl --lead II
python -m src.training.compare_preprocessing --zscore prepared/<zscore-id> --centered prepared/<centered-id> --raw-dir data/<dataset> --out-dir runs/<dataset>/preprocessing-v2 --epochs 2 --threads 1
```

The interface is for research and education. Wearable compatibility and clinical performance remain unverified. See the [deployment guide](docs/DEPLOYMENT.md) for Waitress setup, upload and log handling, readiness, and measured local HTTP latency and memory.

## Research upload API

Use `python -m api.serve` after configuring the runtime database login, receipt signing key and model paths. Sign in, then open `/ptbxl.html` or `/mitbih.html`. Authenticated requests to `GET /api/models/<dataset>` return the input contract. Verified researchers also receive checkpoint details. Send the current session cookie and X-CSRF-Token on POST requests. See [Operations](docs/OPERATIONS.md).

Both prediction routes accept the JSON matrix described above or a multipart request. Supply exactly one file in `waveform`, `source=research_export`, `format=csv` or `format=xml`, `sample_rate_hz`, `input_mode`, and a non-identifying `example_id` of 1–128 printable characters. CSV also requires a single `unit` for every lead. XML carries units per lead. The selected format controls parsing. File names and MIME type do not select a schema. Files are capped at 512 KiB except for native 500 Hz files, which allow 2 MiB. Requests are capped at 3 MiB for paired candidates, explanation and review, and 1 MiB for the original routes.

Use `GET /api/workflow` for available prediction checkpoints and `GET /api/workflow/resnet1d-500-both-42` for the report bound to that checkpoint. The historical paired catalog and reports are available under `/api/study`. Comparison, feedback and explanation use original multipart files.

### CSV research export

Use UTF-8 with a comma-separated header containing the actual lead names. The optional first column is `time_s` or `time_ms`. Other columns follow the header order, with one row per timestamp. Supply finite decimal values or scientific notation. Blank rows, missing cells, duplicate leads, and inconsistent widths are rejected. If present, time must increase strictly and match the declared sampling grid relative to the first timestamp within the larger of 10 ns and 0.01% of a sampling period. Without a time column, timing is based on the declared rate and row order. The file carries no unit metadata, so the form's selected unit is the interpretation applied to all leads.

```csv
time_ms,MLII,V1
0,0.12,-0.15
2.777777778,0.13,-0.14
```

### ECG Research XML

Use UTF-8 and namespace `urn:ecg-research:waveform:1` with either a default namespace or a prefix. The root declares the sample rate and input mode. Both must match the upload fields. A single `leads` element lists named leads with units, and a following `samples` element contains one whitespace-separated `sample` row per timestamp. The row order and embedded sampling rate define timing. The schema has no extension elements. XML document types, entity declarations, and processing instructions are rejected and external entities are disabled. Arbitrary XML and vendor formats are unsupported. [Python XML security documentation](https://docs.python.org/3/library/xml.html#xml-security)

```xml
<ecg xmlns="urn:ecg-research:waveform:1" sample_rate_hz="360" input_mode="presegmented_beat">
  <leads>
    <lead name="MLII" unit="mV"/>
    <lead name="V1" unit="uV"/>
  </leads>
  <samples>
    <sample>0.12 -150</sample>
    <sample>0.13 -140</sample>
  </samples>
</ecg>
```

The snippets show structure. Upload the exact sample count specified by the checkpoint.

### Responses and decision policy

Prediction responses use `ecg-response-v1`. `request_id` matches the `X-Request-ID` response header. The envelope includes the dataset, example ID, checkpoint architecture and bundle version, model hashes and ordered labels when available, input interpretation when parsed, and the outcome of the quality checks. Failure responses include an `error` with `code` and `message`. Model scores, decision details and input lineage are included only after successful inference. Upload results also return a model-ordered millivolt preview. This preview is taken before normalization.

The browser separates loading, accepted results, abstention and failures. Upload changes clear the previous result, and a superseded response cannot replace the current one. An accepted classification or an abstention with scores can be printed or downloaded as JSON. Both exports include the request ID, checkpoint label order, task, input interpretation, calibration, quality checks and interpretation limits. Scores are displayed according to the checkpoint's output semantics. Run `node tests/test_waveform_frontend.cjs` to exercise state and export handling.

| HTTP | Status | Meaning |
| --- | --- | --- |
| 200 | `classification` | Inference succeeded and the checkpoint's supported decision policy selected one or more labels. |
| 200 | `abstention` | Inference succeeded. No label met its threshold, the checkpoint has no fitted policy, or a score-based rejection policy is experimental. |
| 400, 413 | `invalid_input` | Malformed metadata or samples, incorrect matrix dimensions, or request limits exceeded. |
| 404, 415, 422 | `unsupported_input` | The dataset, content type, schema, lead configuration, units, sampling rate or input mode is unsupported. |
| 422 | `poor_signal_quality` | The waveform failed one of the experimental physical signal checks before inference. |
| 503 | `model_unavailable` | A compatible checkpoint is unavailable. |
| 401, 403 | `access_denied` | Authentication or the configured origin policy blocked the request. |
| 503 | `resource_limit` | All inference slots are busy. Retry after the advertised delay. |
| 408, 504 | `processing_timeout` | The request or the application processing budget timed out. |
| 500 | `internal_processing_failure` | An internal operation failed, including a model producing nonfinite output. The request ID identifies the event. |

Input contract validation precedes quality checks and model inference. The physical quality checks are experimental guardrails for specific signal faults. The primary PTB-XL checkpoint uses temperature-scaled independent sigmoid scores and validation-fitted per-label thresholds. The primary MIT-BIH checkpoint uses temperature-scaled softmax and fixed argmax. The API reports the actual calibration and decision policies for the configured bundle. Unfitted decision policies and experimental maximum-score rules yield scores only. Rejection performance under distribution shift remains unmeasured.
