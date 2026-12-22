"""Read the fixed research runs shown on the project page."""

import json
from pathlib import Path
from src.utils.provenance import digest_file


BENCHMARK_ROOT = Path(__file__).resolve().parents[1] / "runs"
BENCHMARK_SEEDS = (42, 43)


def read_benchmark(dataset):
    root = BENCHMARK_ROOT / dataset / "benchmark-v1"
    entries = []
    for seed in BENCHMARK_SEEDS:
        try:
            path = root / "test" / f"seed-{seed}" / "report.json"
            report = json.loads(path.read_bytes())
            summary = json.loads((root / "test/summary.json").read_bytes())
            checkpoint = root / "fitted" / f"seed-{seed}" / "checkpoint.pth"
            if (summary["seeds"][str(seed)]["report_sha256"] != digest_file(path)
                    or report["checkpoint_sha256"] != digest_file(checkpoint)):
                return None
            run_config = json.loads((root / f"seed-{seed}" / "run.json").read_text(encoding="utf-8"))
            history_path = root / f"seed-{seed}" / "history.jsonl"
            history = [json.loads(line) for line in history_path.read_text(encoding="utf-8").splitlines()]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if (report["partition"] != "test" or report["seed"] != seed
                or report["dataset"]["name"] != dataset or report["dataset"] != run_config["dataset"]
                or run_config["seeds"]["torch"] != seed or run_config["config"]["selection"] != "validation_loss"):
            return None
        selected = min(history, key=lambda epoch: (epoch["selection_value"], epoch["epoch"]))
        entries.append({
            "report": report,
            "trained_epochs": len(history),
            "selected_epoch": selected["epoch"],
            "training_examples": selected["train_observations"],
            "selection_examples": selected["validation_observations"],
            "batch_size": run_config["config"]["batch_size"],
        })
    return entries
