# Deploy the ECG research app

Before configuring a hosted process, follow the [release and recovery guide](PRODUCTION.md). The private launcher is for loopback staging only.

## Local and private hosting

First provision a restricted web login, shared receipt key and private candidate directory following [Operations](OPERATIONS.md).

Set up the serving environment before starting Waitress. The production entry point binds only to IPv4 loopback, disables Flask debug and traceback exposure, caps concurrent model calls, and clears untrusted forwarded headers. It loads the configured checkpoints at startup. Restart the service to change checkpoints or settings. On a single-user research computer, open the configured port on `127.0.0.1`. When a loopback host is shared with untrusted users or processes, configure authentication as well. [Windows setup](REFERENCE.md#run-the-dashboard-on-windows) · [Flask guidance on Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/)

```powershell
$env:PYTHONPATH=$null
$env:ECG_WORKFLOW_DIR=(Resolve-Path 'runs/ptbxl/workflow-v1').Path
$env:ECG_STUDY_DIR=(Resolve-Path 'runs/ptbxl/paired-v1').Path
$env:ECG_PTBXL_CHECKPOINT=(Resolve-Path 'runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth').Path
$env:ECG_MITBIH_CHECKPOINT=(Resolve-Path 'runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth').Path
.\.venv-local\Scripts\python.exe -m api.serve --port 8080
```

For institutional access, deploy a TLS-terminating reverse proxy in front of the loopback service. Use the proxy's approved access policy for the research group and pass the public Host and HTTP Authorization header through to the application. Use a distinct, high-entropy secret from the host secret store, and set the environment variables before starting the process. Configure the proxy to forward the local health probes only to its monitoring plane. Keep the backend port private. Exact proxy configuration and network policy depend on the hosting environment.

| Setting | Behavior |
| --- | --- |
| `ECG_PROXY_SECRET` | Required in hosted mode. Supply a fresh 32-byte random value in lowercase hexadecimal through the web service manager and the protected proxy include. Keep it separate from all other credentials. |
| `ECG_EVENT_DIR` | Required in hosted mode. Create a private absolute directory per web process, outside the site and repository, for bounded redacted events. |
| `ECG_PUBLIC_ORIGIN` | Exact public HTTPS origin, with no trailing slash. Requires app credentials. Its host enters the accepted Host list and its origin enters the allowlist. This setting denotes that the trusted proxy terminates TLS. |
| `ECG_USERNAME`, `ECG_PASSWORD` | Set together. Configure a password of at least 16 printable characters. HTTP Basic protects pages, static assets, model descriptions and inference. Enter credentials via the browser's challenge or send Authorization explicitly from a client. |
| `ECG_ALLOWED_ORIGINS` | Comma-separated exact HTTP(S) origins, with no wildcards. Defaults to an empty external allowlist. Additional origins require credentials and must use HTTPS in hosted mode. Same-origin use remains available. |
| `ECG_REQUIRED_MODELS` | Comma-separated subset of `ptbxl,mitbih`. Defaults to both models. |
| `ECG_INFERENCE_WORKERS` | Maximum simultaneous model calls, default 2. Waitress uses this count plus two request threads. |
| `ECG_TORCH_THREADS` | CPU intra-op threads, default 1. |
| `ECG_PROCESSING_TIMEOUT_SECONDS` | Application processing budget, default 5 seconds. |

Hosted access requires the HTTPS gateway, application session and session-bound CSRF token for predictions. Serve the app and browser API on the same origin. Configure TLS, authenticated origin access and request filtering using the [edge checklist](OPERATIONS.md#edge-monitoring-and-recovery).

## Liveness, readiness and limits

The current private account and credential state controls access. Complete researcher enrollment and separate holder verification in the owner dashboard. Configure ECG_SUPABASE_DB_URL with a dedicated web login. Keep ecg_accounts outside the Supabase Data API. [Provisioning and migration](OPERATIONS.md#fresh-installation-in-a-dedicated-database)

- `GET /api/live` returns HTTP 200 while the process can respond. It does not load or query checkpoints.
- `GET /api/ready` lists runnable models and missing required models. It returns `ready` with HTTP 200 for both models, `partial` with one loaded, and `unavailable` with neither loaded. Partial readiness returns HTTP 200 only when the loaded model satisfies the required set. A missing required model yields HTTP 503. Each loaded prediction endpoint can still accept work. `/api/health` retains compatibility as an any-model probe.
- Check `GET /api/study` separately for each candidate. The service checks the configured study directory against the lock, checkpoint and report identities. Missing evidence makes that combination unavailable. Only eligible seed-42 models serve predictions.
- Original prediction routes allow 1 MiB and seven multipart parts. PTB-XL requests with a candidate, explanation and feedback permit 3 MiB and eight parts. Files allow 512 KiB or 2 MiB for 500 Hz. The strict model contract requires 1,000 or 5,000 samples across 12 leads for PTB-XL and 200 samples across two leads for the MIT-BIH reference. XML document types and entities are rejected.
- The app returns structured `ecg-response-v1` errors. Oversized application requests return HTTP 413, unapproved origins 403, and missing or invalid credentials 401. An occupied inference pool returns HTTP 503 with status `resource_limit`, code `processing_busy`, and `Retry-After: 1`. An elapsed processing budget returns HTTP 504 with code `processing_timeout`. A timed-out native forward keeps its slot until it exits. Waitress upload buffering and reverse-proxy time are outside the application processing budget.
- Waitress caps requests at 4 MiB, headers at 16 KiB, open channels at 32, and idle channels at approximately 10 seconds with periodic cleanup. The higher transport ceiling lets Flask return structured application errors. A request exceeding the transport ceiling can produce a stock HTTP response or connection close. Use a 4 MiB reverse proxy backstop. [Waitress request and connection settings](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html)

## Uploads, exports and retention

Waitress and Flask use bounded memory buffers. Ordinary inference closes upload streams at teardown, including on parser errors. A timed-out model call can hold its tensor until the call finishes. Memory can be subject to OS paging or crash-dump policy.

Consented feedback uses private PostgreSQL tables. The signed receipt binds original bytes and selected prediction to a verified account. Owner decisions, worker permissions, withdrawal and legacy recovery are documented in [Operations](OPERATIONS.md).

The response sends a validated waveform preview to the requesting browser and prediction responses carry `Cache-Control: no-store`. Native browser printing generates PDFs on the client. JSON exports are also generated in the browser, and both exports can contain model scores, waveforms, and user-supplied example IDs. Local downloads and print destinations are subject to the user's research data policy. Use non-identifying example IDs.

Service logs contain startup information and diagnostic exception classes with server-generated request IDs. Disable request-body and response-body logging at the proxy or tracing layer. Avoid query-string and authorization-header capture. Configure retention and access to infrastructure logs according to the institution's policy. Application logs have no built-in persistent file sink.

## Measure the deployment

The recorded benchmark loads both frozen Phase 8 seed-42 CPU checkpoints, with the 12-lead centered-mV PTB-XL input and the 200-sample z-scored MIT-BIH input. It measures real local Waitress HTTP, including upload buffering, parsing, inference and response serialization, with new client connections. The waveform fixtures are native development examples and the benchmark reports runtime only. The production hostname, TLS, reverse proxy and internet paths are outside these measurements.

```powershell
python -m api.benchmark --ptbxl-checkpoint runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth --mitbih-checkpoint runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth --ptbxl-csv runs/phase6-smoke/ptbxl.csv --mitbih-xml runs/phase6-smoke/mitbih.xml --out runs/phase11/reproduction.json --requests 40 --cold-starts 3
python -m tests.production_http_smoke --checkpoint runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth --fixture runs/phase6-smoke/ptbxl.csv --out runs/phase11/hosting-reproduction.json
```

The benchmark report records host hardware, versions, fixture and checkpoint hashes, first-request and startup times, raw warm latency samples and per-scenario process working-set measurements. Forty requests at each concurrency level are a small local sample. Use the same command on the target host to measure its capacity.

### Local production measurements

The measured host used Windows 11, an Intel Core i3-7020U at 2.30 GHz with two physical cores and four logical CPUs, and 11.9 GiB RAM. The server used Python 3.14.0, Flask 3.1.3, Waitress 3.0.2, CPU Torch 2.15.0, four WSGI request threads and two inference slots. Both checkpoints used `physical-ecg-v2`. In three fresh process starts, both models were ready in **3.74–4.88 seconds**, with approximately **223 MiB** resident. PTB-XL was called first in each run. Its initial response took **111–115 ms**, and the first MIT-BIH response took **53–68 ms**. These are process-cold measurements with an uncontrolled OS file cache.

| Input | Concurrent clients | HTTP 200 / busy | Warm p50 / p95 / p99 (ms), successful requests | Peak sampled working set (MiB) |
| --- | ---: | ---: | ---: | ---: |
| PTB-XL, 12-lead CSV | 1 | 40 / 0 | 90.71 / 112.72 / 114.75 | 227.5 |
| PTB-XL, 12-lead CSV | 2 | 40 / 0 | 178.93 / 189.79 / 207.39 | 229.7 |
| PTB-XL, 12-lead CSV | 4 | 22 / 18 | 356.50 / 401.83 / 410.17 | 230.3 |
| MIT-BIH, annotated-beat XML | 1 | 40 / 0 | 52.12 / 73.70 / 76.14 | 230.8 |
| MIT-BIH, annotated-beat XML | 2 | 40 / 0 | 100.73 / 127.25 / 138.98 | 230.8 |
| MIT-BIH, annotated-beat XML | 4 | 21 / 19 | 244.93 / 294.92 / 298.64 | 230.8 |

Each row repeatedly sent the same format-specific example. The memory monitor sampled the whole server process, including both resident models, every 20 ms. The four-client percentiles summarize admitted requests, with busy responses counted separately. [Raw local HTTP measurements](../runs/phase11/deployment-benchmark-final.json) · [Private-hosting HTTP smoke evidence](../runs/phase11/hosting-smoke.json)

## Regression coverage

Run `python -m pytest -q` and `node tests/test_waveform_frontend.cjs`. The tests cover partition and alias checks, annotation-centered extraction, official PTB-XL targets, source hashes, preprocessing parity, model input contracts, malformed uploads, quality flags, losses, fitted-policy provenance and request consistency. MIT-BIH continuous mode is rejected before inference because this deployment accepts a reference-centered beat. There is no detector for which a detection failure rate can be measured here. Native-rate and exact-duration rejection are tested, and the model contract performs no serving-time resampling or cropping. Quality tests verify flatline, low variation, and sustained clipping handling and that unusual finite waveforms can still pass. External noise rejection, continuous detection, clinical compatibility and scientific generalization require separate evidence.
