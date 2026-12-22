# Phase 7B · Local Docker capacity checks

This experiment measures the private web image, including request validation, PostgreSQL-backed authorization, model inference and HTTP responses. It uses CPU inference, local test data and the existing two inference slots. It does not measure clinical validity, model accuracy, GPU training, public network latency or a hosting provider.

## Results on 17 December 2026

Use **1 CPU and 2 GiB for the next staging rehearsal**. This was the only tested profile with the planned memory reserve and no processing timeouts. It still returned five busy responses in twelve requests during four-way bursts. Keep the current two-slot inference limit and retry guidance for that rehearsal. More sustained and realistic traffic tests are needed before setting a public concurrency target.

| CPU / RAM | Ready | Peak RSS | Cgroup peak | Warm median | Warm p95 | Four-way requests, out of 12 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 / 2 GiB | 8.58 s | 453.31 MiB | 480.02 MiB | 69 ms | 150 ms | 7 served, 5 busy |
| 0.5 / 512 MiB | 17.88 s | 454.83 MiB | 321.20 MiB | 99 ms | 510 ms | 8 served, 4 busy |
| 0.1 / 512 MiB | 119.57 s | 456.14 MiB | 332.76 MiB | 1,698 ms | 3,597 ms | 6 served, 3 busy, 3 timed out |

All 96 warm requests and all 18 requests in pairs succeeded. Each profile served both comparisons, a ResNet1D 500 Hz explanation with metadata fixed, and the recovery prediction. Each returned 429 with retry guidance in the separate quota check. Busy responses used 503 with retry guidance. The three 504 responses on 0.1 CPU took 16.2–18.6 seconds. No profile had an out-of-memory event. Docker could not enforce the requested swap limit on this WSL kernel. The measured swap peak was zero for all three.

| Warm median by seed 42 checkpoint | 1 CPU | 0.5 CPU | 0.1 CPU |
| --- | ---: | ---: | ---: |
| Transformer 100 Hz, metadata | 65 ms | 67 ms | 506 ms |
| Transformer 500 Hz | 148 ms | 214 ms | 2,189 ms |
| BiLSTM 100 Hz | 66 ms | 74 ms | 491 ms |
| BiLSTM 500 Hz | 145 ms | 216 ms | 1,996 ms |
| BiLSTM 500 Hz, optional metadata | 148 ms | 212 ms | 2,295 ms |
| ResNet1D 100 Hz | 66 ms | 74 ms | 493 ms |
| ResNet1D 500 Hz, metadata | 148 ms | 225 ms | 2,394 ms |
| MIT-BIH beat 360 Hz | 20 ms | 21 ms | 123 ms |

The local evidence directory is `.runtime/docker/reports/capacity-20261217-154434-606f29ae`. The image size reported by Docker was 1,740,145,480 bytes, excluding mounted models. The report SHA-256 is `f1714afc2c3b4f4afb26cc3863d6537b2a78c862ae5087137681c2670ca68f67`. These local limits are test scenarios. Actual cloud latency, cold starts and network restrictions need separate verification.

## Reproduce

Run in PowerShell 7 under the project owner on D. The [Docker guide](DOCKER.md) lists the local checkpoints, three upload fixtures and engine prerequisites. For an unchanged, verified image start with Benchmark. For a new image run Build and Verify first. Leave the D-drive engine running and avoid competing workloads during the test.

```powershell
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Benchmark
$run = Get-ChildItem .runtime/docker/reports -Directory -Filter 'capacity-*' |
    Sort-Object Name -Descending | Select-Object -First 1
Get-Content (Join-Path $run.FullName 'summary.json') -Raw | ConvertFrom-Json |
    Select-Object -ExpandProperty profiles
```

Each run creates its own directory on D. The launcher checks the image ID against the verified ID. The driver, PostgreSQL and web container share an internal network with no published ports. Only the web container receives the measured limits. The driver sets up temporary accounts and a restricted test database role. Temporary settings go to the web process over stdin. The test uses local project help and never sends a message or waveform to a provider. Each profile starts from a fresh PostgreSQL database on tmpfs. Cleanup removes the test stack, leaving the private staging service and all real records in place.

The generated report contains the Docker image ID and byte size, checkpoint and fixture hashes, raw evidence hashes, per-model timing and status counts. Keep the evidence private. The event files contain measurements and hashes, excluding session cookies, settings, waveforms and request bodies. Inspect the run directory and command output if the driver fails. Never use partial data as evidence that a host is suitable.

## Protocol

1. Apply Linux CPU and memory quotas to a fresh instance of the verified web image. Check Docker settings and cgroup v2 counters. Measure time from sending the settings through readiness for both datasets. This excludes the image pull, container creation, test setup and time to provision a cloud host.
2. Test the seven PTB-XL workflows and one MIT-BIH beat. Validate checkpoint identity, expected sample count and prediction output. Supply the appropriate metadata, including missing height and weight for ResNet1D at 500 Hz. Measure one first request and four subsequent requests per configuration, in a fixed sequence.
3. Time one Integrated Gradients explanation and two same-rate comparisons. Submit three pairs and three groups of four concurrent waveform-only BiLSTM 500 Hz requests using independent researcher sessions. Validate retry guidance for busy responses. Check a subsequent readiness request and successful MIT-BIH prediction. Test a separate chat quota until a 429 response with retry guidance.
4. Report nearest-rank percentiles of successful responses. Include rejected requests in status counts. A four-way burst can legitimately exceed the two inference slots. Unexpected throttling, a missing identity, an incomplete run or a quota failure invalidates the comparison. A processing timeout, busy response at lower concurrency or no progress under contention is marked degraded. Record an out-of-memory termination separately.
5. Report both peak cgroup memory and peak process RSS. Shared file pages can count towards RSS while being charged to a different cgroup. These are overlapping measures. Use the larger value as a conservative screen. The local headroom rule requires both below or equal to 80% of the limit with zero measured swap. The 20% reserve is an engineering choice for this screen. Passing it does not establish sustained capacity.

The database and driver have their own memory footprints. Models are read from D-drive mounts. Filesystem caches may be warm across profiles. Each configuration uses a single fixture, and the four warm samples per model are a smoke test. The overall p95 pools the 32 warm responses. Short bursts do not establish a sustained requests-per-second limit or a production latency guarantee.
