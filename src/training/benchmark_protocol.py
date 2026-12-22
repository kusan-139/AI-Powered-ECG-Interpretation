"""Freeze training, development roles and scoring rules before held-out evaluation."""

import hashlib
import json
from pathlib import Path

from src.data.prepared import PreparedDataset
from src.training.prepared_training import train_prepared
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, digest_file, digest_json


SEEDS = (42, 43)
ROLES = ("selection", "calibration", "decision")
SETTINGS = {
    "ptbxl": {"architecture": "baseline", "normalization": "centered_mv", "batch_size": 64},
    "mitbih": {"architecture": "cnn", "normalization": "per_channel_zscore", "batch_size": 128},
}
METHOD = {
    "version": "corrected_baselines_v1",
    "epochs": 2, "lr": 0.001, "threads": 2, "workers": 0, "device": "cpu", "weighting": "none",
    "selection": "validation_loss", "patience": 0, "seeds": list(SEEDS), "primary_seed": SEEDS[0],
    "roles": "hash_sorted_validation_patients_round_robin_v1",
    "calibration": "bounded_scalar_temperature_min_nll_log_T_in_log_0.05_to_log_20",
    "ptbxl_decision": "per_label_maximum_f1_min_10_patients_per_outcome_fallback_0.5",
    "mitbih_decision": "fixed_argmax",
    "ptbxl_abstention": "empty_predicted_label_set",
    "mitbih_abstention": "quality_gate_only",
    "coverage_curve": "observed top score (MIT-BIH) or minimum distance from any fitted cutoff (PTB-XL), fixed cutoffs",
    "coverage_cutoffs": [0, 0.025, 0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.99],
    "calibration_bins": 15, "bootstrap_replicates": 500, "bootstrap_seed": 808,
    "bootstrap_missing_class": "per_label_undefined_excluded; macro_AP_replicates_missing_any_test_supported_label_excluded",
    "primary_metrics": ["macro_average_precision", "log_loss"],
    "augmentation": "none",
    "evaluation_code": ["src/training/benchmark_protocol.py", "src/training/benchmark_metrics.py",
                        "src/training/evaluate_benchmark.py", "src/training/fit_ptbxl_thresholds.py",
                        "src/inference/research.py", "src/models/checkpoint.py"],
}


def patient_key(dataset):
    return "patient_id" if dataset == "ptbxl" else "subject_id"


def development_roles(rows, key):
    patients = sorted({row[key] for row in rows},
                      key=lambda patient: hashlib.sha256(f"ecg-benchmark-v1:{patient}".encode()).digest())
    if len(patients) < len(ROLES):
        raise ValueError("At least three validation patients are required for disjoint development roles.")
    assignment = {patient: ROLES[i % len(ROLES)] for i, patient in enumerate(patients)}
    roles = {role: [] for role in ROLES}
    for index, row in enumerate(rows):
        roles[assignment[row[key]]].append(index)
    return roles, assignment


def dataset_protocol(prepared):
    dataset = prepared.lineage["name"]
    settings = SETTINGS[dataset]
    contract = prepared.recipe["preprocessing"]
    if (contract["normalization"]["method"] != settings["normalization"]
            or (dataset == "ptbxl" and (len(contract["channels"]) != 12 or not prepared.recipe["official_ptbxl_metadata"]))
            or (dataset == "mitbih" and contract["window_samples"] != 200)):
        raise ValueError("Prepared bundle differs from the prespecified baseline input contract.")
    indices, assignment = development_roles(prepared.rows["validation"], patient_key(dataset))
    protocol = {
        "method": METHOD, "settings": settings, "dataset": prepared.lineage, "preprocessing": contract,
        "labels": prepared.recipe["labels"], "development_patients": assignment, "development_indices": indices,
        "development_examples": {role: [prepared.rows["validation"][i]["example_id"] for i in members]
                                 for role, members in indices.items()},
    }
    return protocol


def read_protocol(prepared, output):
    path = output / "protocol.json"
    protocol = json.loads(path.read_bytes())
    expected = dataset_protocol(prepared)
    if any(protocol.get(key) != value for key, value in expected.items()):
        raise ValueError("Frozen protocol differs from the installed benchmark or prepared data.")
    return protocol, digest_file(path)


def train_benchmarks(prepared, output, seed=None):
    protocol, digest = read_protocol(prepared, output)
    dataset = prepared.lineage["name"]
    settings = protocol["settings"]
    for value in SEEDS if seed is None else (seed,):
        train_prepared(
            prepared, output / f"seed-{value}", dataset=dataset, architecture=settings["architecture"],
            epochs=METHOD["epochs"], batch_size=settings["batch_size"], lr=METHOD["lr"], seed=value,
            threads=METHOD["threads"], validation_indices=protocol["development_indices"]["selection"],
            benchmark_protocol=digest,
        )


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("plan", "train"))
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, choices=SEEDS)
    args = parser.parse_args()
    prepared = PreparedDataset(args.prepared, raw_dir=args.raw_dir)
    if args.operation == "plan":
        output = create_run_dir(args.out_dir)
        protocol = dataset_protocol(prepared)
        (output / "protocol.json").write_bytes(canonical_json(protocol))
        print("Protocol SHA-256:", digest_json(protocol), flush=True)
    else:
        train_benchmarks(prepared, args.out_dir, args.seed)


if __name__ == "__main__":
    main()
