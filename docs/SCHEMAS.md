# Research artifact schemas

This reference describes the formats used by the delivered artifacts. The loaders enforce content, membership, and compatibility constraints that go beyond JSON field types. The schema version is 3 for prepared datasets, `physical-ecg-v2` for preprocessing, and 1 for checkpoint bundles. Older prepared directories are retained as research history.

## Prepared dataset v3

| File | Structure |
| --- | --- |
| `dataset.json` | Object with `dataset_id` (SHA-256 of the canonical recipe JSON), `recipe` (below) and `files` (relative filename to SHA-256). The directory name equals `dataset_id`. |
| `sources.json` | Map of repository-relative-to-raw-root filenames to SHA-256 of source bytes. |
| `excluded_sources.json` | Map of source paths to exclusion records. A verified MIT-BIH excerpt records canonical recording ID and half-open source interval. A renamed exact recording records canonical recording ID. Entries also carry the source status and header digest. |
| `examples.jsonl[.gz]` | One JSON object per source example, including excluded rows. MIT-BIH uses gzip. |
| `split.json` | Frozen patient assignments, included counts, support and the example-manifest digest. |

The recipe contains `schema_version`, dataset and release identifiers (`dataset`, `dataset_version`, `canonical_source`), `source_sha256`, `excluded_sources_sha256`, ordered `labels`, `label_policy`, `preprocessing`, `storage`, `partition_policy`, `official_ptbxl_metadata`, `preparation_code_sha256` and `dependencies`. The v3 storage value is `verified_native_waveforms`. Source bytes, label rules, native lead choices, preparation code, normalization and window geometry participate in identity. A changed recipe can produce a different directory even when the patient assignments remain the same.

### Example records

All rows include `schema_version`, `dataset_id`, `dataset`, `dataset_version`, `canonical_source`, `preprocessing_version`, `example_id`, `partition`, `source_path`, `acquisition`, `target`, `model_channels`, `model_units`, `included`, `exclusion_reason` and `cache_row`. The last field is null in the source-backed schema. `partition` is `train`, `validation` or `test`. Acquisition metadata includes ordered source leads and units, ADC gain, baseline, resolution, signal format, source sample count and sampling rate. An included row has no exclusion reason.

| Dataset | Additional fields and interpretation |
| --- | --- |
| PTB-XL | `ecg_id`, `patient_id`, `strat_fold`, `waveform_resolution`, `scp_codes`, `eligibility_mask`, and `metadata`. IDs are strings, folds are integers, SCP likelihoods are numeric, and label positions follow the recipe. The target is a binary vector and the mask a Boolean vector of the same length. The reader admits fully eligible mapped targets. `metadata` preserves demographic and acquisition fields and nullable human-validation flags. |
| MIT-BIH | `subject_id`, `recording_id`, `canonical_recording_id`, `annotation_path`, `annotation_index`, `annotation_symbol`, `mapped_class`, `boundary_policy`, `beat_center`, `window_start`, `window_end_exclusive`, `source_offset_samples`, `source_center`, `source_start`, and `source_end_exclusive`. Coordinates are integer samples and intervals are half-open. Source coordinates account for the source offset, zero for canonical records. The target is the ordered class index or null for unmapped annotations. Acquisition also retains header comments and the recorded demographics field. |

### Split manifest

Common fields are `schema_version`, `dataset_id`, `examples_sha256`, `assignments` (partition to sorted patient or subject IDs), `included_subjects`, `counts`, `excluded`, `class_counts`, `class_subjects` and `class_recordings`. The three class tables are partition-to-label maps. PTB-XL also records `human_validation_flags` for all and included records. MIT-BIH records four `development_folds`, with a fold number, training and validation subject membership and validation class support. These development folds are within primary training.

The canonical MIT-BIH source allowlist and per-record `.hea`, `.dat` and `.atr` digests are in [mitbih_canonical.json](../src/data/mitbih_canonical.json). [partitions.py](../src/data/partitions.py) maps canonical record 202 to subject 201 and maps other records to their own canonical IDs. Header tape IDs corroborate the pair. Per-example and per-partition artifacts preserve the resulting subject mapping. The official PTB-XL metadata digest, patient assignments and fold checks use the same partition module. [MIT-BIH directory of recordings](https://physionet.org/physiobank/database/html/mitdbdir/records.htm) · [PTB-XL split guidance](https://physionet.org/content/ptb-xl/1.0.3/)

## Preprocessing contract

The contract specifies `version`, `channels` (model order), `supported_source_leads`, `units`, `sample_rate_hz`, `window_samples`, `duration_seconds`, `input_mode`, `boundary_policy`, `resampling`, `length_policy`, `quality` and `normalization`. Serving takes time-major matrices. The physical converter reorders supported, uniquely named leads and converts supplied physical units to mV before quality checks and normalization. The resulting tensor is channel-major float32. `length_policy` sets crop, pad and padding mask to false and `resampling` is `none_native_rate`. `quality` fixes the minimum standard deviation, maximum absolute voltage, extreme plateau duration, and plateau voltage tolerance. The `normalization.method` is `per_channel_zscore` or `centered_mv`. The selected recipes and alternate geometries are documented in the [technical reference](REFERENCE.md#waveform-input-contract) and represented by separate prepared identities. Executable rules live in [signal_contract.py](../src/data/signal_contract.py).

## Checkpoint bundle v1

A weights-only Torch file contains `metadata`, `model_state_dict` and `model_sha256`. The file SHA-256 identifies serialized bytes. The model digest incorporates weights and metadata, excluding derived evaluation-report references. The loader checks architecture source identity, exact state shapes and tensor types, and finite weights.

| Metadata | Required contents |
| --- | --- |
| Model semantics | `bundle_version`, `architecture`, `architecture_code_sha256`, `semantics` (`task`, `output`, `link`), ordered `labels`, and `supported_input_modes`. |
| Input and data | `preprocessing` (full contract above) and `dataset` (`name`, `version`, `dataset_id`, `split_sha256`, `examples_sha256`, `source_sha256`). |
| Reproducibility | `seeds`, `dependencies`, `code_revision` (Git commit when available and source digest), `run_config`, and `imbalance` (`method`, `partition`, `parameters`). Fitting of weights or sampling uses training only. |
| Selection | `selection` contains positive `epoch`, `criterion` and `partition`. Validation is required as the declared selection partition. |
| Policies | `calibration` and `decision_thresholds` each contain `method`, `parameters`, and `fit`. Fitted policies identify validation `partition`, `split_sha256`, `predictions_sha256` and `objective`. An unfitted policy has empty parameters and null provenance. Fixed MIT-BIH argmax has no fitted cutoff. |
| Evaluation reports | `evaluation_reports` is a list of optional derived report references, each with partition, split, report, prediction and model hashes. Phase 8's published test reports independently name the frozen checkpoint hash and lock. They were written after the bundles were frozen. |

[checkpoint.py](../src/models/checkpoint.py) is the executable contract. [evaluate_benchmark.py](../src/training/evaluate_benchmark.py) defines the frozen run and per-example export schema. That export includes example and patient IDs, source path and ID, source center where applicable, original fold where applicable, input hash, target, eligibility mask, raw logits, scores and decisions. The report ties the compressed prediction file to its checkpoint and lock by SHA-256.
