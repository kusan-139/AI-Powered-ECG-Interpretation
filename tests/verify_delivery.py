"""Verify delivered manifests, fitted models and published evidence without scoring waveforms."""

import gzip
import json
from collections import Counter
from pathlib import Path

from src.data.partitions import MITBIH_CATALOG, mitbih_subject, verify_canonical_mitbih_sources
from src.data.prepared import PreparedDataset
from src.inference.predict import load_predictor
from src.training.benchmark_protocol import SEEDS
from src.training.evaluate_benchmark import load_frozen
from src.utils.provenance import PROJECT, canonical_json, digest_file


BUNDLES = {
    "ptbxl": "cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7",
    "mitbih": "285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_bytes())


def verify_legacy(root):
    archive = root / "models/legacy"
    records = (archive / "SHA256SUMS.txt").read_text().splitlines()
    for row in records:
        digest, name = row.split(maxsplit=1)
        require(digest_file(archive / name) == digest, f"Historical artifact digest mismatch: {name}")
    return len(records)


def verify_predictions(path, prepared, indices=None, partition="test"):
    expected = prepared.rows[partition]
    if indices is not None:
        expected = [expected[index] for index in indices]
    patient_key = "patient_id" if prepared.multilabel else "subject_id"
    patients = set()
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line, row in zip(stream, expected, strict=True):
            predicted = json.loads(line)
            fields = ("example_id", "target", "source_path", "partition")
            require(all(predicted[key] == row[key] for key in fields)
                    and predicted["patient_id"] == row[patient_key],
                    f"Prediction differs from its prepared example: {row['example_id']}")
            if prepared.multilabel:
                require(predicted["strat_fold"] == row["strat_fold"] and
                        predicted["eligibility_mask"] == row["eligibility_mask"],
                        f"PTB-XL prediction disagrees with fold or target mask: {row['example_id']}")
            else:
                require(predicted["source_center"] == row["source_center"],
                        f"MIT-BIH prediction disagrees with the annotated center: {row['example_id']}")
            patients.add(row[patient_key])
    return {"examples": len(expected), "patients": len(patients)}


def verify_benchmark(root, dataset, bundle):
    bundle_path = root / "prepared" / bundle
    prepared = PreparedDataset(bundle_path)
    output = root / "runs" / dataset / "benchmark-v1"
    checkpoints, lock, _ = load_frozen(prepared, output)
    protocol = read_json(output / "protocol.json")
    summary = read_json(output / "test/summary.json")
    subgroup = output.parent / "subgroups-v1"
    subgroup_protocol = subgroup / "protocol.json"
    require(read_json(subgroup_protocol)["phase8_lock_sha256"] == lock, "Subgroup protocol references a different lock.")
    result = {"dataset_id": bundle, "split_sha256": prepared.lineage["split_sha256"], "lock_sha256": lock, "seeds": {}}
    if dataset == "mitbih":
        verify_canonical_mitbih_sources(prepared.sources)
        subjects = {mitbih_subject(record) for record in MITBIH_CATALOG}
        require(len(MITBIH_CATALOG) == 48 and len(subjects) == 47, "Canonical MIT-BIH subject count changed.")
        aliases = read_json(bundle_path / "excluded_sources.json")
        result["canonical_recordings"] = len(MITBIH_CATALOG)
        result["canonical_subjects"] = len(subjects)
        result["verified_excerpts"] = sum(row["status"] == "verified_source_excerpt" for row in aliases.values())
    require(summary["primary_seed"] == 42, "Primary benchmark seed changed.")
    for seed in SEEDS:
        folder = output / "test" / f"seed-{seed}"
        report_path = folder / "report.json"
        predictions = folder / "predictions.jsonl.gz"
        report = read_json(report_path)
        require(report["frozen_lock_sha256"] == lock and report["dataset"] == prepared.lineage
                and report["checkpoint_sha256"] == checkpoints[seed].checkpoint_sha256
                and report["predictions_sha256"] == digest_file(predictions)
                and summary["seeds"][str(seed)]["report_sha256"] == digest_file(report_path),
                f"Frozen report linkage failed for {dataset} seed {seed}.")
        support = verify_predictions(predictions, prepared)
        require(support["examples"] == report["examples"] and support["patients"] == report["metrics"]["classification"]["patients"],
                f"Frozen report support failed for {dataset} seed {seed}.")
        development = output / "fitted" / f"seed-{seed}"
        for role, file in (("selection", "selection"), ("calibration", "calibration"), ("decision", "decisions")):
            if role != "decision" or prepared.multilabel:
                verify_predictions(development / f"{file}.jsonl.gz", prepared, protocol["development_indices"][role], "validation")
        slices = read_json(subgroup / f"seed-{seed}.json")
        require(slices["source_report_sha256"] == digest_file(report_path)
                and slices["protocol_sha256"] == digest_file(subgroup_protocol)
                and slices["predictions_sha256"] == report["predictions_sha256"],
                f"Subgroup provenance mismatch for {dataset} seed {seed}.")
        for field, bins in slices["slices"].items():
            expected = report["metrics"]["population_coverage"]
            require(sum(group["labeled_examples"] for group in bins.values()) == expected["labeled_examples"]
                    and sum(group["eligible_examples"] for group in bins.values()) == report["examples"]
                    and sum(group["issued_examples"] for group in bins.values()) == expected["issued_examples"],
                    f"Subgroup support mismatch for {dataset} seed {seed} and {field}.")
        result["seeds"][str(seed)] = {
            "checkpoint_sha256": report["checkpoint_sha256"], "report_sha256": digest_file(report_path),
            "predictions_sha256": report["predictions_sha256"], **support,
        }
    predictor = load_predictor(output / "fitted/seed-42/checkpoint.pth", dataset=dataset)
    require(predictor.checkpoint.checkpoint_sha256 == checkpoints[42].checkpoint_sha256, "Primary serving bundle differs.")
    return result


def verify_runtime(root, benchmarks):
    folder = root / "runs/phase11"
    benchmark_path = folder / "deployment-benchmark-final.json"
    browser_path = folder / "chrome-production-smoke.json"
    runtime = read_json(benchmark_path)
    browser = read_json(browser_path)
    for row in browser["verified"]:
        dataset = row["dataset"]
        deployed = benchmarks[dataset]["seeds"]["42"]["checkpoint_sha256"]
        require(row["checkpoint_sha256"] == deployed == runtime["models"][dataset]["checkpoint_sha256"],
                f"Browser or runtime evidence used a different {dataset} checkpoint.")
    require(Counter(row["dataset"] for row in browser["verified"]) == Counter(benchmarks.keys()),
            "Browser evidence must cover both primary bundles once.")
    return {"deployment_benchmark_sha256": digest_file(benchmark_path), "browser_smoke_sha256": digest_file(browser_path)}


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Write a new JSON verification report.")
    args = parser.parse_args()
    verified = {dataset: verify_benchmark(PROJECT, dataset, bundle) for dataset, bundle in BUNDLES.items()}
    result = {"scope": "delivered artifacts; hashes, contracts and row-level provenance",
              "legacy_files_verified": verify_legacy(PROJECT), "benchmarks": verified,
              "runtime": verify_runtime(PROJECT, verified)}
    if args.out:
        with args.out.open("xb") as stream:
            stream.write(canonical_json(result))
    print("Verified two prepared bundles, four frozen evaluations, subgroup support, deployment identities and legacy hashes.")


if __name__ == "__main__":
    main()
