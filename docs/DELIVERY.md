# ECG research remediation delivery

## Implementation and provenance

| Deliverable | Entry point |
| --- | --- |
| Persistent checklist and historical audit | [REMEDIATION.md](../REMEDIATION.md), including the observed historical leakage and the [audit-to-remediation matrix](../REMEDIATION.md#audit-to-remediation-matrix) |
| Prepared dataset, split, preprocessing and checkpoint schemas | [Schema reference](SCHEMAS.md), [dataset builder](../src/data/prepare.py), [prepared reader](../src/data/prepared.py), [signal contract](../src/data/signal_contract.py) and [checkpoint validator](../src/models/checkpoint.py) |
| Canonical recording and patient provenance | [MIT-BIH record and file-digest catalog](../src/data/mitbih_canonical.json), [subject alias and partition logic](../src/data/partitions.py), [MIT-BIH split](../prepared/285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb/split.json) and [verified excerpt inventory](../prepared/285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb/excluded_sources.json) |
| Training, calibration and frozen evaluation | [Training runner](../src/training/prepared_training.py), [loss reductions](../src/training/trainer.py), [protocol planner](../src/training/benchmark_protocol.py), [calibration and evaluation](../src/training/evaluate_benchmark.py) and [metrics](../src/training/benchmark_metrics.py) |
| Serving, frontend and supported file formats | [API](../api/app.py), [Waitress entry point](../api/serve.py), [frontend controller](../frontend/static/js/waveform_upload.js), [CSV/XML examples](REFERENCE.md#research-upload-api) and [deployment guide](DEPLOYMENT.md) |
| Regression and interpretation | [Python and frontend tests](../tests/), [delivery verifier](../tests/verify_delivery.py), [model card](MODEL_CARD.md) and [subgroup and external availability report](GENERALIZATION.md) |
| Historical artifacts | [Legacy register and original checksums](../models/legacy/README.md). These results apply to the historical splits and targets. |

## Completed artifacts

The primary run is seed 42 as specified before test scoring. Seed 43 uses the same patients. The primary frozen bundles were also used for the Phase 11 deployment checks.

| Dataset | Prepared bundle | Fitted checkpoints | Frozen report, metrics and predictions |
| --- | --- | --- | --- |
| PTB-XL native 100 Hz, centered mV | [Recipe](../prepared/cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7/dataset.json), [split](../prepared/cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7/split.json), [examples](../prepared/cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7/examples.jsonl) | [Seed 42](../runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth), [seed 43](../runs/ptbxl/benchmark-v1/fitted/seed-43/checkpoint.pth), [lock](../runs/ptbxl/benchmark-v1/fitted/lock.json) | [Summary](../runs/ptbxl/benchmark-v1/test/summary.json), [seed 42](../runs/ptbxl/benchmark-v1/test/seed-42/report.json), [seed 43](../runs/ptbxl/benchmark-v1/test/seed-43/report.json), [prediction files](../runs/ptbxl/benchmark-v1/test/) |
| MIT-BIH 200 samples, z-scored | [Recipe](../prepared/285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb/dataset.json), [split](../prepared/285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb/split.json), [examples](../prepared/285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb/examples.jsonl.gz) | [Seed 42](../runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth), [seed 43](../runs/mitbih/benchmark-v1/fitted/seed-43/checkpoint.pth), [lock](../runs/mitbih/benchmark-v1/fitted/lock.json) | [Summary](../runs/mitbih/benchmark-v1/test/summary.json), [seed 42](../runs/mitbih/benchmark-v1/test/seed-42/report.json), [seed 43](../runs/mitbih/benchmark-v1/test/seed-43/report.json), [prediction files](../runs/mitbih/benchmark-v1/test/) |

| Completed experiment or check | Evidence and scope |
| --- | --- |
| Target-policy effects | [PTB-XL prevalence audit](../runs/ptbxl/label-policy-v1.json) |
| Early corrected development runs | [PTB-XL official development baseline](../runs/ptbxl/official-baseline-v1/), [early threshold fit](../runs/ptbxl/thresholds-v1/) and [MIT-BIH grouped imbalance comparison and refit](../runs/mitbih/imbalance-v1/comparison.json). Earlier preparation versions are historical development artifacts. |
| Preprocessing and lead II | [PTB-XL matched normalization](../runs/ptbxl/preprocessing-v2/comparison.json), [MIT-BIH matched normalization](../runs/mitbih/preprocessing-v2/comparison.json), [PTB-XL development threshold refit](../runs/ptbxl/preprocessing-v2-thresholds/threshold_fit.json) and [separately trained lead-II run](../runs/ptbxl/preprocessing-v2-single-ii/). |
| Architecture ablations | [PTB-XL terminal-state BiLSTM comparison](../runs/ptbxl/architecture-v1/comparison.json) and [MIT-BIH prior-RR comparison](../runs/mitbih/architecture-v1/comparison.json). Each is a one-epoch development comparison. |
| Subgroups and acquisition holdout | [PTB-XL subgroup reports](../runs/ptbxl/subgroups-v1/), [MIT-BIH subgroup reports](../runs/mitbih/subgroups-v1/) and the separate [PTB-XL site-holdout model report](../runs/ptbxl/site-holdout-v1/report.json). |
| Serving and reproducibility | [Development waveform serving checks](../runs/phase6-smoke/report.json), [byte-identical training replays](../runs/phase7-smoke/final-replay-hashes.json), [Chrome and PDF checks](../runs/phase10-checks/browser-report.json), [production readiness and access](../runs/phase11/hosting-smoke.json), [real Chrome-to-Waitress checks](../runs/phase11/chrome-production-smoke.json) and [local HTTP latency and memory](../runs/phase11/deployment-benchmark-final.json). |

## Reproduce the primary benchmark

Run from the repository root in the PowerShell window where you set up the project dependencies. Use the local native WFDB releases and a fresh output directory. The prepare commands print the content-derived bundle paths. The verified workspace IDs appear above. A preparation code or dependency version change can change the ID. Use the path reported by your run. [Windows setup](REFERENCE.md#run-the-dashboard-on-windows)

```powershell
$ptbBuild = python -m src.data.prepare ptbxl --data-dir data/ptbxl --normalization centered_mv
if ($LASTEXITCODE -ne 0) { throw "PTB-XL preparation failed" }
$mitBuild = python -m src.data.prepare mitbih --data-dir data/mitbih --window-samples 200 --normalization per_channel_zscore
if ($LASTEXITCODE -ne 0) { throw "MIT-BIH preparation failed" }
$recipes = @{
    ptbxl = $ptbBuild[0]
    mitbih = $mitBuild[0]
}
foreach ($dataset in @('ptbxl', 'mitbih')) {
    $prepared = $recipes[$dataset]
    $out = "runs/$dataset/benchmark-reproduction"
    python -m src.training.benchmark_protocol plan --prepared $prepared --raw-dir "data/$dataset" --out-dir $out
    if ($LASTEXITCODE -ne 0) { throw "Protocol planning failed" }
    python -m src.training.benchmark_protocol train --prepared $prepared --raw-dir "data/$dataset" --out-dir $out
    if ($LASTEXITCODE -ne 0) { throw "Training failed" }
    foreach ($stage in @('freeze', 'verify', 'test')) {
        python -m src.training.evaluate_benchmark $stage --prepared $prepared --raw-dir "data/$dataset" --out-dir $out
        if ($LASTEXITCODE -ne 0) { throw "Benchmark stage $stage failed" }
    }
}
python -m pytest -q -p no:cacheprovider
node tests/test_waveform_frontend.cjs
python -m tests.verify_delivery
```

The `freeze` stage fits temperature scaling and, for PTB-XL, per-label decision thresholds on separate validation patients. `verify` checks digests without scoring tests. `test` consumes the locked artifacts and publishes per-example evidence. Follow [the deployment commands](DEPLOYMENT.md#local-and-private-hosting) to serve the delivered primary bundles. The [input examples](REFERENCE.md#research-upload-api), [acquisition commands](REFERENCE.md#subgroups-and-acquisition-generalization) and [external manifest instructions](GENERALIZATION.md#running-an-independently-adjudicated-cohort) cover the additional entry points.

The delivered locks record NumPy 2.5.4, SciPy 1.18.1, scikit-learn 1.9.1, Torch 2.15.0 and WFDB 4.3.1. The recorded runs used Python 3.14.0 with CPU Torch. Use the lock-supported versions for auditing the published artifacts. A fresh run records its own environment and produces its own lock.

Delivery verification passed 111 Python tests and the Node frontend regression. The artifact verifier reads the delivered manifests and predictions, verifies their hashes and membership, and reloads the frozen checkpoints without performing inference. It checks the installed dependencies against the frozen lock. [Delivery verification report](../runs/phase12/verification.json)

## Final evidence table

| Audit issue | Status | Final evidence and scope |
| --- | --- | --- |
| Historical claims and checkpoint misuse | Implemented and verified | Legacy digests match, and current loaders reject archived bundles. The historical numbers remain labeled. |
| MIT-BIH patient and excerpt leakage | Implemented and verified | Canonical records, 201/202 alias, coordinate audits and patient-disjoint manifests. Known derivative excerpts remain excluded. |
| PTB-XL fold leakage, label collapse and unmapped targets | Implemented and verified | Official split, independent diagnostic indicators, masks, source annotation metadata and locked fold-10 scoring. |
| Stale caches, preprocessing mismatch, wrong leads or geometry | Implemented and verified | Content-keyed manifests, shared waveform contract, checkpoint validation and named-lead parity tests. |
| Imbalance and concentration by subject | Implemented and verified | Training-only weights, grouped development comparison and per-class patient support. Rare-class accuracy remains limited in the actual holdout. |
| Loss reduction, run reproducibility and test-driven selection | Implemented and verified | Numerical references, byte-identical CPU smoke replay, development-only selection and pre-test artifact locks. |
| Temporal architecture behavior | Implemented and verified | Directional-state assertions and separate matched development runs. Longer training and external advantage remain unmeasured. |
| Calibration, thresholds and incorrect confidence claims | Implemented and verified | Separate development fitting roles, hashed provenance and task-specific held-out reliability reports. Calibration performance varies by dataset and seed. |
| Forced classes, malformed inputs and arbitrary XML values | Implemented and verified | Versioned bounded parsers and explicit contract, quality, abstention and error responses. |
| Stale frontend summaries, class order and exports | Implemented and verified | Request-state tests, observed PDFs, and browser-to-Waitress evidence for both tasks. |
| Internal demographic and acquisition disparities | Implemented and verified | Frozen subgroup estimates with patient-bootstrap uncertainty and a separate patient-disjoint site experiment. These are observational estimates. |
| Resource limits, readiness and local runtime | Implemented and verified | Real production HTTP tests and recorded cold/warm, concurrency and memory measurements. |
| Quality guardrails or model scores as general rejection | Implemented but awaiting empirical validation | Specific physical faults have software tests. Representative noise, corruptions and acquisition shifts need separate measured rejection evidence. |
| PTB-XL duplicate safeguards beyond exact hashes | Implemented but awaiting empirical validation | Exact source checks are verified. A morphology-based near-duplicate search is outstanding and requires a fixed matching protocol and source review. |
| External generalization | Blocked by a named dependency | Needs an independent cohort with compatible waveforms, equivalent adjudication and documented patient-overlap review. The frozen evaluator passed synthetic software checks. |
| MIT-BIH detector-plus-classifier and wearable ECG | Blocked by a named dependency | Needs a detector, continuous reference annotations for misses and false detections, and verified device/lead compatibility. Current serving rejects continuous input. |
| Population-level fairness | Blocked by a named dependency | Needs adequately supported independent patient groups and suitable demographic data. Race and ethnicity evidence is unavailable here. |
| Institutional hosting | Blocked by a named dependency | Needs a provisioned target host, TLS proxy and approved access integration. Local measurements characterize the tested Windows setup. |

## Remaining experiments and dependencies

- **External transport of both tasks.** Obtain the independently adjudicated inputs and patient-linkage documentation described in the [external cohort specification](GENERALIZATION.md#running-an-independently-adjudicated-cohort), then run its `plan` and `test` commands. Any adaptation needs a separate patient partition and separately untouched evaluation.
- **Continuous MIT-BIH and real noise or distribution shift.** Collect or qualify an annotated continuous cohort with actual MLII and V1 and a validated beat detector. Freeze the detector and acceptance policy before measuring missed and spurious detections, classifier performance, lead exclusions and delay. Real wearable suitability additionally requires device-specific geometry and population evidence.
- **Near-duplicates and longer-run generalization.** Validate a near-duplicate protocol against reviewed sources and use a separately planned development-only architecture or duration comparison for broader seed and overfitting estimates. Extension of any final evaluation needs a new untouched cohort or a prespecified independent evaluation design. CUDA reproducibility needs a compatible GPU runtime.
- **Institutional serving.** Provision the target edge and run the [deployment smoke and latency commands](DEPLOYMENT.md#measure-the-deployment) on that host. The local evidence covers a loopback server and the stated fixtures.
