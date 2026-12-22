# ECG remediation checklist

## Phase 1 — Baseline, legacy artifacts, and claims

- [x] Inspected applicable instructions, workspace layout, data loaders, training and evaluation code, model definitions, inference, API, frontend, configuration, tests, and documentation. The workspace has no Git metadata and no applicable `AGENTS.md` was found.
- [x] Reproduced the MIT-BIH historical cache from the raw inputs. All 125,550 windows and labels matched. The source included 48 full recordings and 23 overlapping excerpts. All 47 subjects appeared in every partition. Grouping records 201 and 202 as the same subject follows [PhysioNet's MIT-BIH documentation](https://physionet.org/content/mitdb/1.0.0/).
- [x] Reproduced 3,324 historical MIT-BIH test windows with the same source and beat center as a training window, and 5,538 test windows sharing any raw recording time with training, out of 18,832 test windows. The historical checkpoint reached **99.25% accuracy and 0.957 macro F1** on that leaked split.
- [x] Reproduced **70.36% accuracy and 0.607 macro F1** on the 3,289 historical PTB-XL test ECGs with alphabetical single-label targets. The reconstructed local patient split had zero patient overlap and assigned 1,533 official fold-10 records to training. The original run did not save a split manifest. [PhysioNet's PTB-XL fold guidance](https://physionet.org/content/ptb-xl/1.0.3/).
- [x] Recorded the earlier five-epoch pilot as evidence of split sensitivity. It used equal training class counts and the same 3,750 test beats across both arms, with the excerpt files excluded. Beat-wise versus patient-disjoint accuracy was 83.6% versus 69.3%, and macro F1 was 0.704 versus 0.485. Both arms had zero fusion-beat recall. The pilot was not rerun for this phase. Fully trained unseen-patient performance remains unmeasured.
- [x] Moved eight original artifacts to [`models/legacy/`](models/legacy/README.md) and recorded their pre-move SHA-256 hashes. Historical MIT-BIH NumPy caches are retained for reconstruction and are ineligible for the corrected protocol.
- [x] Retired the historical serving path, returned HTTP 503 for unavailable predictions, disabled upload and export controls, and removed clinical summaries, wearable options, and unsupported latency claims.
- [x] Verified all eight archived files against their pre-move SHA-256 values. Confirmed that historical training cannot write under `models/` or reuse an existing run directory.
- [x] Ran `python -m pytest -q -p no:cacheprovider` before and after the changes. The baseline had two passing tests. The updated suite had seven passing tests, including archive integrity, run output protection, readiness and prediction gating, and disabled upload and export controls. Both runs emitted two upstream WFDB warnings about pandas deprecations.
- [x] Exercised the dashboard, both model pages, and their local JavaScript assets through Flask's test client. All returned HTTP 200. Readiness and prediction returned HTTP 503, including for malformed requests. Node parsed all frontend scripts.

The previous audit reproduced malformed-input predictions, lead and sampling-rate sensitivity, the misleading PTB-XL summary mapping, loss reduction errors, subgroup differences, and calibration on the old splits. This phase reran the original checkpoint evaluations and partition reconstruction. It used the other findings as historical evidence for the matrix. PTB-XL near-duplicate detection, independent-cohort performance, clinical or wearable compatibility, and production latency remain unverified.

The eight original artifacts were relocated without modification. The corrected benchmark and application cannot use the old checkpoints. No checkpoint, dataset partition, or report was regenerated in this phase. Serving predictions requires the corrected data, training, evaluation, and inference phases below.

## Phase 2 — Versioned datasets and checkpoint contracts

- [x] Implemented `python -m src.data.prepare` and a verified reader that returns the waveform, target, and example ID together. Every prepared bundle includes the schema, release identifiers, label and split policies, preprocessing and dependency versions, and hashes of the actual source bytes and generated files.
- [x] Rebuilt MIT-BIH from the 48 canonical recordings. The manifest preserves all 112,647 source annotations and the inclusion decision for each. The split groups records 201 and 202, and uses only annotation and subject class counts to choose from 10,000 seeded candidate assignments. No predictions were involved.
- [x] Verified distinct raw-built MIT-BIH bundles for the explicit 200- and 256-sample geometries. The historical NumPy cache and 256-sample field in the historical training config retain their original meaning. The new reader requires a versioned bundle.
- [x] Implemented PTB-XL native 100 Hz loading and official folds, five ordered multilabel targets, source SCP likelihoods and validation flags, and explicit exclusion of examples with no mapped diagnostic superclass. The waveform reader verifies both header and signal bytes. Its source-backed design avoids an additional 1.1 GB float32 cache.
- [x] Implemented checkpoint metadata, weights-only loading, exact model shape and type checks, and optional expected dataset and preprocessing comparisons. The bundle records run provenance, train-only weighting or sampling, validation epoch selection, calibration/threshold fitting provenance, and report hashes. Unfitted policies are explicit.
- [x] Added a versioned prediction and evaluation path. Each scored row includes example ID, partition, input hash, preprocessing, dataset/split identities, and checkpoint identity. Reports hash the exact per-example predictions used to compute their metrics. External inputs carry a caller-supplied ID and hashes for both submitted values and the preprocessed tensor.
- [x] Verified reuse of both MIT-BIH bundle identities on a second invocation. Compared nine cached windows per recipe with independently read WFDB samples and reference annotation coordinates. The tensors matched exactly. A temporary checkpoint with untrained weights verified the two-channel model contract on real validation examples. No model performance was measured.
- [x] Verified the PTB-XL bundle against all 21,799 local records and 18,869 patient assignments. Official fold membership and patient isolation matched for every manifest row. Full-manifest diagnostic counts matched the source metadata: CD 4,898, HYP 2,649, MI 5,469, NORM 9,514, and STTC 5,235. Nine independently read WFDB waveforms matched on-demand tensors exactly.
- [x] Ran `python -m pytest -q -p no:cacheprovider` after the final contract changes. All 11 tests passed. WFDB emitted upstream pandas deprecation warnings. Tests cover cache identity changes, corrupt artifacts, PTB-XL patient conflicts, source file mutations, wrong shape and preprocessing, invalid fitting provenance, and prediction/report lineage.

The default MIT-BIH bundle `1d4f247ad029ccacf56bfe8d19c2d8c734466676287c3ba9946a88c3316311c2` contains 53,333 training, 20,730 validation, and 20,080 test beats. There are 23, 8, and 8 subjects contributing included beats, respectively. The 256-sample alternate bundle `7763335e555c0091b55f5b0e63877420f88a5f15edd4878a474808d9daba09d4` contains 53,328, 20,729, and 20,078 beats. The two split manifest hashes are `6738f06ba763e482441e06e1222d03d4a869d1b7ba793bbf16e05c76173e4df5` and `2bf6f818f989df90d9474fb7f6d5f6de5afef89c6623b0b14a695378257ffa8c`.

The PTB-XL bundle `0454b7bec7c9c626917a83f274d72763b50b320f0d71740a34addda4b7d2f13f` contains 17,083 training, 2,146 validation, and 2,158 test ECGs. Its split hash is `0f8a947e6dbc7fd7695dbc7f0bbf482a0684a6982c37507593248a3060d8e660`. It excludes 411 records without a mapped diagnostic superclass and one record with a flat or degenerate lead.

The required MLII/V1 lead pair excludes eight MIT-BIH recordings, with 15,324 mapped annotations excluded for missing leads. In the default recipe, another 27 mapped windows cross a record boundary and 3,153 annotations have no mapped class. Test Q support is five beats from one subject. The split cannot provide a robust Q estimate from this cohort. Exact cross-partition source duplication was checked. PTB-XL near-duplicate searching remains unmeasured. The historical caches and checkpoints are ineligible for both new recipes. Phase 2 produces prepared data and contract evidence. Fresh model training, calibration, subgroup and external evaluation, and dashboard integration belong to later phases.

## Phase 3 — Frozen dataset partitions

- [x] Preserved the primary MIT-BIH holdout from Phase 2 and froze four grouped development folds within the primary training subjects. Development folds are listed in `split.json` and accessible through `PreparedDataset.development_fold`. The primary validation and test subjects are outside every development fold.
- [x] Pinned the 48 canonical recording IDs and 144 release file identities. Verified that the header tape IDs group 201 and 202 under one subject. Identified 23 excluded excerpts using header lineage and equality of digital sample differences, which removes constant baseline offsets. Unrecognized derivatives stay outside the allowlist.
- [x] Added independent checks for subject and recording overlap, repeated canonical centers, and crossing half-open source intervals. The reader checks the manifest again when opening it. Exact raw waveform hashes are a supplemental duplicate diagnostic. PTB-XL near-duplicate screening remains unmeasured.
- [x] Verified all 21,799 PTB-XL manifest rows against the release metadata by ECG ID, patient ID, fold, and native source path. The included counts are 17,083, 2,146, and 2,158. The reader rejected mismatched partition membership in boundary tests.
- [x] Ran the full test suite with 17 passing tests, including a guarded training test that fails on any attempt to open the test partition. The full MIT-BIH audit also checked all 112,647 annotation rows, all 23 derivative classifications, and development subject coverage.
- [x] Compared six development tensors per dataset against direct WFDB reads. All 12 matched exactly.
- [x] Renamed the historical random PTB-XL split and added a split manifest to future archival reproductions. The official trainer is a separate entry point with no legacy checkpoint input.
- [x] Finished the five-epoch CPU run from random initialization. The saved checkpoint selected epoch 5 with fold-9 BCE 0.3219897299866085. Reloaded it with the expected split and preprocessing, checked selection against the epoch history, and scored one validation record to verify lineage. Fold 10 was not scored.

The default MIT-BIH v2 bundle is `aa855f07381ca7c7597be5501e2f06a016b20e526797279afaf95663c191e54c`. Its split hash is `9f4a676c59aff9b8fe4c2f3789013fe296ec9c9e1a4eb36252f9f9866b059a10`. Counts below are beats / recordings / unique subjects.

| MIT-BIH class | Train | Validation | Test |
| --- | ---: | ---: | ---: |
| N | 44,900 / 22 / 22 | 16,611 / 9 / 8 | 18,108 / 8 / 8 |
| S | 1,796 / 15 / 15 | 384 / 7 / 6 | 522 / 5 / 5 |
| V | 4,160 / 17 / 17 | 1,893 / 7 / 6 | 1,082 / 7 / 7 |
| F | 392 / 8 / 8 | 38 / 5 / 4 | 363 / 2 / 2 |
| Q | 2,085 / 4 / 4 | 1,804 / 2 / 2 | 5 / 1 / 1 |

Development fold 1 has zero Q positives. Q sensitivity and average precision for that fold are undefined. Development folds 2–4 have Q support from one, two, and one subjects. Test F and Q estimates have only two and one contributing subjects, respectively. A large beat count cannot supply additional independent subjects. No MIT-BIH model was evaluated in this phase.

The PTB-XL v2 bundle is `653f563141a1f4757d2ce2e77665034e4e8a3c487f263ed008760f03bcb5cd00` with split hash `62a5080d929924dea44a7a7ccd2e78b5942d84feccaa5767ad99c7026f674c61`. Class counts below use eligible ECGs. Labels can co-occur.

| PTB-XL support | Train | Validation | Test |
| --- | ---: | ---: | ---: |
| CD | 3,907 | 495 | 496 |
| HYP | 2,119 | 268 | 262 |
| MI | 4,378 | 540 | 550 |
| NORM | 7,596 | 955 | 963 |
| STTC | 4,185 | 528 | 521 |
| Human-validated, all | 11,675 / 17,418 | 2,183 / 2,183 | 2,198 / 2,198 |
| Human-validated, included | 11,590 / 17,083 | 2,146 / 2,146 | 2,158 / 2,158 |
| Unique patients, included | 14,822 | 1,917 | 1,877 |

The inventory of 43,600 native waveform, header, and metadata files matched the supplied PTB-XL release checksum list. The check for exact duplicated waveforms across partitions compares the actual file hashes. It does not assess resampled, shifted, or near-duplicate ECGs.

The training command fits a randomly initialized CNN using unweighted binary cross-entropy and Adam. It loads only the official training and validation waveform partitions, selects the epoch by minimum fold-9 loss, and has no checkpoint input argument. Fold-10 source files were inspected during preparation for identity and eligibility. Their waveforms and targets are outside model fitting, epoch selection, and calibration.

```powershell
python -m src.training.train_official_ptbxl --prepared prepared/653f563141a1f4757d2ce2e77665034e4e8a3c487f263ed008760f03bcb5cd00 --out-dir runs/ptbxl/official-baseline-v1 --epochs 5
```

The fresh checkpoint is `runs/ptbxl/official-baseline-v1/checkpoint.pth` with SHA-256 `dd9a608a1428f7a3cd5cdb498662fc2bfd3bced197fa4ba37b612c2c868cca46`. The v2 manifests supersede the Phase 2 bundles for the current protocol. The old bundles remain historical snapshots. Benchmark reports, calibration, and serving integration remain pending.

## Phase 4 — Targets, thresholds, and imbalance

- [x] Audited the targets and masks against all original PTB-XL SCP dictionaries. Preserved all five superclasses and the order `CD, HYP, MI, NORM, STTC` from the prepared dataset through the checkpoint and predictor. Zero likelihood means unknown and preserves a present diagnostic statement, consistent with the official aggregation example. [PhysioNet metadata](https://physionet.org/content/ptb-xl/1.0.3/) · [Aggregation example](https://physionet.org/content/ptb-xl/1.0.3/example_physionet.py)
- [x] Recorded all 411 unmapped records with an all-false eligibility mask and excluded them from the supervised loss and metrics. One separately excluded ECG had a degenerate lead. The reader now enforces five binary targets, at least one positive target, and a full eligibility mask for included PTB-XL examples. In these examples a zero target means no recorded statement for the superclass under the policy. The model uses independent sigmoid scores and unweighted binary cross-entropy.
- [x] Prespecified maximum per-label F1 on fold 9, with ties closest to 0.5 then higher. The 0.5 fallback applies below 10 distinct positive or negative patients. All five labels qualified for fitting. Saved the fitting predictions, policy, validation report, and threshold checkpoint. Fold 10 was outside score and threshold fitting.
- [x] Documented all MIT-BIH symbols in the README, including the retained paced-beat policy and the separate meanings of Q and rejection. Used inverse square-root class frequency for the weighted arm, with fold-training counts only and mean weight one. Both arms use the same per-fold seed and three epochs with the same shuffling policy. The development protocol fixes pooled out-of-fold macro average precision as the selection objective, with ties favoring the unweighted arm.
- [x] Completed both three-epoch candidates on all four frozen MIT-BIH development folds. The comparison selected inverse square-root weighting by the prespecified pooled macro average precision objective.
- [x] Verified each of the eight saved score files and checkpoint hashes. Reconstructed both pooled reports from their saved prediction IDs and scores and matched the metrics exactly. All 22 tests passed, including the mask, threshold fallback, held-out evidence, and undefined metric checks.
- [x] Refit the selected MIT-BIH weighting on all 53,333 primary training beats. Reloaded the checkpoint, matched its weights and counts to the training manifest, and verified score output on one training beat. Checkpoint `runs/mitbih/imbalance-v1/selected/checkpoint.pth` has SHA-256 `dba8672978c76961ab944ab0942a8c4e9007c8c3662b1ff58857625ba0573dfb`. The primary validation and test partitions remain unscored.

The prevalence audit found 5,144 records with multiple diagnostic superclasses. Dropping statements with likelihood zero would remove 127 STTC positives and leave 13 more records without a mapped superclass. The other four superclass totals would be unchanged. This is a label sensitivity analysis without model predictions.

| PTB-XL class | Historical alphabetical count | Statement present | Positive likelihood only |
| --- | ---: | ---: | ---: |
| CD | 4,898 | 4,898 | 4,898 |
| HYP | 1,862 | 2,649 | 2,649 |
| MI | 3,131 | 5,469 | 5,469 |
| NORM | 9,097 | 9,514 | 9,514 |
| STTC | 2,400 | 5,235 | 5,108 |

PTB-XL fold-9 results are measured on the same 2,146 ECGs used for decision fitting and describe development performance. The checkpoint still uses uncalibrated sigmoid scores. Exact-match accuracy requires all five label decisions to match an ECG's targets. Labelwise accuracy counts correct positive and negative decisions over all ECG-label pairs.

| Label | Threshold | Precision | Recall | F1 | Average precision | Positive patients |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CD | 0.160 | 0.714 | 0.790 | 0.750 | 0.810 | 449 |
| HYP | 0.297 | 0.436 | 0.429 | 0.432 | 0.429 | 242 |
| MI | 0.271 | 0.679 | 0.800 | 0.735 | 0.791 | 486 |
| NORM | 0.482 | 0.784 | 0.934 | 0.852 | 0.896 | 905 |
| STTC | 0.338 | 0.705 | 0.759 | 0.731 | 0.760 | 473 |
| Micro | — | 0.707 | 0.801 | 0.751 | 0.803 | — |
| Macro | — | 0.663 | 0.743 | 0.700 | 0.737 | — |

Exact-match accuracy was 55.68% and labelwise accuracy was 86.22%. The fitted bundle is `runs/ptbxl/thresholds-v1/checkpoint.pth` with SHA-256 `108a08149faf91b358e6a68a68acdb6d264a33e87c48d8c16c5ecdcd04e70dc8`. The data bundles and original checkpoint retain their existing identities. See the README for reproduction commands.

MIT-BIH Q includes 3,619 paced beats, 260 paced-fusion beats, and 15 unclassifiable beats after eligibility filtering. No uppercase P annotations were present. Patient concentration is substantial even before weighting. Training subject 208 supplies 372 of 392 F beats (94.9%), subject 107 supplies 2,077 of 2,085 Q beats (99.6%), and subject 232 supplies 1,382 of 1,796 S beats (77.0%). Held-out subject 213 supplies 362 of 363 test F beats. These are support counts from the frozen manifest.

The MIT-BIH comparison scored each of the 53,333 primary training beats on its held-out development fold. Metrics below use argmax decisions and pool those out-of-fold predictions. Primary validation and test waveforms were reserved. F1, recall, and precision are 0 for F, Q, and S where the pooled predictions contain false positives and no true positives. Average precision uses the full score ranking.

| Class | Beats / patients | Unweighted precision / recall / F1 / AP | Weighted precision / recall / F1 / AP |
| --- | ---: | ---: | ---: |
| N | 44,900 / 22 | .949 / .876 / .911 / .965 | .951 / .864 / .905 / .964 |
| S | 1,796 / 15 | .000 / .000 / .000 / .027 | .000 / .000 / .000 / .028 |
| V | 4,160 / 17 | .249 / .687 / .365 / .488 | .307 / .740 / .434 / .503 |
| F | 392 / 8 | .000 / .000 / .000 / .007 | .000 / .000 / .000 / .011 |
| Q | 2,085 / 4 | .000 / .000 / .000 / .040 | .000 / .000 / .000 / .100 |
| Macro | — | .240 / .313 / .255 / .305 | .252 / .321 / .268 / .321 |

Argmax beat accuracy was 79.08% unweighted and 78.50% weighted. The weighted arm had lower fold macro average precision in three of four folds. Individual fold macro AP averages defined class values and fold 1 omits Q because it has zero positives. Pooled macro AP was the fixed selection criterion. The results describe one fixed training schedule and four dependent development folds. They leave held-out performance unmeasured.

Both arms draw each training example once per epoch. The largest patient draw share ranges from 7.2% to 7.6% across folds. The weighted arm increases the largest nominal patient loss-weight share to 12.2%–14.4%. These shares sum the configured weights and do not measure gradients or causal influence. The comparison and per-fold prediction files are under `runs/mitbih/imbalance-v1/`.

## Phase 5 — Unified preprocessing and input contract

- [x] Added the versioned `physical-ecg-v2` pipeline for preparation, verified dataset access, and inference. WFDB baseline and gain convert digital values into declared physical units. The contract checks the time-major matrix, named leads, units, rate, sample count, input mode, finiteness, and physical scale before normalization. It reorders supported names, with no shape-derived channel identity.
- [x] Kept native 100 Hz PTB-XL records and native 360 Hz MIT-BIH windows. The current path performs no resampling, cropping, padding, or padding masking. Single-lead PTB-XL selects its named lead in preparation, checkpoint metadata, and inference. The permissive historical inference wrappers were replaced. Historical training remains isolated under its historical protocol.
- [x] Added explicit JSON request validation to the Flask prediction routes. Checkpoints must be configured explicitly. The API rejects unsupported modes, malformed numeric input, and incompatible checkpoints. MIT-BIH accepts presegmented beats with MLII and V1 and keeps continuous recording mode unsupported pending detector-plus-classifier validation.
- [x] Added physical-unit guardrails of 0.005 mV minimum standard deviation, ±50 mV absolute range, and a 100 ms sustained-extreme plateau check. The documented limits address gross signal or encoding faults. The plateau rule is a heuristic and can miss brief or soft clipping. It uses no disease morphology rule.
- [x] Rebuilt MIT-BIH using verified source-backed waveforms and compressed example manifests. Compared with Phase 3, 11 windows were newly excluded by the plateau rule. The 200-sample bundles contain 53,327 train, 20,725 validation, and 20,080 test beats. The original eight lead-incompatible recordings remain recorded in the manifest.
- [x] Verified 29 tests. Invalid JSON waveform probes used a model whose forward method would fail the test if called. Confirmed that direct native WFDB reads and reordered microvolt representations yield matching tensors for both MIT-BIH normalization methods. A lead-II checkpoint fixture returned exactly matching tensor hashes and scores for a named 12-lead input and its isolated II column.
- [x] Rebuilt the PTB-XL 12-lead and lead-II manifests. Both 12-lead normalization arms retain the same 17,071 training, 2,144 validation, and 2,157 test ECGs. Fifteen additional records fail the plateau check. The lead-II bundle has 17,082, 2,146, and 2,158 eligible records and two plateau exclusions.
- [x] Verified exact tensor parity with independent WFDB reads on development examples from both PTB-XL normalization arms. Verified reordered microvolt equivalence within `atol=rtol=1e-6`. With the retrained MIT-BIH checkpoint, a native beat produced identical scores through the dataset and HTTP routes. An equivalent reversed microvolt representation matched within tolerance. Continuous input returned 400 and a superseded checkpoint returned 503.
- [x] Verified the retrained lead-II checkpoint through the HTTP route. A full named record and its isolated II column gave identical scores to the dataset path. The one-epoch run selected fold-9 BCE 0.432829. Its checkpoint SHA-256 is `348b95eaab6bdda14ad4cb8c2c67b427fe42f4f4d14d41d85f893a0f32fbf6ad`.
- [x] Verified the selected 12-lead PTB-XL checkpoint through the HTTP route. Native and equivalent reordered microvolt inputs matched the dataset scores within the documented tolerance. A one-column input and a 500 Hz request returned HTTP 400.
- [x] Completed both matched development comparisons and reloaded the selected checkpoints against their manifests. PTB-XL selected centered millivolts by fold-9 macro average precision, 0.754824 versus 0.718365 with z-scoring. Both arms used two epochs and the same 17,071 training and 2,144 validation ECGs. The lead-II model was a separate one-epoch run, outside this comparison.

MIT-BIH's matched two-epoch comparison selected z-scoring by primary validation macro average precision, 0.566685 versus 0.535384 for centered millivolts. Both arms used the same 53,327 training beats and 20,725 validation beats, the same seed, CNN and train-only inverse-square-root weighting. The validation comparison files and new checkpoints are under `runs/mitbih/preprocessing-v2/`. This is a short development comparison with one seed. It leaves held-out performance unmeasured.

The selected checkpoint hashes are `2fd73efc34ace4a3abd4b39179ef6b352096a0889e648a852983bc9ad703a6ab` for `runs/ptbxl/preprocessing-v2/centered_mv/checkpoint.pth` and `960cdf94249cc2657f1fcfa13d01e2c847fc90c06aa56351c21d080f80c040fb` for `runs/mitbih/preprocessing-v2/per_channel_zscore/checkpoint.pth`. Model-specific thresholds and calibration, held-out metrics, continuous beat detection, and browser workflow integration remain pending.

Previous preprocessing checkpoints and decision thresholds are version-incompatible with the current pipeline. The new checkpoints require fresh threshold fitting or calibration before those outputs are available. Both held-out test partitions stay reserved.

Disk pressure interrupted the first PTB-XL rebuild. The superseded generated MIT-BIH `.f32` cache files were removed to make room. The v1/v2 manifests and split hashes, original source files, and archived checkpoints remain available as historical evidence. Phase 5 bundles use the native source files when loading waveforms.

| Dataset and recipe | Prepared bundle ID |
| --- | --- |
| PTB-XL 12-lead z-score | `54c819fb296dbb097f59852a62e5e087394212ce3de34670f3456564ce5f78d6` |
| PTB-XL 12-lead centered mV | `cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7` |
| PTB-XL lead II z-score | `ef7717ce86360cf1750e2918ce3b8edecd16e1dded2ccbb5c91fd7c52f0854a4` |
| MIT-BIH 200-sample z-score | `285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb` |
| MIT-BIH 200-sample centered mV | `1ae0d663cf533be919005e950d920d5db0177891e3410599b9599c040244d02f` |

## Phase 6 — Parsing, API behavior, and rejection states

- [x] Added bounded UTF-8 CSV and namespaced ECG Research XML upload readers. CSV supports named leads and an optional first `time_s` or `time_ms` column whose grid is checked against the declared rate. XML requires explicit timing, lead and unit fields in its own schema. It rejects unrelated elements, document types, entity declarations and processing instructions. Expat external-entity and parameter-entity handlers do not resolve resources. The verified Python installation uses Expat 2.7.3.
- [x] Preserved the JSON matrix API and added multipart input, the checkpoint description endpoint, and the `ecg-response-v1` envelope. Contract failures, experimental physical quality failures, classification, abstention, model unavailability and internal failure have separate states. Every prediction response includes a request ID. Model failures return no scores. Strict response serialization rejects nonfinite values.
- [x] Connected both research pages to the loaded contract and explicit source and format metadata. Replaced the dormant legacy exports with print-to-PDF and a JSON export bound to the displayed request. Metadata changes invalidate the prior result. The waveform preview shows the accepted model leads in physical millivolts before normalization.
- [x] Refit the existing prespecified PTB-XL per-label F1 policy on the 2,144 eligible official fold-9 examples using the selected Phase 5 centered-mV weights. All five labels met the minimum validation patient support without fallback. `runs/ptbxl/preprocessing-v2-thresholds/checkpoint.pth` has SHA-256 `7e20afe7a94472d54e476db0e9b7c55ed44a81601c507a06b6a85ad248105301`. Fitting scores, thresholds, patient support and the resubstitution report are in the same run directory. Fold 10 was reserved. The preparation bundle, trained weights, and earlier artifacts were preserved. Prior HTTP response consumers must use the new envelope.
- [x] Exercised the configured checkpoints through Flask with native development examples exported from WFDB. The reordered CSV for `ptbxl:8` returned classification and the XML for `mitbih:101:atr:2` returned scores with `decision_policy_unavailable`. Request and checkpoint identities are saved in `runs/phase6-smoke/report.json`. These are serving checks with development examples.
- [x] Ran the full Python suite with 59 passing tests and reran the upload suite with 30 passing tests after the last request-envelope change. The scientific boundary test compares actual preprocessing tensors across reordered CSV, mixed-unit XML and JSON within the Phase 5 tolerance. Negative cases cover malformed files, wrong schemas, missing samples, request limits, unsafe XML, signal quality, nonfinite model output, unavailable models and disabled experimental rejection. The Node controller test passed metadata submission, delayed responses, waveform display, print action and JSON export binding using simulated DOM and fetch. The full browser attempt could not launch Edge in the sandbox. Live browser rendering and PDF output remain unverified.

The current MIT-BIH checkpoint has no fitted decision policy. Any max-score rule is treated as experimental and yields scores only. PTB-XL thresholds are fitted decision cutoffs. Probability calibration, held-out coverage and error, subgroup performance, generalization to external cohorts, and out-of-distribution rejection remain unmeasured.

To reproduce the threshold fit, use a fresh output directory:

```powershell
python -m src.training.fit_ptbxl_thresholds --prepared prepared/cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7 --checkpoint runs/ptbxl/preprocessing-v2/centered_mv/checkpoint.pth --out-dir runs/ptbxl/preprocessing-v2-thresholds-reproduction
python -m pytest -q
node tests/test_waveform_frontend.cjs
```

## Phase 7 — Training correctness and reproducibility

- [x] Reproduced the loss denominator defect in the original shared trainer. Its loaders used subset samplers over a shared dataset. It divided each partition's accumulated loss by the full dataset length and weighted each class-weighted batch mean by batch size. Historical reports keep their original protocol and loss scaling.
- [x] Replaced the shared accounting with per-batch loss numerators and effective denominators. Hard-target cross-entropy uses the count of valid examples or their summed class weights, excluding the ignored target. Masked BCE averages over valid elements, with element and positive-label weights applied to the numerator. The runner skips empty optimizer updates, uses the group's denominator for gradient accumulation and flushes a partial group. Distributed reduction is unsupported.
- [x] Made both main training modules use distinct frozen training and validation views, and kept the prior entry points under explicit historical names. Selection and early stopping share the configured validation criterion. Runs persist ordered example IDs, membership hashes, the optimizer schedule, separate sampler and loader seeds, deterministic settings, and per-epoch loss numerators, denominators and observation counts. The test partition is outside model fitting, selection and validation export.
- [x] Verified the two `--help` commands and native-data smoke runs. Each run trained for two epochs with 19 observations per partition, three batches per epoch and two optimizer steps with accumulation. Both checkpoints reloaded and exported exactly 19 validation predictions with matching membership, checkpoint and prediction hashes. A PTB-XL repeat with one worker reproduced the weights, loss history and input hashes exactly. Exported logit differences were at most `7.46e-9` and sigmoid score differences at most `1.87e-9`. Evidence is under `runs/phase7-smoke/`. The smoke checkpoints are rejected by serving.
- [x] Verified that the previously configured PTB-XL and MIT-BIH serving bundles still load with their Phase 5/6 hashes. Prepared datasets, original checkpoints and historical artifacts were preserved.
- [x] Implemented and tested development-only PTB-XL final-timestep versus terminal-state BiLSTM and MIT-BIH beat-only versus prior-RR variants. The BiLSTM test probes the classifier input directly and verifies final forward and reverse states. The RR tests verify identical initial beat predictions, trainable context features and isolation by recording and partition.
- [x] Ran the full Python suite with 77 passing tests, then ran 11 focused temporal and split tests after adding the final test-partition guard. The Node frontend controller regression also passed. Two more PTB-XL CPU smoke runs on the exact same source tree produced byte-identical membership, history, run configuration, checkpoint and prediction exports. Their hashes are recorded in `runs/phase7-smoke/final-replay-hashes.json`.
- [x] Ran both MIT-BIH architecture arms for one epoch with seed 42 on 53,327 training beats and 20,725 primary validation beats. Development macro AP was 0.533646 for the beat-only arm and 0.535232 for the prior-RR arm. The RR arm ranked first for this run. The difference is descriptive and uses reference beat times. The run artifacts are under `runs/mitbih/architecture-v1/`.
- [x] Ran both PTB-XL architecture arms for one epoch with seed 42 on 17,071 training ECGs and 2,144 fold-9 validation ECGs. Development macro AP was 0.504242 for the final-timestep arm and 0.543964 for the terminal-state arm. The terminal-state arm ranked first for this run. Verified checkpoint and prediction hashes and ordered validation membership for the saved comparison. Artifacts are under `runs/ptbxl/architecture-v1/`. Both architecture comparisons leave the primary held-out partitions reserved.

Reproduce the completed architecture comparisons in fresh output directories:

```powershell
python -m src.training.compare_architectures --prepared prepared/cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7 --raw-dir data/ptbxl --out-dir runs/ptbxl/architecture-v1-reproduction --epochs 1 --batch-size 64 --threads 2
python -m src.training.compare_architectures --prepared prepared/285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb --raw-dir data/mitbih --out-dir runs/mitbih/architecture-v1-reproduction --epochs 1 --batch-size 128 --threads 1
```

The CPU verification does not establish CUDA reproducibility. The MIT-BIH RR experiment uses reference annotations, two prior intervals and their validity flags. It adds no future-beat wait. The 200-sample centered beat itself needs about 278 ms of signal after its center. Detector accuracy and end-to-end streaming latency remain unmeasured.

## Phase 8 — Frozen corrected baselines, calibration, and held-out evaluation

- [x] Froze unweighted CNN baseline architectures, established preprocessing, two-epoch schedules, seeds 42 and 43, and minimum development log loss for epoch selection. The Phase 7 architecture improvements are separate experiments. The primary seed is 42 by protocol.
- [x] Allocated validation patients by a fixed hash before training. PTB-XL has 729 examples from 639 selection patients, 703 from 638 calibration patients, and 712 from 638 decision patients. MIT-BIH has 7,525 beats from three selection patients and 7,149 beats from three calibration patients. The remaining 6,051 beats from two validation patients in its decision role are reserved because MIT-BIH uses fixed argmax.
- [x] Implemented task-specific temperature fitting, calibrated PTB-XL thresholds, separate in-contract and labeled-population coverage, and patient bootstrap reporting. Frozen bundles reference hashes of their fitting predictions. Evaluation checks the protocol, code, dependencies and both frozen bundles before reading test waveforms.
- [x] Trained both PTB-XL seeds, froze and reloaded their calibration and thresholds, and scored the locked artifacts on all 2,157 eligible official fold-10 ECGs from 1,876 patients. Seed 42 selected epoch 1 and seed 43 selected epoch 2. No threshold used the fallback. Macro AP was 0.721822 and 0.761202, and calibrated log loss was 0.343543 and 0.332122. Seed 42's patient-bootstrap interval for macro AP is 0.702981–0.742583. Files are under `runs/ptbxl/benchmark-v1/`.
- [x] Trained and froze both MIT-BIH seeds. Both selected epoch 1 after validation loss increased at epoch 2. The held-out evaluation scored 20,080 eligible beats from eight patients. Macro AP was 0.300451 and 0.351387, and calibrated log loss was 0.517739 and 0.630109. Seed 42's patient-bootstrap interval for macro AP is 0.243013–0.397148. Both seeds lost 205 of 500 macro-AP replicates to absent positive classes. F and Q recall was zero for both seeds. They had two and one positive test patients, respectively. Files are under `runs/mitbih/benchmark-v1/`.
- [x] Verified all 86 Python tests and independently reconciled all four test prediction exports with the frozen checkpoints, input roles, membership and hashes. PTB-XL outputs independent sigmoid scores and all exported ECGs belong to official fold 10. MIT-BIH exports mutually exclusive softmax scores. Neither test cohort shared patients with its fitting roles. Prior serving and historical artifacts were preserved.

PTB-XL calibration modestly reduced test log loss for both seeds. Coverage among eligible ECGs was 98.42% and 96.99%, and exact-set error among issued predictions was 50.59% and 46.13%. Its training-prevalence baseline had log loss 0.543404. MIT-BIH temperature scaling improved test log loss at seed 42 and worsened it at seed 43. Both calibrated MIT-BIH models had higher log loss than the training-prevalence baseline at 0.470460. Their argmax beat accuracies were 86.91% and 86.74%, while the training-majority rule obtained 90.18%. Classification coverage was 100% among eligible beats and 84.71% among mapped held-out beats once input exclusions were included.

The primary measures are macro AP and log loss. Coverage curves use frozen confidence or margin cutoffs for description only. The protocols use one held-out split per dataset. Seed runs share patients, and the patient bootstrap samples whole patients within each run. External validity and clinical claims remain outside this phase.

## Phase 9 — Subgroup and acquisition generalization

- [x] Verified locked Phase 8 identities and measured 65 PTB-XL and 14 MIT-BIH subgroup slices per seed. Reports include unique patients, labeled and eligible counts, prevalence, per-class sensitivity and false-positive rates, calibration and coverage. They use 500 patient-cluster replicates with explicit missing-support counts. PTB-XL age 300 is a masked 90+ group. Recorded sex codes are preserved. MIT-BIH device and source noise fields are marked unavailable. All MIT-BIH slices are sparse under the prespecified policy.
- [x] Completed a separate patient-disjoint PTB-XL site-0 holdout using only folds 1–9. Independently verified zero overlap of patients across four views, no fold-10 examples, and no exact cross-partition waveform hash matches between fit and held site. Site-0 macro AP was 0.722 on 8,186 ECGs from 6,714 patients. Retained-site fold-9 macro AP was 0.688 on 1,647 ECGs from 1,474 patients. These are descriptive results for a separate fixed one-epoch protocol.
- [x] Implemented a frozen external evaluator and verified its schema, lead and identity rejection, quality exclusion, and export behavior using synthetic inputs. Reviewed public source documentation and selected headers for candidate cohorts. No independent compatible cohort with equivalent adjudication and a documented patient linkage review was verified. No external performance result exists.
- [x] Reconciled every subgroup dimension's labeled, eligible and issued counts against Phase 8. Verified 91 Python tests. The official test exports and prior checkpoints were preserved. Phase 9 generated subgroup reports and a separate site checkpoint, with no new official benchmark checkpoint.

See [the generalization report](docs/GENERALIZATION.md) for observed disparities, cohort and audit scope, and the exact commands to run external evaluation once a custodian can provide a compatible manifest and waveforms. Device and cohort differences are observational and support no causal, race, ethnicity or wearable conclusions.

## Phase 10 — Frontend interpretation and request consistency

- [x] Replaced implicit rendering state with explicit idle, loading, success, invalid input, unsupported input, poor signal quality, abstention, model unavailable and failure states. Input edits invalidate the prior result. Superseded requests are aborted and their callbacks cannot commit a new state.
- [x] Bound summary, score bars, decision legend, accepted lead preview, input metadata and exports to one validated response. The browser checks request-header identity and binds the example, interpretation and checkpoint lineage to the accepted upload. Label order comes from the checkpoint. PTB-XL displays each selected label and explains an empty decision. MIT-BIH identifies a beat group and explains the limits of class N.
- [x] Added architecture and bundle version to the existing API description. Print-to-PDF and JSON export carry request identity, task, ordered labels, input metadata, model hashes, calibration status, physical check information and interpretation limits. Errors and loading states clear the prior score and waveform views and disable both export actions.
- [x] Verified 91 Python tests and the Node state and export regression. Tested the pages in Chrome 157 using rendered Flask templates and checkpoint responses captured with Flask's test client. Browser request interception exercised a simulated multilabel decision, abstention, poor quality, and delayed superseded response. The sandbox prevented direct localhost navigation. Rendered and visually checked both one-page A4 exports with actual Phase 8 checkpoints responding to development examples. Browser evidence is under `runs/phase10-checks/`.

Phase 10 changed presentation and additive response metadata. Existing model bundles and scientific reports remain valid and were preserved. Production HTTP and browser integration still require deployment verification.

- [x] Restored the stacked upload layout, ECG Source selector, Patient and Clinical views, and the permanent waveform panel with lead arrows, time zoom and pan, and vertical scale. The two source options follow the existing CSV and XML contracts. Uploads still require explicit timing and waveform metadata. This interface change did not regenerate model or evaluation artifacts.
- [x] Exercised both pages through Chrome against the running Waitress server using the checked-in development examples. Verified initial waveform visibility, all 12 PTB-XL leads, both MIT-BIH leads, zoom and sliders, view switching, print layout, JSON label and request identity, clearing of stale results and export actions, and MIT-BIH mobile width. The Node frontend regression also passed.
- [x] Added a full-width project overview and a separate Features route. The project page renders epochs and selected epochs from the saved training histories and test metrics, cohort sizes, and confusion counts from the frozen seed-42 and seed-43 reports. Verified all four result rows and matrices against the source files in Chrome. Also verified mobile layout, dashboard links, both model routes, and reduced motion. The 21 targeted Python tests and Node frontend regression passed. The page presents existing evidence from the two source cohorts and introduces no new evaluation results.

## Phase 11 — Production serving and regression coverage

- [x] Added a Windows-compatible loopback Waitress entry point with debug and tracebacks disabled. Explicit origin and Host policies and private-host credentials are configurable. Institutional hosting uses a trusted HTTPS reverse proxy. Production startup loads the configured bundles once and records only a model key and exception class on a load failure.
- [x] Added independent liveness and required-model readiness. Verified partial readiness over real HTTP both with a missing required model (503) and a missing optional model (200). The loaded model served authorized requests in both cases.
- [x] Bounded WSGI buffering, multipart file memory, parsing, model concurrency, and the client-visible processing budget. Verified structured application size, admission and timeout responses and the separate Waitress ceiling. Multipart streams close at teardown. The server persists no uploaded ECG or PDF. Documented browser exports, restricted metadata logging, and upstream timeouts and retention.
- [x] Benchmarked both seed-42 Phase 8 checkpoints over real loopback HTTP using native development fixtures. On the Intel i3-7020U Windows host, three process starts reached readiness in 3.74–4.88 seconds. Warm one-client p95 was 112.72 ms for PTB-XL CSV and 73.70 ms for MIT-BIH XML. The highest sampled working set was 230.8 MiB. Four-client cases returned 18 of 40 and 19 of 40 busy responses, respectively, with two inference slots. Raw samples, versions and identities are in `runs/phase11/deployment-benchmark-final.json`.
- [x] Ran a real Chrome-to-Waitress smoke with both development uploads. Both showed the checkpoint label map and exported JSON for the same request. Results are in `runs/phase11/chrome-production-smoke.json`, and hosted-mode HTTP checks are in `runs/phase11/hosting-smoke.json`.
- [x] All 111 Python tests and the Node frontend regression passed. Added coverage for derivative excerpts with baseline offsets, annotation-centered windows and boundaries, unsupported continuous mode, rate and duration rejection, access controls, liveness and partial readiness, upload cleanup, bounded inference, and redacted errors. Existing tests cover partition integrity, training/inference parity, labels, checkpoint and fitting provenance, malformed and poor-quality inputs, loss aggregation, and request races.

No training, calibration, checkpoint, or benchmark result was replaced for deployment. Runtime measurements cover the stated local host and inputs. An institution's TLS proxy, authentication integration and capacity still need verification on that target. Continuous beat detection is unsupported, and arbitrary noise rejection, external generalization and wearable claims remain unverified. The [deployment guide](docs/DEPLOYMENT.md) includes the serving and measurement commands.

## Phase 12 — Implementation and evidence delivery

- [x] Published the [delivery index and final evidence table](docs/DELIVERY.md), the [model card](docs/MODEL_CARD.md), and the [dataset, split, preprocessing and checkpoint schema reference](docs/SCHEMAS.md).
- [x] Linked canonical record and subject provenance, source modules, regressions, full benchmark reproduction commands, input examples, primary checkpoints and completed experiment reports. Updated the README to point at the same frozen seed-42 bundles used in the production smoke checks.
- [x] Reran all 111 Python tests and the Node frontend regression. The [delivery verifier](tests/verify_delivery.py) reconciled two selected prepared manifests, four frozen test reports and their prediction rows, development fitting membership, four subgroup reports, production checkpoint identities and all eight original archive hashes. It saved [machine-readable verification evidence](runs/phase12/verification.json).
- [x] Separated unfinished experiments and named their dependencies in the delivery index. This phase added documentation and artifact verification. It preserved existing trained weights, benchmark results, raw inputs and historical artifacts. It did not re-score a holdout.

## Audit-to-remediation matrix

| Audit issue | Owner phase and implementation | Artifact dependency or invalidation | Verification and acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| Legacy reports presented as current, unsupported claims, incompatible serving | 1 — Archive original files, document protocols, retire startup loading, and show unavailable status in API and UI | Eight historical model files and MIT-BIH NumPy caches | Match original SHA-256 values, exercise both HTTP prediction routes and readiness, verify that the pages expose no clinical interpretation or wearable inputs | Verified |
| MIT-BIH patient, excerpt, and source-time leakage | 2/3 — Use canonical records, group 201 and 202, keep patient/record/beat provenance, and split before generating train and test caches | Replace unversioned NumPy caches and split artifacts | Regenerate from real raw files. Assert zero patient, recording, and time-window overlap. Save deterministic manifest and report class support by patient | Phase 3 protocol verified at 200 samples. Phase 2 used both window geometries |
| PTB-XL benchmark split, single-label collapse, label likelihood, and `OTHER` semantics | 2 — Use official folds 1–8/9/10, preserve all supported diagnostic labels, document unknown likelihood and unmapped examples | New fold manifest and targets. Old checkpoints incompatible | Assert patient isolation and exact fold membership, reconcile class counts and multi-positive examples against metadata, and account for excluded examples | Verified on the full local dataset |
| Unversioned caches and undocumented model artifacts | 2 — Hash source and preparation inputs, verify dataset files, and validate checkpoint contracts and prediction lineage | Content-addressed data and new checkpoint schema | Exercise corruption, source edits, changed leads/window length, copied historical checkpoint, metadata mismatch, and traceable prediction/report roundtrip | Verified in boundary tests |
| Incorrect rates, lead order, window sizes, normalization, and single-lead behavior | 2/5 — Use shared named-lead preprocessing and explicit units, sampling rate, shape, and duration. Document beat centering and quality checks | New preprocessing identifier and checkpoint input contract | Test train/serve tensor parity, orientation, missing/reordered leads, duration/rate mismatch, and quality rejection with synthetic and local WFDB samples | Verified through the JSON API and current trained checkpoints. Continuous recording mode remains unsupported |
| Loss denominator, weighting, seeding, run provenance, architecture and overfitting | 7 — Correct weighted reductions, seed loaders and models, save provenance and predictions, select on validation only, and isolate architecture ablations | New checkpoints and run histories. Legacy learning curves retain historical scaling | Compare direct loss and gradient references, verify deterministic CPU smoke runs and validation-only selection, and compare architectures under matched schedules | Training, smoke replay and both one-epoch ablations verified. Generalization and overfitting across longer schedules remain unmeasured |
| Class and patient imbalance, choice of baselines, and uncertain generalization | 3/4 — Compare declared baselines and loss choices on validation, then freeze the protocol and report per-class performance and patient support | Fresh training and locked test predictions | Report several seeds or grouped splits with class and patient support. Keep test outcomes out of selection | Four grouped MIT-BIH folds compared; primary holdouts remain reserved |
| Uncalibrated confidence, nonfinite scores, and forced classification | 4–8 — Fit calibration and thresholds on separate development patients, reject invalid input, and represent abstention explicitly | Validation predictions, model metadata, and locked test predictions | Check finite outputs and provenance, then measure reliability, log loss, Brier score, coverage and error on the holdout | Verified on both internal holdouts. Distribution-shift performance remains unmeasured |
| Subgroup disparity, confounding, and external validity | 8/9 — Report subgroup discrimination, coverage, calibration and patient uncertainty, and run a separate held-out-site experiment | Corrected predictions and metadata, separate acquisition checkpoint, independently adjudicated cohort | Reconcile subgroup support, verify patient isolation and preserve unavailable fields, require contract and overlap review for external evaluation | Internal subgroups and site holdout verified. Compatible external cohort pending |
| CSV/XML ambiguity, continuous recordings treated as a beat, stale summaries and exports | 6/10/11 — Enforce explicit upload schemas and a response-driven browser state machine. Bind all result details and exports to one accepted request | Current inference checkpoints and `ecg-response-v1` | Exercise success, malformed upload, unavailable, rejection, and out-of-order responses. Verify checkpoint label order and printed metadata | Flask, browser controller, printed PDFs and real Chrome-to-Waitress uploads verified |
| Debug server, broad CORS, missing limits, false readiness, latency and deployment claims | 11 — Configure bounded Waitress production serving, private access and separate health probes | Deployment config and verified model paths | Exercise readiness, request limits, error behavior and launch. Measure latency and memory on stated hardware | Verified on local Windows hardware. Institutional HTTPS edge remains environment-dependent |

## Remaining work

- [x] Phase 2 — Rebuild and verify both data pipelines before training.
- [x] Phase 3 — Freeze and verify both partition protocols and save a fresh official PTB-XL checkpoint.
- [x] Phase 4 — Verify target policy, fit PTB-XL thresholds, and compare and refit the MIT-BIH imbalance candidates.
- [x] Phase 8 — Train, calibrate and evaluate the frozen corrected baselines on the internal holdouts. Report calibration and subgroup coverage.
- [x] Phase 9 — Evaluate internal subgroup performance and run the prespecified PTB-XL site holdout.
- [ ] Run the frozen external evaluation when contract-compatible waveforms, equivalent adjudication and a documented overlap review are available.
- [x] Phase 5 — Unify preprocessing, retrain on the new recipes, and verify the checkpoint and JSON input boundary.
- [x] Phase 6 — Integrate the browser workflow with the current prediction contract and verify parsing, rejection and decision states.
- [x] Phase 7 — Correct loss reductions and reproducibility, verify native-data training and export, and run both matched architecture comparisons.
- [x] Phase 10 — Verify the frontend state machine, request consistency, label semantics and PDF rendering.
- [x] Phase 11 — Verify local production serving, focused regression coverage, real browser uploads and runtime measurements.
- [x] Phase 12 — Deliver and verify the source, schemas, model card, reproduction commands and dated evidence.
- [ ] Verify the institutional proxy and measure runtime on its target production hardware when provisioned.
