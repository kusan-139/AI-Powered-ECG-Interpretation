"""Fit and package PTB-XL annotation decisions using official fold 9."""

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import precision_recall_curve

from src.data.prepared import PreparedDataset
from src.inference.evidence import write_evaluation_evidence
from src.inference.research import ResearchPredictor
from src.models.checkpoint import load_checkpoint, save_checkpoint
from src.training.target_metrics import target_metrics
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json


MIN_PATIENTS_PER_OUTCOME = 10
FALLBACK = 0.5
OBJECTIVE = (
    "maximum_per_label_f1; ties: closest_to_0.5_then_higher; "
    f"fallback: {FALLBACK}_if_fewer_than_{MIN_PATIENTS_PER_OUTCOME}_patients_per_outcome"
)


def fit_thresholds(labels, targets, scores, patients):
    thresholds, support = {}, {}
    for index, label in enumerate(labels):
        actual = targets[:, index].astype(bool)
        positive_patients = len(set(patients[actual]))
        negative_patients = len(set(patients[~actual]))
        eligible = min(positive_patients, negative_patients) >= MIN_PATIENTS_PER_OUTCOME
        support[label] = {
            "positive_patients": positive_patients, "negative_patients": negative_patients,
            "positive_examples": int(actual.sum()), "used_fallback": not eligible,
        }
        if not eligible:
            thresholds[label] = FALLBACK
            continue
        precision, recall, cutoffs = precision_recall_curve(actual, scores[:, index])
        precision, recall = precision[:-1], recall[:-1]
        total = precision + recall
        f1 = np.divide(2 * precision * recall, total, out=np.zeros_like(total), where=total > 0)
        tied = cutoffs[np.isclose(f1, f1.max(), rtol=0, atol=1e-12)]
        thresholds[label] = float(min(tied, key=lambda cutoff: (abs(cutoff - FALLBACK), -cutoff)))
    return thresholds, support


def _validation_arrays(rows, prepared):
    labels = prepared.recipe["labels"]
    if len(rows) != len(prepared.rows["validation"]):
        raise ValueError("Threshold fitting requires the entire eligible fold-9 validation set.")
    expected = {row["example_id"] for row in prepared.rows["validation"]}
    seen = set()
    targets, scores, patients = [], [], []
    for row in rows:
        lineage = row["lineage"]
        identifier = lineage["example_id"]
        if lineage["partition"] != "validation" or lineage["dataset"] != prepared.lineage or identifier not in expected or identifier in seen:
            raise ValueError("Threshold fitting requires unique predictions from the verified fold-9 split.")
        seen.add(identifier)
        example = prepared.by_id[identifier]
        if example["strat_fold"] != 9 or example["target"] != row["target"] or not all(example["eligibility_mask"]):
            raise ValueError(f"Unexpected validation target or annotation mask for {identifier}.")
        targets.append(example["target"])
        scores.append([row["scores"][label] for label in labels])
        patients.append(example["patient_id"])
    return np.asarray(targets), np.asarray(scores), np.asarray(patients)


def package_decisions(prepared, checkpoint_path, out_dir):
    if prepared.lineage["name"] != "ptbxl" or not prepared.recipe["official_ptbxl_metadata"]:
        raise ValueError("Decision fitting requires the official PTB-XL prepared data.")
    checkpoint = load_checkpoint(checkpoint_path, expected_dataset=prepared.lineage)
    metadata = checkpoint.metadata
    config = metadata["run_config"]
    if (
        config.get("fit_folds") != list(range(1, 9)) or config.get("selection_fold") != 9
        or config.get("purpose") in ("smoke", "architecture_ablation")
        or config.get("benchmark_protocol_sha256") is not None
        or metadata["decision_thresholds"]["method"] != "none"
    ):
        raise ValueError("Expected a checkpoint fitted on official folds 1–8, selected on fold 9, with no fitted decisions.")
    labels = metadata["labels"]
    output = create_run_dir(out_dir)
    (output / "protocol.json").write_bytes(canonical_json({
        "objective": OBJECTIVE, "partition": "validation", "fold": 9,
        "dataset": prepared.lineage, "input_checkpoint_sha256": checkpoint.checkpoint_sha256,
    }))
    before = write_evaluation_evidence(
        ResearchPredictor(checkpoint), prepared, "validation", output / "fit_inputs",
        lambda rows: {"scope": "decision_development_inputs", "predicted_records": len(rows)},
    )
    with (output / "fit_inputs/predictions.jsonl").open(encoding="utf-8") as stream:
        targets, scores, patients = _validation_arrays([json.loads(line) for line in stream], prepared)
    thresholds, support = fit_thresholds(labels, targets, scores, patients)
    policy = {
        "method": "per_label",
        "parameters": thresholds,
        "fit": {
            "partition": "validation", "split_sha256": prepared.lineage["split_sha256"],
            "predictions_sha256": before["predictions_sha256"], "objective": OBJECTIVE,
        },
    }
    (output / "threshold_fit.json").write_bytes(canonical_json({"policy": policy, "support": support}))
    fitted_metadata = {**metadata, "decision_thresholds": policy, "evaluation_reports": []}
    fitted_path = save_checkpoint(output / "fitted.pth", checkpoint.model, fitted_metadata)
    predictor = ResearchPredictor(load_checkpoint(fitted_path, expected_dataset=prepared.lineage))

    def measure(rows):
        actual, scores, patient_ids = _validation_arrays(rows, prepared)
        decisions = [[label in row["decision"] for label in labels] for row in rows]
        return {
            "scope": "fold_9_decision_development_resubstitution",
            "metrics": target_metrics(labels, actual, scores, decisions, patient_ids),
        }

    report = write_evaluation_evidence(predictor, prepared, "validation", output / "validation", measure)
    return save_checkpoint(output / "checkpoint.pth", checkpoint.model, {
        **fitted_metadata, "evaluation_reports": [report],
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/ptbxl"))
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    prepared = PreparedDataset(args.prepared, raw_dir=args.raw_dir)
    print(package_decisions(prepared, args.checkpoint, args.out_dir))


if __name__ == "__main__":
    main()
