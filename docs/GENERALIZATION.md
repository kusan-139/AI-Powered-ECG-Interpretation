# Subgroup and generalization report

## Internal holdouts

The analysis uses the two frozen Phase 8 seeds for each dataset. It verifies the prediction and checkpoint digests and joins predictions to the immutable example manifest. Slices describe the same held-out patients under the same decisions and input checks. Each dimension is reported separately. A patient with multiple recordings can appear in several slices within a dimension, so patient counts across slices must not be added.

PTB-XL fold 10 contains 2,158 labeled ECGs after the diagnostic-target rule. Of these, 2,157 passed the waveform contract. The labeled cohort covers 12-lead, 10-second recordings from the PTB-XL release. Slices use the recorded sex codes, pseudonymized acquisition site, the device string as supplied, and baseline drift, static noise, burst noise, or electrode-problem flags individually and as a composite. A blank flag means none recorded in the metadata. Age value 300 is the release’s privacy marker for age over 89. The analysis puts it in its own masked 90+ category. Released recording dates are patient-shifted, so the acquisition experiment uses site rather than treating those dates as actual chronological periods. [PTB-XL release and deidentification methods](https://physionet.org/content/ptb-xl/1.0.3/)

MIT-BIH contributes 23,704 labeled beats from 10 held-out reference subjects, including 20,080 waveform-eligible beats from eight subjects. Sex and age come from source headers and use the recorded values. Site and device have no comparable record-level categories in the local benchmark. The coverage report retains input exclusions and marks unavailable source noise flags explicitly. This evaluation starts from reference-centered beats at 360 Hz with named MLII and V1. Its coverage represents classification at annotated beat centers. [MIT-BIH database and acquisition conditions](https://physionet.org/content/mitdb/1.0.0/)

Each report includes labeled and eligible example and patient counts, per-label prevalence in both denominators, sensitivity and false-positive rates among eligible examples, operating coverage and abstention, and nominal 95% patient-cluster percentile intervals. The bootstrap draws the slice's patients with replacement 500 times and retains all their in-slice observations. Undefined ratios appear as JSON null, and reports count undefined replicates. Slices with fewer than 20 labeled or eligible patients and class results with fewer than 10 eligible positive or negative patients are flagged. The calibration report retains 15-bin reliability, ECE and classwise probability errors. Aggregate log loss and Brier score also receive patient-bootstrap intervals. Percentile intervals are descriptive and may be degenerate for one patient or an observed rate of zero or one. There is no multiple-comparison correction.

### Observed differences

In primary seed 42, PTB-XL MI sensitivity was **70.6%** on `CS-12` (95% patient-bootstrap interval 63.5–78.1%, 686 ECGs from 563 patients) and **10.9%** on `CS-12   E` (3.7–19.3%, 437 ECGs from 372 patients). MI false-positive rates were 19.1% and 2.6%, respectively. Seed 43 yielded sensitivities of 61.5% and 12.7% and false-positive rates of 11.0% and 1.0%. These are unadjusted operating-point differences. Site, device, patient mix, label prevalence and annotations can vary together.

Primary seed 42 issued labels for 98.1% of PTB-XL ECGs with a recorded signal-quality flag (513 ECGs, 477 patients) and 98.5% without a recorded flag (1,645 ECGs, 1,481 patients). These groups measure available flags and can overlap other slices. The masked 90+ age group has 32 ECGs from 30 patients, with further sparse support for particular outcomes. Thirty-eight of the 65 PTB-XL slices have fewer than 20 labeled or eligible patients.

MIT-BIH population coverage was 99.99% among labeled beats with the recorded `F` code (7,990 beats from four patients) and 76.94% for the `M` code (15,714 beats from six patients). Of the 3,624 labeled beats excluded overall, 3,619 were excluded for missing required leads and five had incomplete windows. This coverage comparison reflects which labeled source recordings the model can accept. All 14 MIT-BIH slices are sparse by the patient criterion. Age or sex intervals with a few patients cannot establish population differences. The reports contain no evidence for race or ethnicity fairness or for wearable ECG use.

## PTB-XL acquisition-site holdout

The protocol chose the largest known site by unique patient count in folds 1–9, with the site code breaking ties. Site `0.0` was selected without using model outcomes. Patient identification included waveform-ineligible records. All known patients at the held-out site were removed from training and retained-site validation. Within the remaining patients, folds 1–8 supplied training and fold 9 supplied the retained-site comparison group. The site-0 cohort combines eligible site-0 recordings in folds 1–9. Official fold 10 stayed outside the experiment. The prespecified model used a fresh baseline CNN, one epoch, seed 42, unweighted BCE, and fixed uncalibrated sigmoid cutoffs of 0.5. It used the same waveform contract as the official baseline.

| Group | ECGs | Unique patients | Macro AP | Mean binary log loss |
| --- | ---: | ---: | ---: | ---: |
| Training, retained sites | 9,366 | 8,526 | — | — |
| Fold 9, retained sites | 1,647 | 1,474 | 0.688 | 0.388 |
| Held-out site 0.0 | 8,186 | 6,714 | 0.722 | 0.347 |

The two evaluation groups differ in prevalence and acquisition mix. These point estimates describe this particular split and do not identify a site effect. The independently checked membership has zero patient overlap across the four original views, zero exact training-to-held-site waveform hash matches and zero fold-10 entries. The pseudonymized site code is the available acquisition unit. This run remains separate from the official benchmark.

## External evaluation status

No verified compatible independent cohort was available for either frozen benchmark. The following candidates were checked against their documented acquisition and annotation:

| Candidate | Compatibility and overlap finding |
| --- | --- |
| PTB-XL+ and the PTB-XL component of the PhysioNet Challenge | Reuse the PTB-XL records. New annotations on those records can assess annotation disagreement on the same ECGs. |
| PTB Diagnostic ECG Database | Conventional leads plus Frank leads, 1,000 Hz, clinical diagnoses and summaries. A fixed timing conversion, equivalent ECG superclass adjudication and a documented overlap review would be required. |
| Chapman–Shaoxing/Ningbo arrhythmia data | Standard ECG leads at 500 Hz and an arrhythmia-centered target inventory. It would require a validated input conversion and adjudication of all five diagnostic superclasses. |
| St Petersburg INCART | Twelve standard leads at 257 Hz and Holter beat annotations, with an acquisition and reference-center policy different from MLII/V1 at 360 Hz. |
| MIT-BIH Supraventricular Arrhythmia and ST Change | Published headers checked for records 800, 300 and 301 expose generic lead names. Record 800 is 128 Hz. The 360 Hz ST Change examples do not identify an MLII/V1 pair. |

Public documentation supports this compatibility screen. Patient-level linkage across independent releases was unavailable. [PTB-XL+](https://physionet.org/content/ptb-xl-plus/1.0.1/) · [PhysioNet Challenge 2020](https://physionet.org/content/challenge-2020/1.0.2/) · [PTB Diagnostic ECG Database](https://physionet.org/content/ptbdb/1.0.0/) · [Chapman–Shaoxing/Ningbo](https://physionet.org/content/ecg-arrhythmia/1.0.0/) · [INCART](https://physionet.org/content/incartdb/1.0.0/) · [Supraventricular Arrhythmia record 800](https://archive.physionet.org/physiobank/database/svdb/800.hea) · [ST Change record 300](https://physionet.org/content/stdb/1.0.0/300.hea) · [ST Change record 301](https://physionet.org/content/stdb/1.0.0/301.hea)

### Running an independently adjudicated cohort

Use a patient-linked export from the data custodian. The cohort JSON requires nonempty strings for `cohort_id`, `version`, `population`, `acquisition`, `inclusion_rules`, `exclusion_rules`, `label_definitions`, `adjudication`, `overlap_review`, `patient_identity_basis`, `acquisition_metadata_basis`, `annotation_scope` and `partition`. Set `partition` to `untouched_evaluation`. Set the scope to `record_diagnostic_superclasses` for PTB-XL or `reference_centered_beat_classification` for MIT-BIH. Document how positive and absent labels were adjudicated, how files were exported, and what the cross-cohort linkage review can establish.

The manifest is JSON Lines. Every row includes `example_id`, `patient_id`, `source_id`, `source_sha256` for the original waveform file, `path` to the export relative to the cohort root, `sha256` for the exported file, `target`, `eligibility_mask`, `sample_rate_hz`, `channels`, `units`, `input_mode` and `source_center`. Each export is one time-major numeric NumPy `.npy` matrix of valid physical voltage. PTB-XL needs exactly 1,000 samples at 100 Hz and the actual 12 named leads, with a null center and a fully adjudicated dictionary keyed by the five diagnostic superclasses. MIT-BIH needs exactly 200 samples at 360 Hz and actual MLII and V1, centered at the source reference annotation, with one ordered-label name. The current protocol requires all label-mask entries to be true. Compiled cohort inputs with a different target inventory or an unspecified lead placement are rejected.

```powershell
python -m src.training.external_evaluation plan --prepared prepared/<dataset-id> --benchmark runs/<dataset>/benchmark-v1 --cohort <cohort.json> --manifest <manifest.jsonl> --root <waveform-root> --out-dir runs/<dataset>/external-v1
python -m src.training.external_evaluation test --prepared prepared/<dataset-id> --benchmark runs/<dataset>/benchmark-v1 --cohort <cohort.json> --manifest <manifest.jsonl> --root <waveform-root> --out-dir runs/<dataset>/external-v1
```

The runner uses frozen seed 42 and the same calibration and decisions throughout. It rejects duplicate source centers, exact duplicate examples and matches against internal source-file hashes or saved normalized development/test input hashes. These checks supplement the custodian’s patient linkage and source audit. They cannot rule out a transformed excerpt or a second recording from the same person. The protocol measures frozen classification only. A future adaptation or recalibration study needs patient-disjoint adaptation data and its own untouched evaluation partition. A detector-plus-classifier study also needs reference time annotations and accounting for missed and spurious detections.
