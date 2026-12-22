# ECG research model cards

## Feedback candidates

The supervised worker fine-tunes a seed 42 paired PTB-XL waveform checkpoint or the MIT-BIH beat reference. Each job records its baseline digest, signed snapshot identity, independent evaluation and candidate digest. Inspect results in the private owner dashboard. A promotion is a separate decision. Candidate attribution needs fresh development checks. The original fold-10 and beat benchmarks below describe their frozen artifact identities. The December 2026 synthetic staging runs verify software behavior only. [Evaluation procedure and minimum support](REFERENCE.md#review-and-retraining)

## Selected prediction workflow

All seven checkpoints use seed 42, float32 and two epochs on official PTB-XL v1.0.3 folds 1–8. The effective batch is 64, using batches of 64 at 100 Hz and two batches of 32 at 500 Hz. Separate fold-9 patient groups select the checkpoint, fit temperature and fit per-label decision thresholds. Each report below evaluates the same 2,121 fold-10 ECGs from 1,843 patients. Per-label accuracy counts correct decisions across all five binary labels. Exact match requires every label to agree for an ECG.

| Checkpoint report | Context in addition to ECG | Per-label accuracy | Exact match |
| --- | --- | ---: | ---: |
| [Transformer 100 Hz](../runs/ptbxl/workflow-v1/transformer-100-weight-42/report.json) | Age, recorded sex, weight | 85.38% | 53.14% |
| [Transformer 500 Hz](../runs/ptbxl/workflow-v1/transformer-500-waveform-42/report.json) | None | 86.12% | 56.01% |
| [BiLSTM 100 Hz](../runs/ptbxl/workflow-v1/bilstm-100-waveform-42/report.json) | None | 80.33% | 44.98% |
| [BiLSTM 500 Hz, default](../runs/ptbxl/workflow-v1/bilstm-500-waveform-42/report.json) | None | 75.28% | 38.71% |
| [BiLSTM 500 Hz, research option](../runs/ptbxl/workflow-v1/bilstm-500-weight-42/report.json) | Age, recorded sex, weight | 79.25% | 43.94% |
| [ResNet1D 100 Hz](../runs/ptbxl/workflow-v1/resnet1d-100-waveform-42/report.json) | None | 86.87% | 57.47% |
| [ResNet1D 500 Hz](../runs/ptbxl/workflow-v1/resnet1d-500-both-42/report.json) | Age, recorded sex, height, weight | 86.37% | 56.62% |

Missing age, recorded sex, height and weight follow the checkpoint encoder. ResNet1D at 500 Hz accepts height and weight separately or both missing. No measurement estimator participates in these fits. Each report contains calibration, patient bootstrap intervals, subgroup support, masked-field results where applicable and development attribution checks. The input choices were requested after earlier fold-10 results were available. These evaluations describe performance on that reused cohort. External validation and a second seed for these new serving bundles remain unmeasured. [Frozen checkpoint hashes](../runs/ptbxl/workflow-v1/lock-with-optional.json) · [Training and prediction commands](REFERENCE.md#selected-ptb-xl-workflow)

## Paired PTB-XL study

**Research and education only.** This study predicts recorded PTB-XL superclass annotations. Neither a selected label nor an empty result determines a clinical diagnosis. The model has no validated role in screening, triage, measurement, wearable monitoring or treatment decisions. The earlier reference models remain documented below with their own populations.

### Population and input

PTB-XL 1.0.3 supplies one shared reference per ECG. The manifest joins both native waveform paths by ECG and patient, verifies the corrected target source and fold, and checks for patients crossing partitions. Each ten-second file has the unique standard leads I, II, III, aVR, aVL, aVF and V1–V6. The loader verifies WFDB format 16, gain 1,000 per mV and baseline zero before converting to mV, ordering leads and subtracting each lead's time mean. It uses 1,000 samples per lead from `records100` or 5,000 from `records500`. Both representations must pass for a paired analysis. The manifest retains exclusions and individual header and signal digests. [Dataset and coverage](../prepared/paired-v1/dataset.json)

| Official fold | Source ECGs | Eligible 100 Hz | Eligible 500 Hz | Paired ECGs | Paired patients | Paired coverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1–8 | 17,418 | 17,071 | 16,840 | 16,834 | 14,615 | 96.65% |
| 9 | 2,183 | 2,144 | 2,108 | 2,108 | 1,884 | 96.56% |
| 10 | 2,198 | 2,157 | 2,122 | 2,121 | 1,843 | 96.50% |

Fold 10 lost 40 ECGs at each rate for missing mapped labels, one at 100 Hz for a sustained extreme plateau and 36 at 500 Hz for that check. The union excluded 77. Rate-specific coverage was 98.13% and 96.54%. The plateau rule is a quality heuristic. Its effect on eligible membership limits extrapolation to excluded ECGs. The five outputs in checkpoint order are `CD`, `HYP`, `MI`, `NORM`, `STTC`. Mapped statements with unknown likelihood remain positive and multiple labels can coexist. An unannotated superclass is encoded as zero under the release policy.

### Architectures and optimization

All waveform models use three Conv1d, batch normalization and GELU stages with 16, 24 and 32 output channels. At 100 Hz the kernels are 9, 5, 5 and strides 2, 2, 2. At 500 Hz the kernels are 45, 5, 5 and strides 10, 2, 2. Same padding gives 125 overlapping tokens. The Transformer input spacing is 8 or 40 samples (80 ms), with a local receptive field of 33 or 165 samples (330 ms). The development occlusion checks below test sensitivity to local intervals. They cannot establish that all morphology survives the time reduction.

- **CNN + Transformer** adds sinusoidal positions, one 32-dimensional encoder layer with four heads, a 64-unit GELU feed-forward network, dropout 0.1 and temporal mean pooling.
- **ResNet1D** is a project-specific one-dimensional adaptation of the [basic residual block by He et al.](https://arxiv.org/abs/1512.03385). The stem feeds three same-width, stride-one identity blocks. Each has two 32-channel kernel-5 convolutions with batch normalization, ReLU after the first normalization and after the residual sum. Global mean pooling precedes the head.
- **CNN + BiLSTM** concatenates the final forward and reverse hidden states of one bidirectional layer with 24 units per direction. The resulting embedding has 48 elements.

Each configuration uses five independent logits with unweighted binary cross-entropy, Adam at 0.001, two complete epochs and 264 updates per epoch. The effective batch target is 64 with the final incomplete batch retained. The 500 Hz models accumulate two batches of 32. Seeds 42 (primary) and 43 (replication) share the patient groups and schedule. Full precision and deterministic algorithms were enabled. The limited budget cannot establish convergence or the best achievable ranking.

The [protocol](../runs/ptbxl/paired-v1/protocol.json) records separate sets of 628 fold-9 patients for epoch selection, temperature fitting and threshold fitting. Each model selects the earliest minimum selection BCE, learns one positive scalar temperature, and maximizes per-label F1 on decision patients with a 0.5 fallback for insufficient support. All 24 selected epoch 2. The [candidate lock](../runs/ptbxl/paired-v1/lock.json) identifies each checkpoint, the regressors, out-of-fold predictions and evaluation code. Each candidate directory includes `identity.json`, `checkpoint.pth`, `report.json` and `test.jsonl.gz`. The [report index](../runs/ptbxl/paired-v1/reports.json) binds reports to that lock.

### Held-out paired results

Primary metrics are macro average precision (AP, higher is better) and mean binary log loss (lower is better). Intervals use the 2.5th and 97.5th percentiles of 500 patient bootstrap draws with seed 808. All ECGs from one sampled patient enter together. Identical draws pair differences within seed. These are pointwise intervals conditional on fitted models. They do not adjust for multiple comparisons or estimate uncertainty from new training cohorts.

| Waveform model | Hz | Parameters | AP 42 | Loss 42 | AP 43 | Loss 43 | Abstentions 42 / 43 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CNN + Transformer | 100 | 16,341 | 0.7494 | 0.3266 | 0.7550 | 0.3340 | 60 / 8 |
| CNN + Transformer | 500 | 23,253 | 0.7546 | 0.3242 | 0.7526 | 0.3334 | 54 / 56 |
| ResNet1D | 100 | 38,901 | 0.7722 | 0.3111 | 0.7778 | 0.3117 | 70 / 97 |
| ResNet1D | 500 | 45,813 | 0.7657 | 0.3300 | 0.7737 | 0.3098 | 16 / 26 |
| CNN + BiLSTM | 100 | 19,013 | 0.6013 | 0.4149 | 0.6004 | 0.4094 | 41 / 45 |
| CNN + BiLSTM | 500 | 25,925 | 0.5422 | 0.4341 | 0.5801 | 0.4135 | 25 / 70 |

The highest observed primary waveform AP was [ResNet1D at 100 Hz](../runs/ptbxl/paired-v1/resnet1d-100-waveform-42/report.json) with a 95% interval of 0.7550–0.7932. The primary 500 minus 100 Hz AP intervals were −0.0046 to 0.0153 for the Transformer, −0.0136 to 0.0012 for ResNet1D and −0.0758 to −0.0411 for the BiLSTM. These results provide no consistent evidence of improvement at 500 Hz. The interface default was chosen separately. The historical CNN used a different eligible cohort.

All metrics include empty predictions. Exact match requires the entire five-label reference set, while labelwise accuracy averages agreement over binary decisions. Coverage among eligible records is the fraction with at least one positive decision. Per-label reports give confusion counts, precision, recall, F1, false-positive rate, accuracy, AP and AUROC. Undefined quantities are null. Calibration includes Brier score, log loss, 15-bin reliability and expected calibration error (ECE). Slices flag fewer than 30 patients, with a per-label flag below ten positive or negative patients. Small slices merit descriptive interpretation only.

### Metadata availability and fusion

The table uses **all source CSV rows before eligibility exclusions**. Recorded sex and age were present for every row. Raw age 300 is retained for provenance and encoded as 90+ separately from missing age. Recorded sex uses 0 male and 1 female, with an unknown category in the application. The source measurements include data cleaning, particularly for height. [PTB-XL release methods](https://physionet.org/content/ptb-xl/1.0.3/#methods) · [Wagner et al., PTB-XL](https://pmc.ncbi.nlm.nih.gov/articles/PMC7248071/)

| Partition | Age 90+ | Height recorded / missing | Weight recorded / missing |
| --- | ---: | ---: | ---: |
| Training | 217 | 5,558 / 11,860 | 7,237 / 10,181 |
| Development | 42 | 717 / 1,466 | 1,109 / 1,074 |
| Test | 34 | 699 / 1,499 | 1,075 / 1,123 |

The 100 Hz Transformer was specified before test scoring. Its fusion input concatenates an eight-element metadata embedding with the ECG embedding. A 12→12→8 network with GELU uses standardized age below 90, separate 90+ and unknown flags, three sex categories, and standardized height (cm) and weight (kg) each with distinct missing and estimated indicators. Disabled fields remain missing. Means and standard deviations use only training observations. Observed enabled measurements are independently hidden with probability 0.25 per field per epoch. The estimated arm substitutes grouped predictions for hidden and naturally missing values. No identifiers, reports, SCP codes, blood pressure or history enter the features. Blank age or sex at prediction time is outside the observed source missingness pattern.

| Matched comparison | AP 42 | Loss 42 | Macro ECE 42 | AP 43 | Loss 43 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Age and sex only | 0.3932 | 0.5021 | 0.0294 | 0.3917 | 0.5004 |
| ECG only | 0.7494 | 0.3266 | 0.0324 | 0.7550 | 0.3340 |
| ECG + age and sex | 0.7515 | 0.3272 | 0.0368 | 0.7502 | 0.3238 |
| ECG + age, sex and height | 0.7516 | 0.3269 | 0.0363 | 0.7504 | 0.3236 |
| ECG + age, sex and weight | 0.7520 | 0.3267 | 0.0368 | 0.7502 | 0.3238 |
| ECG + all four, explicit missingness | 0.7521 | 0.3264 | 0.0344 | 0.7509 | 0.3236 |
| ECG + all four, estimated missing measurements | 0.7502 | 0.3272 | 0.0366 | 0.7511 | 0.3240 |

The four-field minus waveform-only primary intervals included zero for both AP (−0.0070 to 0.0124) and log loss (−0.0069 to 0.0062). The [four-field report](../runs/ptbxl/paired-v1/transformer-100-both-42/report.json) separates naturally missing and recorded measurements in `slices`. Its `masked` section hides known height, weight or both on the respective known-value subset. The corresponding reference for both hidden fields is the subgroup with both recorded. Age, sex and availability slices include patient counts, binary support, recall, false-positive rates, discrimination, calibration and coverage. They do not demonstrate robustness to arbitrary missingness.

For the primary four-field checkpoint, the following within-subset comparisons change only the listed context fields. Each row uses the same signals before and after masking.

| Known field hidden | ECGs / patients | AP recorded → masked | Log loss recorded → masked |
| --- | ---: | ---: | ---: |
| Height | 672 / 636 | 0.7588 → 0.7597 | 0.3242 → 0.3256 |
| Weight | 1,043 / 952 | 0.7321 → 0.7326 | 0.2927 → 0.2938 |
| Both | 652 / 616 | 0.7599 → 0.7600 | 0.3246 → 0.3317 |

With naturally missing height, 1,449 ECGs from 1,207 patients had AP 0.7461 and log loss 0.3275. With naturally missing weight, 1,078 ECGs from 891 patients had AP 0.7529 and log loss 0.3591. These groups overlap and differ in case mix. The height-recorded, weight-missing slice contained only 20 patients, so its results are particularly uncertain.

### Supervised measurement experiments

Separate height and weight ridge regressors use a penalty of 10. Demographic predictors use age and recorded sex. ECG predictors add 48 fixed per-lead features (standard deviation, maximum, minimum and first-difference standard deviation). Each fit uses known targets from training patients only. Five deterministic patient groups supply out-of-fold estimates for training. The full training fit supplies development and test predictions. The known test measurement is withheld from the predictors.

| Held-out known target | ECGs / patients | Training median MAE | Demographic MAE | Demographic + ECG MAE |
| --- | ---: | ---: | ---: | ---: |
| Height, cm | 672 / 636 | 8.171 | 6.131 | 6.145 |
| Weight, kg | 1,043 / 952 | 12.328 | 10.562 | 9.538 |

The [regression report](../runs/ptbxl/paired-v1/regression-test.json) lists subgroup errors in the same method order. Results on known measurements may not transfer to measurements missing through cleaning or collection. For [estimates minus explicit missingness](../runs/ptbxl/paired-v1/transformer-100-estimated-42/report.json), primary AP had an interval of −0.0048 to 0.0007 and log loss of −0.0005 to 0.0020. The estimated arm abstained 84 times versus 39 and had slightly higher primary ECE. Estimates remain experimental and are excluded from serving.

### Attribution checks

[Integrated Gradients](https://arxiv.org/abs/1703.01365) integrates the selected raw logit from zero centered mV to the accepted input at 64 midpoints in batches of eight. It returns a signed value for every lead and sample. For fusion the context stays fixed. The numerical check is the absolute discrepancy between summed attribution and logit change divided by one plus the absolute logit change, at most 0.05. A new request failing that check is withheld. Grad-CAM averages gradients over time at the final convolutional stem, rectifies the weighted sum and interpolates from token centers at multiples of 8 or 40 samples. This coarse map mixes leads. Overlay intensity saturates at the 99th percentile of absolute magnitude.

The [development check record](../runs/ptbxl/paired-v1/attribution.json) covers eight selection ECGs per candidate, prioritizing errors. Each method requires shape and time alignment, at least five larger raw-logit changes from occluding high versus low attribution 200 ms windows of equal length, and median absolute cosine similarity below 0.8 after model reinitialization with seed 921. Signed maps compare windows on the same lead. Coarse maps occlude across leads. The eight passing configurations for both methods were the two Transformer and two ResNet1D waveform rates and four Transformer fusion modes. BiLSTM peak residuals were 0.3269 and 0.6191. Its Grad-CAM high windows won only 3/8 and 1/8 comparisons. Both overlays remain disabled there. These small development checks do not validate clinical localization.

### Feedback status

The original study used no researcher feedback. No eligible real feedback was available for a patient-disjoint evaluation at delivery. The [curation and evaluation procedure](REFERENCE.md#review-and-retraining) keeps the frozen serving references separate. Synthetic workflow checks establish software behavior only.

## Historical corrected baselines

### Intended use

These models reproduce two annotation-based classification benchmarks. They support research on fixed ECG input contracts, development comparisons, and validation of the software pipeline. Use the prespecified Phase 8 seed-42 bundles as the primary artifacts. Seed 43 measures variation on the same held-out patients. Use requires the applicable dataset terms and an approved research environment. Clinical diagnosis, triage, wearable ECGs, and deployment to other populations require independent evidence.

| | PTB-XL | MIT-BIH Arrhythmia Database |
| --- | --- | --- |
| Architecture | Baseline 1D CNN | Beat-level 1D CNN |
| Endpoint | One ECG record, multilabel | One reference-centered beat, multiclass |
| Serving input | Exactly 1,000 samples at 100 Hz from 12 named standard leads | Exactly 200 samples at 360 Hz, named MLII and V1 |
| Preprocessing | `physical-ecg-v2`, per-lead centering in mV | `physical-ecg-v2`, per-lead z-score |
| Labels in checkpoint order | `CD`, `HYP`, `MI`, `NORM`, `STTC` | `N`, `S`, `V`, `F`, `Q` |
| Output | Independent sigmoid scores and fitted per-label decisions. An empty decision abstains. | Softmax over beat classes, followed by fixed argmax for eligible beats. |
| Primary bundle SHA-256 | `098ea870246f8dc27d0d61c710ab5b331b797e758c278d99573f3ffe6c017f86` | `745ccaf3f5158cb970950e4ec19475433b0b14e3bc4966b7ca1975a96525b3a3` |

Inputs declare mode, source rate, lead identity and units. These bundles require native sample rate and exact length. The MIT-BIH waveform includes about 278 ms of signal after the annotation, and the serving application requires presegmented beats. The quality checks cover gross physical scale, low variation and sustained clipping. They are research guardrails, with open questions about noise and distribution shift. [Waveform and upload contract](REFERENCE.md#research-upload-api)

## Cohorts and label semantics

PTB-XL uses the public v1.0.3 ECG release and official folds 1–8 for training, 9 for development, and 10 for test. Its recorded SCP-ECG diagnostic superclasses cover conduction disturbance, hypertrophy, myocardial infarction, reference normal ECG and ST/T changes. The target keeps simultaneous mapped annotations, including present SCP codes with unknown likelihood. A zero target represents an unannotated superclass under this mapping. Records without a mapped superclass are excluded. Empty predictions and the `NORM` score alone cannot establish a normal ECG. [PTB-XL release and splits](https://physionet.org/content/ptb-xl/1.0.3/)

MIT-BIH uses the 48 canonical recordings from 47 subjects, with records 201 and 202 assigned to one subject. Excerpted recordings are excluded. The source has historical ambulatory acquisition and a selected arrhythmia case mix. Eight source recordings lack the required lead pair. The labels group beat annotation symbols. `N` includes bundle branch block and escape beats, `S` groups supraventricular beats, `V` groups ventricular beats, `F` represents ventricular fusion, and `Q` includes paced, paced-fusion and unclassifiable annotations under the project map. `N` is a beat class. `Q` has reference labels. [MIT-BIH release](https://physionet.org/content/mitdb/1.0.0/) · [Complete annotation mapping](REFERENCE.md#targets-and-decisions)

## Fitting and calibration

Both baselines were trained from fresh initialization, using unweighted loss for up to two epochs and minimum validation loss for epoch selection. Validation patients were assigned by a fixed hash to separate selection and calibration roles, plus a threshold-fitting role used by PTB-XL. The fitted lock predated test scoring. PTB-XL seed 42 used 638 calibration patients and 638 separate decision patients. Its scalar temperature was 0.9743. Thresholds were fitted per label for maximum F1 and all five met the support requirement. MIT-BIH seed 42 used three calibration patients and fitted temperature 1.8023. Temperature scaling targets annotation likelihood on the source cohort. Scores carry no calibrated estimate of whether an individual diagnosis is correct. [Fitting and evaluation protocol](REFERENCE.md#frozen-corrected-baseline-evaluation)

## Held-out findings

| Dataset | Eligible test observations and patients | Seed 42 macro AP (95% patient bootstrap) | Seed 43 macro AP | Calibrated log loss, seeds 42 / 43 |
| --- | --- | ---: | ---: | ---: |
| PTB-XL fold 10 | 2,157 ECGs, 1,876 patients | 0.722 (0.703–0.743) | 0.761 | 0.344 / 0.332 |
| MIT-BIH patient holdout | 20,080 beats, 8 patients | 0.300 (0.243–0.397) | 0.351 | 0.518 / 0.630 |

For PTB-XL seed 42, exact-set error among issued predictions was 50.6%, with 98.4% eligible-record coverage. Both seeds slightly improved held-out aggregate log loss with calibration. The seed-42 MI sensitivity differed across recorded devices. It was 70.6% on the `CS-12` slice and 10.9% on the `CS-12 E` slice. Device, site, case mix, and annotation can be associated. These data do not establish a causal device effect. [PTB-XL primary report](../runs/ptbxl/benchmark-v1/test/seed-42/report.json) · [Subgroup results](GENERALIZATION.md)

Both MIT-BIH models had lower beat accuracy than the training-majority baseline, and zero F and Q recall. The eligible test data contained two F-positive patients and one Q-positive patient. Macro AP was undefined in 205 of 500 patient-bootstrap replicates due to missing positive-class support. Temperature scaling improved held-out log loss at seed 42 and worsened it at seed 43. Coverage was 84.7% of mapped reference beats after input exclusions. All MIT-BIH subgroup slices were sparse. [MIT-BIH primary report](../runs/mitbih/benchmark-v1/test/seed-42/report.json) · [Subgroup results](GENERALIZATION.md)

## Unresolved limitations

Both datasets have one internal held-out protocol. Longer schedules, wider seed variation and external generalization remain unmeasured for these baselines. The acquisition-site experiment is a separate PTB-XL development study. The MIT-BIH detector-plus-classifier pipeline has no reported performance. Available age and recorded-sex metadata describe source records, and they do not support gender identity or race and ethnicity fairness claims. The measured software runtime is specific to the local host and tested traffic. [Remaining evidence and dependencies](DELIVERY.md#remaining-experiments-and-dependencies)
