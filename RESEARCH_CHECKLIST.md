# ECG Research verification record

See [download and verification](docs/DOWNLOAD.md) and [dataset notices](data/NOTICES.md). Private installation logs and account operations are retained only on the owner’s computer.

## Selected prediction workflow · 12 December 2026

- [x] Defined six defaults and one explicit 500 Hz BiLSTM research variant in the [shared input policy](src/study/workflow.py). The API checks the requested architecture, rate and mode against the exact bundle. The prediction form and current benchmark obtain the choices from the same catalog.
- [x] Ran both [training commands](docs/REFERENCE.md#train-and-publish) with project-local PyTorch 2.11.0+cu128 on CUDA 12.8, NVIDIA GeForce RTX 5060, device 0. All seven fits completed two epochs, 16,834 training ECGs per epoch and 264 optimizer steps per epoch. Each exported checkpoint records precision, peak allocation, seed, physical batch, accumulation, fitted schema, native waveform contract, labels, temperature and thresholds.
- [x] Locked seven checkpoint SHA-256 identities before scoring. The [lock](runs/ptbxl/workflow-v1/lock-with-optional.json) hashes to `ee93a4cd4245386f28d06c9f4d2b8b9e139a6138c33af8b34cfd1b7e40f683fe`. Checkpoint-specific protocol, identity, test predictions, metrics and report digest are in each sibling directory. All seven reports cover 2,121 ECGs and 1,843 patients. [Measured results and limitations](docs/MODEL_CARD.md#selected-prediction-workflow)
- [x] Passed 144 Python tests and both Node frontend suites. The [workflow tests](tests/test_workflow.py) cover all defaults, explicit opt-in, wrong candidates, forbidden fields, conflicting rates, fitted training statistics and independent missing flags. On one real fold-10 ECG, all seven JSON predictions reproduced the independent CPU forward pass within 0.0000001 and matched the saved GPU decisions. The largest CPU/GPU absolute score difference was 0.0000451. The [HTTP check](tests/workflow_http.ps1) scored seven CSV requests through Waitress, matched the seven report hashes and checked each comparison’s waveform identity. ResNet1D at 500 Hz accepted blank height and weight. BiLSTM at 500 Hz returned different hashes for default and opt-in predictions.
- [x] Kept the previous model collections and reports. The seven fits use a new directory on D: and supersede the prediction defaults. The independent `fusion-v2` comparison and `paired-v1` artifacts retain their original identities. A fresh external cohort would be needed to evaluate these choices on previously unexamined patients.

## Follow-up GPU comparison · fusion-v2

- [x] Preserved the original study and registered expanded configurations only inside the separate training process. See the [frozen training plan](runs/ptbxl/fusion-v2/protocol.json), SHA-256 `cee399d8b88fb2f64e4b1f7c12e9393002cc2ff13e958fc0ee6d2a1c9bca3b0d`. Reuse the 12 verified paired waveform controls with identical patients, seeds, learning rate, two epochs, effective batch 64 and development roles.
- [x] Confirmed CUDA allocation and backward pass on the RTX 5060. All six architecture/rate checks updated the metadata branch. The largest 500 Hz smoke allocation was 119,094,784 bytes. The 18 focused tests for this comparison and the paired pipeline passed.
- [x] Started an independent Windows process through [scripts\training\Start-Fusion.ps1](scripts\training\Start-Fusion.ps1). Check the [live status](runs/ptbxl/fusion-v2/status.json) and [training log](runs/ptbxl/fusion-v2/20261211-211743-433.log). Running the same launch command again after an interruption reuses completed checkpoints and restarts an unfinished fit. Windows sleep suspends work and shutdown or sign-out can terminate it.
- [x] Completed 60 GPU fits. Pooled fold-9 labelwise accuracy selected age, recorded sex and weight as the shared configuration. The [selection lock](runs/ptbxl/fusion-v2/lock.json) also records one choice per architecture and rate, shared by both seeds.
- [x] On 12 December 2026, verified 72,114 saved predictions from the 12 waveform controls and 22 distinct selected fusion checkpoints, including the paired accuracy changes and patient bootstrap intervals. The highest primary per-label accuracy was 87.04% for ResNet1D at 100 Hz. Its improvement of 0.17 percentage points had a 95% interval of −0.26 to +0.60. This follow-up reuses an already examined test set and is exploratory. [Accuracy report](runs/ptbxl/fusion-v2/accuracy.html) · [Per-seed results](runs/ptbxl/fusion-v2/RESULTS.md) · [Verified file hashes](runs/ptbxl/fusion-v2/verification.json)

Delivery record for 11 December 2026. The [Windows commands](docs/REFERENCE.md#run-the-dashboard-on-windows), [paired model card](docs/MODEL_CARD.md#paired-ptb-xl-study) and [curation procedure](docs/REFERENCE.md#review-and-retraining) distinguish measured evaluations from software tests.

## Scope and preservation

- [x] Inspected repository instructions, current preprocessing, training, inference, dataset manifests, historical artifacts and tests before editing. No applicable `AGENTS.md` was found. The working directory had no Git metadata. Kept the previous environment archive, historical CNNs, benchmark reports and legacy files.
- [x] Preserved the pre-evaluation plan. Seed 42 is primary and 43 is replication. The six native waveform models and all demographic, fusion and imputation arms were fixed before new fold-10 scoring. The patient-role assignments and fixed optimization budget are recorded in [protocol.json](runs/ptbxl/paired-v1/protocol.json).
- [x] Kept project runtimes, the CPU virtual environment, CUDA libraries, package cache and temporary working files under the D: project. No global package replacement was required.

## 1. GPU and training checks

- [x] The project base environment was PyTorch 2.15.0+cpu. The local `.runtime/cuda` overlay supplied PyTorch 2.11.0+cu128 and torchvision 0.26.0+cu128. PyTorch enumerated one NVIDIA GeForce RTX 5060, index 0, CUDA 12.8. The recorded check reported 7,373,586,432 free of 8,518,041,600 bytes. Device allocation and finite forward/backward gradients passed. Default training fails closed if CUDA is unavailable. The CPU path requires explicit selection.
- [x] Ran six real-data optimizer smoke steps before training. Verified model and input devices in forward hooks and checked the parameter update. The 100 Hz physical batch was 64 × 1 and the 500 Hz batch 32 × 2. Peak allocated tensor bytes at 500 Hz were 92,424,192 for Transformer, 92,380,672 for ResNet1D and 119,088,640 for BiLSTM. These numbers measure allocated tensors during the smoke steps. Total driver and serving memory can differ. [Smoke evidence](runs/ptbxl/paired-v1/smoke.json)
- [x] Used deterministic FP32 training, two CPU threads, zero loader workers, cuDNN deterministic mode with benchmarking disabled and `CUBLAS_WORKSPACE_CONFIG=:4096:8`. The trained bundles include seeds, step counts and peak memory. Reproduction on different hardware or builds remains unmeasured.

## 2. Native paired manifest

- [x] Checked both WFDB trees and the corrected v1.0.3 targets for all 21,799 ECGs. Verified source paths, hashes, headers, gain, units, lead order, native geometry and quality. Each manifest row carries one ECG, patient, fold, target and mask shared by its two sources. Split and source identities feed the dataset and checkpoint contracts. The loader checks hashes before using waveforms.
- [x] Matched 16,834 training, 2,108 development and 2,121 evaluation ECGs. The respective patient counts were 14,615, 1,884 and 1,843. The paired test cohort covers 96.50% of 2,198 source rows. The [manifest](prepared/paired-v1/dataset.json) separates rate-specific counts and reasons. See [the model card](docs/MODEL_CARD.md#population-and-input) for label policy and coverage limitations.

## 3. Training, selection and frozen evaluation

- [x] Trained CNN + Transformer, custom ResNet1D and terminal-state CNN + BiLSTM at 100 and 500 Hz with the same paired patients, loss and two-epoch Adam budget. Effective batch 64, learning rate 0.001, 264 optimizer steps per epoch. Each seed received a separate fit. All 24 candidates selected epoch 2 by minimum selection BCE.
- [x] Split fold 9 into disjoint selection, temperature and F1 threshold groups of 628 patients each. Stored the calibrated checkpoint, decision policy, dataset identity and fitting history per candidate. The [lock](runs/ptbxl/paired-v1/lock.json) lists every checkpoint digest. Held-out results, metrics, 500-draw paired patient intervals, slice support and prediction hashes are linked from the [report index](runs/ptbxl/paired-v1/reports.json).
- [x] Evaluated the 24 frozen candidates on the same 2,121 fold-10 records. The largest observed seed-42 waveform macro AP was 0.7722 for ResNet1D at 100 Hz (95% interval 0.7550–0.7932). Its exact match was 57.47% and labelwise accuracy 86.87%. These metrics have different denominators. No across-population or longer-training claims follow. [Per-seed results and paired differences](docs/MODEL_CARD.md#held-out-paired-results)

## 4. Metadata, missingness and imputation

- [x] Prespecified the 100 Hz Transformer. Checked raw age, sex and measurement availability in each partition. Preserved age 300 as 90+ and gave unknown age its own flag. Used training-only scaling and independent 25% masking of known height and weight during fitting. Compared demographic-only, age/sex fusion, each measurement separately, both, and experimental estimates with the matched ECG-only model.
- [x] Fitted separate supervised median and ridge estimators with and without waveform summaries. Generated grouped out-of-fold training predictions in [oof.json](runs/ptbxl/paired-v1/oof.json). The [test regression report](runs/ptbxl/paired-v1/regression-test.json) gives MAE by measurement and subgroup. ECG plus demographic MAE was 6.145 cm and 9.538 kg on patients with known targets. Missing-target performance is unknowable from those rows alone.
- [x] Retained explicit missingness for serving. The primary estimated-minus-explicit AP interval was −0.0048 to 0.0007 and the log loss interval −0.0005 to 0.0020. No downstream improvement was established. [Fusion and measurement findings](docs/MODEL_CARD.md#metadata-availability-and-fusion)

## 5. Prediction and benchmark pages

- [x] Added exact architecture/rate lookup, comparison on a single accepted file, optional 100 Hz Transformer context, native file limits and separate original reference routes. Verified report and checkpoint identity checks, including unavailable states. The interface default is the Transformer. The MIT-BIH contract remains a 200-sample MLII/V1 beat at 360 Hz.
- [x] Checked browser predictions through Waitress for a 100 Hz CSV with context, a 621,939-byte 500 Hz CSV and a 360 Hz MIT-BIH XML. Switching models retained lead II and the 2× time window. Verified the 500 Hz seed-43 ResNet1D report (AP 0.7737 and log loss 0.3098) and five per-label matrices. The server returned ready for both datasets and 24 available reports. Seed 43, metadata-only and estimated arms remain evaluation-only.
- [x] Updated request generation checks, original file identity, PDF provenance, JSON export and structured failures. Fixed the multipart boundary buffer exposed by larger native-rate files. The historical load and latency measurements in the deployment guide concern their original hardware and models.

## 6. Attribution

- [x] Computed and checked signed raw-logit Integrated Gradients and across-lead Grad-CAM on development examples including mistakes. Validated alignment, occlusion sensitivity and weight randomization. Checked stale label and input responses. The live fusion explanation disclosed fixed context. [Per-example development checks](runs/ptbxl/paired-v1/attribution.json)
- [x] Eight of ten primary configurations passed each method. Both BiLSTMs failed the release gates and remain disabled for attribution. The measured IG residual maxima were 0.3269 and 0.6191 against 0.05. Grad-CAM won 3/8 and 1/8 matched occlusion comparisons against a requirement of 5/8. Clinical localization is unvalidated.

## 7. Feedback and original files

- [x] Added a signed, one-hour, process-scoped prediction receipt with original-byte and model identities. Ordinary uploads are transient. Authorized explicit saves write originals, predictions, pending reviews and history in one SQLite transaction. The review and curator keys have different roles and stay private.
- [x] Tests cover exact CSV/XML bytes, comparison request linkage, wrong files and keys, duplicate submissions, unknown labels, approvals, conflicts, deletion and injected transaction rollback. The real local export is header-only. Offline exports and snapshots need separate retention and deletion. [Access, review and deletion](docs/OPERATIONS.md#feedback-training-and-deployment)

## 8. Curated data and retraining

- [x] Added consensus review, canonical waveform hashes, verified recording keys across rates and stable subject partitioning. Quarantine covers unresolved identities, quality failures, benchmark matches and conflicting labels. Canonical hashes use ordered mV rounded to one millionth of a mV. Independently verifying subject and recording linkage is still necessary for transformed copies or previously unseen uploads.
- [x] Built a signed real snapshot with zero eligible and zero quarantined records. Its ID is `f80ea92cc46f940de1c96fdf81ed6a2bfeb72f54387a9d6e71ebf298c40bf724`. The eligibility check rejected all three dataset/rate paths before training.
- [x] Exercised authorized API submission, CLI review, export, snapshot, masked training, fitting, locking and original-versus-candidate evaluation on 50 synthetic PTB-XL and 30 synthetic MIT-BIH subjects in a disposable database. Both CUDA workflows completed. No synthetic result entered the real database or serving catalog.
- [ ] **Real feedback evaluation remains blocked by data.** At each PTB-XL rate the minimum counts by training, selection, calibration, threshold and test group are 10/5/5/20/10 distinct patients. MIT-BIH requires 10/5/5/0/10. Patient hashing and class support can require more than 50 or 30 subjects. No real candidate has been trained or promoted. After independent review and approval, run the [exact snapshot and retraining commands](docs/REFERENCE.md#review-and-retraining). The primary feedback comparison is held-out log loss under the recorded two-epoch fine-tuning protocol.

## 9. Verification and evidence

- [x] `python -m pytest -q -p no:cacheprovider --disable-warnings --tb=short` passed 129 tests with 53 warnings. This includes API tests for fixed-context attribution, blocked BiLSTM maps, signed-file mismatch, quality failures and review history. Both Node suites passed. `python -m tests.verify_delivery` verified two historical bundles, four frozen evaluations, subgroup support, deployment identities and legacy hashes.
- [x] `python -m src.study.verify --raw` audited raw WFDB hashes, locks, out-of-fold membership and 50,904 saved predictions, matching their sources, targets, masks, scores, decisions, thresholds and aggregate metrics. Verification reads frozen outputs without repeating fold-10 inference.
- [x] Updated the [README](README.md), [model cards](docs/MODEL_CARD.md) and [deployment guide](docs/DEPLOYMENT.md). No historical benchmark was superseded. The paired cohort and its reports have their own identities.

| Artifact | SHA-256 or content ID |
| --- | --- |
| Paired dataset recipe | `3e14f46cab8c5e18a2e776796d5686f9943b391108b94d3a81f60480746dc80c` |
| Smoke checks | `2e48209d0e5e8620b8366fdb60b118dc08a379a4d588c3e6dd7013795e9447c2` |
| Study protocol | `52c7c9581e7dbd658a841954680d9606822d682c3074343a25ea646be31ce722` |
| Candidate lock | `6f7bb69e4b22b6c2e3759b4bfcb327784959434443baf515248362be67771881` |
| Report index | `4f59a015b9c6d3e55bab21016fdcf2344e9e5062a267da33d92ee03e62459960` |
| Attribution | `00dd0928d63d817f7194d131539fb71a3c275c8b56771e92844396daec853738` |
| Historical PTB-XL CNN, seed 42 | `098ea870246f8dc27d0d61c710ab5b331b797e758c278d99573f3ffe6c017f86` |
| Historical MIT-BIH CNN, seed 42 | `745ccaf3f5158cb970950e4ec19475433b0b14e3bc4966b7ca1975a96525b3a3` |
