"""Compare temporal representations on frozen development partitions only."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import Dataset

from src.data.prepared import PreparedDataset
from src.inference.research import ResearchPredictor, _input_digest
from src.models.checkpoint import load_checkpoint
from src.models.temporal import RR_FEATURES
from src.training.prepared_training import train_prepared
from src.utils.artifacts import create_run_dir
from src.utils.provenance import canonical_json, digest_file, digest_json


ARMS = {"ptbxl": ("advanced", "advanced_terminal"), "mitbih": ("cnn", "cnn_rr")}


def prior_rr_context(prepared, rows):
    """Derive prior intervals from same-record annotated beats, independently within each partition."""
    record_partition = {}
    features = {}
    for partition, records in rows.items():
        for row in records:
            name = row["recording_id"]
            if name in record_partition and record_partition[name] != partition:
                raise ValueError("RR context requires disjoint recording partitions.")
            record_partition[name] = partition
            features[row["example_id"]] = None
    beats = defaultdict(list)
    for row in prepared.by_id.values():
        if row["recording_id"] not in record_partition:
            continue
        if row["partition"] != record_partition[row["recording_id"]]:
            raise ValueError("RR context crosses a partition.")
        if row["mapped_class"] is not None:
            beats[row["recording_id"]].append(row)
    rate = prepared.recipe["preprocessing"]["sample_rate_hz"]
    for recording in beats.values():
        previous_center = None
        previous_interval = None
        for row in sorted(recording, key=lambda example: example["source_center"]):
            center = row["source_center"]
            if previous_center is not None and center <= previous_center:
                raise ValueError("RR context requires strictly ordered, unique annotation centers.")
            interval = (center - previous_center) / rate if previous_center is not None else None
            identifier = row["example_id"]
            if identifier in features:
                features[identifier] = [
                    interval if interval is not None else 0.0,
                    previous_interval if previous_interval is not None else 0.0,
                    float(interval is not None), float(previous_interval is not None),
                ]
            previous_center, previous_interval = center, interval
    if any(values is None for values in features.values()):
        raise ValueError("Missing prior RR context for an eligible example.")
    return features


class RRView(Dataset):
    def __init__(self, base, features):
        self.base = base
        self.features = features

    def __len__(self):
        return len(self.base)

    def __getitem__(self, index):
        waveform, target, identifier = self.base[index]
        return (waveform, torch.tensor(self.features[identifier], dtype=torch.float32)), target, identifier


class RRPredictor(ResearchPredictor):
    def __init__(self, checkpoint, features, digest):
        super().__init__(checkpoint)
        if checkpoint.metadata["run_config"]["context"]["development_context_sha256"] != digest:
            raise ValueError("RR context manifest differs from the checkpoint.")
        self.features = features

    def predict_manifest_batch(self, prepared, partition, indices):
        if partition != "validation" or self.checkpoint.metadata["dataset"] != prepared.lineage:
            raise ValueError("RR ablation scoring requires the original development validation partition.")
        view = RRView(prepared.partition(partition), self.features)
        inputs, targets, identifiers = zip(*(view[i] for i in indices))
        waveforms, context = (np.stack(values) for values in zip(*inputs))
        logits, scores = self._scores(waveforms, auxiliary=context)
        results = []
        for x, rr, z, p, y, identifier in zip(waveforms, context, logits, scores, targets, identifiers):
            result = self._result(x, z, p, identifier, partition)
            result["lineage"]["context_sha256"] = _input_digest(rr)
            results.append({**result, "target": y.tolist()})
        return results


class PriorRRExperiment:
    def __init__(self, output):
        self.output = output

    def development_views(self, prepared, views, rows):
        self.features = prior_rr_context(prepared, rows)
        path = self.output / "rr_context.json"
        with path.open("xb") as stream:
            stream.write(canonical_json(self.features))
        self.digest = digest_file(path)
        metadata = {
            "version": "prior_annotation_rr_v1", "feature_order": list(RR_FEATURES),
            "annotation_scope": "prior_mapped_beat_centers_in_same_record_including_quality_exclusions",
            "missing_value": 0.0, "has_validity_indicators": True,
            "future_rr_intervals": 0, "development_context_sha256": self.digest,
        }
        return {part: RRView(view, self.features) for part, view in views.items()}, metadata

    def predictor(self, checkpoint):
        return RRPredictor(checkpoint, self.features, self.digest)


def compare(prepared, out_dir, *, epochs, batch_size, lr, seed, threads):
    dataset = prepared.lineage["name"]
    arms = ARMS[dataset]
    output = create_run_dir(out_dir)
    protocol = {
        "dataset": prepared.lineage, "architectures": arms, "selection": "validation_macro_ap",
        "fit_partition": "train", "selection_partition": "validation", "tie_break": "first_arm",
        "epochs": epochs, "batch_size": batch_size, "lr": lr, "seed": seed, "threads": threads,
        "weights": "unweighted", "preprocessing": prepared.recipe["preprocessing"],
    }
    (output / "protocol.json").write_bytes(canonical_json(protocol))
    candidates = {}
    for architecture in arms:
        folder = output / architecture
        context = PriorRRExperiment(output) if architecture == "cnn_rr" else None
        path = train_prepared(prepared, folder, dataset=dataset, architecture=architecture, epochs=epochs,
                              batch_size=batch_size, lr=lr, seed=seed, threads=threads,
                              selection="validation_macro_ap", architecture_ablation=True, context=context)
        checkpoint = load_checkpoint(path, expected_dataset=prepared.lineage)
        report_path = folder / "validation" / "report.json"
        report = json.loads(report_path.read_bytes())
        candidates[architecture] = {
            "checkpoint_sha256": checkpoint.checkpoint_sha256, "report_sha256": digest_file(report_path),
            "predictions_sha256": report["provenance"]["predictions_sha256"],
            "membership_sha256": checkpoint.metadata["run_config"]["membership_sha256"],
            "results": report["metrics"],
        }
    expected_membership = digest_json({part: [row["example_id"] for row in prepared.rows[part]]
                                       for part in ("train", "validation")})
    if any(arm["membership_sha256"] != expected_membership for arm in candidates.values()):
        raise ValueError("Architecture arms have different development membership.")
    selected = max(arms, key=lambda arm: candidates[arm]["results"]["selection_value"])
    (output / "comparison.json").write_bytes(canonical_json({
        "scope": "development_only", "selected_architecture": selected, "candidates": candidates,
    }))
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=0.001)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    prepared = PreparedDataset(args.prepared, raw_dir=args.raw_dir)
    print("Selected on development:", compare(prepared, args.out_dir, epochs=args.epochs, batch_size=args.batch_size,
                                              lr=args.lr, seed=args.seed, threads=args.threads))


if __name__ == "__main__":
    main()
