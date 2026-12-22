"""Retrain matched models to compare normalization on frozen development data."""

import argparse
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import TensorDataset

from src.data.prepared import PreparedDataset
from src.inference.research import ResearchPredictor
from src.models.checkpoint import checkpoint_metadata, load_checkpoint, save_checkpoint
from src.training.compare_mitbih_imbalance import UNFITTED, _fit, _metrics, _score, fit_class_weights
from src.training.train_official_ptbxl import train
from src.training.target_metrics import target_metrics
from src.training.trainer import runtime_settings, seed_configuration
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, digest_file


def _mitbih_development_partition(prepared, partition):
    # Materialize only a development partition for repeated CPU epochs.
    dataset = prepared.partition(partition)
    inputs = torch.empty(dataset.shape, dtype=torch.float32)
    targets = torch.empty(len(dataset), dtype=torch.long)
    for index, (waveform, target, _) in enumerate(dataset):
        inputs[index] = waveform
        targets[index] = target
    return TensorDataset(inputs, targets, torch.arange(len(dataset)))


def _train_mitbih(prepared, output, epochs, seed):
    labels = prepared.recipe["labels"]
    train_rows = prepared.rows["train"]
    counts, weights = fit_class_weights([row["target"] for row in train_rows], len(labels))
    model, history = _fit(_mitbih_development_partition(prepared, "train"), weights, seed=seed,
                          epochs=epochs, batch_size=128, lr=0.001)
    metadata = checkpoint_metadata(
        prepared, architecture="cnn", seeds=seed_configuration(seed),
        run_config={"protocol": "mitbih_preprocessing_comparison_v1", "epochs": epochs,
                    "batch_size": 128, "lr": 0.001, "optimizer": "Adam",
                    **runtime_settings(torch.device("cpu"), torch.get_num_threads(), 0)},
        imbalance={"method": "inverse_sqrt_frequency", "partition": "train", "parameters": {
            "counts": dict(zip(labels, counts.tolist())), "weights": dict(zip(labels, weights.tolist())),
        }},
        selection={"epoch": epochs, "criterion": "prespecified_fixed_epoch", "partition": "validation"},
        calibration=UNFITTED, decision_thresholds=UNFITTED, evaluation_reports=[],
    )
    output.mkdir()
    (output / "history.json").write_bytes(canonical_json(history))
    return save_checkpoint(output / "checkpoint.pth", model, metadata)


def _validate(prepared, checkpoint, output):
    labels = checkpoint.metadata["labels"]
    rows = prepared.rows["validation"]
    if prepared.multilabel:
        predictions = []
        predictor = ResearchPredictor(checkpoint)
        for start in range(0, len(rows), 128):
            batch = predictor.predict_manifest_batch(
                prepared, "validation", range(start, min(start + 128, len(rows))),
            )
            predictions.extend([row["scores"][label] for label in labels] for row in batch)
        scores = np.asarray(predictions)
        metrics = target_metrics(labels, [row["target"] for row in rows], scores, scores >= 0.5,
                                 [row["patient_id"] for row in rows])
    else:
        scores = _score(checkpoint.model, prepared.partition("validation"), 128)
        metrics = _metrics(rows, scores, labels)
    path = output / "validation_scores.npz"
    np.savez_compressed(path, example_id=[row["example_id"] for row in rows], scores=scores)
    return {
        "dataset": prepared.lineage, "checkpoint_sha256": checkpoint.checkpoint_sha256,
        "predictions_sha256": digest_file(path), "validation": metrics,
    }


def compare(zscore, centered, out_dir, *, epochs, seed, threads):
    if zscore.lineage["name"] != centered.lineage["name"] or zscore.sources != centered.sources:
        raise ValueError("Normalization comparison requires the same dataset sources.")
    first = zscore.recipe["preprocessing"]
    second = centered.recipe["preprocessing"]
    if first["normalization"]["method"] != "per_channel_zscore" or second != {
        **first, "normalization": {"method": "centered_mv"},
    }:
        raise ValueError("Recipes must differ only in normalization.")
    for part in ("train", "validation"):
        if [r["example_id"] for r in zscore.rows[part]] != [r["example_id"] for r in centered.rows[part]]:
            raise ValueError("Normalization comparison requires identical eligible development examples.")
    if zscore.split["assignments"] != centered.split["assignments"]:
        raise ValueError("Normalization comparison requires the same patient split.")
    if min(epochs, threads) < 1 or not 0 <= seed < 2**32:
        raise ValueError("Invalid training schedule.")
    torch.set_num_threads(threads)
    torch.use_deterministic_algorithms(True)
    output = create_run_dir(out_dir)
    (output / "protocol.json").write_bytes(canonical_json({
        "dataset": zscore.lineage["name"], "epochs": epochs, "seed": seed, "threads": threads,
        "selection": "highest_primary_validation_macro_average_precision_tie_zscore",
        "recipes": [zscore.lineage, centered.lineage],
    }))
    results = {}
    for prepared in (zscore, centered):
        method = prepared.recipe["preprocessing"]["normalization"]["method"]
        directory = output / method
        print("Training", prepared.lineage["name"], method, flush=True)
        if prepared.multilabel:
            path = train(prepared, directory, epochs=epochs, seed=seed, threads=threads)
        else:
            path = _train_mitbih(prepared, directory, epochs, seed)
        checkpoint = load_checkpoint(path, expected_dataset=prepared.lineage,
                                     expected_preprocessing=prepared.recipe["preprocessing"])
        result = _validate(prepared, checkpoint, directory)
        (directory / "validation.json").write_bytes(canonical_json(result))
        results[method] = result
        print(method, "validation macro AP", result["validation"]["macro"]["average_precision"], flush=True)
    selected = max(results, key=lambda method: results[method]["validation"]["macro"]["average_precision"])
    (output / "comparison.json").write_bytes(canonical_json({"selected": selected, "candidates": results}))
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zscore", type=Path, required=True)
    parser.add_argument("--centered", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    print("Selected normalization:", compare(
        PreparedDataset(args.zscore, raw_dir=args.raw_dir), PreparedDataset(args.centered, raw_dir=args.raw_dir),
        args.out_dir, epochs=args.epochs, seed=args.seed, threads=args.threads,
    ))


if __name__ == "__main__":
    main()
