"""Train from frozen manifests and publish traceable development predictions."""

import argparse
import copy
import math
from pathlib import Path

import numpy as np
import torch
from torch import nn

from src.data.prepared import PreparedDataset
from src.inference.evidence import write_evaluation_evidence
from src.inference.research import ResearchPredictor
from src.models.checkpoint import build_model, checkpoint_metadata, load_checkpoint, save_checkpoint
from src.training.target_metrics import target_metrics
from src.training.trainer import EarlyStopping, make_loader, resolve_device, run_epoch, runtime_settings, seed_runtime
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, code_revision, dependency_versions, digest_json


UNFITTED = {"method": "none", "parameters": {}, "fit": None}
CRITERIA = ("validation_loss", "validation_macro_ap")


def class_weights(targets, class_count):
    counts = np.bincount(targets, minlength=class_count)
    weights = np.zeros(class_count)
    present = counts > 0
    weights[present] = 1 / np.sqrt(counts[present])
    weights[present] /= np.average(weights[present], weights=counts[present])
    return counts, weights


def development_metrics(labels, targets, scores, patient_ids, multilabel):
    if multilabel:
        decisions = scores >= 0.5
    else:
        indicators = np.eye(len(labels), dtype=bool)
        targets = indicators[targets]
        decisions = indicators[scores.argmax(axis=1)]
    return target_metrics(labels, targets, scores, decisions, patient_ids)


def train_prepared(
    prepared, out_dir, *, dataset, architecture, epochs, batch_size, lr, seed, threads, workers=0,
    device="cpu", accumulation_steps=1, patience=0, selection="validation_loss", weighting="none",
    limit=None, context=None, architecture_ablation=False, validation_indices=None, benchmark_protocol=None,
):
    if prepared.lineage["name"] != dataset:
        raise ValueError(f"Training requires a {dataset} prepared dataset.")
    if dataset == "ptbxl" and not prepared.recipe["official_ptbxl_metadata"]:
        raise ValueError("Official PTB-XL training requires verified release metadata and frozen fold assignments.")
    if (min(epochs, batch_size, threads, accumulation_steps) < 1 or min(workers, patience) < 0
            or not math.isfinite(lr) or lr <= 0 or not 0 <= seed < 2**32
            or selection not in CRITERIA or (limit is not None and limit < 2)):
        raise ValueError("Invalid training settings.")
    if weighting not in ("none", "inverse_sqrt_frequency") or (dataset == "ptbxl" and weighting != "none"):
        raise ValueError("Unsupported weighting for this task.")
    if (architecture == "cnn_rr") != (context is not None) or (context is not None and not architecture_ablation):
        raise ValueError("RR context is supported only by the MIT-BIH development ablation.")
    if benchmark_protocol is not None and (limit is not None or architecture_ablation or validation_indices is None):
        raise ValueError("A frozen benchmark requires full training and an explicit development selection view.")
    multilabel = dataset == "ptbxl"
    device = resolve_device(device)
    seeds = seed_runtime(seed, threads=threads, device=device)
    labels = prepared.recipe["labels"]
    partitions = {part: prepared.partition(part) for part in ("train", "validation")}
    indices = {part: range(min(len(data), limit) if limit is not None else len(data))
               for part, data in partitions.items()}
    if validation_indices is not None:
        indices["validation"] = tuple(validation_indices)
        if (len(set(indices["validation"])) != len(indices["validation"])
                or any(type(i) is not int or not 0 <= i < len(partitions["validation"]) for i in indices["validation"])):
            raise ValueError("Selection requires unique indices from the validation partition.")
    if any(not index for index in indices.values()):
        raise ValueError("Training and validation require eligible examples.")
    rows = {part: [data.rows[i] for i in indices[part]] for part, data in partitions.items()}
    data = {part: torch.utils.data.Subset(view, indices[part]) for part, view in partitions.items()}
    context_metadata = None
    if context is not None:
        data, context_metadata = context.development_views(prepared, data, rows)
    loaders = {part: make_loader(view, batch_size=batch_size, workers=workers, seeds=seeds, training=part == "train")
               for part, view in data.items()}

    weights = None
    imbalance = {"method": weighting, "partition": "train", "parameters": {}}
    if weighting == "inverse_sqrt_frequency":
        counts, values = class_weights([row["target"] for row in rows["train"]], len(labels))
        imbalance["parameters"] = {"counts": dict(zip(labels, counts.tolist())),
                                   "weights": dict(zip(labels, values.tolist()))}
        weights = torch.tensor(values, dtype=torch.float32, device=device)
    # Development selection uses the unweighted criterion on the full eligible validation view.
    fit_criterion = nn.BCEWithLogitsLoss() if multilabel else nn.CrossEntropyLoss(weight=weights)
    val_criterion = nn.BCEWithLogitsLoss() if multilabel else nn.CrossEntropyLoss()
    patient_key = "patient_id" if multilabel else "subject_id"
    patients = [row[patient_key] for row in rows["validation"]]
    membership = {part: [row["example_id"] for row in records] for part, records in rows.items()}
    run_config = {
        "protocol": "official_ptbxl_training_v2" if multilabel else "mitbih_primary_training_v2",
        "purpose": "architecture_ablation" if architecture_ablation else "smoke" if limit is not None else "development",
        "initialization": "random", "epochs": epochs, "batch_size": batch_size, "optimizer": "Adam", "lr": lr,
        "accumulation_steps": accumulation_steps, "patience": patience, "selection": selection,
        "tie_break": "earliest_epoch", "batch_limit_policy": "keep_partial_batch",
        "loss": "bce_mean_valid_elements" if multilabel else "hard_ce_mean_effective_target_weight",
        "validation_weighting": "none", "membership_sha256": digest_json(membership), "partition_limit": limit,
        "architecture": architecture, "context": context_metadata,
        "benchmark_protocol_sha256": benchmark_protocol,
        "source_revision_at_start": code_revision(),
        "development_dependencies": dependency_versions("scikit-learn", "scipy"),
        "eligible_target_policy": "all_labels_on_included_rows" if multilabel else "manifest_hard_class_indices",
        **runtime_settings(device, threads, workers),
    }
    if multilabel:
        run_config.update(fit_folds=list(range(1, 9)), selection_fold=9)
    output = create_run_dir(out_dir)
    (output / "membership.json").write_bytes(canonical_json(membership))
    (output / "run.json").write_bytes(canonical_json({"config": run_config, "dataset": prepared.lineage, "seeds": seeds}))
    model = build_model(dataset, architecture, partitions["train"].shape[1], len(labels)).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=lr)
    stopper = EarlyStopping(patience=patience, mode="min" if selection == "validation_loss" else "max")
    best_state = None
    collect = selection == "validation_macro_ap"
    with (output / "history.jsonl").open("xb") as history:
        for epoch in range(1, epochs + 1):
            fit = run_epoch(model, loaders["train"], fit_criterion, device,
                            optimizer=optimizer, accumulation_steps=accumulation_steps)
            val = run_epoch(model, loaders["validation"], val_criterion, device, collect=collect)
            measure = val.loss
            if collect:
                scores = val.logits.sigmoid() if multilabel else val.logits.softmax(dim=1)
                measure = development_metrics(labels, val.targets.numpy(), scores.numpy(), patients,
                                              multilabel)["macro"]["average_precision"]
                if measure is None:
                    raise ValueError("Validation macro average precision is undefined on this view.")
            previous = stopper.best_score
            stop = stopper.step(measure)
            if stopper.best_score != previous:
                best_epoch = epoch
                best_state = copy.deepcopy(model.state_dict())
            history.write(canonical_json({
                "epoch": epoch, "selection_value": measure, "train_loss": fit.loss, "validation_loss": val.loss,
                "train_observations": fit.processed_observations, "train_loss_sum": fit.loss_sum,
                "train_denominator": fit.denominator, "optimizer_steps": fit.optimizer_steps,
                "validation_observations": val.processed_observations, "validation_loss_sum": val.loss_sum,
                "validation_denominator": val.denominator,
            }) + b"\n")
            history.flush()
            print(f"Epoch {epoch}/{epochs} train {fit.loss:.6f} validation {val.loss:.6f} {selection} {measure:.6f}",
                  flush=True)
            if stop:
                break
    model.load_state_dict(best_state)
    metadata = checkpoint_metadata(
        prepared, architecture=architecture, seeds=seeds, run_config=run_config, imbalance=imbalance,
        selection={"epoch": best_epoch, "criterion": selection, "partition": "validation"},
        calibration=UNFITTED, decision_thresholds=UNFITTED, evaluation_reports=[],
    )
    metadata["code_revision"] = run_config["source_revision_at_start"]
    path = save_checkpoint(output / "checkpoint.pth", model, metadata)
    checkpoint = load_checkpoint(path, expected_dataset=prepared.lineage)
    predictor = ResearchPredictor(checkpoint) if context is None else context.predictor(checkpoint)

    def measure_predictions(predictions):
        targets = np.asarray([row["target"] for row in predictions], dtype=float if multilabel else int)
        scores = np.asarray([[row["scores"][label] for label in labels] for row in predictions])
        metrics = development_metrics(labels, targets, scores, patients, multilabel)
        return {"scope": run_config["purpose"], "decision_for_metrics": "fixed_0.5" if multilabel else "argmax",
                "selection_criterion": selection, "selected_epoch": best_epoch,
                "selection_value": stopper.best_score, "target_metrics": metrics}

    write_evaluation_evidence(predictor, prepared, "validation", output / "validation",
                              measure_predictions, indices=indices["validation"])
    return path


def training_parser(dataset, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, default=Path("data") / dataset)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=64 if dataset == "ptbxl" else 128)
    parser.add_argument("--lr", type=float, default=0.001)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--device", default="auto", help="auto or cuda:N. CPU requires --device cpu.")
    parser.add_argument("--accumulation-steps", type=int, default=1)
    parser.add_argument("--patience", type=int, default=0, help="Early-stop patience in epochs (0 disables it)")
    parser.add_argument("--selection", choices=CRITERIA, default=CRITERIA[0])
    return parser


def launch_training(dataset, args):
    config = vars(args).copy()
    prepared = PreparedDataset(config.pop("prepared"), raw_dir=config.pop("raw_dir"))
    output = config.pop("out_dir")
    print(train_prepared(prepared, output, dataset=dataset, **config))
