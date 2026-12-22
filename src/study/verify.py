"""Audit frozen fold-10 predictions, paired membership and checkpoint data without rescoring."""
import argparse
import gzip
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.special import expit

from api.study import evidence
from src.study.evaluate import ROOT, candidates, load_bundle, lock_for, metrics, read
from src.study.paired import BASE, LABELS5, PAIRED, RAW, load
from src.utils.provenance import digest_file, digest_json


def check_sources(row):
    for source in row["sources"].values():
        for ext in ("dat","hea"):
            if ext in source and digest_file(RAW / (source["path"] + "." + ext)) != source[ext]:
                raise ValueError("Changed release file " + source["path"])


def verify(raw=False):
    manifest, rows = load()
    lock = read(ROOT / "lock.json")
    if lock != lock_for(manifest, rows):
        raise ValueError("The training and evaluation lock failed verification.")
    if raw:
        if (digest_file(RAW / "ptbxl_database.csv") != manifest["recipe"]["metadata"]
                or digest_file(RAW / "SHA256SUMS.txt") != manifest["recipe"]["inventory"]
                or digest_file(BASE / "examples.jsonl") != "c64e6d98eaee2cd0a73893f4c8e3e0b99b7fd8e900c4ade4132a7e8b4ac052e8"):
            raise ValueError("Changed release metadata, inventory or corrected target manifest")
        with (PAIRED / "examples.jsonl").open() as stream, ThreadPoolExecutor(6) as pool:
            for _ in pool.map(check_sources, map(json.loads,stream)):
                pass
    expected = [r for r in rows if r["partition"] == "test"]
    patients = np.array([r["patient_id"] for r in expected])
    y = np.array([r["target"] for r in expected], bool)
    index = read(ROOT / "reports.json")
    if set(index["reports"]) != set(lock["checkpoints"]):
        raise ValueError("Incomplete report catalog")
    if index["regression"] != digest_file(ROOT / "regression-test.json"):
        raise ValueError("Changed regression report")
    oof = read(ROOT / "oof.json")
    if set(oof) != {r["ecg_id"] for r in rows if r["partition"] == "train"}:
        raise ValueError("Incorrect imputer prediction membership")
    count = 0
    for name, config, seed in candidates():
        report = evidence(ROOT, name)
        sha = lock["checkpoints"][name]
        _, meta = load_bundle(ROOT, name, sha)
        if (meta["dataset"] != manifest["recipe"] or report["cohort"] != manifest["coverage"]["test"]
                or report["parameters"] != meta["parameters"] or report["selected"] != meta["selected"]
                or report["epochs"] != len(meta["training"]) or report["criterion"] != meta["criterion"]):
            raise ValueError(f"Training and evaluation metadata disagree for {name}.")
        predictions = []
        with gzip.open(ROOT / name / "test.jsonl.gz") as stream:
            for record, row in zip(map(json.loads,stream), expected, strict=True):
                if (any(record[k] != row[k] for k in ("patient_id","ecg_id","target","mask"))
                        or record["checkpoint"] != sha or record["thresholds"] != meta["thresholds"]
                        or record["rate"] != config[1] or record["labels"] != LABELS5
                        or record["source_sha256"] != row["sources"][str(config[1])]["dat"]):
                    raise ValueError(f"{name} has a mismatched prediction.")
                predictions.append(record)
        scores = np.array([entry["scores"] for entry in predictions])
        decisions = np.array([entry["decisions"] for entry in predictions])
        logits = np.array([entry["logits"] for entry in predictions])
        np.testing.assert_allclose(scores, expit(logits / meta["temperature"]), atol=1e-12, rtol=0)
        np.testing.assert_array_equal(decisions, scores >= [meta["thresholds"][label] for label in LABELS5])
        if digest_json(metrics(y,scores,decisions,patients,True)) != digest_json(report["metrics"]):
            raise ValueError(f"Reported metrics failed verification for {name}.")
        count += len(predictions)
    print(f"Verified {count} predictions for {len(index['reports'])} candidates and {len(set(patients))} patients.")
    print("Dataset",manifest["dataset_id"],"lock",digest_json(lock),"reports",digest_json(index))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw",action="store_true",help="Also hash both native WFDB releases.")
    verify(parser.parse_args().raw)
