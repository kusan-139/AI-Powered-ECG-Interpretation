"""Freeze and evaluate an independently adjudicated, contract-compatible external cohort."""

import argparse
import gzip
import json
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import torch

from src.data.prepared import PreparedDataset
from src.data.signal_contract import UNIT_TO_MV
from src.inference.research import QUALITY_FAILURES, ResearchPredictor, WaveformInputError
from src.training.benchmark_metrics import (
    bootstrap_intervals, coverage_summary, discrimination, observation_log_loss, probability_metrics,
)
from src.training.evaluate_benchmark import arrays, load_frozen
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, code_revision, digest_file, is_digest


COHORT_FIELDS = (
    "cohort_id", "version", "population", "acquisition", "inclusion_rules", "exclusion_rules",
    "label_definitions", "adjudication", "overlap_review", "patient_identity_basis",
    "acquisition_metadata_basis", "annotation_scope", "partition",
)
ROW_FIELDS = {
    "example_id", "patient_id", "source_id", "source_sha256", "path", "sha256", "target",
    "eligibility_mask", "sample_rate_hz", "channels", "units", "input_mode", "source_center",
}


def local_file(root, relative):
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or Path(relative).is_absolute():
        raise ValueError("External waveform path must identify a file inside the cohort root.")
    return path


def read_manifest(path, root, cohort, labels, contract, multilabel, internal_hashes):
    if set(cohort) != set(COHORT_FIELDS) or not all(isinstance(value, str) and value.strip() for value in cohort.values()):
        raise ValueError("External cohort requires documented population, acquisition, adjudication and overlap review.")
    if cohort["partition"] != "untouched_evaluation" or cohort["annotation_scope"] != (
        "record_diagnostic_superclasses" if multilabel else "reference_centered_beat_classification"
    ):
        raise ValueError("External cohort partition or adjudication scope is unsupported.")
    root = root.resolve(strict=True)
    with path.open(encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream]
    ids = set()
    waveforms = set()
    sources = {}
    source_hash_patients = {}
    for row in rows:
        if set(row) != ROW_FIELDS or any(not isinstance(row[k], str) or not row[k].strip()
                                        for k in ("example_id", "patient_id", "source_id", "path")):
            raise ValueError("External example manifest has missing or unsupported fields.")
        identifiers = (row["sha256"], row["source_sha256"])
        if not all(is_digest(value) for value in identifiers) or row["source_sha256"] in internal_hashes:
            raise ValueError("External source hash missing or matches an internal release artifact.")
        source = (row["patient_id"], row["source_sha256"])
        if (row["source_id"] in sources and sources[row["source_id"]] != source
                or (row["source_sha256"] in source_hash_patients
                    and source_hash_patients[row["source_sha256"]] != row["patient_id"])
                or row["example_id"] in ids or row["sha256"] in waveforms):
            raise ValueError("Repeated external example/waveform or conflicting source identity.")
        ids.add(row["example_id"])
        waveforms.add(row["sha256"])
        sources[row["source_id"]] = source
        source_hash_patients[row["source_sha256"]] = row["patient_id"]
        if (type(row["sample_rate_hz"]) not in (int, float)
                or row["sample_rate_hz"] != contract["sample_rate_hz"] or row["input_mode"] != contract["input_mode"]
                or not isinstance(row["channels"], list) or any(not isinstance(name, str) for name in row["channels"])
                or sorted(name.upper() for name in row["channels"]) != sorted(contract["channels"])):
            raise ValueError("External sample rate, mode or named leads differ from the checkpoint.")
        if (not isinstance(row["units"], list) or len(row["units"]) != len(row["channels"])
                or any(not isinstance(unit, str) or unit not in UNIT_TO_MV for unit in row["units"])):
            raise ValueError("External waveforms require named physical voltage units.")
        if (not isinstance(row["eligibility_mask"], list) or len(row["eligibility_mask"]) != len(labels)
                or any(value is not True for value in row["eligibility_mask"])):
            raise ValueError("This external protocol requires complete adjudication of the checkpoint label set.")
        if multilabel:
            target = row["target"]
            if (not isinstance(target, dict) or set(target) != set(labels) or
                    any(type(value) is not int or value not in (0, 1) for value in target.values())
                    or not any(target.values()) or row["source_center"] is not None):
                raise ValueError("External PTB-XL targets require all ordered-independent annotation indicators.")
        elif row["target"] not in labels or type(row["source_center"]) is not int or row["source_center"] < 0:
            raise ValueError("External MIT-BIH requires a known beat class and reference source center.")
        path = local_file(root, row["path"])
        if path.suffix.lower() != ".npy" or path.stat().st_size > 256 * 1024 or digest_file(path) != row["sha256"]:
            raise ValueError("External waveform must be a bounded, hash-verified NumPy array.")
    if not rows:
        raise ValueError("External manifest is empty.")
    return rows


def context(prepared, benchmark, cohort_path, manifest, root):
    checkpoints, lock_sha256, _ = load_frozen(prepared, benchmark)
    checkpoint = checkpoints[42]
    cohort = json.loads(cohort_path.read_bytes())
    rows = read_manifest(manifest, root, cohort, checkpoint.metadata["labels"], checkpoint.metadata["preprocessing"],
                         prepared.multilabel, set(prepared.sources.values()))
    protocol = {
        "cohort": cohort, "cohort_manifest_sha256": digest_file(manifest),
        "benchmark_lock_sha256": lock_sha256, "checkpoint_sha256": checkpoint.checkpoint_sha256,
        "pipeline": "classification_only", "adaptation": "none", "code_revision": code_revision(),
        "duplicate_check": "exact source-file hashes and normalized Phase 8 evaluation input hashes; custodian review required for linkage",
        "metrics": {"bins": 15, "patient_bootstrap_replicates": 500, "patient_bootstrap_seed": 909},
    }
    return checkpoint, protocol, rows


def evaluate(checkpoint, protocol, rows, root, benchmark, output):
    lock = output / "protocol.json"
    if not lock.exists() or json.loads(lock.read_bytes()) != protocol:
        raise ValueError("Plan and freeze the external cohort and checkpoint before evaluation.")
    final = output / "evaluation"
    if final.exists():
        raise FileExistsError(final)
    predictor = ResearchPredictor(checkpoint)
    labels = checkpoint.metadata["labels"]
    multilabel = checkpoint.metadata["semantics"]["task"] == "multilabel"
    temperature = checkpoint.metadata["calibration"]["parameters"]["temperature"]
    known_inputs = set()
    test = benchmark / "test" / "seed-42"
    test_path = test / "predictions.jsonl.gz"
    test_report = json.loads((test / "report.json").read_bytes())
    if (test_report["frozen_lock_sha256"] != protocol["benchmark_lock_sha256"]
            or test_report["checkpoint_sha256"] != protocol["checkpoint_sha256"]
            or test_report["predictions_sha256"] != digest_file(test_path)):
        raise ValueError("Internal comparison predictions differ from the frozen evaluation evidence.")
    for path in [test_path, *sorted((benchmark / "fitted" / "seed-42").glob("*.jsonl.gz"))]:
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            known_inputs.update(json.loads(line)["input_sha256"] for line in stream)
    with TemporaryDirectory(prefix=".external-", dir=output) as temporary:
        stage = Path(temporary) / "results"
        stage.mkdir()
        predictions = []
        issued = 0
        excluded = {}
        patients = set()
        pairs = set()
        path = stage / "predictions.jsonl.gz"
        with path.open("xb") as handle, gzip.GzipFile(filename="", fileobj=handle, mode="wb", mtime=0) as stream:
            for row in rows:
                patients.add(row["patient_id"])
                source_example = (row["source_sha256"], row["source_center"])
                if source_example in pairs:
                    raise ValueError("Repeated external source and center.")
                pairs.add(source_example)
                source_path = local_file(root, row["path"])
                with source_path.open("rb") as handle:
                    if hashlib.file_digest(handle, "sha256").hexdigest() != row["sha256"]:
                        raise ValueError("External waveform changed after protocol verification.")
                    handle.seek(0)
                    x = np.load(handle, allow_pickle=False)
                if not isinstance(x, np.ndarray):
                    raise ValueError("External waveform changed after protocol verification.")
                fields = ("sample_rate_hz", "input_mode", "channels", "units", "example_id")
                try:
                    result = predictor.predict_waveform(x, **{key: row[key] for key in fields})
                except WaveformInputError as exc:
                    reason = str(exc)
                    if reason not in QUALITY_FAILURES:
                        raise
                    excluded[reason] = excluded.get(reason, 0) + 1
                    stream.write(canonical_json({**row, "status": "excluded_quality", "reason": reason}) + b"\n")
                    continue
                input_hash = result["lineage"]["input_sha256"]
                if input_hash in known_inputs:
                    raise ValueError("External normalized input duplicates a benchmark or cohort example.")
                known_inputs.add(input_hash)
                target = [row["target"][label] for label in labels] if multilabel else labels.index(row["target"])
                encoded = {**row, "target": target, "logits": result["logits"], "scores": result["scores"],
                           "decision": result["decision"], "input_sha256": input_hash, "status": result["status"]}
                predictions.append(encoded)
                issued += bool(result["decision"])
                stream.write(canonical_json(encoded) + b"\n")
        metrics = None
        if predictions:
            y, mask, logits, scores, groups = arrays(predictions, labels, multilabel)
            decisions = np.asarray([[label in row["decision"] for label in labels] for row in predictions])
            losses, denominators = observation_log_loss(logits / temperature, y, mask, multilabel)
            covered, correct = decisions.any(axis=1), (decisions == y).all(axis=1)
            metrics = {
                "classification": discrimination(labels, y, scores, decisions, groups, multilabel),
                "calibration": probability_metrics(labels, y, scores, mask, multilabel, 15,
                                                   losses.sum() / denominators.sum()),
                "coverage": coverage_summary(correct, covered),
                "patient_bootstrap": bootstrap_intervals(labels, y, scores, losses, denominators, groups, correct,
                                                         covered, replicates=500, seed=909, decisions=decisions),
            }
        (stage / "report.json").write_bytes(canonical_json({
            "protocol_sha256": digest_file(lock), "predictions_sha256": digest_file(path), "labels": labels,
            "examples": len(rows), "patients": len(patients), "issued_examples": issued,
            "coverage_of_manifest": issued / len(rows), "quality_exclusions": excluded, "metrics": metrics,
        }))
        stage.rename(final)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("plan", "test"))
    for name in ("prepared", "benchmark", "cohort", "manifest", "root", "out-dir"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(2)
    checkpoint, protocol, rows = context(
        PreparedDataset(args.prepared), args.benchmark, args.cohort, args.manifest, args.root,
    )
    if args.operation == "plan":
        output = create_run_dir(args.out_dir)
        (output / "protocol.json").write_bytes(canonical_json(protocol))
    else:
        evaluate(checkpoint, protocol, rows, args.root.resolve(), args.benchmark, args.out_dir)


if __name__ == "__main__":
    main()
