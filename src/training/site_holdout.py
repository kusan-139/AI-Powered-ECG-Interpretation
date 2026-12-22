"""Run a patient-disjoint PTB-XL acquisition-site experiment outside official fold 10."""

import argparse
import gzip
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
from torch import nn

from src.data.prepared import PreparedDataset
from src.inference.research import ResearchPredictor
from src.models.checkpoint import build_model, checkpoint_metadata, load_checkpoint, save_checkpoint
from src.training.benchmark_metrics import discrimination, probability_metrics
from src.training.evaluate_benchmark import arrays, encode_example
from src.training.prepared_training import UNFITTED
from src.training.trainer import make_loader, run_epoch, runtime_settings, seed_runtime
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, code_revision, digest_file, digest_json


SETTINGS = {"epochs": 1, "batch_size": 64, "threads": 2, "workers": 0, "seed": 42,
            "architecture": "baseline", "weighting": "none", "lr": 0.001,
            "decisions": "fixed_0.5", "calibration": "none", "selection": "fixed_epoch_1"}


def split_indices(prepared):
    # Use only development metadata and choose the largest recorded site by unique patient count.
    # Include ineligible rows when identifying patients who ever attended that site.
    groups = defaultdict(set)
    for row in prepared.by_id.values():
        if row["partition"] in ("train", "validation") and row["metadata"].get("site") is not None:
            groups[row["metadata"]["site"]].add(row["patient_id"])
    if not groups:
        raise ValueError("No development acquisition-site metadata.")
    site = min(groups, key=lambda name: (-len(groups[name]), name))
    held = groups[site]
    indices = {"train": [], "validation": [], "shift_train": [], "shift_validation": []}
    for part in ("train", "validation"):
        for i, row in enumerate(prepared.rows[part]):
            actual_site = row["metadata"].get("site")
            if actual_site == site:
                indices[f"shift_{part}"].append(i)
            elif row["patient_id"] not in held and actual_site is not None:
                indices[part].append(i)
    if not all(indices.values()):
        raise ValueError("Site holdout needs eligible examples in all four views.")
    return site, indices


def run(prepared, out_dir):
    if (not prepared.multilabel or not prepared.recipe["official_ptbxl_metadata"]
            or prepared.recipe["preprocessing"]["normalization"]["method"] != "centered_mv"
            or len(prepared.recipe["preprocessing"]["channels"]) != 12):
        raise ValueError("This experiment requires the official 12-lead centered-mV recipe.")
    site, indices = split_indices(prepared)
    membership = {role: [prepared.rows[role.removeprefix("shift_")][i]["example_id"] for i in members]
                  for role, members in indices.items()}
    output = create_run_dir(out_dir)
    protocol = {
        "purpose": "site_holdout_development_only", "held_out_source_site": site, "settings": SETTINGS,
        "source_revision": code_revision(),
        "dataset": prepared.lineage, "membership_sha256": digest_json(membership),
        "site_selection": "largest_source_site_by_unique_patients_in_folds_1_to_9_metadata",
        "membership_policy": "exclude_every_known_held_site_patient_from_fit_and_retained_validation",
        "primary_metric": "macro_average_precision",
    }
    (output / "protocol.json").write_bytes(canonical_json(protocol))
    (output / "membership.json").write_bytes(canonical_json(membership))
    device = torch.device("cpu")
    seeds = seed_runtime(SETTINGS["seed"], threads=SETTINGS["threads"], device=device)
    views = {role: torch.utils.data.Subset(prepared.partition(role), indices[role]) for role in ("train", "validation")}
    model = build_model("ptbxl", "baseline", 12, len(prepared.recipe["labels"]))
    optimizer = torch.optim.Adam(model.parameters(), lr=SETTINGS["lr"])
    criterion = nn.BCEWithLogitsLoss()
    fit, development = (
        run_epoch(model, make_loader(views[role], batch_size=64, workers=0, seeds=seeds, training=role == "train"),
                  criterion, device, optimizer=optimizer if role == "train" else None)
        for role in ("train", "validation")
    )
    config = {**protocol, **runtime_settings(device, SETTINGS["threads"], SETTINGS["workers"])}
    metadata = checkpoint_metadata(
        prepared, architecture="baseline", seeds=seeds, run_config=config,
        imbalance={"method": "none", "partition": "train", "parameters": {}},
        selection={"epoch": 1, "criterion": "fixed_epoch_1", "partition": "validation"},
        calibration=UNFITTED, decision_thresholds=UNFITTED, evaluation_reports=[],
    )
    checkpoint = load_checkpoint(save_checkpoint(output / "checkpoint.pth", model, metadata))
    (output / "fit.json").write_bytes(canonical_json({
        "checkpoint_sha256": checkpoint.checkpoint_sha256, "protocol_sha256": digest_file(output / "protocol.json"),
        "train_examples": fit.processed_observations, "train_loss": fit.loss,
        "retained_validation_loss": development.loss,
    }))
    predictor = ResearchPredictor(checkpoint)
    source_views = {role: prepared.partition(role) for role in ("train", "validation")}
    reports = {}
    for group, roles in (("retained_site_validation", ["validation"]), ("held_out_site", ["shift_train", "shift_validation"])):
        path = output / f"{group}.jsonl.gz"
        rows = []
        with path.open("xb") as handle, gzip.GzipFile(filename="", fileobj=handle, mode="wb", mtime=0) as stream:
            for role in roles:
                part = role.removeprefix("shift_")
                members = indices[role]
                for start in range(0, len(members), 128):
                    batch = members[start:start + 128]
                    items = [source_views[part][i] for i in batch]
                    inputs, targets, ids = zip(*items)
                    logits, scores = predictor._scores(np.stack(inputs))
                    for i, x, y, identifier, z, p in zip(batch, inputs, targets, ids, logits, scores, strict=True):
                        row = encode_example({**predictor._result(x, z, p, identifier, part), "target": y.tolist()},
                                             prepared.rows[part][i], True, len(metadata["labels"]))
                        row["decision"] = [label for label, value in row["scores"].items() if value >= 0.5]
                        rows.append(row)
                        stream.write(canonical_json(row) + b"\n")
        labels = metadata["labels"]
        y, mask, _, scores, patients = arrays(rows, labels, True)
        reports[group] = {"predictions_sha256": digest_file(path),
                          "classification": discrimination(labels, y, scores, scores >= 0.5, patients, True),
                          "probability": probability_metrics(labels, y, scores, mask, True, 15)}
    fit_patients = {prepared.rows["train"][i]["patient_id"] for i in indices["train"]}
    (output / "report.json").write_bytes(canonical_json({
        **protocol, "checkpoint_sha256": checkpoint.checkpoint_sha256, "fit_patients": len(fit_patients),
        "metrics": reports,
    }))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    run(PreparedDataset(args.prepared, raw_dir=args.raw_dir), args.out_dir)


if __name__ == "__main__":
    main()
