"""Compare fixed-schedule MIT-BIH models using frozen patient development folds."""

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from src.data.prepared import PreparedDataset
from src.models.checkpoint import checkpoint_metadata, load_checkpoint, save_checkpoint
from src.models.mitbih_model import MITBIHBeatModel
from src.training.prepared_training import class_weights as fit_class_weights
from src.training.target_metrics import target_metrics
from src.training.trainer import make_loader, run_epoch, runtime_settings, seed_configuration, seed_runtime
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, digest_file, digest_json


METHODS = ("unweighted", "inverse_sqrt_frequency")
UNFITTED = {"method": "none", "parameters": {}, "fit": None}


def _rows(subset):
    return [subset.dataset.rows[index] for index in subset.indices]


def concentration(rows, labels):
    report = {}
    for index, label in enumerate(labels):
        patients = Counter(row["subject_id"] for row in rows if row["target"] == index)
        beats = patients.total()
        report[label] = {
            "beats": beats,
            "patients": len(patients),
            "recordings": len({row["recording_id"] for row in rows if row["target"] == index}),
            "top_patients": patients.most_common(5),
            "largest_patient_share": max(patients.values()) / beats if beats else None,
            "two_largest_patient_share": sum(count for _, count in patients.most_common(2)) / beats if beats else None,
        }
    return report


def _exposure(rows, weights):
    draws = Counter(row["subject_id"] for row in rows)
    mass = Counter()
    for row in rows:
        mass[row["subject_id"]] += float(weights[row["target"]])
    return {
        "beats_per_patient_per_epoch": dict(draws),
        "repeated_example_draws_per_epoch": 0,
        "class_weight_mass_fraction_by_patient": {patient: value / mass.total() for patient, value in mass.items()},
        "largest_patient_draw_share": max(draws.values()) / draws.total(),
        "largest_patient_weight_mass_share": max(mass.values()) / mass.total(),
    }


def _fit(train_data, weights, *, seed, epochs, batch_size, lr):
    device = torch.device("cpu")
    seeds = seed_runtime(seed, threads=torch.get_num_threads(), device=device)
    model = MITBIHBeatModel(len(weights))
    optimizer = torch.optim.Adam(model.parameters(), lr=lr)
    criterion = torch.nn.CrossEntropyLoss(weight=torch.tensor(weights, dtype=torch.float32))
    loader = make_loader(train_data, batch_size=batch_size, workers=0, seeds=seeds, training=True)
    history = [run_epoch(model, loader, criterion, device, optimizer=optimizer).loss for _ in range(epochs)]
    return model.eval(), history


def _score(model, subset, batch_size):
    scores = []
    with torch.inference_mode():
        for waveforms, _, _ in DataLoader(subset, batch_size=batch_size, shuffle=False):
            scores.append(torch.softmax(model(waveforms), dim=1).numpy())
    return np.concatenate(scores)


def _metrics(rows, scores, labels):
    indicators = np.eye(len(labels), dtype=bool)
    return target_metrics(
        labels, indicators[[row["target"] for row in rows]], scores,
        indicators[scores.argmax(axis=1)], [row["subject_id"] for row in rows],
    )


def _save_selected_candidate(prepared, output, method, common, *, seed, epochs, batch_size, lr):
    """Refit the development winner on the primary training subjects."""
    train_data = prepared.partition("train")
    labels = prepared.recipe["labels"]
    train_rows = prepared.rows["train"]
    counts, weights = fit_class_weights([row["target"] for row in train_rows], len(labels))
    if method == "unweighted":
        weights = np.ones(len(labels))
    model, history = _fit(train_data, weights, seed=seed, epochs=epochs, batch_size=batch_size, lr=lr)
    metadata = checkpoint_metadata(
        prepared, architecture="cnn", seeds=seed_configuration(seed),
        run_config={**common, "protocol": "mitbih_primary_refit_v1", "selected_method": method,
                    "comparison_sha256": digest_file(output / "comparison.json"),
                    **runtime_settings(torch.device("cpu"), torch.get_num_threads(), 0)},
        imbalance={"method": method, "partition": "train", "parameters": {
            "counts": dict(zip(labels, counts.tolist())), "weights": dict(zip(labels, weights.tolist())),
        }},
        selection={"epoch": epochs, "criterion": "fixed_schedule_with_cv_selected_imbalance", "partition": "validation"},
        calibration=UNFITTED, decision_thresholds=UNFITTED, evaluation_reports=[],
    )
    path = save_checkpoint(output / "selected" / "checkpoint.pth", model, metadata)
    checkpoint = load_checkpoint(path, expected_dataset=prepared.lineage)
    (path.parent / "training.json").write_bytes(canonical_json({
        "checkpoint_sha256": checkpoint.checkpoint_sha256, "train_objective_history": history,
        "training_exposure": _exposure(train_rows, weights),
    }))
    return path


def refit(prepared, output):
    """Refit from an already saved development comparison and its original settings."""
    output = Path(output)
    protocol = json.loads((output / "protocol.json").read_bytes())
    comparison = json.loads((output / "comparison.json").read_bytes())
    if protocol["dataset"] != prepared.lineage or comparison["dataset"] != prepared.lineage:
        raise ValueError("The comparison belongs to a different frozen dataset.")
    selected = max(METHODS, key=lambda method: comparison["candidates"][method]["pooled_oof"]["macro"]["average_precision"])
    if comparison["selected_method"] != selected:
        raise ValueError("The selected method does not match the prespecified objective.")
    if (output / "selected").exists():
        raise FileExistsError(output / "selected")
    settings = protocol["config"]
    torch.set_num_threads(settings["threads"])
    torch.use_deterministic_algorithms(True)
    return _save_selected_candidate(
        prepared, output, selected, settings, seed=protocol["seed"], epochs=settings["epochs"],
        batch_size=settings["batch_size"], lr=settings["lr"],
    )


def compare(prepared, output, *, seed, epochs, batch_size, lr, threads):
    if prepared.recipe["dataset"] != "mitbih":
        raise ValueError("The comparison requires the frozen MIT-BIH dataset.")
    if min(epochs, batch_size, threads) < 1 or not np.isfinite(lr) or lr <= 0 or not 0 <= seed < 2**32 - 4:
        raise ValueError("Invalid training settings.")
    torch.set_num_threads(threads)
    torch.use_deterministic_algorithms(True)
    output = create_run_dir(output)
    labels = prepared.recipe["labels"]
    common = {
        "protocol": "mitbih_imbalance_comparison_v1", "epochs": epochs, "batch_size": batch_size,
        "lr": lr, "optimizer": "Adam", "threads": threads, "device": "cpu",
        "sampler": "seeded_shuffle_without_replacement", "selection": "maximum_pooled_oof_macro_average_precision",
        "tie_break": "unweighted",
        **runtime_settings(torch.device("cpu"), threads, 0),
    }
    (output / "protocol.json").write_bytes(canonical_json({
        "config": common, "dataset": prepared.lineage, "methods": METHODS, "seed": seed,
    }))
    results = {}
    for method in METHODS:
        fold_results = []
        pooled_rows, pooled_scores = [], []
        for fold, assignment in enumerate(prepared.split["development_folds"], 1):
            fold_seed = seed + fold
            training = prepared.development_fold(fold, "train")
            validation = prepared.development_fold(fold, "validation")
            train_rows, valid_rows = _rows(training), _rows(validation)
            counts, weights = fit_class_weights([row["target"] for row in train_rows], len(labels))
            if method == "unweighted":
                weights = np.ones(len(labels))
            model, history = _fit(training, weights, seed=fold_seed, epochs=epochs, batch_size=batch_size, lr=lr)
            scores = _score(model, validation, batch_size)
            fold_config = {**common, "fold": fold, "assignment_sha256": digest_json(assignment)}
            imbalance = {
                "method": method, "partition": "train",
                "parameters": {"counts": dict(zip(labels, counts.tolist())), "weights": dict(zip(labels, weights.tolist()))},
            }
            metadata = checkpoint_metadata(
                prepared, architecture="cnn", seeds=seed_configuration(fold_seed),
                run_config=fold_config, imbalance=imbalance,
                selection={"epoch": epochs, "criterion": "prespecified_fixed_epoch", "partition": "validation"},
                calibration=UNFITTED, decision_thresholds=UNFITTED, evaluation_reports=[],
            )
            folder = output / method / f"fold-{fold}"
            path = save_checkpoint(folder / "checkpoint.pth", model, metadata)
            checkpoint = load_checkpoint(path, expected_dataset=prepared.lineage)
            scores_path = folder / "validation_scores.npz"
            np.savez_compressed(scores_path, example_id=[row["example_id"] for row in valid_rows], scores=scores)
            report = {
                "fold": fold, "assignment_sha256": fold_config["assignment_sha256"], "dataset": prepared.lineage,
                "checkpoint_sha256": checkpoint.checkpoint_sha256, "predictions_sha256": digest_file(scores_path),
                "imbalance": imbalance, "train_objective_history": history,
                "training_exposure": _exposure(train_rows, weights),
                "metrics": _metrics(valid_rows, scores, labels),
            }
            (folder / "report.json").write_bytes(canonical_json(report))
            fold_results.append(report)
            pooled_rows.extend(valid_rows)
            pooled_scores.append(scores)
            print(method, "fold", fold, "macro AP", report["metrics"]["macro"]["average_precision"], flush=True)
        if len({row["example_id"] for row in pooled_rows}) != len(prepared.rows["train"]) or len(pooled_rows) != len(prepared.rows["train"]):
            raise ValueError("Development predictions must cover each primary training example once.")
        results[method] = {"folds": fold_results, "pooled_oof": _metrics(pooled_rows, np.concatenate(pooled_scores), labels)}
    selected = max(METHODS, key=lambda method: results[method]["pooled_oof"]["macro"]["average_precision"])
    comparison = {
        "dataset": prepared.lineage, "labels": labels, "selected_method": selected,
        "concentration": {part: concentration(rows, labels) for part, rows in prepared.rows.items()},
        "candidates": results,
    }
    (output / "comparison.json").write_bytes(canonical_json(comparison))
    return comparison


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/mitbih"))
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=0.001)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--refit-only", action="store_true", help="Refit from an existing completed comparison")
    args = parser.parse_args()
    prepared = PreparedDataset(args.prepared, raw_dir=args.raw_dir)
    if not args.refit_only:
        compare(prepared, args.out_dir, seed=args.seed, epochs=args.epochs,
                batch_size=args.batch_size, lr=args.lr, threads=args.threads)
    print("Saved selected candidate:", refit(prepared, args.out_dir))


if __name__ == "__main__":
    main()
