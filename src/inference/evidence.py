"""Freeze per-example predictions and report lineage for a research evaluation."""

from pathlib import Path
from tempfile import TemporaryDirectory

from src.data.prepare import PARTITIONS
from src.utils.artifacts import LEGACY_MODELS
from src.utils.provenance import canonical_json, digest_file


def write_evaluation_evidence(predictor, prepared, partition, out_dir, measure, *, batch_size=128, indices=None):
    """Persist the predictions used by measure; include exact checkpoint and split identities."""
    if partition not in PARTITIONS[1:] or type(batch_size) is not int or batch_size < 1:
        raise ValueError("Evaluation requires a validation or test partition and a positive batch size.")
    if predictor.checkpoint.metadata["dataset"] != prepared.lineage:
        raise ValueError("Evaluation dataset differs from the checkpoint split.")
    destination = Path(out_dir).resolve()
    if destination.is_relative_to(LEGACY_MODELS):
        raise ValueError("Evaluation evidence belongs outside the historical archive.")
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".evaluation-") as temp:
        stage = Path(temp) / "evidence"
        stage.mkdir()
        predictions = stage / "predictions.jsonl"
        rows = []
        size = len(prepared.rows[partition])
        indices = range(size) if indices is None else tuple(indices)
        count = len(indices)
        if not count or len(set(indices)) != count or any(type(index) is not int or not 0 <= index < size for index in indices):
            raise ValueError("Evaluation needs unique, valid indices from its named partition.")
        with predictions.open("wb") as stream:
            for start in range(0, count, batch_size):
                batch = predictor.predict_manifest_batch(
                    prepared, partition, indices[start:start + batch_size],
                )
                for row in batch:
                    stream.write(canonical_json(row) + b"\n")
                rows.extend(batch)
        model = predictor.checkpoint
        reference = {
            "partition": partition,
            "split_sha256": prepared.lineage["split_sha256"],
            "model_sha256": model.model_sha256,
            "predictions_sha256": digest_file(predictions),
        }
        report = stage / "report.json"
        report.write_bytes(canonical_json({
            "schema_version": 1,
            "provenance": {**reference, "dataset": prepared.lineage, "checkpoint_sha256": model.checkpoint_sha256},
            "examples": count,
            "metrics": measure(rows),
        }))
        stage.rename(destination)
    return {**reference, "report_sha256": digest_file(destination / "report.json")}
