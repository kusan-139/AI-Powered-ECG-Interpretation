"""Measure prespecified metadata slices using frozen decisions and patient clusters."""

import argparse
import gzip
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from src.data.prepared import PreparedDataset
from src.training.benchmark_metrics import _intervals, observation_log_loss, probability_metrics
from src.training.benchmark_protocol import SEEDS, patient_key
from src.training.evaluate_benchmark import arrays, load_frozen, quality_scope
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, code_revision, digest_file


QUALITY_FIELDS = ("baseline_drift", "static_noise", "burst_noise", "electrodes_problems")
PROTOCOL = {
    "replicates": 500, "seed": 909, "bins": 15, "sparse_below_patients": 20,
    "class_sparse_below_patients_per_outcome": 10,
    "age_groups": ["under_50", "50_to_69", "70_plus", "masked_90_plus", "unknown"],
    "dimensions": ["age", "recorded_sex", "site", "device", "quality", *QUALITY_FIELDS],
    "interval": "95% patient cluster percentile within each populated slice",
    "undefined": "zero denominator is null; omit its bootstrap replicates and report counts",
    "scope": "descriptive marginal slices; no multiplicity adjustment or causal inference",
}


def slice_values(row, multilabel):
    if multilabel:
        metadata = row["metadata"]
        age = float(metadata["age"]) if metadata.get("age") else -1
        recorded_sex = {"0": "source_code_0", "1": "source_code_1"}.get(metadata.get("sex"), "unknown")
        fields = {field: "flag_recorded" if metadata.get(field) else "no_flag_recorded" for field in QUALITY_FIELDS}
        quality = "flag_recorded" if "flag_recorded" in fields.values() else "no_flag_recorded"
        site, device = (metadata.get(key) or "unknown" for key in ("site", "device"))
    else:
        header = row["acquisition"].get("analog_header_demographics") or ""
        match = re.match(r"^\s*(-?\d+)\s+([MF])\b", header)
        age = float(match[1]) if match else -1
        recorded_sex = {"M": "M", "F": "F"}[match[2]] if match else "unknown"
        fields = {field: "unavailable" for field in QUALITY_FIELDS}
        quality = row["exclusion_reason"] or "eligible"
        site = "single_source_collection"
        device = "unavailable"
    if multilabel and age == 300:
        age_band = "masked_90_plus"
    elif 0 <= age <= 120:
        age_band = "under_50" if age < 50 else "50_to_69" if age < 70 else "70_plus"
    else:
        age_band = "unknown"
    return {"age": age_band, "recorded_sex": recorded_sex, "site": site, "device": device,
            "quality": quality, **fields}


def _aggregate(values, inverse, patients):
    return np.stack([np.bincount(inverse, weights=col, minlength=patients) for col in values.T], axis=1)


def _ratio(numerator, denominator):
    return float(numerator / denominator) if denominator else None


def _summarize_ratios(numerator, denominator, draws, names):
    full_num, full_den = numerator.sum(axis=0), denominator.sum(axis=0)
    sampled_num, sampled_den = draws @ numerator, draws @ denominator
    intervals = _intervals({name: [_ratio(n, d) for n, d in zip(sampled_num[:, j], sampled_den[:, j])]
                            for j, name in enumerate(names)})
    return {name: {"value": _ratio(full_num[j], full_den[j]), **intervals[name]} for j, name in enumerate(names)}


def summarize_slice(scope, predictions, labels, temperature, multilabel):
    key = patient_key("ptbxl" if multilabel else "mitbih")
    ids, inverse = np.unique([row[key] for row in scope], return_inverse=True)
    n = len(ids)
    indices = np.flatnonzero([row["example_id"] in predictions for row in scope])
    eligible = [predictions[scope[i]["example_id"]] for i in indices]
    declared = np.asarray([row["target"] for row in scope], dtype=int)
    truth = declared if multilabel else np.eye(len(labels))[declared]
    y = truth[indices].astype(bool)
    rng = np.random.default_rng(PROTOCOL["seed"])
    draws = rng.multinomial(n, np.full(n, 1 / n), size=PROTOCOL["replicates"])
    cases = np.bincount(inverse, minlength=n)
    eligible_cases = np.bincount(inverse[indices], minlength=n)
    issued = np.zeros(len(scope), dtype=bool)
    losses = np.zeros(len(scope))
    denominators = np.zeros(len(scope))
    squared = np.zeros(len(scope))
    correct = np.zeros(len(scope), dtype=bool)
    decisions = np.zeros_like(y, dtype=bool)
    calibration = None
    if eligible:
        reference, mask, logits, scores, _ = arrays(eligible, labels, multilabel)
        if not np.array_equal(reference, y):
            raise ValueError("Prediction targets differ from the subgroup manifest.")
        decisions = np.asarray([[label in result["decision"] for label in labels] for result in eligible])
        issued[indices] = decisions.any(axis=1)
        correct[indices] = (decisions == y).all(axis=1)
        losses[indices], denominators[indices] = observation_log_loss(logits / temperature, reference, mask, multilabel)
        squared[indices] = ((scores - reference) ** 2).sum(axis=1)
        calibration = probability_metrics(labels, reference, scores, mask, multilabel,
                                          PROTOCOL["bins"], losses.sum() / denominators.sum())
    patient_issued = np.bincount(inverse[issued], minlength=n)
    outcomes = _aggregate(truth, inverse, n)
    pos = _aggregate(y, inverse[indices], n)
    neg = eligible_cases[:, None] - pos
    tp = _aggregate(y & decisions, inverse[indices], n)
    fp = _aggregate(~y & decisions, inverse[indices], n)
    headline_num = np.column_stack((patient_issued, patient_issued, np.bincount(inverse[issued & ~correct], minlength=n),
                                    np.bincount(inverse, weights=losses, minlength=n),
                                    np.bincount(inverse, weights=squared, minlength=n)))
    loss_counts = np.bincount(inverse, weights=denominators, minlength=n)
    headline_den = np.column_stack((cases, eligible_cases, patient_issued, loss_counts, loss_counts))
    estimates = _summarize_ratios(headline_num, headline_den, draws, (
        "coverage_of_labeled", "coverage_of_eligible", "exact_set_error_given_issued", "log_loss", "brier_score",
    ))
    ones = np.broadcast_to(cases[:, None], outcomes.shape)
    metrics = {"prevalence_labeled": (outcomes, ones),
               "prevalence_eligible": (pos, np.broadcast_to(eligible_cases[:, None], pos.shape)),
               "sensitivity": (tp, pos), "false_positive_rate": (fp, neg)}
    per_label = {label: {
        "eligible_positive_examples": int(pos[:, i].sum()), "eligible_negative_examples": int(neg[:, i].sum()),
        "eligible_positive_patients": int(np.count_nonzero(pos[:, i])),
        "eligible_negative_patients": int(np.count_nonzero(neg[:, i])),
        "sparse_class_support": bool(min(np.count_nonzero(pos[:, i]), np.count_nonzero(neg[:, i]))
                                     < PROTOCOL["class_sparse_below_patients_per_outcome"]),
    } for i, label in enumerate(labels)}
    for name, (num, den) in metrics.items():
        for label, result in _summarize_ratios(num, den, draws, labels).items():
            per_label[label][name] = result
    return {
        "labeled_examples": len(scope), "labeled_patients": n, "eligible_examples": len(eligible),
        "eligible_patients": int(np.count_nonzero(eligible_cases)), "issued_examples": int(issued.sum()),
        "sparse_slice": bool(n < PROTOCOL["sparse_below_patients"] or
                             np.count_nonzero(eligible_cases) < PROTOCOL["sparse_below_patients"]),
        "abstention_given_eligible": _ratio(len(eligible) - issued.sum(), len(eligible)),
        "estimates": estimates, "classwise": per_label, "calibration": calibration,
    }


def run(prepared, benchmark, out_dir):
    checkpoints, frozen_digest, _ = load_frozen(prepared, benchmark)
    output = create_run_dir(out_dir)
    protocol = {**PROTOCOL, "dataset": prepared.lineage, "phase8_lock_sha256": frozen_digest,
                "code_revision": code_revision()}
    (output / "protocol.json").write_bytes(canonical_json(protocol))
    scope = quality_scope(prepared)
    groups = {field: defaultdict(list) for field in PROTOCOL["dimensions"]}
    for row in scope:
        for field, group in slice_values(row, prepared.multilabel).items():
            groups[field][group].append(row)
    for seed in SEEDS:
        folder = benchmark / "test" / f"seed-{seed}"
        report_path = folder / "report.json"
        report = json.loads(report_path.read_bytes())
        predictions_path = folder / "predictions.jsonl.gz"
        checkpoint = checkpoints[seed]
        if (report["frozen_lock_sha256"] != frozen_digest or report["dataset"] != prepared.lineage
                or report["checkpoint_sha256"] != checkpoint.checkpoint_sha256
                or report["predictions_sha256"] != digest_file(predictions_path)):
            raise ValueError("Subgroup analysis requires the original frozen predictions.")
        with gzip.open(predictions_path, "rt", encoding="utf-8") as handle:
            rows = list(map(json.loads, handle))
        expected = prepared.rows["test"]
        if len(rows) != len(expected) or any(
            (p["example_id"], p["patient_id"], p["target"], p["partition"])
            != (r["example_id"], r[patient_key(prepared.lineage["name"])], r["target"], "test")
            for p, r in zip(rows, expected, strict=True)
        ):
            raise ValueError("Predictions do not identify the frozen held-out examples.")
        predictions = {row["example_id"]: row for row in rows}
        labels = checkpoint.metadata["labels"]
        temperature = checkpoint.metadata["calibration"]["parameters"]["temperature"]
        slices = {field: {value: summarize_slice(view, predictions, labels, temperature, prepared.multilabel)
                          for value, view in values.items()} for field, values in groups.items()}
        (output / f"seed-{seed}.json").write_bytes(canonical_json({
            "seed": seed, "source_report_sha256": digest_file(report_path), "protocol_sha256": digest_file(output / "protocol.json"),
            "predictions_sha256": report["predictions_sha256"], "slices": slices,
        }))
        print(f"Seed {seed}: {sum(map(len, slices.values()))} subgroup slices", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    run(PreparedDataset(args.prepared), args.benchmark, args.out_dir)


if __name__ == "__main__":
    main()
