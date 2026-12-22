"""Fit development-only calibration and decisions, freeze bundles, and score held-out ECGs."""

import argparse
import gzip
import json
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import torch

from src.data.prepared import PreparedDataset
from src.inference.research import ResearchPredictor
from src.models.checkpoint import load_checkpoint, save_checkpoint
from src.training.benchmark_metrics import (
    bootstrap_intervals, coverage_curve, coverage_summary, discrimination, fit_temperature,
    observation_log_loss, probabilities, probability_metrics,
)
from src.training.benchmark_protocol import METHOD, SEEDS, patient_key, read_protocol
from src.training.fit_ptbxl_thresholds import OBJECTIVE, fit_thresholds
from src.utils.artifacts import create_run_dir
from src.utils.provenance import PROJECT, canonical_json, dependency_versions, digest_file, digest_json, source_tree_digest


def subgroup_values(row, multilabel):
    if multilabel:
        meta = row["metadata"]
        age = meta.get("age")
        sex = {"0": "source_code_0", "1": "source_code_1"}.get(meta.get("sex"), "unknown")
        site = meta.get("site") or "unknown"
        quality = ("flagged" if any(meta.get(key) for key in
                   ("baseline_drift", "static_noise", "burst_noise", "electrodes_problems")) else "no_flag_recorded")
        human = str(meta.get("validated_by_human")).lower()
    else:
        text = row["acquisition"].get("analog_header_demographics") or ""
        match = re.match(r"^\s*(-?\d+)\s+([MF])\b", text)
        age = match[1] if match else None
        sex = {"M": "male", "F": "female"}[match[2]] if match else "unknown"
        site = human = "unavailable"
        quality = row.get("exclusion_reason") or "included"
    age = float(age) if age else -1
    if multilabel and 300 <= age < 400:
        age_band = "masked_over_89"
    elif 0 <= age <= 120:
        age_band = "under_50" if age < 50 else "50_to_69" if age < 70 else "70_plus"
    else:
        age_band = "unknown"
    return {"sex": sex, "age": age_band, "site": site, "quality": quality, "human_validated": human}


def encode_example(prediction, row, multilabel, label_count):
    return {
        "example_id": row["example_id"], "partition": row["partition"],
        "patient_id": row["patient_id" if multilabel else "subject_id"],
        "source_id": row["ecg_id" if multilabel else "recording_id"], "source_path": row["source_path"],
        "source_center": row.get("source_center"), "strat_fold": row.get("strat_fold"),
        "annotation_symbol": row.get("annotation_symbol"), "target": prediction["target"],
        "eligibility_mask": row["eligibility_mask"] if multilabel else [True] * label_count,
        "subgroups": subgroup_values(row, multilabel), "logits": prediction["logits"],
        "scores": prediction["scores"], "decision": prediction["decision"],
        "calibration_method": prediction["calibration_method"],
        "input_sha256": prediction["lineage"]["input_sha256"],
    }


def write_predictions(prepared, checkpoint, partition, indices, destination):
    predictor = ResearchPredictor(checkpoint)
    if not indices or len(set(indices)) != len(indices):
        raise ValueError("Prediction export requires nonempty unique partition indices.")
    if partition == "test" and len(indices) != len(prepared.rows["test"]):
        raise ValueError("Final evaluation requires the entire eligible test partition.")
    multilabel = prepared.multilabel
    labels = checkpoint.metadata["labels"]
    saved = []
    with destination.open("xb") as handle, gzip.GzipFile(
        filename="", fileobj=handle, mode="wb", compresslevel=3, mtime=0,
    ) as stream:
        for start in range(0, len(indices), 128):
            batch = indices[start:start + 128]
            predicted = predictor.predict_manifest_batch(prepared, partition, batch)
            for i, prediction in zip(batch, predicted, strict=True):
                row = prepared.rows[partition][i]
                if row["example_id"] != prediction["lineage"]["example_id"] or row["target"] != prediction["target"]:
                    raise ValueError("Predicted target or example differs from the frozen manifest.")
                saved.append(encode_example(prediction, row, multilabel, len(labels)))
                stream.write(canonical_json(saved[-1]) + b"\n")
    return saved


def arrays(rows, labels, multilabel):
    targets = np.asarray([row["target"] for row in rows])
    if not multilabel:
        targets = np.eye(len(labels), dtype=int)[targets.astype(int)]
    mask = np.asarray([row["eligibility_mask"] for row in rows], dtype=bool)
    if not mask.all():
        raise ValueError("This frozen benchmark scores complete target vectors on its eligible rows.")
    logits = np.asarray([[row["logits"][label] for label in labels] for row in rows], dtype=float)
    scores = np.asarray([[row["scores"][label] for label in labels] for row in rows], dtype=float)
    return targets, mask, logits, scores, np.asarray([row["patient_id"] for row in rows])


def fit_provenance(prepared, path, objective):
    return {"partition": "validation", "split_sha256": prepared.lineage["split_sha256"],
            "predictions_sha256": digest_file(path), "objective": objective}


def fit_bundle(prepared, trained, protocol, output):
    model = trained.metadata
    labels = model["labels"]
    multilabel = prepared.multilabel
    phases = protocol["development_indices"]
    calibration_path = output / "calibration.jsonl.gz"
    rows = write_predictions(prepared, trained, "validation", phases["calibration"], calibration_path)
    targets, mask, logits, _, patients = arrays(rows, labels, multilabel)
    temperature, diagnostics = fit_temperature(logits, targets, mask, multilabel)
    calibration = {
        "method": "temperature", "parameters": {"temperature": temperature},
        "fit": fit_provenance(prepared, calibration_path, METHOD["calibration"]),
    }
    thresholds = {"method": "argmax", "parameters": {}, "fit": None}
    support = None
    if multilabel:
        decision_path = output / "decisions.jsonl.gz"
        # Apply the fitted temperature to a separate set of decision patients.
        calibrated = replace(trained, metadata={**model, "calibration": calibration})
        decision_rows = write_predictions(prepared, calibrated, "validation", phases["decision"], decision_path)
        actual, _, _, scores, decision_patients = arrays(decision_rows, labels, multilabel)
        if set(patients) & set(decision_patients):
            raise ValueError("Calibration and decision patients overlap.")
        values, support = fit_thresholds(labels, actual, scores, decision_patients)
        thresholds = {"method": "per_label", "parameters": values,
                      "fit": fit_provenance(prepared, decision_path, OBJECTIVE)}
    class_support = {
        label: {"positive_examples": int(targets[:, i].sum()),
                "positive_patients": len(set(patients[targets[:, i] == 1])),
                "negative_patients": len(set(patients[targets[:, i] == 0]))}
        for i, label in enumerate(labels)
    }
    (output / "fit.json").write_bytes(canonical_json({
        "calibration": calibration, "calibration_patients": len(set(patients)), "calibration_examples": len(rows),
        "calibration_class_support": class_support,
        "calibration_diagnostics_resubstitution": diagnostics, "thresholds": thresholds, "decision_support": support,
        "parent_checkpoint_sha256": trained.checkpoint_sha256,
    }))
    checkpoint = save_checkpoint(output / "checkpoint.pth", trained.model, {
        **model, "calibration": calibration, "decision_thresholds": thresholds, "evaluation_reports": [],
    })
    return checkpoint


def quality_scope(prepared):
    return [row for row in prepared.by_id.values() if row["partition"] == "test" and (
        any(row["eligibility_mask"]) if prepared.multilabel else row["mapped_class"] is not None
    )]


def write_exclusions(scope, destination, multilabel):
    with destination.open("xb") as handle, gzip.GzipFile(
        filename="", fileobj=handle, mode="wb", compresslevel=3, mtime=0,
    ) as stream:
        for row in scope:
            if row["included"]:
                continue
            stream.write(canonical_json({
                "example_id": row["example_id"],
                "patient_id": row["patient_id" if multilabel else "subject_id"],
                "source_id": row["ecg_id" if multilabel else "recording_id"],
                "source_path": row["source_path"], "source_center": row.get("source_center"),
                "target": row["target"], "eligibility_mask": row.get("eligibility_mask"),
                "exclusion_reason": row["exclusion_reason"], "subgroups": subgroup_values(row, multilabel),
            }) + b"\n")


def population_coverage(scope, issued, multilabel):
    key = patient_key("ptbxl" if multilabel else "mitbih")
    dimensions = {}
    reasons = Counter()
    for row in scope:
        included = row["included"]
        selected = row["example_id"] in issued
        if not included:
            reasons[row["exclusion_reason"]] += 1
        for field, value in subgroup_values(row, multilabel).items():
            counts = dimensions.setdefault(field, {}).setdefault(value, {
                "patients": set(), "labeled_examples": 0, "eligible_examples": 0, "issued_examples": 0,
            })
            counts["patients"].add(row[key])
            counts["labeled_examples"] += 1
            counts["eligible_examples"] += included
            counts["issued_examples"] += selected
    for groups in dimensions.values():
        for counts in groups.values():
            counts["patients"] = len(counts["patients"])
            counts["coverage_of_labeled"] = counts["issued_examples"] / counts["labeled_examples"]
            counts["coverage_given_eligible"] = (counts["issued_examples"] / counts["eligible_examples"]
                                                 if counts["eligible_examples"] else None)
    return {"labeled_examples": len(scope), "issued_examples": len(issued),
            "coverage_of_labeled": len(issued) / len(scope),
            "abstention_or_exclusion_rate_of_labeled": 1 - len(issued) / len(scope),
            "exclusions_by_reason": reasons,
            "subgroups": dimensions}


def training_prior(prepared):
    y = np.asarray([row["target"] for row in prepared.rows["train"]])
    if prepared.multilabel:
        return y.mean(axis=0).tolist()
    counts = np.bincount(y, minlength=len(prepared.recipe["labels"]))
    return (counts / counts.sum()).tolist()


def measure(prepared, checkpoint, rows, scope, baseline_prob):
    metadata = checkpoint.metadata
    labels = metadata["labels"]
    multilabel = prepared.multilabel
    targets, mask, logits, scores, patients = arrays(rows, labels, multilabel)
    temperature = metadata["calibration"]["parameters"]["temperature"]
    uncalibrated = probabilities(logits, 1.0, multilabel)
    if not np.allclose(scores, probabilities(logits, temperature, multilabel), atol=1e-12, rtol=1e-12):
        raise ValueError("Exported scores differ from the frozen calibration parameters.")
    predictions = np.asarray([[label in row["decision"] for label in labels] for row in rows])
    accepted = predictions.any(axis=1)
    correct = (targets == predictions).all(axis=1)
    if multilabel:
        cutoffs = np.asarray([metadata["decision_thresholds"]["parameters"][label] for label in labels])
        confidence = np.abs(scores - cutoffs).min(axis=1)
        if not np.array_equal(predictions, scores >= cutoffs):
            raise ValueError("Exported decisions differ from the frozen per-label thresholds.")
        baseline_pred = baseline_prob >= 0.5
    else:
        confidence = scores.max(axis=1)
        if not np.array_equal(predictions.argmax(axis=1), logits.argmax(axis=1)) or not accepted.all():
            raise ValueError("Exported decisions differ from fixed multiclass argmax.")
        baseline_pred = np.eye(len(labels), dtype=bool)[baseline_prob.argmax()]
    baseline_scores = np.broadcast_to(baseline_prob, targets.shape)
    baseline_decisions = np.broadcast_to(baseline_pred, targets.shape)
    losses, denominators = observation_log_loss(logits / temperature, targets, mask, multilabel)
    raw_losses, raw_denominators = observation_log_loss(logits, targets, mask, multilabel)
    bins = METHOD["calibration_bins"]
    return {
        "classification": discrimination(labels, targets, scores, predictions, patients, multilabel),
        "calibrated": probability_metrics(labels, targets, scores, mask, multilabel, bins,
                                          losses.sum() / denominators.sum()),
        "uncalibrated": probability_metrics(labels, targets, uncalibrated, mask, multilabel, bins,
                                            raw_losses.sum() / raw_denominators.sum()),
        "baseline": {
            "training_priors": dict(zip(labels, baseline_prob.tolist())),
            "rule": "per_label_majority_0.5" if multilabel else "majority_class",
            "classification": discrimination(labels, targets, baseline_scores, baseline_decisions, patients, multilabel),
            "probability_metrics": probability_metrics(labels, targets, baseline_scores, mask, multilabel, bins),
        },
        "operating_policy": coverage_summary(correct, accepted),
        "error_vs_coverage": coverage_curve(correct, accepted, confidence, METHOD["coverage_cutoffs"]),
        "population_coverage": population_coverage(scope, {row["example_id"] for row, keep in zip(rows, accepted) if keep},
                                                   multilabel),
        "patient_bootstrap": bootstrap_intervals(labels, targets, scores, losses, denominators, patients, correct,
                                                 accepted, replicates=METHOD["bootstrap_replicates"],
                                                 seed=METHOD["bootstrap_seed"], decisions=predictions),
    }


def code_digest():
    paths = [PROJECT / name for name in METHOD["evaluation_code"]]
    paths.extend(PROJECT / name for name in (
        "src/training/target_metrics.py", "src/data/prepared.py", "src/data/signal_contract.py",
    ))
    return source_tree_digest(paths)


def environment():
    return dependency_versions("numpy", "scipy", "scikit-learn", "torch", "wfdb")


def _freeze_into(prepared, output, protocol, protocol_digest, fitted):
    evidence = {}
    for seed in SEEDS:
        prior = output / f"seed-{seed}"
        checkpoint = load_checkpoint(prior / "checkpoint.pth", expected_dataset=prepared.lineage)
        config = checkpoint.metadata["run_config"]
        membership = json.loads((prior / "membership.json").read_bytes())
        model = checkpoint.metadata
        history_path = prior / "history.jsonl"
        history = [json.loads(row) for row in history_path.read_bytes().splitlines()]
        best = min(history, key=lambda row: (row["validation_loss"], row["epoch"]))
        if (config["benchmark_protocol_sha256"] != protocol_digest or model["seeds"]["torch"] != seed
                or model["architecture"] != protocol["settings"]["architecture"] or model["preprocessing"] != protocol["preprocessing"]
                or model["selection"]["criterion"] != METHOD["selection"]
                or model["imbalance"]["method"] != METHOD["weighting"]
                or model["calibration"]["method"] != "none" or model["decision_thresholds"]["method"] != "none"
                or any(config[key] != METHOD[key] for key in ("epochs", "lr", "threads", "workers", "device", "patience"))
                or config["batch_size"] != protocol["settings"]["batch_size"]
                or len(history) != METHOD["epochs"] or model["selection"]["epoch"] != best["epoch"]
                or digest_json(membership) != config["membership_sha256"]
                or membership["train"] != [row["example_id"] for row in prepared.rows["train"]]
                or membership["validation"] != protocol["development_examples"]["selection"]):
            raise ValueError("Checkpoint, seed or training membership differs from the frozen protocol.")
        folder = fitted / f"seed-{seed}"
        folder.mkdir()
        selection_path = prior / "validation" / "predictions.jsonl"
        selection_report = json.loads((prior / "validation" / "report.json").read_bytes())
        if (selection_report["provenance"]["checkpoint_sha256"] != checkpoint.checkpoint_sha256
                or selection_report["provenance"]["predictions_sha256"] != digest_file(selection_path)):
            raise ValueError("Selection predictions differ from the training evidence.")
        with selection_path.open("rb") as source, (folder / "selection.jsonl.gz").open("xb") as handle, gzip.GzipFile(
            filename="", fileobj=handle, mode="wb", compresslevel=3, mtime=0,
        ) as stream:
            selection_ids = protocol["development_examples"]["selection"]
            for line, identifier in zip(source, selection_ids, strict=True):
                prediction = json.loads(line)
                row = prepared.by_id[identifier]
                if prediction["lineage"]["example_id"] != identifier or prediction["target"] != row["target"]:
                    raise ValueError("Selection predictions differ from the frozen selection view.")
                stream.write(canonical_json(encode_example(prediction, row, prepared.multilabel, len(model["labels"]))) + b"\n")
        fit_bundle(prepared, checkpoint, protocol, folder)
        (folder / "training_reference.json").write_bytes(canonical_json({
            "checkpoint_sha256": checkpoint.checkpoint_sha256,
            "history_sha256": digest_file(history_path), "selected_epoch": best["epoch"],
            "selection_loss": best["validation_loss"],
            "membership_sha256": config["membership_sha256"],
        }))
        evidence[str(seed)] = {path.name: digest_file(path) for path in folder.iterdir()}
    lock = {"protocol_sha256": protocol_digest, "evaluation_code_sha256": code_digest(),
            "evaluation_dependencies": environment(), "training_prior": training_prior(prepared), "artifacts": evidence}
    (fitted / "lock.json").write_bytes(canonical_json(lock))


def freeze(prepared, output):
    protocol, protocol_digest = read_protocol(prepared, output)
    destination = output / "fitted"
    if destination.exists():
        raise FileExistsError(destination)
    with TemporaryDirectory(prefix=".fitting-", dir=output) as stage:
        fitted = create_run_dir(Path(stage) / "fitted")
        _freeze_into(prepared, output, protocol, protocol_digest, fitted)
        fitted.rename(destination)
    print("Frozen bundle lock:", digest_file(destination / "lock.json"), flush=True)


def load_frozen(prepared, output):
    _, protocol_digest = read_protocol(prepared, output)
    fitted = output / "fitted"
    lock_path = fitted / "lock.json"
    lock = json.loads(lock_path.read_bytes())
    if (lock["protocol_sha256"] != protocol_digest or lock["evaluation_code_sha256"] != code_digest()
            or lock["evaluation_dependencies"] != environment()
            or set(lock["artifacts"]) != {str(seed) for seed in SEEDS}):
        raise ValueError("The frozen protocol or evaluation code has changed.")
    verified = {}
    for seed in SEEDS:
        folder = fitted / f"seed-{seed}"
        if {path.name: digest_file(path) for path in folder.iterdir()} != lock["artifacts"][str(seed)]:
            raise ValueError("Frozen evaluation artifacts have changed.")
        checkpoint = load_checkpoint(folder / "checkpoint.pth", expected_dataset=prepared.lineage)
        metadata = checkpoint.metadata
        if (metadata["run_config"].get("benchmark_protocol_sha256") != protocol_digest
                or metadata["seeds"]["torch"] != seed
                or (metadata["calibration"].get("fit") or {}).get("predictions_sha256")
                != lock["artifacts"][str(seed)]["calibration.jsonl.gz"]):
            raise ValueError("Frozen checkpoint does not reference its development fitting evidence.")
        thresholds = metadata["decision_thresholds"]
        if prepared.multilabel and ((thresholds.get("fit") or {}).get("predictions_sha256")
                                    != lock["artifacts"][str(seed)]["decisions.jsonl.gz"]):
            raise ValueError("Frozen thresholds do not reference their development fitting evidence.")
        if not prepared.multilabel and thresholds["method"] != "argmax":
            raise ValueError("Frozen MIT-BIH checkpoint must use fixed argmax.")
        verified[seed] = checkpoint
    prior = np.asarray(lock["training_prior"], dtype=float)
    if not np.array_equal(prior, training_prior(prepared)):
        raise ValueError("Frozen baseline does not match the training prevalence.")
    return verified, digest_file(lock_path), prior


def summarize_fit(prepared, output):
    verified, digest, _ = load_frozen(prepared, output)
    for seed, checkpoint in verified.items():
        data = json.loads((output / "fitted" / f"seed-{seed}" / "fit.json").read_bytes())
        print(seed, checkpoint.metadata["selection"]["epoch"], data["calibration"]["parameters"],
              data["calibration_patients"], flush=True)
    print("Verified frozen lock:", digest, flush=True)


def evaluate(prepared, output):
    verified, lock_digest, prior = load_frozen(prepared, output)
    final = output / "test"
    if final.exists():
        raise FileExistsError(final)
    with TemporaryDirectory(prefix=".test-", dir=output) as stage:
        result = Path(stage) / "published"
        result.mkdir()
        reports = {}
        scope = quality_scope(prepared)
        exclusions = result / "excluded_labeled_examples.jsonl.gz"
        write_exclusions(scope, exclusions, prepared.multilabel)
        for seed, checkpoint in verified.items():
            folder = result / f"seed-{seed}"
            folder.mkdir()
            predictions = folder / "predictions.jsonl.gz"
            rows = write_predictions(prepared, checkpoint, "test", range(len(prepared.rows["test"])), predictions)
            metrics = measure(prepared, checkpoint, rows, scope, prior)
            report = {
                "partition": "test", "dataset": prepared.lineage, "seed": seed, "examples": len(rows),
                "checkpoint_sha256": checkpoint.checkpoint_sha256, "predictions_sha256": digest_file(predictions),
                "frozen_lock_sha256": lock_digest, "labels": checkpoint.metadata["labels"],
                "excluded_labeled_examples_sha256": digest_file(exclusions),
                "task": checkpoint.metadata["semantics"]["task"],
                "metrics": metrics,
            }
            (folder / "report.json").write_bytes(canonical_json(report))
            reports[str(seed)] = {
                "macro_average_precision": metrics["classification"]["macro"]["average_precision"],
                "log_loss": metrics["calibrated"]["log_loss"], "report_sha256": digest_file(folder / "report.json"),
            }
            print("Test seed", seed, reports[str(seed)], flush=True)
        ranges = {key: [min(report[key] for report in reports.values()), max(report[key] for report in reports.values())]
                  for key in METHOD["primary_metrics"]}
        (result / "summary.json").write_bytes(canonical_json({
            "primary_seed": METHOD["primary_seed"], "seeds": reports, "observed_seed_ranges": ranges,
            "variability_scope": "same_held_out_patients; seeds do not expand independent patient count",
        }))
        result.rename(final)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("freeze", "verify", "test"))
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    prepared = PreparedDataset(args.prepared, raw_dir=args.raw_dir)
    {"freeze": freeze, "verify": summarize_fit, "test": evaluate}[args.operation](prepared, args.out_dir)


if __name__ == "__main__":
    main()
